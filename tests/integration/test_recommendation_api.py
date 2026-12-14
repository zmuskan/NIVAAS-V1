"""/recommend against the live database (skipped when it is unreachable)."""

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


def test_api_returns_the_service_ranking(client):
    from backend.app.config import settings
    from backend.app.repositories.recommendation_repository import RecommendationRepository
    from backend.app.services.recommendation_service import RecommendationService

    body = {"min_budget": 15000, "max_budget": 25000, "user_type": "student",
            "office_locality": "Electronics City", "priority": "affordable"}
    api = client.post("/recommend", json=body).json()
    with psycopg.connect(settings.DATABASE_URL) as conn:
        direct = RecommendationService(RecommendationRepository(conn)).recommend(
            15000, 25000, "Electronics City", "affordable", "student", None, 10)
    assert [i["locality"] for i in api["items"]] == [i.locality for i in direct.items]
    assert [i["final_score"] for i in api["items"]] == [i.final_score for i in direct.items]
    assert [i["rank"] for i in api["items"]] == list(range(1, len(api["items"]) + 1))


def test_legacy_request_shape_still_works(client):
    r = client.post("/recommend", json={"min_budget": 0, "max_budget": 20000, "user_type": "family",
                                        "prioritize_affordability": True, "prioritize_commute": True})
    assert r.status_code == 200
    assert all(i["affordability_score"] >= 0 for i in r.json()["items"])


@pytest.mark.parametrize("body", [
    {"min_budget": 30000, "max_budget": 10000},
    {"min_budget": -1, "max_budget": 10000},
    {"min_budget": 0, "max_budget": 0},
    {"min_budget": 0, "max_budget": 10000, "priority": "nearest-metro"},
    {"min_budget": 0, "max_budget": 10000, "limit": 500},
    {"max_budget": 10000},
])
def test_invalid_input_is_rejected(client, body):
    assert client.post("/recommend", json=body).status_code == 422


def test_empty_result_is_a_normal_response(client):
    r = client.post("/recommend", json={"min_budget": 9000000, "max_budget": 9500000})
    assert r.status_code == 200 and r.json()["items"] == [] and r.json()["total"] == 0


def test_options_describe_the_engine(client):
    opts = client.get("/recommend/options").json()
    assert {w["key"] for w in opts["work_areas"]} == {"whitefield", "electronic_city", "koramangala", "hebbal"}
    assert set(opts["priorities"]) == {"affordable", "choices", "active", "quiet"}
    assert sum(opts["weights"].values()) == pytest.approx(1.0)
