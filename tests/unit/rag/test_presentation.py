"""NivBot presentation: concise, and never more than a reformatting of the validated answer."""

from __future__ import annotations

import re

from backend.app.rag.presentation import MAX_BULLETS, present

ANSWERS = [
    "Indira Nagar: average asking rent ₹22,200/month [E1]; median ₹22,000/month [E2]; lowest ₹7,000/month [E3]; "
    "highest ₹36,000/month [E4]; listings 15 [E5]; rent score 94.1/100 [E6].",
    "Hsr Layout vs Btm Layout:\n• Btm Layout is cheaper on average by ₹10,475/month [E17].\n"
    "• Hsr Layout has more listings (28 vs 10) [E18].\n• A [E1].\n• B [E2].\n• C [E3].\nFigures:\n"
    "Hsr Layout: average asking rent ₹25,375/month [E1]; median ₹21,000/month [E2].\n"
    "Accessibility figures count what OpenStreetMap has mapped [E20].",
    "Top matches from the NIVAAS recommendation engine [E1]:\n#1 Mahadevapura: match score 91.1 [E2]\n"
    "#2 Indira Nagar: match score 86.9 [E3]\nCoverage: 17 localities fit these inputs [E9].\n"
    "Why Mahadevapura is first: platform score 78.8 × 0.25 = 19.7; lifestyle fit 84.1 × 0.20 = 16.8 [E7].",
    "I don't have locality-level data on safety for Whitefield [E3]. This isn't in the NIVAAS dataset yet [K1].",
]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\s*\[(?:E|K)\d+\]", "", text)).lower()


def test_every_displayed_fragment_comes_from_the_answer():
    for answer in ANSWERS:
        p = present(answer)
        source = _norm(answer)
        parts = [p["summary"]] + p["bullets"] + ([p["note"]] if p["note"] else [])
        for part in parts:
            words = part["text"].rstrip(".").strip()
            assert _norm(words) in source, (words, answer)
            assert "[E" not in part["text"] and "[K" not in part["text"]


def test_concise_shape_and_citations_kept():
    p = present(ANSWERS[1])
    assert len(p["bullets"]) <= MAX_BULLETS and p["more"] > 0
    assert p["bullets"][0]["citations"] == ["E17"]
    assert p["note"]["text"].startswith("Accessibility figures")
    semicolon = present(ANSWERS[0])
    assert semicolon["summary"]["text"] == "Indira Nagar: average asking rent ₹22,200/month."
    assert len(semicolon["bullets"]) == MAX_BULLETS and ";" not in semicolon["summary"]["text"]


def test_breakdown_and_figures_go_to_evidence_not_text():
    p = present(ANSWERS[2])
    texts = " ".join(b["text"] for b in p["bullets"])
    assert "× 0.25" not in texts and p["note"]["text"].startswith("Coverage")


def test_age_of_the_rents_joins_the_note_and_never_takes_a_bullet():
    period = "Rents shown are historical asking rents from a dataset published in June 2021, not current market prices [E30]."
    for answer in ANSWERS[:3]:
        plain, dated = present(answer), present(f"{answer}\n{period}")
        assert dated["bullets"] == plain["bullets"] and dated["more"] == plain["more"]
        assert dated["note"]["text"].endswith("not current market prices.") and "E30" in dated["note"]["citations"]
        if plain["note"]:
            assert dated["note"]["text"].startswith(plain["note"]["text"])


def test_empty_answer():
    assert present("")["summary"]["text"] == "" and present("")["bullets"] == []
