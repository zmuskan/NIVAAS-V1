"""Repeatable data-quality and coverage report for the urban intelligence layer.

    python -m elt.quality.report

Writes eval/results/data_quality_<timestamp>.json / .md and
coverage_matrix_<timestamp>.csv (locality x amenity category -> status).
Every number is computed from the database at run time.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from psycopg.rows import dict_row

from elt.common.config import Settings
from elt.common.database import get_connection
from elt.features.locality import AMENITY_TYPES, FEATURES

OUT = Path("eval/results")

SCORED = """(SELECT locality_id FROM feature_store.locality_feature WHERE feature_name = 'final_score')"""


def _one(conn, sql, params=None):
    return conn.execute(sql, params or {}).fetchone()


def collect(conn) -> dict:
    r: dict = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    cur = conn.cursor(row_factory=dict_row)

    # --- locality identity & geometry -------------------------------------
    r["localities"] = cur.execute(f"""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE locality_id IN {SCORED}) AS scored,
               COUNT(*) FILTER (WHERE NOT ST_IsEmpty(boundary)) AS with_boundary,
               COUNT(*) FILTER (WHERE NOT ST_IsEmpty(boundary) AND NOT ST_IsValid(boundary)) AS invalid_boundary,
               COUNT(*) FILTER (WHERE locality_id IN {SCORED} AND NOT ST_IsEmpty(boundary)) AS scored_with_boundary
        FROM core.locality""").fetchone()
    r["duplicate_locality_names"] = _one(conn, """
        SELECT COUNT(*) FROM (SELECT lower(regexp_replace(name, '[^a-zA-Z0-9]', '', 'g')) k
                              FROM core.locality GROUP BY 1 HAVING COUNT(*) > 1) d""")[0]
    r["scored_name_variants"] = _one(conn, f"""
        SELECT COUNT(*) FROM (SELECT lower(regexp_replace(name, '[^a-zA-Z0-9]', '', 'g')) k
                              FROM core.locality WHERE locality_id IN {SCORED} GROUP BY 1 HAVING COUNT(*) > 1) d""")[0]
    r["admin_wards"] = cur.execute("""
        SELECT COUNT(*) AS wards, COUNT(*) FILTER (WHERE ST_IsValid(geometry)) AS valid,
               ROUND(SUM(area_sqkm), 1) AS area_sqkm FROM core.admin_ward""").fetchone()

    # --- anchors -------------------------------------------------------------
    r["anchors_by_status"] = dict(conn.execute(f"""
        SELECT COALESCE(la.status, 'not_run'), COUNT(*) FROM core.locality l
        LEFT JOIN core.locality_anchor la USING (locality_id)
        WHERE l.locality_id IN {SCORED} GROUP BY 1 ORDER BY 1""").fetchall())
    r["anchors_by_confidence"] = dict(conn.execute("""
        SELECT confidence, COUNT(*) FROM core.locality_anchor WHERE status = 'resolved'
        GROUP BY 1 ORDER BY 1""").fetchall())
    r["anchor_geometry"] = cur.execute("""
        SELECT COUNT(*) FILTER (WHERE anchor IS NOT NULL) AS with_point,
               COUNT(*) FILTER (WHERE boundary IS NOT NULL) AS with_polygon,
               COUNT(*) FILTER (WHERE boundary IS NOT NULL AND ST_IsValid(boundary)) AS valid_polygon,
               COUNT(*) FILTER (WHERE status = 'resolved'
                                  AND (match_evidence ->> 'ward_check') = 'agrees') AS ward_corroborated
        FROM core.locality_anchor""").fetchone()
    r["anchors_inside_city_wards"] = _one(conn, """
        SELECT COUNT(*) FROM core.locality_anchor la
        WHERE la.status = 'resolved' AND EXISTS (
            SELECT 1 FROM core.admin_ward w WHERE ST_Covers(w.geometry, la.anchor))""")[0]

    # --- amenities -----------------------------------------------------------
    runs = conn.execute("""
        SELECT DISTINCT ON (c.key) c.key, r.pipeline_run_id, c.value
        FROM metadata.pipeline_run r CROSS JOIN LATERAL jsonb_each(r.details -> 'categories') c
        WHERE r.pipeline_name = 'osm_bengaluru_amenity_ingestion' AND c.value ->> 'status' = 'completed'
        ORDER BY c.key, r.started_at DESC""").fetchall()
    latest = {k: (str(run), v) for k, run, v in runs}
    last_attempt = dict(conn.execute("""
        SELECT DISTINCT ON (c.key) c.key, c.value ->> 'status'
        FROM metadata.pipeline_run r CROSS JOIN LATERAL jsonb_each(r.details -> 'categories') c
        WHERE r.pipeline_name = 'osm_bengaluru_amenity_ingestion'
        ORDER BY c.key, r.started_at DESC""").fetchall())
    amen = {}
    for t in AMENITY_TYPES:
        run = latest.get(t)
        row = cur.execute("""
            WITH a AS (SELECT * FROM core.amenity WHERE source = 'OpenStreetMap' AND amenity_type = %(t)s),
            cur AS (SELECT * FROM a WHERE pipeline_run_id::text = %(run)s),
            cl AS (SELECT CASE WHEN name IS NULL THEN amenity_id::text ELSE lower(name) || ':' ||
                          ST_ClusterDBSCAN(ST_Transform(geometry, 32643), 40, 1)
                          OVER (PARTITION BY lower(name)) END AS k FROM cur)
            SELECT (SELECT COUNT(*) FROM a) AS rows_total,
                   (SELECT COUNT(*) FROM cur) AS current,
                   (SELECT COUNT(*) FROM a) - (SELECT COUNT(*) FROM cur) AS stale,
                   (SELECT COUNT(*) FROM cur WHERE name IS NOT NULL) AS named,
                   (SELECT COUNT(*) FROM cur WHERE footprint IS NOT NULL) AS with_footprint,
                   (SELECT COUNT(DISTINCT k) FROM cl) AS distinct_facilities
            """, {"t": t, "run": run[0] if run else None}).fetchone()
        row["duplicate_pct"] = (round(100 * (1 - row["distinct_facilities"] / row["current"]), 2)
                                if row["current"] else None)
        row["named_pct"] = round(100 * row["named"] / row["current"], 1) if row["current"] else None
        row["osm_snapshot"] = run[1].get("osm_base") if run else None
        row["last_attempt"] = last_attempt.get(t, "never")
        amen[t] = row
    r["amenities"] = amen
    r["legacy_amenity_rows"] = dict(conn.execute(
        "SELECT amenity_type, COUNT(*) FROM core.amenity WHERE source IS NULL GROUP BY 1").fetchall())

    # --- features ------------------------------------------------------------
    names = [f.name for f in FEATURES]
    status = conn.execute("""
        SELECT feature_name, status, COUNT(*) FROM feature_store.locality_feature_status
        WHERE feature_name = ANY(%s) GROUP BY 1, 2""", (names,)).fetchall()
    per_feature: dict[str, dict[str, int]] = {n: {} for n in names}
    for f, s, c in status:
        per_feature[f][s] = c
    r["feature_status"] = per_feature
    total_pairs = sum(sum(v.values()) for v in per_feature.values())
    have = sum(v.get("ok", 0) + v.get("zero_in_source", 0) for v in per_feature.values())
    r["feature_totals"] = {
        "pairs": total_pairs,
        "with_value_pct": round(100 * have / total_pairs, 1) if total_pairs else None,
        "missing_pct": round(100 * (total_pairs - have) / total_pairs, 1) if total_pairs else None,
        "ingestion_failed": sum(v.get("ingestion_failed", 0) for v in per_feature.values()),
        "zero_in_source": sum(v.get("zero_in_source", 0) for v in per_feature.values()),
    }
    r["stale_features"] = _one(conn, """
        SELECT COUNT(*) FROM feature_store.locality_feature_status s
        JOIN metadata.pipeline_run r ON r.pipeline_run_id = s.pipeline_run_id
        WHERE s.feature_name = ANY(%s) AND EXISTS (
            SELECT 1 FROM metadata.pipeline_run r2
            WHERE r2.pipeline_name = r.pipeline_name AND r2.status IN ('completed', 'partial')
              AND r2.started_at > r.started_at)""", (names,))[0]
    r["localities_all_access_features"] = _one(conn, """
        SELECT COUNT(*) FROM (
            SELECT locality_id FROM feature_store.locality_feature_status
            WHERE feature_name = ANY(%s) GROUP BY locality_id
            HAVING bool_and(status IN ('ok', 'zero_in_source'))) t""", (names,))[0]

    # --- listings ------------------------------------------------------------
    r["listings"] = cur.execute(f"""
        WITH lc AS (SELECT p.locality_id, COUNT(*) n FROM core.listing li
                    JOIN core.property p USING (property_id) GROUP BY 1)
        SELECT (SELECT COUNT(*) FROM core.listing) AS listings,
               (SELECT COUNT(*) FROM staging.staging_listing) AS staged,
               COUNT(*) FILTER (WHERE n >= 5) AS localities_5plus,
               COUNT(*) FILTER (WHERE n = 1) AS localities_single,
               (SELECT COUNT(*) FROM core.property WHERE latitude = 0 AND longitude = 0) AS properties_zero_coords,
               (SELECT COUNT(*) FROM core.property WHERE latitude IS NULL) AS properties_no_coords
        FROM lc WHERE locality_id IN {SCORED}""").fetchone()

    r["pipeline_runs"] = [dict(zip(("pipeline", "status", "started_at", "duration_s"), row)) for row in
                          conn.execute("""
        SELECT DISTINCT ON (pipeline_name) pipeline_name, status, started_at::text, duration_seconds::float
        FROM metadata.pipeline_run ORDER BY pipeline_name, started_at DESC""").fetchall()]
    return r


def coverage_matrix(conn) -> tuple[list[str], list[list[str]]]:
    by_type: dict[str, list[str]] = {}
    for f in FEATURES:
        by_type.setdefault(f.amenity_type, []).append(f.name)
    rows = conn.execute(f"""
        SELECT l.name, COALESCE(la.status, 'not_run'), COALESCE(la.confidence, ''), s.feature_name, s.status
        FROM core.locality l
        LEFT JOIN core.locality_anchor la USING (locality_id)
        LEFT JOIN feature_store.locality_feature_status s USING (locality_id)
        WHERE l.locality_id IN {SCORED}
        ORDER BY l.name""").fetchall()
    data: dict[str, dict] = {}
    for name, ast, conf, feat, st in rows:
        d = data.setdefault(name, {"anchor": ast, "confidence": conf, "f": {}})
        if feat:
            d["f"][feat] = st
    header = ["locality", "anchor_status", "anchor_confidence", *by_type]
    out = []
    for name, d in data.items():
        cells = []
        for _t, feats in by_type.items():
            sts = {d["f"].get(f, "none") for f in feats}
            cells.append("reliable" if sts <= {"ok", "zero_in_source"} else "/".join(sorted(sts)))
        out.append([name, d["anchor"], d["confidence"], *cells])
    return header, out


def to_markdown(r: dict, matrix_file: str) -> str:
    loc, a = r["localities"], r["anchor_geometry"]
    scored = loc["scored"]
    lines = [
        "# NIVAAS data quality and coverage report", "",
        f"Generated {r['generated_at']} from the database. Coverage matrix: `{matrix_file}`.", "",
        "## Locality identity and geometry", "",
        "| measure | value |", "|---|---|",
        f"| localities in core.locality | {loc['total']} |",
        f"| scored localities | {scored} |",
        f"| scored localities with a boundary polygon in core.locality | {loc['scored_with_boundary']} |",
        f"| ward polygons (core.locality / core.admin_ward) | {loc['with_boundary']} / {r['admin_wards']['wards']} |",
        f"| invalid polygons in core.locality | {loc['invalid_boundary']} |",
        f"| core.admin_ward valid / area | {r['admin_wards']['valid']} / {r['admin_wards']['area_sqkm']} km² |",
        f"| scored names that are spelling variants of each other | {r['scored_name_variants']} groups |",
        "", "## Locality anchors (scored localities)", "",
        "| status | localities |", "|---|---|",
        *[f"| {k} | {v} |" for k, v in r["anchors_by_status"].items()],
        "", "| confidence (resolved) | localities |", "|---|---|",
        *[f"| {k} | {v} |" for k, v in r["anchors_by_confidence"].items()],
        "",
        f"Anchors with OSM polygon: {a['with_polygon']} (valid {a['valid_polygon']}); "
        f"corroborated by a same-name official ward: {a['ward_corroborated']}; "
        f"resolved anchors inside the 243 city wards: {r['anchors_inside_city_wards']}.",
        "", "## Amenities (OpenStreetMap, current snapshot)", "",
        "| category | last attempt | current objects | named % | with outline | duplicate % | stale rows | OSM snapshot |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for t, v in r["amenities"].items():
        lines.append(f"| {t} | {v['last_attempt']} | {v['current']} | {v['named_pct']} | {v['with_footprint']} | "
                     f"{v['duplicate_pct']} | {v['stale']} | {v['osm_snapshot'] or '–'} |")
    lines += ["", f"Legacy amenity rows without provenance (not used for features): {r['legacy_amenity_rows']}",
              "", "## Accessibility features", "",
              f"(locality, feature) pairs: {r['feature_totals']['pairs']}; with a value: "
              f"{r['feature_totals']['with_value_pct']}%; missing: {r['feature_totals']['missing_pct']}%; "
              f"ingestion failures: {r['feature_totals']['ingestion_failed']}; zero in OSM: "
              f"{r['feature_totals']['zero_in_source']}; stale (computed from a superseded run): "
              f"{r['stale_features']}. Scored localities with every accessibility feature: "
              f"{r['localities_all_access_features']} / {scored}.", "",
              "| feature | ok | zero_in_source | missing_anchor | low_confidence_anchor | outside_coverage | ingestion_failed |",
              "|---|---|---|---|---|---|---|"]
    for f, s in r["feature_status"].items():
        lines.append(f"| {f} | " + " | ".join(str(s.get(k, 0)) for k in (
            "ok", "zero_in_source", "missing_anchor", "low_confidence_anchor", "outside_coverage",
            "ingestion_failed")) + " |")
    li = r["listings"]
    lines += ["", "## Listings", "",
              f"{li['listings']} listings promoted to core (of {li['staged']} staged). Scored localities with "
              f"≥5 listings: {li['localities_5plus']}; with a single listing: {li['localities_single']}. "
              f"Properties without coordinates (NULL): {li['properties_no_coords']}; "
              f"with a placeholder (0,0) (pre-migration-007 databases): {li['properties_zero_coords']}.",
              "", "## Latest pipeline runs", "", "| pipeline | status | started | duration s |", "|---|---|---|---|",
              *[f"| {p['pipeline']} | {p['status']} | {p['started_at'][:19]} | {p['duration_s']} |"
                for p in r["pipeline_runs"]]]
    return "\n".join(lines) + "\n"


def main() -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    OUT.mkdir(parents=True, exist_ok=True)
    with get_connection(Settings.from_env(), write=False) as conn:  # read-only report
        report = collect(conn)
        header, rows = coverage_matrix(conn)
    matrix = OUT / f"coverage_matrix_{stamp}.csv"
    with matrix.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    (OUT / f"data_quality_{stamp}.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (OUT / f"data_quality_{stamp}.md").write_text(to_markdown(report, matrix.name), encoding="utf-8")
    print(f"saved {OUT / f'data_quality_{stamp}.md'} and {matrix}")


if __name__ == "__main__":
    main()
