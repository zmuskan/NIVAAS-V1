"""Structured retrieval for NivBot: controlled, parameterised SQL templates.

Rules enforced here:

* Every statement is a fixed template. User-derived values are passed only as
  bind parameters (psycopg ``%s``), never interpolated.
* The only dynamic SQL fragments are chosen from closed whitelists
  (``RANKABLE_FEATURES`` and the ASC/DESC literal), never from user text.
* Statements are read-only. The LLM has no path to this module's inputs
  except through the deterministic query parser.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

# Feature-store features NivBot reads, all produced by
# backend/app/feature_engineering/*. overall_score is the legacy score shown
# by /localities (generate_legacy_overall_score.py); NivBot ranks by final_score.
FEATURES = (
    "avg_rent", "min_rent", "max_rent", "listing_count", "property_count",
    "rent_score", "inventory_score", "density_score", "student_score",
    "family_score", "final_score", "overall_score",
)

# Feature -> default direction for "best" (closed whitelist for ranking SQL).
RANKABLE_FEATURES: dict[str, str] = {
    "avg_rent": "ASC",          # cheapest first
    "listing_count": "DESC",    # most listings first
    "density_score": "DESC",    # most rental activity first
    "final_score": "DESC",      # platform composite
}

# Localities below this many listings are excluded from city-wide superlatives.
# Same reliability threshold the recommendation engine applies
# (recommendation_service.py: `if max_budget < 60000 and listing_count < 5`).
MIN_LISTINGS_FOR_RANKING = 5

_PROFILE_SQL = """
WITH pivot AS (
    SELECT
        f.locality_id,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'avg_rent')        AS avg_rent,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'min_rent')        AS min_rent,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'max_rent')        AS max_rent,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'listing_count')   AS listing_count,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'property_count')  AS property_count,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'rent_score')      AS rent_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'inventory_score') AS inventory_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'density_score')   AS density_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'student_score')   AS student_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'family_score')    AS family_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'final_score')     AS final_score,
        MAX(f.feature_value) FILTER (WHERE f.feature_name = 'overall_score')   AS overall_score,
        MAX(f.computed_at) AS features_computed_at
    FROM feature_store.locality_feature f
    GROUP BY f.locality_id
),
ranked AS (
    SELECT
        p.*,
        RANK() OVER (ORDER BY p.final_score DESC NULLS LAST) AS final_rank,
        RANK() OVER (ORDER BY p.avg_rent ASC NULLS LAST)     AS rent_rank_cheapest,
        COUNT(*) OVER ()                                     AS localities_ranked
    FROM pivot p
)
SELECT l.name, r.*
FROM ranked r
JOIN core.locality l ON l.locality_id = r.locality_id
WHERE r.locality_id = ANY(%s::uuid[])
"""

_LISTING_STATS_SQL = """
SELECT
    p.locality_id,
    COUNT(*)                                                              AS listings,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY li.rent_amount)           AS median_rent,
    percentile_cont(0.5) WITHIN GROUP (
        ORDER BY li.rent_amount / NULLIF(p.area_sqft, 0)
    )                                                                     AS median_rent_per_sqft,
    COUNT(*) FILTER (WHERE p.area_sqft > 0)                               AS listings_with_area,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY p.area_sqft)              AS median_area_sqft,
    mode() WITHIN GROUP (ORDER BY p.bhk)                                  AS typical_bhk,
    ROUND(100.0 * COUNT(*) FILTER (WHERE p.furnishing_status = 'FURNISHED')      / COUNT(*)) AS furnished_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE p.furnishing_status = 'SEMI-FURNISHED') / COUNT(*)) AS semi_furnished_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE p.furnishing_status = 'UNFURNISHED')    / COUNT(*)) AS unfurnished_pct,
    mode() WITHIN GROUP (ORDER BY p.property_type)                        AS common_property_type,
    MAX(li.last_seen)                                                     AS latest_listing_seen
FROM core.listing li
JOIN core.property p ON p.property_id = li.property_id
WHERE p.locality_id = ANY(%s::uuid[])
GROUP BY p.locality_id
"""

# Listings of one BHK configuration per locality. ``with_bhk`` separates "no
# listing has that BHK" from "the listings do not say".
_BHK_COUNTS_SQL = """
SELECT p.locality_id::text                          AS locality_id,
       COUNT(*)                                     AS listings,
       COUNT(p.bhk)                                 AS with_bhk,
       COUNT(*) FILTER (WHERE p.bhk = %(bhk)s)      AS matching
FROM core.listing li
JOIN core.property p ON p.property_id = li.property_id
WHERE p.locality_id = ANY(%(ids)s::uuid[])
GROUP BY p.locality_id
"""

_CITY_STATS_SQL = """
WITH rent AS (
    SELECT f.locality_id, f.feature_value AS avg_rent
    FROM feature_store.locality_feature f
    WHERE f.feature_name = 'avg_rent'
), listings AS (
    SELECT f.locality_id, f.feature_value AS listing_count
    FROM feature_store.locality_feature f
    WHERE f.feature_name = 'listing_count'
)
SELECT
    COUNT(*)                                                     AS localities_tracked,
    percentile_cont(0.5)  WITHIN GROUP (ORDER BY r.avg_rent)      AS median_locality_avg_rent,
    percentile_cont(0.25) WITHIN GROUP (ORDER BY r.avg_rent)      AS p25_locality_avg_rent,
    SUM(l.listing_count)                                          AS total_listings,
    COUNT(*) FILTER (WHERE l.listing_count >= %s)                 AS localities_with_min_listings,
    (SELECT MAX(computed_at) FROM feature_store.locality_feature)  AS features_computed_at
FROM rent r
JOIN listings l ON l.locality_id = r.locality_id
"""

# City-wide asking rents, straight from the listings (not from locality averages).
_CITY_RENT_SQL = """
SELECT count(*)                                              AS listings,
       min(rent_amount)                                      AS min_rent,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY rent_amount) AS median_rent,
       avg(rent_amount)                                      AS mean_rent,
       max(rent_amount)                                      AS max_rent,
       count(DISTINCT p.locality_id)                         AS localities,
       min(l.created_at)                                     AS first_seen,
       max(l.created_at)                                     AS last_seen
FROM core.listing l
JOIN core.property p ON p.property_id = l.property_id
WHERE l.listing_status = 'active' AND l.rent_amount > 0
"""

# {direction} is replaced only with a literal from RANKABLE_FEATURES / "ASC"/"DESC".
_RANK_SQL_TEMPLATE = """
SELECT l.name, f.locality_id, f.feature_value, lc.feature_value AS listing_count, f.computed_at
FROM feature_store.locality_feature f
JOIN feature_store.locality_feature lc
  ON lc.locality_id = f.locality_id AND lc.feature_name = 'listing_count'
JOIN core.locality l ON l.locality_id = f.locality_id
WHERE f.feature_name = %s
  AND lc.feature_value >= %s
ORDER BY f.feature_value {direction}, l.name
LIMIT %s
"""


@dataclass
class LocalityProfile:
    locality_id: str
    name: str
    features: dict[str, float | None]
    final_rank: int | None
    rent_rank_cheapest: int | None
    localities_ranked: int
    features_computed_at: datetime | None
    listing_stats: dict[str, Any] = field(default_factory=dict)


class RagRepository:
    def __init__(self, conn):
        self._conn = conn

    def profiles(self, locality_ids: list[str]) -> dict[str, LocalityProfile]:
        """One round-trip for all requested localities (batched, not N queries)."""
        if not locality_ids:
            return {}
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(_PROFILE_SQL, (locality_ids,))
            rows = cur.fetchall()
        out: dict[str, LocalityProfile] = {}
        for row in rows:
            lid = str(row["locality_id"])
            out[lid] = LocalityProfile(
                locality_id=lid,
                name=row["name"],
                features={f: _float(row.get(f)) for f in FEATURES},
                final_rank=row.get("final_rank"),
                rent_rank_cheapest=row.get("rent_rank_cheapest"),
                localities_ranked=int(row.get("localities_ranked") or 0),
                features_computed_at=row.get("features_computed_at"),
            )
        return out

    def city_rent_summary(self) -> dict[str, Any]:
        """Asking rents over every active listing in the sample (one row, fixed SQL)."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute(_CITY_RENT_SQL).fetchone() or {}
        return {k: (_float(v) if k not in ("first_seen", "last_seen") else v) for k, v in row.items()}

    def listing_stats(self, locality_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not locality_ids:
            return {}
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(_LISTING_STATS_SQL, (locality_ids,))
            return {
                str(r["locality_id"]): {k: (_float(v) if k not in ("common_property_type", "latest_listing_seen", "locality_id") else v)
                                        for k, v in r.items()}
                for r in cur.fetchall()
            }

    def bhk_counts(self, locality_ids: list[str], bhk: int) -> dict[str, dict[str, int]]:
        """{locality_id: {listings, with_bhk, matching}}; localities without listings are absent."""
        if not locality_ids or not 1 <= int(bhk) <= 10:
            return {}
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(_BHK_COUNTS_SQL, {"ids": locality_ids, "bhk": int(bhk)})
            return {r["locality_id"]: {k: int(r[k]) for k in ("listings", "with_bhk", "matching")}
                    for r in cur.fetchall()}

    def city_stats(self) -> dict[str, Any]:
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(_CITY_STATS_SQL, (MIN_LISTINGS_FOR_RANKING,))
            row = cur.fetchone() or {}
        return {k: (_float(v) if k != "features_computed_at" else v) for k, v in row.items()}

    def rank(self, feature: str, direction: str | None, limit: int,
             min_listings: int = MIN_LISTINGS_FOR_RANKING) -> list[dict[str, Any]]:
        if feature not in RANKABLE_FEATURES:
            raise ValueError(f"Feature not rankable: {feature}")
        direction = {"asc": "ASC", "desc": "DESC"}.get((direction or "").lower(), RANKABLE_FEATURES[feature])
        sql = _RANK_SQL_TEMPLATE.format(direction="ASC" if direction == "ASC" else "DESC")
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, (feature, float(min_listings), int(max(1, min(limit, 20)))))
            return [
                {
                    "name": r["name"],
                    "locality_id": str(r["locality_id"]),
                    "value": _float(r["feature_value"]),
                    "listing_count": _float(r["listing_count"]),
                    "computed_at": r["computed_at"],
                }
                for r in cur.fetchall()
            ]


    def rent_filter(self, low: float, high: float) -> list[dict[str, Any]]:
        """Every scored locality whose average asking rent lies in [low, high], cheapest first."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(_RENT_FILTER_SQL, (float(low), float(high)))
            return [{"name": r["name"], "avg_rent": _float(r["avg_rent"]),
                     "listing_count": _float(r["listing_count"])} for r in cur.fetchall()]


_RENT_FILTER_SQL = """
SELECT l.name, r.feature_value AS avg_rent, c.feature_value AS listing_count
FROM feature_store.locality_feature r
JOIN core.locality l ON l.locality_id = r.locality_id
JOIN feature_store.locality_feature c ON c.locality_id = r.locality_id AND c.feature_name = 'listing_count'
JOIN feature_store.locality_feature s ON s.locality_id = r.locality_id AND s.feature_name = 'final_score'
WHERE r.feature_name = 'avg_rent' AND r.feature_value >= %s AND r.feature_value <= %s
ORDER BY r.feature_value, l.name
"""


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
