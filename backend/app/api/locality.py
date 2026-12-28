from fastapi import APIRouter, HTTPException, Query

from backend.app.database import get_connection
from backend.app.schemas.locality import LocalityDetail, LocalityListResponse, NearbyAmenities
from backend.app.services import amenity_profile, nearby_amenities
from backend.app.services.anchors import load_anchors
from backend.app.services.locality_catalog import (
    MIN_RELIABLE_LISTINGS,
    list_localities,
    locality_detail,
    resolve_locality,
)

router = APIRouter(
    prefix="/localities",
    tags=["localities"],
)


@router.get("", response_model=LocalityListResponse)
def get_all_localities():
    """Every scored locality with rent, listings, NIVAAS score and rank, and
    four headline accessibility values (null when not measured)."""
    with get_connection() as conn:
        items = list_localities(conn)
    return {"items": items, "total": len(items), "min_reliable_listings": MIN_RELIABLE_LISTINGS}


@router.get("/{locality_name}/amenities", response_model=NearbyAmenities)
def get_nearby_amenities(
    locality_name: str,
    categories: str = Query("", max_length=200, description="Comma-separated: metro,bus,food,grocery_pharmacy,"
                                                             "healthcare,education,parks,gyms. Empty: all."),
    radius: int = Query(nearby_amenities.DEFAULT_RADIUS_M, ge=100, le=nearby_amenities.MAX_RADIUS_M),
    limit: int = Query(nearby_amenities.DEFAULT_LIMIT, ge=1, le=nearby_amenities.MAX_LIMIT),
):
    """Read-only: mapped OpenStreetMap amenities nearest to the locality's verified
    reference point, per category, within ``radius`` metres (straight line, at most 2 km)."""
    if len(locality_name) > 150:
        raise HTTPException(status_code=404, detail="Locality not found")
    wanted = [c.strip() for c in categories.split(",") if c.strip()]
    unknown = [c for c in wanted if c not in nearby_amenities.MAP_CATEGORIES]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown amenity category: {unknown[0]}")
    with get_connection() as conn:
        match = resolve_locality(conn, locality_name)
        if match is None:
            raise HTTPException(status_code=404, detail="Locality not found")
        name = match[1]
        anchor = load_anchors(conn).get(name)
        index = amenity_profile.load_index(conn)
        measured = index.measured(name)
        base = {"locality": name, "anchor": anchor.as_location() if anchor else None,
                "anchor_origin": anchor.origin if anchor else None, "radius_m": radius, "categories": [],
                "amenity_measured": measured, "source": nearby_amenities.SOURCE,
                "attribution": nearby_amenities.ATTRIBUTION,
                "note": ("Places are those mapped in OpenStreetMap, not necessarily every facility that exists. "
                         "Distances are straight-line from the locality's reference point, not travel distance.")}
        if anchor is None:
            return base | {"available": False, "unavailable_reason":
                           "NIVAAS has no verified map location for this locality yet, so nearby places "
                           "cannot be shown."}
        if index.measured_count == 0:
            # No locality is measured (the accessibility features are not loaded, as on production before the
            # restoration): the gap is in this database, not in where the locality lies.
            return base | {"available": False, "unavailable_reason":
                           "Mapped amenity data has not been loaded into NIVAAS yet, for this or any other locality."}
        if not measured:
            return base | {"available": False, "unavailable_reason":
                           "Amenities have not been mapped around this locality yet: it lies outside the area "
                           "NIVAAS has collected OpenStreetMap data for."}
        problem = nearby_amenities.schema_problem(conn)
        if problem:
            return base | {"available": False, "unavailable_reason": problem}
        result = nearby_amenities.nearby(conn, anchor, wanted, radius, limit)
    return base | result | {"available": True, "unavailable_reason": None}


@router.get("/{locality_name}", response_model=LocalityDetail)
def get_locality(locality_name: str):
    """One locality: rent, listings, score breakdown, accessibility with
    missing-value reasons, and the verified map reference point if any.
    Accepts the exact name (any case) or its URL slug."""
    if len(locality_name) > 150:
        raise HTTPException(status_code=404, detail="Locality not found")
    with get_connection() as conn:
        detail = locality_detail(conn, locality_name)
    if detail is None:
        raise HTTPException(status_code=404, detail="Locality not found")
    return detail
