"""Build the production amenity-restoration package from the LOCAL database (read-only).

Production serves the 12 listing-derived score features for 183 localities but none of
the OpenStreetMap layer: no accessibility features, no amenity rows for map markers.
This script exports that layer from the verified local dataset into SQL scripts and a
manifest. It writes nothing to any database, and it refuses to read anything but a local
one. Running the scripts against production is a separate, approved step.

    python -m elt.enrichment.export_production_restoration
        -> data/exports/production_restoration/{00_preflight,10_load_features,11_load_amenities,
           20_verify,90_rollback}.sql, manifest.json

What is loaded (and nothing else):
  feature_store.locality_feature   part 1: the 17 accessibility features (computed 2026-12-13),
                                   mapped to production localities by (name, city), never by id
                                   (locality ids are random UUIDs generated per database). A
                                   target must also carry production's own final_score and the
                                   same stored avg_rent, so it is the same locality, not a namesake.
  core.amenity                     part 2: the OpenStreetMap rows (Overpass, fetched 2026-12-12),
                                   baseline columns only, locality_id NULL, with their local
                                   amenity_id. Rows the classifier mis-filed are left out, and so is
                                   the curated metro list (amenity_type 'metro'): production has its
                                   own copy, and leaving it out means no script touches those rows.
Not loaded: locality anchors (production reads backend/app/data/locality_anchors.json when
core.locality_anchor is absent), the feature-status table (absent on production; the
backend derives status), and every listing-derived score.

Ownership, which is what makes the rollback exact. Each load asserts, inside its own
transaction and before writing, that its ownership set is empty on the target database:
  part 1: no row with any of the 17 accessibility feature names exists, for any locality;
  part 2: no row has an exported amenity_id or an exported (osm_type, osm_id), and no non-metro
          row has a created_at inside the export's window.
It then inserts every row (no skips), and asserts after the insert that the set holds exactly
the export. So after a successful load the set is exactly the rows that load inserted, and the
rollback deletes that set and nothing else. A second run of a load finds its set non-empty and
aborts with no change. The rollback refuses unless it finds each set either empty or exactly
complete.

Every write file is one explicit transaction (BEGIN ... COMMIT); with psql -v ON_ERROR_STOP=1
any error stops before COMMIT, and the server rolls the whole transaction back.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from backend.app.config import settings
from backend.app.rag.access import ACCESS_FEATURES
from backend.app.write_guard import require_local_database

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "exports" / "production_restoration"
CITY = "Bengaluru"
BATCH = 500
LISTING_FEATURES = 183 * 12
# The classifier's known mis-filings (nearby_amenities._MISFILED): excluded at export, so
# production needs no source_category column to filter them.
MISFILED = (("park", "amenity=theatre"), ("supermarket", "amenity=ice_cream"), ("pharmacy", "amenity=fast_food"))
# The curated NIVAAS metro list (synthetic ids, loaded Aug 2026); production holds its own copy.
CURATED = "metro"

_AMENITY_SQL = """
SELECT amenity_id::text, osm_type, osm_id, amenity_type, name, address,
       round(ST_Y(geometry)::numeric, 7) AS lat, round(ST_X(geometry)::numeric, 7) AS lon,
       created_at
FROM core.amenity
WHERE (amenity_type, coalesce(source_category, '')) NOT IN ({misfiled}) AND amenity_type <> %s
ORDER BY amenity_type, osm_type, osm_id, amenity_id
"""

_FEATURE_SQL = """
SELECT l.name, l.city, f.feature_name, f.feature_value, f.computed_at
FROM feature_store.locality_feature f JOIN core.locality l USING (locality_id)
WHERE f.feature_name = ANY(%s)
ORDER BY l.name, f.feature_name
"""

# The identity each target locality must show on production: production's own stored avg_rent
# (listing-derived, untouched by this load) equal to the local one.
_IDENTITY_SQL = """
SELECT l.name, l.city, f.feature_value AS avg_rent
FROM feature_store.locality_feature f JOIN core.locality l USING (locality_id)
WHERE f.feature_name = 'avg_rent' AND l.name = ANY(%s) AND l.city = %s
ORDER BY l.name
"""


def lit(v) -> str:
    """A SQL literal (standard_conforming_strings: backslashes are literal)."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v)
    if isinstance(v, datetime):
        return f"'{v.isoformat()}'::timestamptz"
    s = str(v).replace("\x00", "")
    return "'" + s.replace("'", "''") + "'"


def _values(rows: list[tuple], table: str, cols: str) -> list[str]:
    out = []
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        out.append(f"INSERT INTO {table} ({cols}) VALUES\n" + ",\n".join(
            "(" + ", ".join(lit(v) for v in r) + ")" for r in chunk) + ";")
    return out


def _no_user_triggers(table: str) -> str:
    return (f"SELECT count(*) INTO n FROM pg_trigger WHERE NOT tgisinternal AND tgrelid = '{table}'::regclass;\n"
            f"  IF n > 0 THEN RAISE EXCEPTION '% user trigger(s) on {table}: stop and review', n; END IF;")


def export() -> dict:
    url = settings.DATABASE_URL
    # Reads the local database only; the SQL it writes out is run against production by an operator.
    require_local_database(url, script="export_production_restoration")
    misfiled = ", ".join(f"('{a}', '{b}')" for a, b in MISFILED)
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.read_only = True
        amen = conn.execute(_AMENITY_SQL.format(misfiled=misfiled), (CURATED,)).fetchall()
        excluded = conn.execute(
            f"SELECT count(*) AS n FROM core.amenity WHERE (amenity_type, coalesce(source_category, '')) IN ({misfiled})"
        ).fetchone()["n"]
        curated = conn.execute("SELECT count(*) AS n FROM core.amenity WHERE amenity_type = %s", (CURATED,)).fetchone()["n"]
        feats = conn.execute(_FEATURE_SQL, (list(ACCESS_FEATURES),)).fetchall()
        ident = conn.execute(_IDENTITY_SQL, (sorted({r["name"] for r in feats}), CITY)).fetchall()
    if len({(r["osm_type"], r["osm_id"]) for r in amen}) != len(amen):
        raise SystemExit("duplicate (osm_type, osm_id) in the export")
    if any(r["osm_type"] is None or r["osm_id"] is None for r in amen):
        raise SystemExit("an exported amenity has no OSM key")
    if {r["city"] for r in feats} != {CITY}:
        raise SystemExit("unexpected city in the feature export")
    if len(ident) != len({r["name"] for r in feats}) or len({r["name"] for r in ident}) != len(ident):
        raise SystemExit("every measured locality needs exactly one local avg_rent")
    feature_times = sorted({r["computed_at"] for r in feats})
    if len(feature_times) != 1:
        raise SystemExit("the accessibility features must share one computed_at")

    by_type: dict[str, int] = {}
    for r in amen:
        by_type[r["amenity_type"]] = by_type.get(r["amenity_type"], 0) + 1
    by_feature: dict[str, int] = {}
    for r in feats:
        by_feature[r["feature_name"]] = by_feature.get(r["feature_name"], 0) + 1
    localities = sorted({r["name"] for r in feats})
    computed_at = lit(feature_times[0])
    window_lo, window_hi = min(r["created_at"] for r in amen), max(r["created_at"] for r in amen)
    window = f"created_at BETWEEN {lit(window_lo)} AND {lit(window_hi)}"
    n_amen, n_feat, n_loc = len(amen), len(feats), len(localities)
    feature_list = ", ".join(lit(f) for f in ACCESS_FEATURES)

    amen_rows = [(r["amenity_id"], r["osm_type"], r["osm_id"], r["amenity_type"], r["name"], r["address"],
                  float(r["lat"]), float(r["lon"]), r["created_at"]) for r in amen]
    feat_rows = [(r["name"], r["city"], r["feature_name"], r["feature_value"], r["computed_at"]) for r in feats]
    identity_values = ", ".join(f"({lit(r['name'])}, {lit(r['city'])}, {lit(r['avg_rent'])})" for r in ident)
    # A target locality: unique (name, city), scored on this database, the same stored avg_rent.
    identity_join = """core.locality l
       JOIN feature_store.locality_feature s ON s.locality_id = l.locality_id AND s.feature_name = 'final_score'
       JOIN feature_store.locality_feature ar ON ar.locality_id = l.locality_id AND ar.feature_name = 'avg_rent'"""
    # Part 2's ownership set on the target: non-curated rows created inside the export's window.
    owned_amenity = f"amenity_type <> {lit(CURATED)} AND {window}"

    staging_amenity = [
        "CREATE TEMP TABLE restore_amenity (amenity_id uuid PRIMARY KEY, osm_type varchar(20) NOT NULL,"
        " osm_id bigint NOT NULL, amenity_type varchar(50) NOT NULL, name text, address text,"
        " lat double precision NOT NULL, lon double precision NOT NULL, created_at timestamptz NOT NULL)"
        " ON COMMIT DROP;",
        *_values(amen_rows, "restore_amenity",
                 "amenity_id, osm_type, osm_id, amenity_type, name, address, lat, lon, created_at"),
    ]
    staging_feature = [
        "CREATE TEMP TABLE restore_feature (name text NOT NULL, city text NOT NULL, feature_name text NOT NULL,"
        " feature_value double precision NOT NULL, computed_at timestamptz NOT NULL) ON COMMIT DROP;",
        *_values(feat_rows, "restore_feature", "name, city, feature_name, feature_value, computed_at"),
        "CREATE TEMP TABLE restore_identity (name text PRIMARY KEY, city text NOT NULL,"
        " avg_rent double precision NOT NULL) ON COMMIT DROP;",
        *_values([(r["name"], r["city"], r["avg_rent"]) for r in ident], "restore_identity", "name, city, avg_rent"),
    ]

    preflight = f"""-- NIVAAS production amenity restoration: PREFLIGHT. Read-only: one SELECT, changes nothing.
-- Run first, in the Supabase SQL editor or psql.
-- Steps 1-5 must read 'ok' before 10_load_features.sql; steps 6-9 must also read 'ok' before
-- 11_load_amenities.sql. Steps 10-12 are informational. Each load repeats its own checks inside its
-- transaction before writing, so a stale preflight cannot cause a bad write.
WITH local_identity(name, city, avg_rent) AS (VALUES {identity_values}),
target AS (
  SELECT li.name,
         (SELECT count(*) FROM core.locality l WHERE l.name = li.name AND l.city = li.city) AS same_name,
         (SELECT count(*) FROM {identity_join}
           WHERE l.name = li.name AND l.city = li.city AND abs(ar.feature_value - li.avg_rent) < 0.5) AS same_locality
  FROM local_identity li)
SELECT 1 AS step, 'feature table columns' AS check,
       CASE WHEN count(*) = 4 THEN 'ok' ELSE 'STOP: missing ' || (4 - count(*)) || ' column(s)' END AS result
  FROM information_schema.columns WHERE table_schema = 'feature_store' AND table_name = 'locality_feature'
   AND column_name IN ('locality_id','feature_name','feature_value','computed_at')
UNION ALL
SELECT 2, 'no accessibility feature rows exist (any locality)',
       CASE WHEN count(*) = 0 THEN 'ok'
            ELSE 'STOP: ' || count(*) || ' rows already present; part 1 would abort' END
  FROM feature_store.locality_feature WHERE feature_name IN ({feature_list})
UNION ALL
SELECT 3, 'each of the {n_loc} measured locality names is unique on (name, city)',
       CASE WHEN count(*) FILTER (WHERE same_name <> 1) = 0 THEN 'ok'
            ELSE 'STOP: ' || string_agg(name || ' x' || same_name, ', ') FILTER (WHERE same_name <> 1) END
  FROM target
UNION ALL
SELECT 4, 'each is the same scored locality (final_score present, avg_rent equal)',
       CASE WHEN count(*) FILTER (WHERE same_locality <> 1) = 0 THEN 'ok'
            ELSE 'STOP: ' || string_agg(name, ', ') FILTER (WHERE same_locality <> 1) END
  FROM target
UNION ALL
SELECT 5, 'no user triggers on feature_store.locality_feature',
       CASE WHEN count(*) = 0 THEN 'ok' ELSE 'STOP: ' || string_agg(tgname, ', ') END
  FROM pg_trigger WHERE NOT tgisinternal AND tgrelid = 'feature_store.locality_feature'::regclass
UNION ALL
SELECT 6, 'amenity baseline columns',
       CASE WHEN count(*) = 9 THEN 'ok' ELSE 'STOP: missing ' || (9 - count(*)) || ' column(s)' END
  FROM information_schema.columns WHERE table_schema = 'core' AND table_name = 'amenity'
   AND column_name IN ('amenity_id','locality_id','osm_type','osm_id','amenity_type','name','address','geometry','created_at')
UNION ALL
SELECT 7, 'amenity.locality_id nullable (needed only by part 2)',
       CASE WHEN bool_and(is_nullable = 'YES') THEN 'ok'
            ELSE 'NOT NULL: run part 1 only; part 2 would abort (decision D2)' END
  FROM information_schema.columns WHERE table_schema = 'core' AND table_name = 'amenity' AND column_name = 'locality_id'
UNION ALL
SELECT 8, 'no amenity rows other than the curated metro list, and no user triggers on core.amenity',
       CASE WHEN (SELECT count(*) FROM core.amenity WHERE amenity_type <> {lit(CURATED)}) = 0
             AND (SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgrelid = 'core.amenity'::regclass) = 0
            THEN 'ok'
            ELSE 'STOP: ' || (SELECT count(*) FROM core.amenity WHERE amenity_type <> {lit(CURATED)})
                 || ' non-metro rows, ' || (SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal
                                            AND tgrelid = 'core.amenity'::regclass) || ' user triggers' END
UNION ALL
SELECT 9, 'PostGIS functions used by part 2 resolve on this search_path',
       CASE WHEN to_regprocedure('st_makepoint(double precision,double precision)') IS NOT NULL
             AND to_regprocedure('st_setsrid(geometry,integer)') IS NOT NULL THEN 'ok'
            ELSE 'STOP: ST_MakePoint/ST_SetSRID not found; part 2 would abort' END
UNION ALL
SELECT 10, 'curated metro rows (informational; no script reads, writes or deletes them)',
       (SELECT count(*) FROM core.amenity WHERE amenity_type = {lit(CURATED)})::text
UNION ALL
SELECT 11, 'listing-derived features (informational; must stay {LISTING_FEATURES})',
       (SELECT count(*) FROM feature_store.locality_feature WHERE feature_name NOT IN ({feature_list}))::text
UNION ALL
SELECT 12, 'target tables in a logical-replication publication, e.g. Supabase Realtime (informational)',
       coalesce((SELECT string_agg(DISTINCT pubname || ':' || schemaname || '.' || tablename, ', ')
                   FROM pg_publication_tables
                  WHERE (schemaname, tablename) IN (('core', 'amenity'), ('feature_store', 'locality_feature'))), 'none')
ORDER BY 1;
"""

    features_load = "\n".join([
        "-- NIVAAS production amenity restoration, part 1 of 2: ACCESSIBILITY FEATURES. Needs no schema change.",
        "--   psql \"$DATABASE_URL\" -v ON_ERROR_STOP=1 -f 10_load_features.sql",
        f"-- Inserts exactly {n_feat} feature_store.locality_feature rows for {n_loc} localities, skips none, and",
        "-- writes nothing else. Any failed check raises before COMMIT and the whole transaction rolls back.",
        "-- A second run finds the rows present and aborts with no change.",
        "BEGIN;",
        "SET LOCAL statement_timeout = '5min';",
        "SET LOCAL lock_timeout = '10s';",
        *staging_feature,
        f"""DO $$
DECLARE n int; bad text;
BEGIN
  SELECT count(*) INTO n FROM restore_feature; IF n <> {n_feat} THEN RAISE EXCEPTION 'staging feature rows % <> {n_feat}', n; END IF;
  SELECT count(*) INTO n FROM restore_identity; IF n <> {n_loc} THEN RAISE EXCEPTION 'staging identities % <> {n_loc}', n; END IF;
  {_no_user_triggers('feature_store.locality_feature')}
  -- Ownership set empty: no row with these 17 feature names exists, for any locality.
  SELECT count(*) INTO n FROM feature_store.locality_feature WHERE feature_name IN ({feature_list});
  IF n <> 0 THEN RAISE EXCEPTION '% accessibility rows already present: nothing inserted', n; END IF;
  SELECT string_agg(i.name, ', ') INTO bad FROM restore_identity i
   WHERE (SELECT count(*) FROM core.locality l WHERE l.name = i.name AND l.city = i.city) <> 1
      OR (SELECT count(*) FROM {identity_join}
           WHERE l.name = i.name AND l.city = i.city AND abs(ar.feature_value - i.avg_rent) < 0.5) <> 1;
  IF bad IS NOT NULL THEN RAISE EXCEPTION 'not the same scored locality on this database: %', bad; END IF;
END $$;""",
        """INSERT INTO feature_store.locality_feature (locality_id, feature_name, feature_value, computed_at)
SELECT l.locality_id, r.feature_name, r.feature_value, r.computed_at
FROM restore_feature r JOIN core.locality l ON l.name = r.name AND l.city = r.city;""",
        f"""DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM feature_store.locality_feature WHERE feature_name IN ({feature_list});
  IF n <> {n_feat} THEN RAISE EXCEPTION 'post-load: % accessibility rows in total, expected {n_feat}', n; END IF;
  SELECT count(*) INTO n FROM feature_store.locality_feature f JOIN core.locality l USING (locality_id)
    JOIN restore_feature r ON r.name = l.name AND r.city = l.city AND r.feature_name = f.feature_name
     AND r.feature_value = f.feature_value AND r.computed_at = f.computed_at;
  IF n <> {n_feat} THEN RAISE EXCEPTION 'post-load: % of {n_feat} accessibility rows match the export', n; END IF;
  SELECT count(*) INTO n FROM feature_store.locality_feature WHERE feature_name NOT IN ({feature_list});
  IF n <> {LISTING_FEATURES} THEN RAISE EXCEPTION 'post-load: listing-derived features changed (% rows)', n; END IF;
  RAISE NOTICE 'part 1 verified: {n_feat} accessibility rows inserted';
END $$;""",
        "COMMIT;",
    ])

    amenities_load = "\n".join([
        "-- NIVAAS production amenity restoration, part 2 of 2: AMENITY ROWS for the map markers.",
        "-- Needs core.amenity.locality_id to be nullable already; aborts with no change otherwise.",
        "--   psql \"$DATABASE_URL\" -v ON_ERROR_STOP=1 -f 11_load_amenities.sql",
        f"-- Inserts exactly {n_amen} core.amenity rows (OpenStreetMap only, locality_id NULL), skips none, and",
        "-- writes nothing else; the curated metro rows already on the database are not read or written.",
        "-- Any failed check raises before COMMIT and the whole transaction rolls back. A second run aborts.",
        "BEGIN;",
        "SET LOCAL statement_timeout = '5min';",
        "SET LOCAL lock_timeout = '10s';",
        *staging_amenity,
        f"""DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM restore_amenity; IF n <> {n_amen} THEN RAISE EXCEPTION 'staging amenity rows % <> {n_amen}', n; END IF;
  SELECT count(*) INTO n FROM restore_amenity WHERE amenity_type = {lit(CURATED)} OR NOT ({window});
  IF n <> 0 THEN RAISE EXCEPTION 'staging holds % rows outside the export window', n; END IF;
  SELECT count(*) INTO n FROM information_schema.columns WHERE table_schema = 'core' AND table_name = 'amenity'
     AND column_name = 'locality_id' AND is_nullable = 'NO';
  IF n > 0 THEN RAISE EXCEPTION 'core.amenity.locality_id is NOT NULL on this database: stop (see plan, decision D2)'; END IF;
  {_no_user_triggers('core.amenity')}
  -- Ownership set empty: no exported id, no exported OSM key, no non-metro row in the export window.
  SELECT count(*) INTO n FROM core.amenity a JOIN restore_amenity r ON r.amenity_id = a.amenity_id;
  IF n <> 0 THEN RAISE EXCEPTION '% exported amenity ids already present: nothing inserted', n; END IF;
  SELECT count(*) INTO n FROM core.amenity a JOIN restore_amenity r ON r.osm_type = a.osm_type AND r.osm_id = a.osm_id;
  IF n <> 0 THEN RAISE EXCEPTION '% exported OSM objects already present: nothing inserted', n; END IF;
  SELECT count(*) INTO n FROM core.amenity WHERE {owned_amenity};
  IF n <> 0 THEN RAISE EXCEPTION '% non-metro rows already inside the export window: nothing inserted', n; END IF;
END $$;""",
        """INSERT INTO core.amenity (amenity_id, locality_id, osm_type, osm_id, amenity_type, name, address,
                         latitude, longitude, geometry, created_at)
SELECT r.amenity_id, NULL, r.osm_type, r.osm_id, r.amenity_type, r.name, r.address,
       round(r.lat::numeric, 6), round(r.lon::numeric, 6), ST_SetSRID(ST_MakePoint(r.lon, r.lat), 4326), r.created_at
FROM restore_amenity r;""",
        f"""DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM core.amenity WHERE {owned_amenity};
  IF n <> {n_amen} THEN RAISE EXCEPTION 'post-load: % non-metro rows in the export window, expected {n_amen}', n; END IF;
  SELECT count(*) INTO n FROM core.amenity a JOIN restore_amenity r ON r.amenity_id = a.amenity_id
     AND a.locality_id IS NULL AND a.osm_type = r.osm_type AND a.osm_id = r.osm_id
     AND a.amenity_type = r.amenity_type AND a.created_at = r.created_at;
  IF n <> {n_amen} THEN RAISE EXCEPTION 'post-load: % of {n_amen} rows match the export', n; END IF;
  RAISE NOTICE 'part 2 verified: {n_amen} amenity rows inserted';
END $$;""",
        "COMMIT;",
    ])

    type_values = ", ".join(f"({lit(t)}, {n})" for t, n in sorted(by_type.items()))
    verify = f"""-- NIVAAS production amenity restoration: VERIFY. Read-only: SELECTs only, changes nothing.
-- Part 1 (after 10_load_features.sql): every row must read 'ok'.
SELECT 'accessibility rows (any locality)' AS check, count(*) AS actual, {n_feat} AS expected,
       CASE WHEN count(*) = {n_feat} THEN 'ok' ELSE 'MISMATCH' END AS result
  FROM feature_store.locality_feature WHERE feature_name IN ({feature_list})
UNION ALL SELECT 'accessibility rows with this export''s computed_at', count(*), {n_feat},
       CASE WHEN count(*) = {n_feat} THEN 'ok' ELSE 'MISMATCH' END
  FROM feature_store.locality_feature WHERE feature_name IN ({feature_list}) AND computed_at = {computed_at}
UNION ALL SELECT 'measured localities', count(DISTINCT locality_id), {n_loc},
       CASE WHEN count(DISTINCT locality_id) = {n_loc} THEN 'ok' ELSE 'MISMATCH' END
  FROM feature_store.locality_feature WHERE feature_name = 'restaurants_1km'
UNION ALL SELECT 'measured localities that are scored', count(DISTINCT f.locality_id), {n_loc},
       CASE WHEN count(DISTINCT f.locality_id) = {n_loc} THEN 'ok' ELSE 'MISMATCH' END
  FROM feature_store.locality_feature f JOIN feature_store.locality_feature s
    ON s.locality_id = f.locality_id AND s.feature_name = 'final_score'
 WHERE f.feature_name = 'restaurants_1km'
UNION ALL SELECT 'listing-derived features (unchanged)', count(*), {LISTING_FEATURES},
       CASE WHEN count(*) = {LISTING_FEATURES} THEN 'ok' ELSE 'MISMATCH' END
  FROM feature_store.locality_feature WHERE feature_name NOT IN ({feature_list});
-- Spot check against local values (Koramangala, measured 2026-12-13: nearest_metro_station_m 2153.2,
-- parks_1km 33, restaurants_1km 242):
SELECT l.name, f.feature_name, f.feature_value FROM feature_store.locality_feature f JOIN core.locality l USING (locality_id)
 WHERE l.name = 'Koramangala' AND f.feature_name IN ('restaurants_1km', 'parks_1km', 'nearest_metro_station_m') ORDER BY 2;

-- Part 2 (after 11_load_amenities.sql; before it, every row reads MISMATCH): every row must read 'ok'.
SELECT t.amenity_type, coalesce(a.n, 0) AS actual, t.expected,
       CASE WHEN coalesce(a.n, 0) = t.expected THEN 'ok' ELSE 'MISMATCH' END AS result
  FROM (VALUES {type_values}) t(amenity_type, expected)
  LEFT JOIN (SELECT amenity_type, count(*) n FROM core.amenity WHERE {owned_amenity} GROUP BY 1) a USING (amenity_type)
UNION ALL SELECT 'all loaded rows', count(*), {n_amen}, CASE WHEN count(*) = {n_amen} THEN 'ok' ELSE 'MISMATCH' END
  FROM core.amenity WHERE {owned_amenity}
UNION ALL SELECT 'loaded rows with a locality_id (must be 0)', count(*), 0, CASE WHEN count(*) = 0 THEN 'ok' ELSE 'MISMATCH' END
  FROM core.amenity WHERE {owned_amenity} AND locality_id IS NOT NULL
ORDER BY 1;
-- Curated metro rows: must equal preflight step 10 (no script touches them).
SELECT 'curated metro rows' AS check, count(*) AS actual FROM core.amenity WHERE amenity_type = {lit(CURATED)};
-- Then through the API: GET /localities/Koramangala (amenity_measured true) and, with the new backend,
-- GET /localities/Koramangala/amenities?categories=food&radius=1000 (after part 2: available true,
-- about 240 food places; after part 1 alone: available false, "Mapped amenity records are not loaded").
"""

    ids = [(r["amenity_id"],) for r in amen]
    rollback = "\n".join([
        "-- NIVAAS production amenity restoration: ROLLBACK. Removes exactly what the two load files inserted.",
        "--   psql \"$DATABASE_URL\" -v ON_ERROR_STOP=1 -f 90_rollback.sql",
        "-- Deletes only rows in a load's ownership set, and only when that set is either empty (that part was",
        "-- never loaded: deletes nothing) or exactly complete (that part was loaded: deletes all of it).",
        "-- Any other state raises before COMMIT and nothing is deleted. Curated metro rows are never matched.",
        f"--   part 1 set: the 17 accessibility feature names with computed_at = {feature_times[0].isoformat()}",
        f"--   part 2 set: the {n_amen} exported amenity_id values, and only while the row is non-metro, has",
        "--               locality_id NULL and a created_at inside the export window",
        "BEGIN;",
        "SET LOCAL statement_timeout = '5min';",
        "SET LOCAL lock_timeout = '10s';",
        "CREATE TEMP TABLE restore_ids (amenity_id uuid PRIMARY KEY) ON COMMIT DROP;",
        *_values(ids, "restore_ids", "amenity_id"),
        f"""DO $$
DECLARE n int; f int; o int;
BEGIN
  SELECT count(*) INTO n FROM restore_ids; IF n <> {n_amen} THEN RAISE EXCEPTION 'staging ids % <> {n_amen}', n; END IF;
  SELECT count(*) INTO f FROM feature_store.locality_feature
   WHERE feature_name IN ({feature_list}) AND computed_at = {computed_at};
  IF f NOT IN (0, {n_feat}) THEN RAISE EXCEPTION 'part 1 set holds % rows, expected 0 or {n_feat}: nothing deleted', f; END IF;
  SELECT count(*) INTO o FROM core.amenity a JOIN restore_ids i USING (amenity_id);
  SELECT count(*) INTO n FROM core.amenity a JOIN restore_ids i USING (amenity_id)
   WHERE a.{owned_amenity} AND a.locality_id IS NULL;
  IF n <> o THEN RAISE EXCEPTION '% rows carry an exported id but are not ones part 2 inserted: nothing deleted', o - n; END IF;
  IF n NOT IN (0, {n_amen}) THEN RAISE EXCEPTION 'part 2 set holds % rows, expected 0 or {n_amen}: nothing deleted', n; END IF;
  RAISE NOTICE 'rollback will delete % accessibility rows and % amenity rows', f, n;
END $$;""",
        f"""DELETE FROM feature_store.locality_feature
 WHERE feature_name IN ({feature_list}) AND computed_at = {computed_at};""",
        f"""DELETE FROM core.amenity a USING restore_ids i
 WHERE a.amenity_id = i.amenity_id AND a.{owned_amenity} AND a.locality_id IS NULL;""",
        f"""DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM feature_store.locality_feature WHERE feature_name IN ({feature_list}) AND computed_at = {computed_at};
  IF n <> 0 THEN RAISE EXCEPTION 'post-rollback: % accessibility rows remain', n; END IF;
  SELECT count(*) INTO n FROM core.amenity a JOIN restore_ids i USING (amenity_id);
  IF n <> 0 THEN RAISE EXCEPTION 'post-rollback: % exported amenity rows remain', n; END IF;
  SELECT count(*) INTO n FROM feature_store.locality_feature WHERE feature_name NOT IN ({feature_list});
  IF n <> {LISTING_FEATURES} THEN RAISE EXCEPTION 'post-rollback: listing-derived features changed (% rows)', n; END IF;
  RAISE NOTICE 'rollback verified';
END $$;""",
        "COMMIT;",
    ])

    OUT.mkdir(parents=True, exist_ok=True)
    files = {"00_preflight.sql": preflight, "10_load_features.sql": features_load + "\n",
             "11_load_amenities.sql": amenities_load + "\n", "20_verify.sql": verify,
             "90_rollback.sql": rollback + "\n"}
    for name in ("10_load.sql",):  # superseded by the two-part load
        (OUT / name).unlink(missing_ok=True)
    for name, text in files.items():
        (OUT / name).write_bytes(text.encode("utf-8"))
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_database": "local nivaas (read-only)",
        "part1_feature_rows": n_feat, "part1_feature_rows_by_feature": by_feature, "part1_localities": n_loc,
        "part1_computed_at": feature_times[0].isoformat(),
        "part2_amenity_rows": n_amen, "part2_amenity_rows_by_type": by_type,
        "part2_created_at_window": [window_lo.isoformat(), window_hi.isoformat()],
        "not_exported": {"misfiled_amenities": excluded,
                         "curated_metro_rows": curated,
                         "reason_curated_metro": "production holds its own copy; leaving them out means no script "
                                                 "reads, writes or deletes those rows"},
        "provenance": {
            "osm_amenities": "OpenStreetMap via the Overpass API, fetched 2026-12-12 (ODbL, © OpenStreetMap contributors)",
            "accessibility_features": "computed 2026-12-13 from those OpenStreetMap amenities (metro features from the metro_station rows, not the curated list) and the verified anchors",
            "anchors": "103 resolved high/medium OSM/Nominatim anchors, verified 2026-12-13; shipped in "
                       "backend/app/data/locality_anchors.json, not loaded into the database",
        },
        "sha256": {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in files.items()},
    }
    (OUT / "manifest.json").write_bytes((json.dumps(manifest, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return manifest


if __name__ == "__main__":
    m = export()
    print(json.dumps({k: m[k] for k in ("part1_feature_rows", "part1_localities", "part2_amenity_rows",
                                        "part2_created_at_window", "not_exported")}, indent=1))
    print(f"wrote {OUT}")
