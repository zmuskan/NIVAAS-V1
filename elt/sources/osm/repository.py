from __future__ import annotations

import json
from dataclasses import dataclass

from psycopg import Connection

from elt.sources.osm.models import AmenityRecord


SOURCE = "OpenStreetMap"


@dataclass(frozen=True, slots=True)
class UpsertCounts:
    processed: int
    inserted: int = 0
    updated: int = 0


class AmenityRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def upsert_many(
        self,
        amenities: list[AmenityRecord],
        *,
        pipeline_run_id: str | None = None,
    ) -> UpsertCounts:
        """Idempotent upsert keyed by the stable OSM identity (osm_type, osm_id).

        ``last_seen_at``/``pipeline_run_id`` mark the snapshot the object was
        last present in; objects deleted from OSM keep their row but drop out
        of feature computation because their run id is no longer current.
        """
        if not amenities:
            return UpsertCounts(processed=0)

        # One row per OSM object even if two selectors returned it.
        unique: dict[tuple[str, int], AmenityRecord] = {}
        for amenity in amenities:
            unique.setdefault((amenity.osm_type, amenity.osm_id), amenity)

        sql = """
            INSERT INTO core.amenity (
                name, amenity_type, address, latitude, longitude, geometry,
                osm_type, osm_id, source, source_category, tags, footprint,
                pipeline_run_id, first_seen_at, last_seen_at, updated_at
            )
            VALUES (
                %(name)s, %(amenity_type)s, %(address)s, %(latitude)s, %(longitude)s,
                ST_SetSRID(ST_MakePoint(%(longitude)s, %(latitude)s), 4326),
                %(osm_type)s, %(osm_id)s, %(source)s, %(source_category)s, %(tags)s::jsonb,
                CASE WHEN %(footprint)s::text IS NULL THEN NULL
                     ELSE ST_CollectionExtract(ST_MakeValid(
                              ST_SetSRID(ST_GeomFromGeoJSON(%(footprint)s::text), 4326)), 3)
                END,
                %(pipeline_run_id)s, NOW(), NOW(), NOW()
            )
            ON CONFLICT (osm_type, osm_id)
            DO UPDATE SET
                name = EXCLUDED.name,
                amenity_type = EXCLUDED.amenity_type,
                address = EXCLUDED.address,
                latitude = EXCLUDED.latitude,
                longitude = EXCLUDED.longitude,
                geometry = EXCLUDED.geometry,
                source = EXCLUDED.source,
                source_category = EXCLUDED.source_category,
                tags = EXCLUDED.tags,
                footprint = EXCLUDED.footprint,
                pipeline_run_id = EXCLUDED.pipeline_run_id,
                first_seen_at = COALESCE(core.amenity.first_seen_at, EXCLUDED.first_seen_at),
                last_seen_at = EXCLUDED.last_seen_at,
                updated_at = NOW()
            RETURNING (xmax = 0) AS inserted
        """

        parameters = [
            {
                "name": amenity.name,
                "amenity_type": amenity.amenity_type,
                "address": amenity.address,
                "latitude": amenity.latitude,
                "longitude": amenity.longitude,
                "osm_type": amenity.osm_type,
                "osm_id": amenity.osm_id,
                "source": SOURCE,
                "source_category": amenity.source_category,
                "tags": json.dumps(amenity.tags, ensure_ascii=False),
                "footprint": json.dumps(amenity.footprint) if amenity.footprint else None,
                "pipeline_run_id": pipeline_run_id,
            }
            for amenity in unique.values()
        ]

        inserted = 0
        with self._connection.cursor() as cursor:
            cursor.executemany(sql, parameters, returning=True)
            while True:
                row = cursor.fetchone()
                if row is not None and row[0]:
                    inserted += 1
                if not cursor.nextset():
                    break

        return UpsertCounts(processed=len(parameters), inserted=inserted,
                            updated=len(parameters) - inserted)
