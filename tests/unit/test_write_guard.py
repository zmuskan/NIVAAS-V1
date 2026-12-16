"""Destructive build and feature scripts refuse a non-local DATABASE_URL (no database needed)."""

from __future__ import annotations

import pytest

from backend.app.write_guard import OVERRIDE, is_local, require_local_database


@pytest.mark.parametrize("url", ["postgresql://nivaas:pw@localhost:5432/nivaas", "postgresql://u@127.0.0.1/n",
                                 "postgresql://u@postgres:5432/n", "dbname=nivaas", "host=::1 dbname=n"])
def test_local_targets_are_allowed(url):
    assert is_local(url)
    require_local_database(url)


@pytest.mark.parametrize("url", ["postgresql://postgres.abc:secretpw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
                                 "postgresql://u:pw@db.example.com/n", "postgresql://u@localhost,remote.example.com/n",
                                 "not a url at all ::"])
def test_remote_targets_are_refused_without_leaking_the_url(url, monkeypatch):
    monkeypatch.delenv(OVERRIDE, raising=False)
    with pytest.raises(SystemExit) as exc:
        require_local_database(url, script="build")
    assert "secretpw" not in str(exc.value) and "supabase" not in str(exc.value)
    monkeypatch.setenv(OVERRIDE, "1")
    require_local_database(url)  # an explicit, per-run override


# ---- every database-writing entry point refuses a remote host (mocked; nothing connects) ----

import re  # noqa: E402
import runpy  # noqa: E402
from pathlib import Path  # noqa: E402

import psycopg  # noqa: E402

REMOTE = "postgresql://writer:secretpw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
ROOT = Path(__file__).resolve().parents[2]


class Connected(Exception):
    pass


@pytest.fixture
def no_db(monkeypatch):
    """Any real connection attempt fails loudly; the guard must stop the script before one."""
    def refuse(*a, **k):
        raise Connected()
    monkeypatch.delenv(OVERRIDE, raising=False)
    monkeypatch.setattr(psycopg, "connect", refuse)
    import backend.app.database as database
    monkeypatch.setattr(database, "init_pool", refuse)
    monkeypatch.setattr(database, "get_connection", refuse)


def _refused(exc):
    assert "secretpw" not in str(exc.value) and "supabase" not in str(exc.value)


def test_elt_connection_refuses_remote_writes_but_allows_reads(no_db):
    from elt.common.config import Settings
    from elt.common.database import get_connection

    with pytest.raises(SystemExit) as exc:
        with get_connection(Settings(database_url=REMOTE)):
            pass
    _refused(exc)
    with pytest.raises(Connected):  # read-only callers (elt.quality) reach the database
        with get_connection(Settings(database_url=REMOTE), write=False):
            pass
    with pytest.raises(Connected):  # local writes proceed to connect
        with get_connection(Settings(database_url="postgresql://u@localhost/nivaas")):
            pass


def test_elt_connection_override_is_explicit(no_db, monkeypatch):
    from elt.common.config import Settings
    from elt.common.database import get_connection

    monkeypatch.setenv(OVERRIDE, "1")
    with pytest.raises(Connected):
        with get_connection(Settings(database_url=REMOTE)):
            pass


@pytest.mark.parametrize("module, cls", [("elt.staging.repository", "StagingRepository"),
                                         ("elt.sources.rentals.repository", "RentalRepository")])
def test_ingestion_repositories_refuse_remote(no_db, monkeypatch, module, cls):
    import importlib

    from elt.common.config import Settings

    mod = importlib.import_module(module)
    monkeypatch.setattr(mod, "settings", Settings(database_url=REMOTE))
    with pytest.raises(SystemExit) as exc:
        getattr(mod, cls)()
    _refused(exc)


@pytest.mark.parametrize("module", [
    "backend.app.feature_engineering.generate_locality_features",
    "backend.app.feature_engineering.density_feature_generator",
    "backend.app.feature_engineering.generate_recommendation_features",
    "backend.app.feature_engineering.generate_lifestyle_scores",
    "backend.app.feature_engineering.generate_legacy_overall_score",
    "backend.app.feature_engineering.generate_overall_scores",
    "backend.app.feature_engineering.pipeline",
    "backend.app.analytics.generate_locality_mapping",
    "backend.app.analytics.generate_locality_metrics_legacy",
    "backend.app.data_quality.load_locality_mapping",
])
@pytest.mark.filterwarnings("ignore:.*found in sys.modules after import of package:RuntimeWarning")
def test_backend_write_scripts_refuse_remote(no_db, monkeypatch, module):
    from backend.app.config import settings

    monkeypatch.setattr(settings, "DATABASE_URL", REMOTE)
    with pytest.raises(SystemExit) as exc:
        runpy.run_module(module, run_name="__main__")
    _refused(exc)


def test_migrate_refuses_remote_apply_but_status_only_reads(no_db, monkeypatch):
    import db.migrate as migrate

    monkeypatch.setenv("DATABASE_URL", REMOTE)
    with pytest.raises(SystemExit) as exc:
        migrate.main([])
    _refused(exc)
    for flag in ("--status", "--dry-run"):
        with pytest.raises(Connected):
            migrate.main([flag])


def test_csv_loader_refuses_remote(no_db, monkeypatch, tmp_path):
    pytest.importorskip("pandas")  # requirements-dev.txt; the static test below covers it otherwise
    import elt.loaders.load_csv as load_csv

    from backend.app.config import settings

    monkeypatch.setattr(settings, "DATABASE_URL", REMOTE)
    csv = tmp_path / "a.csv"
    csv.write_text("osm_type,osm_id,name,latitude,longitude\nnode,1,x,12.9,77.6\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        load_csv.load(str(csv), "park")


_WRITE_SQL = re.compile(r"\b(INSERT INTO|DELETE FROM|TRUNCATE|UPDATE [a-z_]+\.[a-z_]+ SET|ALTER TABLE|"
                        r"CREATE TABLE|DROP TABLE)")
# Modules that write but open no connection: they are handed one by a guarded caller.
_HANDED_A_CONNECTION = {"elt/sources/localities/repository.py", "elt/sources/osm/repository.py"}


def test_every_module_with_write_sql_is_guarded():
    unguarded = []
    for path in sorted([*ROOT.joinpath("backend").rglob("*.py"), *ROOT.joinpath("elt").rglob("*.py"),
                        *ROOT.joinpath("db").rglob("*.py")]):
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if not _WRITE_SQL.search(text) or rel in _HANDED_A_CONNECTION:
            continue
        if ("require_local_database" in text or "from elt.common.database import get_connection" in text
                # feature stages: their entry point and pipeline.refresh() both guard
                or "pipeline.run_stage_cli(STAGE)" in text):
            continue
        unguarded.append(rel)
    assert unguarded == []


def test_feature_pipeline_refresh_refuses_remote_before_connecting(no_db):
    from backend.app.feature_engineering import pipeline

    with pytest.raises(SystemExit) as exc:
        pipeline.refresh(database_url=REMOTE)
    _refused(exc)
