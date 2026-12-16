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
