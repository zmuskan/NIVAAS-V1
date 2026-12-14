from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


SUPPORTED_AMENITY_TYPES: frozenset[str] = frozenset(
    {
        "metro_station",
        "bus_stop",
        "hospital",
        "clinic",
        "pharmacy",
        "school",
        "college",
        "restaurant",
        "park",
        "supermarket",
        "gym",
    }
)


@dataclass(frozen=True, slots=True)
class Category:
    """One NIVAAS amenity type and the Overpass selectors that fetch it.

    Selectors are deliberately narrow: each real-world facility should be
    represented by one OSM object. In particular
      * metro: stations only, never ``subway_entrance`` (a station has
        several entrances);
      * bus: ``highway=bus_stop`` only; PTv2 ``platform``/``stop_position``
        objects usually duplicate the same physical stop.
    """

    amenity_type: str
    selectors: tuple[str, ...]
    # parks are areas; fetch their outline so distances are measured to the
    # park edge rather than to its centre
    fetch_geometry: bool = False


CATEGORIES: tuple[Category, ...] = (
    Category("metro_station", (
        'nwr["railway"="station"]["station"~"^(subway|light_rail)$"]',
        'nwr["railway"="station"]["subway"="yes"]',
        'nwr["public_transport"="station"]["subway"="yes"]',
    )),
    Category("bus_stop", (
        'node["highway"="bus_stop"]',
        'nwr["amenity"="bus_station"]',
    )),
    Category("hospital", ('nwr["amenity"="hospital"]',)),
    Category("clinic", ('nwr["amenity"~"^(clinic|doctors)$"]',)),
    Category("pharmacy", ('nwr["amenity"="pharmacy"]', 'nwr["healthcare"="pharmacy"]')),
    Category("school", ('nwr["amenity"="school"]',)),
    Category("college", ('nwr["amenity"~"^(college|university)$"]',)),
    Category("restaurant", ('nwr["amenity"~"^(restaurant|fast_food|food_court|cafe)$"]',)),
    Category("park", ('nwr["leisure"~"^(park|garden)$"]',), fetch_geometry=True),
    Category("supermarket", ('nwr["shop"~"^(supermarket|grocery|greengrocer|convenience)$"]',)),
    Category("gym", ('nwr["leisure"="fitness_centre"]', 'nwr["amenity"="gym"]')),
)

CATEGORY_BY_TYPE: dict[str, Category] = {c.amenity_type: c for c in CATEGORIES}


def map_osm_category(tags: Mapping[str, str]) -> str | None:
    """Map OSM tags into the NIVAAS amenity taxonomy.

    Order matters: an object matching several categories (a hospital that is
    also tagged as a pharmacy) gets the first, most specific one.
    """

    amenity = tags.get("amenity")
    shop = tags.get("shop")
    leisure = tags.get("leisure")
    railway = tags.get("railway")
    public_transport = tags.get("public_transport")
    station = tags.get("station")

    # Metro / rapid-transit stations (entrances are not stations)
    if railway == "station" and (station in {"subway", "light_rail"} or tags.get("subway") == "yes"):
        return "metro_station"

    if public_transport == "station" and tags.get("subway") == "yes" and railway != "subway_entrance":
        return "metro_station"

    # Bus stops
    if tags.get("highway") == "bus_stop" or amenity == "bus_station":
        return "bus_stop"

    # Healthcare
    if amenity == "hospital":
        return "hospital"

    if amenity in {"clinic", "doctors"}:
        return "clinic"

    if amenity == "pharmacy" or tags.get("healthcare") == "pharmacy":
        return "pharmacy"

    # Education
    if amenity == "school":
        return "school"

    if amenity in {"college", "university"}:
        return "college"

    # Food
    if amenity in {"restaurant", "fast_food", "food_court", "cafe"}:
        return "restaurant"

    # Parks
    if leisure in {"park", "garden"}:
        return "park"

    # Grocery
    if shop in {"supermarket", "grocery", "greengrocer", "convenience"}:
        return "supermarket"

    # Fitness (outdoor fitness stations are equipment, not gyms)
    if leisure == "fitness_centre" or amenity == "gym":
        return "gym"

    return None


def source_category(tags: Mapping[str, str]) -> str | None:
    """The key=value that classified the object, kept for provenance."""
    for key in ("railway", "public_transport", "highway", "amenity", "healthcare", "leisure", "shop"):
        value = tags.get(key)
        if value:
            return f"{key}={value}"
    return None
