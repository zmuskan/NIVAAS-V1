"""Feature generators: standalone safety and complete regeneration, on the local database.

Every generator runs on one connection whose commit() does nothing, and the test always
ends with a real ROLLBACK, so the database is never changed (an interrupted run rolls back
too: nothing was committed). Refuses a non-local DATABASE_URL.
"""

from __future__ import annotations

import importlib
from contextlib import contextmanager

import pytest

psycopg = pytest.importorskip("psycopg")

from backend.app.feature_engineering.generate_locality_features import BASE_FEATURES  # noqa: E402

# db/build_local.py CORE_STEPS order -> entry function of each feature generator
GENERATORS = {
    "generate_locality_features": "generate_locality_features",
    "density_feature_generator": "generate_density_score",
    "generate_recommendation_features": "generate_recommendation_features",
    "generate_lifestyle_scores": "generate_lifestyle_scores",
    "generate_legacy_overall_score": "generate_legacy_overall_score",
    "generate_overall_scores": "generate_final_scores",
}


class _NoCommit:
    """The real connection, except that commit() is a no-op."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def commit(self):
        pass


@pytest.fixture
def tx(monkeypatch):
    from backend.app.config import settings
    from backend.app.write_guard import is_local

    if not is_local(settings.DATABASE_URL):
        pytest.skip("runs only against the local database")
    try:
        conn = psycopg.connect(settings.DATABASE_URL, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    conn.execute("SET LOCAL lock_timeout = '5s'")

    @contextmanager
    def same_connection():
        yield _NoCommit(conn)

    for module in GENERATORS:
        mod = importlib.import_module(f"backend.app.feature_engineering.{module}")
        monkeypatch.setattr(mod, "get_connection", same_connection)
        for name in ("init_pool", "close_pool"):
            if hasattr(mod, name):
                monkeypatch.setattr(mod, name, lambda: None)
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _run(module: str) -> None:
    mod = importlib.import_module(f"backend.app.feature_engineering.{module}")
    getattr(mod, GENERATORS[module])()


def _snapshot(conn) -> dict[tuple[str, str], float]:
    rows = conn.execute("SELECT locality_id::text, feature_name, feature_value "
                        "FROM feature_store.locality_feature").fetchall()
    return {(lid, name): value for lid, name, value in rows}


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(abs(a[k] - b[k]) < 1e-6 for k in a)


def test_generator_list_follows_the_build_order():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "db" / "build_local.py"
    spec = importlib.util.spec_from_file_location("build_local", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    steps = [s[1].rsplit(".", 1)[1] for s in build.CORE_STEPS
             if len(s) == 2 and s[1].startswith("backend.app.feature_engineering.")]
    assert steps == list(GENERATORS)


def test_standalone_base_features_keep_every_other_feature_group(tx):
    before = _snapshot(tx)
    assert before, "empty feature store"
    _run("generate_locality_features")
    after = _snapshot(tx)
    others = lambda snap: {k: v for k, v in snap.items() if k[1] not in BASE_FEATURES}  # noqa: E731
    assert others(before) and _same(others(before), others(after))
    # the base features themselves are recomputed from unchanged listings
    base = lambda snap: {k: v for k, v in snap.items() if k[1] in BASE_FEATURES}  # noqa: E731
    assert _same(base(before), base(after))


def test_full_generator_order_regenerates_every_feature(tx):
    before = _snapshot(tx)
    for module in GENERATORS:
        _run(module)
    after = _snapshot(tx)
    assert {k[1] for k in after} == {k[1] for k in before}
    assert _same(before, after)
