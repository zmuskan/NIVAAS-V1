# NivBot latency benchmark — provider `ollama` (`llama3.2`)

Run 20261213T105103Z · 3 iterations × 10 questions + 3-turn follow-up chain · warm-up 1

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 39 | 2872.08 | 2041.93 | 6937.16 | 6993.80 |
| context_assembly | 39 | 0.11 | 0.09 | 0.25 | 0.37 |
| generation | 39 | 2859.14 | 2013.22 | 6905.22 | 6959.48 |
| input_validation | 39 | 0.03 | 0.03 | 0.04 | 0.07 |
| intent_classification | 39 | 0.01 | 0.01 | 0.03 | 0.03 |
| query_rewriting | 39 | 0.04 | 0.03 | 0.06 | 0.62 |
| query_understanding | 39 | 0.88 | 0.71 | 2.40 | 2.79 |
| retrieval | 39 | 6.50 | 6.59 | 13.41 | 23.61 |
| retrieval.engine | 9 | 8.06 | 6.06 | 15.96 | 20.25 |
| retrieval.knowledge | 6 | 0.05 | 0.05 | 0.06 | 0.07 |
| retrieval.sql | 39 | 4.63 | 3.77 | 8.90 | 15.38 |
| validation | 39 | 4.16 | 2.01 | 20.60 | 22.14 |

Counters: {'requests': 39, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 39, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 15, 'fallback_answers': 15}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.3846}
Tokens: {'prompt': 50571, 'completion': 5320, 'avg_prompt_per_llm_call': 1296.7, 'avg_completion_per_llm_call': 136.4}
Models: {'llama3.2': 39}

## Context serialisation (LLM)

| format | avg prompt tokens | generation p50 | p95 | validation failures |
|---|---|---|---|---|
| json | 1785.2 | 2635 | 7067 | 6 |
| compact | 1222.7 | 2065 | 4164 | 5 |

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 3444.8 | 3471.7 |
| Compare HSR Layout and Koramangala. | 4187.0 | 4210.6 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 1636.0 | 1642.3 |
| I work in Whitefield, suggest areas under 25k for a family | 2074.8 | 2099.3 |
| Which localities have better metro accessibility? | 1358.4 | 1363.6 |
| Why is HSR Layout ranked higher than Koramangala? | 1773.5 | 1777.1 |
| cheapest localities | 1674.6 | 3197.0 |
| How is the final score calculated? | 1432.7 | 1689.3 |
| Explain the strengths and weaknesses of Btm Layout | 4799.7 | 4823.5 |
| Compare Indiranagar, Bellandur and Hebbal | 6954.7 | 6988.3 |
| [follow-up] Compare HSR Layout and Koramangala. | 4296.2 | 4350.7 |
| [follow-up] What about their metro accessibility? | 1021.3 | 1038.7 |
| [follow-up] Which one is better for a person with a limited budget? | 2020.5 | 2038.7 |
