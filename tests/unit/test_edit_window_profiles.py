"""Load-time rules of the edit verifier inside an arm window (decisions 502, 526, 527).

Pre-mortem A01, A06, A16, A18, counterexample 2 and finding 1: which profiles load, which are
refused with which code. The runtime booking is in ``test_edit_arm_verifier``.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.provider_windows import (
    EDIT_ROLE_PLANNER,
    EDIT_ROLE_VERIFIER,
    edit_cloud_refusal,
    window_grants_edit,
)
from image_correction.verification_contracts import verification_relation, verification_trust
from tests.support.cloud_verifier_stack import relative_unverified
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_call_limit_null import STACKS
from tests.unit.test_claude_arm_config import ROOT, overlaid

DIFFERENT_MODEL_OVERLAY = ROOT / "configs/overlays/edit-attest-different-model.example.yaml"

MODEL = "claude-haiku-5-5"
PLANNER_ONLY = ["merged_vlm_primary"]
WITH_VERIFIER = ["merged_vlm_primary", "verification_primary"]
LOCAL_VERIFIER = [{"provider_id": "local", "model_id": "qwen35-2b"}]


def edit_window_raw(
    roles: list[str] | None = None,
    *,
    decision: str = "525",
    verifier: str = "claude",
    attesting: list[str] | None = None,
    concept: bool = False,
) -> dict[str, Any]:
    """dev + the arm overlay, moved to a new (non-legacy) window that names its own roles.

    The Claude edit verifier of decisions 527/528 is written into ``attesting_providers`` here
    (decision 537): an unlisted provider attests nothing, so the approval is explicit.

    A Claude verifier has no local VLM for method B's English-concept call (G2k): the profile
    either runs method B off (the default here) or, with ``concept``, books the call under the
    window's own ``sam_concept`` grant (the caller lists that role).
    """

    raw = copy.deepcopy(overlaid("dev"))
    arm = raw["claude"]["escalation"]["primary_vlm_arm"]
    arm.update(
        authorizing_decision=decision,
        arm_id="edit-test-arm",
        max_window_calls=5,  # plan + repair, two rewrite-check calls, one edit verifier
        granted_roles=WITH_VERIFIER if roles is None else roles,
    )
    # The placer is the arm model, so the listed placement verifier is another one (decision 502).
    add = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
    add["verifiers"] = copy.deepcopy(LOCAL_VERIFIER)
    if verifier == "claude":
        raw["verification"].update(
            provider_id="claude",
            model_id=MODEL,
            protocol="observation_first_v1",
            timeout_seconds=raw["claude"]["request_timeout_seconds"],
            independence_scope="trust_all",
            attesting_providers=["local", "claude"] if attesting is None else attesting,
        )
        if concept:
            sam = raw["count_verification"]["sam"]
            sam.update(concept_provider_id="claude", concept_max_calls_per_job=1)
            # Decision 659: a cloud concept provider and no vlm counter leave no local call.
            raw["count_verification"]["local_vlm"] = None
        else:
            raw = relative_unverified(raw)
    return bind_used_roles(raw)


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


def test_edit_window_rewrite_capacity_refuses_one_short_and_loads_exact_fit() -> None:
    raw = edit_window_raw()
    escalation = raw["claude"]["escalation"]
    arm = escalation["primary_vlm_arm"]
    assert raw["merged_vlm"]["candidate_check"] == "structured_then_vlm"
    assert arm["repair_attempts"] == 1
    assert arm["max_window_calls"] == escalation["budget"]["max_calls_per_job"] == 5
    settings = load(raw)
    assert settings.merged_claude_check_followups("edit") == (1, 0)
    arm["max_window_calls"] = 4
    with pytest.raises(ValidationError, match="rewrite check and configured follow-up calls"):
        load(raw)


def test_a_new_window_that_grants_sam_concept_carries_the_claude_concept_provider() -> None:
    # G2k: the same provider converts method B's English concept inside the window's own grant.
    granted = [*WITH_VERIFIER, "sam_concept"]
    settings = load(edit_window_raw(granted, concept=True))
    sam = settings.count_verification.sam
    assert sam is not None and sam.concept_provider_id == "claude"
    # Refused: the window does not grant the role, or the limit exceeds the per-job budget.
    with pytest.raises(ValidationError, match="sam_concept"):
        load(edit_window_raw(WITH_VERIFIER, concept=True))
    over = edit_window_raw(granted, concept=True)
    over["count_verification"]["sam"]["concept_max_calls_per_job"] = 10**6
    with pytest.raises(ValidationError, match="cannot hold"):
        load(over)


def test_a_window_that_grants_the_edit_verifier_loads_and_opens_the_edit_gate() -> None:
    settings = load(edit_window_raw())
    arm = settings.claude.escalation.primary_vlm_arm
    assert arm.grants_explicitly("verification_primary") and not arm.legacy_window
    assert window_grants_edit(settings, "claude", EDIT_ROLE_VERIFIER) is True
    assert window_grants_edit(settings, "claude", EDIT_ROLE_PLANNER) is True
    assert settings.verification.provider_id == "claude"
    # The profile's gate rungs besides the profile's own Gemini adapter (dev keeps it on).
    settings = load({**edit_window_raw(), "editor": _editor_without_gemini(edit_window_raw())})
    assert edit_cloud_refusal(settings) is None


def _editor_without_gemini(raw: dict[str, Any]) -> dict[str, Any]:
    editor = copy.deepcopy(raw["editor"])
    editor["gemini"]["enabled"] = False
    return editor


def test_a_window_that_does_not_list_the_verifier_refuses_the_claude_verifier_a01() -> None:
    with pytest.raises(ValidationError, match=r"requires claude\.enabled"):
        load(edit_window_raw(PLANNER_ONLY))


@pytest.mark.parametrize("decision", ["412", "429", "439", "451"])
def test_a_legacy_window_never_becomes_an_edit_verification_window(decision: str) -> None:
    # Counterexample 2: the legacy fill lists verification_primary, the profile did not write it.
    raw = edit_window_raw(decision=decision)
    # A legacy window refuses an explicit list that differs from its fixed grants; drop the key so
    # the loader fills it, which is exactly what the committed overlays do.
    del raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"]
    raw["claude"]["escalation"]["primary_vlm_arm"]["arm_id"] = STACKS[
        decision
    ]().claude.escalation.primary_vlm_arm.arm_id
    with pytest.raises(ValidationError, match=r"requires claude\.enabled"):
        load(raw)


def test_the_evaluation_verifier_beside_a_declared_arm_stays_refused_a18() -> None:
    raw = edit_window_raw()
    raw["claude"]["roles"]["verification"]["enabled"] = True
    with pytest.raises(ValidationError, match="claude_verifier_beside_primary_arm"):
        load(raw)


@pytest.mark.parametrize("spelling", ["Claude", "claude ", "CLAUDE", "claude-api", "", "gemini"])
def test_a_misspelt_retired_or_adapterless_verifier_provider_is_refused_a06_a16(
    spelling: str,
) -> None:
    raw = edit_window_raw()
    raw["verification"]["provider_id"] = spelling
    with pytest.raises(ValidationError):
        load(raw)


# --- finding 1: decision 502 under an arm window ----------------------------------------------


def test_a_new_window_refuses_the_arm_model_as_the_listed_placement_verifier() -> None:
    raw = edit_window_raw()
    raw["correction"]["review"]["automatic_add"]["post_edit_verification"]["verifiers"] = [
        {"provider_id": "claude", "model_id": MODEL}
    ]
    with pytest.raises(ValidationError, match="must differ from the model that placed"):
        load(raw)


def test_the_arm_model_is_refused_under_its_nfkc_and_case_variants_too() -> None:
    raw = edit_window_raw()
    block = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
    block["verifiers"] = [{"provider_id": "claude", "model_id": "Claude-Haiku-5-5"}]
    # The model id grammar is lowercase; the loader refuses the variant before the 502 check.
    with pytest.raises(ValidationError):
        load(raw)


def test_a_new_window_still_loads_with_an_independent_listed_verifier() -> None:
    assert load(edit_window_raw()).correction is not None


# --- decision 528: the same configured VLM may plan and attest, labelled "same model" ----------


def test_an_ordinary_edit_by_the_same_model_is_trusted_but_labelled_same_model_a08() -> None:
    settings = load(edit_window_raw())
    scope = settings.verification.independence_scope
    relation = verification_relation("claude", MODEL, "claude", MODEL)
    assert scope == "trust_all" and relation == "same_model"
    assert verification_trust(relation, scope) is True
    # Trusted by the profile's choice, never reported as independent evidence.
    assert verification_trust(relation, "model") is False
    assert verification_trust(relation, "provider") is False
    assert verification_trust("different_provider", "provider") is True


def test_the_attest_different_model_overlay_loads_and_changes_only_the_trust_scope() -> None:
    overlay = yaml.safe_load(DIFFERENT_MODEL_OVERLAY.read_text(encoding="utf-8"))
    # 81730098 (G9c) made the qualification block and the verification size limits required, so the
    # fragment carries them beside the scope; only the scope may differ from the loaded profile.
    assert set(overlay) == {"qualification", "verification"}
    assert overlay["verification"]["independence_scope"] == "model"
    raw = edit_window_raw()
    before = load(raw)
    # A fragment never states the missed-sample limit (HARNESS-1): the merge keeps the base's.
    assert set(overlay["qualification"]) == set(raw["qualification"]) - {
        "max_consecutive_missed_samples"
    }
    raw["qualification"].update(overlay["qualification"])
    raw["verification"].update(overlay["verification"])
    after = load(raw)
    assert after.verification.independence_scope == "model"
    assert before.verification.model_dump() | {"independence_scope": "model"} == (
        after.verification.model_dump()
    )
    assert before.qualification == after.qualification
    # The edit gate does not read the scope: the window still grants both edit roles.
    assert window_grants_edit(after, "claude", EDIT_ROLE_VERIFIER) is True


@pytest.mark.parametrize("scope", ["Model", "any", "", "trust_all ", None])
def test_an_unknown_independence_scope_is_refused(scope: object) -> None:
    raw = edit_window_raw()
    raw["verification"]["independence_scope"] = scope
    with pytest.raises(ValidationError):
        load(raw)


def test_a_missing_independence_scope_is_refused() -> None:
    raw = edit_window_raw()
    del raw["verification"]["independence_scope"]
    with pytest.raises(ValidationError):
        load(raw)


@pytest.mark.parametrize("name", ["412", "429", "439", "451"])
def test_the_shipped_legacy_stacks_keep_their_haiku_listing_and_load(name: str) -> None:
    # The byte-pinned stacks list the Haiku verifier beside a Haiku arm; runtime placement
    # judgement refuses that pairing, so it never attests (task file: decision for the PM).
    arm = STACKS[name]().claude.escalation.primary_vlm_arm
    assert arm.legacy_window is True
