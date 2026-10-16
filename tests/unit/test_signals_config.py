"""S1: the required ``signals`` profile block (``service-signals/1``, decisions 315, 373).

Every committed profile declares ``retry_after_seconds``, ``metrics_enabled`` and
``ready_public``; each has an override test (the value reaches the wire) and a refusal test
(a missing or invalid value is refused). ``server_workers`` stays one because a per-process
readiness cannot describe several worker processes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.service_signal_front import SignalContext
from image_correction.service_signals import Replication

ROOT = Path(__file__).resolve().parents[2]
STANDALONE = "configs/services/sam3.example.yaml"
FULL_PROFILE = "configs/dev.yaml"
COMMITTED = {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False}


def _with_signals(relative: str, signals: object) -> RuntimeSettings:
    # The committed profile, revalidated with another ``signals`` block.
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    payload["signals"] = signals
    return RuntimeSettings.model_validate(payload)


def test_every_committed_profile_declares_the_committed_signal_values() -> None:
    swept = 0
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue  # ignored by Git: the PM patches the local profiles
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "service_profile" not in raw:
            continue
        swept += 1
        assert raw.get("signals") == COMMITTED, path.name
    assert swept >= 48


def test_no_committed_profile_opens_the_ready_route_to_the_public() -> None:
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "signals" in raw:
            assert raw["signals"]["ready_public"] is False, path.name


@pytest.mark.parametrize("relative", [STANDALONE, "configs/services/correction.example.yaml"])
def test_the_committed_values_build_the_default_policy(relative: str) -> None:
    policy = SignalContext.from_runtime(load_runtime_settings(relative, ROOT).settings).policy
    assert (policy.retry_after_seconds, policy.metrics_enabled, policy.ready_public) == (
        5,
        False,
        False,
    )
    assert policy.public_paths == {"/health"}


def test_a_non_default_retry_after_reaches_the_policy_and_the_capacity_block() -> None:
    settings = _with_signals(STANDALONE, {**COMMITTED, "retry_after_seconds": 17})
    context = SignalContext.from_runtime(settings)
    assert context.policy.retry_after_seconds == 17

    class Source:
        def counters(self) -> Any:
            from image_correction.service_signal_front import SignalCounters

            return SignalCounters(
                state="serving",
                requests_limit=1,
                requests_active=0,
                queue_limit=0,
                queue_depth=0,
                slots_total=1,
                slots_busy=0,
                loaded=False,
                unit="requests",
            )

    snapshot, _ = context.front("sam3", Source()).capacity()
    assert snapshot.retry_after_seconds == 17


def test_zero_is_an_accepted_retry_after() -> None:
    assert (
        _with_signals(
            STANDALONE, {**COMMITTED, "retry_after_seconds": 0}
        ).signals.retry_after_seconds
        == 0
    )


def test_metrics_enabled_override_reaches_the_policy() -> None:
    settings = _with_signals(STANDALONE, {**COMMITTED, "metrics_enabled": True})
    assert SignalContext.from_runtime(settings).policy.metrics_enabled is True


def test_ready_public_in_a_standalone_profile_opens_exactly_health_and_ready() -> None:
    settings = _with_signals(STANDALONE, {**COMMITTED, "ready_public": True})
    assert SignalContext.from_runtime(settings).policy.public_paths == {"/health", "/ready"}


def test_ready_public_is_refused_in_a_full_single_host_profile() -> None:
    with pytest.raises(ValidationError, match="only in a standalone service profile"):
        _with_signals(FULL_PROFILE, {**COMMITTED, "ready_public": True})


@pytest.mark.parametrize(
    "signals",
    [
        None,
        {},
        [],
        "5",
        {"retry_after_seconds": 5, "metrics_enabled": False},
        {"retry_after_seconds": 5, "ready_public": False},
        {"metrics_enabled": False, "ready_public": False},
        {**COMMITTED, "extra": 1},
        {**COMMITTED, "retry_after_seconds": -1},
        {**COMMITTED, "retry_after_seconds": 1.5},
        {**COMMITTED, "retry_after_seconds": True},
        {**COMMITTED, "retry_after_seconds": "5"},
        {**COMMITTED, "retry_after_seconds": None},
        {**COMMITTED, "metrics_enabled": "false"},
        {**COMMITTED, "metrics_enabled": 0},
        {**COMMITTED, "metrics_enabled": None},
        {**COMMITTED, "ready_public": "false"},
        {**COMMITTED, "ready_public": 1},
        {**COMMITTED, "ready_public": None},
    ],
)
def test_an_invalid_signals_block_is_refused(signals: object) -> None:
    with pytest.raises(ValidationError):
        _with_signals(STANDALONE, signals)


@pytest.mark.parametrize(
    "removed", ["block", "retry_after_seconds", "metrics_enabled", "ready_public"]
)
def test_the_loader_refuses_a_profile_that_does_not_declare_every_signal_value(
    project_tmp: Path, removed: str
) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    if removed == "block":
        del payload["signals"]
    else:
        del payload["signals"][removed]
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "no-signals.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(
        ConfigurationError,
        match=r"signals\.retry_after_seconds, signals\.metrics_enabled and signals\.ready_public",
    ):
        load_runtime_settings("configs/no-signals.yaml", project_tmp)


@pytest.mark.parametrize("signals", ["absent", None, {}, [1]])
def test_the_loader_refuses_a_non_mapping_signals_block(project_tmp: Path, signals: object) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    if signals == "absent":
        del payload["signals"]
    else:
        payload["signals"] = signals
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "bad-signals.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="signals"):
        load_runtime_settings("configs/bad-signals.yaml", project_tmp)


# --- server_workers: a per-process readiness cannot describe N workers ---------------------


@pytest.mark.parametrize(
    ("relative", "section"),
    [
        ("configs/services/embedding.example.yaml", "embedding"),
        ("configs/services/knowledge.example.yaml", "knowledge"),
    ],
)
@pytest.mark.parametrize("workers", [0, 2, 8, -1])
def test_more_than_one_server_worker_is_refused_with_the_named_reason(
    relative: str, section: str, workers: int
) -> None:
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    payload[section]["api"]["server_workers"] = workers
    with pytest.raises(ValidationError) as refused:
        RuntimeSettings.model_validate(payload)
    assert "per-process readiness cannot describe N workers" in str(refused.value)
    assert f"server_workers {workers}" in str(refused.value)


@pytest.mark.parametrize(
    ("relative", "section"),
    [
        ("configs/services/embedding.example.yaml", "embedding"),
        ("configs/services/knowledge.example.yaml", "knowledge"),
    ],
)
def test_one_server_worker_is_accepted(relative: str, section: str) -> None:
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    assert payload[section]["api"]["server_workers"] in (1, None)
    RuntimeSettings.model_validate(payload)


def test_a_replication_double_matches_the_real_answer_shape() -> None:
    # The labelled settings double used by composition tests answers like the real model.
    from tests.support.signal_doubles import signal_settings

    real = load_runtime_settings(STANDALONE, ROOT).settings.replication()
    assert isinstance(real, Replication) and signal_settings().replication().replicable
