-- ============================================================
-- NIVAAS
-- 004 Urban intelligence layer
--
-- Adds what accessibility features need, without changing any existing
-- column or row:
--   * core.locality_anchor        - one verified reference point (and, when
--                                   available, a polygon) per locality, with
--                                   source, confidence and match evidence
--   * provenance on core.amenity  - source, raw tags, run, first/last seen
--   * feature_store.feature_definition     - unit, source and method for
--                                   each feature
--   * feature_store.locality_feature_status - why a feature has (or has
--                                   no) value, so missing never becomes 0
-- Additive and idempotent.
-- ============================================================

-- ------------------------------------------------------------
-- Locality anchors
-- ------------------------------------------------------------
-- core.locality.boundary/centroid are NOT NULL and hold EMPTY geometries for
-- the 183 scored localities. Rather than overloading those columns with
-- geocoded points (a point is not a boundary), anchors live in their own
-- table keyed by the stable locality_id.

CREATE TABLE IF NOT EXISTS core.locality_anchor (
    locality_id      UUID PRIMARY KEY
                     REFERENCES core.locality(locality_id) ON DELETE CASCADE,

    -- resolved = usable anchor; the other states record why there is none
    status           VARCHAR(30) NOT NULL,
    anchor           GEOMETRY(POINT, 4326),
    boundary         GEOMETRY(MULTIPOLYGON, 4326),
    anchor_type      VARCHAR(30),          -- osm_place_node | osm_area_label | osm_area_centroid
    confidence       VARCHAR(10),          -- high | medium | low

    source           VARCHAR(50) NOT NULL DEFAULT 'OpenStreetMap/Nominatim',
    source_osm_type  VARCHAR(20),
    source_osm_id    BIGINT,
    source_name      TEXT,                 -- name of the matched OSM object
    source_class     VARCHAR(50),
    source_type      VARCHAR(50),
    query_used       TEXT,
    match_evidence   JSONB NOT NULL DEFAULT '{}'::JSONB,

    pipeline_run_id  UUID,
    retrieved_at     TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_locality_anchor_status CHECK (status IN (
        'resolved', 'unresolved', 'rejected', 'corridor', 'ambiguous')),
    CONSTRAINT chk_locality_anchor_confidence CHECK (
        confidence IS NULL OR confidence IN ('high', 'medium', 'low')),
    CONSTRAINT chk_locality_anchor_resolved CHECK (
        status <> 'resolved' OR (anchor IS NOT NULL AND confidence IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_locality_anchor_point
    ON core.locality_anchor USING GIST (anchor);

CREATE INDEX IF NOT EXISTS idx_locality_anchor_point_geog
    ON core.locality_anchor USING GIST ((anchor::geography));

-- ------------------------------------------------------------
-- Amenity provenance
-- ------------------------------------------------------------

ALTER TABLE core.amenity
    ADD COLUMN IF NOT EXISTS source          VARCHAR(50),
    ADD COLUMN IF NOT EXISTS source_category VARCHAR(100),   -- the OSM key=value that classified it
    ADD COLUMN IF NOT EXISTS tags            JSONB,
    ADD COLUMN IF NOT EXISTS footprint       GEOMETRY(GEOMETRY, 4326),  -- areas (parks) when fetched
    ADD COLUMN IF NOT EXISTS pipeline_run_id UUID,
    ADD COLUMN IF NOT EXISTS first_seen_at   TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS last_seen_at    TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS updated_at      TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_amenity_type
    ON core.amenity (amenity_type);

CREATE INDEX IF NOT EXISTS idx_amenity_source_type
    ON core.amenity (source, amenity_type);

CREATE INDEX IF NOT EXISTS idx_amenity_geography
    ON core.amenity USING GIST ((geometry::geography));

CREATE INDEX IF NOT EXISTS idx_amenity_footprint_geography
    ON core.amenity USING GIST ((footprint::geography))
    WHERE footprint IS NOT NULL;

-- ------------------------------------------------------------
-- Feature definitions and status
-- ------------------------------------------------------------

CREATE TABLE IF NOT EXISTS feature_store.feature_definition (
    feature_name        VARCHAR(100) PRIMARY KEY,
    category            VARCHAR(50)  NOT NULL,   -- transport | healthcare | education | lifestyle | housing | score
    label               TEXT         NOT NULL,
    unit                VARCHAR(30)  NOT NULL,   -- metres | count | INR/month | score | ...
    description         TEXT         NOT NULL,
    source              TEXT         NOT NULL,
    methodology         TEXT         NOT NULL,
    methodology_version VARCHAR(30)  NOT NULL,
    amenity_types       TEXT[],
    radius_m            INTEGER,
    higher_is_better    BOOLEAN,
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS feature_store.locality_feature_status (
    locality_id         UUID NOT NULL REFERENCES core.locality(locality_id) ON DELETE CASCADE,
    feature_name        VARCHAR(100) NOT NULL,
    -- ok              value computed
    -- zero_in_source  computed, and the source lists none in range
    -- missing_anchor / low_confidence_anchor / outside_coverage /
    -- ingestion_failed  no value; reason explains why
    status              VARCHAR(30) NOT NULL,
    reason              TEXT,
    methodology_version VARCHAR(30) NOT NULL,
    source_snapshot_at  TIMESTAMPTZ,           -- when the source data was last refreshed
    pipeline_run_id     UUID,
    computed_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (locality_id, feature_name),
    CONSTRAINT chk_locality_feature_status CHECK (status IN (
        'ok', 'zero_in_source', 'missing_anchor', 'low_confidence_anchor',
        'outside_coverage', 'ingestion_failed'))
);

CREATE INDEX IF NOT EXISTS idx_locality_feature_status_feature
    ON feature_store.locality_feature_status (feature_name, status);
