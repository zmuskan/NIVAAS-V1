-- ============================================================
-- NIVAAS
-- 006 Administrative wards (reference geometry)
--
-- Official ward polygons with their names, loaded from
-- data/raw/bbmp_wards.geojson (Karnataka GIS / KGIS, 243 wards) by
-- `python -m elt.sources.wards`. The same polygons already exist in
-- core.locality as "Ward 1".."Ward 243" (elt/loaders/load_wards.py looked
-- for property keys this file does not have, so the names were lost);
-- those rows are left untouched.
--
-- Used for the city coverage area and to cross-check geocoded locality
-- anchors; never to assign data to a locality by name.
-- ============================================================

CREATE TABLE IF NOT EXISTS core.admin_ward (
    ward_key     VARCHAR(40) PRIMARY KEY,          -- '<source>:<source ward id>'
    source       VARCHAR(50)  NOT NULL,
    source_id    VARCHAR(30)  NOT NULL,
    ward_no      VARCHAR(10),
    name         TEXT         NOT NULL,
    geometry     GEOMETRY(MULTIPOLYGON, 4326) NOT NULL,
    area_sqkm    NUMERIC(10,3),
    source_file  TEXT,
    loaded_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_admin_ward_geometry
    ON core.admin_ward USING GIST (geometry);
