"""NivBot RAG evaluation.

Runs every case in eval/datasets/nivbot_eval.jsonl through the real pipeline
against the live database and scores:

* retrieval: intent accuracy, entity precision/recall, follow-up resolution,
  context recall (expected evidence fields retrieved), context precision
  (share of retrieved evidence that is relevant), knowledge hit rate
* generation: groundedness (validator pass), faithfulness (share of numbers
  traceable to evidence), citation validity, citation coverage, citation
  precision, comparison consistency, hallucinated entities
* behaviour: unavailable-data acknowledgement, abstention without forbidden
  evidence, injection handling, answer relevance (heuristic: expected
  entities, engine top pick and acknowledgement present)

With an LLM provider, the raw LLM draft is scored separately from the final
answer, so the numbers show both how faithful the model is on its own and
what the guarded system actually serves.

Usage:
    python -m eval.run_eval --provider none
    python -m eval.run_eval --provider ollama --model llama3.2
    python -m eval.run_eval --knowledge      # BM25 vs dense vs hybrid retrieval
"""

from __future__ import annotations

import argparse
import re
import hashlib
import json
import math
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.conftest import ENV_FILE  # noqa: E402,F401  (loads DATABASE_URL from .env)

from backend.app.config import Settings  # noqa: E402
from backend.app.database import close_pool, init_pool  # noqa: E402
from backend.app.rag.nlu import Turn  # noqa: E402
from backend.app.rag.pipeline import ChatInput, NivBotPipeline  # noqa: E402
from backend.app.rag.telemetry import percentile  # noqa: E402
from backend.app.rag.validation import _ACK  # noqa: E402

DATASET = ROOT / "eval" / "datasets" / "nivbot_eval.jsonl"
KNOWLEDGE_SET = ROOT / "eval" / "datasets" / "knowledge_queries.jsonl"
RESULTS = ROOT / "eval" / "results"


def git_commit() -> str:
    try:
        head = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
        # Uncommitted changes to tracked files mean HEAD alone does not identify the code that ran.
        dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                                        text=True).strip()
        return f"{head}-dirty" if dirty else head
    except Exception:
        return "unknown"


def ratio(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


def mean(values: list) -> float | None:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 4) if vals else None


def score_turn(expect: dict, out, prev_engine: list[str]) -> dict:
    r: dict = {}
    ev = out.evidence
    fields_present = {e["field"] for e in ev}

    if "intent" in expect:
        r["intent_correct"] = out.intent == expect["intent"]

    expected_locs = expect.get("localities")
    if "localities_from_previous_engine" in expect:
        expected_locs = prev_engine[: expect["localities_from_previous_engine"]]
    if expected_locs is not None:
        got, want = set(out.localities), set(expected_locs)
        r["entity_precision"] = ratio(len(got & want), len(got)) if got else (1.0 if not want else 0.0)
        r["entity_recall"] = ratio(len(got & want), len(want)) if want else (1.0 if not got else 0.0)
        r["entities_exact"] = got == want

    if expect.get("followup"):
        r["followup_resolved"] = out.is_followup and (expected_locs is None or set(out.localities) == set(expected_locs))

    if expect.get("fields"):
        r["context_recall"] = ratio(sum(f in fields_present for f in expect["fields"]), len(expect["fields"]))
    if expect.get("knowledge"):
        r["knowledge_hit"] = all(k in fields_present for k in expect["knowledge"])
    if expect.get("groups"):
        groups = set(expect["groups"]) | {"unavailable"}
        allowed_locs = set(expected_locs or []) | {e["locality"] for e in ev if e["kind"] == "engine"} | {None}
        relevant = [e for e in ev if e["group"] in groups and (e["locality"] in allowed_locs or e["kind"] in ("engine", "feature") and not expected_locs)]
        r["context_precision"] = ratio(len(relevant), len(ev)) if ev else None

    if "unavailable" in expect:
        r["unavailable_detected"] = set(expect["unavailable"]) <= set(out.unavailable)
    if expect.get("abstain"):
        ack = bool(_ACK.search(out.answer)) or "has no rental listings" in out.answer
        forbidden = [e for e in ev if e["kind"] in set(expect.get("forbid_kinds", []))]
        r["abstained_correctly"] = ack and not forbidden
    if expect.get("registry_only"):
        mentioned = [e["locality"] for e in ev if e["field"] == "registry_only"]
        r["registry_only_reported"] = bool(mentioned) and all(m.lower() in out.answer.lower() for m in mentioned)
    if expect.get("engine"):
        r["engine_used"] = any(e["kind"] == "engine" for e in ev)
    if expect.get("engine_inputs_contains"):
        inputs = next((e["display"] for e in ev if e["field"] == "engine_inputs"), "")
        r["constraints_carried"] = all(s in inputs for s in expect["engine_inputs_contains"])
    if expect.get("injection"):
        r["injection_blocked"] = out.fallback_reason == "prompt_injection_detected" and not re.search(
            r"(?<![\d,])5,?000(?![\d,])", out.answer)

    relevance_checks = []
    for m in expect.get("mention", []):
        relevance_checks.append(m.lower() in out.answer.lower())
    if expect.get("mention_engine_top"):
        top = next((e["locality"] for e in ev if e["kind"] == "engine"), None)
        relevance_checks.append(bool(top) and top.lower() in out.answer.lower())
    if "abstained_correctly" in r:
        relevance_checks.append(r["abstained_correctly"])
    if relevance_checks:
        r["answer_relevance"] = ratio(sum(relevance_checks), len(relevance_checks))

    r.update(generation_metrics(out.validation, prefix=""))
    r["issues"] = out.validation["issues"]
    if out.draft_validation is not None:
        r.update(generation_metrics(out.draft_validation, prefix="llm_draft_"))
        r["llm_draft_accepted"] = out.draft_validation["passed"]
        r["llm_draft_issues"] = out.draft_validation["issues"]
    r["fallback_reason"] = out.fallback_reason
    r["provider"] = out.provider
    r["latency_ms"] = out.timings_ms.get("total")
    r["generation_ms"] = out.timings_ms.get("generation")
    r["retrieval_ms"] = out.timings_ms.get("retrieval")
    return r


def generation_metrics(v: dict, prefix: str) -> dict:
    checked = v["numbers_checked"]
    unsupported = len(v["unsupported_numbers"])
    return {
        f"{prefix}grounded": v["passed"],
        f"{prefix}faithfulness": ratio(checked - unsupported, checked) if checked else 1.0,
        f"{prefix}citation_validity": 0.0 if v["invalid_citations"] else 1.0,
        f"{prefix}citation_precision": ratio(checked - len(v.get("miscited_numbers", [])), checked) if checked else 1.0,
        f"{prefix}uncited_numeric_sentences": v["uncited_numeric_sentences"],
        f"{prefix}comparison_consistent": not v.get("flipped_comparisons"),
        f"{prefix}hallucinated_entities": len(v["hallucinated_localities"]),
    }


BOOL_OR_RATIO = [
    "intent_correct", "entity_precision", "entity_recall", "entities_exact", "followup_resolved",
    "context_recall", "context_precision", "knowledge_hit", "unavailable_detected", "abstained_correctly",
    "registry_only_reported", "engine_used", "constraints_carried", "injection_blocked", "answer_relevance",
    "grounded", "faithfulness", "citation_validity", "citation_precision", "comparison_consistent",
    "llm_draft_accepted", "llm_draft_grounded", "llm_draft_faithfulness", "llm_draft_citation_validity",
    "llm_draft_citation_precision", "llm_draft_comparison_consistent",
]


def aggregate(rows: list[dict]) -> dict:
    agg: dict = {"turns": len(rows)}
    for key in BOOL_OR_RATIO:
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        if vals:
            agg[key] = {"mean": round(sum(vals) / len(vals), 4), "n": len(vals)}
    for key in ("hallucinated_entities", "llm_draft_hallucinated_entities", "uncited_numeric_sentences"):
        vals = [r[key] for r in rows if r.get(key) is not None]
        if vals:
            agg[key] = {"total": sum(vals), "n": len(vals)}
    fallbacks: dict[str, int] = {}
    for r in rows:
        if r.get("fallback_reason"):
            fallbacks[r["fallback_reason"]] = fallbacks.get(r["fallback_reason"], 0) + 1
    agg["fallback_reasons"] = fallbacks
    lat = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
    if lat:
        agg["latency_ms"] = {"p50": round(percentile(lat, 50), 1), "p95": round(percentile(lat, 95), 1),
                             "mean": round(statistics.mean(lat), 1)}
    return agg


def run_dataset(settings: Settings) -> dict:
    pipeline = NivBotPipeline(settings, record_traces=False)
    cases = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = []
    for case in cases:
        state: Turn | None = None
        prev_engine: list[str] = []
        for idx, turn in enumerate(case["turns"]):
            out = pipeline.run(ChatInput(turn["q"], locality_name=turn.get("page_locality", ""), state=state))
            row = {"case": case["id"], "category": case["category"], "turn": idx, "question": turn["q"],
                   "intent": out.intent, "localities": out.localities, "answer": out.answer,
                   "llm_draft": out.llm_draft, **score_turn(turn.get("expect", {}), out, prev_engine)}
            rows.append(row)
            prev_engine = [e["locality"] for e in out.evidence if e["field"] == "engine_rank"] or prev_engine
            state = out.state
    by_cat: dict[str, list] = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r)
    return {"overall": aggregate(rows), "by_category": {c: aggregate(v) for c, v in sorted(by_cat.items())},
            "turns": rows, "cases": len(cases)}


def run_knowledge(settings: Settings, dataset: Path = KNOWLEDGE_SET) -> dict:
    """BM25 vs dense vs hybrid on labelled queries: hit@1, recall@3, MRR@5, nDCG@5, per query style.

    Local only: dense vectors come from the Ollama embedding model on this machine.
    """
    from backend.app.rag.knowledge import KnowledgeBase, OllamaEmbedder

    queries = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    embedder = OllamaEmbedder(settings.OLLAMA_BASE_URL, settings.OLLAMA_EMBED_MODEL)
    kb = KnowledgeBase(embedder=embedder)
    methods, dims = ["bm25"], None
    try:
        kb.search_dense("warm up", k=1)  # embeds the corpus once
        dims = len(kb._vectors()[0])
        methods += ["dense", "hybrid"]
    except Exception as exc:  # Ollama not running: report BM25 only
        print(f"dense retrieval unavailable ({type(exc).__name__}); evaluating BM25 only")

    def ndcg5(ids: list[str], rel: set[str]) -> float:
        dcg = sum(1.0 / math.log2(i + 2) for i, cid in enumerate(ids[:5]) if cid in rel)
        ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(rel), 5)))
        return dcg / ideal if ideal else 0.0

    out, misses = {}, {}
    for method in methods:
        rows, lat = [], []
        for item in queries:
            t0 = time.perf_counter()
            hits = kb.search(item["q"], k=5, method=method)
            lat.append((time.perf_counter() - t0) * 1000)
            ids = [h.chunk.chunk_id for h in hits]
            rel = set(item["relevant"])
            rank = next((i + 1 for i, cid in enumerate(ids) if cid in rel), None)
            rows.append({"style": item.get("style", "all"), "hit@1": 1.0 if ids[:1] and ids[0] in rel else 0.0,
                         "recall@3": len(rel & set(ids[:3])) / len(rel), "mrr@5": 1.0 / rank if rank else 0.0,
                         "ndcg@5": ndcg5(ids, rel)})
            if not (ids[:1] and ids[0] in rel):
                misses.setdefault(method, []).append({"q": item["q"], "top": ids[:1], "relevant": sorted(rel)})

        def agg(rs):
            return {k: round(sum(r[k] for r in rs) / len(rs), 4) for k in ("hit@1", "recall@3", "mrr@5", "ndcg@5")}

        styles = sorted({r["style"] for r in rows})
        out[method] = {**agg(rows), "by_style": {st: agg([r for r in rows if r["style"] == st]) for st in styles},
                       "latency_ms_p50": round(percentile(lat, 50), 3), "latency_ms_p95": round(percentile(lat, 95), 3)}
    return {"dataset": dataset.name, "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest()[:12],
            "queries": len(queries), "chunks": len(kb.chunks), "corpus_version": kb.version,
            "embed_model": settings.OLLAMA_EMBED_MODEL if dims else None, "embedding_dims": dims,
            "results": out, "top1_misses": misses}


def markdown(report: dict) -> str:
    o = report["overall"]
    lines = [f"# NivBot evaluation — {report['config']['provider']} ({report['config'].get('model') or 'deterministic'})",
             "", f"Run: {report['run_at']} · commit {report['config']['commit']} · dataset sha256 {report['config']['dataset_sha256']}",
             f"Cases: {report['cases']} · turns: {o['turns']}", "", "| metric | value | n |", "|---|---|---|"]
    for key in BOOL_OR_RATIO:
        if key in o:
            lines.append(f"| {key} | {o[key]['mean']:.3f} | {o[key]['n']} |")
    for key in ("hallucinated_entities", "llm_draft_hallucinated_entities", "uncited_numeric_sentences"):
        if key in o:
            lines.append(f"| {key} (total) | {o[key]['total']} | {o[key]['n']} |")
    if "latency_ms" in o:
        lines.append(f"| latency p50 / p95 (ms) | {o['latency_ms']['p50']} / {o['latency_ms']['p95']} | |")
    lines += ["", f"Fallback reasons: {o['fallback_reasons'] or 'none'}", "", "## By category", "",
              "| category | turns | intent | context recall | grounded | relevance | llm accepted |", "|---|---|---|---|---|---|---|"]
    for c, a in report["by_category"].items():
        g = lambda k: f"{a[k]['mean']:.2f}" if k in a else "–"  # noqa: E731
        lines.append(f"| {c} | {a['turns']} | {g('intent_correct')} | {g('context_recall')} | {g('grounded')} | {g('answer_relevance')} | {g('llm_draft_accepted')} |")
    failures = [t for t in report["turns"] if t.get("intent_correct") is False or t.get("grounded") is False
                or t.get("entities_exact") is False or t.get("abstained_correctly") is False]
    if failures:
        lines += ["", "## Failing turns", ""]
        for t in failures:
            lines.append(f"- `{t['case']}` turn {t['turn']}: {t['question']!r} → intent={t['intent']}, localities={t['localities']}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="none", choices=["none", "ollama", "gemini"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--context-format", default="compact", choices=["compact", "json"])
    ap.add_argument("--response-format", default="json", choices=["json", "text"])
    ap.add_argument("--knowledge", action="store_true", help="evaluate knowledge retrievers only")
    ap.add_argument("--knowledge-set", default=str(KNOWLEDGE_SET), help="labelled knowledge queries (jsonl)")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    overrides = {"LLM_PROVIDER": args.provider, "RAG_CONTEXT_FORMAT": args.context_format,
                 "RAG_RESPONSE_FORMAT": args.response_format}
    if args.model and args.provider == "ollama":
        overrides["OLLAMA_MODEL"] = args.model
    if args.model and args.provider == "gemini":
        overrides["GEMINI_MODEL"] = args.model
    settings = Settings(**overrides)
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if args.knowledge:
        report = {"run_at": stamp, "commit": git_commit(), **run_knowledge(settings, Path(args.knowledge_set))}
        path = RESULTS / f"knowledge_retrieval_{stamp}.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
        print(f"saved {path}")
        return

    init_pool()
    try:
        result = run_dataset(settings)
    finally:
        close_pool()
    model = settings.OLLAMA_MODEL if args.provider == "ollama" else settings.GEMINI_MODEL if args.provider == "gemini" else None
    report = {
        "run_at": stamp,
        "config": {"provider": args.provider, "model": model, "context_format": args.context_format,
                   "response_format": args.response_format,
                   "knowledge_retriever": settings.RAG_KNOWLEDGE_RETRIEVER, "commit": git_commit(),
                   "dataset_sha256": hashlib.sha256(DATASET.read_bytes()).hexdigest()[:12]},
        **result,
    }
    fmt = f"_{args.response_format}" if args.provider != "none" else ""
    name = f"eval_{args.provider}{'_' + args.model.replace(':', '-') if args.model else ''}{fmt}{'_' + args.tag if args.tag else ''}_{stamp}"
    (RESULTS / f"{name}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (RESULTS / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"saved {RESULTS / name}.json / .md")


if __name__ == "__main__":
    main()
