"""Concise presentation of a validated NivBot answer.

The composer's answer text is what the validator checks against the evidence,
and it stays unchanged in the API (``answer``). This module only REFORMATS
that validated text for display: a short summary, at most four bullets and an
optional note (the first caveat, then the age of the rents), with the inline [E#]/[K#] markers moved out of the text into
each part's citation list. It never adds words that carry facts; every
bullet and every sentence of the note is a fragment of the validated answer (tests/unit/rag/test_presentation.py
checks this), so presentation cannot introduce an unsupported claim.

Detail sections ("Figures:", a score breakdown, coverage counts) are left to
the expandable evidence list rather than repeated as text.
"""

from __future__ import annotations

import re
from typing import Any

MAX_BULLETS = 4
RENT_PERIOD_LEAD = "Rents shown are"  # opens the composer's closing line on the age of the rents
_MARKER = re.compile(r"\s*\[((?:E|K)\d+)\]")
_BULLET = re.compile(r"^(?:[-•]\s+|#\d+\s)")
_NOTE_PREFIXES = ("accessibility figures count", "coverage:", "note:", "figures count", "counts are what")
_DETAIL_PREFIXES = ("figures:", "why ", "how the score", "breakdown", "how ", "its match score")


def _strip(text: str) -> tuple[str, list[str]]:
    ids = list(dict.fromkeys(_MARKER.findall(text)))
    clean = _MARKER.sub("", text).strip()
    clean = re.sub(r"\s+([,.;:])", r"\1", clean)
    return clean, ids


def _part(text: str) -> dict[str, Any]:
    clean, ids = _strip(text)
    return {"text": clean.rstrip(";").strip(), "citations": ids}


def present(answer: str) -> dict[str, Any]:
    """{summary, bullets: [{text, citations}], note, more: int} from a validated answer."""
    lines = [l.strip() for l in (answer or "").split("\n") if l.strip()]
    summary: dict[str, Any] | None = None
    bullets: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    rent_period: dict[str, Any] | None = None
    skipped = 0
    in_detail = False
    for line in lines:
        low = _MARKER.sub("", line).strip().lower()
        if line.startswith(RENT_PERIOD_LEAD):
            rent_period = _part(line)
            continue
        if low.startswith(_NOTE_PREFIXES):
            notes.append(_part(line))
            continue
        if low.startswith(_DETAIL_PREFIXES) or (summary is not None and in_detail and not _BULLET.match(line)):
            in_detail = True
            skipped += 1
            continue
        if summary is None and not bullets and line.startswith("#"):
            # An answer that opens on a ranked line ("#1 X in your results: ...") leads with it.
            summary = _part(line)
            continue
        if _BULLET.match(line):
            bullets.append(_part(_BULLET.sub("", line, count=1) if line.startswith(("-", "•")) else line))
            continue
        if summary is None:
            # "Head: clause; clause; clause" -> summary "Head: clause." and the rest as bullets.
            clean, _ = _strip(line)
            if ";" in clean and ":" in clean.split(";")[0]:
                head, _, rest = line.partition(":")
                clauses = [c for c in re.split(r";\s+", rest) if _strip(c)[0]]
                first = _part(f"{head}: {clauses[0].strip()}")
                first["text"] = first["text"].rstrip(".") + "."
                summary = first
                bullets.extend(_part(c[0].upper() + c[1:] if c else c) for c in (x.strip() for x in clauses[1:]))
            else:
                summary = _part(line)
            continue
        # A second plain paragraph: keep it as a bullet only while there is room.
        bullets.append(_part(line))
    if summary is None and bullets:
        summary = bullets.pop(0)
    note = [p for p in (notes[0] if notes else None, rent_period) if p]
    more = max(0, len(bullets) - MAX_BULLETS) + skipped
    return {
        "summary": summary or {"text": "", "citations": []},
        "bullets": bullets[:MAX_BULLETS],
        "note": {"text": " ".join(p["text"] for p in note),
                 "citations": list(dict.fromkeys(c for p in note for c in p["citations"]))} if note else None,
        "more": more,
    }
