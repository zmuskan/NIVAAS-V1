from __future__ import annotations

from typing import Any

from elt.sources.osm.mapping import map_osm_category, source_category
from elt.sources.osm.models import (
    AmenityRecord,
    SUPPORTED_OSM_TYPES,
)


def _extract_coordinates(
    element: dict[str, Any],
) -> tuple[float, float] | None:
    osm_type = element.get("type")

    if osm_type == "node":
        latitude = element.get("lat")
        longitude = element.get("lon")
    else:
        center = element.get("center") or {}
        latitude = center.get("lat")
        longitude = center.get("lon")

        # `out geom` returns bounds instead of a center
        if latitude is None and isinstance(element.get("bounds"), dict):
            b = element["bounds"]
            try:
                latitude = (float(b["minlat"]) + float(b["maxlat"])) / 2
                longitude = (float(b["minlon"]) + float(b["maxlon"])) / 2
            except (KeyError, TypeError, ValueError):
                return None

    if latitude is None or longitude is None:
        return None

    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return None

    if not (-90 <= latitude <= 90):
        return None

    if not (-180 <= longitude <= 180):
        return None

    return latitude, longitude


def _ring(points: Any) -> list[list[float]] | None:
    if not isinstance(points, list) or len(points) < 4:
        return None
    try:
        ring = [[float(p["lon"]), float(p["lat"])] for p in points]
    except (KeyError, TypeError, ValueError):
        return None
    if ring[0] != ring[-1]:
        return None  # open way: a line, not an area
    return ring


def extract_footprint(element: dict[str, Any]) -> dict[str, Any] | None:
    """GeoJSON MultiPolygon of the closed outer rings in an `out geom` element.

    Ways contribute their own ring; relations contribute closed ``outer``
    members. Outer rings split across several member ways are not stitched
    together, so such relations get no footprint and fall back to their
    point (recorded, not guessed).
    """
    polygons: list[list[list[list[float]]]] = []
    if element.get("type") == "way":
        ring = _ring(element.get("geometry"))
        if ring:
            polygons.append([ring])
    elif element.get("type") == "relation":
        for member in element.get("members") or []:
            if member.get("type") == "way" and member.get("role") in ("outer", ""):
                ring = _ring(member.get("geometry"))
                if ring:
                    polygons.append([ring])
    if not polygons:
        return None
    return {"type": "MultiPolygon", "coordinates": polygons}


def _build_address(tags: dict[str, Any]) -> str | None:
    house_number = tags.get("addr:housenumber")
    street = tags.get("addr:street")
    suburb = tags.get("addr:suburb")
    city = tags.get("addr:city")
    postcode = tags.get("addr:postcode")

    components: list[str] = []

    if house_number and street:
        components.append(f"{house_number} {street}")
    else:
        if house_number:
            components.append(str(house_number))
        if street:
            components.append(str(street))

    for value in (suburb, city, postcode):
        if value:
            components.append(str(value))

    if not components:
        return None

    return ", ".join(components)


def normalize_element(
    element: dict[str, Any],
    *,
    expected_type: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> AmenityRecord | None:
    """Convert one Overpass element into an AmenityRecord, or None to skip it.

    ``expected_type``: the category the query asked for; elements whose tags
    map to a different category are skipped here (they are ingested by their
    own category's query), which keeps each OSM object in exactly one type.
    ``bbox``: (south, west, north, east); points outside are rejected.
    """
    osm_type = element.get("type")

    if osm_type not in SUPPORTED_OSM_TYPES:
        return None

    osm_id = element.get("id")

    if osm_id is None:
        return None

    try:
        osm_id = int(osm_id)
    except (TypeError, ValueError):
        return None

    if osm_id <= 0:
        return None

    raw_tags = element.get("tags")

    if not isinstance(raw_tags, dict):
        return None

    tags = {
        str(key): str(value)
        for key, value in raw_tags.items()
        if value is not None
    }

    amenity_type = map_osm_category(tags)

    if amenity_type is None:
        return None

    if expected_type is not None and amenity_type != expected_type:
        return None

    coordinates = _extract_coordinates(element)

    if coordinates is None:
        return None

    latitude, longitude = coordinates

    if bbox is not None:
        south, west, north, east = bbox
        if not (south <= latitude <= north and west <= longitude <= east):
            return None

    # Unnamed objects stay unnamed: a placeholder name would make unrelated
    # unnamed objects look like duplicates of each other.
    name = tags.get("name") or tags.get("name:en")
    name = name.strip()[:255] if name and name.strip() else None

    return AmenityRecord(
        osm_type=osm_type,
        osm_id=osm_id,
        name=name,
        amenity_type=amenity_type,
        latitude=latitude,
        longitude=longitude,
        address=_build_address(tags),
        tags=tags,
        source_category=source_category(tags),
        footprint=extract_footprint(element),
    )
