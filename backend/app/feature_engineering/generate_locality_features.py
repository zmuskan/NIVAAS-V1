"""Base locality features from the listings: rent statistics, counts and centroids.

Deletes and rewrites only the features it computes (BASE_FEATURES). Every derived score
(rent, inventory, density, student, family, overall, final) is left in place and is
recomputed by the generators that follow it in db/build_local.py's CORE_STEPS, each of
which deletes and rewrites only its own features. Run on its own, this script therefore
cannot remove another feature group; the derived scores just keep their previous values
until the later steps run.
"""

from backend.app.database import (
    init_pool,
    close_pool,
    get_connection,
)

BASE_FEATURES = ("avg_rent", "min_rent", "max_rent", "listing_count", "property_count",
                 "centroid_lat", "centroid_lon")


def generate_locality_features():

    with get_connection() as conn:
        with conn.cursor() as cur:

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

            print("metro_count skipped")

        conn.commit()

    print("Done. Derived scores were not recomputed: run the later CORE_STEPS of db/build_local.py "
          "(or the whole build) to bring them in line with these base features.")


if __name__ == "__main__":
    from backend.app.write_guard import require_local_database

    require_local_database(script=__file__)
    init_pool()

    try:
        generate_locality_features()

    finally:
        close_pool()
