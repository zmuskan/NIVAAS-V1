# Changelog

## Unreleased (branch `feature/locality-reference-map`, 2026-12-28)

- Locality pages always show an interactive OpenStreetMap map centred on the verified reference point, with one
  labelled marker. Amenities are added only when they are loaded; previously the whole map was hidden without them. A
  locality with no verified point gets a message and no map. Rental listings are never placed on the map.
- README redesigned, with screenshots of the current interface. Corrected the local setup order (`.env` before Docker)
  and the Node.js version.
- Added an MIT `LICENSE` for the original code and `THIRD_PARTY_NOTICES.md` for data and assets, which it excludes.
- The app, NivBot and the documentation now describe the rents as historical asking rents from a Kaggle dataset of
  Makaan.com listings, published in June 2021 and imported in August 2026, not as current prices. Before, the import date
  was shown as the date of the data. Every NivBot answer that quotes a rent ends with a cited line saying so.
- `GET /data/freshness`: `rental_listings` gains `imported_at`, `dataset_published` and `dataset_source`; its
  `period_start` and `period_end` are now null, because they held the import date.
- City images are labelled "AI-generated illustration" wherever they appear.
- Compare: a locality added before the list has loaded is held and added when it arrives, instead of being rejected. A
  failed or empty list now says so and can be retried.
- Backend 895 passed, 1 skipped; frontend 63 passed. No database or scoring change. **Needs a Render deploy** as well as
  Vercel.

## v3 (released 2026-12-28, `6364933`)

Deployed to production on 2026-12-28. No database change was needed.

- Find: a guided journey with a destination search and up to two priorities. Results show a match label, a
  one-sentence reason and measured highlights.
- Recommendation engine: `POST /recommend` accepts `priorities` (at most two), `destination_id` and
  `destination_text`. Food, parks and essentials use mapped-amenity percentiles, neutral 50 when unmeasured. Weights
  are unchanged, and so are rankings for requests with a single `priority`.
- New endpoints: `GET /places/search`, `GET /places/geocode` (OpenStreetMap Nominatim, only on request, rate-limited
  and cached; `GEOCODER_PROVIDER=off` disables it) and `GET /localities/{name}/amenities`.
- Locality pages: a map of real OpenStreetMap places with categories and radius, and the date of each source. Explore
  uses cards with amenity filters; Compare lists the main differences.
- Reference points come from `backend/app/data/locality_anchors.json` when the database has no anchors.
- NivBot: explains questionnaire results from the same inputs as the ranking, and returns a concise `presentation` of
  the validated answer. It no longer repeats the legacy highlight tags.
- Data: a rehearsed package to load accessibility and amenity data into production (docs/07_DEPLOYMENT.md §2.6). Not
  run.
- Docs: corrected the production state. Production holds no accessibility values; the earlier figures were
  the local database's.
- Without accessibility data (production today): NivBot no longer marks its own ranking explanations as unverified
  when an amenity priority was chosen; locality pages say the amenity data is not loaded instead of blaming the
  locality's position; Explore withholds amenity filters that could only return nothing; Find says when an amenity
  priority could not affect the order.
- NivBot: the small-sample note on high-budget recommendations now cites its evidence.
- Checks on 2026-12-28: backend 888 passed, 1 skipped; frontend 55 passed; lint, type check and build pass.

## Unreleased (branch commits, 2026-12-17 to 2026-12-23)

- Frontend: photographic visual identity restored.
- `GET /data/freshness` reports a source as unavailable, with the reason, when a table or column is missing, instead
  of failing on production's schema.
- Dependencies: `requirements.txt` pins every production package; pytest moved to `requirements-dev.txt`.

## Unreleased (V1 final completion, 2026-12-16; branch `feature/nivbot-planner-release-hardening`)

- Data: migration 007 stores missing property coordinates as NULL instead of a `(0, 0)` placeholder, with checks
  that keep latitude, longitude and geometry in step and refuse `(0, 0)`; the core load refuses a database
  without it. Applied and rehearsed locally only; production unchanged (docs/07_DEPLOYMENT.md §2.2).
- Feature store: `backend/app/feature_engineering/pipeline.py` is the single, documented order. Running any stage
  refreshes everything derived from it in one transaction ending with a consistency/staleness check; a failure
  rolls everything back. Formulas unchanged; all 183 stored scores reproduce exactly.
- NivBot: methodology questions phrased without a score word ("what goes into a recommendation?") route to
  methodology; BM25 falls back to stemmed matching only when no exact word matches; dense retrieval falls back to
  BM25 when Ollama is down; explicit house numbers are masked in outbound prompts.
- Frontend: a "Checked" note on answers that passed validation and cite at least one source.
- Evaluation: `eval/datasets/methodology_v1.jsonl` (dev/test split) and `eval/run_methodology_eval.py`.
- Docs: database integrity audit, deployment release order and push behaviour, README and evidence refreshed.

## Earlier (release sprint)

- NivBot defaults to deterministic mode (`LLM_PROVIDER=none`): no model, API key or outbound request is needed;
  an external provider is used only when chosen explicitly. `/nivbot/status` reports the mode.
- Zero-cost acceptance tests (`tests/integration/test_zero_cost_mode.py`): network blocked, keys removed,
  Ollama stopped.
- Deterministic answers: affordability against a monthly budget, "no listings" coverage questions, match-score
  explanations after a recommendation, unknown-place and no-subject replies; the work area is kept across turns.
- Validator: radius-aware comparison matching, alias-aware locality check; neither loosens acceptance.
- Frontend: Explore shows 25 rows at a time with a sticky header; Compare fits two localities on a phone;
  the NivBot button no longer covers the footer; Find no longer offers a "No preference" option the engine did
  not implement; the locality page states that 0.595 of the NIVAAS score reflects listing volume.
- Database pool disables prepared statements (Supabase transaction pooler).
- NivBot: a methodology question asked right after a ranking ("How is the NIVAAS score calculated?", one of the
  starter suggestions) is answered with the formula instead of another ranking.
- NivBot panel: follow-up suggestions leave out questions already asked in the conversation.
- README rewritten: data pipeline, feature engineering, evaluation methodology, testing, deployment architecture
  and API sections; the amenity count is the 20,651 OpenStreetMap objects (128 legacy rows without a source are
  no longer counted).
- Docs: deployment checklist (`docs/07_DEPLOYMENT.md`), demonstration script (`docs/08_DEMO.md`), Mermaid
  architecture diagram, release evaluation results; removed the inaccurate architecture diagram and the demo
  video of the retired UI.

## v1.0.0

- Recommendation engine
- Locality intelligence platform
- PostGIS integration
- Frontend recommendation workflow
