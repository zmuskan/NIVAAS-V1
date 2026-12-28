-- ============================================================
-- NIVAAS
-- 007 Nullable property coordinates
--
-- The rental listing source has no coordinates. core.property declared
-- latitude, longitude and geometry NOT NULL (db/schema/003_core.sql), so the
-- core load stored (0, 0) for every property: a real point in the Gulf of
-- Guinea, not "unknown". This migration makes the three columns nullable,
-- turns the (0, 0) placeholder into NULL and keeps the three in step.
--
-- Nothing is geocoded or invented: a property gets a position only when its
-- source provides one.
--
-- Idempotent: DROP NOT NULL on a nullable column is a no-op, the UPDATE only
-- touches placeholder rows, and each constraint is added only if absent.
--
-- Not applied to production by any automatic step. Production still holds
-- (0, 0); the API maps that to null (backend/app/repositories/
-- property_repository.py), so the code works with or without this migration.
--
-- Rollback (local only, if ever needed):
--   ALTER TABLE core.property DROP CONSTRAINT IF EXISTS chk_property_coordinates_paired;
--   ALTER TABLE core.property DROP CONSTRAINT IF EXISTS chk_property_not_null_island;
--   UPDATE core.property SET latitude = 0, longitude = 0,
--          geometry = ST_SetSRID(ST_MakePoint(0, 0), 4326) WHERE latitude IS NULL;
--   ALTER TABLE core.property ALTER COLUMN latitude SET NOT NULL,
--          ALTER COLUMN longitude SET NOT NULL, ALTER COLUMN geometry SET NOT NULL;
--   DELETE FROM metadata.schema_migration WHERE version = '007';
-- ============================================================

ALTER TABLE core.property ALTER COLUMN latitude  DROP NOT NULL;
ALTER TABLE core.property ALTER COLUMN longitude DROP NOT NULL;
ALTER TABLE core.property ALTER COLUMN geometry  DROP NOT NULL;

UPDATE core.property
SET latitude = NULL, longitude = NULL, geometry = NULL  -- updated_at kept: not a data refresh
WHERE latitude = 0 AND longitude = 0;

DO $$
BEGIN
    -- Latitude, longitude and geometry are all present or all absent.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'chk_property_coordinates_paired'
                     AND conrelid = 'core.property'::regclass) THEN
        ALTER TABLE core.property ADD CONSTRAINT chk_property_coordinates_paired CHECK (
            (latitude IS NULL AND longitude IS NULL AND geometry IS NULL)
            OR (latitude IS NOT NULL AND longitude IS NOT NULL AND geometry IS NOT NULL));
    END IF;

    -- (0, 0) is never a Bengaluru property: a placeholder must be NULL.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conname = 'chk_property_not_null_island'
                     AND conrelid = 'core.property'::regclass) THEN
        ALTER TABLE core.property ADD CONSTRAINT chk_property_not_null_island
            CHECK (NOT (latitude = 0 AND longitude = 0));
    END IF;
END $$;
