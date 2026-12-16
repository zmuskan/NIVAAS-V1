from fastapi import APIRouter

from backend.app.database import get_connection
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.schemas.locality_recommendation import LocalityRecommendationListResponse, RecommendationOptions
from backend.app.schemas.recommendation_request import RecommendationRequest
from backend.app.services.recommendation_service import (
    COMMUTE_BONUS,
    LIFESTYLES,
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
        return service.recommend(
            min_budget=request.min_budget,
            max_budget=request.max_budget,
            work=request.office_locality or "",
            priority=request.resolved_priority(),
            lifestyle=request.user_type or "",
            bhk=None,
            limit=request.limit,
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
    }
