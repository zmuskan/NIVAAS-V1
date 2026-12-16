"""Offline analysis for two open decisions; read-only against the local database.

E1  Budget fit: compare the current budget term with three alternatives.
D2  BHK: compare a hard filter, a ranking factor and evidence-only reporting.

Nothing here changes the recommendation engine. Alternatives are computed by
re-scoring the engine's own output: every term except the one under study is
taken from the engine's score components, and the engine's capping and
tie-breaking are applied unchanged. A sanity check first confirms that
re-scoring with the *current* budget term reproduces the engine's order.

Usage (local database only):
    python -m eval.analysis_budget_bhk            # writes docs/analysis/*.md
"""

from __future__ import annotations

import statistics
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from backend.app.config import settings
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.recommendation_service import (MIN_LISTINGS, MIN_LISTINGS_BUDGET_CAP, WEIGHTS,
                                                         RecommendationService)

OUT = Path(__file__).resolve().parents[1] / "docs" / "analysis"
NO_CAP = 10_000_000.0
SCENARIOS = [  # (max budget, lifestyle, priority): NivBot sends "affordable" when a budget is given
    (15000, "", "affordable"), (20000, "student", "affordable"), (25000, "family", "affordable"),
    (30000, "couple", "affordable"), (40000, "", "choices"), (25000, "young professional", "choices"),
]
BHKS = (1, 2, 3)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def listing_rows(conn) -> dict[str, list[tuple[float, int | None]]]:
    """{scored locality name: [(rent, bhk), ...]} from the listing sample."""
    rows = conn.execute(
        """SELECT l.name, li.rent_amount::float, p.bhk
           FROM core.listing li
           JOIN core.property p ON p.property_id = li.property_id
           JOIN core.locality l ON l.locality_id = p.locality_id
           WHERE EXISTS (SELECT 1 FROM feature_store.locality_feature f
                         WHERE f.locality_id = l.locality_id AND f.feature_name = 'final_score')""").fetchall()
    out: dict[str, list[tuple[float, int | None]]] = {}
    for name, rent, bhk in rows:
        out.setdefault(name, []).append((rent, bhk))
    return out


def engine_items(conn, max_b: float, lifestyle: str, priority: str):
    svc = RecommendationService(RecommendationRepository(conn))
    return list(svc.recommend(min_budget=0, max_budget=max_b, work="", priority=priority, lifestyle=lifestyle,
                              bhk=None, limit=1000).items)


# ---------------------------------------------------------------------------
# Re-scoring (engine arithmetic, one term swapped)
# ---------------------------------------------------------------------------

def _comp(item, key):
    return next(c for c in item.score_components if c.key == key)


def rescore(items, budget_fit_of, extra_of=None):
    """Order the engine's candidates with a replacement budget term (and an optional extra term).

    Mirrors recommendation_service.recommend: weighted sum, +bonus, clamp to
    [0, 100], +similarity, clamp, then sort by (score, uncapped, name)."""
    scored = []
    for it in items:
        weighted = sum(_comp(it, k).input * WEIGHTS[k] for k in ("platform", "lifestyle", "priority", "inventory"))
        fit = budget_fit_of(it)
        weighted += fit * WEIGHTS["budget"]
        weighted += extra_of(it) if extra_of else 0.0
        bonus = _comp(it, "work_area").points
        sim = _comp(it, "similarity").points
        base = max(0, min(round(weighted + bonus, 2), 100))
        score = max(0, min(round(base + sim, 2), 100))
        scored.append((score, weighted + bonus + sim, it.locality, fit))
    scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
    return scored


def fits(max_b: float, rows: dict[str, list[tuple[float, int | None]]]):
    """The four budget-fit definitions, each returning 0-100 for a candidate."""
    def current(it):
        return 100.0 if it.avg_rent <= max_b else max(0.0, 100 - (it.avg_rent - max_b) / max_b * 100)

    def proximity(it):  # closeness of the average rent to the ceiling
        return max(0.0, min(100.0, 100 * it.avg_rent / max_b))

    def headroom(it):  # share of the budget left over at the average rent
        return max(0.0, min(100.0, 100 * (max_b - it.avg_rent) / max_b))

    def listings_in_budget(it):  # 50% share of listings within budget + 50% count, 3 pts/listing like inventory
        rents = [r for r, _ in rows.get(it.locality, [])]
        if not rents:
            return 0.0
        inside = sum(1 for r in rents if r <= max_b)
        return 0.5 * (100 * inside / len(rents)) + 0.5 * min(100.0, 3 * inside)

    return {"1 current": current, "2 proximity": proximity, "3 headroom": headroom,
            "4 listings in budget": listings_in_budget}


def overlap(a: list[str], b: list[str]) -> int:
    return len(set(a) & set(b))


def footrule(a: list[str], b: list[str], k: int = 10) -> int:
    """Total rank displacement of the current top-k in the alternative order (lower = closer)."""
    pos = {n: i for i, n in enumerate(b)}
    return sum(abs(i - pos.get(n, len(b))) for i, n in enumerate(a[:k]))


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def budget_report(conn, rows) -> str:
    lines = ["# E1: budget-fit term, offline comparison", "",
             f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC from the local database by "
             "`eval/analysis_budget_bhk.py`. Read-only; the engine was not changed.", "",
             "**Decision (2026-12-15): keep the current budget term unchanged.** The engine and its rankings are not modified; the constant 20 points is documented in `docs/02_ARCHITECTURE.md` and `backend/app/rag/knowledge/scoring.md`. This analysis is kept for future review.", "",
             "## The problem", "",
             "`recommendation_service.budget_fit` returns 100 for any average rent inside the budget, and "
             "`fetch_candidates` admits only localities whose average rent is inside the budget. Every candidate "
             "therefore gets the same 100 x 0.20 = 20 points: the term never changes an order. The table below "
             "measures that on real queries (\"spread\" is max - min of the budget points across candidates).", ""]
    lines += ["| scenario | candidates | " + " | ".join(f"{n}: budget points min-max (sd)" for n in fits(1, rows)) + " |",
              "|---|---|" + "---|" * 4]
    detail: list[str] = []
    summary: dict[str, list[tuple[int, int]]] = {n: [] for n in fits(1, rows)}
    sanity_ok = True
    for max_b, life, prio in SCENARIOS:
        items = engine_items(conn, max_b, life, prio)
        engine_order = [i.locality for i in items]
        cells = []
        orders = {}
        for name, fn in fits(max_b, rows).items():
            ranked = rescore(items, fn)
            orders[name] = [n for _, _, n, _ in ranked]
            pts = [f * WEIGHTS["budget"] for *_, f in ranked]
            cells.append(f"{min(pts):.1f}-{max(pts):.1f} ({statistics.pstdev(pts):.1f})")
        if orders["1 current"] != engine_order:
            sanity_ok = False
        label = f"≤ ₹{max_b:,} / {life or 'no lifestyle'} / {prio}"
        lines.append(f"| {label} | {len(items)} | " + " | ".join(cells) + " |")
        base = orders["1 current"]
        detail += [f"### {label}", "", "| approach | top 5 | top-5 overlap with current | displacement of current top 10 |",
                   "|---|---|---|---|"]
        for name, order in orders.items():
            ov, fr = overlap(base[:5], order[:5]), footrule(base, order)
            summary[name].append((ov, fr))
            detail.append(f"| {name} | {', '.join(order[:5])} | {ov}/5 | {fr} |")
        detail.append("")
    lines += ["", f"Sanity check: re-scoring with the current term reproduces the engine's order in every scenario: "
              f"**{'yes' if sanity_ok else 'NO, the analysis is not trustworthy'}**.", ""]
    lines += ["## The four approaches", "",
              "All are 0-100 and keep the 0.20 weight. *r* = locality average rent, *B* = the budget ceiling.", "",
              "| # | definition | at r = B | missing rent | no budget given (B = ₹1 crore) | incentive |",
              "|---|---|---|---|---|---|",
              "| 1 current | 100 if r ≤ B (else a linear penalty, unreachable after the SQL filter) | 100 | not a "
              "candidate (SQL) | 100 for all | none: constant, so the 0.20 weight is dead |",
              "| 2 proximity | 100·r/B | 100 | not a candidate | ≈0 for all (constant) | rewards the dearest "
              "localities the budget allows; fights the rent term and the 'affordable' priority |",
              "| 3 headroom | 100·(B−r)/B | 0 | not a candidate | ≈100 for all (constant) | rewards the cheapest; "
              "double-counts rent, which the platform score (rent 0.405 effective) and the 'affordable' priority "
              "already reward; a locality exactly at the ceiling scores 0 |",
              "| 4 listings in budget | 0.5·(100·share of the locality's listings with rent ≤ B) + 0.5·min(100, "
              "3·count of those listings) | depends on the listings, not the average | 0 (no listings) | share "
              "= 100% for all; count part = inventory (constant-ish) | rewards places where many actual listings "
              "fit the budget; penalises thin samples, which the inventory term also does |", ""]
    lines += ["## How much each approach changes the current order", "",
              "| approach | mean top-5 overlap with current | mean displacement of current top 10 |", "|---|---|---|"]
    for name, vals in summary.items():
        lines.append(f"| {name} | {statistics.mean(v for v, _ in vals):.1f}/5 | "
                     f"{statistics.mean(f for _, f in vals):.1f} |")
    mean = {n: (statistics.mean(v for v, _ in vals), statistics.mean(f for _, f in vals)) for n, vals in summary.items()}
    lines += ["", "## Recommendation (needs your approval; nothing is implemented)", "",
              f"- **Do not adopt 2 (proximity).** It moves the order the most (top-5 overlap "
              f"{mean['2 proximity'][0]:.1f}/5) and pushes users towards the dearest localities their budget allows, "
              "against the rent term and the 'affordable' priority.",
              f"- **Do not adopt 3 (headroom).** It double-counts rent (overlap {mean['3 headroom'][0]:.1f}/5) and gives "
              "0 to a locality exactly at the ceiling, which users will read as \"does not fit my budget\".",
              f"- **Prefer 4 (listings in budget)** if the term is to become informative. It is the least disruptive "
              f"(overlap {mean['4 listings in budget'][0]:.1f}/5, displacement {mean['4 listings in budget'][1]:.1f}) and "
              "the only one that uses information the other terms lack: how many actual listings, not the average, "
              "fit the budget. Caveats: its count half overlaps the inventory term, and with no budget given it is "
              "near-constant again. A cleaner variant to evaluate is the share part alone.",
              "- **Or keep 1 and say so.** The term is harmless but dead; if it stays, the methodology notes and the "
              "match-score breakdown should state that budget only filters, and the 0.20 weight could be "
              "documented as a constant offset.",
              "- Either change alters match scores and some orders, so it needs the golden engine fixture "
              "(`tests/fixtures/engine_golden.json`) regenerated and an announcement that match scores changed.", ""]
    lines += ["## Per-scenario detail", ""] + detail
    lines += ["## Edge cases common to all", "",
              f"- **No candidates:** the SQL filter runs first, so every approach returns the same empty list; "
              "NivBot then says so and suggests widening the budget.",
              f"- **Sparse localities:** below ₹{MIN_LISTINGS_BUDGET_CAP:,} the engine skips localities with fewer "
              f"than {MIN_LISTINGS} listings before scoring, under every approach.",
              "- **Minimum budget:** the SQL filter also drops localities below the minimum, so the existing "
              "below-minimum penalty is unreachable too.", ""]
    return "\n".join(lines)


def bhk_report(conn, rows) -> str:
    lines = ["# D2: BHK, offline comparison of three approaches", "",
             f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC from the local database by "
             "`eval/analysis_budget_bhk.py`. Read-only; the engine was not changed. Option C is what NivBot does "
             "now.", "", "## Data coverage", ""]
    all_bhk = [b for rs in rows.values() for _, b in rs]
    total = len(all_bhk)
    lines.append(f"{total} listings in scored localities; {sum(b is None for b in all_bhk)} without a BHK value.")
    lines += ["", "| BHK | listings | localities with ≥1 | with ≥3 | localities with ≥5 listings in total that have ≥1 |",
              "|---|---|---|---|---|"]
    big = {n for n, rs in rows.items() if len(rs) >= MIN_LISTINGS}
    for b in sorted({x for x in all_bhk if x is not None}):
        per = {n: sum(1 for _, x in rs if x == b) for n, rs in rows.items()}
        lines.append(f"| {b} | {sum(per.values())} | {sum(1 for v in per.values() if v >= 1)} | "
                     f"{sum(1 for v in per.values() if v >= 3)} | {sum(1 for n in big if per[n] >= 1)} of {len(big)} |")
    lines += ["", "## Options", "",
              "- **A. Hard filter:** drop candidates with no listing of the requested BHK.",
              "- **B. Ranking factor:** add up to 10 points: 10 × the share of the locality's listings with that BHK "
              "(an illustrative weight; any weight is a new scoring decision).",
              "- **C. Evidence only (implemented):** the engine order is unchanged; NivBot reports, for each shown "
              "locality, how many of its listings have that BHK and flags small samples.", "",
              "## Measured effect", "",
              "| scenario | BHK | candidates | A: removed | A: top-5 overlap | B: top-5 overlap | C: shown top 5 with ≥1 such listing |",
              "|---|---|---|---|---|---|---|"]
    examples: list[str] = []
    stats = {"runs": 0, "a_changed": 0, "b_changed": 0, "removed": [], "removed_sizes": []}
    for max_b, life, prio in SCENARIOS[:4]:
        items = engine_items(conn, max_b, life, prio)
        base = [i.locality for i in items]
        for b in BHKS:
            count = {n: sum(1 for _, x in rows.get(n, []) if x == b) for n in base}
            share = {n: (count[n] / len(rows[n]) if rows.get(n) else 0.0) for n in base}
            a_order = [n for n in base if count[n] >= 1]
            b_order = [n for *_, n, _ in rescore(items, lambda it: 100.0 if it.avg_rent <= max_b else 0.0,
                                                 lambda it: 10 * share[it.locality])]
            c_hits = sum(1 for n in base[:5] if count[n] >= 1)
            stats["runs"] += 1
            stats["a_changed"] += overlap(base[:5], a_order[:5]) < 5
            stats["b_changed"] += overlap(base[:5], b_order[:5]) < 5
            removed = [n for n in base if count[n] == 0]
            stats["removed"].append(len(removed))
            stats["removed_sizes"] += [len(rows.get(n, [])) for n in removed]
            label = f"≤ ₹{max_b:,} / {life or 'no lifestyle'}"
            lines.append(f"| {label} | {b} | {len(base)} | {len(base) - len(a_order)} | "
                         f"{overlap(base[:5], a_order[:5])}/5 | {overlap(base[:5], b_order[:5])}/5 | {c_hits}/5 |")
            if b == 2 and max_b == 25000:
                examples += [f"Example, {label}, {b} BHK:", "",
                             f"- current / C: {', '.join(f'{n} ({count[n]}/{len(rows.get(n, []))})' for n in base[:5])}",
                             f"- A: {', '.join(a_order[:5])}", f"- B: {', '.join(b_order[:5])}", ""]
    lines += ["", "(counts in brackets: listings with that BHK / all listings)", ""] + examples
    sizes = sorted(stats["removed_sizes"])
    lines += ["## Assessment (from the measurements above)", "",
              f"- **A** removed {min(stats['removed'])} to {max(stats['removed'])} candidates per query and changed "
              f"the top 5 in {stats['a_changed']} of {stats['runs']} queries. Its effect is small at these budgets "
              f"because the engine already skips localities with fewer than {MIN_LISTINGS} listings below "
              f"₹{MIN_LISTINGS_BUDGET_CAP:,}. Every removal rests on a small sample: the removed localities had "
              + (f"{sizes[0]} to {sizes[-1]} listings in total (median {statistics.median(sizes):.0f})" if sizes
                 else "no removals") + ", so \"no listing of that BHK in the sample\" is weak evidence that the locality has no such homes.",
              f"- **B**, even with a small 10-point weight, changed the top 5 in {stats['b_changed']} of "
              f"{stats['runs']} queries, on the BHK mix of a handful of listings per locality. It also adds a new "
              "scoring term, which changes ranking semantics.",
              "- **C** keeps the engine authoritative and makes the evidence and its sample size visible. It is the "
              "only option the current sample size supports. Revisit A or B only with a much larger listing sample "
              "(for example, at least 5 listings of the requested BHK in most candidate localities).", ""]
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(settings.DATABASE_URL) as conn:
        host = conn.info.host
        if host not in ("localhost", "127.0.0.1", "::1"):
            raise SystemExit(f"Refusing to run against a non-local database ({host}).")
        conn.read_only = True
        rows = listing_rows(conn)
        (OUT / "E1_BUDGET_FIT_ANALYSIS.md").write_text(budget_report(conn, rows), encoding="utf-8")
        (OUT / "D2_BHK_OPTIONS_ANALYSIS.md").write_text(bhk_report(conn, rows), encoding="utf-8")
    print(f"wrote {OUT / 'E1_BUDGET_FIT_ANALYSIS.md'} and {OUT / 'D2_BHK_OPTIONS_ANALYSIS.md'}")


if __name__ == "__main__":
    main()
