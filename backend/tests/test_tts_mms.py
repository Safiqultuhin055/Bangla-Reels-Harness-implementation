"""Real local Bangla TTS (Meta MMS, facebook/mms-tts-ben). Skipped if torch/transformers are not installed."""

from __future__ import annotations

import pytest

from app.services import ffmpeg
from app.services.tts.engines import MMSEngine, TTSError

pytestmark = [pytest.mark.tts, pytest.mark.slow]
pytest.importorskip("torch")
pytest.importorskip("transformers")


def test_mms_synthesizes_bangla_wav(tmp_path):
    engine = MMSEngine()
    assert engine.status().available
    text = "মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না, তিনি নিজে কী খেতেন।"
    res = engine.synthesize(text, tmp_path / "a.wav", 1.0)
    info = ffmpeg.media_info(res.path)
    assert info.audio_codec == "pcm_s16le" and info.audio_sample_rate == 16000
    assert 3.0 < res.duration < 12.0
    assert ffmpeg.mean_volume_db(res.path) > -40

    faster = engine.synthesize(text, tmp_path / "b.wav", 1.2)
    assert faster.duration < res.duration

    again = engine.synthesize(text, tmp_path / "c.wav", 1.0)
    assert abs(again.duration - res.duration) < 0.01  # deterministic for identical text


def test_mms_refuses_non_bangla(tmp_path):
    with pytest.raises(TTSError, match="not Bangla"):
        MMSEngine().synthesize("This is English text", tmp_path / "x.wav", 1.0)
