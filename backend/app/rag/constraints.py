"""Constraint extraction and normalisation for NivBot queries.

One place for the rules that turn wording into constraint values (budget,
BHK, ...), so the deterministic parser and a future LLM query plan are
validated against the same definitions.
"""

from __future__ import annotations

import re

MONEY = (
    r"(?:rs\.?|inr|₹)?\s*(\d+(?:[.,]\d+)*)\s*(k|thousand|l|lakh|lakhs|lac)?"
    r"(?![a-z0-9]|\s*(?:bhk|km|kms|minutes?|mins?|years?|sq|sqft|%))"
)
_RANGE_RE = re.compile(MONEY + r"\s*(?:-|to|–|and)\s*" + MONEY, re.IGNORECASE)
_MAX_RE = re.compile(
    r"(?:under|below|less than|upto|up to|within|max(?:imum)?|at most|not more than|"
    r"budget(?: is| of)?|afford|cap(?:ped)?(?: of| at)?|ceiling(?: of| at)?|limit(?: of| is)?|<|≤)\s*" + MONEY,
    re.IGNORECASE)
# "15k tops", "20000 or less": the cue follows the amount.
_MAX_AFTER_RE = re.compile(MONEY + r"\s*(?:tops|max(?:imum)?|or less|or under|or below|at (?:the )?most)\b",
                           re.IGNORECASE)

# Negated comparatives flip direction ("no more than X" is a ceiling, "not under X"
# a floor). They are rewritten to a plain cue before the patterns above run, so
# "more than" inside "no more than" can never be read as a minimum.
_NEGATED_MAX = re.compile(
    r"\b(?:no|not|never) (?:more|higher|greater|over|above) (?:than )?|\bnot (?:over|above|exceeding)\b"
    r"|\b(?:must|should|can|could|will|does|do)(?:n'?t| not) (?:exceed|go (?:over|above|beyond))\b"
    r"|\b(?:can ?not|cannot) (?:exceed|go (?:over|above|beyond))\b|\bnot to exceed\b|\bnot exceed(?:ing)?\b"
    r"|\b(?:stretch|go) (?:up )?to\b|\btops out at\b"
    # "can't spend over 26k", "won't pay more than 22000", "don't want to pay above 30k"
    r"|\b(?:can'?t|can ?not|won'?t|will not|wouldn'?t|would not|shouldn'?t|mustn'?t|don'?t want to|do not want to)"
    r" (?:spend|pay|afford|budget|go|shell out)(?: (?:anything|any))? (?:more than|over|above|beyond)\s*")
_NEGATED_MIN = re.compile(
    r"\b(?:no|not) (?:less|lower|fewer|under|below) (?:than )?|\bnot (?:under|below)\b"
    r"|\bstarting (?:from|at)\b")

# Spelled-out amounts: "twenty two thousand", "fifteen k", "18 grand".
_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_NUMBER_WORD = "|".join(list(_TENS) + sorted(_UNITS, key=len, reverse=True))
_SPELLED_AMOUNT = re.compile(
    rf"\b((?:{_NUMBER_WORD})(?:[\s-]+(?:{_NUMBER_WORD}))*)(?:\s+(?:and\s+)?(?:a\s+)?half)?"
    rf"\s*(thousand|grand|k|lakh|lakhs|lac)\b")


def _spelled_to_digits(text: str) -> str:
    """Rewrite spelled amounts as digits; words that are not followed by an amount unit are left alone."""
    def number(words: str) -> int | None:
        total = 0
        for w in re.split(r"[\s-]+", words.strip()):
            if w in _TENS:
                total += _TENS[w]
            elif w in _UNITS:
                total += _UNITS[w]
            else:
                return None
        return total

    def sub(m: re.Match) -> str:
        n = number(m.group(1))
        if n is None:
            return m.group(0)
        if "half" in m.group(0):
            return f"{n}.5 {m.group(2)}"
        return f"{n} {m.group(2)}"

    text = _SPELLED_AMOUNT.sub(sub, text)
    return re.sub(r"(\d)\s*grand\b", r"\1 thousand", text)


def normalize_budget_text(text: str) -> str:
    """Lowercased text with spelled amounts as digits and negated comparatives rewritten."""
    lowered = _spelled_to_digits(text.lower().replace("’", "'"))
    lowered = _NEGATED_MIN.sub(" at least ", lowered)
    return _NEGATED_MAX.sub(" at most ", lowered)
_MIN_RE = re.compile(r"(?:above|over|more than|at least|min(?:imum)?|>|≥)\s*" + MONEY, re.IGNORECASE)


def _money(number: str, unit: str | None, rent_context: bool = True, explicit: bool = False) -> float | None:
    """Rupee amount. ``explicit`` marks an amount written with a currency sign, which
    is taken as stated even when it is implausibly low for a monthly rent ("under ₹500")."""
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
    return value if (200 if explicit else 1_000) <= value <= 10_000_000 else None


def _explicit_currency(match: re.Match) -> bool:
    return re.search(r"₹|\brs\b|\binr\b", match.group(0)) is not None


def extract_budget(text: str) -> tuple[float | None, float | None]:
    """(min, max) monthly rent in rupees; None for a bound that was not stated."""
    lowered = normalize_budget_text(text)
    ctx = re.search(r"\b(rent|rents|budget|afford|price|cost|pay|spend)\b|₹|\brs\b|\binr\b", lowered) is not None
    _m = lambda num, unit, explicit=False: _money(num, unit, ctx, explicit)  # noqa: E731
    m = _RANGE_RE.search(lowered)
    if m:
        unit_a = m.group(2) or m.group(4)  # "15-25k" -> both in thousands
        low, high = _m(m.group(1), unit_a), _m(m.group(3), m.group(4))
        if low and high and low < high:
            return low, high
    high = None
    m = _MAX_RE.search(lowered) or _MAX_AFTER_RE.search(lowered)
    if m:
        high = _m(m.group(1), m.group(2), _explicit_currency(m))
    low = None
    m = _MIN_RE.search(lowered)
    if m:
        low = _m(m.group(1), m.group(2), _explicit_currency(m))
    if high is None and low is None:
        # bare amount with a currency marker or k-suffix: "20k", "₹25,000"
        m = re.search(r"(?:rs\.?|inr|₹)\s*(\d+(?:[.,]\d+)*)\s*(k|thousand|lakh)?|(\d+(?:\.\d+)?)\s*(k|thousand|lakh|lakhs|lac)\b", lowered)
        if m:
            high = _m(m.group(1) or m.group(3), m.group(2) or m.group(4), m.group(1) is not None)
    if high is None and low is None:
        # a monthly amount: "on 20000 a month", "20,000 per month", "18000/month"
        m = re.search(r"(\d+(?:[.,]\d+)*)\s*(k|thousand)?\s*(?:a month|per month|/\s*month|/\s*mo\b|pm\b|monthly)",
                      lowered)
        if m:
            high = _money(m.group(1), m.group(2), True)
    return low, high


_BHK_WORDS = {"one": 1, "single": 1, "two": 2, "double": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_BHK_RE = re.compile(
    r"\b(\d{1,2}|" + "|".join(_BHK_WORDS) + r")\s*-?\s*(?:bhk|bed(?:room)?s?|br|b\.h\.k\.?)(?![a-z])")


def extract_bhk(text: str) -> int | None:
    """Requested home configuration ("2BHK", "two-bedroom", "4 bedrooms"); None when not stated.

    NIVAAS uses it as evidence only (matching listing counts); it is never a ranking input."""
    m = _BHK_RE.search((text or "").lower())
    if not m:
        return None
    raw = m.group(1)
    value = int(raw) if raw.isdigit() else _BHK_WORDS[raw]
    return value if 1 <= value <= 10 else None
