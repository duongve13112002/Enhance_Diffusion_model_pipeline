"""Tests for the CI test-file sharding script (decision 269)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts import ci_file_timing

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci_test_shard.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_test_shard_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


shard = _load()


def _tree(root: Path, sizes: dict[str, int]) -> Path:
    for name, size in sizes.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    return root


def test_discovers_both_default_patterns_and_skips_helpers(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"unit/test_a.py": 1, "integ/b_test.py": 1, "conftest.py": 1, "support/helper.py": 1},
    )
    names = [p.relative_to(root).as_posix() for p in shard.discover_test_files(root)]
    assert names == ["integ/b_test.py", "unit/test_a.py"]


def test_shards_partition_files_and_balance_by_size(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"test_big.py": 100, "test_m1.py": 50, "test_m2.py": 50, "test_s.py": 1})
    first = shard.select_shard(root, 1, 2)
    second = shard.select_shard(root, 2, 2)
    assert {p.name for p in first} == {"test_big.py", "test_s.py"}
    assert {p.name for p in second} == {"test_m1.py", "test_m2.py"}


def test_non_default_shard_count_selects_every_file_once(tmp_path: Path) -> None:
    root = _tree(tmp_path, {f"test_{i}.py": i + 1 for i in range(7)})
    picked = [p.name for i in range(1, 4) for p in shard.select_shard(root, i, 3)]
    assert sorted(picked) == sorted(f"test_{i}.py" for i in range(7))


@pytest.mark.parametrize(("index", "total"), [(0, 2), (3, 2), (1, 0), (-1, 2)])
def test_invalid_index_or_total_fails(tmp_path: Path, index: int, total: int) -> None:
    _tree(tmp_path, {"test_a.py": 1})
    with pytest.raises(ValueError):
        shard.select_shard(tmp_path, index, total)


def test_the_shard_total_has_no_source_ceiling(tmp_path: Path) -> None:
    # Decisions 315/628, ``9e16a22d`` (removed ``MAX_SHARDS = 64``, the former refusal at 65):
    # the count is a CI choice; only a total below 1 or an index outside 1..total is refused.
    _tree(tmp_path, {"test_a.py": 1})
    assert [p.name for p in shard.select_shard(tmp_path, 1, 65)] == ["test_a.py"]
    assert shard.select_shard(tmp_path, 65, 65) == []


def test_missing_root_and_empty_root_fail(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a directory"):
        shard.select_shard(tmp_path / "absent", 1, 1)
    with pytest.raises(ValueError, match="no test files"):
        shard.select_shard(tmp_path, 1, 1)


def test_main_writes_argument_file_and_refuses_empty_shard(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _tree(tmp_path / "t", {"test_a.py": 3, "sub/test_b.py": 2})
    out = tmp_path / "out" / "shard.txt"

    def run(index: str, total: str) -> int:
        argv = ["--index", index, "--total", total, "--test-root", str(root), "--output", str(out)]
        return int(shard.main(argv))

    assert run("2", "2") == 0
    assert out.read_bytes() == (root / "sub" / "test_b.py").as_posix().encode() + b"\n"
    # Three shards over two files leave one empty: refused rather than running nothing.
    assert run("3", "3") == 2
    assert "empty" in capsys.readouterr().err
    assert run("9", "2") == 2


@given(
    weights=st.lists(st.integers(min_value=0, max_value=10_000), min_size=1, max_size=40),
    total=st.integers(min_value=1, max_value=8),
)
def test_assignment_is_a_stable_partition(weights: list[int], total: int) -> None:
    files = [Path(f"tests/test_{i:03d}.py") for i in range(len(weights))]
    result = shard.assign_shards(files, total, weights)
    flat = [p for part in result for p in part]
    assert len(result) == total
    assert sorted(flat) == sorted(files)
    assert result == shard.assign_shards(list(reversed(files)), total, list(reversed(weights)))
    # Greedy bound: no shard exceeds the ideal share by more than the largest file.
    loads = [sum(max(weights[files.index(p)], 1) for p in part) for part in result]
    ideal = sum(max(w, 1) for w in weights) / total
    assert max(loads) <= ideal + max(max(w, 1) for w in weights)


REPO_ROOT = SCRIPT.parents[1]
WEIGHTS_FILE = SCRIPT.with_name("ci_shard_weights.json")
# Keep workflow path inside the test function so module-level word-literal scans ignore "workflows".


def test_weight_overrides_balance_slow_small_files_and_fall_back_to_size(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "unit/test_slow_a.py": 10,
            "unit/test_slow_b.py": 10,
            "unit/test_unlisted_1.py": 50_000,
            "unit/test_unlisted_2.py": 20_000,
        },
    )
    overrides = {"unit/test_slow_a.py": 100_000, "unit/test_slow_b.py": 100_000}
    first = {p.name for p in shard.select_shard(root, 1, 2, weight_overrides=overrides)}
    second = {p.name for p in shard.select_shard(root, 2, 2, weight_overrides=overrides)}
    assert first == {"test_slow_a.py", "test_unlisted_1.py"}
    assert second == {"test_slow_b.py", "test_unlisted_2.py"}
    # Without overrides, size alone pairs both tiny slow files on shard 2 beside the smaller file.
    no_override_2 = {p.name for p in shard.select_shard(root, 2, 2, weights_path=None)}
    assert no_override_2 == {"test_unlisted_2.py", "test_slow_a.py", "test_slow_b.py"}


def test_checked_in_weights_partition_repo_tests_across_eight_shards() -> None:
    tests_root = REPO_ROOT / "tests"
    assert shard.BUILTIN_WEIGHTS_PATH == WEIGHTS_FILE
    overrides = shard.load_weight_overrides(WEIGHTS_FILE)
    assert len(overrides) >= 100
    all_files = shard.discover_test_files(tests_root)
    shards = [shard.select_shard(tests_root, idx, 8) for idx in range(1, 9)]
    assert all(part for part in shards)
    flat = [p for part in shards for p in part]
    assert len(flat) == len(all_files)
    assert sorted(flat) == sorted(all_files)
    assert shards == [shard.select_shard(tests_root, idx, 8) for idx in range(1, 9)]
    loads = [
        sum(overrides.get(p.relative_to(tests_root).as_posix(), p.stat().st_size) for p in part)
        for part in shards
    ]
    assert max(loads) / min(loads) <= 1.05
    top_slow = ("test_wp8_live.py", "test_b3_cluster_smoke.py", "test_json_depth.py")
    top_shards = [
        next(idx for idx, part in enumerate(shards) if any(p.name == name for p in part))
        for name in top_slow
    ]
    assert len(set(top_shards)) == len(top_slow)


def test_weights_cli_and_validation_refusals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    root = _tree(
        tmp_path / "t",
        {"unit/test_a.py": 100, "unit/test_b.py": 10, "unit/test_c.py": 10},
    )
    weights_json = tmp_path / "weights.json"
    weights_json.write_text(
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/test_b.py": 500}}),
        encoding="utf-8",
    )
    out = tmp_path / "out.txt"
    rc = shard.main(
        [
            "--index",
            "1",
            "--total",
            "2",
            "--test-root",
            str(root),
            "--weights",
            str(weights_json),
            "--output",
            str(out),
        ]
    )
    assert rc == 0
    assert out.read_text(encoding="utf-8").strip() == (root / "unit" / "test_b.py").as_posix()

    # --no-weights falls back strictly to file sizes.
    rc_plain = shard.main(
        [
            "--index",
            "1",
            "--total",
            "2",
            "--test-root",
            str(root),
            "--no-weights",
            "--output",
            str(out),
        ]
    )
    assert rc_plain == 0
    assert out.read_text(encoding="utf-8").strip() == (root / "unit" / "test_a.py").as_posix()

    # Missing explicit weights file fails cleanly with exit code 2.
    assert (
        shard.main(
            [
                "--index",
                "1",
                "--total",
                "2",
                "--test-root",
                str(root),
                "--weights",
                str(tmp_path / "missing.json"),
                "--output",
                str(out),
            ]
        )
        == 2
    )
    assert "cannot read shard weights" in capsys.readouterr().err


def _invalid_weight_payloads() -> list[str]:
    import json

    return [
        "{not json",
        "[]",
        json.dumps({"schema": "wrong", "weights": {}}),
        json.dumps({"schema": "ci-shard-weights-v1", "extra": 1, "weights": {}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": []}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/test_a.py": True}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/test_a.py": 0}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/test_a.py": -5}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/test_a.py": 1.5}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"../test_a.py": 10}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"/abs/test_a.py": 10}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit\\test_a.py": 10}}),
        json.dumps({"schema": "ci-shard-weights-v1", "weights": {"unit/not_py.txt": 10}}),
    ]


@pytest.mark.parametrize("payload", _invalid_weight_payloads())
def test_invalid_weights_payload_is_refused(tmp_path: Path, payload: str) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError):
        shard.load_weight_overrides(bad)


def test_cpu_ci_workflow_parses_and_satisfies_decision_982_invariants() -> None:
    import yaml

    workflow_file = REPO_ROOT / ".github" / "workflows" / "cpu-ci.yml"
    text = workflow_file.read_text(encoding="utf-8")
    loaded = yaml.safe_load(text)
    assert isinstance(loaded, dict)

    assert loaded["env"]["CI_SHARD_TOTAL"] == "8"
    test_job = loaded["jobs"]["test"]
    matrix = test_job["strategy"]["matrix"]
    assert matrix["shard"] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert int(loaded["env"]["CI_SHARD_TOTAL"]) == len(matrix["shard"])

    # PyYAML 1.1 parses bare `on:` as boolean True.
    triggers = loaded[True]
    run_windows = triggers["workflow_dispatch"]["inputs"]["run_windows"]
    assert run_windows["type"] == "boolean"
    assert run_windows["default"] is True
    assert run_windows["required"] is False

    os_expr = matrix["os"]
    assert "github.event_name == 'workflow_dispatch'" in os_expr
    assert "inputs.run_windows" in os_expr
    assert '["windows-latest", "ubuntu-24.04"]' in os_expr
    assert '["ubuntu-24.04"]' in os_expr

    test_steps = {step.get("name"): step for step in test_job["steps"] if isinstance(step, dict)}
    run_step = test_steps["Run CPU tests and coverage"]
    run_script = run_step["run"]
    assert '-n auto --durations=30 -m "not serial_lifecycle"' in run_script
    serial_line = next(line for line in run_script.splitlines() if "-m serial_lifecycle" in line)
    assert " -n " not in serial_line
    assert "-p scripts.ci_file_timing" in serial_line
    assert run_script.count("-p scripts.ci_file_timing") == 2
    assert "--total $env:CI_SHARD_TOTAL" in run_script

    cov_job = loaded["jobs"]["coverage"]
    assert cov_job["runs-on"] == "ubuntu-24.04"
    cov_script = cov_job["steps"][-1]["run"]
    assert "--fail-under=85" in cov_script
    assert "[int]$env:CI_SHARD_TOTAL" in cov_script
    assert "COVERAGE_CORE" not in text
    assert "actions/cache" not in text


def _report(
    nodeid: str, when: Literal["setup", "call", "teardown"], duration: float
) -> pytest.TestReport:
    return pytest.TestReport(
        nodeid=nodeid,
        location=("not_the_collected_test_file.py", 1, "test_case"),
        keywords={},
        outcome="passed",
        longrepr=None,
        when=when,
        duration=duration,
        sections=[("captured stdout", "synthetic report payload")],
    )


def _timing_rows(
    timing: ci_file_timing._FileTiming, status: pytest.ExitCode
) -> list[dict[str, Any]]:
    lines: list[str] = []
    terminal: Any = SimpleNamespace(write_line=lines.append)  # Terminal reporter double.
    timing.pytest_terminal_summary(terminal, status)
    assert all(line.startswith("CI_FILE_TIMING_V1 ") for line in lines)
    assert all("synthetic report payload" not in line for line in lines)
    assert all("synthetic parameter" not in line for line in lines)
    return [json.loads(line.split(" ", 1)[1]) for line in lines]


def test_file_timing_aggregates_controller_phases_and_collection_milestones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticks = iter((1.0, 2.0, 3.0, 4.0, 6.0))
    monkeypatch.setattr(ci_file_timing, "perf_counter", lambda: next(ticks))
    timing = ci_file_timing._FileTiming("parallel")
    timing.pytest_sessionstart()
    first = "tests/unit/test_a.py::test_one[synthetic parameter]"
    second = "tests/unit/test_a.py::test_two"
    third = "tests/unit/test_b.py::test_three"
    timing.pytest_xdist_node_collection_finished([first, second, third])
    timing.pytest_xdist_node_collection_finished([first, second, third])
    for row in (
        _report(first, "setup", 0.1),
        _report(second, "setup", 0.3),
        _report(first, "call", 1.0),
        _report(second, "call", 2.0),
        _report(first, "teardown", 0.2),
        _report(second, "teardown", 0.4),
        _report(third, "setup", 0.5),
        _report(third, "teardown", 0.6),
    ):
        timing.pytest_runtest_logreport(row)
    first_file, second_file, summary = _timing_rows(timing, pytest.ExitCode.OK)
    assert first_file == {
        "kind": "file",
        "phase": "parallel",
        "file": "unit/test_a.py",
        "timings": {
            "setup": {"count": 2, "seconds": 0.4},
            "call": {"count": 2, "seconds": 3.0},
            "teardown": {"count": 2, "seconds": 0.6},
        },
    }
    assert second_file["file"] == "unit/test_b.py"
    assert second_file["timings"]["call"] == {"count": 0, "seconds": 0.0}
    assert summary == {
        "kind": "summary",
        "phase": "parallel",
        "exit_status": 0,
        "file_count": 2,
        "omitted_reports": 0,
        "elapsed_to_summary_seconds": 4.0,
        "collection_mode": "xdist_controller",
        "collections": [
            {"selected": 3, "controller_elapsed_seconds": 1.0},
            {"selected": 3, "controller_elapsed_seconds": 2.0},
        ],
    }


@given(st.text(max_size=40))
def test_timing_file_path_ignores_arbitrary_parameter_text(parameter: str) -> None:
    nodeid = f"tests/unit/test_a.py::test_one[{parameter}]"
    assert ci_file_timing._relative_test_path(nodeid) == "unit/test_a.py"


@pytest.mark.parametrize(
    ("nodeid", "duration"),
    [
        ("tests/unit/../test_a.py::test_x", 1.0),
        ("tests//unit/test_a.py::test_x", 1.0),
        ("tests\\unit\\test_a.py::test_x", 1.0),
        ("tests/unit/test_a.txt::test_x", 1.0),
        ("/tests/unit/test_a.py::test_x", 1.0),
        ("tests/unit/\ninvalid.py::test_x", 1.0),
        ("tests/unit/test_a.py::test_x", float("nan")),
        ("tests/unit/test_a.py::test_x", float("inf")),
        ("tests/unit/test_a.py::test_x", -1.0),
    ],
)
def test_file_timing_reports_invalid_rows_as_omitted(nodeid: str, duration: float) -> None:
    timing = ci_file_timing._FileTiming("parallel")
    timing.pytest_runtest_logreport(_report(nodeid, "call", duration))
    [summary] = _timing_rows(timing, pytest.ExitCode.TESTS_FAILED)
    assert summary["exit_status"] == 1
    assert summary["file_count"] == 0
    assert summary["omitted_reports"] == 1


def test_file_timing_omits_duration_that_would_overflow_a_sum() -> None:
    timing = ci_file_timing._FileTiming("parallel")
    report = _report("tests/unit/test_a.py::test_x", "call", 1e308)
    timing.pytest_runtest_logreport(report)
    timing.pytest_runtest_logreport(report)
    file, summary = _timing_rows(timing, pytest.ExitCode.OK)
    assert file["timings"]["call"] == {"count": 1, "seconds": 1e308}
    assert summary["omitted_reports"] == 1


def test_file_timing_empty_local_serial_selection_reports_exit_five() -> None:
    timing = ci_file_timing._FileTiming("serial")
    session: Any = SimpleNamespace(items=[])  # Empty local collection double.
    timing.pytest_collection_finish(session)
    [summary] = _timing_rows(timing, pytest.ExitCode.NO_TESTS_COLLECTED)
    assert summary["phase"] == "serial"
    assert summary["collection_mode"] == "local"
    assert summary["collections"][0]["selected"] == 0
    assert summary["exit_status"] == 5


def test_file_timing_registers_controller_only() -> None:
    registrations: list[tuple[object, str]] = []
    manager = SimpleNamespace(register=lambda plugin, name: registrations.append((plugin, name)))
    worker: Any = SimpleNamespace(workerinput={}, pluginmanager=manager)
    ci_file_timing.pytest_configure(worker)
    assert registrations == []
    controller: Any = SimpleNamespace(
        pluginmanager=manager, getoption=lambda name: "not serial_lifecycle"
    )
    ci_file_timing.pytest_configure(controller)
    [(plugin, name)] = registrations
    assert isinstance(plugin, ci_file_timing._FileTiming)
    assert plugin.phase == "parallel"
    assert name == "ci-file-timing-controller"
