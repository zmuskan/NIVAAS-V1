from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
# backend/.env (git-ignored, like the root .env) holds backend-only secrets such
# as GROQ_API_KEY. Later files win; real environment variables beat both, and a
# missing file is skipped, so hosted deployments are unaffected.
BACKEND_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ENV_FILE, BACKEND_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "NIVAAS"
    ENVIRONMENT: str = "development"

    DATABASE_URL: str = Field(...)
    GEMINI_API_KEY: str = ""

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    LOG_LEVEL: str = "INFO"

    # -------------------------------------------------
    # NivBot RAG pipeline (see docs/05_RAG_ARCHITECTURE.md)
    # -------------------------------------------------

    # none   -> deterministic, evidence-only answer composer (default; no LLM,
    #           no API key, no outbound request)
    # ollama -> local Ollama server (OLLAMA_BASE_URL / OLLAMA_MODEL)
    # gemini -> Google Gemini REST API (needs GEMINI_API_KEY)
    # auto   -> gemini when GEMINI_API_KEY is set, otherwise none
    # An external provider is only ever called when chosen here explicitly:
    # a GEMINI_API_KEY on its own changes nothing.
    LLM_PROVIDER: str = "none"
    GEMINI_MODEL: str = "gemini-2.5-flash"
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3.2"
    LLM_TIMEOUT_SECONDS: float = 25.0
    LLM_MAX_OUTPUT_TOKENS: int = 350
    LLM_TEMPERATURE: float = 0.1

    # -------------------------------------------------
    # Query planner (Phase D; docs/PLANNER.md). The LLM only interprets the
    # question into a validated QueryPlan; retrieval, ranking and answers stay
    # deterministic. off (default) | shadow (call + log, never used) | assist.
    # Provider: Groq free plan via its OpenAI-compatible API. Without
    # GROQ_API_KEY the planner never makes a request.
    # -------------------------------------------------
    NIVBOT_PLANNER_MODE: str = "off"
    GROQ_API_KEY: str = ""
    PLANNER_BASE_URL: str = "https://api.groq.com/openai/v1"
    PLANNER_MODEL: str = "openai/gpt-oss-20b"
    # json_schema (strict, constrained decoding) | json_object (for models without strict support)
    PLANNER_RESPONSE_FORMAT: str = "json_schema"
    PLANNER_TIMEOUT_SECONDS: float = 6.0
    PLANNER_CONNECT_TIMEOUT_SECONDS: float = 3.0
    PLANNER_MAX_RETRIES: int = 1          # only on timeout, 429, 5xx or connection failure
    PLANNER_MAX_TOKENS: int = 400
    # Sent as reasoning_effort (low | medium | high) for reasoning models such as
    # gpt-oss, whose hidden reasoning counts against PLANNER_MAX_TOKENS. Empty: not sent.
    PLANNER_REASONING_EFFORT: str = "low"
    PLANNER_BREAKER_FAILURES: int = 3     # consecutive failures that open the circuit
    PLANNER_BREAKER_COOLDOWN_SECONDS: float = 60.0
    # This app's own daily cap (UTC day), applied in addition to whatever limits
    # the provider reports in its rate-limit headers.
    PLANNER_MAX_CALLS_PER_DAY: int = 50
    # Exact-match cache of validated plans (same prompt, model and schema). Saves free-tier
    # quota on repeated questions; plans are still re-validated against the current state.
    PLANNER_CACHE_TTL_SECONDS: float = 3600.0   # 0 disables the cache
    PLANNER_CACHE_MAX_ENTRIES: int = 256

    # Prompt context serialisation: compact (line format) | json
    RAG_CONTEXT_FORMAT: str = "compact"
    # json -> sentences with evidence ids, schema-constrained (default)
    # text -> free text with inline [E#] citations
    RAG_RESPONSE_FORMAT: str = "json"

    # Methodology knowledge retrieval: bm25 | hybrid (bm25 + Ollama embeddings)
    RAG_KNOWLEDGE_RETRIEVER: str = "bm25"
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"

    # Locality-name gazetteer cache (names only; feature values are never cached)
    RAG_GAZETTEER_TTL_SECONDS: int = 600

    NIVBOT_MAX_QUESTION_CHARS: int = 500
    NIVBOT_MAX_BODY_BYTES: int = 16_384
    NIVBOT_RATE_LIMIT_PER_MINUTE: int = 30
    # Only enable behind a proxy that appends the client IP (e.g. Render).
    NIVBOT_TRUST_PROXY_HEADERS: bool = False

    # Optional JSONL trace sink; empty disables. Query text is excluded
    # unless RAG_TRACE_INCLUDE_TEXT is true.
    RAG_TRACE_FILE: str = ""
    RAG_TRACE_INCLUDE_TEXT: bool = False
    # Optional Langfuse export of the same traces (all three must be set).
    LANGFUSE_HOST: str = ""
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""

    # -------------------------------------------------
    # Work/study destination search (backend/app/services/places.py)
    # The local catalogue (localities, anchors, landmarks, named OSM places) is
    # always on. The OpenStreetMap Nominatim fallback is called only when a user
    # submits a search the catalogue cannot answer, never per keystroke, and
    # follows the Nominatim usage policy: an identifying User-Agent, at most one
    # request per second for the whole process, results cached. "off" disables it.
    # -------------------------------------------------
    GEOCODER_PROVIDER: str = "nominatim"   # nominatim | off
    NOMINATIM_BASE_URL: str = "https://nominatim.openstreetmap.org"
    NOMINATIM_USER_AGENT: str = "NIVAAS/1.0 (Bengaluru neighbourhood discovery)"
    NOMINATIM_MIN_INTERVAL_SECONDS: float = 1.0
    NOMINATIM_TIMEOUT_SECONDS: float = 6.0
    NOMINATIM_CACHE_TTL_SECONDS: float = 86_400.0
    NOMINATIM_CACHE_MAX_ENTRIES: int = 1_000
    GEOCODE_RATE_LIMIT_PER_MINUTE: int = 10   # per client, on top of the 1 req/s global limit

    CORS_ORIGINS: list[str] = [
    "http://localhost:8080",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",

    "https://nivaas-nivaas1.vercel.app",
    "https://nivaas-frontend.vercel.app",
]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
