"""Resolve locality anchors.

    python -m elt.sources.anchors             # query Nominatim for uncached names
    python -m elt.sources.anchors --offline   # re-decide from cached responses only
"""

from __future__ import annotations

import argparse
import logging

from elt.common.config import Settings
from elt.sources.anchors.pipeline import run_anchor_pipeline


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="use cached geocoder responses only")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    r = run_anchor_pipeline(Settings.from_env(), offline=args.offline)
    print()
    print("NIVAAS LOCALITY ANCHORS")
    print("-----------------------")
    print(f"Run:          {r.pipeline_run_id}")
    print(f"Localities:   {r.total}")
    print(f"By status:    {dict(r.by_status)}")
    print(f"Confidence:   {dict(r.by_confidence)}")
    print(f"Geocoder:     {r.queries_sent} requests sent, {r.queries_cached} answered from cache")


if __name__ == "__main__":
    main()
