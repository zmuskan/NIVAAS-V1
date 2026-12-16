"""When each NIVAAS data source was last refreshed, read from the database itself.

Every refresh in NIVAAS is run by hand (scripts under elt/ and
backend/app/feature_engineering/); nothing is scheduled. So the honest
answer to "how fresh is this?" is the timestamps the loads left behind, not a
promised schedule. This module reads them with fixed, read-only SQL.

A table that does not exist in a database (production has no
metadata.pipeline_run or feature_store.locality_feature_status) is reported as
"unavailable" instead of failing the request.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

REFRESH_MODE = "manual"  # no source is refreshed on a schedule

# (key, label, required table, SQL returning record_count, period_start, period_end, last_refreshed_at)
_SOURCES: list[tuple[str, str, str, str]] = [
    ("rental_listings", "Rental listings (scraped snapshot)", "core.listing",
     """SELECT (SELECT count(*) FROM core.listing) AS record_count,
               min(scraped_at) AS period_start, max(scraped_at) AS period_end,
               (SELECT max(coalesce(updated_at, created_at)) FROM core.listing) AS last_refreshed_at
          FROM raw.raw_listing"""),
    ("properties", "Rental properties", "core.property",
     """SELECT count(*) AS record_count, NULL::timestamptz AS period_start, NULL::timestamptz AS period_end,
               max(coalesce(updated_at, created_at)) AS last_refreshed_at FROM core.property"""),
    ("osm_amenities", "OpenStreetMap amenities", "core.amenity",
     """SELECT count(*) AS record_count, min(last_seen_at) AS period_start, max(last_seen_at) AS period_end,
               max(coalesce(updated_at, created_at)) AS last_refreshed_at FROM core.amenity"""),
    ("locality_features", "Locality features (feature store)", "feature_store.locality_feature",
     """SELECT count(*) AS record_count, min(computed_at) AS period_start, max(computed_at) AS period_end,
               max(computed_at) AS last_refreshed_at FROM feature_store.locality_feature"""),
    ("platform_scores", "NIVAAS scores (final_score)", "feature_store.locality_feature",
     """SELECT count(*) AS record_count, min(computed_at) AS period_start, max(computed_at) AS period_end,
               max(computed_at) AS last_refreshed_at
          FROM feature_store.locality_feature WHERE feature_name = 'final_score'"""),
    ("accessibility_status", "Accessibility measurement status", "feature_store.locality_feature_status",
     """SELECT count(*) AS record_count, min(source_snapshot_at) AS period_start,
               max(source_snapshot_at) AS period_end, max(computed_at) AS last_refreshed_at
          FROM feature_store.locality_feature_status"""),
]
# Sources whose SQL also reads a second table.
_ALSO_NEEDS = {"rental_listings": "raw.raw_listing"}


def _present(conn, table: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def freshness_report(conn) -> list[dict[str, Any]]:
    """One entry per source: label, record count, data period, last refresh and status."""
    out: list[dict[str, Any]] = []
    for key, label, table, sql in _SOURCES:
        entry: dict[str, Any] = {"source": key, "label": label, "refresh_mode": REFRESH_MODE,
                                 "record_count": None, "period_start": None, "period_end": None,
                                 "last_refreshed_at": None, "status": "unavailable"}
        needed = [table] + ([_ALSO_NEEDS[key]] if key in _ALSO_NEEDS else [])
        if not all(_present(conn, t) for t in needed):
            entry["reason"] = "table not present in this database"
            out.append(entry)
            continue
        with conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute(sql).fetchone() or {}
        count = int(row.get("record_count") or 0)
        entry.update(record_count=count, period_start=_iso(row.get("period_start")),
                     period_end=_iso(row.get("period_end")), last_refreshed_at=_iso(row.get("last_refreshed_at")),
                     status="available" if count else "empty")
        out.append(entry)
    if _present(conn, "metadata.pipeline_run"):
        out.append(_last_runs(conn))
    return out


def _last_runs(conn) -> dict[str, Any]:
    """Latest completed run of each recorded pipeline (local builds record these)."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """SELECT DISTINCT ON (pipeline_name) pipeline_name, status, completed_at
                 FROM metadata.pipeline_run
                ORDER BY pipeline_name, (status = 'completed') DESC, started_at DESC""").fetchall()
    runs = {r["pipeline_name"]: {"status": r["status"], "completed_at": _iso(r["completed_at"])} for r in rows}
    latest = max((r["completed_at"] for r in rows if r["completed_at"]), default=None)
    return {"source": "pipeline_runs", "label": "Recorded pipeline runs", "refresh_mode": REFRESH_MODE,
            "record_count": len(runs), "period_start": None, "period_end": None,
            "last_refreshed_at": _iso(latest), "status": "available" if runs else "empty", "runs": runs}
