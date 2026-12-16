"""Workplace landmark -> existing work-area group (services/landmarks.py).

Phrasings are written for these tests, not taken from eval/datasets/holdout_v2.jsonl.
"""

import pytest

from backend.app.rag.gazetteer import Gazetteer, normalize
from backend.app.rag.nlu import QueryParser
from backend.app.services import landmarks
from backend.app.services.landmarks import LANDMARKS, active_landmarks, find_landmark
from backend.app.services.recommendation_service import WORK_CLUSTERS, resolve_work_cluster


@pytest.fixture(scope="module")
def parser():
    scored = [("1", "Hsr Layout", None, 28), ("2", "Koramangala", None, 5), ("5", "Whitefield", None, 7),
              ("10", "Hebbal", None, 6), ("11", "Mahadevapura", None, 20), ("12", "Hbr Layout", None, 9),
              ("13", "Electronic City Phase 1", None, 8)]
    return QueryParser(Gazetteer(scored, []), WORK_CLUSTERS)


ACTIVE = [(a, lm.cluster) for lm in LANDMARKS if lm.active for a in lm.aliases]
INACTIVE = [a for lm in LANDMARKS if not lm.active for a in lm.aliases]


def test_only_multi_stop_evidence_is_active():
    for lm in LANDMARKS:
        assert lm.cluster in WORK_CLUSTERS
        assert lm.active == (lm.stops >= 2), lm.canonical


@pytest.mark.parametrize("alias, cluster", ACTIVE)
def test_every_active_alias_resolves_to_its_cluster(alias, cluster):
    assert resolve_work_cluster(alias) == cluster
    assert resolve_work_cluster(alias.title()) == cluster


@pytest.mark.parametrize("alias", INACTIVE)
def test_single_stop_entries_are_inactive(alias):
    assert resolve_work_cluster(alias) is None


@pytest.mark.parametrize("bare", ["wipro", "bagmane", "infosys", "embassy", "prestige", "tech park", "ecospace",
                                  "bagmane tech park", "wipro mori gate"])
def test_ambiguous_or_unmapped_names_resolve_to_nothing(bare):
    assert resolve_work_cluster(bare) is None


def test_switch_off_is_reversible(monkeypatch):
    monkeypatch.setattr(landmarks, "LANDMARKS_ENABLED", False)
    assert active_landmarks() == ()
    assert resolve_work_cluster("manyata tech park") is None
    assert resolve_work_cluster("hebbal") == "hebbal"  # clusters are unaffected


def test_itpl_alone_is_still_the_existing_cluster_member(parser):
    assert parser.parse("my office is in ITPL, where should a couple live").work_area == "whitefield"


def test_cluster_names_still_resolve_directly():
    assert resolve_work_cluster("Hebbal") == "hebbal"
    assert resolve_work_cluster("Itpl") == "whitefield"


def test_no_alias_shadows_a_locality_or_cluster_name(parser):
    names = {normalize(n) for ms in WORK_CLUSTERS.values() for n in ms} | {k.replace("_", " ") for k in WORK_CLUSTERS}
    for lm in LANDMARKS:
        for alias in lm.aliases:
            if alias == "itpl":  # already a member of the whitefield cluster; same cluster
                continue
            assert alias not in names
            # No locality name is the whole alias (a locality inside it, e.g. "electronic city", is fine).
            assert not [m for m in parser.gazetteer.find(alias).scored if m.surface == alias], alias


@pytest.mark.parametrize("text, canonical, cluster", [
    ("I work at Manyata Tech Park, suggest places under 25k", "Manyata Tech Park", "hebbal"),
    ("my office is in International Tech Park, where should a couple live", "ITPL", "whitefield"),
    ("recommend localities near Embassy Golf Links for a family", "Embassy Golf Links", "koramangala"),
    ("I work at Wipro Electronic City, any suggestions under 20k", "Wipro Electronic City", "electronic_city"),
])
def test_parser_maps_a_landmark_to_its_group(parser, text, canonical, cluster):
    pq = parser.parse(text)
    assert pq.work_area == canonical
    assert resolve_work_cluster(pq.work_area) == cluster
    assert not [u for u in pq.unresolved if u[0] == "work area"]
    assert pq.intent == "recommendation"


@pytest.mark.parametrize("text, phrase", [
    ("I work at Bagmane Tech Park, suggest places under 30k", "bagmane tech park"),
    ("I work at Prestige Technostar, suggest areas under 30k", "prestige technostar"),
    ("my office is at Wipro, where should I live", "wipro"),
])
def test_unmapped_workplaces_stay_not_applied(parser, text, phrase):
    pq = parser.parse(text)
    assert pq.work_area is None
    assert ("work area", phrase) in pq.unresolved


def test_exact_locality_wins_over_a_landmark(parser):
    pq = parser.parse("I work in Hebbal, suggest places under 30k")
    assert pq.work_area == "hebbal"


def test_tech_park_is_not_a_parks_question(parser):
    pq = parser.parse("I work at Manyata Tech Park, suggest places under 25k")
    assert "parks" not in pq.attributes


def test_landmark_survives_client_state(parser):
    from backend.app.rag.nlu import Turn

    trusted = parser.trusted_state(Turn(work_area="Manyata Tech Park"))
    assert resolve_work_cluster(trusted.work_area) == "hebbal"


def test_find_landmark_prefers_longest_alias():
    assert find_landmark("manyata tech park under 25k", prefix=True).canonical == "Manyata Tech Park"
