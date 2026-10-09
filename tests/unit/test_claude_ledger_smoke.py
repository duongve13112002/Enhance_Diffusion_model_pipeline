"""Smoke accounting reads use the selected native driver; never provider calls."""

import hashlib
from types import SimpleNamespace

import pytest

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.sqlite_driver import SqliteDriver
from scripts.claude_vlm_smoke import dry_run_report
from tests.unit.claude_fixtures import paths, settings


@pytest.mark.parametrize("driver", ["stdlib", "pysqlite3"])
def test_dry_run_ledger_read_uses_selected_driver_without_writing(tmp_path, monkeypatch, driver):
    raw = settings().ledger.model_dump()
    raw.update(
        sqlite_driver=driver,
        sqlite_minimum_version="3.0.0",
        sqlite_accepted_risk="CPU test explicitly accepts old SQLite",
        busy_timeout_ms=1200,
    )
    configured = settings(ledger=raw)
    project_paths = paths(tmp_path)
    store = ClaudeCallLedger(project_paths, configured.ledger)
    slot = store.reserve("one", hashlib.sha256(b"one").hexdigest(), "planner")
    store.dispatch(slot)
    store.settle(slot, "succeeded")
    before = store._path.read_bytes()
    calls = []
    real_connect = SqliteDriver.connect

    def connect(self, *args, **kwargs):
        calls.append((self.policy.driver, args, kwargs))
        return real_connect(self, *args, **kwargs)

    monkeypatch.setattr(SqliteDriver, "connect", connect)
    report = dry_run_report(
        SimpleNamespace(settings=SimpleNamespace(claude=configured), project_paths=project_paths)
    )
    assert report["ledger_counts"] == {"succeeded": 1}
    assert report["messages_calls"] == report["models_api_calls"] == 0
    assert calls == [(driver, (store._path.as_uri() + "?mode=ro",), {"uri": True, "timeout": 1.2})]
    assert store._path.read_bytes() == before
