"""Acceptance tests for zero-cost operation (no LLM, no API key, no outbound call).

NIVAAS has three answer modes (docs/05_RAG_ARCHITECTURE.md):

* deterministic (LLM_PROVIDER=none, the default): SQL + BM25 retrieval and
  the evidence-only composer;
* local_llm (LLM_PROVIDER=ollama): optional, falls back to deterministic;
* external_llm (LLM_PROVIDER=gemini or auto): optional, explicit opt-in only.

These tests prove the default needs nothing but PostgreSQL. They run against
the live database and skip when it is unreachable. Expected values are read
from the database, never hardcoded.
"""

from __future__ import annotations

import re
import socket

import httpx
import pytest

psycopg = pytest.importorskip("psycopg")

from backend.app.config import Settings  # noqa: E402
from backend.app.rag.llm import resolve_provider  # noqa: E402
from backend.app.rag.pipeline import ChatInput, NivBotPipeline  # noqa: E402

KEY_VARS = ("GEMINI_API_KEY", "LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")

# One question per kind of query NivBot supports deterministically.
QUESTIONS = [
    "Tell me about Indiranagar",
    "Compare Whitefield and Electronic City",
    "Which has better metro access, HSR Layout or BTM Layout?",
    "How many hospitals and schools are near Jayanagar?",
    "Compare grocery stores and restaurants in Koramangala and Indiranagar",
    "Which localities have the most parks?",
    "Is there a gym near Marathahalli?",
    "Which is the cheapest locality?",
    "Can I afford Koramangala on 20000 a month?",
    "Recommend a locality for a student with budget 15000 working in Electronic City",
    "Why is HSR Layout ranked above Btm Layout?",
    "How is the NIVAAS score calculated?",
    "Which localities have no listings?",
    "Is Whitefield safe?",
    "What is the weather today?",
]


@pytest.fixture(scope="module")
def db():
    from backend.app.config import settings

    try:
        conn = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    from backend.app.database import close_pool, init_pool

    init_pool()
    yield conn
    conn.close()
    close_pool()


@pytest.fixture
def no_keys(monkeypatch):
    """Remove every provider and tracing credential and the provider choice itself."""
    for var in KEY_VARS + ("LLM_PROVIDER",):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def no_network(monkeypatch):
    """Fail any HTTP request and any non-loopback Python socket; record attempts.

    PostgreSQL traffic goes through libpq (C), not Python sockets, so the
    database keeps working. FastAPI's TestClient uses an in-process
    transport, so API tests keep working too.
    """
    attempts: list[str] = []

    def refuse_http(self, request, *a, **kw):
        attempts.append(str(request.url))
        raise httpx.ConnectError("network disabled in zero-cost test", request=request)

    async def refuse_http_async(self, request, *a, **kw):
        attempts.append(str(request.url))
        raise httpx.ConnectError("network disabled in zero-cost test", request=request)

    real_connect = socket.socket.connect

    def refuse_socket(self, address):
        # asyncio's event loop on Windows connects a loopback socket pair to
        # itself; that is not network access. Every HTTP request, loopback
        # included (where Ollama listens), is refused by the httpx guard above.
        host = address[0] if isinstance(address, tuple) else ""
        if host in ("127.0.0.1", "::1"):
            return real_connect(self, address)
        attempts.append(repr(address))
        raise OSError("network disabled in zero-cost test")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse_http)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_http_async)
    monkeypatch.setattr(socket.socket, "connect", refuse_socket)
    yield attempts
    monkeypatch.setattr(socket.socket, "connect", real_connect)


def default_settings(db_url: str) -> Settings:
    # _env_file=None: only the process environment (with keys removed) counts.
    return Settings(_env_file=None, DATABASE_URL=db_url)


def cited_ids(answer: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\[((?:E|K)\d+)\]", answer)))


# --------------------------------------------------------------------------
# 1, 4. The default configuration is deterministic and needs no credentials
# --------------------------------------------------------------------------

def test_default_configuration_is_deterministic_without_any_key(no_keys):
    from backend.app.config import settings as live

    s = default_settings(live.DATABASE_URL)
    assert s.LLM_PROVIDER == "none"
    assert all(getattr(s, v) == "" for v in KEY_VARS)
    assert resolve_provider(s) == "none"


@pytest.mark.parametrize("value", ["none", "", "NONE", "unknown-provider", "gemini", "auto"])
def test_no_external_provider_without_explicit_choice_and_key(no_keys, value):
    """gemini/auto without a key, and unknown values, all resolve to deterministic."""
    from backend.app.config import settings as live

    s = Settings(_env_file=None, DATABASE_URL=live.DATABASE_URL, LLM_PROVIDER=value)
    assert resolve_provider(s) == "none"


def test_an_api_key_alone_does_not_enable_an_external_provider(no_keys):
    from backend.app.config import settings as live

    s = Settings(_env_file=None, DATABASE_URL=live.DATABASE_URL, GEMINI_API_KEY="present-but-not-chosen")
    assert resolve_provider(s) == "none"


# --------------------------------------------------------------------------
# 2, 5, 6. Answers without any outbound request, grounded and correctly cited
# --------------------------------------------------------------------------

def test_every_supported_query_works_with_the_network_disabled(db, no_keys, no_network):
    from backend.app.config import settings as live

    pipeline = NivBotPipeline(default_settings(live.DATABASE_URL), record_traces=True)
    assert pipeline.llm is None and pipeline.provider == "none"
    for q in QUESTIONS:
        out = pipeline.run(ChatInput(q))
        assert out.provider == "deterministic", q
        assert out.fallback_reason is None, q
        assert out.grounded, (q, out.validation["issues"])
        assert out.answer.strip(), q
    assert no_network == [], f"outbound requests attempted: {no_network}"


def test_citations_resolve_to_evidence_and_match_the_database(db, no_keys, no_network):
    from backend.app.config import settings as live

    pipeline = NivBotPipeline(default_settings(live.DATABASE_URL), record_traces=False)
    checked = 0
    for q in QUESTIONS:
        out = pipeline.run(ChatInput(q))
        by_id = {e["id"]: e for e in out.evidence}
        ids = cited_ids(out.answer)
        # Every citation in the text points at retrieved evidence, and the
        # citations list is exactly the cited items.
        assert all(i in by_id for i in ids), (q, ids)
        assert [c["id"] for c in out.citations] == ids, q
        # Stored feature values cited in the answer equal the feature store.
        for c in out.citations:
            if c["kind"] != "feature" or c["value"] is None or not c["locality"]:
                continue
            if not c["source"].startswith("feature_store.locality_feature"):
                continue
            row = db.execute(
                """SELECT f.feature_value FROM feature_store.locality_feature f
                   JOIN core.locality l USING (locality_id)
                   WHERE l.name = %s AND f.feature_name = %s""",
                (c["locality"], c["field"]),
            ).fetchone()
            if row is None:
                continue  # derived on the fly (e.g. rank), checked by the validator
            assert c["value"] == pytest.approx(row[0], abs=0.01), (q, c)
            checked += 1
    assert checked >= 20  # the check really ran on a meaningful number of values
    assert no_network == []


def test_api_answers_in_deterministic_mode_with_the_network_disabled(db, no_network):
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as client:
        status = client.get("/nivbot/status").json()
        assert status["mode"] == "deterministic" and status["provider"] == "none"
        r = client.post("/nivbot/chat", json={"question": "Compare HSR Layout and Koramangala"})
        assert r.status_code == 200
        body = r.json()
        assert body["provider"] == "deterministic" and body["grounded"] and body["citations"]
    assert no_network == []
    # The app's shutdown hook closed the shared pool; reopen it for later tests.
    from backend.app.database import init_pool

    init_pool()


# --------------------------------------------------------------------------
# 3. Ollama configured but not running
# --------------------------------------------------------------------------

def test_ollama_stopped_falls_back_to_grounded_deterministic_answers(db, no_keys):
    from backend.app.config import settings as live

    # Port 9 (discard) is closed on a normal machine: the same connection
    # refusal as an Ollama server that is not running.
    s = Settings(_env_file=None, DATABASE_URL=live.DATABASE_URL, LLM_PROVIDER="ollama",
                 OLLAMA_BASE_URL="http://127.0.0.1:9", LLM_TIMEOUT_SECONDS=2)
    pipeline = NivBotPipeline(s, record_traces=False)
    assert pipeline.provider == "ollama"
    for q in ("Compare HSR Layout and Koramangala", "Which is the cheapest locality?"):
        out = pipeline.run(ChatInput(q))
        assert out.provider == "deterministic"
        assert out.fallback_reason == "llm_unavailable"
        assert out.grounded and out.citations


# --------------------------------------------------------------------------
# 7. Follow-up conversations
# --------------------------------------------------------------------------

def test_multi_turn_follow_ups_resolve_without_an_llm(db, no_keys, no_network):
    from backend.app.config import settings as live

    pipeline = NivBotPipeline(default_settings(live.DATABASE_URL), record_traces=False)
    a = pipeline.run(ChatInput("Compare HSR Layout and Koramangala"))
    b = pipeline.run(ChatInput("what about parks?", state=a.state))
    assert b.is_followup and b.localities == ["Hsr Layout", "Koramangala"]
    assert any(e["topic"] == "parks" for e in b.citations) and b.grounded
    c = pipeline.run(ChatInput("which one is cheaper?", state=b.state))
    assert c.localities == ["Hsr Layout", "Koramangala"] and c.grounded

    r1 = pipeline.run(ChatInput("Recommend a locality for a student with budget 15000 working in Electronic City"))
    first = r1.state.ranked[0]
    r2 = pipeline.run(ChatInput("why is the first one ranked top?", state=r1.state))
    # The follow-up explains the personalised match score of the engine's
    # first result, and keeps it apart from the stored NIVAAS score.
    assert r2.localities == [first] and r2.grounded
    assert any(c["field"] == "engine_breakdown" for c in r2.citations)
    assert "match score" in r2.answer and "stored NIVAAS score" in r2.answer
    r3 = pipeline.run(ChatInput("what about for a family?", state=r2.state))
    assert r3.intent == "recommendation" and r3.grounded
    # The work area carried over from the first turn: in the state and in the engine inputs it ranked with.
    # (Formerly checked through the legacy "Near Work" tag, which NivBot no longer repeats.)
    assert (r3.state.work_area or "").lower().startswith("electronic")
    inputs = next(c for c in r3.citations if c["field"] == "engine_inputs")
    assert "electronic city" in inputs["display"].lower()
    assert any(c["field"] == "engine_rank" and c["locality"] in ("Electronics City", "Electronic City Phase 1")
               for c in r3.citations)
    assert no_network == []


# --------------------------------------------------------------------------
# 8. Unsupported and unanswerable questions
# --------------------------------------------------------------------------

@pytest.mark.parametrize("question, expected", [
    ("Is Whitefield safe?", "don't have"),
    ("How is the water supply in Hebbal?", "don't have"),
    ("What is the weather today?", "I can only answer questions about Bengaluru rental localities"),
    ("Tell me about Atlantis", 'locality called "Atlantis"'),
    ("which is better", "Which localities do you mean?"),
])
def test_unsupported_questions_are_explained_not_answered(db, no_keys, no_network, question, expected):
    from backend.app.config import settings as live

    pipeline = NivBotPipeline(default_settings(live.DATABASE_URL), record_traces=False)
    out = pipeline.run(ChatInput(question))
    assert expected in out.answer
    assert out.grounded
    # Nothing is asserted about the topic: no feature or engine evidence is cited.
    assert not any(c["kind"] in ("feature", "engine") for c in out.citations)
    assert no_network == []
