"""Configuration of the merged VLM step after the decision-236 fallback was retired (decision 1011).

The step has one backend: the local VLM, or a cloud route that makes no local call. The retired
keys ``claude.escalation.roles.merged_vlm`` and ``claude.escalation.triggers`` are refused by name
and no committed profile carries them. Composition builds the runtime with labelled doubles; no
key is read and no socket is opened (``no_network``).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_settings import ClaudeSettings
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, FakeClient, FakeFactory, paths
from tests.unit.merged_vlm_service_doubles import (
    TARGET,
    TransportDouble,
    oracle,
)
from tests.unit.test_claude_escalation import escalation_raw
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

pytestmark = pytest.mark.usefixtures("no_network")

RETIRED_ROLES = ("merged_vlm", "prompt_enhancement", "verification", "concept_card", "audit")


def test_no_committed_profile_carries_a_retired_escalation_key() -> None:
    seen = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("claude") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "escalation" not in block:
            continue
        seen += 1
        escalation = block["escalation"]
        assert "triggers" not in escalation, path.name
        assert not set(RETIRED_ROLES) & set(escalation.get("roles") or {}), path.name
    assert seen >= 6


@pytest.mark.parametrize("role", RETIRED_ROLES)
def test_a_retired_escalation_role_is_refused_by_name(role: str) -> None:
    raw = escalation_raw(roles=("count",))
    raw["escalation"]["roles"][role] = {"enabled": False}

    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        ClaudeSettings.model_validate(raw)


def test_the_retired_escalation_triggers_are_refused_by_name() -> None:
    raw = escalation_raw(roles=("count",))
    raw["escalation"]["triggers"] = {
        "per_request": {"enabled": False, "repair_attempts": 0},
        "failure_rate_window": {"enabled": False},
    }

    with pytest.raises(ValidationError, match="vlm_backend_fallback_refused"):
        ClaudeSettings.model_validate(raw)


def test_a_profile_omitting_a_kept_role_key_is_refused() -> None:
    # No hidden default: the grant that remains (``count``) is declared explicitly.
    raw = escalation_raw(roles=("count",))
    del raw["escalation"]["roles"]["count"]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", ["true", 1, None, {"enabled": "yes"}, {}])
def test_the_role_switch_must_be_a_strict_boolean(value: Any) -> None:
    raw = escalation_raw(roles=("count",))
    raw["escalation"]["roles"]["count"] = value if isinstance(value, dict) else {"enabled": value}

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def compose(root: Path, raw: dict[str, Any]) -> Any:
    paths(root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    raw["correction"] = None
    without_partial_results(raw)
    loader, factory = DummySecretLoader(), FakeFactory(FakeClient())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        merged_target=TARGET,
        merged_transport=TransportDouble(default=oracle({})),
        claude_client_factory=factory,
        secret_loader=loader,
    )
    # Composition is inert: no credential is read and nothing is sent.
    assert loader.calls == 0 and factory.calls == []
    return runtime


def test_a_committed_profile_with_the_merged_step_on_composes_no_route(project_tmp: Path) -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["merged_vlm"]["mode"] = "on"
    raw["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    runtime = compose(project_tmp / "committed", raw)
    try:
        assert runtime.merged_service is not None and runtime.merged_service.escalation is None
    finally:
        runtime.close()
