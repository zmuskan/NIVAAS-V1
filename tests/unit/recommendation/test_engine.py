"""Recommendation engine tests (no database: candidates come from a fake repository)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from backend.app.services.recommendation_service import (
    COMMUTE_BONUS,
    WEIGHTS,
    RecommendationService,
    budget_fit,
    resolve_work_cluster,
)

GOLDEN = json.loads((Path(__file__).parents[2] / "fixtures" / "engine_golden.json").read_text())


class FakeRepo:
    def __init__(self, rows):
        self.rows = rows

    def fetch_candidates(self, lo, hi):
        return [r for r in self.rows if lo <= r["avg_rent"] <= hi]


def row(name, avg=20000, listings=10, **scores):
    base = {"final_score": 50, "student_score": 50, "family_score": 50, "inventory_score": 50,
            "density_score": 50, "rent_score": 50}
    base.update(scores)
    return {"locality": name, "min_rent": avg * 0.8, "avg_rent": avg, "max_rent": avg * 1.2,
            "listing_count": listings, **base}


def run(rows, lo=0, hi=100000, work="", priority="", lifestyle="", limit=10):
    return RecommendationService(FakeRepo(rows)).recommend(lo, hi, work, priority, lifestyle, None, limit)


def test_matches_original_engine_arithmetic():
    """Same localities, scores, bonuses and highlights as the engine at commit b65e471.

    tests/fixtures/engine_golden.json holds that engine's output for 750 input
    combinations over 46 synthetic localities (5% of score values missing).
    """
    for case in GOLDEN["cases"]:
        lo, hi, work, prio, life = case["input"]
        out = run(GOLDEN["rows"], lo, hi, work, prio, life, limit=50)
        got = sorted([i.locality, i.final_score, i.commute_bonus, i.similarity_score, i.affordability_score,
                      i.highlights] for i in out.items)
        assert got == case["expected"], case["input"]
        scores = [i.final_score for i in out.items]
        assert scores == sorted(scores, reverse=True), case["input"]


def test_identical_input_gives_identical_output():
    rows = [row(f"L{i}", avg=10000 + i * 900, listings=5 + i, final_score=i * 3) for i in range(20)]
    assert run(rows, lifestyle="student").model_dump() == run(rows, lifestyle="student").model_dump()


def test_ties_are_broken_deterministically_regardless_of_row_order():
    rows = [row(n, listings=40, final_score=100, inventory_score=100, rent_score=100, student_score=100)
            for n in ("Kadugodi", "Whitefield", "Mahadevapura", "Brookefield")]
    orders = set()
    for seed in range(10):
        shuffled = rows[:]
        random.Random(seed).shuffle(shuffled)
        orders.add(tuple(i.locality for i in run(shuffled, work="whitefield", lifestyle="student").items))
    assert len(orders) == 1
    out = run(rows, work="whitefield", lifestyle="student").items
    assert all(i.final_score == 100 for i in out)
    assert [i.rank for i in out] == [1, 2, 3, 4]


def test_capped_ties_are_ordered_by_uncapped_score():
    weaker = row("Koramangala", listings=40, final_score=60, inventory_score=100)
    stronger = row("Hsr Layout", listings=40, final_score=100, inventory_score=100)
    out = run([weaker, stronger], work="koramangala")
    assert [i.final_score for i in out.items] == [100, 100]
    assert out.items[0].locality == "Hsr Layout"  # higher uncapped score wins the tie


@pytest.mark.parametrize("work,cluster", [
    ("whitefield", "whitefield"), ("Whitefield", "whitefield"), ("electronic_city", "electronic_city"),
    ("Electronics City", "electronic_city"), ("hsr layout", "koramangala"), ("Btm Layout", "koramangala"),
    ("Jayanagar", None), ("", None), ("remote", None),
])
def test_work_area_resolves_by_cluster_key_or_member_name(work, cluster):
    assert resolve_work_cluster(work) == cluster


def test_work_area_bonus_applies_to_group_members_only():
    out = run([row("Hsr Layout"), row("Jayanagar")], work="Koramangala")
    bonus = {i.locality: i.commute_bonus for i in out.items}
    assert bonus == {"Hsr Layout": COMMUTE_BONUS, "Jayanagar": 0}
    assert out.work_area_group == "Koramangala / HSR / BTM"


def test_small_inventory_is_skipped_below_the_budget_threshold():
    rows = [row("Thin", listings=4), row("Deep", listings=12)]
    assert [i.locality for i in run(rows, hi=59999).items] == ["Deep"]
    assert {i.locality for i in run(rows, hi=60000).items} == {"Thin", "Deep"}


def test_missing_features_count_as_zero_and_are_reported():
    out = run([row("Sparse", final_score=None, rent_score=None)], priority="affordable").items[0]
    parts = {c.key: c for c in out.score_components}
    assert parts["platform"].input == 0 and parts["priority"].input == 0


def test_score_components_add_up_to_the_uncapped_score():
    for item in run([row(f"L{i}", final_score=i * 9, density_score=100 - i * 7) for i in range(10)],
                    lifestyle="couple", priority="quiet").items:
        assert sum(c.points for c in item.score_components) == pytest.approx(item.uncapped_score, abs=0.05)
        assert item.final_score == pytest.approx(min(item.uncapped_score, 100), abs=0.02)


def test_weights_are_the_documented_ones():
    assert WEIGHTS == {"platform": 0.25, "lifestyle": 0.20, "priority": 0.25, "budget": 0.20, "inventory": 0.10}


def test_budget_fit():
    assert budget_fit(20000, 15000, 25000) == 100
    assert budget_fit(10000, 15000, 25000) == pytest.approx(100 - (5000 / 15000) * 40)
    assert budget_fit(1000, 15000, 25000) == pytest.approx(100 - (14000 / 15000) * 40)
    assert budget_fit(0, 15000, 25000) == 60  # floor below the range
    assert budget_fit(50000, 15000, 25000) == 0


def test_empty_result():
    out = run([row("Costly", avg=90000)], lo=0, hi=15000)
    assert out.items == [] and out.total == 0 and out.candidates == 0


def test_accessibility_columns_do_not_influence_ranking():
    plain = [row("A", final_score=70), row("B", final_score=60)]
    noisy = [dict(plain[0], nearest_metro_station_m=9000, hospitals_2km=0),
             dict(plain[1], nearest_metro_station_m=100, hospitals_2km=90)]
    assert run(plain).model_dump() == run(noisy).model_dump()


def test_explanation_lists_what_is_not_considered():
    out = run([row("A")])
    assert any("Metro" in x for x in out.not_considered)
