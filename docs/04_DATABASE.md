# Database Design

## Overview

This document describes the database architecture used by NIVAAS.

NIVAAS uses PostgreSQL and PostGIS to store rental market data, locality intelligence data, geospatial information, recommendation features, and analytics outputs.

The database acts as the single source of truth for all platform components.

---

# Technology Stack

| Technology | Purpose |
|------------|----------|
| PostgreSQL | Primary relational database |
| PostGIS | Geospatial analytics and spatial queries |

---

# Design Principles

The database design follows several principles:

- Database as the source of truth
- Locality-centric data model
- Geospatial-first architecture
- ELT-driven transformations
- Historical data preservation
- Feature-based recommendation support
- Separation of operational and analytical workloads

---

# Database Architecture

```text
RAW
 │
 ▼
STAGING
 │
 ▼
CORE
 │
 ├── FEATURE_STORE
 │
 └── ANALYTICS

# Schema files and migrations

| Path | Role |
|---|---|
| `db/schema/*.sql` | Initial schema, run once by the Postgres container on an empty volume (`docker-entrypoint-initdb.d`). `012_core_entities.sql` re-declares `core.property` and `core.listing` from `003_core.sql` with `CREATE TABLE IF NOT EXISTS`, so it is a no-op on a container-built database; it is kept because editing the init files would make new databases differ from existing ones. |
| `db/migrations/NNN_*.sql` | Versioned changes, applied by `python db/migrate.py` and recorded with a checksum in `metadata.schema_migration`. Each file is idempotent and runs in its own transaction; an applied file that changes stops the run. |
| `db/sql/` | An early schema draft. Never executed; kept because migration 003 cites it as the origin of a definition. |

Migration 007 (`007_nullable_property_coordinates.sql`, 2026-12-16) makes `core.property.latitude`, `longitude`
and `geometry` nullable, turns the `(0, 0)` placeholder (the listing source has no coordinates) into NULL, and adds
two checks: the three values are all present or all absent, and `(0, 0)` is refused. Its header holds the reverse
statements. Production has not had it applied (docs/07_DEPLOYMENT.md §2.2).

# Integrity audit (local development database, 2026-12-16)

Read-only checks on the local Docker database (`nivaas`), before any change. Production was not touched.

| Entity | Count |
|---|---:|
| Localities (registry, `core.locality`) | 1,122 |
| Properties / listings | 460 / 500 |
| Scored localities (`final_score`) | 183 |
| Amenities (`core.amenity`) | 20,779 (20,651 OpenStreetMap + 128 legacy `metro` rows) |
| Feature values (`feature_store.locality_feature`) | 3,891 (29 feature names) |
| Feature status rows / feature definitions | 3,111 / 29 |
| Locality anchors / ward polygons | 183 / 243 |
| Raw / staged listings | 23,540 / 23,540 |

Passed: no orphan listings, properties or features; no property without a listing; rents 3,000–375,000, areas
150–7,100 sq ft, BHK 1–6, all positive; every stored feature has a definition; every stored `final_score` equals
0.30 rent + 0.20 inventory + 0.20 density + 0.15 student + 0.15 family exactly (183 of 183); the feature-store
check (`python -m backend.app.feature_engineering.pipeline --check`) reports no missing or stale score.

| Finding | Severity | Decision |
|---|---|---|
| All 460 properties stored `(0, 0)` as coordinates | High | Fixed locally by migration 007 (NULL); the API already reported null |
| Running one feature generator left the scores derived from it stale | High | Fixed: `feature_engineering/pipeline.py` runs a stage with its dependents in one transaction and checks the result |
| 14 locality names spelled two or three ways (`R T  Nagar` with 4 listings and `R T Nagar` with none; `J. P. Nagar` and `Jp Nagar`, both scored; `Indira Nagar`/`Indiranagar`, `Rajajinagar`/`Rajaji Nagar`, ...) | Medium | Kept. Merging would move listings between localities and change scores and rankings; it needs an approved data change |
| 6 ward rows in `core.locality` (`Ward 1`, `50`, `61`, `176`, `189`, `225`) have invalid boundaries (hole outside shell, self-intersection) | Low | Kept. They carry no features and are not used; the 243 polygons in `core.admin_ward` are all valid |
| 879 registry localities have empty geometry (`POINT EMPTY`) | Informational | Expected: names seeded from listing text, placed only through anchors |
| One `locality_anchor_resolution` run stuck at `running` since 2026-12-12 | Low | Cleaned: proven abandoned (no outcome recorded, no row references it, later runs completed); marked `failed` with a note |
| 128 `core.amenity` rows of type `metro` without a source (August load) | Low | Kept; unused (features read `metro_station`) |
| Empty tables: `core.availability_history`, `core.price_history` (the `history.*` tables are the used ones), `core.image`, `core.image_analysis`, `core.metro_station`, `feature_store.property_feature`, `geo.poi`, `rag.document`, `rag.document_chunk` | Informational | Kept: removing them needs a migration and gains nothing now |
| `vector` (pgvector) extension installed; its only use is the empty `rag.document_chunk.embedding` column | Informational | Kept: dropping it would require dropping that table; retrieval does not use it |
| All 500 listings have no deposit | Informational | NivBot says deposits are not covered |
| `public.analyses`, `public.evidence` belong to another application | – | Not inspected or modified |
