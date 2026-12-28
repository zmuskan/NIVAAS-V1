"""Named, mapped amenities near a locality's verified reference point (read-only).

Reads core.amenity with the columns of the baseline schema only
(amenity_type, name, geometry, osm_type, osm_id), which production has; the
migration-004 columns are not required. Their presence is checked before the
query, and a database without the table or columns gets an explanation, not
an error and never an empty map that looks like "nothing here".

Distances are PostGIS geography (spheroid) distances in metres from the
anchor: straight line, not road distance or travel time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from psycopg.rows import dict_row

from backend.app.services.anchors import Anchor, haversine_m

MAX_RADIUS_M = 2000
DEFAULT_RADIUS_M = 1000
DEFAULT_LIMIT = 8
MAX_LIMIT = 25
SOURCE = "OpenStreetMap (core.amenity)"
ATTRIBUTION = "© OpenStreetMap contributors, ODbL 1.0"


@dataclass(frozen=True)
class MapCategory:
    key: str
    label: str
    amenity_types: tuple[str, ...]
    noun: str


# "metro" (Namma Metro stations) and "metro_station" (railway=station) are one category.
MAP_CATEGORIES: dict[str, MapCategory] = {c.key: c for c in (
    MapCategory("metro", "Metro", ("metro", "metro_station"), "metro stations"),
    MapCategory("bus", "Bus", ("bus_stop",), "bus stops"),
    MapCategory("food", "Food", ("restaurant",), "restaurants and cafés"),
    MapCategory("grocery_pharmacy", "Grocery and pharmacy", ("supermarket", "pharmacy"),
                "grocery stores and pharmacies"),
    MapCategory("healthcare", "Healthcare", ("hospital", "clinic"), "hospitals and clinics"),
    MapCategory("education", "Education", ("school", "college"), "schools and colleges"),
    MapCategory("parks", "Parks", ("park",), "parks and gardens"),
    MapCategory("gyms", "Gyms", ("gym",), "gyms"),
)}
_TYPE_TO_CATEGORY = {t: c.key for c in MAP_CATEGORIES.values() for t in c.amenity_types}
_TYPE_NOUN = {"metro": "metro station", "metro_station": "railway station", "bus_stop": "bus stop",
              "restaurant": "restaurant", "supermarket": "grocery store", "pharmacy": "pharmacy",
              "hospital": "hospital", "clinic": "clinic", "school": "school", "college": "college",
              "park": "park", "gym": "gym"}
# A handful of ingested rows carry a source tag that contradicts their category
# (e.g. a theatre stored as a park). Excluded when the source_category column exists.
_MISFILED = {("park", "amenity=theatre"), ("supermarket", "amenity=ice_cream"), ("pharmacy", "amenity=fast_food")}

SYNTHETIC_ID_TYPES = {"metro"}
_REQUIRED = ("amenity_type", "name", "geometry", "osm_type", "osm_id")
DEDUPE_M = 75.0

_SQL = """
SELECT amenity_type, name, osm_type, osm_id, {source_category} AS source_category,
       ST_Y(geometry) AS lat, ST_X(geometry) AS lon,
       ST_Distance(geometry::geography, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography) AS distance_m
FROM core.amenity
WHERE amenity_type = ANY(%(types)s)
  AND ST_DWithin(geometry::geography, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(radius)s)
ORDER BY distance_m, osm_type, osm_id
"""


def _columns(conn) -> set[str] | None:
    if not conn.execute("SELECT to_regclass('core.amenity') IS NOT NULL").fetchone()[0]:
        return None
    rows = conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'core.amenity'::regclass AND attnum > 0 AND NOT attisdropped"
    ).fetchall()
    return {r[0] for r in rows}


def schema_problem(conn) -> str | None:
    """Why nearby amenities cannot be read from this database, or None."""
    cols = _columns(conn)
    if cols is None:
        return "Mapped amenity records are not loaded in this database."
    missing = [c for c in _REQUIRED if c not in cols]
    if missing:
        return "Mapped amenity records here lack the columns needed for the map."
    if not _has_osm_rows(conn):
        # Only the curated metro list is present (as on a database whose accessibility features
        # were loaded without the amenity rows): empty categories would read as "none nearby".
        return "Mapped amenity records are not loaded in this database."
    return None


def _has_osm_rows(conn) -> bool:
    """Whether core.amenity holds OpenStreetMap rows, not only the curated metro list."""
    return bool(conn.execute(
        "SELECT EXISTS (SELECT 1 FROM core.amenity WHERE amenity_type <> ALL(%s))", (sorted(SYNTHETIC_ID_TYPES),)
    ).fetchone()[0])


def _norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _dedupe(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop duplicate facilities: the same name and category mapped twice (e.g. a node and a
    building outline) within DEDUPE_M of each other; rows arrive nearest first, so the nearest stays."""
    kept: list[dict[str, Any]] = []
    for r in rows:
        key = _norm(r["name"])
        dup = False
        for k in kept:
            if k["category"] != r["category"]:
                continue
            same_name = key and _norm(k["name"]) == key
            unnamed_pair = not key and not _norm(k["name"]) and k["amenity_type"] == r["amenity_type"]
            if not (same_name or unnamed_pair):
                continue
            if haversine_m(k["lat"], k["lon"], r["lat"], r["lon"]) <= (DEDUPE_M if same_name else 15.0):
                dup = True
                break
        if not dup:
            kept.append(r)
    return kept


def nearby(conn, anchor: Anchor, categories: list[str], radius_m: int, limit: int) -> dict[str, Any]:
    """Nearest named and unnamed mapped amenities per category within radius_m (<= 2 km)."""
    radius_m = max(100, min(int(radius_m), MAX_RADIUS_M))
    limit = max(1, min(int(limit), MAX_LIMIT))
    cats = [MAP_CATEGORIES[c] for c in categories if c in MAP_CATEGORIES] or list(MAP_CATEGORIES.values())
    cols = _columns(conn) or set()
    types = [t for c in cats for t in c.amenity_types]
    sql = _SQL.format(source_category="source_category" if "source_category" in cols else "NULL::text")
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(sql, {"lat": anchor.lat, "lon": anchor.lon, "types": types, "radius": radius_m}).fetchall()
    clean = []
    for r in rows:
        if (r["amenity_type"], r["source_category"]) in _MISFILED:
            continue
        r = dict(r)
        r["category"] = _TYPE_TO_CATEGORY[r["amenity_type"]]
        r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
        clean.append(r)
    clean = _dedupe(clean)
    out = []
    for c in cats:
        mine = [r for r in clean if r["category"] == c.key]
        out.append({
            "key": c.key, "label": c.label, "noun": c.noun,
            "count_within_radius": len(mine),
            "items": [{
                "name": r["name"] or None,
                "kind": _TYPE_NOUN.get(r["amenity_type"], r["amenity_type"]),
                "lat": round(r["lat"], 6), "lon": round(r["lon"], 6),
                "distance_m": int(round(float(r["distance_m"]))),
                # amenity_type 'metro' rows come from the earlier curated NIVAAS metro-station list
                # (ids 1-123 are not OpenStreetMap objects), so no OSM reference is claimed for them.
                "osm": (f"{r['osm_type']}/{r['osm_id']}"
                        if r["osm_id"] is not None and r["amenity_type"] not in SYNTHETIC_ID_TYPES else None),
            } for r in mine[:limit]],
        })
    return {"radius_m": radius_m, "categories": out}
