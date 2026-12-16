from backend.app.database import (
    init_pool,
    close_pool,
    get_connection,
)


def generate_locality_features():

    with get_connection() as conn:
        with conn.cursor() as cur:

            print("Clearing old features...")

            # Clear every feature this pipeline family regenerates, but keep
            # the OSM accessibility features (elt.features.accessibility):
            # they are recomputed by their own pipeline from different
            # source data, and wiping them here would leave them missing
            # until that pipeline happens to run again.
            cur.execute("SELECT to_regclass('feature_store.feature_definition') IS NOT NULL")
            if cur.fetchone()[0]:
                cur.execute("""
                    DELETE FROM feature_store.locality_feature
                    WHERE feature_name NOT IN (
                        SELECT feature_name
                        FROM feature_store.feature_definition
                        WHERE methodology_version LIKE 'access-%'
                    );
                """)
            else:
                # No feature_definition table (production has none) does not mean no
                # accessibility features: keep them by name.
                from backend.app.rag.access import ACCESS_FEATURES

                cur.execute("DELETE FROM feature_store.locality_feature WHERE feature_name <> ALL(%s)",
                            (list(ACCESS_FEATURES),))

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

    print("Done")


if __name__ == "__main__":
    from backend.app.write_guard import require_local_database

    require_local_database(script=__file__)
    init_pool()

    try:
        generate_locality_features()

    finally:
        close_pool()
