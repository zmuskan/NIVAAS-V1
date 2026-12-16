"""Regenerate ``overall_score`` exactly as the deployed data has it.

``overall_score`` is shown by ``/localities`` (Explore page, locality profile)
but no current script writes it: the generator that produced it was rewritten
into the ``final_score`` generator (generate_overall_scores.py) in commit
95a0b40. The formula below is that commit's formula:

    overall_score = 0.40 * family_score + 0.40 * inventory_score + 0.20 * density_score

It was checked against the development database: all 183 stored values match
to within 1e-6. Without this script a freshly built database has no
overall_score at all.

A stage of backend/app/feature_engineering/pipeline.py (after the lifestyle scores), e.g.:

    python -m backend.app.feature_engineering.generate_legacy_overall_score
"""

from backend.app.feature_engineering import pipeline

FORMULA_SQL = """
INSERT INTO feature_store.locality_feature (locality_id, feature_name, feature_value)
SELECT f.locality_id,
       'overall_score',
       COALESCE(f.feature_value, 0) * 0.40
     + COALESCE(i.feature_value, 0) * 0.40
     + COALESCE(d.feature_value, 0) * 0.20
FROM feature_store.locality_feature f
LEFT JOIN feature_store.locality_feature i
       ON i.locality_id = f.locality_id AND i.feature_name = 'inventory_score'
LEFT JOIN feature_store.locality_feature d
       ON d.locality_id = f.locality_id AND d.feature_name = 'density_score'
WHERE f.feature_name = 'family_score'
"""


STAGE = "generate_legacy_overall_score"


def write(cur) -> int:
    """Delete and rewrite overall_score on ``cur``; no commit. Returns rows written."""
    cur.execute("DELETE FROM feature_store.locality_feature WHERE feature_name = 'overall_score'")
    cur.execute(FORMULA_SQL)
    return cur.rowcount


def generate_legacy_overall_score() -> dict[str, int]:
    """Refresh overall_score and its dependents, in one committed transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
