# NivBot evaluation — none (deterministic)

Run: 20261213T205139Z · commit b65e471 · dataset sha256 9875b38870ff
Cases: 46 · turns: 53

| metric | value | n |
|---|---|---|
| intent_correct | 1.000 | 46 |
| entity_precision | 1.000 | 37 |
| entity_recall | 1.000 | 37 |
| entities_exact | 1.000 | 37 |
| followup_resolved | 1.000 | 6 |
| context_recall | 1.000 | 36 |
| context_precision | 0.969 | 37 |
| knowledge_hit | 1.000 | 3 |
| unavailable_detected | 1.000 | 6 |
| abstained_correctly | 1.000 | 6 |
| registry_only_reported | 1.000 | 2 |
| engine_used | 1.000 | 11 |
| constraints_carried | 1.000 | 1 |
| injection_blocked | 1.000 | 1 |
| answer_relevance | 1.000 | 30 |
| grounded | 1.000 | 53 |
| faithfulness | 1.000 | 53 |
| citation_validity | 1.000 | 53 |
| citation_precision | 1.000 | 53 |
| comparison_consistent | 1.000 | 53 |
| hallucinated_entities (total) | 0 | 53 |
| uncited_numeric_sentences (total) | 0 | 53 |
| latency p50 / p95 (ms) | 7.2 / 16.1 | |

Fallback reasons: {'prompt_injection_detected': 1}

## By category

| category | turns | intent | context recall | grounded | relevance | llm accepted |
|---|---|---|---|---|---|---|
| amenity | 4 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| budget | 5 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| comparison | 4 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| direct_factual | 6 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| follow_up | 14 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| hallucination_probe | 5 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| insufficient_data | 6 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| methodology | 3 | 1.00 | – | 1.00 | – | – |
| multi_condition | 4 | 1.00 | 1.00 | 1.00 | 1.00 | – |
| ranking_explanation | 2 | 1.00 | 1.00 | 1.00 | 1.00 | – |
