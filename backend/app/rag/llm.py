"""LLM provider clients (REST over httpx, no vendor SDKs).

Both clients return text plus token usage, and raise ``LLMError`` with a
``kind`` of timeout, http, unavailable or empty. The pipeline catches that
and falls back to the deterministic composer, so an LLM outage degrades
answer fluency, never correctness.
"""

from __future__ import annotations

import logging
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
