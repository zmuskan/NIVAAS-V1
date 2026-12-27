"""Accessibility on a database without migration 004's tables.

Production holds the accessibility values in feature_store.locality_feature
but has neither feature_store.locality_feature_status nor
core.locality_anchor. The code then derives each status from the value. These
tests run both paths against the same live database (the status-table path
as stored, the derived path by reporting the two tables as absent) and check
that every measured value, status, ranking and count is identical, and that
an unmeasured value is reported as not_computed, never as 0.

Skipped when the database is unreachable or holds no status table to compare with.
"""

from __future__ import annotations

import pytest

psycopg = pytest.importorskip("psycopg")

from backend.app.rag import access as A  # noqa: E402

MEASURED = {"ok", "zero_in_source"}


@pytest.fixture(scope="module")
def conn():
    from backend.app.config import settings

    try:
        c = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    if not A.tables_present(c):
        c.close()
        pytest.skip("no feature_store.locality_feature_status to compare the derived path with")
    yield c
    c.close()


@pytest.fixture
def without_tables(monkeypatch):
    """Make backend.app.rag.access behave as on a database without the two tables."""
    monkeypatch.setattr(A, "tables_present", lambda conn: False)
    monkeypatch.setattr(A, "anchor_table_present", lambda conn: False)


def _scored_ids(conn) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT locality_id::text FROM feature_store.locality_feature WHERE feature_name = 'final_score'")]


def test_derived_values_match_status_table(conn, monkeypatch):
    ids, features = _scored_ids(conn), list(A.ACCESS_FEATURES)
    stored = A.fetch_values(conn, ids, features)
    monkeypatch.setattr(A, "tables_present", lambda c: False)
    derived = A.fetch_values(conn, ids, features)

    measured = 0
    for lid in ids:
        for feat in features:
            s, d = stored.get(lid, {}).get(feat), derived[lid][feat]
            if s and s["status"] in MEASURED:
                measured += 1
                assert (d["status"], d["feature_value"]) == (s["status"], s["feature_value"]), (lid, feat)
                assert d["reason"] is None
            else:
                assert d["status"] == "not_computed" and d["feature_value"] is None, (lid, feat)
                assert d["reason"] == A.STATUS_REASON["not_computed"]
    assert measured > 0


@pytest.mark.parametrize("feature", ["nearest_metro_station_m", "hospitals_2km", "metro_stations_1km"])
@pytest.mark.parametrize("weak_end", [False, True])
def test_derived_ranking_matches_status_table(conn, monkeypatch, feature, weak_end):
    stored = A.rank(conn, feature, 20, weak_end)
    monkeypatch.setattr(A, "tables_present", lambda c: False)
    assert A.rank(conn, feature, 20, weak_end) == stored


def test_derived_combined_ranking_matches_status_table(conn, monkeypatch):
    features = ["nearest_metro_station_m", "hospitals_2km", "parks_1km"]
    stored = A.rank_combined(conn, features, 20)
    monkeypatch.setattr(A, "tables_present", lambda c: False)
    assert A.rank_combined(conn, features, 20) == stored


def test_derived_coverage_classes(conn, monkeypatch):
    stored = {r["locality_id"]: A.location_class(r["statuses"]) for r in A.coverage_report(conn)}
    monkeypatch.setattr(A, "tables_present", lambda c: False)
    derived = {r["locality_id"]: A.location_class(r["statuses"]) for r in A.coverage_report(conn)}
    assert derived.keys() == stored.keys()
    # Measured localities keep their class (partial becomes incomplete: the reason is not derivable);
    # every unmeasured class collapses to "none".
    expected = {"full": "full", "partial": "incomplete", "outside": "none", "missing": "none",
                "low_confidence": "none", "none": "none"}
    assert derived == {lid: expected[cls] for lid, cls in stored.items()}


def test_location_class_derived_statuses():
    assert A.location_class(["not_computed"]) == "none"
    assert A.location_class(["ok"]) == "full"
    assert A.location_class(["ok", "not_computed"]) == "incomplete"
    assert A.location_class(["missing_anchor", "not_computed"]) == "missing"


# --- API -------------------------------------------------------------------

@pytest.fixture(scope="module")
def client(conn):
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as c:
        yield c


def test_list_identical_without_tables(client, monkeypatch):
    stored = client.get("/localities").json()
    monkeypatch.setattr(A, "tables_present", lambda conn: False)
    assert client.get("/localities").json() == stored


def test_detail_without_tables(client, monkeypatch):
    stored = client.get("/localities/hsr-layout").json()
    monkeypatch.setattr(A, "tables_present", lambda conn: False)
    monkeypatch.setattr(A, "anchor_table_present", lambda conn: False)
    body = client.get("/localities/hsr-layout").json()
    # Without core.locality_anchor the map pin comes from the version-controlled export
    # (backend/app/data/locality_anchors.json): the same verified point, never a placeholder.
    assert body["final_score"] is not None and stored["location_origin"] == "database"
    assert body["location_origin"] == "file"
    got, want = body["location"], stored["location"]
    assert abs(got["lat"] - want["lat"]) < 1e-6 and abs(got["lon"] - want["lon"]) < 1e-6   # file keeps 6 decimals
    assert {k: got[k] for k in ("confidence", "source", "matched_name")} == \
           {k: want[k] for k in ("confidence", "source", "matched_name")}
    access = {a["feature"]: a for a in body["accessibility"]}
    assert set(access) == set(A.ACCESS_FEATURES)
    for a in access.values():
        if a["value"] is None:
            assert a["status"] == "not_computed" and a["reason"]
        else:
            assert a["status"] in MEASURED and a["reason"] is None


def test_detail_values_identical_without_tables(client, monkeypatch):
    stored = client.get("/localities/hsr-layout").json()
    monkeypatch.setattr(A, "tables_present", lambda conn: False)
    monkeypatch.setattr(A, "anchor_table_present", lambda conn: False)
    derived = client.get("/localities/hsr-layout").json()
    measured = [a for a in stored["accessibility"] if a["status"] in MEASURED]
    assert measured, "HSR Layout is measured in the fixture data"
    by_feature = {a["feature"]: a for a in derived["accessibility"]}
    for a in measured:
        assert {k: by_feature[a["feature"]][k] for k in ("value", "status")} == {k: a[k] for k in ("value", "status")}
    for key in ("final_score", "final_rank", "avg_rent", "listing_count", "final_score_components"):
        assert derived[key] == stored[key]


def test_nivbot_answers_accessibility_without_tables(client, without_tables):
    answer = client.post("/nivbot/chat", json={"question": "How far is the nearest metro from HSR Layout?"}).json()
    assert "not been computed" not in answer["answer"]
    assert "nearest mapped metro station" in answer["answer"]
    ranking = client.post("/nivbot/chat",
                          json={"question": "Which localities have the most hospitals within 2 km?"}).json()
    assert "No locality has a usable measurement" not in ranking["answer"]
    assert "#1 " in ranking["answer"]
