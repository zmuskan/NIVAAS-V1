# 07 — Deployment checklist

Target: FastAPI on Render, PostgreSQL + PostGIS on Supabase, the React build on Vercel. Every step below that
changes a hosted system is marked **(approval)**: run it only when the release has been approved.

Status on 2026-12-28: v3 is not deployed. What is live, and the release order, are in §6.1.

Nothing in this checklist needs an LLM or an API key. The deployed backend runs NivBot in deterministic mode
(`LLM_PROVIDER=none`); Render cannot reach an Ollama server on a developer's machine.

---

## 1. Before deploying (local)

```bash
python -m pytest -q                                    # backend unit + integration (needs the local database)
cd frontend/nivaas-frontend && npm ci && npm run lint && npm test && npm run build && cd ../..
python db/migrate.py --status                          # local ledger: 0 pending
python -m eval.run_holdout --provider none             # hold-out evaluation, deterministic
```

All four must pass. `tests/integration/test_zero_cost_mode.py` is the check that the default configuration needs
no model, no key and no outbound request.

---

## 2. Database (Supabase)

### 2.1 Connection strings

Two roles, two URLs:

| Role | Used by | Privileges |
|---|---|---|
| Owner (Supabase `postgres`) | schema, migrations, data restore | full |
| `nivaas_api` (created in 2.4) | the Render API | `SELECT` on `core`, `feature_store`, `analytics`; read-only transactions |

Render's network is IPv4; Supabase's direct host is IPv6-only. Use the **Supavisor pooler** connection string from
Supabase → Project Settings → Database → Connection string:

```
postgresql://nivaas_api.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
```

Port 5432 is session mode; 6543 (transaction mode) also works, because the API's connection pool disables
server-side prepared statements (`backend/app/database.py`).

### 2.2 The production database as it is (December 2026)

Production is an existing Supabase database of the same lineage as the local one (same `locality_id` values for all
183 scored localities, checked 2026-12-28 through `GET /analytics`). Read from the live API on 2026-12-28:

| Data | Production | Local database |
|---|---|---|
| Listings / properties | 500 / 460 | 500 / 460 |
| Scored localities | 183 | 183 |
| Listing-derived features (12) | 2,196 rows, computed 2026-08-21 | 2,196 rows |
| Accessibility features (17) | **none: 0 of 183 localities** | 1,695 rows, 100 localities |
| OpenStreetMap amenity rows | recorded as not loaded (2026-12-25, see §2.6); the API cannot count them, `00_preflight.sql` step 8 can | 20,651 |
| `feature_store.locality_feature_status`, `metadata.pipeline_run` | absent | present |
| `core.locality_anchor` | absent or empty (no locality has a location) | 183 rows |
| `core.amenity.last_seen_at`, `updated_at` (migration 004) | absent | present |

An earlier version of this section said production held 20,779 amenities, all 29 feature names and 100 localities
with accessibility values. **That was wrong: those are the local database's figures.** `metadata.schema_migration`,
`core.admin_ward` and `feature_store.feature_definition` were also recorded as absent from production on
2026-12-15; the API does not expose them, so that has not been re-checked.

**No database change is needed to deploy the current code on it.** The API reads only `core`, `feature_store` and
`analytics`. Without (or with an empty) `locality_feature_status` it takes each accessibility status from the stored
value. That is exact for every measured value: `elt/features/locality.py` stores a value only when the status is
`ok` or `zero_in_source`, and `zero_in_source` is a count of 0. What it cannot reproduce is why a value is missing:
that is shown as `not_computed`, "no measured value is recorded for this locality".

Map reference points: when `core.locality_anchor` is absent or empty, v3 reads
`backend/app/data/locality_anchors.json` (103 verified anchors, all of whose names exist on production). The
backend deployed today (`198097a`) does not have that file and returns `location: null`.

Without the accessibility features v3 runs, but these parts have no data on production (§2.6):

- amenity labels, highlights and facts read "not yet mapped", and Explore's amenity filters match nothing;
- the food, parks and essentials priorities score a neutral 50 for every locality, so they do not affect the order;
- NivBot answers amenity questions with "no measured value is recorded";
- the amenity map gives a reason instead of markers.

`tests/integration/test_access_without_status_table.py` checks, on the local database, that the derived path returns
the same values, statuses, rankings and `/localities` response as the status-table path.

Read-only checks before deploying (Supabase SQL editor):

```sql
SELECT feature_name, count(*) FROM feature_store.locality_feature GROUP BY 1 ORDER BY 1;
  -- 12 rows, 183 each; 29 rows once part 1 of the restoration (§2.6) is loaded
SELECT to_regclass('feature_store.locality_feature_status'), to_regclass('core.locality_anchor');
SELECT to_regclass('analytics.locality_metrics'), to_regclass('analytics.locality_mapping');   -- both must exist
```

**Do not run `db/migrate.py` against production for this release.** The code needs no migration: the property
API reports production's old `(0, 0)` placeholder coordinates as null. Rehearsed on 2026-12-16 on a
production-shaped copy (the local database without the six tables production lacks), migrations 001–007 all
apply, a second run applies nothing, and the only existing rows changed are the 460 property coordinates, which
migration 007 turns from `(0, 0)` into NULL (their `updated_at` is kept, so data freshness is unaffected);
listings and all 3,891 feature values of that copy are unchanged (production itself holds 2,196).
It also adds empty anchor and status tables, which do not bring back map pins or missing-value reasons. Applying it to production is therefore a separate, approved
operation: take a dump first (§6), run `python db/migrate.py --status`, then `python db/migrate.py` with the
owner URL and `NIVAAS_ALLOW_REMOTE_WRITES=1` for that one run. Copying `core.locality_anchor` and
`feature_store.locality_feature_status` rows from the local database is another separate step.

### 2.2.1 Check the migration state

```bash
DATABASE_URL='<owner url>' python db/migrate.py --status
```

`--status` changes nothing. It lists applied and pending migrations from `metadata.schema_migration`.

### 2.3 Schema and data (approval)

**Never run `db/build_local.py` against production.** It loads the deterministic 150-locality sample; the local
development database holds the earlier 183-locality load, and `elt.core` refuses to mix the two
(`SampleMismatchError`).

**A new, empty database:** copy schema and data together from the local database. This procedure was rehearsed
locally into an empty database (exit code 0; 1,122 localities, 500 listings, 183 scored localities, 20,779
amenities, 183 anchors and the 6-row migration ledger all identical to the source). Restoring data only onto a
schema built from `db/schema/` does **not** work: the schema scripts seed reference rows that then collide.

```bash
# extensions first (Supabase: Database -> Extensions, or SQL)
psql '<owner url>' -c 'CREATE EXTENSION IF NOT EXISTS postgis' \
                   -c 'CREATE EXTENSION IF NOT EXISTS "uuid-ossp"' \
                   -c 'CREATE EXTENSION IF NOT EXISTS vector'      # only the retired rag.* tables use it

# dump every application schema (public holds only extension objects)
docker exec nivaas-postgres pg_dump -U nivaas -d nivaas -Fc --no-owner --no-privileges -N public -f /tmp/nivaas.dump
docker cp nivaas-postgres:/tmp/nivaas.dump ./nivaas.dump          # *.dump is git-ignored
pg_restore --no-owner --no-privileges --exit-on-error -d '<owner url>' ./nivaas.dump

DATABASE_URL='<owner url>' python db/migrate.py --status          # expect 7 applied, 0 pending
```

**An existing database:** check, then apply only pending migrations.

```bash
DATABASE_URL='<owner url>' python db/migrate.py --dry-run
NIVAAS_ALLOW_REMOTE_WRITES=1 DATABASE_URL='<owner url>' python db/migrate.py
```

Every script that writes to the database (`db/migrate.py` when applying, `db/build_local.py`, the feature
generators, every ELT pipeline and loader) refuses a non-local host unless `NIVAAS_ALLOW_REMOTE_WRITES=1` is set
for that one command (`backend/app/write_guard.py`). `--status` and `--dry-run` only read and need no override.

Migrations are idempotent and each runs in its own transaction; an applied migration whose file has changed stops
the run.

### 2.4 Verify

Compare counts with the local database (now: 1,122 localities, 500 listings, 183 scored localities):

```sql
SELECT (SELECT count(*) FROM core.locality) AS localities,
       (SELECT count(*) FROM core.listing) AS listings,
       (SELECT count(DISTINCT locality_id) FROM feature_store.locality_feature
         WHERE feature_name = 'final_score') AS scored;
```

### 2.5 Read-only API role (approval)

Verified locally: the full integration suite (63 tests) passes connected as this role, and writes fail with
"cannot execute UPDATE in a read-only transaction".

```sql
CREATE ROLE nivaas_api LOGIN PASSWORD '<generated>' NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE postgres TO nivaas_api;
GRANT USAGE ON SCHEMA core, feature_store, analytics TO nivaas_api;
GRANT SELECT ON ALL TABLES IN SCHEMA core, feature_store, analytics TO nivaas_api;
ALTER DEFAULT PRIVILEGES IN SCHEMA core, feature_store, analytics GRANT SELECT ON TABLES TO nivaas_api;
ALTER ROLE nivaas_api SET default_transaction_read_only = on;
```

The ELT jobs and migrations keep using the owner role and never run on Render. The two roles have separate
passwords: resetting the database password in Supabase changes `postgres` only, not `nivaas_api`. Through the pooler
the owner's user name is `postgres.<project-ref>`, and special characters in a password must be percent-encoded in
the URL.

### 2.6 Accessibility and amenity data (optional, approval)

Not needed to deploy, and not run on production. The plan, checks and rollback are in
[deploy/PRODUCTION_AMENITY_RESTORATION.md](deploy/PRODUCTION_AMENITY_RESTORATION.md); the scripts are generated
locally into `data/exports/production_restoration/` (git-ignored).

| Part | Rows | Gives v3 | Schema change |
|---|---|---|---|
| 1. Accessibility features | 1,695 (100 localities) | labels, filters, working food/parks/essentials priorities, NivBot amenity answers | none |
| 2. OpenStreetMap amenities | 20,646 | map markers, nearby-places lists, OpenStreetMap places in destination search | needs `core.amenity.locality_id` to be nullable; not approved if it is not |

On 2026-12-28 all 100 target localities matched production by name and average rent through the public API. That
does not replace `00_preflight.sql`, which must pass first. Part 1 is recommended for v3; part 2 can wait. Both
use the owner role: `nivaas_api` is read-only.

---

## 3. Backend (Render web service)

| Setting | Value |
|---|---|
| Root directory | repository root |
| Runtime | Python 3.12 (`runtime.txt`) |
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |
| Instances / workers | 1 (the NivBot rate limiter is per process) |

Environment variables:

| Variable | Value | Required |
|---|---|---|
| `DATABASE_URL` | `nivaas_api` pooler URL from 2.1 | yes |
| `ENVIRONMENT` | `production` | no |
| `CORS_ORIGINS` | `["https://<vercel-domain>"]` (JSON list) | yes, if the domain differs from the defaults in `config.py` |
| `LLM_PROVIDER` | `none` | no (default) |
| `NIVBOT_TRUST_PROXY_HEADERS` | `true` | recommended, then verify (section 5) |
| `NIVBOT_RATE_LIMIT_PER_MINUTE` | `30` | no |
| `LOG_LEVEL` | `INFO` | no |
| `GEOCODER_PROVIDER` (v3) | `nominatim` (default) or `off` | no |
| `NOMINATIM_USER_AGENT` (v3) | an identifying string; the default names NIVAAS | no |

With `nominatim`, the API sends a destination search to OpenStreetMap's public Nominatim service, only when a user
asks for it (at most one request per second for the process, cached). `off` keeps the search to the local catalogue.

Leave `GEMINI_API_KEY` and the `LANGFUSE_*` variables unset. Set them only with an explicit decision to use a
hosted model or tracing, and then also set `LLM_PROVIDER=gemini`.

---

## 4. Frontend (Vercel project)

| Setting | Value |
|---|---|
| Root directory | `frontend/nivaas-frontend` |
| Framework preset | Vite |
| Install command | `npm ci` |
| Build command | `npm run build` |
| Output directory | `dist` |
| Environment variable | `VITE_API_BASE_URL=https://<render-service>.onrender.com` (no trailing slash) |

`VITE_API_BASE_URL` is required. Without it the bundle would call `http://localhost:8000` (the development default
in `src/lib/api.ts`), which is how the first v2 deploy failed. A production build on Vercel or CI (`VERCEL` or
`CI` set) now **fails** when the value is missing, not an http(s) URL, or a loopback address (`apiBaseCheck.ts`),
so a misconfigured build never replaces the live deployment. A local `npm run build` only prints a warning.

`vercel.json` rewrites every path to `index.html` so deep links such as `/locality/hsr-layout` load.
`VITE_*` values are compiled into the public bundle: never put a secret in one. Production builds include source
maps (`vite.config.ts`); the source is public on GitHub, so this exposes nothing new.

---

## 5. After deploying (smoke tests)

```bash
API=https://<render-service>.onrender.com
curl -s $API/health                              # {"status":"healthy","database":true}
curl -s $API/nivbot/status                       # "mode":"deterministic","provider":"none"
curl -s "$API/localities?limit=1"
curl -s -X POST $API/nivbot/chat -H 'Content-Type: application/json' \
     -d '{"question":"Compare HSR Layout and Koramangala"}' | head -c 400
curl -s -o /dev/null -w '%{http_code}\n' -X POST $API/nivbot/chat -H 'Content-Type: application/json' -d '{"question":""}'   # 422
curl -s -o /dev/null -w '%{http_code}\n' -H 'Origin: https://example.com' $API/health   # no Access-Control-Allow-Origin header expected
```

For v3, also:

```bash
curl -s "$API/places/search?q=whitefield"                    # catalogue results
curl -s "$API/localities/Koramangala/amenities?radius=1000"  # "available": false with a reason until §2.6 is loaded
```

Then open the Vercel URL and check Find, Explore, Compare, one locality page and a NivBot conversation.

**Rate limiting behind the proxy.** With `NIVBOT_TRUST_PROXY_HEADERS=true` the limiter keys on the last
`X-Forwarded-For` hop. Confirm from two different networks that one client hitting the limit (HTTP 429 after 30
questions in a minute) does not block the other. If it does, the last hop is a proxy address: set the variable back
to `false` and key on the connection address until the proxy chain is known.

---

## 6. Rollback

- Render and Vercel: redeploy the previous successful deploy from each dashboard.
- Database: migrations add objects idempotently and are not reversed automatically. Take a dump before applying a
  migration (`pg_dump -Fc '<owner url>' > pre_migration.dump`) and restore it if a migration must be undone.
  Migration 007 also carries its own reverse statements in its header comment (restores the `(0, 0)` placeholder
  and the NOT NULL constraints); they were tested on a local copy.

## 6.1 Release order for the `feature/nivbot-planner-release-hardening` branch

State on 2026-12-28, read from the live sites and GitHub:

| Where | Version |
|---|---|
| `main` | `e872a6c`; the feature branch is 10 commits ahead, 0 behind |
| Render (API) | feature-branch code matching `198097a`: it serves `/data/freshness` and reports missing amenity columns, which only that commit does. It has no v3 endpoints |
| Vercel (production frontend) | the September 2026 interface (`b65e471`), not v2 or v3, although the last Production deployment recorded on GitHub is `e872a6c` |
| v3 | local working tree only: not committed, pushed or deployed |

None of these steps needs a database change (§2.2). Each needs its own approval.

1. In Render, check the tracked branch and the auto-deploy setting **before pushing the feature branch**: the
   service already runs that branch's code, so a push may deploy the backend.
2. Commit v3 and push the feature branch. Check the Vercel Preview. The v3 pages need the v3 backend, and the
   Preview's address is not in the default `CORS_ORIGINS`, so expect API calls from it to be refused.
3. Optional: load the accessibility features (§2.6, part 1), before or after the deploy.
4. Backend first: deploy the v3 commit on Render, then run the smoke tests in §5. The v3 changes to existing
   responses are additive, but the September frontend has not been tested against the v3 backend.
5. Frontend: confirm `VITE_API_BASE_URL` in Vercel (the build fails without it), then merge into `main`. Check in
   Vercel that the new deployment really became Production (§6.2).
6. Point Render at `main`, so later deploys come from one branch.
7. Rollback: redeploy the previous versions, which are `198097a` on Render and the current production deployment
   on Vercel. Note both before starting. No database step is involved.

## 6.2 What a push triggers

Checked on 2026-12-16 from the repository and GitHub (read-only): there are no GitHub Actions workflows and no
repository webhooks; Vercel's GitHub app has created Production deployments only for `main` commits (the last on
2026-12-14, for `e872a6c`) and one Preview deployment, for a `develop` push in August; Render reports nothing to
GitHub and there is no `render.yaml`, so no Render Blueprint preview environments. Render auto-deploy was reported
switched off on 2026-12-15, but it has since run feature-branch code (§6.1), so its
tracked branch and auto-deploy setting must be checked in the dashboard.

Pushing `feature/nivbot-planner-release-hardening` on 2026-12-16 showed that **the Vercel Git integration is still
connected**: Vercel created a *Preview* deployment for each push. The first (`01f3fce`) failed; those for `b8a401b`
and `198097a` (2026-12-22 UTC) succeeded. No Production deployment has been created since `e872a6c` on 2026-12-14.
A push of a branch other than `main` therefore creates at most a Vercel Preview, which never changes the production
site or any database. It may still deploy the backend if Render tracks that branch with auto-deploy on (§6.1).

A push to `main` should be expected to build a Vercel Production deployment. Whether it goes live depends on how
the site was put back on the September version: after an Instant Rollback, Vercel stops assigning the production
domains to new deployments until one is promoted (Vercel → Deployments → Promote to Production).

No deploy runs a migration: the API's start command only opens a connection pool, and the API contains no write SQL.

## 7. Known operational limits

- The Render free plan sleeps when idle; the first request after a pause can take several seconds.
- The rate limiter is in memory and per process; more instances multiply the effective limit.
- Map tiles come from the public OpenStreetMap tile server, whose usage policy limits heavy traffic
  (`VITE_MAP_TILE_URL` switches provider).
