"""Methodology routing and retrieval: eval/datasets/methodology_v1.jsonl.

    python -m eval.run_methodology_eval --split dev     # tuning set
    python -m eval.run_methodology_eval --split test    # measure only; never tune on it

Runs the real deterministic NivBot pipeline (LLM_PROVIDER=none, planner off) on the local
database, one fresh conversation per question, and reports per split:

* route: methodology questions routed to the methodology intent;
* retrieval: of those, questions whose knowledge evidence includes a section labelled
  relevant (the pipeline keeps BM25's top 2, plus sections fetched directly);
* false positives: non-methodology questions routed to methodology.

The set was written before the 2026-12-16 routing change. ``dev`` cases may be used to tune;
``test`` cases are only measured, before and after. holdout_v2 is not used.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "eval" / "datasets" / "methodology_v1.jsonl"
RESULTS = ROOT / "eval" / "results"


def run(split: str, label: str = "") -> dict:
    os.environ["LLM_PROVIDER"] = "none"
    os.environ["NIVBOT_PLANNER_MODE"] = "off"
    os.environ["GROQ_API_KEY"] = ""
    sys.path.insert(0, str(ROOT))
    import tests.conftest  # noqa: F401  (DATABASE_URL from .env)
    from backend.app.config import Settings
    from backend.app.database import close_pool, init_pool
    from backend.app.rag.pipeline import ChatInput, NivBotPipeline

    cases = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [c for c in cases if split == "all" or c["split"] == split]
    init_pool()
    try:
        pipeline = NivBotPipeline(Settings(LLM_PROVIDER="none"), record_traces=False, planner=None)
        rows = []
        for c in cases:
            out = pipeline.run(ChatInput(c["q"]))
            chunks = [e["field"] for e in out.evidence if "#" in str(e.get("field", ""))]
            routed = out.intent == "methodology"
            row = {"id": c["id"], "split": c["split"], "q": c["q"], "expect": c["route"], "intent": out.intent,
                   "chunks": chunks}
            if c["route"] == "methodology":
                row["route_ok"] = routed
                row["retrieval_ok"] = routed and bool(set(chunks) & set(c["relevant"]))
            else:
                row["false_positive"] = routed
            rows.append(row)
    finally:
        close_pool()

    pos = [r for r in rows if r["expect"] == "methodology"]
    neg = [r for r in rows if r["expect"] != "methodology"]
    summary = {
        "split": split, "label": label, "cases": len(rows),
        "methodology_cases": len(pos),
        "route_correct": sum(r["route_ok"] for r in pos),
        "retrieval_correct": sum(r["retrieval_ok"] for r in pos),
        "negative_cases": len(neg),
        "false_positive_routes": sum(r["false_positive"] for r in neg),
    }
    return {"summary": summary, "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--label", default="")
    ap.add_argument("--save", action="store_true", help="write the result to eval/results/")
    args = ap.parse_args()
    result = run(args.split, args.label)
    for r in result["rows"]:
        mark = ("ok " if r.get("route_ok") and r.get("retrieval_ok") else
                "RET" if r.get("route_ok") else "RTE" if r["expect"] == "methodology" else
                "FP " if r["false_positive"] else "ok ")
        print(f"{mark} {r['id']:<5} {r['intent']:<20} {r['q'][:60]:<60} {', '.join(r['chunks'][:3])}")
    print(json.dumps(result["summary"], indent=2))
    if args.save:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = RESULTS / f"methodology_{args.split}_{args.label or 'run'}_{stamp}.json"
        path.write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(f"saved {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
