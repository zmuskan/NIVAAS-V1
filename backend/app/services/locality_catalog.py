"""Locality list and detail for the Explore, Compare and Profile pages.

One place for what the frontend shows about a locality, read from the same
tables NivBot uses:

* rent, listings and the platform scores from feature_store.locality_feature,
* the city-wide rank by final_score (the score the recommendation engine uses),
* accessibility values with their status and missing-value reason, read by
  backend.app.rag.access.fetch_values (from feature_store.locality_feature_status,
  or derived from the values on a database without that table),
* the OpenStreetMap reference point from backend.app.services.anchors: the
  core.locality_anchor row when the table exists, else the version-controlled
  export backend/app/data/locality_anchors.json (resolved, high or medium
  confidence only; never a placeholder centroid),
* consumer amenity labels, facts and highlights from
  backend.app.services.amenity_profile (the single implementation).

overall_score is still returned for API compatibility; the pages use final_score.
"""

from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from backend.app.rag import access
from backend.app.rag.access import ACCESS_FEATURES, STATUS_REASON
from backend.app.rag.evidence import FINAL_SCORE_WEIGHTS, STUDENT_SCORE_WEIGHTS
from backend.app.services import amenity_profile
from backend.app.services.anchors import load_anchors

LIST_ACCESS_FEATURES = ("nearest_metro_station_m", "hospitals_2km", "supermarkets_1km", "parks_1km")
SCORE_FEATURES = ("avg_rent", "min_rent", "max_rent", "listing_count", "property_count", "rent_score",
                  "inventory_score", "density_score", "student_score", "family_score", "final_score",
                  "overall_score", "centroid_lat", "centroid_lon")
MIN_RELIABLE_LISTINGS = 5

_FEATURES_SQL = """
SELECT l.locality_id::text, l.name, f.feature_name, f.feature_value, f.computed_at
FROM core.locality l
JOIN feature_store.locality_feature f ON f.locality_id = l.locality_id
WHERE f.feature_name = ANY(%(features)s)
  AND l.locality_id IN (SELECT locality_id FROM feature_store.locality_feature WHERE feature_name = 'final_score')
  {where}
"""

_MEDIAN_SQL = """
SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY li.rent_amount)::float AS median_rent
FROM core.listing li JOIN core.property p USING (property_id)
WHERE p.locality_id = %s
"""


def _pivot(rows) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        item = out.setdefault(r["locality_id"], {"locality_id": r["locality_id"], "name": r["name"]})
        item[r["feature_name"]] = float(r["feature_value"]) if r["feature_value"] is not None else None
        if r["feature_name"] == "final_score":
            item["computed_at"] = r["computed_at"]
    return out


def _ranks(items: dict[str, dict[str, Any]]) -> None:
    """Competition rank by final_score (1 = highest), as in RANK() OVER."""
    scores = sorted((i["final_score"] for i in items.values() if i.get("final_score") is not None), reverse=True)
    for item in items.values():
        s = item.get("final_score")
        item["final_rank"] = (scores.index(s) + 1) if s is not None else None
        item["rank_total"] = len(scores)


def final_score_expansion() -> dict[str, float]:
    """final_score as weights on the three base scores, with the student score
    expanded (STUDENT_SCORE_WEIGHTS) and the family score taken as the
    inventory score. Valid only while family_score is a copy of inventory_score."""
    out = {"rent_score": 0.0, "inventory_score": 0.0, "density_score": 0.0}
    for feature, weight in FINAL_SCORE_WEIGHTS.items():
        if feature == "student_score":
            for base, w in STUDENT_SCORE_WEIGHTS.items():
                out[base] += weight * w
        elif feature == "family_score":
            out["inventory_score"] += weight
        else:
            out[feature] += weight
    return {k: round(v, 4) for k, v in out.items()}


def _access(conn, ids: list[str], features) -> dict[str, dict[str, dict[str, Any]]]:
    return access.fetch_values(conn, ids, list(features))


def list_localities(conn) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_FEATURES_SQL.format(where=""), {"features": list(SCORE_FEATURES)}).fetchall()
        items = _pivot(rows)
        _ranks(items)
        access_values = cur.execute(
            _FEATURES_SQL.format(where=""), {"features": list(LIST_ACCESS_FEATURES)}).fetchall()
    status = _access(conn, list(items), LIST_ACCESS_FEATURES)
    index = amenity_profile.load_index(conn)
    anchors = load_anchors(conn)
    for r in access_values:
        st = status.get(r["locality_id"], {}).get(r["feature_name"])
        if r["locality_id"] in items and st and st["status"] in ("ok", "zero_in_source"):
            items[r["locality_id"]][r["feature_name"]] = float(r["feature_value"])
    out = []
    for item in sorted(items.values(), key=lambda i: i["name"]):
        st = status.get(item["locality_id"], {}).get("nearest_metro_station_m")
        out.append({
            "locality": item["name"],
            "avg_rent": _round(item.get("avg_rent"), 0),
            "listing_count": _int(item.get("listing_count")),
            "overall_score": _round(item.get("overall_score"), 1),
            "final_score": _round(item.get("final_score"), 1),
            "final_rank": item.get("final_rank"),
            "rank_total": item.get("rank_total"),
            "reliable_sample": (item.get("listing_count") or 0) >= MIN_RELIABLE_LISTINGS,
            "has_location": bool(st and st["status"] in ("ok", "zero_in_source")),
            **{f: _round(item.get(f), 0) for f in LIST_ACCESS_FEATURES},
            # Additive (v3): consumer labels and highlights from amenity_profile.
            "amenity_measured": index.measured(item["name"]),
            "lifestyle_labels": index.labels(item["name"]),
            "highlights": [h.as_dict() for h in index.highlights(item["name"], limit=3)],
            "has_anchor": item["name"] in anchors,
        })
    return out


def resolve_locality(conn, name: str) -> tuple[str, str] | None:
    """(locality_id, name) of a scored locality by case-insensitive exact name or URL slug (spaces -> "-")."""
    row = conn.execute(
        """SELECT l.locality_id::text, l.name FROM core.locality l
           JOIN feature_store.locality_feature f
             ON f.locality_id = l.locality_id AND f.feature_name = 'final_score'
           WHERE LOWER(l.name) = LOWER(%s) OR LOWER(REPLACE(l.name, ' ', '-')) = LOWER(%s)
           ORDER BY (LOWER(l.name) = LOWER(%s)) DESC, l.name LIMIT 1""",
        (name, name, name)).fetchone()
    return (row[0], row[1]) if row else None


def locality_detail(conn, name: str) -> dict[str, Any] | None:
    with conn.cursor(row_factory=dict_row) as cur:
        all_rows = cur.execute(_FEATURES_SQL.format(where=""), {"features": ["final_score"]}).fetchall()
        everyone = _pivot(all_rows)
        _ranks(everyone)
        match = resolve_locality(conn, name)
        if match is None:
            return None
        lid = match[0]
        rows = cur.execute(_FEATURES_SQL.format(where="AND l.locality_id = %(id)s"),
                           {"features": list(SCORE_FEATURES) + list(ACCESS_FEATURES), "id": lid}).fetchall()
        median = cur.execute(_MEDIAN_SQL, (lid,)).fetchone()
    item = _pivot(rows)[lid]
    status = _access(conn, [lid], ACCESS_FEATURES).get(lid, {})
    anchor = load_anchors(conn).get(item["name"])
    index = amenity_profile.load_index(conn)

    components = []
    for feature, weight in FINAL_SCORE_WEIGHTS.items():
        value = item.get(feature)
        components.append({"feature": feature, "weight": weight, "value": _round(value, 1),
                           "points": _round(value * weight, 1) if value is not None else None})

    accessibility = []
    for feature, spec in ACCESS_FEATURES.items():
        st = status.get(feature)
        measured = bool(st and st["status"] in ("ok", "zero_in_source"))
        accessibility.append({
            "feature": feature,
            "topic": spec.attribute,
            "label": spec.label,
            "unit": spec.unit,
            "value": _round(item.get(feature), 0) if measured else None,
            "status": st["status"] if st else "not_computed",
            "reason": None if measured else (
                (st["reason"] or STATUS_REASON.get(st["status"], st["status"])) if st
                else "accessibility features have not been computed for this locality"),
            "as_of": (st["source_snapshot_at"] or st["computed_at"]).date().isoformat()
            if st and (st["source_snapshot_at"] or st["computed_at"]) else None,
        })

    rank = everyone[lid]
    family_copy = (item.get("family_score") is not None
                   and item.get("family_score") == item.get("inventory_score"))
    return {
        "name": item["name"],
        "min_rent": _round(item.get("min_rent"), 0),
        "avg_rent": _round(item.get("avg_rent"), 0),
        "median_rent": _round(median["median_rent"] if median else None, 0),
        "max_rent": _round(item.get("max_rent"), 0),
        "listing_count": _int(item.get("listing_count")),
        "property_count": _int(item.get("property_count")),
        "reliable_sample": (item.get("listing_count") or 0) >= MIN_RELIABLE_LISTINGS,
        "min_reliable_listings": MIN_RELIABLE_LISTINGS,
        "overall_score": _round(item.get("overall_score"), 1),
        "final_score": _round(item.get("final_score"), 1),
        "final_rank": rank["final_rank"],
        "rank_total": rank["rank_total"],
        "rent_score": _round(item.get("rent_score"), 1),
        "inventory_score": _round(item.get("inventory_score"), 1),
        "density_score": _round(item.get("density_score"), 1),
        "student_score": _round(item.get("student_score"), 1),
        "family_score": _round(item.get("family_score"), 1),
        # Kept for API compatibility: listing-derived centroid features (often absent).
        "centroid_lat": item.get("centroid_lat"),
        "centroid_lon": item.get("centroid_lon"),
        "final_score_components": components,
        "family_score_is_inventory_copy": family_copy,
        "final_score_expansion": final_score_expansion() if family_copy else None,
        "accessibility": accessibility,
        "location": anchor.as_location() if anchor else None,
        # Additive (v3)
        "location_origin": anchor.origin if anchor else None,
        "location_verified_at": anchor.verified_at if anchor else None,
        "amenity_measured": index.measured(item["name"]),
        "amenities_as_of": index.as_of if index.measured(item["name"]) else None,
        "lifestyle_labels": index.labels(item["name"]),
        "highlights": [h.as_dict() for h in index.highlights(item["name"], limit=3)],
        "amenity_facts": index.facts(item["name"]),
        "features_computed_at": item["computed_at"].date().isoformat() if item.get("computed_at") else None,
    }


def _round(value, digits):
    return round(float(value), digits) if value is not None else None


def _int(value):
    return int(value) if value is not None else None
