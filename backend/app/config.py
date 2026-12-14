from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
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
