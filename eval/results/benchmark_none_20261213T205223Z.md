# NivBot latency benchmark — provider `none`

Run 20261213T205223Z · 20 iterations × 10 questions + 3-turn follow-up chain · warm-up 2

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 260 | 8.81 | 9.01 | 16.51 | 24.42 |
| context_assembly | 260 | 0.08 | 0.07 | 0.16 | 0.38 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.01 |
| input_validation | 260 | 0.02 | 0.02 | 0.03 | 0.12 |
| intent_classification | 260 | 0.01 | 0.01 | 0.02 | 0.03 |
| query_rewriting | 260 | 0.03 | 0.02 | 0.04 | 0.30 |
| query_understanding | 260 | 0.74 | 0.55 | 2.28 | 4.45 |
| retrieval | 260 | 4.04 | 4.06 | 10.93 | 18.88 |
| retrieval.engine | 60 | 5.41 | 3.76 | 9.02 | 16.28 |
| retrieval.knowledge | 40 | 0.04 | 0.05 | 0.06 | 0.09 |
| retrieval.sql | 260 | 2.78 | 2.84 | 4.94 | 6.59 |
| validation | 260 | 3.23 | 3.42 | 6.11 | 9.33 |

Counters: {'requests': 260, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 0, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 0, 'fallback_answers': 0}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.0}
Tokens: {'prompt': 0, 'completion': 0, 'avg_prompt_per_llm_call': 0, 'avg_completion_per_llm_call': 0}
Models: {}

## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)

| system | n | p50 | p95 |
|---|---|---|---|
| legacy (b65e471) | 80 | 1.87 | 3.24 |
| RAG pipeline | 80 | 4.45 | 8.08 |

## Gazetteer cache

| setting | query_understanding p50 | p95 | end-to-end p50 |
|---|---|---|---|
| cache_off | 5.45 | 7.14 | 13.19 |
| cache_on | 0.55 | 2.25 | 8.56 |

## Batched retrieval (5 localities)

| strategy | p50 | p95 |
|---|---|---|
| one batched query | 1.73 | 1.97 |
| one query per locality | 8.47 | 9.54 |

Profile query plan: {'execution_ms': 1.342, 'planning_ms': 0.134, 'top_node': 'Nested Loop'}

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 5.0 | 6.5 |
| Compare HSR Layout and Koramangala. | 9.9 | 11.1 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 9.5 | 10.8 |
| I work in Whitefield, suggest areas under 25k for a family | 11.3 | 15.5 |
| Which localities have better metro accessibility? | 4.2 | 5.4 |
| Why is HSR Layout ranked higher than Koramangala? | 7.8 | 9.0 |
| cheapest localities | 2.9 | 3.3 |
| How is the final score calculated? | 2.9 | 3.3 |
| Explain the strengths and weaknesses of Btm Layout | 8.3 | 9.1 |
| Compare Indiranagar, Bellandur and Hebbal | 11.6 | 15.6 |
| [follow-up] Compare HSR Layout and Koramangala. | 10.0 | 11.9 |
| [follow-up] What about their metro accessibility? | 5.6 | 6.7 |
| [follow-up] Which one is better for a person with a limited budget? | 15.8 | 19.8 |
