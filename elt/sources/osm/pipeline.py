from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from psycopg import Connection

from elt.common.config import Settings
from elt.common.database import get_connection
from elt.sources.osm.client import BoundingBox, OverpassClient
from elt.sources.osm.mapping import CATEGORIES, CATEGORY_BY_TYPE
from elt.sources.osm.normalizer import normalize_element
from elt.sources.osm.repository import AmenityRepository


logger = logging.getLogger(__name__)

PIPELINE_NAME = "osm_bengaluru_amenity_ingestion"
CACHE_DIR = Path("data/raw/osm")

# Extra margin around the city so that radius features of localities near
# the edge still see amenities just outside it (largest radius is 2 km).
BBOX_MARGIN_DEG = 0.025  # ~2.7 km


@dataclass(slots=True)
class PipelineResult:
    fetched: int = 0
    normalized: int = 0
    skipped: int = 0
    persisted: int = 0
    categories: dict[str, dict] = field(default_factory=dict)
    status: str = "completed"
    pipeline_run_id: str | None = None


def coverage_bbox(connection: Connection) -> tuple[BoundingBox, str]:
    """Bounding box of the official ward polygons, plus a margin."""
    for source, sql in (
        ("core.admin_ward", "SELECT ST_Extent(geometry) FROM core.admin_ward"),
        ("core.locality ward boundaries",
         "SELECT ST_Extent(boundary) FROM core.locality WHERE NOT ST_IsEmpty(boundary)"),
    ):
        exists = connection.execute("SELECT to_regclass(%s)", (source.split()[0],)).fetchone()[0]
        if not exists:
            continue
        row = connection.execute(
            f"SELECT ST_YMin(e), ST_XMin(e), ST_YMax(e), ST_XMax(e) FROM ({sql}) t(e)"
        ).fetchone()
        if row and row[0] is not None:
            s, w, n, e = (float(v) for v in row)
            return BoundingBox(s - BBOX_MARGIN_DEG, w - BBOX_MARGIN_DEG,
                               n + BBOX_MARGIN_DEG, e + BBOX_MARGIN_DEG), source
    raise RuntimeError("No ward geometry loaded; run `python -m elt.sources.wards` first.")


def _start_run(connection: Connection, details: dict) -> str:
    row = connection.execute(
        """
        INSERT INTO metadata.pipeline_run (pipeline_name, status, details)
        VALUES (%s, 'running', %s::jsonb)
        RETURNING pipeline_run_id
        """,
        (PIPELINE_NAME, json.dumps(details)),
    ).fetchone()
    if row is None:
        raise RuntimeError("Failed to create pipeline run.")
    return str(row[0])


def _finish_run(connection: Connection, run_id: str, status: str, duration: float, details: dict) -> None:
    connection.execute(
        """
        UPDATE metadata.pipeline_run
        SET completed_at = NOW(), status = %s, duration_seconds = %s, details = %s::jsonb
        WHERE pipeline_run_id = %s
        """,
        (status, round(duration, 3), json.dumps(details), run_id),
    )


def run_osm_pipeline(
    settings: Settings,
    *,
    categories: list[str] | None = None,
    use_cache: bool = False,
    cache_dir: Path = CACHE_DIR,
) -> PipelineResult:
    """Ingest each amenity category independently.

    A category whose fetch fails is recorded as failed and its existing rows
    are left untouched; the feature pipeline then reports features of that
    category as ``ingestion_failed`` instead of computing zeros.
    """
    started = time.monotonic()
    selected = [CATEGORY_BY_TYPE[c] for c in categories] if categories else list(CATEGORIES)

    with get_connection(settings) as connection:
        bbox, bbox_source = coverage_bbox(connection)
        details: dict = {
            "source": "OpenStreetMap via Overpass API",
            "endpoint": settings.overpass_url,
            "bbox": bbox.as_dict(),
            "bbox_source": bbox_source,
            "categories": {},
        }
        run_id = _start_run(connection, details)

    result = PipelineResult(pipeline_run_id=run_id)
    client = OverpassClient(settings, cache_dir=cache_dir)
    bbox_tuple = (bbox.south, bbox.west, bbox.north, bbox.east)

    for category in selected:
        stats: dict = {"status": "failed"}
        try:
            response = client.fetch(category, bbox, use_cache=use_cache)
            records = [
                rec for rec in (
                    normalize_element(el, expected_type=category.amenity_type, bbox=bbox_tuple)
                    for el in response.elements
                ) if rec is not None
            ]
            with get_connection(settings) as connection:
                counts = AmenityRepository(connection).upsert_many(records, pipeline_run_id=run_id)
            stats = {
                "status": "completed",
                "fetched": len(response.elements),
                "normalized": len(records),
                "skipped": len(response.elements) - len(records),
                "persisted": counts.processed,
                "inserted": counts.inserted,
                "updated": counts.updated,
                "with_footprint": sum(1 for r in records if r.footprint),
                "named": sum(1 for r in records if r.name),
                "osm_base": response.osm_base,
                "fetched_at": response.fetched_at,
                "from_cache": response.from_cache,
            }
            result.fetched += stats["fetched"]
            result.normalized += stats["normalized"]
            result.skipped += stats["skipped"]
            result.persisted += stats["persisted"]
            logger.info("%s: %s", category.amenity_type, stats)
        except Exception as exc:  # noqa: BLE001 - recorded per category, run continues
            stats = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:500]}
            logger.exception("Category %s failed", category.amenity_type)

        result.categories[category.amenity_type] = stats
        details["categories"][category.amenity_type] = stats
        # persist progress after every category so a crash keeps what was done
        with get_connection(settings) as connection:
            connection.execute(
                "UPDATE metadata.pipeline_run SET details = %s::jsonb WHERE pipeline_run_id = %s",
                (json.dumps(details), run_id),
            )

    statuses = {c["status"] for c in result.categories.values()}
    result.status = ("completed" if statuses == {"completed"}
                     else "failed" if statuses == {"failed"} else "partial")
    with get_connection(settings) as connection:
        _finish_run(connection, run_id, result.status, time.monotonic() - started, details)
    return result
