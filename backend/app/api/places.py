"""Work/study destination search.

GET /places/search?q=   local catalogue only (safe to call as the user types)
GET /places/geocode?q=  OpenStreetMap Nominatim, for a search the user submitted
                        and the catalogue could not answer. Never per keystroke.

Neither endpoint stores the query. Nominatim results are cached in memory only
(see services/geocoder.py) so that the recommendation request can re-resolve
the chosen place without trusting browser-supplied coordinates.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from backend.app.api.nivbot import _client_key
from backend.app.config import settings
from backend.app.database import get_connection
from backend.app.rag.security import SlidingWindowRateLimiter, sanitize_text
from backend.app.services import geocoder as geo
from backend.app.services.places import CATALOGUE

router = APIRouter(prefix="/places", tags=["places"])

_limiter = SlidingWindowRateLimiter(settings.GEOCODE_RATE_LIMIT_PER_MINUTE)


class PlaceOut(BaseModel):
    id: str
    name: str
    place_type: str
    area: str | None
    lat: float | None
    lon: float | None
    source: str


class PlaceSearchResponse(BaseModel):
    query: str
    results: list[PlaceOut]
    geocoder_available: bool


class GeocodeResponse(BaseModel):
    query: str
    status: str                 # ok | empty | rate_limited | timeout | unavailable | disabled
    message: str | None
    results: list[PlaceOut]
    attribution: str
    disclosure: str


@router.get("/search", response_model=PlaceSearchResponse)
def search_places(q: str = Query("", max_length=120)):
    query = sanitize_text(q, 120)
    with get_connection() as conn:
        results = CATALOGUE.search(conn, query)
    return {"query": query, "results": [p.as_dict() for p in results],
            "geocoder_available": settings.GEOCODER_PROVIDER.lower() == "nominatim"}


@router.get("/geocode", response_model=GeocodeResponse)
async def geocode_place(request: Request, q: str = Query(..., min_length=2, max_length=120)):
    query = sanitize_text(q, 120)
    base = {"query": query, "attribution": geo.ATTRIBUTION, "disclosure": geo.DISCLOSURE, "results": []}
    allowed, retry_after = _limiter.allow(_client_key(request))
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many place searches in a short time. Please wait a moment.",
                            headers={"Retry-After": str(int(retry_after) + 1)})
    try:
        places = await run_in_threadpool(geo.get_geocoder().search, query)
    except geo.GeocoderError as exc:
        return base | {"status": exc.status, "message": str(exc)}
    if not places:
        return base | {"status": "empty", "message": "OpenStreetMap found no place by that name in Bengaluru."}
    return base | {"status": "ok", "message": None, "results": [p.as_dict() for p in places]}
