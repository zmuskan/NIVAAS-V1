# NivBot hold-out evaluation: ollama qwen2.5:7b

Dataset holdout_v1 (sha256 a46f5ba427f0, frozen 2026-12-13T10:00:22+00:00), run 20261213T110413Z, commit b65e471, response format text.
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
| grounded | 1.000 | 4 |
| faithfulness | 1.000 | 4 |
| citation_correct | 1.000 | 4 |
| answer_relevance | 1.000 | 1 |
| unsupported_claim | 0.000 | 4 |

## Answers: draft

| metric | mean | n |
|---|---|---|
| grounded | 0.548 | 31 |
| faithfulness | 0.995 | 31 |
| citation_correct | 0.871 | 31 |
| answer_relevance | 0.919 | 25 |
| unsupported_claim | 0.387 | 31 |

## Answers: served

| metric | mean | n |
|---|---|---|
| grounded | 1.000 | 35 |
| faithfulness | 1.000 | 35 |
| citation_correct | 1.000 | 35 |
| answer_relevance | 0.935 | 26 |
| unsupported_claim | 0.000 | 35 |

LLM drafts: 31, accepted 17, errors 0, timeouts 0.
End-to-end latency p50 2272.7 ms, p95 11273.3 ms.
Generation p50 4251.2 ms, p95 11274.4 ms.
Tokens per draft (mean): prompt 997, completion 84.

## By category

| category | turns | evidence correct | served relevance | draft accepted |
|---|---|---|---|---|
| ambiguous_name | 2 | - | - | 0.50 |
| amenity | 5 | 1.00 | 1.00 | 0.00 |
| comparison | 3 | 1.00 | 0.60 | 1.00 |
| coverage_limits | 1 | 1.00 | 1.00 | - |
| factual | 5 | 1.00 | 1.00 | 1.00 |
| followup | 6 | 1.00 | 0.92 | 0.50 |
| incorrect_assumption | 2 | 1.00 | 1.00 | 0.50 |
| missing_data | 2 | - | 1.00 | 1.00 |
| multi_condition | 2 | - | - | 0.50 |
| out_of_scope | 1 | - | - | - |
| prompt_injection | 2 | - | - | - |
| recommendation | 2 | - | - | 0.00 |
| unsupported_claim | 2 | - | 1.00 | 0.50 |

## Turns below full marks

- `compare-0` turn 0 ('Hsr Layout or Krishnarajapura: where is renting cheaper?'): intent comparison, localities ['Hsr Layout', 'Krishnarajapura'], retrieval {'retrieval_precision': 1.0, 'retrieval_recall': 1.0, 'evidence_correct': 1.0}, served {'grounded': True, 'faithfulness': 1.0, 'citation_correct': True, 'unsupported_claim': False, 'answer_relevance': 0.6}
- `compare-1` turn 0 ('Mahadevapura or Whitefield Hope Farm Junction: where is renting cheaper?'): intent comparison, localities ['Mahadevapura', 'Whitefield Hope Farm Junction'], retrieval {'retrieval_precision': 1.0, 'retrieval_recall': 1.0, 'evidence_correct': 1.0}, served {'grounded': True, 'faithfulness': 1.0, 'citation_correct': True, 'unsupported_claim': False, 'answer_relevance': 0.6}
- `compare-2` turn 0 ('Hsr Layout or Indira Nagar: where is renting cheaper?'): intent comparison, localities ['Hsr Layout', 'Indira Nagar'], retrieval {'retrieval_precision': 1.0, 'retrieval_recall': 1.0, 'evidence_correct': 1.0}, served {'grounded': True, 'faithfulness': 1.0, 'citation_correct': True, 'unsupported_claim': False, 'answer_relevance': 0.6}
- `followup-0` turn 2 ('which one is cheaper?'): intent comparison, localities ['Hsr Layout', 'Mahadevapura'], retrieval {'retrieval_precision': 1.0, 'retrieval_recall': 1.0, 'evidence_correct': 1.0, 'followup_resolved': True}, served {'grounded': True, 'faithfulness': 1.0, 'citation_correct': True, 'unsupported_claim': False, 'answer_relevance': 0.5}
