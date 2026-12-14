"""OpenStreetMap category mapping and element normalisation (no network)."""

from elt.sources.osm.client import BoundingBox, OverpassClient
from elt.sources.osm.mapping import CATEGORY_BY_TYPE, map_osm_category
from elt.sources.osm.normalizer import extract_footprint, normalize_element


def test_metro_stations_exclude_entrances():
    assert map_osm_category({"railway": "station", "station": "subway"}) == "metro_station"
    assert map_osm_category({"railway": "subway_entrance"}) is None
    assert map_osm_category({"railway": "station"}) is None  # mainline rail is not metro


def test_category_mapping_and_precedence():
    assert map_osm_category({"highway": "bus_stop"}) == "bus_stop"
    assert map_osm_category({"amenity": "doctors"}) == "clinic"
    assert map_osm_category({"healthcare": "pharmacy"}) == "pharmacy"
    assert map_osm_category({"amenity": "hospital", "healthcare": "pharmacy"}) == "hospital"
    assert map_osm_category({"amenity": "university"}) == "college"
    assert map_osm_category({"amenity": "cafe"}) == "restaurant"
    assert map_osm_category({"leisure": "garden"}) == "park"
    assert map_osm_category({"shop": "convenience"}) == "supermarket"
    assert map_osm_category({"leisure": "fitness_centre"}) == "gym"
    assert map_osm_category({"amenity": "bank"}) is None


def test_normalize_skips_other_categories_and_out_of_bbox():
    el = {"type": "node", "id": 5, "lat": 12.93, "lon": 77.62, "tags": {"amenity": "hospital", "name": "X"}}
    assert normalize_element(el, expected_type="hospital").name == "X"
    assert normalize_element(el, expected_type="clinic") is None
    assert normalize_element(el, bbox=(13.0, 77.0, 13.5, 78.0)) is None


def test_unnamed_objects_stay_unnamed():
    el = {"type": "node", "id": 6, "lat": 12.93, "lon": 77.62, "tags": {"highway": "bus_stop"}}
    assert normalize_element(el).name is None


def test_park_footprint_from_closed_way():
    ring = [{"lat": 12.0, "lon": 77.0}, {"lat": 12.0, "lon": 77.01}, {"lat": 12.01, "lon": 77.01},
            {"lat": 12.0, "lon": 77.0}]
    fp = extract_footprint({"type": "way", "geometry": ring})
    assert fp["type"] == "MultiPolygon" and len(fp["coordinates"][0][0]) == 4
    assert extract_footprint({"type": "way", "geometry": ring[:-1] + [{"lat": 12.5, "lon": 77.5}]}) is None
    el = {"type": "way", "id": 7, "bounds": {"minlat": 12.0, "maxlat": 12.01, "minlon": 77.0, "maxlon": 77.01},
          "geometry": ring, "tags": {"leisure": "park"}}
    rec = normalize_element(el, expected_type="park")
    assert rec.footprint is not None and abs(rec.latitude - 12.005) < 1e-9


def test_overpass_query_is_bounded_and_uses_category_selectors():
    bbox = BoundingBox(12.8, 77.4, 13.2, 77.8)
    client = OverpassClient.__new__(OverpassClient)  # no HTTP client needed to build a query
    client._query_timeout = 180
    q = client.build_query(CATEGORY_BY_TYPE["park"], bbox)
    assert "(12.80000,77.40000,13.20000,77.80000)" in q
    assert "leisure" in q and "out geom" in q
