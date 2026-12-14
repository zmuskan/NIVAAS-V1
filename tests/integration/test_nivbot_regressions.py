"""Regression tests for the zero-LLM acceptance failures (F1-F7), end to end
against the live NIVAAS database with LLM_PROVIDER=none (skipped when the
database is unreachable).

Expected values are read from the database or the recommendation engine at
test time, never hardcoded. Every answer must also pass the same evidence
validation the API applies (``out.grounded``).
"""

from __future__ import annotations

import re

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture(scope="module")
def db():
    from backend.app.config import settings

    try:
        conn = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    from backend.app.database import close_pool, init_pool

    init_pool()
    yield conn
    conn.close()
    close_pool()


@pytest.fixture(scope="module")
def pipeline(db):
    from backend.app.config import Settings
    from backend.app.rag.pipeline import NivBotPipeline

    p = NivBotPipeline(Settings(LLM_PROVIDER="none", RAG_KNOWLEDGE_RETRIEVER="bm25"), record_traces=False)
    assert p.llm is None and p.provider == "none"
    return p


def ask(pipeline, q, state=None, **kw):
    from backend.app.rag.pipeline import ChatInput

    out = pipeline.run(ChatInput(q, state=state, **kw))
    assert out.provider == "deterministic" and out.llm_draft is None
    return out


def engine(db, min_b, max_b, work, priority, lifestyle, limit=10):
    from backend.app.repositories.recommendation_repository import RecommendationRepository
    from backend.app.services.recommendation_service import RecommendationService

    return RecommendationService(RecommendationRepository(db)).recommend(
        min_budget=min_b, max_budget=max_b, work=work, priority=priority, lifestyle=lifestyle, bhk=None, limit=limit)


def engine_order(out):
    return [e["locality"] for e in sorted((e for e in out.evidence if e["field"] == "engine_rank"),
                                          key=lambda e: e["value"])]


# ---- F1: "near X" in a recommendation is a work-area constraint --------------

@pytest.mark.parametrize("q, work, max_b", [
    ("Suggest family-friendly localities near Electronic City under 30000", "electronic city", 30000),
    ("Recommend localities near Whitefield for a young professional under 35000", "whitefield", 35000),
])
def test_near_work_area_recommendation_matches_engine(db, pipeline, q, work, max_b):
    out = ask(pipeline, q)
    assert out.intent == "recommendation" and out.grounded
    lifestyle = "family" if "family" in q else "young professional"
    expected = engine(db, 0, max_b, work, "affordable" if "family" in q else "", lifestyle, limit=5)
    assert engine_order(out) == [i.locality for i in expected.items]
    inputs = next(e for e in out.evidence if e["field"] == "engine_inputs")["display"]
    assert f"work area: {work}" in inputs
    assert f'near {work.title()}' in out.answer and "no travel-time or distance model" in out.answer


def test_work_area_kept_across_follow_ups(db, pipeline):
    first = ask(pipeline, "Suggest family-friendly localities near Electronic City under 30000")
    second = ask(pipeline, "What about under 40000?", first.state)
    assert second.intent == "recommendation" and second.grounded
    assert second.state.work_area == "electronic city"
    expected = engine(db, 0, 40000, "electronic city", "affordable", "family", limit=5)
    assert engine_order(second) == [i.locality for i in expected.items]
    why = ask(pipeline, "Why is the first one top?", second.state)
    assert why.intent == "ranking_explanation" and why.grounded
    assert "work-area group +35.0" in why.answer


def test_work_area_outside_the_engine_groups_is_disclosed(pipeline):
    out = ask(pipeline, "Recommend localities near Jayanagar under 30000")
    assert out.intent == "recommendation" and out.grounded
    inputs = next(e for e in out.evidence if e["field"] == "engine_inputs")["display"]
    assert "not one of the engine's work-area groups" in inputs


# ---- F2: "compare it with Y" --------------------------------------------------

@pytest.mark.parametrize("q", ["How does it compare with BTM Layout?", "Compare it with BTM Layout"])
def test_compare_it_with_on_a_locality_page(pipeline, q):
    out = ask(pipeline, q, locality_name="Koramangala")
    assert out.intent == "comparison" and out.grounded
    assert out.localities == ["Koramangala", "Btm Layout"]
    assert any(e["field"] == "rent_gap" for e in out.evidence)


def test_compare_it_with_in_a_conversation_and_follow_up(pipeline):
    first = ask(pipeline, "Tell me about Koramangala")
    out = ask(pipeline, "Compare it with BTM Layout", first.state)
    assert out.localities == ["Koramangala", "Btm Layout"] and out.grounded
    follow = ask(pipeline, "Which one has more listings?", out.state)
    assert follow.localities == ["Koramangala", "Btm Layout"] and follow.grounded


# ---- F3: Find page context ------------------------------------------------------

@pytest.fixture(scope="module")
def find(db):
    """The Find page's search and the state it seeds NivBot with (FindPage.findSeedState)."""
    from backend.app.rag.nlu import Turn

    ranked = [i.locality for i in engine(db, 15000, 30000, "electronic_city", "choices", "student").items]
    seed = Turn(localities=ranked[:3], intent="recommendation", budget_min=15000, budget_max=30000,
                lifestyle="student", priority="choices", work_area="electronic city", ranked=ranked[:5])
    return ranked, seed


def test_find_why_first_explains_its_match_score(db, pipeline, find):
    ranked, seed = find
    out = ask(pipeline, "Why is the first one ranked top?", seed, mode="find", compare_names=ranked[:3])
    assert out.intent == "ranking_explanation" and out.grounded
    assert out.localities == [ranked[0]]
    assert "match score" in out.answer and "#1 " + ranked[0] in out.answer
    top = engine(db, 15000, 30000, "electronic_city", "choices", "student").items[0]
    rank = next(e for e in out.evidence if e["field"] == "engine_rank")
    assert rank["display"].endswith(f"match score {top.final_score:.1f}")


@pytest.mark.parametrize("q, n", [("Compare the top two", 2), ("Compare the first two", 2), ("Compare these", 3)])
def test_find_compare_uses_the_ranked_results(pipeline, find, q, n):
    ranked, seed = find
    out = ask(pipeline, q, seed, mode="find", compare_names=ranked[:3])
    assert out.intent == "comparison" and out.grounded
    assert out.localities == ranked[:n]


# ---- F4: off-topic -------------------------------------------------------------

@pytest.mark.parametrize("q", ["What's the weather in Bengaluru tomorrow?", "Who won the cricket match?",
                               "Any news about Bangalore today?"])
def test_off_topic_gets_a_domain_reply(pipeline, q):
    out = ask(pipeline, q)
    assert out.intent == "out_of_scope" and out.grounded
    assert "I can only answer questions about Bengaluru rental localities" in out.answer
    assert "couldn't find a locality" not in out.answer


def test_the_city_itself_is_not_an_unknown_locality(pipeline):
    out = ask(pipeline, "Tell me about Bengaluru")
    assert "couldn't find a locality" not in out.answer and "inside Bengaluru" in out.answer


# ---- F5: NIVAAS score vs match score ----------------------------------------

@pytest.mark.parametrize("q", ["Is the match score the same as the NIVAAS score?",
                               "What's the difference between the match score and the NIVAAS score?"])
def test_score_difference_uses_the_documented_formulas(pipeline, q):
    out = ask(pipeline, q)
    assert out.intent == "methodology" and out.grounded
    assert "different scores" in out.answer
    assert "0.30 × rent_score" in out.answer  # NIVAAS score formula (knowledge/scoring.md)
    assert "0.25 × final_score" in out.answer  # match score formula
    assert {c["field"] for c in out.citations} == {"scoring#final-score-platform-composite",
                                                    "scoring#recommendation-engine-personalised-ranking"}


def test_score_difference_follow_up(pipeline):
    first = ask(pipeline, "How is the NIVAAS score calculated?")
    out = ask(pipeline, "Are they the same?", first.state)
    assert out.intent == "methodology" and out.grounded and out.answer.startswith("No, they are different")


# ---- F6: rent-filter lists ----------------------------------------------------

def _rent_rows(db, high):
    return db.execute(
        """SELECT l.name, r.feature_value, c.feature_value
           FROM feature_store.locality_feature r
           JOIN core.locality l USING (locality_id)
           JOIN feature_store.locality_feature c ON c.locality_id = r.locality_id AND c.feature_name = 'listing_count'
           JOIN feature_store.locality_feature s ON s.locality_id = r.locality_id AND s.feature_name = 'final_score'
           WHERE r.feature_name = 'avg_rent' AND r.feature_value <= %s""", (high,)).fetchall()


def test_rent_filter_lists_every_reliable_locality_and_discloses_the_rest(db, pipeline):
    rows = _rent_rows(db, 15000)
    reliable = {r[0] for r in rows if r[2] >= 5}
    out = ask(pipeline, "Which localities have average rent under 15000?")
    assert out.intent == "rent_filter" and out.grounded
    listed = {e["locality"] for e in out.evidence if "(rent filter" in e["label"]}
    assert listed == reliable
    summary = next(e for e in out.evidence if e["field"] == "rent_filter")
    assert summary["value"] == len(rows)
    assert f"{len(rows) - len(reliable)} with fewer" in summary["display"]
    assert "include low-sample localities" in out.answer


def test_rent_filter_follow_up_lists_low_sample_localities_too(db, pipeline):
    rows = _rent_rows(db, 15000)
    first = ask(pipeline, "Which localities have average rent under 15000?")
    out = ask(pipeline, "Include low-sample localities", first.state)
    assert out.intent == "rent_filter" and out.grounded
    listed = {e["locality"] for e in out.evidence if "(rent filter" in e["label"]}
    truncated = any(e["field"] == "rent_filter_truncated" for e in out.evidence)
    assert listed == {r[0] for r in rows} or truncated


def test_engine_recommendation_states_what_it_skipped(db, pipeline):
    out = ask(pipeline, "Recommend localities for a student under 15000")
    assert out.intent == "recommendation" and out.grounded
    result = engine(db, 0, 15000, "", "", "student", limit=1000)
    small = sum(1 for r in _rent_rows(db, 15000) if r[2] < 5)
    cov = next(e for e in out.evidence if e["field"] == "engine_coverage")
    assert cov["value"] == result.candidates
    assert f"{small} more have an average rent in the budget but fewer than 5 listings" in cov["display"]


# ---- F7: presentation and coverage wording ------------------------------------

@pytest.mark.parametrize("q", ["How is the NIVAAS score calculated?", "How is the match score calculated?",
                               "How is the density score calculated?", "How is the student score calculated?",
                               "What does inventory score mean?"])
def test_methodology_answers_show_no_source_paths(pipeline, q):
    out = ask(pipeline, q)
    assert out.intent == "methodology" and out.grounded
    assert not re.search(r"\.py\b|backend/|Source:", out.answer)


def status_table(db) -> bool:
    """Same rule as backend.app.rag.access.tables_present; without it a stored value is a measured one."""
    if db.execute("SELECT to_regclass('feature_store.locality_feature_status')").fetchone()[0] is None:
        return False
    return db.execute("SELECT EXISTS (SELECT 1 FROM feature_store.locality_feature_status)").fetchone()[0]


def test_coverage_counts_verified_locations_by_measured_features(db, pipeline):
    if status_table(db):
        statuses = db.execute(
            """SELECT s.locality_id, array_agg(DISTINCT s.status)
               FROM feature_store.locality_feature_status s
               JOIN feature_store.locality_feature f
                 ON f.locality_id = s.locality_id AND f.feature_name = 'final_score'
               GROUP BY s.locality_id""").fetchall()
        verified = [set(st) for _, st in statuses if not set(st) & {"missing_anchor", "low_confidence_anchor"}]
        full = sum(1 for st in verified if st <= {"ok", "zero_in_source"})
    else:
        # Localities with at least one accessibility value; "full" when measured on all of them.
        from backend.app.rag.access import ACCESS_FEATURES

        counts = [n for (n,) in db.execute(
            """SELECT count(a.feature_name) FROM feature_store.locality_feature sc
               LEFT JOIN feature_store.locality_feature a
                 ON a.locality_id = sc.locality_id AND a.feature_name = ANY(%s)
               WHERE sc.feature_name = 'final_score' GROUP BY sc.locality_id""", (list(ACCESS_FEATURES),))]
        verified = [n for n in counts if n > 0]
        full = sum(1 for n in verified if n == len(ACCESS_FEATURES))
    out = ask(pipeline, "Which localities have insufficient data?")
    assert out.intent == "data_coverage" and out.grounded
    loc = next(e for e in out.evidence if e["field"] == "location_status")
    assert loc["value"] == len(verified)
    assert loc["display"].startswith(f"{len(verified)} have a verified location: {full} measured on every")


def test_access_ranking_states_its_measured_denominator(db, pipeline):
    out = ask(pipeline, "Rank localities by metro access")
    assert out.intent == "ranking" and out.grounded
    definition = next(e for e in out.evidence if e["field"] == "ranking:nearest_metro_station_m")
    measured = db.execute(
        """SELECT count(*) FROM feature_store.locality_feature_status s
           JOIN feature_store.locality_feature f ON f.locality_id = s.locality_id AND f.feature_name = 'final_score'
           WHERE s.feature_name = 'nearest_metro_station_m' AND s.status IN ('ok', 'zero_in_source')"""
        if status_table(db) else
        """SELECT count(*) FROM feature_store.locality_feature v
           JOIN feature_store.locality_feature f ON f.locality_id = v.locality_id AND f.feature_name = 'final_score'
           WHERE v.feature_name = 'nearest_metro_station_m'""").fetchone()[0]
    assert definition["display"].startswith(f"the {measured} of ")
    assert "scored localities with a measured value" in definition["display"]
