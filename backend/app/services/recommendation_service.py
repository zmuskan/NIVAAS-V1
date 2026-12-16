"""NIVAAS recommendation engine.

Scores every locality whose average asking rent lies in the requested budget
range and returns the best matches. The arithmetic below is the deployed
engine's; this module only names its parts and reports them, so that every
recommendation can be explained factor by factor.

match score = 0.25 x platform score (final_score)
            + 0.20 x lifestyle fit
            + 0.25 x priority fit
            + 0.20 x budget fit
            + 0.10 x inventory score
            + 35   if the locality is in the user's work-area group
            (capped to 0..100), then
            + 5 x cosine similarity of the locality's profile vector to an
              ideal [100, 100, 100] (capped to 0..100 again)

Accessibility features (metro, hospitals, parks, ...) are deliberately not
inputs; see docs/06_URBAN_INTELLIGENCE.md for why.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.landmarks import find_landmark
from backend.app.schemas.locality_recommendation import (
    LocalityRecommendationListResponse,
    LocalityRecommendationResponse,
    ScoreComponent,
)
from backend.app.services.similarity_service import get_similarity

# Localities that share a commute area. A locality in the same group as the
# user's workplace gets COMMUTE_BONUS points. This is a coarse proxy, not a
# travel-time calculation.
WORK_CLUSTERS: dict[str, list[str]] = {
    "whitefield": ["Whitefield", "Whitefield Hope Farm Junction", "Kadugodi", "Mahadevapura",
                   "Krishnarajapura", "Brookefield", "Itpl"],
    "electronic_city": ["Electronics City", "Electronic City Phase 1"],
    "koramangala": ["Koramangala", "Hsr Layout", "Btm Layout"],
    "hebbal": ["Hebbal", "Nagawara", "Hbr Layout", "Thanisandra"],
}
WORK_CLUSTER_LABELS = {
    "whitefield": "Whitefield", "electronic_city": "Electronic City",
    "koramangala": "Koramangala / HSR / BTM", "hebbal": "Hebbal",
}

WEIGHTS = {"platform": 0.25, "lifestyle": 0.20, "priority": 0.25, "budget": 0.20, "inventory": 0.10}
COMMUTE_BONUS = 35
SIMILARITY_POINTS = 5
NEUTRAL = 50.0                 # lifestyle / priority fit when the user gave none
MIN_LISTINGS = 5               # localities with fewer listings are skipped ...
MIN_LISTINGS_BUDGET_CAP = 60000  # ... unless the budget ceiling is at least this

NOT_CONSIDERED = [
    "Travel time or distance to work (only the work-area group bonus above)",
    "Metro, bus, hospitals, schools, parks, groceries and other amenities",
    "Safety, water supply, traffic and air quality",
    "Individual listing details such as BHK or furnishing",
]

LIFESTYLES = ("student", "family", "couple", "professional", "young professional")
PRIORITIES = ("affordable", "choices", "active", "quiet")


def resolve_work_cluster(work: str) -> str | None:
    """Work-area group for a cluster key ("electronic_city"), member name ("Electronics City")
    or active workplace landmark ("Manyata Tech Park")."""
    text = (work or "").strip().lower()
    if not text:
        return None
    key = text.replace(" ", "_")
    if key in WORK_CLUSTERS:
        return key
    for cluster, members in WORK_CLUSTERS.items():
        if any(text == m.lower() for m in members):
            return cluster
    # Curated workplace landmarks (active, multi-stop evidence only): see services/landmarks.py.
    landmark = find_landmark(text)
    return landmark.cluster if landmark else None


@dataclass(frozen=True)
class _Scores:
    final: float
    student: float
    family: float
    inventory: float
    density: float
    rent: float

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "_Scores":
        # Missing feature values count as 0 (deployed behaviour); capped at 100.
        def get(name: str) -> float:
            return min(float(row.get(name) or 0), 100)

        return cls(get("final_score"), get("student_score"), get("family_score"),
                   get("inventory_score"), get("density_score"), get("rent_score"))


def term_scores(**values: float) -> _Scores:
    """Locality scores for describing the engine's terms without a locality (all 0 unless given)."""
    fields = ("final", "student", "family", "inventory", "density", "rent")
    return _Scores(**{f: float(values.get(f, 0.0)) for f in fields})


def budget_fit(avg_rent: float, min_budget: float, max_budget: float) -> float:
    if min_budget <= avg_rent <= max_budget:
        return 100.0
    if avg_rent < min_budget:
        return max(60.0, 100 - ((min_budget - avg_rent) / min_budget) * 40)
    return max(0.0, 100 - ((avg_rent - max_budget) / max_budget) * 100)


def lifestyle_fit(s: _Scores, lifestyle: str) -> tuple[float, str]:
    match lifestyle:
        case "student":
            return s.student, "student score (70% rent score + 30% inventory score)"
        case "family":
            return s.family, "family score (currently equal to the inventory score)"
        case "couple":
            return s.family * 0.5 + s.density * 0.5, "50% family score + 50% rental-activity score"
        case "young professional" | "professional":
            return s.density * 0.60 + s.inventory * 0.40, "60% rental-activity score + 40% inventory score"
    return NEUTRAL, "no lifestyle given (neutral 50)"


def priority_fit(s: _Scores, priority: str) -> tuple[float, str]:
    match priority:
        case "affordable":
            return s.rent, "rent score"
        case "choices":
            return s.inventory, "inventory score"
        case "active":
            return s.density, "rental-activity score"
        case "quiet":
            return 100 - s.density, "100 minus rental-activity score"
    return NEUTRAL, "no priority given (neutral 50)"


def profile_vector(s: _Scores, lifestyle: str) -> list[float]:
    if lifestyle == "student":
        return [s.student, s.rent, s.inventory]
    if lifestyle == "family":
        return [s.family, s.rent, s.inventory]
    return [s.density, s.rent, s.inventory]


def highlights_for(avg_rent: float, s: _Scores, min_budget: float, max_budget: float,
                   near_work: bool, lifestyle: str) -> list[str]:
    out = ["Near Work"] if near_work else []
    if min_budget <= avg_rent <= max_budget:
        out.append("Within Budget")
    elif avg_rent < min_budget:
        out.append("Below Budget")
    else:
        out.append("Above Budget")
    if s.inventory >= 60:
        out.append("Many Listings")
    if s.density >= 70:
        out.append("Active Area")
    elif s.density <= 35:
        out.append("Quiet Area")
    if lifestyle == "student":
        out.append("Student Friendly")
    elif lifestyle == "family":
        out.append("Family Friendly")
    return out


class RecommendationService:
    def __init__(self, repository: RecommendationRepository):
        self.repository = repository

    def recommend(
        self,
        min_budget: float,
        max_budget: float,
        work: str,
        priority: str,
        lifestyle: str,
        bhk: int | None,  # accepted for API compatibility; not used in scoring
        limit: int,
    ) -> LocalityRecommendationListResponse:
        lifestyle = (lifestyle or "").lower()
        priority = priority or ""
        cluster = resolve_work_cluster(work)
        cluster_members = set(WORK_CLUSTERS[cluster]) if cluster else set()

        scored: list[tuple[float, float, str, LocalityRecommendationResponse]] = []
        for row in self.repository.fetch_candidates(min_budget, max_budget):
            locality = row["locality"]
            avg_rent = float(row["avg_rent"])
            listing_count = int(row["listing_count"])
            if max_budget < MIN_LISTINGS_BUDGET_CAP and listing_count < MIN_LISTINGS:
                continue

            s = _Scores.from_row(row)
            fit = budget_fit(avg_rent, min_budget, max_budget)
            life, life_detail = lifestyle_fit(s, lifestyle)
            prio, prio_detail = priority_fit(s, priority)
            bonus = COMMUTE_BONUS if locality in cluster_members else 0

            weighted = (s.final * WEIGHTS["platform"] + life * WEIGHTS["lifestyle"] + prio * WEIGHTS["priority"]
                        + fit * WEIGHTS["budget"] + s.inventory * WEIGHTS["inventory"])
            base = max(0, min(round(weighted + bonus, 2), 100))
            similarity = get_similarity([100, 100, 100], profile_vector(s, lifestyle))
            score = max(0, min(round(base + similarity * SIMILARITY_POINTS, 2), 100))
            uncapped = weighted + bonus + similarity * SIMILARITY_POINTS

            components = [
                ScoreComponent(key="platform", label="Platform score", input=round(s.final, 2),
                               weight=WEIGHTS["platform"], points=round(s.final * WEIGHTS["platform"], 2),
                               detail="NIVAAS final score for the locality"),
                ScoreComponent(key="lifestyle", label="Lifestyle fit", input=round(life, 2),
                               weight=WEIGHTS["lifestyle"], points=round(life * WEIGHTS["lifestyle"], 2),
                               detail=life_detail),
                ScoreComponent(key="priority", label="Priority fit", input=round(prio, 2),
                               weight=WEIGHTS["priority"], points=round(prio * WEIGHTS["priority"], 2),
                               detail=prio_detail),
                ScoreComponent(key="budget", label="Budget fit", input=round(fit, 2),
                               weight=WEIGHTS["budget"], points=round(fit * WEIGHTS["budget"], 2),
                               detail="100 when the average rent is inside your range"),
                ScoreComponent(key="inventory", label="Listing inventory", input=round(s.inventory, 2),
                               weight=WEIGHTS["inventory"], points=round(s.inventory * WEIGHTS["inventory"], 2),
                               detail="3 points per listing, up to 100"),
                ScoreComponent(key="work_area", label="Work-area group", input=float(bonus), weight=1.0,
                               points=float(bonus),
                               detail=(f"in the {WORK_CLUSTER_LABELS[cluster]} group" if bonus
                                       else "not in your work-area group" if cluster
                                       else "no recognised work area given")),
                ScoreComponent(key="similarity", label="Profile similarity", input=round(similarity * 100, 2),
                               weight=SIMILARITY_POINTS / 100, points=round(similarity * SIMILARITY_POINTS, 2),
                               detail="how evenly the locality scores on the profile dimensions"),
            ]
            highlights = highlights_for(avg_rent, s, min_budget, max_budget, bool(bonus), lifestyle)
            item = LocalityRecommendationResponse(
                locality=locality,
                min_rent=float(row["min_rent"]),
                avg_rent=avg_rent,
                max_rent=float(row["max_rent"]),
                listing_count=listing_count,
                highlights=highlights,
                inventory_score=round(s.inventory, 2),
                density_score=round(s.density, 2),
                final_score=round(score, 2),
                student_score=round(s.student, 2),
                family_score=round(s.family, 2),
                rent_score=round(s.rent, 2),
                similarity_score=round(similarity * 100, 2),
                affordability_score=round(fit, 2),
                commute_bonus=bonus,
                match_reason=highlights[0],
                platform_score=round(s.final, 2),
                uncapped_score=round(uncapped, 2),
                score_components=components,
            )
            scored.append((score, uncapped, locality, item))

        # Highest score first. Scores are capped at 100, so exact ties are
        # broken by the uncapped score, then by name, which keeps the order
        # deterministic regardless of database row order.
        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        items = []
        for rank, (_, _, _, item) in enumerate(scored[:limit], start=1):
            item.rank = rank
            items.append(item)
        return LocalityRecommendationListResponse(
            items=items,
            total=len(items),
            candidates=len(scored),
            work_area_group=WORK_CLUSTER_LABELS.get(cluster) if cluster else None,
            not_considered=NOT_CONSIDERED,
        )
