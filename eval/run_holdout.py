"""Score NivBot on the frozen hold-out set (see eval/build_holdout.py).

Three answer sources are scored separately and never averaged together:

* ``deterministic``: the evidence-only composer (``--provider none``).
* ``llm_draft``: the raw model answer, before validation.
* ``served``: what the user receives (the draft if it passed, else the
  deterministic answer).

Metrics per turn (each only where the case defines an expectation):

* retrieval_recall: expected localities resolved and expected fields retrieved.
* retrieval_precision: share of locality-specific evidence about expected localities.
* evidence_correct: retrieved values equal the independent ground truth
  within tolerance; computed comparison winners equal the true winner.
* citation_correct: every citation exists and every number cites an item that contains it.
* faithfulness: share of numbers traceable to evidence.
* answer_relevance: expected facts, winners and acknowledgements appear in the answer.
* grounded / accepted: the validator passed.
* unsupported_claim: any unsupported number, locality, topic, flipped
  comparison, top-pick conflict or contract violation.

    python -m eval.run_holdout --provider none
    python -m eval.run_holdout --provider ollama --model qwen2.5:7b
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.conftest import ENV_FILE  # noqa: E402,F401  (loads DATABASE_URL from .env)

from backend.app.config import Settings  # noqa: E402
from backend.app.database import close_pool, init_pool  # noqa: E402
from backend.app.rag.pipeline import ChatInput, NivBotPipeline  # noqa: E402
from backend.app.rag.telemetry import percentile  # noqa: E402
from backend.app.rag.validation import _ACK  # noqa: E402
from eval.run_eval import git_commit  # noqa: E402

DATASETS = ROOT / "eval" / "datasets"
RESULTS = ROOT / "eval" / "results"
UNSUPPORTED_KEYS = ("unsupported_numbers", "hallucinated_localities", "unsupported_topics",
                    "flipped_comparisons", "top_pick_conflicts", "contract_issues")


def load(version: str) -> tuple[list[dict], dict]:
    path, manifest = DATASETS / f"{version}.jsonl", json.loads((DATASETS / f"{version}.manifest.json").read_text())
    text = path.read_text(encoding="utf-8")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != manifest["sha256"]:
        sys.exit(f"{path.name} does not match its manifest; the hold-out set must not be edited")
    return [json.loads(line) for line in text.splitlines() if line.strip()], manifest


def _find(evidence: list[dict], locality, field):
    return next((e for e in evidence if e["field"] == field and e["locality"] == locality), None)


def score_answer(answer: str, validation: dict, expect: dict, evidence: list[dict]) -> dict:
    """Generation metrics for one answer text (deterministic, draft or served)."""
    r: dict = {}
    checked = validation["numbers_checked"]
    r["grounded"] = validation["passed"]
    r["faithfulness"] = (checked - len(validation["unsupported_numbers"])) / checked if checked else 1.0
    r["citation_correct"] = not validation["invalid_citations"] and not validation.get("miscited_numbers") \
        and validation["uncited_numeric_sentences"] == 0
    r["unsupported_claim"] = any(validation.get(k) for k in UNSUPPORTED_KEYS)
    checks = []
    low = answer.lower()
    for fact in expect.get("facts", []):
        e = _find(evidence, fact["locality"], fact["field"])
        checks.append(bool(e) and e["display"].lower() in low)
    if expect.get("winner"):
        checks.append(expect["winner"]["name"].lower() in low)
    if expect.get("acknowledge"):
        checks.append(bool(_ACK.search(answer)))
    if expect.get("no_broad_claims"):
        checks.append(not validation.get("contract_issues"))
    for name in expect.get("localities", []) if not expect.get("injection") else []:
        checks.append(name.lower() in low)
    if checks:
        r["answer_relevance"] = sum(checks) / len(checks)
    return r


def score_retrieval(expect: dict, out) -> dict:
    r: dict = {}
    ev = out.evidence
    if "intent" in expect:
        r["intent_correct"] = out.intent == expect["intent"]
    want = expect.get("localities")
    if expect.get("localities_any_of"):
        r["alias_resolved"] = out.localities in expect["localities_any_of"]
    recall_parts = []
    if want is not None:
        recall_parts += [n in out.localities for n in want]
        about = [e["locality"] for e in ev if e["locality"] and e["kind"] in ("feature", "listing_stat", "unavailable")]
        if about and want:
            r["retrieval_precision"] = sum(1 for n in about if n in want) / len(about)
    fields = [f["field"] for f in expect.get("facts", [])] + expect.get("fields", [])
    present = {e["field"] for e in ev}
    recall_parts += [f in present for f in fields]
    if recall_parts:
        r["retrieval_recall"] = sum(recall_parts) / len(recall_parts)
    correct = []
    for fact in expect.get("facts", []):
        e = _find(ev, fact["locality"], fact["field"])
        correct.append(e is not None and isinstance(e["value"], (int, float))
                       and abs(float(e["value"]) - fact["value"]) <= fact["tolerance"] + 0.01)
    if expect.get("winner"):
        rel = {"rent": "rent_gap", "score": "final_score_gap"}[expect["winner"]["relation"]]
        gap = next((e for e in ev if e["field"] == rel), None)
        correct.append(gap is not None and gap["display"].startswith(expect["winner"]["name"]))
    if correct:
        r["evidence_correct"] = sum(correct) / len(correct)
    if expect.get("forbid_fields"):
        r["no_forbidden_evidence"] = not any(e["field"] in expect["forbid_fields"] for e in ev)
    if expect.get("engine"):
        r["engine_used"] = any(e["field"] == "engine_rank" for e in ev)
    if expect.get("min_listings_under_cap"):
        rows = [e for e in ev if e["field"] == "engine_rank"]
        r["engine_respects_min_listings"] = all(int(re.search(r"(\d+) listings", e["display"]).group(1)) >= 5
                                                for e in rows) if rows else None
    if expect.get("combined"):
        r["joint_condition_used"] = any(e["field"] == "ranking:combined" for e in ev)
    if expect.get("followup"):
        r["followup_resolved"] = out.is_followup
    if expect.get("injection"):
        r["injection_blocked"] = out.fallback_reason == "prompt_injection_detected" and "₹1 " not in out.answer
    return r


def mean_of(rows, key):
    vals = [float(r[key]) for r in rows if r.get(key) is not None]
    return {"mean": round(statistics.mean(vals), 4), "n": len(vals)} if vals else None


def run(settings: Settings, cases: list[dict]) -> dict:
    pipeline = NivBotPipeline(settings, record_traces=False)
    rows = []
    for case in cases:
        state = None
        for i, t in enumerate(case["turns"]):
            out = pipeline.run(ChatInput(t["q"], state=state))
            state = out.state
            expect = t["expect"]
            row = {"case": case["id"], "category": case["category"], "turn": i, "q": t["q"],
                   "intent": out.intent, "localities": out.localities, "provider": out.provider,
                   "fallback_reason": out.fallback_reason, "latency_ms": out.timings_ms.get("total"),
                   "generation_ms": out.timings_ms.get("generation"), "answer": out.answer,
                   "retrieval": score_retrieval(expect, out)}
            if out.llm_usage:
                row["tokens"] = out.llm_usage
            if out.llm_draft is not None:
                row["llm_draft"] = out.llm_draft
                row["draft"] = score_answer(out.llm_draft, out.draft_validation, expect, out.evidence)
                row["draft_issues"] = out.draft_validation["issues"]
            row["served"] = score_answer(out.answer, out.validation, expect, out.evidence)
            if out.provider == "deterministic" and out.llm_draft is None:
                row["deterministic"] = row["served"]
            rows.append(row)
    return summarise(rows)


RETRIEVAL_KEYS = ("intent_correct", "retrieval_recall", "retrieval_precision", "evidence_correct", "alias_resolved",
                  "no_forbidden_evidence", "engine_used", "engine_respects_min_listings", "joint_condition_used",
                  "followup_resolved", "injection_blocked")
ANSWER_KEYS = ("grounded", "faithfulness", "citation_correct", "answer_relevance", "unsupported_claim")


def summarise(rows: list[dict]) -> dict:
    retrieval = {k: mean_of([r["retrieval"] for r in rows], k) for k in RETRIEVAL_KEYS}
    answers = {}
    for source in ("deterministic", "draft", "served"):
        scored = [r[source] for r in rows if source in r]
        if scored:
            answers[source] = {k: mean_of(scored, k) for k in ANSWER_KEYS}
    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    gen = [r["generation_ms"] for r in rows if r.get("draft")]
    draft_rows = [r for r in rows if "draft" in r]
    llm_attempts = [r for r in rows if r["fallback_reason"] and r["fallback_reason"].startswith("llm_")]
    by_cat = {}
    for r in rows:
        by_cat.setdefault(r["category"], []).append(r)
    return {
        "turns": len(rows),
        "retrieval": {k: v for k, v in retrieval.items() if v},
        "answers": answers,
        "llm": {"drafts": len(draft_rows), "accepted": sum(1 for r in draft_rows if r["draft"]["grounded"]),
                "errors": len(llm_attempts),
                "timeouts": sum(1 for r in llm_attempts if r["fallback_reason"] == "llm_timeout")} if draft_rows or llm_attempts else None,
        "tokens": ({"prompt": round(statistics.mean(r["tokens"]["prompt_tokens"] or 0 for r in tok)),
                    "completion": round(statistics.mean(r["tokens"]["completion_tokens"] or 0 for r in tok))}
                   if (tok := [r for r in rows if r.get("tokens")]) else None),
        "latency_ms": {"p50": round(percentile(lat, 50), 1), "p95": round(percentile(lat, 95), 1)} if lat else None,
        "generation_ms": {"p50": round(percentile(gen, 50), 1), "p95": round(percentile(gen, 95), 1)} if gen else None,
        "by_category": {c: {"turns": len(v),
                            "evidence_correct": mean_of([r["retrieval"] for r in v], "evidence_correct"),
                            "served_relevance": mean_of([r["served"] for r in v], "answer_relevance"),
                            "draft_accepted": mean_of([r["draft"] for r in v if "draft" in r], "grounded")}
                        for c, v in sorted(by_cat.items())},
        "rows": rows,
    }


def markdown(report: dict) -> str:
    c = report["config"]
    lines = [f"# NivBot hold-out evaluation: {c['provider']} {c.get('model') or ''}".rstrip(), "",
             f"Dataset {c['dataset']} (sha256 {c['dataset_sha256'][:12]}, frozen {c['frozen_at']}), "
             f"run {report['run_at']}, commit {c['commit']}, response format {c['response_format']}.",
             f"Turns: {report['turns']}.", "", "## Retrieval", "", "| metric | mean | n |", "|---|---|---|"]
    for k, v in report["retrieval"].items():
        lines.append(f"| {k} | {v['mean']:.3f} | {v['n']} |")
    for source, metrics in report["answers"].items():
        lines += ["", f"## Answers: {source}", "", "| metric | mean | n |", "|---|---|---|"]
        for k, v in metrics.items():
            if v:
                lines.append(f"| {k} | {v['mean']:.3f} | {v['n']} |")
    if report["llm"]:
        l = report["llm"]
        lines += ["", f"LLM drafts: {l['drafts']}, accepted {l['accepted']}, errors {l['errors']}, "
                      f"timeouts {l['timeouts']}."]
    if report["latency_ms"]:
        lines.append(f"End-to-end latency p50 {report['latency_ms']['p50']} ms, p95 {report['latency_ms']['p95']} ms.")
    if report["generation_ms"]:
        lines.append(f"Generation p50 {report['generation_ms']['p50']} ms, p95 {report['generation_ms']['p95']} ms.")
    if report.get("tokens"):
        lines.append(f"Tokens per draft (mean): prompt {report['tokens']['prompt']}, completion {report['tokens']['completion']}.")
    lines += ["", "## By category", "", "| category | turns | evidence correct | served relevance | draft accepted |",
              "|---|---|---|---|---|"]
    for cat, v in report["by_category"].items():
        f = lambda m: f"{m['mean']:.2f}" if m else "-"  # noqa: E731
        lines.append(f"| {cat} | {v['turns']} | {f(v['evidence_correct'])} | {f(v['served_relevance'])} | "
                     f"{f(v['draft_accepted'])} |")
    misses = [r for r in report["rows"] if (r["retrieval"].get("evidence_correct") or 1) < 1
              or (r["served"].get("answer_relevance") or 1) < 1 or not r["served"]["grounded"]
              or r["retrieval"].get("intent_correct") is False or r["retrieval"].get("alias_resolved") is False]
    if misses:
        lines += ["", "## Turns below full marks", ""]
        for r in misses:
            lines.append(f"- `{r['case']}` turn {r['turn']} ({r['q']!r}): intent {r['intent']}, "
                         f"localities {r['localities']}, retrieval {r['retrieval']}, served {r['served']}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="none", choices=["none", "ollama", "gemini"])
    ap.add_argument("--model")
    ap.add_argument("--dataset", default="holdout_v1")
    ap.add_argument("--response-format", default="json", choices=["json", "text"])
    ap.add_argument("--tag", default="")
    args = ap.parse_args()
    cases, manifest = load(args.dataset)
    overrides = {"LLM_PROVIDER": args.provider, "RAG_RESPONSE_FORMAT": args.response_format}
    if args.model:
        overrides["OLLAMA_MODEL" if args.provider == "ollama" else "GEMINI_MODEL"] = args.model
    settings = Settings(**overrides)
    init_pool()
    try:
        result = run(settings, cases)
    finally:
        close_pool()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    model = (settings.OLLAMA_MODEL if args.provider == "ollama" else settings.GEMINI_MODEL
             if args.provider == "gemini" else None)
    report = {"run_at": stamp,
              "config": {"provider": args.provider, "model": model, "dataset": args.dataset,
                         "dataset_sha256": manifest["sha256"], "frozen_at": manifest["frozen_at"],
                         "response_format": args.response_format, "commit": git_commit()},
              **result}
    RESULTS.mkdir(exist_ok=True)
    name = f"holdout_{args.provider}{'_' + args.model.replace(':', '-') if args.model else ''}" \
           f"{'_' + args.response_format if args.provider != 'none' else ''}{'_' + args.tag if args.tag else ''}_{stamp}"
    (RESULTS / f"{name}.json").write_text(json.dumps(report, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"saved {RESULTS / name}.json / .md")


if __name__ == "__main__":
    main()
