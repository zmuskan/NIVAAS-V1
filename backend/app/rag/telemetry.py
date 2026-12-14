"""Per-request tracing and latency aggregation for the NivBot RAG pipeline.

Every chat request produces one ``Trace`` made of timed ``Span`` objects, one
per pipeline stage. Finished traces go to an in-process ring buffer
(``TRACE_STORE``) that backs ``GET /nivbot/metrics``. They can also go to an
optional JSONL file (``RAG_TRACE_FILE``) so benchmark and evaluation runs
leave a reproducible record.

Privacy: the raw question text is NOT stored unless RAG_TRACE_INCLUDE_TEXT is
enabled. By default only a short hash and the length are kept, which is enough
to correlate repeated queries without retaining user content.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

logger = logging.getLogger("nivaas.rag.trace")


@dataclass
class Span:
    name: str
    duration_ms: float
    attrs: dict[str, Any] = field(default_factory=dict)
    start_ms: float | None = None  # offset from the trace start, for timeline exporters


@dataclass
class Trace:
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    started_at: float = field(default_factory=time.time)
    spans: list[Span] = field(default_factory=list)
    attrs: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None
    total_ms: float = 0.0
    _t0: float = field(default_factory=time.perf_counter, repr=False)

    @contextmanager
    def span(self, name: str, **attrs: Any) -> Iterator[dict[str, Any]]:
        """Time a block. The yielded dict can be filled with extra attributes."""
        bag: dict[str, Any] = dict(attrs)
        start = time.perf_counter()
        offset = (start - self._t0) * 1000.0
        try:
            yield bag
        except Exception as exc:  # recorded, then re-raised
            bag["error"] = type(exc).__name__
            raise
        finally:
            self.spans.append(
                Span(name, (time.perf_counter() - start) * 1000.0, bag, offset)
            )

    def stage_ms(self, name: str) -> float:
        return sum(s.duration_ms for s in self.spans if s.name == name)

    def finish(self) -> "Trace":
        self.total_ms = (time.perf_counter() - self._t0) * 1000.0
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "started_at": self.started_at,
            "status": self.status,
            "error": self.error,
            "total_ms": round(self.total_ms, 3),
            "attrs": self.attrs,
            "spans": [
                {"name": s.name, "ms": round(s.duration_ms, 3),
                 **({"start_ms": round(s.start_ms, 3)} if s.start_ms is not None else {}), **s.attrs}
                for s in self.spans
            ],
        }


def query_fingerprint(text: str) -> dict[str, Any]:
    digest = hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()
    return {"query_sha256_12": digest[:12], "query_chars": len(text)}


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile (same definition as numpy's default)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


def summarise_durations(values: list[float]) -> dict[str, float]:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "avg_ms": round(sum(values) / len(values), 3),
        "p50_ms": round(percentile(values, 50), 3),
        "p95_ms": round(percentile(values, 95), 3),
        "max_ms": round(max(values), 3),
    }


def summarise_traces(traces: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate a list of ``Trace.to_dict()`` records.

    Shared by the live /nivbot/metrics endpoint and the offline benchmark so
    both report numbers computed the same way.
    """
    stages: dict[str, list[float]] = {}
    totals: list[float] = []
    retrieval: list[float] = []
    generation: list[float] = []
    prompt_tokens = completion_tokens = 0
    models: dict[str, int] = {}
    counters = {
        "requests": len(traces),
        "failed": 0,
        "retrieval_failures": 0,
        "llm_calls": 0,
        "llm_timeouts": 0,
        "llm_errors": 0,
        "validation_failures": 0,
        "fallback_answers": 0,
    }

    for t in traces:
        totals.append(t["total_ms"])
        if t["status"] != "ok":
            counters["failed"] += 1
        attrs = t.get("attrs", {})
        if attrs.get("retrieval_failed"):
            counters["retrieval_failures"] += 1
        if attrs.get("fallback_reason"):
            counters["fallback_answers"] += 1
        retrieval_ms = 0.0
        generation_ms = 0.0
        per_trace: dict[str, float] = {}
        for span in t["spans"]:  # a stage may be split into several spans
            per_trace[span["name"]] = per_trace.get(span["name"], 0.0) + span["ms"]
        for name, ms in per_trace.items():
            stages.setdefault(name, []).append(ms)
        # Wall-clock retrieval time (sub-stages may run in parallel).
        retrieval_ms = per_trace.get(
            "retrieval", sum(v for k, v in per_trace.items() if k.startswith("retrieval."))
        )
        for span in t["spans"]:
            if span["name"] == "generation":
                generation_ms += span["ms"]
                if span.get("provider") not in (None, "deterministic"):
                    counters["llm_calls"] += 1
                if span.get("llm_error") == "timeout":
                    counters["llm_timeouts"] += 1
                elif span.get("llm_error"):
                    counters["llm_errors"] += 1
                prompt_tokens += int(span.get("prompt_tokens") or 0)
                completion_tokens += int(span.get("completion_tokens") or 0)
                model = span.get("model")
                if model:
                    models[model] = models.get(model, 0) + 1
            if span["name"] == "validation" and span.get("passed") is False:
                counters["validation_failures"] += 1
        retrieval.append(retrieval_ms)
        generation.append(generation_ms)

    llm_calls = counters["llm_calls"]
    return {
        "counters": counters,
        "rates": {
            "failure_rate": _rate(counters["failed"], len(traces)),
            "retrieval_failure_rate": _rate(counters["retrieval_failures"], len(traces)),
            "llm_timeout_rate": _rate(counters["llm_timeouts"], llm_calls),
            "validation_failure_rate": _rate(counters["validation_failures"], llm_calls),
        },
        "end_to_end": summarise_durations(totals),
        "retrieval_total": summarise_durations(retrieval),
        "generation_total": summarise_durations(generation),
        "stages": {
            name: summarise_durations(vals) for name, vals in sorted(stages.items())
        },
        "tokens": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "avg_prompt_per_llm_call": round(prompt_tokens / llm_calls, 1) if llm_calls else 0,
            "avg_completion_per_llm_call": round(completion_tokens / llm_calls, 1) if llm_calls else 0,
        },
        "models": models,
    }


def _rate(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


class TraceStore:
    """Thread-safe ring buffer of recent traces plus an optional JSONL sink."""

    def __init__(self, maxlen: int = 2000):
        self._traces: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._file_lock = threading.Lock()
        self.exporter = None  # optional, e.g. langfuse.LangfuseExporter; must not block

    def record(self, trace: Trace, sink_path: str = "") -> None:
        record = trace.to_dict()
        with self._lock:
            self._traces.append(record)
        logger.info(
            "nivbot_trace %s",
            json.dumps(
                {
                    "trace_id": record["trace_id"],
                    "status": record["status"],
                    "total_ms": record["total_ms"],
                    "intent": record["attrs"].get("intent"),
                    "provider": record["attrs"].get("provider"),
                    "fallback_reason": record["attrs"].get("fallback_reason"),
                },
                default=str,
            ),
        )
        if self.exporter is not None:
            self.exporter.submit(record)
        if sink_path:
            try:
                with self._file_lock, open(sink_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, default=str) + "\n")
            except OSError:
                logger.exception("Could not write trace sink %s", sink_path)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._traces)

    def clear(self) -> None:
        with self._lock:
            self._traces.clear()


TRACE_STORE = TraceStore()
