"""Decision 1011. Dynamic VLM rosters respect each role's declared capacity."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_audit import image_limited_judge
from image_correction.generation_reference_verification import verify_generation_references
from image_correction.vlm_backends import (
    CODE_CAPABILITY,
    VlmBackendDefinition,
    backend_image_refusal,
)
from tests.unit import test_auto_reference_audit as edit
from tests.unit import test_generation_enhancement as enhancement
from tests.unit import test_generation_identity_judge as identity
from tests.unit import test_generation_reference_second_look as look
from tests.unit import test_generation_reference_verification as references


def backend(limit: int) -> VlmBackendDefinition:
    return VlmBackendDefinition.model_validate(
        {
            "provider": "local",
            "model_id": "reader",
            "connection": "vision",
            "capabilities": {
                "image_input": limit > 0,
                "max_images": limit,
                "structured_output": "json_schema",
            },
        }
    )


@given(st.integers(min_value=0), st.integers(min_value=0))
def test_image_capacity_is_inclusive_for_any_roster(limit: int, count: int) -> None:
    assert backend_image_refusal(backend(limit), count) == (
        CODE_CAPABILITY if count > limit else None
    )


@pytest.mark.parametrize("limit", [1, 2])
def test_reference_groups_are_refused_before_charging_the_provider(limit: int) -> None:
    bundle, images, ledger = references.retrieved()
    verifier = references.ScriptedVerifier()
    result = verify_generation_references(
        verifier,
        bundle=bundle,
        images=images,
        request_text=references.PAIR,
        ledger=ledger,
        ledger_trusted=True,
        bound_ledger_sha256=ledger.sha256,
        settings=references.SETTINGS,
        owner_run_id="job-1",
        remaining_seconds=lambda: 60.0,
        backend=backend(limit),
    )
    record = result.bundle.reference_verification
    assert record is not None
    if limit == 1:
        references.assert_unavailable(result, CODE_CAPABILITY)
        assert record.calls == 0 and not verifier.calls
    else:
        assert result.status == "verified" and record.calls == len(verifier.calls) == 2


@pytest.mark.parametrize("limit", [1, 2])
def test_second_look_counts_the_candidate_before_charging(limit: int) -> None:
    provider = look.ScriptedLook()
    stage = replace(look._stage(provider), backend=backend(limit))
    budget = look.SecondLookBudget.start(stage.settings)
    (reading,) = look._ask(stage, [look._row()], budget=budget)
    if limit == 1:
        assert reading.failure == CODE_CAPABILITY and reading.call is None
        assert budget.calls == 0 and not provider.calls
    else:
        assert reading.failure is None and budget.calls == len(provider.calls) == 1


@pytest.mark.parametrize("limit", [2, 3])
def test_identity_counts_candidate_and_both_references(limit: int) -> None:
    provider = identity.Provider()
    route = replace(
        identity.route_for(provider, settings=identity.judge_settings()), backend=backend(limit)
    )
    evidence = identity.judge(identity.bind(route))
    assert evidence.judge is not None
    if limit == 2:
        assert evidence.judge.failures == (CODE_CAPABILITY,)
        assert evidence.judge.calls == 0 and not provider.calls
    else:
        assert evidence.judge.calls == len(provider.calls) == 1


@pytest.mark.parametrize("limit", [1, 2])
def test_edit_audit_counts_source_without_dropping_a_reference(limit: int) -> None:
    calls = []

    def probe(**kwargs: Any) -> tuple[str, str]:
        calls.append(len(kwargs["images"]))
        raise RuntimeError("test-only provider failure")

    run = edit._audit(image_limited_judge(probe, backend(limit)), edit._items(1))
    assert not run.replies
    assert calls == ([] if limit == 1 else [2])


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [0, 1, 2])
async def test_enhancer_refuses_before_leasing_or_sending_a_partial_roster(limit: int) -> None:
    harness = enhancement.GenHarness(
        enhancement.collar_script(bindings=enhancement.COLLAR_BINDINGS), max_reference_images=2
    )
    harness.enhancer._backend = backend(limit)
    refs = (enhancement.attachment(1), enhancement.attachment(2))
    result = await harness.run(references=refs)
    if limit < 2:
        assert result.lineage["reason"] == CODE_CAPABILITY
        assert not harness.calls and harness.entered == 0
    else:
        assert harness.calls[0]["images"] == refs
        assert result.enhanced_prompt == enhancement.COLLAR_TEXT
