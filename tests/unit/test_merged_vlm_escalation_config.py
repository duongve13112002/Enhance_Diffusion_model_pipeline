"""Configuration of the merged VLM Claude escalation role (R3-MERGED-VLM M4).

Pre-mortem catalogue ``.tmp/agy-work/m4-pm/REVIEW.md`` (decision 130), class 6 (configuration)
and 1.2/1.3 (composition). The role key ``claude.escalation.roles.merged_vlm`` is a required
profile value: every committed profile carries it off, the new overlay turns it on, and each
cross-field rule has a refusal test. Composition builds the runtime with labelled doubles; no key
is read and no socket is opened (``no_network``).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_merged_escalation import ClaudeMergedEscalation
from image_correction.claude_settings import ClaudeSettings
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import DEMO_STORE_READER_OVERLAY
from tests.unit.claude_fixtures import ROOT, DummySecretLoader, FakeClient, FakeFactory, paths
from tests.unit.merged_vlm_service_doubles import (
    TARGET,
    TransportDouble,
    oracle,
)
from tests.unit.test_claude_escalation import escalation_raw, merged
from tests.unit.test_requirement_runtime import _unused_async_qwen_context, _unused_qwen_context

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/claude-merged-escalation.example.yaml"
# Mode on needs the concept client block (R3-CONCEPT-WIRING), which only this overlay carries.
CONCEPTS_OVERLAY = ROOT / "configs/overlays/merged-concepts.example.yaml"
ROUTE_A_OVERLAY = ROOT / "configs/overlays/route-a-generation.example.yaml"
PLANNER_EFFORT_OVERLAY = ROOT / "configs/overlays/planner-effort-ab.example.yaml"
FOLD_CHECK_OVERLAY = ROOT / "configs/overlays/haiku-planner-fold-check.example.yaml"
LMF_OVERLAYS = (
    ROOT / "configs/overlays/haiku-planner-lmf1.example.yaml",
    ROOT / "configs/overlays/haiku-planner-lmf2.example.yaml",
    ROOT / "configs/overlays/haiku-planner-lmf3.example.yaml",
)
H200_RETRIEVAL_SECONDS = 20.0


def overlaid(profile_name: str, *, with_concepts: bool = True) -> dict[str, Any]:
    base = yaml.safe_load((ROOT / f"configs/{profile_name}.yaml").read_text(encoding="utf-8"))
    if with_concepts:
        base = merged(base, yaml.safe_load(CONCEPTS_OVERLAY.read_text(encoding="utf-8")))
    return merged(base, yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))


def roles(raw: dict[str, Any]) -> dict[str, Any]:
    return raw["claude"]["escalation"]["roles"]


# ----------------------------------------------------------------------------- the profiles


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_the_overlay_applies_to_each_committed_profile(name: str) -> None:
    settings = RuntimeSettings.model_validate(overlaid(name))

    claude = settings.claude
    assert claude is not None and claude.enabled and settings.policy.allow_cloud
    escalation = claude.escalation
    assert escalation.allows("merged_vlm") and escalation.allows("verification")
    assert not escalation.allows("planner") and not escalation.allows("prompt_enhancement")
    assert not escalation.allows("audit") and not escalation.allows("count")
    assert escalation.triggers.per_request.repair_attempts == 1
    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"


def test_every_committed_profile_with_a_claude_block_declares_the_role_off() -> None:
    seen = 0
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        if "overlays" in path.parts and path.name in {
            OVERLAY.name,
            # A fragment applied after the arm overlay (R3-GEN-VERIFIER-SELECT), not a profile.
            "claude-haiku-primary-verifier.example.yaml",
            # A fragment applied last (R3-PCR2-MEASURE): it opens window 451 and carries no role.
            "route-a-measurement.example.yaml",
        }:
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("claude") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "escalation" not in block:
            continue
        seen += 1
        if path == ROUTE_A_OVERLAY:
            # A fragment applied after the arm overlays (R3-ROUTE-A-W2): only the per-job budget,
            # so it carries no role switch at all (and therefore never turns this role on).
            assert set(block["escalation"]) == {"budget"}
            continue
        if path.name == DEMO_STORE_READER_OVERLAY and path.parent.name == "overlays":
            # The laptop demo fragment (decisions 655, 658; added by 1e137c43): the escalation is
            # off and only the planner role is named, so merged_vlm is never switched on by it.
            assert block["escalation"]["enabled"] is False
            assert block["escalation"]["roles"] == {"planner": {"enabled": False}}
            continue
        if path in {
            ROOT / "configs/overlays/c11-haiku-laptop-gen.example.yaml",
            ROOT / "configs/overlays/c11-haiku-laptop-edit.example.yaml",
        }:
            # Decision 706 (97bf3787) and its edit twin (decision 712): the C11 Haiku laptop
            # fragment keeps the whole escalation off
            # (no local member, no decision-236 route); the exact block is the row, so the merged
            # role is neither switched on nor inherited as on from it.
            assert block["escalation"] == {
                "enabled": False,
                "roles": {"planner": {"enabled": False}},
                "triggers": {"per_request": {"enabled": False, "repair_attempts": 0}},
            }
            continue
        if path.name in {"haiku-lmf691.example.yaml", "local-2b-lmf691.example.yaml"}:
            # Decision 693 measurement overlays: the escalation is off and only the planner role
            # is named, so the merged role is never switched on (or inherited as on) from them.
            assert block["escalation"]["enabled"] is False
            assert set(block["escalation"]["roles"]) == {"planner"}
            assert block["escalation"]["roles"]["planner"] == {"enabled": False}
            continue
        if path in {PLANNER_EFFORT_OVERLAY, FOLD_CHECK_OVERLAY, *LMF_OVERLAYS}:
            # A fragment applied onto the evaluation profile (T-PLANNER-EFFORT, decision 540;
            # the T-FOLD-ADOPT Haiku-planner overlay, decision 570, and the T-LANG-MODEL-FIRST
            # experiment overlays, decision 563, are the same shape): it
            # switches the whole escalation off and declares no escalation roles, so the merged
            # role can neither be on nor be silently inherited as on from it.
            assert block["escalation"] == {"enabled": False}
            continue
        switch = block["escalation"]["roles"].get("merged_vlm")
        assert switch == {"enabled": False}, path.name
    assert seen >= 6


def test_the_overlay_is_a_fragment_not_a_profile() -> None:
    raw = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))

    assert "schema_version" not in raw and "profile" not in raw
    assert set(raw) == {"policy", "verification", "merged_vlm", "claude", "qualification"}


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_the_overlay_enables_model_first_planning_without_a_concept_client(name: str) -> None:
    raw = overlaid(name, with_concepts=False)
    assert raw["merged_vlm"]["mode"] == "on" and "concepts" not in raw["merged_vlm"]
    assert RuntimeSettings.model_validate(raw).merged_vlm.mode == "on"


# ----------------------------------------------------------------------------- refusals


def test_the_role_without_the_merged_step_is_refused_at_load() -> None:
    # Catalogue 6.1: the switch would otherwise be silently ignored.
    raw = overlaid("dev")
    raw["merged_vlm"]["mode"] = "off"
    # The concept rule demands a null block when the step is off; it must not mask this refusal.

    with pytest.raises(ValidationError, match=r"merged_vlm requires merged_vlm\.mode on"):
        RuntimeSettings.model_validate(raw)


def test_the_role_without_a_merged_block_is_refused_at_load() -> None:
    raw = overlaid("dev")
    raw["merged_vlm"] = None

    with pytest.raises(ValidationError, match=r"merged_vlm requires merged_vlm\.mode on"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("role", ["planner", "prompt_enhancement"])
def test_the_merged_step_refuses_the_roles_it_replaces(role: str) -> None:
    # Catalogue 6.2.
    raw = overlaid("dev")
    roles(raw)[role]["enabled"] = True

    with pytest.raises(ValidationError, match="must be off"):
        RuntimeSettings.model_validate(raw)


def test_the_role_refuses_a_cloud_planner_beside_it() -> None:
    raw = overlaid("dev")
    raw["claude"]["roles"]["planner_primary"]["enabled"] = True

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_role_needs_cloud_policy() -> None:
    raw = overlaid("dev")
    raw["policy"]["allow_cloud"] = False

    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_profile_omitting_the_role_key_is_refused() -> None:
    # Catalogue 6.3: no hidden default; the key is declared explicitly.
    raw = escalation_raw(roles=("merged_vlm",))
    del raw["escalation"]["roles"]["merged_vlm"]

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", ["true", 1, None, {"enabled": "yes"}, {}])
def test_the_role_switch_must_be_a_strict_boolean(value: Any) -> None:
    raw = escalation_raw(roles=("merged_vlm",))
    raw["escalation"]["roles"]["merged_vlm"] = (
        value if isinstance(value, dict) else {"enabled": value}
    )

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_a_repair_without_the_per_request_trigger_is_refused() -> None:
    # Catalogue 6.4.
    raw = escalation_raw(roles=("merged_vlm",), per_request=False)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1

    with pytest.raises(ValidationError, match="repair"):
        ClaudeSettings.model_validate(raw)


def test_a_job_cap_that_cannot_hold_the_call_and_its_repair_is_refused() -> None:
    # Catalogue 2.3: one call reserves 1 + sdk_max_retries attempts.
    raw = escalation_raw(roles=("merged_vlm",), max_calls_per_job=3)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    raw["sdk_max_retries"] = 1

    with pytest.raises(ValidationError, match="cannot hold the merged_vlm call and its repair"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("repair", "retries", "per_job", "ok"),
    [
        (1, 0, 2, True),
        (1, 0, 1, False),
        (0, 0, 1, True),
        (1, 1, 4, True),
        (1, 1, 3, False),
        (0, 1, 2, True),
        (0, 2, 3, True),
        (1, 2, 5, False),
        (1, 2, 6, True),
    ],
)
def test_the_job_cap_must_hold_the_call_and_its_allowed_repair(
    repair: int, retries: int, per_job: int, ok: bool
) -> None:
    raw = escalation_raw(roles=("merged_vlm",), max_calls_per_job=per_job)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = repair
    raw["sdk_max_retries"] = retries

    if ok:
        assert ClaudeSettings.model_validate(raw).escalation.allows("merged_vlm")
    else:
        with pytest.raises(ValidationError, match="cannot hold"):
            ClaudeSettings.model_validate(raw)


def test_the_role_off_keeps_the_job_cap_unconstrained_by_the_repair() -> None:
    raw = escalation_raw(roles=("verification",), max_calls_per_job=1)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 0

    assert not ClaudeSettings.model_validate(raw).escalation.allows("merged_vlm")


# ----------------------------------------------------------------------------- composition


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


def test_the_role_switch_decides_whether_the_merged_service_has_a_route(
    project_tmp: Path,
) -> None:
    # Catalogue 6.5 (dispatch toggle): on -> a ClaudeMergedEscalation, off -> none.
    on = compose(project_tmp / "on", overlaid("dev"))
    try:
        assert isinstance(on.merged_service.escalation, ClaudeMergedEscalation)
        assert on.merged_service.escalation.repair_attempts == 1
    finally:
        on.close()
    raw = overlaid("dev")
    roles(raw)["merged_vlm"]["enabled"] = False
    off = compose(project_tmp / "off", raw)
    try:
        assert off.merged_service is not None and off.merged_service.escalation is None
    finally:
        off.close()


def test_a_committed_profile_with_the_merged_step_on_composes_no_route(project_tmp: Path) -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["merged_vlm"]["mode"] = "on"
    runtime = compose(project_tmp / "committed", raw)
    try:
        assert runtime.merged_service is not None and runtime.merged_service.escalation is None
    finally:
        runtime.close()


def test_the_repair_allowance_reaches_the_route(project_tmp: Path) -> None:
    raw = overlaid("dev")
    raw["claude"]["escalation"]["triggers"]["per_request"]["repair_attempts"] = 0
    runtime = compose(project_tmp / "norepair", raw)
    try:
        assert runtime.merged_service.escalation.repair_attempts == 0
    finally:
        runtime.close()


def test_the_per_request_switch_reaches_the_route(project_tmp: Path) -> None:
    raw = overlaid("dev")
    triggers = raw["claude"]["escalation"]["triggers"]
    triggers["per_request"] = {"enabled": False, "repair_attempts": 0}
    runtime = compose(project_tmp / "window-only", raw)
    try:
        route = runtime.merged_service.escalation
        assert route is not None and route.per_request is False
    finally:
        runtime.close()
