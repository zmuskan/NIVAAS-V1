"""The core listing sample is deterministic and never mixed with an older sample."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from elt.core import pipeline as core_pipeline
from elt.core.repository import CoreRepository


def test_sample_order_is_content_based():
    order = CoreRepository._SAMPLE_ORDER.lower()
    assert "random" not in order
    # raw_listing_id is a gen_random_uuid() value, so ordering by it differs per database.
    assert "raw_listing_id" not in order
    assert order.startswith("md5(r.payload::text)")


class _FakeRepository:
    def __init__(self, outside: int, nullable: bool = True):
        self.outside = outside
        self.nullable = nullable
        self.processed: list = []
        self.closed = False

    def coordinates_nullable(self):
        return self.nullable

    def seed_localities_from_staging(self):
        self.seeded = True

    def fetch_staging_records(self, limit):
        return [SimpleNamespace(raw_listing_id=i) for i in range(3)]

    def loaded_outside_sample(self, records):
        return self.outside

    def process_record(self, record):
        self.processed.append(record)
        return True

    def close(self):
        self.closed = True


def _pipeline(repo) -> core_pipeline.CorePipeline:
    p = core_pipeline.CorePipeline.__new__(core_pipeline.CorePipeline)
    p.repository = repo
    return p


def test_refuses_to_mix_samples():
    repo = _FakeRepository(outside=492)
    with pytest.raises(core_pipeline.SampleMismatchError, match="492"):
        _pipeline(repo).run()
    assert repo.processed == []
    assert repo.closed


def test_loads_when_database_matches_sample():
    repo = _FakeRepository(outside=0)
    stats = _pipeline(repo).run()
    assert stats.total_listings_created == 3
    assert repo.closed


def test_refuses_a_database_without_migration_007():
    repo = _FakeRepository(outside=0, nullable=False)
    with pytest.raises(core_pipeline.SchemaNotMigratedError, match="db/migrate.py"):
        _pipeline(repo).run()
    assert repo.processed == [] and not hasattr(repo, "seeded") and repo.closed


@pytest.mark.parametrize("lat, lon", [(None, None), (12.97, None), (None, 77.59)])
def test_missing_coordinates_are_stored_as_null_never_zero(lat, lon):
    """No placeholder and no half pair: process_record hands NULL, NULL to the insert."""
    repo = CoreRepository.__new__(CoreRepository)
    captured = {}
    repo.lookup_locality_id = lambda name: "loc"
    repo.lookup_scrape_source_id = lambda run: "src"
    repo.get_or_create_property = lambda **kw: captured.update(kw) or "prop"
    repo.insert_listing = lambda **kw: None
    repo._conn = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    record = SimpleNamespace(staging_listing_id=1, locality="Indiranagar", scrape_run_id=1, raw_listing_id=1,
                             property_type="Apartment", bhk=2, bathrooms=2, area_sqft=1000.0,
                             furnishing_status=None, latitude=lat, longitude=lon, external_listing_id=None,
                             listing_url=None, rent_amount=20000, deposit_amount=None, maintenance_amount=None)
    assert repo.process_record(record) is True
    assert captured["latitude"] is None and captured["longitude"] is None


def test_known_coordinates_are_kept():
    repo = CoreRepository.__new__(CoreRepository)
    captured = {}
    repo.lookup_locality_id = lambda name: "loc"
    repo.lookup_scrape_source_id = lambda run: "src"
    repo.get_or_create_property = lambda **kw: captured.update(kw) or "prop"
    repo.insert_listing = lambda **kw: None
    repo._conn = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    record = SimpleNamespace(staging_listing_id=1, locality="Indiranagar", scrape_run_id=1, raw_listing_id=1,
                             property_type="Apartment", bhk=2, bathrooms=2, area_sqft=1000.0,
                             furnishing_status=None, latitude=12.97, longitude=77.64, external_listing_id=None,
                             listing_url=None, rent_amount=20000, deposit_amount=None, maintenance_amount=None)
    repo.process_record(record)
    assert (captured["latitude"], captured["longitude"]) == (12.97, 77.64)
