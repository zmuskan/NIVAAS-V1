"""Resolve a reference point for every scored locality (core.locality_anchor).

Geocoder: OpenStreetMap Nominatim through the existing
elt.sources.localities.client.LocalityClient (1 request/second, identifying
User-Agent, per the Nominatim usage policy). Every response is cached in
data/raw/osm/nominatim_cache.json, so reruns and rule changes do not query
the service again.
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psycopg import Connection

from elt.common.config import Settings
from elt.common.database import get_connection
from elt.sources.anchors.matching import (
    Decision,
    check_qualifier,
    check_spelling_ward,
    choose_anchor,
    name_match,
    nospace,
    polygon_area_ok,
    qualifier,
    search_variants,
)

logger = logging.getLogger(__name__)

PIPELINE_NAME = "locality_anchor_resolution"
CACHE_FILE = Path("data/raw/osm/nominatim_cache.json")

SCORED_LOCALITIES_SQL = """
SELECT l.locality_id::text, l.name
FROM core.locality l
WHERE EXISTS (SELECT 1 FROM feature_store.locality_feature f
              WHERE f.locality_id = l.locality_id AND f.feature_name = 'final_score')
ORDER BY l.name
"""


@dataclass
class AnchorResult:
    total: int = 0
    by_status: Counter = field(default_factory=Counter)
    by_confidence: Counter = field(default_factory=Counter)
    queries_sent: int = 0
    queries_cached: int = 0
    pipeline_run_id: str | None = None


class CachedGeocoder:
    def __init__(self, cache_file: Path = CACHE_FILE, offline: bool = False) -> None:
        self.cache_file = cache_file
        self.offline = offline
        self.cache: dict[str, Any] = (json.loads(cache_file.read_text(encoding="utf-8"))
                                      if cache_file.exists() else {})
        self.sent = self.hits = 0
        self._client = None

    def search(self, query: str) -> list[dict[str, Any]]:
        if query in self.cache:
            self.hits += 1
            return self.cache[query]["results"]
        if self.offline:
            return []
        if self._client is None:
            from elt.sources.localities.client import LocalityClient
            self._client = LocalityClient()
        from elt.sources.localities.registry import TargetLocality
        import httpx
        for attempt in range(4):
            try:
                results = self._client.search(TargetLocality(query))
                break
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if attempt == 3 or (status is not None and status not in (429, 502, 503, 504)):
                    raise
                logger.warning("Nominatim %r failed (%s); retrying", query, exc)
                time.sleep(10 * (attempt + 1))
        self.sent += 1
        self.cache[query] = {"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                             "results": results}
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache_file.write_text(json.dumps(self.cache, ensure_ascii=False), encoding="utf-8")
        return results

    def close(self) -> None:
        if self._client is not None:
            self._client.close()


def _named_wards(conn: Connection) -> list[tuple[str, str]]:
    if conn.execute("SELECT to_regclass('core.admin_ward')").fetchone()[0] is None:
        return []
    return [(k, n) for k, n in conn.execute("SELECT ward_key, name FROM core.admin_ward")]


def _ward_distances(conn: Connection, locality: str, wards: list[tuple[str, str]],
                    candidates: list[dict[str, Any]], level: str = "exact") -> dict[str, float]:
    def matches(ward_name: str) -> bool:
        ward_name = ward_name.replace(" Ward", "").replace(" ward", "")
        if level == "exact":
            return name_match(locality, ward_name) == "exact"
        # spelling variant of the *same* name: same first letter, at most one
        # letter longer or shorter ("Sanjay Nagar" / "Sanjaya Nagar"), which
        # excludes different places with similar names (Jayanagar / Vijayanagar).
        a, b = nospace(locality), nospace(ward_name)
        return (name_match(locality, ward_name) == "spelling" and a[:1] == b[:1]
                and abs(len(a) - len(b)) <= 1)

    matching = [k for k, name in wards if matches(name)]
    if not matching:
        return {}
    out: dict[str, float] = {}
    for c in candidates:
        try:
            lat, lon = float(c["lat"]), float(c["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        d = conn.execute(
            """SELECT MIN(ST_Distance(ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, geometry::geography))
               FROM core.admin_ward WHERE ward_key = ANY(%s)""",
            (lon, lat, matching),
        ).fetchone()[0]
        if d is not None:
            out[f"{c.get('osm_type')}/{c.get('osm_id')}"] = float(d)
    return out


def _persist(conn: Connection, locality_id: str, d: Decision, run_id: str) -> None:
    polygon_json = None
    if d.status == "resolved" and d.polygon is not None:
        area = conn.execute(
            "SELECT ST_Area(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)::geography) / 1e6",
            (json.dumps(d.polygon),),
        ).fetchone()[0]
        d.evidence["polygon_area_km2"] = None if area is None else round(float(area), 3)
        if polygon_area_ok(area):
            polygon_json = json.dumps(d.polygon)
        else:
            d.evidence["polygon_dropped"] = "implausible area"
    c = d.candidate or {}
    conn.execute(
        """
        INSERT INTO core.locality_anchor (
            locality_id, status, anchor, boundary, anchor_type, confidence,
            source_osm_type, source_osm_id, source_name, source_class, source_type,
            query_used, match_evidence, pipeline_run_id, retrieved_at, updated_at)
        VALUES (
            %(id)s, %(status)s,
            CASE WHEN %(lat)s::float8 IS NULL THEN NULL
                 ELSE ST_SetSRID(ST_MakePoint(%(lon)s::float8, %(lat)s::float8), 4326) END,
            CASE WHEN %(poly)s::text IS NULL THEN NULL
                 ELSE ST_Multi(ST_CollectionExtract(ST_MakeValid(
                        ST_SetSRID(ST_GeomFromGeoJSON(%(poly)s::text), 4326)), 3)) END,
            %(anchor_type)s, %(confidence)s, %(osm_type)s, %(osm_id)s, %(src_name)s,
            %(src_class)s, %(src_type)s, %(query)s, %(evidence)s::jsonb, %(run)s, NOW(), NOW())
        ON CONFLICT (locality_id) DO UPDATE SET
            status = EXCLUDED.status, anchor = EXCLUDED.anchor, boundary = EXCLUDED.boundary,
            anchor_type = EXCLUDED.anchor_type, confidence = EXCLUDED.confidence,
            source_osm_type = EXCLUDED.source_osm_type, source_osm_id = EXCLUDED.source_osm_id,
            source_name = EXCLUDED.source_name, source_class = EXCLUDED.source_class,
            source_type = EXCLUDED.source_type, query_used = EXCLUDED.query_used,
            match_evidence = EXCLUDED.match_evidence, pipeline_run_id = EXCLUDED.pipeline_run_id,
            retrieved_at = EXCLUDED.retrieved_at, updated_at = NOW()
        """,
        {
            "id": locality_id,
            "status": d.status,
            "lat": d.lat if d.status in ("resolved", "ambiguous") else None,
            "lon": d.lon if d.status in ("resolved", "ambiguous") else None,
            "poly": polygon_json,
            "anchor_type": d.anchor_type if d.status in ("resolved", "ambiguous") else None,
            "confidence": d.confidence if d.status == "resolved" else None,
            "osm_type": c.get("osm_type"),
            "osm_id": c.get("osm_id"),
            "src_name": d.evidence.get("candidate_name"),
            "src_class": c.get("category") or c.get("class"),
            "src_type": c.get("type"),
            "query": d.query_used,
            "evidence": json.dumps(d.evidence, ensure_ascii=False, default=str),
            "run": run_id,
        },
    )


def run_anchor_pipeline(settings: Settings, *, offline: bool = False) -> AnchorResult:
    result = AnchorResult()
    geocoder = CachedGeocoder(offline=offline)
    started = time.monotonic()
    with get_connection(settings) as conn:
        run_id = str(conn.execute(
            "INSERT INTO metadata.pipeline_run (pipeline_name, status, details) "
            "VALUES (%s, 'running', '{}'::jsonb) RETURNING pipeline_run_id", (PIPELINE_NAME,)
        ).fetchone()[0])
        result.pipeline_run_id = run_id
        localities = conn.execute(SCORED_LOCALITIES_SQL).fetchall()
        wards = _named_wards(conn)
        conn.commit()

        try:
            for locality_id, name in localities:
                searched = [(q, how, geocoder.search(q)) for q, how in search_variants(name)]
                flat = [c for _, _, cs in searched for c in cs]
                decision = choose_anchor(name, searched, _ward_distances(conn, name, wards, flat))
                if decision.status == "resolved" and decision.evidence.get("ward_check") == "no_named_ward":
                    spelled = _ward_distances(conn, name, wards, [decision.candidate], level="spelling")
                    decision = check_spelling_ward(decision, next(iter(spelled.values()), None))
                q = qualifier(name)
                if q and decision.status == "resolved" and q[0] not in ("till", "to"):
                    decision = check_qualifier(decision, name, geocoder.search(q[1]))
                elif q:
                    decision = check_qualifier(decision, name, [])
                _persist(conn, locality_id, decision, run_id)
                conn.commit()
                result.total += 1
                result.by_status[decision.status] += 1
                if decision.status == "resolved":
                    result.by_confidence[decision.confidence] += 1
                logger.info("%-40s %-10s %-6s %s", name, decision.status, decision.confidence or "",
                            decision.evidence.get("candidate_name") or "")
            status = "completed"
        except Exception:
            status = "failed"
            raise
        finally:
            geocoder.close()
            result.queries_sent, result.queries_cached = geocoder.sent, geocoder.hits
            conn.execute(
                "UPDATE metadata.pipeline_run SET status = %s, completed_at = NOW(), duration_seconds = %s, "
                "details = %s::jsonb WHERE pipeline_run_id = %s",
                (status, round(time.monotonic() - started, 3), json.dumps({
                    "source": "OpenStreetMap Nominatim", "localities": result.total,
                    "by_status": dict(result.by_status), "by_confidence": dict(result.by_confidence),
                    "queries_sent": result.queries_sent, "queries_cached": result.queries_cached,
                }), run_id),
            )
    return result
