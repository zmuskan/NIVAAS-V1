from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Iterator

import psycopg
from psycopg import Connection

from backend.app.write_guard import require_local_database
from elt.common.config import Settings


@contextmanager
def get_connection(settings: Settings, *, write: bool = True) -> Iterator[Connection]:
    """A connection that commits on success. Writers (the default) are refused on a non-local
    database unless NIVAAS_ALLOW_REMOTE_WRITES=1 (backend/app/write_guard.py)."""
    if write:
        require_local_database(settings.database_url, script="this ELT pipeline")
    connection = psycopg.connect(settings.database_url)

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
