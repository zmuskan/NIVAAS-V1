# Phase D design: LLM query planner for NivBot (for review, not implemented)

## Principle

The LLM **interprets** the question into a structured `QueryPlan`. Nothing it returns is executed directly. Each field is validated and resolved by existing code, then written into the same `ParsedQuery` the deterministic parser produces. Everything downstream is unchanged and stays authoritative: state handling, retrieval, the engine, evidence, the composer and the validator. There is one NivBot, one pipeline, and one new step.

```
question
  └─ sanitize + injection check (security.py)          unchanged; injection → planner skipped
  └─ QueryParser.extract()                              unchanged, always runs (~1 ms)
  └─ NEW  QueryPlanner.plan()   (only if enabled and gated in)
        LLM → JSON (strict schema) → Pydantic QueryPlan → validate_plan() → merge into ParsedQuery
        any failure → keep the deterministic ParsedQuery, record fallback reason
  └─ QueryParser.resolve_context() / classify() / rewrite()   unchanged (state, exclusions, BHK, references)
  └─ retrieval / engine / evidence / composer / validation    unchanged
```

The planner runs **after** `extract()` and **before** `resolve_context()`. All Phase C conversation-state rules (exclusions persisting, BHK carried, budget replacement, paging, clarification on ambiguity, client-state validation) therefore apply to LLM-derived constraints exactly as to regex-derived ones.

## QueryPlan schema (Pydantic, `extra="forbid"`)

New file `backend/app/rag/query_plan.py`. The same model generates the JSON schema sent to the provider, so the schema and the validator cannot drift.

| field | type | notes |
|---|---|---|
| `intent` | `Literal[...]` of the parser's existing intents: recommendation, comparison, locality_overview, ranking, ranking_explanation, rent_filter, score, methodology, data_coverage, greeting, help, out_of_scope, clarification | no new intents |
| `localities` | `list[str]`, max 4, each ≤ 60 chars | surface names as written; **never IDs** |
| `excluded`, `included` | `list[str]`, max 10 | exclusion add / lift |
| `reference` | `{kind: none\|ordinal\|last_n\|top_n\|set\|singular\|pronoun, index: int 1–50 \| null, count: int 1–10 \| null}` | positions only; resolved against `state.ranked` by existing code |
| `budget_min`, `budget_max` | `int` 500–1,000,000 \| null | cross-checked, see below |
| `bhk` | `int` 1–10 \| null; `clear_bhk: bool` | evidence only (unchanged policy) |
| `lifestyle` | `Literal[student, family, couple, professional, young professional]` \| null; `lifestyle_phrase: str` \| null | unmappable phrase goes to `unresolved` |
| `priority` | `Literal[affordable, choices, active, quiet]` \| null | |
| `work_area` | `str` ≤ 60 \| null | resolved by `resolve_work_cluster` (plus landmark table if approved), else `unresolved` |
| `attributes` | `list[Literal[...]]` of the parser's attribute keys (rent, score, metro, healthcare, …) | |
| `unsupported` | `list[Literal[...]]` of `UNSUPPORTED_ATTRIBUTES` keys | |
| `ranking_direction` | `Literal[asc, desc]` \| null | |
| `more_results` | `bool` | "something else" |
| `ignore_attributes` | `list[...]` | "I don't care about rent" (holdout gap negation-attr) |
| `needs_clarification` | `bool`; `clarification_reason: str` ≤ 120 | the composer writes the question; the LLM's text is not shown |

There is no SQL, table name, column, score, rank or free-text answer field. Free strings are only ever looked up in the gazetteer or the work-cluster resolver.

## Validation and merge (`validate_plan`)

1. **Schema**: Pydantic parse. Any error → `fallback=plan_schema_invalid`.
2. **Entity resolution**: each locality string goes through the existing `Gazetteer` (exact, alias, fuzzy rules unchanged). Unresolved → `unresolved ("locality", s)`, never guessed. Exclusions follow the same path.
3. **Numeric grounding** (regex stays the authority for numbers):
   * If `constraints.extract_budget` / `extract_bhk` found a value, **that value is used**. A disagreeing LLM value is dropped and logged as `plan_disagreement`.
   * If the regex found nothing, an LLM number is accepted only if it appears in the normalised text (digits, "k", lakh, spelled-out forms via `normalize_budget_text`). Otherwise it is dropped (`plan_number_ungrounded`). This blocks invented budgets.
4. **References**: an index must be within `len(state.ranked)`, and a set count must match the pool. Otherwise the existing clarification path runs.
5. **Intent sanity**: the LLM intent is used unless it contradicts hard deterministic signals: injection detected; an explicit greeting-only message; a Phase C "more results" or exclusion edit after an engine turn. These rules are listed in code with tests, not ad hoc.
6. **Merge**: deterministic slots that are set win for numbers and exact locality matches. The LLM fills slots the parser left empty and supplies the intent. Each merged field records its source (`regex` / `llm` / `both`) in the trace.

## When the planner is called (gating, needed for a 100 requests/day limit)

`NIVBOT_PLANNER_MODE` = `off` (default) | `shadow` | `assist`

* `off`: today's behaviour.
* `shadow`: call the LLM, validate and log the plan, but **use the deterministic parse**. For evaluation without user-visible change.
* `assist`: use the merged plan.

In `assist`, the planner is skipped when the deterministic parse is confident: greeting, help, exact single-intent hits with no ambiguity, or pure paging. It is called when the parse has unknown or out_of_scope intent, unresolved phrases, references with state, negation words, or multiple clauses. This keeps calls proportional to difficulty. The skip rule is evaluated on the dev set, which measures how often it misses.

## Reliability and cost limits

New generic `OpenAICompatibleClient` in `llm.py` (httpx, `response_format: {type: json_schema, strict: true}`). It covers Groq, and later the HF router or any compatible host. No new dependency.

| control | value (config) |
|---|---|
| connect / read timeout | 3 s / 6 s (`PLANNER_TIMEOUT_SECONDS`), separate from the 25 s generation timeout |
| retries | at most 1, only on 429/5xx/timeout, backoff 0.5 s, honour `Retry-After` up to 2 s |
| circuit breaker | 3 consecutive failures → planner off for 60 s |
| daily call budget | `PLANNER_MAX_CALLS_PER_DAY` (default 80, below the free 100/day); then deterministic |
| tokens | prompt ≤ ~1,200 tokens (schema + compact state summary + question ≤ 500 chars), `max_tokens` 300 |
| cost | tokens recorded per call; `PLANNER_COST_PER_MTOK_IN/OUT` default 0 (free tier), so a paid switch shows real cost |
| kill switch | `LLM_PROVIDER=none` or `NIVBOT_PLANNER_MODE=off` |

Fallback reasons, recorded in the trace and in `ChatOutput.fallback_reason` (the frontend already displays these): `planner_timeout`, `planner_rate_limited`, `planner_http`, `planner_invalid_json`, `planner_schema_invalid`, `planner_budget_exhausted`, `planner_circuit_open`, `planner_skipped_injection`.

## Security

* The user question goes in a delimited data block. The system prompt states the plan-only contract. Whatever the model outputs, it can only become enum values or gazetteer lookups.
* The injection detector runs first. When it fires, the planner is not called.
* The prompt includes only the names of localities in the current conversation and the active constraints, already validated by `trusted_state`. No database rows, no secrets, no other users' data.
* The API key lives only in server env (`LLM_API_KEY`), is sent as a header, and never appears in logs or error bodies (same pattern as `GeminiClient`).
* Trace records hold the plan and validation outcome. Question text only with `RAG_TRACE_INCLUDE_TEXT`, as today.

## Langfuse / tracing

New `query_planning` span exported as `generation-create`: provider, model, planner prompt version, tokens, latency, schema-valid, fields accepted / dropped / disagreeing, fallback reason, gated-in reason. This reuses `langfuse.to_events`, which needs one extra case. Locally without Langfuse, the same data goes to the JSONL trace and `/nivbot/metrics`.

## Tests (written before the code)

Unit (mock `httpx` transport, no network):
* A valid plan merges correctly. Invalid JSON, schema violation, an unknown intent and extra fields each give the right fallback reason.
* An invented locality goes to unresolved. An ungrounded budget is dropped. A regex budget beats a disagreeing LLM budget. BHK out of range is rejected.
* A reference index beyond `state.ranked` gives clarification.
* Timeout, 429 with `Retry-After`, a single retry only, the circuit breaker opening and closing, and daily budget exhaustion.
* Injection gives no planner call. `off` mode gives a byte-identical answer to today. `shadow` never changes the answer.
* No secret appears in logs or errors.

Integration (local DB, scripted fake planner returning fixed plans):
* Phase C state behaviours repeated with planner-derived constraints: exclusions persist, budget replacement, BHK carried, paging, "first one".
* Engine order with the planner equals `RecommendationService.recommend(...)` for the resolved constraints. The planner never reorders.

**Independent regressions for the 29 holdout failures**: a new `eval/datasets/dev_v3.jsonl` with **new phrasings written per failure category** (workplace and "I'd rather not" exclusions, methodology questions, ordinal and pronoun follow-ups, data coverage, ceilings, negated attributes, honest no-results, small samples, booking requests). They are not copies or paraphrases of holdout text, and expected values come from SQL and the engine. They are frozen and hashed before planner work starts, and they are the set I iterate on. The holdout is run only at the Phase D checkpoint, with the hash verified first.

## Evaluation additions (`eval/run_eval.py`, same harness)

Per mode (`off`, `shadow`, `assist`) × candidate model:
* intent accuracy and macro-F1;
* per-slot accuracy (budget, BHK, lifestyle, work area, exclusions, references);
* constraint preservation across turns;
* tool selection: the retrieval route chosen vs expected (engine / ranking / rent filter / overview / comparison / methodology / coverage);
* planner latency p50/p95, and total p50/p95;
* call rate (gated-in share), failure rate by kind, fallback rate;
* tokens per call and cost per 1,000 requests (0 on free tier, computed with configured prices).

Grounded, citation and unsupported-claim metrics must stay at 1.000 / 1.000 / 0.

Model comparison: 3 candidates × dev set (~40–60 planner calls each after gating) fits the free daily limit over 2–3 days. Plans are cached on disk by (model, prompt version, question + state hash) **for evaluation reruns only**, never in the app.

## Files

| file | change |
|---|---|
| `backend/app/rag/query_plan.py` | new: `QueryPlan` model, `validate_plan`, merge |
| `backend/app/rag/planner.py` | new: `QueryPlanner` (prompt, gating, budget, breaker) |
| `backend/app/rag/prompts.py` | planner prompt + version constant |
| `backend/app/rag/llm.py` | `OpenAICompatibleClient`; `resolve_provider` gains `openai_compatible` |
| `backend/app/config.py`, `.env.example` | planner settings, all defaulting to off / none |
| `backend/app/rag/pipeline.py` | one call between `extract` and `resolve_context`; trace span |
| `backend/app/rag/langfuse.py` | export the planning generation |
| `eval/run_eval.py`, `eval/datasets/dev_v3.jsonl` | planner metrics, new dev set |
| tests | `tests/unit/rag/test_query_plan.py`, `test_planner.py`, `tests/integration/test_nivbot_planner.py` |

Not changed: the engine, SQL and repositories, evidence, composer, validator, frontend contracts (`fallback_reason` and `provider` already exist), and the database (no migration).

## Out of scope for Phase D

Tool-calling loops, LangGraph, embeddings or pgvector, LLM-written answers beyond today's optional rewording, production configuration.
