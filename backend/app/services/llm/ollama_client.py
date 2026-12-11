"""Text-AI client for OpenAI-compatible endpoints: Ollama (local or Cloud, https://ollama.com/v1) and
Google Gemini (https://generativelanguage.googleapis.com/v1beta/openai/).

- Credentials only from environment (Settings). Never logged, never returned by the API.
- Transport-level retries (429 / 5xx / connection) handled by the OpenAI SDK with backoff.
- Content-level retries: invalid JSON or schema violations are fed back to the model and retried
  a bounded number of times.
- All provider errors are mapped to a small LLMError hierarchy with safe messages.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, TypeVar

import openai
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.services.llm.json_utils import JSONExtractionError, extract_json_object

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


# --------------------------------------------------------------------------- errors
class LLMError(Exception):
    code = "llm_error"
    retryable = False

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class LLMNotConfiguredError(LLMError):
    code = "llm_not_configured"


class LLMAuthError(LLMError):
    code = "llm_auth_failed"


class LLMModelNotFoundError(LLMError):
    code = "llm_model_not_found"


class LLMRateLimitError(LLMError):
    code = "llm_rate_limited"
    retryable = True


class LLMPaymentRequiredError(LLMError):
    """HTTP 402: the Ollama account has no usage credits / plan for this request."""

    code = "llm_payment_required"


class LLMTimeoutError(LLMError):
    code = "llm_timeout"
    retryable = True


class LLMConnectionError(LLMError):
    code = "llm_connection_failed"
    retryable = True


class LLMResponseError(LLMError):
    """Response arrived but was unusable (empty, truncated, invalid JSON, schema mismatch)."""

    code = "llm_bad_response"


# --------------------------------------------------------------------------- results
@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    latency_ms: int = 0
    finish_reason: str | None = None


@dataclass
class StructuredResult:
    data: Any
    attempts: int
    results: list[LLMResult] = field(default_factory=list)
    last_raw: str = ""

    @property
    def prompt_tokens(self) -> int:
        return sum(r.prompt_tokens or 0 for r in self.results)

    @property
    def completion_tokens(self) -> int:
        return sum(r.completion_tokens or 0 for r in self.results)

    @property
    def latency_ms(self) -> int:
        return sum(r.latency_ms for r in self.results)

    @property
    def model(self) -> str:
        return self.results[-1].model if self.results else ""


class StructuredOutputError(LLMResponseError):
    def __init__(self, message: str, attempts: int, last_raw: str, results: list[LLMResult]):
        super().__init__(message)
        self.attempts = attempts
        self.last_raw = last_raw
        self.results = results


# --------------------------------------------------------------------------- client
PROVIDER_INFO = {
    "ollama": {"label": "Ollama", "key_env": "OLLAMA_API_KEY"},
    "gemini": {"label": "Gemini", "key_env": "GEMINI_API_KEY"},
}


class OllamaCloudClient:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float = 120.0,
        max_retries: int = 3,
        client: OpenAI | None = None,
        reasoning_effort: str = "",
        provider: str = "ollama",
    ):
        info = PROVIDER_INFO.get(provider, PROVIDER_INFO["ollama"])
        self.provider = provider
        self.label = info["label"]
        self.key_env = info["key_env"]
        if not api_key:
            raise LLMNotConfiguredError(f"{self.key_env} is not set in backend/.env")
        self.model = model
        self.base_url = base_url
        self.reasoning_effort = reasoning_effort.strip()
        self._json_mode_supported: bool | None = None
        # Plain number on purpose: openai>=3 uses its own httpx fork internally and rejects httpx.Timeout objects.
        self._client = client or OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=float(timeout_seconds),
            max_retries=max_retries,
        )

    # ------------------------------------------------------------------ low level
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        json_mode: bool = False,
        model: str | None = None,
    ) -> LLMResult:
        model = model or self.model
        if not model:
            raise LLMNotConfiguredError(
                f"No {self.label} model configured ({self.provider.upper()}_MODEL or Settings > Model)"
            )
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        use_json = json_mode and self._json_mode_supported is not False
        if use_json:
            kwargs["response_format"] = {"type": "json_object"}
        if self.reasoning_effort:
            kwargs["reasoning_effort"] = self.reasoning_effort

        started = time.perf_counter()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.BadRequestError as exc:
            if self.reasoning_effort and "reasoning" in str(exc).lower():
                logger.info("Model rejected reasoning_effort=%s; retrying without it", self.reasoning_effort)
                self.reasoning_effort = ""
                return self.chat(messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode,
                                 model=model)
            if use_json and "response_format" in str(exc).lower():
                logger.info("Model rejected response_format=json_object; retrying without it")
                self._json_mode_supported = False
                return self.chat(messages, temperature=temperature, max_tokens=max_tokens, json_mode=False, model=model)
            raise self._map_error(exc, model) from exc
        except openai.OpenAIError as exc:
            raise self._map_error(exc, model) from exc

        if use_json:
            self._json_mode_supported = True
        latency_ms = int((time.perf_counter() - started) * 1000)
        if not response.choices:
            raise LLMResponseError("Model returned no choices")
        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        usage = response.usage
        result = LLMResult(
            text=text,
            model=response.model or model,
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
            latency_ms=latency_ms,
            finish_reason=choice.finish_reason,
        )
        if not text:
            raise LLMResponseError("Model returned an empty message")
        return result

    def _map_error(self, exc: Exception, model: str) -> LLMError:
        name, raw = self.label, str(exc).lower()
        if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError) or (
                isinstance(exc, openai.BadRequestError) and "api key" in raw):  # Gemini: 400 "API key not valid"
            return LLMAuthError(f"{name} rejected the API key (check {self.key_env})")
        if isinstance(exc, openai.NotFoundError):
            return LLMModelNotFoundError(f"Model '{model}' was not found or is not available to this account")
        if isinstance(exc, openai.RateLimitError):
            hint = (" Free Gemini keys cannot use Pro models; choose a Flash model in Settings."
                    if self.provider == "gemini" else "")
            return LLMRateLimitError(f"{name} rate limit / usage quota reached; try again later.{hint}")
        if isinstance(exc, openai.APITimeoutError):
            return LLMTimeoutError(f"{name} request timed out")
        if isinstance(exc, openai.APIConnectionError):
            hint = " Is the Ollama app running?" if self.provider == "ollama" and "localhost" in self.base_url else ""
            return LLMConnectionError(f"Could not reach {name} (network/DNS/firewall).{hint}")
        if isinstance(exc, openai.BadRequestError):
            return LLMResponseError(f"{name} rejected the request (bad request)")
        if isinstance(exc, openai.APIStatusError) and exc.status_code == 402:
            if self.provider == "ollama":
                return LLMPaymentRequiredError(
                    "Ollama Cloud account has no usage credits or plan. Add credits or subscribe at "
                    "https://ollama.com/plans, then click Retry."
                )
            return LLMPaymentRequiredError(f"{name} requires billing for this request (HTTP 402)")
        if isinstance(exc, openai.APIStatusError):
            return LLMConnectionError(f"{name} returned HTTP {exc.status_code}")
        return LLMError(f"Unexpected LLM error: {type(exc).__name__}")

    # ------------------------------------------------------------------ structured
    def generate_structured(
        self,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        temperature: float = 0.7,
        max_tokens: int = 6000,
        max_attempts: int = 3,
    ) -> StructuredResult:
        """Ask for JSON, validate with Pydantic, and feed validation errors back for a bounded retry."""
        conversation = list(messages)
        results: list[LLMResult] = []
        last_raw = ""
        last_error = ""
        for attempt in range(1, max_attempts + 1):
            result = self.chat(conversation, temperature=temperature, max_tokens=max_tokens, json_mode=True)
            results.append(result)
            last_raw = result.text
            try:
                if result.finish_reason == "length":
                    raise JSONExtractionError("Response was cut off (max tokens reached); be more concise")
                payload = extract_json_object(result.text)
                data = schema.model_validate(payload)
                return StructuredResult(data=data, attempts=attempt, results=results, last_raw=last_raw)
            except (JSONExtractionError, ValidationError) as exc:
                last_error = _summarize_validation_error(exc)
                logger.warning("Structured output attempt %d/%d invalid: %s", attempt, max_attempts, last_error[:300])
                conversation = list(messages) + [
                    {"role": "assistant", "content": result.text[:12000]},
                    {
                        "role": "user",
                        "content": (
                            "Your previous reply was rejected by the validator:\n"
                            f"{last_error}\n\n"
                            "Fix every problem and reply again with ONLY one valid JSON object "
                            "matching the required structure. No markdown, no commentary."
                        ),
                    },
                ]
        raise StructuredOutputError(
            f"Model output failed validation after {max_attempts} attempts: {last_error[:500]}",
            attempts=max_attempts,
            last_raw=last_raw,
            results=results,
        )

    # ------------------------------------------------------------------ diagnostics
    def list_models(self) -> list[str]:
        try:
            page = self._client.models.list()
        except openai.OpenAIError as exc:
            raise self._map_error(exc, self.model) from exc
        return sorted({m.id.removeprefix("models/") for m in page.data})  # Gemini ids look like "models/x"

    def test_connection(self) -> dict[str, Any]:
        """Lists models (auth check) and, if a model is configured, runs a tiny completion."""
        report: dict[str, Any] = {"provider": self.provider, "base_url": self.base_url, "model": self.model}
        try:
            models = self.list_models()
            report["models_available"] = len(models)
            report["model_listed"] = (self.model in models or f"{self.model}:latest" in models) if self.model else None
        except LLMAuthError:
            raise
        except LLMError as exc:
            report["models_error"] = exc.message
        if not self.model:
            report["ok"] = False
            report["message"] = "Authenticated, but no model selected. Set OLLAMA_MODEL or choose one in Settings."
            return report
        result = self.chat(
            [{"role": "user", "content": "Reply with exactly: ঠিক আছে"}],
            temperature=0.0,
            max_tokens=200,
        )
        report.update(ok=True, latency_ms=result.latency_ms, reply_excerpt=result.text[:80], message="Connected")
        return report


def _summarize_validation_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        lines = []
        for err in exc.errors()[:12]:
            loc = ".".join(str(p) for p in err.get("loc", ())) or "(root)"
            lines.append(f"- {loc}: {err.get('msg')}")
        return "\n".join(lines)
    return f"- {exc}"


def build_client(settings: Settings | None = None, model: str | None = None,
                 provider: str | None = None) -> OllamaCloudClient:
    """Client for ``provider`` ("ollama" | "gemini"; default: LLM_PROVIDER). ``model`` overrides the env model."""
    settings = settings or get_settings()
    provider = (provider or settings.llm_provider or "ollama").strip().lower()
    if provider == "gemini":
        return OllamaCloudClient(
            api_key=settings.gemini_api_key.get_secret_value().strip(),
            base_url=settings.gemini_base_url,
            model=model if model is not None else settings.gemini_model,
            timeout_seconds=settings.gemini_timeout_seconds,
            max_retries=settings.gemini_max_retries,
            reasoning_effort=settings.gemini_reasoning_effort,
            provider="gemini",
        )
    if provider != "ollama":
        raise LLMNotConfiguredError(f"Unknown LLM provider '{provider}' (use 'ollama' or 'gemini')")
    api_key = settings.ollama_api_key.get_secret_value()
    if settings.ollama_is_local and not api_key:
        api_key = "ollama-local"  # local Ollama ignores the key, but the SDK requires a non-empty value
    return OllamaCloudClient(
        api_key=api_key,
        base_url=settings.ollama_base_url,
        model=model if model is not None else settings.ollama_model,
        timeout_seconds=settings.ollama_timeout_seconds,
        max_retries=settings.ollama_max_retries,
        reasoning_effort=settings.ollama_reasoning_effort,
        provider="ollama",
    )


def schema_hint(schema: type[BaseModel]) -> str:
    """Compact JSON schema to embed in prompts."""
    return json.dumps(schema.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
