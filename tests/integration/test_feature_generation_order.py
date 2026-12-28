"""Feature-store refresh (backend/app/feature_engineering/pipeline.py).

Graph tests need no database. Database tests run against the local database only and
never change it: they use ``pipeline.apply`` on a connection that always ends with
ROLLBACK, except the failure test, which runs the real committing ``refresh`` with a
stage that raises, and then proves nothing was committed.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest

from backend.app.feature_engineering import pipeline
from backend.app.feature_engineering.pipeline import BASE_FEATURES, STAGE_NAMES, STAGES, plan

ROOT = Path(__file__).resolve().parents[2]

# --- graph (no database) ---------------------------------------------------------------


def test_every_stage_reads_only_what_an_earlier_stage_writes():
    written: set[str] = set()
    for stage in STAGES:
        assert set(stage.reads) <= written, stage.module
        assert not set(stage.writes) & written, f"{stage.module} rewrites another stage's feature"
        written |= set(stage.writes)


@pytest.mark.parametrize("start, expected", [
    (None, list(STAGE_NAMES)),
    ("generate_locality_features", list(STAGE_NAMES)),
    ("density_feature_generator",
     ["density_feature_generator", "generate_legacy_overall_score", "generate_overall_scores"]),
    ("generate_recommendation_features",
     ["generate_recommendation_features", "generate_lifestyle_scores",
      "generate_legacy_overall_score", "generate_overall_scores"]),
    ("generate_lifestyle_scores",
     ["generate_lifestyle_scores", "generate_legacy_overall_score", "generate_overall_scores"]),
    ("generate_legacy_overall_score", ["generate_legacy_overall_score"]),
    ("generate_overall_scores", ["generate_overall_scores"]),
])
def test_a_stage_always_runs_with_its_dependents(start, expected):
    assert [s.module for s in plan(start)] == expected


def test_unknown_stage_is_refused():
    with pytest.raises(ValueError):
        plan("generate_everything")


def test_build_runs_the_pipeline_once_and_no_stage_on_its_own():
    spec = importlib.util.spec_from_file_location("build_local", ROOT / "db" / "build_local.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    modules = [s[1] for s in build.CORE_STEPS if len(s) == 2 and s[0] == "-m"]
    fe = [m for m in modules if m.startswith("backend.app.feature_engineering.")]
    assert fe == ["backend.app.feature_engineering.pipeline"]
    # after the core load, before the analytics that read the scores
    assert modules.index("elt.core") < modules.index(fe[0]) < modules.index("elt.analytics")


@pytest.mark.parametrize("module", STAGE_NAMES)
def test_every_stage_module_exposes_write_and_delegates_to_the_pipeline(module):
    mod = importlib.import_module(f"backend.app.feature_engineering.{module}")
    assert callable(mod.write) and mod.STAGE == module
    src = (ROOT / "backend/app/feature_engineering" / f"{module}.py").read_text(encoding="utf-8")
    assert "commit()" not in src, "a stage must not commit: the pipeline owns the transaction"
    assert "pipeline.refresh(STAGE)" in src and "pipeline.run_stage_cli(STAGE)" in src


# --- database ---------------------------------------------------------------------------

psycopg = pytest.importorskip("psycopg")


def _url() -> str:
    from backend.app.config import settings
    from backend.app.write_guard import is_local

    if not is_local(settings.DATABASE_URL):
        pytest.skip("runs only against the local database")
    return settings.DATABASE_URL


@pytest.fixture
def tx():
    url = _url()
    try:
        conn = psycopg.connect(url, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    conn.execute("SET lock_timeout = '5s'")
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


def _snapshot(conn) -> dict[tuple[str, str], float]:
    rows = conn.execute("SELECT locality_id::text, feature_name, feature_value "
                        "FROM feature_store.locality_feature").fetchall()
    return {(lid, name): value for lid, name, value in rows}


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(abs(a[k] - b[k]) < 1e-6 for k in a)


OWNED = {f for s in STAGES for f in s.writes}


def test_the_stored_feature_store_is_consistent(tx):
    assert pipeline.check(tx) == []


def test_full_refresh_reproduces_every_value_and_keeps_other_features(tx):
    before = _snapshot(tx)
    assert before, "empty feature store"
    written = pipeline.apply(tx)
    after = _snapshot(tx)
    assert _same(before, after)
    others = {k for k in before if k[1] not in OWNED}
    assert others, "expected the OSM accessibility features to be present"
    assert list(written) == list(STAGE_NAMES)


def test_repeated_refresh_is_idempotent(tx):
    pipeline.apply(tx)
    first = _snapshot(tx)
    pipeline.apply(tx)
    assert _same(first, _snapshot(tx))


def test_standalone_base_stage_refreshes_its_dependents(tx):
    """Change the listings inside the transaction: a standalone base run must carry the
    change through to final_score instead of leaving the derived scores stale."""
    lid, avg = tx.execute("SELECT locality_id, feature_value FROM feature_store.locality_feature "
                          "WHERE feature_name = 'avg_rent' ORDER BY feature_value, locality_id "
                          "LIMIT 1 OFFSET 90").fetchone()  # mid-ranked: neither the max nor the min
    old_final = tx.execute("SELECT feature_value FROM feature_store.locality_feature "
                           "WHERE locality_id = %s AND feature_name = 'final_score'", (lid,)).fetchone()[0]
    tx.execute("""UPDATE core.listing li SET rent_amount = rent_amount / 2
                  FROM core.property p WHERE p.property_id = li.property_id AND p.locality_id = %s""", (lid,))
    pipeline.apply(tx, "generate_locality_features")
    new_avg, new_final = (tx.execute(
        "SELECT feature_value FROM feature_store.locality_feature WHERE locality_id = %s "
        "AND feature_name = %s", (lid, n)).fetchone()[0] for n in ("avg_rent", "final_score"))
    assert new_avg == pytest.approx(avg / 2)
    assert new_final != old_final  # the derived score followed the base feature
    assert pipeline.check(tx) == []


@pytest.mark.parametrize("stage", STAGE_NAMES)
def test_each_stage_writes_only_its_own_features(tx, stage):
    before = _snapshot(tx)
    mod = importlib.import_module(f"backend.app.feature_engineering.{stage}")
    with tx.cursor() as cur:
        n = mod.write(cur)
    after = _snapshot(tx)
    own = set(next(s for s in STAGES if s.module == stage).writes)
    keep = lambda snap: {k: v for k, v in snap.items() if k[1] not in own}  # noqa: E731
    assert _same(keep(before), keep(after))
    assert n == sum(1 for k in after if k[1] in own) > 0


def test_check_detects_a_missing_and_a_stale_score(tx):
    lid = tx.execute("SELECT locality_id FROM feature_store.locality_feature "
                     "WHERE feature_name = 'final_score' LIMIT 1").fetchone()[0]
    tx.execute("DELETE FROM feature_store.locality_feature WHERE locality_id = %s "
               "AND feature_name = 'final_score'", (lid,))
    tx.execute("UPDATE feature_store.locality_feature SET computed_at = now() + interval '1 day' "
               "WHERE feature_name = 'avg_rent'")
    problems = " | ".join(pipeline.check(tx))
    assert "final_score" in problems and "stale" in problems


def test_a_failure_halfway_commits_nothing(monkeypatch):
    url = _url()
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            before = _snapshot(conn)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")

    lifestyle = importlib.import_module("backend.app.feature_engineering.generate_lifestyle_scores")
    real = lifestyle.write

    def fail_after_deleting(cur):
        real(cur)  # its own features are already deleted and rewritten, earlier stages too
        raise RuntimeError("injected failure")

    monkeypatch.setattr(lifestyle, "write", fail_after_deleting)
    with pytest.raises(RuntimeError, match="injected failure"):
        pipeline.refresh(database_url=url)
    with psycopg.connect(url) as conn:
        after = _snapshot(conn)
        assert _same(before, after)
        assert pipeline.check(conn) == []


def test_an_inconsistent_result_is_rolled_back(monkeypatch):
    url = _url()
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            before = _snapshot(conn)
    except psycopg.OperationalError:
        pytest.skip("NIVAAS database not reachable")
    final = importlib.import_module("backend.app.feature_engineering.generate_overall_scores")
    monkeypatch.setattr(final, "write", lambda cur: cur.execute(
        "DELETE FROM feature_store.locality_feature WHERE feature_name = 'final_score'") or 0)
    with pytest.raises(pipeline.FeatureStoreInconsistent):
        pipeline.refresh(database_url=url)
    with psycopg.connect(url) as conn:
        assert _same(before, _snapshot(conn))


def test_base_features_constant_is_shared():
    from backend.app.feature_engineering import generate_locality_features

    assert generate_locality_features.BASE_FEATURES == BASE_FEATURES
