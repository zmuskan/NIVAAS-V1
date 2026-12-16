"""Apply db/migrations/*.sql in order and record them in a ledger.

    python db/migrate.py            # apply pending migrations
    python db/migrate.py --status   # list applied / pending, change nothing
    python db/migrate.py --dry-run  # show what would run, change nothing

Fresh database:    docker compose up -d postgres   (runs db/schema/ once)
                   python db/migrate.py
Existing database: python db/migrate.py

Rules:
* each migration runs in its own transaction; a failure rolls that file
  back and stops the run, leaving earlier migrations applied;
* an applied migration whose file has since changed is reported and the run
  stops: applied migrations are never edited, add a new file instead;
* migrations must be idempotent (IF NOT EXISTS / guarded), so a database
  whose objects predate the ledger is upgraded safely.

DATABASE_URL is read from the environment or the repository's .env.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "db" / "migrations"

LEDGER_DDL = """
CREATE SCHEMA IF NOT EXISTS metadata;
CREATE TABLE IF NOT EXISTS metadata.schema_migration (
    version      VARCHAR(20) PRIMARY KEY,
    filename     TEXT        NOT NULL,
    checksum     CHAR(64)    NOT NULL,
    applied_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    execution_ms INTEGER     NOT NULL
);
"""


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("DATABASE_URL="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    raise SystemExit("DATABASE_URL is not set (environment or .env).")


def discover() -> list[tuple[str, Path, str]]:
    out = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        version = path.name.split("_", 1)[0]
        if not version.isdigit():
            raise SystemExit(f"migration file must start with a number: {path.name}")
        # Normalise line endings so a checkout with CRLF has the same checksum.
        body = path.read_bytes().replace(b"\r\n", b"\n")
        out.append((version, path, hashlib.sha256(body).hexdigest()))
    versions = [v for v, _, _ in out]
    if len(versions) != len(set(versions)):
        raise SystemExit(f"duplicate migration versions: {versions}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    migrations = discover()
    url = database_url()
    if not (args.status or args.dry_run):
        sys.path.insert(0, str(ROOT))
        from backend.app.write_guard import require_local_database

        require_local_database(url, script="db/migrate.py")  # --status and --dry-run only read
    with psycopg.connect(url) as conn:
        if args.status or args.dry_run:
            exists = conn.execute("SELECT to_regclass('metadata.schema_migration')").fetchone()[0]
            applied = dict(conn.execute(
                "SELECT version, checksum FROM metadata.schema_migration").fetchall()) if exists else {}
        else:
            conn.execute(LEDGER_DDL)
            conn.commit()
            applied = dict(conn.execute("SELECT version, checksum FROM metadata.schema_migration").fetchall())

        pending = []
        for version, path, checksum in migrations:
            if version in applied:
                state = "applied" if applied[version] == checksum else "CHANGED AFTER APPLY"
                print(f"  {state:<20} {path.name}")
                if state != "applied":
                    print(f"\nRefusing to continue: {path.name} was edited after it was applied. "
                          "Restore it and put the change in a new migration.")
                    return 2
            else:
                pending.append((version, path, checksum))
                print(f"  {'pending':<20} {path.name}")

        if args.status or args.dry_run or not pending:
            print(f"\n{len(pending)} pending migration(s).")
            return 0

        for version, path, checksum in pending:
            sql = path.read_text(encoding="utf-8")
            t0 = time.perf_counter()
            try:
                with conn.transaction():
                    conn.execute(sql)
                    elapsed = int((time.perf_counter() - t0) * 1000)
                    conn.execute(
                        "INSERT INTO metadata.schema_migration (version, filename, checksum, execution_ms) "
                        "VALUES (%s, %s, %s, %s)",
                        (version, path.name, checksum, elapsed),
                    )
            except psycopg.Error as exc:
                print(f"\nFAILED {path.name}: {exc}".rstrip())
                return 1
            print(f"  applied              {path.name} ({elapsed} ms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
