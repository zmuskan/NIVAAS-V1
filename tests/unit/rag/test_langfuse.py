import json

import httpx

from backend.app.rag.langfuse import LangfuseExporter, to_events
from backend.app.rag.telemetry import Trace


def _record():
    t = Trace()
    t.attrs.update({"intent": "comparison", "provider": "ollama", "query_sha256_12": "abc", "query_chars": 30})
    with t.span("retrieval") as sp:
        sp["rows"] = 4
    with t.span("generation") as sp:
        sp.update(provider="ollama", model="qwen2.5:7b", prompt_tokens=900, completion_tokens=120,
                  prompt_version="v")
    with t.span("validation") as sp:
        sp.update(passed=False, issues=["numbers not in evidence"])
    return t.finish().to_dict()


def test_events_map_stages_and_generation_without_question_text():
    events = to_events(_record())
    kinds = [e["type"] for e in events]
    assert kinds == ["trace-create", "span-create", "generation-create", "span-create"]
    gen = events[2]["body"]
    assert gen["model"] == "qwen2.5:7b" and gen["usage"]["input"] == 900
    assert events[3]["body"]["metadata"]["issues"] == ["numbers not in evidence"]
    assert events[0]["body"]["input"] is None  # text is not exported unless RAG_TRACE_INCLUDE_TEXT
    assert events[1]["body"]["startTime"] <= events[1]["body"]["endTime"]


def test_exporter_posts_batch_with_basic_auth_and_survives_failure():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return httpx.Response(500 if len(seen) > 1 else 207, json={})

    exp = LangfuseExporter("https://lf.example", "pk", "sk", transport=httpx.MockTransport(handler),
                           start_thread=False)
    exp.submit(_record())
    exp.flush()
    assert seen[0].url.path == "/api/public/ingestion"
    assert seen[0].headers["authorization"].startswith("Basic ")
    assert len(json.loads(seen[0].content)["batch"]) == 4
    exp.submit(_record())
    exp.flush()  # a failed export is dropped, never raised
    assert exp.dropped == 1


def test_disabled_without_credentials():
    from backend.app.config import Settings
    from backend.app.rag import langfuse
    from backend.app.rag.telemetry import TraceStore

    store = TraceStore()
    assert langfuse.configure(Settings(LANGFUSE_HOST="https://lf.example"), store) is None
    assert store.exporter is None
