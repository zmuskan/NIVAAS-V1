# Changelog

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
