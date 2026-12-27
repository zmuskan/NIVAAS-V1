"""Work/study destination search and resolution.

Search (local, every keystroke is fine): a catalogue built from the database
and the code, never from the user's input:

* the 183 scored localities (coordinates from verified anchors when available);
* the active workplace landmarks of services/landmarks.py (work-area group known);
* named OpenStreetMap places in core.amenity that people commonly work or
  study at: colleges and universities, schools, hospitals, metro and railway
  stations (when the table exists; production may not have it).

Destination identifiers are opaque strings the backend re-resolves itself, so
a browser cannot inject coordinates:

    loc:<slug>          a scored locality
    lm:<slug>           a workplace landmark
    osm:<type>/<id>     a named OpenStreetMap place in core.amenity
    nom:<N|W|R><id>     a Nominatim result (cache, else one Nominatim lookup)

Resolution states:

    group_match  the destination selects an existing work-area group, and the
                 engine's existing work-area bonus applies (unchanged rules);
    geocoded     a verified place with coordinates but no work-area group:
                 straight-line distances are shown; the ranking does not use them;
    unresolved   NIVAAS could not locate it: the text is kept, no location bonus.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from psycopg.rows import dict_row

from backend.app.services import geocoder as geo
from backend.app.services.anchors import Anchor, haversine_m, load_anchors
from backend.app.services.landmarks import active_landmarks, find_landmark

CATALOGUE_TTL_SECONDS = 600.0
SEARCH_LIMIT = 8
_PLACE_TYPES = {"college": "College or university", "school": "School", "hospital": "Hospital",
                "metro": "Metro station", "metro_station": "Railway station"}
_TYPE_ORDER = {"Locality": 0, "Workplace": 1, "College or university": 2, "Metro station": 3,
               "Railway station": 4, "Hospital": 5, "School": 6}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    place_type: str
    area: str | None
    lat: float | None
    lon: float | None
    source: str
    cluster: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "place_type": self.place_type, "area": self.area,
                "lat": self.lat, "lon": self.lon, "source": self.source}


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

_SCORED_SQL = """SELECT DISTINCT l.name FROM core.locality l
JOIN feature_store.locality_feature f ON f.locality_id = l.locality_id AND f.feature_name = 'final_score'"""

_OSM_SQL = """
SELECT amenity_type, name, osm_type, osm_id, ST_Y(geometry) AS lat, ST_X(geometry) AS lon
FROM core.amenity
WHERE amenity_type = ANY(%s) AND name IS NOT NULL AND length(trim(name)) > 2 AND osm_id IS NOT NULL
"""


def _nearest_area(lat: float, lon: float, anchors: list[Anchor], max_m: float = 3000.0) -> str | None:
    best = min(((haversine_m(lat, lon, a.lat, a.lon), a.name) for a in anchors), default=None)
    return best[1] if best and best[0] <= max_m else None


def _cluster_of(name: str) -> str | None:
    from backend.app.services.recommendation_service import resolve_work_cluster

    return resolve_work_cluster(name)


def build_catalogue(conn) -> list[Place]:
    from backend.app.services.recommendation_service import WORK_CLUSTER_LABELS

    anchors = load_anchors(conn)
    anchor_list = list(anchors.values())
    out: list[Place] = []
    for (name,) in conn.execute(_SCORED_SQL).fetchall():
        a = anchors.get(name)
        cluster = _cluster_of(name)
        out.append(Place(f"loc:{slug(name)}", name, "Locality",
                         f"{WORK_CLUSTER_LABELS[cluster]} work area" if cluster else None,
                         a.lat if a else None, a.lon if a else None, "NIVAAS locality", cluster))
    for lm in active_landmarks():
        out.append(Place(f"lm:{slug(lm.canonical)}", lm.canonical, "Workplace",
                         f"{WORK_CLUSTER_LABELS[lm.cluster]} work area", None, None,
                         "NIVAAS workplace landmark", lm.cluster))
    if _osm_available(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(_OSM_SQL, (list(_PLACE_TYPES),)).fetchall()
        seen: set[tuple[str, str]] = set()
        for r in rows:
            lat, lon = float(r["lat"]), float(r["lon"])
            if not geo.in_bengaluru(lat, lon):
                continue
            area = _nearest_area(lat, lon, anchor_list)
            key = (norm(r["name"]), area or f"{lat:.3f},{lon:.3f}")
            if key in seen:      # the same named place mapped twice (node + outline) in one area
                continue
            seen.add(key)
            out.append(Place(f"osm:{r['osm_type']}/{r['osm_id']}", r["name"].strip(),
                             _PLACE_TYPES[r["amenity_type"]], area, round(lat, 6), round(lon, 6),
                             "NIVAAS metro station list" if r["amenity_type"] == "metro" else "OpenStreetMap"))
    return out


def _osm_available(conn) -> bool:
    if not conn.execute("SELECT to_regclass('core.amenity') IS NOT NULL").fetchone()[0]:
        return False
    cols = {r[0] for r in conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'core.amenity'::regclass AND attnum > 0 "
        "AND NOT attisdropped").fetchall()}
    return {"amenity_type", "name", "osm_type", "osm_id", "geometry"} <= cols


class Catalogue:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._places: list[Place] = []
        self._by_id: dict[str, Place] = {}
        self._index: list[tuple[str, list[str], Place]] = []
        self._loaded = 0.0

    def places(self, conn) -> list[Place]:
        with self._lock:
            if not self._places or time.monotonic() - self._loaded > CATALOGUE_TTL_SECONDS:
                self._places = build_catalogue(conn)
                self._by_id = {p.id: p for p in self._places}
                self._index = [(norm(p.name), norm(p.name).split(), p) for p in self._places]
                self._loaded = time.monotonic()
            return self._places

    def get(self, conn, place_id: str) -> Place | None:
        self.places(conn)
        return self._by_id.get(place_id)

    def search(self, conn, query: str, limit: int = SEARCH_LIMIT) -> list[Place]:
        self.places(conn)
        q = norm(query)
        if len(q) < 2:
            return []
        q_tokens = q.split()
        q_compact = q.replace(" ", "")
        scored: list[tuple[int, int, int, str, Place]] = []
        lm = find_landmark(query, prefix=True)
        for name, tokens, p in self._index:
            compact = name.replace(" ", "")
            type_tokens = norm(p.place_type).split() + (["station"] if "station" in p.place_type.lower() else [])
            if name == q:
                s = 100
            elif compact == q_compact:
                s = 90                      # "indiranagar" vs "Indira Nagar"
            elif name.startswith(q) or compact.startswith(q_compact):
                s = 80
            elif all(any(t.startswith(qt) for t in tokens) for qt in q_tokens):
                s = 60
            elif (any(any(t.startswith(qt) for t in tokens) or compact.startswith(qt) for qt in q_tokens)
                  and all(any(t.startswith(qt) for t in tokens + type_tokens) or compact.startswith(qt)
                          for qt in q_tokens)):
                s = 55                      # "indiranagar metro": name + place type
            elif q in name or q_compact in compact:
                s = 40
            else:
                continue
            if lm and p.id == f"lm:{slug(lm.canonical)}":
                s = max(s, 95)
            scored.append((-s, _TYPE_ORDER.get(p.place_type, 9), len(name), name, p))
        if lm and not any(p.id == f"lm:{slug(lm.canonical)}" for *_, p in scored):
            p = self._by_id.get(f"lm:{slug(lm.canonical)}")
            if p:
                scored.append((-95, 1, 0, "", p))
        scored.sort(key=lambda t: t[:4])
        return [p for *_, p in scored[:limit]]

    def clear(self) -> None:
        with self._lock:
            self._places, self._by_id, self._index, self._loaded = [], {}, [], 0.0


CATALOGUE = Catalogue()


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Destination:
    text: str
    state: str                       # group_match | geocoded | unresolved
    id: str | None = None
    name: str | None = None
    place_type: str | None = None
    source: str | None = None
    lat: float | None = None
    lon: float | None = None
    cluster: str | None = None
    note: str = ""

    @property
    def has_point(self) -> bool:
        return self.lat is not None and self.lon is not None

    def as_dict(self, cluster_labels: dict[str, str]) -> dict[str, Any]:
        return {"id": self.id, "text": self.text, "name": self.name, "place_type": self.place_type,
                "state": self.state, "source": self.source, "lat": self.lat, "lon": self.lon,
                "work_area_group": cluster_labels.get(self.cluster) if self.cluster else None,
                "note": self.note}


def _from_place(p: Place, text: str) -> Destination:
    from backend.app.services.recommendation_service import WORK_CLUSTER_LABELS

    cluster = p.cluster or _cluster_of(p.name)
    if cluster:
        return Destination(text or p.name, "group_match", p.id, p.name, p.place_type, p.source, p.lat, p.lon,
                           cluster, f"Localities in the {WORK_CLUSTER_LABELS[cluster]} work-area group get "
                                    "the work-area bonus.")
    if p.lat is not None:
        return Destination(text or p.name, "geocoded", p.id, p.name, p.place_type, p.source, p.lat, p.lon, None,
                           f"Distances from {p.name} are shown in a straight line. The ranking does not use "
                           "distance yet; it is under review.")
    return Destination(text or p.name, "unresolved", p.id, p.name, p.place_type, p.source, None, None, None,
                       f"NIVAAS knows {p.name} but has no verified map location for it, so recommendations do "
                       "not use where you work or study.")


def _unresolved(text: str, reason: str | None = None) -> Destination:
    shown = text.strip() or "that place"
    return Destination(text, "unresolved", note=reason or (
        f"NIVAAS could not locate “{shown}”, so recommendations do not use where you work or study."))


def resolve_destination(conn, destination_id: str | None, text: str | None,
                        geocoder: geo.NominatimGeocoder | None = None) -> Destination | None:
    """Re-resolve a destination on the server. None when neither id nor text is given."""
    text = (text or "").strip()[:120]
    did = (destination_id or "").strip()
    if not did and not text:
        return None
    if did:
        if did.startswith("nom:"):
            g = geocoder or geo.get_geocoder()
            try:
                place = g.lookup(did)
            except geo.GeocoderError:
                return _unresolved(text, f"OpenStreetMap's place search could not confirm “{text or did}” right "
                                         "now, so recommendations do not use where you work or study.")
            if place is None:
                return _unresolved(text)
            p = Place(place.id, place.name, place.place_type, place.area, place.lat, place.lon, place.source)
            return _from_place(p, text)
        p = CATALOGUE.get(conn, did)
        if p is None:
            return _unresolved(text)   # unknown or tampered id: never trusted
        return _from_place(p, text)
    # Text only (the legacy office_locality field, or no suggestion chosen): local, exact matches only.
    from backend.app.services.recommendation_service import resolve_work_cluster

    cluster = resolve_work_cluster(text)
    exact = [p for p in CATALOGUE.places(conn) if norm(p.name) == norm(text) and p.place_type in ("Locality",
                                                                                                    "Workplace")]
    if exact:
        return _from_place(exact[0], text)
    if cluster:
        from backend.app.services.recommendation_service import WORK_CLUSTER_LABELS

        return Destination(text, "group_match", None, text, "Work area", "NIVAAS work-area group", None, None,
                           cluster, f"Localities in the {WORK_CLUSTER_LABELS[cluster]} work-area group get the "
                                    "work-area bonus.")
    return _unresolved(text)
