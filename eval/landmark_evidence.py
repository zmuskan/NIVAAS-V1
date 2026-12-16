"""Evidence for the proposed landmark -> work-cluster mapping (read-only).

For each candidate workplace landmark, the reference point is the mean of the
OpenStreetMap bus stops / stations in core.amenity whose name is that
landmark (a stop named after a tech park sits at its gate). The script then
measures the distance from that point to the nearest member of every work
cluster in recommendation_service.WORK_CLUSTERS, using only resolved
high/medium locality anchors (core.locality_anchor), and applies the
proposed rule:

    map to cluster C  iff  d(C) <= MAX_KM  and  d(next cluster) >= RATIO * d(C)

Otherwise the landmark stays unmapped (reported as "not applied").

Local database only: refuses to run unless DATABASE_URL points at localhost.
Prints a Markdown table; nothing is written to the database.

    PYTHONIOENCODING=utf-8 .venv/Scripts/python eval/landmark_evidence.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.app.services.recommendation_service import WORK_CLUSTERS  # noqa: E402

MAX_KM = 3.0
RATIO = 2.0

# (landmark, regex over exact OSM stop names, canonical name in services/landmarks.py or None).
# Names are as they appear in OSM.
CANDIDATES: list[tuple[str, str, str | None]] = [
    ("Manyata Tech Park", r"^(Manyatha Tech Park|Manyata Embassy Business Park)$", "Manyata Tech Park"),
    ("ITPL (International Tech Park)", r"^(ITPL|ITPL Back Gate)$", "ITPL"),
    ("GR Tech Park", r"^GR Tech Park$", "GR Tech Park"),
    ("Prestige Technostar", r"^Prestige Technostar$", "Prestige Technostar"),
    ("Bagmane (stops 'Bagmane Rio' / 'Bagmane Onyx')", r"^(Bagmane Rio|Bagmane Onyx)$", "Bagmane Rio"),
    ("Bagmane (stop 'Bagmane Tech Park')", r"^Bagmane Tech Park$", None),
    ("Infosys, Electronic City", r"^Infosys Bus Station$", "Infosys Electronic City"),
    ("Wipro, Electronic City", r"^(Wipro Gate|Electronic City Wipro Main Gate|Wipro EC Bus Stand)$",
     "Wipro Electronic City"),
    ("Wipro (stop 'Wipro Mori Gate')", r"^Wipro Mori Gate$", None),
    ("Ecospace", r"^Ecospace$", None),
    ("Embassy Golf Links", r"^Embassy Golf Links$", "Embassy Golf Links"),
]

SQL = """
WITH pt AS (
    SELECT count(*) AS stops, avg(latitude) AS lat, avg(longitude) AS lon,
           max(ST_Distance(a.geometry::geography, c.g)) AS spread_m
    FROM core.amenity a,
         LATERAL (SELECT ST_SetSRID(ST_MakePoint(avg(longitude), avg(latitude)), 4326)::geography AS g
                  FROM core.amenity WHERE name ~ %(pat)s AND amenity_type IN ('bus_stop', 'metro_station')) c
    WHERE a.name ~ %(pat)s AND a.amenity_type IN ('bus_stop', 'metro_station')
)
SELECT pt.stops, pt.lat, pt.lon, pt.spread_m, l.name, la.confidence,
       ST_Distance(ST_SetSRID(ST_MakePoint(pt.lon, pt.lat), 4326)::geography, la.anchor::geography) / 1000 AS km
FROM pt
JOIN core.locality l ON l.name = ANY(%(members)s)
JOIN core.locality_anchor la ON la.locality_id = l.locality_id
WHERE la.status = 'resolved' AND la.confidence IN ('high', 'medium') AND la.anchor IS NOT NULL
"""


def evaluate(conn) -> list[dict]:
    """One row per candidate: stops, spread, per-cluster nearest member and the rule's verdict."""
    members = [m for ms in WORK_CLUSTERS.values() for m in ms]
    cluster_of = {m: c for c, ms in WORK_CLUSTERS.items() for m in ms}
    out = []
    for name, pat, canonical in CANDIDATES:
        rows = conn.execute(SQL, {"pat": pat, "members": members}).fetchall()
        if not rows or not rows[0][0]:
            out.append({"name": name, "canonical": canonical, "stops": 0, "cluster": None, "row": None})
            continue
        stops, lat, lon, spread = rows[0][:4]
        best: dict[str, tuple[float, str]] = {}
        for *_, loc, _conf, km in rows:
            c = cluster_of[loc]
            if c not in best or km < best[c][0]:
                best[c] = (km, loc)
        ranked = sorted(best.items(), key=lambda kv: kv[1][0])
        (c1, (d1, _l1)), (_, (d2, _)) = ranked[0], ranked[1]
        ok = d1 <= MAX_KM and d2 >= RATIO * d1
        dists = "; ".join(f"{c}: {loc} {km:.1f}" for c, (km, loc) in ranked)
        out.append({"name": name, "canonical": canonical, "stops": int(stops), "cluster": c1 if ok else None,
                    "row": f"| {name} | {stops} ({spread:.0f}) | {lat:.4f}, {lon:.4f} | {dists} | "
                           f"{'**' + c1 + '**' if ok else 'unmapped'} |"})
    return out


def main() -> None:
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL", "")
    if not any(h in url for h in ("localhost", "127.0.0.1")):
        raise SystemExit("refusing: DATABASE_URL is not a local database")
    print(f"Rule: map iff nearest cluster member <= {MAX_KM} km and next cluster >= {RATIO}x farther.\n")
    print("| landmark | OSM stops (spread m) | reference point | nearest member per cluster (km) | proposal |")
    print("|---|---|---|---|---|")
    with psycopg.connect(url) as conn:
        conn.read_only = True
        for r in evaluate(conn):
            print(r["row"] or f"| {r['name']} | 0 | - | - | unmapped (no OSM stop) |")


if __name__ == "__main__":
    main()
