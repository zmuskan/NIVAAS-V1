"""NivBot latency benchmark.

Runs representative questions under fixed conditions (warm-up runs, fixed
iteration count, same database, same process) and reports per-stage latency
(avg/p50/p95), retrieval vs generation time, token usage, failures and
timeouts. Percentiles are computed by ``telemetry.summarise_traces``, the same
code behind ``GET /nivbot/metrics``.

Comparisons with a valid baseline:

* legacy   : the previous hardcoded NivBot (git b65e471) vs the RAG pipeline in
             deterministic mode, on the questions the legacy bot could answer
* gazetteer: locality-name cache on vs off (query understanding latency)
* batching : one batched profile query vs one query per locality
* context  : compact vs JSON evidence serialisation (prompt tokens and LLM
             latency, --provider ollama only)

Usage:
    python -m eval.benchmark --provider none --iterations 20
    python -m eval.benchmark --provider ollama --iterations 3
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.conftest import ENV_FILE  # noqa: E402,F401  (loads DATABASE_URL)

from backend.app.config import Settings  # noqa: E402
from backend.app.database import close_pool, get_connection, init_pool  # noqa: E402
from backend.app.rag.gazetteer import GAZETTEER_CACHE  # noqa: E402
from backend.app.rag.pipeline import ChatInput, NivBotPipeline  # noqa: E402
from backend.app.rag.repository import RagRepository  # noqa: E402
from backend.app.rag.telemetry import TRACE_STORE, percentile, summarise_durations, summarise_traces  # noqa: E402

RESULTS = ROOT / "eval" / "results"

QUESTIONS = [
    "What is the average rent in HSR Layout?",
    "Compare HSR Layout and Koramangala.",
    "Which Bangalore locality is suitable for someone with a limited rental budget?",
    "I work in Whitefield, suggest areas under 25k for a family",
    "Which localities have better metro accessibility?",
    "Why is HSR Layout ranked higher than Koramangala?",
    "cheapest localities",
    "How is the final score calculated?",
    "Explain the strengths and weaknesses of Btm Layout",
    "Compare Indiranagar, Bellandur and Hebbal",
]
FOLLOW_UP_CHAIN = [
    "Compare HSR Layout and Koramangala.",
    "What about their metro accessibility?",
    "Which one is better for a person with a limited budget?",
]
# (question, page_locality, compare_names) the legacy bot could handle
LEGACY_QUESTIONS = [
    ("What's the average rent here?", "Hsr Layout", []),
    ("Pros and cons of this area", "Btm Layout", []),
    ("Is this area crowded?", "Koramangala", []),
    ("Compare the top two localities", "", ["Hsr Layout", "Koramangala"]),
]


def git(*args) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return ""


def environment() -> dict:
    gpu = ""
    try:
        gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], text=True).strip()
    except Exception:
        pass
    with get_connection() as conn:
        pg = conn.execute("select version()").fetchone()[0].split(" on ")[0]
    return {"python": platform.python_version(), "platform": platform.platform(), "processor": platform.processor(),
            "gpu": gpu or None, "postgres": pg, "commit": git("rev-parse", "--short", "HEAD").strip()}


def run_pipeline(pipeline: NivBotPipeline, iterations: int, warmup: int) -> dict:
    for _ in range(warmup):
        for q in QUESTIONS:
            pipeline.run(ChatInput(q))
    TRACE_STORE.clear()
    per_question: dict[str, list[float]] = {}
    for _ in range(iterations):
        for q in QUESTIONS:
            out = pipeline.run(ChatInput(q))
            per_question.setdefault(q, []).append(out.timings_ms["total"])
        state = None
        for q in FOLLOW_UP_CHAIN:
            out = pipeline.run(ChatInput(q, state=state))
            state = out.state
            per_question.setdefault("[follow-up] " + q, []).append(out.timings_ms["total"])
    summary = summarise_traces(TRACE_STORE.snapshot())
    summary["per_question"] = {q: summarise_durations(v) for q, v in per_question.items()}
    return summary


def legacy_baseline(iterations: int) -> dict | None:
    """Time the previous hardcoded NivBot, loaded from git history."""
    source = git("show", "b65e471:backend/app/services/nivbot_service.py")
    repo_source = git("show", "b65e471:backend/app/repositories/nivbot_repository.py")
    if not source or not repo_source:
        return None
    # The legacy service imports a repository module that has since been
    # removed from the tree; load it from the same commit, only for this run.
    repo_name = "backend.app.repositories.nivbot_repository"
    repo_module = types.ModuleType(repo_name)
    exec(compile(repo_source, "legacy_nivbot_repository.py", "exec"), repo_module.__dict__)
    previous = sys.modules.get(repo_name)
    sys.modules[repo_name] = repo_module
    try:
        module = types.ModuleType("legacy_nivbot_service")
        exec(compile(source, "legacy_nivbot_service.py", "exec"), module.__dict__)
    finally:
        if previous is None:
            sys.modules.pop(repo_name, None)
        else:
            sys.modules[repo_name] = previous
    import asyncio

    async def one(q, loc, cmp):
        return await module.NivBotService.chat(question=q, locality_name=loc,
                                               mode="recommendation" if cmp else "locality", compare_names=cmp)

    for q, loc, cmp in LEGACY_QUESTIONS:  # warm-up
        asyncio.run(one(q, loc, cmp))
    times = []
    for _ in range(iterations):
        for q, loc, cmp in LEGACY_QUESTIONS:
            t0 = time.perf_counter()
            asyncio.run(one(q, loc, cmp))
            times.append((time.perf_counter() - t0) * 1000)
    return summarise_durations(times)


def rag_same_questions(pipeline: NivBotPipeline, iterations: int) -> dict:
    times = []
    for q, loc, cmp in LEGACY_QUESTIONS:
        pipeline.run(ChatInput(q, locality_name=loc, compare_names=cmp))
    for _ in range(iterations):
        for q, loc, cmp in LEGACY_QUESTIONS:
            out = pipeline.run(ChatInput(q, locality_name=loc, compare_names=cmp))
            times.append(out.timings_ms["total"])
    return summarise_durations(times)


def gazetteer_cache_comparison(settings: Settings, iterations: int) -> dict:
    out = {}
    for label, ttl in (("cache_off", 0), ("cache_on", 600)):
        GAZETTEER_CACHE.clear()
        p = NivBotPipeline(Settings(**{**settings.model_dump(), "RAG_GAZETTEER_TTL_SECONDS": ttl,
                                       "LLM_PROVIDER": "none"}), record_traces=True)
        p.run(ChatInput(QUESTIONS[0]))
        TRACE_STORE.clear()
        for _ in range(iterations):
            for q in QUESTIONS:
                p.run(ChatInput(q))
        s = summarise_traces(TRACE_STORE.snapshot())
        out[label] = {"query_understanding": s["stages"]["query_understanding"], "end_to_end": s["end_to_end"]}
    return out


def batching_comparison(iterations: int) -> dict:
    with get_connection() as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT l.locality_id::text FROM core.locality l WHERE l.name = ANY(%s)",
            (["Hsr Layout", "Koramangala", "Indira Nagar", "Bellandur", "Hebbal"],)).fetchall()]
        repo = RagRepository(conn)
        repo.profiles(ids)
        batched, naive = [], []
        for _ in range(iterations * 5):
            t0 = time.perf_counter()
            repo.profiles(ids)
            batched.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            for i in ids:
                repo.profiles([i])
            naive.append((time.perf_counter() - t0) * 1000)
        plan = conn.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + __import__(
            "backend.app.rag.repository", fromlist=["_PROFILE_SQL"])._PROFILE_SQL, (ids,)).fetchone()[0][0]
    return {"localities": len(ids), "batched_one_query": summarise_durations(batched),
            "one_query_per_locality": summarise_durations(naive),
            "profile_query_plan": {"execution_ms": plan.get("Execution Time"), "planning_ms": plan.get("Planning Time"),
                                   "top_node": plan["Plan"]["Node Type"]}}


def context_format_comparison(settings: Settings, iterations: int) -> dict:
    out = {}
    for fmt in ("json", "compact"):
        p = NivBotPipeline(Settings(**{**settings.model_dump(), "RAG_CONTEXT_FORMAT": fmt}), record_traces=True)
        p.run(ChatInput(QUESTIONS[1]))
        TRACE_STORE.clear()
        for _ in range(iterations):
            for q in QUESTIONS[:6]:
                p.run(ChatInput(q))
        s = summarise_traces(TRACE_STORE.snapshot())
        out[fmt] = {"generation": s["stages"].get("generation"), "tokens": s["tokens"],
                    "end_to_end": s["end_to_end"], "counters": s["counters"]}
    return out


def markdown(report: dict) -> str:
    m = report["pipeline"]
    L = [f"# NivBot latency benchmark — provider `{report['config']['provider']}`"
         + (f" (`{report['config']['model']}`)" if report["config"]["model"] else ""), "",
         f"Run {report['run_at']} · {report['config']['iterations']} iterations × {len(QUESTIONS)} questions + "
         f"{len(FOLLOW_UP_CHAIN)}-turn follow-up chain · warm-up {report['config']['warmup']}", "",
         f"Environment: {report['environment']}", "",
         "## End-to-end and per-stage latency (ms)", "",
         "| stage | n | avg | p50 | p95 | max |", "|---|---|---|---|---|---|"]
    rows = [("end_to_end", m["end_to_end"])] + list(m["stages"].items())
    for name, s in rows:
        if s.get("count"):
            L.append(f"| {name} | {s['count']} | {s['avg_ms']:.2f} | {s['p50_ms']:.2f} | {s['p95_ms']:.2f} | {s['max_ms']:.2f} |")
    L += ["", f"Counters: {m['counters']}", f"Rates: {m['rates']}", f"Tokens: {m['tokens']}", f"Models: {m['models']}"]
    if report.get("legacy"):
        L += ["", "## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)", "",
              "| system | n | p50 | p95 |", "|---|---|---|---|",
              f"| legacy (b65e471) | {report['legacy']['count']} | {report['legacy']['p50_ms']:.2f} | {report['legacy']['p95_ms']:.2f} |",
              f"| RAG pipeline | {report['rag_same_questions']['count']} | {report['rag_same_questions']['p50_ms']:.2f} | {report['rag_same_questions']['p95_ms']:.2f} |"]
    if report.get("gazetteer_cache"):
        g = report["gazetteer_cache"]
        L += ["", "## Gazetteer cache", "", "| setting | query_understanding p50 | p95 | end-to-end p50 |", "|---|---|---|---|"]
        for k, v in g.items():
            L.append(f"| {k} | {v['query_understanding']['p50_ms']:.2f} | {v['query_understanding']['p95_ms']:.2f} | {v['end_to_end']['p50_ms']:.2f} |")
    if report.get("batching"):
        b = report["batching"]
        L += ["", f"## Batched retrieval ({b['localities']} localities)", "", "| strategy | p50 | p95 |", "|---|---|---|",
              f"| one batched query | {b['batched_one_query']['p50_ms']:.2f} | {b['batched_one_query']['p95_ms']:.2f} |",
              f"| one query per locality | {b['one_query_per_locality']['p50_ms']:.2f} | {b['one_query_per_locality']['p95_ms']:.2f} |",
              "", f"Profile query plan: {b['profile_query_plan']}"]
    if report.get("context_format"):
        L += ["", "## Context serialisation (LLM)", "", "| format | avg prompt tokens | generation p50 | p95 | validation failures |", "|---|---|---|---|---|"]
        for k, v in report["context_format"].items():
            gen = v["generation"] or {}
            L.append(f"| {k} | {v['tokens']['avg_prompt_per_llm_call']} | {gen.get('p50_ms', 0):.0f} | {gen.get('p95_ms', 0):.0f} | {v['counters']['validation_failures']} |")
    L += ["", "## Per question (end-to-end ms)", "", "| question | p50 | p95 |", "|---|---|---|"]
    for q, s in m["per_question"].items():
        L.append(f"| {q} | {s['p50_ms']:.1f} | {s['p95_ms']:.1f} |")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="none", choices=["none", "ollama", "gemini"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--iterations", type=int, default=20)
    ap.add_argument("--warmup", type=int, default=2)
    args = ap.parse_args()

    overrides = {"LLM_PROVIDER": args.provider}
    if args.model:
        overrides["OLLAMA_MODEL" if args.provider == "ollama" else "GEMINI_MODEL"] = args.model
    settings = Settings(**overrides)
    model = settings.OLLAMA_MODEL if args.provider == "ollama" else settings.GEMINI_MODEL if args.provider == "gemini" else None

    init_pool()
    try:
        report = {"run_at": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
                  "config": {"provider": args.provider, "model": model, "iterations": args.iterations,
                             "warmup": args.warmup, "context_format": settings.RAG_CONTEXT_FORMAT,
                             "knowledge_retriever": settings.RAG_KNOWLEDGE_RETRIEVER},
                  "environment": environment()}
        pipeline = NivBotPipeline(settings, record_traces=True)
        report["pipeline"] = run_pipeline(pipeline, args.iterations, args.warmup)
        if args.provider == "none":
            report["legacy"] = legacy_baseline(args.iterations)
            report["rag_same_questions"] = rag_same_questions(pipeline, args.iterations)
            report["gazetteer_cache"] = gazetteer_cache_comparison(settings, max(3, args.iterations // 4))
            report["batching"] = batching_comparison(args.iterations)
        else:
            report["context_format"] = context_format_comparison(settings, max(1, args.iterations - 1))
    finally:
        close_pool()

    RESULTS.mkdir(parents=True, exist_ok=True)
    name = f"benchmark_{args.provider}{'_' + model.replace(':', '-') if model else ''}_{report['run_at']}"
    (RESULTS / f"{name}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (RESULTS / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"saved {RESULTS / name}.json / .md")


if __name__ == "__main__":
    main()
