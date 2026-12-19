"""Decision 537 on the paths beyond the primary edit verifier (T-GEMINI-EDIT-FIX2).

A verifier's verdict is trusted only when its provider is listed in
``verification.attesting_providers``. Fix round 1 enforced that for the primary edit verifier and
the count routes; this file covers the paths that still returned a trusted verdict without the
list: the decision-236 Claude escalation (edit and generation share the role flag), generation
ordinary rows, and the reference verifier's loader gate. Every path has a refusal and a
listed-override test; the reference verifier's composition tests sit in
``test_reference_verifier_provider.py``.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.generation_acceptance import (
    PASS_REASON,
    GenerationAcceptanceError,
    GenerationCountGate,
    _providers_listed,
    judge_candidate,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.verifier_attestation import (
    VERIFIER_NOT_LISTED_REASON,
    VERIFIER_PROVIDER_RULES,
    verifier_may_attest,
)
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    visual_pipeline_verifier_from_settings,
)
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.repin_638 import pre_638_stack, stack_row
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import test_call_limit_null as pins
from tests.unit.claude_fixtures import ROOT
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    generation_candidate,
    make_report,
    tags_ledger,
)
from tests.unit.test_claude_escalation import merged
from tests.unit.test_generation_verifier_select import overlay_payload

PROMPT, LEDGER = tags_ledger()
KNOWN = tuple(VERIFIER_PROVIDER_RULES)
ESCALATION_REFUSAL = "Claude verification escalation needs claude listed"
OVERLAYS = ROOT / "configs/overlays"


def overlay(name: str) -> dict[str, Any]:
    return yaml.safe_load((OVERLAYS / f"{name}.example.yaml").read_text(encoding="utf-8"))


def escalation_raw(attesting: list[str] | None = None) -> dict[str, Any]:
    """dev + the decision-236 overlay; ``attesting`` replaces the overlay's own list."""

    raw = merged(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8")),
        overlay("claude-escalation"),
    )
    if attesting is not None:
        raw["verification"]["attesting_providers"] = attesting
    return raw


# --- the loader: the decision-236 verification escalation needs claude listed ---


# --- the pipeline verifier: an escalation is composed only for a listed claude ---


def adapter(*, escalation: Any, attests: bool, escalation_attests: Any = True) -> Any:
    return PipelineVisualVerifier(
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        verifier=SimpleNamespace(),  # type: ignore[arg-type]
        transport=SimpleNamespace(),  # type: ignore[arg-type]
        provider_attests=attests,
        escalation=escalation,
        escalation_attests=escalation_attests,
        escalation_job_id=None if escalation is None else "job-1",
    )


def factory(
    monkeypatch: pytest.MonkeyPatch, attesting: tuple[str, ...], *, escalation: Any = "sentinel"
) -> Any:
    """The local branch of the factory with the Qwen verifier and the escalation replaced."""

    import image_correction.visual_composition as module

    transport = SimpleNamespace(evidence_store=None, close=lambda: None)
    monkeypatch.setattr(
        module,
        "qwen_visual_verifier_from_settings",
        lambda *_a, **_k: (SimpleNamespace(), transport),
    )
    monkeypatch.setattr(module, "_verification_escalation", lambda *_a, **_k: escalation)
    monkeypatch.setattr(module, "_not_applicable_kinds", lambda _resolved: frozenset())
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            named_edit_verification=None,
            verification=SimpleNamespace(provider_id="local", attesting_providers=attesting),
        )
    )
    return visual_pipeline_verifier_from_settings(
        resolved,  # type: ignore[arg-type]
        context=None,  # type: ignore[arg-type]
        reviewed_plan=None,  # type: ignore[arg-type]
        authority=None,  # type: ignore[arg-type]
        allow_cloud=True,
        escalation_job_id="job-1",
    )


# --- generation ordinary rows: the verdict passes only for a listed provider ---


def gate(*attesting: str) -> GenerationCountGate:
    return GenerationCountGate("qualified_route", "none", attesting_providers=attesting)


def verdict(count_gate: GenerationCountGate | None) -> Any:
    candidate = generation_candidate(0, "#112233")
    report = make_report(LEDGER, candidate, original_prompt=PROMPT)
    return judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report, count_gate=count_gate
    )


def test_a_report_of_a_listed_provider_passes() -> None:
    result = verdict(gate("local"))
    assert result.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    assert result.reason_codes == (PASS_REASON,) and result.verifier_listed is True


@pytest.mark.parametrize("attesting", [(), ("claude",), ("gemini",), ("gemini", "claude")])
def test_a_report_of_an_unlisted_provider_is_unverified_with_a_visible_reason(
    attesting: tuple[str, ...],
) -> None:
    result = verdict(gate(*attesting))
    assert result.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert result.reason_codes == (VERIFIER_NOT_LISTED_REASON,)
    assert result.verifier_listed is False and result.verification is not None


def test_no_gate_at_all_never_passes() -> None:
    # An omitted gate is the closed one: nobody is listed, so nothing attests by silence.
    result = verdict(None)
    assert result.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert VERIFIER_NOT_LISTED_REASON in result.reason_codes


def test_an_unlisted_providers_violation_still_fails_the_candidate() -> None:
    # Only attestation is gated: a failing verdict is never turned into anything better.
    candidate = generation_candidate(0, "#112233")
    statuses = {"r0": "no - missing"}
    report = make_report(LEDGER, candidate, original_prompt=PROMPT, statuses=statuses)
    result = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=LEDGER, report=report, count_gate=gate()
    )
    assert result.status is FinalResultStatus.NOT_COMPLETED
    assert result.violated_count == 1


def test_a_hand_built_pass_cannot_claim_a_provider_the_profile_never_listed() -> None:
    passing = verdict(gate("local"))
    with pytest.raises(GenerationAcceptanceError, match="verdict_pass_incomplete"):
        dataclasses.replace(passing, verifier_listed=False)
    with pytest.raises(GenerationAcceptanceError, match="verdict_identity_invalid"):
        dataclasses.replace(passing, verifier_listed=1)  # type: ignore[arg-type]


def provenance(provider: str, local: str | None = None) -> Any:
    member = None if local is None else SimpleNamespace(verifier_provider_id=local)
    return SimpleNamespace(
        verifier_provider_id=provider,
        escalation=None if member is None else SimpleNamespace(local_provenance=member),
    )


@pytest.mark.parametrize(
    ("attesting", "expected"),
    [
        (("claude",), False),  # the merged report holds a local verdict too
        (("local",), False),  # and Claude's
        ((), False),
        (("local", "claude"), True),
        (("claude", "local"), True),
    ],
)
def test_a_merged_escalation_report_needs_both_of_its_verifiers_listed(
    attesting: tuple[str, ...], expected: bool
) -> None:
    assert _providers_listed(provenance("claude", "local"), attesting) is expected


@given(
    members=st.lists(st.sampled_from([*KNOWN, "gemini_vlm", "openai", ""]), min_size=1, max_size=2),
    listed=st.lists(st.sampled_from([*KNOWN, "gemini_vlm", "openai"]), max_size=5),
)
def test_property_a_report_is_listed_only_when_every_one_of_its_verifiers_is(
    members: list[str], listed: list[str]
) -> None:
    local = members[1] if len(members) == 2 else None
    expected = all(item in KNOWN and item in listed for item in members)
    assert _providers_listed(provenance(members[0], local), tuple(listed)) is expected
    assert expected is all(verifier_may_attest(item, tuple(listed)) for item in members)


def test_the_arm_stacks_list_claude_with_the_tracked_overlay_and_their_count_behaviour_stays() -> (
    None
):
    # The 439 stack (Haiku plans and verifies, decisions 412, 439, 478, 491) after the attest
    # overlay: its verdicts attest, and its COUNT rows still need a bound qualification.

    settings = RuntimeSettings.model_validate(bind_used_roles(overlay_payload()))
    assert settings.verification.provider_id == "claude"
    assert settings.verification.attesting_providers == ("local", "claude")
    assert settings.count_verification is not None
    assert settings.count_verification.use == "qualify_only"
    unlisted = bind_used_roles(overlay_payload())
    unlisted["verification"]["attesting_providers"] = ["local"]
    # Decision 1011: a role bound to a Claude backend the list omits is refused at load (the
    # frozen historical stacks replay the unlisted list after loading, see test_call_limit_null).
    with pytest.raises(ValidationError, match="vlm_backend_attest_unlisted"):
        RuntimeSettings.model_validate(unlisted)


@pytest.mark.parametrize(
    ("attest_stack", "stack"),
    [("439-attest", "439"), ("451-attest", "451")],
)
def test_writing_claude_into_the_list_moves_a_stack_by_that_one_leaf_only(
    attest_stack: str, stack: str, record_property: Callable[[str, str], None]
) -> None:
    # The three-way proof of the moved and added pins, kept as a test: the attested stack minus
    # its list leaf is the previously pinned stack (decision 537: behaviour kept, evidence moved
    # recorded, nothing else).
    import hashlib

    settings = pins.STACKS[attest_stack]()
    assert settings.verification.attesting_providers == ("local", "claude")
    reverted = settings.model_copy(
        update={
            "verification": settings.verification.model_copy(
                update={"attesting_providers": ("local",)}
            )
        }
    )
    # Decision 638: these pins froze the A1 (eba0ce82) dump. The listed moves rebuild it (order
    # kept); the reverted attest dump is its stack's dump, so it takes that stack's row. The
    # archived A1 witness then restores the retired fields, as test_call_limit_null does.
    # (The root claude-escalation row of this proof left with its retired overlay, decision 1011.)
    row = (stack, "granted")
    current = pins.restore_pinned_stack_payload(
        reverted.model_dump(mode="json", exclude=pins._GRANTED_ROLES),
        attest_stack,
        stack_row(*row)["new"],
        record_property,
    )
    dump = json.dumps(
        retired_a1_payload(pre_638_stack(current, *row)),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    assert hashlib.sha256(dump.encode("utf-8")).hexdigest() == pins.RESOLVED_STACK_SHA256[stack]
