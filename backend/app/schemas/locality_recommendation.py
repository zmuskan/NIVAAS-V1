from typing import Any

from pydantic import BaseModel


class ScoreComponent(BaseModel):
    """One term of the match score: points = input x weight."""

    key: str
    label: str
    input: float
    weight: float
    points: float
    detail: str


class LocalityRecommendationResponse(BaseModel):
    locality: str
    min_rent: float
    avg_rent: float
    max_rent: float
    listing_count: int
    highlights: list[str] = []
    inventory_score: float
    density_score: float
    final_score: float  # the match score (0-100); kept under this name for API compatibility
    student_score: float
    family_score: float
    rent_score: float
    match_reason: str
    affordability_score: float
    commute_bonus: float
    # Additive (v3)
    multi_priorities: list[str] = []
    max_priorities: int = 1
    match_labels: list[dict[str, Any]] = []
    lifestyle_labels: dict[str, dict[str, str]] = {}
    similarity_score: float
    rank: int | None = None
    platform_score: float | None = None  # the locality's stored final_score feature
    uncapped_score: float | None = None
    score_components: list[ScoreComponent] = []
    # Additive (v3): consumer presentation, computed by the engine, never by the client.
    match_label: str | None = None             # Strong match | Good match | Worth a look
    explanation: str | None = None             # one sentence from the same numbers as the score
    lifestyle_highlights: list[dict[str, Any]] = []   # amenity_profile.Highlight
    amenity_measured: bool = False
    distance_km: float | None = None           # straight line from a located destination
    priority_fits: dict[str, float | None] = {}


class LocalityRecommendationListResponse(BaseModel):
    items: list[LocalityRecommendationResponse]
    total: int
    candidates: int | None = None  # localities that passed the budget and inventory filters
    work_area_group: str | None = None
    not_considered: list[str] = []
    # Additive (v3)
    destination: dict[str, Any] | None = None   # places.Destination: id, text, name, state, note, ...
    priorities: list[str] | None = None


class WorkArea(BaseModel):
    key: str
    label: str
    localities: list[str]


class RecommendationOptions(BaseModel):
    """The inputs the engine understands and the rules it applies, so clients
    never offer inert choices or restate the engine's rules themselves."""

    work_areas: list[WorkArea]
    lifestyles: list[str]
    priorities: list[str]
    weights: dict[str, float]
    not_considered: list[str]
    # What each lifestyle / priority does to the score: the engine's own term descriptions.
    lifestyle_details: dict[str, str]
    priority_details: dict[str, str]
    default_priority: str          # applied when a request sends no priority
    no_lifestyle_detail: str       # the lifestyle term when none is chosen
    neutral_fit: float
    min_listings: int              # localities with fewer listings are skipped ...
    min_listings_budget_cap: float  # ... when the budget ceiling is below this
    commute_bonus: float
    # Additive (v3)
    multi_priorities: list[str] = []
    max_priorities: int = 1
    match_labels: list[dict[str, Any]] = []
    lifestyle_labels: dict[str, dict[str, str]] = {}
