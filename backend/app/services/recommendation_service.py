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

Accessibility features (metro, hospitals, parks, ...) are not inputs of the
legacy single-``priority`` request; see docs/06_URBAN_INTELLIGENCE.md for why.

Two-priority requests (``priorities``, additive, v3) change only the priority
term, never its weight or any other term:

    priority fit = mean(fit of each chosen priority), where
      affordable              -> rent score (as before)
      food | parks | essentials -> mean percentile, among measured localities, of the
                                 priority's mapped-amenity features (amenity_profile);
                                 neutral 50 when the locality is not measured
      commute                 -> contributes nothing: the existing work-area bonus already
                                 represents it, so commute + X uses X alone and
                                 commute alone uses the neutral 50
      choices | active | quiet -> as before (kept for compatibility)
    no priority at all        -> neutral 50

Destinations (additive): a resolved destination in a work-area group gets the
existing bonus under the existing rule. A geocoded destination outside every
group gets no bonus: its straight-line distance is reported, not scored
(distance-based scoring is under review; docs/analysis/RANKING_SIMULATION.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.services.amenity_profile import AMENITY_PRIORITIES, AMENITY_PRIORITY_NOUN, AmenityIndex
from backend.app.services.anchors import Anchor, haversine_m
from backend.app.services.landmarks import find_landmark
from backend.app.services.rent_data import DATASET_PUBLISHED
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
# The two-priority questionnaire (v3). "commute" is represented by the work-area bonus.
MULTI_PRIORITIES = ("affordable", "commute", "food", "parks", "essentials")
MAX_PRIORITIES = 2

# Consumer match labels on the capped match score (never shown as a number by default).
MATCH_LABELS = ((85.0, "Strong match"), (70.0, "Good match"), (0.0, "Worth a look"))


def not_considered_for(priorities: list[str]) -> list[str]:
    """What a two-priority request leaves out: the amenities the user did not choose, and the rest."""
    chosen = [AMENITY_PRIORITY_NOUN[p].split(" (")[0] for p in priorities if p in AMENITY_PRIORITIES]
    amenity = ("Metro, bus, hospitals, schools, parks, groceries and other amenities" if not chosen else
               "Mapped amenities other than " + _join(chosen))
    return [
        "Travel time or road distance to work (only the work-area group bonus)",
        amenity,
        "Safety, water supply, traffic, noise and air quality",
        "Individual listing details such as BHK or furnishing",
    ]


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


def multi_priority_fit(s: _Scores, priorities: list[str], locality: str,
                       amenities: AmenityIndex | None) -> tuple[float, str, dict[str, float | None]]:
    """The priority term's input for a two-priority request (see the module docstring).

    Returns (fit, detail, {priority: its own fit, None when unmeasured or commute})."""
    parts: list[tuple[str, float, str]] = []
    each: dict[str, float | None] = {}
    for p in priorities:
        if p == "commute":
            each[p] = None
            continue
        if p in AMENITY_PRIORITIES:
            fit = amenities.priority_fit(p, locality) if amenities else None
            each[p] = fit
            if fit is None:
                parts.append((p, NEUTRAL, f"{AMENITY_PRIORITY_NOUN[p]} not yet mapped (neutral {NEUTRAL:g})"))
            else:
                parts.append((p, fit, f"{AMENITY_PRIORITY_NOUN[p]} percentile {fit:g}"))
        else:
            value, detail = priority_fit(s, p)
            each[p] = round(value, 2)
            parts.append((p, value, detail))
    if not parts:
        reason = ("work area only: the work-area bonus represents it" if priorities
                  else "no priority given")
        return NEUTRAL, f"{reason} (neutral {NEUTRAL:g})", each
    fit = sum(v for _, v, _ in parts) / len(parts)
    detail = parts[0][2] if len(parts) == 1 else "mean of " + " and ".join(d for _, _, d in parts)
    return fit, detail, each


def match_label(score: float) -> str:
    return next(label for threshold, label in MATCH_LABELS if score >= threshold)


def _inr(n: float) -> str:
    return f"₹{int(round(n / 100.0)) * 100:,}"


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def explain(locality: str, avg_rent: float, min_budget: float, max_budget: float, s: _Scores, bonus: float,
            cluster: str | None, priorities: list[str], fits: dict[str, float | None],
            distance_m: float | None, destination_name: str | None) -> str:
    """One plain sentence on why this locality matches, from the same numbers as the score."""
    if min_budget <= avg_rent <= max_budget:
        parts = [f"typical asking rent of about {_inr(avg_rent)} a month in the {DATASET_PUBLISHED} data fits your budget"]
    elif avg_rent < min_budget:
        parts = [f"typical asking rent of about {_inr(avg_rent)} a month in the {DATASET_PUBLISHED} data is below your range"]
    else:
        parts = [f"typical asking rent of about {_inr(avg_rent)} a month in the {DATASET_PUBLISHED} data is above your range"]
    if bonus and cluster:
        parts.append(f"it is in the {WORK_CLUSTER_LABELS[cluster]} work-area group")
    elif distance_m is not None and destination_name:
        km = distance_m / 1000
        parts.append(f"it is about {km:.1f} km from {destination_name} in a straight line")
    for p in priorities:
        if p == "affordable":
            r = s.rent
            parts.append("rent is lower than most localities NIVAAS scores" if r >= 70 else
                         "rent is around the middle of the localities NIVAAS scores" if r >= 40 else
                         "rent is higher than most localities NIVAAS scores")
        elif p in AMENITY_PRIORITIES:
            fit, noun = fits.get(p), AMENITY_PRIORITY_NOUN[p]
            short = noun.split(" (")[0]
            parts.append(f"{short} are not yet mapped here" if fit is None else
                         f"it has more mapped {short} nearby than most localities" if fit >= 70 else
                         f"it has about as many mapped {short} nearby as a typical locality" if fit >= 40 else
                         f"it has fewer mapped {short} nearby than most localities")
    text = _join(parts) + "."
    return text[0].upper() + text[1:]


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
        *,
        priorities: list[str] | None = None,
        destination: Any = None,            # places.Destination, already re-resolved by the server
        amenities: AmenityIndex | None = None,
        anchors: dict[str, Anchor] | None = None,
    ) -> LocalityRecommendationListResponse:
        lifestyle = (lifestyle or "").lower()
        priority = priority or ""
        if destination is not None:
            cluster = destination.cluster if destination.state == "group_match" else None
        else:
            cluster = resolve_work_cluster(work)
        cluster_members = set(WORK_CLUSTERS[cluster]) if cluster else set()
        point = (destination.lat, destination.lon) if destination is not None and destination.has_point else None
        chosen = list(dict.fromkeys(priorities)) if priorities is not None else None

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
            if chosen is None:
                prio, prio_detail = priority_fit(s, priority)
                fits: dict[str, float | None] = {}
            else:
                prio, prio_detail, fits = multi_priority_fit(s, chosen, locality, amenities)
            bonus = COMMUTE_BONUS if locality in cluster_members else 0
            anchor = anchors.get(locality) if anchors else None
            distance_m = (haversine_m(point[0], point[1], anchor.lat, anchor.lon)
                          if point is not None and anchor is not None else None)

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
                match_label=match_label(score),
                explanation=explain(locality, avg_rent, min_budget, max_budget, s, bonus, cluster,
                                    chosen if chosen is not None else ([priority] if priority else []),
                                    fits, distance_m, destination.name if destination is not None else None),
                lifestyle_highlights=([h.as_dict() for h in amenities.highlights(locality, lifestyle, chosen or [])]
                                      if amenities else []),
                amenity_measured=amenities.measured(locality) if amenities else False,
                distance_km=round(distance_m / 1000, 1) if distance_m is not None else None,
                priority_fits=fits,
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
            not_considered=NOT_CONSIDERED if chosen is None else not_considered_for(chosen),
            destination=destination.as_dict(WORK_CLUSTER_LABELS) if destination is not None else None,
            priorities=chosen,
        )
