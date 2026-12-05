"""Text-AI client (Ollama / Gemini): error mapping, retries and structured-output validation (HTTP fully mocked)."""

from __future__ import annotations

import json

import httpx
import pytest
from openai import OpenAI

from app.schemas.ai_outputs import StoryOutput
from app.services.llm.ollama_client import (
    LLMAuthError,
    LLMConnectionError,
    LLMModelNotFoundError,
    LLMNotConfiguredError,
    LLMPaymentRequiredError,
    LLMRateLimitError,
    LLMTimeoutError,
    OllamaCloudClient,
    StructuredOutputError,
)
from tests.fakes import STORY


def _completion(content: str, finish_reason: str = "stop") -> dict:
    return {
        "id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": "test-model",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
    }


def make_client(handler, max_retries: int = 0) -> tuple[OllamaCloudClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request, len(seen))

    oa = OpenAI(api_key="test-key", base_url="https://ollama.test/v1", max_retries=max_retries,
                http_client=httpx.Client(transport=httpx.MockTransport(wrapped)))
    return OllamaCloudClient(api_key="test-key", base_url="https://ollama.test/v1", model="test-model", client=oa), seen


def test_default_client_construction_and_timeout_mapping():
    """Regression: the production constructor path (no injected client) must build a working SDK client
    and map a real network timeout. Uses an unroutable address, so no external call is made."""
    client = OllamaCloudClient(api_key="k", base_url="http://10.255.255.1:9/v1", model="m", timeout_seconds=0.5,
                               max_retries=0)
    with pytest.raises((LLMTimeoutError, LLMConnectionError)):
        client.chat([{"role": "user", "content": "hi"}])


def test_build_client_from_settings(monkeypatch):
    from app.core.config import get_settings
    from app.services.llm.ollama_client import build_client

    monkeypatch.setattr(get_settings(), "ollama_api_key", __import__("pydantic").SecretStr("k"))
    assert build_client(model="some-model").model == "some-model"


def test_local_ollama_needs_no_key(monkeypatch):
    from pydantic import SecretStr

    from app.core.config import get_settings
    from app.services.llm.ollama_client import build_client

    s = get_settings()
    monkeypatch.setattr(s, "ollama_api_key", SecretStr(""))
    monkeypatch.setattr(s, "ollama_base_url", "http://localhost:11434/v1")
    assert s.ollama_is_local and s.ollama_configured
    assert build_client(model="gemma4:e4b").model == "gemma4:e4b"
    monkeypatch.setattr(s, "ollama_base_url", "https://ollama.com/v1")
    assert not s.ollama_is_local and not s.ollama_configured


def test_requires_api_key():
    with pytest.raises(LLMNotConfiguredError):
        OllamaCloudClient(api_key="", base_url="https://x/v1", model="m")


@pytest.mark.parametrize("status,exc", [
    (401, LLMAuthError), (402, LLMPaymentRequiredError), (403, LLMAuthError), (404, LLMModelNotFoundError),
    (429, LLMRateLimitError), (500, LLMConnectionError), (503, LLMConnectionError),
])
def test_http_error_mapping(status, exc):
    client, _ = make_client(lambda req, n: httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(exc):
        client.chat([{"role": "user", "content": "hi"}])


def test_timeout_mapping():
    def handler(req, n):
        raise httpx.ReadTimeout("slow", request=req)

    client, _ = make_client(handler)
    with pytest.raises(LLMTimeoutError):
        client.chat([{"role": "user", "content": "hi"}])


def test_transport_retry_on_429_then_success():
    def handler(req, n):
        if n == 1:
            return httpx.Response(429, json={"error": {"message": "slow down"}}, headers={"retry-after": "0"})
        return httpx.Response(200, json=_completion("ঠিক আছে"))

    client, seen = make_client(handler, max_retries=2)
    assert client.chat([{"role": "user", "content": "hi"}]).text == "ঠিক আছে"
    assert len(seen) == 2


def test_api_key_sent_as_bearer_and_never_in_body():
    client, seen = make_client(lambda req, n: httpx.Response(200, json=_completion("ok")))
    client.chat([{"role": "user", "content": "hi"}])
    assert seen[0].headers["authorization"] == "Bearer test-key"
    assert b"test-key" not in seen[0].content


def test_structured_output_retries_with_validator_feedback():
    english = {**STORY, "full_story": "An English story that should be rejected because it is not Bangla. " * 6}

    def handler(req, n):
        if n == 1:
            return httpx.Response(200, json=_completion("not json at all"))
        if n == 2:
            return httpx.Response(200, json=_completion(json.dumps(english)))
        return httpx.Response(200, json=_completion("```json\n" + json.dumps(STORY, ensure_ascii=False) + "\n```"))

    client, seen = make_client(handler)
    result = client.generate_structured([{"role": "user", "content": "story"}], StoryOutput, max_attempts=3)
    assert result.attempts == 3
    assert result.data.title == STORY["title"]
    last_body = json.loads(seen[-1].content)
    assert "rejected by the validator" in last_body["messages"][-1]["content"]
    assert last_body["response_format"] == {"type": "json_object"}


def test_structured_output_gives_up():
    client, _ = make_client(lambda req, n: httpx.Response(200, json=_completion('{"title": "x"}')))
    with pytest.raises(StructuredOutputError) as exc:
        client.generate_structured([{"role": "user", "content": "story"}], StoryOutput, max_attempts=2)
    assert exc.value.attempts == 2


def test_truncated_response_is_retried():
    def handler(req, n):
        if n == 1:
            return httpx.Response(200, json=_completion('{"title": "মায়ের', finish_reason="length"))
        return httpx.Response(200, json=_completion(json.dumps(STORY, ensure_ascii=False)))

    client, _ = make_client(handler)
    assert client.generate_structured([{"role": "user", "content": "s"}], StoryOutput).attempts == 2


def test_json_mode_fallback_when_unsupported():
    def handler(req, n):
        body = json.loads(req.content)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "response_format is not supported"}})
        return httpx.Response(200, json=_completion('{"ok": true}'))

    client, seen = make_client(handler)
    result = client.chat([{"role": "user", "content": "x"}], json_mode=True)
    assert result.text == '{"ok": true}'
    assert len(seen) == 2
    client.chat([{"role": "user", "content": "x"}], json_mode=True)
    assert "response_format" not in json.loads(seen[-1].content)  # remembered


def test_reasoning_effort_sent_and_dropped_when_unsupported():
    def handler(req, n):
        body = json.loads(req.content)
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "unknown parameter reasoning_effort"}})
        return httpx.Response(200, json=_completion("ঠিক আছে"))

    client, seen = make_client(handler)
    client.reasoning_effort = "none"
    assert client.chat([{"role": "user", "content": "x"}]).text == "ঠিক আছে"
    assert json.loads(seen[0].content)["reasoning_effort"] == "none"
    assert "reasoning_effort" not in json.loads(seen[1].content) and client.reasoning_effort == ""


def test_test_connection_and_models():
    def handler(req, n):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "test-model", "object": "model", "created": 0, "owned_by": "x"},
                {"id": "other", "object": "model", "created": 0, "owned_by": "x"}]})
        return httpx.Response(200, json=_completion("ঠিক আছে"))

    client, _ = make_client(handler)
    assert client.list_models() == ["other", "test-model"]
    report = client.test_connection()
    assert report["ok"] and report["model_listed"] is True and report["models_available"] == 2


# --------------------------------------------------------------------------- Gemini provider
def make_gemini_client(handler) -> tuple[OllamaCloudClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request, len(seen))

    base = "https://generativelanguage.googleapis.com/v1beta/openai/"
    oa = OpenAI(api_key="g-key", base_url=base, max_retries=0,
                http_client=httpx.Client(transport=httpx.MockTransport(wrapped)))
    return OllamaCloudClient(api_key="g-key", base_url=base, model="gemini-flash-latest", client=oa,
                             provider="gemini", reasoning_effort="low"), seen


def test_build_client_gemini_provider(monkeypatch):
    from pydantic import SecretStr

    from app.core.config import get_settings
    from app.services.llm.ollama_client import build_client

    s = get_settings()
    monkeypatch.setattr(s, "gemini_api_key", SecretStr(""))
    with pytest.raises(LLMNotConfiguredError, match="GEMINI_API_KEY"):
        build_client(provider="gemini")
    assert not s.llm_configured("gemini")

    monkeypatch.setattr(s, "gemini_api_key", SecretStr("g-key"))
    monkeypatch.setattr(s, "gemini_model", "gemini-flash-latest")
    client = build_client(provider="gemini")
    assert client.provider == "gemini" and client.label == "Gemini"
    assert client.model == "gemini-flash-latest" and client.reasoning_effort == "low"
    assert client.base_url.startswith("https://generativelanguage.googleapis.com/")
    assert build_client(provider="gemini", model="gemini-3.8-flash").model == "gemini-3.8-flash"
    assert s.llm_configured("gemini")
    with pytest.raises(LLMNotConfiguredError, match="Unknown LLM provider"):
        build_client(provider="openrouter")


def test_gemini_request_shape_and_model_list():
    def handler(req, n):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "models/gemini-flash-latest", "object": "model", "created": 0, "owned_by": "google"},
                {"id": "models/gemini-3.8-flash", "object": "model", "created": 0, "owned_by": "google"}]})
        return httpx.Response(200, json=_completion("ঠিক আছে"))

    client, seen = make_gemini_client(handler)
    assert client.list_models() == ["gemini-3.8-flash", "gemini-flash-latest"]  # "models/" prefix removed
    report = client.test_connection()
    assert report["ok"] and report["model_listed"] is True and report["provider"] == "gemini"
    body = json.loads(seen[-1].content)
    assert body["model"] == "gemini-flash-latest" and body["reasoning_effort"] == "low"
    assert seen[-1].headers["authorization"] == "Bearer g-key"
    assert str(seen[-1].url).startswith("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")


@pytest.mark.parametrize("status,body,exc,text", [
    (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, LLMAuthError, "GEMINI_API_KEY"),
    (429, {"error": {"message": "Resource has been exhausted"}}, LLMRateLimitError, "Flash model"),
    (404, {"error": {"message": "models/x is not found"}}, LLMModelNotFoundError, "gemini-flash-latest"),
    (503, {"error": {"message": "overloaded"}}, LLMConnectionError, "Gemini returned HTTP 503"),
])
def test_gemini_error_mapping(status, body, exc, text):
    client, _ = make_gemini_client(lambda req, n: httpx.Response(status, json=body))
    with pytest.raises(exc) as err:
        client.chat([{"role": "user", "content": "hi"}])
    assert text in err.value.message and "Ollama" not in err.value.message
