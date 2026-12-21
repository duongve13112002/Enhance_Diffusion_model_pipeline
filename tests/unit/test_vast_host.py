"""CPU tests of the Vast.ai host kit helpers (``image_correction.vast_host``).

Evidence class: ``unit`` / ``contract``. The nvidia-smi rows below are FORMAT SAMPLES shaped
like the documented CSV output of ``nvidia-smi --query-gpu=... --format=csv,noheader,nounits``;
they are not recordings from a live host. Process, HTTP and GPU interactions use labelled
doubles or loopback stdlib servers; nothing here proves GPU behaviour.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import http.server
import json
import shutil
import struct
import sys
import threading
import zlib
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any, ClassVar

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction
from image_correction import vast_host
from image_correction.config import RuntimeSettings, load_profile_yaml, load_runtime_settings
from image_correction.model_artifacts import (
    APPROVED_QWEN_MODEL_ID,
    APPROVED_VLM_GGUF_IDENTITIES,
    ArtifactManifestError,
    approved_qwen_manifest,
    approved_vlm_gguf_identity,
)
from image_correction.vast_host import (
    MIB,
    HostProfile,
    Probes,
    VastHostError,
    driver_at_least,
    effective_cap_bytes,
    estimate_vlm_vram,
    format_command,
    load_host_profile,
    parse_host_profile,
    parse_nvidia_smi_csv,
    plan_residency,
    probe_images,
    render_vast_embedding_profile,
    render_vast_profile,
    resolve_in_root,
    run_plan,
    run_preflight,
    runtime_memory_settings,
    schedule_table,
    select_steps,
)
from image_correction.vlm_selection import (
    UnsupportedVlmSetupError,
    VlmProviderDescriptor,
)
from tests.support.tracked_configs import copy_tracked_tree

ROOT = Path(__file__).resolve().parents[2]
_ORIGIN = Path(image_correction.__file__).resolve()
assert _ORIGIN.is_relative_to(ROOT / "src"), "tests must import the worktree package"

L40S_PROFILE = ROOT / "configs/vast/l40s-host.json"
RTX5090_PROFILE = ROOT / "configs/vast/rtx5090-host.json"
EMBEDDING_EXAMPLE = ROOT / "configs/services/embedding.example.yaml"

# Format samples (not live recordings): index, name, memory.total, memory.used, driver, cc.
L40S_ROW = "0, NVIDIA L40S, 46068, 1, 580.95.05, 8.9"
RTX5090_ROW = "0, NVIDIA GeForce RTX 5090, 32607, 2, 580.95.05, 12.0"

QWEN38_WEIGHTS = 9_828_981_664
QWEN38_PROJECTOR = 927_607_488


def _profile(path: Path = L40S_PROFILE) -> HostProfile:
    return load_host_profile(path)


def _raw(path: Path = L40S_PROFILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _good_probes(**overrides: Any) -> Probes:
    values: dict[str, Any] = {
        "runner": lambda argv: (0, ""),
        "which": lambda tool: f"/usr/bin/{tool}",
        "disk_free_bytes": lambda path: 10**12,
        "mem_total_bytes": lambda: 128 * 10**9,
        "platform": "linux",
        "python_version": (3, 12),
    }
    values.update(overrides)
    return Probes(**values)


# --------------------------------------------------------------------------------------
# nvidia-smi parsing
# --------------------------------------------------------------------------------------


def test_nvidia_smi_format_samples_parse_into_typed_rows() -> None:
    (gpu,) = parse_nvidia_smi_csv(L40S_ROW + "\n")
    assert (gpu.index, gpu.name, gpu.memory_total_mib, gpu.memory_used_mib) == (
        0,
        "NVIDIA L40S",
        46068,
        1,
    )
    assert (gpu.driver_version, gpu.compute_capability) == ("580.95.05", "8.9")
    (blackwell,) = parse_nvidia_smi_csv(RTX5090_ROW)
    assert blackwell.compute_capability == "12.0"
    two = parse_nvidia_smi_csv(L40S_ROW + "\n" + L40S_ROW.replace("0,", "1,", 1) + "\n\n")
    assert [item.index for item in two] == [0, 1]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n\n",
        "index, name, memory.total, memory.used, driver_version, compute_cap",
        "0, NVIDIA L40S, [N/A], 1, 580.95.05, 8.9",
        "0, NVIDIA L40S, 46068, 1, 580.95.05",
        "0, NVIDIA L40S, 46068, 1, 580.95.05, 8.9, extra",
        "0, , 46068, 1, 580.95.05, 8.9",
        "0, NVIDIA L40S, 46068, 1, not-a-driver, 8.9",
        "0, NVIDIA L40S, 46068, 1, 580.95.05, eight",
        "0, NVIDIA L40S, -5, 1, 580.95.05, 8.9",
        "1, NVIDIA L40S, 46068, 1, 580.95.05, 8.9",
        "0, NVIDIA L40S, 46068, 1, 580.95.05, 8.9\n2, NVIDIA L40S, 46068, 1, 580.95.05, 8.9",
    ],
)
def test_nvidia_smi_partial_or_malformed_output_is_refused(text: str) -> None:
    with pytest.raises(VastHostError):
        parse_nvidia_smi_csv(text)


@settings(max_examples=60, deadline=None)
@given(
    total=st.integers(min_value=1, max_value=10**6),
    used=st.integers(min_value=0, max_value=10**6),
    major=st.integers(min_value=100, max_value=999),
    minor=st.integers(min_value=0, max_value=99),
    cc_major=st.integers(min_value=5, max_value=13),
    cc_minor=st.integers(min_value=0, max_value=9),
    count=st.integers(min_value=1, max_value=8),
)
def test_property_nvidia_smi_roundtrip_preserves_every_field(
    total: int, used: int, major: int, minor: int, cc_major: int, cc_minor: int, count: int
) -> None:
    lines = [
        f"{index}, GPU {index}, {total}, {used}, {major}.{minor}, {cc_major}.{cc_minor}"
        for index in range(count)
    ]
    rows = parse_nvidia_smi_csv("\n".join(lines))
    assert [(r.index, r.memory_total_mib, r.memory_used_mib) for r in rows] == [
        (index, total, used) for index in range(count)
    ]
    assert {r.driver_version for r in rows} == {f"{major}.{minor}"}


@pytest.mark.parametrize(
    ("driver", "minimum", "expected"),
    [
        ("580", "580", True),
        ("580.95.05", "580", True),
        ("580.0", "580", True),
        ("575.51.03", "580", False),
        ("580", "580.1", False),
        ("1000.1", "580", True),
        ("99.9", "580", False),
    ],
)
def test_driver_comparison_is_componentwise_not_lexical(
    driver: str, minimum: str, expected: bool
) -> None:
    assert driver_at_least(driver, minimum) is expected


@pytest.mark.parametrize("bad", ["", "abc", "580.", ".5", "5.8.0.1", "-1"])
def test_driver_comparison_refuses_non_numeric_versions(bad: str) -> None:
    with pytest.raises(VastHostError):
        driver_at_least(bad, "580")


# --------------------------------------------------------------------------------------
# Path containment
# --------------------------------------------------------------------------------------


def test_resolve_in_root_accepts_nested_relative_paths(tmp_path: Path) -> None:
    resolved = resolve_in_root(tmp_path, "models/qwen38-27b/file.gguf")
    assert resolved.is_relative_to(tmp_path.resolve())
    assert resolve_in_root(tmp_path, "models\\x") == (tmp_path.resolve() / "models" / "x")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "/etc/passwd",
        "../outside",
        "models/../../outside",
        "..\\outside",
        "C:/Windows",
        "c:relative",
        "a\x00b",
    ],
)
def test_resolve_in_root_refuses_absolute_parent_drive_and_nul_paths(
    tmp_path: Path, bad: str
) -> None:
    with pytest.raises(VastHostError):
        resolve_in_root(tmp_path, bad)


def test_resolve_in_root_refuses_a_link_that_escapes_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable on this host")
    with pytest.raises(VastHostError):
        resolve_in_root(root, "link/file.txt")


@settings(
    max_examples=80,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(parts=st.lists(st.text(alphabet="ab._-/\\", min_size=1, max_size=6), max_size=5))
def test_property_resolved_paths_never_leave_the_root(tmp_path: Path, parts: list[str]) -> None:
    candidate = "/".join(parts)
    try:
        resolved = resolve_in_root(tmp_path, candidate)
    except VastHostError:
        return
    assert resolved == tmp_path.resolve() or resolved.is_relative_to(tmp_path.resolve())


# --------------------------------------------------------------------------------------
# Host profile
# --------------------------------------------------------------------------------------


def test_tracked_host_profiles_keep_the_same_settings_outside_the_l40s_flow_plan() -> None:
    l40s, b5090 = _profile(), _profile(RTX5090_PROFILE)
    assert (l40s.host_id, l40s.gpu.compute_capability, l40s.gpu.cuda_architecture) == (
        "vast-l40s",
        "8.9",
        "89",
    )
    assert (b5090.host_id, b5090.gpu.compute_capability, b5090.gpu.cuda_architecture) == (
        "vast-rtx5090",
        "12.0",
        "120",
    )
    left, right = _raw(), _raw(RTX5090_PROFILE)
    for raw in (left, right):
        raw.pop("host_id")
        raw.pop("notes")
        raw["gpu"].pop("name_contains")
        raw["gpu"].pop("compute_capability")
        raw["gpu"].pop("cuda_architecture")
        raw["gpu"].pop("physical_vram_mib")
        raw["session"].pop("deadline_minutes")
    expected_cuts = [
        "plan-qwen-live" if step == "compare-qwen-image-edit" else step
        for step in right["session"].pop("cut_order")
        if step not in {"plan-flux-service", "arm-qwen-image-10", "plan-qwen-service"}
    ]
    assert left["session"].pop("cut_order") == expected_cuts
    left_steps = left.pop("steps")
    right_steps = right.pop("steps")
    assert left == right
    common_l40s_steps = [
        step
        for step in left_steps
        if not step["id"].startswith("flow-profiles-") and step["id"] != "plan-qwen-http"
    ]
    moved = {"plan-qwen-live", "plan-qwen-service", "requal-qwen-images-edit"}
    assert [step["id"] for step in common_l40s_steps if step["id"] not in moved] == [
        step["id"] for step in right_steps if step["id"] not in moved
    ]
    by_id = {step["id"]: step for step in right_steps}
    assert {step["id"] for step in common_l40s_steps} == set(by_id)
    for l40s_step in common_l40s_steps:
        step_id = l40s_step["id"]
        rtx_step = by_id[step_id]
        if step_id == "flow-profiles":
            for key in ("title", "command", "requires_files", "depends_on", "fallback"):
                l40s_step.pop(key)
                rtx_step.pop(key)
        elif step_id in {"requal-flux-images-edit", "requal-qwen-images-edit"}:
            assert "scripts/vast/qualify_images_edit.py" in l40s_step.pop("command")
            assert "image_correction.images_edit_qualification" in rtx_step.pop("command")
            l40s_step.pop("depends_on")
            rtx_step.pop("depends_on")
            if step_id == "requal-qwen-images-edit":
                l40s_step.pop("requires_files")
                rtx_step.pop("requires_files")
        elif step_id in {
            "comparison-specs",
            "flow-edit",
            "flow-generate-edit",
            "flow-followups",
            "arm-qwen-image-10",
            "arm-sdxl-10",
            "set-count-verify",
            "arm-flux-ref-1",
            "arm-flux-ref-2",
            "arm-flux-ref-3",
            "arm-flux-ref-4",
        }:
            l40s_step.pop("depends_on")
            rtx_step.pop("depends_on")
        assert l40s_step == rtx_step, step_id
    assert l40s.vram.budget_bytes == b5090.vram.budget_bytes == 45_000_000_000
    # Decision 505: the one L40S round is 480 min all-in (456 min of estimates, 4 min of slack,
    # the last 20 min kept for evidence transfer and teardown); the RTX 5090 file keeps 6 h (221).
    assert (l40s.session.deadline_minutes, b5090.session.deadline_minutes) == (480, 360)
    assert l40s.session.finish_reserve_minutes == b5090.session.finish_reserve_minutes == 20


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda raw: raw.update(schema_version="vast-host-v2"), "schema_version"),
        (lambda raw: raw.update(surprise=1), "unknown"),
        (lambda raw: raw.pop("vram"), "missing"),
        (lambda raw: raw["gpu"].update(cuda_architecture="90"), "cuda_architecture"),
        (lambda raw: raw["vram"].update(budget_bytes=0), "budget_bytes"),
        (lambda raw: raw["vram"].update(budget_bytes=True), "budget_bytes"),
        (lambda raw: raw["vlm"].update(model_id="Not A Model"), "model_id"),
        (lambda raw: raw["vlm"].update(startup_timeout_seconds=0), "startup_timeout"),
        (lambda raw: raw["vlm"].update(startup_timeout_seconds=float("inf")), "startup_timeout"),
        (lambda raw: raw["vlm"].update(kv_bytes_per_element=9), "kv_bytes_per_element"),
        (lambda raw: raw["session"].pop("deadline_minutes"), "missing"),
        (lambda raw: raw["session"].update(deadline_minutes=0), "deadline_minutes"),
        (lambda raw: raw["session"].update(deadline_minutes=True), "deadline_minutes"),
        (lambda raw: raw["runtime_flags"].update(sglang_port=80), "sglang_port"),
        (lambda raw: raw["runtime_flags"].update(sglang_performance_mode="turbo"), "documented"),
        (lambda raw: raw["runtime_flags"].update(vllm_pass_memory_utilization="yes"), "boolean"),
        (lambda raw: raw["inputs"].update(fox_image="/abs/fox.png"), "relative"),
        (lambda raw: raw["inputs"].update(fox_image="../fox.png"), "relative"),
        (lambda raw: raw["steps"][1].update(id=raw["steps"][0]["id"]), "unique"),
        (lambda raw: raw["steps"][0].update(depends_on=["verify"]), "earlier step"),
        (lambda raw: raw["steps"][0].update(timeout_minutes=0.5), "timeout"),
        (lambda raw: raw["steps"][0].update(phase="deploy"), "phase"),
        (lambda raw: raw["steps"][0].update(command=[]), "command"),
        (lambda raw: raw["steps"][0].update(gpu="no"), "boolean"),
        (
            lambda raw: raw["residency"]["services"][0].update(manifests=[], weights_bytes=0),
            "needs",
        ),
        (
            lambda raw: raw["residency"]["services"].append(
                copy.deepcopy(raw["residency"]["services"][0])
            ),
            "unique",
        ),
    ],
)
def test_host_profile_refuses_every_invalid_field(mutate: Any, message: str) -> None:
    raw = _raw()
    mutate(raw)
    with pytest.raises(VastHostError, match=message):
        parse_host_profile(raw)


def test_host_profile_non_json_input_is_refused(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(VastHostError):
        load_host_profile(broken)
    with pytest.raises(VastHostError):
        load_host_profile(tmp_path / "missing.json")
    with pytest.raises(VastHostError):
        parse_host_profile([])


def test_host_profile_override_changes_the_derived_numbers() -> None:
    raw = _raw()
    raw["vram"]["budget_bytes"] = 30_000_000_000
    raw["vlm"]["context_size"] = 57344
    raw["vlm"]["parallel_slots"] = 4
    profile = parse_host_profile(raw)
    base = estimate_vlm_vram(_profile().vlm, QWEN38_WEIGHTS, QWEN38_PROJECTOR)
    changed = estimate_vlm_vram(profile.vlm, QWEN38_WEIGHTS, QWEN38_PROJECTOR)
    assert changed["kv_cache"] == 2 * base["kv_cache"]
    assert changed["recurrent_state"] == 2 * base["recurrent_state"]
    assert effective_cap_bytes(profile.vram.budget_bytes, 46068, 1024) == 30_000_000_000


def test_host_values_have_no_source_ceiling_the_profile_value_is_the_limit() -> None:
    # Decision 315: values that used to be capped in source (a week of rental, 64 GPUs, a
    # 600 s request timeout, 500 probe steps, ...) are profile choices; the profile deadline
    # stays the enforced rental bound (``DeadlineGuard``).
    raw = _raw()
    raw["session"]["deadline_minutes"] = 20_000
    raw["gpu"]["gpu_count"] = 128
    raw["gpu"]["physical_vram_mib"] = 10**8
    raw["host"]["min_free_disk_gb"] = 10**7
    raw["host"]["min_ram_gb"] = 10**7
    raw["vlm"]["request_timeout_seconds"] = 601
    raw["vlm"]["startup_timeout_seconds"] = 601
    raw["vlm"]["context_size"] = 10**8
    raw["runtime_flags"]["health_timeout_seconds"] = 7201
    raw["runtime_flags"]["probe_inference_steps"] = 501
    raw["llama_build_jobs"] = 257
    profile = parse_host_profile(raw)
    assert profile.session.deadline_minutes == 20_000
    assert profile.gpu.gpu_count == 128
    assert profile.vlm.request_timeout_seconds == 601
    assert profile.runtime_flags.probe_inference_steps == 501
    # The profile deadline is what bounds the rental: a step that no longer fits is refused.
    step = profile.steps[0]
    assert step.minutes > 1
    late = vast_host.DeadlineGuard(0.0, 20_000.0, clock=lambda: 19_999 * 60.0)
    assert late.refusal(step) is not None
    assert vast_host.DeadlineGuard(0.0, 20_000.0, clock=lambda: 0.0).refusal(step) is None


# --------------------------------------------------------------------------------------
# VRAM arithmetic
# --------------------------------------------------------------------------------------


def test_cap_is_the_budget_but_never_above_the_physical_card_minus_headroom() -> None:
    assert effective_cap_bytes(45_000_000_000, 46068, 1024) == 45_000_000_000
    assert effective_cap_bytes(45_000_000_000, 32607, 1024) == (32607 - 1024) * MIB
    assert effective_cap_bytes(10, 32607, 1024) == 10
    with pytest.raises(VastHostError):
        effective_cap_bytes(45_000_000_000, 1024, 1024)
    with pytest.raises(VastHostError):
        effective_cap_bytes(45_000_000_000, 512, 1024)


@settings(max_examples=80, deadline=None)
@given(
    budget=st.integers(min_value=1, max_value=10**12),
    physical=st.integers(min_value=2048, max_value=200_000),
    headroom=st.integers(min_value=0, max_value=2047),
)
def test_property_cap_never_exceeds_budget_or_usable_card(
    budget: int, physical: int, headroom: int
) -> None:
    cap = effective_cap_bytes(budget, physical, headroom)
    assert 0 < cap <= budget
    assert cap <= (physical - headroom) * MIB


def test_vlm_estimate_matches_the_documented_arithmetic() -> None:
    parts = estimate_vlm_vram(_profile().vlm, QWEN38_WEIGHTS, QWEN38_PROJECTOR)
    # KV: 28672 ctx * 16 full-attention layers * 2 (K,V) * 4 heads * 256 dim * 2 bytes (f16).
    assert parts["kv_cache"] == 28672 * 16 * 2 * 4 * 256 * 2 == 1_879_048_192
    # Recurrent state: 2 slots * 48 linear layers * ((4-1) * 10240 conv channels
    # + 48 value heads * 128 * 128) * 4 bytes (f32).
    assert parts["recurrent_state"] == 2 * 48 * ((3 * 10240) + 48 * 128 * 128) * 4
    assert parts["compute_buffers"] == 2048 * MIB
    assert parts["cuda_context"] == 600 * MIB
    assert parts["total"] == 15_726_052_960
    assert parts["total"] == sum(value for key, value in parts.items() if key != "total")


def test_residency_plan_on_the_l40s_and_the_secondary_5090() -> None:
    l40s = plan_residency(
        _profile(),
        ROOT,
        physical_mib=46068,
        weights_bytes=QWEN38_WEIGHTS,
        projector_bytes=QWEN38_PROJECTOR,
    )
    assert l40s["cap_bytes"] == 45_000_000_000 and l40s["cap_source"] == "budget"
    assert l40s["vlm_fits"] is True
    fits = {item["id"]: (item["alone_fits"], item["with_vlm_fits"]) for item in l40s["services"]}
    assert fits == {
        "sam3": (True, True),
        "embedding-qwen3": (True, True),
        "sdxl-editor": (True, True),
        "flux2-klein-managed": (True, True),
        "qwen-image-2-1-managed": (True, True),
        "sglang-qwen-image-2-1": (True, False),
        "vllm-omni-flux2-klein-4b": (True, True),
        "vllm-omni-qwen-image-2-1": (True, False),
    }
    b5090 = plan_residency(
        _profile(RTX5090_PROFILE),
        ROOT,
        physical_mib=32607,
        weights_bytes=QWEN38_WEIGHTS,
        projector_bytes=QWEN38_PROJECTOR,
    )
    assert b5090["cap_bytes"] == (32607 - 1024) * MIB
    assert b5090["cap_source"] == "physical_minus_headroom" and b5090["vlm_fits"] is True
    fits = {item["id"]: (item["alone_fits"], item["with_vlm_fits"]) for item in b5090["services"]}
    assert fits["sglang-qwen-image-2-1"] == (False, False)
    assert fits["vllm-omni-qwen-image-2-1"] == (False, False)
    assert fits["qwen-image-2-1-managed"] == (True, False)
    assert fits["vllm-omni-flux2-klein-4b"] == (True, False)
    assert fits["sam3"] == (True, True)


def test_unreadable_residency_manifest_is_an_error_not_a_zero(tmp_path: Path) -> None:
    with pytest.raises(VastHostError):
        plan_residency(
            _profile(),
            tmp_path,
            physical_mib=46068,
            weights_bytes=QWEN38_WEIGHTS,
            projector_bytes=QWEN38_PROJECTOR,
        )


def test_per_runtime_memory_fraction_follows_the_effective_cap() -> None:
    l40s = runtime_memory_settings(_profile(), 46068)
    assert l40s["vllm_gpu_memory_utilization"] == 0.93
    assert abs(l40s["cap_fraction"] - 45e9 / (46068 * MIB)) < 1e-12
    b5090 = runtime_memory_settings(_profile(RTX5090_PROFILE), 32607)
    assert b5090["vllm_gpu_memory_utilization"] == 0.96
    # The fraction is rounded down, so the runtime never asks for more than the cap.
    assert l40s["vllm_gpu_memory_utilization"] <= l40s["cap_fraction"]
    assert b5090["vllm_gpu_memory_utilization"] <= b5090["cap_fraction"]


# --------------------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------------------


def _statuses(results: Sequence[vast_host.CheckResult]) -> dict[str, str]:
    return {item.name: item.status for item in results}


def test_preflight_passes_on_a_matching_idle_l40s() -> None:
    gpus = parse_nvidia_smi_csv(L40S_ROW)
    results = run_preflight(_profile(), ROOT, _good_probes(), gpus=gpus)
    statuses = _statuses(results)
    assert vast_host.preflight_ok(results), results
    assert statuses["vlm_vram_fit"] == "pass" and statuses["vram_cap"] == "pass"
    assert statuses["driver"] == "pass" and statuses["gpu_idle"] == "pass"


@pytest.mark.parametrize(
    ("row", "probes", "failing"),
    [
        (RTX5090_ROW, {}, ["gpu_name", "compute_capability", "physical_vram"]),
        ("0, NVIDIA L40S, 46068, 1, 575.51.03, 8.9", {}, ["driver"]),
        ("0, NVIDIA L40S, 46068, 9000, 580.95.05, 8.9", {}, ["gpu_idle"]),
        ("0, NVIDIA L40S, 20000, 1, 580.95.05, 8.9", {}, ["physical_vram"]),
        (
            L40S_ROW + "\n1, NVIDIA L40S, 46068, 1, 580.95.05, 8.9",
            {},
            ["gpu_count"],
        ),
        (L40S_ROW, {"disk_free_bytes": lambda path: 10**9}, ["disk"]),
        (L40S_ROW, {"mem_total_bytes": lambda: 16 * 10**9}, ["ram"]),
        (L40S_ROW, {"which": lambda tool: None if tool == "nvcc" else "/bin/x"}, ["tool_nvcc"]),
        (L40S_ROW, {"platform": "win32"}, ["platform"]),
        (L40S_ROW, {"python_version": (3, 8)}, ["python"]),
    ],
)
def test_preflight_fails_closed_for_each_wrong_host_property(
    row: str, probes: dict[str, Any], failing: list[str]
) -> None:
    results = run_preflight(
        _profile(), ROOT, _good_probes(**probes), gpus=parse_nvidia_smi_csv(row)
    )
    statuses = _statuses(results)
    assert not vast_host.preflight_ok(results)
    for name in failing:
        assert statuses[name] == "fail", (name, results)


def test_preflight_optional_tools_and_unknown_ram_only_warn() -> None:
    probes = _good_probes(
        which=lambda tool: None if tool in {"cmake", "tmux", "ninja"} else "/bin/x",
        mem_total_bytes=lambda: None,
    )
    results = run_preflight(_profile(), ROOT, probes, gpus=parse_nvidia_smi_csv(L40S_ROW))
    statuses = _statuses(results)
    assert statuses["tool_cmake"] == "warn" and statuses["ram"] == "warn"
    assert vast_host.preflight_ok(results)


def test_preflight_without_nvidia_smi_is_a_failure_not_an_empty_pass() -> None:
    results = run_preflight(_profile(), ROOT, _good_probes(runner=lambda argv: (127, "")))
    assert _statuses(results)["gpu_query"] == "fail"
    assert not vast_host.preflight_ok(results)


def test_meminfo_total_is_parsed_in_bytes() -> None:
    assert vast_host.meminfo_total_bytes("MemTotal:  100 kB\nMemFree: 5 kB\n") == 102400
    assert vast_host.meminfo_total_bytes("nothing") is None


# --------------------------------------------------------------------------------------
# Derived Vast runtime profile and the one VLM identity source (decision 185, R-191)
# --------------------------------------------------------------------------------------


def _base_text() -> str:
    return (ROOT / "configs/dev.yaml").read_text(encoding="utf-8")


def _project_with_profile(tmp_path: Path, text: str) -> Path:
    root = tmp_path / "project"
    (root / "configs/evaluation").mkdir(parents=True)
    shutil.copy2(ROOT / "configs/dev.yaml", root / "configs/dev.yaml")
    copy_tracked_tree(ROOT, root, "configs/artifacts")
    (root / "configs/evaluation/vast.local.yaml").write_bytes(text.encode("utf-8"))
    return root


def test_dev_yaml_keeps_the_qwen35_2b_windows_default() -> None:
    vision = load_runtime_settings("configs/dev.yaml", ROOT).settings.vision
    assert (vision.model_alias, vision.runtime_os) == (APPROVED_QWEN_MODEL_ID, "windows")


def test_vast_profile_loads_with_the_27b_identity_and_a_linux_source_build(
    tmp_path: Path,
) -> None:
    text = render_vast_profile(_base_text(), _profile())
    root = _project_with_profile(tmp_path, text)
    settings_ = load_runtime_settings(root / "configs/evaluation/vast.local.yaml", root).settings
    vision = settings_.vision
    identity = approved_vlm_gguf_identity("qwen38-27b")
    assert settings_.profile == "dev_vast_vast_l40s"
    assert vision.model_alias == "qwen38-27b" != APPROVED_QWEN_MODEL_ID
    assert settings_.verification.model_id == "qwen38-27b"
    assert vision.quantization_variant == "UD-Q2_K_XL"
    assert vision.artifact_revision == identity.revision
    assert vision.gguf_sha256 == identity.model_sha256
    assert vision.mmproj_sha256 == identity.projector_sha256
    assert (vision.runtime_os, vision.runtime_distribution) == ("linux", "source_build")
    assert vision.runtime_executable_path is not None
    assert vision.runtime_executable_path.endswith("llama-server")
    assert vision.runtime_artifact_manifest_path is not None
    assert "linux-x86_64-cuda-b10883" in vision.runtime_artifact_manifest_path
    assert (vision.context_size, vision.server_parallel_slots, vision.server_gpu_layers) == (
        28672,
        2,
        99,
    )


@pytest.mark.parametrize("alias", ["local-vlm.v1", "Local.vlm-2"])
def test_vast_renderer_accepts_backend_alias_and_reordered_keys(alias: str) -> None:
    base = _base_text()
    start = base.index("\nvlm_backends:\n")
    stop = base.index("\n# C2 (user decisions", start)
    block = base[start:stop].replace("local_vlm", alias)
    block = block.replace(
        "    provider: local\n    model_id: qwen35-2b\n    connection: vision\n",
        "    connection: vision\n    model_id: qwen35-2b\n    provider: local\n",
    )
    renamed = base[:start] + block + base[stop:]
    original = RuntimeSettings.model_validate(load_profile_yaml(renamed))
    assert (
        original.vlm_role_backends is not None and original.vlm_role_backends.edit_planner == alias
    )
    rendered = RuntimeSettings.model_validate(
        load_profile_yaml(render_vast_profile(renamed, _profile()))
    )
    assert rendered.vlm_backends is not None and rendered.vlm_role_backends is not None
    assert rendered.vlm_backends[alias].model_id == "qwen38-27b"
    assert rendered.vlm_role_backends.edit_planner == alias


def independent_vlm_base(*, verifier_remote: bool = False) -> str:
    base = _base_text()
    original = load_profile_yaml(base)
    remote = load_profile_yaml(
        (ROOT / "configs/vlm-vllm-served-model.example.yaml").read_text(encoding="utf-8")
    )
    original["vlm"]["connections"]["remote"] = remote["vision"]
    original["vlm"]["providers"]["remote-reader"] = {
        **remote["vlm"]["providers"]["qwen-requirement-planner"],
        "provider_id": "remote-reader",
        "connection": "remote",
    }
    original["vlm_backends"]["external-reader.v1"] = {
        **remote["vlm_backends"]["local_vlm"],
        "connection": "remote",
    }
    if verifier_remote:
        original["vlm_role_backends"]["edit_verifier"] = "external-reader.v1"
        original["vlm_role_backends"]["count"] = "external-reader.v1"
        original["verification"]["model_id"] = remote["vision"]["model_alias"]
    start = base.index("\nvlm:\n")
    stop = base.index("\ngemini:\n", start)
    base = (
        base[:start]
        + "\n"
        + yaml.safe_dump({"vlm": original["vlm"]}, sort_keys=False).rstrip("\n")
        + base[stop:]
    )
    start = base.index("\nvlm_backends:\n")
    stop = base.index("\n# C2 (user decisions", start)
    records = {key: original[key] for key in ("vlm_backends", "vlm_role_backends")}
    base = base[:start] + "\n" + yaml.safe_dump(records, sort_keys=False).rstrip("\n") + base[stop:]
    if verifier_remote:
        start = base.index("\nverification:\n")
        stop = base.index("\nservice_profile:", start)
        base = (
            base[:start]
            + "\n"
            + yaml.safe_dump({"verification": original["verification"]}, sort_keys=False).rstrip(
                "\n"
            )
            + base[stop:]
        )
    RuntimeSettings.model_validate(load_profile_yaml(base))
    return base


def test_vast_renderer_preserves_an_independent_remote_vlm_definition() -> None:
    base = independent_vlm_base()
    original = load_profile_yaml(base)
    new = load_profile_yaml(render_vast_profile(base, _profile()))
    assert new["vlm_backends"]["local_vlm"]["model_id"] == "qwen38-27b"
    assert (
        new["vlm_backends"]["external-reader.v1"] == original["vlm_backends"]["external-reader.v1"]
    )
    assert new["vlm"]["providers"]["remote-reader"] == original["vlm"]["providers"]["remote-reader"]
    assert new["vlm"]["connections"]["remote"] == original["vlm"]["connections"]["remote"]
    RuntimeSettings.model_validate(new)


def test_vast_renderer_refuses_a_remote_verifier_mirror_it_cannot_retarget() -> None:
    base = independent_vlm_base(verifier_remote=True)
    with pytest.raises(VastHostError, match="derived VLM profile is unsupported"):
        render_vast_profile(base, _profile())


def _load_vast_text(tmp_path: Path, text: str) -> Any:
    root = _project_with_profile(tmp_path, text)
    return load_runtime_settings(root / "configs/evaluation/vast.local.yaml", root).settings


def _refused(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ValueError, match="did not pass validation") as caught:
        _load_vast_text(tmp_path, text)
    assert message in str(caught.value.__cause__)


def test_verifier_is_the_selected_vlm_for_the_2b_default_and_the_27b_host(
    tmp_path: Path,
) -> None:
    dev = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert (dev.verification.model_id, dev.vision.model_alias) == (
        APPROVED_QWEN_MODEL_ID,
        APPROVED_QWEN_MODEL_ID,
    )
    two_b = _load_vast_text(
        tmp_path / "two_b", render_vast_profile(_base_text(), _profile(), model_id="qwen35-2b")
    )
    assert two_b.verification.model_id == two_b.vision.model_alias == "qwen35-2b"
    large = _load_vast_text(tmp_path / "large", render_vast_profile(_base_text(), _profile()))
    assert large.verification.model_id == large.vision.model_alias == "qwen38-27b"
    assert {item.model_id for item in large.vlm.providers.values()} == {"qwen38-27b"}


@pytest.mark.parametrize(
    ("verifier", "message"),
    [
        ("qwen35-2b", "differs from the model_id of a vlm descriptor"),
        ("qwen38-27b-q4", "approved VLM id"),
        ("Qwen3.8-27B-UD-Q2_K_XL", "String should match pattern"),
    ],
)
def test_verifier_id_that_is_not_the_bound_vlm_or_not_registered_is_refused(
    tmp_path: Path, verifier: str, message: str
) -> None:
    text = render_vast_profile(_base_text(), _profile())
    old_line, new_line = "\n  model_id: qwen38-27b\n", f"\n  model_id: {verifier}\n"
    assert text.count(old_line) == 1
    mismatched = text.replace(old_line, new_line)
    _refused(tmp_path, mismatched, message)


def test_verifier_id_is_refused_when_alias_and_descriptors_disagree_with_it(
    tmp_path: Path,
) -> None:
    text = render_vast_profile(_base_text(), _profile())
    # A different registered alias on the wire does not rescue a descriptor that names another id.
    diverged = text.replace("model_alias: qwen38-27b", "model_alias: qwen35-2b", 1)
    diverged = diverged.replace("      model_id: qwen38-27b\n", "      model_id: qwen35-2b\n")
    assert diverged != text
    _refused(tmp_path, diverged, "differs from the model_id of a vlm descriptor")


def _relabel_labels_only(text: str, source: str, target: str) -> str:
    """Relabel the verifier and every vlm descriptor from ``source`` to ``target``.

    The vision connection (alias, repository, revision, filenames, hashes) is untouched, so
    the profile still serves the ``source`` artifact while every label names ``target``.
    """

    old, new = approved_vlm_gguf_identity(source), approved_vlm_gguf_identity(target)
    head, marker, tail = text.partition("\nvlm:\n")
    assert marker
    pairs = [
        (f"family: {old.family}\n", f"family: {new.family}\n"),
        (f"variant: {old.variant}\n", f"variant: {new.variant}\n"),
        (f"model_id: {source}\n", f"model_id: {target}\n"),
        (old.repository, new.repository),
        (old.revision, new.revision),
        (old.model_sha256, new.model_sha256),
        (old.projector_sha256, new.projector_sha256),
    ]
    for before, after in pairs:
        assert before in tail
        tail = tail.replace(before, after)
    assert head.count(f"\n  model_id: {source}\n") == 1
    head = head.replace(f"\n  model_id: {source}\n", f"\n  model_id: {target}\n")
    return head + marker + tail


@pytest.mark.parametrize(
    ("served", "labelled"), [("qwen35-2b", "qwen38-27b"), ("qwen38-27b", "qwen35-2b")]
)
def test_verifier_and_descriptors_relabelled_over_the_other_vlms_artifacts_are_refused(
    tmp_path: Path, served: str, labelled: str
) -> None:
    rendered = render_vast_profile(_base_text(), _profile(), model_id=served)
    # Control: the unmodified profile loads and names the model that is served.
    assert _load_vast_text(tmp_path / "control", rendered).verification.model_id == served
    relabelled = _relabel_labels_only(rendered, served, labelled)
    assert relabelled != rendered
    _refused(tmp_path / "relabelled", relabelled, "vision_artifact_identity_differs_from_registry")


@pytest.mark.parametrize(
    "field", ["artifact_repository", "artifact_revision", "gguf_sha256", "mmproj_sha256"]
)
def test_verifier_refuses_a_vision_connection_that_differs_in_any_one_artifact_field(
    tmp_path: Path, field: str
) -> None:
    rendered = render_vast_profile(_base_text(), _profile())
    head, marker, tail = rendered.partition("\nvlm:\n")
    other = approved_vlm_gguf_identity("qwen35-2b")
    wrong = {
        "artifact_repository": other.repository,
        "artifact_revision": other.revision,
        "gguf_sha256": other.model_sha256,
        "mmproj_sha256": other.projector_sha256,
    }[field]
    lines = head.split("\n")
    # The first match is the vision block; later blocks (SAM, editors) declare the same keys.
    index = next(i for i, line in enumerate(lines) if line.startswith(f"  {field}: "))
    lines[index] = f"  {field}: {wrong}"
    _refused(
        tmp_path, "\n".join(lines) + marker + tail, "vision_artifact_identity_differs_from_registry"
    )


def test_bound_descriptor_with_a_foreign_artifact_hash_is_refused_at_load(tmp_path: Path) -> None:
    rendered = render_vast_profile(_base_text(), _profile())
    head, marker, tail = rendered.partition("\nvlm:\n")
    foreign = approved_vlm_gguf_identity("qwen35-2b").model_sha256
    own = approved_vlm_gguf_identity("qwen38-27b").model_sha256
    assert tail.count(f"checkpoint: {own}") == 1
    swapped = head + marker + tail.replace(f"checkpoint: {own}", f"checkpoint: {foreign}")
    _refused(tmp_path, swapped, "unqualified_artifact_or_runtime_identity")


def test_a_safetensors_connection_binds_only_the_2b_verifier_id() -> None:
    from image_correction.config import RuntimeSettings

    raw = yaml.safe_load((ROOT / "configs/vlm-vllm.example.yaml").read_text(encoding="utf-8"))
    assert RuntimeSettings.model_validate(raw).verification.model_id == "qwen35-2b"
    raw["verification"]["model_id"] = "qwen38-27b"
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["model_id"] = "qwen38-27b"
    with pytest.raises(ValueError, match="vision_artifact_identity_differs_from_registry"):
        RuntimeSettings.model_validate(raw)


def test_verifier_stage_runs_the_registry_check_like_the_role_stages(tmp_path: Path) -> None:
    from dataclasses import replace

    from image_correction.config import resolve_runtime_settings
    from image_correction.vlm_selection import VERIFICATION_STAGE, role_settings

    rendered = render_vast_profile(_base_text(), _profile())
    settings_ = _load_vast_text(tmp_path, rendered)
    resolved = resolve_runtime_settings(settings_, tmp_path / "project")
    assert role_settings(resolved, VERIFICATION_STAGE).settings.vision == settings_.vision
    # A settings object that skipped load validation is refused before the verifier runs.
    other = approved_vlm_gguf_identity("qwen35-2b")
    forged_vision = settings_.vision.model_copy(update={"gguf_sha256": other.model_sha256})
    forged = settings_.model_copy(update={"vision": forged_vision})
    with pytest.raises(ValueError, match="differs_from_registry"):
        role_settings(
            replace(
                resolved,
                settings=forged,
                vlm_source_config_json=forged.model_dump_json(),
            ),
            VERIFICATION_STAGE,
        )


def test_derived_profile_changes_only_the_vlm_and_runtime_keys() -> None:
    base = _base_text().split("\n")
    derived = render_vast_profile(_base_text(), _profile()).split("\n")
    assert len(base) == len(derived)
    changed = {
        line.split(":", 1)[0].strip()
        for old, line in zip(base, derived, strict=True)
        if old != line
    }
    allowed = {
        "profile",
        "model_alias",
        "quantization_variant",
        "artifact_repository",
        "artifact_revision",
        "gguf_filename",
        "gguf_sha256",
        "mmproj_filename",
        "mmproj_sha256",
        "artifact_manifest_path",
        "gguf_model_path",
        "mmproj_path",
        "runtime_os",
        "runtime_distribution",
        "runtime_artifact_manifest_path",
        "runtime_executable_path",
        "context_size",
        "request_timeout_seconds",
        "startup_timeout_seconds",
        "server_parallel_slots",
        "server_gpu_layers",
        "family",
        "variant",
        "quantization",
        "model_id",
        "checkpoint",
        "projector",
    }
    # The dev-derived profile leaves the embedding client alone (decision 560: the host serves
    # the same Qwen3-VL-Embedding-2B the client names); the dtype lives in the service profile.
    assert changed <= allowed, changed - allowed


def test_the_derived_profile_keeps_the_committed_vl_knowledge_client() -> None:
    derived = render_vast_profile(_base_text(), _profile())
    block = derived[derived.index("\n  embedding:\n    provider: openai_embeddings\n") :]
    block = block[: block.index("\n  embedding_service:\n")]
    assert "    family: qwen3_vl_embedding\n    model: Qwen/Qwen3-VL-Embedding-2B\n" in block
    assert "    backend_revision: qwen3-vl-embedding-service-2026-11-04\n" in block
    assert "    - url: http://127.0.0.1:8099/v1\n" in block


@pytest.mark.parametrize(
    "drift",
    [
        ("    family: qwen3_vl_embedding\n", "    family: qwen3_embedding\n"),
        ("    model: Qwen/Qwen3-VL-Embedding-2B\n", "    model: Qwen/Qwen3-VL-Embedding-8B\n"),
    ],
)
def test_the_host_refuses_a_client_and_service_that_name_different_embedding_models(
    drift: tuple[str, str],
) -> None:
    with pytest.raises(VastHostError, match="different embedding models"):
        render_vast_embedding_profile(_embedding_text(), _swap(_base_text(), *drift), _profile())


@pytest.mark.parametrize(
    "drift",
    [
        ("    family: qwen3_vl_embedding\n", "    family: qwen3_embedding\n"),
        ("    model: Qwen/Qwen3-VL-Embedding-2B\n", "    model: Qwen/Qwen3-VL-Embedding-8B\n"),
    ],
)
def test_the_host_refuses_a_service_profile_that_names_another_model_than_the_client(
    drift: tuple[str, str],
) -> None:
    with pytest.raises(VastHostError, match="different embedding models"):
        render_vast_embedding_profile(_swap(_embedding_text(), *drift), _base_text(), _profile())


def test_the_committed_host_plans_download_and_check_the_vl_embedding_manifest() -> None:
    for path in (L40S_PROFILE, RTX5090_PROFILE):
        profile = _profile(path)
        manifest = profile.artifacts["embedding_manifest"]
        assert manifest == (
            "configs/artifacts/qwen3-vl-embedding-2b-9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda.json"
        )
        assert (ROOT / manifest).is_file()
        residency = [
            item for item in profile.resident_services if item.service_id == "embedding-qwen3"
        ]
        assert len(residency) == 1 and residency[0].manifests == (manifest,)


# --------------------------------------------------------------------------------------
# Host embedding service profile (decision 426 moved the model out of dev.yaml; decision 222)
# --------------------------------------------------------------------------------------


def _embedding_text() -> str:
    return EMBEDDING_EXAMPLE.read_text(encoding="utf-8")


def _load_embedding_text(tmp_path: Path, text: str) -> Any:
    root = tmp_path / "project"
    (root / "configs/evaluation").mkdir(parents=True)
    copy_tracked_tree(ROOT, root, "configs/hosts")
    copy_tracked_tree(ROOT, root, "configs/artifacts")
    target = root / "configs/evaluation/vast-embedding.local.yaml"
    target.write_bytes(text.encode("utf-8"))
    return load_runtime_settings(target, root).settings


@pytest.mark.parametrize("path", [L40S_PROFILE, RTX5090_PROFILE])
def test_committed_dev_and_embedding_example_render_the_host_embedding_service_in_bfloat16(
    tmp_path: Path, path: Path
) -> None:
    """Drift guard: the committed dev.yaml and embedding example still render and load."""

    profile = _profile(path)
    example = load_runtime_settings(EMBEDDING_EXAMPLE, ROOT).settings.embedding
    assert example is not None and example.engine.dtype == "bfloat16"
    assert example.engine.family == "qwen3_vl_embedding"
    rendered = _load_embedding_text(
        tmp_path, render_vast_embedding_profile(_embedding_text(), _base_text(), profile)
    )
    service = rendered.embedding
    assert service.engine.dtype == profile.embedding_dtype == "bfloat16"
    assert tuple(service.engine.resources.gpu_ids) == (profile.embedding_gpu_id,)
    assert service.engine.resources.gpu_vram_budget_bytes == {
        profile.embedding_gpu_id: next(
            iter(example.engine.resources.gpu_vram_budget_bytes.values())
        )
    }
    assert (service.api.bind_host, service.api.port) == ("127.0.0.1", profile.embedding_port)
    assert service.api.allow_remote_bind is False
    assert service.api.tls.mode == "none"
    client = load_runtime_settings("configs/dev.yaml", ROOT).settings.knowledge.embedding
    assert str(service.api.inbound_api_key_file) == client.service_api_key_file
    assert client.endpoints[0].url == f"http://127.0.0.1:{profile.embedding_port}/v1"
    assert rendered.profile == f"dev_vast_{profile.host_id.replace('-', '_')}_embedding"


def test_embedding_profile_changes_only_the_dtype_the_gpu_and_the_loopback_pairing() -> None:
    old = _embedding_text().split("\n")
    new = render_vast_embedding_profile(_embedding_text(), _base_text(), _profile()).split("\n")
    assert len(old) == len(new)
    changed = {
        line.split(":", 1)[0].strip()
        for before, line in zip(old, new, strict=True)
        if before != line
    }
    # `port` is present: the committed host port is the client's (8099, decision 560) while
    # the service example listens on 8093. The example is bfloat16 already, so dtype is unchanged.
    assert changed == {
        "profile",
        "port",
        "gpu_ids",
        "0",
        "bind_host",
        "allow_remote_bind",
        "inbound_api_key_file",
        "mode",
        "certificate_file",
        "private_key_file",
    }
    assert "    dtype: bfloat16" in new and "    dtype: bfloat16" in old


def test_embedding_profile_takes_non_default_host_values(tmp_path: Path) -> None:
    raw = _raw()
    raw["gpu"]["gpu_count"] = 2
    raw["derived_profile"] = {
        "embedding_dtype": "float32",
        "embedding_gpu_id": 1,
        "embedding_port": 8094,
    }
    profile = parse_host_profile(raw)
    base = _base_text().replace("http://127.0.0.1:8099/v1", "http://127.0.0.1:8094/v1", 1)
    text = render_vast_embedding_profile(_embedding_text(), base, profile)
    assert "      gpu_ids: [1]\n" in text and "        1: 6442450944\n" in text
    assert "    port: 8094\n" in text and "    dtype: float32\n" in text
    assert "dtype: bfloat16" not in text
    service = _load_embedding_text(tmp_path, text).embedding
    assert service.engine.dtype == "float32"
    assert tuple(service.engine.resources.gpu_ids) == (1,)
    assert service.api.port == 8094
    with pytest.raises(VastHostError, match="differs from the knowledge client port 8099"):
        render_vast_embedding_profile(_embedding_text(), _base_text(), profile)


def _swap(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, old
    return text.replace(old, new)


EMBEDDING_SERVICE_DRIFT = [
    ("\nembedding:\n  engine:\n", "\nembedding_x:\n  engine:\n", "was not found"),
    ("\n  api:\n", "\n  api_x:\n", "was not found"),
    ("    dtype: bfloat16\n", "    dtype_x: bfloat16\n", "dtype matched 0 times"),
    ("      gpu_ids: [3]\n", "      gpu_ids_x: [3]\n", "gpu_ids matched 0 times"),
    ("        3: 6442450944\n", "        4: 6442450944\n", "disagree"),
    ("    bind_host: 0.0.0.0\n", "    bind_x: 0.0.0.0\n", "bind_host matched 0 times"),
    ("      mode: service\n", "      mode_x: service\n", "mode matched 0 times"),
    ("\nprofile: embedding_service_example\n", "\nprofile: other\n", "name line"),
]


@pytest.mark.parametrize(("old", "new", "message"), EMBEDDING_SERVICE_DRIFT)
def test_embedding_profile_refuses_a_drifted_service_profile(
    old: str, new: str, message: str
) -> None:
    drifted = _swap(_embedding_text(), old, new)
    with pytest.raises(VastHostError, match=message):
        render_vast_embedding_profile(drifted, _base_text(), _profile())


EMBEDDING_CLIENT_DRIFT = [
    # The pre-decision-426 marker: a managed in-process embedding has no service to configure.
    ("    provider: openai_embeddings\n", "    provider: managed_local\n", "no openai_embeddings"),
    ("http://127.0.0.1:8099/v1", "http://127.0.0.1:8101/v1", "differs from the knowledge client"),
    ("http://127.0.0.1:8099/v1", "http://10.0.0.5:8099/v1", "loopback"),
    ("    service_api_key_file: ./.secrets/embedding-service.api-key\n", "", "one loopback"),
]


@pytest.mark.parametrize(("old", "new", "message"), EMBEDDING_CLIENT_DRIFT)
def test_embedding_profile_refuses_a_base_profile_without_the_loopback_client(
    old: str, new: str, message: str
) -> None:
    base = _base_text()
    assert base.count(old) == 1, old
    with pytest.raises(VastHostError, match=message):
        render_vast_embedding_profile(_embedding_text(), base.replace(old, new), _profile())
    with pytest.raises(VastHostError, match="LF"):
        render_vast_embedding_profile(_embedding_text().replace("\n", "\r\n"), base, _profile())


def test_dev_profile_render_refuses_a_missing_marker_with_a_named_error() -> None:
    """A missing block is a named refusal, never a bare ``ValueError: substring not found``."""

    drifted = _swap(_base_text(), "\nverification:\n", "\nverification_x:\n")
    with pytest.raises(VastHostError, match="was not found"):
        render_vast_profile(drifted, _profile())


def test_profile_generator_accepts_the_registered_2b_override_and_refuses_the_rest() -> None:
    override = render_vast_profile(_base_text(), _profile(), model_id="qwen35-2b")
    assert "model_alias: qwen35-2b" in override
    with pytest.raises(VastHostError, match="registered"):
        render_vast_profile(_base_text(), _profile(), model_id="qwen99-1b")
    with pytest.raises(VastHostError, match="LF"):
        render_vast_profile(_base_text().replace("\n", "\r\n"), _profile())
    drifted = _base_text().replace("  context_size:", "  context_size_renamed:", 1)
    with pytest.raises(VastHostError, match="matched 0 times"):
        render_vast_profile(drifted, _profile())
    renamed = _base_text().replace("profile: dev_gemini_8gb", "profile: other", 1)
    with pytest.raises(VastHostError, match="profile name"):
        render_vast_profile(renamed, _profile())


def test_registry_refuses_unknown_ids_and_never_reuses_the_2b_identity() -> None:
    with pytest.raises(ArtifactManifestError):
        approved_vlm_gguf_identity("qwen38-27b-q4")
    with pytest.raises(ArtifactManifestError):
        approved_qwen_manifest("not-registered")
    assert set(APPROVED_VLM_GGUF_IDENTITIES) == {"qwen35-2b", "qwen38-27b", "qwen4-35b-a3b"}
    small, large = (approved_qwen_manifest(key) for key in ("qwen35-2b", "qwen38-27b"))
    assert small.repository != large.repository and small.destination != large.destination
    assert large.destination == "models/qwen38-27b"
    assert large.repository == "unsloth/Qwen3.8-27B-GGUF"
    assert sorted(item.size_bytes for item in large.files) == [QWEN38_PROJECTOR, QWEN38_WEIGHTS]


def test_vast_descriptor_is_qualified_and_every_identity_change_is_refused(
    tmp_path: Path,
) -> None:
    text = render_vast_profile(_base_text(), _profile())
    root = _project_with_profile(tmp_path, text)
    vision = load_runtime_settings(
        root / "configs/evaluation/vast.local.yaml", root
    ).settings.vision
    provider = yaml.safe_load(text)["vlm"]["providers"]["qwen-requirement-planner"]

    def candidate(updates: dict[str, Any]) -> VlmProviderDescriptor:
        raw = copy.deepcopy(provider)
        for key, value in updates.items():
            if key == "artifact_hashes":
                raw[key] = {**raw[key], **value}
            else:
                raw[key] = value
        return VlmProviderDescriptor.model_validate(raw)

    descriptor = candidate({})
    descriptor.require_supported(vision)
    assert descriptor.model_id == "qwen38-27b" and descriptor.variant == "27b"
    for updates, code in [
        ({"model_id": "qwen38-27b-x"}, "unqualified_model_identity"),
        ({"model_id": "qwen35-2b"}, "unqualified_model_identity"),
        ({"quantization": "UD-IQ2_S"}, "unqualified_model_runtime"),
        ({"family": "qwen3.5"}, "unqualified_model_runtime"),
        ({"artifact_hashes": {"checkpoint": "0" * 64}}, "unqualified_artifact"),
        ({"artifact_hashes": {"projector": "0" * 64}}, "unqualified_artifact"),
        ({"artifact_revision": "1" * 40}, "unqualified_artifact"),
        ({"artifact_repository": "unsloth/other-GGUF"}, "unqualified_artifact"),
        ({"runtime_revision": "2" * 40}, "unqualified_artifact"),
    ]:
        with pytest.raises(UnsupportedVlmSetupError, match=code):
            candidate(updates).require_supported(vision)
    # The 27B descriptor never pairs with the committed Qwen3.5-2B connection settings.
    dev_vision = load_runtime_settings("configs/dev.yaml", ROOT).settings.vision
    with pytest.raises(UnsupportedVlmSetupError, match="descriptor_connection_identity_mismatch"):
        descriptor.require_supported(dev_vision)


# --------------------------------------------------------------------------------------
# Steps, placeholders and the plan runner (labelled process doubles)
# --------------------------------------------------------------------------------------


def test_step_schedule_is_cumulative_and_fits_the_eight_hour_deadline_with_its_reserve() -> None:
    profile = _profile()
    steps = select_steps(profile, phase=None, only=())
    rows = schedule_table(steps, fetch_jobs=profile.fetch_jobs)
    assert rows[0]["start_minute"] == 0
    # Steps run back to back except an adjacent parallel group, which starts together.
    for left, right in pairwise(rows):
        if left["parallel_group"] is not None and left["parallel_group"] == right["parallel_group"]:
            assert left["start_minute"] == right["start_minute"]
        else:
            group_end = max(
                row["end_minute"] for row in rows if row["start_minute"] == left["start_minute"]
            )
            assert right["start_minute"] == group_end
    total = vast_host.total_minutes(steps, fetch_jobs=profile.fetch_jobs)
    # Decision 505 (the one-L40S round, 8 h all-in) dropped the serve phase, the FP8 and A+
    # checks, the 2048 requalification, the Qwen-Image and SDXL 30-job flows (they became 10-job
    # arms), the set steps, five experiment arms and the VLM concurrency and SAM 3 smokes; the
    # minutes table of the task file lists every block, what was cut and why.
    assert total == rows[-1]["end_minute"] == 456
    assert profile.session.deadline_minutes - profile.session.finish_reserve_minutes > total
    assert profile.session.deadline_minutes == 480
    # The 8 h round runs no SGLang or vLLM-Omni service: their scripts stay, the steps do not.
    assert select_steps(profile, phase="serve", only=()) == ()
    with pytest.raises(VastHostError):
        select_steps(_profile(), phase=None, only=("no-such-step",))
    with pytest.raises(VastHostError):
        select_steps(_profile(), phase="deploy", only=())
    # Gemini a1 D7: an explicit id outside the requested phase is refused, never an empty plan.
    assert [s.step_id for s in select_steps(profile, phase=None, only=("flow-edit",))] == [
        "flow-edit"
    ]
    with pytest.raises(VastHostError, match="not in phase 'bootstrap'"):
        select_steps(profile, phase="bootstrap", only=("flow-edit",))


def test_every_step_has_a_fallback_and_heavy_runtimes_run_on_the_gpu() -> None:
    steps = _profile().steps
    assert all(step.fallback for step in steps)
    assert all(step.gpu for step in steps if step.heavy is not None)
    assert {step.heavy for step in steps if step.heavy} == {
        "llama_cpp",
        "embedding",
        "weellm_flux",
        "weellm_qwen",
        "sdxl",
        "e2e_flow",
    }


def test_command_placeholders_are_filled_and_unknown_ones_fail() -> None:
    assert format_command(
        ["{python}", "-m", "x", "--p={root}/a"], {"python": "py", "root": "/r"}
    ) == [
        "py",
        "-m",
        "x",
        "--p=/r/a",
    ]
    assert format_command(["{}", "{ }", "plain"], {}) == ["{}", "{ }", "plain"]
    with pytest.raises(VastHostError, match="unknown command placeholder"):
        format_command(["{missing}"], {"python": "py"})


def _synthetic_profile(steps: list[dict[str, Any]]) -> HostProfile:
    raw = _raw()
    raw["vram"]["watch_interval_seconds"] = 0.05
    raw["vram"]["release_wait_seconds"] = 0.2
    raw["steps"] = steps
    raw["session"]["cut_order"] = []
    return parse_host_profile(raw)


def _step(step_id: str, code: str, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "id": step_id,
        "phase": "plan",
        "title": step_id,
        "minutes": 1,
        "timeout_minutes": 1,
        "gpu": False,
        "heavy": None,
        "command": [sys.executable, "-c", code],
        "requires_files": [],
        "requires_credentials": [],
        "depends_on": [],
        "blocking": False,
        "fallback": "none",
    }
    values.update(overrides)
    return values


def _outcomes(results: Sequence[vast_host.StepResult]) -> dict[str, tuple[str, str]]:
    return {item.step_id: (item.outcome, item.reason) for item in results}


def _run(
    tmp_path: Path, steps: list[dict[str, Any]], runner: Any = None, *, dry_run: bool = False
) -> list[vast_host.StepResult]:
    profile = _synthetic_profile(steps)
    run_dir = tmp_path / "runs" / "vast" / "t"
    run_dir.mkdir(parents=True)
    return run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=profile.steps,
        context={},
        physical_mib=46068,
        dry_run=dry_run,
        runner=runner or (lambda argv: (0, L40S_ROW)),
    )


def test_run_plan_reports_passed_failed_and_dependency_skips(tmp_path: Path) -> None:
    results = _run(
        tmp_path,
        [
            _step("ok", "pass"),
            _step("bad", "import sys; sys.exit(3)"),
            _step("after-bad", "pass", depends_on=["bad"]),
            _step("independent", "pass"),
        ],
    )
    assert _outcomes(results) == {
        "ok": ("passed", "ok"),
        "bad": ("failed", "exit_code_3"),
        "after-bad": ("not_run", "dependency_bad_not_passed"),
        "independent": ("passed", "ok"),
    }
    assert (tmp_path / "runs/vast/t/ok.log").is_file()


def test_run_plan_missing_input_or_credential_is_not_run_never_a_failure(tmp_path: Path) -> None:
    results = _run(
        tmp_path,
        [
            _step("needs-file", "pass", requires_files=["runs/vast-inputs/missing.png"]),
            _step("needs-token", "pass", requires_credentials=[".secrets/huggingface.token"]),
            _step("free", "pass"),
        ],
    )
    outcomes = _outcomes(results)
    assert outcomes["needs-file"] == ("not_run", "missing_input:runs/vast-inputs/missing.png")
    assert outcomes["needs-token"] == ("not_run", "missing_input:.secrets/huggingface.token")
    assert outcomes["free"] == ("passed", "ok")


def test_run_plan_missing_source_approval_is_not_run_with_its_own_reason(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data/approved.json").write_text("{}", encoding="utf-8")
    results = _run(
        tmp_path,
        [
            _step("unapproved", "pass", requires_source_approvals=["data/source-approval.json"]),
            _step("approved", "pass", requires_source_approvals=["data/approved.json"]),
            _step(
                "both-missing",
                "pass",
                requires_files=["runs/a.png"],
                requires_source_approvals=["data/source-approval.json"],
            ),
        ],
    )
    outcomes = _outcomes(results)
    assert outcomes["unapproved"] == (
        "not_run",
        "source_approval_missing:data/source-approval.json",
    )
    assert outcomes["approved"] == ("passed", "ok")
    # A missing plan or profile is reported first: the plan is the kit's, the approval the user's.
    assert outcomes["both-missing"] == ("not_run", "missing_input:runs/a.png")
    (tmp_path / "dry").mkdir()
    dry = _run(
        tmp_path / "dry",
        [_step("unapproved", "pass", requires_source_approvals=["data/source-approval.json"])],
        dry_run=True,
    )
    assert "[source_approval_missing:data/source-approval.json]" in dry[0].reason


def test_a_malformed_source_approval_entry_is_refused() -> None:
    raw = _raw()
    raw["steps"][0]["requires_source_approvals"] = "data/approval.json"
    with pytest.raises(VastHostError, match="requires_source_approvals"):
        parse_host_profile(raw)


def test_every_user_approval_in_the_kit_is_a_source_approval_never_a_plain_input() -> None:
    """Decisions 485, 505: the one approval (30 FLUX edit sources) gates the edit flow and every
    edit arm; the 340 and extra set approvals stay in the prompts for the deferred sets."""

    profile = _profile()
    context = _kit_context(ROOT / "runs" / "vast" / "t")
    expected = {"data/r3-e2e-edit/source-approval.json": 0}
    gated = []
    for step in profile.steps:
        plain = format_command(step.requires_files, context)
        assert not any("source-approval" in path for path in plain), step.step_id
        for path in format_command(step.requires_source_approvals, context):
            expected[path] += 1
            gated.append(step.step_id)
            assert "source_approval_missing" in step.fallback or "source approval" in (
                step.fallback
            ), step.step_id
    assert expected == {"data/r3-e2e-edit/source-approval.json": len(gated)}
    assert sorted(gated) == sorted(
        [
            "flow-edit",
            "arm-qwen-image-10",
            "arm-sdxl-10",
            "arm-flux-ref-1",
            "arm-flux-ref-2",
            "arm-flux-ref-3",
            "arm-flux-ref-4",
        ]
    )
    assert "source-approval-340" in profile.prompts["source_approval_340"]
    assert "source-approval-extra" in profile.prompts["source_approval_extra"]


def test_the_plan_report_measures_each_step_against_its_estimate(tmp_path: Path) -> None:
    steps = [_step("quick", "pass"), _step("skipped", "pass", requires_files=["runs/none.png"])]
    results = _run(tmp_path, steps)
    profile = _synthetic_profile(steps)
    rows = vast_host.measured_rows(profile.steps, results)
    assert [row["step"] for row in rows] == ["quick"]
    row = rows[0]
    assert row["estimate_minutes"] == 1 and row["outcome"] == "passed"
    assert row["elapsed_minutes"] >= 0 and "peak_vram_mib" in row


def test_run_plan_present_input_runs_and_escaping_input_paths_are_a_definition_error(
    tmp_path: Path,
) -> None:
    (tmp_path / "runs/vast-inputs").mkdir(parents=True)
    (tmp_path / "runs/vast-inputs/a.png").write_bytes(b"x")
    results = _run(
        tmp_path,
        [
            _step("present", "pass", requires_files=["runs/vast-inputs/a.png"]),
            _step("escape", "pass", requires_files=["../etc/passwd"]),
            _step("placeholder", "pass", command=["{nope}"]),
        ],
    )
    outcomes = _outcomes(results)
    assert outcomes["present"] == ("passed", "ok")
    assert outcomes["escape"][0] == "failed" and "invalid_step_definition" in outcomes["escape"][1]
    assert outcomes["placeholder"][0] == "failed"


def test_run_plan_dry_run_lists_every_command_and_runs_nothing(tmp_path: Path) -> None:
    marker = tmp_path / "ran.txt"
    code = f"open({str(marker)!r}, 'w').write('x')"
    results = _run(
        tmp_path,
        [
            _step("first", code),
            _step("second", code, depends_on=["first"], requires_files=["runs/gone.png"]),
        ],
        dry_run=True,
    )
    assert not marker.exists()
    assert all(item.outcome == "not_run" for item in results)
    assert results[0].reason.startswith("dry_run:")
    assert (
        results[1].reason.startswith("dry_run:")
        and "missing_input:runs/gone.png" in results[1].reason
    )


BATCH_C_REQUALIFICATIONS = {
    "requal-flux-images-edit": "flux2-klein-images-edit",
    "requal-qwen-images-edit": "qwen-image-images-edit",
    "requal-sdxl-images-edit": "sdxl-images-edit",
}
BATCH_C_FLOWS = ("flow-generation", "flow-edit", "flow-generate-edit")


def _kit_context(run_dir: Path) -> dict[str, str]:
    from types import SimpleNamespace

    args = SimpleNamespace(
        python=None,
        config="configs/evaluation/vast-x.local.yaml",
        embedding_config="configs/services/vast-embedding.local.yaml",
        host_profile="configs/vast/l40s-host.json",
    )
    return vast_host._plan_context(_profile(), ROOT, run_dir, args)


def test_batch_c_steps_format_completely_and_name_routes_the_dev_profile_declares() -> None:
    """Decisions 459, 460: every new step resolves its placeholders; routes are real, not typed."""

    profile = _profile()
    context = _kit_context(ROOT / "runs" / "vast" / "t")
    steps = {step.step_id: step for step in select_steps(profile, phase=None, only=())}
    services = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.services
    for step_id, route_id in BATCH_C_REQUALIFICATIONS.items():
        argv = format_command(steps[step_id].command, context)
        assert route_id in services and argv[argv.index("--route-id") + 1] == route_id
        # The runbook values come from the profile's prompts, not from the command.
        assert argv[argv.index("--seed") + 1] == profile.prompts["images_edit_seed"]
        assert argv[argv.index("--concurrent-rounds") + 1] == profile.prompts["images_edit_rounds"]
        assert "--confirm-live" not in argv
        expected_files = [profile.inputs["source_image"]]
        if step_id == "requal-qwen-images-edit":
            expected_files.extend(profile.inputs[f"reference_image_{index}"] for index in range(2))
        assert format_command(steps[step_id].requires_files, context) == expected_files
    for step_id in BATCH_C_FLOWS:
        argv = format_command(steps[step_id].command, context)
        assert "--confirm-live" in argv and "--preflight-profile" in argv
        assert argv[argv.index("--run-id") + 1] == step_id.replace("flow-", "vast-")
        assert (
            argv[argv.index("--plan") + 1]
            == profile.prompts[f"plan_{step_id.removeprefix('flow-').replace('-', '_')}"]
        )
    generate_edit = format_command(steps["flow-generate-edit"].command, context)
    assert (
        generate_edit[generate_edit.index("--service-client") + 1]
        == (profile.prompts["flow_generate_edit_client"])
    )
    assert "--service-client" not in format_command(steps["flow-edit"].command, context)


def test_batch_d_flow_plans_are_registered_names_and_edit_plans_are_the_bound_copies() -> None:
    """Decision 484: no kit prompt names an unfrozen proposal; the edit flows read the bound plans.

    The generation, generate+edit and follow-up plans are committed; the three edit plans are
    templates with zero digests, so the kit names the bound copy that `bind_edit_sources.py`
    writes after the user approved the sources, and that file does not exist before then."""

    profile = _profile()
    for key in ("plan_generation", "plan_generate_edit", "plan_followups"):
        assert "proposal-unfrozen" not in profile.prompts[key]
        assert (ROOT / profile.prompts[key]).is_file(), key
    for key, template in (
        ("plan_edit", "r3-vast-edit-plan.json"),
        ("plan_edit_qwen", "r3-vast-edit-qwen-plan.json"),
        ("plan_edit_sdxl", "r3-vast-edit-sdxl-plan.json"),
    ):
        assert profile.prompts[key].startswith("data/r3-e2e-edit/bound/"), key
        assert profile.prompts[key].endswith(template), key
        assert "proposal-unfrozen" not in profile.prompts[key]
        assert not (ROOT / profile.prompts[key]).exists(), key


ROUND_ORDER = (
    "plan-doctor",
    "plan-qwen-verify",
    "flow-profiles",
    "flow-generation",
    "flow-edit",
    "flow-generate-edit",
    "flow-followups",
    "arm-qwen-image-10",
    "arm-sdxl-10",
    "set-count-verify",
    "plan-vlm-smoke",
    "arm-flux-ref-1",
)
VERDICT_GATE = "configs/evaluation/r3-verdict-gate.example.yaml"
ARM_ROUTES = {
    "flow-edit": ("plan_edit", "r3-vast-edit-plan.json", "flux2-klein-images-edit"),
    "arm-qwen-image-10": (
        "plan_edit_qwen",
        "r3-vast-edit-qwen-plan.json",
        "qwen-image-images-edit",
    ),
    "arm-sdxl-10": ("plan_edit_sdxl", "r3-vast-edit-sdxl-plan.json", "sdxl-images-edit"),
}


def test_batch_d_round_steps_follow_the_489_order_before_the_older_smokes() -> None:
    steps = [step.step_id for step in _profile().steps if step.phase == "plan"]
    positions = [steps.index(step_id) for step_id in ROUND_ORDER]
    assert positions == sorted(positions)
    # The transfer is placed before anything reads data/; the qualifications that produce the
    # same-rental reports sit between the A+ check and the profile render.
    assert steps[:2] == ["place-transfer", "plan-doctor"]
    assert steps.index("plan-flux-live") < steps.index("flow-profiles")


def test_batch_d_edit_arms_are_required_never_optional_and_use_their_own_route() -> None:
    """Decisions 487, 492: FLUX.2 Klein is the main arm, Qwen-Image-2.1 and SDXL are required."""

    profile = _profile()
    steps = {step.step_id: step for step in profile.steps}
    context = _kit_context(ROOT / "runs" / "vast" / "t")
    for step_id, (plan_key, template_name, route) in ARM_ROUTES.items():
        step = steps[step_id]
        assert "optional" not in (step.title + step.fallback).casefold(), step_id
        assert step.phase == "plan" and step.blocking is False
        argv = format_command(step.command, context)
        if step_id.startswith("arm-"):
            # The arm runs a derived plan (the first 10 cases); the bound plan is its input.
            derived = f".tmp/vast-arm-plans/{step_id.removeprefix('arm-')}.json"
            assert argv[argv.index("--plan") + 1] == derived
            assert format_command(step.requires_files, context) == [
                VERDICT_GATE,
                profile.prompts[plan_key],
            ]
        else:
            assert argv[argv.index("--plan") + 1] == profile.prompts[plan_key]
        # S08: every GPU driver step carries the verdict gate and needs its file on the host.
        assert argv[argv.index("--verdict-gate") + 1] == VERDICT_GATE
        assert VERDICT_GATE in format_command(step.requires_files, context)
        assert argv[argv.index("--source-approval") + 1] == profile.prompts["source_approval"]
        # A 10-case arm plan is a subset of the approved 30; the main edit flow is not.
        assert ("--approved-subset" in argv) is step_id.startswith("arm-"), step_id
        # The approval is a user input: its absence is source_approval_missing, not a generic
        # missing file.
        approvals = format_command(step.requires_source_approvals, context)
        assert approvals == [profile.prompts["source_approval"]]
        assert profile.prompts["source_approval"] not in format_command(
            step.requires_files, context
        )
        template = json.loads((ROOT / "configs/evaluation" / template_name).read_text("utf-8"))
        assert template["provider_profile_id"] == route
        assert template["inter_job_cooldown_seconds"] == 10
    for step_id in ("flow-generation", "flow-generate-edit", "flow-followups"):
        assert "--source-approval" not in format_command(steps[step_id].command, context)
    # Decision 486: one image per generation job, ten seconds between jobs.
    for key in ("plan_generation", "plan_generate_edit"):
        plan = json.loads((ROOT / profile.prompts[key]).read_text("utf-8"))
        assert {case["n"] for case in plan["cases"]} == {1}, key
        assert plan["inter_job_cooldown_seconds"] == 10, key
    # Decision 505: a main flow is never in the cut order; the backend arms and the FLUX
    # reference arms are, the reference arms first.
    cut = list(profile.session.cut_order)
    assert not {"flow-generation", "flow-edit", "flow-generate-edit", "flow-followups"} & set(cut)
    assert cut[:5] == [
        "arm-flux-ref-4",
        "arm-flux-ref-3",
        "arm-flux-ref-2",
        "arm-flux-ref-1",
        "compare-flux-reference-count",
    ]
    assert {"plan-qwen-live", "arm-sdxl-10"} <= set(cut)


def test_batch_d_followup_step_reads_the_generate_edit_run_it_depends_on() -> None:
    profile = _profile()
    steps = {step.step_id: step for step in profile.steps}
    argv = format_command(
        steps["flow-followups"].command, _kit_context(ROOT / "runs" / "vast" / "t")
    )
    assert argv[argv.index("--generation-run") + 1] == "vast-generate-edit"
    assert argv[argv.index("--plan") + 1] == profile.prompts["plan_followups"]
    assert "flow-generate-edit" in steps["flow-followups"].depends_on
    assert "scripts/r3_e2e/run_followup_edits.py" in argv


def test_optional_qwen_http_chain_is_cut_as_one_group_after_protected_flows(
    tmp_path: Path,
) -> None:
    profile = _profile()
    chain = (
        "plan-qwen-live",
        "plan-qwen-service",
        "plan-qwen-http",
        "requal-qwen-images-edit",
        "flow-profiles-edit-qwen",
        "arm-qwen-image-10",
        "compare-qwen-image-edit",
    )
    protected = ("flow-generation", "flow-edit", "flow-generate-edit", "flow-followups")
    by_id = {step.step_id: step for step in profile.steps}
    order = list(by_id)
    assert order.index(protected[-1]) < order.index(chain[0])
    assert [order.index(name) for name in chain] == sorted(order.index(name) for name in chain)
    for prev, next_step in pairwise(chain):
        assert prev in by_id[next_step].depends_on
    http = by_id["plan-qwen-http"]
    assert not http.blocking and http.gpu and http.heavy == "weellm_qwen"
    assert (http.minutes, http.timeout_minutes) == (20, 60)
    assert http.requires_credentials == ()
    assert http.requires_files == (
        "{run_dir}/qwen-base/qwen21-qualification.json",
        "{run_dir}/qwen-service/qwen21-service-concurrency.json",
    )
    assert http.command[:4] == ("{python}", "-B", "-m", "scripts.vast.qualify_qwen_http")
    assert set(chain) & set(profile.session.cut_order) == {chain[0]}

    # Real plan dependency/cut admission with labelled CPU process and input doubles.
    steps = [
        replace(
            step,
            gpu=False,
            heavy=None,
            parallel_group=None,
            command=(step.step_id,),
            requires_files=(),
            requires_credentials=(),
            requires_source_approvals=(),
        )
        for step in profile.steps
    ]

    class Completed:
        def __init__(self, code: int):
            self.code = code

        def wait(self, *, timeout: float) -> int:
            return self.code

    def popen(*_args: Any, **_kwargs: Any) -> Any:
        return Completed(0)

    for prefix in range(len(profile.session.cut_order) + 1):
        cuts = vast_host.select_cut_ids(profile, prefix)
        directory = tmp_path / str(prefix)
        directory.mkdir()
        outcomes = _outcomes(
            run_plan(
                profile,
                tmp_path,
                directory,
                steps=steps,
                context={},
                physical_mib=46068,
                dry_run=False,
                popen=popen,
                cut_ids=cuts,
            )
        )
        assert all(outcomes[name][0] == "passed" for name in protected)
        expected = "not_run" if chain[0] in cuts else "passed"
        assert all(outcomes[name][0] == expected for name in chain)
        if chain[0] in cuts and "plan-sdxl-service" not in cuts:
            assert outcomes["plan-sdxl-service"][0] == "passed"

    def failed_http(argv: list[str], **_kwargs: Any) -> Any:
        return Completed(2 if argv[0] == "plan-qwen-http" else 0)

    directory = tmp_path / "failed-http"
    directory.mkdir()
    outcomes = _outcomes(
        run_plan(
            profile,
            tmp_path,
            directory,
            steps=steps,
            context={},
            physical_mib=46068,
            dry_run=False,
            popen=failed_http,
        )
    )
    assert outcomes["plan-qwen-http"] == ("failed", "exit_code_2")
    assert all(outcomes[name][0] == "not_run" for name in chain[3:])
    assert all(outcomes[name][0] == "passed" for name in (*protected, "arm-sdxl-10"))


def test_batch_d_minutes_table_is_reported_against_the_480_minute_deadline() -> None:
    """Decisions 489, 505: the schedule is the minutes table; every step fits the deadline."""

    profile = _profile()
    rows = {
        row["id"]: row
        for row in schedule_table(
            select_steps(profile, phase=None, only=()), fetch_jobs=profile.fetch_jobs
        )
    }
    assert rows["verify"]["end_minute"] == 58
    assert [rows[step_id]["end_minute"] for step_id in ROUND_ORDER[2:]] == [
        138,
        172,
        202,
        242,
        262,
        353,
        368,
        385,
        395,
        416,
    ]
    # Scoped CPU renders add six minutes. Decision 505 keeps the last 20 minutes for teardown.
    deadline = profile.session.deadline_minutes
    reserve = profile.session.finish_reserve_minutes
    late = [step_id for step_id, row in rows.items() if row["end_minute"] > deadline - reserve]
    assert rows["flow-followups"]["end_minute"] == 262
    assert rows["compare-sdxl-edit"]["end_minute"] == 369
    assert rows["compare-flux-reference-count"]["end_minute"] == 456
    assert late == []
    assert deadline - reserve - max(row["end_minute"] for row in rows.values()) == 4
    # The order is the user's (507): main flows, then the backend arms, then the reference arms.
    assert (
        rows["flow-followups"]["end_minute"]
        <= rows["arm-qwen-image-10"]["start_minute"]
        < rows["arm-sdxl-10"]["start_minute"]
        < rows["arm-flux-ref-1"]["start_minute"]
    )
    # The reused baselines have no step; each compare waits for its arms.
    assert not {"arm-placement-primary-only", "arm-add-boxes", "arm-refverify-on"} & set(rows)
    assert "arm-relative-cross-check" not in rows
    steps = {step.step_id: step for step in profile.steps}
    assert steps["compare-qwen-image-edit"].depends_on == (
        "comparison-specs",
        "arm-qwen-image-10",
    )
    assert steps["compare-sdxl-edit"].depends_on == ("comparison-specs", "arm-sdxl-10")
    assert steps["compare-flux-reference-count"].depends_on == (
        "comparison-specs",
        "arm-flux-ref-1",
        "arm-flux-ref-2",
        "arm-flux-ref-3",
        "arm-flux-ref-4",
    )


def test_batch_c_flow_steps_are_not_run_until_the_operator_supplies_the_inputs(
    tmp_path: Path,
) -> None:
    profile = _profile()
    run_dir = tmp_path / "runs" / "vast" / "t"
    run_dir.mkdir(parents=True)
    names = (*BATCH_C_FLOWS, *BATCH_C_REQUALIFICATIONS)
    results = run_plan(
        profile,
        tmp_path,
        run_dir,
        steps=select_steps(profile, phase=None, only=names),
        context=_kit_context(run_dir),
        physical_mib=46068,
        dry_run=False,
        runner=lambda argv: (0, L40S_ROW),
        ignore_unselected_dependencies=True,
    )
    outcomes = _outcomes(results)
    assert set(outcomes) == set(names)
    assert all(
        outcome == "not_run" and "missing_input:" in reason for outcome, reason in outcomes.values()
    )
    flow_reason = outcomes["flow-generate-edit"][1]
    for needed in (
        "plan_generate_edit",
        "flow_generate_edit_client",
        "flow_generate_edit_preflight",
    ):
        assert profile.prompts[needed] in flow_reason


@pytest.mark.skipif(
    sys.platform != "linux", reason="the Vast host and CI are Linux (bash, sha256sum)"
)
def test_batch_c_images_edit_wrapper_appends_the_digest_of_the_staged_source(
    tmp_path: Path,
) -> None:
    import subprocess

    source = tmp_path / "source.png"
    source.write_bytes(b"staged source bytes")
    profile = _profile()
    context = {**_kit_context(tmp_path / "run"), "source_image": str(source)}
    step = {s.step_id: s for s in select_steps(profile, phase=None, only=())}[
        "requal-sdxl-images-edit"
    ]
    argv = format_command(step.command, context)
    assert argv[:3] == ["bash", "scripts/vast/with_source_digest.sh", str(source)]
    assert argv[3] == context["python"]
    probe = [*argv[:3], sys.executable, "-c", "import sys; print(sys.argv[1:])", "--a", "b c"]
    done = subprocess.run(probe, capture_output=True, text=True, check=True, cwd=ROOT)
    digest = hashlib.sha256(b"staged source bytes").hexdigest()
    assert done.stdout.strip() == str(["--a", "b c", "--source-sha256", digest])
    missing = subprocess.run(
        [*argv[:2], str(tmp_path / "gone.png"), sys.executable, "-c", "pass"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert missing.returncode == 2 and "source file not found" in missing.stderr


def test_run_plan_timeout_marks_the_step_failed(tmp_path: Path) -> None:
    raw_steps = [_step("slow", "import time; time.sleep(30)", minutes=0.01, timeout_minutes=0.01)]
    results = _run(tmp_path, raw_steps)
    assert _outcomes(results)["slow"] == ("failed", "timeout")


def test_run_plan_blocking_failure_skips_later_gpu_steps_but_not_cpu_steps(
    tmp_path: Path,
) -> None:
    results = _run(
        tmp_path,
        [
            _step("gate", "import sys; sys.exit(1)", blocking=True),
            _step("gpu-after", "pass", gpu=True),
            _step("cpu-after", "pass"),
        ],
    )
    outcomes = _outcomes(results)
    assert outcomes["gpu-after"] == ("not_run", "blocking_step_gate_failed")
    assert outcomes["cpu-after"] == ("passed", "ok")


def test_run_plan_nonblocking_failure_does_not_block_gpu_steps(tmp_path: Path) -> None:
    results = _run(
        tmp_path,
        [_step("soft", "import sys; sys.exit(1)"), _step("gpu-after", "pass", gpu=True)],
    )
    assert _outcomes(results)["gpu-after"] == ("passed", "ok")
    assert results[1].peak_vram_mib is not None


def test_run_plan_stops_a_gpu_step_that_exceeds_the_vram_cap(tmp_path: Path) -> None:
    over = "0, NVIDIA L40S, 46068, 44000, 580.95.05, 8.9"
    results = _run(
        tmp_path,
        [_step("hog", "import time; time.sleep(60)", gpu=True, timeout_minutes=1)],
        runner=lambda argv: (0, over),
    )
    outcome, reason = _outcomes(results)["hog"]
    assert outcome == "failed" and reason.startswith("vram_cap_exceeded_mib=44000")
    assert results[0].peak_vram_mib == 44000


def test_run_plan_unreleased_heavy_runtime_blocks_every_later_gpu_step(tmp_path: Path) -> None:
    busy = "0, NVIDIA L40S, 46068, 5000, 580.95.05, 8.9"
    results = _run(
        tmp_path,
        [
            _step("heavy", "pass", gpu=True, heavy="sglang"),
            _step("next-gpu", "pass", gpu=True),
            _step("cpu", "pass"),
        ],
        runner=lambda argv: (0, busy),
    )
    outcomes = _outcomes(results)
    assert outcomes["heavy"] == ("passed", "ok")
    assert outcomes["next-gpu"] == (
        "not_run",
        "previous_runtime_not_released_5000_mib_after_heavy",
    )
    assert outcomes["cpu"] == ("passed", "ok")


def test_run_plan_released_heavy_runtime_lets_the_next_gpu_step_run(tmp_path: Path) -> None:
    results = _run(
        tmp_path,
        [_step("heavy", "pass", gpu=True, heavy="sglang"), _step("next", "pass", gpu=True)],
    )
    assert _outcomes(results) == {"heavy": ("passed", "ok"), "next": ("passed", "ok")}


# --------------------------------------------------------------------------------------
# Watcher, process-group stop, memory release
# --------------------------------------------------------------------------------------


def test_watcher_triggers_once_on_overrun_and_counts_sampling_errors() -> None:
    samples = iter([100, 200, 99999])
    hits: list[int] = []
    errors = {"n": 0}

    def sample() -> int:
        if errors["n"] == 0:
            errors["n"] = 1
            raise VastHostError("transient")
        return next(samples)

    watcher = vast_host.VramWatcher(
        cap_bytes=1000 * MIB, interval_seconds=0.01, sample=sample, on_overrun=hits.append
    )
    watcher.start()
    watcher.join(timeout=5)
    assert hits == [99999] and watcher.overrun_mib == 99999
    assert watcher.peak_mib == 99999 and watcher.sample_errors == 1


def test_wait_gpu_free_reports_release_and_timeout() -> None:
    profile = _synthetic_profile([_step("idle", "pass")])
    released, used = vast_host.wait_gpu_free(
        profile, lambda argv: (0, L40S_ROW), sleep=lambda seconds: None
    )
    assert (released, used) == (True, 1)
    busy = "0, NVIDIA L40S, 46068, 9999, 580.95.05, 8.9"
    released, used = vast_host.wait_gpu_free(
        profile, lambda argv: (0, busy), sleep=lambda seconds: None
    )
    assert (released, used) == (False, 9999)


def test_terminate_process_group_stops_a_sleeping_child() -> None:
    import subprocess

    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
    )
    vast_host.terminate_process_group(process, grace_seconds=10.0, poll_seconds=0.2)
    assert process.poll() is not None
    vast_host.terminate_process_group(process, grace_seconds=1.0, poll_seconds=0.2)


# --------------------------------------------------------------------------------------
# Loopback image probe (stdlib server on 127.0.0.1; a labelled double, not a model)
# --------------------------------------------------------------------------------------


def _png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class _Handler(http.server.BaseHTTPRequestHandler):
    mode = "ok"
    seen: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "")
        body = raw if content_type.startswith("multipart/") else json.loads(raw)
        _Handler.seen.append(
            {
                "path": self.path,
                "body": body,
                "auth": self.headers.get("Authorization"),
                "content_type": content_type,
            }
        )
        if _Handler.mode == "500":
            self.send_response(500)
            self.end_headers()
            return
        payload: Any
        if _Handler.mode == "garbage":
            payload = {"data": [{"b64_json": "###"}]}
        elif _Handler.mode == "text":
            payload = {"data": [{"b64_json": base64.b64encode(b"not an image").decode()}]}
        else:
            payload = {"data": [{"b64_json": base64.b64encode(_png(5, 3)).decode()}]}
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def loopback_server() -> Iterator[str]:
    _Handler.seen = []
    _Handler.mode = "ok"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _probe(base_url: str, out: Path, key: str | None = "dummy-test-key") -> dict[str, Any]:
    return probe_images(
        base_url=base_url,
        model="m",
        prompt="a teapot",
        size="64x64",
        api_key=key,
        timeout_seconds=10,
        output_dir=out,
        inference_steps=7,
    )


def test_probe_records_a_decodable_image_with_hash_and_dimensions(
    loopback_server: str, tmp_path: Path
) -> None:
    result = _probe(loopback_server, tmp_path / "probe")
    image = _png(5, 3)
    assert result["status"] == "ok" and result["image_format"] == "png"
    assert (result["width"], result["height"]) == (5, 3)
    assert result["sha256"] == hashlib.sha256(image).hexdigest()
    assert result["mode"] == "generation"
    assert (tmp_path / "probe/probe-generation.png").read_bytes() == image
    request = _Handler.seen[0]
    assert request["path"] == "/v1/images/generations"
    assert request["auth"] == "Bearer dummy-test-key"
    assert request["body"] == {
        "model": "m",
        "prompt": "a teapot",
        "n": 1,
        "size": "64x64",
        "response_format": "b64_json",
        "num_inference_steps": 7,
    }


@pytest.mark.parametrize(
    ("mode", "reason"),
    [("500", "http_error"), ("garbage", "no_b64_image"), ("text", "undecodable_image")],
)
def test_probe_failures_are_reported_with_a_reason(
    loopback_server: str, tmp_path: Path, mode: str, reason: str
) -> None:
    _Handler.mode = mode
    result = _probe(loopback_server, tmp_path / "probe", key=None)
    assert result["status"] == "failed" and result["reason"] == reason
    assert _Handler.seen[0]["auth"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:8000",
        "http://example.com:8000",
        "http://10.0.0.5:8000",
        "http://0.0.0.0:8000",
        "http://user:pw@127.0.0.1:8000",
        "ftp://127.0.0.1/",
    ],
)
def test_probe_refuses_non_loopback_or_non_plain_http_endpoints(tmp_path: Path, url: str) -> None:
    with pytest.raises(VastHostError, match="loopback"):
        _probe(url, tmp_path / "probe")


def test_probe_to_a_closed_port_reports_a_transport_error(tmp_path: Path) -> None:
    result = _probe("http://127.0.0.1:9", tmp_path / "probe")
    assert result["status"] == "failed" and result["reason"] == "transport_error"


# --------------------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------------------


def test_cli_steps_get_and_vram_plan_use_the_tracked_profile(
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = str(L40S_PROFILE)
    assert (
        vast_host.main(
            [
                "steps",
                "--project-root",
                str(ROOT),
                "--host-profile",
                profile,
                "--format",
                "json",
                "--phase",
                "bootstrap",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_minutes"] == 58 and len(payload["steps"]) == 18
    assert payload["deadline_minutes"] == 480 and payload["finish_reserve_minutes"] == 20
    assert payload["cut_order"][0] == "arm-flux-ref-4"
    assert (
        vast_host.main(
            [
                "get",
                "--project-root",
                str(ROOT),
                "--host-profile",
                profile,
                "runtime_flags.vllm_port",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == "8091"
    assert (
        vast_host.main(
            [
                "vram-plan",
                "--project-root",
                str(ROOT),
                "--host-profile",
                profile,
                "--physical-mib",
                "46068",
            ]
        )
        == 0
    )
    plan = json.loads(capsys.readouterr().out)
    assert plan["cap_bytes"] == 45_000_000_000 and plan["vlm"]["total"] == 15_726_052_960


def test_cli_returns_two_for_a_bad_profile_or_unknown_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope.json"
    assert vast_host.main(["steps", "--host-profile", str(missing)]) == 2
    assert "vast_host:" in capsys.readouterr().err
    assert vast_host.main(["get", "--host-profile", str(L40S_PROFILE), "no.such.key"]) == 2


def test_cli_vram_plan_fails_when_the_vlm_cannot_fit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _raw()
    raw["vram"]["budget_bytes"] = 12_000_000_000
    small = tmp_path / "small.json"
    small.write_text(json.dumps(raw), encoding="utf-8")
    code = vast_host.main(
        [
            "vram-plan",
            "--project-root",
            str(ROOT),
            "--host-profile",
            str(small),
            "--physical-mib",
            "46068",
        ]
    )
    assert code == 2 and json.loads(capsys.readouterr().out)["vlm_fits"] is False
    root = tmp_path / "root"
    (root / "configs").mkdir(parents=True)
    (root / "configs/dev.yaml").write_text(_base_text(), encoding="utf-8")
    copy_tracked_tree(ROOT, root, "configs/artifacts")
    code = vast_host.main(
        [
            "profile",
            "--project-root",
            str(root),
            "--host-profile",
            str(small),
            "--physical-mib",
            "46068",
            "--output",
            "configs/evaluation/vast-small.local.yaml",
        ]
    )
    assert code == 2 and "refusing to write" in capsys.readouterr().err
    assert not (root / "configs/evaluation").exists()


def test_cli_profile_writes_only_below_configs_evaluation_local_yaml(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "root"
    (root / "configs/artifacts").parent.mkdir(parents=True)
    copy_tracked_tree(ROOT, root, "configs/artifacts")
    shutil.copy2(ROOT / "configs/dev.yaml", root / "configs/dev.yaml")
    (root / "configs/services").mkdir()
    shutil.copy2(EMBEDDING_EXAMPLE, root / "configs/services/embedding.example.yaml")
    common = [
        "--project-root",
        str(root),
        "--host-profile",
        str(L40S_PROFILE),
        "--physical-mib",
        "46068",
    ]
    for bad in ("configs/dev.yaml", "configs/evaluation/vast.yaml", "../escape.local.yaml"):
        assert vast_host.main(["profile", *common, "--output", bad]) == 2
    for bad in ("configs/services/embedding.example.yaml", "configs/evaluation/vast.local.yaml"):
        # The embedding output must be a different configs/evaluation/*.local.yaml file.
        assert (
            vast_host.main(
                [
                    "profile",
                    *common,
                    "--output",
                    "configs/evaluation/vast.local.yaml",
                    "--embedding-output",
                    bad,
                ]
            )
            == 2
        )
    assert not (root / "configs/evaluation").exists()
    capsys.readouterr()
    before = (root / "configs/dev.yaml").read_bytes()
    argv = [
        "profile",
        *common,
        "--output",
        "configs/evaluation/vast-l40s.local.yaml",
        "--embedding-output",
        "configs/evaluation/vast-l40s-embedding.local.yaml",
    ]
    assert vast_host.main(argv) == 0
    for name in ("vast-l40s.local.yaml", "vast-l40s-embedding.local.yaml"):
        assert b"\r\n" not in (root / "configs/evaluation" / name).read_bytes()
    assert (root / "configs/dev.yaml").read_bytes() == before
    embedding = (root / "configs/evaluation/vast-l40s-embedding.local.yaml").read_text("utf-8")
    assert "\n    dtype: bfloat16\n" in embedding


def test_cli_runtime_record_stays_below_runs(tmp_path: Path) -> None:
    manifest = {
        "repository": "org/model",
        "revision": "rev1",
        "files": [{"filename": "a.bin", "size_bytes": 3, "sha256": "ab" * 32}],
    }
    (tmp_path / "m.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "verify.json").write_text(json.dumps({"status": "ok"}), encoding="utf-8")
    common = [
        "--project-root",
        str(tmp_path),
        "--runtime",
        "sglang",
        "--venv",
        "venv",
        "--manifest",
        "m.json",
        "--cap-bytes",
        "1",
        "--peak-mib",
        "2",
        "--released",
        "true",
        "--check",
        "server_health=ok",
        "--check",
        "probe_edit=not_run",
        "--label",
        "weights_format=gguf",
        "--verify-json",
        "verify.json",
    ]
    assert vast_host.main(["runtime-record", *common, "--output", "elsewhere/r.json"]) == 2
    assert vast_host.main(["runtime-record", *common, "--output", "runs/vast/x/r.json"]) == 0
    record = json.loads((tmp_path / "runs/vast/x/r.json").read_text(encoding="utf-8"))
    assert record["schema_version"] == "vast-runtime-record-v2"
    assert record["released_after_stop"] is True
    assert record["checks"] == {"server_health": "ok", "probe_edit": "not_run"}
    assert record["labels"] == {"weights_format": "gguf"}
    assert record["model_repository"] == "org/model" and record["model_file_count"] == 1
    assert record["snapshot_verification"]["report"] == {"status": "ok"}
    assert record["package_versions"] == {} and record["package_versions_status"] == "failed"
    bad = [item if item != "server_health=ok" else "server_health=maybe" for item in common]
    assert vast_host.main(["runtime-record", *bad, "--output", "runs/vast/y/r.json"]) == 2


def test_linux_gpu_dependency_pins_stay_consistent_across_the_kit() -> None:
    sam3 = (ROOT / "requirements-sam3-cu130.txt").read_text(encoding="utf-8")
    common = (ROOT / "scripts/vast/common.sh").read_text(encoding="utf-8")
    assert 'TORCH_VERSION="2.14.0"' in common and "torch==2.14.0+cu130" in sam3
    assert 'TORCHVISION_VERSION="0.29.0"' in common and "torchvision==0.29.0+cu130" in sam3
    assert "whl/cu130" in common
