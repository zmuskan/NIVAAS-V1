from backend.app.rag.access import ACCESS_FEATURES
from elt.features.locality import (
    AMENITY_TYPES,
    CALCULATION_VERSION,
    FEATURES,
    FeaturePipelineResult,
)
from elt.sources.osm.mapping import CATEGORIES


def test_expected_amenity_types() -> None:
    assert set(AMENITY_TYPES) == {
        "metro_station", "bus_stop", "hospital", "clinic", "pharmacy", "school",
        "college", "restaurant", "park", "supermarket", "gym",
    }


def test_amenity_types_are_unique_and_ingested() -> None:
    assert len(AMENITY_TYPES) == len(set(AMENITY_TYPES))
    assert set(AMENITY_TYPES) == {c.amenity_type for c in CATEGORIES}


def test_feature_definitions() -> None:
    assert CALCULATION_VERSION == "access-v1"
    names = [f.name for f in FEATURES]
    assert len(names) == len(set(names))
    for f in FEATURES:
        assert f.amenity_type in AMENITY_TYPES
        assert f.kind in ("count", "nearest")
        assert f.radius_m > 0
        assert f.name.endswith("_m") == (f.kind == "nearest")


def test_backend_and_elt_feature_lists_agree() -> None:
    """NivBot (backend/app/rag/access.py) must describe exactly the features ELT writes."""
    elt = {f.name: f for f in FEATURES}
    assert set(elt) == set(ACCESS_FEATURES)
    for name, spec in ACCESS_FEATURES.items():
        assert spec.higher_is_better == elt[name].higher_is_better, name
        assert (spec.unit == "m") == (elt[name].kind == "nearest"), name


def test_pipeline_result() -> None:
    result = FeaturePipelineResult(localities_processed=9, features_written=171)
    assert result.localities_processed == 9
    assert result.features_written == 171
