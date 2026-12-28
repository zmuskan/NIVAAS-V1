"""Verified locality reference points ("anchors").

Source, in order:

1. core.locality_anchor, when the table exists and holds rows (local database):
   status 'resolved', confidence high or medium, the same rule as
   locality_catalog's map pin.
2. backend/app/data/locality_anchors.json, a read-only export of (1) made by
   elt/enrichment/export_locality_anchors.py, when the table is absent (as on
   production). An entry is used only when its locality exists in this
   database under the same name (by locality_id, or by exact name if the ids
   differ); otherwise it is ignored rather than placed on the wrong locality.

Placeholder centroids (core.locality.centroid) are never used.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

ANCHOR_FILE = Path(__file__).resolve().parents[1] / "data" / "locality_anchors.json"


@dataclass(frozen=True)
class Anchor:
    locality_id: str
    name: str
    lat: float
    lon: float
    confidence: str
    source: str
    matched_name: str
    verified_at: str | None
    origin: str  # "database" | "file"

    def as_location(self) -> dict[str, Any]:
        return {"lat": self.lat, "lon": self.lon, "confidence": self.confidence, "source": self.source,
                "matched_name": self.matched_name}


_TABLE_SQL = """
SELECT a.locality_id::text, l.name, ST_Y(a.anchor) AS lat, ST_X(a.anchor) AS lon, a.confidence,
       a.source, a.source_name, a.retrieved_at::date::text AS verified_at
FROM core.locality_anchor a JOIN core.locality l ON l.locality_id = a.locality_id
WHERE a.status = 'resolved' AND a.confidence IN ('high', 'medium') AND a.anchor IS NOT NULL
"""


@lru_cache(maxsize=1)
def file_anchors() -> tuple[dict[str, Any], ...]:
    if not ANCHOR_FILE.exists():
        return ()
    return tuple(json.loads(ANCHOR_FILE.read_text(encoding="utf-8"))["anchors"])


def _table_has_rows(conn) -> bool:
    from backend.app.rag import access  # the one table-presence check (tests switch it to simulate production)

    if not access.anchor_table_present(conn):
        return False
    return conn.execute("SELECT EXISTS (SELECT 1 FROM core.locality_anchor)").fetchone()[0]


def load_anchors(conn) -> dict[str, Anchor]:
    """{locality name: Anchor} for every locality with a usable verified reference point."""
    out: dict[str, Anchor] = {}
    if _table_has_rows(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            for r in cur.execute(_TABLE_SQL).fetchall():
                out[r["name"]] = Anchor(r["locality_id"], r["name"], float(r["lat"]), float(r["lon"]),
                                        r["confidence"], r["source"], r["source_name"], r["verified_at"], "database")
        return out
    entries = file_anchors()
    if not entries:
        return out
    rows = conn.execute("SELECT locality_id::text, name FROM core.locality WHERE name = ANY(%s)",
                        ([e["name"] for e in entries],)).fetchall()
    ids_by_name: dict[str, list[str]] = {}
    for lid, name in rows:
        ids_by_name.setdefault(name, []).append(lid)
    for e in entries:
        ids = ids_by_name.get(e["name"], [])
        if e["locality_id"] in ids:
            lid = e["locality_id"]
        elif len(ids) == 1:
            lid = ids[0]          # same name, different id lineage: unambiguous
        else:
            continue              # name absent or ambiguous here: do not guess
        out[e["name"]] = Anchor(lid, e["name"], float(e["lat"]), float(e["lon"]), e["confidence"], e["source"],
                                e["matched_name"], e.get("verified_at"), "file")
    return out


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (straight-line) distance in metres."""
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
