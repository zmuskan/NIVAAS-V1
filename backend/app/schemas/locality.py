"""Response models for /localities (list and detail).

They describe what backend.app.services.locality_catalog returns; the
frontend's types in src/lib/api.ts mirror them.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel

AccessStatus = Literal["ok", "zero_in_source", "missing_anchor", "low_confidence_anchor", "outside_coverage",
                       "ingestion_failed", "not_computed"]


class Highlight(BaseModel):
    """A measured amenity fact; ``label`` is the consumer label when the locality earns it."""

    category: str
    label: Optional[str]
    fact: str


class AmenityFact(BaseModel):
    category: str
    title: str
    fact: Optional[str]      # None when not measured: "not yet mapped", never zero
    measured: bool
    label: Optional[str]


class LocalitySummary(BaseModel):
    locality: str
    avg_rent: Optional[float]
    listing_count: Optional[int]
    overall_score: Optional[float]  # legacy, kept for API compatibility
    final_score: Optional[float]
    final_rank: Optional[int]
    rank_total: int
    reliable_sample: bool
    has_location: bool
    nearest_metro_station_m: Optional[float]
    hospitals_2km: Optional[float]
    supermarkets_1km: Optional[float]
    parks_1km: Optional[float]
    # Additive (v3)
    amenity_measured: bool = False
    lifestyle_labels: list[str] = []
    highlights: list[Highlight] = []
    has_anchor: bool = False


class LocalityListResponse(BaseModel):
    items: list[LocalitySummary]
    total: int
    # A locality with fewer listings has `reliable_sample` false.
    min_reliable_listings: int


class ScoreTerm(BaseModel):
    feature: str
    weight: float
    value: Optional[float]
    points: Optional[float]


class AccessFeature(BaseModel):
    feature: str
    topic: str
    label: str
    unit: str
    value: Optional[float]
    status: AccessStatus
    reason: Optional[str]
    as_of: Optional[str]


class LocalityLocation(BaseModel):
    lat: float
    lon: float
    confidence: str
    source: str
    matched_name: str


class LocalityDetail(BaseModel):
    name: str
    min_rent: Optional[float]
    avg_rent: Optional[float]
    median_rent: Optional[float]
    max_rent: Optional[float]
    listing_count: Optional[int]
    property_count: Optional[int]
    reliable_sample: bool
    min_reliable_listings: int
    overall_score: Optional[float]
    final_score: Optional[float]
    final_rank: Optional[int]
    rank_total: int
    rent_score: Optional[float]
    inventory_score: Optional[float]
    density_score: Optional[float]
    student_score: Optional[float]
    family_score: Optional[float]
    centroid_lat: Optional[float] = None  # legacy, often absent
    centroid_lon: Optional[float] = None
    final_score_components: list[ScoreTerm]
    family_score_is_inventory_copy: bool
    # The final score in terms of the three base scores, when the family score
    # is a copy of the inventory score (e.g. {"rent_score": 0.405, ...}); else null.
    final_score_expansion: Optional[dict[str, float]]
    accessibility: list[AccessFeature]
    location: Optional[LocalityLocation]
    features_computed_at: Optional[str]
    # Additive (v3)
    location_origin: Optional[Literal["database", "file"]] = None
    location_verified_at: Optional[str] = None
    amenity_measured: bool = False
    amenities_as_of: Optional[str] = None
    lifestyle_labels: list[str] = []
    highlights: list[Highlight] = []
    amenity_facts: list[AmenityFact] = []


class AmenityItem(BaseModel):
    name: Optional[str]      # None: mapped without a name
    kind: str
    lat: float
    lon: float
    distance_m: int          # straight line from the reference point
    osm: Optional[str]


class AmenityCategory(BaseModel):
    key: str
    label: str
    noun: str
    count_within_radius: int
    items: list[AmenityItem]


class NearbyAmenities(BaseModel):
    locality: str
    available: bool
    unavailable_reason: Optional[str]
    anchor: Optional[LocalityLocation]
    anchor_origin: Optional[Literal["database", "file"]]
    radius_m: int
    categories: list[AmenityCategory]
    amenity_measured: bool
    source: str
    attribution: str
    note: str
