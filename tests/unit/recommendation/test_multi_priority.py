"""Two-priority requests and destinations in the engine (no database)."""

from __future__ import annotations

import pytest

from backend.app.rag.access import ACCESS_FEATURES
from backend.app.services.amenity_profile import AmenityIndex
from backend.app.services.anchors import Anchor
from backend.app.services.places import Destination
from backend.app.services.recommendation_service import COMMUTE_BONUS, RecommendationService, match_label
from tests.unit.recommendation.test_engine import FakeRepo, row
from tests.unit.test_amenity_profile import FORBIDDEN


def amen(**kw):
    v = {f: None for f in ACCESS_FEATURES}
    v.update(kw)
    return v


ROWS = [row("Alpha", avg=18000, rent_score=90, final_score=60), row("Beta", avg=22000, rent_score=70, final_score=70),
        row("Gamma", avg=24000, rent_score=50, final_score=80), row("Kadugodi", avg=20000, final_score=55),
        row("Delta", avg=21000, final_score=65)]
INDEX = AmenityIndex(values={
    "Alpha": amen(restaurants_1km=10, parks_1km=30, supermarkets_1km=3, pharmacies_1km=1),
    "Beta": amen(restaurants_1km=200, parks_1km=5, supermarkets_1km=20, pharmacies_1km=10),
    "Gamma": amen(restaurants_1km=60, parks_1km=15, supermarkets_1km=8, pharmacies_1km=4),
    "Kadugodi": amen(), "Delta": amen(),
})


def run(priorities=None, priority="", destination=None, anchors=None, lifestyle="professional", amenities=INDEX):
    svc = RecommendationService(FakeRepo(ROWS))
    return svc.recommend(0, 30000, "", priority, lifestyle, None, 10, priorities=priorities,
                         destination=destination, amenities=amenities, anchors=anchors)


def scores(res):
    return [(i.locality, i.final_score) for i in res.items]


def prio(item):
    return next(c for c in item.score_components if c.key == "priority")


def test_single_affordable_is_the_legacy_engine():
    assert scores(run(["affordable"])) == scores(run(priority="affordable"))


def test_legacy_request_unchanged_by_presentation_inputs():
    with_index = run(priority="choices")
    without = RecommendationService(FakeRepo(ROWS)).recommend(0, 30000, "", "choices", "professional", None, 10)
    assert scores(with_index) == scores(without)
    assert with_index.not_considered == without.not_considered


def test_commute_only_and_no_priority_are_neutral():
    for p in (["commute"], []):
        assert all(prio(i).input == 50 for i in run(p).items)


def test_commute_plus_amenity_uses_the_amenity_alone():
    assert scores(run(["commute", "food"])) == scores(run(["food"]))


def test_two_amenities_average_and_unmeasured_is_neutral():
    res = {i.locality: i for i in run(["food", "parks"]).items}
    beta = res["Beta"]
    assert prio(beta).input == pytest.approx((INDEX.priority_fit("food", "Beta") + INDEX.priority_fit("parks", "Beta")) / 2,
                                             abs=0.01)
    assert prio(res["Kadugodi"]).input == 50 and prio(res["Delta"]).input == 50
    assert res["Kadugodi"].priority_fits == {"food": None, "parks": None}
    assert "not yet mapped" in res["Kadugodi"].explanation


def test_affordable_plus_amenity_is_the_mean():
    res = {i.locality: i for i in run(["affordable", "essentials"]).items}
    a = res["Alpha"]
    assert prio(a).input == pytest.approx((90 + INDEX.priority_fit("essentials", "Alpha")) / 2, abs=0.01)


def test_group_match_destination_applies_the_existing_bonus_only_to_members():
    dest = Destination("ITPL", "group_match", "lm:itpl", "ITPL", "Workplace", "landmark", cluster="whitefield")
    res = {i.locality: i for i in run(["commute"], destination=dest).items}
    assert res["Kadugodi"].commute_bonus == COMMUTE_BONUS
    assert all(i.commute_bonus == 0 for n, i in res.items() if n != "Kadugodi")
    assert "work-area group" in res["Kadugodi"].explanation


def test_geocoded_destination_reports_distance_but_never_scores_it():
    dest = Destination("Christ University", "geocoded", "osm:way/1", "Christ University", "College", "OSM",
                       12.9337, 77.6051)
    anchors = {"Alpha": Anchor("a", "Alpha", 12.95, 77.62, "high", "OSM", "Alpha", None, "database")}
    with_dest = run(["commute", "food"], destination=dest, anchors=anchors)
    assert scores(with_dest) == scores(run(["commute", "food"]))
    alpha = next(i for i in with_dest.items if i.locality == "Alpha")
    assert alpha.distance_km == pytest.approx(2.5, abs=0.2) and "straight line" in alpha.explanation
    assert all(i.distance_km is None for i in with_dest.items if i.locality != "Alpha")
    assert with_dest.destination["state"] == "geocoded"


def test_unresolved_destination_gives_no_bonus():
    dest = Destination("somewhere odd", "unresolved", note="could not locate")
    res = run(["commute"], destination=dest)
    assert all(i.commute_bonus == 0 for i in res.items) and res.work_area_group is None


def test_match_labels_and_wording():
    assert (match_label(85), match_label(84.99), match_label(70), match_label(10)) == \
           ("Strong match", "Good match", "Good match", "Worth a look")
    for p in (["food", "parks"], ["affordable", "essentials"], ["commute"], []):
        for life in ("student", "family", "couple", "professional", ""):
            for i in run(p, lifestyle=life).items:
                assert i.match_label and i.explanation and not FORBIDDEN.search(i.explanation)
                assert "listing" not in i.explanation.lower()
