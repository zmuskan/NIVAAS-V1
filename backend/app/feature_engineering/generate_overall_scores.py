"""final_score, the stored locality score. Stage of backend/app/feature_engineering/pipeline.py."""

from backend.app.feature_engineering import pipeline

STAGE = "generate_overall_scores"


def write(cur) -> int:
    """Delete and rewrite this stage's features on ``cur``; no commit. Returns rows written."""
    written = 0
    cur.execute("""
    DELETE
    FROM feature_store.locality_feature
    WHERE feature_name = 'final_score';
    """)

    cur.execute("""
    INSERT INTO feature_store.locality_feature
    (
        locality_id,
        feature_name,
        feature_value
    )

    SELECT

        locality_id,

        'final_score',

        ROUND(
            (
                COALESCE(MAX(
                    CASE
                        WHEN feature_name='rent_score'
                        THEN feature_value
                    END
                ),0) * 0.30

                +

                COALESCE(MAX(
                    CASE
                        WHEN feature_name='inventory_score'
                        THEN feature_value
                    END
                ),0) * 0.20

                +

                COALESCE(MAX(
                    CASE
                        WHEN feature_name='density_score'
                        THEN feature_value
                    END
                ),0) * 0.20

                +

                COALESCE(MAX(
                    CASE
                        WHEN feature_name='student_score'
                        THEN feature_value
                    END
                ),0) * 0.15

                +

                COALESCE(MAX(
                    CASE
                        WHEN feature_name='family_score'
                        THEN feature_value
                    END
                ),0) * 0.15

            )::numeric,
            2
        )

    FROM feature_store.locality_feature

    GROUP BY locality_id;
    """)
    written += cur.rowcount

    return written


def generate_final_scores() -> dict[str, int]:
    """Refresh this stage and every stage downstream of it, in one committed transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
