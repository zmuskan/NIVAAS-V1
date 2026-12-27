"""Ranking simulations for the v3 questionnaire (read-only, local database).

Part A: two-priority rules. For representative budgets, households and priority
pairs, compares the implemented v3 priority term with the legacy engine and with
the alternative rule for "commute + amenity" (mean with the neutral 50), and
checks the stated rules against actual engine outputs.

Part B: geographic matching, for representative destinations with real
coordinates from the local OpenStreetMap data. Compares
  group     the existing 35-point work-area group bonus (only when the destination
            resolves to a group);
  distance  35 x clamp((10 - d) / 7, 0, 1), d = straight-line km to the locality's
            verified anchor; localities without an anchor get 0;
  hybrid    max(group bonus, distance bonus): group members keep the bonus even
            without an anchor, anchored localities near a destination outside any group
            gain a graded bonus;
  nearest   assign the destination to the group of the nearest anchored group member when
            it is within 3 km and the next group is at least 2x farther (the landmark rule).
None of these is enabled in the engine except "group". Distance scoring is for
evaluation only and needs the product owner's review.

    python -m eval.ranking_simulation         # writes eval/results/ranking_simulation_<ts>.json
                                               # and docs/analysis/RANKING_SIMULATION.md
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg

from backend.app.config import settings
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.amenity_profile import label_summary, load_index
from backend.app.services.anchors import haversine_m, load_anchors
from backend.app.services.recommendation_service import (
    COMMUTE_BONUS, WORK_CLUSTERS, RecommendationService,
)

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
DOC = ROOT / "docs" / "analysis" / "RANKING_SIMULATION.md"
LIMIT = 200

BUDGETS = [(0, 15000), (15000, 25000), (25000, 40000), (40000, 60000)]
HOUSEHOLDS = ["student", "professional", "couple", "family"]
PRIORITY_SETS = [["affordable"], ["food"], ["food", "parks"], ["parks", "essentials"], ["commute"],
                 ["commute", "food"], ["affordable", "food"], ["affordable", "essentials"], []]

# Real coordinates from core.amenity / core.locality_anchor (local), and the group they resolve to by name.
DESTINATIONS = [
    ("Manyata Tech Park", 13.04135, 77.62167, "hebbal", "OSM bus stop 'Manyata Embassy Business Park'"),
    ("Electronic City Phase 1", None, None, "electronic_city", "locality anchor"),
    ("ITPL Whitefield", 12.98748, 77.73607, "whitefield", "OSM bus stop 'ITPL'"),
    ("Koramangala", None, None, "koramangala", "locality anchor"),
    ("Ecospace (Bellandur ORR)", 12.92803, 77.68117, None, "OSM bus stop 'Ecospace'"),
    ("Bagmane Tech Park", 12.98077, 77.65635, None, "OSM bus stop 'Bagmane Tech Park'"),
    ("Christ University", 12.933733, 77.605125, None, "OSM college way/38774082"),
    ("MG Road metro", 12.9756, 77.605, None, "NIVAAS metro list 'MG Road'"),
    ("Indian Institute of Science", 13.02087, 77.56565, None, "OSM college relation/9676004"),
]


def distance_bonus(d_km: float) -> float:
    return COMMUTE_BONUS * max(0.0, min(1.0, (10 - d_km) / 7))


def rescore(item, bonus: float) -> float:
    """The engine's score with a different work-area bonus (same capping as the engine)."""
    comp = {c.key: c.points for c in item.score_components}
    weighted = sum(comp[k] for k in ("platform", "lifestyle", "priority", "budget", "inventory"))
    base = max(0, min(round(weighted + bonus, 2), 100))
    return max(0, min(round(base + comp["similarity"], 2), 100)), weighted + bonus + comp["similarity"]


def order(items, bonus_of) -> list[str]:
    scored = []
    for i in items:
        s, u = rescore(i, bonus_of(i.locality))
        scored.append((-s, -u, i.locality))
    return [n for *_, n in sorted(scored)]


def overlap(a: list[str], b: list[str], k: int) -> int:
    return len(set(a[:k]) & set(b[:k]))


def moves(base: list[str], new: list[str], k: int = 10) -> list[str]:
    out = []
    for n in new[:k]:
        old = base.index(n) + 1 if n in base else None
        now = new.index(n) + 1
        if old != now:
            out.append(f"{n} {old if old else '-'}→{now}")
    return out


def part_a(svc, index) -> dict[str, Any]:
    rows = []
    checks = {"affordable_equals_legacy": True, "commute_only_neutral": True, "commute_food_equals_food": True,
              "unmeasured_neutral": True}
    for lo, hi in BUDGETS:
        for life in HOUSEHOLDS:
            legacy = svc.recommend(lo, hi, "", "affordable", life, None, LIMIT)
            leg_names = [i.locality for i in legacy.items]
            for pset in PRIORITY_SETS:
                res = svc.recommend(lo, hi, "", "", life, None, LIMIT, priorities=pset, amenities=index)
                names = [i.locality for i in res.items]
                unmeasured_top10 = sum(1 for n in names[:10] if not index.measured(n))
                unmeasured_all = sum(1 for n in names if not index.measured(n))
                row = {"budget": [lo, hi], "household": life, "priorities": pset, "candidates": len(names),
                       "top5": names[:5], "top10": names[:10],
                       "legacy_affordable_top5": leg_names[:5],
                       "overlap5_vs_legacy_affordable": overlap(names, leg_names, 5),
                       "overlap10_vs_legacy_affordable": overlap(names, leg_names, 10),
                       "moves_vs_legacy_affordable": moves(leg_names, names),
                       "unmeasured_in_top10": unmeasured_top10, "unmeasured_candidates": unmeasured_all}
                if pset == ["affordable"]:
                    same = [(i.locality, i.final_score) for i in res.items] == \
                           [(i.locality, i.final_score) for i in legacy.items]
                    checks["affordable_equals_legacy"] &= same
                if pset == ["commute"]:
                    checks["commute_only_neutral"] &= all(
                        next(c for c in i.score_components if c.key == "priority").input == 50 for i in res.items)
                if pset == ["commute", "food"]:
                    alone = svc.recommend(lo, hi, "", "", life, None, LIMIT, priorities=["food"], amenities=index)
                    checks["commute_food_equals_food"] &= [(i.locality, i.final_score) for i in res.items] == \
                        [(i.locality, i.final_score) for i in alone.items]
                    # The alternative rule: mean(50, food fit) halves the amenity's influence.
                    alt = []
                    for i in res.items:
                        prio = next(c for c in i.score_components if c.key == "priority")
                        alt_input = (50 + prio.input) / 2
                        delta = (alt_input - prio.input) * prio.weight
                        alt.append((i, delta))
                    alt_order = [i.locality for i, d in sorted(
                        alt, key=lambda t: (-min(100, round(t[0].final_score + t[1], 2)), t[0].locality))]
                    row["alt_mean_with_neutral_top5"] = alt_order[:5]
                    row["alt_overlap10"] = overlap(names, alt_order, 10)
                if pset and all(p in ("food", "parks", "essentials") for p in pset):
                    for i in res.items:
                        if not index.measured(i.locality):
                            checks["unmeasured_neutral"] &= next(
                                c for c in i.score_components if c.key == "priority").input == 50
                rows.append(row)
    return {"checks": checks, "scenarios": rows}


def part_b(svc, index, anchors) -> dict[str, Any]:
    out = []
    member_of = {m: k for k, ms in WORK_CLUSTERS.items() for m in ms}
    anchored_members = {k: [anchors[m] for m in ms if m in anchors] for k, ms in WORK_CLUSTERS.items()}
    for name, lat, lon, group, source in DESTINATIONS:
        if lat is None:
            a = anchors[name]
            lat, lon = a.lat, a.lon
        # nearest-group rule (3 km / 2x) for points
        dists = sorted(
            (min(haversine_m(lat, lon, a.lat, a.lon) for a in ms) / 1000, k)
            for k, ms in anchored_members.items() if ms)
        nearest = dists[0][1] if dists and dists[0][0] <= 3 and (len(dists) < 2 or dists[1][0] >= 2 * dists[0][0]) \
            else None
        for lo, hi, life in [(15000, 40000, "professional"), (0, 25000, "student")]:
            res = svc.recommend(lo, hi, "", "affordable", life, None, LIMIT)
            items = res.items
            dist = {i.locality: (haversine_m(lat, lon, anchors[i.locality].lat, anchors[i.locality].lon) / 1000
                                 if i.locality in anchors else None) for i in items}

            def group_b(n, g=group):
                return COMMUTE_BONUS if g and member_of.get(n) == g else 0

            def distance_b(n):
                return distance_bonus(dist[n]) if dist[n] is not None else 0

            def hybrid_b(n):
                return max(group_b(n), distance_b(n))

            def nearest_b(n):
                return COMMUTE_BONUS if nearest and member_of.get(n) == nearest else 0

            base = order(items, lambda n: 0)
            orders = {"none": base, "group": order(items, group_b), "distance": order(items, distance_b),
                      "hybrid": order(items, hybrid_b), "nearest_group": order(items, nearest_b)}
            unanchored = [i.locality for i in items if i.locality not in anchors]
            out.append({
                "destination": name, "source": source, "lat": lat, "lon": lon, "resolves_to_group": group,
                "nearest_group_rule": nearest, "budget": [lo, hi], "household": life, "candidates": len(items),
                "unanchored_candidates": len(unanchored),
                "top5": {k: v[:5] for k, v in orders.items()},
                "top10": {k: v[:10] for k, v in orders.items()},
                "unanchored_in_top10": {k: sum(1 for n in v[:10] if n not in anchors) for k, v in orders.items()},
                "within_10km_in_top10": {k: sum(1 for n in v[:10] if dist[n] is not None and dist[n] <= 10)
                                         for k, v in orders.items()},
                "moves_distance_vs_group": moves(orders["group"], orders["distance"]),
                "moves_hybrid_vs_group": moves(orders["group"], orders["hybrid"]),
                "distances_top5_hybrid": {n: round(dist[n], 1) if dist[n] is not None else None
                                          for n in orders["hybrid"][:5]},
            })
    return {"scenarios": out}


def nearest_group_rule(lat: float, lon: float, anchored_members: dict) -> str | None:
    """The landmark rule for a point: the group of the nearest anchored member if it is within
    3 km and the next group's nearest anchored member is at least twice as far."""
    dists = sorted((min(haversine_m(lat, lon, a.lat, a.lon) for a in ms) / 1000, k)
                   for k, ms in anchored_members.items() if ms)
    if dists and dists[0][0] <= 3 and (len(dists) < 2 or dists[1][0] >= 2 * dists[0][0]):
        return dists[0][1]
    return None


def part_c(conn, svc, anchors) -> dict[str, Any]:
    """Every geocodable named place in the catalogue that is NOT already a group match by name:
    the destinations a user can now type. Aggregate impact and fairness of each variant."""
    from backend.app.services.places import build_catalogue

    member_of = {m: k for k, ms in WORK_CLUSTERS.items() for m in ms}
    anchored_members = {k: [anchors[m] for m in ms if m in anchors] for k, ms in WORK_CLUSTERS.items()}
    places = [p for p in build_catalogue(conn)
              if p.lat is not None and p.id.startswith("osm:") and p.cluster is None]
    scenarios = [(15000, 40000, "professional"), (0, 25000, "student")]
    base_items = {sc: svc.recommend(sc[0], sc[1], "", "affordable", sc[2], None, LIMIT).items for sc in scenarios}
    agg: dict[str, dict[str, list[float]]] = {}
    assigned = 0
    for p in places:
        nearest = nearest_group_rule(p.lat, p.lon, anchored_members)
        assigned += nearest is not None
        for sc, items in base_items.items():
            dist = {i.locality: (haversine_m(p.lat, p.lon, anchors[i.locality].lat, anchors[i.locality].lon) / 1000
                                 if i.locality in anchors else None) for i in items}
            unanchored = {i.locality for i in items if i.locality not in anchors}
            variants = {
                "none": lambda n: 0,
                "nearest_group": lambda n, g=nearest: COMMUTE_BONUS if g and member_of.get(n) == g else 0,
                "distance": lambda n, d=dist: distance_bonus(d[n]) if d[n] is not None else 0,
            }
            orders = {k: order(items, f) for k, f in variants.items()}
            for k, o in orders.items():
                m = agg.setdefault(k, {"top5_kept": [], "unanchored_top10": [], "max_jump": [], "changed": []})
                m["top5_kept"].append(overlap(orders["none"], o, 5))
                m["unanchored_top10"].append(sum(1 for n in o[:10] if n in unanchored))
                jumps = [orders["none"].index(n) - o.index(n) for n in o[:10]]
                m["max_jump"].append(max(jumps) if jumps else 0)
                m["changed"].append(o[:5] != orders["none"][:5])
    summary = {k: {"mean_top5_kept_of_5": round(sum(v["top5_kept"]) / len(v["top5_kept"]), 2),
                   "share_top5_changed": round(sum(v["changed"]) / len(v["changed"]), 3),
                   "mean_unanchored_in_top10": round(sum(v["unanchored_top10"]) / len(v["unanchored_top10"]), 2),
                   "worst_rank_jump": max(v["max_jump"]),
                   "mean_worst_rank_jump": round(sum(v["max_jump"]) / len(v["max_jump"]), 2)}
               for k, v in agg.items()}
    by_type: dict[str, int] = {}
    for p in places:
        by_type[p.place_type] = by_type.get(p.place_type, 0) + 1
    return {"places": len(places), "by_type": by_type, "assigned_by_nearest_group": assigned,
            "scenarios": [f"{lo}-{hi} {h}" for lo, hi, h in scenarios], "summary": summary}


def write_doc(data: dict[str, Any], path: Path) -> None:
    a, b, labels = data["part_a"], data["part_b"], data["labels"]
    lines = [
        "# Ranking simulations: two priorities and work/study destinations",
        "",
        f"Generated {data['generated_at']} by `python -m eval.ranking_simulation` on the local database "
        f"({data['measured']} of {data['scored']} scored localities have amenity measurements; "
        f"{data['anchored']} have a verified anchor). Raw results: `{data['results_file']}`.",
        "",
        "Nothing here changes production. The engine implements Part A's rules for requests that send the new "
        "`priorities` field; legacy single-`priority` requests are unchanged. Of Part B only the existing group "
        "bonus is implemented; the distance, hybrid and nearest-group variants are simulations for review.",
        "",
        "## Lifestyle labels: how many measured localities earn each",
        "",
        "| Label | Rule | Earned / measured |",
        "|---|---|---|",
    ]
    for v in labels.values():
        lines.append(f"| {v['label']} | {v['rule']} | {v['earned']} / {v['measured']} |")
    lines += ["", "## Part A: two-priority rules", "", "Rule checks against actual engine outputs "
              "(every budget × household):", ""]
    for k, v in a["checks"].items():
        lines.append(f"- `{k}`: **{'pass' if v else 'FAIL'}**")
    lines += ["", "Representative scenarios (top 5; overlap with the legacy `affordable` ranking of the same "
              "budget and household; unmeasured localities in the top 10 / among all candidates):", "",
              "| Budget | Household | Priorities | Top 5 | Overlap@5 / @10 vs legacy | Unmeasured top10 / cand. |",
              "|---|---|---|---|---|---|"]
    for r in a["scenarios"]:
        if r["household"] not in ("student", "family") and r["budget"] != [15000, 25000]:
            continue
        lines.append(f"| ₹{r['budget'][0]:,}–{r['budget'][1]:,} | {r['household']} | "
                     f"{' + '.join(r['priorities']) or '(none)'} | {', '.join(r['top5'])} | "
                     f"{r['overlap5_vs_legacy_affordable']} / {r['overlap10_vs_legacy_affordable']} | "
                     f"{r['unmeasured_in_top10']} / {r['unmeasured_candidates']} |")
    cf = [r for r in a["scenarios"] if r["priorities"] == ["commute", "food"]]
    lines += ["", "### Commute + amenity: amenity alone (implemented) vs mean with neutral 50 (alternative)", "",
              "| Budget | Household | Top 5, amenity alone | Top 5, mean with 50 | Overlap@10 |", "|---|---|---|---|---|"]
    for r in cf:
        lines.append(f"| ₹{r['budget'][0]:,}–{r['budget'][1]:,} | {r['household']} | {', '.join(r['top5'])} | "
                     f"{', '.join(r['alt_mean_with_neutral_top5'])} | {r['alt_overlap10']} |")
    lines += ["", "## Part B: geographic matching (simulation only)", "",
              "Bonus variants: **group** (existing, 35 points to members of the group the destination names), "
              "**distance** `35 × clamp((10 − d)/7, 0, 1)` on straight-line km to the locality anchor (0 without an "
              "anchor), **hybrid** `max(group, distance)`, **nearest_group** (the 3 km / 2× landmark rule applied "
              "to the point). Priority: affordable.", ""]
    for r in b["scenarios"]:
        lines += [f"### {r['destination']} — ₹{r['budget'][0]:,}–{r['budget'][1]:,}, {r['household']}", "",
                  f"Source: {r['source']}. Resolves to group by name: `{r['resolves_to_group']}`; nearest-group "
                  f"rule gives `{r['nearest_group_rule']}`. {r['candidates']} candidates, "
                  f"{r['unanchored_candidates']} without an anchor.", "",
                  "| Variant | Top 5 | Unanchored in top 10 | Within 10 km in top 10 |", "|---|---|---|---|"]
        for k in ("none", "group", "distance", "hybrid", "nearest_group"):
            lines.append(f"| {k} | {', '.join(r['top5'][k])} | {r['unanchored_in_top10'][k]} | "
                         f"{r['within_10km_in_top10'][k]} |")
        lines += ["", f"Hybrid vs group, top-10 moves: {', '.join(r['moves_hybrid_vs_group']) or 'none'}.", ""]
    c = data.get("part_c")
    if c:
        lines += ["## Part C: every place a user can type (simulation only)", "",
                  f"All {c['places']:,} named OpenStreetMap places in the destination catalogue with coordinates that "
                  "do not already resolve to a work-area group by name ("
                  + ", ".join(f"{n:,} {t.lower()}" for t, n in c["by_type"].items())
                  + f"), each in the scenarios {', '.join(c['scenarios'])}, priority affordable. "
                  f"The nearest-group rule assigns a group to {c['assigned_by_nearest_group']:,} of them.", "",
                  "| Variant | Mean top-5 kept (of 5) | Top 5 changed | Unanchored in top 10 (mean) | "
                  "Worst rank jump | Mean worst jump |", "|---|---|---|---|---|---|"]
        for k, v in c["summary"].items():
            lines.append(f"| {k} | {v['mean_top5_kept_of_5']} | {v['share_top5_changed']:.0%} | "
                         f"{v['mean_unanchored_in_top10']} | {v['worst_rank_jump']} | {v['mean_worst_rank_jump']} |")
        nu, ng, di = (c["summary"][k] for k in ("none", "nearest_group", "distance"))
        lines += ["", "### Recommendation for geocoded destinations", "",
                  "**Adopt the nearest-group rule; do not adopt distance or hybrid scoring.** A geocoded destination "
                  "that lies within 3 km of an anchored member of a work-area group, with the next group at least "
                  "twice as far, is treated as that group, and the existing 35-point group bonus applies exactly as "
                  "it does for a named group. Otherwise no work-area bonus applies (today's behaviour for every "
                  "geocoded destination), and straight-line distances are shown for information only.", "",
                  f"- *Fair to unanchored localities.* The bonus follows group membership, which needs no anchor, so "
                  f"unanchored members gain it like anchored ones: unanchored localities in the top 10 stay at "
                  f"{ng['mean_unanchored_in_top10']} (none: {nu['mean_unanchored_in_top10']}). Distance scoring "
                  f"cannot score a locality without an anchor and drops them to {di['mean_unanchored_in_top10']}; an "
                  "imputed distance would be invented data.",
                  f"- *Proportionate.* It changes the top 5 for {ng['share_top5_changed']:.0%} of places, against "
                  f"{di['share_top5_changed']:.0%} for distance, whose mean worst move is "
                  f"{di['mean_worst_rank_jump']} places.",
                  "- *No new formula.* It reuses the reviewed group bonus and the 3 km / 2× rule the landmark "
                  "resolver already applies to named workplaces; nothing is weighted by straight-line distance, "
                  "which in Bengaluru is a poor proxy for travel time.",
                  "- *Limitation.* A destination outside every group's reach (for example IISc or MG Road) still gets "
                  "no bonus. That is honest: NIVAAS has no travel-time model to say what is near it.", "",
                  "Not implemented: enabling it changes rankings and needs the product owner's approval. The change "
                  "is confined to `places.resolve_destination` (set the destination's group from the rule), and the "
                  "explanation would read \"near the X work-area group\".", ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    if "localhost" not in settings.DATABASE_URL and "127.0.0.1" not in settings.DATABASE_URL:
        raise SystemExit("refusing: simulations read the local database only")
    with psycopg.connect(settings.DATABASE_URL) as conn:
        conn.read_only = True
        index, anchors = load_index(conn), load_anchors(conn)
        svc = RecommendationService(RecommendationRepository(conn))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = RESULTS / f"ranking_simulation_{stamp}.json"
        data = {"generated_at": stamp, "results_file": str(out.relative_to(ROOT)).replace("\\", "/"),
                "scored": len(index.values), "measured": index.measured_count, "anchored": len(anchors),
                "labels": label_summary(index), "part_a": part_a(svc, index), "part_b": part_b(svc, index, anchors),
                "part_c": part_c(conn, svc, anchors)}
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    write_doc(data, DOC)
    print(f"wrote {out} and {DOC}")
    print(json.dumps(data["part_a"]["checks"]))
    print(json.dumps(data["part_c"], indent=1))


if __name__ == "__main__":
    main()
