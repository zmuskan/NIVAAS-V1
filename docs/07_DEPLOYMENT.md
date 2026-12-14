# 07 — Deployment checklist

Target: FastAPI on Render, PostgreSQL + PostGIS on Supabase, the React build on Vercel. Every step below that
changes a hosted system is marked **(approval)**: run it only when the release has been approved.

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

### 2.2 Check the current state first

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

DATABASE_URL='<owner url>' python db/migrate.py --status          # expect 6 applied, 0 pending
```

**An existing database:** check, then apply only pending migrations.

```bash
DATABASE_URL='<owner url>' python db/migrate.py --dry-run
DATABASE_URL='<owner url>' python db/migrate.py
```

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

The ELT jobs and migrations keep using the owner role and never run on Render.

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

## 7. Known operational limits

- The Render free plan sleeps when idle; the first request after a pause can take several seconds.
- The rate limiter is in memory and per process; more instances multiply the effective limit.
- Map tiles come from the public OpenStreetMap tile server, whose usage policy limits heavy traffic
  (`VITE_MAP_TILE_URL` switches provider).
