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
from tests.support.vl_binding_history import revert_vl_binding_settings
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


@pytest.mark.parametrize("attesting", [["local"], [], ["gemini"], ["local", "gemini"]])
def test_the_escalation_role_with_claude_unlisted_is_refused_at_load(attesting: list[str]) -> None:
    with pytest.raises(ValidationError, match=ESCALATION_REFUSAL):
        RuntimeSettings.model_validate(escalation_raw(attesting))


@pytest.mark.parametrize("attesting", [["local", "claude"], ["claude", "local"], ["claude"]])
def test_the_escalation_role_loads_with_claude_listed_whichever_list_the_profile_chooses(
    attesting: list[str],
) -> None:
    settings = RuntimeSettings.model_validate(escalation_raw(attesting))
    assert settings.verification.attesting_providers == tuple(attesting)
    assert settings.claude is not None and settings.claude.escalation.allows("verification")


def test_the_shipped_escalation_overlays_write_claude_into_the_list_explicitly() -> None:
    # The decision-236 escalation is an approved attester: the overlay keeps its behaviour and
    # says so (decision 537). The base profile lists local only.
    for name in ("claude-escalation", "claude-merged-escalation"):
        assert overlay(name)["verification"] == {"attesting_providers": ["local", "claude"]}
    base = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert base["verification"]["attesting_providers"] == ["local"]
    assert base["claude"]["escalation"]["roles"]["verification"]["enabled"] is False


def test_the_escalation_role_off_needs_no_claude_in_the_list() -> None:
    raw = escalation_raw(["local"])
    raw["claude"]["escalation"]["roles"]["verification"]["enabled"] = False
    assert RuntimeSettings.model_validate(raw).verification.attesting_providers == ("local",)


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


def test_an_escalation_without_the_claude_listing_is_refused_not_dropped() -> None:
    with pytest.raises(ValueError, match="needs claude listed"):
        adapter(escalation=object(), attests=True, escalation_attests=False)
    built = adapter(escalation=object(), attests=True, escalation_attests=True)
    assert built._escalation is not None


@pytest.mark.parametrize("flag", [None, 1, "yes", 0, ""])
def test_a_non_bool_escalation_verdict_is_refused_at_construction(flag: Any) -> None:
    with pytest.raises(TypeError, match="escalation_attests"):
        adapter(escalation=None, attests=True, escalation_attests=flag)


def test_no_escalation_needs_no_claude_listing() -> None:
    assert adapter(escalation=None, attests=True, escalation_attests=False)._escalation is None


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


def test_the_factory_refuses_a_composed_escalation_while_claude_is_unlisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="needs claude listed"):
        factory(monkeypatch, ("local",))


def test_the_factory_keeps_the_escalation_when_claude_is_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = factory(monkeypatch, ("local", "claude"))
    assert built._escalation == "sentinel" and built._provider_attests is True


def test_the_factory_without_an_enabled_escalation_composes_none_for_any_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = factory(monkeypatch, ("local",), escalation=None)
    assert built._escalation is None and built._provider_attests is True


@given(listed=st.lists(st.sampled_from([*KNOWN, "gemini_vlm", "openai"]), max_size=5))
def test_property_an_escalation_exists_only_for_a_listed_claude(listed: list[str]) -> None:
    with pytest.MonkeyPatch.context() as patch:
        if "claude" not in listed:
            with pytest.raises(ValueError, match="needs claude listed"):
                factory(patch, tuple(listed))
        else:
            built = factory(patch, tuple(listed))
            assert built._escalation == "sentinel"
            assert built._provider_attests is ("local" in listed)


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

    settings = RuntimeSettings.model_validate(overlay_payload())
    assert settings.verification.provider_id == "claude"
    assert settings.verification.attesting_providers == ("local", "claude")
    assert settings.count_verification is not None
    assert settings.count_verification.use == "qualify_only"
    unlisted = overlay_payload()
    unlisted["verification"]["attesting_providers"] = ["local"]
    # An unlisted Claude verifier still loads (the frozen stacks load); its candidates end
    # unverified at run time (see the generation tests above).
    assert RuntimeSettings.model_validate(unlisted).verification.attesting_providers == ("local",)


@pytest.mark.parametrize(
    ("attest_stack", "stack"),
    [("439-attest", "439"), ("451-attest", "451"), ("claude-escalation", None)],
)
def test_writing_claude_into_the_list_moves_a_stack_by_that_one_leaf_only(
    attest_stack: str, stack: str | None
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
    # T-VL-EMBED (decision 558): the older claude-escalation pin below predates the required
    # ``knowledge.image_channel`` key, so only that comparison leaves the key out.
    exclude = (
        pins._GRANTED_ROLES
        if stack is not None
        else {
            **pins._GRANTED_ROLES,
            # A merged ``knowledge`` entry replaces the base one, so it repeats the base
            # ``index.transfer_reader`` exclusion (overwriting it never reproduced the pin).
            "knowledge": {"image_channel": True, "index": {"transfer_reader"}},
        }
    )
    if stack is None:
        # Decision 560: the older pin also predates the VL embedding binding.
        reverted = revert_vl_binding_settings(reverted)
    # Decision 638: these pins froze the A1 (eba0ce82) dump. The listed moves rebuild it (order
    # kept); the reverted attest dump is its stack's dump, so it takes that stack's row. The
    # archived A1 witness then restores the retired fields, as test_call_limit_null does.
    current = pins.restore_pre_672_values(
        reverted.model_dump(mode="json", exclude=exclude), attest_stack
    )
    row = ("claude-escalation", "attest_root") if stack is None else (stack, "granted")
    assert (
        hashlib.sha256(
            json.dumps(current, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        == stack_row(*row)["new"]
    )
    dump = json.dumps(
        retired_a1_payload(pre_638_stack(current, *row)),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    # The root claude-escalation pin before the attest leaf (with the untrusted ledger block);
    # 7bb6770e... on the T-GEMINI-EDIT branch, before T-RETRIEVAL-UNTRUSTED joined it.
    # Decision 540 moved it to 58cd75e5... by the per-role inference table and the 16384 cap alone
    # (the same reversal as test_call_limit_null reproduces 7c077693... exactly).
    previous = "135178b4a4d5c630f52100cd82c66ae6ae315c3dc9a2439bb04c474db69499ac"
    expected = previous if stack is None else pins.RESOLVED_STACK_SHA256[stack]
    assert hashlib.sha256(dump.encode("utf-8")).hexdigest() == expected
