from __future__ import annotations

import logging
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from backend.app.config import settings
from backend.app.rag.knowledge import get_knowledge_base
from backend.app.rag.planner import get_planner
from backend.app.rag.llm import MODES, resolve_provider
from backend.app.rag.nlu import Turn
from backend.app.rag.pipeline import ChatInput, RetrievalUnavailable, get_pipeline
from backend.app.rag.presentation import present
from backend.app.rag.security import SlidingWindowRateLimiter
from backend.app.rag.telemetry import TRACE_STORE, summarise_traces
from backend.app.schemas.nivbot import NivBotRequest, NivBotResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/nivbot", tags=["NivBot"])

_limiter = SlidingWindowRateLimiter(settings.NIVBOT_RATE_LIMIT_PER_MINUTE)


def _client_key(request: Request) -> str:
    if settings.NIVBOT_TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            # The last hop is appended by the trusted proxy; earlier hops are client-controlled.
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


@router.post("/chat", response_model=NivBotResponse)
async def chat(payload: NivBotRequest, request: Request) -> NivBotResponse:
    allowed, retry_after = _limiter.allow(_client_key(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many questions in a short time. Please wait a moment.",
            headers={"Retry-After": str(int(retry_after) + 1)},
        )

    state = Turn(**payload.state.model_dump()) if payload.state else None
    inp = ChatInput(
        question=payload.question,
        locality_name=payload.locality_name,
        mode=payload.mode,
        compare_names=payload.compare_names,
        state=state,
    )
    try:
        # The pipeline does blocking DB and HTTP I/O, so keep it off the event loop.
        out = await run_in_threadpool(get_pipeline().run, inp)
    except RetrievalUnavailable:
        raise HTTPException(
            status_code=503,
            detail="NivBot can't reach the NIVAAS database right now. Please try again shortly.",
        )
    except Exception:
        logger.exception("NivBot request failed")
        raise HTTPException(status_code=500, detail="NivBot hit an unexpected error.")

    data = asdict(out)
    data.pop("llm_draft", None)
    data.pop("draft_validation", None)
    data.pop("planner", None)  # trace/evaluation only; not part of the API contract
    data["state"] = asdict(out.state)
    # Additive (v3): the validated answer reformatted for display (summary, <= 4 bullets, note).
    data["presentation"] = present(out.answer)
    return NivBotResponse(**data)


@router.get("/metrics")
def metrics():
    """Aggregated latency/quality counters over this process's recent requests.

    Contains no query text or user data.
    """
    traces = TRACE_STORE.snapshot()
    return {
        "window_requests": len(traces),
        "provider": resolve_provider(settings),
        # Query planner: mode, own daily cap, circuit state and the provider's
        # last rate-limit headers (no key, no question text).
        "planner": planner.status() if (planner := get_planner(settings)) else {"mode": "off"},
        **summarise_traces(traces),
    }


@router.get("/status")
def status():
    provider = resolve_provider(settings)
    return {
        # deterministic (no LLM) | local_llm (Ollama) | external_llm (Gemini)
        "mode": MODES[provider],
        "provider": provider,
        "model": settings.GEMINI_MODEL if provider == "gemini" else settings.OLLAMA_MODEL if provider == "ollama" else None,
        "knowledge_retriever": settings.RAG_KNOWLEDGE_RETRIEVER,
        "knowledge_chunks": len(get_knowledge_base().chunks),
        "knowledge_version": get_knowledge_base().version,
        "context_format": settings.RAG_CONTEXT_FORMAT,
        "rate_limit_per_minute": settings.NIVBOT_RATE_LIMIT_PER_MINUTE,
    }
