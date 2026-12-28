"""Optional export of NivBot traces to Langfuse.

Enabled only when LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY
are all set; otherwise nothing here runs. It exports the same trace records
the JSONL sink and /nivbot/metrics use, so there is one source of truth and
Langfuse is only a viewer.

Mapping (Langfuse public ingestion API, POST /api/public/ingestion):

* one ``trace-create`` per chat request: intent, provider, fallback reason,
  grounded flag, query hash and length (question text only when
  RAG_TRACE_INCLUDE_TEXT is true),
* one ``span-create`` per pipeline stage, with the stage attributes
  (evidence counts, validation result and issues, cache hits),
* one ``generation-create`` for the LLM call, with model, prompt version,
  response format and token usage.

Export runs on a daemon thread with a bounded queue. A slow or failing
Langfuse never delays or fails a chat request: events are dropped and a
warning without request content is logged.
"""

from __future__ import annotations

import logging
import queue
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_QUEUE_MAX = 500
_BATCH_MAX = 50


def _iso(epoch_s: float, offset_ms: float = 0.0) -> str:
    return (datetime.fromtimestamp(epoch_s, tz=timezone.utc) + timedelta(milliseconds=offset_ms)).isoformat()


def to_events(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Langfuse ingestion events for one ``Trace.to_dict()`` record."""
    tid, t0, attrs = record["trace_id"], record["started_at"], record.get("attrs", {})
    trace_meta = {k: v for k, v in attrs.items() if k != "parsed"} | {"total_ms": record["total_ms"]}
    events = [{
        "id": f"{tid}-trace", "type": "trace-create", "timestamp": _iso(t0),
        "body": {"id": tid, "name": "nivbot.chat", "timestamp": _iso(t0),
                 "input": attrs.get("query"),  # present only with RAG_TRACE_INCLUDE_TEXT
                 "metadata": trace_meta, "tags": [t for t in (attrs.get("intent"), attrs.get("provider")) if t]},
    }]
    for i, span in enumerate(record.get("spans", [])):
        start = span.get("start_ms") or 0.0
        meta = {k: v for k, v in span.items() if k not in ("name", "ms", "start_ms")}
        body = {"id": f"{tid}-{i}", "traceId": tid, "name": span["name"],
                "startTime": _iso(t0, start), "endTime": _iso(t0, start + span["ms"]), "metadata": meta}
        if span.get("error") or span.get("llm_error"):
            body["level"] = "ERROR"
            body["statusMessage"] = str(span.get("error") or span.get("llm_error"))
        kind = "span-create"
        if span["name"] == "generation" and span.get("provider") not in (None, "deterministic"):
            kind = "generation-create"
            body["model"] = span.get("model")
            body["usage"] = {"input": span.get("prompt_tokens"), "output": span.get("completion_tokens"),
                             "unit": "TOKENS"}
        elif span["name"] == "query_planning" and span.get("planner_called"):
            kind = "generation-create"
            body["model"] = span.get("planner_model")
            body["usage"] = {"input": span.get("planner_prompt_tokens"),
                             "output": span.get("planner_completion_tokens"), "unit": "TOKENS"}
        events.append({"id": f"{tid}-{i}-ev", "type": kind, "timestamp": _iso(t0, start), "body": body})
    return events


class LangfuseExporter:
    def __init__(self, host: str, public_key: str, secret_key: str, timeout: float = 5.0,
                 transport: httpx.BaseTransport | None = None, start_thread: bool = True):
        self._client = httpx.Client(base_url=host.rstrip("/"), auth=(public_key, secret_key),
                                    timeout=timeout, transport=transport)
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=_QUEUE_MAX)
        self.dropped = 0
        if start_thread:
            threading.Thread(target=self._run, name="langfuse-export", daemon=True).start()

    def submit(self, record: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(record)
        except queue.Full:
            self.dropped += 1

    def flush(self) -> None:
        """Send everything queued now (used by tests and at shutdown)."""
        batch = []
        while not self._queue.empty() and len(batch) < _BATCH_MAX:
            batch.append(self._queue.get_nowait())
        if batch:
            self._send(batch)

    def _run(self) -> None:
        while True:
            batch = [self._queue.get()]
            while len(batch) < _BATCH_MAX:
                try:
                    batch.append(self._queue.get(timeout=0.5))
                except queue.Empty:
                    break
            self._send(batch)

    def _send(self, records: list[dict[str, Any]]) -> None:
        events = [e for r in records for e in to_events(r)]
        try:
            resp = self._client.post("/api/public/ingestion", json={"batch": events})
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            # No response body: it can echo request content.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            logger.warning("Langfuse export failed (%s%s); %d traces dropped", type(exc).__name__,
                           f" {status}" if status else "", len(records))
            self.dropped += len(records)


def configure(settings, store) -> LangfuseExporter | None:
    """Attach an exporter to the trace store when Langfuse is fully configured."""
    if store.exporter is not None:
        return store.exporter
    host, pk, sk = settings.LANGFUSE_HOST, settings.LANGFUSE_PUBLIC_KEY, settings.LANGFUSE_SECRET_KEY
    if not (host and pk and sk):
        return None
    store.exporter = LangfuseExporter(host, pk, sk)
    logger.info("Langfuse trace export enabled (%s)", host)
    return store.exporter
