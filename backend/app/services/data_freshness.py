"""When each NIVAAS data source was last refreshed, read from the database itself.

Every refresh in NIVAAS is run by hand (scripts under elt/ and
backend/app/feature_engineering/); nothing is scheduled. So the honest
answer to "how fresh is this?" is the timestamps the loads left behind, not a
promised schedule. This module reads them with fixed, read-only SQL.

A table that does not exist in a database (production has no
metadata.pipeline_run or feature_store.locality_feature_status) is reported as
"unavailable" instead of failing the request, and so is a table that lacks a
column its query reads: core.amenity gets last_seen_at and updated_at only
from migration 004, which production has not had. The check is made before
the query runs; a query that still fails (connection lost, any other SQL
error) raises as usual.

raw.raw_listing.scraped_at is when the listing file was imported, not when the
listings were advertised, so it is reported as imported_at and never as the
period of the data. The dataset's own date comes from services/rent_data.py.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg.rows import dict_row

from backend.app.services import rent_data

REFRESH_MODE = "manual"  # no source is refreshed on a schedule

# (key, label, required table, SQL returning record_count, period_start, period_end, last_refreshed_at)
_SOURCES: list[tuple[str, str, str, str]] = [
    ("rental_listings", "Rental listings (historical dataset)", "core.listing",
     """SELECT (SELECT count(*) FROM core.listing) AS record_count,
               NULL::timestamptz AS period_start, NULL::timestamptz AS period_end, min(scraped_at) AS imported_at,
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
# Every table and column each source's SQL reads (the required table above included).
_NEEDS: dict[str, dict[str, tuple[str, ...]]] = {
    "rental_listings": {"core.listing": ("created_at", "updated_at"), "raw.raw_listing": ("scraped_at",)},
    "properties": {"core.property": ("created_at", "updated_at")},
    "osm_amenities": {"core.amenity": ("created_at", "updated_at", "last_seen_at")},
    "locality_features": {"feature_store.locality_feature": ("computed_at",)},
    "platform_scores": {"feature_store.locality_feature": ("feature_name", "computed_at")},
    "accessibility_status": {"feature_store.locality_feature_status": ("source_snapshot_at", "computed_at")},
}
_PIPELINE_RUN = ("metadata.pipeline_run", ("pipeline_name", "status", "started_at", "completed_at"))


def _present(conn, table: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (table,)).fetchone()[0]


def _missing_columns(conn, table: str, columns: tuple[str, ...]) -> list[str]:
    """The columns of an existing table that it does not have, in the order given."""
    have = {r[0] for r in conn.execute(
        "SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(%s) AND attnum > 0 AND NOT attisdropped",
        (table,)).fetchall()}
    return [c for c in columns if c not in have]


def _unavailable_reason(conn, needs: dict[str, tuple[str, ...]]) -> str | None:
    """Why a source's SQL cannot run on this database, or None when every table and column exists."""
    for table, columns in needs.items():
        if not _present(conn, table):
            return "table not present in this database"
        missing = _missing_columns(conn, table, columns)
        if missing:
            return f"{table} has no {', '.join(missing)} column{'s' if len(missing) > 1 else ''} in this database"
    return None


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def freshness_report(conn) -> list[dict[str, Any]]:
    """One entry per source: label, record count, data period, last refresh and status."""
    out: list[dict[str, Any]] = []
    for key, label, table, sql in _SOURCES:
        entry: dict[str, Any] = {"source": key, "label": label, "refresh_mode": REFRESH_MODE,
                                 "record_count": None, "period_start": None, "period_end": None,
                                 "last_refreshed_at": None, "status": "unavailable"}
        reason = _unavailable_reason(conn, {table: (), **_NEEDS[key]})
        if reason:
            entry["reason"] = reason
            out.append(entry)
            continue
        with conn.cursor(row_factory=dict_row) as cur:
            row = cur.execute(sql).fetchone() or {}
        count = int(row.get("record_count") or 0)
        entry.update(record_count=count, period_start=_iso(row.get("period_start")),
                     period_end=_iso(row.get("period_end")), last_refreshed_at=_iso(row.get("last_refreshed_at")),
                     status="available" if count else "empty")
        if key == "rental_listings":
            entry.update(imported_at=_iso(row.get("imported_at")), dataset_published=rent_data.DATASET_PUBLISHED,
                         dataset_source=rent_data.SOURCE)
        out.append(entry)
    if _unavailable_reason(conn, {_PIPELINE_RUN[0]: _PIPELINE_RUN[1]}) is None:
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
