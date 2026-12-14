"""Choose a verified reference point for a locality from geocoder candidates.

Pure functions (no I/O) so the rules are unit-tested. The rules are
deliberately conservative: an anchor is only *used* for features at high or
medium confidence, and every decision records its evidence.

Name matching works on normalised tokens ("Btm 1St Stage" == "BTM 1st
Stage"; "Jp Nagar Phase 8" == "JP Nagar 8th Phase"), not on raw strings, and
a match alone is never enough: the OSM object must also be a kind of thing
that can represent a neighbourhood (a place, an administrative boundary, a
residential area, or a short street).
"""

from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass, field
from typing import Any

# Wide Bengaluru metropolitan envelope (includes peripheral towns that appear
# in the listings, e.g. Nelamangala, Attibele, Doddaballapur). Whether an
# anchor is inside the *amenity coverage* area is decided later, per feature.
METRO_ENVELOPE = (12.55, 77.15, 13.45, 78.00)  # south, west, north, east

PLACE_TYPES = {"suburb", "neighbourhood", "quarter", "locality", "village", "hamlet",
               "town", "city_block", "borough", "isolated_dwelling", "residential"}
AREA_CLASSES = {"landuse": {"residential", "commercial", "industrial"}}
STREET_TYPES = {"primary", "secondary", "tertiary", "residential", "unclassified", "trunk",
                "service", "living_street"}
MAX_STREET_EXTENT_M = 2500     # longer roads are corridors, not neighbourhoods
POLYGON_AREA_KM2 = (0.02, 80.0)
WARD_AGREE_M = 1500            # anchor within this distance of a same-name ward: corroborated
WARD_CONFLICT_M = 5000         # farther than this from a same-name ward: ambiguous

_ORDINAL = re.compile(r"\b(\d+)(?:st|nd|rd|th)\b")
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}
_STOP = {"bangalore", "bengaluru", "karnataka", "india", "the"}
_QUALIFIER = re.compile(r"\s+(?:near|on|off|opp|opposite|behind|till|to)\s+.*$", re.IGNORECASE)
_QUALIFIER_PARTS = re.compile(r"^(.*?)\s+(near|on|off|opp|opposite|behind|till|to)\s+(.+)$", re.IGNORECASE)
# A street can only stand in for a locality whose name is itself a road
# ("Lavelle Road"), never for a neighbourhood name that a street happens to
# share ("Sanjay Nagar" residential street far from Sanjaynagar).
_ROAD_WORDS = re.compile(r"\b(road|rd|main|street|st|cross|highway|marg|lane|avenue)\b", re.IGNORECASE)
QUALIFIER_AGREE_M = 3000       # anchor within this distance of the place named after near/on/off
CORRIDOR_WORDS = {"till", "to"}
_TRAILING = re.compile(r"\s+(?:\d+(?:st|nd|rd|th)?\s+(?:cross|main)|main|hobli|post|village)$", re.IGNORECASE)


def tokens(name: str) -> tuple[str, ...]:
    text = name.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = _ORDINAL.sub(r"\1", text)
    out = []
    for tok in text.split():
        tok = _ROMAN.get(tok, tok) if tok in _ROMAN and tok not in {"v", "i"} else tok
        if tok in _STOP:
            continue
        out.append(tok)
    return tuple(out)


def norm(name: str) -> str:
    return " ".join(sorted(tokens(name)))


def nospace(name: str) -> str:
    return "".join(tokens(name))


def search_variants(name: str) -> list[tuple[str, str]]:
    """(query, how) pairs, most specific first. ``how`` feeds the confidence."""
    variants = [(name, "full")]
    stripped = _QUALIFIER.sub("", name).strip()
    if stripped and stripped != name:
        variants.append((stripped, "qualifier_removed"))
    trimmed = _TRAILING.sub("", stripped or name).strip()
    if trimmed and trimmed not in {v for v, _ in variants}:
        variants.append((trimmed, "suffix_removed"))
    clean = " ".join(t for t in name.split() if t.lower() not in _STOP)
    if clean and clean not in {v for v, _ in variants}:
        variants.append((clean, "full"))
    return variants


def name_match(query: str, candidate: str) -> str | None:
    """exact | spelling | contains | None.

    ``spelling``: the same name spelt differently (Basaveswarnagar /
    Basaveshwara Nagar), common for transliterated Kannada names.
    ``contains``: one name is part of the other (Hebbal / Hebbal Kempapura);
    often a *different*, adjacent place, so it is trusted least.
    """
    if not query or not candidate:
        return None
    if norm(query) == norm(candidate) or nospace(query) == nospace(candidate):
        return "exact"
    q, c = nospace(query), nospace(candidate)
    if difflib.SequenceMatcher(None, q, c).ratio() >= 0.88 and abs(len(q) - len(c)) <= 3:
        return "spelling"
    if len(q) >= 5 and len(c) >= 5 and (q in c or c in q):
        return "contains"
    return None


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def bbox_extent_m(candidate: dict[str, Any]) -> float | None:
    bb = candidate.get("boundingbox")
    try:
        s, n, w, e = (float(v) for v in bb)
    except (TypeError, ValueError):
        return None
    return haversine_m(s, w, n, e)


@dataclass
class Decision:
    status: str                      # resolved | unresolved | rejected | corridor | ambiguous
    confidence: str | None = None    # high | medium | low
    candidate: dict[str, Any] | None = None
    anchor_type: str | None = None
    query_used: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def lat(self) -> float | None:
        return float(self.candidate["lat"]) if self.candidate else None

    @property
    def lon(self) -> float | None:
        return float(self.candidate["lon"]) if self.candidate else None

    @property
    def polygon(self) -> dict[str, Any] | None:
        if not self.candidate:
            return None
        g = self.candidate.get("geojson")
        return g if isinstance(g, dict) and g.get("type") in ("Polygon", "MultiPolygon") else None


def _kind(c: dict[str, Any]) -> str:
    cls, typ = c.get("category") or c.get("class"), c.get("type")
    if cls == "place" and typ in PLACE_TYPES:
        return "place"
    if cls == "boundary" and typ == "administrative":
        return "boundary"
    if cls in AREA_CLASSES and typ in AREA_CLASSES[cls]:
        return "area"
    if cls == "highway" and typ in STREET_TYPES:
        return "street"
    return "other"


def choose_anchor(
    locality: str,
    candidates_by_query: list[tuple[str, str, list[dict[str, Any]]]],
    ward_distance_m: dict[str, float] | None = None,
) -> Decision:
    """Pick the best acceptable candidate.

    ``candidates_by_query``: (query, how, nominatim results) in search order.
    ``ward_distance_m``: for each candidate key "osm_type/osm_id", distance in
    metres from the candidate point to the nearest official ward whose name
    matches the locality (absent when no ward has a matching name).
    """
    ward_distance_m = ward_distance_m or {}
    s, w, n, e = METRO_ENVELOPE
    best: tuple[int, Decision] | None = None
    saw_corridor = False
    reasons: list[str] = []

    for query, how, candidates in candidates_by_query:
        for c in candidates:
            key = f"{c.get('osm_type')}/{c.get('osm_id')}"
            try:
                lat, lon = float(c["lat"]), float(c["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not (s <= lat <= n and w <= lon <= e):
                reasons.append(f"{key}: outside Bengaluru envelope")
                continue
            cand_name = c.get("name") or (c.get("display_name") or "").split(",")[0]
            match = name_match(query, cand_name)
            if match is None:
                reasons.append(f"{key}: name '{cand_name}' does not match '{query}'")
                continue
            kind = _kind(c)
            if kind == "other":
                reasons.append(f"{key}: {c.get('category')}={c.get('type')} is not a neighbourhood-type object")
                continue
            if kind == "street":
                extent = bbox_extent_m(c)
                if extent is None or extent > MAX_STREET_EXTENT_M:
                    saw_corridor = True
                    reasons.append(f"{key}: road {extent and round(extent)} m long is a corridor")
                    continue

            polygon = c.get("geojson") if isinstance(c.get("geojson"), dict) else None
            has_polygon = bool(polygon and polygon.get("type") in ("Polygon", "MultiPolygon"))

            # base confidence
            if match == "contains":
                conf = "low"
            elif match == "exact" and how == "full" and kind in ("place", "boundary"):
                conf = "high"
            elif kind in ("place", "boundary", "area") or (
                    kind == "street" and match == "exact" and _ROAD_WORDS.search(locality)):
                conf = "medium"
            else:
                conf = "low"

            ward_d = ward_distance_m.get(key)
            ward_check = "no_named_ward"
            if ward_d is not None:
                if ward_d <= WARD_AGREE_M:
                    ward_check = "agrees"
                    # an official ward of the same name corroborates the point
                    if kind != "street":
                        conf = {"low": "medium", "medium": "high"}.get(conf, conf)
                elif ward_d > WARD_CONFLICT_M:
                    ward_check = "conflicts"
                else:
                    ward_check = "near"

            decision = Decision(
                status="ambiguous" if ward_check == "conflicts" else "resolved",
                confidence=conf,
                candidate=c,
                anchor_type="osm_place_node" if c.get("osm_type") == "node" else "osm_area_label",
                query_used=query,
                evidence={
                    "name_match": match, "query_variant": how, "osm_kind": kind,
                    "osm_class": c.get("category") or c.get("class"), "osm_type_tag": c.get("type"),
                    "candidate_name": cand_name, "has_polygon": has_polygon,
                    "ward_check": ward_check,
                    "ward_distance_m": None if ward_d is None else round(ward_d),
                    "importance": c.get("importance"),
                },
            )
            rank = ({"high": 30, "medium": 20, "low": 10}[conf]
                    + (5 if decision.status == "resolved" else 0)
                    + (3 if has_polygon else 0)
                    + (2 if match == "exact" else 0))
            if best is None or rank > best[0]:
                best = (rank, decision)

    if best is not None:
        best[1].evidence["rejected_candidates"] = reasons[:12]
        return best[1]
    status = "corridor" if saw_corridor else "unresolved"
    return Decision(status=status, evidence={"rejected_candidates": reasons[:12], "locality": locality})


def check_spelling_ward(decision: Decision, distance_m: float | None) -> Decision:
    """Cross-check against an official ward whose name is a spelling variant.

    "Sanjay Nagar" has no exactly-named ward, but KGIS has "Sanjaya Nagar".
    A variant spelling never *raises* confidence (Jayanagar vs Vijayanagar are
    also close spellings), but an anchor far from it is marked ambiguous.
    """
    if distance_m is None or decision.status != "resolved":
        return decision
    decision.evidence["ward_spelling_distance_m"] = round(distance_m)
    if distance_m > WARD_CONFLICT_M:
        decision.evidence["ward_check"] = "conflicts_spelling_variant"
        decision.status = "ambiguous"
    elif distance_m <= WARD_AGREE_M:
        decision.evidence["ward_check"] = "agrees_spelling_variant"
    return decision


def qualifier(name: str) -> tuple[str, str] | None:
    """("on", "Hennur Main Road") for "Chikkagubbi On Hennur Main Road"; None without a qualifier."""
    m = _QUALIFIER_PARTS.match(name.strip())
    if not m or not m.group(1).strip():
        return None
    return m.group(2).lower(), m.group(3).strip()


def _points(geojson: dict[str, Any] | None) -> list[tuple[float, float]]:
    """(lat, lon) vertices of a GeoJSON geometry."""
    out: list[tuple[float, float]] = []

    def walk(coords):
        if isinstance(coords, (list, tuple)) and len(coords) >= 2 and all(isinstance(v, (int, float)) for v in coords[:2]):
            out.append((float(coords[1]), float(coords[0])))
        elif isinstance(coords, (list, tuple)):
            for c in coords:
                walk(c)

    if isinstance(geojson, dict):
        walk(geojson.get("coordinates"))
    return out


def check_qualifier(decision: Decision, locality: str, reference_candidates: list[dict[str, Any]]) -> Decision:
    """Verify a resolved anchor against the place named in its qualifier.

    "Avalahalli Off Sarjapur Road": there are several Avalahallis in
    Bengaluru, and only the one near Sarjapur Road is meant. The anchor must
    lie within QUALIFIER_AGREE_M of a geocoded object whose name matches the
    reference; otherwise it is marked ambiguous (reference found far away) or
    demoted to low confidence (reference could not be geocoded). Ranges
    ("Sarjapur Road Till Wipro") describe a stretch of road, not a point.
    """
    q = qualifier(locality)
    if q is None or decision.status != "resolved":
        return decision
    word, ref = q
    decision.evidence["qualifier"] = {"word": word, "reference": ref}
    if word in CORRIDOR_WORDS:
        decision.status = "corridor"
        decision.evidence["qualifier"]["check"] = "range_is_corridor"
        return decision
    s, w, n, e = METRO_ENVELOPE
    best: float | None = None
    for c in reference_candidates:
        cand_name = c.get("name") or (c.get("display_name") or "").split(",")[0]
        if name_match(ref, cand_name) not in ("exact", "spelling"):
            continue
        pts = _points(c.get("geojson")) or [(float(c["lat"]), float(c["lon"]))]
        for lat, lon in pts:
            if s <= lat <= n and w <= lon <= e:
                d = haversine_m(decision.lat, decision.lon, lat, lon)
                best = d if best is None else min(best, d)
    q_ev = decision.evidence["qualifier"]
    q_ev["distance_m"] = None if best is None else round(best)
    if best is None:
        q_ev["check"] = "reference_not_found"
        decision.confidence = "low"
    elif best <= QUALIFIER_AGREE_M:
        q_ev["check"] = "agrees"
    else:
        q_ev["check"] = "conflicts"
        decision.status = "ambiguous"
    return decision


def polygon_area_ok(area_km2: float | None) -> bool:
    return area_km2 is not None and POLYGON_AREA_KM2[0] <= area_km2 <= POLYGON_AREA_KM2[1]
