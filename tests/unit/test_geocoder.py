"""Nominatim client: policy, parsing, caching and failures (mock transport; no network)."""

from __future__ import annotations

import time

import httpx
import pytest

from backend.app.services.geocoder import GeocoderError, NominatimGeocoder

ITEM = {"osm_type": "way", "osm_id": 38774082, "lat": "12.9337", "lon": "77.6051", "name": "Christ University",
        "category": "amenity", "type": "university", "display_name": "Christ University, Hosur Road, Bengaluru",
        "address": {"suburb": "S.G. Palya", "city": "Bengaluru"}}
OUTSIDE = dict(ITEM, osm_id=1, lat="13.9", lon="75.5", name="Christ University (elsewhere)")


def make(handler, **kw):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request)

    g = NominatimGeocoder(transport=httpx.MockTransport(wrapped), enabled=True, min_interval=kw.pop("interval", 0.0),
                          user_agent="NIVAAS-test/1.0 (unit tests)", **kw)
    return g, calls


def test_search_parses_bounds_and_identifies_itself():
    g, calls = make(lambda r: httpx.Response(200, json=[ITEM, OUTSIDE]))
    places = g.search("christ university")
    assert [p.as_dict()["name"] for p in places] == ["Christ University"]   # outside Bengaluru dropped
    p = places[0]
    assert (p.id, p.place_type, p.area) == ("nom:W38774082", "University", "S.G. Palya")
    req = calls[0]
    assert req.headers["user-agent"].startswith("NIVAAS") and "python-httpx" not in req.headers["user-agent"]
    assert req.url.params["bounded"] == "1" and req.url.params["countrycodes"] == "in"
    assert req.url.path == "/search"


def test_results_are_cached_for_search_and_lookup():
    g, calls = make(lambda r: httpx.Response(200, json=[ITEM]))
    g.search("Christ University")
    g.search("  christ   university ")
    assert g.lookup("nom:W38774082").name == "Christ University"
    assert len(calls) == 1


def test_lookup_rejects_malformed_ids_without_a_request():
    g, calls = make(lambda r: httpx.Response(200, json=[ITEM]))
    assert g.lookup("nom:X1") is None and g.lookup("osm:way/1") is None and g.lookup("nom:W1; DROP") is None
    assert calls == []


def test_lookup_queries_once_when_not_cached():
    g, calls = make(lambda r: httpx.Response(200, json=[ITEM]))
    assert g.lookup("nom:W38774082").lat == 12.9337
    assert calls[0].url.path == "/lookup" and calls[0].url.params["osm_ids"] == "W38774082"


def test_minimum_interval_between_requests():
    g, calls = make(lambda r: httpx.Response(200, json=[]), interval=0.3)
    start = time.monotonic()
    g.search("a place")
    g.search("another place")
    # 20 ms of slack for the Windows clock's granularity
    assert time.monotonic() - start >= 0.28 and len(calls) == 2


@pytest.mark.parametrize("handler,status", [
    (lambda r: httpx.Response(429), "rate_limited"),
    (lambda r: httpx.Response(503), "unavailable"),
    (lambda r: httpx.Response(200, text="not json"), "unavailable"),
])
def test_http_failures_become_statuses(handler, status):
    g, _ = make(handler)
    with pytest.raises(GeocoderError) as exc:
        g.search("christ university")
    assert exc.value.status == status


def test_timeout_and_disabled():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    g, _ = make(slow)
    with pytest.raises(GeocoderError) as exc:
        g.search("x y")
    assert exc.value.status == "timeout"
    off = NominatimGeocoder(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[ITEM])), enabled=False)
    with pytest.raises(GeocoderError) as exc:
        off.search("christ university")
    assert exc.value.status == "disabled" and off.calls == 0


def test_empty_results_are_not_invented():
    g, _ = make(lambda r: httpx.Response(200, json=[]))
    assert g.search("nowhere at all") == []
