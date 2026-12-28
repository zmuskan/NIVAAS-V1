"""amenity_profile: labels, facts, percentiles and highlights (no database)."""

from __future__ import annotations

import re

import pytest

from backend.app.rag.access import ACCESS_FEATURES
from backend.app.services.amenity_profile import (
    AMENITY_PRIORITIES,
    CATEGORIES,
    PROFILE_ORDER,
    AmenityIndex,
    distance_phrase,
)

FORBIDDEN = re.compile(r"\b(safe|safety|quiet|quieter|family[- ]friendly|student[- ]friendly|singles|couples?|"
                       r"nightlife|active lifestyle|well[- ]connected|hidden gem|vibrant|lively)\b", re.I)


def values(**kw):
    v = {f: None for f in ACCESS_FEATURES}
    v.update(kw)
    return v


RICH = values(restaurants_1km=120, restaurants_500m=40, parks_1km=20, parks_2km=60, nearest_park_m=90,
              supermarkets_1km=15, pharmacies_1km=9, nearest_metro_station_m=430, metro_stations_1km=1,
              bus_stops_500m=7, hospitals_2km=40, nearest_hospital_m=300, clinics_1km=12, nearest_pharmacy_m=100,
              schools_2km=50, colleges_2km=12, gyms_1km=5)
ZERO = values(restaurants_1km=0, restaurants_500m=0, parks_1km=0, parks_2km=3, nearest_park_m=1400,
              supermarkets_1km=0, pharmacies_1km=0, nearest_metro_station_m=6200, metro_stations_1km=0,
              bus_stops_500m=0, hospitals_2km=0, nearest_hospital_m=2500, clinics_1km=0, nearest_pharmacy_m=1800,
              schools_2km=2, colleges_2km=0, gyms_1km=0)


@pytest.fixture
def index():
    return AmenityIndex(values={"Rich": RICH, "Zero": ZERO, "Unmeasured": values()})


def test_unmeasured_is_never_zero(index):
    assert not index.measured("Unmeasured")
    assert index.labels("Unmeasured") == []
    assert index.highlights("Unmeasured") == []
    assert all(f["fact"] is None and not f["measured"] for f in index.facts("Unmeasured"))
    assert all(index.priority_fit(p, "Unmeasured") is None for p in AMENITY_PRIORITIES)


def test_measured_zero_is_stated_as_none_mapped(index):
    facts = {f["category"]: f["fact"] for f in index.facts("Zero")}
    assert facts["parks"].startswith("No parks mapped within 1 km")
    assert facts["bus"] == "No bus stops mapped within 500 m"
    assert facts["gyms"] == "No gyms mapped within 1 km"
    assert index.labels("Zero") == []
    # No highlight claims a zero as positive.
    assert all("No " not in h.fact for h in index.highlights("Zero"))


def test_label_thresholds_are_inclusive_boundaries():
    food = CATEGORIES["food"]
    assert food.earned(values(restaurants_1km=28)) and not food.earned(values(restaurants_1km=27))
    metro = CATEGORIES["metro"]
    assert metro.earned(values(nearest_metro_station_m=1000)) and not metro.earned(values(nearest_metro_station_m=1001))
    ess = CATEGORIES["essentials"]
    assert ess.earned(values(supermarkets_1km=9, pharmacies_1km=5))
    assert not ess.earned(values(supermarkets_1km=9, pharmacies_1km=None))


def test_percentile_is_midrank_and_inverted_for_distance(index):
    assert index.percentile("restaurants_1km", 120) == 75.0     # above 0, equal to itself
    assert index.percentile("restaurants_1km", 0) == 25.0
    assert index.percentile("nearest_metro_station_m", 430) == 75.0   # nearer is better
    assert index.priority_fit("essentials", "Rich") == 75.0


def test_profile_changes_order_not_facts(index):
    student = index.facts("Rich", "student")
    family = index.facts("Rich", "family")
    assert [f["category"] for f in student][0] == "education"
    assert {f["category"]: f["label"] for f in student} == {f["category"]: f["label"] for f in family}
    edu_student = next(f["fact"] for f in student if f["category"] == "education")
    edu_family = next(f["fact"] for f in family if f["category"] == "education")
    assert edu_student.startswith("12 colleges") and edu_family.startswith("50 schools")


def test_highlights_put_chosen_priorities_first(index):
    hs = index.highlights("Rich", "family", ["food"])
    assert hs[0].category == "food" and len(hs) == 3


def test_distance_phrase_rounds_without_false_precision():
    assert distance_phrase(438) == "about 450 m"
    assert distance_phrase(12) == "about 50 m"
    assert distance_phrase(2349) == "about 2.3 km"


def test_no_unsupported_claims_anywhere(index):
    texts = [c.label for c in CATEGORIES.values()] + [c.rule for c in CATEGORIES.values()]
    for name in index.values:
        for life in PROFILE_ORDER:
            texts += [f["fact"] or "" for f in index.facts(name, life)]
            texts += [h.fact for h in index.highlights(name, life)]
    hits = [t for t in texts if FORBIDDEN.search(t)]
    assert hits == []
    assert all("mapped" in c.rule or "metro" in c.rule for c in CATEGORIES.values())
