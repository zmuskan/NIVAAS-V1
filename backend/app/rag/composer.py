"""Deterministic, evidence-only answer composer.

Used when no LLM is configured (LLM_PROVIDER=none), when the LLM times out or
errors, when a prompt-injection attempt is detected, and when an LLM answer
fails evidence validation.

Unlike the legacy NivBot, this has no canned per-question responses. It
renders whatever evidence the retrieval stage produced, cites every fact, and
says explicitly when data is missing. Every number it prints comes from an
evidence item's ``display`` string.
"""

from __future__ import annotations

import re

from backend.app.rag.access import ACCESS_FEATURES
from backend.app.rag.evidence import LOW_SAMPLE_LISTINGS, Evidence, EvidenceSet
from backend.app.rag.nlu import ParsedQuery
from backend.app.rag.presentation import RENT_PERIOD_LEAD

CAPABILITIES = (
    "I'm NivBot. I answer questions about Bengaluru rental localities using NIVAAS data: "
    "historical asking rents (average, median, range, per sq ft), listing availability, home mix, the platform's "
    "locality scores and rankings, and personalised recommendations from the NIVAAS engine "
    "(budget, lifestyle, priority, work area). I can compare localities and explain why one ranks "
    "above another. For localities with a verified map location I can also report accessibility "
    "from OpenStreetMap: nearest metro station, bus stops, hospitals, clinics and pharmacies, schools "
    "and colleges, restaurants, parks, grocery stores and gyms. I don't have data on safety, water, "
    "walkability, cleanliness or traffic, and I'll say so rather than guess."
)


def _c(e: Evidence | None) -> str:
    return f" [{e.id}]" if e else ""


def _val(ev: EvidenceSet, loc: str, field: str) -> str | None:
    e = ev.find(loc, field)
    return f"{e.display}{_c(e)}" if e else None


def _cite_each(text: str, eid: str, limit: int) -> str:
    """Attach the citation to every sentence taken from a knowledge chunk."""
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text) if x][:limit]
    return " ".join(f"{x.rstrip('.')}. [{eid}]" for x in sentences)


# A name the user meant as a place ("Atlantis Nagar") that the gazetteer did
# not recognise. Only used when nothing else in the question was understood.
_UNKNOWN_PLACE = re.compile(
    r"\b([a-z]+\s+(?:nagar|layout|halli|palya|pura|puram|colony|extension|cross|block))\b", re.IGNORECASE)
# A capitalised name in a place position ("Tell me about Atlantis"). Case-
# sensitive on purpose: "about rent" or "is the" never match.
_NAMED_PLACE = re.compile(r"\b(?:[Aa]bout|[Ii]n|[Nn]ear|[Ii]s|[Ll]ive in|[Cc]ompare)\s+([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?)\b")
# City-level names: a question about "Bengaluru" is not about an unknown locality.
_CITY_NAMES = {"bengaluru", "bangalore", "karnataka", "india"}
OFF_TOPIC_REPLY = (
    "I can only answer questions about Bengaluru rental localities from NIVAAS data. I don't have weather, "
    "news, sports or other general information. Try \"Compare HSR Layout and Koramangala\", \"Which localities "
    "have the lowest average rent?\" or \"Recommend family-friendly localities near Whitefield\".")
CITY_REPLY = (
    "NIVAAS covers rental localities inside Bengaluru rather than the city as a whole. Name a locality "
    "(for example \"Tell me about HSR Layout\"), or ask me to rank or recommend localities.")


def _sentences(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+", text) if x]


def _cite_matching(k: Evidence | None, starts: tuple[str, ...]) -> list[str]:
    """Sentences of a knowledge item that start with one of ``starts``, each cited."""
    if k is None:
        return []
    return [f"{x.rstrip('.')}. [{k.id}]" for x in _sentences(k.display)
            if x.startswith(starts) and x.rstrip().endswith((".", "!", "?"))]


# Sentences of the scoring notes that define each score (F5).
_NIVAAS_SCORE_SENTENCES = ("The website calls final_score the NIVAAS score", "Formula:",
                           "Accessibility features (metro")
_MATCH_SCORE_SENTENCES = ("Step 2,", "The resulting number is the match score", "It depends on your budget")


# A comparison or judgement with nothing to compare ("which is better?").
_NEEDS_SUBJECT = re.compile(r"\b(better|best|worse|which one|compare|cheaper|costlier|vs|versus)\b", re.IGNORECASE)


def _unavailable_sentence(ev: EvidenceSet, localities: list[str] | None = None) -> str:
    out: list[str] = []
    # Per-locality accessibility gaps carry their own reason (no verified
    # location, ...). One sentence per locality and reason, not per topic.
    grouped: dict[tuple[str, str], list[Evidence]] = {}
    for e in ev.of_kind("unavailable"):
        if e.locality is not None and ": " in e.display:
            grouped.setdefault((e.locality, e.display.split(": ", 1)[1]), []).append(e)
        elif e.locality is not None:
            out.append(f"{e.display}{_c(e)}.")
    for (loc, reason), items in grouped.items():
        topics = [e.label.replace(" data", "") for e in items]
        # Topics can contain "and" ("restaurants and cafes"), so 3+ use a serial comma.
        if len(topics) == 1:
            joined = topics[0]
        elif len(topics) == 2:
            joined = f"{topics[0]} or {topics[1]}"
        else:
            joined = ", ".join(topics[:-1]) + ", or " + topics[-1]
        out.append(f"{loc} has no data on {joined}: {reason}" + "".join(_c(e) for e in items) + ".")
    items = [e for e in ev.of_kind("unavailable") if e.locality is None]
    if items:
        attrs = [e.label.replace(" data", "") for e in items]
        joined = attrs[0] if len(attrs) == 1 else ", ".join(attrs[:-1]) + " or " + attrs[-1]
        why = next((k for k in ev.of_kind("knowledge") if k.field.startswith("data_coverage#")), None)
        reason = " This isn't in the NIVAAS dataset yet" + _c(why) + "." if why else ""
        cites = "".join(f" [{e.id}]" for e in items)
        about = f" for {' or '.join(localities)}" if localities else ""
        out.append(f"I don't have locality-level data on {joined}{about}, so I can't rank or compare on it"
                   f"{cites}.{reason}")
    return " ".join(out)


def _access_items(ev: EvidenceSet, loc: str | None = None) -> list[Evidence]:
    return [e for e in ev.of_kind("feature")
            if e.field in ACCESS_FEATURES and "rank #" not in e.label and (loc is None or e.locality == loc)]


# Profile fields whose values a comparison bullet already states.
_GAP_FIELDS = {"listing": ("listing_count",), "final_score": ("final_score", "final_rank")}


def _access_sentence(ev: EvidenceSet, loc: str, prefix: str | None = None,
                     skip: frozenset[str] = frozenset()) -> str:
    items = [e for e in _access_items(ev, loc) if e.field not in skip]
    if not items:
        return ""
    head = prefix if prefix is not None else f"{loc} accessibility: "
    return head + "; ".join(f"{e.label} {e.display}{_c(e)}" for e in items) + "."


def _access_caveat(ev: EvidenceSet) -> str:
    items = _access_items(ev) or [e for e in ev.of_kind("constraint") if e.field.startswith("ranking:")
                                  and e.field.split(":")[-1] in (*ACCESS_FEATURES, "combined")]
    if not items:
        return ""
    return ("Accessibility figures count what OpenStreetMap has mapped and measure straight-line distance from "
            f"each locality's reference point, so they can undercount and are not walking distances{_c(items[0])}.")


def _sample_warning(ev: EvidenceSet, localities: list[str]) -> str:
    small = []
    for loc in localities:
        e = ev.find(loc, "listing_count")
        if e and isinstance(e.value, (int, float)) and e.value < LOW_SAMPLE_LISTINGS:
            small.append(f"{loc} ({e.display} listing{'' if e.value == 1 else 's'}{_c(e)})")
    if not small:
        return ""
    return "Note: " + ", ".join(small) + f": fewer than {LOW_SAMPLE_LISTINGS} listings, so treat averages as indicative."


def _profile_sentence(ev: EvidenceSet, loc: str, fields: list[str]) -> str:
    parts = []
    labels = {
        "avg_rent": "average asking rent", "median_rent": "median", "min_rent": "lowest",
        "max_rent": "highest", "listing_count": "listings", "final_score": "final score",
        "final_rank": "city rank", "inventory_score": "inventory score",
        "density_score": "rental-activity (density) score", "median_rent_per_sqft": "median rent per sq ft",
        "typical_bhk": "most common size", "common_property_type": "most common type",
        "furnished_pct": "furnished", "semi_furnished_pct": "semi-furnished",
        "unfurnished_pct": "unfurnished", "rent_score": "rent score", "student_score": "student score",
        "family_score": "family score", "property_count": "listed properties",
        "median_area_sqft": "median size",
    }
    for f in fields:
        v = _val(ev, loc, f)
        if v:
            parts.append(f"{labels.get(f, f)} {v}")
    return f"{loc}: " + "; ".join(parts) + "." if parts else ""


def _strengths_weaknesses(ev: EvidenceSet, loc: str) -> str:
    strengths, weaknesses = [], []
    city_med = ev.find(None, "median_locality_avg_rent")
    rent = ev.find(loc, "avg_rent")
    rank = ev.find(loc, "final_rank")
    listings = ev.find(loc, "listing_count")
    total = ev.find(None, "localities_tracked")
    if rent and city_med and isinstance(rent.value, float):
        if rent.value <= city_med.value:
            strengths.append(f"average rent is at or below the median across tracked localities ({city_med.display}{_c(city_med)})")
        else:
            weaknesses.append(f"average rent is above the median across tracked localities ({city_med.display}{_c(city_med)})")
    if rank and total and isinstance(rank.value, int) and total.value:
        if rank.value <= total.value * 0.25:
            strengths.append(f"it is in the top quarter on NIVAAS's final score ({rank.display}{_c(rank)})")
        elif rank.value > total.value * 0.75:
            weaknesses.append(f"it is in the bottom quarter on NIVAAS's final score ({rank.display}{_c(rank)})")
    if listings and isinstance(listings.value, float):
        if listings.value >= 10:
            strengths.append(f"relatively many listings in the sample ({listings.display}{_c(listings)})")
        elif listings.value < LOW_SAMPLE_LISTINGS:
            weaknesses.append(f"few listings, so a small sample ({listings.display}{_c(listings)})")
    out = []
    if strengths:
        out.append("Strengths in the data: " + "; ".join(strengths) + ".")
    if weaknesses:
        out.append("Weaknesses in the data: " + "; ".join(weaknesses) + ".")
    return " ".join(out)


def _bhk_lines(ev: EvidenceSet, pq: ParsedQuery, ranking_note: bool) -> list[str]:
    """Listings of the requested BHK, as evidence. They never re-order a ranking."""
    rows = [e for e in ev.items if e.field == "bhk_listings"]
    if not rows:
        return []
    note = " (evidence only: BHK does not change the ranking)" if ranking_note else ""
    out = [f"{pq.bhk} BHK listings in the NIVAAS sample{note}{_c(rows[0])}:"]
    out.extend(f"• {e.locality}: {e.display}{_c(e)}" for e in rows)
    small = [e.locality for e in rows if e.note or e.value is None]
    if small:
        out.append(f"{', '.join(small)} {'has' if len(small) == 1 else 'have'} too few listings in the sample to "
                   f"say whether {pq.bhk} BHK homes are really available there.")
    out.append("These are historical listings in NIVAAS's sample, not homes on the market now.")
    return out


def _constraint_lines(ev: EvidenceSet) -> list[str]:
    """Constraints the user stated that were not applied, and localities left out on request."""
    out = [f"Not applied: {e.display}{_c(e)}." for e in ev.items if e.field.startswith("unresolved:")]
    excl = ev.find(None, "engine_exclusions")
    if excl:
        out.append(f"{excl.display[0].upper()}{excl.display[1:]}{_c(excl)}.")
    return out


def compose(pq: ParsedQuery, ev: EvidenceSet, fields_by_locality: dict[str, list[str]] | None = None,
            assumption: str | None = None) -> str:
    """The answer, closed by a cited line on the age of the rents whenever it quotes one."""
    text = _compose(pq, ev, fields_by_locality, assumption)
    period = ev.find(None, "rent_period")
    if period and "₹" in text:
        text += f"\n{RENT_PERIOD_LEAD} {period.display}{_c(period)}."
    return text


def _compose(pq: ParsedQuery, ev: EvidenceSet, fields_by_locality: dict[str, list[str]] | None,
             assumption: str | None) -> str:
    intent = pq.intent
    unavailable = _unavailable_sentence(ev, [r.name for r in pq.localities])
    localities = [r.name for r in pq.localities]
    fields_by_locality = fields_by_locality or {}

    if intent == "greeting":
        return "Hi! " + CAPABILITIES
    if intent == "clarification":
        options = list(getattr(pq, "clarify_options", []) or [])
        listed = f" The localities in this conversation are: {', '.join(options)}." if options else ""
        if pq.clarify == "which locality":
            return (f"Which locality do you mean?{listed} Name one, for example \"what data is missing for "
                    f"{options[0] if options else 'HSR Layout'}?\"")
        return (f"Which localities do you mean?{listed} Name them, for example \"compare "
                f"{options[0] if options else 'HSR Layout'} and {options[1] if len(options) > 1 else 'Koramangala'}\".")
    if intent == "help":
        return CAPABILITIES
    if intent in ("out_of_scope", "unknown"):
        if getattr(pq, "off_topic", False):
            return OFF_TOPIC_REPLY
        place = (_UNKNOWN_PLACE.search(pq.text) or _NAMED_PLACE.search(pq.text)) if intent == "out_of_scope" else None
        if place and place.group(1).lower() in _CITY_NAMES:
            return CITY_REPLY
        if place:
            return (f"I couldn't find a locality called \"{place.group(1).title()}\" in NIVAAS, so I have no data "
                    "on it. Check the spelling, or browse the localities NIVAAS covers on the Explore page.")
        if _NEEDS_SUBJECT.search(pq.text):
            return ("Which localities do you mean? Name two or more, for example \"Is HSR Layout or Btm Layout "
                    "cheaper?\", or ask for a recommendation with your budget and lifestyle.")
        return ("I can only answer questions about Bengaluru rental localities from NIVAAS data — for example "
                "\"Compare HSR Layout and Koramangala\", \"Which localities suit a limited budget?\" or "
                "\"Why does one locality rank higher than another?\"")

    lines: list[str] = []
    reg_cites = "".join(_c(ev.find(n, "registry_only")) for n in pq.registry_only)
    if pq.registry_only and localities:
        lines.append(f"{', '.join(pq.registry_only)} has no separate rental data in NIVAAS{reg_cites}, so this "
                     f"answer uses {', '.join(localities)}.")
    elif pq.registry_only:
        lines.append(f"{', '.join(pq.registry_only)} is in the locality registry but has no rental listings or "
                     f"scores in NIVAAS{reg_cites}, so I can't describe it.")
        if not ev.of_kind("unavailable"):
            return "\n".join(lines)

    if intent == "data_coverage":
        for e in ev.of_kind("feature"):
            if e.field == "coverage_status":
                lines.append(f"{e.display}{_c(e)}.")
        for field in ("scored_localities", "registry_only_localities", "small_sample_localities",
                      "location_status", "listed_without_location"):
            e = ev.find(None, field)
            if not e:
                continue
            if field == "scored_localities":
                lines.append(f"NIVAAS scores {e.display} localities{_c(e)}.")
            elif field == "location_status":
                lines.append(f"Of these, {e.display}; accessibility features exist only for localities with "
                             f"a verified location{_c(e)}.")
            else:
                lines.append(f"{e.display[0].upper()}{e.display[1:]}{_c(e)}.")
        never = ev.find(None, "never_collected")
        if never:
            lines.append(f"NIVAAS has no data for any locality on {never.display}{_c(never)}.")
        return "\n".join(lines) or "I couldn't read the data coverage tables."

    if intent == "methodology" and getattr(pq, "score_difference", False):
        final = next((k for k in ev.of_kind("knowledge") if k.field.startswith("scoring#final-score")), None)
        engine = next((k for k in ev.of_kind("knowledge") if k.field.startswith("scoring#recommendation-engine")), None)
        nivaas, match = _cite_matching(final, _NIVAAS_SCORE_SENTENCES), _cite_matching(engine, _MATCH_SCORE_SENTENCES)
        if not (nivaas and match):
            return "I couldn't find the score definitions in the NIVAAS methodology notes."
        yes_no = re.search(r"\b(same|identical|equal|equivalent)\b", pq.normalized)
        lines.append("No, they are different scores." if yes_no else "They are two different scores.")
        lines.append("NIVAAS score: " + " ".join(nivaas))
        lines.append("Match score: " + " ".join(match))
        return "\n\n".join(lines)

    if intent == "methodology" and ev.find(None, "freshness:rental_listings"):
        lines.append("NIVAAS data is refreshed by hand, not on a schedule. Last loads in this database:")
        for e in ev.items:
            if e.field.startswith("freshness:"):
                lines.append(f"• {e.label}: {e.display}{_c(e)}.")
        note = next((k for k in ev.of_kind("knowledge") if k.field == "data_coverage#freshness"), None)
        if note:
            lines.append(_cite_each(note.display, note.id, 2))
        return "\n".join(lines)

    if intent == "methodology":
        t = pq.normalized

        def focus(k: Evidence) -> list[str]:
            if "match score" in t and k.field.startswith("scoring#recommendation-engine"):
                return _cite_matching(k, _MATCH_SCORE_SENTENCES)
            if ("nivaas score" in t or "final score" in t) and k.field.startswith("scoring#final-score"):
                return _cite_matching(k, _NIVAAS_SCORE_SENTENCES)
            return []

        # The section that defines the score the user named comes first.
        for k in sorted(ev.of_kind("knowledge")[:2], key=lambda k: not focus(k)):
            body = " ".join(focus(k)) or _cite_each(k.display, k.id, 3)
            lines.append(f"{k.label.split(' (')[0]}: " + body)
        return "\n\n".join(lines) or "I couldn't find documentation for that in the NIVAAS methodology notes."

    if intent == "city_rent":
        n, med = ev.find(None, "city_rent_sample"), ev.find(None, "city_median_rent")
        if not (n and med):
            return "I couldn't read the listing rents."
        lo, hi, mean = ev.find(None, "city_min_rent"), ev.find(None, "city_max_rent"), ev.find(None, "city_mean_rent")
        lines.append(f"Across the NIVAAS listing sample ({n.display}{_c(n)}), the median asking rent is "
                     f"{med.display}{_c(med)}.")
        if lo and hi:
            lines.append(f"The lowest asking rent is {lo.display}{_c(lo)} and the highest is {hi.display}{_c(hi)}; "
                         f"the average, {mean.display}{_c(mean)}, is above the median, so the median is the better guide "
                         f"to a typical rent."
                         if mean else f"The lowest is {lo.display}{_c(lo)} and the highest {hi.display}{_c(hi)}.")
        lines.append("The listings are one scraped snapshot, not the whole Bengaluru market. "
                     "Ask \"which localities are cheapest?\" for a locality ranking.")
        return "\n".join(lines)

    if intent == "rent_filter":
        d = ev.find(None, "rent_filter")
        if d is None:
            return "I couldn't read the rent data for that range."
        lines.append(f"{d.display[0].upper()}{d.display[1:]}{_c(d)}.")
        rows = [e for e in ev.of_kind("feature") if "(rent filter, reliable" in e.label]
        small = [e for e in ev.of_kind("feature") if "(rent filter, small" in e.label]
        if rows:
            lines.append(f"With at least {LOW_SAMPLE_LISTINGS} listings, cheapest first{_c(d)}:")
            lines.extend(f"• {e.display}{_c(e)}" for e in rows)
        if small:
            lines.append(f"With fewer than {LOW_SAMPLE_LISTINGS} listings (averages are indicative only){_c(d)}:")
            lines.extend(f"• {e.display}{_c(e)}" for e in small)
        cut = ev.find(None, "rent_filter_truncated")
        if cut:
            lines.append(f"Note: {cut.display}{_c(cut)}. Narrow the rent range to see the rest.")
        if d.value and not small and " with fewer (" in d.display:
            lines.append(f"Localities with fewer than {LOW_SAMPLE_LISTINGS} listings are not listed, because one or "
                         f"two homes can make an average look much cheaper or dearer than the area really is{_c(d)}. "
                         "Ask me to \"include low-sample localities\" to see them.")
        if not rows and not small and d.value:
            lines.append("None of them has enough listings to list by default.")
        lines.append(f"This filters on stored average asking rent only. For a personalised ranking, ask for a "
                     "recommendation with your budget and lifestyle.")
        return "\n".join(lines)

    if unavailable and intent in ("ranking", "recommendation") and not ev.of_kind("engine", "feature"):
        lines.append(unavailable)
        lines.append("I can rank localities by rent, listing availability, rental activity, NIVAAS's final score "
                     "or mapped accessibility, or run a personalised recommendation if you share your budget and "
                     "lifestyle.")
        return "\n\n".join(lines)

    if intent == "recommendation":
        inputs = ev.find(None, "engine_inputs")
        ranked = ev.of_kind("engine")
        start = getattr(pq, "start", 0)
        if not ranked and start:
            cov = ev.find(None, "engine_coverage")
            lines.append(f"There are no more matches for these inputs beyond the ones already shown"
                         f"{_c(cov or inputs)}. Widen the budget or change a constraint to see others.")
        elif not ranked:
            lines.append("The recommendation engine found no localities matching those constraints"
                         f"{_c(inputs)}. Try a wider budget range.")
        else:
            lead = "More matches, continuing the same engine order" if start else \
                "Top matches from the NIVAAS recommendation engine"
            lines.append(f"{lead}{_c(inputs)}:")
            ranked = [e for e in ranked if e.field == "engine_rank"]
            lines.extend(f"{e.display}{_c(e)}" for e in ranked)
            small = [f"{e.locality}{_c(e)}" for e in ranked if e.note]
            if small:
                lines.append(f"{', '.join(small)} {'has' if len(small) == 1 else 'have'} fewer than "
                             f"{LOW_SAMPLE_LISTINGS} listings, so their averages are indicative.")
            cov = ev.find(None, "engine_coverage")
            if cov:
                lines.append(f"Coverage: {cov.display}{_c(cov)}.")
        lines.extend(_constraint_lines(ev))
        why = ev.find(ranked[0].locality, "engine_explanation") if ranked else None
        if why:
            lines.append(f"Why {why.locality} is first: {why.display}{_c(why)}.")
        breakdown = ev.find(ranked[0].locality, "engine_breakdown") if ranked else None
        if breakdown:
            lines.append(f"{'Its match score' if why else f'Why {breakdown.locality} is first'}: "
                         f"{breakdown.display}{_c(breakdown)}.")
        lines.extend(_bhk_lines(ev, pq, ranking_note=True))
        if ranked and getattr(pq, "work_area_source", None) == "near" and inputs and "not one of" not in inputs.display:
            ignored_ = ev.find(None, "engine_not_considered")
            lines.append(f"I read \"near {pq.work_area.title()}\" as your work area: localities in that work-area "
                         f"group get the engine's commute bonus{_c(inputs)}. The engine has no travel-time or "
                         f"distance model{_c(ignored_)}.")
        if assumption:
            lines.append(f"{assumption}{_c(inputs)}. Share your budget for a more precise match.")
        ignored = ev.find(None, "engine_not_considered")
        if ignored and ranked:
            lines.append(f"The engine does not use: {ignored.display}{_c(ignored)}.")
        access = [s for s in (_access_sentence(ev, e.locality) for e in ranked if e.field == "engine_rank") if s]
        if access:
            lines.append("For context only (not part of the engine's order):")
            lines.extend(access)
            lines.append(_access_caveat(ev))
        if unavailable:
            lines.append(unavailable)
        return "\n".join(lines)

    if intent == "ranking":
        if unavailable:
            lines.append(unavailable)
        combined = ev.find(None, "ranking:combined")
        if combined:
            rows: dict[str, list[Evidence]] = {}
            for e in ev.of_kind("feature"):
                if "(combined rank #" in e.label:
                    rows.setdefault(e.locality, []).append(e)
            if rows:
                strong = "are weak" if pq.weak_end else "do well"
                lines.append(f"Localities that {strong} on all of these at once{_c(combined)}:")
                for i, (loc, items) in enumerate(rows.items(), start=1):
                    lines.append(f"#{i} {loc}: " + "; ".join(f"{e.label.split(' (')[0]} {e.display}{_c(e)}"
                                                           for e in items))
            else:
                lines.append(f"No locality qualifies on all of these at once{_c(combined)}. Ask about each "
                             "separately to see the individual rankings.")
            lines.append(f"Method: {combined.display}{_c(combined)}.")
            lines.append(_access_caveat(ev))
            lines.extend(_constraint_lines(ev))
            return "\n".join(lines)
        for definition in [e for e in ev.of_kind("constraint") if e.field.startswith("ranking:")]:
            feature = definition.field.split(":", 1)[1]
            rows = [e for e in ev.of_kind("feature") if "(rank #" in e.label and e.field == feature]
            if rows:
                lines.append(f"Ranking {definition.display}{_c(definition)}:")
                lines.extend(f"{e.display}{_c(e)}" for e in rows)
            else:
                lines.append(f"No locality has a usable measurement for this yet{_c(definition)}.")
        caveat = _access_caveat(ev)
        if caveat:
            lines.append(caveat)
        lines.extend(_constraint_lines(ev))
        return "\n".join(lines)

    if intent == "ranking_explanation":
        engine_explained = [loc for loc in localities[:2] if ev.find(loc, "engine_breakdown")]
        if engine_explained and any(ev.find(loc, "engine_explanation") for loc in engine_explained):
            # A questionnaire search: the engine's own reason leads; its arithmetic comes last
            # (the concise view leaves it to the full answer).
            inputs = ev.find(None, "engine_inputs")
            for loc in engine_explained:
                rank, why = ev.find(loc, "engine_rank"), ev.find(loc, "engine_explanation")
                position = rank.display.split(" ", 1)[0]
                if why:
                    lines.append(f"{position} {loc} in your results{_c(rank)}: {why.display}{_c(why)}.")
                else:
                    lines.append(f"{rank.display}{_c(rank)}.")
            lines.append(f"Your search: {inputs.display}{_c(inputs)}.")
            for loc in engine_explained:
                measured = _access_sentence(ev, loc, prefix=f"Mapped near {loc}: ")
                if measured:
                    lines.append(measured)
            if unavailable:   # an amenity priority this locality has no measurement for
                lines.append(unavailable)
            for loc in engine_explained:
                stored, city = ev.find(loc, "final_score"), ev.find(loc, "final_rank")
                if stored and city:
                    lines.append(f"The match score is personalised to your search; {loc}'s stored NIVAAS score, "
                                 f"the same for everyone, is {stored.display}{_c(stored)}, city rank "
                                 f"{city.display}{_c(city)}.")
            caveat = _access_caveat(ev)
            if caveat:
                lines.append(caveat)
            note = _sample_warning(ev, engine_explained)
            if note:
                lines.append(note)
            for loc in engine_explained:
                bd = ev.find(loc, "engine_breakdown")
                lines.append(f"How {loc}'s match score was built: {bd.display}{_c(bd)}.")
            return "\n".join(lines)
        if engine_explained:
            inputs = ev.find(None, "engine_inputs")
            lines.append(f"In your recommendation results ({inputs.display}){_c(inputs)}:")
            for loc in engine_explained:
                rank, bd = ev.find(loc, "engine_rank"), ev.find(loc, "engine_breakdown")
                lines.append(f"{rank.display}{_c(rank)}. How its match score was built: {bd.display}{_c(bd)}.")
            for loc in engine_explained:
                stored, city = ev.find(loc, "final_score"), ev.find(loc, "final_rank")
                if stored and city:
                    lines.append(f"The match score is personalised to your inputs. Separately, {loc}'s stored "
                                 f"NIVAAS score is {stored.display}{_c(stored)}, city rank {city.display}{_c(city)}, "
                                 "which is the same for every user.")
            note = _sample_warning(ev, engine_explained)
            if note:
                lines.append(note)
            return "\n".join(lines)
        if len(localities) >= 2:
            a, b = localities[0], localities[1]
            gap = ev.find(None, "final_score_gap")
            if gap and pq.claimed_higher and gap.relation and gap.relation[1] != pq.claimed_higher:
                lines.append(f"The data shows the opposite of the question's premise: {gap.display}{_c(gap)}.")
            elif gap:
                lines.append(f"{gap.display}{_c(gap)}.")
            formula = next((k for k in ev.of_kind("knowledge") if "final-score" in k.field), None)
            lines.append("Final score = 0.30×rent + 0.20×inventory + 0.20×density + 0.15×student + 0.15×family score"
                         f"{_c(formula)}. Component by component:")
            for e in ev.items:
                if e.field.startswith("contribution_"):
                    lines.append(f"• {e.label}: {e.display}{_c(e)}")
            driver = ev.find(None, "largest_driver")
            if driver:
                lines.append(f"The biggest driver: {driver.display}{_c(driver)}.")
            family = ev.find(None, "family_equals_inventory")
            if family:
                lines.append(f"Note: {family.display}{_c(family)}.")
            note = _sample_warning(ev, [a, b])
            if note:
                lines.append(note)
        elif len(localities) == 1:
            loc = localities[0]
            rank = ev.find(loc, "final_rank")
            bd = ev.find(loc, "final_score_breakdown")
            if rank:
                lines.append(f"{loc} is {rank.display} on NIVAAS's final score{_c(rank)}.")
            if bd:
                lines.append(f"Breakdown: {bd.display}{_c(bd)}.")
            note = _sample_warning(ev, [loc])
            if note:
                lines.append(note)
        else:
            for k in ev.of_kind("knowledge")[:2]:
                lines.append(_cite_each(k.display, k.id, 3))
            lines.append("Name two localities (e.g. \"Why is HSR Layout ranked above Btm Layout?\") and I'll break the gap down.")
        return "\n".join(lines)

    if intent == "comparison" and len(localities) >= 2:
        # Conclusions first (computed comparisons), then each locality's figures.
        conclusions = [e for e in ev.of_kind("derived") if e.locality is None]
        if conclusions:
            shown_names = localities[:3]
            title = "Overall comparison" if pq.summary else (
                f"{shown_names[0]} vs {shown_names[1]}" if len(shown_names) == 2
                else f"{', '.join(shown_names[:-1])} and {shown_names[-1]}")
            lines.append(f"{title}:")
            lines.extend(f"• {e.display}{_c(e)}." for e in conclusions)
        for e in ev.of_kind("derived"):
            if e.field == "budget_fit":
                lines.append(f"{e.locality}: {e.display}{_c(e)}.")
        # A comparison bullet already states both values ("38 vs 36"), so the
        # per-locality figures leave those accessibility features out.
        compared = frozenset(e.field.removesuffix("_gap") for e in conclusions if e.field.endswith("_gap"))
        stated = {f for gap, fields in _GAP_FIELDS.items() if gap in compared for f in fields}
        details = []
        for loc in localities:
            shown = [f for f in fields_by_locality.get(loc, []) if f not in stated]
            parts = [x for x in (_profile_sentence(ev, loc, shown),
                                 _access_sentence(ev, loc, prefix="Accessibility: ", skip=compared)) if x]
            if parts:
                body = " ".join(parts)
                details.append(body if body.startswith(f"{loc}:") else f"{loc}: {body}")
        if details:
            lines.append("Figures:" if conclusions else "")
            lines.extend(details)
        lines = [x for x in lines if x]
        caveat = _access_caveat(ev)
        if caveat:
            lines.append(caveat)
        if pq.budget_qualitative or pq.priority == "affordable":
            gap = ev.find(None, "rent_gap")
            if gap:
                cheaper = gap.display.split(" is cheaper")[0]
                if " is cheaper" in gap.display:
                    lines.append(f"On budget alone, {cheaper} is the better fit{_c(gap)}.")
        engine_rows = [e for e in ev.of_kind("engine") if e.field == "engine_rank"]
        if engine_rows:
            inputs = ev.find(None, "engine_inputs")
            lines.append(f"Recommendation engine order for these{_c(inputs)}: " +
                         "; ".join(f"{e.display}{_c(e)}" for e in engine_rows))
        lines.extend(_constraint_lines(ev))
        lines.extend(_bhk_lines(ev, pq, ranking_note=bool(engine_rows)))
        if unavailable:
            lines.append(unavailable)
        note = _sample_warning(ev, localities)
        if note:
            lines.append(note)
        return "\n".join(lines)

    if localities:  # locality_overview (or comparison with one resolvable locality)
        for loc in localities:
            s = _profile_sentence(ev, loc, fields_by_locality.get(loc, []))
            if s:
                lines.append(s)
            access = _access_sentence(ev, loc)
            if access:
                lines.append(access)
            if not pq.attributes:
                sw = _strengths_weaknesses(ev, loc)
                if sw:
                    lines.append(sw)
        caveat = _access_caveat(ev)
        if caveat:
            lines.append(caveat)
        for e in ev.of_kind("derived"):
            if e.field == "budget_fit":
                lines.append(f"{e.locality}: {e.display}{_c(e)}.")
        lines.extend(_bhk_lines(ev, pq, ranking_note=False))
        if unavailable:
            lines.append(unavailable)
        note = _sample_warning(ev, localities)
        if note:
            lines.append(note)
        return "\n".join(lines)

    if unavailable:
        return unavailable
    return ("Which locality do you mean? Name one (e.g. \"HSR Layout\") or ask me to recommend localities "
            "for your budget.")
