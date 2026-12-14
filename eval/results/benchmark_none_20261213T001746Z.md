# NivBot latency benchmark — provider `none`

Run 20261213T001746Z · 20 iterations × 10 questions + 3-turn follow-up chain · warm-up 2

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 260 | 14.08 | 13.26 | 26.50 | 36.00 |
| context_assembly | 260 | 0.11 | 0.09 | 0.23 | 0.51 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.01 |
| input_validation | 260 | 0.03 | 0.02 | 0.04 | 0.19 |
| intent_classification | 260 | 0.01 | 0.01 | 0.02 | 0.07 |
| query_rewriting | 260 | 0.03 | 0.02 | 0.05 | 0.41 |
| query_understanding | 260 | 1.02 | 0.77 | 3.31 | 4.58 |
| retrieval | 260 | 7.71 | 7.15 | 19.36 | 28.85 |
| retrieval.engine | 60 | 13.00 | 12.02 | 16.42 | 24.58 |
| retrieval.knowledge | 40 | 0.06 | 0.07 | 0.08 | 0.10 |
| retrieval.sql | 260 | 4.70 | 4.49 | 8.04 | 10.57 |
| validation | 260 | 4.09 | 2.96 | 9.29 | 10.54 |

Counters: {'requests': 260, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 0, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 0, 'fallback_answers': 0}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.0}
Tokens: {'prompt': 0, 'completion': 0, 'avg_prompt_per_llm_call': 0, 'avg_completion_per_llm_call': 0}
Models: {}

## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)

| system | n | p50 | p95 |
|---|---|---|---|
| legacy (b65e471) | 80 | 3.42 | 6.32 |
| RAG pipeline | 80 | 7.14 | 12.00 |

## Gazetteer cache

| setting | query_understanding p50 | p95 | end-to-end p50 |
|---|---|---|---|
| cache_off | 8.66 | 13.03 | 18.98 |
| cache_on | 0.79 | 3.21 | 11.91 |

## Batched retrieval (5 localities)

| strategy | p50 | p95 |
|---|---|---|
| one batched query | 2.69 | 3.29 |
| one query per locality | 13.06 | 14.70 |

Profile query plan: {'execution_ms': 3.525, 'planning_ms': 0.285, 'top_node': 'Nested Loop'}

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 7.7 | 8.4 |
| Compare HSR Layout and Koramangala. | 17.2 | 18.5 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 17.4 | 18.8 |
| I work in Whitefield, suggest areas under 25k for a family | 19.7 | 21.7 |
| Which localities have better metro accessibility? | 6.5 | 7.8 |
| Why is HSR Layout ranked higher than Koramangala? | 10.4 | 11.8 |
| cheapest localities | 4.3 | 5.2 |
| How is the final score calculated? | 3.9 | 4.7 |
| Explain the strengths and weaknesses of Btm Layout | 12.4 | 15.3 |
| Compare Indiranagar, Bellandur and Hebbal | 18.5 | 19.3 |
| [follow-up] Compare HSR Layout and Koramangala. | 17.2 | 18.2 |
| [follow-up] What about their metro accessibility? | 9.5 | 9.8 |
| [follow-up] Which one is better for a person with a limited budget? | 25.7 | 27.9 |
