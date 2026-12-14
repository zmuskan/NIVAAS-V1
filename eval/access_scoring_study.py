"""Can accessibility features enter the recommendation score? (Section 2.3 study)

Read-only. Measures, on the live feature store:

1. coverage of each accessibility feature among the localities the engine can
   actually recommend (>= 5 listings);
2. whether missing values are biased (rent, listings, score of localities with
   vs without a measurement);
3. how much the features overlap with existing engine inputs (Spearman rank
   correlation with final_score and avg_rent);
4. what an experimental "accessibility-aware" variant would do to the engine's
   order, versus the baseline, for a fixed set of user profiles.

The variant is computed here only; the engine is not changed.

    python -m eval.access_scoring_study
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from backend.app.config import settings
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.recommendation_service import RecommendationService

FEATURES = ["nearest_metro_station_m", "bus_stops_500m", "hospitals_2km", "schools_2km",
            "supermarkets_1km", "parks_1km", "restaurants_1km", "gyms_1km"]
PROFILES = [
    (0, 15000, "", "affordable", "student"), (15000, 25000, "", "choices", "professional"),
    (25000, 40000, "", "quiet", "family"), (0, 25000, "Koramangala", "affordable", "student"),
    (0, 10_000_000, "", "active", "couple"), (15000, 40000, "Whitefield", "choices", "family"),
]


def ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) < 5:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return round(num / den, 3) if den else None


def kendall_tau(a: list[str], b: list[str]) -> float | None:
    common = [x for x in a if x in b]
    if len(common) < 2:
        return None
    pos = {x: i for i, x in enumerate(b)}
    conc = disc = 0
    for i in range(len(common)):
        for j in range(i + 1, len(common)):
            if pos[common[i]] < pos[common[j]]:
                conc += 1
            else:
                disc += 1
    return round((conc - disc) / (conc + disc), 3)


def main() -> None:
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        rows = conn.execute("""
            SELECT l.name, MAX(f.feature_value) FILTER (WHERE f.feature_name = 'final_score') AS final_score,
                   MAX(f.feature_value) FILTER (WHERE f.feature_name = 'avg_rent') AS avg_rent,
                   MAX(f.feature_value) FILTER (WHERE f.feature_name = 'listing_count') AS listing_count
            FROM core.locality l JOIN feature_store.locality_feature f USING (locality_id)
            GROUP BY l.name HAVING MAX(f.feature_value) FILTER (WHERE f.feature_name = 'final_score') IS NOT NULL
        """).fetchall()
        loc = {r["name"]: dict(r) for r in rows}
        for r in conn.execute("""
            SELECT l.name, s.feature_name, s.status, f.feature_value
            FROM feature_store.locality_feature_status s JOIN core.locality l USING (locality_id)
            LEFT JOIN feature_store.locality_feature f
              ON f.locality_id = s.locality_id AND f.feature_name = s.feature_name
            WHERE s.feature_name = ANY(%s)""", (FEATURES,)):
            if r["name"] in loc and r["feature_value"] is not None:
                loc[r["name"]][r["feature_name"]] = float(r["feature_value"])

        eligible = [v for v in loc.values() if (v["listing_count"] or 0) >= 5]
        report: dict = {"run_at": datetime.now(timezone.utc).isoformat(), "scored_localities": len(loc),
                        "eligible_localities_ge5_listings": len(eligible), "features": {}}
        for f in FEATURES:
            have = [v for v in eligible if f in v]
            miss = [v for v in eligible if f not in v]
            measured_all = [v for v in loc.values() if f in v]
            report["features"][f] = {
                "coverage_eligible": f"{len(have)}/{len(eligible)}",
                "median_rent_measured": round(statistics.median([v["avg_rent"] for v in have])) if have else None,
                "median_rent_missing": round(statistics.median([v["avg_rent"] for v in miss])) if miss else None,
                "median_listings_measured": statistics.median([v["listing_count"] for v in have]) if have else None,
                "median_listings_missing": statistics.median([v["listing_count"] for v in miss]) if miss else None,
                "spearman_vs_final_score": spearman([v[f] for v in measured_all], [v["final_score"] for v in measured_all]),
                "spearman_vs_avg_rent": spearman([v[f] for v in measured_all], [v["avg_rent"] for v in measured_all]),
            }

        # Experimental variant: +10 points x (percentile of metro proximity), only
        # for localities with a measurement; others get no adjustment. Compares
        # the top-10 order with the unchanged engine.
        metro = {n: v["nearest_metro_station_m"] for n, v in loc.items() if "nearest_metro_station_m" in v}
        order = sorted(metro, key=metro.get)
        pct = {n: 1 - i / max(1, len(order) - 1) for i, n in enumerate(order)}
        svc = RecommendationService(RecommendationRepository(conn))
        comparisons = []
        for lo, hi, work, prio, life in PROFILES:
            base = svc.recommend(lo, hi, work, prio, life, None, 50).items
            variant = sorted(base, key=lambda i: -(i.final_score + 10 * pct.get(i.locality, 0)))
            top_b = [i.locality for i in base[:10]]
            top_v = [i.locality for i in variant[:10]]
            comparisons.append({
                "profile": [lo, hi, work, prio, life],
                "top10_measured": sum(1 for n in top_b if n in metro),
                "top10_overlap": len(set(top_b) & set(top_v)),
                "kendall_tau_top10": kendall_tau(top_b, top_v),
                "entered_top10": [n for n in top_v if n not in top_b],
                "left_top10": [n for n in top_b if n not in top_v],
                "left_top10_unmeasured": [n for n in top_b if n not in top_v and n not in metro],
            })
        report["experimental_metro_variant"] = comparisons

    out = Path("eval/results") / f"access_scoring_study_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    print("saved", out)


if __name__ == "__main__":
    main()
