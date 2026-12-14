-- =====================================================
-- NIVAAS
-- Indexes
-- =====================================================

CREATE INDEX IF NOT EXISTS idx_property_geometry
ON core.property
USING GIST(geometry);

CREATE INDEX IF NOT EXISTS idx_locality_boundary
ON core.locality
USING GIST(boundary);

CREATE INDEX IF NOT EXISTS idx_locality_centroid
ON core.locality
USING GIST(centroid);

CREATE INDEX IF NOT EXISTS idx_amenity_geometry
ON core.amenity
USING GIST(geometry);

CREATE INDEX IF NOT EXISTS idx_listing_property
ON core.listing(property_id);

CREATE INDEX IF NOT EXISTS idx_price_history_listing
ON core.price_history(listing_id);

-- rag.document / rag.document_chunk indexes were removed together with
-- 007_rag.sql: NivBot keeps its methodology corpus in
-- backend/app/rag/knowledge/ and reads locality facts from the feature store,
-- so the document store is not created on fresh databases. Databases
-- initialised before the removal still hold the (empty) tables and these
-- indexes; they are harmless and are intentionally not dropped here.
