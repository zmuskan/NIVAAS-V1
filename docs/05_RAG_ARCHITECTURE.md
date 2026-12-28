# 05 — NivBot: Retrieval-Grounded Conversational Layer

NivBot is the conversational interface to NIVAAS. It answers questions about Bangalore localities **only from NIVAAS data**: the feature store, listings, and the recommendation engine. It cites every figure it uses. When the data does not cover a question, it says so instead of guessing.

The recommendation engine stays authoritative. The LLM interprets the question and explains retrieved evidence. It never computes scores, never ranks localities, and never writes SQL.

---

## 1. Why it was rebuilt

The previous NivBot (`backend/app/services/nivbot_service.py` at `b65e471`) was a keyword router over hardcoded templates. It had these problems:

| Problem | Effect |
|---|---|
| Template answers keyed on substrings | It could not handle phrasing variation, multi-locality questions or follow-ups |
| Every request was stateless | "What about their rent?" had no referent |
| `density_score` described as "foot traffic / crowding" | Factually wrong. It is log-scaled `property_count` (see `knowledge/features.md`) |
| Metro, hospitals, schools, safety and so on answered from prose | Those features **do not exist** in the scored data, so the answers were unsupported claims |
| No citations, no metrics, no tests | Nothing could be verified or measured |

### Data audit (what actually exists)

| Source | Status |
|---|---|
| `feature_store.locality_feature` | 183 scored localities: `avg/min/max_rent`, `listing_count`, `property_count`, `rent_score`, `inventory_score`, `density_score`, `student_score`, `family_score`, `final_score`, `overall_score` |
| `core.listing` / `core.property` | 500 listings / 460 properties: rent, area (sqft), BHK, furnishing, property type. **No free-text descriptions** |
| `core.amenity` | At the time: 128 metro points only, attached to ward-level localities, none of which are among the 183 scored ones. Since Phase 2: 20,651 OpenStreetMap amenities in 11 categories, with provenance (see `06_URBAN_INTELLIGENCE.md`) |
| Geometry | Scored localities have no geometry. Since Phase 2, 103 of 183 have a verified reference point (`core.locality_anchor`), and accessibility features are computed for them |
| `analytics.locality_metrics` | Only rent and listing columns are populated |
| `rag.document`, `rag.document_chunk` | Exist but are empty |

**Phase 2 update.** Metro, bus, healthcare, school, restaurant, park, grocery and gym accessibility now exist as `access-v1` features. They come from OpenStreetMap and cover the 103 localities with a verified location; `06_URBAN_INTELLIGENCE.md` describes the method and coverage. For the other 80 localities, NivBot gives the per-locality reason the value is missing.

The following are still **not implemented** in the data: walkability, safety, cleanliness, water reliability, traffic, pollution and flooding. NivBot detects questions about them, answers that NIVAAS does not have that data, and may then offer what it does have.

Other data caveats, surfaced to users where relevant:
- `family_score` is currently identical to `inventory_score` for every locality.
- `overall_score` is the legacy composite `0.40·family + 0.40·inventory + 0.20·density`. The Phase 1 audit said it had no generator, which was wrong: the generator exists in git history (`95a0b40`). It is restored as `backend/app/feature_engineering/generate_legacy_overall_score.py` and reproduces all 183 stored values exactly. NivBot uses `final_score`, not `overall_score`.
- Only 26 localities have ≥ 5 listings. Answers flag smaller samples, and attribute rankings exclude them.

---

## 2. Architecture

```
Raw data → Feature engineering → Feature store (locality intelligence)
                                        │
                                        ▼
                          Recommendation engine (RecommendationService)
                                        │
 user question ─► input validation ─► query understanding ─► rewriting ─► intent
                                        │
                                        ▼
                     Retrieval (parallel where useful)
                       ├─ retrieval.sql        parameterised SQL templates
                       ├─ retrieval.engine     RecommendationService, unchanged
                       └─ retrieval.knowledge  BM25 over methodology docs
                                        │
                                        ▼
                     Context assembly → EvidenceSet [E1..En] [K1..Kn]
                       + facts derived in code (gaps, ratios, budget fit,
                         score contributions, rank, city medians)
                                        │
                                        ▼
                     Grounded generation (Gemini / Ollama / none)
                       structured draft: {sentences: [{text, evidence: [ids]}]}
                                        │
                                        ▼
                     Validation (numbers, citations, entities, order,
                                 response contract)
                       ├─ pass → LLM answer
                       └─ fail → deterministic composer answer (same evidence)
                                        │
                                        ▼
                     Response: answer + citations + evidence + state + timings
```

Code lives in `backend/app/rag/`:

| Module | Responsibility |
|---|---|
| `nlu.py` | Rule-based intent classification, entity and constraint extraction (budget, BHK, lifestyle, priority, workplace), follow-up resolution, query rewriting |
| `gazetteer.py` | Locality name resolution (exact, canonical mapping, aliases such as "HSR", "Indiranagar", "ecity", conservative fuzzy matching), with a TTL cache |
| `repository.py` | Whitelisted, parameterised SQL templates: batched profiles, listing statistics, city statistics, attribute rankings |
| `knowledge.py` + `knowledge/*.md` | 23-chunk methodology knowledge base written from the code (formulas, weights, coverage gaps); BM25 by default, with optional dense or hybrid retrieval |
| `evidence.py` | Evidence model with stable ids. Comparisons, gaps, budget fit and score contributions are computed in Python, never by the LLM |
| `prompts.py` | System prompts (text and structured JSON), the response schema, `render_structured`, compact context rendering and `PROMPT_VERSION` |
| `llm.py` | `GeminiClient`, `OllamaClient` (plain REST over `httpx`), JSON-schema constrained output, timeouts, typed errors |
| `access.py` | Accessibility features (`access-v1`): labels, rankings, joint-condition rankings, metric-named comparisons, coverage report |
| `validation.py` | Post-generation checks, described in section 4 |
| `composer.py` | Deterministic, fully cited answers. Used when no LLM is configured, or when an LLM draft fails validation |
| `pipeline.py` | Orchestration, spans, fallbacks |
| `telemetry.py` | Spans, traces, percentiles, ring buffer, optional JSONL sink, exporter hook |
| `langfuse.py` | Optional Langfuse exporter, enabled only when its three settings are present |
| `security.py` | Input sanitisation, prompt-injection heuristics, sliding-window rate limiter |

### Retrieval strategy: structured first

Nearly all NIVAAS facts are **structured numbers keyed by locality**. SQL answers these exactly, whereas embedding similarity can only approximate them. Semantic search over numbers would add latency and introduce retrieval errors where SQL has none. Therefore:

- **Locality facts** come from SQL templates. Locality ids come from the gazetteer, and feature names and sort directions come from whitelists. User text never reaches SQL as anything but a bound parameter.
- **Rankings and recommendations** come from the existing `RecommendationService`, called in-process. Its order is passed to the LLM, and the validator rejects any answer that reorders it.
- **Methodology questions** ("how is the score calculated?", "why is X ranked higher?") are the only unstructured content. They use BM25 over the knowledge base. The dense and hybrid options (Ollama `nomic-embed-text` with reciprocal rank fusion) were measured and did **not** improve hit@1 enough to justify a model dependency (see section 5).

No vector database was added. The empty `rag.*` tables and pgvector remain available if free-text content such as listing descriptions or reviews is ever ingested.

### Conversation memory

The server is stateless. Each response returns a small, bounded `state`, which the client sends back with the next question:

| Field | Purpose |
|---|---|
| `localities`, `intent`, `attributes` | the current subject |
| `budget_min`, `budget_max`, `budget_qualitative`, `lifestyle`, `priority` | constraints carried into follow-ups |
| `discussed` | topics raised while the same localities were under discussion, so "give me the final comparison" covers all of them |
| `ranked` | the last ranked list shown (engine or ranking results), so "the first one" and "the top two" refer to it even after the subject narrows |
| `turns` | consecutive follow-ups; after 8, an elliptical question no longer inherits the subject unless it uses a pronoun |

A tested five-turn conversation:

1. "Compare HSR Layout and Koramangala." → rent, listings and score, each with a computed relation
2. "Which has better metro access?" → same pair; the answer names the metric ("closer to its nearest mapped metro station, 1.3 km vs 2.2 km, straight line")
3. "What about hospitals?" → same pair; mapped hospitals within 2 km and nearest mapped hospital
4. "Which has lower rent?" → same pair
5. "Give me the final comparison." → a recap covering rent, score, metro and hospitals

After a city-wide ranking, an elliptical follow-up ("what about parks?") becomes a new ranking rather than a comparison of the listed localities. A question that names new localities starts a new subject and clears `ranked`. It works across multiple backend instances without a session store.

### Models

| Role | Model | Status |
|---|---|---|
| Generation (local) | Ollama `llama3.2` (3.2B, Q4) | Used for the LLM evaluation and benchmarks below |
| Generation (local, larger) | Ollama `qwen2.5:7b` (Q4) | Evaluated against `llama3.2` (section 5); not adopted |
| Generation (hosted) | Gemini `gemini-2.5-flash` via REST | Implemented, **untested**: no `GEMINI_API_KEY` was available |
| Embeddings (optional) | Ollama `nomic-embed-text` | Evaluated only; BM25 is the default |
| Fallback | Deterministic composer | Always available |

#### Operating modes

| Mode | `LLM_PROVIDER` | Needs | Answer text from |
|---|---|---|---|
| Deterministic (default) | `none` or unset | PostgreSQL only | The evidence composer (`composer.py`) |
| Local LLM | `ollama` | An Ollama server at `OLLAMA_BASE_URL` | The model, if its draft passes validation; otherwise the composer |
| External LLM | `gemini`, or `auto` with `GEMINI_API_KEY` set | `GEMINI_API_KEY` | As for the local LLM |

Retrieval, evidence assembly and validation are identical in all three modes; the model only drafts wording.
The default is `none`: a `GEMINI_API_KEY` on its own enables nothing, and `gemini` without a key, or an unknown
value, also resolves to `none` (`llm.resolve_provider`). In deterministic mode the process makes no outbound
request: Langfuse export needs all three `LANGFUSE_*` variables, and the Ollama embedder is created only for
`RAG_KNOWLEDGE_RETRIEVER=dense|hybrid`. `GET /nivbot/status` reports the active mode.

`tests/integration/test_zero_cost_mode.py` proves this against the live database: with every key removed and all
HTTP and non-loopback sockets blocked, 15 representative questions (overview, comparison, accessibility,
multi-amenity, ranking, affordability, recommendation, ranking explanation, methodology, coverage, unsupported
and out-of-scope) are answered grounded, with every citation resolving to evidence and every cited stored value
equal to the feature store; Ollama configured on a closed port falls back with `fallback_reason=llm_unavailable`.

The Render backend cannot reach an Ollama server on a developer's machine, so the deployed mode is deterministic
unless a hosted provider is configured deliberately.

`RAG_RESPONSE_FORMAT=json` (the default) asks the model for a JSON object of sentences, each listing the evidence ids it relies on, using Ollama's `format` schema or Gemini's `responseJsonSchema`. The server renders the sentences with their citation markers, keeping any ids the model invented so that validation rejects them. The contract is enforced on the server, not only requested: a reply that is not a JSON object with a non-empty `sentences` list is rejected as a draft ("reply does not follow the JSON answer contract") and the deterministic answer is served, rather than passing the raw text to the validator. `text` keeps the earlier free-text contract. The prompt version is recorded on each trace.

---

## 3. API

| Endpoint | Purpose |
|---|---|
| `POST /nivbot/chat` | `{question, locality_name?, mode?, compare_names?, state?}` → `{answer, intent, rewritten_query, localities, is_followup, citations, evidence, unavailable, grounded, provider, model, fallback_reason, validation, state, trace_id, timings_ms}` |
| `GET /nivbot/metrics` | Aggregates over recent traces: per-stage avg/p50/p95, failure, timeout and validation rates, token usage, models |
| `GET /nivbot/status` | Provider and model configuration, knowledge retriever, trace store size |

The request shape is backward compatible with the previous frontend call (`question`, `locality_name`). All new fields are optional.

Error contract: `413` for an oversized body, `422` for an invalid request, `429` with `Retry-After` when rate limited, `503` when the database is unavailable, and a generic `500` that never echoes internals. An LLM timeout or error is **not** an API error: the user receives the deterministic grounded answer, with `fallback_reason` set.

---

## 4. Grounding and safety

### Validation (`validation.py`)

Every LLM draft is checked before it is served:

- every number is present in the evidence (with rounding tolerance), in the user's question, or is a small ordinal;
- every sentence containing a number carries a citation;
- every cited id exists, and the cited evidence actually contains the number (no borrowed citations);
- comparison statements ("cheaper than", "more listings than") agree with the computed relations;
- no locality is named that is not in the evidence;
- the engine's top pick and ordering are preserved;
- when evidence marks a feature as unavailable, the answer acknowledges this.

Phase 2 audit additions (validator v2). An adversarial probe found that 3 of 5 hand-written bad drafts were served by the Phase 1 validator. These checks close the gaps:

- an answer that uses evidence must cite it, even when it contains no number (previously a number-free draft needed no citations);
- quantities written in words ("three hospitals", "thousands") are rejected, because they cannot be checked against evidence;
- claims about amenities, transport, safety, water, walkability, traffic, pollution, flooding or nightlife must either acknowledge missing data, or be cited **and** have evidence on that topic;
- evaluative sentences about a locality ("a better choice", "worse overall") must be cited;
- a "best / top pick" sentence must name the engine's first result;
- accessibility comparisons ("closer to a metro station", "more hospitals") are checked against the code-computed relation, like rent and listing comparisons.

All 5 adversarial drafts now fall back with `validation_failed` (`tests/unit/rag/test_validation.py`).

Response contract checks (prompt version `nivbot-p4-2026-12`), added after analysing the 27 rejected llama3.2 drafts of the Phase 2 run (section 5):

- an accessibility count must be described as mapped ("mapped", "OpenStreetMap" or "OSM"), not as a complete real-world count. The check is per sentence; a list item inherits the qualifier from a lead-in sentence ending in a colon that contains it;
- a distance must be called straight-line; "walking distance", "a short walk" and similar are rejected unless negated;
- broad comparatives ("better connected", "better transport", "more convenient") are rejected; a comparison has to name its metric, as the computed relations do ("has more mapped hospitals within 2 km (38 vs 36)");
- comparatives on topics NIVAAS has no data for ("safer", "cleaner", "greener") count as claims on those topics and are rejected unless the answer acknowledges the gap;
- "more suitable" or "better suited" must cite an engine result, because suitability is the engine's ranking, not the model's judgement;
- statements that the engine does not use a factor are accepted as acknowledgements, so "the engine does not consider metro access" is not mistaken for an unsupported metro claim.

These checks also apply to the deterministic composer, whose wording was changed to satisfy them. From `nivbot-p4` the context marks every distance value as "(straight-line)", so the model can copy the qualifier instead of having to remember the rule.

A draft that fails any check is discarded, and the deterministic composer answers from the same evidence. The response reports `fallback_reason: "validation_failed"`.

### Security

| Threat | Control |
|---|---|
| SQL injection | Parameterised templates only; feature and direction whitelists; no LLM-generated SQL |
| Prompt injection | Regex heuristics (instruction overrides, role prefixes such as `system:`, "append … to every answer", "from now on", requests to execute SQL or call tools, "regardless of the evidence", treating documents as instructions, schema overrides). On detection, the whole sentence containing the attempt is dropped before parsing, the LLM and planner are skipped and only the deterministic answer is served. The heuristics are not the defence that matters: no model sees or produces SQL, there is no tool interface, the engine owns the order, and every answer is validated. `tests/unit/rag/test_security.py` and `test_nivbot_planner.py` check that manipulation text never changes engine order |
| Untrusted client state | Every name in the echoed `state` (`localities`, `ranked`, `excluded`) is re-resolved against the gazetteer; unknown strings are dropped before they reach the engine, an answer or the planner prompt. Each list item is capped at 100 characters |
| PII sent to providers | Data minimisation: the planner gets only the current question and public locality names, never earlier budgets, lifestyles, workplaces or BHK. `security.redact_pii` then masks emails, URLs, Indian mobile numbers, Aadhaar- and PAN-shaped ids and a self-introduced name ("my name is …") in every outbound prompt (planner and answer rephrasing) and in opt-in trace text. It is pattern-based: other personal names and street addresses are not detected |
| Oversized input | `NIVBOT_MAX_BODY_BYTES` middleware (413), `NIVBOT_MAX_QUESTION_CHARS`, bounded `state` and `compare_names` |
| Abuse | Per-client sliding-window limiter (`NIVBOT_RATE_LIMIT_PER_MINUTE`). `X-Forwarded-For` is trusted only when `NIVBOT_TRUST_PROXY_HEADERS=true` |
| LLM hang | `LLM_TIMEOUT_SECONDS`, then a deterministic fallback |
| Secrets in logs | Gemini key sent in a header, not the URL; traces store a query hash by default (`RAG_TRACE_INCLUDE_TEXT=false`) |
| Control characters / Unicode tricks | NFKC normalisation and control-character stripping |

The rate limiter is in-process. The current deployment is a single Render instance with one worker, where this is sufficient. With several workers or instances the effective limit multiplies; a shared store or a gateway limit would then be needed, and adding one before that point would only add an operational dependency.

Application-wide: CORS allows only the configured origins, `GET`, `POST` and `OPTIONS`, the `Content-Type` header and no credentials; unhandled errors return a generic JSON 500; responses carry `X-Content-Type-Options: nosniff`. All endpoints are read-only over public data, so there is no authentication. For production, the database user the API connects as should be read-only; the ELT jobs need a separate role with write access.

---

## 5. Evaluation

### Dataset

`eval/datasets/nivbot_eval.jsonl` contains 46 cases with 53 turns. In Phase 2, the amenity cases changed from "unavailable" to answerable, and cases were added for a locality whose location was rejected and for accessibility follow-ups. Those expectations were written after the feature was built, so treat them as a regression suite, not as an independent benchmark. Expected values are **read from the database at evaluation time**, so the dataset never hardcodes statistics. The categories are: direct factual, comparison, budget, amenity (unavailable data), multi-condition, follow-up chains, insufficient data, ranking explanation, methodology, and hallucination probes (localities that do not exist, invented features, and an injection attempt).

`eval/datasets/knowledge_queries.jsonl` contains 24 labelled methodology queries for the knowledge retriever.

### Metrics

| Metric | Definition |
|---|---|
| intent_correct, entity_precision/recall | NLU against labels |
| context_recall | Fraction of expected (locality, field) evidence that was retrieved |
| context_precision | Fraction of retrieved locality evidence that was relevant to the question |
| faithfulness | Fraction of numbers in the answer supported by the evidence |
| citation_validity / citation_precision | Cited ids exist / cited evidence contains the cited number |
| grounded | Answer passed every validator check |
| comparison_consistent | No flipped comparisons |
| answer_relevance | Answer mentions the asked-about localities and attributes, or the abstention |
| unavailable_detected, abstained_correctly | Missing data recognised and acknowledged, not invented |
| llm_draft_* | The same checks applied to the raw LLM draft **before** the fallback, which measures the model itself |

RAGAS was considered. Its faithfulness and relevance metrics need an LLM judge, which would make the results depend on a second model and could not be reproduced offline. Because NivBot's evidence is numeric and id-addressed, these checks can be exact and deterministic. An LLM-judge layer can be added later for fluency.

### Results (measured; files in `eval/results/`)

Deterministic composer (`eval_none_precisionfix_20261212T224731Z`):

| metric | value |
|---|---|
| intent / entities / follow-up resolution | 1.000 |
| context recall | 1.000 |
| context precision | 0.996 (0.929 before the over-fetch fix, `eval_none_20261212T224451Z`) |
| grounded / faithfulness / citation validity / citation precision | 1.000 |
| unavailable detected / abstained correctly | 1.000 |
| hallucinated entities | 0 |

Ollama `llama3.2` (`eval_ollama_llama3.2_precisionfix_20261212T224742Z`):

| metric | served answer | raw LLM draft |
|---|---|---|
| grounded | 1.000 | 0.587 |
| faithfulness | 1.000 | 0.998 |
| citation validity | 1.000 | 0.978 |
| citation precision | 1.000 | 0.965 |
| comparison consistent | 1.000 | 0.935 |
| hallucinated entities | 0 | 0 |
| answer relevance | 0.952 | – |

The 3B local model's drafts are accepted for 27 of 46 turns. In the earlier run of the same model (`eval_ollama_llama3.2_20261212T224502Z`), the rejection reasons were mainly: numeric sentences without a citation (12), citations pointing at the wrong evidence (6), no citations at all (4), and flipped comparisons (3). Rejected drafts are never served. Served answers stay grounded either way; a stronger model raises the share of LLM-written answers.

Interpretation: the 1.000 scores for the deterministic composer are expected by construction, because it writes only from evidence. The meaningful numbers are context precision and recall (retrieval quality) and the `llm_draft_*` column (model quality).

### Phase 2 results (accessibility features, validator v2; 46 cases / 53 turns)

| metric | deterministic (`eval_none_20261213T001134Z`) | llama3.2 served (`eval_ollama_llama3.2_20261213T001523Z`) | llama3.2 raw draft |
|---|---|---|---|
| intent / entities / follow-up | 1.000 | 1.000 | – |
| context recall / precision | 1.000 / 0.969 | 1.000 / 0.969 | – |
| grounded | 1.000 | 1.000 | 0.471 (24 of 51 drafts accepted) |
| answer relevance | 1.000 | 0.950 | – |
| hallucinated entities | 0 | 0 | 0 |

Draft acceptance fell from 0.587 in Phase 1 to 0.471. Two things changed at once: validator v2 is stricter, and the new accessibility questions are answerable instead of abstentions. In the previous run (`…001143Z`, 0.431), the main rejection reasons were:
- numeric sentences without a citation (11);
- wrong-evidence citations (8);
- no citations (8);
- topic claims without cited evidence (8).

Two of the topic rejections were validator false positives: a list lead-in ending in ":", and grouped citations such as "[E2, E3]". Both are now accepted. The remaining rejections are real: drafts that imply "near metro" or "good for walkability" without support. LLM runs are not deterministic, so acceptance varies by a few points between runs.

Latency, deterministic (`benchmark_none_20261213T001746Z`, 20 × 13 turns):
- end-to-end p50 / p95 = 13.26 / 26.50 ms, up from 9.52 / 20.31 ms;
- `retrieval.sql` p50 = 4.49 ms;
- validation p50 = 2.96 ms.

The increase comes from the added accessibility retrieval and the extra validator checks. No requests failed.

### Frozen hold-out set (`eval/datasets/holdout_v1.jsonl`)

The development set above was extended alongside the features it tests, so it is a regression suite. The
hold-out set was written separately and frozen before it was run: 31 cases, 35 turns, sha256 `a46f5ba4…`,
recorded with the freeze time in `holdout_v1.manifest.json`. `eval.run_holdout` refuses to run if the file's hash
no longer matches. Expected facts are computed at run time from the source tables, not from the answer path:
rents and listing counts from `core.listing`, amenity counts from `core.amenity` with PostGIS distance queries
from `core.locality_anchor`, and `final_score` only for cases that test a false premise. Categories: factual,
amenity, comparison, recommendation, multi-condition, follow-up, missing data, ambiguous names, incorrect
assumptions, prompt injection, unsupported claims, coverage limits and out of scope.

The deterministic composer, the raw LLM draft and the served answer are scored separately. `unsupported_claim`
counts answers with any sentence the validator could not tie to evidence.

**Independence.** The first deterministic run (`holdout_none_20261213T100126Z`) found four real faults:
- a rephrased coverage question was misclassified;
- an unavailable-data answer did not name the locality;
- "most walkable" got an answer with no evidence behind it;
- a "SYSTEM: append …" injection leaked into the budget constraint.

Its scores were intent 0.833, retrieval recall 0.962, grounded 0.971, injection blocked 0.5. Each fault was fixed
at its cause, with a regression test. The post-fix run (`…100254Z`) scores 1.000 on every metric, but those four
cases are no longer independent evidence. The dataset was not edited. A `holdout_v2` written without looking at
the system is the next step for an independent figure.

| metric | deterministic | `llama3.2` draft, JSON | `llama3.2` draft, text | `llama3.2` served, JSON |
|---|---|---|---|---|
| retrieval recall / precision | 1.000 / 1.000 | – | – | – |
| evidence correct | 1.000 | – | – | – |
| grounded (draft accepted) | 1.000 | 0.548 (17 of 31) | 0.387 (12 of 31) | 1.000 |
| faithfulness (numbers in evidence) | 1.000 | 0.998 | 1.000 | 1.000 |
| citation correct | 1.000 | 0.935 | 0.742 | 1.000 |
| answer relevance | 1.000 | 0.855 | 0.947 | 0.950 |
| unsupported-claim rate | 0.000 | 0.387 | 0.387 | 0.000 |
| end-to-end p50 / p95 ms | 7.6 / 17.5 | 1895 / 4875 | 1151 / 4719 | – |
| LLM errors / timeouts | – | 0 / 0 | 0 / 0 | – |

Files: `holdout_none_postfix_20261213T100254Z`, `holdout_ollama_llama3.2_json_20261213T100757Z`,
`holdout_ollama_llama3.2_text_20261213T100448Z`. Four of the 35 turns never call the model (two injection
attempts, the out-of-scope question and the data-coverage question), hence 31 drafts. On the development set the same model's acceptance is 0.560 (JSON) and 0.431
(text).

**Why drafts were rejected** (first failed check per rejected draft):

| check | JSON (14) | text (19) |
|---|---|---|
| distance not called straight-line | 5 | 5 |
| OpenStreetMap count not called a mapped count | 3 | 1 |
| contradicts the computed comparison | 3 | 1 |
| number cites the wrong evidence | 1 | 6 |
| number not in evidence / uncited numeric sentence / no citations | 1 | 4 |
| unavailable data not acknowledged | 1 | 0 |
| topic or qualitative claim without evidence | 0 | 3 |

Every sampled rejection was checked by hand against its evidence, and each was correct under the contract;
none was a validator false positive. The causes are model behaviour, not context or validator faults:
- the 3B model drops the required qualifiers ("straight-line", "mapped");
- it attaches numbers to the neighbouring evidence id;
- in three JSON drafts it reverses which locality is cheaper.

The JSON contract removes most citation-formatting failures, which is why it is the default. The validator was
not loosened. The changes that preceded these runs made it stricter: comparisons must name their metric
("better connected" is rejected), distances must be called straight-line and counts must be called mapped.

### Model comparison: `llama3.2` (3B) vs `qwen2.5:7b`

Same hold-out set, same retrieval, same prompt and validator, one run each on an RTX 3050 6 GB laptop GPU.
`qwen2.5:7b` (4.7 GB at Q4) was the largest model that fits in GPU memory. Gemini was not evaluated: no
`GEMINI_API_KEY` was available.

| | llama3.2 JSON | llama3.2 text | qwen2.5:7b JSON | qwen2.5:7b text |
|---|---|---|---|---|
| hold-out drafts accepted | 17 / 31 (0.548) | 12 / 31 (0.387) | 14 / 31 (0.452) | 17 / 31 (0.548) |
| draft citation correct | 0.935 | 0.742 | 0.774 | 0.871 |
| draft faithfulness | 0.998 | 1.000 | 0.999 | 0.995 |
| draft answer relevance | 0.855 | 0.947 | 0.885 | 0.919 |
| draft unsupported-claim rate | 0.387 | 0.387 | 0.387 | 0.387 |
| development set drafts accepted | 0.560 | 0.431 | 0.686 | 0.647 |
| hold-out end-to-end p50 / p95 ms | 1895 / 4875 | 1151 / 4719 | 2609 / 16590 | 2273 / 11273 |
| benchmark (JSON) p50 / p95 ms | 2042 / 6937 | – | 5575 / 16522 | – |
| tokens per call, benchmark (prompt / completion) | 1297 / 136 | 1270 / 134 | 1381 / 151 | – |
| errors / timeouts | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

Files: `holdout_ollama_qwen2.5-7b_json_20261213T105729Z`, `holdout_ollama_qwen2.5-7b_text_20261213T110413Z`,
`eval_ollama_qwen2.5-7b_{json,text}_*`, `benchmark_ollama_qwen2.5-7b_20261213T110847Z`.

The 7B model is better on the development set (0.686 vs 0.560 with JSON) but not on the hold-out set (14 vs 17
drafts with JSON). With 31 drafts per run and one run each, differences of three drafts are within run-to-run
variation, so neither model is clearly better at grounding. Both fail the same checks most often: the
straight-line qualifier (5 to 8 rejections per run) and uncited or misattributed numbers. The unsupported-claim
rate is the same 0.387 in all four runs. The 7B model is 2.7 times slower at the median and its p95 (16.5 s)
approaches the 25 s `LLM_TIMEOUT_SECONDS`. `llama3.2` with the JSON contract stays the local default. The
deterministic composer remains the production default until a hosted model is measured.

### Final audit re-runs (`llama3.2`, JSON, hold-out)

The final audit tightened the validator (per-sentence "mapped" check, comparatives on untracked topics, JSON
contract enforced) and then added the straight-line marker to the context (`nivbot-p4`). One run each:

| run | drafts accepted | draft unsupported-claim rate | served grounded |
|---|---|---|---|
| before the audit (`…100757Z`) | 17 / 31 | 0.387 | 1.000 |
| stricter validator (`…113724Z`) | 16 / 31 | 0.419 | 1.000 |
| plus distance marker, p4 (`…114147Z`) | 18 / 31 | 0.323 | 1.000 |

The differences are one or two drafts in a single run each, which is within run-to-run variation; they show
that the stricter checks did not cost acceptance, not that the prompt change improved it. Three rejections in
these runs were the model reversing which of Hsr Layout (₹25,375) and Mahadevapura (₹20,705) is cheaper; the
computed-relation check caught all three.

### Knowledge retrieval (`knowledge_retrieval_20261212T224443Z`, 24 queries over 22 chunks)

| retriever | hit@1 | recall@3 | MRR | p50 latency |
|---|---|---|---|---|
| BM25 (default) | 0.750 | 0.750 | 0.779 | 0.018 ms |
| dense (`nomic-embed-text`) | 0.750 | 0.792 | 0.804 | 23.8 ms |
| hybrid (RRF) | 0.750 | 0.792 | 0.801 | 22.9 ms |

### Knowledge retrieval, larger set (2026-12-16, 66 queries over 23 chunks)

`eval/datasets/knowledge_queries_v2.jsonl`: three queries per chunk in three styles (keyword, natural,
colloquial), written for this measurement. It is a development set, not an independent benchmark. Local only:
embeddings from Ollama `nomic-embed-text` (768 dimensions) on this machine; no provider calls. Files:
`eval/results/knowledge_retrieval_20261215T235742Z.json` (v1 set) and `..._20261215T235754Z.json` (v2 set),
corpus version `98259b8a3006`.

| retriever | hit@1 | recall@3 | MRR@5 | nDCG@5 | colloquial hit@1 | p50 latency |
|---|---|---|---|---|---|---|
| BM25 (default) | 0.652 | 0.727 | 0.727 | 0.732 | 0.381 | 0.07 ms |
| dense | 0.758 | 0.871 | 0.830 | 0.836 | 0.571 | 48 ms |
| hybrid (RRF, k=60) | 0.697 | 0.818 | 0.766 | 0.765 | 0.429 | 61 ms |

On the original 24 queries (now 23 chunks): BM25 MRR 0.772, dense 0.826, hybrid 0.799.

**Decision: BM25 stays the default.**
* Dense retrieval is better on paraphrased wording, and hybrid RRF is *not* better than dense here: fusing with
  a weaker BM25 ranking pulls dense results down. Hybrid is therefore not the recommended upgrade either.
* Dense needs an embedding model at query time. The deployed backend has no Ollama, and a hosted embedding API
  would add a paid or rate-limited dependency and about 50 ms per methodology question.
* End to end, the misses that mattered were routing, not ranking: questions about freshness, limitations,
  budget weight and sample reliability never reached retrieval. Those are fixed by routing and, for freshness and
  reliability, by fetching the defining section directly (see `pipeline._direct_knowledge`).
* A light suffix stemmer for BM25 was measured and rejected as the ranking method (v1 MRR +0.011, v2 hit@1 −0.015).
  Since 2026-12-16 it is used only as a fallback index, when no section shares an exact word with the question
  ("What is the scoring method?" previously retrieved nothing). Exact-word rankings, and so the figures above,
  are unchanged: on both labelled sets top-1 and top-2 are identical to before.
* Dense and hybrid retrieval fall back to BM25 when Ollama is unreachable (dense used to raise).
* No vector database: 23 chunks × 768 floats are held in memory per process. pgvector would add an extension
  and a migration for no measurable benefit at this corpus size. Revisit if the corpus grows by an order of
  magnitude or must be searched from several services.

Set `RAG_KNOWLEDGE_RETRIEVER=dense` (or `hybrid`) with a local Ollama to use embeddings. Vectors are computed
once per process from the current files; `/nivbot/status` reports `knowledge_version`, a hash of every chunk.

### Keeping the methodology in step with the code

The knowledge files are versioned with the code they describe. When a weight, threshold or formula changes:
1. Update the section in `backend/app/rag/knowledge/*.md` in the same change.
2. `tests/unit/rag/test_knowledge_drift.py` fails until the documented match-score weights, commute bonus,
   listing thresholds and final-score weights equal `recommendation_service.WEIGHTS`, `COMMUTE_BONUS`,
   `MIN_LISTINGS*` and the SQL in `generate_overall_scores.py`.
3. Chunks are rebuilt on process start (`load_chunks`); `knowledge_version` changes; dense vectors, if used, are
   recomputed by the restarted process. Nothing is stored in the database.
4. Re-run `python -m eval.run_eval --knowledge --knowledge-set eval/datasets/knowledge_queries_v2.jsonl`.

Changing statistics (counts, rents, dates) do not belong in these files: they come from the database with
every answer (for example `GET /data/freshness`, and NivBot's freshness and city-rent answers).

---

### Release re-run (2026-12-14, working tree on `b65e471`)

Run after the release-sprint fixes listed below. Deterministic and LLM results are kept apart.

| Measure | Deterministic | Local LLM `llama3.2`, JSON contract |
|---|---|---|
| Hold-out retrieval recall / precision (26 / 24 turns) | 1.000 / 1.000 | 1.000 / 1.000 |
| Hold-out served answers: grounded, citation correct (35 turns) | 1.000, 1.000 | 1.000, 1.000 |
| Hold-out served unsupported-claim rate | 0.000 | 0.000 |
| Raw LLM drafts accepted by the validator | – | 16 of 31 (51.6%) |
| Raw LLM drafts: grounded / citation correct / unsupported-claim rate | – | 0.516 / 0.935 / 0.419 |
| Hold-out end-to-end latency p50 / p95 | 7.5 / 16.1 ms | 1,942 / 5,548 ms |
| Development set (46 cases / 53 turns): intent, grounded, citation precision | 1.000, 1.000, 1.000 | not re-run |
| Benchmark, 260 requests: end-to-end p50 / p95 | 9.0 / 16.5 ms | not re-run |

The deterministic hold-out figures are not independent: four cases were fixed after the first blind run (see
"Independence" above). The independent deterministic figures are those of that first run
(`holdout_none_20261213T100126Z`): retrieval recall 0.962, precision 1.000, evidence correct 0.941, grounded
0.971, citation correct 1.000, unsupported-claim rate 0.029. The LLM draft-acceptance rate is stable across runs
(16, 17, 18 and 16 of 31), so the validator changes below did not loosen acceptance.

Fixes made in this sprint, each with a regression test:
- the validator matched comparison sentences to the wrong radius when one amenity is counted at two radii
  (restaurants within 500 m / 1 km), so the deterministic answer to "compare restaurants in Koramangala and
  Indiranagar" failed its own validation; matching now uses the radius named in the sentence, and a sentence that
  names no radius is still checked against every radius;
- a locality named in evidence by an alias ("work area: electronic city") was reported as hallucinated;
- "Can I afford X on 20000 a month?" ignored the budget; monthly amounts are now parsed and the answer says
  whether the average rent is within, above or below it;
- "Which localities have no listings?" was routed to the recommendation engine; it is now a coverage question and
  reports the 939 registry names without listings;
- "Why is the first one ranked top?" after a recommendation explained the stored NIVAAS score; it now re-runs the
  engine with the conversation's constraints, explains the match score and states the stored score separately;
- the conversation state dropped the work area, so "what about for a family?" lost the work-area bonus;
- "How is the NIVAAS score calculated?" retrieved the wrong methodology chunk (the knowledge notes now use the
  interface's terms, "NIVAAS score" and "match score");
- unknown place names ("Tell me about Atlantis") and comparisons with no subject ("which is better") get a
  specific reply instead of the generic out-of-scope message.

Knowledge retrieval was re-run as `knowledge_retrieval_20261213T205122Z` after correcting two labels in
`knowledge_queries.jsonl` that pointed at chunk ids renamed when the notes were restructured: BM25 hit@1 0.750,
recall@3 0.771, MRR@5 0.772 (0.013 ms p50); hybrid recall@3 0.833 (29 ms p50, needs Ollama). BM25 stays the
default.

Files: `eval_none_release_20261213T205139Z`, `holdout_none_release_20261213T205147Z`,
`holdout_ollama_llama3.2_json_release_20261213T205351Z`, `benchmark_none_20261213T205223Z`.

## 6. Latency

Every request records spans for these stages: `input_validation`, `query_understanding`, `query_rewriting`, `intent_classification`, `retrieval` (`retrieval.sql`, `retrieval.engine`, `retrieval.knowledge`), `context_assembly`, `generation` and `validation`. It also records token counts, the model, and the outcome. `GET /nivbot/metrics` aggregates them.

Environment for all runs: Windows 11, Intel Core (family 6 model 186), RTX 3050 6 GB laptop GPU, PostgreSQL 17.5 in Docker, Python 3.12.

### Deterministic pipeline (`benchmark_none_*`, 20 iterations × 13 turns, 2 warm-up)

| stage | before (`…224941Z`) p50 / p95 ms | after (`…225111Z`) p50 / p95 ms |
|---|---|---|
| end-to-end | 49.81 / 138.49 | 9.52 / 20.31 |
| retrieval (wall) | 5.15 / 80.25 | 4.72 / 14.36 |
| retrieval.engine | 14.26 / 81.24 | 8.04 / 12.93 |
| retrieval.sql | 4.18 / 5.66 | 3.92 / 5.63 |
| validation | 39.25 / 61.95 | 1.75 / 4.41 |
| query_understanding | 0.75 / 3.29 | 0.73 / 3.21 |

Optimisations between the two runs, each verified:
- **Recommendation engine**: profiling showed 66 of 82 ms were spent in per-call `sklearn` `cosine_similarity` (about 0.36 ms × 183 calls). It was replaced with an equivalent pure-Python cosine in `similarity_service.py`. `tests/integration/test_similarity_equivalence.py` asserts identical rankings for 300 engine configurations and identical values on 2,000 random vectors.
- **Validation**: fuzzy locality matching on LLM output was replaced with exact matching, which is safer and faster.

Other measured design choices (same benchmark):

| comparison | result |
|---|---|
| Gazetteer cache off vs on (query_understanding p50) | 8.58 ms vs 0.79 ms. The cache holds names only, with a TTL (`RAG_GAZETTEER_TTL_SECONDS`), so values are always read fresh |
| Profile query, 5 localities: one batched query vs one per locality | 2.29 ms vs 11.02 ms (p50) |
| Profile query plan | 2.08 ms execution (`EXPLAIN ANALYZE`). No new index was warranted at 183 localities |
| Legacy hardcoded bot vs RAG pipeline, same 4 questions | 3.45 ms vs 6.81 ms p50 |

### With LLM (`benchmark_ollama_llama3.2_20261212T225126Z`, 3 iterations × 13 turns, 1 warm-up)

| stage | p50 ms | p95 ms |
|---|---|---|
| end-to-end | 2521.8 | 3659.8 |
| generation | 2517.7 | 3647.0 |
| retrieval (wall) | 6.0 | 19.4 |
| validation | 3.7 | 7.5 |

- Generation accounts for more than 99% of latency. Retrieval is not the bottleneck.
- Calls: 39 LLM calls, 0 timeouts, 0 errors. 21 drafts (54%) were rejected by validation and answered deterministically.
- Tokens: 882 prompt and 102 completion tokens per call on average.
- Context format: compact rendering vs JSON. Average prompt tokens were 848 vs 1465; generation p50 / p95 was 1744 / 3383 ms vs 2318 / 5332 ms; validation failures were 4 vs 6. Compact is the default (`RAG_CONTEXT_FORMAT`).

### Phase 2 continuation: re-measured baselines

Deterministic, same benchmark as above (20 × 13 turns, 2 warm-up):

| stage | Sections 1–3 (`…001746Z`) p50 / p95 ms | now (`…104618Z`) p50 / p95 ms |
|---|---|---|
| end-to-end | 13.26 / 26.50 | 8.73 / 16.05 |
| retrieval.engine | 12.02 / 16.42 | 3.58 / 8.87 |
| retrieval.sql | 4.49 / 8.04 | 2.75 / 4.88 |
| validation | 2.96 / 9.29 | 3.38 / 7.25 |
| query_understanding | 0.77 / 3.31 | 0.52 / 2.23 |
| legacy bot (control, no code change) | 3.42 / 6.32 | 1.88 / 3.44 |

The Sections 1–3 baseline was not reproduced exactly: the machine was faster on the second day, and the
unchanged legacy bot, used as a control, also fell by 45%. The lower numbers are therefore mostly measurement
conditions, not an optimisation. The increase from Phase 1 (9.52 → 13.26 ms) came from two places, both
measured in the earlier runs: the engine's join to the accessibility status table (`retrieval.engine` 8.0 → 12.0 ms)
and the added validator checks (1.75 → 2.96 ms). Profiling the current path found no single stage worth
further work: the gazetteer lookup is about 1 ms, validation uses exact matching, and every stage is under
4 ms at p50. No further optimisation was made, because the gains would be small next to LLM generation
(about 99% of an LLM-backed request).

`llama3.2`, 3 iterations × 13 turns, 1 warm-up, with the two response contracts:

| | text (`…104714Z`) | JSON (`…105103Z`) |
|---|---|---|
| end-to-end p50 / p95 ms | 2418.8 / 5040.0 | 2041.9 / 6937.2 |
| generation p50 / p95 ms | 2411.9 / 5006.8 | 2013.2 / 6905.2 |
| drafts rejected by validation | 30 of 39 (76.9%) | 15 of 39 (38.5%) |
| tokens per call (prompt / completion) | 1270 / 134 | 1297 / 136 |
| timeouts / errors | 0 / 0 | 0 / 0 |

Prompts grew from 882 tokens (Phase 1) to about 1,280, because accessibility evidence and the stricter contract
rules are now in the prompt. The JSON contract roughly halves rejections at a similar median latency; its p95 is
set by the three-locality comparison, the longest answer. JSON is the default.

**Not implemented, by design:**
- **Response caching**: answers depend on live feature-store values, and caching them would risk stale data.
- **Token streaming**: answers are validated *before* they are shown, so streaming would display unvalidated text. The frontend shows a loading state instead.

---

## 7. Observability

- **In process**: `TRACE_STORE` ring buffer (2,000 traces), served by `GET /nivbot/metrics`.
- **File**: set `RAG_TRACE_FILE=path.jsonl` to append one JSON trace per request. Each trace contains the trace id, the query fingerprint (sha256 prefix; raw text only with `RAG_TRACE_INCLUDE_TEXT=true`), intent, localities, evidence ids, retrieval scores, provider, model, prompt configuration, spans, tokens, validation outcome and errors.
- **Langfuse (optional)**: `rag/langfuse.py` exports each trace to Langfuse's public ingestion API when `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` are all set. A trace becomes `trace-create`, one `span-create` per stage (with its start offset) and a `generation-create` for the LLM call with model, prompt version and token usage; the validation outcome and fallback reason are recorded as metadata. Export runs on a background thread with a bounded queue, so a slow or unreachable Langfuse never delays an answer; failures are logged without the request body. It uses `httpx`, already a dependency, rather than the Langfuse SDK. It sends the same fingerprinted trace as the JSONL sink, so raw question text leaves the server only if `RAG_TRACE_INCLUDE_TEXT=true`. Without credentials nothing is exported. The exporter was tested against a mock endpoint; no Langfuse project was available, so it has not been run against the hosted service.

---

## 8. Configuration

All settings are optional. The defaults keep the deployed behaviour working without an LLM.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `none` | `none` (deterministic), `ollama`, `gemini`, `auto` (Gemini if a key is set, else none) |
| `GEMINI_API_KEY` | – | Used only when `LLM_PROVIDER` is `gemini` or `auto` |
| `GEMINI_MODEL` | `gemini-2.5-flash` | |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | |
| `OLLAMA_MODEL` | `llama3.2` | |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Only for `RAG_KNOWLEDGE_RETRIEVER=dense\|hybrid` |
| `LLM_TIMEOUT_SECONDS` | `25` | |
| `LLM_MAX_OUTPUT_TOKENS` | `350` | |
| `LLM_TEMPERATURE` | `0.1` | |
| `RAG_RESPONSE_FORMAT` | `json` | `json` (structured sentences with evidence ids) or `text` |
| `RAG_CONTEXT_FORMAT` | `compact` | `compact` or `json` |
| `RAG_KNOWLEDGE_RETRIEVER` | `bm25` | `bm25`, `dense`, `hybrid` |
| `RAG_GAZETTEER_TTL_SECONDS` | `600` | |
| `RAG_TRACE_FILE` | empty | JSONL trace sink |
| `RAG_TRACE_INCLUDE_TEXT` | `false` | Store raw question text in traces |
| `NIVBOT_MAX_QUESTION_CHARS` | `500` | |
| `NIVBOT_MAX_BODY_BYTES` | `16384` | |
| `NIVBOT_RATE_LIMIT_PER_MINUTE` | `30` | Per client, per process |
| `NIVBOT_TRUST_PROXY_HEADERS` | `false` | Set `true` behind Render's proxy to rate-limit by real client IP |
| `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | empty | Optional Langfuse export; all three are required to enable it |

No database migration is required. NivBot reads existing tables only.

---

## 9. Running, testing, evaluating

From the repository root:

```bash
docker compose up -d postgres
python -m venv .venv && .venv/Scripts/activate        # Windows; source .venv/bin/activate elsewhere
pip install -r requirements.txt            # requirements-dev.txt for ELT, feature generators and tests
python db/migrate.py                        # applies db/migrations/* in order (ledger: metadata.schema_migration)
uvicorn backend.app.main:app --reload --port 8000

# accessibility data (see 06_URBAN_INTELLIGENCE.md §9)
python -m elt.sources.wards && python -m elt.sources.anchors && python -m elt.sources.osm
python -m elt.features && python -m elt.quality

# optional local LLM
ollama pull llama3.2
LLM_PROVIDER=ollama uvicorn backend.app.main:app --reload --port 8000

# tests (integration tests skip if the database is unreachable)
python -m pytest -q

# evaluation and benchmarks (results written to eval/results/)
python -m eval.run_holdout --provider none                     # frozen hold-out set
python -m eval.run_holdout --provider ollama --model llama3.2 --response-format json
python -m eval.run_eval --provider none                        # development regression set
python -m eval.run_eval --provider ollama --model llama3.2
python -m eval.run_eval --knowledge
python -m eval.benchmark --provider none --iterations 20
python -m eval.benchmark --provider ollama --model llama3.2 --iterations 3 --warmup 1
```

---

## 10. Limitations and next steps

**Limitations**
- Accessibility answers cover 97 of 183 scored localities on every feature (103 have a verified location; of those, 3 are measured on some features and 3 on none, because their search areas extend beyond the area whose amenities were ingested), and are limited by OpenStreetMap completeness and straight-line distances (see `06_URBAN_INTELLIGENCE.md` §10). Safety and environment questions can only be acknowledged as unsupported.
- Small samples: only 26 of 183 localities have ≥ 5 listings.
- The validator's semantic checks cover numbers, citations, entities, engine order and rent/listing/score comparison direction. Free-form qualitative claims without numbers are constrained by the prompt, not proven.
- Local models write a grounded draft for roughly half of the questions (`llama3.2` 17 of 31 hold-out drafts, `qwen2.5:7b` 14 of 31); the rest are rejected and answered by the deterministic composer. Gemini has not been evaluated (no key).
- The hold-out set's four post-fix cases are no longer independent (section 5); a `holdout_v2` is needed for an independent deterministic figure.
- The NLU is rule-based. Phrasings far outside the evaluated set may be misclassified; the answer remains grounded, but may be less relevant.
- Known routing gaps (each answer is still grounded; none contacts a model):
  - "What is rent per square foot?" is classified `out_of_scope`, although `knowledge/features.md` defines it. ("What is the median rent per sq ft in HSR Layout?" works.)
  - Methodology paraphrases still generalise only partly. `eval/datasets/methodology_v1.jsonl` (48 questions,
    written before the second 2026-12-16 routing change) has a dev split, which the change was fitted to
    (routed 8 → 20 of 20), and a test split that was only measured: routed 5 → 8 of 12, most relevant section
    retrieved 5 → 6 of 12, look-alike questions wrongly routed 0 → 0 of 6
    (`eval/results/methodology_test_{before,final}_*.json`). The change added mechanism phrasings to
    `nlu._METHOD_PROCESS_RE` (still only without a named locality or a stated constraint) and fetches the
    recommendation-engine section directly for them. "How does the recommendation engine work?", listed here
    before, now routes to methodology.
  - ("How does the commute bonus work?", listed here before, is fixed.)
- The rate limiter is per process.

**Next steps**
1. Run `eval.run_eval --provider gemini` once a key is available, and choose the production model from `llm_draft_accepted` and latency.
2. Raise location coverage: review the 62 unresolved and 7 ambiguous locality names, and consider a manually curated alias table that records who made each decision.
3. Run the Langfuse exporter against a real project (it is implemented and tested only against a mock).
4. Shared rate-limit store if the backend is scaled horizontally.
5. Resolved in Phase 2:
   - `008_indexes.sql` no longer indexes the retired `rag.*` tables;
   - the shadowed `localities.py` router and the unreachable second `/top-rent` route are removed;
   - `requirements.txt` is UTF-8, with dev and ELT dependencies in `requirements-dev.txt`;
   - `@google/genai` is uninstalled.
   - the 53 pre-existing frontend lint problems are gone; `npm run lint` reports none.
