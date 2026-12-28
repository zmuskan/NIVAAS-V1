"""Data freshness: the report, its endpoint, and NivBot answers built from it.

Timestamps are read from the local database at test time, never hard-coded.
Phrasings are written for these tests (not taken from eval/datasets/holdout_v2.jsonl).
"""

from __future__ import annotations

import pytest

psycopg = pytest.importorskip("psycopg")

from tests.integration.test_api_contracts import client  # noqa: E402,F401
from tests.integration.test_nivbot_planner import talk  # noqa: E402
from tests.integration.test_nivbot_regressions import db, engine_order, pipeline  # noqa: F401,E402

from backend.app.services import data_freshness as F  # noqa: E402

KEYS = {"source", "label", "refresh_mode", "record_count", "period_start", "period_end", "last_refreshed_at",
        "status"}


def test_report_reads_counts_and_timestamps_from_the_database(db):  # noqa: F811
    rows = {r["source"]: r for r in F.freshness_report(db)}
    for key in ("rental_listings", "properties", "osm_amenities", "locality_features", "platform_scores"):
        assert KEYS <= rows[key].keys() and rows[key]["refresh_mode"] == "manual"
    listings = db.execute("SELECT count(*) FROM core.listing").fetchone()[0]
    scores = db.execute("SELECT count(*), max(computed_at) FROM feature_store.locality_feature "
                        "WHERE feature_name = 'final_score'").fetchone()
    assert rows["rental_listings"]["record_count"] == listings
    # scraped_at is the import; the period of the data must not claim it.
    imported = db.execute("SELECT min(scraped_at) FROM raw.raw_listing").fetchone()[0].isoformat()
    assert rows["rental_listings"]["imported_at"] == imported
    assert rows["rental_listings"]["dataset_published"] == "June 2021"
    assert rows["rental_listings"]["period_start"] is None and rows["rental_listings"]["period_end"] is None
    assert rows["platform_scores"]["record_count"] == scores[0]
    assert rows["platform_scores"]["last_refreshed_at"] == scores[1].isoformat()


def test_report_tolerates_the_production_schema(db, monkeypatch):  # noqa: F811
    # Production has neither of these tables (docs/07_DEPLOYMENT.md §2.2).
    missing = {"feature_store.locality_feature_status", "metadata.pipeline_run"}
    real = F._present
    monkeypatch.setattr(F, "_present", lambda conn, t: t not in missing and real(conn, t))
    rows = {r["source"]: r for r in F.freshness_report(db)}
    assert rows["accessibility_status"]["status"] == "unavailable" and "pipeline_runs" not in rows
    assert rows["rental_listings"]["status"] == "available"


def test_every_source_declares_what_it_reads():
    assert set(F._NEEDS) == {key for key, *_ in F._SOURCES}


def test_report_tolerates_core_amenity_without_the_004_columns(db):  # noqa: F811
    """Production's core.amenity predates migration 004 (no last_seen_at, updated_at). Dropped on the
    local database inside a transaction that is always rolled back, so nothing changes."""
    from backend.app.config import settings

    db.rollback()  # end the shared fixture's read transaction: it holds a lock the ALTER needs
    with psycopg.connect(settings.DATABASE_URL) as conn:
        try:
            conn.execute("SET LOCAL lock_timeout = '5s'")
            conn.execute("ALTER TABLE core.amenity DROP COLUMN last_seen_at, DROP COLUMN updated_at")
            rows = {r["source"]: r for r in F.freshness_report(conn)}
        finally:
            conn.rollback()
        assert rows["osm_amenities"]["status"] == "unavailable"
        assert rows["osm_amenities"]["record_count"] is None
        assert "updated_at, last_seen_at" in rows["osm_amenities"]["reason"]
        for key in ("rental_listings", "properties", "locality_features", "platform_scores"):
            assert rows[key]["status"] == "available", key
        restored = conn.execute("SELECT count(*) FROM pg_attribute WHERE attrelid = 'core.amenity'::regclass "
                                "AND attname IN ('last_seen_at', 'updated_at') AND NOT attisdropped").fetchone()[0]
        assert restored == 2


def test_other_sql_errors_are_not_hidden(db, monkeypatch):  # noqa: F811
    # A column the source does not declare: the query runs and fails loudly, not "unavailable".
    monkeypatch.setattr(F, "_SOURCES", [("properties", "Rental properties", "core.property",
                                         "SELECT no_such_column AS record_count FROM core.property")])
    try:
        with pytest.raises(psycopg.errors.UndefinedColumn):
            F.freshness_report(db)
    finally:
        db.rollback()


def _without_amenity_004_columns(monkeypatch):
    real = F._missing_columns
    monkeypatch.setattr(F, "_missing_columns", lambda conn, table, cols: (
        [c for c in cols if c in ("updated_at", "last_seen_at")] if table == "core.amenity"
        else real(conn, table, cols)))


def test_endpoint_reports_the_missing_column_honestly(client, monkeypatch):  # noqa: F811
    _without_amenity_004_columns(monkeypatch)
    res = client.get("/data/freshness")
    assert res.status_code == 200
    rows = {s["source"]: s for s in res.json()["sources"]}
    assert rows["osm_amenities"]["status"] == "unavailable" and rows["osm_amenities"]["last_refreshed_at"] is None
    assert rows["rental_listings"]["status"] == "available"


def test_nivbot_freshness_answer_without_the_amenity_columns(pipeline, monkeypatch):  # noqa: F811
    _without_amenity_004_columns(monkeypatch)
    out = talk(pipeline, ["When did you last refresh the listings?"])[0]
    fields = {c["field"] for c in out.citations}
    assert out.intent == "methodology" and out.grounded
    assert "freshness:rental_listings" in fields and "freshness:osm_amenities" not in fields


def test_freshness_endpoint(client):  # noqa: F811
    res = client.get("/data/freshness")
    assert res.status_code == 200
    sources = res.json()["sources"]
    assert {s["source"] for s in sources} >= {"rental_listings", "platform_scores"}
    assert all(KEYS <= s.keys() for s in sources)


@pytest.mark.parametrize("question", ["When did you last refresh the listings?", "Are these rent numbers stale?",
                                      "How current is the information NIVAAS uses?"])
def test_nivbot_answers_freshness_from_load_timestamps(db, pipeline, question):  # noqa: F811
    out = talk(pipeline, [question])[0]
    assert out.intent == "methodology" and out.grounded
    fields = [c["field"] for c in out.citations]
    assert "freshness:rental_listings" in fields and "data_coverage#freshness" in fields
    day = F._iso(db.execute("SELECT min(scraped_at) FROM raw.raw_listing").fetchone()[0])
    from backend.app.rag.evidence import _day

    assert f"imported {_day(day)}" in out.answer and "not on a schedule" in out.answer
    assert "published in June 2021" in out.answer and "not current market prices" in out.answer


def test_freshness_words_with_constraints_stay_a_recommendation(db, pipeline):  # noqa: F811
    out = talk(pipeline, ["Any up to date options under 25k for a couple?"])[0]
    assert out.intent == "recommendation" and engine_order(out)


# Each question lists the sections that state the answer (the budget weight is stated in both).
@pytest.mark.parametrize("question, chunks", [
    ("Does the budget count for much in the match score?",
     {"scoring#budget-fit", "scoring#recommendation-engine-personalised-ranking"}),
    ("Which caveats apply to your numbers?", {"data_coverage#known-limitations-and-caveats"}),
    ("Can I trust an average built from very few listings?", {"data_coverage#sample-size-and-reliability"}),
])
def test_methodology_topics_reach_the_documents(pipeline, question, chunks):  # noqa: F811
    out = talk(pipeline, [question])[0]
    assert out.intent == "methodology"
    assert chunks & {c["field"] for c in out.citations}


# ---- city-wide asking rents (previously answered as out of scope) ---------------------

@pytest.mark.parametrize("question", ["What's the lowest rent across Bengaluru?",
                                      "What is the typical rent in the city overall?"])
def test_city_rent_statistics_come_from_the_listings(db, pipeline, question):  # noqa: F811
    out = talk(pipeline, [question])[0]
    assert out.intent == "city_rent" and out.grounded
    n, lo, med, hi = db.execute(
        "SELECT count(*), min(rent_amount), percentile_cont(0.5) WITHIN GROUP (ORDER BY rent_amount), "
        "max(rent_amount) FROM core.listing WHERE listing_status = 'active' AND rent_amount > 0").fetchone()
    for value in (lo, med, hi):
        assert f"₹{int(value):,}/month" in out.answer
    assert f"{n:,} listings" in out.answer and "one scraped snapshot" in out.answer
    assert {"city_min_rent", "city_median_rent"} <= {c["field"] for c in out.citations}


@pytest.mark.parametrize("question", [
    "What's the lowest rent across Bengaluru?", "Tell me about Btm Layout", "Compare Btm Layout and Koramangala",
    "Which localities have average rent between 15k and 25k?", "Any options under 25k for a couple?"])
def test_every_answer_with_a_rent_says_how_old_it_is(pipeline, question):  # noqa: F811
    out = talk(pipeline, [question])[0]
    assert "₹" in out.answer and out.grounded, out.validation
    assert out.answer.count("Rents shown are historical asking rents from a dataset published in June 2021, "
                            "not current market prices [") == 1
    cited = {c["field"]: c for c in out.citations}
    assert "Makaan.com" in cited["rent_period"]["note"]
    # The listings' import date is never presented as the date of a rent.
    assert not [c for c in out.citations if c["kind"] in ("listing_stat", "city_stat") and c["as_of"]
                and "₹" in c["display"] and c["field"] != "median_locality_avg_rent"]


def test_answers_without_rents_carry_no_rent_note(pipeline):  # noqa: F811
    assert "June 2021" not in talk(pipeline, ["Hello"])[0].answer


def test_city_rent_does_not_capture_locality_or_constrained_questions(pipeline):  # noqa: F811
    assert talk(pipeline, ["What's the lowest rent in Btm Layout?"])[0].intent == "locality_overview"
    assert talk(pipeline, ["Average rent across the city for a family under 30k?"])[0].intent == "recommendation"


def test_city_and_freshness_questions_after_a_recommendation_start_a_new_topic(pipeline):  # noqa: F811
    # Found in the release smoke test: inherited exclusions and BHK made these re-run the recommendation.
    outs = talk(pipeline, ["Suggest areas under 28k near Hebbal for a couple", "Leave out Thanisandra please",
                           "Make it a 2 BHK", "And what's the lowest rent in the whole city?",
                           "When was this information last updated?"])
    assert outs[1].state.excluded == ["Thanisandra"] and outs[2].state.bhk == 2
    assert outs[3].intent == "city_rent" and outs[4].intent == "methodology"
    assert any(c["field"] == "freshness:rental_listings" for c in outs[4].citations)
