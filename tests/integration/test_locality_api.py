"""/localities against the live database (skipped when it is unreachable).

Values are checked against SQL written independently of the catalog service.
"""

from __future__ import annotations

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture(scope="module")
def client():
    from backend.app.config import settings

    try:
        psycopg.connect(settings.DATABASE_URL, connect_timeout=3).close()
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as c:
        yield c


def _sql(query, params=()):
    from backend.app.config import settings

    with psycopg.connect(settings.DATABASE_URL) as conn:
        return conn.execute(query, params).fetchall()


def test_list_keeps_legacy_fields_and_ranks_by_final_score(client):
    body = client.get("/localities").json()
    assert body["total"] == len(body["items"]) > 0
    for key in ("locality", "avg_rent", "listing_count", "overall_score", "final_score", "final_rank"):
        assert key in body["items"][0]
    expected = _sql("""SELECT l.name, RANK() OVER (ORDER BY f.feature_value DESC)
                       FROM core.locality l JOIN feature_store.locality_feature f
                         ON f.locality_id = l.locality_id AND f.feature_name = 'final_score'""")
    assert {i["locality"]: i["final_rank"] for i in body["items"]} == dict(expected)
    assert [i["locality"] for i in body["items"]] == sorted(i["locality"] for i in body["items"])


def test_list_reports_null_not_zero_for_unmeasured_access(client):
    items = client.get("/localities").json()["items"]
    unmeasured = [i for i in items if not i["has_location"]]
    assert unmeasured, "fixture data has localities without a usable anchor"
    assert all(i["nearest_metro_station_m"] is None for i in unmeasured)


def test_detail_by_name_and_slug(client):
    by_name = client.get("/localities/Hsr Layout").json()
    by_slug = client.get("/localities/hsr-layout").json()
    assert by_name == by_slug
    rent = _sql("""SELECT AVG(li.rent_amount)::float, COUNT(*) FROM core.listing li
                   JOIN core.property p USING (property_id) JOIN core.locality l USING (locality_id)
                   WHERE l.name = 'Hsr Layout'""")[0]
    assert by_name["listing_count"] == rent[1]
    assert abs(by_name["avg_rent"] - rent[0]) <= 1


def test_detail_breakdown_sums_to_final_score(client):
    d = client.get("/localities/hsr-layout").json()
    total = sum(c["value"] * c["weight"] for c in d["final_score_components"])
    assert abs(total - d["final_score"]) < 0.2
    assert abs(sum(c["weight"] for c in d["final_score_components"]) - 1.0) < 1e-9


def test_detail_accessibility_has_reason_whenever_value_is_missing(client):
    for name in ("hsr-layout", client.get("/localities").json()["items"][0]["locality"]):
        for a in client.get(f"/localities/{name}").json()["accessibility"]:
            assert (a["value"] is None) == (a["reason"] is not None), a


def test_unknown_locality_is_404(client):
    r = client.get("/localities/no-such-place")
    assert r.status_code == 404
    assert r.json() == {"detail": "Locality not found"}
