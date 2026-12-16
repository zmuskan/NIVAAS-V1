"""Regenerate ``overall_score`` exactly as the deployed data has it.

``overall_score`` is shown by ``/localities`` (Explore page, locality profile)
but no current script writes it: the generator that produced it was rewritten
into the ``final_score`` generator (generate_overall_scores.py) in commit
95a0b40. The formula below is that commit's formula:

    overall_score = 0.40 * family_score + 0.40 * inventory_score + 0.20 * density_score

It was checked against the development database: all 183 stored values match
to within 1e-6. Without this script a freshly built database has no
overall_score at all.

Run after the lifestyle scores (family_score), e.g.:

    python -m backend.app.feature_engineering.generate_legacy_overall_score
"""

from backend.app.database import close_pool, get_connection, init_pool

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


def generate_legacy_overall_score() -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM feature_store.locality_feature WHERE feature_name = 'overall_score'")
            cur.execute(FORMULA_SQL)
            written = cur.rowcount
        conn.commit()
    return written


if __name__ == "__main__":
    from backend.app.write_guard import require_local_database

    require_local_database(script=__file__)
    init_pool()
    try:
        print(f"overall_score written for {generate_legacy_overall_score()} localities")
    finally:
        close_pool()
