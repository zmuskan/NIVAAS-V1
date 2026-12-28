"""Data freshness: when each NIVAAS source was last loaded (read-only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.app.dependencies import get_db_connection
from backend.app.services.data_freshness import freshness_report

router = APIRouter(prefix="/data", tags=["Data"])


@router.get("/freshness")
def data_freshness(conn=Depends(get_db_connection)):
    """Per source: record count, data period, last load time, refresh mode ("manual") and status.

    Timestamps come from the database itself. Sources whose tables do not exist in
    this database are listed with status "unavailable".
    """
    return {"sources": freshness_report(conn)}
