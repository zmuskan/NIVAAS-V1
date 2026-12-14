# NivBot latency benchmark — provider `none`

Run 20261212T225111Z · 20 iterations × 10 questions + 3-turn follow-up chain · warm-up 2

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 260 | 9.65 | 9.52 | 20.31 | 30.77 |
| context_assembly | 260 | 0.10 | 0.08 | 0.18 | 0.70 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.00 |
| input_validation | 260 | 0.03 | 0.02 | 0.04 | 0.13 |
| intent_classification | 260 | 0.01 | 0.01 | 0.02 | 0.11 |
| query_rewriting | 260 | 0.03 | 0.02 | 0.05 | 0.36 |
| query_understanding | 260 | 0.98 | 0.73 | 3.21 | 3.92 |
| retrieval | 260 | 5.40 | 4.72 | 14.36 | 24.44 |
| retrieval.engine | 60 | 9.07 | 8.04 | 12.93 | 20.70 |
| retrieval.knowledge | 80 | 0.05 | 0.04 | 0.08 | 0.09 |
| retrieval.sql | 260 | 3.28 | 3.92 | 5.63 | 8.11 |
| validation | 260 | 2.15 | 1.75 | 4.41 | 8.59 |

Counters: {'requests': 260, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 0, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 0, 'fallback_answers': 0}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.0}
Tokens: {'prompt': 0, 'completion': 0, 'avg_prompt_per_llm_call': 0, 'avg_completion_per_llm_call': 0}
Models: {}

## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)

| system | n | p50 | p95 |
|---|---|---|---|
| legacy (b65e471) | 80 | 3.45 | 6.40 |
| RAG pipeline | 80 | 6.81 | 8.50 |

## Gazetteer cache

| setting | query_understanding p50 | p95 | end-to-end p50 |
|---|---|---|---|
| cache_off | 8.58 | 11.29 | 16.13 |
| cache_on | 0.79 | 3.06 | 9.19 |

## Batched retrieval (5 localities)

| strategy | p50 | p95 |
|---|---|---|
| one batched query | 2.29 | 3.00 |
| one query per locality | 11.02 | 13.27 |

Profile query plan: {'execution_ms': 2.084, 'planning_ms': 0.181, 'top_node': 'Nested Loop'}

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 6.7 | 8.0 |
| Compare HSR Layout and Koramangala. | 8.9 | 11.8 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 12.0 | 13.3 |
| I work in Whitefield, suggest areas under 25k for a family | 14.6 | 18.7 |
| Which localities have better metro accessibility? | 1.5 | 1.9 |
| Why is HSR Layout ranked higher than Koramangala? | 8.9 | 10.2 |
| cheapest localities | 3.8 | 5.3 |
| How is the final score calculated? | 2.6 | 4.7 |
| Explain the strengths and weaknesses of Btm Layout | 7.6 | 10.3 |
| Compare Indiranagar, Bellandur and Hebbal | 10.3 | 12.6 |
| [follow-up] Compare HSR Layout and Koramangala. | 9.1 | 12.0 |
| [follow-up] What about their metro accessibility? | 5.2 | 6.1 |
| [follow-up] Which one is better for a person with a limited budget? | 19.8 | 29.5 |
