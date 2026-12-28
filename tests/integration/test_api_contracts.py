"""Contracts the frontend relies on instead of restating backend rules.

The frontend no longer hardcodes the engine's term descriptions, thresholds or
score expansion; it renders these fields. Each test ties a field to the code
or data it must agree with. Skipped when the database is unreachable.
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


def test_openapi_documents_the_response_shapes(client):
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/localities", "/localities/{locality_name}", "/recommend/options"):
        schema = paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert "$ref" in schema, f"{path} has no response model"


def test_reliable_sample_follows_the_published_threshold(client):
    body = client.get("/localities").json()
    threshold = body["min_reliable_listings"]
    assert threshold == 5
    for item in body["items"]:
        assert item["reliable_sample"] == ((item["listing_count"] or 0) >= threshold)


def test_score_expansion_reproduces_the_stored_final_score(client):
    detail = client.get("/localities/Hsr Layout").json()
    expansion = detail["final_score_expansion"]
    assert detail["family_score_is_inventory_copy"] is True
    assert expansion == {"rent_score": 0.405, "inventory_score": 0.395, "density_score": 0.2}
    recomposed = sum(detail[k] * w for k, w in expansion.items())
    assert recomposed == pytest.approx(detail["final_score"], abs=0.2)  # inputs are rounded to 0.1


def test_options_describe_terms_exactly_as_the_engine_reports_them(client):
    options = client.get("/recommend/options").json()
    for lifestyle in ("student", "family", "couple", "professional"):
        result = client.post("/recommend", json={"min_budget": 0, "max_budget": 40000,
                                                 "user_type": lifestyle, "priority": "affordable"}).json()
        term = next(c for c in result["items"][0]["score_components"] if c["key"] == "lifestyle")
        assert term["detail"] == options["lifestyle_details"][lifestyle]
    for priority in options["priorities"]:
        result = client.post("/recommend", json={"min_budget": 0, "max_budget": 40000, "priority": priority}).json()
        term = next(c for c in result["items"][0]["score_components"] if c["key"] == "priority")
        assert term["detail"] == options["priority_details"][priority]


def test_default_priority_is_what_the_engine_applies_without_one(client):
    options = client.get("/recommend/options").json()
    result = client.post("/recommend", json={"min_budget": 0, "max_budget": 40000}).json()
    term = next(c for c in result["items"][0]["score_components"] if c["key"] == "priority")
    assert term["detail"] == options["priority_details"][options["default_priority"]]
    lifestyle = next(c for c in result["items"][0]["score_components"] if c["key"] == "lifestyle")
    assert lifestyle["detail"] == options["no_lifestyle_detail"]
    assert lifestyle["input"] == options["neutral_fit"]


def test_min_listing_rule_matches_the_engine_output(client):
    options = client.get("/recommend/options").json()
    cap, floor = options["min_listings_budget_cap"], options["min_listings"]
    below = client.post("/recommend", json={"min_budget": 0, "max_budget": cap - 1, "limit": 50}).json()
    assert below["items"] and all(i["listing_count"] >= floor for i in below["items"])
    above = client.post("/recommend", json={"min_budget": 0, "max_budget": cap, "limit": 50}).json()
    assert any(i["listing_count"] < floor for i in above["items"])


def test_nivbot_citations_carry_a_display_label(client):
    body = client.post("/nivbot/chat", json={"question": "Compare Hsr Layout and Koramangala"}).json()
    assert body["citations"]
    for c in body["citations"]:
        assert c["source_label"] and "core." not in c["source_label"] and "feature_store" not in c["source_label"]
