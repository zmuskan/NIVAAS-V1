"""LLM provider clients (REST over httpx, no vendor SDKs).

Both clients return text plus token usage, and raise ``LLMError`` with a
``kind`` of timeout, http, unavailable or empty. The pipeline catches that
and falls back to the deterministic composer, so an LLM outage degrades
answer fluency, never correctness.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


class LLMError(Exception):
    def __init__(self, kind: str, message: str = ""):
        super().__init__(f"{kind}: {message}")
        self.kind = kind


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: float


class OllamaClient:
    provider = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float, max_tokens: int, temperature: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=3.0))

    def generate(self, system: str, user: str, schema: dict | None = None) -> LLMResult:
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "stream": False,
                    "keep_alive": "30m",
                    **({"format": schema} if schema else {}),
                    "options": {
                        "temperature": self.temperature,
                        "num_predict": self.max_tokens,
                        "num_ctx": 4096,
                        "seed": 7,
                    },
                },
            )
            resp.raise_for_status()
        except httpx.TimeoutException as exc:
            raise LLMError("timeout", str(exc)) from exc
        except httpx.ConnectError as exc:
            raise LLMError("unavailable", str(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMError("http", str(exc)) from exc
        data = resp.json()
        text = (data.get("message") or {}).get("content", "").strip()
        if not text:
            raise LLMError("empty", "no content")
        return LLMResult(text, self.provider, self.model, data.get("prompt_eval_count"),
                         data.get("eval_count"), (time.perf_counter() - t0) * 1000)


class GeminiClient:
    """Google Gemini via the public generateContent REST endpoint."""

    provider = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def __init__(self, api_key: str, model: str, timeout: float, max_tokens: int, temperature: float):
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._api_key = api_key
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=5.0))

    def generate(self, system: str, user: str, schema: dict | None = None) -> LLMResult:
        t0 = time.perf_counter()
        try:
            resp = self._client.post(
                self.URL.format(model=self.model),
                headers={"x-goog-api-key": self._api_key},  # header, never the URL, so keys don't hit logs
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": {
                        "temperature": self.temperature,
                        "maxOutputTokens": self.max_tokens,
                        **({"responseMimeType": "application/json", "responseJsonSchema": schema}
                           if schema else {}),
                    },
                },
            )
            resp.raise_for_status()
        except httpx.TimeoutException as exc:
            raise LLMError("timeout", str(exc)) from exc
        except httpx.ConnectError as exc:
            raise LLMError("unavailable", str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            # Do not include the response body: it can echo request content.
            raise LLMError("http", f"status {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise LLMError("http", type(exc).__name__) from exc
        data = resp.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("empty", "no candidates") from exc
        if not text:
            raise LLMError("empty", "no content")
        usage = data.get("usageMetadata", {})
        return LLMResult(text, self.provider, self.model, usage.get("promptTokenCount"),
                         usage.get("candidatesTokenCount"), (time.perf_counter() - t0) * 1000)


_LIMIT_HEADERS = ("x-ratelimit-limit-requests", "x-ratelimit-remaining-requests", "x-ratelimit-reset-requests",
                  "x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens",
                  "retry-after")


def rate_limit_headers(headers) -> dict[str, str]:
    """The provider's own rate-limit headers (no other header is kept)."""
    return {k: headers[k] for k in _LIMIT_HEADERS if k in headers}


class OpenAICompatibleClient:
    """Chat-completions client for OpenAI-compatible hosts (used for Groq's free plan).

    Returns JSON text constrained by a JSON schema. The API key is sent only in
    the Authorization header; errors carry a kind and status code, never the
    request or response body. ``last_limits`` keeps the provider's rate-limit
    headers from the latest response, so limits are read, not assumed.
    """

    provider = "groq"

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float, connect_timeout: float,
                 max_tokens: int, response_format: str = "json_schema", transport: httpx.BaseTransport | None = None,
                 reasoning_effort: str = ""):
        self.base_url = base_url.rstrip("/")
        # Reasoning models (gpt-oss) count hidden reasoning against max_tokens; a low
        # effort keeps the JSON plan from being cut off. Empty: the parameter is not sent.
        self.reasoning_effort = reasoning_effort.strip().lower()
        self.model = model
        self.max_tokens = max_tokens
        self.response_format = response_format
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = httpx.Client(timeout=httpx.Timeout(timeout, connect=connect_timeout), transport=transport)
        self.last_limits: dict[str, str] = {}

    def __repr__(self) -> str:  # never shows the key
        return f"OpenAICompatibleClient(base_url={self.base_url!r}, model={self.model!r})"

    def chat_json(self, system: str, user: str, schema: dict, name: str = "query_plan") -> LLMResult:
        t0 = time.perf_counter()
        if self.response_format == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
        else:
            fmt = {"type": "json_object"}
        body = {"model": self.model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": 0, "max_completion_tokens": self.max_tokens, "response_format": fmt}
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        try:
            resp = self._client.post(f"{self.base_url}/chat/completions", headers=self._headers, json=body)
        except httpx.TimeoutException as exc:
            raise LLMError("timeout", type(exc).__name__) from exc
        except httpx.ConnectError as exc:
            raise LLMError("unavailable", type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            raise LLMError("http", type(exc).__name__) from exc
        self.last_limits = rate_limit_headers(resp.headers)
        if resp.status_code == 429:
            err = LLMError("rate_limited", "status 429")
            err.retry_after = _seconds(resp.headers.get("retry-after"))
            raise err
        if resp.status_code >= 500:
            raise LLMError("unavailable", f"status {resp.status_code}")
        if resp.status_code >= 400:
            # Do not include the body or message: they can echo request content. Only the
            # provider's machine code (e.g. json_validate_failed) is kept, if it looks like one.
            raise LLMError("http", f"status {resp.status_code}{_error_code(resp)}")
        try:
            data = resp.json()
            text = (data["choices"][0]["message"].get("content") or "").strip()
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError("empty", "no choices") from exc
        if not text:
            raise LLMError("empty", "no content")
        usage = data.get("usage") or {}
        return LLMResult(text, self.provider, self.model, usage.get("prompt_tokens"),
                         usage.get("completion_tokens"), (time.perf_counter() - t0) * 1000)


def _error_code(resp: httpx.Response) -> str:
    try:
        code = (resp.json().get("error") or {}).get("code")
    except (ValueError, AttributeError):
        return ""
    return f" {code}" if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{1,40}", code) else ""


def _seconds(value: str | None) -> float | None:
    """'2', '0.5', '7.66s', '2m59.56s', '1h2m3s' -> seconds; None when absent or unreadable."""
    if not value:
        return None
    value = value.strip()
    try:
        return float(value)
    except ValueError:
        pass
    import re as _re

    parts = _re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?(?:(\d+(?:\.\d+)?)s)?"
                          r"(?:(\d+(?:\.\d+)?)ms)?", value)
    if not parts or not any(parts.groups()):
        return None
    h, m, s_, ms = (float(g) if g else 0.0 for g in parts.groups())
    return h * 3600 + m * 60 + s_ + ms / 1000


MODES = {"none": "deterministic", "ollama": "local_llm", "gemini": "external_llm"}


def resolve_provider(settings) -> str:
    """The provider that will actually be used: none, ollama or gemini.

    Defaults to none. Unknown values and gemini without a key also give none,
    so a misconfiguration can never cause an unexpected outbound request.
    """
    provider = (settings.LLM_PROVIDER or "none").strip().lower()
    if provider == "auto":
        return "gemini" if settings.GEMINI_API_KEY else "none"
    if provider == "gemini" and not settings.GEMINI_API_KEY:
        logger.warning("LLM_PROVIDER=gemini but GEMINI_API_KEY is empty; using deterministic answers")
        return "none"
    if provider not in MODES:
        logger.warning("Unknown LLM_PROVIDER %r; using deterministic answers", provider)
        return "none"
    return provider


_CLIENTS: dict[tuple, object] = {}


def get_llm_client(settings):
    provider = resolve_provider(settings)
    if provider == "none":
        return None
    key = (provider, settings.GEMINI_MODEL, settings.OLLAMA_MODEL, settings.OLLAMA_BASE_URL,
           settings.LLM_TIMEOUT_SECONDS, settings.LLM_MAX_OUTPUT_TOKENS, settings.LLM_TEMPERATURE)
    if key not in _CLIENTS:
        if provider == "gemini":
            _CLIENTS[key] = GeminiClient(settings.GEMINI_API_KEY, settings.GEMINI_MODEL, settings.LLM_TIMEOUT_SECONDS,
                                         settings.LLM_MAX_OUTPUT_TOKENS, settings.LLM_TEMPERATURE)
        else:
            _CLIENTS[key] = OllamaClient(settings.OLLAMA_BASE_URL, settings.OLLAMA_MODEL, settings.LLM_TIMEOUT_SECONDS,
                                         settings.LLM_MAX_OUTPUT_TOKENS, settings.LLM_TEMPERATURE)
    return _CLIENTS[key]
