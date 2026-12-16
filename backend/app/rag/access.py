"""Accessibility features (OpenStreetMap, methodology access-v1) for NivBot.

Values come from feature_store.locality_feature; *why* a value is missing
comes from feature_store.locality_feature_status, so NivBot can say "no
verified location for this name" rather than "no data". Both are written by
elt/features/locality.py. These features are descriptive only: they never
enter the final score or the recommendation engine.

A database can hold the values without the status table, or with it empty
(production received the feature rows but not migration 004's tables). Then
the status of each value is derived from the value itself, which is exact for
measured values:
elt/features/locality.py writes a value only when its status is ok or
zero_in_source, and zero_in_source is exactly "a count of 0". What cannot be
derived is the reason a value is missing; those features are reported as
not_computed with a plain reason instead of a guessed one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg.rows import dict_row

from backend.app.rag.evidence import EvidenceSet, fmt
from backend.app.rag.security import safe_display

SOURCE = "feature_store.locality_feature (OpenStreetMap, access-v1)"
OSM_CAVEAT = ("OpenStreetMap listing; distances are straight-line from the locality's reference point "
              "and counts are what OSM maps, which may be incomplete")


@dataclass(frozen=True)
class AccessFeature:
    name: str
    attribute: str      # NLU attribute / validator claim topic
    label: str
    unit: str           # count | m
    higher_is_better: bool
    noun: str           # what is counted, for comparison sentences


# Labels say "mapped" and "nearest mapped": the values are what OpenStreetMap
# lists, not complete real-world counts, and answers repeat these labels.
ACCESS_FEATURES: dict[str, AccessFeature] = {f.name: f for f in (
    AccessFeature("metro_stations_1km", "metro", "mapped metro stations within 1 km", "count", True, "metro stations"),
    AccessFeature("nearest_metro_station_m", "metro", "nearest mapped metro station", "m", False, "metro station"),
    AccessFeature("bus_stops_500m", "bus", "mapped bus stops within 500 m", "count", True, "bus stops"),
    AccessFeature("hospitals_2km", "healthcare", "mapped hospitals within 2 km", "count", True, "hospitals"),
    AccessFeature("nearest_hospital_m", "healthcare", "nearest mapped hospital", "m", False, "hospital"),
    AccessFeature("clinics_1km", "healthcare", "mapped clinics within 1 km", "count", True, "clinics"),
    AccessFeature("pharmacies_1km", "healthcare", "mapped pharmacies within 1 km", "count", True, "pharmacies"),
    AccessFeature("nearest_pharmacy_m", "healthcare", "nearest mapped pharmacy", "m", False, "pharmacy"),
    AccessFeature("schools_2km", "education", "mapped schools within 2 km", "count", True, "schools"),
    AccessFeature("colleges_2km", "education", "mapped colleges within 2 km", "count", True, "colleges"),
    AccessFeature("restaurants_500m", "restaurants", "mapped restaurants and cafes within 500 m", "count", True,
                  "restaurants and cafes"),
    AccessFeature("restaurants_1km", "restaurants", "mapped restaurants and cafes within 1 km", "count", True,
                  "restaurants and cafes"),
    AccessFeature("parks_1km", "parks", "mapped parks within 1 km", "count", True, "parks"),
    AccessFeature("parks_2km", "parks", "mapped parks within 2 km", "count", True, "parks"),
    AccessFeature("nearest_park_m", "parks", "nearest mapped park", "m", False, "park"),
    AccessFeature("supermarkets_1km", "grocery", "mapped grocery stores within 1 km", "count", True, "grocery stores"),
    AccessFeature("gyms_1km", "gyms", "mapped gyms within 1 km", "count", True, "gyms"),
)}

# Question vocabulary -> attribute (also used by nlu.SUPPORTED_ATTRIBUTES).
ACCESS_ATTRIBUTE_WORDS: dict[str, tuple[str, ...]] = {
    "metro": ("metro", "subway", "namma metro", "train station", "metro station", "metro stations"),
    "bus": ("bus", "buses", "bus stop", "bus stops", "bmtc"),
    "healthcare": ("hospital", "hospitals", "clinic", "clinics", "healthcare", "medical", "doctor",
                   "doctors", "pharmacy", "pharmacies", "chemist"),
    "education": ("school", "schools", "college", "colleges", "university", "education"),
    "restaurants": ("restaurant", "restaurants", "food", "dining", "cafe", "cafes", "eateries"),
    "parks": ("park", "parks", "green", "greenery", "garden", "gardens"),
    "grocery": ("grocery", "groceries", "supermarket", "supermarkets", "kirana", "convenience store"),
    "gyms": ("gym", "gyms", "fitness"),
}

ATTRIBUTE_LABEL = {
    "metro": "metro access", "bus": "bus stops", "healthcare": "healthcare access",
    "education": "schools and colleges", "restaurants": "restaurants and cafes", "parks": "parks",
    "grocery": "grocery access", "gyms": "gyms",
}

# Features shown when an attribute is asked about, and the one used to rank.
ATTRIBUTE_FEATURES: dict[str, list[str]] = {
    "metro": ["nearest_metro_station_m", "metro_stations_1km"],
    "bus": ["bus_stops_500m"],
    "healthcare": ["hospitals_2km", "nearest_hospital_m", "clinics_1km", "pharmacies_1km"],
    "education": ["schools_2km", "colleges_2km"],
    "restaurants": ["restaurants_1km", "restaurants_500m"],
    "parks": ["parks_1km", "nearest_park_m"],
    "grocery": ["supermarkets_1km"],
    "gyms": ["gyms_1km"],
}
RANK_FEATURE = {
    "metro": "nearest_metro_station_m", "bus": "bus_stops_500m", "healthcare": "hospitals_2km",
    "education": "schools_2km", "restaurants": "restaurants_1km", "parks": "parks_1km",
    "grocery": "supermarkets_1km", "gyms": "gyms_1km",
}
OVERVIEW_ACCESS_FIELDS = ["nearest_metro_station_m", "hospitals_2km", "supermarkets_1km", "parks_1km"]

STATUS_REASON = {
    "missing_anchor": "no verified OpenStreetMap location for this locality name",
    "low_confidence_anchor": "the locality's OpenStreetMap location match is low confidence",
    "outside_coverage": "it lies outside the area whose amenities were ingested",
    "ingestion_failed": "the latest OpenStreetMap refresh for this category failed",
    "not_computed": "no measured value is recorded for this locality",
}
_MEASURED = {"ok", "zero_in_source"}
_COUNT_FEATURES = [f.name for f in ACCESS_FEATURES.values() if f.unit == "count"]


def display(feature: str, value: float) -> str:
    f = ACCESS_FEATURES[feature]
    if f.unit == "m":
        return f"{value / 1000:.1f} km" if value >= 1000 else f"{value:,.0f} m"
    return fmt(value, "count")


# ---------------------------------------------------------------------------
# Retrieval (fixed templates; feature names come from ACCESS_FEATURES only)
# ---------------------------------------------------------------------------

# Each query has two forms: one reading feature_store.locality_feature_status
# (written with the values by elt/features/locality.py), and a "derived" one
# for databases without that table, which takes the status from the value
# (see the module docstring). Both return the same columns.

_ANCHOR_JOIN = "LEFT JOIN core.locality_anchor la ON la.locality_id = s.locality_id"
_ANCHOR_COLS = "la.confidence, la.source_name"
_NO_ANCHOR_COLS = "NULL::text AS confidence, NULL::text AS source_name"

_VALUES_SQL_TEMPLATE = """
SELECT s.locality_id::text, l.name, s.feature_name, s.status, s.reason,
       f.feature_value, s.computed_at, s.source_snapshot_at,
       {anchor_cols}
FROM feature_store.locality_feature_status s
JOIN core.locality l ON l.locality_id = s.locality_id
LEFT JOIN feature_store.locality_feature f
       ON f.locality_id = s.locality_id AND f.feature_name = s.feature_name
{anchor_join}
WHERE s.locality_id = ANY(%(ids)s::uuid[]) AND s.feature_name = ANY(%(features)s)
"""

# One row per requested (locality, feature), measured or not, like the status table.
_VALUES_DERIVED_SQL = """
SELECT l.locality_id::text, l.name, x.feature_name,
       CASE WHEN f.feature_value IS NULL THEN 'not_computed'
            WHEN f.feature_value = 0 AND x.feature_name = ANY(%(counts)s) THEN 'zero_in_source'
            ELSE 'ok' END AS status,
       CASE WHEN f.feature_value IS NULL THEN %(reason)s END AS reason,
       f.feature_value, f.computed_at, NULL::timestamptz AS source_snapshot_at,
       NULL::text AS confidence, NULL::text AS source_name
FROM core.locality l
CROSS JOIN unnest(%(features)s::text[]) AS x(feature_name)
LEFT JOIN feature_store.locality_feature f
       ON f.locality_id = l.locality_id AND f.feature_name = x.feature_name
WHERE l.locality_id = ANY(%(ids)s::uuid[])
"""

_STATUS_JOIN = """JOIN feature_store.locality_feature_status s
  ON s.locality_id = f.locality_id AND s.feature_name = f.feature_name
 AND s.status IN ('ok', 'zero_in_source')"""
# Without the status table: a stored value is a measured value; scored localities only.
_SCORED_ONLY = """JOIN feature_store.locality_feature fs
  ON fs.locality_id = f.locality_id AND fs.feature_name = 'final_score'"""

_RANK_SQL_TEMPLATE = """
SELECT l.name, f.locality_id::text, f.feature_value AS value, f.computed_at
FROM feature_store.locality_feature f
{measured_join}
JOIN core.locality l ON l.locality_id = f.locality_id
WHERE f.feature_name = %s
ORDER BY f.feature_value {direction}, l.name
LIMIT %s
"""

_MEASURED_SQL_TEMPLATE = """
SELECT l.name, f.locality_id::text, f.feature_name, f.feature_value AS value, f.computed_at
FROM feature_store.locality_feature f
{measured_join}
JOIN core.locality l ON l.locality_id = f.locality_id
WHERE f.feature_name = ANY(%s)
"""

_COVERAGE_SQL = """
SELECT COUNT(*) FILTER (WHERE status IN ('ok', 'zero_in_source')) AS measured, COUNT(*) AS total
FROM feature_store.locality_feature_status WHERE feature_name = %s
"""

_COVERAGE_DERIVED_SQL = """
SELECT COUNT(f.locality_id) AS measured, COUNT(*) AS total
FROM feature_store.locality_feature fs
LEFT JOIN feature_store.locality_feature f
       ON f.locality_id = fs.locality_id AND f.feature_name = %s
WHERE fs.feature_name = 'final_score'
"""


def _present(conn, relation: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (relation,)).fetchone()[0]


def tables_present(conn) -> bool:
    """True when the status table exists and holds rows; otherwise statuses are derived from the values.

    An empty table (migration 004 applied, features not recomputed) must not
    hide the stored values, so it counts as absent.
    """
    return _present(conn, "feature_store.locality_feature_status") and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM feature_store.locality_feature_status)").fetchone()[0]


def anchor_table_present(conn) -> bool:
    return _present(conn, "core.locality_anchor")


def _measured_join(conn) -> str:
    return _STATUS_JOIN if tables_present(conn) else _SCORED_ONLY


def fetch_values(conn, locality_ids: list[str], features: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
    """{locality_id: {feature: row}} for whitelisted features."""
    features = [f for f in features if f in ACCESS_FEATURES]
    if not locality_ids or not features:
        return {}
    params = {"ids": locality_ids, "features": features}
    if tables_present(conn):
        anchored = anchor_table_present(conn)
        sql = _VALUES_SQL_TEMPLATE.format(anchor_cols=_ANCHOR_COLS if anchored else _NO_ANCHOR_COLS,
                                          anchor_join=_ANCHOR_JOIN if anchored else "")
    else:
        sql = _VALUES_DERIVED_SQL
        params |= {"counts": _COUNT_FEATURES, "reason": STATUS_REASON["not_computed"]}
    out: dict[str, dict[str, dict[str, Any]]] = {}
    with conn.cursor(row_factory=dict_row) as cur:
        for row in cur.execute(sql, params).fetchall():
            out.setdefault(row["locality_id"], {})[row["feature_name"]] = row
    return out


def ids_for_names(conn, names: list[str]) -> dict[str, str]:
    """{name: locality_id} for scored localities (the engine returns names)."""
    if not names:
        return {}
    rows = conn.execute(
        """SELECT DISTINCT ON (l.name) l.name, l.locality_id::text
           FROM core.locality l JOIN feature_store.locality_feature f
             ON f.locality_id = l.locality_id AND f.feature_name = 'final_score'
           WHERE l.name = ANY(%s) ORDER BY l.name""", (names,)).fetchall()
    return {name: lid for name, lid in rows}


def rank(conn, feature: str, limit: int, weak_end: bool = False) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Top localities on one feature; ``weak_end`` lists the fewest / farthest first."""
    if feature not in ACCESS_FEATURES:
        return [], {"measured": 0, "total": 0}
    best_first = "DESC" if ACCESS_FEATURES[feature].higher_is_better else "ASC"
    direction = ("ASC" if best_first == "DESC" else "DESC") if weak_end else best_first
    with_status = tables_present(conn)
    # direction is one of two literals; the join one of two constants.
    sql = _RANK_SQL_TEMPLATE.format(direction=direction,
                                    measured_join=_STATUS_JOIN if with_status else _SCORED_ONLY)
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(sql, (feature, int(max(1, min(limit, 20))))).fetchall()
        coverage = cur.execute(_COVERAGE_SQL if with_status else _COVERAGE_DERIVED_SQL, (feature,)).fetchone()
    return rows, dict(coverage)


def _percentiles(values: dict[str, float], higher_is_better: bool) -> dict[str, float]:
    """Share of the other measured localities each locality does at least as well as (0-1)."""
    n = len(values)
    if n < 2:
        return {k: 1.0 for k in values}
    ordered = sorted(values.values())
    out = {}
    for key, v in values.items():
        below = sum(1 for x in ordered if x < v)
        above = sum(1 for x in ordered if x > v)
        out[key] = (n - 1 - above if higher_is_better else n - 1 - below) / (n - 1)
    return out


def combine(rows: list[dict[str, Any]], features: list[str], limit: int,
            weak_end: bool = False) -> tuple[list[dict[str, Any]], int]:
    """Localities that do well on every requested feature at once.

    A locality qualifies when it is measured on every feature and sits at or
    above the median of measured localities on each (at or below, with
    ``weak_end``). Qualifiers are ordered by their weakest feature, so a
    locality cannot rank high on the strength of one feature alone. Returns
    the rows and the number of localities measured on every feature.
    """
    by_feature: dict[str, dict[str, float]] = {f: {} for f in features}
    names: dict[str, str] = {}
    for r in rows:
        if r["feature_name"] in by_feature:
            by_feature[r["feature_name"]][r["locality_id"]] = float(r["value"])
            names[r["locality_id"]] = r["name"]
    common = set.intersection(*(set(v) for v in by_feature.values())) if by_feature else set()
    pct = {f: _percentiles({k: v for k, v in by_feature[f].items() if k in common},
                           ACCESS_FEATURES[f].higher_is_better) for f in features}
    picked = []
    for lid in common:
        p = [pct[f][lid] for f in features]
        if (max(p) <= 0.5) if weak_end else (min(p) >= 0.5):
            key = max(p) if weak_end else -min(p)
            picked.append((key, names[lid], lid))
    picked.sort()
    return [{"name": name, "locality_id": lid, "values": {f: by_feature[f][lid] for f in features}}
            for _k, name, lid in picked[:limit]], len(common)


def rank_combined(conn, features: list[str], limit: int, weak_end: bool = False):
    features = [f for f in features if f in ACCESS_FEATURES]
    if len(features) < 2:
        return [], 0
    sql = _MEASURED_SQL_TEMPLATE.format(measured_join=_measured_join(conn))
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(sql, (features,)).fetchall()
    return combine(rows, features, int(max(1, min(limit, 20))), weak_end)


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------

def add_values(ev: EvidenceSet, name: str, rows: dict[str, dict[str, Any]], features: list[str]) -> list[str]:
    """Add measured values; return the attributes that had no usable measurement."""
    missing: dict[str, str] = {}
    for feat in features:
        row = rows.get(feat)
        spec = ACCESS_FEATURES[feat]
        if row is None:
            missing.setdefault(spec.attribute, "accessibility features have not been computed for it")
            continue
        if row["feature_value"] is None:
            missing.setdefault(spec.attribute, row["reason"] or STATUS_REASON.get(row["status"], row["status"]))
            continue
        note = OSM_CAVEAT
        if row["status"] == "zero_in_source":
            note = "OpenStreetMap lists none in range; " + OSM_CAVEAT
        ev.add("feature", spec.attribute, name, feat, spec.label, float(row["feature_value"]),
               display(feat, float(row["feature_value"])), SOURCE,
               row["source_snapshot_at"].date().isoformat() if row.get("source_snapshot_at") else None,
               note, topic=spec.attribute)
    for attr, reason in missing.items():
        ev.add("unavailable", "unavailable", name, f"unavailable:{attr}", f"{ATTRIBUTE_LABEL[attr]} data", None,
               f"{ATTRIBUTE_LABEL[attr].capitalize()} data is not available for {safe_display(name)}: {reason}",
               "feature_store.locality_feature_status")
    return list(missing)


def add_comparison(ev: EvidenceSet, a: str, b: str, rows_a: dict, rows_b: dict, features: list[str]) -> None:
    """Which of two localities does better on each measured feature (computed in code)."""
    for feat in features:
        ra, rb = rows_a.get(feat), rows_b.get(feat)
        if not ra or not rb or ra["feature_value"] is None or rb["feature_value"] is None:
            continue
        spec = ACCESS_FEATURES[feat]
        va, vb = float(ra["feature_value"]), float(rb["feature_value"])
        if va == vb:
            ev.add("derived", spec.attribute, None, f"{feat}_gap", f"{spec.label} comparison", 0.0,
                   f"{a} and {b} are level on {spec.label} ({display(feat, va)})", "computed from " + feat,
                   topic=spec.attribute)
            continue
        a_better = (va > vb) == spec.higher_is_better
        win, lose = (a, b) if a_better else (b, a)
        vw, vl = (va, vb) if a_better else (vb, va)
        # The sentence names the exact metric, never a broad "better access".
        if spec.unit == "m":
            text = (f"{win} is closer to its nearest mapped {spec.noun} "
                    f"({display(feat, vw)} vs {display(feat, vl)}, straight line)")
        else:
            text = f"{win} has more {spec.label} ({display(feat, vw)} vs {display(feat, vl)})"
        ev.add("derived", spec.attribute, None, f"{feat}_gap", f"{spec.label} comparison", abs(va - vb), text,
               "computed from " + feat, relation=(f"access:{feat}", win, lose), topic=spec.attribute)


def add_comparison_many(ev: EvidenceSet, names: list[str], rows: list[dict], features: list[str]) -> None:
    """Order three or more localities on each measured feature, best first (computed in code)."""
    for feat in features:
        spec = ACCESS_FEATURES[feat]
        vals = [(n, float(r[feat]["feature_value"])) for n, r in zip(names, rows)
                if r.get(feat) and r[feat]["feature_value"] is not None]
        if len(vals) < 2:
            continue
        ordered = sorted(vals, key=lambda x: -x[1] if spec.higher_is_better else x[1])
        listing = ", ".join(f"{n} {display(feat, v)}" for n, v in ordered)
        if ordered[0][1] == ordered[-1][1]:
            text = f"{', '.join(n for n, _ in ordered)} are level on {spec.label} ({display(feat, ordered[0][1])})"
            relation = None
        elif spec.unit == "m":
            text = f"Nearest mapped {spec.noun}, closest first (straight line): {listing}"
            relation = (f"access:{feat}", ordered[0][0], ordered[-1][0])
        else:
            text = f"{spec.label.capitalize()}, most first: {listing}"
            relation = (f"access:{feat}", ordered[0][0], ordered[-1][0])
        ev.add("derived", spec.attribute, None, f"{feat}_gap", f"{spec.label} comparison", None, text,
               "computed from " + feat, relation=relation, topic=spec.attribute)


def add_ranking(ev: EvidenceSet, feature: str, rows: list[dict[str, Any]], coverage: dict[str, int],
                weak_end: bool = False) -> None:
    spec = ACCESS_FEATURES[feature]
    if weak_end:
        order = "fewest first" if spec.higher_is_better else "farthest first"
    else:
        order = "most first" if spec.higher_is_better else "closest first"
    ev.add("constraint", spec.attribute, None, f"ranking:{feature}", "ranking definition", None,
           f"the {coverage.get('measured', 0)} of {coverage.get('total', 0)} scored localities with a measured "
           f"value, ordered by {spec.label} ({order})",
           SOURCE, topic=spec.attribute)
    for i, r in enumerate(rows, start=1):
        ev.add("feature", spec.attribute, r["name"], feature, f"{spec.label} (rank #{i})", float(r["value"]),
               f"#{i} {safe_display(r['name'])}: {display(feature, float(r['value']))}", SOURCE,
               r["computed_at"].date().isoformat() if r.get("computed_at") else None, topic=spec.attribute)


def add_combined_ranking(ev: EvidenceSet, features: list[str], rows: list[dict[str, Any]], measured_all: int,
                         total: int, weak_end: bool = False) -> None:
    labels = [ACCESS_FEATURES[f].label for f in features]
    side = "at or below" if weak_end else "at or above"
    ev.add("constraint", ACCESS_FEATURES[features[0]].attribute, None, "ranking:combined", "ranking definition",
           None,
           f"{measured_all} of {total} scored localities are measured on all of {', '.join(labels)}; a locality "
           f"is listed if it is {side} the median on each, ordered by its weakest measure",
           SOURCE, topic=ACCESS_FEATURES[features[0]].attribute)
    for f in features[1:]:
        ev.add("constraint", ACCESS_FEATURES[f].attribute, None, f"ranking:combined:{f}", "also ranked on", None,
               ACCESS_FEATURES[f].label, SOURCE, topic=ACCESS_FEATURES[f].attribute)
    for i, r in enumerate(rows, start=1):
        for f in features:
            spec = ACCESS_FEATURES[f]
            ev.add("feature", spec.attribute, r["name"], f, f"{spec.label} (combined rank #{i})", r["values"][f],
                   display(f, r["values"][f]), SOURCE, topic=spec.attribute)


# ---------------------------------------------------------------------------
# Data coverage ("which localities have insufficient data?")
# ---------------------------------------------------------------------------

# A locality's location class is read from the status of every accessibility
# feature: all features share its map anchor (missing / low-confidence), but a
# verified anchor near the edge of the ingested area can have some features
# measured and others outside coverage.
_COVERAGE_REPORT_SQL = """
SELECT l.locality_id::text, l.name, lc.feature_value AS listings,
       array_agg(DISTINCT s.status) FILTER (WHERE s.status IS NOT NULL) AS statuses,
       max(s.reason) FILTER (WHERE s.status NOT IN ('ok', 'zero_in_source')) AS reason
FROM feature_store.locality_feature fs
JOIN core.locality l ON l.locality_id = fs.locality_id
LEFT JOIN feature_store.locality_feature lc
       ON lc.locality_id = fs.locality_id AND lc.feature_name = 'listing_count'
LEFT JOIN feature_store.locality_feature_status s ON s.locality_id = fs.locality_id
WHERE fs.feature_name = 'final_score'
GROUP BY l.locality_id, l.name, lc.feature_value
ORDER BY l.name
"""

# Without the status table: 'ok' per measured feature, 'not_computed' per unmeasured one.
_COVERAGE_REPORT_DERIVED_SQL = """
SELECT l.locality_id::text, l.name, lc.feature_value AS listings,
       array_agg(DISTINCT CASE WHEN a.feature_value IS NULL THEN 'not_computed' ELSE 'ok' END) AS statuses,
       NULL::text AS reason
FROM feature_store.locality_feature fs
JOIN core.locality l ON l.locality_id = fs.locality_id
LEFT JOIN feature_store.locality_feature lc
       ON lc.locality_id = fs.locality_id AND lc.feature_name = 'listing_count'
CROSS JOIN unnest(%s::text[]) AS x(feature_name)
LEFT JOIN feature_store.locality_feature a
       ON a.locality_id = fs.locality_id AND a.feature_name = x.feature_name
WHERE fs.feature_name = 'final_score'
GROUP BY l.locality_id, l.name, lc.feature_value
ORDER BY l.name
"""


def location_class(statuses: list[str] | None) -> str:
    """full | partial | incomplete | outside | missing | low_confidence | none.

    ``incomplete`` (some features measured, no recorded reason for the rest)
    and ``not_computed`` statuses occur only when statuses are derived from
    the values, without the status table.
    """
    st = set(statuses or []) - {"not_computed"}
    if not st:
        return "none"
    if "not_computed" in set(statuses or []) and st <= _MEASURED:
        return "incomplete"
    if "missing_anchor" in st:
        return "missing"
    if "low_confidence_anchor" in st:
        return "low_confidence"
    if st <= _MEASURED:
        return "full"
    if st & _MEASURED:
        return "partial"
    return "outside"


LOCATION_CLASS_TEXT = {
    "full": "have a verified location and are measured on every accessibility feature",
    "partial": ("have a verified location but are measured on only some accessibility features, because part of "
                "their search area lies beyond the area whose OpenStreetMap amenities were ingested"),
    "incomplete": "have a verified location but a measured value for only some accessibility features",
    "outside": ("have a verified location but no accessibility measurements, because their search areas lie "
                "beyond the area whose OpenStreetMap amenities were ingested"),
    "missing": "have no verified OpenStreetMap location",
    "low_confidence": "have only a low-confidence location match",
    "none": "have no accessibility features computed",
}
# Every measured locality has a verified location: elt/features/locality.py
# computes accessibility features only from a resolved high/medium anchor.
_VERIFIED = ("full", "partial", "incomplete", "outside")


def coverage_report(conn) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        if tables_present(conn):
            return cur.execute(_COVERAGE_REPORT_SQL).fetchall()
        return cur.execute(_COVERAGE_REPORT_DERIVED_SQL, (list(ACCESS_FEATURES),)).fetchall()


def registry_size(conn) -> int:
    """Number of names in the locality registry (core.locality), scored or not."""
    return int(conn.execute("SELECT count(*) FROM core.locality").fetchone()[0])


def add_coverage(ev: EvidenceSet, rows: list[dict[str, Any]], min_listings: int,
                 unsupported_topics: list[str], locality_ids: list[str] | None = None,
                 registry_total: int | None = None) -> None:
    """Evidence describing what NIVAAS does and does not know, by locality."""
    src = "feature_store.locality_feature + locality_feature_status"
    total = len(rows)
    ev.add("city_stat", "coverage", None, "scored_localities", "localities with rental scores", total,
           fmt(total, "count"), src)
    if registry_total is not None and registry_total > total:
        ev.add("city_stat", "coverage", None, "registry_only_localities", "registry names with no listings",
               registry_total - total,
               f"{registry_total - total:,} of the {registry_total:,} names in the locality registry have no rental "
               f"listings, so NIVAAS has no rent, score or accessibility figures for them",
               "core.locality + feature_store.locality_feature")
    small = [r for r in rows if (r["listings"] or 0) < min_listings]
    ev.add("city_stat", "coverage", None, "small_sample_localities",
           f"localities with fewer than {min_listings} listings", len(small),
           f"{len(small)} of {total} scored localities have fewer than {min_listings} listings; city rankings "
           f"leave them out and the recommendation engine skips them for budgets under ₹60,000", src)
    by_class: dict[str, int] = {}
    for r in rows:
        r["location_class"] = location_class(r.get("statuses"))
        by_class[r["location_class"]] = by_class.get(r["location_class"], 0) + 1
    verified = sum(by_class.get(c, 0) for c in _VERIFIED)
    parts = []
    if verified:
        parts.append(f"{verified} have a verified location: " + ", ".join(
            f"{by_class[c]} measured on {label}" for c, label in
            (("full", "every accessibility feature"), ("partial", "some features"),
             ("incomplete", "some features"), ("outside", "none"))
            if by_class.get(c)) + (", because their search areas extend beyond the area whose OpenStreetMap "
                                   "amenities were ingested" if by_class.get("partial") or by_class.get("outside")
                                   else ""))
    for c in ("missing", "low_confidence", "none"):
        if by_class.get(c):
            parts.append(f"{by_class[c]} {LOCATION_CLASS_TEXT[c]}")
    ev.add("city_stat", "coverage", None, "location_status", "locality location status", verified,
           "; ".join(parts), src, note="accessibility features exist only for localities with a verified location")
    listed = [r for r in rows if (r["listings"] or 0) >= min_listings]
    unlocated = [r for r in listed if r["location_class"] not in ("full", "partial", "incomplete")]
    if listed:
        names = ", ".join(safe_display(r["name"]) for r in unlocated[:10])
        ev.add("city_stat", "coverage", None, "listed_without_location",
               f"localities with at least {min_listings} listings but no accessibility data", len(unlocated),
               f"{len(unlocated)} of the {len(listed)} localities with at least {min_listings} listings have no "
               f"accessibility data" + (f": {names}" if names else ""), src)
    if unsupported_topics:
        ev.add("city_stat", "coverage", None, "never_collected", "topics with no data for any locality", None,
               ", ".join(unsupported_topics), "data coverage audit (knowledge: data_coverage)")
    for r in rows:
        if locality_ids and r["locality_id"] in locality_ids:
            cls = r["location_class"]
            status = LOCATION_CLASS_TEXT[cls].replace("have ", "has ", 1).replace("are measured", "is measured")
            status = status.replace("their search area", "its search area")
            listings = r["listings"] or 0
            ev.add("feature", "coverage", r["name"], "coverage_status", "data coverage", listings,
                   f"{safe_display(r['name'])}: {listings:.0f} listings; {status}"
                   + (f" ({r['reason']})" if r.get("reason") and cls in ("missing", "low_confidence") else ""),
                   src)
