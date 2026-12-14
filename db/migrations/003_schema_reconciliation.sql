-- ============================================================
-- NIVAAS
-- 003 Schema reconciliation
--
-- Brings databases created from db/schema/ in line with the objects the
-- running code depends on. These objects exist in the long-lived
-- development database (created by hand or by scripts that are no longer
-- in the repository) but no init script created them, so a fresh database
-- broke the analytics API, the staging/core ELT upserts and the OSM
-- pipeline.
--
-- Additive and idempotent: every statement is IF NOT EXISTS or guarded,
-- nothing is dropped, and on the existing database it is a no-op apart
-- from metadata.pipeline_run (referenced by elt/sources/osm but never
-- created anywhere).
-- ============================================================

-- core.locality: centroid coordinates written by elt/loaders/load_wards.py
ALTER TABLE core.locality
    ADD COLUMN IF NOT EXISTS latitude NUMERIC,
    ADD COLUMN IF NOT EXISTS longitude NUMERIC;

-- core.listing: link back to the raw record, used by elt/core for idempotent loads
ALTER TABLE core.listing
    ADD COLUMN IF NOT EXISTS raw_listing_id UUID;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'core.listing'::regclass AND conname = 'uq_listing_raw'
    ) THEN
        ALTER TABLE core.listing ADD CONSTRAINT uq_listing_raw UNIQUE (raw_listing_id);
    END IF;

    -- elt/staging/repository.py upserts ON CONFLICT (raw_listing_id)
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'staging.staging_listing'::regclass AND conname = 'uq_staging_raw_listing'
    ) THEN
        ALTER TABLE staging.staging_listing
            ADD CONSTRAINT uq_staging_raw_listing UNIQUE (raw_listing_id);
    END IF;
END
$$;

-- core.amenity: amenities are points of interest that need not lie inside a
-- known locality polygon (most scored localities have no polygon), so the
-- locality link is optional. The live database already has it nullable.
ALTER TABLE core.amenity
    ALTER COLUMN locality_id DROP NOT NULL;

-- analytics.locality_metrics: read by /analytics and the locality profile API
CREATE TABLE IF NOT EXISTS analytics.locality_metrics (
    locality_id           UUID PRIMARY KEY REFERENCES core.locality(locality_id),
    listing_count         INTEGER NOT NULL,
    avg_rent              NUMERIC(12,2),
    median_rent           NUMERIC(12,2),
    avg_rent_per_sqft     NUMERIC(12,2),
    avg_area_sqft         NUMERIC(12,2),
    avg_bhk               NUMERIC(5,2),
    generated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    min_rent              NUMERIC(12,2),
    max_rent              NUMERIC(12,2),
    avg_deposit           NUMERIC(12,2),
    median_deposit        NUMERIC(12,2),
    apartment_pct         NUMERIC(5,2),
    independent_house_pct NUMERIC(5,2),
    independent_floor_pct NUMERIC(5,2),
    studio_pct            NUMERIC(5,2),
    villa_pct             NUMERIC(5,2),
    furnished_pct         NUMERIC(5,2),
    semi_furnished_pct    NUMERIC(5,2),
    unfurnished_pct       NUMERIC(5,2)
);

-- geo.poi: written by elt/enrichment (legacy per-locality POI scrape)
CREATE SCHEMA IF NOT EXISTS geo;

CREATE TABLE IF NOT EXISTS geo.poi (
    poi_id     UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name       TEXT NOT NULL,
    category   VARCHAR(50) NOT NULL,
    latitude   NUMERIC(9,6) NOT NULL,
    longitude  NUMERIC(9,6) NOT NULL,
    locality   TEXT,
    source     TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_geo_poi
    ON geo.poi (name, category, latitude, longitude);

-- metadata.pipeline_run: run ledger used by elt/sources/osm/pipeline.py.
-- Definition follows db/sql/001_metadata.sql, plus a details column for
-- per-run statistics and errors.
CREATE TABLE IF NOT EXISTS metadata.pipeline_run (
    pipeline_run_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    pipeline_name    VARCHAR(150) NOT NULL,
    started_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at     TIMESTAMPTZ,
    status           VARCHAR(30) NOT NULL,
    duration_seconds NUMERIC(12,3),
    details          JSONB NOT NULL DEFAULT '{}'::JSONB,

    CONSTRAINT chk_pipeline_run_completed_at
        CHECK (completed_at IS NULL OR completed_at >= started_at),
    CONSTRAINT chk_pipeline_run_duration
        CHECK (duration_seconds IS NULL OR duration_seconds >= 0)
);

CREATE INDEX IF NOT EXISTS idx_pipeline_run_name
    ON metadata.pipeline_run (pipeline_name, started_at DESC);
