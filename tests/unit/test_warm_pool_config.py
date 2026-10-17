"""Warm-pool configuration: keys, budgets, shared-GPU option, approval (R3 POLICY (b))."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import SegmentationSettings, WarmPoolSettings
from tests.config_factories import host_lease_sharing, managed_segmentation_settings

_ROOT = Path(__file__).resolve().parents[2]


def _pool(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "approval_decision": "275",
        "profile_label": "h200-warm",
        "max_resident_workers": 1,
        "ram_budget_bytes": 8_589_934_592,
        "vram_budget_bytes": 6_442_450_944,
        "cpu_threads_budget": 2,
        "shared_gpu_residency": "allow",
        "contention_poll_seconds": 1.0,
    }
    values.update(overrides)
    return values


def _warm(**overrides: Any) -> SegmentationSettings:
    payload = managed_segmentation_settings().model_dump(mode="python")
    payload.update(
        resource_residency="warm_pool",
        idle_grace_seconds=600,
        allow_warm_pool=True,
        warm_pool=_pool(),
    )
    payload.update(overrides)
    return SegmentationSettings(**payload)


def _cpu_payload(**overrides: Any) -> dict[str, Any]:
    payload = managed_segmentation_settings().model_dump(mode="python")
    payload.update(
        device="cpu",
        dtype="float32",
        gpu_ids=(),
        max_gpu_workers=0,
        gpu_sharing=None,
        resource_residency="warm_pool",
        idle_grace_seconds=600,
        allow_warm_pool=True,
        warm_pool=_pool(
            vram_budget_bytes=None, shared_gpu_residency="refuse", contention_poll_seconds=None
        ),
    )
    payload.update(overrides)
    return payload


def test_committed_default_is_unload_when_idle() -> None:
    settings = managed_segmentation_settings()
    assert settings.resource_residency == "unload_when_idle"
    assert settings.idle_grace_seconds == 0
    assert settings.allow_warm_pool is False
    assert settings.warm_pool is None


def test_a_warm_pool_on_a_shared_gpu_with_allow_is_accepted() -> None:
    settings = _warm()
    assert settings.warm_pool is not None
    assert settings.warm_pool.shared_gpu_residency == "allow"
    assert settings.idle_grace_seconds == 600


def test_config_refuses_warm_pool_with_host_lease() -> None:
    # decision 320(2): a shared GPU needs the explicit allow option, never the default refuse.
    with pytest.raises(ValidationError, match="warm_pool_shared_gpu_refused"):
        _warm(warm_pool=_pool(shared_gpu_residency="refuse", contention_poll_seconds=None))


def test_allow_without_host_lease_is_refused() -> None:
    dedicated = {
        "mode": "dedicated",
        "lease_directory": ".tmp/gpu-leases",
        "lease_timeout_seconds": None,
        "host_service_set": "configs/hosts/gpu-host.example.yaml",
    }
    with pytest.raises(ValidationError, match="requires gpu_sharing host_lease"):
        _warm(gpu_sharing=dedicated)


def test_dedicated_gpu_with_refuse_is_accepted() -> None:
    dedicated = {
        "mode": "dedicated",
        "lease_directory": ".tmp/gpu-leases",
        "lease_timeout_seconds": None,
        "host_service_set": "configs/hosts/gpu-host.example.yaml",
    }
    settings = _warm(
        gpu_sharing=dedicated,
        warm_pool=_pool(shared_gpu_residency="refuse", contention_poll_seconds=None),
    )
    assert settings.warm_pool is not None
    assert settings.warm_pool.shared_gpu_residency == "refuse"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"allow_warm_pool": False}, "allow_warm_pool must equal"),
        ({"idle_grace_seconds": 0}, "positive if and only if"),
        ({"warm_pool": None}, "warm_pool block is present"),
        ({"resource_residency": "unload_when_idle"}, "allow_warm_pool must equal"),
    ],
)
def test_warm_pool_keys_consistency(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _warm(**overrides)


def test_an_unload_profile_cannot_carry_a_pool_block_or_grace() -> None:
    payload = managed_segmentation_settings().model_dump(mode="python")
    with pytest.raises(ValidationError, match="warm_pool block is present"):
        SegmentationSettings(**{**payload, "warm_pool": _pool()})
    with pytest.raises(ValidationError, match="positive if and only if"):
        SegmentationSettings(**{**payload, "idle_grace_seconds": 5})


@pytest.mark.parametrize(
    "overrides",
    [
        {"ram_budget_bytes": 0},
        {"vram_budget_bytes": 0},
        {"max_resident_workers": 0},
        {"cpu_threads_budget": 0},
        {"contention_poll_seconds": 0.0},
        {"contention_poll_seconds": float("nan")},
        {"ram_budget_bytes": True},
        {"approval_decision": "27"},
        {"approval_decision": "2750"},
        {"approval_decision": "275ab"},
        {"profile_label": ""},
        {"shared_gpu_residency": "maybe"},
    ],
)
def test_warm_pool_numeric_bounds(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        WarmPoolSettings(**_pool(**overrides))


def test_warm_pool_has_no_source_ceiling() -> None:
    # decision 315: the budgets are the profile's choice, so a very large value is valid.
    pool = WarmPoolSettings(
        **_pool(ram_budget_bytes=2**50, vram_budget_bytes=2**50, max_resident_workers=1000)
    )
    assert pool.ram_budget_bytes == 2**50


@pytest.mark.parametrize(
    "overrides",
    [
        {"shared_gpu_residency": "allow", "contention_poll_seconds": None},
        {"shared_gpu_residency": "refuse", "contention_poll_seconds": 1.0},
    ],
)
def test_contention_poll_is_required_if_and_only_if_allow(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="contention_poll_seconds"):
        WarmPoolSettings(**_pool(**overrides))


def test_pool_larger_than_the_configured_workers_is_refused() -> None:
    with pytest.raises(ValidationError, match="max_resident_workers exceeds"):
        _warm(warm_pool=_pool(max_resident_workers=2))


def test_cpu_budget_below_worker_threads_is_refused() -> None:
    with pytest.raises(ValidationError, match="cpu_threads_budget cannot be below"):
        _warm(worker_cpu_threads=3)


def test_vram_budget_is_required_on_a_gpu_and_forbidden_on_cpu() -> None:
    with pytest.raises(ValidationError, match="requires vram_budget_bytes"):
        _warm(warm_pool=_pool(vram_budget_bytes=None))
    cpu = SegmentationSettings(**_cpu_payload())
    assert cpu.warm_pool is not None and cpu.warm_pool.vram_budget_bytes is None
    with pytest.raises(ValidationError, match="cannot declare vram_budget_bytes"):
        SegmentationSettings(
            **_cpu_payload(
                warm_pool=_pool(shared_gpu_residency="refuse", contention_poll_seconds=None)
            )
        )


def test_contention_poll_plus_teardown_must_fit_the_lease_timeout() -> None:
    sharing = host_lease_sharing(lease_timeout_seconds=5.0).model_dump(mode="python")
    # poll 1 + shutdown 2 + kill 2 = 5 is not shorter than the 5 s timeout.
    with pytest.raises(ValidationError, match="shorter than the GPU lease timeout"):
        _warm(gpu_sharing=sharing)
    ok = _warm(gpu_sharing=host_lease_sharing(lease_timeout_seconds=5.5).model_dump(mode="python"))
    assert ok.warm_pool is not None


def test_external_segmentation_cannot_claim_a_pool() -> None:
    payload: dict[str, Any] = {
        "resource_residency": "warm_pool",
        "idle_grace_seconds": 600,
        "allow_warm_pool": True,
        "warm_pool": _pool(),
    }
    external = _external_payload()
    external.update(payload)
    with pytest.raises(ValidationError, match="cannot claim a warm pool"):
        SegmentationSettings(**external)


def _external_payload() -> dict[str, Any]:
    base = managed_segmentation_settings().model_dump(mode="python")
    for name in (
        "artifact_repository",
        "artifact_revision",
        "artifact_manifest_path",
        "model_snapshot_path",
        "device",
        "dtype",
        "attention_backend",
        "gpu_ids",
        "max_gpu_workers",
        "max_cpu_workers",
        "worker_shutdown_seconds",
        "worker_kill_seconds",
        "worker_max_frame_bytes",
        "worker_max_response_bytes",
        "worker_cpu_threads",
        "worker_startup_timeout_seconds",
        "gpu_sharing",
        "service",
    ):
        base[name] = None
    base.update(
        deployment_mode="external",
        endpoints=[{"url": "https://sam.example.invalid:8443/v1"}],
        allow_remote_endpoint=True,
        service_api_key_file=".secrets/sam3.key",
        allow_tf32=False,
    )
    return base


def test_external_segmentation_with_unload_defaults_is_accepted() -> None:
    assert SegmentationSettings(**_external_payload()).warm_pool is None


@pytest.mark.parametrize(
    "missing", ["resource_residency", "idle_grace_seconds", "allow_warm_pool", "warm_pool"]
)
def test_every_residency_key_is_required(missing: str) -> None:
    payload = managed_segmentation_settings().model_dump(mode="python")
    del payload[missing]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        SegmentationSettings(**payload)


def test_non_default_override_changes_the_profile_digest() -> None:
    assert _warm().model_dump_json() != managed_segmentation_settings().model_dump_json()


def _decision_is_recorded(decision: object) -> bool:
    pattern = re.compile(rf"^\| {re.escape(str(decision))} \|", re.MULTILINE)
    records = [_ROOT / "tasks" / "DECISIONS_INDEX.md"]
    records.extend((_ROOT / "tasks" / "archive").glob("DECISIONS_INDEX-*.md"))
    return any(
        pattern.search(path.read_text(encoding="utf-8")) for path in records if path.is_file()
    )


def test_approval_decision_must_exist_in_the_decision_records() -> None:
    approval = _warm().warm_pool
    assert approval is not None
    assert _decision_is_recorded(approval.approval_decision)


# User decisions that approve a resident warm pool in a committed profile. The index rows are
# prose with no machine-readable marker, so the approving ids are listed here (test-only).
_WARM_POOL_APPROVALS = frozenset({"388", "399", "400"})
_WARM_BUDGET_KEYS = ("max_resident_workers", "ram_budget_bytes", "vram_budget_bytes")
# What each approving decision granted (tasks/DECISIONS_INDEX.md rows 388, 399, 400; test-only).
# A budget that differs from its decision's needs a new decision row and an edit here.
_GIB = 1024**3
_APPROVED_BUDGETS: dict[str, dict[str, int]] = {
    "388": {"ram_budget_bytes": 16 * _GIB, "vram_budget_bytes": 12 * _GIB, "cpu_threads_budget": 4},
    "399": {"ram_budget_bytes": 24 * _GIB, "vram_budget_bytes": 12 * _GIB, "cpu_threads_budget": 6},
    "400": {"ram_budget_bytes": 24 * _GIB, "vram_budget_bytes": 12 * _GIB, "cpu_threads_budget": 6},
}
# A profile is any config file a loader may parse: YAML (both suffixes) and JSON.
_PROFILE_SUFFIXES = (".yaml", ".yml", ".json")


def _warm_blocks(node: object) -> Iterator[Mapping[str, Any]]:
    """Every mapping of a parsed profile that selects ``resource_residency: warm_pool``."""

    if isinstance(node, Mapping):
        if node.get("resource_residency") == "warm_pool":
            yield node
        for child in node.values():
            yield from _warm_blocks(child)
    elif isinstance(node, list):
        for child in node:
            yield from _warm_blocks(child)


def _positive_int(value: object) -> bool:
    return type(value) is int and value >= 1


def warm_profile_problems(text: str) -> list[str]:
    """What is wrong with the warm-pool choices of one committed YAML profile (empty: fine).

    A committed profile may select ``warm_pool`` only when it names an approving user decision
    that is in the decision index and carries explicit RAM, VRAM, CPU and idle budgets.
    """

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        named = re.search(r"^\s*[\"']?resource_residency[\"']?\s*:\s*[\"']?warm_pool\b", text, re.M)
        return ["unparseable profile selects warm_pool"] if named else []
    problems: list[str] = []
    for block in _warm_blocks(data):
        pool = block.get("warm_pool")
        if not isinstance(pool, Mapping):
            problems.append("warm_pool selected without a warm_pool block")
            continue
        decision = pool.get("approval_decision")
        if decision not in _WARM_POOL_APPROVALS:
            problems.append(f"approval_decision {decision!r} does not approve a warm pool")
        elif not _decision_is_recorded(decision):
            problems.append(f"approval_decision {decision!r} is not in the decision index")
        else:
            problems.extend(
                f"warm_pool.{key} differs from what decision {decision} approved"
                for key, approved in _APPROVED_BUDGETS[decision].items()
                if pool.get(key) != approved
            )
        problems.extend(
            f"warm_pool.{key} is missing or not a positive integer"
            for key in (*_WARM_BUDGET_KEYS, "cpu_threads_budget")
            if not _positive_int(pool.get(key))
        )
        grace = block.get("idle_grace_seconds")
        if type(grace) not in (int, float) or not grace > 0:
            problems.append("idle_grace_seconds is missing or not positive")
        if block.get("allow_warm_pool") is not True:
            problems.append("allow_warm_pool is not true")
    return problems


def test_committed_profiles_keep_the_unload_choice_unless_a_decision_approves_a_pool() -> None:
    chosen: dict[str, str] = {}
    for path in _profile_files(_ROOT / "configs"):
        text = path.read_text(encoding="utf-8")
        assert warm_profile_problems(text) == [], path
        for block in _warm_blocks(yaml.safe_load(text)):
            chosen[path.name] = str(block["warm_pool"]["approval_decision"])
    # The scan is not vacuous: the H200 concept pool is the one committed warm profile.
    assert chosen == {"concept-models.h200.example.yaml": "399"}


def _profile_files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*") if path.suffix in _PROFILE_SUFFIXES)


def test_the_guard_reads_yaml_yml_and_json_profiles(tmp_path: Path) -> None:
    # R5: only ``*.yaml`` was scanned, so a ``.yml`` or ``.json`` profile could select a warm
    # pool unchecked.
    bad = _warm_profile(approval_decision="999")
    for suffix in _PROFILE_SUFFIXES:
        (tmp_path / f"profile{suffix}").write_text(bad, encoding="utf-8")
    (tmp_path / "notes.txt").write_text(bad, encoding="utf-8")
    found = _profile_files(tmp_path)
    assert [path.suffix for path in found] == sorted(_PROFILE_SUFFIXES)
    assert all(warm_profile_problems(path.read_text(encoding="utf-8")) for path in found)
    # JSON written by a tool (tabs, quoted keys) still names its warm pool.
    document = json.dumps(yaml.safe_load(bad), indent="\t")
    assert warm_profile_problems(document) != []
    assert warm_profile_problems('{\n"resource_residency": "warm_pool",\n') != []


@pytest.mark.parametrize(
    ("decision", "changes"),
    [
        ("399", {"ram_budget_bytes": 16 * _GIB}),  # 388's RAM under 399
        ("399", {"cpu_threads_budget": 4}),
        ("399", {"vram_budget_bytes": 8 * _GIB}),
        ("388", {}),  # the default fixture carries 399's budgets
        ("400", {"ram_budget_bytes": 24 * _GIB + 1}),
    ],
)
def test_a_budget_that_differs_from_its_approval_is_refused(
    decision: str, changes: dict[str, Any]
) -> None:
    problems = warm_profile_problems(_warm_profile(approval_decision=decision, **changes))
    assert problems and all("differs from what decision" in item for item in problems)


@pytest.mark.parametrize("decision", sorted(_APPROVED_BUDGETS))
def test_each_approval_accepts_exactly_its_own_budget(decision: str) -> None:
    budget = _APPROVED_BUDGETS[decision]
    assert warm_profile_problems(_warm_profile(approval_decision=decision, **budget)) == []
    assert set(_APPROVED_BUDGETS) == _WARM_POOL_APPROVALS


def _warm_profile(**changes: Any) -> str:
    pool = {
        "approval_decision": "399",
        "profile_label": "h200-concept-models",
        "max_resident_workers": 3,
        "ram_budget_bytes": 25_769_803_776,
        "vram_budget_bytes": 12_884_901_888,
        "cpu_threads_budget": 6,
        "shared_gpu_residency": "allow",
        "contention_poll_seconds": 5.0,
    }
    block: dict[str, Any] = {
        "resource_residency": "warm_pool",
        "idle_grace_seconds": 900.0,
        "allow_warm_pool": True,
        "warm_pool": pool,
    }
    for key, value in changes.items():
        target = pool if key in pool else block
        if value is _GONE:
            target.pop(key, None)
        else:
            target[key] = value
    return yaml.safe_dump({"section": {"nested": block}})


_GONE = object()


def test_a_warm_profile_with_an_approving_decision_and_every_budget_is_accepted() -> None:
    assert warm_profile_problems(_warm_profile()) == []
    unloading = yaml.safe_dump({"resource_residency": "unload_when_idle"})
    assert warm_profile_problems(unloading) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"approval_decision": _GONE},
        {"approval_decision": "275"},  # a real decision that does not approve this pool
        {"approval_decision": "999"},
        {"approval_decision": 399},  # a number, not the id string
        {"ram_budget_bytes": _GONE},
        {"vram_budget_bytes": _GONE},
        {"vram_budget_bytes": None},
        {"cpu_threads_budget": _GONE},
        {"cpu_threads_budget": 0},
        {"max_resident_workers": True},
        {"idle_grace_seconds": _GONE},
        {"idle_grace_seconds": 0},
        {"allow_warm_pool": False},
        {"warm_pool": _GONE},
    ],
)
def test_a_warm_profile_without_an_approving_decision_or_a_budget_is_refused(
    changes: dict[str, Any],
) -> None:
    assert warm_profile_problems(_warm_profile(**changes)) != []


def test_a_warm_profile_is_found_wherever_it_is_nested_or_unparseable() -> None:
    assert warm_profile_problems("a: [\nresource_residency: warm_pool\n") != []
    listed = yaml.safe_dump({"profiles": [yaml.safe_load(_warm_profile(approval_decision="999"))]})
    assert warm_profile_problems(listed) != []


@given(
    grace=st.one_of(st.integers(min_value=-5, max_value=5), st.floats(allow_nan=True)),
    warm=st.booleans(),
    allow=st.booleans(),
    block=st.booleans(),
)
def test_residency_keys_describe_one_state(
    grace: float, warm: bool, allow: bool, block: bool
) -> None:
    """Invariant: a valid combination is exactly (warm, allow, grace>0, block) all aligned."""

    payload = managed_segmentation_settings().model_dump(mode="python")
    payload.update(
        resource_residency="warm_pool" if warm else "unload_when_idle",
        idle_grace_seconds=grace,
        allow_warm_pool=allow,
        warm_pool=_pool() if block else None,
    )
    finite = math.isfinite(grace) and grace >= 0
    aligned = warm == allow == block and finite and warm == (grace > 0)
    try:
        SegmentationSettings(**payload)
    except ValidationError:
        assert not aligned
    else:
        assert aligned
