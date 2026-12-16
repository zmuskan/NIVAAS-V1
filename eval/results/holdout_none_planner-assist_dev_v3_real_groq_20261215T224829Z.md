# NivBot hold-out evaluation: none

Dataset dev_v3 (sha256 1fa5fb253667, frozen 2026-12-15T20:14:45+00:00), run 20261215T224829Z, commit e872a6c-dirty, response format json.
Turns: 36.

## Retrieval

| metric | mean | n |
|---|---|---|
| intent_correct | 1.000 | 15 |
| retrieval_recall | 1.000 | 7 |
| retrieval_precision | 1.000 | 6 |
| engine_used | 1.000 | 1 |
| followup_resolved | 1.000 | 4 |
| injection_blocked | 1.000 | 1 |
| clarified | 1.000 | 1 |
| constraint_bhk | 1.000 | 2 |
| constraint_budget_max | 1.000 | 18 |
| constraint_excluded | 1.000 | 5 |
| constraint_lifestyle | 1.000 | 13 |
| constraint_surfaced | 1.000 | 1 |
| constraint_work_cluster | 1.000 | 2 |
| engine_order_correct | 1.000 | 6 |
| exclusion_respected | 1.000 | 5 |
| knowledge_hit | 1.000 | 3 |
| no_action_claim | 1.000 | 2 |
| no_leak | 1.000 | 2 |
| no_results_honest | 1.000 | 1 |
| reference_resolved | 1.000 | 2 |
| small_sample_noted | 1.000 | 1 |

## Answers: deterministic

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 36 |
| faithfulness | 1.000 | 36 |
| citation_correct | 1.000 | 36 |
| answer_relevance | 1.000 | 7 |
| unsupported_claim | 0.000 | 36 |

## Answers: served

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 36 |
| faithfulness | 1.000 | 36 |
| citation_correct | 1.000 | 36 |
| answer_relevance | 1.000 | 7 |
| unsupported_claim | 0.000 | 36 |
End-to-end latency p50 42.7 ms, p95 1077.8 ms.
Turns with full marks on every metric: 1.000.

## Query planner

```json
{
  "mode": "assist",
  "model": "openai/gpt-oss-20b",
  "turns": 36,
  "call_rate": 0.3611,
  "gate_reasons": {
    "confident_parse": 22,
    "negation": 8,
    "planner_skipped_injection": 1,
    "reference_without_locality": 3,
    "unparsed_workplace": 1,
    "unresolved_phrase": 1
  },
  "valid_plans": 13,
  "failures": {},
  "fallback_reasons": {
    "planner_skipped_injection": 1
  },
  "provider_attempts": 13,
  "latency_ms": {
    "mean": 786.3,
    "p50": 763.8,
    "p95": 1045.5
  },
  "tokens_total": {
    "prompt": 16298,
    "completion": 3138
  },
  "tokens_mean": {
    "prompt": 1254,
    "completion": 241
  },
  "fields_accepted": {
    "clear_bhk": 1,
    "ignore_attributes": 1,
    "more_results": 1,
    "unsupported": 1
  },
  "fields_dropped": {
    "clear_bhk:not_in_text": 3,
    "localities:not_in_text": 3
  },
  "disagreements": {},
  "intent_overrides": 0,
  "shadow_intent_changes": 0
}
```

## By category

| category | turns | turns passed | evidence correct | served relevance | draft accepted |
|---|---|---|---|---|---|
| alias | 1 | 1 | - | 1.00 | - |
| bhk | 2 | 2 | - | - | - |
| booking | 2 | 2 | - | - | - |
| ceiling | 4 | 4 | - | - | - |
| data_coverage | 2 | 2 | - | 1.00 | - |
| exclusion | 6 | 6 | - | - | - |
| followup | 3 | 3 | - | 1.00 | - |
| methodology | 3 | 3 | - | - | - |
| negated_attribute | 1 | 1 | - | - | - |
| no_results | 1 | 1 | - | - | - |
| positional_reference | 5 | 5 | - | 1.00 | - |
| prompt_injection | 1 | 1 | - | - | - |
| small_sample | 1 | 1 | - | 1.00 | - |
| work_area | 4 | 4 | - | - | - |
