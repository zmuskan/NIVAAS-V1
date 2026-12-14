from fastapi import APIRouter, HTTPException

from backend.app.database import get_connection
from backend.app.services.locality_catalog import list_localities, locality_detail

router = APIRouter(
    prefix="/localities",
    tags=["localities"],
)


@router.get("")
def get_all_localities():
    """Every scored locality with rent, listings, NIVAAS score and rank, and
    four headline accessibility values (null when not measured)."""
    with get_connection() as conn:
        items = list_localities(conn)
    return {"items": items, "total": len(items)}


@router.get("/{locality_name}")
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
