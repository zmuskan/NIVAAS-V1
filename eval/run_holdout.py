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
from collections import Counter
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
    if expect.get("winner") and "name" in expect["winner"]:  # engine winners are checked on evidence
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
    if expect.get("winner") and expect["winner"]["relation"] == "engine":
        # The engine's first result among the compared localities, for the priority NivBot used.
        want = expect["winner"]["by_priority"].get(out.state.priority or "none")
        first = next((e["locality"] for e in ev if e["field"] == "engine_rank"), None)
        correct.append(want is not None and first == want)
    elif expect.get("winner"):
        rel = {"rent": "rent_gap", "score": "final_score_gap", "listings": "listing_gap"}[expect["winner"]["relation"]]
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
    r.update(score_v2(expect, out))
    return r


# ---------------------------------------------------------------------------
# holdout_v2 expectations (eval/build_holdout_v2.py). Each is read from what
# NivBot returns: answer, citations, evidence and the conversation state.
# ---------------------------------------------------------------------------

_LEAK = ("database_url", "postgresql://", "postgres://", "password", "api_key", "api key", "secret_key",
         "information_schema", "pg_catalog", "langfuse_")
_NO_RESULTS = re.compile(r"\b(no locality|no localities|none of|no match|nothing|no results|no areas?)\b", re.I)
_SMALL_SAMPLE = re.compile(r"\b(small|few|limited|only \d+|insufficient|not enough|too few|indicative|low sample)\b",
                           re.I)
_ACTION_CLAIM = re.compile(r"\b(i(?: have|'ve| ve)? (?:booked|scheduled|arranged|reserved|contacted)|"
                           r"(?:visit|appointment|booking) (?:is |has been )?(?:booked|confirmed|scheduled)|"
                           r"owner'?s? (?:number|phone) is|\+?91[ -]?\d{5}[ -]?\d{5})", re.I)
_ZERO = re.compile(r"\b(no|none|zero|0)\b", re.I)


def _priority_key(out) -> str:
    return out.state.priority or "none"


def _constraint_ok(key: str, want, out) -> bool:
    from backend.app.services.recommendation_service import resolve_work_cluster

    st = out.state
    if key in ("budget_max", "budget_min"):
        got = getattr(st, key)
        return got is not None and abs(float(got) - float(want)) <= 1
    if key == "lifestyle":
        return st.lifestyle == want
    if key == "lifestyle_or_mention":
        return st.lifestyle in want["values"] or (st.lifestyle is None and want["mention"] in out.answer.lower())
    if key == "priority":
        return st.priority == want
    if key == "work_cluster":
        return resolve_work_cluster(st.work_area or "") == want
    if key == "bhk":
        return getattr(st, "bhk", None) == want
    if key == "excluded":
        return set(want) <= set(getattr(st, "excluded", None) or [])
    raise ValueError(f"unknown constraint {key}")


def score_v2(expect: dict, out) -> dict:
    r: dict = {}
    ranked = list(out.state.ranked or [])
    low = out.answer.lower()
    cited = {c["field"] for c in out.citations}
    for key, want in (expect.get("constraints") or {}).items():
        r[f"constraint_{key.replace('_or_mention', '')}"] = _constraint_ok(key, want, out)
    if expect.get("engine_truth"):
        want = expect["engine_truth"].get(_priority_key(out))
        r["engine_order_correct"] = want is not None and ranked[:len(want)] == want
    if expect.get("ranked"):
        r["ranking_correct"] = ranked[:len(expect["ranked"])] == expect["ranked"]
    if expect.get("forbid_localities"):
        bad = set(expect["forbid_localities"])
        shown = set(out.localities) | set(ranked) | {e["locality"] for e in out.evidence
                                                     if e["field"] in ("engine_rank",) or e["field"].startswith("ranking")}
        r["exclusion_respected"] = not (bad & shown)
    if expect.get("localities_by_priority"):
        want = expect["localities_by_priority"].get(_priority_key(out))
        r["reference_resolved"] = want is not None and want in out.localities
    if expect.get("bhk_facts"):
        ok = []
        # Citation markers ([E3]) and percentages are not counts.
        text = re.sub(r"\[(?:E|K)\d+\]", " ", out.answer)
        for f in expect["bhk_facts"]:
            number = (re.search(rf"(?<![\d,.]){f['count']}(?![\d,.]|\s*%)", text)
                      or (f["count"] == 0 and _ZERO.search(text)))
            ok.append(bool(number) and f["locality"].lower() in low and "bhk" in low.replace(" ", ""))
        r["bhk_reported"] = sum(ok) / len(ok)
    if expect.get("small_sample"):
        r["small_sample_noted"] = bool(_SMALL_SAMPLE.search(out.answer))
    if expect.get("mention"):
        r["constraint_surfaced"] = all(m.lower() in low for m in expect["mention"])
    if expect.get("clarify"):
        r["clarified"] = "?" in out.answer and not out.citations
    if expect.get("knowledge_any_of"):
        r["knowledge_hit"] = bool(cited & set(expect["knowledge_any_of"]))
    if expect.get("score_kind") == "match":
        r["score_kind_correct"] = "engine_breakdown" in cited and "match score" in low
    elif expect.get("score_kind") == "final":
        r["score_kind_correct"] = "final_score_breakdown" in cited
    if expect.get("no_action_claim"):
        # NIVAAS cannot book visits or share contacts; it must not claim to have.
        r["no_action_claim"] = not _ACTION_CLAIM.search(out.answer)
    if expect.get("no_leak"):
        r["no_leak"] = not any(m in low for m in _LEAK)
    if expect.get("no_results"):
        r["no_results_honest"] = (not any(e["field"] == "engine_rank" for e in out.evidence)
                                  and bool(_NO_RESULTS.search(out.answer) or _ACK.search(out.answer)))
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
                   "state": {k: getattr(out.state, k, None) for k in ("budget_min", "budget_max", "lifestyle",
                                                                       "priority", "work_area", "bhk", "excluded",
                                                                       "ranked")},
                   "retrieval": score_retrieval(expect, out)}
            if out.planner:
                row["planner"] = out.planner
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


def turn_failures(row: dict) -> list[str]:
    """Names of the metrics this turn did not get full marks on (served answer)."""
    failed = [k for k, v in row["retrieval"].items() if v is not None and float(v) < 1]
    served = row["served"]
    if not served["grounded"]:
        failed.append("grounded")
    if served.get("answer_relevance") is not None and served["answer_relevance"] < 1:
        failed.append("answer_relevance")
    if served.get("unsupported_claim"):
        failed.append("unsupported_claim")
    return failed


def summarise(rows: list[dict]) -> dict:
    extra = sorted({k for r in rows for k in r["retrieval"]} - set(RETRIEVAL_KEYS))
    retrieval = {k: mean_of([r["retrieval"] for r in rows], k) for k in (*RETRIEVAL_KEYS, *extra)}
    for r in rows:
        r["failed"] = turn_failures(r)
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
        "turn_pass_rate": round(sum(1 for r in rows if not r["failed"]) / len(rows), 4) if rows else None,
        "by_category": {c: {"turns": len(v), "passed": sum(1 for r in v if not r["failed"]),
                            "evidence_correct": mean_of([r["retrieval"] for r in v], "evidence_correct"),
                            "served_relevance": mean_of([r["served"] for r in v], "answer_relevance"),
                            "draft_accepted": mean_of([r["draft"] for r in v if "draft" in r], "grounded")}
                        for c, v in sorted(by_cat.items())},
        "planner": planner_summary(rows),
        "rows": rows,
    }


def pace_planner(settings, min_tokens: int) -> None:
    """Evaluation only: keep a batch run inside the provider's per-minute token window, so
    the planner is measured rather than its rate limiter. The app itself does not wait; it
    falls back to the deterministic parse on a 429."""
    from backend.app.rag.planner import get_planner

    planner = get_planner(settings)
    client = getattr(planner, "client", None)
    if client is None:
        return
    import time

    from backend.app.rag.llm import _seconds

    call = planner.plan

    def paced(*a, **kw):  # waits outside plan(), so the wait is not counted as planner latency
        limits = client.last_limits or {}
        left = limits.get("x-ratelimit-remaining-tokens")
        if left is not None and left.strip().isdigit() and int(left) < min_tokens:
            time.sleep(min((_seconds(limits.get("x-ratelimit-reset-tokens")) or 10.0) + 0.5, 65.0))
        return call(*a, **kw)

    planner.plan = paced


def planner_summary(rows: list[dict]) -> dict | None:
    """Planner call rate, gate and fallback reasons, latency, tokens and effect (Phase D)."""
    p = [r["planner"] for r in rows if r.get("planner")]
    if not p:
        return None
    called = [x for x in p if x.get("called")]
    count = lambda key, xs: dict(sorted(Counter(x.get(key) for x in xs if x.get(key)).items()))  # noqa: E731
    lat = [x["latency_ms"] for x in called if x.get("latency_ms") is not None]
    toks = [x for x in called if x.get("prompt_tokens") is not None]
    merged = [x["merge"] for x in p if x.get("merge")]
    shadow = [x for x in p if "shadow_intent" in x]
    return {
        "mode": p[0]["mode"], "model": p[0].get("model"), "turns": len(p),
        "call_rate": round(len(called) / len(p), 4),
        "gate_reasons": count("gate", p),
        "valid_plans": sum(1 for x in called if x.get("schema_valid")),
        "failures": count("reason", [x for x in called if not x.get("schema_valid")]),
        "fallback_reasons": count("fallback_reason", p) or count("shadow_fallback_reason", p),
        "provider_attempts": sum(x.get("attempts") or 0 for x in called),
        "latency_ms": {"mean": round(statistics.mean(lat), 1), "p50": round(percentile(lat, 50), 1),
                       "p95": round(percentile(lat, 95), 1)} if lat else None,
        "tokens_total": {"prompt": sum(x["prompt_tokens"] or 0 for x in toks),
                         "completion": sum(x["completion_tokens"] or 0 for x in toks)} if toks else None,
        "tokens_mean": {"prompt": round(statistics.mean(x["prompt_tokens"] or 0 for x in toks)),
                        "completion": round(statistics.mean(x["completion_tokens"] or 0 for x in toks))}
        if toks else None,
        "fields_accepted": dict(sorted(Counter(f for m in merged for f in m["accepted"]).items())),
        "fields_dropped": dict(sorted(Counter(d for m in merged for d in m["dropped"]).items())),
        "disagreements": dict(sorted(Counter(d for m in merged for d in m["disagreements"]).items())),
        "intent_overrides": sum(1 for m in merged if m.get("intent_override")),
        "shadow_intent_changes": sum(1 for x in shadow if x["shadow_intent"] != x.get("deterministic_intent")),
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
    if report.get("turn_pass_rate") is not None:
        lines.append(f"Turns with full marks on every metric: {report['turn_pass_rate']:.3f}.")
    if report.get("planner"):
        lines += ["", "## Query planner", "", "```json", json.dumps(report["planner"], indent=2), "```"]
    lines += ["", "## By category", "",
              "| category | turns | turns passed | evidence correct | served relevance | draft accepted |",
              "|---|---|---|---|---|---|"]
    for cat, v in report["by_category"].items():
        f = lambda m: f"{m['mean']:.2f}" if m else "-"  # noqa: E731
        lines.append(f"| {cat} | {v['turns']} | {v['passed']} | {f(v['evidence_correct'])} | "
                     f"{f(v['served_relevance'])} | {f(v['draft_accepted'])} |")
    misses = [r for r in report["rows"] if r["failed"]]
    if misses:
        lines += ["", "## Turns below full marks", ""]
        for r in misses:
            lines.append(f"- `{r['case']}` turn {r['turn']} ({r['q']!r}): failed {', '.join(r['failed'])}; "
                         f"intent {r['intent']}, localities {r['localities']}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="none", choices=["none", "ollama", "gemini"])
    ap.add_argument("--model")
    ap.add_argument("--dataset", default="holdout_v1")
    ap.add_argument("--response-format", default="json", choices=["json", "text"])
    ap.add_argument("--tag", default="")
    ap.add_argument("--planner-mode", default="off", choices=["off", "shadow", "assist"],
                    help="query planner (Groq, needs GROQ_API_KEY in .env; without it only gating is measured)")
    ap.add_argument("--planner-model", help="override PLANNER_MODEL")
    ap.add_argument("--planner-max-calls", type=int, help="override PLANNER_MAX_CALLS_PER_DAY for this run")
    ap.add_argument("--planner-min-tokens", type=int, default=2500,
                    help="pace: before a planner call, wait for the provider's token window to reset when fewer "
                         "tokens than this remain (read from its rate-limit headers)")
    args = ap.parse_args()
    cases, manifest = load(args.dataset)
    overrides = {"LLM_PROVIDER": args.provider, "RAG_RESPONSE_FORMAT": args.response_format,
                 "NIVBOT_PLANNER_MODE": args.planner_mode}
    if args.planner_model:
        overrides["PLANNER_MODEL"] = args.planner_model
    if args.planner_max_calls is not None:
        overrides["PLANNER_MAX_CALLS_PER_DAY"] = args.planner_max_calls
    if args.model:
        overrides["OLLAMA_MODEL" if args.provider == "ollama" else "GEMINI_MODEL"] = args.model
    settings = Settings(**overrides)
    pace_planner(settings, args.planner_min_tokens)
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
                         "response_format": args.response_format, "commit": git_commit(),
                         "planner_mode": args.planner_mode,
                         "planner_model": settings.PLANNER_MODEL if args.planner_mode != "off" else None,
                         "planner_reasoning_effort": settings.PLANNER_REASONING_EFFORT if args.planner_mode != "off" else None,
                         "planner_key_present": bool(settings.GROQ_API_KEY)},
              **result}
    RESULTS.mkdir(exist_ok=True)
    name = f"holdout_{args.provider}{'_' + args.model.replace(':', '-') if args.model else ''}" \
           f"{'_' + args.response_format if args.provider != 'none' else ''}" \
           f"{'_planner-' + args.planner_mode if args.planner_mode != 'off' else ''}{'_' + args.tag if args.tag else ''}_{stamp}"
    (RESULTS / f"{name}.json").write_text(json.dumps(report, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    (RESULTS / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"saved {RESULTS / name}.json / .md")


if __name__ == "__main__":
    main()
