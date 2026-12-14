"""Locality accessibility features (methodology ``access-v1``).

For every scored locality (one with a ``final_score``), measure OpenStreetMap
amenities around its verified anchor point (core.locality_anchor) and write
the results to the existing feature store (feature_store.locality_feature),
with a status row for *every* (locality, feature) pair in
feature_store.locality_feature_status.

Rules
* Distances are geodesic metres (PostGIS ``geography``), radii are measured
  from the anchor point. Parks are measured to their outline when OSM has
  one, otherwise to their point.
* Only amenities from the latest *successful* ingestion of their category
  count (stale objects that disappeared from OSM drop out).
* Named amenities of the same type within 40 m of each other count once
  (one facility mapped twice, e.g. as a point and as a building).
* No value is ever written as a stand-in for missing data. Without a usable
  anchor, a failed ingestion, or a search radius that leaves the ingested
  area, the feature gets a status row and no value.
* A count of 0 means "OpenStreetMap lists none in range" (status
  ``zero_in_source``), not "there are none": OSM completeness in Bengaluru is
  not verified.

Only the 183 scored localities get these features, so endpoints that list
"every locality with features" keep returning the same set.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from elt.common.config import Settings
from elt.common.database import get_connection


logger = logging.getLogger(__name__)

CALCULATION_VERSION = "access-v1"
NEAREST_SEARCH_LIMIT_M = 10_000
USABLE_CONFIDENCE = ("high", "medium")
DEDUP_RADIUS_M = 40

AMENITY_TYPES = (
    "metro_station",
    "bus_stop",
    "hospital",
    "clinic",
    "pharmacy",
    "school",
    "college",
    "restaurant",
    "park",
    "supermarket",
    "gym",
)


@dataclass(frozen=True, slots=True)
class FeatureSpec:
    name: str
    category: str
    label: str
    amenity_type: str
    kind: str                 # count | nearest
    radius_m: int
    description: str
    higher_is_better: bool

    @property
    def unit(self) -> str:
        return "count" if self.kind == "count" else "metres"


FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec("metro_stations_1km", "transport", "metro stations within 1 km", "metro_station", "count", 1000,
                "Metro stations (OSM railway=station on the metro network) within 1 km.", True),
    FeatureSpec("nearest_metro_station_m", "transport", "distance to nearest metro station", "metro_station",
                "nearest", NEAREST_SEARCH_LIMIT_M, "Distance to the closest metro station.", False),
    FeatureSpec("bus_stops_500m", "transport", "bus stops within 500 m", "bus_stop", "count", 500,
                "OSM highway=bus_stop nodes and bus stations within 500 m.", True),
    FeatureSpec("hospitals_2km", "healthcare", "hospitals within 2 km", "hospital", "count", 2000,
                "OSM amenity=hospital within 2 km.", True),
    FeatureSpec("nearest_hospital_m", "healthcare", "distance to nearest hospital", "hospital", "nearest",
                NEAREST_SEARCH_LIMIT_M, "Distance to the closest hospital.", False),
    FeatureSpec("clinics_1km", "healthcare", "clinics within 1 km", "clinic", "count", 1000,
                "OSM amenity=clinic or doctors within 1 km.", True),
    FeatureSpec("pharmacies_1km", "healthcare", "pharmacies within 1 km", "pharmacy", "count", 1000,
                "OSM pharmacies within 1 km.", True),
    FeatureSpec("nearest_pharmacy_m", "healthcare", "distance to nearest pharmacy", "pharmacy", "nearest",
                NEAREST_SEARCH_LIMIT_M, "Distance to the closest pharmacy.", False),
    FeatureSpec("schools_2km", "education", "schools within 2 km", "school", "count", 2000,
                "OSM amenity=school within 2 km.", True),
    FeatureSpec("colleges_2km", "education", "colleges and universities within 2 km", "college", "count", 2000,
                "OSM amenity=college or university within 2 km.", True),
    FeatureSpec("restaurants_500m", "lifestyle", "restaurants and cafes within 500 m", "restaurant", "count", 500,
                "OSM restaurants, fast food, food courts and cafes within 500 m.", True),
    FeatureSpec("restaurants_1km", "lifestyle", "restaurants and cafes within 1 km", "restaurant", "count", 1000,
                "OSM restaurants, fast food, food courts and cafes within 1 km.", True),
    FeatureSpec("parks_1km", "lifestyle", "parks within 1 km", "park", "count", 1000,
                "OSM parks and public gardens whose outline (or point) is within 1 km.", True),
    FeatureSpec("parks_2km", "lifestyle", "parks within 2 km", "park", "count", 2000,
                "OSM parks and public gardens whose outline (or point) is within 2 km.", True),
    FeatureSpec("nearest_park_m", "lifestyle", "distance to nearest park", "park", "nearest",
                NEAREST_SEARCH_LIMIT_M, "Distance to the edge of the closest park.", False),
    FeatureSpec("supermarkets_1km", "lifestyle", "grocery stores within 1 km", "supermarket", "count", 1000,
                "OSM supermarkets, grocery, greengrocer and convenience shops within 1 km.", True),
    FeatureSpec("gyms_1km", "lifestyle", "gyms within 1 km", "gym", "count", 1000,
                "OSM fitness centres within 1 km.", True),
)

FEATURE_BY_NAME = {f.name: f for f in FEATURES}

METHODOLOGY = (
    "Geodesic distance (PostGIS geography) from the locality's anchor point (core.locality_anchor, "
    "OSM/Nominatim, confidence high or medium). Amenities: latest successful OSM ingestion of the "
    "category; named same-type amenities within 40 m are counted once. Radii: 500 m (~6 min walk) for "
    "everyday stops and food, 1 km (~12 min walk) for metro, grocery, pharmacy, clinics, parks and gyms, "
    "2 km for schools, colleges and hospitals. Counts reflect what OpenStreetMap lists; completeness "
    "is not verified."
)

# Existing feature-store features, registered so every feature has a unit,
# source and method. Descriptions state what the generators actually do.
EXISTING_DEFINITIONS = (
    ("avg_rent", "housing", "average asking rent", "INR/month",
     "Mean rent_amount of the locality's listings.", "generate_locality_features.py"),
    ("min_rent", "housing", "minimum asking rent", "INR/month",
     "Lowest listing rent.", "generate_locality_features.py"),
    ("max_rent", "housing", "maximum asking rent", "INR/month",
     "Highest listing rent.", "generate_locality_features.py"),
    ("listing_count", "housing", "listings", "count",
     "Number of listings in the locality.", "generate_locality_features.py"),
    ("property_count", "housing", "properties", "count",
     "Number of distinct properties in the locality.", "generate_locality_features.py"),
    ("density_score", "score", "rental-activity (density) score", "score 0-100",
     "Log-scaled property_count normalised to 0-100; measures listing supply, not population or crowding.",
     "density_feature_generator.py"),
    ("rent_score", "score", "affordability score", "score 0-100",
     "Higher for lower average rent (min-max normalised, inverted).", "generate_recommendation_features.py"),
    ("inventory_score", "score", "inventory score", "score 0-100",
     "Listing availability normalised to 0-100.", "generate_recommendation_features.py"),
    ("student_score", "score", "student score", "score 0-100",
     "0.70 * rent_score + 0.30 * inventory_score.", "generate_lifestyle_scores.py"),
    ("family_score", "score", "family score", "score 0-100",
     "Currently a copy of inventory_score.", "generate_lifestyle_scores.py"),
    ("overall_score", "score", "overall score", "score 0-100",
     "0.40 * family_score + 0.40 * inventory_score + 0.20 * density_score (formula of commit 95a0b40).",
     "generate_legacy_overall_score.py"),
    ("final_score", "score", "final (engine) score", "score 0-100",
     "0.30 rent + 0.20 inventory + 0.20 density + 0.15 student + 0.15 family; used by the recommendation engine.",
     "generate_overall_scores.py"),
)


@dataclass(frozen=True, slots=True)
class FeaturePipelineResult:
    localities_processed: int
    features_written: int
    status_counts: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# SQL
# ---------------------------------------------------------------------------

# Latest successful ingestion per category, from the run ledger.
_CATEGORY_RUNS_SQL = """
SELECT DISTINCT ON (c.key)
       c.key AS amenity_type,
       r.pipeline_run_id::text,
       (c.value ->> 'osm_base')::timestamptz AS osm_base,
       r.details -> 'bbox' AS bbox
FROM metadata.pipeline_run r
CROSS JOIN LATERAL jsonb_each(r.details -> 'categories') c
WHERE r.pipeline_name = 'osm_bengaluru_amenity_ingestion'
  AND c.value ->> 'status' = 'completed'
ORDER BY c.key, r.started_at DESC
"""

# Current snapshot: amenities whose last ingestion run is the category's
# latest successful run, deduplicated. Runs once per pipeline execution.
_SNAPSHOT_SQL = f"""
CREATE TEMP TABLE amenity_snapshot ON COMMIT DROP AS
WITH current AS (
    SELECT a.amenity_id, a.amenity_type, a.name, a.geometry, a.footprint
    FROM core.amenity a
    JOIN (SELECT unnest(%(types)s::text[]) AS amenity_type,
                 unnest(%(runs)s::uuid[])  AS run_id) cr
      ON cr.amenity_type = a.amenity_type AND a.pipeline_run_id = cr.run_id
    WHERE a.source = 'OpenStreetMap'
),
clustered AS (
    SELECT c.*,
           CASE WHEN c.name IS NULL THEN NULL
                ELSE ST_ClusterDBSCAN(ST_Transform(c.geometry, 32643), {DEDUP_RADIUS_M}, 1)
                     OVER (PARTITION BY c.amenity_type, lower(c.name)) END AS cluster_id
    FROM current c
)
SELECT amenity_id, amenity_type, geometry, footprint,
       CASE WHEN cluster_id IS NULL THEN amenity_id::text
            ELSE amenity_type || ':' || lower(name) || ':' || cluster_id END AS facility_key
FROM clustered
"""

_COUNT_SQL = """
SELECT la.locality_id::text, COUNT(DISTINCT s.facility_key)
FROM core.locality_anchor la
LEFT JOIN amenity_snapshot s
  ON s.amenity_type = %(type)s
 AND ST_DWithin(COALESCE(s.footprint, s.geometry)::geography, la.anchor::geography, %(radius)s)
WHERE la.locality_id = ANY(%(ids)s::uuid[])
GROUP BY la.locality_id
"""

_NEAREST_SQL = """
SELECT la.locality_id::text,
       (SELECT MIN(ST_Distance(COALESCE(s.footprint, s.geometry)::geography, la.anchor::geography))
        FROM amenity_snapshot s
        WHERE s.amenity_type = %(type)s
          AND ST_DWithin(COALESCE(s.footprint, s.geometry)::geography, la.anchor::geography, %(radius)s))
FROM core.locality_anchor la
WHERE la.locality_id = ANY(%(ids)s::uuid[])
"""

# Is the whole search disc inside the area the category was fetched for?
_INSIDE_BBOX_SQL = """
SELECT la.locality_id::text,
       ST_Covers(
           ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)::geography::geometry,
           ST_Buffer(la.anchor::geography, %(radius)s)::geometry)
FROM core.locality_anchor la
WHERE la.locality_id = ANY(%(ids)s::uuid[])
"""


def register_definitions(conn) -> None:
    for f in FEATURES:
        conn.execute(
            """
            INSERT INTO feature_store.feature_definition (feature_name, category, label, unit, description,
                source, methodology, methodology_version, amenity_types, radius_m, higher_is_better, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (feature_name) DO UPDATE SET
                category = EXCLUDED.category, label = EXCLUDED.label, unit = EXCLUDED.unit,
                description = EXCLUDED.description, source = EXCLUDED.source,
                methodology = EXCLUDED.methodology, methodology_version = EXCLUDED.methodology_version,
                amenity_types = EXCLUDED.amenity_types, radius_m = EXCLUDED.radius_m,
                higher_is_better = EXCLUDED.higher_is_better, updated_at = NOW()
            """,
            (f.name, f.category, f.label, f.unit, f.description,
             "OpenStreetMap contributors (ODbL) via Overpass; anchors via Nominatim",
             METHODOLOGY, CALCULATION_VERSION, [f.amenity_type],
             None if f.kind == "nearest" else f.radius_m, f.higher_is_better),
        )
    for name, cat, label, unit, desc, script in EXISTING_DEFINITIONS:
        conn.execute(
            """
            INSERT INTO feature_store.feature_definition (feature_name, category, label, unit, description,
                source, methodology, methodology_version, higher_is_better, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'housing-v1', %s, NOW())
            ON CONFLICT (feature_name) DO UPDATE SET
                category = EXCLUDED.category, label = EXCLUDED.label, unit = EXCLUDED.unit,
                description = EXCLUDED.description, source = EXCLUDED.source,
                methodology = EXCLUDED.methodology, updated_at = NOW()
            """,
            (name, cat, label, unit, desc, "NIVAAS rental listings (data/raw/rentals/Bangalore_rent.csv)",
             f"backend/app/feature_engineering/{script}",
             None if cat == "housing" else True),
        )


def run_locality_feature_pipeline(settings: Settings) -> FeaturePipelineResult:
    logger.info("Starting NIVAAS locality accessibility features (%s)", CALCULATION_VERSION)
    status_counts: dict[str, int] = {}
    written = 0

    with get_connection(settings) as conn:
        register_definitions(conn)

        scored = conn.execute(
            """
            SELECT l.locality_id::text, la.status, la.confidence, la.anchor IS NOT NULL
            FROM core.locality l
            LEFT JOIN core.locality_anchor la USING (locality_id)
            WHERE EXISTS (SELECT 1 FROM feature_store.locality_feature f
                          WHERE f.locality_id = l.locality_id AND f.feature_name = 'final_score')
            """
        ).fetchall()
        usable = [lid for lid, st, conf, has in scored if st == "resolved" and has and conf in USABLE_CONFIDENCE]
        anchor_reason: dict[str, tuple[str, str]] = {}
        for lid, st, conf, has in scored:
            if lid in usable:
                continue
            if st is None:
                anchor_reason[lid] = ("missing_anchor", "anchor resolution has not been run for this locality")
            elif st == "resolved":
                anchor_reason[lid] = ("low_confidence_anchor",
                                      f"location match confidence is {conf}; not used for measurements")
            else:
                anchor_reason[lid] = ("missing_anchor", str({
                    "unresolved": "no verified OpenStreetMap location found for this name",
                    "corridor": "the name refers to a long road, not a neighbourhood",
                    "ambiguous": "the geocoded point disagrees with the official ward of the same name",
                    "rejected": "the geocoded location failed validation",
                }.get(st, st)))

        runs = {r[0]: r for r in conn.execute(_CATEGORY_RUNS_SQL).fetchall()}
        types = [t for t in AMENITY_TYPES if t in runs]
        conn.execute(_SNAPSHOT_SQL, {"types": types, "runs": [runs[t][1] for t in types]})
        conn.execute("CREATE INDEX ON amenity_snapshot USING GIST ((COALESCE(footprint, geometry)::geography))")
        conn.execute("ANALYZE amenity_snapshot")

        feature_names = [f.name for f in FEATURES]
        all_ids = [lid for lid, *_ in scored]
        conn.execute(
            "DELETE FROM feature_store.locality_feature WHERE feature_name = ANY(%s) AND locality_id = ANY(%s::uuid[])",
            (feature_names, all_ids),
        )
        conn.execute(
            "DELETE FROM feature_store.locality_feature_status WHERE feature_name = ANY(%s) "
            "AND locality_id = ANY(%s::uuid[])", (feature_names, all_ids),
        )

        def put_status(lid: str, fname: str, status: str, reason: str | None, run=None, snap=None) -> None:
            status_counts[status] = status_counts.get(status, 0) + 1
            conn.execute(
                """
                INSERT INTO feature_store.locality_feature_status
                    (locality_id, feature_name, status, reason, methodology_version,
                     source_snapshot_at, pipeline_run_id, computed_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
                """,
                (lid, fname, status, reason, CALCULATION_VERSION, snap, run),
            )

        for spec in FEATURES:
            run = runs.get(spec.amenity_type)
            for lid, (status, reason) in anchor_reason.items():
                put_status(lid, spec.name, status, reason)
            if run is None:
                for lid in usable:
                    put_status(lid, spec.name, "ingestion_failed",
                               f"no successful OpenStreetMap ingestion of {spec.amenity_type} yet")
                continue

            _, run_id, osm_base, bbox = run
            bbox = bbox if isinstance(bbox, dict) else json.loads(bbox)
            inside = dict(conn.execute(_INSIDE_BBOX_SQL, {
                "s": bbox["south"], "w": bbox["west"], "n": bbox["north"], "e": bbox["east"],
                "radius": spec.radius_m, "ids": usable}).fetchall())
            sql = _COUNT_SQL if spec.kind == "count" else _NEAREST_SQL
            values = dict(conn.execute(sql, {"type": spec.amenity_type, "radius": spec.radius_m,
                                             "ids": usable}).fetchall())

            for lid in usable:
                value = values.get(lid)
                covered = inside.get(lid)
                if spec.kind == "nearest" and value is not None and not covered:
                    # The nearest amenity found is trustworthy when the circle out to
                    # it lies inside the ingested area: nothing closer can be missing.
                    covered = conn.execute(_INSIDE_BBOX_SQL, {
                        "s": bbox["south"], "w": bbox["west"], "n": bbox["north"], "e": bbox["east"],
                        "radius": float(value), "ids": [lid]}).fetchone()[1]
                if not covered:
                    searched = f"{float(value):,.0f}" if spec.kind == "nearest" and value is not None else f"{spec.radius_m}"
                    put_status(lid, spec.name, "outside_coverage",
                               f"the {searched} m search area extends beyond the area ingested from OSM",
                               run_id, osm_base)
                    continue
                if spec.kind == "nearest" and value is None:
                    put_status(lid, spec.name, "zero_in_source",
                               f"OpenStreetMap lists no {spec.amenity_type.replace('_', ' ')} within "
                               f"{NEAREST_SEARCH_LIMIT_M // 1000} km", run_id, osm_base)
                    continue
                value = float(value or 0)
                conn.execute(
                    "INSERT INTO feature_store.locality_feature (locality_id, feature_name, feature_value, computed_at) "
                    "VALUES (%s, %s, %s, NOW())",
                    (lid, spec.name, round(value, 1) if spec.kind == "nearest" else value),
                )
                written += 1
                put_status(lid, spec.name, "zero_in_source" if spec.kind == "count" and value == 0 else "ok",
                           "OpenStreetMap lists none in range" if spec.kind == "count" and value == 0 else None,
                           run_id, osm_base)

    result = FeaturePipelineResult(localities_processed=len(scored), features_written=written,
                                   status_counts=status_counts)
    logger.info("Accessibility features: %s", result)
    return result
