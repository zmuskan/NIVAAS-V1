from __future__ import annotations

import argparse
import logging
import sys

from elt.common.config import Settings
from elt.sources.osm.mapping import CATEGORY_BY_TYPE
from elt.sources.osm.pipeline import run_osm_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest Bengaluru amenities from OpenStreetMap.")
    parser.add_argument("--category", action="append", choices=sorted(CATEGORY_BY_TYPE),
                        help="only these categories (repeatable); default all")
    parser.add_argument("--use-cache", action="store_true",
                        help="reuse responses cached in data/raw/osm/ instead of querying Overpass")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | %(levelname)s | "
            "%(name)s | %(message)s"
        ),
    )

    try:
        settings = Settings.from_env()
        result = run_osm_pipeline(settings, categories=args.category, use_cache=args.use_cache)

        print()
        print("NIVAAS OSM INGESTION")
        print("--------------------")
        print(f"Run:        {result.pipeline_run_id} ({result.status})")
        print(f"Fetched:    {result.fetched}")
        print(f"Normalized: {result.normalized}")
        print(f"Skipped:    {result.skipped}")
        print(f"Persisted:  {result.persisted}")
        for name, stats in result.categories.items():
            line = (f"{stats.get('normalized', 0)} objects" if stats["status"] == "completed"
                    else stats.get("error", ""))
            print(f"  {name:<14} {stats['status']:<10} {line}")

        return 0 if result.status != "failed" else 1

    except Exception:
        logging.exception("OSM ingestion failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
