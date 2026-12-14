from typing import Literal

from pydantic import BaseModel, Field, model_validator

Priority = Literal["affordable", "choices", "active", "quiet"]


class RecommendationRequest(BaseModel):
    min_budget: float = Field(ge=0, le=10_000_000)
    max_budget: float = Field(gt=0, le=10_000_000)
    user_type: str | None = Field(default=None, max_length=40)
    office_locality: str | None = Field(default=None, max_length=100)
    # The engine uses one priority. When it is omitted, the older boolean
    # flag decides: affordable if prioritize_affordability, otherwise choices.
    priority: Priority | None = None
    prioritize_affordability: bool = False
    # Accepted for backward compatibility; the engine has never used these.
    prioritize_commute: bool = False
    prioritize_lifestyle: bool = False
    prioritize_family: bool = False
    limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def _budget_order(self) -> "RecommendationRequest":
        if self.min_budget > self.max_budget:
            raise ValueError("min_budget must not exceed max_budget")
        return self

    def resolved_priority(self) -> str:
        if self.priority:
            return self.priority
        return "affordable" if self.prioritize_affordability else "choices"
