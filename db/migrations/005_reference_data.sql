-- ============================================================
-- NIVAAS
-- 005 Reference data
--
-- elt/sources/rentals looks up its source row by name and fails when it is
-- missing. The development database received this row by hand; fresh
-- databases had no way to get it. Values match the existing row.
-- Idempotent: ON CONFLICT on the unique source_name.
-- ============================================================

INSERT INTO metadata.scrape_source (source_name, source_type, description, is_active)
VALUES
    ('bangalore_rent_dataset', 'CSV', 'Bangalore rental dataset', TRUE),
    ('openstreetmap', 'API',
     'OpenStreetMap via Overpass (amenities) and Nominatim (locality anchors); data (c) OpenStreetMap contributors, ODbL',
     TRUE)
ON CONFLICT (source_name) DO NOTHING;
