# Changelog

## Unreleased (release sprint)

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
