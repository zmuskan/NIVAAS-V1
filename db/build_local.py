"""Build a NIVAAS database from the repository's datasets, in dependency order.

Target: the database in DATABASE_URL (environment or .env). Use an empty
database created from db/schema (for example `docker compose up -d postgres`
on a new volume). Running it again on a database it built is safe: the rental
dataset is ingested only once, and the later steps recompute their outputs.
The core load refuses to run on a database that was loaded with a different
listing sample (see elt/core/repository.py).

    python db/build_local.py                    # listings, scores, analytics
    python db/build_local.py --accessibility    # + wards, anchors, OSM, access features
    python db/build_local.py --accessibility --offline
        # anchors and amenities from data/raw/osm caches only (no network)
    python db/build_local.py --snapshot out.json
        # write a content snapshot (no ids) to compare two builds
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CORE_STEPS = [
    ["db/migrate.py"],
    ["-m", "elt.sources.rentals"],
    ["-m", "elt.staging"],
    ["-m", "elt.core"],
    ["-m", "backend.app.feature_engineering.generate_locality_features"],
    ["-m", "backend.app.feature_engineering.density_feature_generator"],
    ["-m", "backend.app.feature_engineering.generate_recommendation_features"],
    ["-m", "backend.app.feature_engineering.generate_lifestyle_scores"],
    ["-m", "backend.app.feature_engineering.generate_legacy_overall_score"],
    ["-m", "backend.app.feature_engineering.generate_overall_scores"],
    ["-m", "backend.app.analytics.generate_locality_mapping"],
    ["-m", "elt.analytics"],
]


# Ingestion appends a new scrape run each time; re-ingesting the same file
# would only duplicate raw and staging rows, so it is skipped once done.
INGEST_STEPS = (["-m", "elt.sources.rentals"], ["-m", "elt.staging"])


def is_ingest_step(step: list[str]) -> bool:
    return step in INGEST_STEPS


def dataset_ingested() -> bool:
    import psycopg

    sys.path.insert(0, str(ROOT))
    from elt.common.config import settings

    with psycopg.connect(settings.database_url) as conn:
        if conn.execute("SELECT to_regclass('metadata.scrape_run')").fetchone()[0] is None:
            return False
        return conn.execute(
            """SELECT EXISTS (
                   SELECT 1 FROM metadata.scrape_run r
                   JOIN metadata.scrape_source s USING (scrape_source_id)
                   WHERE s.source_name = 'bangalore_rent_dataset' AND r.status = 'COMPLETED'
                     AND EXISTS (SELECT 1 FROM staging.staging_listing x WHERE x.scrape_run_id = r.scrape_run_id))"""
        ).fetchone()[0]


def accessibility_steps(offline: bool) -> list[list[str]]:
    return [
        ["-m", "elt.sources.wards"],
        ["-m", "elt.sources.anchors"] + (["--offline"] if offline else []),
        ["-m", "elt.sources.osm"] + (["--use-cache"] if offline else []),
        ["-m", "elt.features"],
        ["-m", "elt.quality"],
    ]


SNAPSHOT_SQL = {
    "localities_with_listings": """
        SELECT l.name, COUNT(*) AS listings, ROUND(AVG(li.rent_amount)) AS avg_rent
        FROM core.listing li JOIN core.property p USING (property_id) JOIN core.locality l USING (locality_id)
        GROUP BY l.name ORDER BY l.name""",
    "features": """
        SELECT l.name, f.feature_name, ROUND(f.feature_value::numeric, 4)::text AS value
        FROM feature_store.locality_feature f JOIN core.locality l USING (locality_id)
        ORDER BY l.name, f.feature_name""",
}


def snapshot(path: Path) -> None:
    import psycopg

    sys.path.insert(0, str(ROOT))
    from elt.common.config import settings

    with psycopg.connect(settings.database_url) as conn:
        data = {k: [list(map(str, r)) for r in conn.execute(q).fetchall()] for k, q in SNAPSHOT_SQL.items()}
    path.write_text(json.dumps(data, indent=0), encoding="utf-8")
    print(f"snapshot: {len(data['localities_with_listings'])} localities with listings, "
          f"{len(data['features'])} feature values -> {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--accessibility", action="store_true", help="also build the OSM accessibility layer")
    parser.add_argument("--offline", action="store_true", help="use cached geocoder and Overpass responses only")
    parser.add_argument("--snapshot", type=Path, help="write a content snapshot to this file at the end")
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT))
    from backend.app.write_guard import require_local_database

    require_local_database(script="db/build_local.py")  # before any step writes
    steps = CORE_STEPS + (accessibility_steps(args.offline) if args.accessibility else [])
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    ingested = None
    for step in steps:
        if is_ingest_step(step):
            if ingested is None:
                ingested = dataset_ingested()
            if ingested:
                print(f"==> {' '.join(step)}: skipped, the rental dataset is already ingested", flush=True)
                continue
        print(f"==> {' '.join(step)}", flush=True)
        result = subprocess.run([sys.executable, *step], cwd=ROOT, env=env)
        if result.returncode:
            print(f"step failed: {' '.join(step)} (exit {result.returncode})", file=sys.stderr)
            return result.returncode
    if args.snapshot:
        snapshot(args.snapshot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
