"""The listing-derived locality feature store: one authoritative order, one transaction.

    python -m backend.app.feature_engineering.pipeline                 # every stage
    python -m backend.app.feature_engineering.pipeline --from STAGE    # STAGE + its dependents
    python -m backend.app.feature_engineering.pipeline --check         # verify only, write nothing

Each stage deletes and rewrites only the features it owns (``writes``) from the features
it ``reads``. The dependency graph is:

    core.listing / core.property
      -> generate_locality_features         avg/min/max_rent, listing/property_count, centroids
      -> density_feature_generator          density_score    <- property_count
      -> generate_recommendation_features   rent_score       <- avg_rent
                                            inventory_score  <- listing_count
      -> generate_lifestyle_scores          student_score    <- rent_score, inventory_score
                                            family_score     <- inventory_score
      -> generate_legacy_overall_score      overall_score    <- family, inventory, density
      -> generate_overall_scores            final_score      <- rent, inventory, density, student, family

Running one stage on its own used to leave every score derived from it stale. Now a stage
always runs together with every later stage that (transitively) reads what it writes, in a
single transaction that ends with ``check()``: a failure at any point, including a failed
check, rolls the whole refresh back, so the store is never left half refreshed. Features
the stages do not own (the OSM accessibility features from ``elt.features``) are never
touched. Repeated runs give identical values.

The formulas live in the stage modules and are unchanged by this orchestration.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from dataclasses import dataclass

import psycopg

BASE_FEATURES = ("avg_rent", "min_rent", "max_rent", "listing_count", "property_count",
                 "centroid_lat", "centroid_lon")


@dataclass(frozen=True)
class Stage:
    module: str
    writes: tuple[str, ...]
    reads: tuple[str, ...]


STAGES: tuple[Stage, ...] = (
    Stage("generate_locality_features", BASE_FEATURES, ()),
    Stage("density_feature_generator", ("density_score",), ("property_count",)),
    Stage("generate_recommendation_features", ("rent_score", "inventory_score"),
          ("avg_rent", "listing_count")),
    # professional_score is no longer produced; the stage still deletes stale rows of it.
    Stage("generate_lifestyle_scores", ("student_score", "family_score", "professional_score"),
          ("rent_score", "inventory_score")),
    Stage("generate_legacy_overall_score", ("overall_score",),
          ("family_score", "inventory_score", "density_score")),
    Stage("generate_overall_scores", ("final_score",),
          ("rent_score", "inventory_score", "density_score", "student_score", "family_score")),
)

STAGE_NAMES = tuple(s.module for s in STAGES)

# Every locality with listings must end a refresh with each of these. Centroids are absent
# while the listing source has no coordinates; professional_score is retired.
REQUIRED_FEATURES = tuple(f for s in STAGES for f in s.writes
                          if f not in ("centroid_lat", "centroid_lon", "professional_score"))


class FeatureStoreInconsistent(RuntimeError):
    """The refreshed feature store failed its consistency check (the refresh was rolled back)."""


def plan(start: str | None = None) -> list[Stage]:
    """The stages to run: all of them, or ``start`` plus every stage downstream of it."""
    if start is None:
        return list(STAGES)
    if start not in STAGE_NAMES:
        raise ValueError(f"unknown stage {start!r}; one of: {', '.join(STAGE_NAMES)}")
    i = STAGE_NAMES.index(start)
    stale = set(STAGES[i].writes)
    out = [STAGES[i]]
    for stage in STAGES[i + 1:]:
        if stale & set(stage.reads):
            out.append(stage)
            stale |= set(stage.writes)
    return out


def check(conn: psycopg.Connection) -> list[str]:
    """Problems with the listing-derived features, or [] when consistent (reads only)."""
    problems = []
    rows = conn.execute(
        """SELECT f.name, COUNT(lf.locality_id)
           FROM unnest(%s::text[]) AS f(name)
           LEFT JOIN feature_store.locality_feature lf
             ON lf.feature_name = f.name
            AND lf.locality_id IN (SELECT locality_id FROM feature_store.locality_feature
                                   WHERE feature_name = 'listing_count')
           GROUP BY f.name""",
        (list(REQUIRED_FEATURES),),
    ).fetchall()
    expected = conn.execute("SELECT COUNT(*) FROM feature_store.locality_feature "
                            "WHERE feature_name = 'listing_count'").fetchone()[0]
    for name, n in sorted(rows):
        if n != expected:
            problems.append(f"{name}: {n} localities, expected {expected}")
    orphans = conn.execute(
        """SELECT feature_name, COUNT(*) FROM feature_store.locality_feature
           WHERE feature_name = ANY(%s) AND feature_name <> 'listing_count'
             AND locality_id NOT IN (SELECT locality_id FROM feature_store.locality_feature
                                     WHERE feature_name = 'listing_count')
           GROUP BY 1""",
        (list(REQUIRED_FEATURES),),
    ).fetchall()
    problems += [f"{name}: {n} rows for localities without listings" for name, n in orphans]
    # A derived score must not be older than any feature it is computed from.
    for stage in STAGES:
        if not stage.reads:
            continue
        stale = conn.execute(
            """SELECT COUNT(*) FROM feature_store.locality_feature w
               JOIN feature_store.locality_feature r
                 ON r.locality_id = w.locality_id AND r.feature_name = ANY(%s)
               WHERE w.feature_name = ANY(%s) AND w.computed_at < r.computed_at""",
            (list(stage.reads), list(stage.writes)),
        ).fetchone()[0]
        if stale:
            problems.append(f"{stage.module}: {stale} values older than their inputs (stale)")
    return problems


def apply(conn: psycopg.Connection, start: str | None = None) -> dict[str, int]:
    """Run the planned stages on ``conn`` without committing; the caller owns the transaction.

    Raises FeatureStoreInconsistent if the result fails ``check()``.
    """
    written: dict[str, int] = {}
    with conn.cursor() as cur:
        for stage in plan(start):
            module = importlib.import_module(f"backend.app.feature_engineering.{stage.module}")
            written[stage.module] = module.write(cur)
    problems = check(conn)
    if problems:
        raise FeatureStoreInconsistent("; ".join(problems))
    return written


def refresh(start: str | None = None, database_url: str | None = None) -> dict[str, int]:
    """Run the planned stages in one transaction and commit; roll back on any failure."""
    if database_url is None:
        from backend.app.config import settings

        database_url = settings.DATABASE_URL
    from backend.app.write_guard import require_local_database

    require_local_database(database_url, script="the feature pipeline")  # before connecting
    # psycopg's connection context commits on a clean exit and rolls back on an exception.
    with psycopg.connect(database_url) as conn:
        return apply(conn, start)


def run_stage_cli(stage: str) -> None:
    """Entry point of the stage modules: guard the target, then refresh from that stage."""
    from backend.app.write_guard import require_local_database

    require_local_database(script=f"backend/app/feature_engineering/{stage}.py")  # also in refresh()
    stages = [s.module for s in plan(stage)]
    if len(stages) > 1:
        print(f"{stage} also refreshes its dependents, in one transaction: {', '.join(stages[1:])}")
    for module, n in refresh(stage).items():
        print(f"  {module}: {n} rows")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", choices=STAGE_NAMES, help="refresh this stage and its dependents")
    ap.add_argument("--check", action="store_true", help="verify the feature store; write nothing")
    args = ap.parse_args(argv)

    from backend.app.config import settings

    if args.check:
        with psycopg.connect(settings.DATABASE_URL) as conn:
            problems = check(conn)
        print("\n".join(problems) if problems else "feature store consistent")
        return 1 if problems else 0

    from backend.app.write_guard import require_local_database

    require_local_database(script="backend/app/feature_engineering/pipeline.py")
    for module, n in refresh(args.start).items():
        print(f"  {module}: {n} rows")
    print("feature store refreshed and consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
