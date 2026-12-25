"""Decision 896 c named Route A admission on synthetic profiles and a transport double."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_arm_manifest import (
    load_named_primary_manifest,
    named_primary_manifest_document,
    parse_named_primary_manifest,
)
from image_correction.claude_call_ledger import claude_window_budget_hash
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import CLAUDE_CONCEPT_SELECT_ROLE as ROLE
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.requirement_ledger import PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_provider import route_a_provider_from_registry
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.route_a_doubles import controller_for, overlay_values, same
from tests.unit.test_named_generation_verifier import raw_profile

pytestmark = pytest.mark.usefixtures("no_network")
REGISTERED = "a" * 64
MANIFEST = "configs/named-concept-selection.json"


def _document(decision: str = "901", cap: int = 3) -> dict[str, Any]:
    raw = raw_profile()
    claude = raw["claude"]
    ledger = claude["ledger"]
    ledger["named_escalation_role_limits"][ROLE] = cap + 1
    ledger["named_escalation_role_limits"]["reference_verify_primary"] -= cap + 1
    named = claude["escalation"]["named_primary_roles"]
    named.update(
        authorizing_decision=decision,
        job_manifest_path=MANIFEST,
        concept_select_max_calls_per_job=cap,
    )
    named["granted_roles"].append(ROLE)
    selection = overlay_values()
    selection.update(
        model_id=claude["escalation"]["model_id"],
        max_calls_per_job=cap,
        window_key=decision,
        call_timeout_seconds=1.0,
        pool_timeout_seconds=1.0,
        pool_retry_interval_seconds=0.5,
        catalogue_wait_seconds=2.0,
        stage_seconds=15,
    )
    # The caller must outlast this profile's own pool service (KNOWPRIME) and one build of its
    # catalogue (decision 1075).
    raw["knowledge"]["concept_pool"].update(pool_seconds=0.5, catalogue_build_seconds=2.0)
    raw["merged_vlm"]["mode"] = "off"
    raw["generation_pipeline"]["retrieval"].update(
        catalogue_required=True, concept_selection=selection
    )
    raw["generation_pipeline"]["deadlines"]["retrieval_seconds"] -= selection["stage_seconds"]
    return bind_used_roles(raw)


@given(
    decision=st.integers(min_value=1, max_value=999_999), cap=st.integers(min_value=1, max_value=4)
)
def test_named_selection_uses_the_configured_window_and_cap(decision: int, cap: int) -> None:
    settings = RuntimeSettings.model_validate(_document(str(decision), cap))
    assert settings.claude is not None and settings.generation_pipeline is not None
    grant = settings.claude.escalation.named_primary_roles
    selector = settings.generation_pipeline.retrieval.concept_selection
    assert grant is not None and selector is not None
    assert selector.window_key == grant.authorizing_decision == str(decision)
    assert settings.named_generation_call_demand()["escalation", ROLE] == cap


@pytest.mark.parametrize(
    ("key", "value", "message"),
    (
        ("window_key", "902", "authorizing_decision"),
        ("model_id", "claude-other", "escalation model"),
        ("arm_role", "reference_verify_primary", "stage role"),
        ("max_calls_per_job", None, "cap must match the named grant"),
        ("max_calls_per_job", 2, "cap must match the named grant"),
    ),
)
def test_named_selection_refuses_a_different_selector_identity(
    key: str, value: object, message: str
) -> None:
    raw = _document()
    raw["generation_pipeline"]["retrieval"]["concept_selection"][key] = value
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("missing", "message"),
    (
        ("grant", ROLE),
        ("lifetime ceiling", ROLE),
        ("job cap", "concept_select_max_calls_per_job"),
        ("retrieval room", "concept selection and reference checks"),
        ("rewrite room", "capacity cannot hold rewrite"),
    ),
)
def test_named_selection_refuses_missing_capacity(missing: str, message: str) -> None:
    raw = _document()
    claude = raw["claude"]
    named = claude["escalation"]["named_primary_roles"]
    limits = claude["ledger"]["named_escalation_role_limits"]
    if missing == "grant":
        named["granted_roles"].remove(ROLE)
        named.pop("concept_select_max_calls_per_job")
        limits[ROLE] = 0
    elif missing == "lifetime ceiling":
        limits[ROLE] = 0
    elif missing == "job cap":
        named.pop("concept_select_max_calls_per_job")
    elif missing == "retrieval room":
        claude["escalation"]["budget"]["max_calls_per_job"] = 4
    else:
        claude["escalation"]["budget"]["max_calls_per_job"] = 5
    with pytest.raises(ValidationError, match=message):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_named_selection_loads_manifest_and_books_three_calls(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = _document()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude is not None
    manifest = named_primary_manifest_document("901", [("generate", REGISTERED)], settings.claude)
    raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = hashlib.sha256(
        manifest
    ).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude is not None and settings.generation_pipeline is not None
    controller, ledger, _ = controller_for(
        project_tmp, *(same("C1", of=1) for _ in range(3)), configured=settings.claude
    )
    resolved = resolve_runtime_settings(settings, project_tmp)
    target = project_tmp / MANIFEST
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(manifest)
    monkeypatch.setattr(
        "image_correction.claude_escalation.escalation_controller_from_settings",
        lambda *_args, **_kw: controller,
    )
    selector = settings.generation_pipeline.retrieval.concept_selection
    assert selector is not None
    provider = route_a_provider_from_registry(resolved, selector, ledger=ledger)
    assert provider.arm is not None and provider.arm.window_decision == "901"
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256=REGISTERED) is None
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256="b" * 64)
    assert provider.admission_refusal(allow_cloud=False, original_prompt_sha256=REGISTERED)

    async def book(index: int, cap: int) -> None:
        await provider.complete(
            ProviderRequest(
                await provider.call_id("job", str(index)),
                selector.prompt_id,
                "classify the concept",
                "query and candidate",
                {"type": "object"},
            ),
            dict,
            job_id="job",
            deadline=asyncio.get_running_loop().time() + 5,
            role_cap=cap,
            seen=ReplyCapture(),
        )

    with pytest.raises(ProviderSetupError, match="cap differs"):
        await book(0, 4)
    for index in range(3):
        await book(index, 3)
    with pytest.raises(PlannerProviderError) as refusal:
        await book(3, 3)
    assert not refusal.value.request_sent
    assert refusal.value.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    assert await provider.reservations("job") == 3
    assert ledger.named_role_remaining(ROLE) == 1

    previous_digest = claude_window_budget_hash(settings.claude.ledger)
    changed = _document(cap=2)
    changed["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = hashlib.sha256(
        manifest
    ).hexdigest()
    alternate = RuntimeSettings.model_validate(changed).claude
    assert alternate is not None
    assert previous_digest != claude_window_budget_hash(alternate.ledger)
    with pytest.raises(ClaudeSetupError):
        parse_named_primary_manifest(manifest, alternate)
    changed["claude"]["ledger"] = raw["claude"]["ledger"]
    cap_only = RuntimeSettings.model_validate(changed).claude
    assert cap_only is not None and claude_window_budget_hash(cap_only.ledger) == previous_digest
    with pytest.raises(ClaudeSetupError):
        parse_named_primary_manifest(manifest, cap_only)
    target.write_bytes(manifest + b" ")
    with pytest.raises(ClaudeSetupError):
        load_named_primary_manifest(resolved.project_paths, settings.claude)
