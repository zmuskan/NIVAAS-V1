"""Workplace landmarks that select an existing work-area group.

Source: docs/analysis/LANDMARK_MAPPING_PROPOSAL.md (evidence from
eval/landmark_evidence.py over local OpenStreetMap stops). Rule: the nearest
member of the cluster is within 3 km and the next-nearest cluster is at least
2x farther.

Only entries with multi-stop evidence are active. Entries resting on a single
OpenStreetMap stop are listed with ``active=False``: they are kept for review
and are never used. Setting ``LANDMARKS_ENABLED = False`` switches the whole
table off; NivBot then reports these workplaces as "not applied", as before.

A landmark only chooses one of the existing WORK_CLUSTERS. It does not add a
cluster or change how the commute bonus is scored.

Bare company or developer names ("Wipro", "Bagmane", "Infosys", "Embassy",
"Prestige") are ambiguous (several sites) and are deliberately not aliases.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LANDMARKS_ENABLED = True


@dataclass(frozen=True)
class Landmark:
    canonical: str
    aliases: tuple[str, ...]  # whole phrases, lower case, matched on normalised text
    cluster: str              # a key of recommendation_service.WORK_CLUSTERS
    stops: int                # named OpenStreetMap stops behind the position
    evidence: str
    active: bool


LANDMARKS: tuple[Landmark, ...] = (
    Landmark("Manyata Tech Park",
             ("manyata tech park", "manyata embassy business park", "embassy manyata", "manyata", "manyatha"),
             "hebbal", 4, "4 stops (spread 217 m); HBR Layout 1.4 km; next cluster 9.4 km", True),
    Landmark("ITPL", ("international tech park bangalore", "international tech park", "itpl"),
             "whitefield", 5, "5 stops (spread 348 m); Whitefield 2.5 km; next cluster 12.6 km", True),
    Landmark("GR Tech Park", ("gr tech park",),
             "whitefield", 2, "2 stops (spread 44 m); Whitefield 2.0 km; next cluster 13.6 km", True),
    Landmark("Wipro Electronic City", ("wipro electronic city", "wipro ec"),
             "electronic_city", 6, "6 stops (spread 365 m); Electronic City Phase 1 1.4 km; next 8.3 km", True),
    Landmark("Embassy Golf Links", ("embassy golf links",),
             "koramangala", 3, "3 stops (spread 8 m); Koramangala 2.4 km; next cluster 7.0 km", True),
    # Single-stop evidence: inactive until stronger evidence exists.
    Landmark("Prestige Technostar", ("prestige technostar",),
             "whitefield", 1, "1 stop; Brookefield 1.2 km", False),
    Landmark("Bagmane Rio", ("bagmane rio",),
             "whitefield", 1, "1 stop; Mahadevapura 1.0 km", False),
    Landmark("Infosys Electronic City", ("infosys electronic city", "infosys ec"),
             "electronic_city", 1, "1 stop; Electronic City Phase 1 0.2 km", False),
)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def active_landmarks() -> tuple[Landmark, ...]:
    if not LANDMARKS_ENABLED:
        return ()
    return tuple(lm for lm in LANDMARKS if lm.active)


def find_landmark(phrase: str, prefix: bool = False) -> Landmark | None:
    """The active landmark a phrase names: exactly, or (``prefix``) at its start.

    Longest alias first, so "manyata tech park" wins over "manyata"."""
    text = _norm(phrase)
    if not text:
        return None
    pairs = sorted(((a, lm) for lm in active_landmarks() for a in lm.aliases), key=lambda p: -len(p[0]))
    for alias, lm in pairs:
        if text == alias or text == _norm(lm.canonical):
            return lm
        if prefix and (text.startswith(alias + " ")):
            return lm
    return None
