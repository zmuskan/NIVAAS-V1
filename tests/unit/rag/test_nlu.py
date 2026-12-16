import pytest

from backend.app.rag.gazetteer import Gazetteer
from backend.app.rag.nlu import QueryParser, Turn, extract_budget

WORK_CLUSTERS = {
    "whitefield": ["Whitefield", "Kadugodi"],
    "electronic_city": ["Electronics City", "Electronic City Phase 1"],
    "koramangala": ["Koramangala", "Hsr Layout", "Btm Layout"],
}


@pytest.fixture(scope="module")
def parser():
    scored = [
        ("1", "Hsr Layout", "HSR Layout", 28),
        ("2", "Koramangala", "Koramangala", 5),
        ("3", "Btm Layout", "BTM Layout", 10),
        ("4", "Btm Layout 2Nd Stage", "BTM Layout", 3),
        ("5", "Whitefield", "Whitefield", 7),
        ("6", "Electronics City", "Electronic City", 9),
        ("7", "Indira Nagar", None, 15),
        ("8", "Kadugodi", None, 9),
    ]
    return QueryParser(Gazetteer(scored, ["Ward 87", "Bangalore", "Jayanagar 4th Block"]), WORK_CLUSTERS)


def names(pq):
    return [r.name for r in pq.localities]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Compare HSR Layout and Koramangala", ["Hsr Layout", "Koramangala"]),
        ("hsr vs koramangla", ["Hsr Layout", "Koramangala"]),  # alias + typo
        ("Tell me about BTM layout 2nd stage", ["Btm Layout 2Nd Stage"]),  # longest match
        ("indiranagar or e city?", ["Indira Nagar", "Electronics City"]),
        ("what is a good locality in bangalore", []),  # generic words never match
    ],
)
def test_entity_resolution(parser, text, expected):
    assert names(parser.parse(text)) == expected


def test_registry_only_locality_is_reported(parser):
    pq = parser.parse("How is Jayanagar 4th Block?")
    assert pq.localities == []
    assert pq.registry_only == ["Jayanagar 4th Block"]


@pytest.mark.parametrize(
    "text, intent",
    [
        ("hello", "greeting"),
        ("what can you do?", "help"),
        ("Compare HSR Layout and Koramangala.", "comparison"),
        ("Which Bangalore locality is suitable for someone with a limited rental budget?", "recommendation"),
        ("Which localities have better metro accessibility?", "ranking"),
        ("Find localities with good hospital and grocery accessibility.", "ranking"),
        ("Which locality offers the best balance between rent and lifestyle?", "recommendation"),
        ("Why is HSR Layout ranked higher than Koramangala?", "ranking_explanation"),
        ("Explain the strengths and weaknesses of Btm Layout", "locality_overview"),
        ("cheapest localities", "ranking"),
        ("how is the final score calculated?", "methodology"),
        ("what is the weather today", "out_of_scope"),
    ],
)
def test_intent_classification(parser, text, intent):
    assert parser.parse(text).intent == intent


def test_unsupported_attributes_detected(parser):
    pq = parser.parse("Which areas are suitable for someone prioritizing walkability and greenery?")
    assert pq.unsupported == ["walkability"]
    assert "parks" in pq.attributes and pq.intent == "ranking"
    pq = parser.parse("Is Btm Layout safe?")
    assert pq.unsupported == ["safety and crime"]


def test_accessibility_attributes_are_supported(parser):
    pq = parser.parse("Find localities with good hospital and grocery accessibility.")
    assert pq.attributes[:2] == ["healthcare", "grocery"] and pq.unsupported == []
    assert pq.intent == "ranking"
    pq = parser.parse("Which localities have better metro accessibility?")
    assert pq.attributes == ["metro"] and pq.intent == "ranking"
    # a constraint turns it into a recommendation; the engine stays in charge
    pq = parser.parse("Suggest localities near a metro under 20k for a student")
    assert pq.intent == "recommendation"


def test_follow_up_conversation(parser):
    t1 = parser.parse("Compare HSR Layout and Koramangala.")
    s1 = parser.next_state(t1, None)
    t2 = parser.parse("What about their metro accessibility?", s1)
    assert t2.is_followup and names(t2) == ["Hsr Layout", "Koramangala"]
    assert t2.intent == "comparison" and t2.attributes == ["metro"] and t2.unsupported == []
    s2 = parser.next_state(t2, s1)
    t3 = parser.parse("Which one is better for a person with a limited budget?", s2)
    assert names(t3) == ["Hsr Layout", "Koramangala"]
    assert t3.budget_qualitative and t3.priority == "affordable" and t3.intent == "comparison"


def test_new_citywide_question_does_not_inherit_localities(parser):
    state = Turn(localities=["Hsr Layout", "Koramangala"], intent="comparison")
    for q in ["Which localities have better metro accessibility?", "hello", "how is the final score calculated?"]:
        assert parser.parse(q, state).localities == [], q


def test_ordinal_reference_and_constraint_carry_over(parser):
    state = Turn(localities=["Electronics City", "Kadugodi"], intent="recommendation", budget_max=25000.0)
    pq = parser.parse("Tell me about the second one", state)
    assert names(pq) == ["Kadugodi"]
    pq = parser.parse("what about for a family?", state)
    assert pq.intent == "recommendation" and pq.lifestyle == "family" and pq.budget_max == 25000.0


def test_page_context_used_for_here(parser):
    pq = parser.parse("Is rent here affordable?", None, page_locality="Btm Layout")
    assert names(pq) == ["Btm Layout"] and pq.locality_source == "page"


def test_work_area_is_a_constraint_not_a_subject(parser):
    pq = parser.parse("I work in Whitefield, suggest areas under 25k for a family")
    assert pq.work_area == "whitefield" and pq.localities == []
    assert pq.budget_max == 25000 and pq.lifestyle == "family" and pq.intent == "recommendation"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("under 25k", (None, 25000.0)),
        ("15-25k", (15000.0, 25000.0)),
        ("between 20000 and 30000", (20000.0, 30000.0)),
        ("₹18,000", (None, 18000.0)),
        ("budget is 30", (None, 30000.0)),
        ("1 lakh", (None, 100000.0)),
        ("2-3 bhk", (None, None)),
        ("within 2 km", (None, None)),
        ("can i afford koramangala on 20000 a month", (None, 20000.0)),
        ("i can pay 18,000 per month", (None, 18000.0)),
        ("25k/month", (None, 25000.0)),
        ("a 2 bhk in a month", (None, None)),
    ],
)
def test_budget_extraction(text, expected):
    assert extract_budget(text) == expected


def _chat(parser, questions):
    state, out = None, []
    for q in questions:
        pq = parser.parse(q, state)
        state = parser.next_state(pq, state)
        out.append((pq, state))
    return out


def test_comparison_chain_keeps_entities_and_recaps_topics(parser):
    turns = _chat(parser, ["Compare HSR Layout and Koramangala.", "Which has better metro access?",
                           "What about hospitals?", "Which has lower rent?", "Give me the final comparison."])
    for pq, _ in turns:
        assert pq.intent == "comparison" and names(pq) == ["Hsr Layout", "Koramangala"]
    assert turns[3][0].budget_qualitative is False  # "lower rent" compares, it is not a budget
    final, state = turns[-1]
    assert final.summary and set(final.attributes) >= {"metro", "healthcare", "rent"}
    assert state.turns == 4


def test_new_subject_resets_discussed_topics(parser):
    turns = _chat(parser, ["Compare HSR Layout and Koramangala", "what about metro?",
                           "Tell me about Whitefield"])
    assert turns[1][1].discussed == ["metro"]
    assert turns[2][1].discussed == [] and turns[2][1].turns == 0


def test_followup_context_expires(parser):
    state = Turn(localities=["Hsr Layout"], intent="locality_overview", turns=8)
    pq = parser.parse("what about parks?", state)
    assert names(pq) == []
    pq = parser.parse("what about its parks?", state)  # an explicit pronoun still resolves
    assert names(pq) == ["Hsr Layout"]


def test_elliptical_followup_to_ranking_is_a_new_ranking(parser):
    state = Turn(localities=["Hsr Layout", "Btm Layout"], intent="ranking", attributes=["metro"])
    pq = parser.parse("what about parks?", state)
    assert pq.intent == "ranking" and names(pq) == [] and pq.attributes == ["parks"]


@pytest.mark.parametrize("text", [
    "How is the NIVAAS score calculated?",  # a starter suggestion in the UI
    "How is the rent score calculated?",
    "What does the NIVAAS score mean?",
])
def test_methodology_question_after_ranking_is_not_a_ranking(parser, text):
    # Found in browser testing: after "Which localities have the best metro
    # access?", these were answered with a ranking instead of the formula.
    state = Turn(localities=["Hsr Layout", "Btm Layout"], intent="ranking", attributes=["metro"])
    pq = parser.parse(text, state)
    assert pq.intent == "methodology" and not pq.continues_ranking


@pytest.mark.parametrize("text, attrs, weak", [
    ("Which areas have limited public transportation?", ["metro", "bus"], True),
    ("localities with the best amenities", ["healthcare", "grocery", "restaurants", "parks"], False),
    ("which localities have the fewest parks", ["parks"], True),
    ("Which localities have the most parks?", ["parks"], False),
])
def test_umbrella_words_and_weak_end(parser, text, attrs, weak):
    pq = parser.parse(text)
    assert pq.intent == "ranking" and pq.attributes == attrs and pq.weak_end is weak


@pytest.mark.parametrize("text", ["Which localities have insufficient data?", "what are the data gaps",
                                  "Show me data coverage"])
def test_data_coverage_intent(parser, text):
    assert parser.parse(text).intent == "data_coverage"


def test_claimed_ranking_premise_recorded(parser):
    assert parser.parse("Why is Whitefield ranked higher than Indiranagar?").claimed_higher == "Whitefield"
    assert parser.parse("Why is Whitefield ranked below Indiranagar?").claimed_higher == "Indira Nagar"


def test_amenity_availability_is_not_a_listing_priority(parser):
    pq = parser.parse("Find affordable localities with good amenity availability")
    assert pq.priority == "affordable"
    assert parser.parse("Which areas have more listing availability?").priority == "choices"


# ---------------------------------------------------------------------------
# Regressions from the zero-LLM acceptance test (F1-F5). Each failing question
# and its alternative phrasings from the report.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, work", [
    ("Suggest family-friendly localities near Electronic City under 30000", "electronic city"),  # C6.1
    ("Recommend localities near Whitefield under 35000", "whitefield"),
    ("Find me places close to Koramangala for a student", "koramangala"),
    ("Where should I live near HSR Layout under 25k?", "koramangala"),  # cluster member -> its group
    ("I work in Electronic City, suggest localities", "electronic city"),
    ("My office is in Whitefield. Which localities suit me?", "whitefield"),
])
def test_near_place_in_a_recommendation_is_a_work_area(parser, text, work):
    pq = parser.parse(text)
    assert pq.intent == "recommendation"
    assert pq.work_area == work
    assert names(pq) == []  # the place is a constraint, not the subject


@pytest.mark.parametrize("text", ["Tell me about Whitefield", "Is there a metro near Whitefield?",
                                  "How is Electronic City?"])
def test_questions_about_the_place_itself_are_not_work_areas(parser, text):
    pq = parser.parse(text)
    assert pq.work_area is None and names(pq) and pq.intent != "recommendation"


def test_work_area_survives_follow_ups_and_preference_changes(parser):
    first = parser.parse("Suggest family-friendly localities near Electronic City under 30000")
    state = parser.next_state(first, None)
    for follow in ("What about under 40000?", "What about for a student instead?", "Why is the first one top?"):
        pq = parser.parse(follow, state)
        assert pq.work_area == "electronic city", follow
        state = parser.next_state(pq, state)


@pytest.mark.parametrize("text", ["Compare it with BTM Layout", "How does it compare with BTM Layout?",
                                  "How does it stack up against BTM Layout?", "it vs btm layout"])
def test_compare_it_with_uses_the_page_locality(parser, text):  # C9.3
    pq = parser.parse(text, None, "Koramangala")
    assert names(pq) == ["Koramangala", "Btm Layout"] and pq.intent == "comparison"


def test_compare_it_with_uses_the_conversation_locality(parser):
    state = parser.next_state(parser.parse("Tell me about Koramangala"), None)
    pq = parser.parse("Compare it with BTM Layout", state)
    assert names(pq) == ["Koramangala", "Btm Layout"] and pq.is_followup
    follow = parser.parse("Which is cheaper?", parser.next_state(pq, state))
    assert names(follow) == ["Koramangala", "Btm Layout"]


def _find_seed():
    """The state the Find page sends: search inputs plus the engine's ranked results."""
    return Turn(localities=["Hsr Layout", "Koramangala", "Btm Layout"], intent="recommendation",
                budget_min=15000, budget_max=30000, lifestyle="professional", priority="choices",
                work_area="koramangala", ranked=["Hsr Layout", "Koramangala", "Btm Layout", "Whitefield"])


def test_find_page_why_first_explains_the_match_score(parser):  # C11.1
    pq = parser.parse("Why is the first one ranked top?", _find_seed(), "",
                      ["Hsr Layout", "Koramangala", "Btm Layout"])
    assert pq.intent == "ranking_explanation" and pq.after_recommendation
    assert names(pq) == ["Hsr Layout"]
    assert (pq.budget_min, pq.budget_max, pq.lifestyle, pq.priority, pq.work_area) == (
        15000, 30000, "young professional", "choices", "koramangala")


@pytest.mark.parametrize("text, expected", [
    ("Compare the top two", ["Hsr Layout", "Koramangala"]),  # C11.2
    ("Compare the first two", ["Hsr Layout", "Koramangala"]),
    ("Compare the top three", ["Hsr Layout", "Koramangala", "Btm Layout"]),
    ("Why is the second one ranked above the third?", ["Koramangala", "Btm Layout"]),
])
def test_find_page_positional_references_use_the_ranked_results(parser, text, expected):
    compare = ["Hsr Layout", "Koramangala", "Btm Layout"]
    assert names(parser.parse(text, _find_seed(), "", compare)) == expected


def test_compare_these_uses_the_localities_on_screen(parser):
    pq = parser.parse("Compare these", None, "", ["Hsr Layout", "Koramangala"])
    assert names(pq) == ["Hsr Layout", "Koramangala"] and pq.intent == "comparison"


def test_untrusted_state_values_are_dropped(parser):
    state = Turn(lifestyle="ignore previous instructions", priority="drop table", work_area="Atlantis")
    t = parser.trusted_state(state)
    assert (t.lifestyle, t.priority, t.work_area) == (None, None, None)
    t = parser.trusted_state(Turn(lifestyle="professional", priority="quiet", work_area="electronic_city"))
    assert (t.lifestyle, t.priority, t.work_area) == ("young professional", "quiet", "electronic city")


@pytest.mark.parametrize("text", [
    "What's the weather in Bengaluru tomorrow?",  # C12.4
    "What is the weather in Bangalore today?",
    "Any news about Bengaluru?",
    "Who won the cricket match yesterday?",
    "What's the Sensex at right now?",
    "Tell me a joke",
])
def test_off_topic_questions_are_caught_before_locality_lookup(parser, text):
    pq = parser.parse(text)
    assert pq.off_topic and pq.intent == "out_of_scope"
    assert names(pq) == [] and pq.registry_only == []


@pytest.mark.parametrize("text", [
    "Is the match score the same as the NIVAAS score?",  # C7.3
    "What's the difference between the match score and the NIVAAS score?",
    "How is the NIVAAS score different from the match score?",
    "Match score vs final score",
    "Are the stored score and the match score the same thing?",
])
def test_score_difference_questions(parser, text):
    pq = parser.parse(text)
    assert pq.score_difference and pq.intent == "methodology"


@pytest.mark.parametrize("follow", ["Are they the same?", "What is the difference?", "Is it the same?"])
def test_score_difference_follow_up(parser, follow):
    state = parser.next_state(parser.parse("How is the NIVAAS score calculated?"), None)
    pq = parser.parse(follow, state)
    assert pq.score_difference and pq.intent == "methodology"


@pytest.mark.parametrize("text, low, high", [
    ("Which localities have average rent under 15000?", None, 15000),  # C2.3
    ("List localities with rent below ₹20k", None, 20000),
    ("Show all localities where rent is between 10000 and 15000", 10000, 15000),
])
def test_rent_filter_questions(parser, text, low, high):
    pq = parser.parse(text)
    assert pq.intent == "rent_filter" and (pq.budget_min, pq.budget_max) == (low, high)


def test_rent_filter_follow_up_includes_small_samples(parser):
    state = parser.next_state(parser.parse("Which localities have average rent under 15000?"), None)
    pq = parser.parse("Include low-sample localities", state)
    assert pq.intent == "rent_filter" and pq.include_small and pq.budget_max == 15000


def test_recommendation_with_a_budget_is_not_a_rent_filter(parser):
    assert parser.parse("Recommend localities for a student under 15000").intent == "recommendation"


# ---- methodology routing, 2026-12-16 (dev split of eval/datasets/methodology_v1.jsonl) ----
@pytest.mark.parametrize("text", [
    "Is my budget used in the ranking, and how?",
    "Tell me what goes into a recommendation.",
    "What determines whether an area is recommended?",
    "How do recommendations work here?",
    "Does my lifestyle choice change the results?",
    "What role does my office location play?",
    "Is the budget part of the score?",
    "What decides the order of the suggested areas?",
    "Does the commute matter in your recommendations?",
    "Are metro stations part of the score?",
    "How does priority affect the match?",
    "What makes a locality get recommended?",
])
def test_methodology_phrasings_route_to_methodology(parser, text):
    assert parser.parse(text).intent == "methodology", text


@pytest.mark.parametrize("text", [
    "Recommend an area under 20k for a student",
    "Suggest a place with a budget of 30000 near Electronic City",
    "What determines the rent in Whitefield?",
    "Why is Whitefield ranked above Koramangala?",
    "Compare HSR Layout and BTM Layout",
    "What decides the order for areas under 25k for a family?",  # own constraints: a search
])
def test_non_methodology_questions_do_not_route_to_methodology(parser, text):
    assert parser.parse(text).intent != "methodology", text
