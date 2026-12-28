<div align="center">

<img src="docs/images/screenshots/logo1.png" alt="NIVAAS logo" width="150">

# NIVAAS

**Find where you belong in Bengaluru.**

Locality intelligence for renters: explainable neighbourhood recommendations, side-by-side comparison,<br>
and an assistant that cites its evidence and needs no language model.

[![Live demo](https://img.shields.io/badge/Live_demo-nivaas--frontend.vercel.app-1F7A5C?style=flat-square)](https://nivaas-frontend.vercel.app)
[![API docs](https://img.shields.io/badge/API-OpenAPI_docs-C9A24B?style=flat-square)](https://nivaas-backend.onrender.com/docs)

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_17-PostGIS-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![React](https://img.shields.io/badge/React-19-20232A?style=flat-square&logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Leaflet](https://img.shields.io/badge/Leaflet-OpenStreetMap-199900?style=flat-square&logo=leaflet&logoColor=white)

<img src="docs/images/screenshots/v3-landing.jpg" alt="NIVAAS landing page: Find where you belong. Five questions. One neighbourhood that feels like home." width="900">

[Product tour](#product-tour) · [Architecture](#architecture) · [How ranking works](#recommendation-engine) · [NivBot](#nivbot-deterministic-rag) · [Data and limits](#data-sources-and-coverage) · [Run it locally](#running-locally)

</div>

> [!NOTE]
> The API runs on a free plan that sleeps when idle, so the first request can take around half a minute.
> Rents come from a dataset published in June 2021, so they are not current prices. Production does not hold amenity
> data yet; see [Data sources and coverage](#data-sources-and-coverage).

## Overview

Choosing where to rent in a large city usually means piecing together listings, maps and other people's opinions.
Listing sites answer "which flat?" but rarely "which neighbourhood, and why?". When a site does rank areas, it
seldom shows how.

NIVAAS answers the neighbourhood question with evidence. It combines a rental listing sample, locality features
engineered from it, and OpenStreetMap data. A deterministic engine ranks localities and shows how every score was
built, and **NivBot** answers questions in plain language from the same data, citing the figures it states.

One design choice runs through the project: **the intelligence lives in the data pipeline, the features and a
transparent formula, not in a model.** A local or hosted LLM can be switched on to reword answers, but it cannot
change a number or a ranking, and a draft that fails validation is never served.

| Principle | In practice |
|---|---|
| **Explainable ranking** | Every recommendation expands into its exact terms: input × weight = points. The same input always gives the same order. |
| **Evidence-grounded assistant** | A validator rejects unsupported numbers, wrong citations, invented localities and reordered rankings. |
| **Honest missing data** | A value that was not measured is shown as missing, with the reason, and never as zero. |
| **No inference cost** | The default assistant needs no model or API key. Median NivBot latency was 9 ms in a local benchmark (260 requests). |

## Product tour

The screenshots show this version's interface on a local copy of the data production holds, which is why amenities read
"not yet mapped".

### 1. Find: five questions, one ranked shortlist

An optional name, a rent budget, where you work or study, up to two priorities, and who is moving. The place search
looks in a local catalogue first; OpenStreetMap's Nominatim service is asked only when the user requests it.

<img src="docs/images/screenshots/v3-find-journey.jpg" alt="Find questionnaire: choosing up to two priorities" width="900">

Results carry a match label (Strong match, Good match, Worth a look) and a one-sentence reason. "How we ranked this"
shows the terms of each match score and what the engine does not consider.

<img src="docs/images/screenshots/v3-find-results.jpg" alt="Find results: Hsr Layout as the top match, with its rent and the reason it matched" width="900">

A destination in one of four work-area groups adds the work-area bonus. Any other located place only shows
straight-line distances, which do not affect the ranking.

### 2. Explore: every scored neighbourhood

All 183 scored localities as cards, with search, rent bands and sorting. Amenity filters appear only when amenity
data is loaded. The city images are AI-generated illustrations, not
photographs of the localities.

<img src="docs/images/screenshots/v3-explore.jpg" alt="Explore page: 183 neighbourhoods with search, rent bands and sorting" width="900">

### 3. Locality details and map

Each locality page shows rent statistics and data freshness, with the score breakdown and all 17 accessibility
features under "Data and methods".

<img src="docs/images/screenshots/v3-locality.jpg" alt="Hsr Layout locality page with its typical asking rent" width="900">

The map is centred on a verified OpenStreetMap **reference point**: a point, not a boundary. Mapped amenities are
drawn only where they are loaded. A locality without a verified point gets a clear message instead of a guessed
position, and rental listings are never placed on the map, because the listing data has no verified coordinates.

<img src="docs/images/screenshots/v3-map.jpg" alt="OpenStreetMap map of Hsr Layout with one marker labelled Locality reference point and a 1 km ring" width="900">

### 4. Compare: side by side, no verdicts

Up to four localities on rent and nearby amenities, with the main differences in plain words and nothing marked as
better or worse. The selection is in the URL, so a comparison can be shared.

<img src="docs/images/screenshots/v3-compare.jpg" alt="Comparison of Koramangala, Hsr Layout and Whitefield" width="900">

### 5. NivBot: ask why

"Why is the first one ranked first?", "Compare HSR Layout and Koramangala", "What about rent?". Follow-ups keep their
context and figures are cited. Topics without data (safety, water supply, walkability, traffic) are named as
unavailable rather than guessed.

<img src="docs/images/screenshots/v3-nivbot.jpg" alt="NivBot explaining why Hsr Layout is ranked first, with numbered sources" width="900">

### On a phone

<p align="center">
  <img src="docs/images/screenshots/v3-mobile-find.jpg" alt="Find results on a phone" width="300">
  &nbsp;&nbsp;
  <img src="docs/images/screenshots/v3-mobile-map.jpg" alt="Locality map of Koramangala on a phone" width="300">
</p>

## Architecture

```mermaid
flowchart LR
    subgraph OFF["Offline ELT jobs (write-guarded)"]
        RAW["Raw data<br/>listings, OpenStreetMap, ward polygons"] --> ING["Ingest and normalise<br/>raw, staging, core"]
    end
    ING --> DB[("PostgreSQL + PostGIS")]
    DB <--> FE["Feature engineering<br/>one ordered transaction"]
    subgraph API["FastAPI (read-only)"]
        LI["Locality catalogue<br/>rent, scores, accessibility"]
        RE["Recommendation engine<br/>deterministic formula"]
        PL["Place search<br/>local catalogue"]
        NB["NivBot<br/>understand, retrieve,<br/>compose, validate"]
        LI --> NB
        RE --> NB
    end
    DB --> LI
    DB --> RE
    DB --> NB
    DB --> PL
    AN["Verified reference points<br/>versioned JSON file"] --> LI
    AN --> PL
    LI --> UI["React app<br/>Find, Explore, Locality,<br/>Compare, NivBot"]
    RE --> UI
    PL --> UI
    NB --> UI
    NOM["OSM Nominatim"] -. "only when the user asks" .-> PL
    TILES["OSM map tiles"] --> UI
    LLM["Optional LLM<br/>off by default"] -. "constrained" .-> NB
```

Scores and rankings are computed only by deterministic code from the database. An LLM, when enabled, can
interpret the wording of a question or reword an answer from cited evidence; it cannot write SQL, change a number,
add a locality or reorder the engine's results, and anything that fails validation falls back to the
deterministic answer.

The API only reads. All writes happen in offline ELT jobs, so serving a request never triggers ingestion or
scraping. Component and data-flow details are in [docs/02_ARCHITECTURE.md](docs/02_ARCHITECTURE.md), and
the schema is in [docs/04_DATABASE.md](docs/04_DATABASE.md).

### Deployment architecture

```mermaid
flowchart LR
    B["Browser"] -->|"static app"| V["Vercel<br/>React build, deep-link rewrite"]
    B -->|"HTTPS JSON"| R["Render<br/>FastAPI, 1 instance<br/>LLM_PROVIDER=none"]
    B -->|"map tiles"| O["OpenStreetMap"]
    R -->|"read-only queries"| S[("Supabase<br/>PostgreSQL + PostGIS")]
    E["ELT jobs<br/>run offline, never on Render"] -->|"owner role"| S
```

| Tier | Platform | Notes |
|---|---|---|
| Frontend | Vercel | `npm run build`; `vercel.json` rewrites deep links to `index.html`; `VITE_API_BASE_URL` points at the API |
| API | Render | `uvicorn backend.app.main:app`; health check `/health`; one instance (the NivBot rate limiter is per process) |
| Database | Supabase | reached through the transaction pooler (prepared statements disabled); the deployment guide sets up a separate read-only role for the API |

The step-by-step checklist, including the read-only role, smoke tests and rollback, is in
[docs/07_DEPLOYMENT.md](docs/07_DEPLOYMENT.md).

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 6, Tailwind CSS 3, React Router 6, Leaflet, Framer Motion; Vitest and Testing Library |
| Backend | Python 3.12, FastAPI, Pydantic settings, psycopg 3 with a connection pool, httpx |
| Database | PostgreSQL 17 with PostGIS 3.5 (Docker locally, Supabase in production) |
| Data pipelines | Python ELT jobs in `elt/`; OpenStreetMap Overpass and Nominatim |
| Retrieval | SQL templates, the recommendation engine, in-process BM25 (no vector database; optional in-memory dense retrieval with `nomic-embed-text` via Ollama, off by default) |
| LLM (optional) | none by default. Answer rewording: Ollama `llama3.2` locally, or Gemini (not evaluated). Query planner: Groq free tier, off by default. A Langfuse exporter exists but live tracing has not been verified |
| Hosting | Render (API), Vercel (frontend), Supabase (database) |

## Recommendation engine

Four different numbers are involved, and they are easy to confuse:

| Score | Where it is shown | Definition |
|---|---|---|
| NIVAAS score (`final_score`) | locality page and Compare, under "Data and methods" | platform score, defined under [Feature engineering](#feature-engineering) |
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

## Data sources and coverage

| Data | Volume | Source | In production |
|---|---|---|---|
| Rental listings / properties | 500 / 460 | historical asking rents: Kaggle dataset of Makaan.com listings, published June 2021, imported 2 August 2026 | yes |
| Locality names (registry) | 1,122 | listing addresses, ward data | yes |
| Scored localities | 183 | localities with listings and computed features | yes |
| Localities with a verified reference point | 103 of 183 | OpenStreetMap / Nominatim matches | yes, from a versioned file |
| Mapped amenities | 20,651 in 11 categories | OpenStreetMap via Overpass | **not loaded** |
| Localities measured on every accessibility feature | 97 of 183 | computed from the amenities; of the other 6 verified locations, 3 are measured on some features and 3 on none, because their search areas extend beyond the ingested area | **not loaded** |
| Ward polygons | 243 | BBMP wards (KGIS) | offline use only |

> [!IMPORTANT]
> **Production has no amenity data yet** (checked 28 December 2026). There, amenity highlights and map layers say so,
> Explore hides its amenity filters, and the food, parks and essentials priorities score a neutral 50 everywhere, so
> they do not change the order. Loading the data is a separate, reviewed step
> ([docs/07_DEPLOYMENT.md](docs/07_DEPLOYMENT.md) §2.6). The accessibility and evaluation figures in this README come
> from the local database.

### Data pipeline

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

## Evaluation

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

<details>
<summary><strong>How each set was built and used</strong></summary>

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

</details>

## Testing

| Suite | Command | Count | Covers |
|---|---|---|---|
| Backend unit + integration | `python -m pytest -q` | 895 passed, 1 skipped (2026-12-28) | NLU, validator, response contract, pipeline failure modes, engine golden outputs, ELT matching and normalisers; API, NivBot pipeline and regressions, score-formula reproduction, feature-pipeline order and rollback, migrations, write guards, PII redaction, zero-cost mode against the local database |
| Frontend | `npm test` (Vitest + Testing Library) | 63 passed (2026-12-28) | pages, locality map, Compare's loading states, the age of the rents, missing-value rendering, NivBot state, citations, follow-ups, error and retry |
| Static checks | `npm run lint`, `npm run build` | – | ESLint with zero warnings allowed; strict TypeScript (`tsc -b`) and the production build. `npm run typecheck` on its own checks no files, because the root `tsconfig.json` lists none |
| NivBot evaluation | `python -m eval.run_eval --provider none`, `python -m eval.run_holdout --provider none` | 53 + 35 turns | see [Evaluation](#evaluation) |
| Latency | `python -m eval.benchmark --provider none --iterations 20` | 260 requests | per-stage and end-to-end latency |

Integration tests read the local database and skip themselves when it is unreachable. Tests that exercise writes do so inside a transaction that is rolled back, and refuse a non-local database; none commits a change.

## Running locally

Prerequisites: Python 3.12, Docker, and Node.js 22.22 or later in the 22 line, or 24.15 or later (the frontend tests
need it).

**1. Configure.** Copy the example settings, then set `POSTGRES_PASSWORD` and use the same password in
`DATABASE_URL=postgresql://nivaas:<password>@localhost:5432/nivaas`. Everything else is optional.

```bash
cp .env.example .env
```

**2. Database and backend**, from the repository root:

```bash
docker compose up -d postgres
python -m venv .venv
source .venv/bin/activate               # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
python db/build_local.py                # migrations, listing load and features, in a fixed order
uvicorn backend.app.main:app --reload --port 8000
```

`db/build_local.py` is for a local database only, never production. To add OpenStreetMap amenities as well, run
`python db/build_local.py --accessibility` (about 25 minutes; add `--offline` to reuse the cache from an earlier run).

**3. Frontend**, in a second terminal:

```bash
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
  components/           journey, results, locality map, score breakdown, accessibility table, NivBot
  lib/                  the single API client (api.ts), map tile settings, formatting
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

## Limitations

- **The rents are old.** The listing file was published in June 2021. They are historical asking rents,
  not current market prices, and the app and NivBot say so. August 2026 is only when NIVAAS imported them.
- **Small listing sample.** There are 500 listings; only 26 of the 183 scored localities have 5 or more, and 89
  have one. Rent figures from fewer than 5 listings are marked as indicative.
- **The NIVAAS score mostly reflects listing volume** (about 0.6 of its weight), because the family score is a
  copy of inventory and inventory and rental activity are highly correlated.
- **Production has no amenity data yet.** See [Data sources and coverage](#data-sources-and-coverage).
- **Maps show one reference point per locality**, for 103 of 183 localities. The other 80 have no map.
- **Place search can match the wrong place.** On 28 December 2026, searching OpenStreetMap for "Lalbagh Botanical
  Garden" offered only a different park. The app names the place it used, so check it.
- **Some API responses are slow.** On the same day the locality list and detail requests took about 4 seconds in
  production.
- **Accessibility coverage is partial.** In the local database, 86 of the 183 localities are not measured on every feature: 80 have no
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

## Credits and licence

- **Map data, reference points and amenities:** © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
  available under the [Open Database License](https://opendatacommons.org/licenses/odbl/). Place lookup uses
  [Nominatim](https://nominatim.org/), and amenities were collected with the Overpass API. The app shows this
  attribution on every map.
- **Map tiles:** OpenStreetMap's standard tiles, used under its
  [tile usage policy](https://operations.osmfoundation.org/policies/tiles/). The provider can be changed with
  `VITE_MAP_TILE_URL`. Maps are drawn with [Leaflet](https://leafletjs.com/).
- **Rental listings:** from the Kaggle dataset
  [House Rent Prices of Metropolitan Cities in India](https://www.kaggle.com/datasets/saisaathvik/house-rent-prices-of-metropolitan-cities-in-india),
  which its author extracted from Makaan.com.
- **Ward boundaries:** BBMP wards from KGIS, Government of Karnataka.
- **Images:** the city images and the logo are AI-generated. They do not show real places in Bengaluru.
- **Hero video:** original footage, editing and composition by Zaiba Muskan, with animation added in Canva. It has no audio and is
  not covered by the MIT licence.

**Code licence:** original NIVAAS source code and documentation are under the [MIT licence](LICENSE). It does **not**
cover the datasets, images, video, map tiles or other third-party material. For some of these, redistribution rights have
not been established. [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) records what is known about each.

Built by **Zaiba Muskan** · [GitHub](https://github.com/zmuskan) · [Repository](https://github.com/zmuskan/NIVAAS-V1)
