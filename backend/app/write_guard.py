"""Refuse database-writing scripts on a non-local database.

Every script that inserts, updates, deletes or truncates data is meant for the local
development database: db/build_local.py, db/migrate.py (when applying), the feature
generators and analytics/data-quality loaders in backend/app, every ELT pipeline
(through elt.common.database.get_connection, the staging and rental repositories)
and elt/loaders. Pointing DATABASE_URL at a hosted database (for example production
on Supabase) stops them before any connection is opened, unless
NIVAAS_ALLOW_REMOTE_WRITES=1 is set on purpose for that one run. Read-only tools
(migrate --status/--dry-run, elt.quality, the API) are not affected.
The URL itself is never printed: it contains the password.
"""

from __future__ import annotations

import os

from psycopg.conninfo import conninfo_to_dict

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1", "postgres", "db", "host.docker.internal"}
OVERRIDE = "NIVAAS_ALLOW_REMOTE_WRITES"


def is_local(url: str) -> bool:
    try:
        host = (conninfo_to_dict(url).get("host") or "").strip().lower()
    except Exception:  # unparseable: treat as remote
        return False
    return all(h.strip() in LOCAL_HOSTS for h in host.split(","))


def require_local_database(url: str | None = None, script: str = "this script") -> None:
    if url is None:
        from backend.app.config import settings

        url = settings.DATABASE_URL
    if is_local(url or "") or os.environ.get(OVERRIDE) == "1":
        return
    raise SystemExit(f"{script} writes to the database and DATABASE_URL points at a non-local host. "
                     f"Nothing was changed. Set {OVERRIDE}=1 for this run only if that is intended.")
