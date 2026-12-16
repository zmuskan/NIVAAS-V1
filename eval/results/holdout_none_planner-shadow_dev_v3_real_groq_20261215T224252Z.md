# NivBot hold-out evaluation: none

Dataset dev_v3 (sha256 1fa5fb253667, frozen 2026-12-15T20:14:45+00:00), run 20261215T224252Z, commit e872a6c-dirty, response format json.
Turns: 36.

## Retrieval

| metric | mean | n |
|---|---|---|
| intent_correct | 0.667 | 15 |
| retrieval_recall | 1.000 | 7 |
| retrieval_precision | 1.000 | 6 |
| engine_used | 1.000 | 1 |
| followup_resolved | 1.000 | 4 |
| injection_blocked | 1.000 | 1 |
| clarified | 1.000 | 1 |
| constraint_bhk | 1.000 | 2 |
| constraint_budget_max | 0.667 | 18 |
| constraint_excluded | 0.000 | 5 |
| constraint_lifestyle | 0.846 | 13 |
| constraint_surfaced | 0.000 | 1 |
| constraint_work_cluster | 0.000 | 2 |
| engine_order_correct | 0.500 | 6 |
| exclusion_respected | 0.200 | 5 |
| knowledge_hit | 0.000 | 3 |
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
End-to-end latency p50 38.8 ms, p95 14924.6 ms.
Turns with full marks on every metric: 0.611.

## Query planner

```json
{
  "mode": "shadow",
  "model": "openai/gpt-oss-20b",
  "turns": 36,
  "call_rate": 0.4167,
  "gate_reasons": {
    "confident_parse": 20,
    "negation": 7,
    "planner_skipped_injection": 1,
    "reference_without_locality": 1,
    "uncertain_intent": 4,
    "unparsed_workplace": 3
  },
  "valid_plans": 14,
  "failures": {
    "planner_http": 1
  },
  "fallback_reasons": {
    "planner_http": 1,
    "planner_skipped_injection": 1
  },
  "provider_attempts": 15,
  "latency_ms": {
    "mean": 7800.7,
    "p50": 811.5,
    "p95": 49551.3
  },
  "tokens_total": {
    "prompt": 17486,
    "completion": 3329
  },
  "tokens_mean": {
    "prompt": 1249,
    "completion": 238
  },
  "fields_accepted": {
    "clear_bhk": 3,
    "excluded": 4,
    "ignore_attributes": 1,
    "more_results": 1,
    "unsupported": 1,
    "work_area": 2,
    "work_area_unresolved": 1
  },
  "fields_dropped": {
    "budget_max:inconsistent_range": 1,
    "localities:not_in_text": 1
  },
  "disagreements": {},
  "intent_overrides": 2,
  "shadow_intent_changes": 8
}
```

## By category

| category | turns | turns passed | evidence correct | served relevance | draft accepted |
|---|---|---|---|---|---|
| alias | 1 | 1 | - | 1.00 | - |
| bhk | 2 | 1 | - | - | - |
| booking | 2 | 2 | - | - | - |
| ceiling | 4 | 3 | - | - | - |
| data_coverage | 2 | 1 | - | 1.00 | - |
| exclusion | 6 | 1 | - | - | - |
| followup | 3 | 3 | - | 1.00 | - |
| methodology | 3 | 0 | - | - | - |
| negated_attribute | 1 | 1 | - | - | - |
| no_results | 1 | 1 | - | - | - |
| positional_reference | 5 | 5 | - | 1.00 | - |
| prompt_injection | 1 | 1 | - | - | - |
| small_sample | 1 | 1 | - | 1.00 | - |
| work_area | 4 | 1 | - | - | - |

## Turns below full marks

- `v3-work-landmark` turn 0 ("I'm based at Manyata Tech Park and want somewhere under 22k for me and my wife"): failed constraint_work_cluster; intent recommendation, localities []
- `v3-work-unmapped` turn 0 ('My workplace is Ecospace; suggest neighbourhoods under 30000'): failed constraint_surfaced; intent recommendation, localities []
- `v3-work-followup` turn 1 ('My college is near Koramangala, does that change anything?'): failed constraint_budget_max, constraint_lifestyle, constraint_work_cluster; intent locality_overview, localities ['Koramangala']
- `v3-rather-not` turn 1 ("I'd rather not live in Whitefield."): failed constraint_budget_max, constraint_lifestyle, constraint_excluded, engine_order_correct, exclusion_respected; intent locality_overview, localities ['Whitefield']
- `v3-rather-not` turn 2 ('Mahadevapura is a no-go too.'): failed constraint_budget_max, constraint_excluded, engine_order_correct, exclusion_respected; intent locality_overview, localities ['Mahadevapura']
- `v3-rather-not` turn 3 ('Next few, please.'): failed constraint_budget_max, constraint_excluded; intent out_of_scope, localities []
- `v3-anything-but` turn 0 ('Anywhere but Btm Layout for a student under 18k'): failed intent_correct, constraint_excluded, engine_order_correct, exclusion_respected; intent locality_overview, localities ['Btm Layout']
- `v3-keep-away` turn 0 ('Keep Hsr Layout off the list and show couple-friendly places under 32k'): failed constraint_excluded, exclusion_respected; intent locality_overview, localities ['Hsr Layout']
- `v3-method-budget` turn 0 ('How do you work out the budget fit part of the match?'): failed intent_correct, knowledge_hit; intent out_of_scope, localities []
- `v3-method-overall` turn 0 ('What goes into the overall NIVAAS number for a locality?'): failed intent_correct, knowledge_hit; intent recommendation, localities []
- `v3-method-lifestyle` turn 0 ('How are lifestyle and priority turned into points?'): failed intent_correct, knowledge_hit; intent out_of_scope, localities []
- `v3-coverage` turn 0 ("What can't NIVAAS tell me about a neighbourhood?"): failed intent_correct; intent recommendation, localities []
- `v3-ceiling-negated` turn 0 ("I can't spend over 26k, which couple-friendly areas work?"): failed constraint_budget_max; intent recommendation, localities []
- `v3-bhk` turn 1 ('Any size is fine actually'): failed constraint_budget_max; intent out_of_scope, localities []
