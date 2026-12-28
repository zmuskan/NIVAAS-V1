from backend.app.rag.evidence import EvidenceSet
from backend.app.rag.gazetteer import Gazetteer
from backend.app.rag.validation import split_sentences, validate_answer


def evidence():
    ev = EvidenceSet()
    ev.add("feature", "rent", "Hsr Layout", "avg_rent", "average asking rent", 25375.0, "₹25,375/month", "fs")
    ev.add("feature", "rent", "Koramangala", "avg_rent", "average asking rent", 39867.4, "₹39,867/month", "fs")
    ev.add("derived", "rent", None, "rent_gap", "average rent comparison", 14492.4,
           "Hsr Layout is cheaper on average by ₹14,492/month", "computed",
           relation=("rent", "Hsr Layout", "Koramangala"))
    return ev


GAZ = Gazetteer([("1", "Hsr Layout", None, 28), ("2", "Koramangala", None, 5), ("3", "Whitefield", None, 7)])


def test_grounded_answer_passes():
    ans = "Hsr Layout averages ₹25,375/month [E1] versus ₹39,867/month in Koramangala [E2]. Hsr Layout is cheaper [E3]."
    assert validate_answer(ans, evidence(), gazetteer=GAZ).passed


def test_invented_number_fails():
    res = validate_answer("Hsr Layout averages ₹22,000/month [E1].", evidence(), gazetteer=GAZ)
    assert not res.passed and res.unsupported_numbers == ["₹22,000"]


def test_rounding_within_tolerance_passes():
    assert validate_answer("Koramangala averages ₹39,867/month [E2].", evidence()).passed
    assert validate_answer("Koramangala averages about 39.9k a month [E2].", evidence()).passed


def test_unknown_citation_fails():
    res = validate_answer("Hsr Layout averages ₹25,375/month [E9].", evidence())
    assert "E9" in res.invalid_citations and not res.passed


def test_uncited_numeric_sentence_fails():
    res = validate_answer("Hsr Layout averages ₹25,375/month.", evidence())
    assert res.uncited_numeric_sentences == 1 and not res.passed


def test_miscited_number_fails():
    # Koramangala's number cited with Hsr Layout's evidence id
    res = validate_answer("Koramangala averages ₹39,867/month [E1].", evidence())
    assert res.miscited_numbers and not res.passed


def test_flipped_comparison_fails():
    res = validate_answer("Koramangala is cheaper than Hsr Layout [E3].", evidence())
    assert res.flipped_comparisons and not res.passed
    ok = validate_answer("Compared to Koramangala, Hsr Layout is cheaper [E3].", evidence())
    assert ok.passed


def test_hallucinated_locality_fails():
    res = validate_answer("Whitefield is also a good option [E1].", evidence(), gazetteer=GAZ)
    assert res.hallucinated_localities == ["Whitefield"] and not res.passed


def test_unavailable_must_be_acknowledged():
    ev = evidence()
    ev.add("unavailable", "unavailable", None, "unavailable:metro", "metro accessibility data", None,
           "NIVAAS has no locality-level metro accessibility data", "audit")
    assert not validate_answer("Hsr Layout has great metro access [E4].", ev).passed
    assert validate_answer("NIVAAS doesn't have metro accessibility data [E4].", ev).passed


def test_engine_order_must_be_preserved():
    ev = EvidenceSet()
    ev.add("engine", "engine", "Hsr Layout", "engine_rank", "engine rank #1", 1.0, "#1 Hsr Layout", "engine")
    ev.add("engine", "engine", "Koramangala", "engine_rank", "engine rank #2", 2.0, "#2 Koramangala", "engine")
    assert validate_answer("Top picks: Hsr Layout [E1], then Koramangala [E2].", ev, gazetteer=GAZ).passed
    assert not validate_answer("Top picks: Koramangala [E2], then Hsr Layout [E1].", ev, gazetteer=GAZ).passed


def test_sentence_split_keeps_initials_and_trailing_citations():
    parts = split_sentences("#5 J. P. Nagar: ₹13,714/month [E6]. Formula is 0.30 × rent. [K1] Next one.")
    assert parts[0].startswith("#5 J. P. Nagar")
    assert parts[1].endswith("[K1]")


def test_list_enumerators_are_not_numbers():
    ans = "Cheapest:\n4. Hsr Layout: ₹25,375/month [E1]\n5. Koramangala: ₹39,867/month [E2]"
    assert validate_answer(ans, evidence()).passed


def test_numbers_from_the_question_need_no_citation():
    q = "Is Koramangala within a 30k budget?"
    assert validate_answer("Koramangala is not within a 30k budget; it averages ₹39,867/month [E2].", evidence(), q).passed
    # ...but an invented number is still rejected
    assert not validate_answer("Koramangala is not within a 31k budget [E2].", evidence(), q).passed


# --- Phase 2 audit: drafts that the Phase 1 validator wrongly accepted -------

def test_answer_without_any_citation_fails():
    res = validate_answer("Hsr Layout is a popular area.", evidence(), gazetteer=GAZ)
    assert "no citations" in res.issues


def test_unsupported_topic_claim_fails_but_acknowledgement_passes():
    res = validate_answer("Hsr Layout is very safe and clean [E1].", evidence(), gazetteer=GAZ)
    assert set(res.unsupported_topics) == {"safety", "cleanliness"} and not res.passed
    res = validate_answer("Koramangala has excellent metro connectivity [E2].", evidence(), gazetteer=GAZ)
    assert res.unsupported_topics == ["metro"]
    ok = validate_answer("Hsr Layout averages ₹25,375/month [E1]. NIVAAS does not have safety data.",
                         evidence(), gazetteer=GAZ)
    assert ok.passed


def test_topic_claim_passes_when_evidence_covers_topic_and_is_cited():
    ev = evidence()
    ev.add("feature", "access", "Hsr Layout", "nearest_metro_distance_m", "nearest metro station",
           850.0, "850 m", "osm", topic="metro")
    ok = validate_answer("The nearest metro station is 850 m from Hsr Layout [E4].", ev, gazetteer=GAZ)
    assert ok.passed, ok.issues
    uncited = validate_answer("Hsr Layout has good metro access. Rent is ₹25,375/month [E1].", ev, gazetteer=GAZ)
    assert uncited.unsupported_topics == ["metro"]


def test_quantities_in_words_fail():
    res = validate_answer("Hsr Layout rent is about twenty thousand rupees [E1].", evidence(), gazetteer=GAZ)
    assert res.word_quantities and not res.passed


def test_uncited_judgement_fails():
    res = validate_answer("Koramangala is clearly the better locality. Rent is ₹25,375/month in Hsr Layout [E1].",
                          evidence(), gazetteer=GAZ)
    assert res.uncited_judgements == 1 and not res.passed


def test_better_overall_contradicting_final_score_is_a_flip():
    ev = evidence()
    ev.add("derived", "score", None, "final_score_gap", "final score comparison", 1.2,
           "Hsr Layout scores 1.2 points higher", "computed", relation=("score", "Hsr Layout", "Koramangala"))
    res = validate_answer("Koramangala is the better overall pick [E4].", ev, gazetteer=GAZ)
    assert res.flipped_comparisons


def test_top_pick_must_match_engine():
    ev = EvidenceSet()
    ev.add("engine", "engine", "Whitefield", "engine_rank", "engine rank", 1, "#1", "engine")
    ev.add("engine", "engine", "Hsr Layout", "engine_rank", "engine rank", 2, "#2", "engine")
    bad = validate_answer("The best choice is Hsr Layout [E2], followed by Whitefield [E1].", ev, gazetteer=GAZ)
    assert bad.top_pick_conflicts == ["Hsr Layout"]
    good = validate_answer("The engine's top choice is Whitefield [E1], then Hsr Layout [E2].", ev, gazetteer=GAZ)
    assert good.passed, good.issues


def test_flipped_accessibility_comparison_rejected():
    from backend.app.rag.access import add_comparison

    ev = EvidenceSet()
    rows_a = {"nearest_metro_station_m": {"feature_value": 1327.8}, "hospitals_2km": {"feature_value": 38}}
    rows_b = {"nearest_metro_station_m": {"feature_value": 2153.2}, "hospitals_2km": {"feature_value": 36}}
    add_comparison(ev, "Hsr Layout", "Koramangala", rows_a, rows_b, ["nearest_metro_station_m", "hospitals_2km"])
    metro, hosp = ev.items
    ok = validate_answer(f"Hsr Layout is closer to a metro station (1.3 km vs 2.2 km) [{metro.id}].", ev)
    assert ok.passed, ok.issues
    flipped = validate_answer(f"Koramangala is closer to a metro station (2.2 km vs 1.3 km) [{metro.id}].", ev)
    assert flipped.flipped_comparisons
    flipped = validate_answer(f"Koramangala has more hospitals than Hsr Layout (36 vs 38) [{hosp.id}].", ev)
    assert flipped.flipped_comparisons


def test_grouped_citations_and_list_lead_in():
    from backend.app.rag.validation import normalize_citations

    assert normalize_citations("x [E2, E3; K1] y") == "x [E2][E3][K1] y"
    ev = EvidenceSet()
    ev.add("constraint", "metro", None, "ranking:nearest_metro_station_m", "ranking definition", None,
           "ordered by nearest metro station", "osm", topic="metro")
    ev.add("feature", "metro", "Jayanagar", "nearest_metro_station_m", "nearest metro station (rank #1)",
           249.0, "#1 Jayanagar: 249 m", "osm", topic="metro")
    ok = validate_answer("The localities with the closest metro station (straight-line) are:\n"
                         "1. Jayanagar: 249 m [E2]", ev)
    assert ok.passed, ok.issues
    grouped = validate_answer("Jayanagar is 249 m in a straight line from a metro station [E1, E2].", ev)
    assert grouped.passed, grouped.issues
    # a lead-in alone, with nothing cited on that topic, is still rejected
    bare = validate_answer("Localities with great metro access are:\n1. Jayanagar", ev)
    assert not bare.passed


def test_engine_order_check_handles_names_inside_longer_names():
    ev = EvidenceSet()
    for i, name in enumerate(["Mahadevapura", "Whitefield Hope Farm Junction", "Whitefield"], start=1):
        ev.add("engine", "engine", name, "engine_rank", f"engine rank #{i}", float(i), f"#{i} {name}", "engine")
    ok = validate_answer("#1 Mahadevapura [E1]\n#2 Whitefield Hope Farm Junction [E2]\n#3 Whitefield [E3]", ev,
                         gazetteer=GAZ)
    assert "engine ranking order changed" not in ok.issues
    bad = validate_answer("#1 Whitefield [E3]\n#2 Mahadevapura [E1]\n#3 Whitefield Hope Farm Junction [E2]", ev,
                          gazetteer=GAZ)
    assert "engine ranking order changed" in bad.issues


def _note_evidence():
    ev = EvidenceSet()
    ev.add("knowledge", "methodology", None, "data_coverage#defs",
           "Accessibility feature definitions (data_coverage#defs)", None,
           "metro_stations_1km (metro); bus_stops_500m; parks_1km (parks); gyms_1km.", "knowledge/data_coverage.md")
    ev.add("knowledge", "methodology", None, "data_coverage#gaps", "Safety and walkability (data_coverage#gaps)",
           None, "Counts of parks or bus stops are not a measure of walkability or greenery.",
           "knowledge/data_coverage.md")
    return ev


def test_quoting_a_methodology_note_is_not_a_topic_claim():
    ans = ("Accessibility feature definitions: metro_stations_1km (metro); bus_stops_500m; parks_1km (parks); "
           "gyms_1km. Counts of parks or bus stops are not a measure of walkability or greenery. [K2]")
    res = validate_answer(ans, _note_evidence(), gazetteer=GAZ)
    assert res.passed, res.issues


def test_a_note_does_not_ground_claims_about_a_locality_or_unmeasured_topics():
    # names a locality: a methodology note holds no value for Koramangala
    named = validate_answer("Koramangala has good metro and park access [K1].", _note_evidence(), gazetteer=GAZ)
    assert "metro" in named.unsupported_topics and "parks" in named.unsupported_topics
    # cites the note but is not a quote of it: unmeasured topics are still unsupported
    loose = validate_answer("The city is walkable and well served by buses [K2].", _note_evidence(), gazetteer=GAZ)
    assert "walkability" in loose.unsupported_topics
    # without a gazetteer, no exemption is made
    assert not validate_answer("Metro access is defined by metro_stations_1km [K1].", _note_evidence()).passed


def _engine_evidence():
    ev = EvidenceSet()
    ev.add("constraint", "engine", None, "engine_inputs", "inputs", None,
           "priorities: affordable rent and food options nearby", "engine")
    ev.add("engine", "engine", "Hsr Layout", "engine_explanation", "why", None,
           "Rent fits your budget and food options are not yet mapped here", "engine")
    return ev


def test_quoting_the_users_own_search_is_not_an_amenity_claim():
    ev = _engine_evidence()
    quoted = "Your search: priorities: affordable rent and food options nearby [E1]."
    assert validate_answer(quoted, ev, gazetteer=GAZ).unsupported_topics == []
    # Citing the search does not license a claim of its own.
    claim = "Hsr Layout has great restaurants [E1]."
    assert validate_answer(claim, ev, gazetteer=GAZ).unsupported_topics == ["restaurants"]
    both = "Your search: priorities: affordable rent and food options nearby, and it has great parks [E1]."
    assert validate_answer(both, ev, gazetteer=GAZ).unsupported_topics == ["parks"]


def test_not_yet_mapped_acknowledges_missing_data():
    ev = _engine_evidence()
    ev.add("unavailable", "unavailable", "Hsr Layout", "unavailable:restaurants", "restaurants data", None,
           "Restaurants data is not available for Hsr Layout", "fs")
    res = validate_answer("Hsr Layout: Rent fits your budget and food options are not yet mapped here [E2].", ev,
                          gazetteer=GAZ)
    assert res.passed, res.issues
