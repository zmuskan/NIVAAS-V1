"""density_score from property_count. Stage of backend/app/feature_engineering/pipeline.py."""

from backend.app.feature_engineering import pipeline

STAGE = "density_feature_generator"


def write(cur) -> int:
    """Delete and rewrite this stage's features on ``cur``; no commit. Returns rows written."""
    written = 0
    print("Deleting old density_score...")

    cur.execute("""
        DELETE FROM feature_store.locality_feature
        WHERE feature_name = 'density_score';
    """)

    print("Generating density_score...")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            locality_id,
            'density_score',

            ROUND(
                (
                    LN(1 + feature_value)
                    /
                    NULLIF(
                        LN(
                            1 + MAX(feature_value) OVER ()
                        ),
                        0
                    )
                    * 100
                )::numeric,
                2
            )::double precision

        FROM feature_store.locality_feature
        WHERE feature_name = 'property_count';
    """)
    written += cur.rowcount

    return written


def generate_density_score() -> dict[str, int]:
    """Refresh this stage and every stage downstream of it, in one committed transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
