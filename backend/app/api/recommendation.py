from fastapi import APIRouter

from backend.app.database import get_connection
from backend.app.repositories.recommendation_repository import RecommendationRepository
from backend.app.schemas.locality_recommendation import LocalityRecommendationListResponse
from backend.app.schemas.recommendation_request import RecommendationRequest
from backend.app.services.recommendation_service import (
    LIFESTYLES,
    NOT_CONSIDERED,
    PRIORITIES,
    WEIGHTS,
    WORK_CLUSTER_LABELS,
    WORK_CLUSTERS,
    RecommendationService,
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


@router.get("/options")
def recommendation_options() -> dict:
    """The inputs the engine understands, so clients never offer inert choices."""
    return {
        "work_areas": [
            {"key": key, "label": WORK_CLUSTER_LABELS[key], "localities": members}
            for key, members in WORK_CLUSTERS.items()
        ],
        "lifestyles": list(LIFESTYLES),
        "priorities": list(PRIORITIES),
        "weights": WEIGHTS,
        "not_considered": NOT_CONSIDERED,
    }
