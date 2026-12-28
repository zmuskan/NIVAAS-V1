"""Citation and evidence validation for generated answers.

Checks, in order:

1. Citation validity: every [E#]/[K#] the answer cites exists in the evidence.
2. Numeric grounding: every number in the answer matches a number in the
   evidence (values, display strings, dates) within rounding tolerance, or
   in the user's own question. Ordinals in locality names ("2nd Stage") and
   the numbers 1-3 (as in "top 3" or "2 localities") are exempt.
3. Citation coverage: every sentence that states a number carries a citation.
4. Unavailable-data acknowledgement: if evidence says some data is missing,
   the answer must say so.
5. Entity grounding: no NIVAAS locality may be named unless it is in the
   evidence.
6. Ranking order: engine-ranked localities must be mentioned in engine order.
7. Accessibility wording: OpenStreetMap counts are called "mapped" and
   distances "straight-line"; distances are never presented as walks.
8. Named metrics: broad comparatives ("better connected", "more
   amenities", "better healthcare") are rejected; a comparison must name
   the measured metric. "More suitable" is accepted only next to a cited
   recommendation-engine result.

Any failure makes the pipeline discard the LLM text and serve the
deterministic, evidence-only answer instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from backend.app.rag.evidence import EvidenceSet
from backend.app.rag.gazetteer import Gazetteer

_CITATION = re.compile(r"\[((?:E|K)\d+)\]")
_NUMBER = re.compile(
    r"(?<![A-Za-z\[])(?:₹\s*)?[-+]?\d[\d,]*(?:\.\d+)?(?:\s*(?:k|K|lakh)\b)?(?!\d|st\b|nd\b|rd\b|th\b|\]|[A-JL-Za-jl-z])"
)
_ACK = re.compile(
    r"(not available|unavailable|don't have|do not have|doesn't have|does not have|no data|"
    r"isn't available|is not available|not tracked|not covered|no locality-level|can't|cannot|"
    r"not in the nivaas|lacks?|missing|no information|does not use|doesn't use|not used|"
    r"not part of|not considered|no effect on|\bha(?:s|ve) no\b|not yet mapped|not been mapped)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
EXEMPT_SMALL_INTS = {1.0, 2.0, 3.0}
_ENUMERATOR = re.compile(r"(?:^|\n)\s*(?:\d{1,2}[.)]|[-*•])\s+")

# Phrases asserting that the locality just named is the winner / loser of a
# code-computed comparison.
_RELATION_PHRASES = {
    "rent": (
        r"cheaper|more affordable|less expensive|lower (?:\w+ ){0,2}rents?\b|budget[- ]friendly|better (?:fit )?for (?:a |your )?(?:limited |tight )?budget",
        r"more expensive|pricier|costlier|higher (?:\w+ ){0,2}rents?\b|less affordable",
    ),
    "listings": (
        r"more (?:\w+ ){0,2}listings|more (?:rental )?options|better (?:listing )?availability",
        r"fewer (?:\w+ ){0,2}listings|less (?:listing )?availability",
    ),
    "score": (
        r"ranks? higher|ranked higher|higher (?:final )?score|ranks? above|ranked above"
        r"|better (?:overall|locality|choice|option|pick)|(?:the )?better of the two",
        r"ranks? lower|ranked lower|lower (?:final )?score|ranks? below|ranked below"
        r"|worse (?:overall|locality|choice|option|pick)",
    ),
}

# Topics an answer may only discuss when the evidence covers them (a feature
# of that topic was retrieved) or when the sentence says the data is missing.
# Answer-side vocabulary is stricter than the question-side NLU vocabulary:
# words such as "market" or "walk" occur innocently in answers.
CLAIM_TOPICS: dict[str, str] = {
    "metro": r"\bmetro\b|\bsubway\b|train stations?|well[- ]connected|\bconnectivity\b",
    "bus": r"\bbus(?:es| stops?)?\b|\bbmtc\b",
    "healthcare": r"\bhospitals?\b|\bclinics?\b|\bhealthcare\b|\bmedical\b|\bpharmac(?:y|ies)\b",
    "education": r"\bschools?\b|\bcolleges?\b",
    "restaurants": r"\brestaurants?\b|\bdining\b|\bcaf[eé]s?\b|\beateries\b|food options",
    "parks": r"(?<!tech )(?<!business )(?<!it )(?<!software )(?<!industrial )\bparks?\b|\bgreenery\b|green spaces?|\blakes?\b|\bgreen(?:er|est)\b",
    "grocery": r"\bgrocer(?:y|ies)\b|\bsupermarkets?\b",
    "gyms": r"\bgyms?\b|\bfitness\b",
    "walkability": r"\bwalkab\w*|\bpedestrian\b",
    "safety": r"\b(?:un)?safe(?:r|st|ty)?\b|\bcrimes?\b|\bsecur(?:e|ity)\b",
    "cleanliness": r"\bclean(?:er|est|liness)?\b|\bgarbage\b|\bhygien\w*",
    "water": r"water (?:supply|reliability|shortage)|\btankers?\b|\bborewells?\b",
    "traffic": r"\btraffic\b|\bcongest\w*",
    "pollution": r"\bpollut\w*|air quality|\baqi\b",
    "flooding": r"\bflood\w*|waterlog\w*",
    "nightlife": r"\bnightlife\b|\bpubs\b|\bbars\b",
}
_CLAIM_TOPIC_RES = {t: re.compile(p, re.IGNORECASE) for t, p in CLAIM_TOPICS.items()}
# Topics with OpenStreetMap accessibility features (rag/access.py); every other claim topic
# above is one NIVAAS has no data for.
MEASURED_TOPICS = frozenset({"metro", "bus", "healthcare", "education", "restaurants", "parks", "grocery", "gyms"})


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()

# Quantities must be written in digits so they can be checked against evidence.
_WORD_QUANTITY = re.compile(
    r"\b(?:hundreds?|thousands?|lakhs?|lacs?|crores?|millions?)\b"
    r"|\b(?:four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty"
    r"|sixty|seventy|eighty|ninety)\b(?=[\s-]+(?:\w+\s+){0,1}(?:listings?|properties|localities"
    r"|stations?|hospitals?|schools?|percent|rupees|km|kilometres?|metres?|meters?|minutes?))",
    re.IGNORECASE,
)

# Evaluative sentences are opinions unless they are grounded in evidence.
_EVALUATIVE = re.compile(
    r"\b(?:best|better|worse|worst|ideal|superior|preferable|recommend(?:ed|s)?)\b"
    r"|top (?:choice|pick|option|recommendation)|(?:great|excellent|good|perfect) (?:choice|option|fit)",
    re.IGNORECASE,
)
_TOP_PICK = re.compile(
    r"\bbest\b|top (?:choice|pick|option|recommendation)|first choice|number one|#1|\brecommend",
    re.IGNORECASE,
)


_WALKING = re.compile(
    r"walking distance|\bwalk(?:able)? (?:to|from)\b|\bminutes?(?:'s)? walk|\bmins? walk|\bwalk of\b"
    r"|\bon foot\b|\bstroll\b", re.IGNORECASE)
_NEGATED_WALK = re.compile(r"\b(?:not|isn't|is not|rather than|instead of)\b[^.]{0,40}walk", re.IGNORECASE)
_MAPPED = re.compile(r"\bmapped\b|openstreetmap|\bosm\b", re.IGNORECASE)
_LIST_ITEM = re.compile(r"(?:#\d+|[-•*]|\d+[.)])\s")
_STRAIGHT = re.compile(r"straight[- ]line|straight line|as the crow flies", re.IGNORECASE)
_VAGUE_COMPARATIVE = re.compile(
    r"\b(?:better|worse|more|less|greater|superior|inferior|stronger|weaker)\s+"
    r"(?:connected|connectivity|accessib\w*|convenien\w*|transport\w*|transit|amenit\w*|livab\w*"
    r"|facilities|infrastructure|healthcare|lifestyle|location)\b"
    r"|\bbetter[- ]connected\b",
    re.IGNORECASE)
_SUITABILITY = re.compile(r"\bmore suitable\b|\bbetter suited\b|\bsuits? \w+ better\b", re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    """Sentence split that does not break on initials such as "J. P. Nagar"."""
    out: list[str] = []
    text = _ENUMERATOR.sub("\n", text)  # list markers "1." / "2)" are not numbers
    for part in _SENTENCE.split(text):
        # "...value. [E3] Next sentence": the leading citation belongs to the
        # sentence before it.
        lead = re.match(r"^((?:\s*\[(?:E|K)\d+\][,;]?)+)\s*", part)
        if lead and out:
            out[-1] = f"{out[-1]} {lead.group(1).strip()}"
            part = part[lead.end():]
        if not part.strip():
            continue
        if out and re.search(r"(?:^|[\s#(])[A-Z]\.$", out[-1]):
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


def parse_number(token: str) -> float | None:
    t = token.replace("₹", "").replace(",", "").strip()
    mult = 1.0
    m = re.match(r"^([-+]?\d+(?:\.\d+)?)\s*(k|K|lakh)?$", t)
    if not m:
        return None
    if m.group(2) in ("k", "K"):
        mult = 1_000.0
    elif m.group(2) == "lakh":
        mult = 100_000.0
    try:
        return abs(float(m.group(1)) * mult)
    except ValueError:
        return None


def numbers_in(text: str) -> list[tuple[str, float]]:
    text = _CITATION.sub(" ", text)
    out = []
    for m in _NUMBER.finditer(text):
        v = parse_number(m.group(0))
        if v is not None:
            out.append((m.group(0).strip(), v))
    return out


def allowed_numbers(ev: EvidenceSet, question: str = "") -> set[float]:
    allowed: set[float] = set()
    for e in ev.items:
        for text in (e.display, e.label, e.as_of or "", e.note or "", e.locality or ""):
            for _tok, v in numbers_in(text):
                allowed.add(v)
            for part in re.findall(r"\d+", text or ""):  # date parts, name digits
                allowed.add(float(part))
        if isinstance(e.value, (int, float)):
            allowed.add(abs(float(e.value)))
    for _tok, v in numbers_in(question):
        allowed.add(v)
    return allowed


def _supported(v: float, allowed: set[float]) -> bool:
    if v in EXEMPT_SMALL_INTS:
        return True
    for a in allowed:
        tol = max(0.051, 0.005 * abs(a))
        if abs(v - a) <= tol:
            return True
    return False


_CLAUSE_BREAK = re.compile(r"\b(than|compared|while|whereas|but|its|their|which|due|because|versus|vs)\b|[,;:]")


class _Subset:
    """Minimal EvidenceSet-like view over a few cited items."""

    def __init__(self, items):
        self.items = items


def _relation_phrases(kind: str) -> tuple[str, str]:
    """Win/lose phrases for a relation kind; accessibility kinds are per feature."""
    if kind.startswith("access:"):
        from backend.app.rag.access import ACCESS_FEATURES

        spec = ACCESS_FEATURES[kind.split(":", 1)[1]]
        noun = re.escape(spec.noun).replace("stations", "stations?").replace("stores", "stores?")
        if spec.unit == "m":
            target = rf"(?:a |the |its )?(?:nearest )?(?:mapped )?{noun}"
            return rf"(?:closer|nearer) to {target}", rf"(?:farther|further) (?:away )?from {target}"
        return rf"more (?:\w+ ){{0,2}}{noun}", rf"fewer (?:\w+ ){{0,2}}{noun}|less (?:\w+ ){{0,2}}{noun}"
    if kind.startswith("lifestyle:"):
        # "lifestyle:family_score": a stored score behind a lifestyle profile.
        word = kind.split(":", 1)[1].replace("_score", "").replace("_", " ")
        who = {"family": r"famil(?:y|ies)", "student": r"students?"}.get(word, re.escape(word))
        return (rf"higher {re.escape(word)} score|better (?:suited |fit )?for (?:a |your )?{who}|more {who}[- ]friendly",
                rf"lower {re.escape(word)} score|worse (?:suited |fit )?for (?:a |your )?{who}|less {who}[- ]friendly")
    return _RELATION_PHRASES[kind]


_RADIUS_RE = re.compile(r"within\s+(\d+(?:\.\d+)?)\s*(km|m)\b", re.IGNORECASE)


def _radius_m(text: str) -> set[float]:
    """Search radii named in ``text`` ("within 500 m", "within 1 km"), in metres."""
    return {float(v) * (1000 if unit.lower() == "km" else 1) for v, unit in _RADIUS_RE.findall(text)}


def _relation_radius(kind: str) -> float | None:
    """The radius of an accessibility relation, when its feature has one."""
    if not kind.startswith("access:"):
        return None
    from backend.app.rag.access import ACCESS_FEATURES

    radii = _radius_m(ACCESS_FEATURES[kind.split(":", 1)[1]].label)
    return next(iter(radii)) if radii else None


def _flipped_comparisons(answer: str, ev: EvidenceSet) -> list[str]:
    flips: list[str] = []
    for e in ev.items:
        if not e.relation:
            continue
        kind, winner, loser = e.relation
        win_re, lose_re = (re.compile(p, re.IGNORECASE) for p in _relation_phrases(kind))
        names = {winner.lower(): "winner", loser.lower(): "loser"}
        radius = _relation_radius(kind)
        for sentence in split_sentences(answer):
            low = sentence.lower()
            # Features that count the same thing at different radii
            # (restaurants within 500 m / 1 km) are told apart by the radius
            # the sentence names. A sentence with no radius is still checked
            # against every radius, so an ambiguous claim is never let through.
            named = _radius_m(low)
            if radius is not None and named and radius not in named:
                continue
            for regex, role in ((win_re, "winner"), (lose_re, "loser")):
                for m in regex.finditer(low):
                    # subject = the compared locality named closest before the phrase
                    before = [(low.rfind(n, 0, m.start()), n) for n in names]
                    before = [b for b in before if b[0] >= 0]
                    if not before:
                        continue
                    pos, subject = max(before)
                    between = low[pos + len(subject):m.start()]
                    # Only attribute "X is/has <phrase>" style claims; skip
                    # clauses where the phrase may refer to another subject.
                    if _CLAUSE_BREAK.search(between) or len(between) > 60:
                        continue
                    if names[subject] != role:
                        flips.append(f"{kind}: '{sentence.strip()[:90]}'")
    return flips


@dataclass
class ValidationResult:
    passed: bool
    issues: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    invalid_citations: list[str] = field(default_factory=list)
    numbers_checked: int = 0
    unsupported_numbers: list[str] = field(default_factory=list)
    uncited_numeric_sentences: int = 0
    numeric_sentences: int = 0
    hallucinated_localities: list[str] = field(default_factory=list)
    miscited_numbers: list[str] = field(default_factory=list)
    flipped_comparisons: list[str] = field(default_factory=list)
    acknowledged_unavailable: bool | None = None
    unsupported_topics: list[str] = field(default_factory=list)
    word_quantities: list[str] = field(default_factory=list)
    uncited_judgements: int = 0
    top_pick_conflicts: list[str] = field(default_factory=list)
    contract_issues: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "passed": self.passed,
            "issues": self.issues,
            "citations": len(self.citations),
            "invalid_citations": self.invalid_citations,
            "numbers_checked": self.numbers_checked,
            "unsupported_numbers": self.unsupported_numbers,
            "uncited_numeric_sentences": self.uncited_numeric_sentences,
            "hallucinated_localities": self.hallucinated_localities,
            "miscited_numbers": self.miscited_numbers,
            "flipped_comparisons": self.flipped_comparisons,
            "unsupported_topics": self.unsupported_topics,
            "word_quantities": self.word_quantities,
            "uncited_judgements": self.uncited_judgements,
            "top_pick_conflicts": self.top_pick_conflicts,
            "contract_issues": self.contract_issues,
        }


def _contract_issues(answer: str, ev: EvidenceSet) -> list[str]:
    from backend.app.rag.access import ACCESS_FEATURES

    issues: list[str] = []
    cited = [ev.get(c) for c in _CITATION.findall(answer)]
    access = [e for e in cited if e is not None and e.field in ACCESS_FEATURES]
    # Counts need "mapped" in the sentence that states them: one qualified
    # sentence elsewhere does not make an unqualified count accurate. List
    # items ("#1 Kodihalli: 49") are qualified by a lead-in ending in ":".
    lead_mapped = False
    for sentence in split_sentences(answer):
        stripped = sentence.strip()
        qualified = bool(_MAPPED.search(sentence)) or (lead_mapped and bool(_LIST_ITEM.match(stripped)))
        counts = [ev.get(c) for c in _CITATION.findall(sentence)]
        if any(e is not None and e.field in ACCESS_FEATURES and ACCESS_FEATURES[e.field].unit == "count"
               for e in counts) and not qualified:
            issues.append("states OpenStreetMap counts without saying they are mapped counts")
            break
        if stripped.endswith(":"):
            lead_mapped = bool(_MAPPED.search(sentence))
        elif not _LIST_ITEM.match(stripped):
            lead_mapped = False
    if any(ACCESS_FEATURES[e.field].unit == "m" for e in access) and not _STRAIGHT.search(answer):
        issues.append("states distances without saying they are straight-line")
    engine_ids = {e.id for e in ev.of_kind("engine")}
    for sentence in split_sentences(answer):
        if _WALKING.search(sentence) and not _NEGATED_WALK.search(sentence):
            issues.append("presents a straight-line distance as walking distance")
        if _VAGUE_COMPARATIVE.search(sentence) and not _ACK.search(sentence):
            issues.append(f"comparison without a named metric: '{_VAGUE_COMPARATIVE.search(sentence).group(0)}'")
        if _SUITABILITY.search(sentence) and not (set(_CITATION.findall(sentence)) & engine_ids):
            issues.append("suitability claim without a cited engine result")
    return list(dict.fromkeys(issues))


def covered_topics(ev: EvidenceSet) -> set[str]:
    """Claim topics for which the evidence holds at least one retrieved value."""
    topics: set[str] = set()
    for e in ev.items:
        topic = getattr(e, "topic", None)
        if topic and e.kind != "unavailable":
            topics.add(topic)
    return topics


_GROUPED_CITATION = re.compile(r"\[\s*((?:E|K)\d+(?:\s*[,;]\s*(?:E|K)\d+)+)\s*\]")


def normalize_citations(text: str) -> str:
    """"[E2, E3]" -> "[E2][E3]", so grouped citations are recognised and served consistently."""
    return _GROUPED_CITATION.sub(lambda m: "".join(f"[{x}]" for x in re.split(r"\s*[,;]\s*", m.group(1))), text)


def validate_answer(answer: str, ev: EvidenceSet, question: str = "",
                    gazetteer: Gazetteer | None = None,
                    require_citations: bool = True) -> ValidationResult:
    res = ValidationResult(passed=True)
    ids = ev.ids
    answer = normalize_citations(answer)

    res.citations = _CITATION.findall(answer)
    res.invalid_citations = sorted({c for c in res.citations if c not in ids})
    if res.invalid_citations:
        res.issues.append(f"cites unknown evidence {res.invalid_citations}")

    allowed = allowed_numbers(ev, question)
    nums = numbers_in(_ENUMERATOR.sub("\n", answer))
    res.numbers_checked = len(nums)
    res.unsupported_numbers = [tok for tok, v in nums if not _supported(v, allowed)]
    if res.unsupported_numbers:
        res.issues.append(f"numbers not in evidence {res.unsupported_numbers[:5]}")

    # Numbers the user typed (their own budget) restate the question; they
    # must still be well-formed but need no citation.
    question_numbers = {v for _t, v in numbers_in(question)}
    for sentence in split_sentences(answer):
        sentence_nums = [(t, v) for t, v in numbers_in(sentence)
                         if v not in EXEMPT_SMALL_INTS and not _supported(v, question_numbers)]
        if not sentence_nums:
            continue
        res.numeric_sentences += 1
        cited = [ev.get(c) for c in _CITATION.findall(sentence)]
        cited = [c for c in cited if c is not None]
        if not cited:
            res.uncited_numeric_sentences += 1
            continue
        # Citation precision: the number must come from an item cited here.
        local = allowed_numbers(_Subset(cited), question)
        for tok, v in sentence_nums:
            if _supported(v, allowed) and not _supported(v, local):
                res.miscited_numbers.append(tok)
    if res.miscited_numbers:
        res.issues.append(f"numbers cite the wrong evidence {res.miscited_numbers[:4]}")
    if require_citations and len(ev) and res.uncited_numeric_sentences:
        res.issues.append(f"{res.uncited_numeric_sentences} numeric sentence(s) without citation")
    if require_citations and len(ev) and answer.strip() and not res.citations:
        res.issues.append("no citations")

    res.word_quantities = [m.group(0) for m in _WORD_QUANTITY.finditer(answer)]
    if res.word_quantities:
        res.issues.append(f"quantities written in words {res.word_quantities[:3]}")

    covered = covered_topics(ev)
    # Topics backed by evidence the answer actually cites somewhere.
    cited_topics = {e.topic for e in (ev.get(c) for c in res.citations) if e is not None and e.topic}
    # The composer opens a quoted note with its section title ("Title (chunk_id)" -> "Title: ").
    notes = [f"{e.label.rsplit(' (', 1)[0]}: {e.display}" for e in ev.items if e.kind == "knowledge"]
    for sentence in split_sentences(answer):
        # Methodology notes describe how topics are defined or that data is missing; they hold no
        # locality values. When no locality is named, a sentence quoting a retrieved note verbatim
        # is supported for any topic, and a sentence that only cites a note is supported for the
        # measured topics that note mentions.
        bare = _squash(_CITATION.sub("", sentence))
        about_no_locality = gazetteer is not None and not gazetteer.find(sentence, fuzzy=False).scored
        quotes_note = about_no_locality and len(bare) > 20 and any(bare in _squash(n) for n in notes)
        cited_notes = " ".join(e.display for e in (ev.get(c) for c in _CITATION.findall(sentence))
                               if e is not None and e.kind == "knowledge") if about_no_locality else ""
        # The user's own search quoted back ("priorities: food options nearby") is not a claim about a
        # locality: only the cited engine_inputs text, verbatim, is set aside; the rest is still checked.
        claim = sentence
        for e in (ev.get(c) for c in _CITATION.findall(sentence)):
            if e is not None and e.field == "engine_inputs":
                claim = claim.replace(e.display, " ")
        for topic, regex in _CLAIM_TOPIC_RES.items():
            if not regex.search(claim) or _ACK.search(claim):
                continue
            if topic in covered and _CITATION.search(sentence):
                continue
            if quotes_note or (topic in MEASURED_TOPICS and regex.search(cited_notes)):
                continue
            # A lead-in to a cited list ("... better metro access are:") is
            # supported by the list items that follow it.
            if sentence.rstrip().endswith(":") and topic in cited_topics:
                continue
            res.unsupported_topics.append(topic)
    res.unsupported_topics = sorted(set(res.unsupported_topics))
    if res.unsupported_topics:
        res.issues.append(f"claims about topics without evidence {res.unsupported_topics}")

    res.contract_issues = _contract_issues(answer, ev)
    res.issues.extend(res.contract_issues)

    if ev.of_kind("unavailable"):
        res.acknowledged_unavailable = bool(_ACK.search(answer))
        if not res.acknowledged_unavailable:
            res.issues.append("does not acknowledge unavailable data")

    res.flipped_comparisons = _flipped_comparisons(answer, ev)
    if res.flipped_comparisons:
        res.issues.append(f"contradicts computed comparison {res.flipped_comparisons[:2]}")

    if gazetteer is not None and len(ev):
        evidence_text = " ".join(f"{e.locality or ''} {e.display}" for e in ev.items).lower()
        # Exact/alias matching only: the fuzzy pass is for typos in user
        # questions and costs ~35 ms on a long answer.
        mentioned = [m.ref.name for m in gazetteer.find(answer, fuzzy=False).scored]
        res.hallucinated_localities = [n for n in mentioned if n.lower() not in evidence_text]
        if res.hallucinated_localities:
            # Evidence can name a place by an alias ("work area: electronic city"
            # for Electronics City); resolve it the same way as the answer.
            in_evidence = {m.ref.name for m in gazetteer.find(evidence_text, fuzzy=False).scored}
            res.hallucinated_localities = [n for n in res.hallucinated_localities if n not in in_evidence]
        if res.hallucinated_localities:
            res.issues.append(f"mentions localities not in evidence {res.hallucinated_localities}")

        engine = [e.locality for e in ev.of_kind("engine") if e.field == "engine_rank"]
        evidence_names = {(e.locality or "").lower() for e in ev.items if e.locality}
        for sentence in split_sentences(answer):
            if not _EVALUATIVE.search(sentence):
                continue
            named = [m.ref.name for m in gazetteer.find(sentence, fuzzy=False).scored]
            named = [n for n in named if n.lower() in evidence_names]
            if not named:
                continue
            if not _CITATION.search(sentence):
                res.uncited_judgements += 1
            # "X is the best / top pick" must agree with the engine's first result.
            if engine and _TOP_PICK.search(sentence) and named[0].lower() != engine[0].lower():
                res.top_pick_conflicts.append(named[0])
        if res.uncited_judgements:
            res.issues.append(f"{res.uncited_judgements} evaluative sentence(s) without citation")
        if res.top_pick_conflicts:
            res.issues.append(f"calls {res.top_pick_conflicts[0]} the top pick; the engine ranks {engine[0]} first")
        profiled = {e.locality for e in ev.of_kind("feature", "listing_stat")}
        # Order is only checkable when the answer is a pure engine ranking;
        # comparisons legitimately describe localities in the user's order first.
        if engine and not (profiled & set(engine)):
            positions = []
            lowered = answer.lower()
            for name in engine:
                # Mask longer engine names that contain this one, so "Whitefield"
                # is not found inside "Whitefield Hope Farm Junction".
                text = lowered
                for other in engine:
                    if other != name and name.lower() in other.lower():
                        text = text.replace(other.lower(), "\0" * len(other))
                idx = text.find(name.lower())
                if idx >= 0:
                    positions.append(idx)
            if positions != sorted(positions):
                res.issues.append("engine ranking order changed")
            if engine and engine[0].lower() not in lowered:
                res.issues.append("omits the engine's top recommendation")

    res.passed = not res.issues
    return res
