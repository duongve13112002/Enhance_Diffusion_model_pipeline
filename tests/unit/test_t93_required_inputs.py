"""Exercise the CLI refusals and the consumers of explicit options with local fixtures."""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.config as config
from scripts import generation_batch_measure as batch
from scripts.retrieval_eval import store
from tests.unit.test_gemini_vlm_settings import runtime

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "agent-workflow"


def load_tool(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def assert_required(run: Any, options: dict[str, str], invalid: dict[str, str]) -> None:
    for flag in options:
        others = [arg for key, value in options.items() if key != flag for arg in (key, value)]
        for args in (others, [*others, flag, invalid[flag]]):
            with pytest.raises(SystemExit) as refusal:
                run(args)
            assert refusal.value.code == 2, flag


def run_cli(monkeypatch: pytest.MonkeyPatch, module: ModuleType, args: list[str]) -> Any:
    monkeypatch.setattr(sys, "argv", [module.__name__, *args])
    return module.main()


def test_batch_parallel_is_required_and_reaches_the_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = [
        "--project-root",
        ".",
        "--config",
        "unused",
        "--prompt",
        "test",
        "--output",
        "unused",
        "--preflight-profile",
        "unused",
    ]
    seen = []

    def runner(args: Any) -> int:
        seen.append(args.parallel)
        return 0

    monkeypatch.setattr(batch, "run", runner)
    monkeypatch.setattr(batch, "asyncio", SimpleNamespace(run=lambda result: result))
    assert_required(
        lambda args: run_cli(monkeypatch, batch, [*base, *args]),
        {"--parallel": "5"},
        {"--parallel": "0"},
    )
    assert run_cli(monkeypatch, batch, [*base, "--parallel", "5"]) == 0
    assert seen == [5]


def test_audit_requires_all_three_budgets_and_passes_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool("audit_extract", monkeypatch)
    options = {"--default-days": "5", "--max-message-chars": "31", "--max-total-chars": "127"}
    assert_required(tool.main, options, dict.fromkeys(options, "0"))
    observed = []
    before = dt.datetime.now().astimezone()

    def render(
        messages: list[Any], since: dt.datetime, message: int, total: int, sources: int
    ) -> str:
        observed.append((since, message, total))
        return "fixture"

    monkeypatch.setattr(tool, "render", render)
    argv = [arg for key, value in options.items() for arg in (key, value)]
    root_args = ["--project-root", str(tmp_path), "--transcripts-dir", str(tmp_path)]
    assert tool.main([*root_args, *argv]) == 0
    ((since, message, total),) = observed
    assert (message, total) == (31, 127)
    assert before <= since + dt.timedelta(days=5) <= dt.datetime.now().astimezone()


def test_cache_window_applies_to_worker_and_gemini_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = load_tool("cache_check", monkeypatch)
    assert_required(
        lambda args: run_cli(monkeypatch, tool, args),
        {"--since-hours": "2"},
        {"--since-hours": "nan"},
    )
    jobs = tmp_path / "jobs"
    worker = jobs / "worker"
    worker.mkdir(parents=True)
    worker_log = worker / "001.jsonl"
    worker_log.write_text("", encoding="utf-8")
    gemini_log = tmp_path / "agy-work" / "_results" / "one.json"
    gemini_log.parent.mkdir(parents=True)
    gemini_log.write_text(json.dumps({"usage": {"cache_read_tokens": 19}}), encoding="utf-8")
    timestamp = dt.datetime.now().timestamp() - 8 * 3600
    for path in (worker_log, gemini_log):
        os.utime(path, (timestamp, timestamp))
    monkeypatch.setattr(tool, "JOBS", jobs)
    monkeypatch.setattr(tool, "calls", lambda path: [{"read": 17, "write": 1, "input": 3}])
    run_cli(monkeypatch, tool, ["--since-hours", "2"])
    assert "TOTAL read=0" in capsys.readouterr().out
    run_cli(monkeypatch, tool, ["--since-hours", "12"])
    output = capsys.readouterr().out
    assert "TOTAL read=17" in output
    assert "GEMINI TOTAL read=19" in output


def test_context_usage_log_limit_is_required_and_forwarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool("context_audit", monkeypatch)
    assert_required(
        lambda args: run_cli(monkeypatch, tool, args),
        {"--usage-logs": "7"},
        {"--usage-logs": "0"},
    )
    report = tmp_path / "report.json"
    monkeypatch.setattr(tool, "build", lambda path, count: {"count": count})
    args = ["--log", "unused", "--usage-logs", "7", "--json", "--out", str(report)]
    assert run_cli(monkeypatch, tool, args) == 0
    assert json.loads(report.read_text(encoding="utf-8")) == {"count": 7}


def test_metric_weights_are_required_and_forwarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool("workflow_metrics", monkeypatch)
    options = {"--read-weight": "0.5", "--write-weight": "3"}
    assert_required(
        lambda args: run_cli(monkeypatch, tool, args),
        options,
        {"--read-weight": "-1", "--write-weight": "inf"},
    )
    registry = tmp_path / "workers.json"
    registry.write_text('{"worker": {}}', encoding="utf-8")
    seen = []

    def analyse(
        name: str,
        entry: dict[str, Any],
        weights: tuple[float, float, float],
        threshold: int | None = None,
    ) -> None:
        seen.append(weights)

    monkeypatch.setattr(tool, "REGISTRY", registry)
    monkeypatch.setattr(tool, "analyse_worker", analyse)
    assert run_cli(monkeypatch, tool, ["--read-weight", "0.5", "--write-weight", "3"]) == 0
    assert seen == [(1.0, 0.5, 3.0)]


def test_concept_read_stops_at_the_explicit_byte_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "item"
    folder.mkdir()
    path = folder / "infor.txt"
    data = b"Item\nSome description\n"
    path.write_bytes(data)
    real_open = Path.open
    reads = []
    parsed = []
    real_parser = store.parse_infor

    class ReadRecorder(io.BytesIO):
        def read(self, size: int = -1) -> bytes:
            reads.append(size)
            return super().read(size)

    def open_file(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == path:
            assert args == ("rb",) and kwargs == {"buffering": 0}
            return ReadRecorder(data)
        return real_open(self, *args, **kwargs)

    def parse(body: bytes, **kwargs: Any) -> Any:
        parsed.append(body)
        return real_parser(body, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    monkeypatch.setattr(store, "parse_infor", parse)
    for budget, error in ((0, "positive integer"), (5, "exceeds the configured byte bound")):
        with pytest.raises(store.StoreError, match=error):
            store.load_real_concepts(tmp_path, max_bytes=budget, max_description_characters=80)
    assert reads == [6]
    assert parsed == []
    concepts = store.load_real_concepts(
        tmp_path, max_bytes=len(data), max_description_characters=80
    )
    assert concepts[0].keyword == "Item"
    assert reads == [6, len(data) + 1]
    assert parsed == [data]


def test_profile_approvals_have_catalog_and_uniqueness_checks_without_a_count_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = runtime()
    original = tuple(profile["gemini"]["approved_models"])
    for invalid, reason in (
        ({}, "Field required"),
        ({"approved_models": ()}, "at least 1"),
        ({"approved_models": (*original, original[0])}, "must not repeat"),
        ({"approved_models": (*original, "unreviewed-fixture")}, "unreviewed model"),
    ):
        with pytest.raises(ValidationError, match=reason):
            config.RuntimeSettings.model_validate({**profile, "gemini": invalid})

    catalog = dict(config.GEMINI_REVIEWED_MODELS)
    reviewed_double = catalog[original[0]]
    synthetic = {f"reviewed-fixture-{index}": reviewed_double for index in range(65)}
    monkeypatch.setattr(config, "GEMINI_REVIEWED_MODELS", {**catalog, **synthetic})
    explicit = (*original, *synthetic)
    settings = config.RuntimeSettings.model_validate(
        {**profile, "gemini": {"approved_models": explicit}}
    )
    assert settings.gemini is not None
    assert settings.gemini.approved_models == explicit
