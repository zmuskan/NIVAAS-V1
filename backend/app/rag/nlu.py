"""Query understanding: intent classification, entity and constraint extraction,
follow-up resolution and query rewriting.

All of this is deterministic, for three reasons:

* Entities and constraints decide *what data is retrieved and which ranking
  is shown*. Those decisions must be reproducible and must not depend on an
  LLM that can hallucinate a locality or misread "under 20k".
* It costs well under a millisecond, while an LLM-based classifier would
  add an extra model round-trip to every request.
* It is unit-testable.

The LLM's job starts after this: it explains retrieved evidence in natural
language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any

from backend.app.rag.access import ACCESS_ATTRIBUTE_WORDS
from backend.app.rag.gazetteer import Gazetteer, LocalityRef, normalize

# ---------------------------------------------------------------------------
# Vocabularies
# ---------------------------------------------------------------------------

# Attributes NIVAAS has data for -> trigger words
SUPPORTED_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "rent": ("rent", "rents", "price", "prices", "cost", "costs", "expensive", "cheap",
             "cheaper", "cheapest", "affordable", "affordability", "budget", "pricey", "costly"),
    "availability": ("listing", "listings", "availability", "available", "inventory",
                     "options", "choices", "find a place", "vacancy", "vacancies"),
    "activity": ("crowded", "busy", "dense", "density", "quiet", "quieter", "peaceful",
                 "calm", "calmer", "lively", "activity", "active", "vibe", "noisy", "happening"),
    "score": ("score", "scores", "rating", "ratings", "overall", "rank", "ranked",
              "ranking", "rankings"),
    "rent_per_sqft": ("sqft", "sq ft", "square foot", "square feet", "per sq", "psf"),
    "home_mix": ("furnished", "furnishing", "unfurnished", "bhk", "apartment", "apartments",
                 "villa", "villas", "independent house", "studio", "property type", "flat", "flats"),
    # Accessibility attributes (OpenStreetMap, feature_store access-v1).
    **ACCESS_ATTRIBUTE_WORDS,
}
ACCESS_ATTRIBUTES = frozenset(ACCESS_ATTRIBUTE_WORDS)

# Attributes users ask about that NIVAAS has NO locality-level data for.
UNSUPPORTED_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    # Accessibility to metro, buses, healthcare, schools, restaurants, parks,
    # groceries and gyms is supported (see SUPPORTED_ATTRIBUTES); these are not.
    "tree cover and lakes": ("trees", "tree cover", "nature", "lake", "lakes"),
    "markets and shopping": ("market", "markets", "shops", "shopping", "mall", "malls"),
    "walkability": ("walkability", "walkable", "walk", "walking", "pedestrian", "footpath"),
    "safety and crime": ("safety", "safe", "unsafe", "crime", "crimes", "theft", "secure", "security"),
    "cleanliness": ("cleanliness", "clean", "garbage", "dirty", "hygiene"),
    "water reliability": ("water", "water supply", "borewell", "tanker"),
    "traffic and congestion": ("traffic", "congestion", "jam", "jams"),
    "air quality and pollution": ("pollution", "polluted", "aqi", "air quality"),
    "flooding": ("flood", "flooding", "waterlogging"),
    "nightlife": ("nightlife", "pubs", "bars"),
}

LIFESTYLES: dict[str, tuple[str, ...]] = {
    "student": ("student", "students", "college student", "studying"),
    "family": ("family", "families", "kids", "children", "child"),
    "couple": ("couple", "couples", "partner", "spouse", "married"),
    "young professional": ("professional", "professionals", "working", "techie", "employee",
                           "job", "it employee", "software"),
}

PRIORITIES: dict[str, tuple[str, ...]] = {
    "quiet": ("quiet", "quieter", "peaceful", "calm", "calmer", "less crowded", "not crowded"),
    "active": ("lively", "active", "vibrant", "happening", "busy"),
    "choices": ("options", "choices", "more listings", "availability", "many listings"),
    "affordable": ("affordable", "cheap", "cheapest", "cheaper", "budget", "low rent",
                   "lower rent", "save money", "inexpensive"),
}

_AMENITY_AVAILABILITY_RE = re.compile(r"\b(amenit(?:y|ies)|facilit(?:y|ies))\s+availability\b")

# Comparatives ("cheaper", "cheapest") ask for a rent comparison or ranking,
# not a budget constraint, so they are deliberately not listed here.
QUALITATIVE_BUDGET = ("limited budget", "tight budget", "low budget", "small budget",
                      "budget friendly", "budget-friendly", "on a budget", "affordable",
                      "cheap", "inexpensive", "low rent")

# Umbrella words that stand for several accessibility attributes.
ATTRIBUTE_GROUPS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "public transport": (("public transport", "public transportation", "transit", "transport",
                          "transportation", "connectivity", "connected"), ("metro", "bus")),
    "amenities": (("amenity", "amenities", "facilities", "conveniences", "daily needs", "essentials"),
                  ("healthcare", "grocery", "restaurants", "parks")),
}
# "limited public transport", "fewest parks": rank from the weak end.
_WEAK_END_RE = re.compile(
    r"\b(limited|poor|poorly|lacking|lacks?|fewest|least|worst|weak|bad|far from|farthest|furthest|"
    r"without|few|little)\b")
# Questions about what NIVAAS does not know, rather than about a topic.
_COVERAGE_RE = re.compile(
    r"\b(insufficient|missing|incomplete|limited|lacking|lacks?|no|without|sparse|poor|gaps? in)\s+"
    r"(?:\w+\s+)?(data|information|coverage)\b|\bdata (coverage|gaps?|quality|completeness)\b|\bcoverage\b"
    r"|\b(?:not|don ?t|doesn ?t|n't)\b(?: \w+){0,3} (?:enough|much|any|sufficient) (?:data|information|info)\b"
    r"|\b(?:little|less|least) (?:data|information)\b"
    r"|\b(?:no|zero|without|not have|don ?t have|doesn ?t have|missing) (?:any )?(?:rental )?listings\b")
# "give me the final comparison", "summarise": recap the conversation's localities.
_SUMMARY_RE = re.compile(
    r"\b(final comparison|overall comparison|summar(?:y|ise|ize)|recap|final verdict|wrap (?:it )?up|"
    r"bottom line|all together|everything so far|so far|side by side)\b")
# A follow-up chain this long has probably drifted; stop resolving pronouns to it.
MAX_FOLLOWUP_TURNS = 8

GREETINGS = {"hi", "hello", "hey", "hii", "namaste", "yo", "good morning", "good evening",
             "good afternoon", "thanks", "thank you"}

# Words that point back at localities already under discussion.
PRONOUNS = re.compile(
    r"\b(they|them|their|theirs|both|it|its|this one|that one|these|those|either|neither|"
    r"the two|the first|the second|the third|which one|which of|this area|this locality|"
    r"that area|that locality|this place|here)\b"
)
FOLLOWUP_OPENERS = re.compile(r"^(what about|how about|and|also|what if|then|ok|okay|so|same)\b")
# Questions over the whole city start a fresh topic, not a follow-up.
CITYWIDE = re.compile(
    r"\b(localities|areas|neighbou?rhoods|places|locations|bangalore|bengaluru|"
    r"in the city|across the city|any locality|a locality|which locality|what locality)\b"
)
_HELP_RE = re.compile(r"\b(what can you do|help me|how do i use|what do you know|what data|who are you)\b|^help$")
_METHOD_RE = re.compile(
    r"\b(how (is|are|do you|does)|what does|what is|what are|explain)\b.*\b(score|scores|calculated|computed|"
    r"ranked|rank|ranking|density|inventory|methodology|weights?|formula)\b"
)
_PROVENANCE_RE = re.compile(r"\b(data|information)\b.*\b(source|sources|come from|fresh|updated|old|available|have)\b")
ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}

MONEY = (
    r"(?:rs\.?|inr|₹)?\s*(\d+(?:[.,]\d+)*)\s*(k|thousand|l|lakh|lakhs|lac)?"
    r"(?![a-z0-9]|\s*(?:bhk|km|kms|minutes?|mins?|years?|sq|sqft|%))"
)
_RANGE_RE = re.compile(MONEY + r"\s*(?:-|to|–|and)\s*" + MONEY, re.IGNORECASE)
_MAX_RE = re.compile(
    r"(?:under|below|less than|upto|up to|within|max(?:imum)?|at most|not more than|"
    r"budget(?: is| of)?|afford|<|≤)\s*" + MONEY, re.IGNORECASE)
_MIN_RE = re.compile(r"(?:above|over|more than|at least|min(?:imum)?|>|≥)\s*" + MONEY, re.IGNORECASE)
_TOP_N_RE = re.compile(r"\btop\s+(\d{1,2})\b")
_COUNT_WORDS = {"two": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4, "five": 5, "5": 5}
_COUNT_REF_RE = re.compile(r"\b(first|top)\s+(two|three|four|five|[2-5])\b")
_QUAL_BUDGET_RE = re.compile(r"\b(limited|tight|low|small|modest|strict|lower)\s+(?:\w+\s+)?budget\b")
_SUPERLATIVE_RE = re.compile(
    r"\b(cheapest|lowest rent|most listings|most affordable|highest|most expensive|busiest|"
    r"quietest|fewest|least|top \d+)\b"
)
_SEEKS_PLACE_RE = re.compile(
    r"\b(locality|localities|area|areas|neighbou?rhoods?|places?|where should|where can|where to|"
    r"live|stay|move|relocate|shift|suggest|recommend|recommendation)\b"
)

# Workplace phrasing: "I work in Whitefield", "office is in Electronic City".
_WORK_RE = re.compile(r"\b(?:work|working|office|job|commute)\s+(?:is\s+)?(?:in|at|near|to)\s+([a-z0-9 ]{3,40})")
# "near Whitefield" is a location constraint only inside a request for places to
# live ("suggest localities near Whitefield"); "is there a metro near X" is not.
_NEAR_RE = re.compile(r"\b(?:near|nearby|close to|around|next to|not far from)\s+([a-z0-9 ]{3,40})")
_PLACE_REQUEST_RE = re.compile(
    r"\b(recommend|recommendation|suggest|suggestions?|looking for|find me|show me|where (?:should|can|to)|"
    r"localit(?:y|ies)|neighbou?rhoods?|places|areas|somewhere)\b")

# "compare it with BTM Layout", "how does it compare with X": one named
# locality, compared with the one already in context.
_COMPARE_WITH_RE = re.compile(r"\b(compare|compared|comparison|versus|vs|against|stack up|measure up)\b")
_PLURAL_PRONOUN = re.compile(r"\b(they|them|their|both|these|those|the two)\b")

# Questions with nothing to do with rental localities. Checked before any
# locality lookup, so "weather in Bengaluru" is not read as a locality question.
_OFF_TOPIC_RE = re.compile(
    r"\b(weather|forecast|temperature|humidity|will it rain|news|headlines?|cricket|football|ipl|sports?|"
    r"who won|stock market|stocks?|share price|sensex|nifty|bitcoin|crypto|recipe|movies?|films?|songs?|"
    r"jokes?|poem|elections?|politics|prime minister|chief minister|horoscope|translate|"
    r"what time is it|today s date)\b")

# "difference between the NIVAAS score and the match score", "is the match
# score the same as the NIVAAS score?".
_STORED_SCORE = r"(?:nivaas|final|stored|platform|overall|locality)\s+score"
_SCORE_DIFF_RE = re.compile(rf"\bmatch score\b.*\b{_STORED_SCORE}\b|\b{_STORED_SCORE}\b.*\bmatch score\b")
_SAME_OR_DIFFERENT_RE = re.compile(r"\b(same|different|difference|differ|differs|equal|identical)\b")

# "Which localities have an average rent under 15000?": a filter over every
# scored locality, not a recommendation.
_LIST_RE = re.compile(
    r"\b(which|what|list|show|all|any|every)\b.*\b(localities|areas|places|neighbou?rhoods)\b"
    r"|\b(localities|areas|places)\b.*\b(with|where|having|whose|that have|that has)\b")
_ADVICE_RE = re.compile(
    r"\b(recommend|recommendation|suggest|best|good|suitable|ideal|should|top|right for|fit|match|prefer)\b")
_INCLUDE_SMALL_RE = re.compile(
    r"\b(low[- ]?sample|small[- ]?sample|fewer (?:than \d+ )?listings|few listings|small ones|the rest|"
    r"all of them|every one|show all|list all|include (?:them|all|those|the others))\b")

# Values the recommendation engine understands, for state echoed by the client.
_ENGINE_LIFESTYLES = {"student": "student", "family": "family", "couple": "couple",
                      "young professional": "young professional", "professional": "young professional"}
_ENGINE_PRIORITIES = {"affordable", "choices", "active", "quiet"}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ParsedQuery:
    text: str
    normalized: str
    intent: str = "unknown"
    intent_reason: str = ""
    localities: list[LocalityRef] = field(default_factory=list)
    locality_source: str = "none"  # explicit | state | page | compare_context | none
    registry_only: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    budget_min: float | None = None
    budget_max: float | None = None
    budget_qualitative: bool = False
    lifestyle: str | None = None
    priority: str | None = None
    work_area: str | None = None
    work_area_source: str | None = None  # work ("I work in X") | near ("localities near X") | state
    ranking_direction: str | None = None  # asc | desc
    off_topic: bool = False      # weather, news, sports...: not a rental-locality question
    score_difference: bool = False  # NIVAAS score vs match score
    rent_filter: bool = False    # "which localities have an average rent under X?"
    include_small: bool = False  # rent filter: also list localities with few listings
    top_n: int = 5
    is_followup: bool = False
    weak_end: bool = False      # rank from the weak end ("limited public transport")
    summary: bool = False       # recap of the localities and topics discussed so far
    claimed_higher: str | None = None  # "why is A ranked above B" -> A (checked against the data)
    continues_ranking: bool = False  # elliptical follow-up to a city-wide ranking
    after_recommendation: bool = False  # previous turn was a recommendation (engine follow-up)
    injection_flags: list[str] = field(default_factory=list)
    rewritten: str = ""

    def to_trace(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "intent_reason": self.intent_reason,
            "localities": [r.name for r in self.localities],
            "locality_source": self.locality_source,
            "registry_only": self.registry_only,
            "attributes": self.attributes,
            "unsupported": self.unsupported,
            "budget_min": self.budget_min,
            "budget_max": self.budget_max,
            "budget_qualitative": self.budget_qualitative,
            "lifestyle": self.lifestyle,
            "priority": self.priority,
            "work_area": self.work_area,
            "work_area_source": self.work_area_source,
            "off_topic": self.off_topic,
            "score_difference": self.score_difference,
            "rent_filter": self.rent_filter,
            "is_followup": self.is_followup,
            "weak_end": self.weak_end,
            "summary": self.summary,
        }


@dataclass
class Turn:
    """Conversation state carried between turns (echoed by the client)."""

    localities: list[str] = field(default_factory=list)
    intent: str | None = None
    attributes: list[str] = field(default_factory=list)
    budget_min: float | None = None
    budget_max: float | None = None
    budget_qualitative: bool = False
    lifestyle: str | None = None
    priority: str | None = None
    # Workplace for the engine's work-area bonus; without it a follow-up
    # could not reproduce the recommendation it refers to.
    work_area: str | None = None
    # Attributes asked about while these localities were under discussion,
    # so "give me the final comparison" can cover all of them.
    discussed: list[str] = field(default_factory=list)
    # Consecutive follow-up turns on these localities (see MAX_FOLLOWUP_TURNS).
    turns: int = 0
    # The last ranked list shown (engine or ranking results). "The first one"
    # and "the top two" refer to it even after the subject narrows to one.
    ranked: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _contains(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


def _matches_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(_contains(text, p) for p in phrases)


def _money(number: str, unit: str | None, rent_context: bool = True) -> float | None:
    try:
        value = float(number.replace(",", ""))
    except ValueError:
        return None
    unit = (unit or "").lower()
    if unit in ("k", "thousand"):
        value *= 1_000
    elif unit in ("l", "lakh", "lakhs", "lac"):
        value *= 100_000
    elif value < 200 and rent_context:  # "rent under 25" almost always means 25k
        value *= 1_000
    return value if 1_000 <= value <= 10_000_000 else None


def extract_budget(text: str) -> tuple[float | None, float | None]:
    lowered = text.lower()
    ctx = re.search(r"\b(rent|rents|budget|afford|price|cost|pay|spend)\b|₹|\brs\b|\binr\b", lowered) is not None
    _m = lambda num, unit: _money(num, unit, ctx)  # noqa: E731
    m = _RANGE_RE.search(lowered)
    if m:
        unit_a = m.group(2) or m.group(4)  # "15-25k" -> both in thousands
        low, high = _m(m.group(1), unit_a), _m(m.group(3), m.group(4))
        if low and high and low < high:
            return low, high
    high = None
    m = _MAX_RE.search(lowered)
    if m:
        high = _m(m.group(1), m.group(2))
    low = None
    m = _MIN_RE.search(lowered)
    if m:
        low = _m(m.group(1), m.group(2))
    if high is None and low is None:
        # bare amount with a currency marker or k-suffix: "20k", "₹25,000"
        m = re.search(r"(?:rs\.?|inr|₹)\s*(\d+(?:[.,]\d+)*)\s*(k|thousand|lakh)?|(\d+(?:\.\d+)?)\s*(k|thousand|lakh|lakhs|lac)\b", lowered)
        if m:
            high = _m(m.group(1) or m.group(3), m.group(2) or m.group(4))
    if high is None and low is None:
        # a monthly amount: "on 20000 a month", "20,000 per month", "18000/month"
        m = re.search(r"(\d+(?:[.,]\d+)*)\s*(k|thousand)?\s*(?:a month|per month|/\s*month|/\s*mo\b|pm\b|monthly)",
                      lowered)
        if m:
            high = _money(m.group(1), m.group(2), True)
    return low, high


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


class QueryParser:
    def __init__(self, gazetteer: Gazetteer, work_clusters: dict[str, list[str]] | None = None):
        self.gazetteer = gazetteer
        self.work_clusters = work_clusters or {}

    # ---- stage: entity + constraint extraction --------------------------
    def extract(self, text: str) -> ParsedQuery:
        norm = normalize(text)
        lowered = text.lower()
        pq = ParsedQuery(text=text, normalized=norm)

        found = self.gazetteer.find(text)
        work_ref = self._extract_work_area(lowered, pq, found)
        pq.localities = [m.ref for m in found.scored if m.ref != work_ref]
        if pq.localities:
            pq.locality_source = "explicit"
        pq.registry_only = found.registry_only

        pq.attributes = [a for a, words in SUPPORTED_ATTRIBUTES.items() if _matches_any(norm, words)]
        # "rent per sq ft" asks for rent_per_sqft only, not every rent statistic.
        if "rent_per_sqft" in pq.attributes and "rent" in pq.attributes:
            rest = re.sub(r"\brents? per (sq ?ft|sq|square (foot|feet)|sqft)\b", " ", norm)
            if not _matches_any(rest, SUPPORTED_ATTRIBUTES["rent"]):
                pq.attributes.remove("rent")
        for words, members in ATTRIBUTE_GROUPS.values():
            if _matches_any(norm, words):
                pq.attributes += [m for m in members if m not in pq.attributes]
        pq.unsupported = [a for a, words in UNSUPPORTED_ATTRIBUTES.items() if _matches_any(norm, words)]
        pq.weak_end = bool(_WEAK_END_RE.search(norm))
        pq.summary = bool(_SUMMARY_RE.search(norm))

        pq.budget_min, pq.budget_max = extract_budget(lowered)
        pq.budget_qualitative = _matches_any(lowered, QUALITATIVE_BUDGET) or bool(_QUAL_BUDGET_RE.search(norm))
        if (pq.budget_max or pq.budget_qualitative) and "rent" not in pq.attributes:
            pq.attributes.insert(0, "rent")

        for name, words in LIFESTYLES.items():
            if _matches_any(norm, words):
                pq.lifestyle = name
                break
        # "amenity availability" is about amenities, not listing choices.
        priority_text = _AMENITY_AVAILABILITY_RE.sub(r"\1", norm)
        for name, words in PRIORITIES.items():
            if _matches_any(priority_text, words):
                pq.priority = name
                break
        if pq.priority is None and (pq.budget_qualitative or pq.budget_max):
            pq.priority = "affordable"

        if re.search(r"\b(cheapest|lowest|least|fewest|quietest|calmest)\b", norm):
            pq.ranking_direction = "asc"
        elif re.search(r"\b(highest|most|best|top|busiest|largest|maximum|better|more)\b", norm):
            pq.ranking_direction = "desc"
        m = _TOP_N_RE.search(norm)
        if m:
            pq.top_n = max(1, min(int(m.group(1)), 10))
        if re.search(r"\bwhy\b", norm) and len(pq.localities) >= 2:
            if re.search(r"\b(higher|above|better|ahead|over|more)\b", norm):
                pq.claimed_higher = pq.localities[0].name
            elif re.search(r"\b(lower|below|worse|behind|less)\b", norm):
                pq.claimed_higher = pq.localities[1].name

        pq.off_topic = bool(_OFF_TOPIC_RE.search(norm))
        pq.score_difference = bool(_SCORE_DIFF_RE.search(norm))
        pq.rent_filter = bool(
            "rent" in pq.attributes and (pq.budget_max or pq.budget_min) and not pq.localities
            and _LIST_RE.search(norm) and not _ADVICE_RE.search(norm)
            and not (pq.lifestyle or pq.work_area))
        pq.include_small = pq.rent_filter and bool(_INCLUDE_SMALL_RE.search(norm))
        return pq

    def _extract_work_area(self, lowered: str, pq: ParsedQuery, found) -> LocalityRef | None:
        """Workplace or "near X" constraint. Returns the locality it names, which is
        then a constraint of the question rather than its subject."""
        source = "work"
        m = _WORK_RE.search(lowered)
        if not m and _PLACE_REQUEST_RE.search(lowered):
            m, source = _NEAR_RE.search(lowered), "near"
        if not m:
            return None
        phrase = normalize(m.group(1))
        for key, members in self.work_clusters.items():
            key_words = key.replace("_", " ")
            if phrase.startswith(key_words) or any(phrase.startswith(normalize(x)) for x in members):
                pq.work_area, pq.work_area_source = key_words, source
                break
        for match in found.scored:
            if phrase.startswith(match.surface):
                if pq.work_area is None:
                    pq.work_area, pq.work_area_source = match.ref.name, source
                return match.ref
        return None

    def trusted_state(self, state: Turn | None) -> Turn | None:
        """Client-echoed state with every constraint checked against known values.

        Lifestyle and priority must be values the engine understands, and a work
        area must be a work-area group or a known locality; anything else is
        dropped rather than passed to the engine or echoed into an answer.
        """
        if state is None:
            return None
        lifestyle = _ENGINE_LIFESTYLES.get((state.lifestyle or "").strip().lower())
        priority = (state.priority or "").strip().lower()
        work = (state.work_area or "").strip().lower().replace("_", " ")
        known_work = bool(work) and (
            work.replace(" ", "_") in self.work_clusters
            or any(work == m.lower() for members in self.work_clusters.values() for m in members)
            or self.gazetteer.resolve_name(work) is not None)
        return replace(state, lifestyle=lifestyle, priority=priority if priority in _ENGINE_PRIORITIES else None,
                       work_area=work if known_work else None)

    # ---- stage: intent classification ------------------------------------
    def classify(self, pq: ParsedQuery, n_context_localities: int = 0) -> None:
        t = pq.normalized
        n_loc = len(pq.localities) or n_context_localities
        words = set(t.split())

        def set_intent(intent: str, reason: str) -> None:
            pq.intent, pq.intent_reason = intent, reason

        if not t:
            return set_intent("unknown", "empty")
        if (words <= GREETINGS or t in GREETINGS) and not pq.localities:
            return set_intent("greeting", "greeting words only")
        # Weather, news, sports...: answered as off-topic even when a place is named,
        # unless the question also asks about something NIVAAS has data for.
        if pq.off_topic and not (set(pq.attributes) - {"score"}) and not pq.budget_max:
            return set_intent("out_of_scope", "off-topic question")
        if pq.score_difference:
            return set_intent("methodology", "NIVAAS score vs match score")
        if pq.rent_filter:
            return set_intent("rent_filter", "localities filtered by average rent")
        if pq.registry_only and not pq.localities and not n_context_localities:
            return set_intent("locality_overview", "registry-only locality (no data)")
        if _HELP_RE.search(t) and not pq.localities:
            return set_intent("help", "capability question")
        if _COVERAGE_RE.search(t):
            return set_intent("data_coverage", "asks what data is missing")
        if pq.continues_ranking and not pq.localities:
            return set_intent("ranking", "follow-up to a ranking")
        if _METHOD_RE.search(t) and not re.search(r"\bwhy\b", t) and len(pq.localities) == 0:
            return set_intent("methodology", "how-is-it-computed question")
        if _PROVENANCE_RE.search(t) and not pq.localities:
            return set_intent("methodology", "data provenance question")
        if re.search(r"\bwhy\b", t) and re.search(r"\b(rank|ranked|ranking|higher|lower|top|first|above|below|better|recommended|score)\b", t):
            return set_intent("ranking_explanation", "why + ranking words")
        if n_loc >= 2 and pq.summary:
            return set_intent("comparison", "recap of the localities discussed")
        if n_loc >= 2 and (
            re.search(r"\b(compare|comparison|vs|versus|difference|differ|between|better|which one|which of|cheaper|or)\b", t)
            or len(pq.localities) >= 2
        ):
            return set_intent("comparison", "two or more localities")
        if re.search(r"\b(compare|comparison|vs|versus)\b", t):
            return set_intent("comparison", "compare keyword")
        wants_list = _SEEKS_PLACE_RE.search(t) or _SUPERLATIVE_RE.search(t)
        if len(pq.localities) == 0 and wants_list:
            if _SUPERLATIVE_RE.search(t) and not (pq.lifestyle or pq.budget_max or pq.work_area):
                return set_intent("ranking", "superlative over one attribute")
            no_constraints = not (pq.lifestyle or pq.budget_max or pq.budget_qualitative or pq.work_area)
            if no_constraints and any(a in ACCESS_ATTRIBUTES for a in pq.attributes):
                return set_intent("ranking", "ranking on accessibility attribute")
            if pq.unsupported and no_constraints:
                return set_intent("ranking", "ranking on attribute")
            return set_intent("recommendation", "asks for suitable localities")
        if len(pq.localities) == 0 and (pq.budget_max or pq.budget_qualitative or pq.lifestyle or pq.work_area):
            return set_intent("recommendation", "constraints without a locality")
        if n_loc >= 1:
            return set_intent("locality_overview", "single locality")
        if pq.unsupported:
            return set_intent("ranking", "unsupported attribute without locality")
        return set_intent("out_of_scope", "no locality, attribute or constraint recognised")

    # ---- stage: follow-up resolution + rewriting -------------------------
    def _context_free(self, pq: ParsedQuery) -> bool:
        """Questions that start a new topic and must not inherit localities."""
        t = pq.normalized
        words = set(t.split())
        if (words and words <= GREETINGS) or t in GREETINGS:
            return True
        if pq.off_topic or pq.score_difference or pq.rent_filter:
            return True
        if _HELP_RE.search(t) or _METHOD_RE.search(t) or _PROVENANCE_RE.search(t):
            return True
        if _COVERAGE_RE.search(t) and not PRONOUNS.search(t):
            return True
        return bool(CITYWIDE.search(t)) and not PRONOUNS.search(t)

    @staticmethod
    def _adds_constraints(pq: ParsedQuery) -> bool:
        return bool(pq.lifestyle or pq.budget_max or pq.budget_min or pq.budget_qualitative or pq.work_area)

    @staticmethod
    def _is_elliptical(pq: ParsedQuery) -> bool:
        """Short questions that name an attribute but no subject ("and rent?")."""
        return (
            len(pq.normalized.split()) <= 6
            and not pq.localities
            and bool(pq.attributes or pq.unsupported)
        )

    def resolve_context(
        self,
        pq: ParsedQuery,
        state: Turn | None,
        page_locality: str = "",
        compare_names: list[str] | None = None,
    ) -> None:
        """Fill in localities/constraints from conversation state or page context.

        Precedence: explicit mention > conversation state > page context.
        """
        state = self.trusted_state(state)
        t = pq.normalized
        pronoun = bool(PRONOUNS.search(t))
        opener = bool(FOLLOWUP_OPENERS.search(t))

        # "Are they the same?" right after a score explanation asks about the two scores.
        if (state and state.intent in ("methodology", "ranking_explanation") and not pq.localities
                and _SAME_OR_DIFFERENT_RE.search(t) and len(t.split()) <= 8 and not pq.attributes[1:]):
            pq.score_difference, pq.is_followup = True, True
            return
        # "include the low-sample ones" after a rent filter: same filter, full list.
        if state and state.intent == "rent_filter" and not pq.localities and _INCLUDE_SMALL_RE.search(t):
            pq.rent_filter = pq.include_small = pq.is_followup = True
            if pq.budget_max is None and pq.budget_min is None:
                pq.budget_min, pq.budget_max = state.budget_min, state.budget_max
            if "rent" not in pq.attributes:
                pq.attributes.insert(0, "rent")
            return

        context_free = self._context_free(pq)
        elliptical = self._is_elliptical(pq)
        prev_recommendation = bool(state and state.intent == "recommendation")
        pq.after_recommendation = prev_recommendation
        # "what about for a family?" after a recommendation = re-run the
        # recommendation with merged constraints, not a locality follow-up.
        constraint_followup = prev_recommendation and self._adds_constraints(pq) and not pronoun

        expired = bool(state and state.turns >= MAX_FOLLOWUP_TURNS and not pronoun)
        state_names = state.localities if state and not expired else []
        state_refs = [r for r in (self.gazetteer.resolve_name(n) for n in state_names) if r]
        ranked_names = state.ranked if state and not expired else []
        ranked_refs = [r for r in (self.gazetteer.resolve_name(n) for n in ranked_names) if r]
        # After a city-wide ranking, "what about parks?" asks for another
        # ranking, not a comparison of the five localities just listed.
        # "How is the rent score calculated?" names an attribute too, but
        # starts a methodology question and must not continue the ranking.
        asks_method = bool(_HELP_RE.search(t) or _METHOD_RE.search(t) or _PROVENANCE_RE.search(t))
        ranking_followup = bool(state and state.intent == "ranking" and elliptical and not pronoun
                                and not asks_method and not self._adds_constraints(pq))
        compare_refs = [r for r in (self.gazetteer.resolve_name(n) for n in (compare_names or [])[:5]) if r]
        page_ref = self.gazetteer.resolve_name(page_locality) if page_locality else None

        if ranking_followup:
            pq.is_followup = True
            pq.continues_ranking = True
            return
        if pq.summary and state_refs and not pq.localities:
            pq.localities, pq.locality_source, pq.is_followup = state_refs, "state", True
            pq.attributes = list(dict.fromkeys(pq.attributes + [a for a in state.discussed
                                                                 if a in SUPPORTED_ATTRIBUTES]))
        # "compare it with BTM Layout" / "how does it compare with BTM Layout?":
        # one named locality, compared with the single locality in context.
        if len(pq.localities) == 1 and _COMPARE_WITH_RE.search(t) and not context_free:
            anchor, source = None, None
            if len(state_refs) == 1:
                anchor, source = state_refs[0], "state"
            elif page_ref:
                anchor, source = page_ref, "page"
            if anchor and anchor != pq.localities[0]:
                pq.localities = [anchor, pq.localities[0]]
                pq.locality_source = source
                pq.is_followup = source == "state"
        if not pq.localities and not context_free and not constraint_followup:
            # Every ordinal named, in the order the user wrote them ("the second ... above the third").
            found_ordinals = sorted((m.start(), idx) for word, idx in ORDINALS.items()
                                    for m in re.finditer(rf"\b{re.escape(word)}\b", t))
            ordinals = list(dict.fromkeys(idx for _, idx in found_ordinals))
            ordinal = max(ordinals) if ordinals else None
            count_ref = _COUNT_REF_RE.search(t)
            n = _COUNT_WORDS.get(count_ref.group(2), 2) if count_ref else 1
            # Positional references point at the last ranked list when there is one,
            # otherwise at the list that is long enough ("the top two" of the page's matches).
            pools = [(ranked_refs, True), (state_refs, True), (compare_refs, False)]
            pool, in_state = next(((p, s) for p, s in pools if len(p) >= max(n, (ordinal or 0) + 1)),
                                  (ranked_refs or state_refs or compare_refs, bool(ranked_refs or state_refs)))
            if count_ref and pool:
                pq.localities = pool[:n]
                pq.locality_source = "state" if in_state else "compare_context"
                pq.is_followup = in_state
            elif ordinal is not None and pool and ordinal < len(pool):
                pq.localities = [pool[i] for i in ordinals]
                pq.locality_source = "state" if in_state else "compare_context"
                pq.is_followup = in_state
            elif (compare_refs and len(compare_refs) >= 2 and len(state_refs) < 2
                  and (_PLURAL_PRONOUN.search(t) or re.search(r"\b(which of|compare)\b", t))):
                # "compare these" on a page that shows several localities
                pq.localities, pq.locality_source = compare_refs, "compare_context"
            elif state_refs and (pronoun or elliptical or (opener and (pq.attributes or pq.unsupported))):
                pq.localities, pq.locality_source = state_refs, "state"
                pq.is_followup = True
            elif compare_refs and re.search(r"\b(these|them|both|which of|which one|compare)\b", t):
                pq.localities, pq.locality_source = compare_refs, "compare_context"
            elif page_ref and (pronoun or elliptical or bool(pq.attributes or pq.unsupported)):
                pq.localities, pq.locality_source = [page_ref], "page"

        # "Why is Mahadevapura ranked top?" right after a recommendation refers to
        # that recommendation, so it needs the same engine inputs.
        why_after_recommendation = prev_recommendation and bool(re.search(r"\bwhy\b", t))
        # Carry constraints forward on follow-ups.
        if state and not context_free and (pq.is_followup or opener or constraint_followup or elliptical
                                           or why_after_recommendation):
            pq.is_followup = True
            if pq.budget_max is None and pq.budget_min is None and not pq.budget_qualitative:
                pq.budget_min, pq.budget_max = state.budget_min, state.budget_max
                pq.budget_qualitative = state.budget_qualitative
            pq.lifestyle = pq.lifestyle or state.lifestyle
            if not pq.work_area and state.work_area:
                pq.work_area, pq.work_area_source = state.work_area, "state"
            if pq.priority is None:
                pq.priority = state.priority
            if not pq.attributes and not pq.unsupported and state.attributes:
                pq.attributes = [a for a in state.attributes if a in SUPPORTED_ATTRIBUTES]

    def rewrite(self, pq: ParsedQuery) -> str:
        """Build a standalone, explicit restatement of the (possibly elliptical) query."""
        parts: list[str] = [pq.intent.replace("_", " ")]
        if pq.localities:
            parts.append("localities=" + ", ".join(r.name for r in pq.localities))
        if pq.attributes:
            parts.append("about=" + ", ".join(pq.attributes))
        if pq.unsupported:
            parts.append("unsupported=" + ", ".join(pq.unsupported))
        if pq.budget_min or pq.budget_max:
            parts.append(f"budget={int(pq.budget_min or 0)}-{int(pq.budget_max) if pq.budget_max else 'any'}")
        elif pq.budget_qualitative:
            parts.append("budget=limited (no amount given)")
        if pq.lifestyle:
            parts.append(f"lifestyle={pq.lifestyle}")
        if pq.priority:
            parts.append(f"priority={pq.priority}")
        if pq.work_area:
            parts.append(f"work_area={pq.work_area}")
        pq.rewritten = "; ".join(parts)
        return pq.rewritten

    def parse(
        self,
        text: str,
        state: Turn | None = None,
        page_locality: str = "",
        compare_names: list[str] | None = None,
    ) -> ParsedQuery:
        pq = self.extract(text)
        self.resolve_context(pq, state, page_locality, compare_names)
        self.classify(pq)
        self.rewrite(pq)
        return pq

    def next_state(self, pq: ParsedQuery, previous: Turn | None) -> Turn:
        keep_prev = previous or Turn()
        localities = [r.name for r in pq.localities][:5] or keep_prev.localities
        same_subject = bool(previous) and localities == keep_prev.localities
        followed = same_subject and pq.locality_source == "state"
        discussed = list(dict.fromkeys((keep_prev.discussed if same_subject else []) + pq.attributes))
        return Turn(
            localities=localities,
            intent=pq.intent,
            attributes=(pq.attributes or keep_prev.attributes)[:12],
            budget_min=pq.budget_min,
            budget_max=pq.budget_max,
            budget_qualitative=pq.budget_qualitative,
            lifestyle=pq.lifestyle,
            priority=pq.priority,
            work_area=pq.work_area,
            discussed=discussed[:12],
            turns=keep_prev.turns + 1 if followed else 0,
            ranked=keep_prev.ranked if pq.is_followup else [],
        )
