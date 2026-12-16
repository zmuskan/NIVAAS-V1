# NIVAAS Architecture

## Overview

NIVAAS is a Bengaluru-focused Urban Intelligence Platform that combines locality analytics, recommendation systems, and geospatial intelligence to help users identify suitable neighborhoods based on their preferences.

The platform follows a layered architecture consisting of:

1. Data Layer
2. Feature Engineering Layer
3. Recommendation Layer
4. Retrieval and Explainability Layer (NivBot)
5. API Layer
6. Presentation Layer

---

## High-Level Architecture

User
↓
React + TypeScript + Tailwind (Vercel)
↓
FastAPI Backend (Render)
↓
Recommendation Engine · Locality Catalog · NivBot retrieval and validation
↓
Feature Store
↓
PostgreSQL + PostGIS (Supabase)
↓
Rental listings · Ward data · OpenStreetMap

---

## Frontend Layer

### Technologies

- React
- TypeScript
- TailwindCSS
- Vite
- React Router
- Leaflet (maps)
- Vitest and Testing Library (tests)

### Responsibilities

- Preference collection and recommendation display (`/find`)
- Locality exploration with search, sort and filters (`/explore`)
- Locality profile pages (`/locality/:slug`)
- Side-by-side comparison (`/compare`)
- The NivBot conversation panel

The frontend contains no scoring logic. It displays the scores and breakdowns the backend returns and talks to it
through one typed client (`src/lib/api.ts`). Page inputs live in the URL, so results can be shared and the back
button works.

---

## Backend Layer

### Technology

- FastAPI
- Python

### Responsibilities

- Recommendation APIs (`POST /recommend`, `GET /recommend/options`)
- Locality APIs (`GET /localities`, `GET /localities/{name}`)
- NivBot (`POST /nivbot/chat`, `GET /nivbot/metrics`)
- Request validation with Pydantic
- Data access through parameterised SQL and a psycopg connection pool

The backend acts as the interface between the frontend, the recommendation engine and the data. All endpoints are
read-only over public data, so there is no authentication; NivBot is rate-limited per client.

---

## Database Layer

### Technologies

- PostgreSQL
- PostGIS
- Supabase

### Responsibilities

- Locality storage
- Property storage
- Listing storage
- Amenity storage
- Spatial data storage
- Feature storage

The database serves as the system's source of truth.

---

## Feature Engineering Layer

NIVAAS uses precomputed locality features rather than calculating metrics during every recommendation request.

Examples include:

- Rent statistics (average, minimum, maximum) and listing and property counts
- Rent, inventory, density (rental activity), student and family scores
- The NIVAAS score (`final_score`), a fixed weighted sum of those five scores. Because the student score is built
  from rent and inventory and the family score is a copy of inventory, it reduces to 0.405 rent + 0.395 inventory +
  0.20 rental activity (see the README)
- Accessibility features (`access-v1`): counts of mapped amenities within set radii and straight-line distances to
  the nearest metro station, hospital, pharmacy and park, computed with PostGIS from OpenStreetMap data

These features are stored in `feature_store.locality_feature` and reused at request time. Accessibility features
carry a status per locality in `feature_store.locality_feature_status`, so a value that could not be measured records
its reason instead of becoming zero. They are descriptive and are not inputs to any score. See
[06_URBAN_INTELLIGENCE.md](06_URBAN_INTELLIGENCE.md).

---

## Recommendation Engine

### Inputs

- User preferences
- Budget constraints
- Locality features

### Processing Steps

1. Candidate filtering: only localities whose average rent is inside the budget range; localities with fewer than 5 listings are skipped when the budget ceiling is below ₹60,000.
2. Feature retrieval from the feature store in one query.
3. Weighted scoring: platform score 0.25, lifestyle fit 0.20, priority fit 0.25, budget fit 0.20, listing inventory
   0.10, plus a fixed bonus for localities in the user's work-area group.
   Because step 1 only admits localities whose average rent is inside the budget range, budget fit is always 100
   for a candidate: the 0.20 weight adds a constant 20 points and does not affect the order (kept deliberately; see
   `docs/analysis/E1_BUDGET_FIT_ANALYSIS.md`).
4. Cosine similarity between the user's profile vector and the locality's, worth up to 5 points.
5. Ranking: the score is capped at 100; ties are broken by the uncapped score, then by name.

### Output

Ranked localities, each with `score_components` (input, weight and points for every term) and a list of what the
engine does not consider.

### Technologies

- Plain Python (`backend/app/services/recommendation_service.py`); the cosine similarity is a small function that
  matches scikit-learn's result and is checked against it in tests

The recommendation engine is deterministic and based on engineered features rather than a trained model.

---

## Retrieval and Explainability Layer (NivBot)

NivBot answers questions from the same data. A rule-based parser identifies intent, localities, budget and follow-up
references; parameterised SQL templates, the recommendation engine and a BM25 index over methodology notes retrieve
evidence; each fact gets an id. An optional LLM (Gemini or Ollama) writes an answer from that evidence only, and a
validator rejects any draft whose numbers, citations, locality names or rankings are not supported. Rejected drafts
are replaced by a deterministic answer from the same evidence. The LLM never writes SQL and cannot change a ranking.
See [05_RAG_ARCHITECTURE.md](05_RAG_ARCHITECTURE.md).

---

## Data Flow

Rental Data · OpenStreetMap
↓
PostgreSQL + PostGIS
↓
Feature Engineering
↓
Locality Feature Store
↓
User Preferences
↓
Candidate Filtering
↓
Weighted Scoring + Cosine Similarity
↓
Ranked Recommendations with score breakdowns
↓
Frontend Results and NivBot explanations

---

## Deployment Architecture

### Frontend

- Vercel

### Backend

- Render

### Database

- Supabase PostgreSQL + PostGIS

### Local Development

- Docker
- Docker Compose

### Deployment checklist

Backend (Render):

- Build: `pip install -r requirements.txt`. Start: `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`. Python 3.12 (`runtime.txt`).
- Required: `DATABASE_URL`. Recommended: `NIVBOT_TRUST_PROXY_HEADERS=true`. Optional: `CORS_ORIGINS` if the frontend domain changes, `LANGFUSE_*`. Everything else has a safe default (`.env.example`); `LLM_PROVIDER` defaults to `none`, so no model or key is needed. Full checklist: `07_DEPLOYMENT.md`.
- Health check: `GET /health`.
- Keep one instance, or move rate limiting to a shared store before scaling out.

Database (Supabase):

- Apply pending migrations with `python db/migrate.py` against a backup first; it records each applied file in `metadata.schema_migration` and skips those already applied. A database without that ledger runs all six files on the first run; each is idempotent and additive, and each runs in its own transaction. Run `python db/migrate.py --status` first to see what will run.
- Migration 003 makes `raw_listing_id` unique in `core.listing` and in `staging.staging_listing`. If two rows in either table point at the same raw listing, that migration fails and rolls back without changing anything; remove the duplicates and run it again. Check for duplicates on a copy before migrating production.
- Do not run `db/build_local.py` against production. It is a local build tool, and the production listing sample was chosen under the earlier random order, so the core loader would stop with `SampleMismatchError` (see `06_URBAN_INTELLIGENCE.md` section 8).
- The accessibility layer needs migrations 003–006 and a run of the ELT steps in `06_URBAN_INTELLIGENCE.md` section 9. Without it the API still works and reports accessibility as not computed.
- Give the API a read-only database role.

Frontend (Vercel):

- Root directory `frontend/nivaas-frontend`, build `npm run build`, output `dist`.
- Set `VITE_API_BASE_URL` to the Render URL. It is compiled into the bundle and is public.
- `vercel.json` rewrites every path to `index.html` so links such as `/locality/hsr-layout` load directly.

Before release: `python -m pytest -q`, `npm run lint`, `npm test`, `npm run build`.

---

## Architectural Principles

- Database as source of truth
- Feature-first recommendation design
- Separation of concerns
- Explainable recommendations
- Modular backend architecture
- Reproducible local development
- Cloud-native deployment

---

## Key Design Decisions

### Why PostgreSQL + PostGIS?

Provides relational storage and spatial capabilities in a single system.

### Why Feature Store?

Allows recommendation computation using precomputed locality intelligence rather than expensive runtime calculations.

### Why Cosine Similarity?

Simple, explainable, and effective for comparing user preference vectors against locality feature vectors.

### Why FastAPI?

Lightweight, high-performance API framework with strong typing and automatic API documentation.

### Why React + TypeScript?

Provides maintainable frontend development with type safety and component reusability.

---

## Current Limitations

- Bengaluru-only coverage
- A small listing sample (500 listings across 183 scored localities)
- Accessibility data for 103 of 183 scored localities (those with a verified map location)
- No user authentication
- No feedback learning loop
- No real-time listing updates
- Recommendation behaviour is checked by regression tests, not by user outcomes

---

## Future Enhancements

- Additional locality features
- Improved recommendation evaluation
- Expanded geographic coverage
- Automated data refresh workflows
- Enhanced geospatial analytics
