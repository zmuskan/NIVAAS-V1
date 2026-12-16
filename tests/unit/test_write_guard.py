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
