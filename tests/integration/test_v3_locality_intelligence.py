"""v3 API: destination search/resolution, two-priority recommendations, nearby amenities, anchors.

Runs against the local database and skips when it is unreachable. Nominatim is
replaced with a mock transport: these tests never send a request outside the machine.
"""

from __future__ import annotations

import json

import httpx
import pytest

psycopg = pytest.importorskip("psycopg")

from backend.app.services import geocoder as geo  # noqa: E402
from backend.app.services import nearby_amenities as NA  # noqa: E402
from backend.app.services.anchors import ANCHOR_FILE, haversine_m  # noqa: E402

NOM_ITEM = {"osm_type": "node", "osm_id": 987654321, "lat": "12.9352", "lon": "77.6245", "name": "Acme Labs Office",
            "category": "office", "type": "company", "address": {"suburb": "Koramangala"}}


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from backend.app.config import settings
    from backend.app.main import app

    try:
        psycopg.connect(settings.DATABASE_URL, connect_timeout=3).close()
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    with TestClient(app) as c:
        yield c


@pytest.fixture
def mock_geocoder():
    calls = []

    def handler(request):
        calls.append(request)
        if "acme" in request.url.params.get("q", "").lower() or request.url.path == "/lookup":
            return httpx.Response(200, json=[NOM_ITEM])
        if "limit me" in request.url.params.get("q", ""):
            return httpx.Response(429)
        return httpx.Response(200, json=[])

    g = geo.NominatimGeocoder(transport=httpx.MockTransport(handler), enabled=True, min_interval=0.0)
    geo.set_geocoder(g)
    yield g, calls
    geo.set_geocoder(None)


# --- places -------------------------------------------------------------------

def test_search_returns_identical_names_with_distinct_ids_and_areas(client):
    res = client.get("/places/search", params={"q": "christ university"}).json()["results"]
    christ = [r for r in res if r["name"].startswith("Christ University")]
    assert len(christ) >= 2 and len({r["id"] for r in christ}) == len(christ)
    assert all(r["place_type"] == "College or university" for r in christ)


def test_search_exact_work_area_and_landmark(client):
    names = [(r["name"], r["place_type"]) for r in client.get("/places/search", params={"q": "manyata"}).json()["results"]]
    assert names[0] == ("Manyata Tech Park", "Workplace")
    hsr = client.get("/places/search", params={"q": "hsr layout"}).json()["results"][0]
    assert hsr["id"] == "loc:hsr-layout" and "work area" in hsr["area"]


def test_search_never_calls_the_geocoder(client, mock_geocoder):
    g, calls = mock_geocoder
    client.get("/places/search", params={"q": "acme labs"})
    assert calls == []


def test_geocode_success_empty_and_rate_limited(client, mock_geocoder):
    ok = client.get("/places/geocode", params={"q": "Acme Labs"}).json()
    assert ok["status"] == "ok" and ok["results"][0]["id"] == "nom:N987654321"
    assert "Nominatim" in ok["disclosure"] and "OpenStreetMap" in ok["attribution"]
    empty = client.get("/places/geocode", params={"q": "zzqx place"}).json()
    assert empty["status"] == "empty" and empty["results"] == []
    limited = client.get("/places/geocode", params={"q": "limit me"}).json()
    assert limited["status"] == "rate_limited" and limited["results"] == []


def test_geocode_timeout_is_reported_not_raised(client):
    def slow(request):
        raise httpx.ConnectTimeout("down", request=request)

    geo.set_geocoder(geo.NominatimGeocoder(transport=httpx.MockTransport(slow), enabled=True, min_interval=0))
    try:
        body = client.get("/places/geocode", params={"q": "anything"}).json()
        assert body["status"] == "timeout" and body["results"] == []
    finally:
        geo.set_geocoder(None)


# --- recommendations ------------------------------------------------------------

BASE = {"min_budget": 15000, "max_budget": 40000, "user_type": "professional"}
LEGACY_FIELDS = ("locality", "rank", "final_score", "commute_bonus", "highlights", "platform_score",
                 "uncapped_score", "listing_count", "avg_rent")


def test_legacy_request_keeps_its_contract(client):
    body = client.post("/recommend", json=BASE | {"office_locality": "whitefield", "priority": "choices"}).json()
    assert body["destination"] is None and body["priorities"] is None and body["work_area_group"] == "Whitefield"
    for item in body["items"]:
        assert all(k in item for k in LEGACY_FIELDS)
        assert item["match_label"] in ("Strong match", "Good match", "Worth a look")


def test_group_match_destination_equals_legacy_work_area(client):
    legacy = client.post("/recommend", json=BASE | {"office_locality": "whitefield", "priority": "affordable"}).json()
    v3 = client.post("/recommend", json=BASE | {"priorities": ["affordable", "commute"],
                                               "destination_id": "loc:whitefield", "destination_text": "Whitefield"}).json()
    assert v3["destination"]["state"] == "group_match"
    assert [(i["locality"], i["final_score"]) for i in v3["items"]] == \
           [(i["locality"], i["final_score"]) for i in legacy["items"]]


def test_geocoded_nominatim_destination_is_re_resolved_on_the_server(client, mock_geocoder):
    g, calls = mock_geocoder
    client.get("/places/geocode", params={"q": "Acme Labs"})
    body = client.post("/recommend", json=BASE | {"priorities": ["food"], "destination_id": "nom:N987654321",
                                                 "destination_text": "Acme Labs"}).json()
    d = body["destination"]
    assert d["state"] == "geocoded" and d["lat"] == 12.9352 and d["name"] == "Acme Labs Office"
    assert all(i["commute_bonus"] == 0 for i in body["items"])
    assert any(i["distance_km"] is not None for i in body["items"])
    assert len(calls) == 1   # the recommendation used the cache, not a second request


def test_unknown_or_tampered_ids_and_free_text_stay_unresolved(client):
    for extra in ({"destination_id": "osm:node/1234567890123", "destination_text": "my office"},
                  {"destination_id": "loc:not-a-real-locality", "destination_text": "x"},
                  {"destination_text": "the blue building near my aunt's house"}):
        body = client.post("/recommend", json=BASE | {"priorities": ["commute"]} | extra).json()
        assert body["destination"]["state"] == "unresolved" and body["items"]
        assert all(i["commute_bonus"] == 0 for i in body["items"])
        assert "could not" in body["destination"]["note"]
    bad = client.post("/recommend", json=BASE | {"destination_id": "javascript:alert(1)"})
    assert bad.status_code == 422


def test_nominatim_failure_does_not_block_recommendations(client):
    def down(request):
        raise httpx.ConnectError("down", request=request)

    geo.set_geocoder(geo.NominatimGeocoder(transport=httpx.MockTransport(down), enabled=True, min_interval=0))
    try:
        body = client.post("/recommend", json=BASE | {"priorities": ["food"], "destination_id": "nom:W5",
                                                     "destination_text": "Some office"})
        assert body.status_code == 200 and body.json()["destination"]["state"] == "unresolved" and body.json()["items"]
    finally:
        geo.set_geocoder(None)


def test_at_most_two_priorities(client):
    assert client.post("/recommend", json=BASE | {"priorities": ["food", "parks", "essentials"]}).status_code == 422
    assert client.post("/recommend", json=BASE | {"priorities": ["nightlife"]}).status_code == 422


def test_options_describe_v3(client):
    o = client.get("/recommend/options").json()
    assert o["max_priorities"] == 2 and o["multi_priorities"] == ["affordable", "commute", "food", "parks", "essentials"]
    assert "quiet" not in o["multi_priorities"]


# --- nearby amenities --------------------------------------------------------------

def test_amenities_are_real_sorted_within_radius_and_deduplicated(client):
    body = client.get("/localities/koramangala/amenities", params={"radius": 800, "limit": 25}).json()
    assert body["available"] and body["anchor"] and body["radius_m"] == 800
    a = body["anchor"]
    for cat in body["categories"]:
        dists = [i["distance_m"] for i in cat["items"]]
        assert dists == sorted(dists) and all(d <= 800 for d in dists)
        for i in cat["items"]:
            assert abs(haversine_m(a["lat"], a["lon"], i["lat"], i["lon"]) - i["distance_m"]) <= 0.01 * i["distance_m"] + 3
        named = [(i["name"], i["lat"], i["lon"]) for i in cat["items"] if i["name"]]
        for x in range(len(named)):
            for y in range(x + 1, len(named)):
                if named[x][0].lower() == named[y][0].lower():
                    assert haversine_m(named[x][1], named[x][2], named[y][1], named[y][2]) > NA.DEDUPE_M


def test_amenities_category_filter_and_metro_unification(client):
    body = client.get("/localities/indira-nagar/amenities", params={"categories": "metro", "radius": 2000}).json()
    assert [c["key"] for c in body["categories"]] == ["metro"]
    kinds = {i["kind"] for i in body["categories"][0]["items"]}
    assert kinds <= {"metro station", "railway station"} and kinds
    assert client.get("/localities/indira-nagar/amenities", params={"radius": 5000}).status_code == 422


def test_amenities_counts_agree_with_stored_features(client):
    # The endpoint's de-duplicated count within 1 km vs the feature store's restaurants_1km.
    for name in ("koramangala", "indira-nagar", "hsr-layout", "whitefield", "jayanagar"):
        body = client.get(f"/localities/{name}/amenities", params={"categories": "food", "radius": 1000}).json()
        detail = client.get(f"/localities/{name}").json()
        stored = next(a["value"] for a in detail["accessibility"] if a["feature"] == "restaurants_1km")
        got = body["categories"][0]["count_within_radius"]
        assert abs(got - stored) <= max(3, 0.05 * stored), (name, got, stored)


def test_amenities_explain_missing_anchor_and_unmapped_area(client):
    unanchored = client.get("/localities").json()["items"]
    name = next(i["locality"] for i in unanchored if not i["has_anchor"])
    body = client.get(f"/localities/{name}/amenities").json()
    assert body["available"] is False and "verified map location" in body["unavailable_reason"]
    out = client.get("/localities/attibele/amenities").json()
    assert out["available"] is False and out["anchor"] and "not been mapped" in out["unavailable_reason"]


def test_amenities_work_on_the_baseline_schema(client, monkeypatch):
    baseline = {"amenity_id", "locality_id", "osm_type", "osm_id", "amenity_type", "name", "address", "latitude",
                "longitude", "geometry", "created_at"}
    monkeypatch.setattr(NA, "_columns", lambda conn: baseline)
    body = client.get("/localities/koramangala/amenities", params={"categories": "food"}).json()
    assert body["available"] and body["categories"][0]["items"]
    monkeypatch.setattr(NA, "_columns", lambda conn: None)
    gone = client.get("/localities/koramangala/amenities").json()
    assert gone["available"] is False and "not loaded" in gone["unavailable_reason"]


def test_amenities_unavailable_when_only_features_are_loaded(client, monkeypatch):
    # Accessibility features present but core.amenity holding only the curated metro list
    # (a features-only restoration): the map must say "not loaded", never "0 places nearby".
    monkeypatch.setattr(NA, "_has_osm_rows", lambda conn: False)
    body = client.get("/localities/koramangala/amenities", params={"categories": "food"}).json()
    assert body["available"] is False and body["amenity_measured"] is True
    assert "not loaded" in body["unavailable_reason"] and body["categories"] == []


# --- anchors and labels ------------------------------------------------------------

def test_anchor_file_matches_the_database():
    from backend.app.config import settings

    data = json.loads(ANCHOR_FILE.read_text(encoding="utf-8"))
    with psycopg.connect(settings.DATABASE_URL) as conn:
        rows = {r[0]: r for r in conn.execute(
            """SELECT a.locality_id::text, l.name, ST_Y(a.anchor), ST_X(a.anchor), a.confidence FROM core.locality_anchor a
               JOIN core.locality l USING (locality_id) WHERE a.status = 'resolved'
                 AND a.confidence IN ('high', 'medium')""").fetchall()}
    assert data["count"] == len(data["anchors"]) == len(rows)
    for a in data["anchors"]:
        lid, name, lat, lon, conf = rows[a["locality_id"]]
        assert (a["name"], a["confidence"]) == (name, conf)
        assert abs(a["lat"] - lat) < 1e-6 and abs(a["lon"] - lon) < 1e-6
        assert a["source"] == "OpenStreetMap/Nominatim" and a["verified_at"]


def test_list_and_detail_never_turn_missing_into_zero(client):
    items = client.get("/localities").json()["items"]
    unmeasured = [i for i in items if not i["amenity_measured"]]
    assert unmeasured and all(i["lifestyle_labels"] == [] and i["highlights"] == [] for i in unmeasured)
    detail = client.get(f"/localities/{unmeasured[0]['locality'].replace(' ', '-')}").json()
    assert all(f["fact"] is None for f in detail["amenity_facts"])
    measured = client.get("/localities/koramangala").json()
    assert measured["amenity_measured"] and measured["amenities_as_of"]


# --- NivBot explains the questionnaire's own ranking -----------------------------

def _seed(ranked, **over):
    state = {"intent": "recommendation", "budget_min": 25000, "budget_max": 40000, "lifestyle": "student",
             "priorities": ["food", "parks"], "destination_id": "lm:manyata-tech-park",
             "destination_text": "Manyata Tech Park", "ranked": ranked[:5], "localities": ranked[:3]}
    state.update(over)
    return state


def _recommend(client):
    body = {"min_budget": 25000, "max_budget": 40000, "user_type": "student", "priorities": ["food", "parks"],
            "destination_id": "lm:manyata-tech-park", "destination_text": "Manyata Tech Park", "limit": 5}
    return client.post("/recommend", json=body).json()


def test_nivbot_explains_the_two_priority_destination_ranking(client):
    rec = _recommend(client)
    ranked = [i["locality"] for i in rec["items"]]
    r = client.post("/nivbot/chat", json={"question": "Why is the first one top?", "compare_names": ranked[:3],
                                          "state": _seed(ranked)}).json()
    assert r["grounded"]
    first = rec["items"][0]
    # The engine's own reason, carried as evidence, appears in the answer.
    assert first["explanation"].rstrip(".") in r["answer"]
    assert any(c["field"] == "engine_explanation" and c["locality"] == first["locality"] for c in r["citations"])
    inputs = next(c for c in r["citations"] if c["field"] == "engine_inputs")
    assert "food options nearby and parks and green spaces nearby" in inputs["display"]
    assert "Manyata Tech Park" in inputs["display"] and "work-area group" in inputs["display"]
    # The state keeps the questionnaire's request for the next turn.
    assert r["state"]["priorities"] == ["food", "parks"]
    assert r["state"]["destination_id"] == "lm:manyata-tech-park"


def test_nivbot_reproduces_the_recommendation_order(client):
    rec = _recommend(client)
    ranked = [i["locality"] for i in rec["items"]]
    second = ranked[1]
    r = client.post("/nivbot/chat", json={"question": f"Why is {second} ranked second?",
                                          "state": _seed(ranked)}).json()
    rank = next(c for c in r["citations"] if c["field"] == "engine_rank" and c["locality"] == second)
    assert rank["value"] == 2  # the same position as POST /recommend
    assert r["presentation"]["summary"]["text"].startswith(f"#2 {second} in your results: ")
    # The score arithmetic stays in the full answer, out of the concise view.
    assert "× 0.25" in r["answer"] and all("× 0.25" not in b["text"] for b in r["presentation"]["bullets"])


def test_nivbot_state_drops_tampered_destinations_and_unknown_priorities(client):
    rec = _recommend(client)
    ranked = [i["locality"] for i in rec["items"]]
    state = _seed(ranked, priorities=["food", "nightlife"], destination_id="lm:../../etc", destination_text=None)
    r = client.post("/nivbot/chat", json={"question": "Why is the first one top?", "state": state}).json()
    assert r["state"]["priorities"] == ["food"]
    # An unknown id is never trusted: the server re-resolves it, finds nothing, and says so.
    inputs = next(c for c in r["citations"] if c["field"] == "engine_inputs")
    assert "not located, so it does not change the ranking" in inputs["display"]


def test_a_stated_priority_replaces_the_questionnaire_priorities(client):
    rec = _recommend(client)
    ranked = [i["locality"] for i in rec["items"]]
    r = client.post("/nivbot/chat", json={"question": "What if I care most about lower rent?",
                                          "state": _seed(ranked)}).json()
    assert r["state"]["priorities"] == []


# --- a database without the accessibility features (production until they are restored) ---------

@pytest.fixture
def nothing_measured(monkeypatch):
    """Every accessibility value absent, as on production, where only the listing-derived features exist."""
    from backend.app.rag import access as A

    real = A.fetch_values

    def absent(*args, **kwargs):
        rows = real(*args, **kwargs)
        return {lid: {f: {**r, "feature_value": None, "status": "not_computed", "reason": None}
                      for f, r in per.items()} for lid, per in rows.items()}

    monkeypatch.setattr(A, "fetch_values", absent)


@pytest.mark.parametrize("budget", [(0, 15000), (25000, 40000), (60000, 200000)])
@pytest.mark.parametrize("priorities", [["affordable", "food"], ["parks", "essentials"], ["commute"]])
@pytest.mark.parametrize("question", ["Why is the first one ranked first?", "What about for a family?",
                                      "Tell me about the first one", "Compare the first two"])
def test_nivbot_stays_grounded_without_accessibility_data(client, nothing_measured, budget, priorities, question):
    lo, hi = budget
    body = {"min_budget": lo, "max_budget": hi, "user_type": "student", "priorities": priorities, "limit": 5}
    rec = client.post("/recommend", json=body).json()
    ranked = [i["locality"] for i in rec["items"]]
    assert ranked and not any(i["amenity_measured"] for i in rec["items"])
    state = _seed(ranked, budget_min=lo, budget_max=hi, priorities=priorities, destination_id=None,
                  destination_text=None)
    r = client.post("/nivbot/chat", json={"question": question, "state": state}).json()
    assert r["grounded"], (r["validation"]["issues"], r["answer"])
    if question.startswith("Why") and "food" in priorities:
        assert "not yet mapped" in r["answer"] and "has no data on restaurants" in r["answer"]


def test_amenities_not_loaded_is_not_blamed_on_the_locality(client, nothing_measured):
    body = client.get("/localities/koramangala/amenities").json()
    assert body["available"] is False and body["amenity_measured"] is False and body["anchor"]
    assert "not been loaded" in body["unavailable_reason"] and "outside the area" not in body["unavailable_reason"]


def test_high_budget_small_sample_note_is_cited(client):
    r = client.post("/nivbot/chat", json={"question": "Recommend localities for a couple with a budget of 60000 to 200000"}).json()
    assert "fewer than 5 listings" in r["answer"]
    assert r["grounded"], r["validation"]["issues"]


def test_the_small_sample_threshold_is_evidenced_on_later_pages_too(client):
    body = {"min_budget": 60000, "max_budget": 200000, "user_type": "professional",
            "priorities": ["affordable", "food"], "limit": 10}
    ranked = [i["locality"] for i in client.post("/recommend", json=body).json()["items"]]
    state = _seed(ranked, budget_min=60000, budget_max=200000, priorities=["affordable", "food"],
                  destination_id=None, destination_text=None)
    r = client.post("/nivbot/chat", json={"question": "Show me more like these", "state": state}).json()
    assert "More matches" in r["answer"] and "fewer than 5 listings" in r["answer"]
    assert r["grounded"], r["validation"]["issues"]
