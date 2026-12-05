"""Gemini TTS engine with the HTTP layer fully mocked (no quota is used)."""

from __future__ import annotations

import base64
import io
import json
import math
import struct
import wave

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.services.tts import engines
from app.services.tts.engines import GeminiTTSEngine, TTSError, TTSUnavailableError, evaluate_engines, get_engine

NARRATION = "বাবা বেঁচে থাকতে তাঁর মূল্য বুঝুন।"


def _pcm(seconds: float, rate: int = 24000) -> bytes:
    n = int(seconds * rate)
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / rate))) for i in range(n))


def _wav(seconds: float, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(_pcm(seconds, rate))
    return buf.getvalue()


def _audio_response(data: bytes, mime: str) -> httpx.Response:
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": mime, "data": base64.b64encode(data).decode()}}]}, "finishReason": "STOP"}]})


def _quota_error(retry_delay: str, limit: str = "10") -> httpx.Response:
    return httpx.Response(429, json={"error": {"code": 429, "message": "You exceeded your current quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": limit}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}]}})


@pytest.fixture
def gemini_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("g-test-key"))


def make_engine(handler) -> tuple[GeminiTTSEngine, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request, len(seen))

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    return GeminiTTSEngine(voice="Kore", model="gemini-3.8-flash-tts", client=client), seen


def test_status_and_registry_without_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr(""))
    engine = get_engine("gemini")
    assert isinstance(engine, GeminiTTSEngine)
    status = engine.status()
    assert not status.available and "GEMINI_API_KEY" in status.detail
    assert "gemini" in {s.name for s in evaluate_engines()}
    with pytest.raises(TTSUnavailableError):
        engine.synthesize(NARRATION, __import__("pathlib").Path("unused.wav"))


def test_wav_response_request_shape_and_key_handling(gemini_key, tmp_path):
    engine, seen = make_engine(lambda req, n: _audio_response(_wav(2.4), "audio/wav"))
    assert engine.status().available
    res = engine.synthesize(NARRATION, tmp_path / "s7.wav")
    assert abs(res.duration - 2.4) < 0.1 and res.sample_rate == 24000
    assert res.voice == "gemini:gemini-3.8-flash-tts:Kore"
    assert (tmp_path / "s7.wav").read_bytes()[:4] == b"RIFF"
    body = json.loads(seen[0].content)
    assert body["contents"][0]["parts"][0]["text"] == NARRATION  # narration only, no spoken-aloud instructions
    assert body["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert body["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Kore"
    assert seen[0].headers["x-goog-api-key"] == "g-test-key"
    assert "g-test-key" not in str(seen[0].url) and b"g-test-key" not in seen[0].content
    assert str(seen[0].url).endswith("/v1beta/models/gemini-3.8-flash-tts:generateContent")


def test_raw_pcm_response_and_speed(gemini_key, tmp_path):
    engine, _ = make_engine(lambda req, n: _audio_response(_pcm(3.0, 24000), "audio/L16;codec=pcm;rate=24000"))
    normal = engine.synthesize(NARRATION, tmp_path / "a.wav")
    assert abs(normal.duration - 3.0) < 0.1
    faster = engine.synthesize(NARRATION, tmp_path / "b.wav", speed=1.2)
    assert abs(faster.duration - 2.5) < 0.15
    assert not (tmp_path / "b.raw.wav").exists()


def test_refuses_non_bangla_without_calling_the_api(gemini_key, tmp_path):
    engine, seen = make_engine(lambda req, n: _audio_response(_wav(1.0), "audio/wav"))
    with pytest.raises(TTSError, match="not Bangla"):
        engine.synthesize("This is English narration only", tmp_path / "x.wav")
    assert seen == []


def test_daily_quota_fails_fast_with_clear_message(gemini_key, tmp_path, monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(engines.time, "sleep", slept.append)
    engine, seen = make_engine(lambda req, n: _quota_error("72415s"))
    with pytest.raises(TTSError) as err:
        engine.synthesize(NARRATION, tmp_path / "q.wav")
    assert len(seen) == 1 and slept == []  # no pointless waiting for a daily quota
    assert "daily quota used up (10 requests per day)" in str(err.value) and "about 20 h" in str(err.value)


def test_short_rate_limit_is_retried(gemini_key, tmp_path, monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(engines.time, "sleep", slept.append)
    engine, seen = make_engine(lambda req, n: _quota_error("2s") if n == 1 else _audio_response(_wav(2.0), "audio/wav"))
    assert abs(engine.synthesize(NARRATION, tmp_path / "r.wav").duration - 2.0) < 0.1
    assert len(seen) == 2 and slept == [2.0]


def test_bad_key_message(gemini_key, tmp_path):
    engine, _ = make_engine(lambda req, n: httpx.Response(
        400, json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}))
    with pytest.raises(TTSError, match="GEMINI_API_KEY"):
        engine.synthesize(NARRATION, tmp_path / "k.wav")


def test_implausibly_long_audio_is_rejected(gemini_key, tmp_path):
    """The model sometimes speaks extra text; such audio must never reach a video."""
    engine, _ = make_engine(lambda req, n: _audio_response(_wav(14.0), "audio/wav"))
    with pytest.raises(TTSError, match="far too long"):
        engine.synthesize(NARRATION, tmp_path / "long.wav")
    assert not (tmp_path / "long.wav").exists()


def test_no_audio_part(gemini_key, tmp_path):
    engine, _ = make_engine(lambda req, n: httpx.Response(200, json={"candidates": [
        {"content": {"parts": [{"text": "I cannot do that"}]}, "finishReason": "OTHER"}]}))
    with pytest.raises(TTSError, match="no audio .*OTHER"):
        engine.synthesize(NARRATION, tmp_path / "n.wav")
