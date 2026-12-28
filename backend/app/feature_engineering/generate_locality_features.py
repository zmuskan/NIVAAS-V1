"""Base locality features from the listings: rent statistics, counts and centroids.

First stage of backend/app/feature_engineering/pipeline.py. It deletes and rewrites only
the features it computes (BASE_FEATURES). Every score derived from them is recomputed in
the same transaction by the stages downstream, so running this module on its own can no
longer leave the derived scores stale or remove another feature group.
"""

from backend.app.feature_engineering import pipeline
from backend.app.feature_engineering.pipeline import BASE_FEATURES

STAGE = "generate_locality_features"


def write(cur) -> int:
    """Delete and rewrite the base features on ``cur``; no commit. Returns rows written."""
    written = 0
    print("Clearing old base features...")

    cur.execute("DELETE FROM feature_store.locality_feature WHERE feature_name = ANY(%s)",
                (list(BASE_FEATURES),))

    print("avg_rent")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            p.locality_id,
            'avg_rent',
            AVG(l.rent_amount)::DOUBLE PRECISION
        FROM core.property p
        JOIN core.listing l
            ON p.property_id = l.property_id
        GROUP BY p.locality_id;
    """)
    written += cur.rowcount

    print("min_rent")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            p.locality_id,
            'min_rent',
            MIN(l.rent_amount)::DOUBLE PRECISION
        FROM core.property p
        JOIN core.listing l
            ON p.property_id = l.property_id
        GROUP BY p.locality_id;
    """)
    written += cur.rowcount

    print("max_rent")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            p.locality_id,
            'max_rent',
            MAX(l.rent_amount)::DOUBLE PRECISION
        FROM core.property p
        JOIN core.listing l
            ON p.property_id = l.property_id
        GROUP BY p.locality_id;
    """)
    written += cur.rowcount

    print("listing_count")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            p.locality_id,
            'listing_count',
            COUNT(*)::DOUBLE PRECISION
        FROM core.property p
        JOIN core.listing l
            ON p.property_id = l.property_id
        GROUP BY p.locality_id;
    """)
    written += cur.rowcount

    print("property_count")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            locality_id,
            'property_count',
            COUNT(*)::DOUBLE PRECISION
        FROM core.property
        GROUP BY locality_id;
    """)
    written += cur.rowcount

    print("centroid_lat")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            locality_id,
            'centroid_lat',
            AVG(latitude)::DOUBLE PRECISION
        FROM core.property
        WHERE latitude IS NOT NULL
          AND latitude <> 0
        GROUP BY locality_id;
    """)
    written += cur.rowcount

    print("centroid_lon")

    cur.execute("""
        INSERT INTO feature_store.locality_feature
        (
            locality_id,
            feature_name,
            feature_value
        )
        SELECT
            locality_id,
            'centroid_lon',
            AVG(longitude)::DOUBLE PRECISION
        FROM core.property
        WHERE longitude IS NOT NULL
          AND longitude <> 0
        GROUP BY locality_id;
    """)
    written += cur.rowcount

    return written


def generate_locality_features() -> dict[str, int]:
    """Refresh the base features and every score derived from them, in one transaction."""
    return pipeline.refresh(STAGE)


if __name__ == "__main__":
    pipeline.run_stage_cli(STAGE)
