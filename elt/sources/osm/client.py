from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from elt.common.config import Settings
from elt.sources.osm.mapping import Category


logger = logging.getLogger(__name__)

USER_AGENT = "NIVAAS/1.0 (Bengaluru livability research project)"

# HTTP statuses that mean "busy, try again later" on the public Overpass
# instances; anything else (400 = bad query) is not retried.
RETRYABLE_STATUS = {429, 502, 503, 504}


class OverpassError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class BoundingBox:
    south: float
    west: float
    north: float
    east: float

    def overpass(self) -> str:
        return f"{self.south:.5f},{self.west:.5f},{self.north:.5f},{self.east:.5f}"

    def as_dict(self) -> dict[str, float]:
        return {"south": self.south, "west": self.west, "north": self.north, "east": self.east}


@dataclass(frozen=True, slots=True)
class CategoryResponse:
    category: str
    elements: list[dict[str, Any]]
    osm_base: str | None          # OSM data timestamp reported by Overpass
    fetched_at: str
    query: str
    from_cache: bool


class OverpassClient:
    """Fetches one amenity category at a time for a bounding box.

    Usage policy of the public instances (https://wiki.openstreetmap.org/wiki/Overpass_API):
    a descriptive User-Agent, few concurrent requests, back off when the
    server is busy. Requests here are sequential, spaced by
    ``pause_seconds``, retried with exponential backoff honouring
    ``Retry-After``, and every response is cached on disk so reruns do not
    query the server again.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        cache_dir: Path | None = None,
        pause_seconds: float = 5.0,
        query_timeout_seconds: int = 180,
    ) -> None:
        self._settings = settings
        self._cache_dir = cache_dir
        self._pause = pause_seconds
        self._query_timeout = query_timeout_seconds
        self._last_request = 0.0

    # ------------------------------------------------------------------
    def build_query(self, category: Category, bbox: BoundingBox) -> str:
        parts = "\n".join(f"  {sel}({bbox.overpass()});" for sel in category.selectors)
        out = "out geom tags;" if category.fetch_geometry else "out center tags;"
        return f"[out:json][timeout:{self._query_timeout}];\n(\n{parts}\n);\n{out}"

    def _cache_path(self, category: Category) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / f"overpass_{category.amenity_type}.json"

    def load_cached(self, category: Category, bbox: BoundingBox) -> CategoryResponse | None:
        path = self._cache_path(category)
        if path is None or not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("query") != self.build_query(category, bbox):
            logger.info("Cache for %s was built with a different query; ignoring it", category.amenity_type)
            return None
        return CategoryResponse(category.amenity_type, payload["elements"], payload.get("osm_base"),
                                payload["fetched_at"], payload["query"], from_cache=True)

    # ------------------------------------------------------------------
    def fetch(self, category: Category, bbox: BoundingBox, *, use_cache: bool = False) -> CategoryResponse:
        if use_cache:
            cached = self.load_cached(category, bbox)
            if cached is not None:
                logger.info("%s: %s elements from cache (%s)", category.amenity_type,
                            len(cached.elements), cached.fetched_at)
                return cached

        query = self.build_query(category, bbox)
        attempts = max(1, self._settings.overpass_max_retries)
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            wait = self._pause - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
            delay = self._settings.overpass_backoff_seconds * (2 ** (attempt - 1))
            try:
                logger.info("Overpass %s (attempt %s/%s)", category.amenity_type, attempt, attempts)
                with httpx.Client(
                    timeout=httpx.Timeout(self._query_timeout + 30, connect=15.0),
                    headers={"User-Agent": USER_AGENT},
                ) as client:
                    response = client.post(self._settings.overpass_url, data={"data": query})

                if response.status_code in RETRYABLE_STATUS:
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit():
                        delay = max(delay, float(retry_after))
                    raise OverpassError(f"HTTP {response.status_code} (server busy)")
                response.raise_for_status()

                payload = response.json()
                elements = payload.get("elements")
                if not isinstance(elements, list):
                    raise OverpassError("response has no elements list")
                # Overpass reports query timeouts/memory errors inside a 200
                # response; a partial result must not pass as complete.
                remark = payload.get("remark")
                if remark and ("runtime error" in remark.lower() or "timed out" in remark.lower()):
                    raise OverpassError(f"incomplete result: {remark[:160]}")

                result = CategoryResponse(
                    category=category.amenity_type,
                    elements=elements,
                    osm_base=(payload.get("osm3s") or {}).get("timestamp_osm_base"),
                    fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    query=query,
                    from_cache=False,
                )
                self._write_cache(category, result)
                return result

            except (httpx.HTTPError, ValueError, OverpassError) as exc:
                last_error = exc
                logger.warning("Overpass %s attempt %s failed: %s", category.amenity_type, attempt, exc)
                if attempt < attempts:
                    time.sleep(delay)

        raise OverpassError(
            f"Overpass request for {category.amenity_type} failed after {attempts} attempts"
        ) from last_error

    def _write_cache(self, category: Category, result: CategoryResponse) -> None:
        path = self._cache_path(category)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "category": result.category,
            "fetched_at": result.fetched_at,
            "osm_base": result.osm_base,
            "query": result.query,
            "attribution": "(c) OpenStreetMap contributors, ODbL 1.0",
            "elements": result.elements,
        }), encoding="utf-8")
