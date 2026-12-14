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
    def __init__(self, outside: int):
        self.outside = outside
        self.processed: list = []
        self.closed = False

    def seed_localities_from_staging(self):
        pass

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
