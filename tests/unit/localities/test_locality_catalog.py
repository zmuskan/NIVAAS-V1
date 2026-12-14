"""Pure helpers of backend.app.services.locality_catalog."""

from backend.app.services.locality_catalog import _pivot, _ranks


def test_ranks_match_sql_rank_with_ties():
    items = {
        "a": {"final_score": 90.0},
        "b": {"final_score": 80.0},
        "c": {"final_score": 80.0},
        "d": {"final_score": 70.0},
        "e": {"final_score": None},
    }
    _ranks(items)
    assert [items[k]["final_rank"] for k in "abcd"] == [1, 2, 2, 4]
    assert items["e"]["final_rank"] is None
    assert all(i["rank_total"] == 4 for i in items.values())


def test_pivot_keeps_missing_values_as_none():
    rows = [
        {"locality_id": "1", "name": "A", "feature_name": "avg_rent", "feature_value": 100, "computed_at": None},
        {"locality_id": "1", "name": "A", "feature_name": "listing_count", "feature_value": None, "computed_at": None},
    ]
    item = _pivot(rows)["1"]
    assert item["avg_rent"] == 100.0
    assert item["listing_count"] is None
