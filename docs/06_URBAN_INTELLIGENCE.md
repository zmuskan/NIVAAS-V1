# 06 — Urban Intelligence Layer: Locality Locations, Amenities and Accessibility Features

This layer adds measured accessibility data, such as distance to the nearest metro station or number of hospitals within 2 km, for the localities NIVAAS scores. It also records exactly where that data is missing and why.

All numbers in this document come from the run of 2026-12-13 against the development database. Running `python -m elt.quality` regenerates them (see §7).

## 1. What problem this solves

Before this layer existed, the database had **no usable location for any of the 183 scored localities**:
- `core.locality.geometry` is empty for all of them;
- the 243 polygons that do exist are BBMP wards whose names do not match the listing localities;
- the only amenities were 128 unlabelled "metro" points with no provenance;
- every property coordinate is a `(0, 0)` placeholder.

Without locations, no distance or count can be computed. NivBot therefore used to say "no data" for metro, hospitals, parks and the other amenity categories.

## 2. Data sources

| Data | Source | How it is obtained | Licence / attribution |
|---|---|---|---|
| Ward boundaries (243) | KGIS BBMP ward polygons, `data/raw/bbmp_wards.geojson` | `python -m elt.sources.wards` → `core.admin_ward` | Government of Karnataka (KGIS) |
| Locality reference points | OpenStreetMap via Nominatim | `python -m elt.sources.anchors` → `core.locality_anchor` | © OpenStreetMap contributors, ODbL |
| Amenities (11 categories) | OpenStreetMap via Overpass API | `python -m elt.sources.osm` → `core.amenity` | © OpenStreetMap contributors, ODbL |

**Usage policy.**
- Nominatim requests are spaced 1.1 s apart, use a generic User-Agent and are cached in `data/raw/osm/nominatim_cache.json`.
- Overpass is queried once per category, one category at a time, with 5 s pauses.
- On HTTP 429/502/503/504 the client retries up to 5 times with back-off, and honours `Retry-After`.
- Raw responses are cached in `data/raw/osm/`, which is git-ignored.
- An Overpass "runtime error" remark counts as a failure, never as an empty result.

**Excluded data.** `data/raw/greater_bengaluru_wards.geojson` is *not* used: its coordinates are in latitude/longitude order instead of the GeoJSON longitude/latitude order, and it contains GeometryCollections.

## 3. Locality locations ("anchors")

A listing locality name such as "Hsr Layout" or "Chikkagubbi On Hennur Main Road" is matched to a single OSM object. Its point becomes the locality's **anchor**. A point is a reference location, **not a boundary**. When OSM has a polygon it is kept in `core.locality_anchor.boundary` for later use; features are measured from the point.

### Matching rules

The rules live in `elt/sources/anchors/matching.py` (pure functions, unit-tested in `tests/unit/elt/test_anchor_matching.py`).

**1. Search variants.** The geocoder is queried with:
- the full name;
- the name with qualifiers removed ("near / on / off / till X");
- the name with trailing suffixes removed ("11th Cross", "Hobli", "Village").

**2. Name match.** Names are compared as normalised tokens, so "BTM 1st Stage" matches "Btm 1St Stage". There are three levels:
- `exact`;
- `spelling` (a transliteration variant, string similarity ≥ 0.88);
- `contains` (one name is part of the other; trusted least).

**3. Object kind.** The OSM object must be a place, an administrative boundary or a residential, commercial or industrial area. A street is accepted only when:
- it is shorter than 2.5 km (longer roads are recorded as `corridor`), **and**
- the locality name is itself a road name ("Lavelle Road"). A street that merely shares a neighbourhood's name ("Sanjay Nagar") gets low confidence.

**4. Confidence.**
- `high`: an exact match on the full name to a place or boundary.
- `medium`: another place, boundary or area match, or an exact match to a short road.
- `low`: any `contains` match.

**5. Cross-checks against official ward polygons (KGIS):**
- Within 1.5 km of a ward with the *same* name: corroborated; confidence goes up one level.
- More than 5 km from it: `ambiguous`; not used.
- A ward whose name is a *spelling variant* (same first letter, at most one letter longer or shorter, e.g. "Sanjaya Nagar") can only veto, never upgrade. Without that limit, Jayanagar would be judged against the Vijayanagar ward.

**6. Qualifier check.**
- "Avalahalli Off Sarjapur Road" must lie within 3 km of a geocoded "Sarjapur Road". Bengaluru has more than one Avalahalli, and the one found is 10.7 km away, so it is `ambiguous`.
- Ranges ("Sarjapur Road Till Wipro") describe a stretch of road, so they are `corridor`.

**7. Usage.** Only `resolved` anchors with `high` or `medium` confidence are used for features. Each row stores:
- the OSM object id and the query that found it;
- the match evidence, as JSON;
- the pipeline run and retrieval time.

### Result (183 scored localities)

| status | count | used for features |
|---|---|---|
| resolved, high | 89 | yes |
| resolved, medium | 14 | yes |
| resolved, low | 10 | no (`low_confidence_anchor`) |
| unresolved (no acceptable match) | 62 | no (`missing_anchor`) |
| ambiguous (contradicted by a ward or qualifier) | 7 | no (`missing_anchor`) |
| corridor | 1 | no (`missing_anchor`) |

**103 of 183 scored localities (56%) have a usable anchor.** Other counts:
- 36 are corroborated by a same-name official ward;
- 62 have an OSM polygon;
- 105 resolved anchors fall inside the 243 city wards.

**Known issue.** Some scored names are duplicates of each other in the listings data, for example "Indira Nagar" and "Indiranagar", or "Malleswaram" and "Malleshwaram 11Th Cross". This layer does not merge them. Merging would change the recommendation engine's inputs.

## 4. Amenities

The categories are defined in `elt/sources/osm/mapping.py`. Each OSM object gets exactly one type; the first matching rule wins.

| type | OSM tags | objects (snapshot 2026-12-12) | named |
|---|---|---|---|
| metro_station | `railway=station` + `station=subway/light_rail` (entrances excluded) | 88 | 100% |
| bus_stop | `highway=bus_stop`, `amenity=bus_station` (not PTv2 platforms/stop positions) | 3,617 | 97.8% |
| hospital | `amenity=hospital` | 1,140 | 98.6% |
| clinic | `amenity=clinic/doctors` | 1,149 | 98.4% |
| pharmacy | `amenity=pharmacy`, `healthcare=pharmacy` | 1,030 | 93.6% |
| school | `amenity=school` | 1,790 | 80.9% |
| college | `amenity=college/university` | 647 | 93.4% |
| restaurant | `amenity=restaurant/fast_food/food_court/cafe` | 6,453 | 98.1% |
| park | `leisure=park/garden` (with outline) | 2,959 | 22.0% (2,846 with outline) |
| supermarket | `shop=supermarket/grocery/greengrocer/convenience` | 1,516 | 88.7% |
| gym | `leisure=fitness_centre`, `amenity=gym` | 262 | 93.1% |

**Coverage area.** The bounding box of the 243 KGIS wards, plus 0.025° (about 2.8 km) on each side. It is **not** all of Bengaluru Urban district: peripheral towns such as Doddaballapur lie outside it.

**Upsert and provenance.**
- Rows are upserted on `(osm_type, osm_id)`.
- Each row keeps `source`, `source_category`, `tags`, `pipeline_run_id`, `first_seen_at` and `last_seen_at`.
- Per-category outcomes (status, counts, OSM snapshot time) are stored in `metadata.pipeline_run.details`.

**What a feature counts.** Only objects seen in that category's latest *successful* run. If a category's refresh fails, its features become `ingestion_failed` rather than silently using stale rows.

**De-duplication.** Named objects of the same type and name within 40 m of each other are counted once (`ST_ClusterDBSCAN` in UTM zone 43N). This mostly collapses bus-stop pairs on opposite sides of a road: 17% of bus-stop rows are such duplicates.

**Completeness.** OSM completeness in Bengaluru has not been verified against any official register. Counts are what OSM maps and can undercount, especially gyms, clinics and unnamed parks.

## 5. Accessibility features (`access-v1`)

The features are written by `python -m elt.features` (`elt/features/locality.py`) into the existing `feature_store.locality_feature` table, next to the housing features. Each one also has a definition row in `feature_store.feature_definition`, holding its unit, source, methodology, radius and version.

| feature | definition |
|---|---|
| `metro_stations_1km`, `bus_stops_500m`, `hospitals_2km`, `clinics_1km`, `pharmacies_1km`, `schools_2km`, `colleges_2km`, `restaurants_500m`, `restaurants_1km`, `parks_1km`, `parks_2km`, `supermarkets_1km`, `gyms_1km` | de-duplicated objects within the radius of the anchor (geodesic distance; parks measured to their outline) |
| `nearest_metro_station_m`, `nearest_hospital_m`, `nearest_pharmacy_m`, `nearest_park_m` | geodesic distance in metres to the closest object (park: closest point of its outline), searched up to 10 km |

**Radii.**
- 500 m for bus stops and nearby restaurants, about a 6-minute walk.
- 1 km for daily needs.
- 2 km for hospitals, schools and colleges, where people routinely travel further.

All distances are straight-line, not walking or road distance.

**These features are descriptive only.** They do not enter `final_score`, the recommendation engine or any ranking the engine produces.

### Never a silent zero

Every (locality, feature) pair has a row in `feature_store.locality_feature_status`. A value is written only for `ok` and `zero_in_source`:

| status | meaning | value written |
|---|---|---|
| `ok` | measured | yes |
| `zero_in_source` | the search area is fully covered and OSM lists none | yes (0) |
| `missing_anchor` | no verified location for this locality name | no |
| `low_confidence_anchor` | location match too weak to use | no |
| `outside_coverage` | search circle extends beyond the ingested area | no |
| `ingestion_failed` | the category's latest OSM refresh failed | no |

**Outside-coverage rule for nearest distances.** A nearest distance is trusted when the circle out to the amenity found lies inside the ingested area, because nothing closer can be missing. Count features need their whole radius covered.

### Result (2026-12-13)

| | value |
|---|---|
| (locality, feature) pairs | 3,111 (183 × 17) |
| with a value | 1,695 (54.5%) |
| scored localities with every feature | 97 / 183 |
| `missing_anchor` / `low_confidence_anchor` / `outside_coverage` / `ingestion_failed` | 1,190 / 170 / 56 / 0 |

The per-locality matrix is in `eval/results/coverage_matrix_<timestamp>.csv`.

## 6. How NivBot uses it

`backend/app/rag/access.py` reads the values, together with the status row that explains any gap.

**Overviews and comparisons.** They show nearest metro, hospitals within 2 km, grocery stores within 1 km and parks within 1 km. If the question names a topic ("metro", "schools", "gyms"), they show that topic's features instead. Who is closer or has more is computed in code, and the validator rejects answers that flip it.

**Rankings.** "Which localities have better metro accessibility?" ranks only localities whose status is `ok` or `zero_in_source`, and states how many of the 183 that covers.

**Joint conditions.** "Areas with hospitals and grocery stores nearby" ranks localities that are at or above the median on every named feature, ordered by their weakest measure, and states the method. "Hospitals or grocery stores" gives separate lists.

**Recommendations.** "Affordable areas near metro for a student" shows the engine's results in the engine's order, states what the engine does not use, then lists the asked-about measurements under "For context only (not part of the engine's order)".

**Wording.** Counts are called "mapped", distances "straight line", and comparisons name their metric ("has more mapped hospitals within 2 km (38 vs 36)"). The validator rejects LLM drafts that drop these qualifiers or make broad claims such as "better connected".

**Missing values.** A missing value becomes "Sanjay Nagar has no metro access data: the geocoded point disagrees with the official ward of the same name". It is never shown as 0.

**Still unsupported.** Safety, cleanliness, water, walkability, traffic, pollution and flooding have no data, and NivBot says so.

## 7. Where it appears

`GET /localities` returns four headline values per locality (nearest mapped metro station, hospitals within 2 km, grocery stores within 1 km, parks within 1 km), `null` when not measured. `GET /localities/{name}` returns all 17 features with status, reason and snapshot date, plus the reference point when the match is usable. The Explore, Locality and Compare pages show these; unmeasured values appear as "–" or "Not available: reason", and Compare omits rows no selected locality has data for. Neither the NIVAAS score nor the recommendation engine uses them.

A study of accessibility-aware scoring (`eval/access_scoring_study.py`, results in `eval/results/access_scoring_study_*.json`) found that only 19 of the 26 localities with at least 5 listings are measured, that the unmeasured ones have lower average rent (so a score would penalise cheaper areas for missing data), and that the features are nearly uncorrelated with `final_score` (Spearman −0.05 to 0.14). The engine was therefore left unchanged.

## 8. Reproducible builds

`db/build_local.py` runs the whole build in a fixed order: migrations, listing load, staging, core load, feature generators, locality mapping and analytics, and with `--accessibility` the steps in section 9. The core load used to choose its sample of listings ordered by a random UUID, so every fresh database scored a different set of localities. It now orders by the listing's content (`elt/core/repository.py`). Two independent builds in disposable containers produced byte-identical snapshots (150 localities with listings, 2,783 feature values, sha256 `228d3530…`).

Rerunning the build on an existing database is also deterministic. Ingestion records a scrape run each time it runs, so the core load samples only from the earliest completed run of the rental dataset, and `build_local.py` skips ingestion and staging once that dataset has been ingested. Before the final audit a rerun ingested the file again and doubled the staging rows, and the core load then stopped with `SampleMismatchError`. In the final audit three fresh builds and a rerun of each, in disposable containers, all gave the same snapshot (sha256 `228d3530…`).

The sample is 500 listings out of 23,540 valid staging rows, about 2%, so the choice of order decides which localities have listings at all. The old random order and the content order share only 8 of their 500 listings: the local development database scores 183 localities, a fresh build 150. An existing database loaded under the old order keeps its sample: the loader detects listings outside the deterministic sample and refuses to mix the two (`SampleMismatchError`) rather than altering data. Rebuilding from scratch adopts the deterministic sample. The production database was not inspected; if it was loaded under the old order, as the local one was, it keeps its current sample unless it is rebuilt. Either way, run only `db/migrate.py` against it, never `build_local.py`. OpenStreetMap results depend on the date of the fetch unless the cached responses are reused with `--offline`.

## 9. Running it

Run these from the repository root, after `db/migrate.py` has applied migrations 003–006.

```bash
python -m elt.sources.wards          # KGIS ward polygons -> core.admin_ward
python -m elt.sources.anchors        # Nominatim, ~4 min uncached; --offline re-applies rules to the cache
python -m elt.sources.osm            # Overpass, ~20 min; --category park, --use-cache
python -m elt.features               # access-v1 features + status rows (seconds)
python -m elt.quality                # eval/results/data_quality_<ts>.md/.json + coverage_matrix_<ts>.csv
```

Re-running any step is safe:
- anchors and amenities are upserts;
- the feature step replaces only the `access-v1` features and status rows of the scored localities;
- `generate_locality_features.py` no longer deletes them.

## 10. Limitations

- **Coverage.** 56% of scored localities have a usable location. The 62 unresolved names are mostly long or descriptive listing names ("Whitefield Hope Farm Junction", "9Th Block Jayanagar").
- **Points, not areas.** An anchor is one point. A large locality is described from its labelled centre, so a station 1.2 km from the label may be close to part of the locality.
- **OSM completeness is unverified.** Counts are lower bounds.
- **Straight-line distances**, not walking or road distance.
- **No temporal history.** Each run overwrites the current snapshot. `osm_base` and `last_seen_at` record when it was taken.
