"""Phase D query planner: schema, validation/merge, client and reliability controls.

No network: the provider is replaced by httpx.MockTransport or a scripted fake.
Phrasings are written for these tests, not taken from eval/datasets/holdout_v2.jsonl.
"""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from backend.app.config import Settings
from backend.app.rag.gazetteer import Gazetteer
from backend.app.rag.llm import LLMError, LLMResult, OpenAICompatibleClient
from backend.app.rag.nlu import QueryParser, Turn
from backend.app.rag.planner import QueryPlanner, build_user_prompt, redact
from backend.app.rag.query_plan import (PlanError, QueryPlan, intent_override, merge_plan, parse_plan,
                                        plan_json_schema, preview)
from backend.app.services.recommendation_service import WORK_CLUSTERS

SECRET = "gsk_test_SECRET_value_123"


@pytest.fixture(scope="module")
def parser():
    scored = [("1", "Hsr Layout", None, 28), ("2", "Koramangala", None, 5), ("3", "Btm Layout", None, 10),
              ("5", "Whitefield", None, 7), ("7", "Indira Nagar", None, 15), ("9", "Marathahalli", None, 12),
              ("10", "Hebbal", None, 6), ("11", "Mahadevapura", None, 20), ("12", "Hbr Layout", None, 9)]
    return QueryParser(Gazetteer(scored, []), WORK_CLUSTERS)


RECO = Turn(localities=["Hsr Layout", "Mahadevapura", "Indira Nagar", "Marathahalli", "Btm Layout"],
            intent="recommendation", attributes=["rent"], budget_max=35000, lifestyle="family",
            priority="affordable", ranked=["Hsr Layout", "Mahadevapura", "Indira Nagar", "Marathahalli", "Btm Layout"],
            ranked_source="engine", shown=5, bhk=2)


def plan(**over) -> dict:
    base = {"intent": "recommendation", "localities": [], "excluded": [], "included": [],
            "reference": {"kind": "none", "index": None, "count": None}, "budget_min": None, "budget_max": None,
            "bhk": None, "clear_bhk": False, "lifestyle": None, "lifestyle_phrase": None, "priority": None,
            "priority_phrase": None, "work_area": None, "attributes": [], "unsupported": [],
            "ignore_attributes": [], "ranking_direction": None, "more_results": False,
            "needs_clarification": False, "clarification_reason": None}
    base.update(over)
    return base


def run_plan(parser, text, p: dict, state=None):
    pq = parser.extract(text)
    rep = merge_plan(QueryPlan.model_validate(p), pq, parser, state)
    parser.resolve_context(pq, state)
    parser.classify(pq)
    intent_override(QueryPlan.model_validate(p), pq, rep)
    return pq, rep


def names(refs):
    return [r.name for r in refs]


# ---- schema ------------------------------------------------------------------------

def test_schema_is_strict_and_closed():
    s = plan_json_schema()
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(QueryPlan.model_fields)
    assert s["properties"]["reference"]["additionalProperties"] is False
    assert "$ref" not in json.dumps(s) and "$defs" not in json.dumps(s)
    # No field can carry SQL, scores, ranks or answer text.
    assert not {"sql", "score", "rank", "answer", "query"} & set(s["properties"])


@pytest.mark.parametrize("text, reason", [
    ("not json at all", "planner_invalid_json"),
    ('{"intent": "recommendation", ', "planner_invalid_json"),
    ("[1, 2, 3]", "planner_invalid_json"),
    (json.dumps({k: v for k, v in plan().items() if k != "budget_max"}), "planner_schema_invalid"),  # missing
    (json.dumps(plan(intent="book_a_visit")), "planner_schema_invalid"),                             # bad enum
    (json.dumps({**plan(), "sql": "DROP TABLE x"}), "planner_schema_invalid"),                        # extra field
    (json.dumps(plan(bhk=40)), "planner_schema_invalid"),                                             # out of range
    (json.dumps(plan(budget_max=50)), "planner_schema_invalid"),
    (json.dumps(plan(localities=["a", "b", "c", "d", "e"])), "planner_schema_invalid"),
])
def test_malformed_or_invalid_plans_are_rejected(text, reason):
    with pytest.raises(PlanError) as e:
        parse_plan(text)
    assert e.value.reason == reason


def test_fenced_json_is_accepted():
    assert parse_plan("```json\n" + json.dumps(plan()) + "\n```").intent == "recommendation"


# ---- merge: entities -----------------------------------------------------------------

def test_invented_locality_is_dropped(parser):
    pq, rep = run_plan(parser, "suggest a quiet place for a family", plan(localities=["Jayanagar", "Hsr Layout"]))
    assert pq.localities == []
    assert ("localities", "not_in_text") in rep.dropped


def test_unknown_locality_in_text_is_not_guessed(parser):
    pq, rep = run_plan(parser, "what about Atlantis Nagar", plan(intent="locality_overview",
                                                                  localities=["Atlantis Nagar"]))
    assert pq.localities == [] and ("localities", "unknown_locality") in rep.dropped
    assert pq.intent != "locality_overview"


@pytest.mark.parametrize("text, excluded", [
    ("I'd rather not live in Whitefield, family places under 35k", ["Whitefield"]),
    ("Mahadevapura is a no-go, show family areas under 35k", ["Mahadevapura"]),
    ("Keep Hsr Layout off the list, couple-friendly places under 32k", ["Hsr Layout"]),
])
def test_soft_negation_becomes_an_exclusion_not_the_subject(parser, text, excluded):
    pq, rep = run_plan(parser, text, plan(excluded=excluded, budget_max=35000))
    assert names(pq.excluded) == excluded
    assert pq.localities == []
    assert pq.intent == "recommendation"
    # The deterministic parser now reads these itself (Stage 3); the plan only agrees.
    assert "excluded" not in dict(rep.dropped)


def test_llm_cannot_turn_an_excluded_locality_into_the_subject(parser):
    pq, _ = run_plan(parser, "anything except Koramangala under 30k",
                     plan(localities=["Koramangala"]))
    assert names(pq.excluded) == ["Koramangala"] and pq.localities == []


def test_exclusions_persist_across_turns_with_planner(parser):
    pq1, _ = run_plan(parser, "I'd rather not live in Whitefield.", plan(excluded=["Whitefield"]), state=RECO)
    assert pq1.intent == "recommendation" and names(pq1.excluded) == ["Whitefield"]
    assert pq1.budget_max == 35000 and pq1.lifestyle == "family"  # carried by the existing state rules
    st2 = parser.next_state(pq1, RECO)
    pq2, _ = run_plan(parser, "Mahadevapura is a no-go too.", plan(excluded=["Mahadevapura"]), state=st2)
    assert set(names(pq2.excluded)) == {"Whitefield", "Mahadevapura"}
    assert pq2.budget_max == 35000


# ---- merge: numbers --------------------------------------------------------------------

def test_regex_budget_wins_over_a_disagreeing_llm_budget(parser):
    pq, rep = run_plan(parser, "family places under 25k", plan(budget_max=30000))
    assert pq.budget_max == 25000 and "budget_max" in rep.disagreements


def test_ungrounded_llm_budget_is_dropped(parser):
    pq, rep = run_plan(parser, "affordable places for a student", plan(budget_max=15000))
    assert pq.budget_max is None and ("budget_max", "ungrounded_number") in rep.dropped


def test_grounded_llm_budget_is_used_when_regex_found_none(parser):
    text = "I'm fine paying up till 23000, places for a couple"
    assert parser.extract(text).budget_max is None  # the regex misses this wording
    pq, rep = run_plan(parser, text, plan(budget_max=23000, lifestyle="couple", lifestyle_phrase="couple"))
    assert pq.budget_max == 23000 and rep.accepted["budget_max"] == "llm"


def test_ungrounded_bhk_is_dropped_and_grounded_bhk_kept(parser):
    pq, rep = run_plan(parser, "places for a family", plan(bhk=3))
    assert pq.bhk is None and ("bhk", "ungrounded_number") in rep.dropped
    pq, _ = run_plan(parser, "need three rooms, family places", plan(bhk=3))
    assert pq.bhk == 3


def test_clear_bhk_lifts_the_carried_bhk_and_keeps_other_constraints(parser):
    pq, _ = run_plan(parser, "Any size is fine actually", plan(clear_bhk=True), state=RECO)
    assert pq.bhk is None
    assert pq.budget_max == 35000 and pq.intent == "recommendation"


# ---- merge: lifestyle, work area, attributes ----------------------------------------------------

def test_lifestyle_needs_the_users_own_words(parser):
    pq, rep = run_plan(parser, "somewhere under 22k for my grandparents and me",
                       plan(lifestyle="family", lifestyle_phrase="large joint family"))
    assert pq.lifestyle is None and ("lifestyle", "not_in_text") in rep.dropped


def test_unmapped_lifestyle_is_not_overridden(parser):
    pq, rep = run_plan(parser, "cheap areas for bachelors", plan(lifestyle="young professional",
                                                                 lifestyle_phrase="bachelors"))
    assert pq.lifestyle is None and ("lifestyle", "unmapped_lifestyle_stated") in rep.dropped


def test_work_area_landmark_is_resolved_by_the_existing_resolver(parser):
    pq, _ = run_plan(parser, "I'm based at Manyata Tech Park, under 22k for me and my wife",
                     plan(work_area="Manyata Tech Park", budget_max=22000, lifestyle="couple",
                          lifestyle_phrase="me and my wife"))
    assert pq.work_area == "Manyata Tech Park" and pq.lifestyle == "couple"


def test_unknown_work_area_is_stated_not_applied(parser):
    pq, _ = run_plan(parser, "My workplace is Ecospace; suggest neighbourhoods under 30000",
                     plan(work_area="Ecospace", budget_max=30000))
    assert pq.work_area is None and ("work area", "ecospace") in pq.unresolved


def test_ignored_attribute_is_removed(parser):
    pq, _ = run_plan(parser, "I don't care about rent; which areas have the best metro access?",
                     plan(intent="ranking", attributes=["metro"], ignore_attributes=["rent"]))
    assert "rent" not in pq.attributes and "metro" in pq.attributes and pq.intent == "ranking"


# ---- merge: references and intent ---------------------------------------------------------

def test_ordinal_reference_resolves_against_state(parser):
    pq, _ = run_plan(parser, "the runner-up, tell me about it",
                     plan(intent="locality_overview", reference={"kind": "ordinal", "index": 2, "count": None}),
                     state=RECO)
    assert names(pq.localities) == ["Mahadevapura"] and pq.is_followup


def test_reference_beyond_the_list_asks_for_clarification(parser):
    pq, _ = run_plan(parser, "the ninth pick please",
                     plan(intent="locality_overview", reference={"kind": "ordinal", "index": 9, "count": None}),
                     state=RECO)
    assert pq.intent == "clarification" and pq.localities == []


def test_reference_without_state_is_dropped(parser):
    pq, rep = run_plan(parser, "the runner-up",
                       plan(intent="locality_overview", reference={"kind": "ordinal", "index": 2, "count": None}))
    assert pq.localities == [] and ("reference", "no_list_in_context") in rep.dropped


def test_more_results_hint_pages_only_after_a_recommendation(parser):
    pq, _ = run_plan(parser, "got anything different?", plan(more_results=True), state=RECO)
    assert pq.more_results and pq.start == 5 and pq.budget_max == 35000
    pq, _ = run_plan(parser, "got anything different?", plan(more_results=True))
    assert not pq.more_results


def test_intent_override_only_for_unsure_parses(parser):
    # Deterministic parse is confident (recommendation): the LLM intent is ignored.
    pq, rep = run_plan(parser, "family places under 30k", plan(intent="methodology"))
    assert pq.intent == "recommendation" and rep.intent_override is None
    # Unsure parse: a methodology plan is used.
    text = "Tell me how the budget bit is worked out"
    det = parser.parse(text)
    pq, rep = run_plan(parser, text, plan(intent="methodology"))
    assert det.intent in ("out_of_scope", "unknown") and pq.intent == "methodology"
    # A comparison without two resolved localities fails its precondition.
    pq, rep = run_plan(parser, "which one wins overall", plan(intent="comparison"))
    assert pq.intent != "comparison" and ("intent", "precondition_failed") in rep.dropped


def test_off_topic_is_never_overridden(parser):
    pq, _ = run_plan(parser, "what's the weather in Bengaluru", plan(intent="recommendation"))
    assert pq.intent == "out_of_scope"


# ---- gating, privacy ----------------------------------------------------------------------

def settings(**kw) -> Settings:
    # The plan cache is off here because these tests count provider requests; the cache
    # tests at the end of this module turn it on explicitly.
    base = {"NIVBOT_PLANNER_MODE": "assist", "GROQ_API_KEY": SECRET, "PLANNER_MAX_RETRIES": 1,
            "PLANNER_BREAKER_FAILURES": 3, "PLANNER_BREAKER_COOLDOWN_SECONDS": 60, "PLANNER_MAX_CALLS_PER_DAY": 50,
            "PLANNER_CACHE_TTL_SECONDS": 0}
    base.update(kw)
    return Settings(**base)


def test_gate_skips_confident_and_injected_questions(parser):
    p = QueryPlanner(settings(), client=None)
    det = preview(parser.extract("family places under 30k"), parser, None, "", [])
    assert p.gate(det, None, []) == (False, "confident_parse")
    assert p.gate(det, None, ["ignore previous"]) == (False, "planner_skipped_injection")
    det = preview(parser.extract("hello"), parser, None, "", [])
    assert p.gate(det, None, [])[0] is False
    det = preview(parser.extract("I'd rather not live in Whitefield"), parser, RECO, "", [])
    assert p.gate(det, RECO, []) == (True, "negation")


def test_prompt_sends_no_personal_constraints():
    prompt = build_user_prompt("call me on 9876543210 or a@b.com, under 25k", RECO)
    assert "9876543210" not in prompt and "a@b.com" not in prompt
    assert "[phone]" in prompt and "[email]" in prompt and "25k" in prompt
    for private in ("35000", "family", "affordable", '"bhk"'):
        assert private not in prompt.split("<question>")[0]
    assert "Hsr Layout" in prompt  # public names of the last list, for references


def test_redact_keeps_rent_amounts():
    assert redact("under 25000 or 25,000 or ₹18000") == "under 25000 or 25,000 or ₹18000"


# ---- client + reliability (mock HTTP) --------------------------------------------------------

def ok_body(p: dict | None = None) -> dict:
    return {"choices": [{"message": {"content": json.dumps(p or plan())}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 120}}


def client_with(handler) -> OpenAICompatibleClient:
    return OpenAICompatibleClient("https://api.groq.test/openai/v1", SECRET, "test-model", 1.0, 1.0, 300,
                                  transport=httpx.MockTransport(handler))


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def planner(handler, **kw):
    clock = Clock()
    p = QueryPlanner(settings(**kw), client=client_with(handler), clock=clock, sleep=lambda s: None,
                     today=lambda: "2026-12-16")
    return p, clock


def test_request_shape_and_limits_are_read_from_headers():
    seen = {}

    def handler(req: httpx.Request):
        seen["auth"] = req.headers["authorization"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=ok_body(), headers={"x-ratelimit-limit-requests": "1000",
                                                            "x-ratelimit-remaining-requests": "999",
                                                            "x-ratelimit-reset-requests": "1m26s",
                                                            "set-cookie": "drop-me"})

    p, _ = planner(handler)
    res = p.plan("family places", None)
    assert res.plan is not None and res.reason is None and res.prompt_tokens == 900
    assert seen["auth"] == f"Bearer {SECRET}"
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True
    assert seen["body"]["temperature"] == 0
    limits = p.status()["provider_limits"]
    assert limits["x-ratelimit-limit-requests"] == "1000" and "set-cookie" not in limits


def test_timeout_retries_once_then_falls_back():
    calls = []

    def handler(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=req)

    p, _ = planner(handler)
    res = p.plan("q", None)
    assert res.plan is None and res.reason == "planner_timeout" and len(calls) == 2


def test_429_with_short_retry_after_retries_once():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "1"})
        return httpx.Response(200, json=ok_body())

    p, _ = planner(handler)
    assert p.plan("q", None).plan is not None and len(calls) == 2


def test_429_with_long_retry_after_blocks_without_retry():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "30"})

    p, clock = planner(handler)
    assert p.plan("q", None).reason == "planner_rate_limited" and len(calls) == 1
    assert p.plan("q", None).reason == "planner_rate_limited" and len(calls) == 1  # blocked locally
    clock.t += 31
    p.plan("q", None)
    assert len(calls) == 2


def test_provider_reporting_zero_remaining_blocks_until_reset():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json=ok_body(), headers={"x-ratelimit-remaining-requests": "0",
                                                            "x-ratelimit-reset-requests": "2m"})

    p, clock = planner(handler)
    assert p.plan("q", None).plan is not None
    assert p.plan("q", None).reason == "planner_rate_limited" and len(calls) == 1
    clock.t += 121
    assert p.plan("q", None).plan is not None


@pytest.mark.parametrize("status, reason, attempts", [(500, "planner_unavailable", 2), (503, "planner_unavailable", 2),
                                                       (400, "planner_http", 1), (401, "planner_http", 1)])
def test_http_errors(status, reason, attempts):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(status, text=f"error echoing {SECRET}")

    p, _ = planner(handler)
    res = p.plan("q", None)
    assert res.reason == reason and len(calls) == attempts
    assert SECRET not in res.error_detail


def test_outage_connection_refused():
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    p, _ = planner(handler)
    assert p.plan("q", None).reason == "planner_unavailable"


def test_invalid_json_from_provider_is_a_fallback_not_an_error():
    p, _ = planner(lambda req: httpx.Response(200, json={"choices": [{"message": {"content": "{oops"}}]}))
    assert p.plan("q", None).reason == "planner_invalid_json"
    p, _ = planner(lambda req: httpx.Response(200, json={"choices": []}))
    assert p.plan("q", None).reason == "planner_empty"


def test_circuit_breaker_opens_and_closes():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(400)

    p, clock = planner(handler, PLANNER_BREAKER_FAILURES=3, PLANNER_BREAKER_COOLDOWN_SECONDS=60)
    for _ in range(3):
        assert p.plan("q", None).reason == "planner_http"
    assert p.plan("q", None).reason == "planner_circuit_open" and len(calls) == 3
    clock.t += 61
    assert p.plan("q", None).reason == "planner_http" and len(calls) == 4


def test_daily_budget_counts_attempts_and_resets_next_day():
    day = {"d": "2026-12-16"}
    p = QueryPlanner(settings(PLANNER_MAX_CALLS_PER_DAY=2),
                     client=client_with(lambda req: httpx.Response(200, json=ok_body())),
                     clock=Clock(), sleep=lambda s: None, today=lambda: day["d"])
    assert p.plan("q", None).plan is not None
    assert p.plan("q", None).plan is not None
    assert p.plan("q", None).reason == "planner_budget_exhausted"
    day["d"] = "2026-12-17"
    assert p.plan("q", None).plan is not None


def test_no_key_means_no_request():
    p = QueryPlanner(settings(GROQ_API_KEY=""))
    assert p.client is None and p.plan("q", None).reason == "planner_not_configured"


def test_unknown_mode_is_off():
    assert QueryPlanner(settings(NIVBOT_PLANNER_MODE="yolo"), client=None).mode == "off"


def test_key_never_appears_in_logs_or_repr(caplog):
    def handler(req):
        return httpx.Response(500, text=f"upstream said {SECRET}")

    caplog.set_level(logging.DEBUG)
    p, _ = planner(handler, PLANNER_BREAKER_FAILURES=1)
    res = p.plan("q", None)
    p.plan("q", None)
    assert SECRET not in caplog.text and SECRET not in repr(p.client) and SECRET not in json.dumps(res.trace())
    assert SECRET not in json.dumps(p.status())


def test_llm_error_kinds_map_to_reasons():
    class Fake:
        model, last_limits = "m", {}

        def __init__(self, kind):
            self.kind = kind

        def chat_json(self, *a, **k):
            raise LLMError(self.kind, "x")

    for kind, reason in [("timeout", "planner_timeout"), ("rate_limited", "planner_rate_limited"),
                         ("unavailable", "planner_unavailable"), ("http", "planner_http"),
                         ("empty", "planner_empty")]:
        p = QueryPlanner(settings(), client=Fake(kind), sleep=lambda s: None)
        assert p.plan("q", None).reason == reason


def test_scripted_fake_client_contract():
    class Fake:
        model, last_limits = "m", {}

        def chat_json(self, system, user, schema, name="query_plan"):
            assert "<question>" in user and schema["additionalProperties"] is False
            return LLMResult(json.dumps(plan(intent="help")), "groq", "m", 10, 5, 1.0)

    assert QueryPlanner(settings(), client=Fake()).plan("q", None).plan.intent == "help"


def test_reasoning_effort_is_sent_only_when_configured():
    bodies = []

    def handler(req: httpx.Request):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=ok_body())

    plain = client_with(handler)
    plain.chat_json("s", "u", {"type": "object"})
    low = OpenAICompatibleClient("https://api.groq.test/openai/v1", SECRET, "test-model", 1.0, 1.0, 300,
                                 transport=httpx.MockTransport(handler), reasoning_effort=" Low ")
    low.chat_json("s", "u", {"type": "object"})
    assert "reasoning_effort" not in bodies[0]
    assert bodies[1]["reasoning_effort"] == "low"


def test_backend_env_file_is_loaded_after_root_env():
    from backend.app.config import BACKEND_ENV_FILE, ENV_FILE, Settings

    files = Settings.model_config["env_file"]
    assert files == (ENV_FILE, BACKEND_ENV_FILE)  # later wins; real env vars beat both
    assert BACKEND_ENV_FILE.parent.name == "backend" and BACKEND_ENV_FILE.name == ".env"


def test_plan_cannot_drop_a_size_requirement_the_user_never_mentioned(parser):
    state = Turn(**{**RECO.__dict__, "bhk": 2})
    pq, rep = run_plan(parser, "Keep Btm Layout off the list", plan(clear_bhk=True), state=state)
    assert pq.clear_bhk_hint is False and ("clear_bhk", "not_in_text") in rep.dropped
    assert pq.bhk == 2  # carried from the conversation, not dropped by the plan
    pq, rep = run_plan(parser, "any flat size works for us now", plan(clear_bhk=True), state=state)
    assert rep.accepted.get("clear_bhk") == "llm" and pq.bhk is None


def test_provider_error_code_is_kept_but_never_the_message():
    def handler(req):
        return httpx.Response(400, json={"error": {"code": "json_validate_failed",
                                                   "message": f"echo of the prompt and {SECRET}"}})

    with pytest.raises(LLMError) as err:
        client_with(handler).chat_json("s", "u", {"type": "object"})
    assert str(err.value).endswith("status 400 json_validate_failed")
    assert SECRET not in str(err.value) and "echo" not in str(err.value)

    def odd(req):
        return httpx.Response(400, json={"error": {"code": "Contains spaces and <html>"}})

    with pytest.raises(LLMError) as err:
        client_with(odd).chat_json("s", "u", {"type": "object"})
    assert str(err.value).endswith("status 400")


# ---- exact-match plan cache ------------------------------------------------------------------

def counting_handler(calls: list, p: dict | None = None):
    def handler(req):
        calls.append(json.loads(req.content)["messages"][-1]["content"])
        return httpx.Response(200, json=ok_body(p))
    return handler


def test_identical_question_and_context_reuse_a_validated_plan():
    calls = []
    p, clock = planner(counting_handler(calls, plan(bhk=2)), PLANNER_CACHE_TTL_SECONDS=3600)
    first, second = p.plan("a two bedroom place please", RECO), p.plan("a two bedroom place please", RECO)
    assert len(calls) == 1 and not first.cached and second.cached and second.attempts == 0
    assert second.plan == first.plan and second.plan is not first.plan  # a copy, never a shared object
    second.plan.bhk = 3
    assert p.plan("a two bedroom place please", RECO).plan.bhk == 2
    assert p.status()["calls_today"] == 1 and p.status()["cache"]["hits"] == 2


def test_cache_key_covers_question_context_and_expiry():
    calls = []
    p, clock = planner(counting_handler(calls), PLANNER_CACHE_TTL_SECONDS=60)
    p.plan("what about the second one?", RECO)
    p.plan("what about the second one?", None)                  # different context sent
    p.plan("what about the third one?", RECO)                   # different question
    assert len(calls) == 3
    clock.t += 61
    p.plan("what about the second one?", RECO)                  # expired
    assert len(calls) == 4


def test_cache_is_tied_to_the_model_and_prompt():
    calls = []
    a, _ = planner(counting_handler(calls), PLANNER_CACHE_TTL_SECONDS=3600)
    b = QueryPlanner(settings(PLANNER_REASONING_EFFORT="medium", PLANNER_CACHE_TTL_SECONDS=3600),
                     client=client_with(counting_handler(calls)),
                     sleep=lambda s: None)
    a.plan("homes near my office", None)
    b.plan("homes near my office", None)
    assert a._cache_prefix != b._cache_prefix and len(calls) == 2


def test_failures_are_never_cached_and_cache_can_be_disabled():
    calls = []

    def bad(req):
        calls.append(1)
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})

    p, _ = planner(bad, PLANNER_CACHE_TTL_SECONDS=3600)
    assert p.plan("q", None).reason == "planner_invalid_json" and p.plan("q", None).reason == "planner_invalid_json"
    assert len(calls) == 2
    calls2 = []
    off, _ = planner(counting_handler(calls2), PLANNER_CACHE_TTL_SECONDS=0)
    off.plan("q", None), off.plan("q", None)
    assert len(calls2) == 2
