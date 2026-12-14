# NivBot latency benchmark — provider `ollama` (`llama3.2`)

Run 20261212T225126Z · 3 iterations × 10 questions + 3-turn follow-up chain · warm-up 1

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 39 | 2328.42 | 2521.82 | 3659.78 | 3697.14 |
| context_assembly | 39 | 0.10 | 0.07 | 0.21 | 0.41 |
| generation | 39 | 2313.99 | 2517.70 | 3647.03 | 3680.65 |
| input_validation | 39 | 0.04 | 0.03 | 0.05 | 0.18 |
| intent_classification | 39 | 0.01 | 0.01 | 0.03 | 0.04 |
| query_rewriting | 39 | 0.04 | 0.03 | 0.07 | 0.40 |
| query_understanding | 39 | 1.21 | 0.83 | 3.63 | 4.56 |
| retrieval | 39 | 7.73 | 6.02 | 19.41 | 46.11 |
| retrieval.engine | 9 | 13.22 | 8.95 | 29.27 | 38.65 |
| retrieval.knowledge | 12 | 0.07 | 0.06 | 0.15 | 0.22 |
| retrieval.sql | 39 | 4.64 | 5.13 | 9.32 | 14.48 |
| validation | 39 | 3.74 | 3.67 | 7.50 | 11.82 |

Counters: {'requests': 39, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 39, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 21, 'fallback_answers': 21}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.5385}
Tokens: {'prompt': 34404, 'completion': 3984, 'avg_prompt_per_llm_call': 882.2, 'avg_completion_per_llm_call': 102.2}
Models: {'llama3.2': 39}

## Context serialisation (LLM)

| format | avg prompt tokens | generation p50 | p95 | validation failures |
|---|---|---|---|---|
| json | 1465.0 | 2318 | 5332 | 6 |
| compact | 847.8 | 1744 | 3383 | 4 |

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 537.5 | 563.3 |
| Compare HSR Layout and Koramangala. | 1787.2 | 1837.8 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 3308.6 | 3325.0 |
| I work in Whitefield, suggest areas under 25k for a family | 1565.5 | 1576.9 |
| Which localities have better metro accessibility? | 1464.7 | 1486.2 |
| Why is HSR Layout ranked higher than Koramangala? | 3042.0 | 3142.6 |
| cheapest localities | 2642.9 | 2647.7 |
| How is the final score calculated? | 2521.8 | 2522.0 |
| Explain the strengths and weaknesses of Btm Layout | 3691.1 | 3695.6 |
| Compare Indiranagar, Bellandur and Hebbal | 3054.7 | 3059.5 |
| [follow-up] Compare HSR Layout and Koramangala. | 1821.2 | 1830.3 |
| [follow-up] What about their metro accessibility? | 1348.5 | 1460.6 |
| [follow-up] Which one is better for a person with a limited budget? | 3410.9 | 3501.8 |
