"""Load official ward polygons into core.admin_ward (idempotent).

    python -m elt.sources.wards
"""

from __future__ import annotations

import json
from pathlib import Path

from elt.common.config import Settings
from elt.common.database import get_connection

SOURCE_FILE = Path("data/raw/bbmp_wards.geojson")
SOURCE = "KGIS"


def load(settings: Settings, path: Path = SOURCE_FILE) -> tuple[int, int]:
    features = json.loads(path.read_text(encoding="utf-8"))["features"]
    loaded = invalid = 0
    with get_connection(settings) as conn:
        for feature in features:
            props, geometry = feature["properties"], feature["geometry"]
            if geometry["type"] not in ("Polygon", "MultiPolygon"):
                invalid += 1
                continue
            conn.execute(
                """
                INSERT INTO core.admin_ward (ward_key, source, source_id, ward_no, name, geometry,
                                             area_sqkm, source_file)
                SELECT %(key)s, %(source)s, %(source_id)s, %(ward_no)s, %(name)s, g,
                       ROUND((ST_Area(g::geography) / 1e6)::numeric, 3), %(file)s
                FROM (SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(
                          ST_SetSRID(ST_GeomFromGeoJSON(%(geojson)s), 4326)), 3)) AS g) t
                ON CONFLICT (ward_key) DO UPDATE SET
                    ward_no = EXCLUDED.ward_no, name = EXCLUDED.name, geometry = EXCLUDED.geometry,
                    area_sqkm = EXCLUDED.area_sqkm, source_file = EXCLUDED.source_file, loaded_at = NOW()
                """,
                {
                    "key": f"{SOURCE}:{props['KGISWardID']}",
                    "source": SOURCE,
                    "source_id": str(props["KGISWardID"]),
                    "ward_no": str(props.get("KGISWardNo") or ""),
                    "name": str(props["KGISWardName"]).strip(),
                    "geojson": json.dumps(geometry),
                    "file": str(path).replace("\\", "/"),
                },
            )
            loaded += 1
    return loaded, invalid


if __name__ == "__main__":
    n, bad = load(Settings.from_env())
    print(f"core.admin_ward: {n} wards loaded from {SOURCE_FILE} ({bad} non-polygon features skipped)")
