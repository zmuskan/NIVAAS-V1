# Phase D: LLM provider audit (2026-12-15)

Read from official pages on 2026-12-15. Pricing and limits change; re-check before enabling anything.

## 1. What exists in the code today

| item | file | state |
|---|---|---|
| Provider switch | `backend/app/config.py` `LLM_PROVIDER` = `none` (default) \| `ollama` \| `gemini` \| `auto` | Works. Unknown values and gemini without a key resolve to `none`, so a misconfiguration never makes an outbound call. |
| Clients | `backend/app/rag/llm.py` `OllamaClient`, `GeminiClient` | Plain `httpx`, no vendor SDKs. Typed `LLMError(kind=timeout\|http\|unavailable\|empty)`. Gemini key sent in a header, error bodies not logged. JSON-schema output supported on both. |
| Limits | `LLM_TIMEOUT_SECONDS=25`, `LLM_MAX_OUTPUT_TOKENS=350`, `LLM_TEMPERATURE=0.1` | No retry, no backoff, no circuit breaker, no daily call budget, no 429 handling (a 429 is an `http` error → deterministic fallback). |
| What the LLM is used for | `pipeline.py` generation step | **Only rewording** the deterministic answer from retrieved evidence, then `validate_answer` checks it. The LLM is **not** used to understand the question. |
| Observability | `backend/app/rag/langfuse.py` | Exports the existing trace (spans + one `generation-create` with model, prompt version, tokens). Off unless all three Langfuse settings are set; failures never affect a request. |

Gap for Phase D: no OpenAI-compatible client, no query-planning call, no planner-specific limits.

## 2. Providers checked

### Hugging Face Inference Providers: **not free**

* Free accounts: monthly credits **"None"**; "Free users can use Inference Providers by purchasing credits, or by upgrading to PRO." PRO is $9/month with $2 of monthly credits. (huggingface.co/docs/inference-providers/pricing, huggingface.co/pricing)
* Billing is pass-through of provider rates. A spending limit is documented only for Team/Enterprise organisations, **not personal accounts**.
* OpenAI-compatible router `https://router.huggingface.co/v1/chat/completions`; tool calling mentioned; JSON-schema support is per model/provider and not documented on these pages.
* Data: HF "does not store the request body or response"; logs up to 30 days without user data. Third-party providers' own policies apply and are not stated on HF's pages.
* **Conclusion: cannot be used under the free-tier-only rule.** Using it needs a credit purchase or PRO, which is your decision.

### Groq: **free plan, best fit**

* Free plan exists. The rate-limit table captured (plan column not unambiguous in the fetched text) lists `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` at **10 requests/min, 100 requests/day, 8K tokens/min, 200K tokens/day**. Exact limits for our key must be confirmed from the console and response headers once a key exists. (console.groq.com/docs/rate-limits)
* Data: "By default, Groq does not retain customer data for inference requests"; abuse/reliability logs up to 30 days; Zero Data Retention can be switched on in Data Controls. Training use is not stated on that page. (console.groq.com/docs/your-data)
* OpenAI-compatible: `https://api.groq.com/openai/v1/chat/completions`. **Strict JSON-schema output with constrained decoding** on gpt-oss-20b / gpt-oss-120b / qwen3.8-27b; "tool use [is] not currently supported with Structured Outputs" (we do not need tool calling for a query plan). (console.groq.com/docs/structured-outputs)
* Risk: **100 requests/day** is the binding limit. One holdout run is 148 turns, so an evaluation run must be split across days or use the planner only when needed (see design).

### Google Gemini API (already integrated): **free, but free-tier data is used by Google**

* `gemini-2.5-flash-lite` is listed "Free of charge" in the free column. Free-tier per-model limits are only shown in AI Studio, not on the docs page. Paid use requires an active billing account on the Cloud project.
* Unpaid-tier terms: "Google uses the content you submit … to provide, improve, and develop Google products"; "human reviewers may read, annotate, and process your API input and output"; "Do not submit sensitive, confidential, or personal information to the Unpaid Services." Paid tier does not use prompts to improve products. (aistudio.google.com/docs/terms, effective 2026-03-23)
* NivBot questions contain budgets and workplaces typed by visitors. Sending them to a service whose terms allow human review is a **data-handling decision for you**, not an engineering default. Acceptable for offline evaluation on our own synthetic questions; questionable for live visitor traffic.

### Cerebras: **no free tier**

$5 trial credit expiring after 30 days, needs a verified payment method. (cerebras.ai/pricing)

### Ollama Cloud: **paid per token, no structured output**

"$0" plan is pay-as-you-go per token; "Cloud models currently do not support structured outputs." No training on prompts. (ollama.com/pricing, docs.ollama.com/cloud). Unsuitable for a schema-validated planner.

## 3. Recommendation

1. **Primary candidate: Groq free plan**, via one new generic OpenAI-compatible client (also usable later for the HF router or any other compatible host, so no provider lock-in). Candidate models to compare on the dev set: `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b` (all strict-schema capable).
2. **Gemini free tier for offline evaluation only** (our own dev questions, never visitor traffic), unless you accept its data terms for live use.
3. Hugging Face only if you approve a credit purchase or PRO.

What I need from you to proceed (I cannot and will not do these):
* Create a Groq account and an API key, and put it in your **local** `.env` as `LLM_API_KEY` (never committed, never in Render). Turn on Zero Data Retention in its Data Controls if you want it.
* Confirm whether Gemini's free tier is acceptable for offline evaluation on synthetic questions.
