"""NivBot RAG pipeline orchestration.

    input validation
    -> query understanding (entity + constraint extraction)
    -> query rewriting (follow-up resolution, standalone restatement)
    -> intent classification
    -> retrieval (SQL feature store | recommendation engine | methodology KB)
    -> context assembly (evidence with ids and code-computed comparisons)
    -> grounded generation (LLM, or deterministic composer)
    -> citation and evidence validation (deterministic fallback on failure)
    -> response + conversation state

Each stage is timed in a ``Trace`` span (see telemetry.py).
"""

from __future__ import annotations

import copy
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

import psycopg
from psycopg_pool import PoolTimeout

from backend.app.services.amenity_profile import load_index
from backend.app.services.anchors import load_anchors
from backend.app.rag import access as A
from backend.app.rag import evidence as E
from backend.app.rag.composer import compose
from backend.app.rag.gazetteer import GAZETTEER_CACHE
from backend.app.rag.knowledge import KnowledgeBase, get_knowledge_base
from backend.app.rag.llm import LLMError, get_llm_client, resolve_provider
from backend.app.rag.planner import get_planner
from backend.app.rag.query_plan import intent_override, merge_plan, preview
from backend.app.rag.nlu import ACCESS_ATTRIBUTES, UNSUPPORTED_ATTRIBUTES, ParsedQuery, QueryParser, Turn
from backend.app.rag.prompts import (PROMPT_VERSION, RESPONSE_SCHEMA, SYSTEM_PROMPT, SYSTEM_PROMPT_JSON,
                                     build_user_prompt, render_structured)
from backend.app.rag.repository import MIN_LISTINGS_FOR_RANKING, RANKABLE_FEATURES, RagRepository
from backend.app.rag.security import detect_prompt_injection, redact_pii, sanitize_text, strip_injection
from backend.app.rag.telemetry import TRACE_STORE, Span, Trace, query_fingerprint
from backend.app.rag.validation import ValidationResult, normalize_citations, validate_answer
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.data_freshness import freshness_report
from backend.app.services.recommendation_service import (MIN_LISTINGS, MIN_LISTINGS_BUDGET_CAP, WORK_CLUSTER_LABELS,
                                                         WORK_CLUSTERS, RecommendationService, resolve_work_cluster)

logger = logging.getLogger(__name__)

NO_BUDGET_CAP = 10_000_000.0
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nivbot-retrieval")

ATTRIBUTE_TO_FEATURE = {
    "rent": "avg_rent",
    "availability": "listing_count",
    "activity": "density_score",
    "score": "final_score",
}


def sp_summary(info: dict[str, Any]) -> dict[str, Any]:
    """Planner fields for the trace span (no question text, no plan strings)."""
    keep = ("mode", "model", "called", "gate", "reason", "attempts", "latency_ms", "prompt_tokens",
            "completion_tokens", "schema_valid", "fallback_reason")
    out = {f"planner_{k}": info[k] for k in keep if k in info}
    if "merge" in info:
        out["planner_accepted"] = sorted(info["merge"]["accepted"])
        out["planner_dropped"] = len(info["merge"]["dropped"])
        out["planner_disagreements"] = info["merge"]["disagreements"]
        out["planner_intent_override"] = info["merge"]["intent_override"]
    return out


class RetrievalUnavailable(RuntimeError):
    """The database could not be reached; no grounded answer is possible."""


@dataclass
class ChatInput:
    question: str
    locality_name: str = ""
    mode: str = "locality"
    compare_names: list[str] = field(default_factory=list)
    state: Turn | None = None


@dataclass
class ChatOutput:
    answer: str
    intent: str
    rewritten_query: str
    localities: list[str]
    is_followup: bool
    citations: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    unavailable: list[str]
    grounded: bool
    provider: str
    model: str | None
    fallback_reason: str | None
    validation: dict[str, Any]
    state: Turn
    trace_id: str
    timings_ms: dict[str, float]
    llm_draft: str | None = None  # raw LLM text, kept for evaluation only
    draft_validation: dict[str, Any] | None = None  # evaluation only
    llm_usage: dict[str, Any] | None = None  # prompt/completion tokens of the LLM call, if any
    planner: dict[str, Any] | None = None  # query-planner outcome (evaluation and tracing only)


# Accessibility features behind each questionnaire amenity priority (amenity_profile.AMENITY_PRIORITIES).
PRIORITY_ACCESS_FEATURES = {"food": ("restaurants_1km",), "parks": ("parks_1km",),
                            "essentials": ("supermarkets_1km", "pharmacies_1km")}

_PRIORITY_WORDS = {"affordable": "affordable rent", "commute": "near your work area", "food": "food options nearby",
                   "parks": "parks and green spaces nearby", "essentials": "everyday essentials nearby"}


def _engine_inputs_display(min_b: float, max_b: float, lifestyle: str, priority: str, work: str,
                           assumed: bool, priorities: list[str] | None = None, destination=None) -> str:
    cap = "no upper limit" if max_b >= NO_BUDGET_CAP else f"₹{max_b:,.0f}/month"
    budget = f"budget ₹{min_b:,.0f} to {cap}" + (" (assumed: median locality rent)" if assumed else "")
    if priorities:
        priority = " and ".join(_PRIORITY_WORDS.get(p, p) for p in priorities)
    if destination is not None:
        if destination.state == "group_match":
            work_text = f"{destination.name} ({WORK_CLUSTER_LABELS[destination.cluster]} work-area group)"
        elif destination.state == "geocoded":
            work_text = (f"{destination.name} (located; straight-line distances are shown, but the ranking "
                         "does not use distance)")
        else:
            work_text = f"\"{destination.text}\" (not located, so it does not change the ranking)"
        return (f"{budget}; lifestyle: {lifestyle or 'not specified'}; priorities: {priority or 'not specified'}; "
                f"work or study place: {work_text}")
    if work and resolve_work_cluster(work):
        group = WORK_CLUSTER_LABELS[resolve_work_cluster(work)]
        work_text = work if work.lower() == group.lower() else f"{work} ({group} work-area group)"
    elif work:
        work_text = f"{work} (not one of the engine's work-area groups, so it does not change the ranking)"
    else:
        work_text = "not specified"
    return (f"{budget}; lifestyle: {lifestyle or 'not specified'}; priority: {priority or 'not specified'}; "
            f"work area: {work_text}")


RECOMMENDATION_ENGINE_CHUNK = "scoring#recommendation-engine-personalised-ranking"
RECOMMENDATION_PROCESS_REASON = "how-recommendations-are-made question"  # nlu.QueryParser.classify

# Knowledge sections that define the two scores (F5: "is the match score the same as the NIVAAS score?").
SCORE_DIFFERENCE_CHUNKS = ("scoring#final-score-platform-composite", "scoring#recommendation-engine-personalised-ranking")


class NivBotPipeline:
    def __init__(
        self,
        settings,
        connection_factory: Callable[[], Any] | None = None,
        knowledge: KnowledgeBase | None = None,
        llm_client: Any = "default",
        record_traces: bool = True,
        planner: Any = "default",
    ):
        from backend.app.database import get_connection

        self.settings = settings
        self._connect = connection_factory or get_connection
        self.knowledge = knowledge or get_knowledge_base()
        self.provider = resolve_provider(settings)
        self.llm = get_llm_client(settings) if llm_client == "default" else llm_client
        if self.llm is None:
            self.provider = "none"
        self.planner = get_planner(settings) if planner == "default" else planner
        self.record_traces = record_traces
        if record_traces:
            from backend.app.rag import langfuse

            langfuse.configure(settings, TRACE_STORE)

    # ------------------------------------------------------------------
    def run(self, inp: ChatInput) -> ChatOutput:
        trace = Trace()
        try:
            out = self._run(inp, trace)
            trace.attrs.update({"intent": out.intent, "provider": out.provider,
                                "fallback_reason": out.fallback_reason, "grounded": out.grounded})
            return out
        except RetrievalUnavailable as exc:
            trace.status, trace.error = "error", "retrieval_unavailable"
            trace.attrs["retrieval_failed"] = True
            raise exc
        except Exception as exc:
            trace.status, trace.error = "error", type(exc).__name__
            raise
        finally:
            trace.finish()
            if self.record_traces:
                TRACE_STORE.record(trace, self.settings.RAG_TRACE_FILE)

    # ------------------------------------------------------------------
    def _run(self, inp: ChatInput, trace: Trace) -> ChatOutput:
        s = self.settings
        with trace.span("input_validation") as sp:
            question = sanitize_text(inp.question, s.NIVBOT_MAX_QUESTION_CHARS)
            page_locality = sanitize_text(inp.locality_name, 150)
            compare_names = [sanitize_text(n, 150) for n in inp.compare_names[:5] if n]
            injection = detect_prompt_injection(question)
            sp["injection_flags"] = len(injection)
            if injection:
                # Only the text before the attempt is interpreted; the LLM is skipped below.
                question = strip_injection(question)
        trace.attrs.update(query_fingerprint(question))
        if s.RAG_TRACE_INCLUDE_TEXT:
            trace.attrs["query"] = redact_pii(question)  # opt-in; still masked

        try:
            with self._connect() as conn:
                return self._run_with_conn(conn, trace, inp, question, page_locality, compare_names, injection)
        except (psycopg.OperationalError, PoolTimeout, RuntimeError) as exc:
            if isinstance(exc, RuntimeError) and "pool" not in str(exc).lower():
                raise
            logger.error("NivBot retrieval unavailable: %s", type(exc).__name__)
            raise RetrievalUnavailable(str(exc)) from exc

    def _run_with_conn(self, conn, trace: Trace, inp: ChatInput, question: str, page_locality: str,
                       compare_names: list[str], injection: list[str]) -> ChatOutput:
        s = self.settings

        # ---------------- query understanding ----------------------------
        with trace.span("query_understanding") as sp:
            gazetteer, hit = GAZETTEER_CACHE.get(conn, s.RAG_GAZETTEER_TTL_SECONDS)
            sp["gazetteer_cache_hit"] = hit
            parser = QueryParser(gazetteer, WORK_CLUSTERS)
            pq = parser.extract(question)
            pq.injection_flags = injection
        planned, planner_info = self._plan(trace, parser, pq, inp, page_locality, compare_names, injection)
        with trace.span("query_rewriting") as sp:
            parser.resolve_context(pq, inp.state, page_locality, compare_names)
            sp["is_followup"] = pq.is_followup
            sp["locality_source"] = pq.locality_source
        with trace.span("intent_classification") as sp:
            parser.classify(pq)
            if planned is not None:
                intent_override(planned[0], pq, planned[1])
                planner_info["merge"] = planned[1].summary()
            sp["intent"] = pq.intent
        with trace.span("query_rewriting"):
            parser.rewrite(pq)
        trace.attrs["parsed"] = pq.to_trace()

        # ---------------- retrieval + context assembly --------------------
        ev = E.EvidenceSet()
        plan = self._retrieve(conn, trace, pq, ev)

        # ---------------- generation -------------------------------------
        deterministic = compose(pq, ev, plan["fields"], plan.get("assumption"))
        answer, provider, model, fallback, draft = deterministic, "deterministic", None, None, None
        usage = None
        off_contract = False  # a JSON-mode reply that is not the JSON contract
        use_llm = (
            self.llm is not None
            and pq.intent not in ("greeting", "help", "out_of_scope", "unknown", "data_coverage", "clarification")
            and len(ev) > 0
        )
        if injection:
            use_llm, fallback = False, "prompt_injection_detected"
        with trace.span("generation") as sp:
            sp["provider"] = "deterministic"
            if use_llm:
                structured = s.RAG_RESPONSE_FORMAT == "json"
                system = SYSTEM_PROMPT_JSON if structured else SYSTEM_PROMPT
                user_prompt = build_user_prompt(pq, ev, s.RAG_CONTEXT_FORMAT, plan.get("assumption"), structured)
                sp["prompt_chars"] = len(system) + len(user_prompt)
                sp["response_format"] = s.RAG_RESPONSE_FORMAT
                sp["prompt_version"] = PROMPT_VERSION
                try:
                    result = self.llm.generate(system, user_prompt, schema=RESPONSE_SCHEMA if structured else None)
                    text = render_structured(result.text) if structured else result.text
                    if text is None:
                        off_contract, text = True, result.text
                    draft, provider, model = normalize_citations(text), result.provider, result.model
                    sp.update(provider=provider, model=model, prompt_tokens=result.prompt_tokens,
                              completion_tokens=result.completion_tokens)
                    usage = {"prompt_tokens": result.prompt_tokens, "completion_tokens": result.completion_tokens}
                except LLMError as exc:
                    fallback = f"llm_{exc.kind}"
                    sp.update(provider=getattr(self.llm, "provider", "llm"), llm_error=exc.kind)

        # ---------------- validation -------------------------------------
        draft_summary = None
        with trace.span("validation") as sp:
            final_check = None
            if draft is not None:
                check = validate_answer(draft, ev, question, gazetteer)
                if off_contract:
                    check.passed = False
                    check.issues.insert(0, "reply does not follow the JSON answer contract")
                draft_summary = check.summary()
                sp["passed"] = check.passed
                sp["issues"] = check.issues[:4]
                if check.passed:
                    answer, final_check = draft, check
                else:
                    fallback = "validation_failed"
                    answer, provider = deterministic, "deterministic"
            if final_check is None and pq.intent in ("greeting", "help") and provider == "deterministic":
                # Fixed capability text: it describes NIVAAS, not any locality, and has no numbers.
                final_check = ValidationResult(passed=True)
            if final_check is None:
                final_check = validate_answer(answer, ev, question, gazetteer)
            sp["final_passed"] = final_check.passed

        # ---------------- response ---------------------------------------
        cited_ids = list(dict.fromkeys(re.findall(r"\[((?:E|K)\d+)\]", answer)))
        citations = [ev.get(i).public(with_label=True) for i in cited_ids if ev.get(i)]
        next_state = parser.next_state(pq, inp.state)
        if plan.get("result_localities"):
            next_state.localities = plan["result_localities"][:5]
            next_state.ranked = plan["result_localities"][:5]
            next_state.ranked_source = plan.get("ranked_source")
            next_state.shown = plan.get("shown", 0)
        trace.finish()
        return ChatOutput(
            answer=answer,
            intent=pq.intent,
            rewritten_query=pq.rewritten,
            localities=[r.name for r in pq.localities],
            is_followup=pq.is_followup,
            citations=citations,
            evidence=[e.public(with_label=True) for e in ev.items],
            unavailable=[e.label.replace(" data", "") for e in ev.of_kind("unavailable")],
            grounded=final_check.passed,
            provider=provider,
            model=model,
            fallback_reason=fallback or (planner_info or {}).get("fallback_reason"),
            validation=final_check.summary(),
            state=next_state,
            trace_id=trace.trace_id,
            timings_ms=self._timings(trace),
            llm_draft=draft,
            draft_validation=draft_summary,
            llm_usage=usage,
            planner=planner_info,
        )

    def _plan(self, trace: Trace, parser: QueryParser, pq: ParsedQuery, inp: ChatInput, page_locality: str,
              compare_names: list[str], injection: list[str]):
        """Query planner step (off / shadow / assist). Returns ((plan, report) to apply in assist
        mode, or None) and the trace record. Any failure leaves ``pq`` exactly as parsed."""
        planner = self.planner
        if planner is None or planner.mode == "off":
            return None, None
        info: dict[str, Any] = {"mode": planner.mode, "model": planner.model, "called": False}
        with trace.span("query_planning") as sp:
            det = preview(pq, parser, inp.state, page_locality, compare_names)
            go, gate = planner.gate(det, inp.state, injection)
            info["gate"] = gate
            if gate == "planner_skipped_injection":
                info["fallback_reason"] = gate
            if go:
                res = planner.plan(pq.text, parser.trusted_state(inp.state))
                info.update(called=True, **res.trace())
                if res.plan is None:
                    info["fallback_reason"] = res.reason
                elif planner.mode == "assist":
                    report = merge_plan(res.plan, pq, parser, inp.state)
                    sp.update(sp_summary(info))
                    return (res.plan, report), info
                else:  # shadow: validate and merge on a copy; the answer uses the deterministic parse
                    probe = copy.deepcopy(pq)
                    report = merge_plan(res.plan, probe, parser, inp.state)
                    parser.resolve_context(probe, inp.state, page_locality, compare_names)
                    parser.classify(probe)
                    intent_override(res.plan, probe, report)
                    info["merge"] = report.summary()
                    info["shadow_intent"] = probe.intent
                    info["deterministic_intent"] = det.intent
            sp.update(sp_summary(info))
        if planner.mode == "shadow":
            info["shadow_fallback_reason"] = info.pop("fallback_reason", None)
        return None, info

    @staticmethod
    def _timings(trace: Trace) -> dict[str, float]:
        out: dict[str, float] = {}
        for sp in trace.spans:
            out[sp.name] = round(out.get(sp.name, 0.0) + sp.duration_ms, 2)
        out["total"] = round(trace.total_ms, 2)
        return out

    # ------------------------------------------------------------------
    def _knowledge_queries(self, pq: ParsedQuery) -> list[tuple[str, int, str | None]]:
        """(query, k, required doc prefix) pairs for the methodology KB."""
        queries: list[tuple[str, int, str | None]] = []
        if pq.score_difference:
            return []  # both defining sections are fetched directly (see _direct_knowledge)
        if self._asks_freshness(pq):
            return []  # the freshness section is fetched directly; the dates come from the database
        if pq.intent == "methodology":
            queries.append((pq.text, 2, None))
        if pq.intent == "ranking_explanation" and pq.after_recommendation:
            queries.append(("recommendation engine match score personalised ranking", 1, "scoring"))
        elif pq.intent == "ranking_explanation":
            queries.append(("final score formula weights rent inventory density student family", 1, "scoring"))
        for attr in pq.unsupported[:3]:
            queries.append((f"{attr} data coverage not available", 1, "data_coverage"))
        return queries

    def _search_knowledge(self, queries) -> list:
        hits, seen = [], set()
        method = self.settings.RAG_KNOWLEDGE_RETRIEVER
        for q, k, doc in queries:
            results = self.knowledge.search(q, k=k + 3, method=method)
            if doc:
                results = [h for h in results if h.chunk.doc == doc]
            for h in results[:k]:
                if h.chunk.chunk_id not in seen:
                    seen.add(h.chunk.chunk_id)
                    hits.append(h)
        return hits

    def _retrieve(self, conn, trace: Trace, pq: ParsedQuery, ev: E.EvidenceSet) -> dict[str, Any]:
        plan: dict[str, Any] = {"fields": {}}
        repo = RagRepository(conn)
        k_queries = self._knowledge_queries(pq)
        parallel = bool(k_queries) and self.settings.RAG_KNOWLEDGE_RETRIEVER != "bm25"

        with trace.span("retrieval") as outer:
            k_future = _POOL.submit(self._timed_knowledge, k_queries) if parallel else None

            needs_city = pq.intent in ("locality_overview", "recommendation") or (
                pq.intent == "comparison" and not pq.attributes and not pq.unsupported)
            with trace.span("retrieval.sql") as sp:
                ids = [r.locality_id for r in pq.localities]
                profiles = repo.profiles(ids)
                stats = repo.listing_stats(ids) if ids else {}
                city = repo.city_stats() if needs_city else {}
                city_rent = repo.city_rent_summary() if pq.intent == "city_rent" else {}
                ranking_rows: list[dict] = []
                rank_feature = rank_dir = None
                access_rankings: list[tuple[str, list[dict], dict]] = []
                combined: tuple[list[str], list[dict], int, int] | None = None
                coverage_rows: list[dict] = []
                registry_total = None
                rent_rows: list[dict] = []
                if pq.intent == "rent_filter":
                    rent_rows = repo.rent_filter(pq.budget_min or 0.0, pq.budget_max or NO_BUDGET_CAP)
                freshness_rows = freshness_report(conn) if self._asks_freshness(pq) else []
                if pq.intent == "data_coverage":
                    coverage_rows = A.coverage_report(conn)
                    registry_total = A.registry_size(conn) if coverage_rows else None
                if pq.intent == "ranking":
                    rank_feature, rank_dir = self._ranking_target(pq)
                    if rank_feature and rank_feature.startswith("access:"):
                        feats = [A.RANK_FEATURE[a] for a in rank_feature.split(":", 1)[1].split(",")]
                        for feat in feats:
                            rows, coverage = A.rank(conn, feat, pq.top_n + len(pq.excluded), pq.weak_end)
                            access_rankings.append((feat, self._without_excluded(rows, pq)[:pq.top_n], coverage))
                        if len(feats) >= 2 and self._wants_all(pq):
                            rows, measured_all = A.rank_combined(conn, feats, pq.top_n + len(pq.excluded),
                                                                 pq.weak_end)
                            rows = self._without_excluded(rows, pq)[:pq.top_n]
                            combined = (feats, rows, measured_all, access_rankings[0][2].get("total", 0))
                            access_rankings = []
                        rank_feature = None
                    elif rank_feature:
                        ranking_rows = self._without_excluded(
                            repo.rank(rank_feature, rank_dir, pq.top_n + len(pq.excluded)), pq)[:pq.top_n]
                access_features = self._access_features(pq)
                access_rows = A.fetch_values(conn, ids, access_features) if access_features and ids else {}
                sp["localities"] = len(profiles)
                sp["access_features"] = len(access_features)
                sp["rows"] = (len(profiles) + len(stats) + len(ranking_rows)
                              + sum(len(r) for _, r, _ in access_rankings)
                              + sum(len(v) for v in access_rows.values()))

            engine_items, engine_inputs, assumption, not_considered = [], None, None, []
            bhk_targets: list[tuple[str, str]] = []
            bhk_rows: dict[str, dict[str, int]] = {}
            if pq.bhk and pq.intent in ("locality_overview", "comparison") and pq.localities:
                with trace.span("retrieval.sql") as sp:
                    bhk_targets = [(r.name, r.locality_id) for r in pq.localities[:3]]
                    bhk_rows = repo.bhk_counts([lid for _, lid in bhk_targets], pq.bhk)
                    sp["bhk_rows"] = len(bhk_rows)
            engine_coverage: dict[str, int] | None = None
            engine_access: dict[str, dict] = {}
            engine_access_ids: dict[str, str] = {}
            engine_access_features: list[str] = []
            if self._needs_engine(pq):
                with trace.span("retrieval.engine") as sp:
                    engine_items, engine_inputs, assumption, not_considered, engine_coverage = self._run_engine(
                        conn, pq, city or repo.city_stats())
                    sp["results"] = len(engine_items)
                if pq.bhk and pq.intent == "recommendation" and engine_items:
                    with trace.span("retrieval.sql") as sp:
                        shown_names = [i.locality for i in engine_items[:min(pq.top_n, 5)]]
                        bhk_ids = A.ids_for_names(conn, shown_names)
                        bhk_targets = [(n, bhk_ids[n]) for n in shown_names if n in bhk_ids]
                        bhk_rows = repo.bhk_counts([lid for _, lid in bhk_targets], pq.bhk)
                        sp["bhk_rows"] = len(bhk_rows)
                asked = [a for a in pq.attributes if a in ACCESS_ATTRIBUTES]
                # The measured values behind the questionnaire's amenity priorities: the engine's
                # percentile fits come from them, so the answer shows (and cites) them.
                prio_features = [f for p in pq.priorities for f in PRIORITY_ACCESS_FEATURES.get(p, ())]
                explaining = pq.intent == "ranking_explanation" and pq.after_recommendation
                if engine_items and ((pq.intent == "recommendation" and (asked or prio_features))
                                     or (explaining and prio_features)):
                    # Context only: accessibility never re-orders the engine's results.
                    with trace.span("retrieval.sql") as sp:
                        engine_access_features = list(dict.fromkeys(
                            [A.RANK_FEATURE[a] for a in asked[:4]] + prio_features))
                        top = ([r.name for r in pq.localities[:2]] if explaining
                               else [i.locality for i in engine_items[:min(pq.top_n, 5)]])
                        engine_access_ids = A.ids_for_names(conn, top)
                        engine_access = A.fetch_values(conn, list(engine_access_ids.values()), engine_access_features)
                        sp["access_rows"] = sum(len(v) for v in engine_access.values())

            if k_future is not None:
                hits, k_ms = k_future.result()
                trace.spans.append(Span("retrieval.knowledge", k_ms, {"hits": len(hits), "parallel": True}))
            elif k_queries:
                with trace.span("retrieval.knowledge") as sp:
                    hits = self._search_knowledge(k_queries)
                    sp["hits"] = len(hits)
            else:
                hits = []
            direct = self._direct_knowledge(pq)
            hits = direct + [h for h in hits if h.chunk.chunk_id not in {d.chunk.chunk_id for d in direct}]
            outer["parallel"] = parallel

        # ---------------- context assembly -------------------------------
        with trace.span("context_assembly") as sp:
            ordered = [profiles[r.locality_id] for r in pq.localities if r.locality_id in profiles]
            for name in pq.registry_only:
                ev.add("constraint", "unavailable", name, "registry_only", "registry-only locality", None,
                       f"{name} is in the locality registry but has no rental listings or scores in NIVAAS",
                       "core.locality")
            if pq.intent == "ranking_explanation":
                fields = ["final_score", "final_rank", "listing_count"]
                for p in ordered[:2]:
                    E.add_profile(ev, p, stats.get(p.locality_id), fields)
                    plan["fields"][p.name] = fields
                # After a recommendation, "why is the first one top?" is about the
                # personalised match score, not the stored NIVAAS score.
                if engine_inputs and E.add_engine_explanation(ev, engine_items, engine_inputs,
                                                              [p.name for p in ordered[:2]]):
                    plan["engine_explained"] = True
                    for name, lid in engine_access_ids.items():
                        A.add_values(ev, name, engine_access.get(lid, {}), engine_access_features)
                elif len(ordered) >= 2:
                    E.add_comparison_facts(ev, ordered, stats, ["score"])
                if ordered and not plan.get("engine_explained"):
                    E.add_score_contributions(ev, ordered[:2])
            elif pq.intent in ("locality_overview", "comparison") and ordered:
                default = E.COMPARISON_DEFAULT_FIELDS if len(ordered) > 1 else E.OVERVIEW_FIELDS
                other_attrs = [a for a in pq.attributes if a not in ACCESS_ATTRIBUTES]
                if pq.summary:
                    fields = list(default)  # a recap covers the basics plus every topic discussed
                    other_attrs = list(dict.fromkeys(["rent", "availability", "score"] + other_attrs))
                elif (pq.unsupported or pq.attributes) and not other_attrs:
                    fields = []  # only accessibility / unsupported topics were asked about
                else:
                    fields = E.fields_for(other_attrs, default)
                # "Which suits a family better?": the lifestyle's own score, next to the engine's view.
                life_fields = E.LIFESTYLE_FIELDS.get(pq.lifestyle or "", []) if pq.intent == "comparison" else []
                fields = list(dict.fromkeys(fields + life_fields))
                for p in ordered[:3]:
                    E.add_profile(ev, p, stats.get(p.locality_id), fields)
                    plan["fields"][p.name] = fields
                if fields and len(ordered) > 1:
                    E.add_comparison_facts(ev, ordered, stats, other_attrs)
                if life_fields and len(ordered) > 1:
                    E.add_lifestyle_comparison(ev, ordered[:3], pq.lifestyle, life_fields)
                if access_features:
                    for p in ordered[:3]:
                        A.add_values(ev, p.name, access_rows.get(p.locality_id, {}), access_features)
                    if len(ordered) > 2:
                        A.add_comparison_many(ev, [p.name for p in ordered[:3]],
                                              [access_rows.get(p.locality_id, {}) for p in ordered[:3]],
                                              access_features)
                    elif len(ordered) > 1:
                        A.add_comparison(ev, ordered[0].name, ordered[1].name,
                                         access_rows.get(ordered[0].locality_id, {}),
                                         access_rows.get(ordered[1].locality_id, {}), access_features)
                E.add_budget_fit(ev, ordered, pq.budget_min, pq.budget_max)
                if len(ordered) == 1 and not pq.attributes and city:
                    E.add_city_context(ev, city)
            if pq.intent == "recommendation" or (pq.intent == "comparison" and engine_inputs):
                if engine_inputs:
                    limit = len(engine_items) if pq.intent == "comparison" else min(pq.top_n, 5)
                    E.add_engine_results(ev, engine_items, engine_inputs, limit, not_considered,
                                         explain=1 if pq.intent == "recommendation" and not pq.start else 0,
                                         first_rank=pq.start + 1 if pq.intent == "recommendation" else 1)
                    if pq.intent == "recommendation":
                        E.add_exclusions(ev, [r.name for r in pq.excluded])
                        plan["result_localities"] = [i.locality for i in engine_items[:5]]
                        plan["ranked_source"] = "engine"
                        plan["shown"] = pq.start + len(engine_items[:limit])
                    if pq.intent == "recommendation" and engine_coverage:
                        E.add_engine_coverage(ev, engine_coverage, len(engine_items[:limit]), pq.start)
                    if assumption:
                        plan["assumption"] = assumption
                    for name, lid in engine_access_ids.items():
                        A.add_values(ev, name, engine_access.get(lid, {}), engine_access_features)
            if pq.intent in ("recommendation", "comparison") and pq.unresolved:
                E.add_unresolved(ev, pq.unresolved, list(WORK_CLUSTER_LABELS.values()),
                                 ["student", "family", "couple", "young professional"])
            if pq.bhk and bhk_targets:
                E.add_bhk_counts(ev, pq.bhk, bhk_targets, bhk_rows)
            if pq.intent == "ranking" and pq.excluded:
                E.add_exclusions(ev, [r.name for r in pq.excluded])
            if pq.intent == "ranking" and rank_feature:
                E.add_ranking(ev, rank_feature, "ASC" if (rank_dir or RANKABLE_FEATURES[rank_feature]).upper() == "ASC" else "DESC",
                              ranking_rows, MIN_LISTINGS_FOR_RANKING)
                plan["result_localities"] = [r["name"] for r in ranking_rows[:5]]
                plan["ranked_source"] = "ranking"
            if combined:
                feats, rows, measured_all, total = combined
                A.add_combined_ranking(ev, feats, rows, measured_all, total, pq.weak_end)
                plan["result_localities"] = [r["name"] for r in rows[:5]]
                plan["ranked_source"] = "ranking"
            if pq.intent == "rent_filter":
                shown = E.add_rent_filter(ev, rent_rows, pq.budget_min, pq.budget_max, pq.include_small)
                plan["result_localities"] = shown[:5]
                plan["ranked_source"] = "rent_filter"
            if pq.intent == "data_coverage":
                A.add_coverage(ev, coverage_rows, MIN_LISTINGS_FOR_RANKING, list(UNSUPPORTED_ATTRIBUTES),
                               [r.locality_id for r in pq.localities], registry_total)
            for feat, rows, coverage in access_rankings:
                A.add_ranking(ev, feat, rows, coverage, pq.weak_end)
                if not plan.get("result_localities"):
                    plan["result_localities"] = [r["name"] for r in rows[:5]]
                    plan["ranked_source"] = "ranking"
            for attr in pq.unsupported:
                E.add_unavailable(ev, attr, [p.name for p in ordered] or None)
            if freshness_rows:
                E.add_freshness(ev, freshness_rows)
            if city_rent:
                E.add_city_rent(ev, city_rent)
            E.add_knowledge(ev, hits)
            E.add_rent_period(ev)
            sp["evidence_items"] = len(ev)
            sp["knowledge_items"] = len(hits)
        return plan

    @staticmethod
    def _asks_freshness(pq: ParsedQuery) -> bool:
        return pq.freshness and pq.intent == "methodology" and not pq.localities

    def _direct_knowledge(self, pq: ParsedQuery) -> list:
        ids = SCORE_DIFFERENCE_CHUNKS if pq.score_difference else (
            ["data_coverage#freshness"] if self._asks_freshness(pq) else [])
        if not ids and pq.intent == "methodology" and pq.reliability and not pq.localities:
            ids = ["data_coverage#sample-size-and-reliability"]
        if not ids and pq.intent == "methodology" and pq.intent_reason == RECOMMENDATION_PROCESS_REASON:
            # "what goes into a recommendation?": the section that defines the engine, plus BM25's top 2
            ids = [RECOMMENDATION_ENGINE_CHUNK]
        if not ids:
            return []
        from backend.app.rag.knowledge import KnowledgeHit

        chunks = [self.knowledge.by_id(c) for c in ids]
        return [KnowledgeHit(c, 1.0, "direct") for c in chunks if c is not None]

    def _timed_knowledge(self, queries):
        import time

        t0 = time.perf_counter()
        hits = self._search_knowledge(queries)
        return hits, (time.perf_counter() - t0) * 1000

    @staticmethod
    def _needs_engine(pq: ParsedQuery) -> bool:
        if pq.intent == "recommendation":
            return True
        if pq.intent == "ranking_explanation" and pq.after_recommendation and pq.localities:
            return True
        # Factual comparisons ("which has more listings?") don't need the engine;
        # suitability questions with a user constraint do.
        return pq.intent == "comparison" and len(pq.localities) >= 2 and bool(
            pq.budget_qualitative or pq.budget_max or pq.lifestyle or pq.work_area)

    @staticmethod
    def _without_excluded(rows: list[dict], pq: ParsedQuery) -> list[dict]:
        excluded = {r.name for r in pq.excluded}
        return [r for r in rows if r.get("name") not in excluded]

    @staticmethod
    def _wants_all(pq: ParsedQuery) -> bool:
        """Several accessibility topics in one ranking question are a joint condition
        ("hospitals and grocery stores nearby"), unless the user asks for separate lists."""
        return not re.search(r"\b(or|either|separately|each)\b", pq.normalized)

    @staticmethod
    def _access_features(pq: ParsedQuery) -> list[str]:
        """Accessibility features to show for the localities in an overview/comparison."""
        if pq.intent not in ("locality_overview", "comparison") or not pq.localities:
            return []
        asked = [a for a in pq.attributes if a in ACCESS_ATTRIBUTES]
        if asked:
            return list(dict.fromkeys(f for a in asked for f in A.ATTRIBUTE_FEATURES[a]))
        if pq.attributes or pq.unsupported:
            return []
        return list(A.OVERVIEW_ACCESS_FIELDS)

    @staticmethod
    def _ranking_target(pq: ParsedQuery) -> tuple[str | None, str | None]:
        """Feature to rank by. Accessibility rankings come back as "access:<attr>[,<attr>]"."""
        first = next((a for a in pq.attributes if a in ATTRIBUTE_TO_FEATURE or a in ACCESS_ATTRIBUTES), None)
        # "Rank localities by metro access": the verb "rank" also marks the score
        # attribute, but the ranking is on the accessibility topic.
        if (first == "score" and any(a in ACCESS_ATTRIBUTES for a in pq.attributes)
                and not re.search(r"\b(scores?|ratings?|overall|nivaas)\b", pq.normalized)):
            first = next(a for a in pq.attributes if a in ACCESS_ATTRIBUTES)
        if first in ACCESS_ATTRIBUTES:
            attrs = [a for a in pq.attributes if a in ACCESS_ATTRIBUTES][:3]
            return "access:" + ",".join(attrs), None
        supported = [a for a in pq.attributes if a in ATTRIBUTE_TO_FEATURE]
        if not supported:
            return (None, None) if pq.unsupported else ("final_score", "desc")
        feature = ATTRIBUTE_TO_FEATURE[supported[0]]
        t = pq.normalized
        if feature == "avg_rent":
            expensive = re.search(r"\b(highest|most expensive|costliest|priciest|expensive)\b", t)
            return feature, "desc" if expensive else "asc"
        if feature == "density_score" and re.search(r"\b(quiet|quietest|calm|calmest|peaceful|least)\b", t):
            return feature, "asc"
        return feature, pq.ranking_direction or RANKABLE_FEATURES[feature].lower()

    def _run_engine(self, conn, pq: ParsedQuery, city: dict[str, Any]):
        """Call the existing recommendation engine. NivBot never re-ranks its output."""
        assumption = None
        min_b = pq.budget_min or 0.0
        assumed = False
        if pq.budget_max:
            max_b = pq.budget_max
        elif pq.budget_qualitative and pq.intent == "recommendation" and city.get("median_locality_avg_rent"):
            max_b = round(city["median_locality_avg_rent"])
            assumed = True
            assumption = (f"No budget amount was given, so the engine used the median of locality average rents "
                          f"(₹{max_b:,.0f}/month) as the ceiling")
        else:
            max_b = NO_BUDGET_CAP
        lifestyle = pq.lifestyle or ""
        priority = pq.priority or ""
        work = pq.work_area or ""
        service = RecommendationService(RecommendationRepository(conn))
        page = max(pq.top_n, 5)
        if pq.intent in ("comparison", "ranking_explanation"):
            limit = 1000
        else:
            limit = min(pq.start + page + len(pq.excluded), 1000)
        # BHK is deliberately not passed: it is evidence only (listing counts), never a ranking input.
        # A questionnaire search (two priorities, a typed or picked destination) is re-run
        # exactly as POST /recommend runs it, so NivBot explains the same ranking.
        destination = None
        if pq.priorities or pq.destination_id or pq.destination_text:
            from backend.app.services.places import resolve_destination

            if pq.destination_id or pq.destination_text:
                destination = resolve_destination(conn, pq.destination_id, pq.destination_text or work or None)
        result = service.recommend(min_budget=min_b, max_budget=max_b, work=work, priority=priority,
                                   lifestyle=lifestyle, bhk=None, limit=limit,
                                   priorities=list(pq.priorities) or None,
                                   destination=destination,
                                   amenities=load_index(conn), anchors=load_anchors(conn))
        items = list(result.items)
        # Exclusions remove localities from the engine's list; the order of the rest is the engine's.
        excluded = {r.name for r in pq.excluded}
        if pq.intent == "comparison":
            wanted = {r.name for r in pq.localities}
            items = [i for i in items if i.locality in wanted]
        else:
            items = [i for i in items if i.locality not in excluded]
        if pq.intent == "recommendation" and pq.start:
            items = items[pq.start:]
        inputs = _engine_inputs_display(min_b, max_b, lifestyle, priority, work, assumed,
                                        list(pq.priorities), destination)
        coverage = None
        if pq.intent == "recommendation":
            skipped = 0
            if max_b < MIN_LISTINGS_BUDGET_CAP:
                rows = RecommendationRepository(conn).fetch_candidates(min_b, max_b)
                skipped = sum(1 for r in rows if int(r["listing_count"]) < MIN_LISTINGS)
            coverage = {"candidates": int(result.candidates or 0), "skipped_low_sample": skipped}
        return items, inputs, assumption, list(result.not_considered or []), coverage


_PIPELINE: NivBotPipeline | None = None


def get_pipeline() -> NivBotPipeline:
    global _PIPELINE
    if _PIPELINE is None:
        from backend.app.config import settings

        _PIPELINE = NivBotPipeline(settings)
    return _PIPELINE
