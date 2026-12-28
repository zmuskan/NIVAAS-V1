# Production amenity restoration plan

Status: **prepared and rehearsed; not executed.** Nothing in this plan runs until the product
owner approves it. No step here was run against production.

## 1. Why

The production database Render reads (Supabase project `txbuhxuuqaegvluvsdbq`, confirmed
2026-12-25: its `final_score` was computed 2026-08-21 20:52:18, the live backend's date) holds
the 12 listing-derived score features for 183 localities and nothing of the OpenStreetMap layer.
The 20,779 amenity rows and the accessibility features seen on 2026-12-14 were in the local
database. Without this load, production shows "Amenity information not yet mapped" for every
locality: no lifestyle labels, no map markers, no amenity filters or comparisons, and NivBot
cannot ground amenity answers.

## 2. What is loaded

Generated from the local database (read-only) by
`python -m elt.enrichment.export_production_restoration`, into
`data/exports/production_restoration/` (gitignored; regenerate rather than copy). The
manifest carries a SHA-256 for each script. The load is **two independent parts**:

| Part | File | Table | Rows | Content | Provenance |
|---|---|---|---|---|---|
| 1 | `10_load_features.sql` | `feature_store.locality_feature` | **1,695** | the 17 accessibility features for the 100 measured localities: 100 rows each, except `nearest_metro_station_m` 97, `nearest_park_m` 99 and `nearest_pharmacy_m` 99 (no mapped facility within the search) | computed 2026-12-13 00:07:51 UTC from those amenities and the verified anchors |
| 2 | `11_load_amenities.sql` | `core.amenity` | **20,646** | 3,617 bus stops, 1,149 clinics, 647 colleges, 262 gyms, 1,140 hospitals, 88 OSM metro stations, 2,957 parks, 1,029 pharmacies, 6,453 restaurants and cafés, 1,790 schools, 1,514 supermarkets | OpenStreetMap via Overpass, fetched 2026-12-12 between 23:41:35 and 23:53:30 UTC (ODbL, © OpenStreetMap contributors) |

Part 1 gives lifestyle labels, Explore filters, Compare rows and NivBot amenity answers. Part 2
adds the map markers and the nearby-places list. Part 1 can run alone; part 2 is only useful
with part 1.

Left out on purpose:
- **5 mis-classified amenities**: 2 theatres filed as parks, 2 ice-cream shops filed as supermarkets and 1 fast-food outlet filed as a pharmacy.
- **Locality anchors.** Production reads `backend/app/data/locality_anchors.json` (103 resolved high/medium anchors, verified 2026-12-13) when `core.locality_anchor` is absent. The anchors are matched by exact locality name, because the ids differ between databases.
- **The feature-status table.** It is absent on production, and the backend derives status from the values: a row present is measured (0 is a measured zero), and a row absent is "not yet mapped".
- **All listing-derived features.** Production's own 2,196 rows are not touched, and part 1 asserts that they are unchanged.

- **The 128 curated metro rows** (NIVAAS's own list, synthetic ids, loaded August 2026). Production holds its own copy. Leaving them out means no script reads, writes or deletes those rows, even if production's copies share the local ids. The stored metro features were computed from the OpenStreetMap `metro_station` rows, not this list, so nothing becomes inconsistent.

## 3. Locality matching

Locality ids are random UUIDs, different on each database, so feature rows are matched to
production localities by `(name, city)`. A name alone is not trusted. Each of the 100 targets
must pass three checks, in preflight and again inside part 1 before any write:

1. its `(name, 'Bengaluru')` matches **exactly one** production locality (`uq_locality` makes more than one impossible, but this is checked anyway);
2. that locality carries production's own `final_score`, so it is one of the 183 scored localities;
3. its stored `avg_rent` equals the local value (within ₹0.50), so it is the same locality, not just the same name.

Validation against the local database (2026-12-25, read-only):

| Check | Result |
|---|---|
| Measured localities with exactly one `(name, city)` match | 100 of 100 |
| Measured localities that are not scored | 0 |
| Measured localities outside Bengaluru | 0 |
| Scored localities with a duplicate `(name, city)` | 0 of 183 |
| Unmatched names (rehearsal database, ids regenerated) | 0 |

Near-duplicate names, compared ignoring case, spaces and punctuation:

| Measured name | Similar name in `core.locality` | Similar one scored? | Effect |
|---|---|---|---|
| Jp Nagar | J. P. Nagar | yes, and also measured | Two separate scored localities in the data, from different listings (1 listing, avg ₹23,250 vs 7 listings, avg ₹13,714), anchored to different OSM areas (relation 17205864 vs 19883265, about 1.2 km apart). Exact matching keeps them apart, as the app already does. Merging them is a data question outside this load. |
| Indira Nagar | Indiranagar | no | The unscored spelling is ignored; features go to the scored one. |
| Rajajinagar | Rajaji Nagar | no | As above. |
| R T  Nagar (two spaces) | R T Nagar | no | As above. Exact matching depends on production having the same two-space spelling; check 3 catches a difference. |

## 4. Compatibility with the production schema, and decision D2

- **Part 1 needs no schema change.** It writes the four columns of `feature_store.locality_feature` that every version of the schema has.
- **Part 2 writes only baseline columns** (`amenity_id`, `locality_id`, `osm_type`, `osm_id`, `amenity_type`, `name`, `address`, `latitude`, `longitude`, `geometry`, `created_at`). No new column, no index (the map query is a sequential scan of about 21k rows).
- **Part 2 writes `core.amenity.locality_id` as NULL.**
  - **Why the column might be NOT NULL.** The original base schema (`db/schema/003_core.sql`) modelled an amenity as belonging to a locality polygon: `locality_id UUID NOT NULL REFERENCES core.locality ON DELETE CASCADE`.
  - **Why it was relaxed.** Migration `003_schema_reconciliation.sql` relaxed it because "amenities are points of interest that need not lie inside a known locality polygon (most scored localities have no polygon)". The same comment says "The live database already has it nullable."
  - **Why NULL is correct.** The OpenStreetMap rows are city-wide points, and the backend finds them by distance from a locality's reference point; nothing reads `core.amenity.locality_id`.
- **Can part 2 work without a schema change?** Only by writing a locality id into every row. That would invent a "belongs to" link: the nearest locality is not the locality a place is in. Through `ON DELETE CASCADE` it would also tie 20,000 OSM points to a locality's lifetime. This is not recommended, and it is not built.
- **So:**
  - If preflight step 6 reads `ok` (the column is already nullable, as migration 003's comment says), both parts run and **no schema change is needed at all**.
  - If it reads NOT NULL, part 1 still runs. Part 2 aborts with no change, and the map shows "Mapped amenity records are not loaded" (never "0 places nearby") until D2 is decided.

## 5. Safety properties

- **One explicit transaction per write file.** Each write file runs `BEGIN; ... COMMIT;`. With `psql -v ON_ERROR_STOP=1`, any error stops psql before `COMMIT`, and the server rolls the open transaction back when the connection closes. A cut-off or interrupted run therefore commits nothing (rehearsed). The scripts use only temporary tables (`ON COMMIT DROP`) and `SET LOCAL` beyond the two target tables.
- **Ownership is asserted, not assumed.** Before writing, each load checks inside its own transaction that its ownership set is empty on the target:
  - **Part 1:** no row with any of the 17 accessibility feature names exists, for any locality.
  - **Part 2:**
    - no row carries an exported `amenity_id`;
    - no row carries an exported `(osm_type, osm_id)`;
    - no non-metro row has a `created_at` inside the export window, 2026-12-12 23:41:35.257680 to 23:53:29.723059 UTC.

  Each then inserts every exported row, with no skips, and asserts afterwards that the set holds exactly the export. After a successful load, the set is therefore exactly what that load inserted.
- **No skips, so the counts are exact.** Part 1 inserts exactly 1,695 rows and part 2 exactly 20,646. Any pre-existing overlap aborts the load instead of being skipped. A second run finds its set non-empty and aborts with no change.
- **Other checks before writing:**
  - staging counts;
  - the three locality-matching checks;
  - no user triggers on the target table;
  - for part 2, the column's nullability.
- **Post-load assertions inside the transaction:**
  - **Part 1:** exactly 1,695 accessibility rows in total, all equal to the export (value and `computed_at`), and the listing features still exactly 2,196.
  - **Part 2:** exactly 20,646 rows in the window, each matching the export on id, OSM key, type, `created_at` and a NULL `locality_id`.
- **Bounded.** `statement_timeout` is 5 minutes and `lock_timeout` 10 seconds. In the rehearsal, part 1 took under 1 second and part 2 about 13 seconds.
- **Exact rollback, after either part or both.** `90_rollback.sql` deletes:
  - **part 1's set:** the 17 names with `computed_at` 2026-12-13 00:07:51.775971 UTC;
  - **part 2's set:** the exported ids, and only while the row is non-metro, has a NULL `locality_id` and a `created_at` inside the window.

  It refuses with no change unless each set is either empty (that part was never loaded) or exactly complete. It also refuses if any row carrying an exported id is not one part 2 inserted.
- **The backend is honest about a partial state.** With part 1 but not part 2, `GET /localities/{id}/amenities` returns `available: false`, "Mapped amenity records are not loaded in this database", not empty categories (guard in `backend/app/services/nearby_amenities.py`, covered by a test).

## 6. Rehearsal (2026-12-25, local throwaway database `nivaas_prod_rehearsal`, dropped afterwards)

**Setup.** The baseline schema (`db/schema/*.sql`, no migrations) was seeded to mirror production:
- 183 localities under new random ids;
- the 12 score features (2,196 rows);
- the 128 curated metro rows **under the same ids as the local export** (the worst case for rollback), with `locality_id` NOT NULL.

A digest of the metro rows' ids, locality ids and `created_at` was taken at the start and after every step. It never changed.

| Step | Result |
|---|---|
| Preflight | steps 1–6, 8, 9 ok; step 7 "NOT NULL: run part 1 only"; 128 metro rows; 2,196 listing features; no publication |
| Rollback before any load | deleted 0 and 0 |
| Part 2 on the NOT NULL schema | aborted, "core.amenity.locality_id is NOT NULL…"; no change |
| Part 1 | `INSERT 0 1695`, verified; second run aborted, "1695 accessibility rows already present" |
| Rehearsal only: `DROP NOT NULL`, then part 2 | `INSERT 0 20646`, verified; second run aborted, "20646 exported amenity ids already present" |
| Verify | every row `ok`; Koramangala restaurants 242, parks 33, metro 2,153.2 m (matches local); 128 metro rows |
| Rollback after both | deleted 1,695 + 20,646; back to exactly 128 / 2,196, metro digest unchanged |
| Backend, features only (earlier run) | Koramangala measured, labels shown; map `available: false`, "Mapped amenity records are not loaded" |
| Koramangala `avg_rent` changed by ₹1,000 (earlier run) | preflight step 4 "STOP: Koramangala"; part 1 aborted; no change |

Hostile states, each started from the clean state:

| Planted state | Part 1 / part 2 | Rollback |
|---|---|---|
| A production row carries an exported id (an August copy, locality set) | part 2 aborted: "1 exported amenity ids already present" | refused: "1 rows carry an exported id but are not ones part 2 inserted" |
| A perfect copy: exported id, NULL locality, `created_at` in the window | part 2 aborted | refused: "part 2 set holds 1 rows, expected 0 or 20646" |
| An unrelated row (other id) inside the window | part 2 aborted: "1 non-metro rows already inside the export window" | deleted 0; the row survived |
| An accessibility row from another source (`computed_at` 2026-09-01) | part 1 aborted | deleted 0; the row survived |
| An accessibility row with the export's exact `computed_at` | part 1 aborted | refused: "part 1 set holds 1 rows" |
| After a full load, one loaded feature row deleted by someone else | — | refused: "part 1 set holds 1694 rows"; nothing deleted |
| After a full load, one loaded amenity given a `locality_id` | — | refused; after reverting it, deleted exactly 1,695 + 20,646 |
| Part 2 cut off after its INSERT, before `COMMIT` | `INSERT 0 20646` reported, then the connection closed | state unchanged: 128 / 2,196 |
| Part 1 with an error injected after its checks, before `COMMIT` | "division by zero" | state unchanged |

## 7. Procedure (after approval)

1. **Backup.**
   - Confirm that a Supabase backup newer than the load exists (Dashboard → Database → Backups).
   - Also take a table-level dump: `pg_dump "$DATABASE_URL" --data-only -t core.amenity -t feature_store.locality_feature -f nivaas_pre_restoration.sql`.
2. **Integrity.** Regenerate the package (`python -m elt.enrichment.export_production_restoration`) and check that the SHA-256 values in `manifest.json` match the files.
3. **Preflight.** Run `00_preflight.sql` in the SQL editor; it is one SELECT. Steps 1–5 must read `ok` for part 1, and steps 6–9 as well for part 2; otherwise stop. Note step 10's count of curated metro rows.
4. **Part 1.** `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f 10_load_features.sql`. Expect `INSERT 0 1695`, "NOTICE: part 1 verified" and `COMMIT`.
5. **Part 2,** only if preflight steps 6–9 read `ok`: `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f 11_load_amenities.sql`. Expect `INSERT 0 20646`, "NOTICE: part 2 verified" and `COMMIT`.
6. **Verify in SQL.** Run `20_verify.sql`; it only reads. Part 1's rows must all read `ok`. After part 2, its rows must too, and the curated metro count must equal preflight step 10.
7. **Verify through the API.** `GET /localities/Koramangala` should show `amenity_measured: true`. After part 2 and the new backend, `GET /localities/Koramangala/amenities?categories=food&radius=1000` should return about 240 food places.
8. **If anything is wrong,** run `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f 90_rollback.sql`. Its NOTICE states how many rows it will delete before it deletes them. Then run `20_verify.sql` again and expect 0 in every part 1 and part 2 row.

The connection string stays with the operator. It is never pasted into a chat or a file in the repository.

## 8. Effect on the live site, and order relative to the deployment

- **Part 1 changes what the current live site shows, from the moment it commits.** The live backend (main) reads feature values fresh on every request; it caches only locality names. It also derives status without the status table. For the 100 measured localities:
  - `GET /localities`: the four headline fields (`nearest_metro_station_m`, `hospitals_2km`, `supermarkets_1km`, `parks_1km`) change from null to values. The live Explore page shows them, including its metro column.
  - `GET /localities/{name}`: the 17 `accessibility` entries change from `not_computed`, with a reason, to measured values. The live Locality and Compare pages show them.
  - `POST /nivbot/chat`: amenity questions, comparisons and "which has the most…" rankings answer from these values instead of saying they are not computed.
  - **Unchanged:** `POST /recommend` (the live ranking deliberately excludes accessibility features), `/recommend/options`, `/analytics`, `/locality/{name}`, `/properties`, `/similar`, `/nivbot/status` and `/nivbot/metrics`. The 83 unmeasured localities are also unchanged.
- **Part 2 has no effect on the live backend,** which has no amenities endpoint.
- **Deploying the new backend first is also safe:** it shows "not yet mapped" until the data exists.
- **Recommended order:** load part 1 (and part 2 if possible), verify, then deploy, so the deployment can be checked immediately against real data.

## 9. Decisions for the product owner

- **D1. Approve the load:** part 1, and part 2 if preflight shows the column already nullable (sections 2 to 7). This needs no schema change.
- **D2. Only if preflight step 6 reads NOT NULL:** whether to approve migration 003's single statement, `ALTER TABLE core.amenity ALTER COLUMN locality_id DROP NOT NULL;`. Without it, part 1 still runs and the maps stay "not loaded". Assigning invented locality ids instead is not recommended (section 4).
