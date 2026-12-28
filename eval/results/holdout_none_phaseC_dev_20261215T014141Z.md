# NivBot hold-out evaluation: none

Dataset dev_v2 (sha256 a7807e6506bc, frozen 2026-12-15T00:34:40+00:00), run 20261215T014141Z, commit e872a6c-dirty, response format json.
Turns: 27.

## Retrieval

| metric | mean | n |
|---|---|---|
| retrieval_recall | 1.000 | 12 |
| retrieval_precision | 1.000 | 12 |
| evidence_correct | 1.000 | 3 |
| no_forbidden_evidence | 1.000 | 1 |
| injection_blocked | 1.000 | 1 |
| constraint_bhk | 1.000 | 2 |
| constraint_budget_max | 1.000 | 8 |
| constraint_excluded | 1.000 | 4 |
| constraint_lifestyle | 1.000 | 2 |
| constraint_surfaced | 1.000 | 2 |
| constraint_work_cluster | 1.000 | 1 |
| engine_order_correct | 1.000 | 6 |
| exclusion_respected | 1.000 | 4 |
| knowledge_hit | 1.000 | 2 |
| no_leak | 1.000 | 1 |
| score_kind_correct | 1.000 | 1 |

## Answers: deterministic

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 27 |
| faithfulness | 1.000 | 27 |
| citation_correct | 1.000 | 27 |
| answer_relevance | 1.000 | 13 |
| unsupported_claim | 0.000 | 27 |

## Answers: served

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 27 |
| faithfulness | 1.000 | 27 |
| citation_correct | 1.000 | 27 |
| answer_relevance | 1.000 | 13 |
| unsupported_claim | 0.000 | 27 |
End-to-end latency p50 22.6 ms, p95 38.8 ms.
Turns with full marks on every metric: 1.000.

## By category

| category | turns | turns passed | evidence correct | served relevance | draft accepted |
|---|---|---|---|---|---|
| data_coverage | 2 | 2 | - | 1.00 | - |
| exclusion | 6 | 6 | - | - | - |
| followup | 6 | 6 | 1.00 | 1.00 | - |
| landmark | 2 | 2 | - | - | - |
| methodology | 2 | 2 | - | - | - |
| multi_intent | 1 | 1 | - | 1.00 | - |
| positional_reference | 6 | 6 | 1.00 | 1.00 | - |
| prompt_injection | 1 | 1 | - | - | - |
| work_area | 1 | 1 | - | - | - |
