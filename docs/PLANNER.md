# NivBot query planner (Phase D) and workplace landmarks

Status: implemented locally on 2026-12-16. The planner is **off by default**. It was built against a mocked
provider and later evaluated once with a real Groq free-tier key (§6b).

## 1. What it is, and what it is not

NivBot normally understands a question with deterministic rules: regular expressions, a locality gazetteer and
conversation-state rules. For hard wording (soft negation, workplaces, paraphrased methodology questions,
references), an optional LLM step can **interpret** the question into a structured `QueryPlan`.

The LLM never:
* writes SQL, calls tools, produces scores or rankings, or writes the answer;
* overrides a number that the regex extractors found;
* introduces a locality, workplace or phrase that is not in the user's own text;
* changes the recommendation formula or the order the engine returns.

Every failure returns the existing deterministic answer, with an explicit fallback reason.

## 2. Local setup

The prerequisites are unchanged from the README ("Running locally"): PostGIS in Docker, a Python 3.12 venv, the
local database built with `db/build_local.py`, and Node for the frontend.

```bash
cp .env.example .env            # .env is git-ignored; fill in DATABASE_URL
pip install -r requirements.txt -r requirements-dev.txt
uvicorn backend.app.main:app --reload --port 8000
cd frontend/nivaas-frontend && npm install && npm run dev
```

With the defaults (`LLM_PROVIDER=none`, `NIVBOT_PLANNER_MODE=off`), no external request is ever made.

### Enabling the planner (your own key)

1. Create a Groq account on the **free plan**. Do not add billing. Optionally, turn on Zero Data Retention under
   Data Controls.
2. Create an API key and put it **only** in the local `.env`:
   ```
   GROQ_API_KEY=...
   NIVBOT_PLANNER_MODE=shadow     # start in shadow: called and traced, answers unchanged
   ```
   Never put the key in `frontend/`, in a `VITE_*` variable, in Git, or in Render/Vercel settings without a
   separate decision.
3. Read your key's real limits. This sends one minimal request and prints only the provider's rate-limit headers:
   ```bash
   python -m backend.app.rag.planner --check-limits
   ```
   While the API runs, `GET /nivbot/metrics` → `planner` shows calls today, the circuit state and the last
   rate-limit headers.
4. Evaluate on dev_v3, then switch to `assist` if the results justify it:
   ```bash
   python -m eval.run_holdout --dataset dev_v3 --planner-mode shadow --tag groq_shadow
   python -m eval.run_holdout --dataset dev_v3 --planner-mode assist --tag groq_assist
   ```
   A dev_v3 run makes at most about 15 planner calls (see §5).

## 3. Provider configuration

| setting | default | meaning |
|---|---|---|
| `NIVBOT_PLANNER_MODE` | `off` | `off` \| `shadow` \| `assist`; unknown values mean `off` |
| `GROQ_API_KEY` | empty | without it, no request is ever made (`planner_not_configured`) |
| `PLANNER_BASE_URL` | `https://api.groq.com/openai/v1` | OpenAI-compatible endpoint |
| `PLANNER_MODEL` | `openai/gpt-oss-20b` | any Groq model with strict structured output |
| `PLANNER_RESPONSE_FORMAT` | `json_schema` | strict schema; `json_object` for models without it |
| `PLANNER_TIMEOUT_SECONDS` / `PLANNER_CONNECT_TIMEOUT_SECONDS` | 6 / 3 | per request |
| `PLANNER_MAX_RETRIES` | 1 | only on timeout, 429, 5xx or connection failure |
| `PLANNER_BREAKER_FAILURES` / `PLANNER_BREAKER_COOLDOWN_SECONDS` | 3 / 60 | consecutive failures that open the circuit, and for how long |
| `PLANNER_MAX_CALLS_PER_DAY` | 50 | this app's own cap per UTC day, counting attempts |
| `PLANNER_MAX_TOKENS` | 400 | completion cap (for gpt-oss this includes hidden reasoning tokens) |
| `PLANNER_REASONING_EFFORT` | `low` | sent as `reasoning_effort` for reasoning models; empty = not sent |

No request limit is assumed. On top of its own daily cap, the planner reads Groq's `x-ratelimit-*` headers on every
response. When the provider reports 0 remaining requests, the planner stops until the reported reset. A 429 with
`Retry-After` over 2 s blocks for that long, with no retry.

## 4. Architecture

```
question → sanitize + injection check ─┐ (injection: planner skipped)
         → QueryParser.extract()        (regex + gazetteer, always runs)
         → [planner]  off: skipped
                      gate on a deterministic preview ── confident → skipped (no call)
                      LLM → JSON → Pydantic QueryPlan (extra=forbid, all fields required)
                          → merge_plan(): ground and resolve each field into ParsedQuery
                      any failure → ParsedQuery unchanged + fallback reason
                      shadow: merged into a copy, traced only
         → resolve_context()            (Phase C conversation-state rules, unchanged and authoritative)
         → classify()                   (deterministic; LLM intent only if this gives unknown/out_of_scope)
         → retrieval / engine / evidence / composer / validator   (unchanged)
```

Files: `backend/app/rag/query_plan.py` (schema, grounding, merge, intent rule), `backend/app/rag/planner.py`
(gate, prompt, retry, breaker, budget, provider limits), `OpenAICompatibleClient` in `backend/app/rag/llm.py`, and
one step in `backend/app/rag/pipeline.py` (`_plan`).

**Authority rules (`merge_plan`)**
* *Numbers*: if the regex found a budget or BHK, it is kept, and a different LLM value is logged as a disagreement.
  If the regex found nothing, an LLM value is accepted only when that amount literally appears in the text (same
  unit rules: "23k", "nineteen thousand"). Otherwise it is dropped (`ungrounded_number`).
* *Entities*: each locality, exclusion or inclusion string must appear in the text and resolve through the existing
  gazetteer. An excluded locality can never become the subject. Workplaces go through `resolve_work_cluster`
  (including the landmark table). If they do not resolve, they are recorded as "work area not applied", as the
  deterministic parser does.
* *Lifestyle and priority*: an enum value plus the user's own words for it, which must appear in the text. A stated
  unmapped lifestyle ("bachelors") is never replaced.
* *References* ("the second one", "the top two") resolve against the validated client state. An out-of-range
  position becomes a clarification question.
* *Intent*: the deterministic classifier runs on the merged query. The LLM intent is used only if that result is
  `unknown`/`out_of_scope`, the question is not off-topic or injected, and the intent's precondition holds (for
  example, a comparison needs two resolved localities).

**Gate (when a call is made).** Skipped for injection, greetings, help and off-topic questions, and for confident
parses. Called for an uncertain intent, an unresolved phrase, negation wording, a reference with no locality,
workplace wording with no resolved work area, numbers the regex could not read, or several clauses.

**Fallback reasons** (`ChatOutput.fallback_reason` in assist, trace only in shadow): `planner_not_configured`,
`planner_timeout`, `planner_rate_limited`, `planner_unavailable`, `planner_http`, `planner_empty`,
`planner_invalid_json`, `planner_schema_invalid`, `planner_budget_exhausted`, `planner_circuit_open`,
`planner_skipped_injection`. The frontend shows no note for these, because the answer shown *is* the deterministic
answer.

**Privacy.** The prompt contains the question (capped at 500 characters; emails, phone numbers and URLs redacted)
and, for follow-ups, only the public locality names of the last list shown. Budget, lifestyle, workplace and BHK
from earlier turns are never sent. The key is sent only in the `Authorization` header. Errors carry a kind and a
status code, never a response body. The key is not in the frontend bundle (checked on the production build).

**Observability.** There is a `query_planning` trace span (gate, attempts, latency, tokens, accepted, dropped and
disagreeing fields, intent override). Langfuse exports it as a generation when a call was made, and
`/nivbot/metrics` → `planner` reports status. The public chat response schema is unchanged.

## 5. Workplace landmarks (decision A)

`backend/app/services/landmarks.py` maps a curated set of workplaces to an **existing** work-area group. It is used
by `resolve_work_cluster` (and therefore by the engine, NivBot and `/recommend`) and by the parser. Rule: the
nearest cluster member is within 3 km **and** the next cluster is at least 2× farther
(`eval/landmark_evidence.py`).

| landmark | OSM stops | group | active |
|---|---|---|---|
| Manyata Tech Park | 4 | hebbal | yes |
| ITPL (long names; "ITPL" itself was already a cluster member) | 5 | whitefield | yes |
| GR Tech Park | 2 (44 m apart, probably both sides of one road: the weakest active entry) | whitefield | yes |
| Wipro Electronic City | 6 | electronic_city | yes |
| Embassy Golf Links | 3 | koramangala | yes |
| Prestige Technostar, Bagmane Rio, Infosys Electronic City | 1 each | — | **no** (single stop) |

Bare company names (Wipro, Bagmane, Infosys, Embassy, Prestige) and unmapped parks (Ecospace, "Bagmane Tech Park")
stay "not applied". To reverse, set `LANDMARKS_ENABLED = False`, or `active=False` per entry. An integration test
re-runs the evidence rule against the local database to catch data drift.

## 6. Test report (2026-12-16, local)

| check | result |
|---|---|
| Backend tests (`pytest`) | **560 passed** at Phase D; **603 passed** after Stage 2–5 (baseline before Phase D: 449) |
| New tests | 55 planner unit tests, 13 planner integration tests, 43 landmark tests (41 unit, 2 integration) |
| Frontend tests (`vitest`) | 44 passed (unchanged) |
| Typecheck (`tsc -b`) | clean |
| Production build (`npm run build`) | built; bundle scanned: no key, Groq URL or planner settings |
| Smoke (uvicorn + `vite preview`) | `/health`, `/localities`, `/recommend` (work "Manyata Tech Park"), `/nivbot/chat` (recommendation, comparison, injection), `/nivbot/metrics`, frontend index and bundle: all 200; answers grounded; no `planner` field in the chat response |

The planner tests cover malformed JSON, a fenced reply, a non-object reply, missing fields, extra fields
(including an `sql` field), bad enums, out-of-range values, invented and unknown localities, soft negation and
exclusions, exclusions persisting over three turns, regex-versus-LLM numbers, ungrounded numbers, BHK clearing,
lifestyle grounding, landmark and unknown workplaces, ignored attributes, ordinal and out-of-range references,
paging, intent-override limits, the gate, prompt privacy, timeout with one retry, 429 with short and long
`Retry-After`, a provider reporting 0 remaining, 5xx and 4xx errors, connection-refused outage, the circuit breaker
opening and closing, the daily budget and its reset, no key meaning no request, the key never appearing in logs,
errors or repr, `off` being identical to no planner, `shadow` never changing an answer, and `assist` keeping the
engine's exact order.

### Evaluation

| run | file (`eval/results/`) | turns with full marks | grounded / unsupported claims |
|---|---|---|---|
| dev_v3, deterministic (planner off) | `holdout_none_dev_v3_off_baseline_20261215T201454Z` | 0.611 | 1.000 / 0 |
| dev_v3, assist, **no key** (gating only) | `holdout_none_planner-assist_dev_v3_gating_nokey_20261215T202309Z` | 0.611 (unchanged: every call fell back) | 1.000 / 0 |
| holdout_v2, final checkpoint (default config) | `holdout_none_phaseD_final_checkpoint_20261215T202815Z` | 0.797 (Phase C: 0.804) | 1.000 / 0 |

* **dev_v3** (`eval/datasets/dev_v3.jsonl`, 25 cases / 36 turns, sha256 `1fa5fb25…`, built by
  `eval/build_dev_v3.py`) was written and frozen before any planner code. It uses new phrasings per failure category,
  with engine orders and counts computed from the database.
* **Gate on dev_v3**: 41.7 % of turns would call the planner (15 of 36). 13 of the 14 failing turns are gated in.
  The miss is "What goes into the overall NIVAAS number for a locality?". The deterministic parse confidently
  classifies it as a recommendation, and by design the LLM cannot override a confident intent.
* **Planner accuracy with a real model has not been measured** (no key). The numbers above show only that the
  pipeline degrades safely.
* **holdout_v2** was run once, after verifying its hash. Content sha256 `ffcf3f38…` equals the manifest and the
  Phase C run; the file on disk uses CRLF line endings, which the harness normalises. The only change from Phase C
  is `landmark-03` ("Somewhere near Embassy Golf Links…"). That expectation was frozen before decision A and
  encodes "not applied". Under the approved evidence rule, Embassy Golf Links now selects the Koramangala group. It
  is a deliberate behaviour change, not a parser defect, and the frozen set was not edited.

## 6b. Real Groq evaluation (Stage 2–5, 2026-12-16, local)

Provider: Groq free tier, `https://api.groq.com/openai/v1`, model `openai/gpt-oss-20b` (active, strict
`json_schema`), `reasoning_effort=low`. Limits read from the key's own headers: **100 requests/day** and
**8,000 tokens/minute**. About 1,250 prompt and 240 completion tokens per call, so roughly 4 calls a minute. The
eval harness waits for the token window before each call (`--planner-min-tokens`), outside the measured latency.
The app itself never waits: on a 429 it falls back.

| run | file (`eval/results/`) | turns with full marks | planner calls | valid plans | latency mean / p95 |
|---|---|---|---|---|---|
| dev_v3 off (before Stage 3) | `holdout_none_dev_v3_off_stage2_20261215T211153Z` | 0.611 | – | – | – |
| dev_v3 shadow (before Stage 3) | `holdout_none_planner-shadow_dev_v3_real_groq_20261215T224252Z` | 0.611 (answers unchanged) | 15 | 14 (1 HTTP 400) | latency includes pacing; p50 812 ms |
| dev_v3 off (after Stage 3) | `holdout_none_dev_v3_off_final_20261215T225129Z` | 1.000 | – | – | – |
| dev_v3 assist (after Stage 3) | `holdout_none_planner-assist_dev_v3_real_groq_20261215T224829Z` | 1.000 | 13 | 13 | 786 / 1,046 ms |
| **holdout_v2 off** (checkpoint) | `holdout_none_stage5_final_checkpoint_20261215T225148Z` | **0.804** (119/148) | – | – | – |
| **holdout_v2 assist** (checkpoint) | `holdout_none_planner-assist_stage5_final_checkpoint_real_groq_20261215T225431Z` | **0.831** (123/148) | 32 | 30 | 579 / 1,119 ms |

Grounded 1.000, faithfulness 1.000 and unsupported claims 0 in every run.

* **dev_v3 is the tuning set.** Stage 3 rules were written against its failures, using general phrasings and
  tests with wording not taken from it. Its 1.000 is fitted. On holdout_v2 the deterministic gain is +1 turn
  (Phase D 118 → 119), so most of the dev_v3 improvement did **not** transfer.
* **Assist versus off on holdout_v2: +4 turns net.** Gained: `fact-04` (attributes), `negation-attr-01`
  (ignore_attributes), `exclude-05` (excluded), `score-ctx-01` turns 1–2 (ordinal reference). Lost: `bhk-06` turn 1
  ("make it a 1BHK"): the model set `more_results=true`, and the turn paged instead of re-ranking. It is known
  from the holdout and deliberately **not** fixed (no tuning on holdout_v2). Fix candidate: accept
  `more_results` only with a paging cue in the text, verified on new dev cases.
* **Holdout assist coverage:** 1 provider 429 at turn 123 (daily/minute quota with a long Retry-After). The 6
  later gated turns were refused locally and fell back deterministically. 1 plan failed schema validation
  (`clarification_reason`). Rejected model output: `clear_bhk` without size words ×9, localities not in the
  text ×4, an unknown locality ×1, a failed intent precondition ×1, an unmapped lifestyle ×1.
* Total real inference requests in this evaluation: 76 (1 limit check, 15 in a shadow run whose report crashed
  and was re-run, 15 shadow, 13 dev_v3 assist, 32 holdout assist).

Fixes from real-provider runs: `backend/.env` was never loaded (config now reads root `.env`, then
`backend/.env`); gpt-oss reasoning tokens counted against the 400-token cap (`PLANNER_REASONING_EFFORT`);
a plan could drop a stored BHK without the user mentioning size (now `clear_bhk:not_in_text`); 4xx errors keep only
the provider's machine code (for example `json_validate_failed`), never the body; tests force an empty key so the
suite cannot spend quota.

Stage 3 deterministic fixes: exclusions stated after the name or as phrases ("X is a no-go", "keep X off the
list", "anywhere but X", "rather not live in X"); negated spending ceilings ("can't spend over 26k"); workplace
cues ("based at", "my college is near", "my workplace is X", where an unknown X is reported "not applied");
"any size is fine" keeps the other constraints; methodology cues (bonus, threshold, minimum listings, part of the
match, overall number); "is there X in L" for a topic without data says so instead of giving a general
profile. Pre-existing 500s in `/properties/search` and `/properties/recommendations` (untyped NULL parameters)
are fixed with casts. The recommendation formula and the landmark table are unchanged.

## 7. Release hardening (2026-12-16, local; no provider calls)

No real Groq request was made in this stage; all planner tests use mocked providers. holdout_v2 was not run
again and was not consulted for any fix.

* **BHK edits never page.** A turn that sets a different BHK or clears a stored one re-runs the same search from
  #1 (`resolve_context`, `bhk_changed`), keeping budget, work area, exclusions and priority. `merge_plan` also
  drops a plan's `more_results` when the same turn changes the size and the text has no paging cue
  (`more_results:constraint_change` in the trace). This is the general defect behind holdout `bhk-06`; it was
  reproduced and tested with new wording ("swap to a single bedroom", "the size isn't important",
  "Show me other options, but as a 2 bedroom flat", "Any BHK is fine actually"), not with the holdout turn.
* **Exact-match plan cache.** Validated plans are cached for `PLANNER_CACHE_TTL_SECONDS` (default 1 h, 256
  entries). The key hashes the endpoint, model, response format, reasoning effort, system prompt, schema and
  the exact user prompt (redacted question plus the public context names), so any change of prompt, schema,
  model or context misses. Failures are never cached; a cached plan is still re-validated by `merge_plan`
  against the current state; a hit spends no quota. `/nivbot/metrics` → `planner.cache` reports hits and misses.
  Semantic caching was not added: two similarly worded questions can differ in budget, BHK, exclusions or
  state, and a recommendation must come from the engine on current data.
* **Untrusted state.** `trusted_state` now re-resolves `ranked` and `localities`; before, a crafted client
  state could place arbitrary text in the planner prompt as `last_list_shown`.
* **PII.** Redaction moved to `security.redact_pii`, now also masks Aadhaar/PAN-shaped ids and "my name is …",
  and is applied to the answer-rephrasing prompt (it was planner-only).

## 8. What remains

* Planner accuracy on unseen phrasings with the real model is only known from the one holdout_v2 checkpoint
  (assist 123/148 vs off 119/148). The BHK fix above has not been measured against a real model.
* The free tier (100 requests/day) cannot cover a full holdout assist run plus dev runs in one day.
* Bare company names get "not applied", not a clarification question.
* Nothing is deployed. Production configuration is unchanged.
