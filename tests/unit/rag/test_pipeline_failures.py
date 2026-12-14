from contextlib import contextmanager

import psycopg
import pytest


def test_database_outage_raises_retrieval_unavailable_and_api_returns_503(monkeypatch):
    from backend.app.config import Settings
    from backend.app.rag import pipeline as P

    @contextmanager
    def broken_connection():
        raise psycopg.OperationalError("connection refused")
        yield  # pragma: no cover

    p = P.NivBotPipeline(Settings(LLM_PROVIDER="none"), connection_factory=broken_connection, record_traces=False)
    with pytest.raises(P.RetrievalUnavailable):
        p.run(P.ChatInput("Compare HSR Layout and Koramangala"))

    from fastapi.testclient import TestClient

    from backend.app.api import nivbot as api
    from backend.app.main import app

    monkeypatch.setattr(api, "get_pipeline", lambda: p)
    client = TestClient(app)  # no lifespan: the pool is never opened
    r = client.post("/nivbot/chat", json={"question": "Compare HSR Layout and Koramangala"})
    assert r.status_code == 503 and "database" in r.json()["detail"]


def test_rate_limit_returns_429(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.api import nivbot as api
    from backend.app.main import app
    from backend.app.rag.security import SlidingWindowRateLimiter

    monkeypatch.setattr(api, "_limiter", SlidingWindowRateLimiter(limit=0 + 1))
    monkeypatch.setattr(api, "get_pipeline", lambda: (_ for _ in ()).throw(RuntimeError("not reached")))
    client = TestClient(app)
    client.post("/nivbot/chat", json={"question": "hi"})  # consumes the single slot
    r = client.post("/nivbot/chat", json={"question": "hi"})
    assert r.status_code == 429 and "Retry-After" in r.headers
