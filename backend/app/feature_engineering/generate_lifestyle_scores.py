"""student_score and family_score. Stage of backend/app/feature_engineering/pipeline.py."""

from backend.app.feature_engineering import pipeline

STAGE = "generate_lifestyle_scores"


def write(cur) -> int:
    """Delete and rewrite this stage's features on ``cur``; no commit. Returns rows written."""
    written = 0
    print("Removing old lifestyle scores...")

    cur.execute("""
    DELETE
    FROM feature_store.locality_feature
    WHERE feature_name IN (
        'student_score',
        'family_score',
        'professional_score'
    );
    """)

    print("student_score")

    cur.execute("""
    INSERT INTO feature_store.locality_feature
    (
        locality_id,
        feature_name,
        feature_value
    )
    SELECT
        r.locality_id,
        'student_score',
        (
            COALESCE(r.feature_value,0) * 0.70
            +
            COALESCE(i.feature_value,0) * 0.30
        )
    FROM feature_store.locality_feature r

    LEFT JOIN feature_store.locality_feature i
        ON r.locality_id = i.locality_id
        AND i.feature_name='inventory_score'

    WHERE r.feature_name='rent_score';
    """)
    written += cur.rowcount

    print("family_score")

    cur.execute("""
    INSERT INTO feature_store.locality_feature
    (
        locality_id,
        feature_name,
        feature_value
    )
    SELECT
        locality_id,
        'family_score',
        feature_value
    FROM feature_store.locality_feature
    WHERE feature_name='inventory_score';
    """)
    written += cur.rowcount

    # professional_score is no longer written. It copied overall_score, which in the
    # build order does not exist yet at this step, so a clean build never produced it
    # and a rebuild would have copied the previous run's value. Nothing reads it (the
    # engine's "young professional" fit uses density and inventory scores); the
    # DELETE above still clears any stale rows.

    return written


def generate_lifestyle_scores() -> dict[str, int]:
    """Refresh this stage and every stage downstream of it, in one committed transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
