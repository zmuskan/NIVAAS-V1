# NivBot latency benchmark — provider `none`

Run 20261212T224941Z · 20 iterations × 10 questions + 3-turn follow-up chain · warm-up 2

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 260 | 51.40 | 49.81 | 138.49 | 164.32 |
| retrieval (wall) | 260 | 11.63 | 5.15 | 80.25 | 96.70 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.00 |
| context_assembly | 260 | 0.09 | 0.08 | 0.18 | 0.41 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.00 |
| input_validation | 260 | 0.03 | 0.03 | 0.04 | 0.11 |
| intent_classification | 260 | 0.01 | 0.01 | 0.02 | 0.08 |
| query_rewriting | 260 | 0.03 | 0.02 | 0.05 | 0.39 |
| query_understanding | 260 | 1.00 | 0.75 | 3.29 | 4.56 |
| retrieval | 260 | 11.63 | 5.15 | 80.25 | 96.70 |
| retrieval.engine | 60 | 35.30 | 14.26 | 81.24 | 92.24 |
| retrieval.knowledge | 80 | 0.06 | 0.05 | 0.09 | 0.16 |
| retrieval.sql | 260 | 3.46 | 4.18 | 5.66 | 7.40 |
| validation | 260 | 37.48 | 39.25 | 61.95 | 74.20 |

Counters: {'requests': 260, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 0, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 0, 'fallback_answers': 0}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.0}
Tokens: {'prompt': 0, 'completion': 0, 'avg_prompt_per_llm_call': 0, 'avg_completion_per_llm_call': 0}
Models: {}

## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)

| system | n | p50 | p95 |
|---|---|---|---|
| legacy (b65e471) | 80 | 2.76 | 4.88 |
| RAG pipeline | 80 | 17.68 | 50.63 |

## Gazetteer cache

| setting | query_understanding p50 | p95 | end-to-end p50 |
|---|---|---|---|
| cache_off | 8.58 | 11.41 | 57.25 |
| cache_on | 0.77 | 3.37 | 48.99 |

## Batched retrieval (5 localities)

| strategy | p50 | p95 |
|---|---|---|
| one batched query | 2.20 | 2.68 |
| one query per locality | 10.76 | 12.25 |

Profile query plan: {'execution_ms': 2.011, 'planning_ms': 0.244, 'top_node': 'Nested Loop'}

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 22.9 | 25.1 |
| Compare HSR Layout and Koramangala. | 50.2 | 57.1 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 53.1 | 63.5 |
| I work in Whitefield, suggest areas under 25k for a family | 49.1 | 54.0 |
| Which localities have better metro accessibility? | 28.2 | 31.7 |
| Why is HSR Layout ranked higher than Koramangala? | 55.6 | 62.4 |
| cheapest localities | 17.8 | 23.3 |
| How is the final score calculated? | 41.3 | 44.3 |
| Explain the strengths and weaknesses of Btm Layout | 45.9 | 50.5 |
| Compare Indiranagar, Bellandur and Hebbal | 68.8 | 75.1 |
| [follow-up] Compare HSR Layout and Koramangala. | 51.4 | 53.4 |
| [follow-up] What about their metro accessibility? | 21.1 | 24.7 |
| [follow-up] Which one is better for a person with a limited budget? | 140.5 | 158.7 |
