"""Unit test proving tests/test_api_pg.py never connects using DATABASE_URL alone."""
import importlib

import psycopg


def test_integration_skips_before_connecting_without_test_dsn(monkeypatch):
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:secret@prod.invalid:5432/appdb")

    calls = []

    def fail_connect(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("psycopg.connect must not be called when TEST_DATABASE_URL is unset")

    monkeypatch.setattr(psycopg, "connect", fail_connect)

    import tests.test_api_pg as api_pg

    api_pg = importlib.reload(api_pg)
    reason = api_pg._skip_reason()
    assert reason is not None
    assert "TEST_DATABASE_URL" in reason
    assert calls == []
