# NivBot latency benchmark — provider `ollama` (`llama3.2`)

Run 20261213T104714Z · 3 iterations × 10 questions + 3-turn follow-up chain · warm-up 1

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 39 | 2798.65 | 2418.77 | 5039.97 | 5070.33 |
| context_assembly | 39 | 0.11 | 0.08 | 0.24 | 0.32 |
| generation | 39 | 2784.87 | 2411.93 | 5006.79 | 5042.78 |
| input_validation | 39 | 0.03 | 0.03 | 0.04 | 0.04 |
| intent_classification | 39 | 0.01 | 0.01 | 0.02 | 0.04 |
| query_rewriting | 39 | 0.03 | 0.03 | 0.04 | 0.30 |
| query_understanding | 39 | 0.86 | 0.75 | 2.25 | 2.46 |
| retrieval | 39 | 5.92 | 5.24 | 12.49 | 23.44 |
| retrieval.engine | 9 | 7.09 | 4.18 | 15.94 | 20.19 |
| retrieval.knowledge | 6 | 0.05 | 0.05 | 0.07 | 0.07 |
| retrieval.sql | 39 | 4.26 | 4.19 | 9.30 | 9.95 |
| validation | 39 | 5.72 | 4.37 | 17.53 | 21.90 |

Counters: {'requests': 39, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 39, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 30, 'fallback_answers': 30}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.7692}
Tokens: {'prompt': 49518, 'completion': 5242, 'avg_prompt_per_llm_call': 1269.7, 'avg_completion_per_llm_call': 134.4}
Models: {'llama3.2': 39}

## Context serialisation (LLM)

| format | avg prompt tokens | generation p50 | p95 | validation failures |
|---|---|---|---|---|
| json | 1762.7 | 2591 | 7113 | 8 |
| compact | 1195.7 | 1966 | 4477 | 8 |

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 1981.4 | 2186.1 |
| Compare HSR Layout and Koramangala. | 1956.1 | 2007.5 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 1564.5 | 1594.1 |
| I work in Whitefield, suggest areas under 25k for a family | 4407.1 | 4433.0 |
| Which localities have better metro accessibility? | 1728.2 | 1733.4 |
| Why is HSR Layout ranked higher than Koramangala? | 2830.6 | 2859.5 |
| cheapest localities | 2417.6 | 2451.2 |
| How is the final score calculated? | 3288.3 | 3314.9 |
| Explain the strengths and weaknesses of Btm Layout | 4328.0 | 4352.4 |
| Compare Indiranagar, Bellandur and Hebbal | 5051.0 | 5067.3 |
| [follow-up] Compare HSR Layout and Koramangala. | 2098.8 | 2120.0 |
| [follow-up] What about their metro accessibility? | 1688.0 | 1693.6 |
| [follow-up] Which one is better for a person with a limited budget? | 2944.8 | 2947.5 |
