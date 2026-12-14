"""Locality anchor matching rules (pure functions, no network)."""

from elt.sources.anchors.matching import (
    Decision,
    check_qualifier,
    check_spelling_ward,
    choose_anchor,
    name_match,
    qualifier,
    search_variants,
)


def cand(name, lat=12.93, lon=77.62, cls="place", typ="suburb", osm_id=1, bbox=None, geojson=None):
    c = {"osm_type": "relation", "osm_id": osm_id, "lat": str(lat), "lon": str(lon), "name": name,
         "category": cls, "type": typ}
    if bbox:
        c["boundingbox"] = bbox
    if geojson:
        c["geojson"] = geojson
    return c


def test_name_match_levels():
    assert name_match("Btm 1St Stage", "BTM 1st Stage") == "exact"
    assert name_match("Basaveswarnagar", "Basaveshwaranagar") == "spelling"
    assert name_match("Hebbal", "Hebbal Kempapura") == "contains"
    assert name_match("Koramangala", "Indiranagar") is None


def test_search_variants_strip_qualifiers():
    variants = [q for q, _ in search_variants("Chikkagubbi On Hennur Main Road")]
    assert variants[0] == "Chikkagubbi On Hennur Main Road" and "Chikkagubbi" in variants
    assert qualifier("Chikkagubbi On Hennur Main Road") == ("on", "Hennur Main Road")
    assert qualifier("Koramangala") is None


def test_exact_place_is_high_and_outside_envelope_rejected():
    d = choose_anchor("Koramangala", [("Koramangala", "full", [cand("Koramangala")])])
    assert d.status == "resolved" and d.confidence == "high"
    far = choose_anchor("Koramangala", [("Koramangala", "full", [cand("Koramangala", lat=19.0, lon=72.8)])])
    assert far.status == "unresolved"


def test_contains_match_is_low_confidence():
    d = choose_anchor("Hebbal", [("Hebbal", "full", [cand("Hebbal Kempapura")])])
    assert d.confidence == "low"


def test_street_only_stands_in_for_road_names():
    street = dict(cls="highway", typ="residential", bbox=["12.930", "12.931", "77.620", "77.621"])
    road = choose_anchor("Lavelle Road", [("Lavelle Road", "full", [cand("Lavelle Road", **street)])])
    assert road.confidence == "medium"
    hood = choose_anchor("Sanjay Nagar", [("Sanjay Nagar", "full", [cand("Sanjay Nagar", **street)])])
    assert hood.confidence == "low"


def test_long_road_is_a_corridor():
    long_road = dict(cls="highway", typ="primary", bbox=["12.90", "12.95", "77.60", "77.70"])
    d = choose_anchor("Outer Ring Road", [("Outer Ring Road", "full", [cand("Outer Ring Road", **long_road)])])
    assert d.status == "corridor"


def test_ward_agreement_and_conflict():
    c = cand("Jayanagar", osm_id=9)
    agree = choose_anchor("Jayanagar", [("Jayanagar", "qualifier_removed", [c])], {"relation/9": 400.0})
    assert agree.evidence["ward_check"] == "agrees" and agree.confidence == "high"
    conflict = choose_anchor("Jayanagar", [("Jayanagar", "full", [c])], {"relation/9": 9000.0})
    assert conflict.status == "ambiguous"


def test_spelling_variant_ward_only_vetoes():
    d = choose_anchor("Sanjay Nagar", [("Sanjay Nagar", "full", [cand("Sanjay Nagar")])])
    conf = d.confidence
    assert check_spelling_ward(d, 300.0).confidence == conf  # never upgrades
    d2 = choose_anchor("Sanjay Nagar", [("Sanjay Nagar", "full", [cand("Sanjay Nagar")])])
    assert check_spelling_ward(d2, 14000.0).status == "ambiguous"


def test_qualifier_must_be_near_reference():
    def decide():
        return choose_anchor("Avalahalli Off Sarjapur Road",
                             [("Avalahalli", "qualifier_removed", [cand("Avalahalli", lat=12.946, lon=77.541)])])
    line = {"type": "LineString", "coordinates": [[77.70, 12.90], [77.72, 12.88]]}
    far = check_qualifier(decide(), "Avalahalli Off Sarjapur Road",
                          [cand("Sarjapur Road", lat=12.90, lon=77.70, cls="highway", typ="primary", geojson=line)])
    assert far.status == "ambiguous" and far.evidence["qualifier"]["check"] == "conflicts"
    near_line = {"type": "LineString", "coordinates": [[77.545, 12.946], [77.60, 12.90]]}
    near = check_qualifier(decide(), "Avalahalli Off Sarjapur Road",
                           [cand("Sarjapur Road", cls="highway", typ="primary", geojson=near_line)])
    assert near.status == "resolved" and near.evidence["qualifier"]["check"] == "agrees"
    missing = check_qualifier(decide(), "Avalahalli Off Sarjapur Road", [])
    assert missing.confidence == "low"


def test_ranges_are_corridors():
    d = choose_anchor("Sarjapur Road Till Wipro", [("Sarjapur Road", "qualifier_removed", [cand("Sarjapur Road")])])
    assert check_qualifier(d, "Sarjapur Road Till Wipro", []).status == "corridor"
    assert isinstance(d, Decision)
