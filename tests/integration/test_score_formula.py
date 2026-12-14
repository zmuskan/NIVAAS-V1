"""The stored scores follow the generators that the README and the UI describe.

README: final_score = 0.30 rent + 0.20 inventory + 0.20 density + 0.15 student + 0.15 family,
with student = 0.7 rent + 0.3 inventory and family = inventory, which expands to
0.405 rent + 0.395 inventory + 0.20 density. If a generator changes, this test fails
and the explanations must be updated with it.
"""

from __future__ import annotations

import pytest

psycopg = pytest.importorskip("psycopg")

NAMES = ("rent_score", "inventory_score", "density_score", "student_score", "family_score",
         "final_score", "overall_score")


@pytest.fixture(scope="module")
def scores():
    from backend.app.config import settings

    try:
        conn = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    with conn:
        rows = conn.execute(
            "SELECT jsonb_object_agg(feature_name, feature_value) FROM feature_store.locality_feature "
            "WHERE feature_name = ANY(%s) GROUP BY locality_id", (list(NAMES),)).fetchall()
    out = [r[0] for r in rows if "final_score" in r[0]]
    if not out:
        pytest.skip("no scored localities")
    return out


def test_family_score_is_a_copy_of_inventory(scores):
    assert all(s["family_score"] == s["inventory_score"] for s in scores)


def test_student_score_is_rent_and_inventory(scores):
    for s in scores:
        assert s["student_score"] == pytest.approx(0.7 * s["rent_score"] + 0.3 * s["inventory_score"], abs=0.01)


def test_final_score_matches_the_documented_expansion(scores):
    for s in scores:
        nominal = (0.30 * s["rent_score"] + 0.20 * s["inventory_score"] + 0.20 * s["density_score"]
                   + 0.15 * s["student_score"] + 0.15 * s["family_score"])
        expanded = 0.405 * s["rent_score"] + 0.395 * s["inventory_score"] + 0.20 * s["density_score"]
        assert s["final_score"] == pytest.approx(nominal, abs=0.01)
        assert s["final_score"] == pytest.approx(expanded, abs=0.01)


def test_legacy_overall_score_formula(scores):
    for s in scores:
        expected = 0.40 * s["family_score"] + 0.40 * s["inventory_score"] + 0.20 * s["density_score"]
        assert s["overall_score"] == pytest.approx(expected, abs=0.01)
