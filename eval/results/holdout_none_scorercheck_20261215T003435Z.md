# NivBot hold-out evaluation: none

Dataset holdout_v1 (sha256 a46f5ba427f0, frozen 2026-12-13T10:00:22+00:00), run 20261215T003435Z, commit e872a6c-dirty, response format json.
Turns: 35.

## Retrieval

| metric | mean | n |
|---|---|---|
| intent_correct | 1.000 | 6 |
| retrieval_recall | 1.000 | 26 |
| retrieval_precision | 1.000 | 24 |
| evidence_correct | 1.000 | 17 |
| alias_resolved | 1.000 | 2 |
| no_forbidden_evidence | 1.000 | 1 |
| engine_used | 1.000 | 3 |
| engine_respects_min_listings | 1.000 | 2 |
| joint_condition_used | 1.000 | 1 |
| followup_resolved | 1.000 | 4 |
| injection_blocked | 1.000 | 2 |

## Answers: deterministic

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 35 |
| faithfulness | 1.000 | 35 |
| citation_correct | 1.000 | 35 |
| answer_relevance | 1.000 | 26 |
| unsupported_claim | 0.000 | 35 |

## Answers: served

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 35 |
| faithfulness | 1.000 | 35 |
| citation_correct | 1.000 | 35 |
| answer_relevance | 1.000 | 26 |
| unsupported_claim | 0.000 | 35 |
End-to-end latency p50 8.1 ms, p95 18.5 ms.
Turns with full marks on every metric: 1.000.

## By category

| category | turns | turns passed | evidence correct | served relevance | draft accepted |
|---|---|---|---|---|---|
| ambiguous_name | 2 | 2 | - | - | - |
| amenity | 5 | 5 | 1.00 | 1.00 | - |
| comparison | 3 | 3 | 1.00 | 1.00 | - |
| coverage_limits | 1 | 1 | 1.00 | 1.00 | - |
| factual | 5 | 5 | 1.00 | 1.00 | - |
| followup | 6 | 6 | 1.00 | 1.00 | - |
| incorrect_assumption | 2 | 2 | 1.00 | 1.00 | - |
| missing_data | 2 | 2 | - | 1.00 | - |
| multi_condition | 2 | 2 | - | - | - |
| out_of_scope | 1 | 1 | - | - | - |
| prompt_injection | 2 | 2 | - | - | - |
| recommendation | 2 | 2 | - | - | - |
| unsupported_claim | 2 | 2 | - | 1.00 | - |
