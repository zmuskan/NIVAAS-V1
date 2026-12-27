from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from backend.app.config import settings
from backend.app.database import (
    check_connection,
    close_pool,
    init_pool,
)

from backend.app.api.locality import router as locality_router
from backend.app.api.analytics import router as analytics_router
from backend.app.api.nivbot import router as nivbot_router
from backend.app.api.data_status import router as data_status_router
from backend.app.api.property import router as property_router
from backend.app.api.recommendation import router as recommendation_router
from backend.app.api.similar import router as similar_router
from backend.app.api.locality_profile import router as locality_profile_router
from backend.app.api.places import router as places_router


logging.basicConfig(
    level=settings.LOG_LEVEL,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info("Starting NIVAAS Backend...")

    init_pool()

    yield

    logger.info("Shutting down NIVAAS Backend...")

    close_pool()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    lifespan=lifespan,
)


# -----------------------------------------------------
# CORS
# -----------------------------------------------------

# The API is public and read-only: no cookies or auth headers, so no
# credentialed CORS. Override the origin list with CORS_ORIGINS='["https://..."]'.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Log the detail server-side; never return exception text to clients.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


# -----------------------------------------------------
# Request size guard for the chat endpoint
# -----------------------------------------------------

@app.middleware("http")
async def limit_nivbot_body(request: Request, call_next):
    if request.url.path.startswith("/nivbot") and request.method == "POST":
        length = request.headers.get("content-length")
        if length is None or not length.isdigit() or int(length) > settings.NIVBOT_MAX_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request body too large or missing Content-Length."},
            )
    return await call_next(request)


# -----------------------------------------------------
# Health Routes
# -----------------------------------------------------

@app.get("/")
def root():

    return {
        "message": "Welcome to NIVAAS Backend"
    }


@app.get("/health")
def health():

    return {
        "status": "healthy",
        "database": check_connection(),
    }


# -----------------------------------------------------
# Routers
# -----------------------------------------------------

app.include_router(locality_router)

app.include_router(analytics_router)

app.include_router(property_router)

app.include_router(recommendation_router)

app.include_router(similar_router)

app.include_router(locality_profile_router)

app.include_router(nivbot_router)

app.include_router(data_status_router)

app.include_router(places_router)
