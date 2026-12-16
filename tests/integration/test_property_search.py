"""GET /properties/search with omitted filters (500 before: untyped NULL parameters). Read-only."""

from __future__ import annotations

import pytest

psycopg = pytest.importorskip("psycopg")

from backend.app.repositories.property_repository import PropertyRepository  # noqa: E402


@pytest.fixture(scope="module")
def repo():
    from backend.app.config import settings

    try:
        c = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    yield PropertyRepository(c)
    c.close()


def test_search_without_filters_returns_rows(repo):
    assert len(repo.search(None, None, None)) > 0


def test_search_filters_still_apply(repo):
    rows = repo.search(10000, 20000, 2)
    assert rows and all(10000 <= float(r["rent_amount"]) <= 20000 and r["bhk"] == 2 for r in rows)


def test_recommendations_without_bhk(repo):
    rows = repo.get_recommendations(20000, None, 5)
    assert 0 < len(rows) <= 5 and all(float(r["rent_amount"]) <= 20000 for r in rows)
    assert all(r["bhk"] == 2 for r in repo.get_recommendations(30000, 2, 5))


# ---- missing coordinates are null, never the (0, 0) load placeholder ----------------------

def test_repository_reports_missing_coordinates_as_null(repo):
    rows = repo.list_properties(500, 0)
    assert rows
    for r in rows:
        assert (r["latitude"] is None) == (r["longitude"] is None)
        assert not (r["latitude"] is not None and float(r["latitude"]) == 0 and float(r["longitude"]) == 0)


def test_every_property_route_returns_null_not_zero_coordinates(repo):
    from fastapi.testclient import TestClient

    from backend.app.main import app

    with TestClient(app) as client:
        listed = client.get("/properties", params={"limit": 500}).json()
        items = listed["items"] if isinstance(listed, dict) else listed
        one = items[0]
        responses = [
            items,
            client.get("/properties/search", params={"max_rent": 30000}).json(),
            client.get("/properties/recommendations", params={"budget": 30000}).json()["items"],
            client.get(f"/properties/locality/{one['locality_id']}").json(),
            [client.get(f"/properties/{one['property_id']}").json()],
        ]
    for rows in responses:
        rows = rows["items"] if isinstance(rows, dict) else rows
        assert rows
        for r in rows:
            assert r["latitude"] in (None,) or float(r["latitude"]) != 0, r
            assert r["longitude"] in (None,) or float(r["longitude"]) != 0, r
