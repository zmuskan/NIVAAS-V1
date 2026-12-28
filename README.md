<p align="center">
  <img src="docs/images/screenshots/logo1.png" alt="NIVAAS Logo" width="120">
</p>

<h1 align="center">NIVAAS</h1>
<p align="center"><strong>Bengaluru locality intelligence: rent, listings, mapped amenities and explainable recommendations,
with an evidence-grounded assistant that runs without a language model</strong></p>
<p align="center">
  Python 3.12 · FastAPI · PostgreSQL 17 + PostGIS · React 19 + TypeScript · deterministic RAG
</p>
<p align="center">This README describes v3, which is not deployed yet (28 December 2026). The live site,
<a href="https://nivaas-nivaas1.vercel.app">nivaas-nivaas1.vercel.app</a>, still shows an earlier interface.</p>

NIVAAS helps someone choosing where to rent in Bengaluru compare localities on evidence rather than impressions.
It combines a rental listing sample, locality features engineered from it, and transport and amenity data from
OpenStreetMap. A deterministic recommendation engine ranks localities and shows how every score was built, and
**NivBot** answers questions in plain language from the same data, citing every figure it states.

The design choice that runs through the project: **the intelligence lives in the data pipeline, the features and a
transparent scoring formula, not in a model.** NivBot is a retrieval-grounded system whose default generator is
deterministic. It needs no model, no API key and no outbound request. A local or hosted LLM can be switched on to
reword answers, but it cannot change a number or a ranking, and a draft that fails validation is never served.

<p align="center">
  <img src="docs/images/screenshots/v2_02_find.png" alt="Find (v2): ranked localities with the engine's score breakdown" width="820">
</p>
<p align="center"><em>The screenshots in this README show the v2 interface; v3 changes the layout of these pages.</em></p>

## Highlights

- **Evidence-grounded assistant (NivBot).** Rule-based query understanding, then retrieval from parameterised
  SQL, the recommendation engine, PostGIS-derived features and BM25 over methodology notes. Every sentence in
  an answer is tied to an evidence id. A validator rejects unsupported numbers, wrong citations, invented
  localities and reordered rankings.
- **Measured, not asserted.** On a frozen hold-out set (31 cases, 35 turns, sha256-pinned), the first blind
  deterministic run scored retrieval recall 0.962 and precision 1.000, with 97.1% of answers grounded. A local
  LLM (`llama3.2`) produced an unsupported claim in 41.9% of its raw drafts. The validator caught them, which is
  why deterministic mode is the default. Details are in [Evaluation](#evaluation).
- **Explainable ranking.** Every recommendation expands into its exact terms (input × weight = points). Ties
  break deterministically, so identical input always gives identical output.
- **Honest missing data.** Values that were not measured show as "–", never as zero. Each of the 17
  accessibility features carries a status and a reason (for example, no verified map location, or outside the
  ingested area).
- **Fast and free to run.** In deterministic mode the median end-to-end NivBot latency is 9 ms (p95 16.5 ms over
  260 requests), with no inference cost.

## What it does

**Find** is a guided journey: an optional name, a rent budget, where you work or study, up to two priorities
(affordable rent, near your work area, food, parks, everyday essentials) and who is moving. The engine's ranking comes
back with a match label (Strong match, Good match, Worth a look), a one-sentence reason and measured nearby
highlights. "How we ranked this" holds the exact terms of each match score and what the engine does not consider.

**Destination search** looks in a local catalogue (localities, workplace landmarks, named OpenStreetMap places).
OpenStreetMap's Nominatim service is asked only when the user requests it. A destination in one of the four
work-area groups adds the work-area bonus; any other located place only shows straight-line distances, which do not
affect the ranking.

**Explore** shows all 183 scored localities as cards with typical rent and measured highlights, with search, rent
bands, amenity filters and sorting. Photographs are illustrative and labelled so.

**Locality pages** show a map of the real OpenStreetMap places around the locality's reference point (by category,
within 500 m, 1 km or 2 km), what is nearby, rent statistics and how fresh each source is. The NIVAAS score breakdown
and all 17 accessibility features, each missing value with its reason, are under "Data and methods".

**Compare** puts up to four localities side by side on rent and nearby amenities, with the main differences in plain
words and nothing marked as better or worse. The selection is in the URL, so a comparison can be shared.

**NivBot** answers questions such as "Compare HSR Layout and Koramangala", "What about hospitals?", "Which
localities have the best metro access?" or "Why is the first one ranked first?" (on the Find page, about the
ranking shown). Follow-ups keep their context. Every figure is cited. Topics without data (safety, water supply,
walkability, traffic) are named as unavailable rather than guessed.

<p align="center">
  <img src="docs/images/screenshots/v2_06_nivbot.png" alt="NivBot explaining a recommendation's match score, with sources" width="820">
</p>
<p align="center">
  <img src="docs/images/screenshots/v2_04_locality.png" alt="Locality page" width="410">
  <img src="docs/images/screenshots/v2_05_compare.png" alt="Comparison" width="410">
</p>
<p align="center">
  <img src="docs/images/screenshots/v2_03_explore.png" alt="Explore: every scored locality, with unmeasured values shown as a dash" width="620">
  <img src="docs/images/screenshots/v2_07_mobile_compare.png" alt="Compare on a phone" width="200">
</p>

## Architecture

```mermaid
flowchart LR
    subgraph OFF["Offline, local only (write-guarded)"]
        RAW[Raw data<br/>listing CSV · OpenStreetMap · ward polygons] --> ING[Ingestion and normalisation<br/>raw → staging → core]
        ING --> DB[(PostgreSQL + PostGIS)]
        DB --> FE[Feature engineering<br/>one ordered transaction]
        FE --> DB
    end
    subgraph API["FastAPI (read-only)"]
        LI[Locality intelligence<br/>scores, rent, accessibility]
        RE[Recommendation engine<br/>deterministic formula, authoritative order]
        EV[Evidence retrieval<br/>SQL templates · engine · BM25 over methodology]
        NB[NivBot<br/>rule-based NLU → evidence → composer → validator]
        LI --> EV
        RE --> EV
        EV --> NB
    end
    DB --> LI
    DB --> RE
    LLM[Optional LLM, off by default<br/>planner: interprets wording only<br/>writer: rewords cited evidence only] -. constrained .-> NB
    NB --> UI[React frontend<br/>Find · Explore · Locality · Compare · NivBot]
    RE --> UI
    LI --> UI
```

Scores and rankings are computed only by deterministic code from the database. An LLM, when enabled, can
interpret the wording of a question or reword an answer from cited evidence; it cannot write SQL, change a number,
add a locality or reorder the engine's results, and anything that fails validation falls back to the
deterministic answer.

The API only reads. All writes happen in offline ELT jobs, so the serving path has no ingestion, scraping or
model dependency. Component and data-flow details are in [docs/02_ARCHITECTURE.md](docs/02_ARCHITECTURE.md), and
the schema is in [docs/04_DATABASE.md](docs/04_DATABASE.md).

### Deployment architecture

```mermaid
flowchart LR
    B[Browser] -->|static SPA| V[Vercel<br/>React build, SPA rewrite]
    B -->|HTTPS JSON| R[Render web service<br/>FastAPI · 1 instance<br/>LLM_PROVIDER=none]
    R -->|read-only role,<br/>transaction pooler| S[(Supabase<br/>PostgreSQL + PostGIS)]
    E[ELT jobs<br/>run offline, never on Render] -->|write role| S
```

| Tier | Platform | Notes |
|---|---|---|
| Frontend | Vercel | `npm run build`; `vercel.json` rewrites deep links to `index.html`; `VITE_API_BASE_URL` points at the API |
| API | Render | `uvicorn backend.app.main:app`; health check `/health`; one instance (the NivBot rate limiter is per process) |
| Database | Supabase | API connects with a read-only role through the transaction pooler (prepared statements disabled) |

The step-by-step checklist, including the read-only role, smoke tests and rollback, is in
[docs/07_DEPLOYMENT.md](docs/07_DEPLOYMENT.md).

## Data pipeline

The pipeline is a sequence of idempotent Python ELT jobs. `db/build_local.py` runs them in a fixed order:

| Stage | Module | What it does |
|---|---|---|
| Schema | `db/migrate.py` | applies versioned SQL migrations (`db/migrations/`) |
| Ingest | `elt.sources.rentals` | loads the raw listing file into `raw` with run metadata |
| Stage | `elt.staging` | normalises and validates rows (23,540 staged) |
| Core | `elt.core` | matches localities and promotes a deterministic sample of valid rows to `core` |
| Features | `backend.app.feature_engineering.pipeline` | rent, inventory, density, lifestyle and overall scores into `feature_store`, in dependency order and one transaction (a failure rolls everything back; running one stage also refreshes the scores derived from it) |
| Analytics | `generate_locality_mapping`, `elt.analytics` | locality name mapping and per-locality metrics |
| Accessibility (optional) | `elt.sources.wards` → `elt.sources.anchors` → `elt.sources.osm` → `elt.features` → `elt.quality` | ward polygons, locality reference points, OpenStreetMap amenities, PostGIS features and a coverage report |

Locality reference points ("anchors") are resolved against OpenStreetMap and official ward polygons, each with a
status (resolved, ambiguous, corridor, unresolved) and a confidence level. Only resolved anchors with high or
medium confidence are used, which gives 103 of the 183 scored localities. The quality job writes a data-quality
report and a locality × category coverage matrix to `eval/results/`.

| Data | Volume | Source |
|---|---|---|
| Locality names (registry) | 1,122 | listing addresses, ward data |
| Scored localities | 183 | localities with listings and computed features |
| Properties / listings | 460 / 500 | rental listing sample |
| Mapped amenities | 20,651 in 11 categories | OpenStreetMap via Overpass (ODbL) |
| Ward polygons | 243 | BBMP / Greater Bengaluru wards |
| Localities with a verified map location | 103 of 183 | OpenStreetMap / Nominatim matches |
| Localities measured on every accessibility feature | 97 of 183 | of the other 6 verified locations, 3 are measured on some features and 3 on none: their search areas extend beyond the ingested area |

## Feature engineering

**Listing-derived scores (0–100)**, computed for every scored locality:

| Feature | Definition |
|---|---|
| Rent score | `100 × (1 − avg_rent / highest avg_rent)` |
| Inventory score | 3 points per listing, capped at 100 |
| Rental activity (density) | `ln(1 + properties) / ln(1 + most properties) × 100`; counts listed properties, not population |
| Student score | 0.7 rent + 0.3 inventory |
| Family score | currently a copy of the inventory score |
| NIVAAS score (`final_score`) | 0.30 rent + 0.20 inventory + 0.20 rental activity + 0.15 student + 0.15 family |

Expanded, the NIVAAS score is 0.405 rent + 0.395 inventory + 0.20 rental activity. That reproduces the stored
values for all 183 localities to within rounding, and `tests/integration/test_score_formula.py` checks it. Listing
and property counts are nearly the same signal (correlation 0.98), so about 0.6 of the score reflects how many
listings a locality has in the sample. The UI says so.

**Accessibility features (17)** are computed in PostGIS from each locality's anchor. Thirteen are radius counts:
bus stops and restaurants within 500 m; metro stations, clinics, pharmacies, supermarkets, gyms, restaurants and
parks within 1 km; and hospitals, schools, colleges and parks within 2 km. The other four are straight-line
distances to the nearest metro station, hospital, pharmacy and park. Every (locality, feature) pair stores a status: `ok`, `zero_in_source`, `missing_anchor`,
`low_confidence_anchor`, `outside_coverage` or `ingestion_failed`. That is how the UI and NivBot can say *why* a
value is missing instead of showing zero.

The accessibility features are **not part of the NIVAAS score**. A study of whether they should be
([eval/access_scoring_study.py](eval/access_scoring_study.py)) found that coverage is uneven and biased towards
higher-rent localities, so adding them for everyone would distort rankings. They affect the match score only when the
user picks food, parks or essentials as a priority (see below), and an unmeasured locality then gets a neutral 50. Method, coverage and limits are in
[docs/06_URBAN_INTELLIGENCE.md](docs/06_URBAN_INTELLIGENCE.md).

## Recommendation engine

Four different numbers are involved, and they are easy to confuse:

| Score | Where it is shown | Definition |
|---|---|---|
| NIVAAS score (`final_score`) | Explore, locality page, Compare | platform score above |
| `overall_score` (legacy) | `/localities` API only | 0.40 family + 0.40 inventory + 0.20 rental activity |
| Match score | Find | the engine's score for one search (below) |
| Work-area bonus, profile similarity | Find, inside the match score | +35 points, and up to +5 points |

For each locality the engine computes:

```text
match = 0.25 × NIVAAS score + 0.20 × lifestyle fit + 0.25 × priority fit
      + 0.20 × budget fit  + 0.10 × inventory score
      + 35 if the locality is in the user's work-area group        (capped to 0–100)
      + 5 × cosine similarity of the locality's profile to an ideal  (capped to 0–100)
```

With two priorities, priority fit is the mean of the two; its weight stays 0.25. Affordable uses the rent score. Food
(restaurants), parks, and essentials (supermarkets and pharmacies) use the locality's percentile among measured
localities for places mapped within 1 km, or a neutral 50 if it is not measured. "Near your work area" adds nothing
here, because the work-area bonus already covers it. Effects on rankings are simulated in
[docs/analysis/RANKING_SIMULATION.md](docs/analysis/RANKING_SIMULATION.md).

Ties are broken by the uncapped score, then by name. Below a ₹60,000 budget ceiling, localities with fewer than 5
listings are skipped. The engine is in
[backend/app/services/recommendation_service.py](backend/app/services/recommendation_service.py). Golden-output
tests (`tests/fixtures/engine_golden.json`) pin its rankings, and its cosine similarity is checked against
scikit-learn's.

## NivBot: deterministic RAG

```text
question ─► input validation ─► query understanding ─► retrieval ─► evidence assembly ─► generation ─► validation ─► answer
            (length, injection)  (rule-based intent,     (SQL templates,  (numbered evidence   (composer, or   (numbers, citations,
                                  entities, budget,       engine, PostGIS   ids, sources,        optional LLM    entities, ranking
                                  follow-up resolution)   features, BM25)   as-of dates)         draft)          order, wording)
```

- **Query understanding** is rule-based: intent classification, a gazetteer with aliases and typo tolerance
  ("hsr vs koramangla"), budget and lifestyle extraction, and follow-up resolution over a small conversation
  state that the client echoes back. The server is stateless.
- **Retrieval is structured first.** Facts come from parameterised SQL templates and from the recommendation
  engine itself, never from free text. BM25 over 23 methodology chunks answers "how is X calculated". A dense
  retriever (`nomic-embed-text`) scored higher on hit@1 (0.833 against 0.750) but needs an embedding model at query
  time (about 30 ms against about 0.01 ms), so BM25 is the default. The model never writes SQL.
- **Generation.** By default a deterministic composer turns the evidence into cited sentences. With an LLM
  enabled, the model receives only the assembled evidence and must return sentences tied to evidence ids.
- **Validation.** A draft is rejected if it has an unsupported number, a wrong citation, an invented locality, a
  reordered engine ranking, a vague comparative ("better connected") or a straight-line distance presented as
  walking distance. A rejected draft is replaced by the deterministic answer built from the same evidence, so
  every served answer is grounded.
- **Safety and operations.** Input limits, prompt-injection detection, a per-client rate limit, request tracing
  (question text is stored only on opt-in) and optional Langfuse export.

### Operating modes

| Mode | `LLM_PROVIDER` | Needs | Cost |
|---|---|---|---|
| Deterministic (default) | `none` | PostgreSQL | none |
| Local LLM | `ollama` | an Ollama server (`llama3.2`) | none; local GPU/CPU |
| Hosted LLM | `gemini` | `GEMINI_API_KEY` | per request |

An optional **query planner** (Groq free tier, `NIVBOT_PLANNER_MODE=off` by default) can interpret hard wording
into a validated structured plan; it never produces numbers, scores or rankings. See [docs/PLANNER.md](docs/PLANNER.md).

Retrieval, evidence and validation are the same in every mode. An external provider is called only when it is
chosen explicitly; an API key on its own enables nothing. `GET /nivbot/status` reports the active mode.
`tests/integration/test_zero_cost_mode.py` runs the full assistant with all keys removed and network access
blocked.

Design, evaluation and latency details are in [docs/05_RAG_ARCHITECTURE.md](docs/05_RAG_ARCHITECTURE.md).

## Evaluation

Methodology:

- **Development set** (`eval/datasets/nivbot_eval.jsonl`, 46 cases / 53 turns): intent, entity, follow-up,
  retrieval, grounding and citation metrics. It was used during development, so it is a regression check, not
  evidence of generalisation.
- **Frozen hold-out set** (`eval/datasets/holdout_v1.jsonl`, 31 cases / 35 turns): written and frozen (sha256 in
  its manifest) before the first run. The first blind run is the independent result. Four cases were fixed
  afterwards, so the later perfect score is not independent.
- **LLM comparison:** the same hold-out run through the local model, recording raw draft acceptance separately
  from served answers.
- **Latency benchmark:** 20 iterations × 10 questions plus a 3-turn follow-up chain, end to end through the API.
- **Methodology retrieval:** 24 labelled queries over the knowledge chunks, comparing BM25, dense and hybrid
  retrieval.
- **Methodology routing** (`eval/datasets/methodology_v1.jsonl`, 48 questions, `python -m eval.run_methodology_eval`):
  varied "how does it work" phrasings plus look-alike questions that must not be routed as methodology. The dev
  split (30) was used to fit the 2026-12-16 routing change; the test split (18) was only measured.

Results, measured on the local database (result files in [eval/results/](eval/results/)):

| Measure | Deterministic | Local LLM (`llama3.2`) |
|---|---|---|
| Hold-out, first blind run: retrieval recall / precision | 0.962 / 1.000 | – |
| Hold-out, first blind run: grounded / citation correct / unsupported claims | 0.971 / 1.000 / 0.029 | – |
| Hold-out, current: served answers grounded / unsupported claims | 1.000 / 0.000 | 1.000 / 0.000 |
| Raw LLM drafts accepted by the validator | – | 16 of 31 (51.6%) |
| Raw LLM drafts with an unsupported claim | – | 41.9% |
| End-to-end latency p50 / p95 | 9.0 / 16.5 ms (260 requests) | 1.9 / 5.5 s (hold-out) |
| Methodology retrieval (BM25, 24 queries): hit@1 / recall@3 | 0.750 / 0.771 | – |
| Methodology routing, test split (12 questions + 6 look-alikes): routed / relevant section retrieved / false positives, before → after | 5 → 8 / 5 → 6 of 12; 0 → 0 of 6 | – |

Source files: `holdout_none_20261213T100126Z` (first blind run), `holdout_none_release_20261213T205147Z`,
`holdout_ollama_llama3.2_json_release_20261213T205351Z`, `benchmark_none_20261213T205223Z` and
`knowledge_retrieval_20261213T205122Z`; methodology routing: `methodology_{dev,test}_{before,final}_20261216T*.json`. On
the dev split the change went from 8 to 20 of 20 routed, but that split was fitted, so the test split is the number
to quote.

Nearly half of the local model's raw drafts contain a claim the evidence does not support. The validator catches
them and the deterministic answer is served instead. The model adds latency and risk without adding information,
which is why deterministic mode is the default.

## Testing

| Suite | Command | Count | Covers |
|---|---|---|---|
| Backend unit + integration | `python -m pytest -q` | 888 passed, 1 skipped (2026-12-28) | NLU, validator, response contract, pipeline failure modes, engine golden outputs, ELT matching and normalisers; API, NivBot pipeline and regressions, score-formula reproduction, feature-pipeline order and rollback, migrations, write guards, PII redaction, zero-cost mode against the local database |
| Frontend | `npm test` (Vitest + Testing Library) | 55 passed (2026-12-28) | pages, missing-value rendering, NivBot state, citations, follow-ups, error and retry |
| Static checks | `npm run lint`, `npm run build` | – | ESLint with zero warnings allowed; strict TypeScript (`tsc -b`) and the production build. `npm run typecheck` on its own checks no files, because the root `tsconfig.json` lists none |
| NivBot evaluation | `python -m eval.run_eval --provider none`, `python -m eval.run_holdout --provider none` | 53 + 35 turns | see [Evaluation](#evaluation) |
| Latency | `python -m eval.benchmark --provider none --iterations 20` | 260 requests | per-stage and end-to-end latency |

Integration tests read the local database and skip themselves when it is unreachable. Tests that exercise writes do so inside a transaction that is rolled back, and refuse a non-local database; none commits a change.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS 3, React Router 6, Leaflet, Framer Motion; Vitest and Testing Library |
| Backend | Python 3.12, FastAPI, Pydantic settings, psycopg 3 with a connection pool, httpx |
| Database | PostgreSQL 17 with PostGIS 3.5 (Docker locally, Supabase in production) |
| Data pipelines | Python ELT jobs in `elt/`; OpenStreetMap Overpass and Nominatim |
| Retrieval | SQL templates, the recommendation engine, in-process BM25 (no vector database; optional in-memory dense retrieval with `nomic-embed-text` via Ollama, off by default) |
| LLM (optional) | none by default. Answer rewording: Ollama `llama3.2` locally, or Gemini (not evaluated). Query planner: Groq free tier, off by default. A Langfuse exporter exists but live tracing has not been verified |
| Hosting | Render (API), Vercel (frontend), Supabase (database) |

## API

Interactive documentation is served at `http://localhost:8000/docs`. The main endpoints:

| Endpoint | Purpose |
|---|---|
| `POST /recommend`, `GET /recommend/options` | ranked recommendations with score components, match label and explanation; form options |
| `GET /localities`, `GET /localities/{name}` | all scored localities; one locality with scores, accessibility and location |
| `GET /localities/{name}/amenities` | mapped amenities near the locality's reference point, by category, within at most 2 km |
| `GET /places/search`, `GET /places/geocode` | destination search in the local catalogue; user-requested Nominatim lookup |
| `POST /nivbot/chat` | NivBot answer with citations and conversation state |
| `GET /nivbot/status`, `GET /nivbot/metrics` | active mode and knowledge version; latency, quality and planner counters |
| `GET /data/freshness` | per data source: record count, data period, last load time (all refreshes are manual) |
| `GET /health` | health check |

## Project structure

```text
backend/app/
  api/                  FastAPI routers (recommend, locality, places, nivbot, analytics, ...)
  services/             recommendation engine, locality catalog, amenity profile, anchors, places, geocoder
  data/                 verified locality anchors, used when the database has none
  rag/                  NivBot: nlu, gazetteer, retrieval repository, evidence, composer,
                        validation, security, llm providers, knowledge/ (BM25 corpus)
  feature_engineering/  listing-derived scores
  schemas/              Pydantic request/response models
frontend/nivaas-frontend/src/
  pages/                Landing, Find, Explore, Locality, Compare
  components/           journey, results, amenity map, score breakdown, accessibility table, NivBot
  lib/api.ts            the single API client
  test/                 Vitest suites and fixtures
elt/                    ingestion, staging, core, OSM, anchors, features, quality report
db/                     schema/ (initial Docker schema), migrations/ (versioned, ledger-checked),
                        migrate.py, build_local.py (reproducible local build); sql/ is a historical
                        schema draft kept for reference and never executed
archive/                early scrapers kept for history; not imported by anything
eval/                   datasets, runners, latency benchmark, access-scoring study, results/
tests/                  pytest unit and integration tests
docs/                   architecture, database, RAG, urban intelligence, deployment, demo script
```

## Running locally

Prerequisites: Python 3.12, Node.js 18+ and Docker.

```bash
docker compose up -d postgres

# Backend, from the repository root
cp .env.example .env                    # DATABASE_URL is required; everything else is optional
python -m venv .venv
.venv/Scripts/activate                  # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python db/build_local.py                # migrations, listing load and features, in a fixed order
                                        # (local only: never against production, see docs/07_DEPLOYMENT.md)
python db/build_local.py --accessibility  # optional: fetches OpenStreetMap data (about 25 minutes);
                                          # add --offline to reuse the local cache from an earlier run
uvicorn backend.app.main:app --reload --port 8000

# Frontend
cd frontend/nivaas-frontend
cp .env.example .env.local              # VITE_API_BASE_URL=http://localhost:8000
npm install
npm run dev                             # http://localhost:5173
```

No model or API key is needed. For the optional local LLM, run `ollama pull llama3.2` and set `LLM_PROVIDER=ollama`
in `.env`. The app keeps working if Ollama is stopped.

A fresh build loads a deterministic sample of 150 localities. The development database described above holds an
earlier 183-locality load of the same listings, and the loader refuses to mix the two (`SampleMismatchError`).
Running the build twice produces byte-identical content snapshots (`--snapshot`).

Checks:

```bash
python -m pytest -q                                   # backend unit and integration tests
cd frontend/nivaas-frontend && npm run lint && npm test && npm run build
python -m eval.run_holdout --provider none            # frozen hold-out evaluation
python -m eval.benchmark --provider none --iterations 20
```

A guided walkthrough for a live demonstration is in [docs/08_DEMO.md](docs/08_DEMO.md).

## Limitations

- **Small listing sample.** There are 500 listings; only 26 of the 183 scored localities have 5 or more, and 89
  have one. Rent figures from fewer than 5 listings are marked as indicative.
- **The NIVAAS score mostly reflects listing volume** (about 0.6 of its weight), because the family score is a
  copy of inventory and inventory and rental activity are highly correlated.
- **Production has no accessibility data yet.** The figures in this README are from the local database. On
  2026-12-28 the production database held the listing-derived scores for 183 localities and no accessibility values,
  so amenity features read "not yet mapped" there until that data is loaded
  ([docs/07_DEPLOYMENT.md](docs/07_DEPLOYMENT.md) §2.6).
- **Accessibility coverage is partial.** 86 of the 183 localities are not measured on every feature: 80 have no
  verified map location; of the other 6, 3 are measured on some features and 3 on none. Listing records carry no
  coordinates, so localities are placed from OpenStreetMap anchors, not from listings. Migration 007 stores
  property coordinates as NULL (earlier loads, including production until the migration is run there, hold a
  0,0 placeholder that the API reports as null).
- **OpenStreetMap counts what has been mapped**, which can undercount. Distances are straight-line from a
  reference point, not walking or travel times.
- **Rule-based NLU.** Phrasings far from the evaluated ones can be misunderstood; the answer stays grounded but
  may be less relevant. On unseen methodology phrasings 8 of 12 were routed correctly and 6 of 12 retrieved the
  most relevant section (see [Evaluation](#evaluation)). A phrase such as "near Bellandur" can match a registry
  entry of that name; the answer then says which locality it used.
- **Duplicate locality spellings.** The source data spells some places two ways, and a few pairs are both scored
  ("J. P. Nagar" and "Jp Nagar"). They are kept as the data has them, because merging would change scores and
  rankings; see docs/04_DATABASE.md.
- **PII masking is pattern-based.** Emails, phone numbers, links, Aadhaar/PAN-shaped ids, explicit house numbers
  and "my name is …" are masked before any text leaves the process; other names and free-form addresses are not
  detected.
- **The work-area bonus is a grouping** of four areas, not a travel-time calculation.
- **No outcome feedback loop.** Recommendation quality is checked by tests and evaluation sets, not by user
  outcomes. Gemini has not been evaluated.
- **Operations.** The rate limiter is per process (run one API instance), and there is no CI workflow yet: the
  test suites run locally.
- Locality names keep the source data's casing (for example "Hsr Layout", "Btm Layout").

## Documentation

| Document | Contents |
|---|---|
| [01 Project charter](docs/01_PROJECT_CHARTER.md) | goals and scope |
| [02 Architecture](docs/02_ARCHITECTURE.md) | components and data flow |
| [03 Tech stack](docs/03_TECH_STACK.md) | technologies and why |
| [04 Database](docs/04_DATABASE.md) | schemas, tables and migrations |
| [05 NivBot / RAG](docs/05_RAG_ARCHITECTURE.md) | pipeline, validator, evaluation, limitations |
| [06 Urban intelligence](docs/06_URBAN_INTELLIGENCE.md) | anchors, accessibility features, coverage |
| [07 Deployment](docs/07_DEPLOYMENT.md) | Supabase, Render and Vercel checklist, smoke tests, rollback |
| [08 Demo](docs/08_DEMO.md) | demonstration script |
| [Query planner](docs/PLANNER.md) | optional LLM query planner (off by default), workplace landmarks, setup and test report |

## Author

Zaiba Muskan · [GitHub](https://github.com/zmuskan) · [Repository](https://github.com/zmuskan/NIVAAS-V1)
