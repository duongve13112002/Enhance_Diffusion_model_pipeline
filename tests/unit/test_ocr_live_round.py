"""The O4 live-round tooling (R3-OCR-READERS): pure parts, the lease wait and the gate order.

Nothing here loads a model, starts the front or touches the GPU: the heavy entry points are
replaced by labelled recorders and the gate's refusals are asserted before they would run.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib.util
import json
import subprocess
import sys
import uuid
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy, GpuLeaseTimeoutError
from image_correction.gpu_preflight import EXIT_REFUSED

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "r3_ocr"
SURYA = "configs/services/ocr-surya-dev-8gb.example.yaml"
VLM = "configs/services/ocr-vlm-8gb.example.yaml"
QWEN = "configs/dev.yaml"


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    return _load("ocr_live_round_under_test", SCRIPTS / "ocr_live_round.py")


@pytest.fixture(scope="module")
def probe() -> ModuleType:
    return _load("ocr_reader_probe_under_test", SCRIPTS / "ocr_reader_probe.py")


def test_reader_probe_loads_worker_core_without_preloaded_siblings(
    probe: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("ocr_worker_wire", "wait_limits", "ocr_worker_core"):
        monkeypatch.setitem(sys.modules, name, None)
        del sys.modules[name]
    core = probe.worker_core(ROOT / "src" / "image_correction")
    assert core.wire is sys.modules["ocr_worker_wire"]
    assert core.bounded_int32 is sys.modules["wait_limits"].bounded_int32


def front_arguments(**overrides: Any) -> argparse.Namespace:
    values: dict[str, Any] = {
        "project_root": ROOT,
        "config": SURYA,
        "qwen_config": None,
        "ground_truth": "evaluation-data/absent.json",
        "image_root": "data",
        "image_id": None,
        "output_dir": f"runs/gate-test-{uuid.uuid4().hex}",
        "preflight_profile": None,
        "lease_wait_seconds": 0.2,
        "sample_seconds": 0.5,
        "smi_timeout_seconds": 7.5,
        "port_timeout_seconds": 0.7,
        "ready_poll_seconds": 0.15,
        "stop_timeout_seconds": 5.0,
        "settle_seconds": 0.1,
        "label": "surya",
        "scorer": "scripts/absent.py",
        "ready_timeout_seconds": 5.0,
        "request_timeout_seconds": 5.0,
        "warm_repeats": 0,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


# --- geometry and statistics --------------------------------------------------------------------


def test_box_iou_is_one_for_equal_boxes_zero_for_disjoint_and_a_third_for_half_overlap(
    tool: ModuleType,
) -> None:
    assert tool.box_iou((0, 0, 2, 2), (0, 0, 2, 2)) == 1.0
    assert tool.box_iou((0, 0, 1, 1), (2, 2, 3, 3)) == 0.0
    assert tool.box_iou((0, 0, 2, 1), (1, 0, 3, 1)) == pytest.approx(1 / 3)
    assert tool.box_iou((0, 0, 0, 0), (0, 0, 0, 0)) == 0.0


def test_centre_distance_is_relative_to_the_frame_diagonal(tool: ModuleType) -> None:
    assert tool.centre_distance((0, 0, 0.2, 0.2), (0, 0, 0.2, 0.2)) == 0.0
    assert tool.centre_distance((0, 0, 0.2, 0.2), (0.8, 0.8, 1.0, 1.0)) == pytest.approx(
        (0.8 * 2**0.5) / 2**0.5
    )


def test_to_fraction_divides_by_the_image_size(tool: ModuleType) -> None:
    assert tool.to_fraction((10, 20, 50, 80), (100, 200)) == (0.1, 0.1, 0.5, 0.4)


def test_distribution_of_nothing_has_no_statistics(tool: ModuleType) -> None:
    assert tool.distribution([])["median"] is None
    assert tool.distribution([1.0, 3.0])["median"] == 2.0


# --- rows, latency and offline box comparison ----------------------------------------------------


def response(text: str, boxes: list[list[float] | None], size: tuple[int, int]) -> dict[str, Any]:
    lines = [
        {"text": text, "plain_text": text, "confidence": None, "box": box, "polygon": None}
        for box in boxes
    ]
    return {
        "schema": "ocr-v1",
        "results": [
            {
                "index": 0,
                "image_size": {"width": size[0], "height": size[1]},
                "reader_input_size": {"width": size[0], "height": size[1]},
                "coordinate_frame": "stored_pixels",
                "text": text,
                "plain_text": text,
                "lines": lines,
                "complete": True,
                "truncated": False,
                "malformed_rows": 0,
            }
        ],
    }


def test_image_row_carries_the_scorer_fields_and_the_error(tool: ModuleType) -> None:
    ok = tool.image_row("a", response("HELLO", [[0, 0, 5, 5]], (10, 10)), 1.23456, None)
    assert (ok["kind"], ok["image_id"], ok["text"], ok["seconds"]) == ("image", "a", "HELLO", 1.235)
    failed = tool.image_row("b", None, 0.5, "http 503: busy")
    assert failed["text"] == "" and failed["lines"] == [] and failed["error"] == "http 503: busy"


def test_latency_separates_the_cold_image_the_warm_images_and_the_repeat(
    tool: ModuleType,
) -> None:
    def row(seconds: float, *, cold: bool, repeat: bool, text: str = "T") -> dict[str, Any]:
        return {"seconds": seconds, "cold": cold, "repeat": repeat, "error": None, "text": text}

    rows = [
        row(9.0, cold=True, repeat=False),
        row(1.0, cold=False, repeat=False),
        row(3.0, cold=False, repeat=False),
        row(0.9, cold=False, repeat=True),
        row(0.8, cold=False, repeat=True, text="OTHER"),
    ]
    found = tool.latency(rows)
    assert found["cold_first_image"] == 9.0
    assert found["warm_images"]["median"] == 2.0
    assert found["warm_repeats_of_first"] == [0.9, 0.8]
    assert found["repeat_text_equal"] == [True, False]


@pytest.fixture
def text_tools(tool: ModuleType) -> Any:
    def similar(a: str, b: str) -> float:
        return 1.0 if a == b else 0.0

    return tool.TextTools(lambda text: text.casefold().replace(" ", ""), similar)


def test_position_accuracy_reports_the_best_iou_with_and_without_the_text(
    tool: ModuleType, text_tools: Any
) -> None:
    lines = [
        {"plain_text": "CO 20", "box": [0, 40, 10, 60]},
        {"plain_text": "OTHER", "box": [0, 0, 100, 100]},
    ]
    positions = [{"text": "CO 20", "position": [0.0, 0.4, 0.1, 0.6]}]
    found = tool.position_accuracy(
        lines, {"width": 100, "height": 100}, positions, text_tools, text_floor=0.8
    )
    row = found["rows"][0]
    assert row["best_iou_similar_text"] == 1.0
    assert row["best_iou_any_line"] == 1.0
    miss = tool.position_accuracy(
        [{"plain_text": "OTHER", "box": [0, 0, 100, 100]}],
        {"width": 100, "height": 100},
        positions,
        text_tools,
        text_floor=0.8,
    )["rows"][0]
    assert miss["best_iou_similar_text"] == 0.0 and miss["best_iou_any_line"] == pytest.approx(0.02)


def test_cross_reader_agreement_pairs_similar_text_and_ignores_boxless_lines(
    tool: ModuleType, text_tools: Any
) -> None:
    first = [
        {"plain_text": "A", "box": [0, 0, 10, 10]},
        {"plain_text": "B", "box": None},
        {"plain_text": "ZZZ", "box": [50, 50, 60, 60]},
    ]
    second = [{"plain_text": "a", "box": [0, 0, 20, 10]}, {"plain_text": "B", "box": [5, 5, 9, 9]}]
    size = {"width": 100, "height": 100}
    pairs = tool.cross_reader_agreement(first, size, second, size, text_tools, text_floor=0.8)
    assert [pair["text"] for pair in pairs] == ["A"]
    assert pairs[0]["iou"] == 0.5
    summary = tool.summarize_agreement(pairs, iou_floor=0.5)
    assert summary["pairs"] == 1 and summary["iou_at_least_floor"] == 1


def test_compare_boxes_command_writes_labelled_accuracy_and_agreement(
    tool: ModuleType, tmp_path: Path
) -> None:
    common = tmp_path / "common.py"
    common.write_text(
        "def normalize_lenient(text):\n    return text.casefold().replace(' ', '')\n"
        "def similarity(a, b):\n    return 1.0 if a == b else 0.0\n",
        encoding="utf-8",
    )
    truth = tmp_path / "truth.json"
    truth.write_text(
        json.dumps(
            {
                "images": [
                    {
                        "image_id": "i1",
                        "lines": [
                            {"text": "CO 20", "position": [0.0, 0.0, 0.5, 0.5]},
                            {"text": "plain"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    def reader(name: str, box: list[float]) -> Path:
        path = tmp_path / f"{name}.jsonl"
        row = tool.image_row("i1", response("CO 20", [box], (100, 100)), 1.0, None)
        path.write_text(json.dumps({"kind": "header"}) + "\n" + json.dumps(row) + "\n", "utf-8")
        return path

    output = tmp_path / "boxes.json"
    arguments = SimpleNamespace(
        ground_truth=str(truth),
        a0_common=str(common),
        reader=[["a", str(reader("a", [0, 0, 50, 50]))], ["b", str(reader("b", [0, 0, 100, 50]))]],
        text_floor=0.8,
        iou_floor=0.5,
        output=str(output),
    )
    assert tool.compare_boxes_command(arguments) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["v3_position_images"] == ["i1"]
    assert report["v3_accuracy"]["a"]["similar_text_at_floor"] == 1
    assert report["v3_accuracy"]["b"]["similar_text_at_floor"] == 1
    assert report["cross_reader"]["a->b"]["pairs"] == 1
    assert "not accuracy" in report["labels"]["cross_reader"]


# --- command line: nothing is defaulted ---------------------------------------------------------


REQUIRED_FRONT = (
    "--project-root",
    "--config",
    "--ground-truth",
    "--image-root",
    "--output-dir",
    "--preflight-profile",
    "--lease-wait-seconds",
    "--sample-seconds",
    "--smi-timeout-seconds",
    "--ready-poll-seconds",
    "--port-timeout-seconds",
    "--stop-timeout-seconds",
    "--settle-seconds",
    "--label",
    "--scorer",
    "--ready-timeout-seconds",
    "--request-timeout-seconds",
    "--warm-repeats",
)
FRONT_VALUES = {
    "--project-root": ".",
    "--config": SURYA,
    "--ground-truth": "g.json",
    "--image-root": "data",
    "--output-dir": "runs/x",
    "--preflight-profile": "configs/preflight/x.yaml",
    "--lease-wait-seconds": "10",
    "--sample-seconds": "0.5",
    "--smi-timeout-seconds": "7.5",
    "--ready-poll-seconds": "0.15",
    "--port-timeout-seconds": "0.7",
    "--stop-timeout-seconds": "5",
    "--settle-seconds": "1",
    "--label": "surya",
    "--scorer": "s.py",
    "--ready-timeout-seconds": "5",
    "--request-timeout-seconds": "5",
    "--warm-repeats": "1",
}


def front_command_line(skip: str | None = None, **replace: str) -> list[str]:
    values = {**FRONT_VALUES, **replace}
    items = [item for key, value in values.items() if key != skip for item in (key, value)]
    return ["front", *items]


def test_the_front_command_parses_a_complete_command_line(tool: ModuleType) -> None:
    parsed = tool.build_parser().parse_args(front_command_line())
    assert parsed.lease_wait_seconds == 10.0 and parsed.warm_repeats == 1


@pytest.mark.parametrize("missing", REQUIRED_FRONT)
def test_every_front_option_is_required(
    tool: ModuleType, missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        tool.build_parser().parse_args(front_command_line(skip=missing))
    assert raised.value.code == 2
    assert missing in capsys.readouterr().err


@pytest.mark.parametrize(
    "option",
    [
        "--lease-wait-seconds",
        "--sample-seconds",
        "--smi-timeout-seconds",
        "--ready-poll-seconds",
        "--port-timeout-seconds",
        "--stop-timeout-seconds",
        "--settle-seconds",
        "--ready-timeout-seconds",
        "--request-timeout-seconds",
    ],
)
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_a_non_positive_or_non_finite_duration_is_refused(
    tool: ModuleType, option: str, value: str
) -> None:
    with pytest.raises(SystemExit) as raised:
        tool.build_parser().parse_args(front_command_line(**{option: value}))
    assert raised.value.code == 2


def test_a_negative_warm_repeat_count_is_refused(tool: ModuleType) -> None:
    with pytest.raises(SystemExit):
        tool.build_parser().parse_args(front_command_line(**{"--warm-repeats": "-1"}))


# --- planning ------------------------------------------------------------------------------------


def test_a_local_reader_refuses_a_qwen_config_and_the_vlm_reader_requires_one(
    tool: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tool.front_command(front_arguments(qwen_config=QWEN)) == EXIT_REFUSED
    assert "qwen_config_mismatch" in capsys.readouterr().err
    assert tool.front_command(front_arguments(config=VLM)) == EXIT_REFUSED
    assert "qwen_config_mismatch" in capsys.readouterr().err


def test_the_plan_names_the_groups_profiles_and_dependency_port(tool: ModuleType) -> None:
    local = tool.plan_front(front_arguments())
    assert local.reader == "surya" and local.groups == ("ocr_reader",)
    assert local.profiles == (SURYA,) and local.dependency_port is None
    vlm = tool.plan_front(front_arguments(config=VLM, qwen_config=QWEN))
    assert vlm.groups == ("ocr_reader", "vlm_qwen_gguf") and vlm.profiles == (VLM, QWEN)
    assert vlm.dependency_port == 8080


@pytest.mark.parametrize("thinking,temperature", [(True, 0.7), (False, 0.3)])
def test_vlm_dependency_uses_the_declared_sampling_without_a_fixed_checker(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, thinking: bool, temperature: float
) -> None:
    from image_correction import qwen_service

    vision = SimpleNamespace(
        thinking=thinking,
        sampling_temperature=temperature,
        model_alias="CPU double",
        gguf_sha256="a" * 64,
    )
    resolved = SimpleNamespace(settings=SimpleNamespace(vision=vision), project_paths="CPU double")
    monkeypatch.setattr(tool, "load_runtime_settings", lambda selected, root: resolved)
    seen: list[object] = []

    class SupervisorDouble:
        owned_pid = 123
        base_url = "http://127.0.0.1:1/v1"

        def __init__(self, paths: object, config: object) -> None:
            seen.extend([paths, config])

        def __enter__(self) -> SupervisorDouble:
            return self

        def __exit__(self, *_args: object) -> None:
            seen.append("closed")

    monkeypatch.setattr(qwen_service, "managed_qwen_server_config", lambda selected: selected)
    monkeypatch.setattr(qwen_service, "QwenServerSupervisor", SupervisorDouble)
    with contextlib.ExitStack() as stack:
        record = tool.enter_qwen(stack, SimpleNamespace(qwen_rel="configs/double.yaml"), ROOT)
    assert record["profile_thinking"] is thinking
    assert record["profile_sampling_temperature"] == temperature
    assert seen == ["CPU double", resolved, "closed"]


def test_vlm_dependency_still_refuses_an_absent_vision_profile(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        tool,
        "load_runtime_settings",
        lambda *_args: SimpleNamespace(settings=SimpleNamespace(vision=None)),
    )
    with contextlib.ExitStack() as stack, pytest.raises(tool.RoundRefused, match="vision profile"):
        tool.enter_qwen(stack, SimpleNamespace(qwen_rel="configs/double.yaml"), ROOT)


def test_paddle_grid_probe_keeps_the_models_exact_spotting_command(probe: ModuleType) -> None:
    from image_correction.ocr_identity import PADDLE_TASK_PROMPTS

    messages: list[object] = []

    def chat_template(payload: list[object], **_kwargs: object) -> dict[str, object]:
        messages.extend(payload)
        return {
            "image_grid_thw": [SimpleNamespace(tolist=lambda: [1, 2, 3])],
            "input_ids": SimpleNamespace(shape=(1, 7)),
        }

    image = SimpleNamespace(size=(10, 20))
    adapter = SimpleNamespace(
        _prepare=lambda value: value,
        _settings={"min_pixels": 200, "max_pixels": 400},
        _processor=SimpleNamespace(apply_chat_template=chat_template),
    )
    assert probe._grid(adapter, image)["prompt_tokens"] == 7
    assert messages[0]["content"][1]["text"] == PADDLE_TASK_PROMPTS["spotting"] == "Spotting:"


@pytest.mark.parametrize("field", ["config", "output_dir"])
def test_a_path_outside_its_directory_is_refused(
    tool: ModuleType, field: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert tool.front_command(front_arguments(**{field: "../outside"})) == EXIT_REFUSED
    assert "path_outside_project" in capsys.readouterr().err


# --- the gate runs before anything heavy ----------------------------------------------------------


def test_the_front_is_never_started_without_a_passing_preflight(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_run(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the round ran before the preflight")

    monkeypatch.setattr(tool, "run_front_round", must_not_run)
    monkeypatch.setattr(tool, "start_front", must_not_run)
    assert tool.front_command(front_arguments()) == EXIT_REFUSED
    assert "preflight_profile_required" in capsys.readouterr().err
    missing = front_arguments(preflight_profile="configs/preflight/absent-for-test.yaml")
    assert tool.front_command(missing) == EXIT_REFUSED
    assert "preflight_profile_unreadable" in capsys.readouterr().err


def test_the_probe_is_never_started_without_a_passing_preflight(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_run(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the probe ran before the preflight")

    monkeypatch.setattr(tool, "run_probe", must_not_run)
    arguments = front_arguments(probe="paddle", probe_timeout_seconds=5.0, block_mib=16)
    assert tool.probe_command(arguments) == EXIT_REFUSED
    assert "preflight_profile_required" in capsys.readouterr().err


def test_a_held_lease_is_waited_for_then_refused_and_the_gate_is_not_reached(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    waited: list[tuple[Path, tuple[int, ...], float]] = []

    def busy(directory: Path, gpu_ids: Any, wait_seconds: float) -> Any:
        waited.append((directory, tuple(gpu_ids), wait_seconds))
        raise GpuLeaseTimeoutError("held")

    def gate(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the preflight ran although the lease wait failed")

    gpu = SimpleNamespace(lease_directory=".tmp/gpu-leases")
    loaded = SimpleNamespace(profile=SimpleNamespace(gpu=gpu))
    monkeypatch.setattr(tool, "wait_for_lease", busy)
    monkeypatch.setattr(tool, "load_preflight_profile", lambda _paths, _name: loaded)
    monkeypatch.setattr(tool, "enforce_preflight", gate)
    arguments = front_arguments(
        preflight_profile="configs/preflight/any.yaml", lease_wait_seconds=7.0
    )
    assert tool.front_command(arguments) == EXIT_REFUSED
    assert "gpu_lease_wait_timeout" in capsys.readouterr().err
    assert len(waited) == 1 and waited[0][1] == (0,) and waited[0][2] == 7.0
    assert waited[0][0] == ROOT / ".tmp" / "gpu-leases"


def test_wait_for_lease_returns_when_free_and_times_out_while_another_holder_keeps_it(
    tool: ModuleType, tmp_path: Path
) -> None:
    free = tool.wait_for_lease(tmp_path, (0,), 1.0)
    assert free["gpu_ids"] == [0] and free["waited_seconds"] >= 0.0
    holder = GpuLeaseManager(GpuLeasePolicy("dedicated", tmp_path, None, label="other-holder"))
    with holder.acquire((0,)), pytest.raises(GpuLeaseTimeoutError):
        tool.wait_for_lease(tmp_path, (0,), 0.3)
    assert tool.wait_for_lease(tmp_path, (0,), 1.0)["gpu_ids"] == [0]


# --- process control -----------------------------------------------------------------------------


def test_stop_process_ends_a_child_it_started_and_reports_the_return_code(
    tool: ModuleType,
) -> None:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], creationflags=flags
    )
    try:
        evidence = tool.stop_process(child, 20.0)
    finally:
        if child.poll() is None:
            child.kill()
    assert child.poll() is not None
    assert evidence["pid"] == child.pid and evidence["returncode"] == child.returncode
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        done.wait(timeout=60)
    finally:
        if done.poll() is None:
            done.kill()
            done.wait(timeout=10)
    assert tool.stop_process(done, 1.0)["graceful"] is True


def test_the_front_launch_keeps_the_console_ctrl_break_needs(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """stop_process sends CTRL_BREAK_EVENT: the front keeps its own process group but shares the
    caller's console, so the no-window flag (a console of its own, decision 756) must be absent."""
    seen: dict[str, Any] = {}

    def fake_popen(*args: Any, **kwargs: Any) -> object:
        seen.update(kwargs)
        return object()

    monkeypatch.setattr(tool.subprocess, "Popen", fake_popen)
    plan = SimpleNamespace(root=tmp_path, config_rel="c.json", scratch=tmp_path)
    monkeypatch.setattr(tool.sys, "platform", "win32")
    monkeypatch.setattr(tool.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(tool.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    tool.start_front(plan, None, {})
    assert seen["creationflags"] == 0x200
    assert not seen["creationflags"] & 0x08000000
    monkeypatch.setattr(tool.sys, "platform", "linux")
    tool.start_front(plan, None, {})
    assert seen["creationflags"] == 0


def test_every_child_that_stop_process_signals_is_launched_with_the_ctrl_break_flags(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The front and the reader probe are both stopped by `stop_process` (CTRL_BREAK_EVENT): every
    `subprocess.Popen` in the script must take its flags from `ctrl_break_flags()` (own process
    group, shared console, no no-window bit); a new Popen with other flags fails here."""
    monkeypatch.setattr(tool.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(tool.sys, "platform", "win32")
    assert tool.ctrl_break_flags() == 0x200
    monkeypatch.setattr(tool.sys, "platform", "linux")
    assert tool.ctrl_break_flags() == 0
    tree = ast.parse((SCRIPTS / "ocr_live_round.py").read_text(encoding="utf-8"))
    popens = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "Popen"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "subprocess"
    ]
    assert len(popens) == 2
    for call in popens:
        flags = [k.value for k in call.keywords if k.arg == "creationflags"]
        assert len(flags) == 1
        value = flags[0]
        assert (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "ctrl_break_flags"
        ), ast.unparse(call)


def test_the_front_environment_stays_in_the_project(tool: ModuleType) -> None:
    environment = tool.run_environment(ROOT)
    for key in ("TEMP", "TMP", "PIP_CACHE_DIR"):
        assert Path(environment[key]).is_relative_to(ROOT)
    assert environment["HF_HUB_OFFLINE"] == "1" and environment["PYTHONNOUSERSITE"] == "1"
    assert (Path(environment["PYTHONPATH"]) / "image_correction").is_dir()


# --- the reader-venv probe ------------------------------------------------------------------------


def test_the_probe_records_a_failure_as_data_and_refuses_bad_usage(
    probe: ModuleType, tmp_path: Path
) -> None:
    assert probe.main(["probe", "unknown", "plan.json", "result.json"]) == 2
    plan, result = tmp_path / "plan.json", tmp_path / "result.json"
    plan.write_text("{}", encoding="utf-8")
    assert probe.main(["probe", "paddle", str(plan), str(result)]) == 1
    written = json.loads(result.read_text(encoding="utf-8"))
    assert written["probe"] == "paddle" and written["result"] is None
    assert written["error"].startswith("KeyError")


def test_the_probe_collapses_whitespace_before_comparing_texts(probe: ModuleType) -> None:
    assert probe._normal(" a\n b\t c ") == "a b c"
