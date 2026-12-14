# NivBot latency benchmark — provider `none`

Run 20261213T104618Z · 20 iterations × 10 questions + 3-turn follow-up chain · warm-up 2

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 260 | 8.92 | 8.73 | 16.05 | 26.89 |
| context_assembly | 260 | 0.08 | 0.05 | 0.15 | 0.20 |
| generation | 260 | 0.00 | 0.00 | 0.00 | 0.02 |
| input_validation | 260 | 0.02 | 0.02 | 0.03 | 0.05 |
| intent_classification | 260 | 0.01 | 0.01 | 0.02 | 0.04 |
| query_rewriting | 260 | 0.02 | 0.02 | 0.04 | 0.25 |
| query_understanding | 260 | 0.69 | 0.52 | 2.23 | 2.54 |
| retrieval | 260 | 3.95 | 4.02 | 10.84 | 21.05 |
| retrieval.engine | 60 | 5.27 | 3.58 | 8.87 | 18.60 |
| retrieval.knowledge | 40 | 0.04 | 0.05 | 0.06 | 0.13 |
| retrieval.sql | 260 | 2.72 | 2.75 | 4.88 | 5.88 |
| validation | 260 | 3.50 | 3.38 | 7.25 | 7.97 |

Counters: {'requests': 260, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 0, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 0, 'fallback_answers': 0}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.0}
Tokens: {'prompt': 0, 'completion': 0, 'avg_prompt_per_llm_call': 0, 'avg_completion_per_llm_call': 0}
Models: {}

## Legacy hardcoded bot vs RAG pipeline (same questions, deterministic mode)

| system | n | p50 | p95 |
|---|---|---|---|
| legacy (b65e471) | 80 | 1.88 | 3.44 |
| RAG pipeline | 80 | 4.33 | 7.88 |

## Gazetteer cache

| setting | query_understanding p50 | p95 | end-to-end p50 |
|---|---|---|---|
| cache_off | 5.65 | 7.31 | 13.53 |
| cache_on | 0.55 | 2.23 | 8.14 |

## Batched retrieval (5 localities)

| strategy | p50 | p95 |
|---|---|---|
| one batched query | 1.77 | 2.17 |
| one query per locality | 8.77 | 9.94 |

Profile query plan: {'execution_ms': 1.488, 'planning_ms': 0.128, 'top_node': 'Nested Loop'}

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 4.8 | 5.2 |
| Compare HSR Layout and Koramangala. | 11.8 | 12.7 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 9.2 | 10.3 |
| I work in Whitefield, suggest areas under 25k for a family | 10.9 | 11.6 |
| Which localities have better metro accessibility? | 4.2 | 4.6 |
| Why is HSR Layout ranked higher than Koramangala? | 7.5 | 8.1 |
| cheapest localities | 2.7 | 3.4 |
| How is the final score calculated? | 2.7 | 3.6 |
| Explain the strengths and weaknesses of Btm Layout | 8.1 | 9.2 |
| Compare Indiranagar, Bellandur and Hebbal | 12.9 | 14.0 |
| [follow-up] Compare HSR Layout and Koramangala. | 12.1 | 12.9 |
| [follow-up] What about their metro accessibility? | 6.1 | 6.5 |
| [follow-up] Which one is better for a person with a limited budget? | 15.7 | 17.7 |
