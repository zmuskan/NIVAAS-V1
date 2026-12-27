"""OpenStreetMap Nominatim lookup for work/study destinations (user-triggered only).

Usage policy (https://operations.osmfoundation.org/policies/nominatim/):

* an identifying User-Agent (settings.NOMINATIM_USER_AGENT), never a library default;
* at most one request per second for the whole process (a lock plus a minimum
  interval); a request that would wait longer than a few seconds is refused
  as rate-limited instead of queueing;
* results are cached (query -> results, and id -> place) so repeated searches
  and the recommendation request that follows do not query again;
* no autocomplete: the API calls this only for a search the user submitted;
* attribution ("© OpenStreetMap contributors") is returned with every result.

Searches are bounded to a Bengaluru viewbox. Failures return a status
(rate_limited, timeout, unavailable, disabled), never fabricated places.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

import httpx

from backend.app.config import settings

# lon_min, lat_max, lon_max, lat_min  (Nominatim viewbox order: x1,y1,x2,y2)
BENGALURU_VIEWBOX = (77.35, 13.25, 77.85, 12.75)
ATTRIBUTION = "© OpenStreetMap contributors, ODbL 1.0 (search by Nominatim)"
DISCLOSURE = "This search is sent to OpenStreetMap's Nominatim service to find the place."
_WAIT_LIMIT_SECONDS = 3.0


class GeocoderError(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status   # rate_limited | timeout | unavailable | disabled


@dataclass(frozen=True)
class GeoPlace:
    id: str            # "nom:<N|W|R><osm_id>"
    name: str
    place_type: str
    area: str | None
    lat: float
    lon: float
    source: str = "OpenStreetMap Nominatim"

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "place_type": self.place_type, "area": self.area,
                "lat": self.lat, "lon": self.lon, "source": self.source}


def in_bengaluru(lat: float, lon: float) -> bool:
    x1, y1, x2, y2 = BENGALURU_VIEWBOX
    return x1 <= lon <= x2 and y2 <= lat <= y1


def _humanise(cls: str, typ: str) -> str:
    if typ in ("yes", "") or typ is None:
        typ = cls
    return re.sub(r"_+", " ", typ).strip().capitalize() or "Place"


_AREA_KEYS = ("suburb", "neighbourhood", "quarter", "city_district", "residential", "village", "town")


def _parse(item: dict[str, Any]) -> GeoPlace | None:
    try:
        lat, lon = float(item["lat"]), float(item["lon"])
        osm_type, osm_id = str(item["osm_type"])[:1].upper(), int(item["osm_id"])
    except (KeyError, TypeError, ValueError):
        return None
    if osm_type not in ("N", "W", "R") or not in_bengaluru(lat, lon):
        return None
    address = item.get("address") or {}
    name = (item.get("name") or "").strip() or str(item.get("display_name", "")).split(",")[0].strip()
    if not name:
        return None
    area = next((address[k] for k in _AREA_KEYS if address.get(k) and address[k] != name), None)
    return GeoPlace(f"nom:{osm_type}{osm_id}", name[:120], _humanise(item.get("category") or item.get("class", ""),
                                                                    item.get("type", "")),
                    area, round(lat, 6), round(lon, 6))


@dataclass
class _Cache:
    ttl: float
    max_entries: int
    data: "OrderedDict[str, tuple[float, Any]]" = field(default_factory=OrderedDict)

    def get(self, key: str) -> Any | None:
        hit = self.data.get(key)
        if hit is None:
            return None
        stamp, value = hit
        if time.monotonic() - stamp > self.ttl:
            self.data.pop(key, None)
            return None
        self.data.move_to_end(key)
        return value

    def put(self, key: str, value: Any) -> None:
        self.data[key] = (time.monotonic(), value)
        self.data.move_to_end(key)
        while len(self.data) > self.max_entries:
            self.data.popitem(last=False)


class NominatimGeocoder:
    def __init__(self, base_url: str | None = None, user_agent: str | None = None,
                 min_interval: float | None = None, timeout: float | None = None,
                 transport: httpx.BaseTransport | None = None, enabled: bool | None = None):
        self.enabled = (settings.GEOCODER_PROVIDER.lower() == "nominatim") if enabled is None else enabled
        self.base_url = (base_url or settings.NOMINATIM_BASE_URL).rstrip("/")
        self.min_interval = settings.NOMINATIM_MIN_INTERVAL_SECONDS if min_interval is None else min_interval
        self._client = httpx.Client(
            timeout=settings.NOMINATIM_TIMEOUT_SECONDS if timeout is None else timeout,
            headers={"User-Agent": user_agent or settings.NOMINATIM_USER_AGENT, "Accept-Language": "en"},
            transport=transport,
        )
        self._lock = threading.Lock()
        self._last_call = 0.0
        self.calls = 0
        self.searches = _Cache(settings.NOMINATIM_CACHE_TTL_SECONDS, settings.NOMINATIM_CACHE_MAX_ENTRIES)
        self.places = _Cache(settings.NOMINATIM_CACHE_TTL_SECONDS, settings.NOMINATIM_CACHE_MAX_ENTRIES * 5)

    # -- transport ------------------------------------------------------
    def _get(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if not self.enabled:
            raise GeocoderError("disabled", "Place lookup outside NIVAAS is switched off.")
        if not self._lock.acquire(timeout=_WAIT_LIMIT_SECONDS):
            raise GeocoderError("rate_limited", "Place search is busy. Please try again in a moment.")
        try:
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                self.calls += 1
                response = self._client.get(f"{self.base_url}{path}", params=params)
            finally:
                self._last_call = time.monotonic()
        except httpx.TimeoutException as exc:
            raise GeocoderError("timeout", "OpenStreetMap's place search did not answer in time.") from exc
        except httpx.HTTPError as exc:
            raise GeocoderError("unavailable", "OpenStreetMap's place search could not be reached.") from exc
        finally:
            self._lock.release()
        if response.status_code in (429, 509):
            raise GeocoderError("rate_limited", "OpenStreetMap's place search is limiting requests right now.")
        if response.status_code != 200:
            raise GeocoderError("unavailable", "OpenStreetMap's place search returned an error.")
        try:
            body = response.json()
        except ValueError as exc:
            raise GeocoderError("unavailable", "OpenStreetMap's place search sent an unreadable answer.") from exc
        return body if isinstance(body, list) else []

    # -- API ------------------------------------------------------------
    def search(self, query: str, limit: int = 6) -> list[GeoPlace]:
        key = re.sub(r"\s+", " ", query.strip().lower())
        cached = self.searches.get(key)
        if cached is not None:
            return cached
        x1, y1, x2, y2 = BENGALURU_VIEWBOX
        items = self._get("/search", {
            "q": query.strip(), "format": "jsonv2", "addressdetails": 1, "limit": limit, "countrycodes": "in",
            "viewbox": f"{x1},{y1},{x2},{y2}", "bounded": 1,
        })
        places = [p for p in (_parse(i) for i in items) if p is not None]
        self.searches.put(key, places)
        for p in places:
            self.places.put(p.id, p)
        return places

    def lookup(self, place_id: str) -> GeoPlace | None:
        """Re-resolve a "nom:" id (from cache, else one Nominatim lookup). None if unknown or outside Bengaluru."""
        m = re.fullmatch(r"nom:([NWR])(\d{1,15})", place_id or "")
        if not m:
            return None
        cached = self.places.get(place_id)
        if cached is not None:
            return cached
        items = self._get("/lookup", {"osm_ids": f"{m.group(1)}{m.group(2)}", "format": "jsonv2",
                                      "addressdetails": 1})
        place = next((p for p in (_parse(i) for i in items) if p is not None and p.id == place_id), None)
        if place:
            self.places.put(place_id, place)
        return place


_geocoder: NominatimGeocoder | None = None
_geocoder_lock = threading.Lock()


def get_geocoder() -> NominatimGeocoder:
    global _geocoder
    with _geocoder_lock:
        if _geocoder is None:
            _geocoder = NominatimGeocoder()
        return _geocoder


def set_geocoder(geocoder: NominatimGeocoder | None) -> None:
    """Tests replace the process geocoder (e.g. with a mock transport)."""
    global _geocoder
    with _geocoder_lock:
        _geocoder = geocoder
