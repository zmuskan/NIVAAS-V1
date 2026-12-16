"""The methodology corpus must state the numbers the code actually uses.

NivBot answers "how is the score calculated?" from backend/app/rag/knowledge/*.md.
If a weight or threshold changes in code, these tests fail until the document
(and therefore the retrieved chunk) is updated too. See docs/05_RAG_ARCHITECTURE.md
"Keeping the methodology in step with the code".
"""

from __future__ import annotations

import re
from pathlib import Path

from backend.app.rag.knowledge import KnowledgeBase, corpus_version, load_chunks
from backend.app.services.recommendation_service import (COMMUTE_BONUS, MIN_LISTINGS, MIN_LISTINGS_BUDGET_CAP,
                                                         WEIGHTS, WORK_CLUSTERS)

ROOT = Path(__file__).resolve().parents[3]
KB = KnowledgeBase()


def _text(chunk_id: str) -> str:
    chunk = KB.by_id(chunk_id)
    assert chunk is not None, chunk_id
    return chunk.text


def _coefficients(formula_line: str) -> list[float]:
    return [float(x) for x in re.findall(r"(\d\.\d+)\s*×", formula_line)]


def test_match_score_weights_and_thresholds_match_the_engine():
    text = _text("scoring#recommendation-engine-personalised-ranking")
    step2 = next(line for line in text.splitlines() if line.startswith("Step 2"))
    assert _coefficients(step2) == [WEIGHTS[k] for k in ("platform", "lifestyle", "priority", "budget", "inventory")]
    assert f"commute bonus of {COMMUTE_BONUS}" in step2
    assert f"fewer than {MIN_LISTINGS} listings" in text
    assert f"below {MIN_LISTINGS_BUDGET_CAP:,}" in text
    assert f"+{COMMUTE_BONUS}" in _text("scoring#commute-bonus")


def test_stored_final_score_weights_match_the_feature_script():
    sql = (ROOT / "backend/app/feature_engineering/generate_overall_scores.py").read_text(encoding="utf-8")
    final_sql = sql.split("'final_score'", 1)[1].split("::numeric", 1)[0]
    pairs = re.findall(r"feature_name='(\w+)'.*?\*\s*(\d\.\d+)", final_sql, flags=re.S)
    code = {name: float(w) for name, w in pairs}
    assert abs(sum(code.values()) - 1.0) < 1e-9
    doc = _text("scoring#final-score-platform-composite")
    formula = next(line for line in doc.splitlines() if line.startswith("Formula:"))
    documented = {name: float(w) for w, name in re.findall(r"(\d\.\d+)\s*×\s*(\w+)", formula)}
    assert documented == code


def test_commute_clusters_named_in_the_document_exist():
    text = _text("scoring#commute-bonus")
    for name in ("Koramangala", "Hsr Layout", "Btm Layout", "Kadugodi", "Mahadevapura"):
        assert name in text and any(name in members for members in WORK_CLUSTERS.values())


def test_chunks_carry_provenance_and_a_stable_version():
    chunks = load_chunks()
    assert all(c.source.startswith("backend/app/rag/knowledge/") and c.source.endswith(".md") for c in chunks)
    assert all((ROOT / c.source).exists() for c in chunks)
    assert corpus_version(chunks) == KB.version == corpus_version(list(reversed(chunks)))
    edited = [chunks[0].__class__(chunks[0].chunk_id, chunks[0].doc, chunks[0].title, chunks[0].text + " x",
                                  chunks[0].source)] + chunks[1:]
    assert corpus_version(edited) != KB.version
