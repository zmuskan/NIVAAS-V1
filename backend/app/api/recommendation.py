from fastapi import APIRouter

from backend.app.database import get_connection
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.schemas.locality_recommendation import LocalityRecommendationListResponse, RecommendationOptions
from backend.app.schemas.recommendation_request import RecommendationRequest
from backend.app.services.amenity_profile import CATEGORIES, load_index
from backend.app.services.anchors import load_anchors
from backend.app.services.places import resolve_destination
from backend.app.services.recommendation_service import (
    COMMUTE_BONUS,
    LIFESTYLES,
    MATCH_LABELS,
    MAX_PRIORITIES,
    MULTI_PRIORITIES,
    MIN_LISTINGS,
    MIN_LISTINGS_BUDGET_CAP,
    NEUTRAL,
    NOT_CONSIDERED,
    PRIORITIES,
    WEIGHTS,
    WORK_CLUSTER_LABELS,
    WORK_CLUSTERS,
    RecommendationService,
    lifestyle_fit,
    priority_fit,
    term_scores,
)

router = APIRouter(prefix="/recommend", tags=["recommendation"])


@router.post("", response_model=LocalityRecommendationListResponse)
def get_recommendations(request: RecommendationRequest) -> LocalityRecommendationListResponse:
    with get_connection() as conn:
        service = RecommendationService(repository=RecommendationRepository(conn))
        v3 = request.priorities is not None or request.destination_id or request.destination_text
        destination = (resolve_destination(conn, request.destination_id,
                                           request.destination_text or request.office_locality)
                       if v3 else None)
        return service.recommend(
            min_budget=request.min_budget,
            max_budget=request.max_budget,
            work=request.office_locality or "",
            priority=request.resolved_priority(),
            lifestyle=request.user_type or "",
            bhk=None,
            limit=request.limit,
            priorities=request.priorities,
            destination=destination,
            # Presentation (highlights, explanations) for every request; fits only for v3 priorities.
            amenities=load_index(conn),
            anchors=load_anchors(conn),
        )


@router.get("/options", response_model=RecommendationOptions)
def recommendation_options() -> dict:
    """The inputs the engine understands, so clients never offer inert choices.

    Term descriptions come from the engine's own lifestyle_fit / priority_fit,
    the same text the score breakdown of every recommendation carries.
    """
    blank = term_scores()
    return {
        "work_areas": [
            {"key": key, "label": WORK_CLUSTER_LABELS[key], "localities": members}
            for key, members in WORK_CLUSTERS.items()
        ],
        "lifestyles": list(LIFESTYLES),
        "priorities": list(PRIORITIES),
        "weights": WEIGHTS,
        "not_considered": NOT_CONSIDERED,
        "lifestyle_details": {name: lifestyle_fit(blank, name)[1] for name in LIFESTYLES},
        "priority_details": {name: priority_fit(blank, name)[1] for name in PRIORITIES},
        "default_priority": RecommendationRequest(min_budget=0, max_budget=1).resolved_priority(),
        "no_lifestyle_detail": lifestyle_fit(blank, "")[1],
        "neutral_fit": NEUTRAL,
        "min_listings": MIN_LISTINGS,
        "min_listings_budget_cap": MIN_LISTINGS_BUDGET_CAP,
        "commute_bonus": COMMUTE_BONUS,
        # Additive (v3)
        "multi_priorities": list(MULTI_PRIORITIES),
        "max_priorities": MAX_PRIORITIES,
        "match_labels": [{"min_score": t, "label": label} for t, label in MATCH_LABELS],
        "lifestyle_labels": {k: {"label": c.label, "rule": c.rule} for k, c in CATEGORIES.items()},
    }
