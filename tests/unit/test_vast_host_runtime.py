"""CPU tests of the Vast.ai host helpers that serve, probe and protect a rented runtime.

Evidence class: ``unit`` / ``contract``. HTTP peers are stdlib loopback servers on ephemeral
ports (labelled doubles, never a model), process interactions use injected clocks and fake
``/proc`` trees, and nothing here starts a GPU runtime. The Linux-only socket and process-group
readers are exercised on fabricated ``/proc`` text so they run on every platform.
"""

from __future__ import annotations

import ast
import hashlib
import http.server
import io
import json
import re
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import Mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction
from image_correction import vast_host
from image_correction.vast_host import (
    MIB,
    DeadlineGuard,
    HostProfile,
    VastHostError,
    load_host_profile,
    parse_host_profile,
    plan_residency,
    run_plan,
    select_cut_ids,
)
from tests.support.bounded_io import bounded_readline

ROOT = Path(__file__).resolve().parents[2]
assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
L40S_PROFILE = ROOT / "configs/vast/l40s-host.json"
RTX5090_PROFILE = ROOT / "configs/vast/rtx5090-host.json"

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x05\x00\x00\x00\x03\x08\x02\x00\x00\x00"
    b"\x00\x00\x00\x00"
)


def _profile() -> HostProfile:
    return load_host_profile(L40S_PROFILE)


def _raw() -> dict[str, Any]:
    return json.loads(L40S_PROFILE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _write_profile(path: Path, **overrides: Any) -> Path:
    """Write the L40S profile with dotted-path overrides (``vram.headroom_mib`` = value)."""

    raw = _raw()
    for dotted, value in overrides.items():
        node = raw
        *parents, leaf = dotted.split(".")
        for part in parents:
            node = node[part]
        node[leaf] = value
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


# --------------------------------------------------------------------------------------
# Python 3.10 compatibility of the helper that runs before the project venv exists
# --------------------------------------------------------------------------------------

# Names added to the standard library after Python 3.10; the bootstrap helper must not use them
# because Ubuntu 22.04 ships 3.10 and runs the helper before the Python 3.12 venv exists.
PY311_PLUS_NAMES = frozenset(
    {
        "tomllib",
        "StrEnum",
        "ExceptionGroup",
        "BaseExceptionGroup",
        "TaskGroup",
        "Self",
        "LiteralString",
        "Never",
        "assert_never",
        "assert_type",
        "NotRequired",
        "Required",
        "Unpack",
        "TypeVarTuple",
        "reveal_type",
        "dataclass_transform",
        "override",
        "batched",
        "file_digest",
        "cbrt",
        "exp2",
        "getLevelNamesMapping",
        "NOFLAG",
        "chdir",
        "TypeAliasType",
    }
)
HELPER_SOURCES = (
    ROOT / "src/image_correction/vast_host.py",
    ROOT / "src/image_correction/__init__.py",
    # Reached lazily by the host's credential scan, so it runs on the same pre-venv Python 3.10.
    ROOT / "src/image_correction/route_a_credential_shape.py",
)


def _py311_findings(tree: ast.AST) -> list[str]:
    findings: list[str] = []
    for node in ast.walk(tree):
        kind = type(node).__name__
        if kind in {"TryStar", "TypeAlias"}:
            findings.append(f"{kind} syntax at line {node.lineno}")  # type: ignore[attr-defined]
        if getattr(node, "type_params", None):
            findings.append(
                f"PEP 695 type parameters at line {node.lineno}",  # type: ignore[attr-defined]
            )
        if isinstance(node, ast.Attribute) and node.attr == "UTC":
            findings.append(f"datetime.UTC at line {node.lineno}")
        if isinstance(node, ast.Attribute) and node.attr in PY311_PLUS_NAMES:
            findings.append(f"{node.attr} at line {node.lineno}")
        if isinstance(node, ast.Name) and node.id in PY311_PLUS_NAMES:
            findings.append(f"{node.id} at line {node.lineno}")
        if isinstance(node, ast.alias) and node.name in PY311_PLUS_NAMES:
            findings.append(f"import of {node.name}")
        if isinstance(node, ast.ImportFrom) and node.module == "datetime":
            findings.extend(f"from datetime import {a.name}" for a in node.names if a.name == "UTC")
    return findings


@pytest.mark.parametrize("source", HELPER_SOURCES, ids=lambda path: path.name)
def test_helper_sources_use_no_python_311_plus_names(source: Path) -> None:
    findings = _py311_findings(ast.parse(source.read_text(encoding="utf-8")))
    assert findings == []


def test_the_python_311_detector_flags_each_denylisted_spelling() -> None:
    for snippet in (
        "from datetime import UTC",
        "import datetime\nx = datetime.UTC",
        "import tomllib",
        "from enum import StrEnum",
        "try:\n    pass\nexcept* ValueError:\n    pass",
        "from typing import Self",
        "import hashlib\nhashlib.file_digest",
    ):
        if "except*" in snippet and sys.version_info < (3, 11):
            continue
        assert _py311_findings(ast.parse(snippet)), snippet
    assert _py311_findings(ast.parse("from datetime import timezone\nUTC = timezone.utc")) == []


def test_the_helper_imports_only_the_standard_library_at_module_level() -> None:
    tree = ast.parse(HELPER_SOURCES[0].read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split(".")[0])
    assert modules and modules <= set(sys.stdlib_module_names) | {"__future__"}, modules


def test_preflight_python_floor_matches_the_helper_minimum() -> None:
    assert vast_host.PREFLIGHT_MIN_PYTHON == (3, 10)
    common = (ROOT / "scripts/vast/common.sh").read_text(encoding="utf-8")
    assert 'HELPER_MIN_PYTHON="3.10"' in common


# --------------------------------------------------------------------------------------
# Bounded JSON nesting guard (parser invariant: refuse exactly when deeper than the limit)
# --------------------------------------------------------------------------------------


def _depth(value: Any) -> int:
    if isinstance(value, list):
        return 1 + max((_depth(item) for item in value), default=0)
    if isinstance(value, dict):
        return 1 + max((_depth(item) for item in value.values()), default=0)
    return 0


_JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(alphabet='[]{}"\\ab', max_size=6),
    lambda children: (
        st.lists(children, max_size=3)
        | st.dictionaries(st.text(alphabet='[]{}"\\a', max_size=3), children, max_size=3)
    ),
    max_leaves=25,
)


@settings(max_examples=150, deadline=None)
@given(value=_JSON_VALUES, limit=st.integers(min_value=0, max_value=8))
def test_property_nesting_guard_matches_the_true_container_depth(value: Any, limit: int) -> None:
    text = json.dumps(value)
    assert vast_host._nesting_exceeds(text, limit) == (_depth(value) > limit)


@settings(max_examples=60, deadline=None)
@given(
    depth=st.integers(min_value=1, max_value=200), filler=st.text(alphabet='[]{}"\\x', max_size=8)
)
def test_property_brackets_inside_strings_never_count(depth: int, filler: str) -> None:
    body = json.dumps(filler)
    text = "[" * depth + body + "]" * depth
    assert vast_host._nesting_exceeds(text, depth) is False
    assert vast_host._nesting_exceeds(text, depth - 1) is True


def test_guarded_loader_refuses_deep_nesting_bad_utf8_and_garbage() -> None:
    deep = "[" * (vast_host.MAX_JSON_DEPTH + 1) + "]" * (vast_host.MAX_JSON_DEPTH + 1)
    for payload in (deep, b"\xff\xfe", "{not json", b"", "[1,"):
        with pytest.raises(VastHostError):
            vast_host._loads_guarded(payload)
    ok = "[" * vast_host.MAX_JSON_DEPTH + "]" * vast_host.MAX_JSON_DEPTH
    assert vast_host._loads_guarded(ok) is not None


# --------------------------------------------------------------------------------------
# Host profile: every operator value reaches behaviour, and bad values are refused
# --------------------------------------------------------------------------------------

BUSY_ROW = "0, NVIDIA L40S, 46068, {used}, 580.95.05, 8.9"


def test_vram_policy_fields_change_the_cap_idle_limit_and_release_wait() -> None:
    quick = {"release_wait_seconds": 0.05, "watch_interval_seconds": 0.01}
    base = parse_host_profile({**_raw(), "vram": {**_raw()["vram"], **quick}})
    tight = parse_host_profile(
        {
            **_raw(),
            "vram": {**_raw()["vram"], **quick, "headroom_mib": 8000, "idle_used_limit_mib": 6000},
        }
    )
    plan = plan_residency(
        tight, ROOT, physical_mib=46068, weights_bytes=9_828_981_664, projector_bytes=927_607_488
    )
    assert (
        plan["cap_bytes"] == (46068 - 8000) * MIB
        and plan["cap_source"] == "physical_minus_headroom"
    )
    busy = BUSY_ROW.format(used=5000)
    released_base, _ = vast_host.wait_gpu_free(
        base, lambda argv: (0, busy), sleep=lambda seconds: None
    )
    released_tight, used = vast_host.wait_gpu_free(
        tight, lambda argv: (0, busy), sleep=lambda seconds: None
    )
    assert (released_base, released_tight, used) == (False, True, 5000)
    sleeps: list[float] = []
    interval = parse_host_profile(
        {
            **_raw(),
            "vram": {
                **_raw()["vram"],
                "watch_interval_seconds": 0.07,
                "release_wait_seconds": 0.05,
            },
        }
    )
    started = time.monotonic()
    released, _ = vast_host.wait_gpu_free(interval, lambda argv: (0, busy), sleep=sleeps.append)
    assert released is False and set(sleeps) == {0.07} and time.monotonic() - started < 5


def _synthetic_gpu_step(step_id: str, code: str) -> dict[str, Any]:
    return {
        "id": step_id,
        "phase": "plan",
        "title": step_id,
        "minutes": 1,
        "timeout_minutes": 1,
        "gpu": True,
        "heavy": None,
        "command": [sys.executable, "-c", code],
        "requires_files": [],
        "requires_credentials": [],
        "depends_on": [],
        "blocking": False,
        "fallback": "none",
    }


def test_terminate_grace_override_reaches_the_overrun_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stops: list[tuple[float, float]] = []

    def stop(process: Any, *, grace_seconds: float, poll_seconds: float) -> None:
        stops.append((grace_seconds, poll_seconds))
        process.kill()

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    raw = _raw()
    raw["vram"].update(terminate_grace_seconds=7.5, watch_interval_seconds=0.02)
    raw["session"]["cut_order"] = []
    raw["steps"] = [_synthetic_gpu_step("hog", "import time; time.sleep(30)")]
    profile = parse_host_profile(raw)
    run_dir = tmp_path / "runs/vast/t"
    run_dir.mkdir(parents=True)
    over = BUSY_ROW.format(used=44500)
    results = run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=profile.steps,
        context={},
        physical_mib=46068,
        dry_run=False,
        runner=lambda argv: (0, over),
    )
    # The runner waits longer than the script's own cleanup (two group stops, the watcher wait).
    expected = vast_host.runner_stop_grace(profile.vram)
    assert expected == 2 * 7.5 + 0.02 + vast_host.STEP_STOP_SLACK_SECONDS
    assert results[0].outcome == "failed" and set(stops) == {(expected, 0.02)}


@pytest.mark.parametrize(
    ("overrides", "minimum"),
    [
        ({"vram.terminate_grace_seconds": 30.0, "vram.watch_interval_seconds": 2.0}, 62.0),
        ({"vram.terminate_grace_seconds": 5.0, "vram.watch_interval_seconds": 1.0}, 12.0),
        ({"vram.terminate_grace_seconds": 120.0, "vram.watch_interval_seconds": 9.0}, 249.0),
    ],
)
def test_the_runner_grace_exceeds_the_sum_of_the_script_graces(
    tmp_path: Path, overrides: dict[str, Any], minimum: float
) -> None:
    """Review F3: equal graces let the runner SIGKILL the script mid-cleanup."""

    profile = load_host_profile(_write_profile(tmp_path / "p.json", **overrides))
    grace = vast_host.runner_stop_grace(profile.vram)
    # The script stops the proxy and the server one after the other, each with its grace, sleeps
    # one second after each SIGKILL, then waits for the watcher (one interval).
    script_sum = 2 * profile.vram.terminate_grace_seconds + 2 + profile.vram.watch_interval_seconds
    assert grace > script_sum and grace > minimum


@pytest.mark.parametrize("key", ["sglang_port", "sglang_proxy_port", "vllm_port"])
def test_a_runtime_port_equal_to_the_vlm_port_is_refused_when_the_profile_is_derived(
    tmp_path: Path, key: str
) -> None:
    """Review note: the base profile's managed VLM listens on 8080; no runtime may take it."""

    base = (ROOT / "configs/dev.yaml").read_text(encoding="utf-8")
    assert "  - url: http://127.0.0.1:8080/v1" in base.split("\nsegmentation:\n")[0]
    clash = load_host_profile(_write_profile(tmp_path / "p.json", **{f"runtime_flags.{key}": 8080}))
    with pytest.raises(VastHostError, match=rf"{key}.*VLM port 8080"):
        vast_host.render_vast_profile(base, clash)
    assert "dev_vast_" in vast_host.render_vast_profile(base, _profile())
    moved = base.replace("http://127.0.0.1:8080/v1", "http://127.0.0.1:30011/v1", 1)
    with pytest.raises(VastHostError, match="sglang_proxy_port"):
        vast_host.render_vast_profile(moved, _profile())
    for broken in (
        base.replace("http://127.0.0.1:8080/v1", "http://127.0.0.1/v1", 1),
        base.replace("\nvision:\n", "\nvisionx:\n", 1),
    ):
        with pytest.raises(VastHostError, match="vision"):
            vast_host.render_vast_profile(broken, _profile())


def test_the_shipped_cut_orders_name_only_non_blocking_steps() -> None:
    for name in ("l40s-host.json", "rtx5090-host.json"):
        profile = load_host_profile(ROOT / "configs/vast" / name)
        blocking = {step.step_id for step in profile.steps if step.blocking}
        assert not blocking & set(profile.session.cut_order), name


def test_vlm_sizing_fields_change_the_estimate_and_the_derived_profile() -> None:
    raw = _raw()
    raw["vlm"].update(
        kv_bytes_per_element=1,
        state_bytes_per_element=2,
        compute_buffer_mib=1000,
        cuda_context_mib=300,
        gpu_layers=17,
        request_timeout_seconds=111.0,
        startup_timeout_seconds=222.0,
    )
    changed = parse_host_profile(raw)
    base = vast_host.estimate_vlm_vram(_profile().vlm, 9_828_981_664, 927_607_488)
    parts = vast_host.estimate_vlm_vram(changed.vlm, 9_828_981_664, 927_607_488)
    assert parts["kv_cache"] * 2 == base["kv_cache"]
    assert parts["recurrent_state"] * 2 == base["recurrent_state"]
    assert (parts["compute_buffers"], parts["cuda_context"]) == (1000 * MIB, 300 * MIB)
    text = vast_host.render_vast_profile((ROOT / "configs/dev.yaml").read_text("utf-8"), changed)
    assert "server_gpu_layers: 17" in text
    assert "request_timeout_seconds: 111.0" in text and "startup_timeout_seconds: 222.0" in text
    assert "server_gpu_layers: 99" in vast_host.render_vast_profile(
        (ROOT / "configs/dev.yaml").read_text("utf-8"), _profile()
    )


def test_residency_activation_and_host_floors_reach_the_checks() -> None:
    raw = _raw()
    raw["residency"]["services"][0]["activation_mib"] = 4096
    plan = plan_residency(
        parse_host_profile(raw),
        ROOT,
        physical_mib=46068,
        weights_bytes=9_828_981_664,
        projector_bytes=927_607_488,
    )
    first = plan["services"][0]
    assert first["activation_bytes"] == 4096 * MIB
    base_first = plan_residency(
        _profile(),
        ROOT,
        physical_mib=46068,
        weights_bytes=9_828_981_664,
        projector_bytes=927_607_488,
    )["services"][0]
    assert (
        first["total_bytes"] - base_first["total_bytes"]
        == 4096 * MIB - base_first["activation_bytes"]
    )
    gpus = vast_host.parse_nvidia_smi_csv(BUSY_ROW.format(used=1))
    probes = vast_host.Probes(
        runner=lambda argv: (0, ""),
        which=lambda tool: f"/usr/bin/{tool}",
        disk_free_bytes=lambda path: 400 * 10**9,
        mem_total_bytes=lambda: 100 * 10**9,
        platform="linux",
        python_version=(3, 12),
    )
    raw = _raw()
    assert vast_host.preflight_ok(
        vast_host.run_preflight(parse_host_profile(raw), ROOT, probes, gpus=gpus)
    )
    raw["host"]["min_free_disk_gb"] = 401
    failing = {
        item.name: item.status
        for item in vast_host.run_preflight(parse_host_profile(raw), ROOT, probes, gpus=gpus)
    }
    assert failing["disk"] == "fail" and failing["ram"] == "pass"
    raw["host"]["min_free_disk_gb"], raw["host"]["min_ram_gb"] = 100, 101
    failing = {
        item.name: item.status
        for item in vast_host.run_preflight(parse_host_profile(raw), ROOT, probes, gpus=gpus)
    }
    assert failing["ram"] == "fail" and failing["disk"] == "pass"


def test_runtime_flag_overrides_are_read_back_by_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = _write_profile(
        tmp_path / "p.json",
        **{
            "runtime_flags.sglang_model_id": "Other-Model",
            "runtime_flags.sglang_performance_mode": "memory",
            "runtime_flags.sglang_attention_backend": "fa3",
            "runtime_flags.sglang_weights_format": "bf16",
            "runtime_flags.vllm_pass_memory_utilization": False,
            "runtime_flags.health_timeout_seconds": 33.0,
            "runtime_flags.probe_size": "128x96",
            "llama_build_jobs": 3,
            "session.deadline_minutes": 200,
            "session.finish_reserve_minutes": 15,
        },
    )
    for key, expected in (
        ("runtime_flags.sglang_model_id", "Other-Model"),
        ("runtime_flags.sglang_performance_mode", "memory"),
        ("runtime_flags.sglang_attention_backend", "fa3"),
        ("runtime_flags.sglang_weights_format", "bf16"),
        ("runtime_flags.vllm_pass_memory_utilization", "False"),
        ("runtime_flags.health_timeout_seconds", "33.0"),
        ("runtime_flags.probe_size", "128x96"),
        ("llama_build_jobs", "3"),
        ("session.deadline_minutes", "200"),
        ("session.finish_reserve_minutes", "15"),
    ):
        assert vast_host.main(["get", "--host-profile", str(profile), key]) == 0
        assert capsys.readouterr().out.strip() == expected, key
    loaded = load_host_profile(profile)
    assert loaded.runtime_flags.sglang_model_id == "Other-Model" and loaded.llama_build_jobs == 3
    assert (loaded.session.deadline_minutes, loaded.session.finish_reserve_minutes) == (200, 15)
    args = vast_host.build_parser().parse_args(
        ["run-plan", "--host-profile", str(profile), "--config", "c.yaml"]
    )
    context = vast_host._plan_context(loaded, tmp_path, tmp_path / "run", args)
    assert context["build_jobs"] == "3" and context["cuda_architecture"] == "89"


def _set(raw: dict[str, Any], dotted: str, value: Any) -> None:
    node = raw
    *parents, leaf = dotted.split(".")
    for part in parents:
        node = node[part]
    node[leaf] = value


HOST_FIELD_REFUSALS = [
    ("vram.headroom_mib", 0, "headroom_mib"),
    ("vram.headroom_mib", True, "headroom_mib"),
    ("vram.idle_used_limit_mib", -1, "idle_used_limit_mib"),
    ("vram.watch_interval_seconds", 0, "watch_interval_seconds"),
    ("vram.release_wait_seconds", "5", "release_wait_seconds"),
    ("vram.terminate_grace_seconds", 0, "terminate_grace_seconds"),
    ("vlm.kv_bytes_per_element", 0, "kv_bytes_per_element"),
    ("vlm.kv_bytes_per_element", 9, "kv_bytes_per_element"),
    ("vlm.state_bytes_per_element", 0, "state_bytes_per_element"),
    ("vlm.compute_buffer_mib", 0, "compute_buffer_mib"),
    ("vlm.cuda_context_mib", False, "cuda_context_mib"),
    ("vlm.gpu_layers", 0, "gpu_layers"),
    ("host.min_free_disk_gb", 0, "min_free_disk_gb"),
    ("host.min_ram_gb", 0, "min_ram_gb"),
    ("host.apt_packages", ["Bad Package"], "apt_packages"),
    ("host.allow_apt_install", "yes", "allow_apt_install"),
    ("host.cuda_bin_dirs", ["relative/bin"], "absolute POSIX"),
    ("host.cuda_bin_dirs", ["/usr/../etc"], "absolute POSIX"),
    ("residency.services.0.activation_mib", 0, "activation_mib"),
    ("runtime_flags.sglang_model_id", "bad id", "sglang_model_id"),
    ("runtime_flags.sglang_weights_format", "fp16", "sglang_weights_format"),
    ("runtime_flags.vllm_qwen_weights_format", "gguf8", "vllm_qwen_weights_format"),
    ("runtime_flags.vllm_pass_memory_utilization", 1, "boolean"),
    ("runtime_flags.vllm_qwen_vae_tiling", "on", "boolean"),
    ("runtime_flags.vllm_qwen_text_encoder_fp8", None, "boolean"),
    ("runtime_flags.health_timeout_seconds", 0, "health_timeout_seconds"),
    ("runtime_flags.probe_timeout_seconds", -1, "probe_timeout_seconds"),
    ("runtime_flags.probe_size", "big", "probe_size"),
    ("runtime_flags.probe_prompt", "", "probe_prompt"),
    ("runtime_flags.probe_inference_steps", 0, "probe_inference_steps"),
    ("runtime_flags.sglang_proxy_max_body_bytes", 0, "sglang_proxy_max_body_bytes"),
    ("runtime_flags.sglang_proxy_port", 8091, "distinct"),
    ("runtime_flags.sglang_port", 1023, "sglang_port"),
    ("session.deadline_minutes", 0, "deadline_minutes"),
    ("session.finish_reserve_minutes", -1, "finish_reserve_minutes"),
    ("session.finish_reserve_minutes", True, "finish_reserve_minutes"),
    ("session.finish_reserve_minutes", "20", "finish_reserve_minutes"),
    ("session.finish_reserve_minutes", 480, "must be below session.deadline_minutes"),
    ("session.finish_reserve_minutes", 600, "must be below session.deadline_minutes"),
    ("session.cut_order", ["no-such-step"], "cut_order"),
    ("session.cut_order", ["plan-doctor", "plan-doctor"], "cut_order"),
    ("session.cut_order", ["plan-sdxl-service", "plan-qwen-verify"], "blocking steps"),
    ("session.cut_order", ["verify"], "blocking steps"),
    ("llama_build_jobs", 0, "llama_build_jobs"),
    ("derived_profile.embedding_dtype", "int8", "embedding_dtype"),
    ("derived_profile.embedding_gpu_id", 1, "embedding_gpu_id"),
    ("derived_profile.embedding_gpu_id", -1, "embedding_gpu_id"),
    ("derived_profile.embedding_gpu_id", True, "embedding_gpu_id"),
    ("derived_profile.embedding_gpu_id", "0", "embedding_gpu_id"),
    ("derived_profile.embedding_port", 80, "embedding_port"),
    ("derived_profile.embedding_port", "8093", "embedding_port"),
    ("derived_profile.embedding_port", 30010, "embedding_port must differ"),
    ("artifacts.qwen_snapshot_dir", "../escape", "relative to the project root"),
    ("artifacts.sdxl_manifest", "has space", "sdxl_manifest"),
    ("inputs.source_image", "/abs/x.png", "relative"),
]


@pytest.mark.parametrize(("dotted", "value", "message"), HOST_FIELD_REFUSALS)
def test_every_operator_field_refuses_an_invalid_value(
    dotted: str, value: Any, message: str
) -> None:
    raw = _raw()
    parts = dotted.split(".")
    if "services" in parts:
        node: Any = raw["residency"]["services"][int(parts[2])]
        node[parts[3]] = value
    else:
        _set(raw, dotted, value)
    with pytest.raises(VastHostError, match=message):
        parse_host_profile(raw)


@settings(max_examples=60, deadline=None)
@given(
    headroom=st.integers(min_value=1, max_value=2000),
    kv=st.integers(min_value=1, max_value=8),
    buffers=st.integers(min_value=1, max_value=8192),
    jobs=st.integers(min_value=1, max_value=256),
)
def test_property_valid_overrides_round_trip_through_the_profile(
    headroom: int, kv: int, buffers: int, jobs: int
) -> None:
    raw = _raw()
    raw["vram"]["headroom_mib"] = headroom
    raw["vlm"]["kv_bytes_per_element"] = kv
    raw["vlm"]["compute_buffer_mib"] = buffers
    raw["llama_build_jobs"] = jobs
    profile = parse_host_profile(raw)
    assert (profile.vram.headroom_mib, profile.vlm.kv_bytes_per_element) == (headroom, kv)
    assert (profile.vlm.compute_buffer_mib, profile.llama_build_jobs) == (buffers, jobs)


def test_every_profile_literal_is_classified_as_an_operator_value_or_a_named_constant() -> None:
    """The L40S profile holds every value the scripts used to default; none is left in source."""

    text = (ROOT / "scripts/vast/serve_common.sh").read_text(encoding="utf-8")
    for needle in ("0.90", "30010", "30011", "8091", "900", "1536x1024"):
        assert needle not in text, needle
    for name in ("serve_sglang.sh", "serve_vllm.sh", "bootstrap.sh", "run_plan.sh"):
        script = (ROOT / "scripts/vast" / name).read_text(encoding="utf-8")
        assert "0.90" not in script and "--gpu-memory-utilization 0.9" not in script, name


# --------------------------------------------------------------------------------------
# Session clock: deadline guard, cut order, start marker
# --------------------------------------------------------------------------------------


def _clocked_guard(elapsed_minutes: float, limit: float) -> DeadlineGuard:
    return DeadlineGuard(1_000_000.0, limit, clock=lambda: 1_000_000.0 + elapsed_minutes * 60)


def test_deadline_guard_refuses_exactly_when_the_estimate_no_longer_fits() -> None:
    step = _profile().steps[0]
    assert step.minutes == 2.0
    assert _clocked_guard(358.0, 360.0).refusal(step) is None
    reason = _clocked_guard(358.1, 360.0).refusal(step)
    assert reason is not None and reason.startswith("deadline:elapsed=358.1m+estimate=2.0m")


def test_deadline_guard_keeps_the_finish_reserve_free_for_transfer_and_teardown() -> None:
    """Decision 505: the deadline is all-in, so no step may start into the reserve."""

    step = _profile().steps[0]
    assert step.minutes == 2.0

    def guard(elapsed: float) -> DeadlineGuard:
        return DeadlineGuard(
            1_000_000.0,
            480.0,
            clock=lambda: 1_000_000.0 + elapsed * 60,
            reserve_minutes=20.0,
        )

    assert guard(458.0).refusal(step) is None
    reason = guard(458.1).refusal(step)
    assert reason is not None and reason.endswith(">limit=460.0m")
    # Without a reserve the same clock still fits (the pre-505 behaviour is the default 0).
    assert _clocked_guard(458.1, 480.0).refusal(step) is None


def test_the_tracked_profiles_declare_the_deadline_and_the_reserve() -> None:
    for path, deadline in ((L40S_PROFILE, 480.0), (RTX5090_PROFILE, 360.0)):
        profile = load_host_profile(path)
        assert profile.session.deadline_minutes == deadline
        assert profile.session.finish_reserve_minutes == 20.0
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["session"].pop("finish_reserve_minutes")
        with pytest.raises(VastHostError, match="missing"):
            parse_host_profile(raw)


def test_cut_order_prefix_is_selected_and_bounded() -> None:
    profile = _profile()
    order = profile.session.cut_order
    assert select_cut_ids(profile, 0) == frozenset()
    assert select_cut_ids(profile, 2) == frozenset(order[:2])
    assert select_cut_ids(profile, len(order)) == frozenset(order)
    for bad in (-1, len(order) + 1):
        with pytest.raises(VastHostError, match="--cut"):
            select_cut_ids(profile, bad)


def _plan_steps(*ids: str) -> list[dict[str, Any]]:
    steps = []
    for index, step_id in enumerate(ids):
        step = _synthetic_gpu_step(step_id, "pass")
        step.update(gpu=False, minutes=10 if index else 1, timeout_minutes=20)
        steps.append(step)
    return steps


def test_run_plan_cut_and_deadline_make_steps_not_run_but_a_shorter_step_still_runs(
    tmp_path: Path,
) -> None:
    raw = _raw()
    raw["session"]["cut_order"] = ["cut-me"]
    raw["steps"] = _plan_steps("first", "cut-me", "too-long", "short")
    raw["steps"][3]["minutes"] = 1
    profile = parse_host_profile(raw)
    run_dir = tmp_path / "runs/vast/t"
    run_dir.mkdir(parents=True)
    results = run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=profile.steps,
        context={},
        physical_mib=46068,
        dry_run=False,
        deadline=_clocked_guard(355.0, 360.0),
        cut_ids=select_cut_ids(profile, 1),
    )
    outcomes = {item.step_id: (item.outcome, item.reason) for item in results}
    assert outcomes["first"] == ("passed", "ok")
    assert outcomes["cut-me"] == ("not_run", "cut_order")
    assert outcomes["too-long"][0] == "not_run" and outcomes["too-long"][1].startswith("deadline:")
    assert outcomes["short"] == ("passed", "ok")
    dry = run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=profile.steps,
        context={},
        physical_mib=46068,
        dry_run=True,
        deadline=_clocked_guard(10_000.0, 360.0),
        cut_ids=frozenset({"first"}),
    )
    assert all(item.reason.startswith("dry_run:") for item in dry)


def _cli_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *extra: str
) -> tuple[int, str]:
    code = vast_host.main(
        [
            "run-plan",
            "--dry-run",
            "--project-root",
            str(tmp_path),
            "--host-profile",
            str(L40S_PROFILE),
            "--config",
            "x.yaml",
            "--gpu-csv-file",
            str(_gpu_csv(tmp_path)),
            *extra,
        ]
    )
    return code, capsys.readouterr().out


def _gpu_csv(tmp_path: Path) -> Path:
    path = tmp_path / "gpu.csv"
    path.write_text("0, NVIDIA L40S, 46068, 1, 580.95.05, 8.9" + chr(10), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("step_id", "ignored"),
    [
        ("plan-qwen-verify", "plan-doctor"),
        ("layout", "prereqs"),
        ("plan-qwen-live", None),
        ("plan-flux-service", None),
    ],
)
def test_cli_only_runs_a_step_whose_dependencies_are_outside_the_selection(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], step_id: str, ignored: str | None
) -> None:
    """Review F1: ``--only X`` once ended as ``dependency_..._not_passed`` with exit 0."""

    profile = _profile()
    step = next(item for item in profile.steps if item.step_id == step_id)
    assert step.depends_on, "the parametrised step must have dependencies"
    code, out = _cli_dry_run(tmp_path, capsys, "--only", step_id)
    assert code == 0
    assert "dependency_" not in out
    assert re.search(rf"NOT_RUN\s+{re.escape(step_id)}: dry_run:", out)
    note = re.search(rf"NOTE\s+{re.escape(step_id)}: .*not checked: (.*)", out)
    assert note is not None and set(note.group(1).split(", ")) == set(step.depends_on)
    if ignored is not None:
        assert ignored in note.group(1)


def test_cli_only_with_the_dependency_selected_too_reports_no_ignored_dependency(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = _profile()
    step = next(item for item in profile.steps if len(item.depends_on) == 1)
    dependency = step.depends_on[0]
    code, out = _cli_dry_run(tmp_path, capsys, "--only", dependency, "--only", step.step_id)
    assert code == 0 and "NOTE" not in out
    assert f"{dependency}: dry_run:" in out and f"{step.step_id}: dry_run:" in out


def test_run_plan_gates_on_dependencies_unless_the_selection_ignores_them(tmp_path: Path) -> None:
    raw = _raw()
    raw["session"]["cut_order"] = []
    raw["steps"] = _plan_steps("base", "child", "grandchild")
    raw["steps"][1]["depends_on"] = ["base"]
    raw["steps"][2]["depends_on"] = ["child"]
    profile = parse_host_profile(raw)
    run_dir = tmp_path / "runs/vast/t"
    run_dir.mkdir(parents=True)
    kwargs: dict[str, Any] = {
        "context": {},
        "physical_mib": 46068,
        "dry_run": False,
    }
    gated = run_plan(profile, tmp_path, run_dir, steps=profile.steps[1:], **kwargs)
    assert [(r.step_id, r.outcome, r.reason) for r in gated] == [
        ("child", "not_run", "dependency_base_not_passed"),
        ("grandchild", "not_run", "dependency_child_not_passed"),
    ]
    ignoring = run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=profile.steps[1:],
        ignore_unselected_dependencies=True,
        **kwargs,
    )
    assert [(r.step_id, r.outcome) for r in ignoring] == [
        ("child", "passed"),
        ("grandchild", "passed"),
    ]
    assert vast_host.unselected_dependencies(profile.steps[1:]) == {"child": ("base",)}
    # A selected dependency that fails still blocks its dependent.
    raw["steps"][1]["command"] = [sys.executable, "-c", "import sys; sys.exit(5)"]
    failing = parse_host_profile(raw)
    blocked = run_plan(
        failing,
        tmp_path,
        run_dir,
        steps=failing.steps[1:],
        ignore_unselected_dependencies=True,
        **kwargs,
    )
    assert [(r.step_id, r.outcome, r.reason) for r in blocked] == [
        ("child", "failed", "exit_code_5"),
        ("grandchild", "not_run", "dependency_child_not_passed"),
    ]


def test_cli_only_writes_the_ignored_dependencies_into_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _raw()
    raw["session"]["cut_order"] = []
    raw["steps"] = _plan_steps("base", "child")
    raw["steps"][1]["depends_on"] = ["base"]
    host = tmp_path / "host.json"
    host.write_text(json.dumps(raw), encoding="utf-8")
    _stage_rental_start(tmp_path, int(time.time()), monkeypatch)
    code = vast_host.main(
        [
            "run-plan",
            "--project-root",
            str(tmp_path),
            "--host-profile",
            str(host),
            "--config",
            "x.yaml",
            "--gpu-csv-file",
            str(_gpu_csv(tmp_path)),
            "--run-id",
            "r1",
            "--only",
            "child",
        ]
    )
    assert code == 0
    report = json.loads((tmp_path / "runs/vast/r1/plan-report.json").read_text(encoding="utf-8"))
    assert report["ignored_dependencies"] == {"child": ["base"]}
    assert [(r["step_id"], r["outcome"]) for r in report["results"]] == [("child", "passed")]


def test_cli_only_defaults_to_no_phase_while_a_plain_run_uses_the_plan_phase(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review F2 (M1): ``--only preflight`` (a bootstrap step) once selected nothing, because the
    default phase is ``plan``."""

    code, out = _cli_dry_run(tmp_path, capsys, "--only", "preflight")
    assert code == 0 and re.search(r"NOT_RUN\s+preflight: dry_run:", out)
    assert out.count("dry_run:") == 1
    code, plain = _cli_dry_run(tmp_path, capsys)
    assert code == 0 and not re.search(r"NOT_RUN\s+preflight:", plain) and "plan-doctor" in plain
    code, mismatch = _cli_dry_run(tmp_path, capsys, "--phase", "plan", "--only", "preflight")
    assert code == 2 and "dry_run:" not in mismatch


def test_session_start_marker_is_written_once_and_validated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / ".tmp/vast/session-start"
    common = ["--project-root", str(tmp_path)]
    assert vast_host.main(["session-start", *common]) == 0
    first = marker.read_text(encoding="ascii")
    assert first.strip().isdigit() and "\r" not in first
    time.sleep(1.1)
    assert vast_host.main(["session-start", *common]) == 0
    assert marker.read_text(encoding="ascii") == first
    assert "kept" in capsys.readouterr().out
    for content in ("not a number", "99999999999999", str(int(time.time()) + 10_000)):
        marker.write_text(content, encoding="ascii")
        assert vast_host.main(["session-start", *common]) == 2
    now = time.time()
    assert vast_host.read_session_start(tmp_path / "absent", now=now) == now


def test_deadline_check_cli_exits_three_for_a_refused_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage_rental_start(tmp_path, int(time.time()) - 100 * 60, monkeypatch)
    capsys.readouterr()
    base = [
        "deadline-check",
        "--project-root",
        str(tmp_path),
        "--host-profile",
        str(L40S_PROFILE),
        "--step",
        "flow-edit",
    ]
    assert vast_host.main(base) == 0
    ok = json.loads(capsys.readouterr().out)
    assert ok["status"] == "ok" and ok["deadline_minutes"] == 480
    assert ok["finish_reserve_minutes"] == 20
    assert vast_host.main([*base, "--deadline-minutes", "110"]) == 3
    refused = json.loads(capsys.readouterr().out)
    assert refused["status"] == "refused" and refused["reason"].startswith("deadline:")
    # Decision 505: 100 min elapsed + 30 min estimate = 130 fits a 140 min deadline, but not the
    # 120 min left once the 20 min reserve for transfer and teardown is kept.
    assert vast_host.main([*base, "--deadline-minutes", "140"]) == 3
    assert "limit=120.0m" in json.loads(capsys.readouterr().out)["reason"]
    assert vast_host.main([*base, "--deadline-minutes", "151"]) == 0
    capsys.readouterr()
    assert vast_host.main([*base[:-1], "no-such-step"]) == 2
    assert vast_host.main([*base, "--deadline-minutes", "0"]) == 2


def test_the_command_line_may_narrow_but_never_widen_the_profile_deadline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Decision 315: no source constant bounds the rental; the profile's own deadline does, so a
    # larger override is a refusal (exit 2) and cannot extend the paid session.
    _stage_rental_start(tmp_path, int(time.time()), monkeypatch)
    capsys.readouterr()
    profile_deadline = vast_host.load_host_profile(L40S_PROFILE).session.deadline_minutes
    base = [
        "deadline-check",
        "--project-root",
        str(tmp_path),
        "--host-profile",
        str(L40S_PROFILE),
        "--step",
        "flow-edit",
    ]
    assert vast_host.main([*base, "--deadline-minutes", str(int(profile_deadline))]) == 0
    capsys.readouterr()
    assert vast_host.main([*base, "--deadline-minutes", str(int(profile_deadline) + 1)]) == 2
    assert "within session.deadline_minutes" in capsys.readouterr().err


def _stage_rental_start(root: Path, epoch: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vast_host, "_boot_identity", lambda: "00112233-4455-6677-8899-aabbccddeeff")
    monkeypatch.setattr(vast_host, "_boot_seconds", time.monotonic)
    assert (
        vast_host.main(
            ["session-start", "--project-root", str(root), "--rental-start-epoch", str(epoch)]
        )
        == 0
    )


# --------------------------------------------------------------------------------------
# HTTP doubles
# --------------------------------------------------------------------------------------


class _Server:
    """A loopback HTTP server running a handler class on an ephemeral port."""

    def __init__(self, handler: type[http.server.BaseHTTPRequestHandler]) -> None:
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _keyed_handler(
    key: str | None, *, mode: str = "enforce"
) -> type[http.server.BaseHTTPRequestHandler]:
    """A GET double: enforces ``key``, or ignores keys (``mode="open"``), or accepts wrong keys."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            header = self.headers.get("Authorization")
            allowed = mode == "open" or header == f"Bearer {key}"
            if mode == "lenient" and header:
                allowed = True
            body = b"{}"
            self.send_response(200 if allowed else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return Handler


@pytest.fixture
def servers() -> Iterator[list[_Server]]:
    started: list[_Server] = []
    yield started
    for item in started:
        item.close()


def test_check_auth_requires_a_refused_missing_key_a_refused_wrong_key_and_an_accepted_key(
    servers: list[_Server],
) -> None:
    results = {}
    for mode in ("enforce", "open", "lenient"):
        server = _Server(_keyed_handler("k-secret-value", mode=mode))
        servers.append(server)
        results[mode] = vast_host.check_auth_enforced(
            base_url=server.url, api_key="k-secret-value", path="/v1/models", timeout_seconds=5
        )
    assert results["enforce"] == {
        "status": "ok",
        "without_key_status": 401,
        "wrong_key_status": 401,
        "with_key_status": 200,
    }
    assert results["open"]["status"] == "failed" and results["open"]["without_key_status"] == 200
    assert (
        results["lenient"]["status"] == "failed" and results["lenient"]["wrong_key_status"] == 200
    )
    assert "k-secret-value" not in json.dumps(results)
    for url, path in (("https://127.0.0.1:1", "/x"), ("http://example.com", "/x")):
        with pytest.raises(VastHostError, match="loopback"):
            vast_host.check_auth_enforced(base_url=url, api_key="k", path=path, timeout_seconds=1)
    with pytest.raises(VastHostError, match="absolute path"):
        vast_host.check_auth_enforced(
            base_url="http://127.0.0.1:1", api_key="k", path="v1?x=1", timeout_seconds=1
        )


def test_check_auth_on_a_closed_port_fails_instead_of_passing() -> None:
    result = vast_host.check_auth_enforced(
        base_url="http://127.0.0.1:9", api_key="k", path="/v1/models", timeout_seconds=1
    )
    assert result["status"] == "failed" and result["with_key_status"] is None


class _Echo(http.server.BaseHTTPRequestHandler):
    seen: ClassVar[list[dict[str, Any]]] = []

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length)
        _Echo.seen.append(
            {
                "method": self.command,
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": body,
            }
        )
        payload = json.dumps({"len": len(body)}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Upstream", "yes")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _answer  # noqa: N815

    def log_message(self, format: str, *args: Any) -> None:
        return


def _raw_http(port: int, request: bytes) -> tuple[int, bytes]:
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall(request)
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    blob = b"".join(chunks)
    head, _, body = blob.partition(b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), body


@pytest.fixture
def proxy(servers: list[_Server]) -> Iterator[tuple[str, int, http.server.ThreadingHTTPServer]]:
    _Echo.seen = []
    upstream = _Server(_Echo)
    servers.append(upstream)
    server = vast_host.make_key_proxy(
        key="proxy-key-1234",
        listen_port=0,
        upstream_port=upstream.port,
        max_body_bytes=1000,
        upstream_timeout_seconds=5,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "proxy-key-1234", int(server.server_address[1]), server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _request(
    port: int, method: str, path: str, *, key: str | None, body: bytes = b""
) -> tuple[int, bytes]:
    auth = f"Authorization: Bearer {key}\r\n" if key is not None else ""
    head = (
        f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n{auth}Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    )
    return _raw_http(port, head.encode() + body)


def test_key_proxy_refuses_missing_and_wrong_keys_and_forwards_with_the_key(
    proxy: tuple[str, int, Any],
) -> None:
    key, port, _ = proxy
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        assert _request(port, method, "/v1/models", key=None)[0] == 401
        assert _request(port, method, "/v1/models", key="wrong")[0] == 401
        assert _request(port, method, "/v1/models", key=key[:-1])[0] == 401
    assert _Echo.seen == []
    status, body = _request(port, "POST", "/v1/images/edits?x=1", key=key, body=b"payload")
    assert status == 201 and json.loads(body) == {"len": 7}
    forwarded = _Echo.seen[0]
    assert forwarded["path"] == "/v1/images/edits?x=1" and forwarded["body"] == b"payload"
    assert "authorization" not in forwarded["headers"]
    assert key.encode() not in json.dumps(forwarded["headers"]).encode()


def test_key_proxy_bounds_bodies_paths_and_upstream_failures(
    proxy: tuple[str, int, Any], servers: list[_Server]
) -> None:
    key, port, _ = proxy
    assert _request(port, "POST", "/x", key=key, body=b"x" * 1001)[0] == 413
    # Python 3.12 collapses a leading "//" before the handler sees it; older versions reach the
    # proxy check. Either way the upstream never receives an authority-style path.
    status_slash, _ = _request(port, "GET", "//evil.example/x", key=key)
    assert status_slash in {201, 400}
    if status_slash == 201:
        assert not _Echo.seen[-1]["path"].startswith("//")
    assert _request(port, "GET", "x", key=key)[0] in {400, 501}
    chunked = (
        f"POST /c HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\n"
        "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
        "5\r\nhello\r\n3\r\nabc\r\n0\r\n\r\n"
    ).encode()
    status, body = _raw_http(port, chunked)
    assert status == 201 and json.loads(body) == {"len": 8}
    too_big = (
        f"POST /c HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {key}\r\n"
        "Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
        f"{1001:x}\r\n{'y' * 1001}\r\n0\r\n\r\n"
    ).encode()
    assert _raw_http(port, too_big)[0] == 400
    dead = vast_host.make_key_proxy(
        key="k",
        listen_port=0,
        upstream_port=9,
        max_body_bytes=10,
        upstream_timeout_seconds=1,
    )
    thread = threading.Thread(target=dead.serve_forever, daemon=True)
    thread.start()
    try:
        assert _request(int(dead.server_address[1]), "GET", "/x", key="k")[0] == 502
    finally:
        dead.shutdown()
        dead.server_close()
        thread.join(timeout=5)
    with pytest.raises(VastHostError, match="empty"):
        vast_host.make_key_proxy(
            key="", listen_port=0, upstream_port=1, max_body_bytes=1, upstream_timeout_seconds=1
        )


def test_key_proxy_binds_loopback_only(proxy: tuple[str, int, Any]) -> None:
    _, _, server = proxy
    assert server.server_address[0] == "127.0.0.1"


@settings(max_examples=80, deadline=None)
@given(
    key=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=40
    ),
    other=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=40
    ),
)
def test_property_bearer_match_is_exact_equality(key: str, other: str) -> None:
    digest = hashlib.sha256(key.encode()).digest()
    assert vast_host.bearer_matches(f"Bearer {key}", digest) is True
    assert vast_host.bearer_matches(f"Bearer {other}", digest) is (other == key)
    assert vast_host.bearer_matches(key, digest) is False
    assert vast_host.bearer_matches(None, digest) is False
    assert vast_host.bearer_matches(f"Basic {key}", digest) is False


# --------------------------------------------------------------------------------------
# Multipart edit probe
# --------------------------------------------------------------------------------------


@settings(max_examples=60, deadline=None)
@given(
    payload=st.binary(min_size=0, max_size=300),
    value=st.text(
        alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
        max_size=30,
    ),
)
def test_property_multipart_round_trips_fields_and_file_bytes(payload: bytes, value: str) -> None:
    boundary = "b" * 32
    body = vast_host.encode_multipart(
        [("prompt", value), ("n", "1")],
        [("image", "source.png", "image/png", payload)],
        boundary=boundary,
    )
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: multipart/form-data; boundary={boundary}\r\n\r\n".encode() + body
    )
    parts = {
        part.get_param("name", header="content-disposition"): part for part in message.iter_parts()
    }
    assert parts["n"].get_payload(decode=True) == b"1"
    assert parts["prompt"].get_payload(decode=True) == value.encode("utf-8")
    assert parts["image"].get_payload(decode=True) == payload
    assert parts["image"].get_filename() == "source.png"


def test_multipart_refuses_bad_boundaries_and_header_injection() -> None:
    with pytest.raises(VastHostError, match="boundary"):
        vast_host.encode_multipart([], [], boundary="short")
    with pytest.raises(VastHostError, match="field name"):
        vast_host.encode_multipart([('a"b', "v")], [], boundary="b" * 32)
    with pytest.raises(VastHostError, match="file header"):
        vast_host.encode_multipart(
            [], [("image", "x.png\r\nX: y", "image/png", b"")], boundary="b" * 32
        )


class _ProbeHandler(http.server.BaseHTTPRequestHandler):
    seen: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length)
        _ProbeHandler.seen.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "auth": self.headers.get("Authorization"),
                "body": body,
            }
        )
        import base64

        payload = json.dumps(
            {"data": [{"b64_json": base64.b64encode(PNG_BYTES).decode()}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


def test_edit_probe_sends_a_real_multipart_image_part_and_records_the_result(
    tmp_path: Path, servers: list[_Server]
) -> None:
    _ProbeHandler.seen = []
    server = _Server(_ProbeHandler)
    servers.append(server)
    source = b"\x89PNG\r\n\x1a\nSOURCE-BYTES"
    result = vast_host.probe_images(
        base_url=server.url,
        model="m",
        prompt="make it blue",
        size="64x64",
        api_key="dummy-key",
        timeout_seconds=10,
        output_dir=tmp_path / "out",
        inference_steps=4,
        edit_image=source,
    )
    assert result["status"] == "ok" and result["mode"] == "edit"
    assert (tmp_path / "out/probe-edit.png").read_bytes() == PNG_BYTES
    seen = _ProbeHandler.seen[0]
    assert seen["path"] == "/v1/images/edits" and seen["auth"] == "Bearer dummy-key"
    assert seen["content_type"].startswith("multipart/form-data; boundary=")
    message = BytesParser(policy=policy.default).parsebytes(
        f"Content-Type: {seen['content_type']}\r\n\r\n".encode() + seen["body"]
    )
    parts = {
        part.get_param("name", header="content-disposition"): part for part in message.iter_parts()
    }
    assert parts["image"].get_payload(decode=True) == source
    assert parts["prompt"].get_payload(decode=True) == b"make it blue"
    assert parts["num_inference_steps"].get_payload(decode=True) == b"4"


def test_probe_cli_uses_the_profile_probe_values_and_stays_below_runs(
    tmp_path: Path, servers: list[_Server], capsys: pytest.CaptureFixture[str]
) -> None:
    _ProbeHandler.seen = []
    server = _Server(_ProbeHandler)
    servers.append(server)
    profile = _write_profile(
        tmp_path / "p.json",
        **{
            "runtime_flags.probe_size": "128x96",
            "runtime_flags.probe_prompt": "gen-override",
            "runtime_flags.probe_edit_prompt": "edit-override",
            "runtime_flags.probe_inference_steps": 3,
            "runtime_flags.probe_timeout_seconds": 20,
        },
    )
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs/source.png").write_bytes(b"\x89PNG\r\n\x1a\nS")
    (tmp_path / "runs/key").write_text("k-from-file\n", encoding="utf-8")
    common = [
        "probe-images",
        "--project-root",
        str(tmp_path),
        "--host-profile",
        str(profile),
        "--base-url",
        server.url,
        "--model",
        "m",
        "--api-key-file",
        "runs/key",
        "--output-dir",
        "runs/probe",
    ]
    assert vast_host.main(common) == 0
    generation = json.loads(_ProbeHandler.seen[0]["body"])
    assert generation["prompt"] == "gen-override" and generation["size"] == "128x96"
    assert generation["num_inference_steps"] == 3
    assert _ProbeHandler.seen[0]["auth"] == "Bearer k-from-file"
    assert vast_host.main([*common, "--edit-image", "runs/source.png"]) == 0
    assert b"edit-override" in _ProbeHandler.seen[1]["body"]
    assert (tmp_path / "runs/probe/probe-generation.json").is_file()
    assert (tmp_path / "runs/probe/probe-edit.json").is_file()
    capsys.readouterr()
    outside = [item if item != "runs/probe" else "elsewhere" for item in common]
    assert vast_host.main(outside) == 2
    assert vast_host.main([*common, "--edit-image", "runs/missing.png"]) == 2


# --------------------------------------------------------------------------------------
# Health wait
# --------------------------------------------------------------------------------------


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _wait(
    statuses: list[Any],
    *,
    alive_after: int | None = None,
    timeout: float = 10.0,
    urls: tuple[str, ...] = ("http://127.0.0.1:1/health",),
    api_key: str | None = "k-1234",
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    clock = _FakeClock()
    calls: list[dict[str, str]] = []
    iterator = iter(statuses)

    def fetch(url: str, headers: dict[str, str]) -> int | None:
        calls.append(dict(headers))
        return next(iterator, None)

    polls = {"n": 0}

    def alive(pid: int) -> bool:
        polls["n"] += 1
        return alive_after is None or polls["n"] <= alive_after

    result = vast_host.wait_for_http_ok(
        urls,
        timeout_seconds=timeout,
        poll_seconds=1.0,
        pid=4242,
        api_key=api_key,
        alive=alive,
        fetch=fetch,
        clock=clock,
        sleep=clock.sleep,
    )
    return result, calls


def test_wait_for_http_ok_succeeds_after_polling_and_sends_the_key_every_time() -> None:
    result, calls = _wait([None, 503, 200])
    assert result["status"] == "ok" and len(calls) == 3
    assert all(call == {"Authorization": "Bearer k-1234"} for call in calls)
    assert "k-1234" not in json.dumps(result)
    result, calls = _wait([200], api_key=None)
    assert result["status"] == "ok" and calls == [{}]


def test_wait_for_http_ok_stops_at_once_when_the_owned_process_died() -> None:
    result, calls = _wait([None] * 50, alive_after=2, timeout=600)
    assert result["reason"] == "process_exited" and len(calls) <= 3
    assert result["waited_seconds"] < 10


def test_wait_for_http_ok_times_out_and_uses_the_fallback_url() -> None:
    result, _calls = _wait([None] * 200, timeout=5.0)
    assert result["status"] == "failed" and result["reason"] == "timeout"
    result, _ = _wait(
        [404, 200], urls=("http://127.0.0.1:1/health", "http://127.0.0.1:1/v1/models")
    )
    assert result["status"] == "ok"


def test_wait_for_http_ok_refuses_non_loopback_or_missing_urls() -> None:
    for bad in ("http://example.com/h", "https://127.0.0.1/h", "http://u:p@127.0.0.1/h"):
        with pytest.raises(VastHostError, match="loopback"):
            vast_host.wait_for_http_ok(
                (bad,), timeout_seconds=1, poll_seconds=1, pid=None, api_key=None
            )
    with pytest.raises(VastHostError, match="at least one"):
        vast_host.wait_for_http_ok((), timeout_seconds=1, poll_seconds=1, pid=None, api_key=None)


def test_wait_http_cli_uses_the_profile_health_timeout(tmp_path: Path) -> None:
    profile = _write_profile(
        tmp_path / "p.json",
        **{"runtime_flags.health_timeout_seconds": 0.3, "vram.watch_interval_seconds": 0.05},
    )
    started = time.monotonic()
    code = vast_host.main(
        [
            "wait-http",
            "--host-profile",
            str(profile),
            "--url",
            "http://127.0.0.1:9/health",
        ]
    )
    assert code == 3 and time.monotonic() - started < 20


# --------------------------------------------------------------------------------------
# Listener and process-group readers (fabricated /proc text)
# --------------------------------------------------------------------------------------

TCP_HEADER = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt"
    "   uid  timeout inode\n"
)


def _tcp_row(address_hex: str, port: int, inode: int, state: str = "0A") -> str:
    return (
        f"   0: {address_hex}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 "
        f"00000000  1000        0 {inode} 1 0000000000000000 100 0 0 10 0\n"
    )


def test_listener_report_accepts_loopback_only_and_names_wildcard_binds() -> None:
    tcp4 = TCP_HEADER + _tcp_row("0100007F", 30010, 11) + _tcp_row("0100007F", 30011, 12)
    ok = vast_host.listener_report(tcp4, "", [30010, 30011], {11, 12})
    assert ok["status"] == "ok" and ok["listeners"] == {
        "30010": ["127.0.0.1"],
        "30011": ["127.0.0.1"],
    }
    wildcard = TCP_HEADER + _tcp_row("00000000", 30010, 11)
    bad = vast_host.listener_report(wildcard, "", [30010], {11})
    assert bad["status"] == "failed" and bad["listeners"]["30010"] == ["0.0.0.0"]
    missing = vast_host.listener_report(TCP_HEADER, "", [30010], set())
    assert missing["status"] == "failed" and missing["listeners"]["30010"] == []


def test_listener_report_checks_every_socket_of_the_process_group_not_only_the_http_port() -> None:
    tcp4 = TCP_HEADER + _tcp_row("0100007F", 30010, 11) + _tcp_row("00000000", 41234, 77)
    report = vast_host.listener_report(tcp4, "", [30010], {11, 77})
    assert report["status"] == "failed" and report["group_non_loopback"] == ["0.0.0.0:41234"]
    unrelated = vast_host.listener_report(tcp4, "", [30010], {11})
    assert unrelated["status"] == "ok"
    established = (
        TCP_HEADER + _tcp_row("0100007F", 30010, 11) + _tcp_row("00000000", 41234, 77, "01")
    )
    assert vast_host.listener_report(established, "", [30010], {11, 77})["status"] == "ok"


def test_listener_report_parses_ipv6_and_mapped_addresses() -> None:
    loopback6 = "00000000000000000000000001000000"
    wildcard6 = "00000000000000000000000000000000"
    mapped = "0000000000000000FFFF00000100007F"
    tcp6 = TCP_HEADER + _tcp_row(loopback6, 8091, 1) + _tcp_row(mapped, 8092, 2)
    assert vast_host.listener_report("", tcp6, [8091, 8092], {1, 2})["status"] == "ok"
    open6 = TCP_HEADER + _tcp_row(wildcard6, 8091, 1)
    assert vast_host.listener_report("", open6, [8091], {1})["status"] == "failed"
    assert vast_host.address_is_loopback("127.0.0.2") and vast_host.address_is_loopback("::1")
    assert not vast_host.address_is_loopback("0.0.0.0") and not vast_host.address_is_loopback("::")
    assert not vast_host.address_is_loopback("10.0.0.5")


def test_malformed_proc_net_rows_are_an_error_not_an_empty_pass() -> None:
    bad = TCP_HEADER + "   0: ZZZZ:1F90 00000000:0000 0A 0 0 0 0 0 0 5\n"
    with pytest.raises(VastHostError, match="malformed"):
        vast_host.parse_proc_net_listeners(bad, ipv6=False)
    short = TCP_HEADER + "   0: 0100007F:1F90 00000000:0000\n"
    assert vast_host.parse_proc_net_listeners(short, ipv6=False) == []


def test_process_group_socket_inodes_reads_only_the_named_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proc = tmp_path / "proc"
    links: dict[str, str] = {}
    for pid, pgid, inode in ((100, 100, 11), (101, 100, 12), (200, 200, 99)):
        (proc / str(pid) / "fd").mkdir(parents=True)
        (proc / str(pid) / "stat").write_text(
            f"{pid} (a) b) S 1 {pgid} {pgid} 0 -1 0", encoding="ascii"
        )
        descriptor = proc / str(pid) / "fd" / "3"
        descriptor.write_text("", encoding="ascii")
        links[str(descriptor)] = f"socket:[{inode}]"
    (proc / "self").mkdir()
    monkeypatch.setattr(vast_host.os, "readlink", lambda path: links[str(path)])
    assert vast_host.process_group_socket_inodes(100, proc) == {11, 12}
    assert vast_host.process_group_socket_inodes(300, proc) == set()
    with pytest.raises(VastHostError, match="Linux only"):
        vast_host.process_group_socket_inodes(1, tmp_path / "no-proc")


def test_verify_bind_cli_needs_a_linux_proc() -> None:
    if not Path("/proc/net/tcp").exists():
        assert vast_host.main(["verify-bind", "--port", "30010"]) == 2


# --------------------------------------------------------------------------------------
# Tool discovery, token storage, key redaction, JSON lookups
# --------------------------------------------------------------------------------------


def test_find_tool_dir_searches_path_before_the_profile_directories(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    for directory in (first, second):
        directory.mkdir()
        (directory / "nvcc").write_text("", encoding="utf-8")
    path_env = (
        f"{tmp_path / 'absent'}{vast_host.os.pathsep}{second}{vast_host.os.pathsep}relative/bin"
    )
    found = vast_host.find_tool_dir(
        "nvcc",
        path_env=path_env,
        extra_dirs=[str(first)],
        is_executable=lambda candidate: candidate.is_file(),
    )
    assert found == str(second)
    only_extra = vast_host.find_tool_dir(
        "nvcc",
        path_env="",
        extra_dirs=[str(first)],
        is_executable=lambda candidate: candidate.is_file(),
    )
    assert only_extra == str(first)
    assert vast_host.find_tool_dir("nvcc", path_env="rel", extra_dirs=["rel2"]) is None
    for bad in ("", "a/b", "nv cc", "x" * 65):
        with pytest.raises(VastHostError, match="tool name"):
            vast_host.find_tool_dir(bad, path_env="", extra_dirs=[])


def test_find_tool_cli_reports_exit_three_when_nothing_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    code = vast_host.main(
        ["find-tool", "--host-profile", str(L40S_PROFILE), "--tool", "definitely-not-a-tool"]
    )
    assert code == 3 and "was not found" in capsys.readouterr().err


class _Stdin:
    def __init__(self, data: bytes) -> None:
        self.buffer = io.BytesIO(data)


def test_store_token_writes_a_private_file_and_never_echoes_the_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = b"hf_" + b"A1b2" * 8
    monkeypatch.setattr(sys, "stdin", _Stdin(secret + b"\r\n"))
    assert vast_host.main(["store-token", "--project-root", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert secret.decode() not in captured.out + captured.err
    stored = tmp_path / ".secrets/huggingface.token"
    assert stored.read_bytes() == secret + b"\n"
    if sys.platform != "win32":
        assert stored.stat().st_mode & 0o777 == 0o600
        assert (tmp_path / ".secrets").stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(
    "data",
    [b"", b"   \n", b"two words", b"caf\xc3\xa9", b"x" * 5000, b"tab\tinside", b"nul\x00byte"],
)
def test_store_token_refuses_empty_oversized_or_non_printable_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    monkeypatch.setattr(sys, "stdin", _Stdin(data))
    assert vast_host.main(["store-token", "--project-root", str(tmp_path)]) == 2
    assert not (tmp_path / ".secrets/huggingface.token").exists()


@pytest.mark.parametrize("relative", [".secrets/sub/x", "models/token", "../x", ".secrets", "/abs"])
def test_store_token_only_writes_directly_below_the_secrets_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: str
) -> None:
    monkeypatch.setattr(sys, "stdin", _Stdin(b"token"))
    code = vast_host.main(["store-token", "--project-root", str(tmp_path), "--file", relative])
    assert code == 2 and not (tmp_path / "models").exists()


def test_redact_key_removes_every_occurrence_and_leaves_no_scratch_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets/k").write_text("SECRET-key-123\n", encoding="utf-8")
    log = tmp_path / "runs/server.log"
    log.parent.mkdir()
    log.write_text("a SECRET-key-123 b\nBearer SECRET-key-123\n", encoding="utf-8")
    other = tmp_path / "runs/other.log"
    other.write_text("clean\n", encoding="utf-8")
    code = vast_host.main(
        [
            "redact-key",
            "--project-root",
            str(tmp_path),
            "--key-file",
            ".secrets/k",
            "--target",
            "runs/server.log",
            "--target",
            "runs/other.log",
            "--target",
            "runs/missing.log",
        ]
    )
    assert code == 0 and json.loads(capsys.readouterr().out) == {"redactions": 2}
    assert "SECRET-key-123" not in log.read_text(encoding="utf-8")
    assert other.read_text(encoding="utf-8") == "clean\n"
    assert not list((tmp_path / "runs").glob("*.redact"))
    (tmp_path / ".secrets/empty").write_text("\n", encoding="utf-8")
    assert (
        vast_host.main(
            [
                "redact-key",
                "--project-root",
                str(tmp_path),
                "--key-file",
                ".secrets/empty",
                "--target",
                "runs/server.log",
            ]
        )
        == 2
    )
    assert (
        vast_host.main(
            [
                "redact-key",
                "--project-root",
                str(tmp_path),
                "--key-file",
                ".secrets/k",
                "--target",
                "../escape",
            ]
        )
        == 2
    )


@settings(max_examples=60, deadline=None)
@given(
    key=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=4, max_size=20
    ),
    pieces=st.lists(st.text(alphabet="abc \n", max_size=6), min_size=0, max_size=6),
)
def test_property_redaction_leaves_no_copy_of_the_key(key: str, pieces: list[str]) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(
        dir=ROOT / ".tmp" if (ROOT / ".tmp").is_dir() else None
    ) as name:
        target = Path(name) / "log.txt"
        target.write_text(key.join(pieces) + key, encoding="utf-8")
        assert vast_host.redact_key_in_file(key, target) >= 1
        assert key not in target.read_text(encoding="utf-8")


def test_json_get_reads_nested_keys_and_refuses_everything_else(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = tmp_path / "d.json"
    doc.write_text(json.dumps({"a": {"b": 5, "c": None, "d": [1]}, "s": "text"}), encoding="utf-8")
    base = ["json-get", "--project-root", str(tmp_path), "--file", "d.json"]
    expected = (("a.b", "5"), ("s", "text"), ("a.c", "null"), ("a.d", "[1]"))
    for key, text in expected:
        assert vast_host.main([*base, key]) == 0
        assert capsys.readouterr().out.strip() == text
    for key in ("a.missing", "s.x", "nope"):
        assert vast_host.main([*base, key]) == 2
    doc.write_text("[" * 100 + "]" * 100, encoding="utf-8")
    assert vast_host.main([*base, "a"]) == 2
    doc.write_text("{broken", encoding="utf-8")
    assert vast_host.main([*base, "a"]) == 2
    assert vast_host.main(["json-get", "--project-root", str(tmp_path), "--file", "../x", "a"]) == 2


# --------------------------------------------------------------------------------------
# Step lookups used by the bootstrap driver
# --------------------------------------------------------------------------------------


def _ids(capsys: pytest.CaptureFixture[str], *extra: str) -> list[str]:
    assert vast_host.main(["steps", "--host-profile", str(L40S_PROFILE), "--ids", *extra]) == 0
    return capsys.readouterr().out.split()


def test_steps_ids_filter_by_phase_group_and_blocking(capsys: pytest.CaptureFixture[str]) -> None:
    fetch = _ids(capsys, "--phase", "bootstrap", "--group", "fetch")
    blocking = _ids(capsys, "--phase", "bootstrap", "--blocking", "yes")
    soft = _ids(capsys, "--phase", "bootstrap", "--blocking", "no")
    everything = _ids(capsys, "--phase", "bootstrap")
    assert sorted(blocking + soft) == sorted(everything) and not set(blocking) & set(soft)
    assert (
        set(fetch) <= set(everything) and "artifacts-vlm" in fetch and "artifacts-vlm" in blocking
    )
    assert "artifacts-sam3" in soft and "preflight" in blocking and "verify" in blocking


# --------------------------------------------------------------------------------------
# Optional model variants (decision 223: Qwen-Image-2.1 Turbo GGUF stays an unpinned option)
# --------------------------------------------------------------------------------------

PIN = {
    "manifest": "configs/artifacts/qwen-image-2.1-turbo-q4-k.json",
    "revision": "3d7159866601d29fb3596b1e233cafdd71c9e55e",
    "sha256": "f8d5611b495848b632f8ae14dc7da6525fe2796eb80998f8dee5e04d0a2f69eb",
}


def _variant_raw(**changes: Any) -> dict[str, Any]:
    raw = _raw()
    raw["optional_variants"]["qwen_image_turbo"].update(changes)
    return raw


@pytest.mark.parametrize("name", ["l40s-host.json", "rtx5090-host.json"])
def test_turbo_variant_is_recorded_but_unpinned_disabled_and_unsupported(name: str) -> None:
    profile = load_host_profile(ROOT / "configs/vast" / name)
    variant = profile.optional_variants["qwen_image_turbo"]
    assert variant["enabled"] is False
    assert (variant["manifest"], variant["revision"], variant["sha256"]) == (None, None, None)
    assert variant["filename"] == "qwen-image-2.1-turbo-Q4_K.gguf"
    assert variant["size_bytes"] == 4_050_916_384 and variant["steps"] == 8
    assert variant["sigmas"][0] == 1.0 and variant["sigmas"][-1] == 0.0
    assert len(variant["sigmas"]) == variant["steps"] + 1 and variant["cfg_scale"] == 1.0
    assert set(variant["runtime_support"].values()) <= {"unverified", "unsupported"}
    assert (
        variant["runtime_support"]["sglang"]
        == variant["runtime_support"]["vllm_omni"]
        == "unsupported"
    )


def test_a_profile_without_optional_variants_still_loads() -> None:
    raw = _raw()
    del raw["optional_variants"]
    assert parse_host_profile(raw).optional_variants == {}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"enabled": True}, "complete pin"),
        ({"enabled": True, **PIN}, "supported runtime"),
        ({"manifest": PIN["manifest"]}, "revision"),
        ({**PIN, "revision": "abc"}, "revision"),
        ({**PIN, "sha256": "zz" * 32}, "sha256"),
        ({**PIN, "manifest": "../escape.json"}, "relative"),
        ({"sigmas": [1.0, 0.5, 0.0]}, "steps \\+ 1"),
        ({"sigmas": [1.0, 0.9, 0.9, 0.5, 0.4, 0.3, 0.2, 0.1, 0.0]}, "strictly"),
        ({"sigmas": [1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.1]}, "strictly"),
        ({"sigmas": [1.5, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.0]}, "strictly"),
        ({"steps": 0}, "steps"),
        ({"cfg_scale": 0}, "cfg_scale"),
        ({"filename": "model.safetensors"}, "filename"),
        ({"repository": "no-slash"}, "repository"),
        ({"size_bytes": -1}, "size_bytes"),
        ({"enabled": "no"}, "boolean"),
        ({"surprise": 1}, "unknown"),
    ],
)
def test_optional_variant_refuses_incomplete_or_inconsistent_records(
    changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(VastHostError, match=message):
        parse_host_profile(_variant_raw(**changes))


def test_optional_variant_runtime_verdicts_are_closed_and_enabling_needs_a_supported_runtime() -> (
    None
):
    support = {"weellm": "supported", "sglang": "unsupported", "vllm_omni": "unsupported"}
    enabled = parse_host_profile(_variant_raw(enabled=True, runtime_support=support, **PIN))
    assert enabled.optional_variants["qwen_image_turbo"]["enabled"] is True
    for bad in (
        {**support, "weellm": "maybe"},
        {**support, "extra": "supported"},
        {"weellm": "supported"},
    ):
        with pytest.raises(VastHostError):
            parse_host_profile(_variant_raw(runtime_support=bad))
    raw = _raw()
    raw["optional_variants"] = []
    with pytest.raises(VastHostError, match="object"):
        parse_host_profile(raw)
    raw["optional_variants"] = {"Bad-Name": _raw()["optional_variants"]["qwen_image_turbo"]}
    with pytest.raises(VastHostError):
        parse_host_profile(raw)


def test_the_two_host_profiles_still_differ_only_in_the_gpu_with_the_variant_present() -> None:
    left = json.loads((ROOT / "configs/vast/l40s-host.json").read_text(encoding="utf-8"))
    right = json.loads((ROOT / "configs/vast/rtx5090-host.json").read_text(encoding="utf-8"))
    assert left["optional_variants"] == right["optional_variants"]


# --------------------------------------------------------------------------------------
# Every plan placeholder resolves (a placeholder pattern that misses digits left tokens
# such as {reference_image_0} and {sam3_fixture_dir} unreplaced in the first attempt)
# --------------------------------------------------------------------------------------


def _context_for(profile_name: str, tmp_path: Path) -> tuple[HostProfile, dict[str, str]]:
    import argparse

    profile = load_host_profile(ROOT / "configs/vast" / profile_name)
    run_dir = tmp_path / "runs/vast/test"
    run_dir.mkdir(parents=True)
    args = argparse.Namespace(
        python=None,
        config="configs/dev.yaml",
        embedding_config="configs/evaluation/vast-embedding.local.yaml",
        host_profile=f"configs/vast/{profile_name}",
    )
    return profile, vast_host._plan_context(profile, tmp_path, run_dir, args)


@pytest.mark.parametrize("name", ["l40s-host.json", "rtx5090-host.json"])
def test_every_step_token_resolves_with_the_plan_context(name: str, tmp_path: Path) -> None:
    profile, context = _context_for(name, tmp_path)
    assert profile.steps
    for step in profile.steps:
        resolved = vast_host.format_command(
            [*step.command, *step.requires_files, *step.requires_credentials], context
        )
        assert all("{" not in token and "}" not in token for token in resolved), step.step_id


@pytest.mark.parametrize("name", ["l40s-host.json", "rtx5090-host.json"])
def test_profile_placeholder_names_all_match_the_pattern_and_the_context(
    name: str, tmp_path: Path
) -> None:
    """Class check: any `{token}` spelling in a step must be recognised and be known."""

    profile, context = _context_for(name, tmp_path)
    pattern = vast_host._PLACEHOLDER_PATTERN
    for step in profile.steps:
        for token in [*step.command, *step.requires_files, *step.requires_credentials]:
            for brace in re.findall(r"\{[^{}]*\}", token):
                assert pattern.fullmatch(brace), (step.step_id, brace)
                assert brace[1:-1] in context, (step.step_id, brace)


@pytest.mark.parametrize("name", ["l40s-host.json", "rtx5090-host.json"])
def test_the_embedding_plan_steps_take_the_rendered_embedding_service_profile(
    name: str, tmp_path: Path
) -> None:
    """Only the embedding steps read the standalone `embedding` section; others keep `{config}`."""

    profile, context = _context_for(name, tmp_path)
    embedding_steps = {"plan-embedding-verify", "plan-embedding-smoke"}
    # Batch C: each flow run reads its own operator-supplied flow profile (the derived profile
    # keeps the generation pipeline off), named by a profile prompt, never by `{config}`.
    flow_profiles = {
        "flow-generation": "flow_generation_config",
        "flow-edit": "flow_edit_config",
        "flow-generate-edit": "flow_generate_edit_config",
        "flow-followups": "flow_followups_config",
        "flow-edit-qwen": "flow_edit_qwen_config",
        "flow-edit-sdxl": "flow_edit_sdxl_config",
    }
    seen = set()
    for step in profile.steps:
        tokens = vast_host.format_command(step.command, context)
        if "--config" not in tokens:
            continue
        value = tokens[tokens.index("--config") + 1]
        if step.step_id in flow_profiles:
            assert value == profile.prompts[flow_profiles[step.step_id]] != context["config"]
        elif step.step_id.startswith(("set-340", "set-extra", "set-count-verify", "arm-")):
            # Rendered by vast_flow_profile from configs/vast/flow-profiles.json (Batch F).
            pattern = r"configs/evaluation/vast-(flow|arm)-[a-z0-9-]+\.local\.yaml"
            assert re.fullmatch(pattern, value), value
        elif step.step_id in embedding_steps:
            seen.add(step.step_id)
            assert value == context["embedding_config"] != context["config"]
        elif "embedding" in step.step_id:
            raise AssertionError(step.step_id)
        else:
            assert value == context["config"], step.step_id
    assert seen == embedding_steps


@pytest.mark.parametrize("key", ["embedding_dtype", "embedding_gpu_id", "embedding_port"])
def test_a_missing_host_embedding_value_is_refused_not_defaulted(key: str) -> None:
    raw = _raw()
    del raw["derived_profile"][key]
    with pytest.raises(VastHostError, match=key):
        parse_host_profile(raw)
    for shipped in ("l40s-host.json", "rtx5090-host.json"):
        text = (ROOT / "configs/vast" / shipped).read_text(encoding="utf-8")
        assert key in json.loads(text)["derived_profile"], shipped


@pytest.mark.parametrize(
    "spelling", ["{reference_image_0}", "{sam3_fixture_dir}", "{a1}", "{b_2_c}"]
)
def test_placeholders_with_digits_are_replaced(spelling: str) -> None:
    name = spelling[1:-1]
    assert vast_host.format_command([f"x/{spelling}/y"], {name: "V"}) == ["x/V/y"]


@pytest.mark.parametrize("bad", ["{Upper}", "{1leading}", "{has-dash}", "{}"])
def test_non_placeholder_braces_are_left_untouched(bad: str) -> None:
    assert vast_host.format_command([bad], {}) == [bad]


def test_an_unknown_placeholder_is_an_error() -> None:
    with pytest.raises(VastHostError, match="unknown command placeholder missing_name"):
        vast_host.format_command(["{missing_name}"], {})


# --------------------------------------------------------------------------------------
# Process-group teardown: SIGKILL reaches the whole group, not only the leader (review F3)
# --------------------------------------------------------------------------------------

needs_posix_groups = pytest.mark.skipif(
    sys.platform != "linux", reason="process groups and SIGKILL semantics need Linux"
)
_KILL = getattr(vast_host.signal, "SIGKILL", vast_host.signal.SIGTERM)


def _stop(alive_states: list[bool]) -> tuple[str, list[int], list[float]]:
    signals: list[int] = []
    sleeps: list[float] = []
    states = iter(alive_states)
    last = alive_states[-1]

    def alive(pid: int) -> bool:
        return next(states, last)

    result = vast_host.stop_group_by_pid(
        4321,
        grace_seconds=1.0,
        alive=alive,
        sleep=sleeps.append,
        killpg=lambda pid, sig: signals.append(sig),
        poll_seconds=0.2,
    )
    return result, signals, sleeps


def test_stop_group_by_pid_kills_a_group_member_that_outlives_its_leader() -> None:
    # The group stays non-empty after SIGTERM for the whole grace period: SIGKILL follows.
    result, signals, sleeps = _stop([True] * 100)
    assert result == "killed"
    assert signals == [vast_host.signal.SIGTERM, _KILL]
    assert sum(sleeps) >= 1.0


def test_stop_group_by_pid_does_not_kill_a_group_that_emptied_after_sigterm() -> None:
    result, signals, _ = _stop([True, True, False])
    assert result == "terminated" and signals == [vast_host.signal.SIGTERM]


def test_stop_group_by_pid_leaves_a_gone_group_alone() -> None:
    result, signals, sleeps = _stop([False])
    assert result == "gone" and signals == [] and sleeps == []
    assert (
        vast_host.stop_group_by_pid(
            1, grace_seconds=1.0, alive=lambda pid: True, killpg=None, poll_seconds=0.2
        )
        == "unsupported"
    )


_STUBBORN_MEMBER = (
    "(trap '' TERM; echo $BASHPID > {pidfile}; exec sleep 120) & "
    "while [ ! -s {pidfile} ]; do sleep 0.05; done; echo ready; "
    "trap 'exit 0' TERM; while :; do sleep 0.1; done"
)


def _spawn_group_with_stubborn_member(tmp_path: Path) -> tuple[Any, int]:
    """A group whose leader exits on SIGTERM and whose member ignores it (labelled double)."""

    import subprocess

    pidfile = tmp_path / "member.pid"
    process = subprocess.Popen(
        ["bash", "-c", _STUBBORN_MEMBER.format(pidfile=pidfile.as_posix())],
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    assert process.stdout is not None
    try:
        ready = bounded_readline(process.stdout, what="the stubborn group's ready line")
    except BaseException:
        # The helper starts the group, so a failed start ends the whole group here.
        import os
        import signal

        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=10)
        raise
    assert ready.strip() == b"ready"
    return process, int(pidfile.read_text(encoding="ascii"))


def _member_gone(member: int, *, deadline_seconds: float = 5.0) -> bool:
    """Poll briefly: a SIGKILLed process stays visible until its parent or init reaps it."""

    deadline = time.monotonic() + deadline_seconds
    while vast_host._pid_alive(member):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _cleanup_stubborn_group(process: Any, member: int) -> None:
    try:
        if vast_host._pid_alive(member):
            with suppress(ProcessLookupError):
                vast_host.os.kill(member, _KILL)
    finally:
        try:
            process.wait(timeout=10)
        finally:
            if process.stdout is not None:
                process.stdout.close()


def test_stubborn_group_cleanup_reaps_the_leader_when_the_member_disappears(monkeypatch) -> None:
    process = Mock()
    kill = Mock(side_effect=ProcessLookupError)
    monkeypatch.setattr(vast_host, "_pid_alive", lambda _: True)
    monkeypatch.setattr(vast_host.os, "kill", kill)
    _cleanup_stubborn_group(process, 123)
    kill.assert_called_once_with(123, _KILL)
    process.wait.assert_called_once_with(timeout=10)
    process.stdout.close.assert_called_once_with()


def test_stubborn_group_cleanup_propagates_other_signal_errors(monkeypatch) -> None:
    process = Mock()
    monkeypatch.setattr(vast_host, "_pid_alive", lambda _: True)
    monkeypatch.setattr(vast_host.os, "kill", Mock(side_effect=PermissionError))
    with pytest.raises(PermissionError):
        _cleanup_stubborn_group(process, 123)
    process.wait.assert_called_once_with(timeout=10)
    process.stdout.close.assert_called_once_with()


@needs_posix_groups
def test_terminate_process_group_kills_a_term_ignoring_member_after_the_leader_exits(
    tmp_path: Path,
) -> None:
    process, member = _spawn_group_with_stubborn_member(tmp_path)
    try:
        started = time.monotonic()
        vast_host.terminate_process_group(process, grace_seconds=1.5, poll_seconds=0.2)
        assert time.monotonic() - started < 20
        assert process.poll() is not None
        assert _member_gone(member), "the SIGTERM-ignoring member survived"
    finally:
        _cleanup_stubborn_group(process, member)


@needs_posix_groups
def test_stop_group_by_pid_kills_a_term_ignoring_member_after_the_leader_exits(
    tmp_path: Path,
) -> None:
    process, member = _spawn_group_with_stubborn_member(tmp_path)
    try:
        result = vast_host.stop_group_by_pid(
            process.pid,
            grace_seconds=1.5,
            alive=lambda pid: (process.poll(), vast_host._group_exists(pid))[1],
            poll_seconds=0.2,
        )
        assert result == "killed"
        assert _member_gone(member), "the SIGTERM-ignoring member survived"
    finally:
        _cleanup_stubborn_group(process, member)


def test_the_default_group_probes_are_group_wide() -> None:
    """Review F3: the injected-callable tests above must not hide a leader-only default."""

    import inspect

    default = inspect.signature(vast_host.stop_group_by_pid).parameters["alive"].default
    assert default is vast_host._group_exists
    source = inspect.getsource(vast_host.terminate_process_group)
    assert "_group_exists(process.pid)" in source and "SIGKILL" in source


@pytest.mark.parametrize(
    ("probe", "stat", "expected"),
    [
        ([None], "123 (worker with ) in name) R 1", "running"),
        ([None], "123 (worker with ) in name) Z 1", "exited"),
        ([ProcessLookupError()], "", "exited"),
        ([None, ProcessLookupError()], None, "exited"),
        ([None, None], None, None),
        ([PermissionError()], "", None),
        ([None], "99 (another worker) Z 1", None),
    ],
)
def test_holder_state_reports_only_a_confirmed_linux_process_state(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    probe: list[BaseException | None],
    stat: str | None,
    expected: str | None,
) -> None:
    monkeypatch.setattr(vast_host, "sys", SimpleNamespace(platform="linux", stderr=sys.stderr))
    kill = Mock(side_effect=probe)
    monkeypatch.setattr(vast_host, "os", SimpleNamespace(kill=kill))
    path = Mock()
    path.read_text = Mock(
        return_value=stat, side_effect=FileNotFoundError() if stat is None else None
    )
    path_factory = Mock(return_value=path)
    monkeypatch.setattr(vast_host, "Path", path_factory)

    result = vast_host.main(["holder-state", "--pid", "123"])
    captured = capsys.readouterr()
    assert kill.call_args.args == (123, 0)
    if probe[0] is None:
        path_factory.assert_called_once_with("/proc/123/stat")
    if expected is None:
        assert result == 2 and not captured.out
    else:
        assert result == 0 and captured.out == f"123 {expected}\n"


@pytest.mark.parametrize(("platform", "pid"), [("win32", "123"), ("linux", "0"), ("linux", "-1")])
def test_holder_state_rejects_non_linux_or_non_positive_pid_before_probing(
    monkeypatch: pytest.MonkeyPatch, platform: str, pid: str
) -> None:
    monkeypatch.setattr(vast_host, "sys", SimpleNamespace(platform=platform, stderr=sys.stderr))
    kill = Mock()
    monkeypatch.setattr(vast_host, "os", SimpleNamespace(kill=kill))
    assert vast_host.main(["holder-state", "--pid", pid]) == 2
    kill.assert_not_called()
