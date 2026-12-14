<p align="center">
  <img src="docs/images/screenshots/logo1.png" alt="NIVAAS Logo" width="120">
</p>

<h1 align="center">NIVAAS</h1>
<p align="center"><strong>Bengaluru locality intelligence: rent, listings, mapped amenities and explainable recommendations</strong></p>
<p align="center">An earlier version is deployed at <a href="https://nivaas-nivaas1.vercel.app">nivaas-nivaas1.vercel.app</a>; the version in this repository has not been deployed yet.</p>

NIVAAS helps someone choosing where to rent in Bengaluru compare localities on evidence rather than impressions. It
combines a rental listing sample, locality scores computed from it, and transport and amenity data from
OpenStreetMap. A deterministic recommendation engine ranks localities and shows how every score was built, and
NivBot answers questions in plain language from the same data, citing each figure.

The intelligence lives in engineered features and a transparent scoring formula. NivBot needs no language model
and no API key: by default it answers deterministically from retrieved evidence. A local or hosted model can be
switched on to reword answers, but it cannot change a number or a ranking, and a draft that fails validation is
never served.

<p align="center">
  <img src="docs/images/screenshots/v2_02_find.png" alt="Find: ranked localities with the engine's score breakdown" width="820">
</p>

## What it does

**Find** takes a rent budget, who is moving, one priority and an optional work-area group, and returns the engine's
ranking. Each result expands into the exact terms of its match score (input × weight = points), and the page lists
what the engine does not consider.

**Explore** lists every scored locality with its NIVAAS score and city rank, rent, listings and four headline
accessibility values, with search, sorting and filters. Values that were not measured show as "–", never as zero.

**Locality pages** show rent statistics, the breakdown of the NIVAAS score, 17 accessibility features grouped by
topic (each missing value with its reason), and the OpenStreetMap reference point with the 1 km and 2 km radii used.

**Compare** puts up to four localities side by side without marking any value as better or worse, and leaves out
rows that no selected locality has data for.

**NivBot** answers questions such as "Compare HSR Layout and Koramangala", "What about hospitals?", "Which
localities have the best metro access?" or "Why is the first one ranked first?". Follow-ups keep their context. Every
figure is cited, and topics without data (safety, water supply, walkability, traffic) are named as unavailable.

<p align="center">
  <img src="docs/images/screenshots/v2_06_nivbot.png" alt="NivBot explaining a recommendation's match score, with sources" width="820">
</p>
<p align="center">
  <img src="docs/images/screenshots/v2_04_locality.png" alt="Locality page" width="410">
  <img src="docs/images/screenshots/v2_05_compare.png" alt="Comparison" width="410">
</p>

## Data

| Data | Volume | Source |
|---|---|---|
| Locality names (registry) | 1,122 | listing addresses, ward data |
| Scored localities | 183 | localities with listings and computed features |
| Properties / listings | 460 / 500 | rental listing sample |
| Mapped amenities | 20,779 | OpenStreetMap via Overpass (ODbL) |
| Localities with a verified map location | 103 of 183 | OpenStreetMap / Nominatim matches |
| Localities measured on every accessibility feature | 97 of 183 | Of the 103 verified locations, 3 are measured on some features and 3 on none: their search areas extend beyond the ingested area |

The listing sample is small: rent figures for localities with fewer than 5 listings are marked as indicative.
Amenity counts are what OpenStreetMap has mapped, which can undercount, and distances are straight-line from a
reference point, not walking distance. Method, coverage and limits are in
[docs/06_URBAN_INTELLIGENCE.md](docs/06_URBAN_INTELLIGENCE.md).

## How ranking works

Four different numbers are involved, and they are easy to confuse:

| Score | Where it is shown | Definition |
|---|---|---|
| NIVAAS score (`final_score`) | Explore, locality page, Compare | 0.30 rent + 0.20 inventory + 0.20 rental activity + 0.15 student + 0.15 family |
| `overall_score` (legacy) | `/localities` API only | 0.40 family + 0.40 inventory + 0.20 rental activity |
| Match score | Find | the recommendation engine's score for one search (below) |
| Work-area bonus, profile similarity | Find, inside the match score | +35 points, and up to +5 points |

The inputs come from the listing sample. Rent score is `100 × (1 − avg_rent / highest avg_rent)`. Inventory is
3 points per listing, capped at 100. Rental activity is `ln(1 + properties) / ln(1 + most properties) × 100`;
it counts listed properties, not population. The student score is 0.7 rent + 0.3 inventory, and the family score
is currently a copy of the inventory score. Expanded, the NIVAAS score is therefore 0.405 rent + 0.395 inventory +
0.20 rental activity. That matches the stored values for all 183 localities to within rounding. Listing and
property counts are nearly the same signal (correlation 0.98), so about 0.6 of the score reflects how many
listings a locality has in the sample.

The **recommendation engine** computes a match score per locality from that platform score (0.25), lifestyle fit
(0.20), priority fit (0.25), budget fit (0.20) and listing inventory (0.10), adds a fixed bonus for localities in the
user's work-area group and a small cosine-similarity term, and caps the result at 100. Ties are broken by the
uncapped score, then by name, so identical input always gives identical output. Below a ₹60,000 budget, localities
with fewer than 5 listings are skipped.

Accessibility features are descriptive and are not used in either score. A study of whether they could be
([eval/access_scoring_study.py](eval/access_scoring_study.py)) found that coverage is uneven and biased towards
higher-rent localities, so integrating them now would distort rankings.

## NivBot

The pipeline is input validation → query understanding (rule-based intent, entities, budget and follow-up
resolution) → retrieval (parameterised SQL templates, the recommendation engine, PostGIS-derived features and BM25
over methodology notes) → evidence assembly with ids → generation → validation → response.

The model receives only the assembled evidence and must return sentences tied to evidence ids. A validator rejects
any draft with an unsupported number, a wrong citation, an invented locality, a reordered engine ranking, a vague
comparative ("better connected") or a straight-line distance presented as walking distance. A rejected draft is
replaced by a deterministic answer built from the same evidence, so every served answer is grounded. The model never
writes SQL.

Design, evaluation and latency details are in [docs/05_RAG_ARCHITECTURE.md](docs/05_RAG_ARCHITECTURE.md).

### Operating modes

| Mode | `LLM_PROVIDER` | Needs | Cost |
|---|---|---|---|
| Deterministic (default) | `none` | PostgreSQL | none |
| Local LLM | `ollama` | an Ollama server (`llama3.2`) | none; local GPU/CPU |
| Hosted LLM | `gemini` | `GEMINI_API_KEY` | per request |

Retrieval, evidence and validation are the same in every mode. An external provider is called only when chosen
explicitly; an API key on its own enables nothing. The deterministic mode is a full conversational system:
locality facts, comparisons, metro, bus, healthcare, education, grocery, restaurant, park and gym access,
affordability against a stated budget, rankings, recommendation explanations, coverage and missing-data questions,
follow-ups, and explicit refusals for topics without data. `tests/integration/test_zero_cost_mode.py` runs it with
all keys removed and network access blocked.

## Evaluation

Measured on the local database; result files are in [eval/results/](eval/results/).

| Measure | Deterministic | Local LLM (`llama3.2`) |
|---|---|---|
| Hold-out set, first blind run (31 cases / 35 turns): retrieval recall / precision | 0.962 / 1.000 | – |
| Hold-out, first blind run: grounded / citation correct / unsupported claims | 0.971 / 1.000 / 0.029 | – |
| Hold-out, current: served answers grounded / unsupported claims | 1.000 / 0.000 | 1.000 / 0.000 |
| Raw LLM drafts accepted by the validator | – | 16 of 31 (51.6%) |
| Raw LLM drafts with an unsupported claim | – | 41.9% |
| End-to-end latency p50 / p95 | 9.0 / 16.5 ms (260 requests) | 1.9 / 5.5 s (hold-out) |
| Methodology retrieval (BM25, 24 queries): hit@1 / recall@3 | 0.750 / 0.771 | – |

The current deterministic hold-out score is perfect only because four cases were fixed after the first blind run;
the first-run figures are the independent ones. The development set (46 cases) is also at 1.000 and is a
regression check, not evidence of generalisation. Half of the local model's drafts contain a claim the evidence
does not support; the validator catches them and the deterministic answer is served instead, which is why the
deterministic mode is the default.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        L[Rental listing sample]
        O[OpenStreetMap<br/>Overpass + Nominatim]
        W[BBMP ward polygons]
    end
    subgraph ELT["ELT (Python, offline)"]
        I[ingest, stage, load] --> F[feature engineering<br/>rent, inventory, density, scores]
        A[locality anchors] --> X[PostGIS accessibility<br/>features + status reasons]
    end
    L --> I
    O --> A
    O --> X
    W --> A
    subgraph DB["PostgreSQL + PostGIS"]
        C[(core: localities,<br/>listings, amenities, anchors)]
        FS[(feature_store: features<br/>+ missing-data status)]
    end
    F --> FS
    X --> FS
    I --> C
    subgraph API["FastAPI"]
        R[recommendation engine]
        P[locality, compare, map APIs]
        N[NivBot: rules NLU → SQL + engine + BM25 retrieval<br/>→ evidence → composer or LLM draft → validator]
    end
    FS --> R & P & N
    C --> P & N
    R --> N
    LLM[optional LLM<br/>Ollama / Gemini] -. drafts only .-> N
    UI[React + Vite frontend<br/>Find, Explore, Compare, Locality, NivBot] --> API
```

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, React Router, Leaflet |
| Backend | FastAPI, psycopg 3 with a connection pool |
| Database | PostgreSQL 17 with PostGIS (Supabase in production, Docker locally) |
| Data pipelines | Python ELT jobs in `elt/` (listings, wards, OpenStreetMap, features, quality report) |
| LLM (optional) | none by default; Ollama `llama3.2` locally or Gemini; optional Langfuse tracing |
| Hosting | Render (API), Vercel (frontend) |

Component and data-flow details: [docs/02_ARCHITECTURE.md](docs/02_ARCHITECTURE.md). Schema:
[docs/04_DATABASE.md](docs/04_DATABASE.md). Deployment checklist: [docs/07_DEPLOYMENT.md](docs/07_DEPLOYMENT.md).
Demonstration script: [docs/08_DEMO.md](docs/08_DEMO.md).

```text
backend/app/     FastAPI app: api/, services/ (engine, locality catalog), rag/ (NivBot), schemas/
frontend/nivaas-frontend/src/
                 pages/, components/, lib/api.ts (the one API client), test/
db/              migrations/, migrate.py, build_local.py (reproducible local build)
elt/             ingestion and feature pipelines
eval/            NivBot evaluation sets, runners, latency benchmark, results/
tests/           pytest unit and integration tests
docs/            architecture, database, RAG and urban-intelligence documentation
```

## Running locally

Prerequisites: Python 3.12, Node.js 18+, Docker.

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

No model or API key is needed. Optional local LLM: `ollama pull llama3.2`, then set `LLM_PROVIDER=ollama` in
`.env`; the app keeps working if Ollama is stopped.

A fresh build loads a deterministic sample of 150 localities. The development database described above holds an
earlier 183-locality load of the same listings; the loader refuses to mix the two (`SampleMismatchError`). Running
the build twice produces byte-identical content snapshots (`--snapshot`).

Checks:

```bash
python -m pytest -q                                   # backend unit and integration tests
cd frontend/nivaas-frontend && npm run lint && npm test && npm run build
python -m eval.run_holdout --provider none            # frozen hold-out evaluation
python -m eval.benchmark --provider none --iterations 20
```

API documentation is served at `http://localhost:8000/docs`.

## Limitations

- The listing sample (500 listings) is small; many localities rest on a handful of listings.
- 86 of the 183 scored localities are not measured on every accessibility feature: 80 have no verified map location;
  of the other 6, 3 are measured on some features and 3 on none, because their search areas extend beyond the area
  whose amenities were ingested.
- The NIVAAS score is driven largely by how many listings a locality has in the sample (about 0.6 of its weight).
- OpenStreetMap counts are what has been mapped, not complete real-world counts; distances are straight-line.
- The NLU is rule-based: phrasings far from the evaluated ones can be misunderstood (the answer stays grounded but
  may be less relevant). Three known routing gaps are listed in `docs/05_RAG_ARCHITECTURE.md` §10.
- The work-area bonus is a grouping of four areas, not a travel-time calculation.
- There is no user feedback loop; recommendation quality is checked by tests and evaluation sets, not by outcomes.

## Author

Zaiba Muskan · [GitHub](https://github.com/zmuskan) · [Repository](https://github.com/zmuskan/NIVAAS-V1)
