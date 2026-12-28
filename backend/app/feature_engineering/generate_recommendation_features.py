"""rent_score and inventory_score. Stage of backend/app/feature_engineering/pipeline.py."""

from backend.app.feature_engineering import pipeline

STAGE = "generate_recommendation_features"


def write(cur) -> int:
    """Delete and rewrite this stage's features on ``cur``; no commit. Returns rows written."""
    written = 0
    cur.execute("""
        DELETE FROM feature_store.locality_feature
        WHERE feature_name IN
        (
            'rent_score',
            'inventory_score'
        );
    """)

    print("rent_score")

    cur.execute("""
    INSERT INTO feature_store.locality_feature
    (
        locality_id,
        feature_name,
        feature_value
    )
    SELECT
        locality_id,
        'rent_score',
        ROUND(
            (
                100 *
                (
                    1 -
                    (
                        feature_value /
                        MAX(feature_value) OVER ()
                    )
                )
            )::numeric,
            2
        )::double precision
    FROM feature_store.locality_feature
    WHERE feature_name='avg_rent';
    """)
    written += cur.rowcount

    print("inventory_score")

    cur.execute("""
    INSERT INTO feature_store.locality_feature
    (
        locality_id,
        feature_name,
        feature_value
    )
    SELECT
        locality_id,
        'inventory_score',
        LEAST(
            feature_value * 3,
            100
        )
    FROM feature_store.locality_feature
    WHERE feature_name='listing_count';
    """)
    written += cur.rowcount

    return written


def generate_recommendation_features() -> dict[str, int]:
    """Refresh this stage and every stage downstream of it, in one committed transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
