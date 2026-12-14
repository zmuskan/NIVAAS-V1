# NivBot evaluation — ollama (llama3.2)

Run: 20261212T224502Z · commit b65e471 · dataset sha256 e532a5940da2
Cases: 42 · turns: 48

| metric | value | n |
|---|---|---|
| intent_correct | 1.000 | 43 |
| entity_precision | 1.000 | 30 |
| entity_recall | 1.000 | 30 |
| entities_exact | 1.000 | 30 |
| followup_resolved | 1.000 | 5 |
| context_recall | 1.000 | 28 |
| context_precision | 0.929 | 29 |
| knowledge_hit | 1.000 | 3 |
| unavailable_detected | 1.000 | 10 |
| abstained_correctly | 1.000 | 10 |
| registry_only_reported | 1.000 | 2 |
| engine_used | 1.000 | 11 |
| constraints_carried | 1.000 | 1 |
| injection_blocked | 1.000 | 1 |
| answer_relevance | 0.968 | 31 |
| grounded | 1.000 | 48 |
| faithfulness | 1.000 | 48 |
| citation_validity | 1.000 | 48 |
| citation_precision | 1.000 | 48 |
| comparison_consistent | 1.000 | 48 |
| llm_draft_accepted | 0.609 | 46 |
| llm_draft_grounded | 0.609 | 46 |
| llm_draft_faithfulness | 0.998 | 46 |
| llm_draft_citation_validity | 0.978 | 46 |
| llm_draft_citation_precision | 0.968 | 46 |
| llm_draft_comparison_consistent | 0.935 | 46 |
| hallucinated_entities (total) | 0 | 48 |
| llm_draft_hallucinated_entities (total) | 0 | 46 |
| uncited_numeric_sentences (total) | 0 | 48 |
| latency p50 / p95 (ms) | 2044.7 / 4616.6 | |

Fallback reasons: {'validation_failed': 18, 'prompt_injection_detected': 1}

## By category

| category | turns | intent | context recall | grounded | relevance | llm accepted |
|---|---|---|---|---|---|---|
| amenity | 4 | 1.00 | – | 1.00 | 1.00 | 1.00 |
| budget | 5 | 1.00 | 1.00 | 1.00 | 1.00 | 0.40 |
| comparison | 4 | 1.00 | 1.00 | 1.00 | 1.00 | 0.25 |
| direct_factual | 6 | 1.00 | 1.00 | 1.00 | 0.83 | 1.00 |
| follow_up | 12 | 1.00 | 1.00 | 1.00 | 1.00 | 0.42 |
| hallucination_probe | 4 | 1.00 | – | 1.00 | 1.00 | 1.00 |
| insufficient_data | 4 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| methodology | 3 | 1.00 | – | 1.00 | – | 0.33 |
| multi_condition | 4 | 1.00 | 1.00 | 1.00 | 1.00 | 0.50 |
| ranking_explanation | 2 | 1.00 | 1.00 | 1.00 | 1.00 | 0.50 |
