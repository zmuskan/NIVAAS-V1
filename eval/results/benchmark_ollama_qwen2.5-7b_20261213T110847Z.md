# NivBot latency benchmark — provider `ollama` (`qwen2.5:7b`)

Run 20261213T110847Z · 3 iterations × 10 questions + 3-turn follow-up chain · warm-up 1

Environment: {'python': '3.12.10', 'platform': 'Windows-11-10.0.26300-SP0', 'processor': 'Intel64 Family 6 Model 186 Stepping 2, GenuineIntel', 'gpu': 'NVIDIA GeForce RTX 3050 6GB Laptop GPU', 'postgres': 'PostgreSQL 17.5 (Debian 17.5-1.pgdg110+1)', 'commit': 'b65e471'}

## End-to-end and per-stage latency (ms)

| stage | n | avg | p50 | p95 | max |
|---|---|---|---|---|---|
| end_to_end | 39 | 7092.33 | 5575.49 | 16521.79 | 16725.92 |
| context_assembly | 39 | 0.14 | 0.11 | 0.28 | 0.53 |
| generation | 39 | 7076.30 | 5556.65 | 16491.96 | 16687.38 |
| input_validation | 39 | 0.04 | 0.04 | 0.06 | 0.11 |
| intent_classification | 39 | 0.02 | 0.02 | 0.03 | 0.03 |
| query_rewriting | 39 | 0.05 | 0.03 | 0.08 | 0.46 |
| query_understanding | 39 | 1.33 | 0.94 | 4.10 | 5.68 |
| retrieval | 39 | 8.20 | 7.96 | 21.04 | 36.49 |
| retrieval.engine | 9 | 11.94 | 7.45 | 26.27 | 30.88 |
| retrieval.knowledge | 6 | 0.07 | 0.08 | 0.09 | 0.10 |
| retrieval.sql | 39 | 5.42 | 5.27 | 9.49 | 9.66 |
| validation | 39 | 4.77 | 2.58 | 18.05 | 25.26 |

Counters: {'requests': 39, 'failed': 0, 'retrieval_failures': 0, 'llm_calls': 39, 'llm_timeouts': 0, 'llm_errors': 0, 'validation_failures': 12, 'fallback_answers': 12}
Rates: {'failure_rate': 0.0, 'retrieval_failure_rate': 0.0, 'llm_timeout_rate': 0.0, 'validation_failure_rate': 0.3077}
Tokens: {'prompt': 53850, 'completion': 5885, 'avg_prompt_per_llm_call': 1380.8, 'avg_completion_per_llm_call': 150.9}
Models: {'qwen2.5:7b': 39}

## Context serialisation (LLM)

| format | avg prompt tokens | generation p50 | p95 | validation failures |
|---|---|---|---|---|
| json | 1834.5 | 6946 | 15829 | 6 |
| compact | 1294.3 | 4743 | 12287 | 4 |

## Per question (end-to-end ms)

| question | p50 | p95 |
|---|---|---|
| What is the average rent in HSR Layout? | 2053.0 | 2053.6 |
| Compare HSR Layout and Koramangala. | 12383.3 | 12418.5 |
| Which Bangalore locality is suitable for someone with a limited rental budget? | 3246.2 | 3255.9 |
| I work in Whitefield, suggest areas under 25k for a family | 2921.3 | 2941.5 |
| Which localities have better metro accessibility? | 7993.0 | 7997.7 |
| Why is HSR Layout ranked higher than Koramangala? | 5574.4 | 5588.2 |
| cheapest localities | 2010.2 | 2281.6 |
| How is the final score calculated? | 3290.5 | 3327.4 |
| Explain the strengths and weaknesses of Btm Layout | 12597.0 | 12616.2 |
| Compare Indiranagar, Bellandur and Hebbal | 16556.9 | 16707.1 |
| [follow-up] Compare HSR Layout and Koramangala. | 12399.9 | 12413.9 |
| [follow-up] What about their metro accessibility? | 4755.4 | 4789.7 |
| [follow-up] Which one is better for a person with a limited budget? | 6370.6 | 7092.2 |
