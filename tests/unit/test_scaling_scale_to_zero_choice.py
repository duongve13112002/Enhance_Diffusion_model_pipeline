"""R3-SERVICE-RESOURCES S6 (decisions 371, 418): the scale-to-zero choice is the user's.

``scaling.workload_class``, ``scaling.min_replicas`` and ``scaling.idle_period_seconds`` are
profile values: every committed profile declares ``latency_gated`` / 1 / 300, a user may select
``batch`` with ``min_replicas: 0`` and a positive idle period, and a missing or inconsistent
value is refused. ``min_replicas`` counts running service processes, never resident weights.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    ScalingSettings,
    load_runtime_settings,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("workload_class", "min_replicas", "idle_period_seconds")
ATTACHED = ("vlm-attached-vllm", "vlm-attached-sglang")


def _profiles() -> list[Path]:
    """Every committed profile that carries a ``scaling`` block (the overlay is a fragment)."""
    return [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml"))
        if not path.name.endswith(".local.yaml")
        and "scaling" in (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        and "schema_version" in (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    ]


def _revalidated(relative: str, **changes: Any) -> RuntimeSettings:
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    for dotted, value in changes.items():
        node = payload
        *parents, leaf = dotted.split("__")
        for name in parents:
            node = node[name]
        node[leaf] = value
    return RuntimeSettings.model_validate(payload)


def _scaling(**changes: Any) -> ScalingSettings:
    base: dict[str, Any] = {
        "max_replicas": 1,
        "drain_deadline_seconds": 60,
        "workload_class": "latency_gated",
        "min_replicas": 1,
        "idle_period_seconds": 300,
    }
    return ScalingSettings.model_validate(base | changes)


def test_every_committed_profile_declares_the_decision_418_values() -> None:
    swept = 0
    for path in _profiles():
        relative = path.relative_to(ROOT).as_posix()
        scaling = load_runtime_settings(relative, ROOT).settings.scaling
        assert (scaling.workload_class, scaling.min_replicas, scaling.idle_period_seconds) == (
            "latency_gated",
            1,
            300,
        ), relative
        text = path.read_text(encoding="utf-8")
        assert "Unmeasured; no effect while min_replicas == max_replicas." in text, relative
        # Weights are never what min_replicas counts; an attached gateway says so for its backend.
        assert "never resident model weights" in text or "or its weights" in text, relative
        swept += 1
    assert swept >= 50


@pytest.mark.parametrize("service", ATTACHED)
def test_an_attached_vlm_profile_says_min_replicas_counts_the_gateway_only(service: str) -> None:
    text = (ROOT / "configs" / "services" / f"{service}.example.yaml").read_text(encoding="utf-8")
    assert "the vLLM server is resident and external" in text or (
        "the SGLang server is resident and external" in text
    )
    assert "this gateway process only" in text


def test_a_batch_profile_with_zero_replicas_and_an_idle_period_loads_and_is_honoured() -> None:
    settings = _revalidated(
        "configs/services/sam3.example.yaml",
        scaling__workload_class="batch",
        scaling__min_replicas=0,
        scaling__idle_period_seconds=45,
    )
    scaling = settings.scaling
    assert (scaling.workload_class, scaling.min_replicas, scaling.idle_period_seconds) == (
        "batch",
        0,
        45,
    )
    assert settings.model_dump(mode="python")["scaling"]["idle_period_seconds"] == 45


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"workload_class": "batch", "min_replicas": 1}, ("batch", 1)),
        ({"workload_class": "batch", "min_replicas": 0, "idle_period_seconds": 1}, ("batch", 0)),
        (
            {"workload_class": "latency_gated", "min_replicas": 2, "max_replicas": 2},
            ("latency_gated", 2),
        ),
        ({"workload_class": "latency_gated", "idle_period_seconds": 0}, ("latency_gated", 1)),
        ({"idle_period_seconds": 86_400 * 30}, ("latency_gated", 1)),
    ],
)
def test_each_choice_is_selectable_without_a_source_ceiling(
    changes: dict[str, Any], expected: tuple[str, int]
) -> None:
    scaling = _scaling(**changes)
    assert (scaling.workload_class, scaling.min_replicas) == expected
    for key, value in changes.items():
        assert getattr(scaling, key) == value


def test_a_replicable_profile_accepts_two_latency_gated_replicas() -> None:
    settings = _revalidated(
        "configs/services/sam3.example.yaml", scaling__max_replicas=2, scaling__min_replicas=2
    )
    assert (settings.scaling.min_replicas, settings.scaling.max_replicas) == (2, 2)


def test_a_latency_gated_profile_with_zero_replicas_is_refused_naming_the_keys() -> None:
    with pytest.raises(ValidationError) as refused:
        _scaling(workload_class="latency_gated", min_replicas=0)
    message = str(refused.value)
    for key in KEYS:
        assert f"scaling.{key}" in message
    assert "scale-to-zero is a batch choice" in message


@pytest.mark.parametrize(
    ("changes", "fragment"),
    [
        ({"min_replicas": 2}, "cannot exceed scaling.max_replicas"),
        ({"workload_class": "batch", "min_replicas": 0, "idle_period_seconds": 0}, "idle_period"),
        ({"workload_class": "burst"}, "workload_class"),
        ({"workload_class": None}, "declared together"),
        ({"min_replicas": None}, "declared together"),
        ({"idle_period_seconds": None}, "declared together"),
        ({"min_replicas": -1}, "min_replicas"),
        ({"idle_period_seconds": -1}, "idle_period_seconds"),
        ({"min_replicas": True}, "min_replicas"),
        ({"idle_period_seconds": True}, "idle_period_seconds"),
        ({"min_replicas": "1"}, "min_replicas"),
        ({"idle_period_seconds": "300"}, "idle_period_seconds"),
        ({"min_replicas": 1.0}, "min_replicas"),
        ({"idle_period_seconds": 1.5}, "idle_period_seconds"),
    ],
)
def test_an_invalid_or_inconsistent_value_is_refused(
    changes: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(ValidationError) as refused:
        _scaling(**changes)
    assert fragment in str(refused.value)


def test_a_profile_may_declare_none_of_the_keys_in_memory_only() -> None:
    scaling = ScalingSettings(max_replicas=1)
    assert (scaling.workload_class, scaling.min_replicas, scaling.idle_period_seconds) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize("missing", KEYS)
@pytest.mark.parametrize("how", ["absent", "null"])
def test_the_loader_refuses_a_profile_missing_a_key(
    project_tmp: Path, missing: str, how: str
) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    if how == "absent":
        del payload["scaling"][missing]
    else:
        payload["scaling"][missing] = None
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "no-key.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=r"scaling\.workload_class, scaling\.min_replicas"):
        load_runtime_settings("configs/no-key.yaml", project_tmp)


def test_the_loader_honours_a_batch_profile_written_to_yaml(project_tmp: Path) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    payload["scaling"] |= {"workload_class": "batch", "min_replicas": 0, "idle_period_seconds": 90}
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "batch.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    scaling = load_runtime_settings("configs/batch.yaml", project_tmp).settings.scaling
    assert (scaling.workload_class, scaling.min_replicas, scaling.idle_period_seconds) == (
        "batch",
        0,
        90,
    )


_VALUES = st.one_of(
    st.integers(min_value=-2, max_value=5),
    st.booleans(),
    st.floats(allow_nan=False, allow_infinity=False, min_value=-2, max_value=5),
    st.sampled_from(["0", "1", "", "batch"]),
)


@given(
    workload_class=st.sampled_from(["latency_gated", "batch", "burst", None]),
    min_replicas=_VALUES,
    max_replicas=st.integers(min_value=1, max_value=4),
    idle_period_seconds=_VALUES,
)
def test_property_a_scaling_block_loads_only_when_consistent(
    workload_class: object, min_replicas: object, max_replicas: int, idle_period_seconds: object
) -> None:
    """Invariant: it loads iff the keys are strict ints, the class is known, and they agree."""
    candidate = {
        "max_replicas": max_replicas,
        "drain_deadline_seconds": 60,
        "workload_class": workload_class,
        "min_replicas": min_replicas,
        "idle_period_seconds": idle_period_seconds,
    }
    consistent = (
        workload_class in {"latency_gated", "batch"}
        and type(min_replicas) is int
        and type(idle_period_seconds) is int
        and 0 <= min_replicas <= max_replicas
        and idle_period_seconds >= 0
        and (workload_class == "batch" or min_replicas >= 1)
        and (min_replicas >= 1 or idle_period_seconds >= 1)
    )
    try:
        ScalingSettings.model_validate(candidate)
    except ValidationError:
        assert not consistent
    else:
        assert consistent
