"""T-VLM-GAPS-1B (decision 555): the provider of three VLM roles is a validated profile value.

Roles: the generation reference verifier, the model-memory confirmers and the SAM English-concept
call. Fail-closed allowlist invariant under test: a role reaches a cloud provider only when the
provider is spelled exactly, the role's stage (``gemini``) or arm role (``claude``) is granted in
the window that books it, the cloud policy holds, an image-bearing role has image transport with
room, the role's per-job limit fits every limit above it (``null`` fits only an unlimited one), a
verdict-bearing role lists its provider in ``verification.attesting_providers`` (decision 537) and
a count route that attests through a cloud translator lists that translator's provider too
(decision 564). Every other state is refused at load
with its own message; ``local`` needs none of that. CPU only: no key is read, no socket opened.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.gemini_vlm_settings import (
    GEMINI_MODEL_MEMORY_STAGE,
    GEMINI_REFERENCE_VERIFY_STAGE,
    GEMINI_SAM_CONCEPT_STAGE,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_claude_arm_config import overlaid
from tests.unit.test_gemini_edit_profiles import MODEL, edit_raw, with_path
from tests.unit.test_model_memory_config import confirmer, memory_block
from tests.unit.test_reference_verifier_provider import payload as claude_reference_payload

pytestmark = pytest.mark.usefixtures("no_network")

REFERENCE = "generation_pipeline.retrieval.reference_verification"
MEMORY = "generation_pipeline.model_memory_pass"
SAM = "count_verification.sam"
SAM_ROLE = "sam_concept"
# Test-only qualification values of the tiny sam route here (the committed profiles use route none).
QUALIFICATION = {
    "set_sha256": "1" * 64,
    "min_cases": 1,
    "max_false_attestations": 0,
    "min_attested_positive_rate": 0.1,
    "confidence": 0.95,
    "report_path": None,
}


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(bind_used_roles(copy.deepcopy(raw)))


def refused(raw: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        load(raw)


def with_window(raw: dict[str, Any], stage: str, *, images: bool = True) -> dict[str, Any]:
    """Add the enabled ``gemini_vlm`` window of the edit overlay, listing only ``stage``.

    The edit stages themselves are not used here (they exclude an enabled generation pipeline), so
    only the window, the approved model and the cloud policy are taken from the overlay profile.
    """

    window = copy.deepcopy(edit_raw()["gemini_vlm"])
    window.pop("edit_planner", None)
    window["stages"] = [stage]
    window["stage_limits"] = {stage: 50}
    window["max_calls_per_job"] = 6
    if not images:
        window["send_images"] = False
        window["images"] = None
    raw["gemini_vlm"] = window
    raw["gemini"] = copy.deepcopy(edit_raw()["gemini"])
    raw["policy"]["allow_cloud"] = True
    raw["verification"]["attesting_providers"] = ["local", "gemini"]
    return raw


def other_stage(raw: dict[str, Any]) -> dict[str, Any]:
    """The window lists another valid stage instead of the one the role needs."""

    raw = copy.deepcopy(raw)
    raw["gemini_vlm"]["stages"] = ["concept_select"]
    raw["gemini_vlm"]["stage_limits"] = {"concept_select": 50}
    return raw


def committed_dev() -> dict[str, Any]:
    import yaml

    from tests.unit.claude_fixtures import ROOT

    return yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 1. the reference verifier


def reference_raw(**block: Any) -> dict[str, Any]:
    """dev + the Gemini edit window with the reference verifier on ``gemini`` (stage granted)."""

    raw = with_window(committed_dev(), GEMINI_REFERENCE_VERIFY_STAGE)
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    next(iter(pipeline["generators"].values()))["client"]["request"]["mode"] = "qualification"
    pipeline["retrieval"]["reference_verification"].update(
        {"provider_id": "gemini", "max_calls_per_job": 3, **block}
    )
    return raw


def reference_of(settings_: RuntimeSettings) -> Any:
    assert settings_.generation_pipeline is not None
    return settings_.generation_pipeline.retrieval.reference_verification


def test_a_gemini_reference_verifier_loads_from_the_profile() -> None:
    block = reference_of(load(reference_raw()))
    assert (block.provider_id, block.max_calls_per_job) == ("gemini", 3)


@pytest.mark.parametrize("limit", [1, 2, 6])
def test_a_non_default_reference_call_limit_is_taken_from_the_profile(limit: int) -> None:
    assert reference_of(load(reference_raw(max_calls_per_job=limit))).max_calls_per_job == limit


def test_an_unlimited_reference_limit_needs_an_unlimited_window() -> None:
    raw = reference_raw(max_calls_per_job=None)
    refused(raw, "cannot hold the per-job limit")
    window = raw["gemini_vlm"]
    window["max_calls_per_job"] = None
    window["max_calls_per_day"] = None
    window["max_calls_per_key_per_day"] = None
    window["stage_limits"] = dict.fromkeys(window["stage_limits"])
    window["window"]["max_window_calls"] = None
    assert reference_of(load(raw)).max_calls_per_job is None


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda r: other_stage(r), "lists reference_verify exactly when"),
        (lambda r: with_path(r, "policy.allow_cloud", False), "allow_cloud"),
        (lambda r: with_path(r, "gemini_vlm.send_images", False), "send_images"),
        (lambda r: with_path(r, "gemini_vlm.images.max_images_per_call", 1), "room for 2 image"),
        (lambda r: with_path(r, f"{REFERENCE}.max_calls_per_job", 7), "cannot hold the per-job"),
        (lambda r: with_path(r, "gemini_vlm.max_calls_per_job", 2), "cannot hold the per-job"),
        (lambda r: with_path(r, "verification.attesting_providers", ["local"]), "must be listed"),
        (lambda r: with_path(r, "verification.attesting_providers", ["local", "claude"]),
         "must be listed"),
        (lambda r: with_path(r, f"{REFERENCE}.provider_id", "local"), "lists reference_verify"),
        (lambda r: with_path(r, f"{REFERENCE}.mode", "off"), "lists reference_verify"),
        (lambda r: with_path(r, f"{REFERENCE}.provider_id", "Gemini"), "provider_id"),
        (lambda r: with_path(r, f"{REFERENCE}.provider_id", "gemini "), "provider_id"),
        (lambda r: with_path(r, f"{REFERENCE}.max_calls_per_job", 0), "max_calls_per_job"),
        (lambda r: with_path(r, f"{REFERENCE}.max_calls_per_job", True), "max_calls_per_job"),
        (lambda r: with_path(r, f"{REFERENCE}.max_calls_per_job", "3"), "max_calls_per_job"),
    ],
    ids=[
        "stage-not-granted",
        "cloud-forbidden",
        "no-image-transport",
        "no-room-for-the-references",
        "cap-above-the-stage-limit",
        "cap-above-the-window-job-cap",
        "gemini-not-attesting",
        "claude-listed-instead",
        "stage-granted-but-unused-local",
        "stage-granted-but-unused-off",
        "wrong-case-spelling",
        "trailing-space-spelling",
        "zero-limit",
        "bool-limit",
        "string-limit",
    ],
)  # fmt: skip
def test_a_gemini_reference_verifier_is_refused_unless_every_gate_holds(
    mutate: Any, message: str
) -> None:
    raw = reference_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_VERIFY_STAGE] = 3
    refused(mutate(raw), message)


def test_a_missing_reference_limit_key_is_refused() -> None:
    raw = reference_raw()
    del raw["generation_pipeline"]["retrieval"]["reference_verification"]["max_calls_per_job"]
    refused(raw, "must declare every setting")


def test_a_claude_reference_limit_is_a_profile_value_the_arm_ledger_budget_must_hold() -> None:
    # An unlimited limit stays valid beside a finite arm budget (the frozen 439 stack: the ledger
    # cuts the job at its own cap); a finite limit above the budget would be cut silently, so it
    # is refused (fix round 1, review B6).
    raw = claude_reference_payload("claude")
    budget = raw["claude"]["escalation"]["budget"]["max_calls_per_job"]
    assert type(budget) is int and budget >= 2
    block = raw["generation_pipeline"]["retrieval"]["reference_verification"]
    for limit in (1, budget - 1, budget, None):
        block["max_calls_per_job"] = limit
        assert reference_of(load(raw)).max_calls_per_job == limit
    for limit in (budget + 1, budget * 10):
        block["max_calls_per_job"] = limit
        refused(raw, "cannot hold reference_verification.max_calls_per_job")
    block["max_calls_per_job"] = 0
    refused(raw, "max_calls_per_job")


@settings(max_examples=40, deadline=None)
@given(
    granted=st.booleans(),
    cloud=st.booleans(),
    images=st.booleans(),
    listed=st.booleans(),
    cap=st.sampled_from([1, 3, 4]),
)
def test_property_a_gemini_reference_verifier_loads_iff_every_gate_holds(
    granted: bool, cloud: bool, images: bool, listed: bool, cap: int
) -> None:
    raw = reference_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_VERIFY_STAGE] = 3
    if not granted:
        raw["gemini_vlm"]["stages"].remove(GEMINI_REFERENCE_VERIFY_STAGE)
        del raw["gemini_vlm"]["stage_limits"][GEMINI_REFERENCE_VERIFY_STAGE]
    raw["policy"]["allow_cloud"] = cloud
    raw["gemini_vlm"]["send_images"] = images
    if not images:
        raw["gemini_vlm"]["images"] = None
    raw["verification"]["attesting_providers"] = ["local", "gemini"] if listed else ["local"]
    raw["generation_pipeline"]["retrieval"]["reference_verification"]["max_calls_per_job"] = cap
    expected = granted and cloud and images and listed and cap <= 3
    try:
        load(raw)
    except ValidationError:
        assert not expected
    else:
        assert expected


# ------------------------------------------------------------- 2. the model-memory confirmers


def memory_raw(**block: Any) -> dict[str, Any]:
    """dev + the Gemini edit window with a local and a Gemini confirmer (stage granted)."""

    raw = with_window(committed_dev(), GEMINI_MODEL_MEMORY_STAGE)
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    next(iter(pipeline["generators"].values()))["client"]["request"]["mode"] = "qualification"
    pipeline["model_memory_pass"] = memory_block(
        confirmers=[
            confirmer("local", "qwen35-2b", "verification"),
            confirmer("gemini", MODEL, None),
        ],
        **{"max_calls_per_job": 4, **block},
    )
    return raw


def other_model(raw: dict[str, Any]) -> dict[str, Any]:
    raw = copy.deepcopy(raw)
    raw["generation_pipeline"]["model_memory_pass"]["confirmers"][1]["model_id"] = "gemini-other"
    return raw


def test_a_gemini_confirmer_loads_when_the_window_grants_its_stage() -> None:
    settings_ = load(memory_raw())
    assert settings_.generation_pipeline is not None
    confirmers = settings_.generation_pipeline.model_memory_pass.confirmers
    assert [item.provider_id for item in confirmers] == ["local", "gemini"]
    assert confirmers[1].model_id == settings_.gemini_vlm.model  # type: ignore[union-attr]


@pytest.mark.parametrize("limit", [2, 4, 12])
def test_a_non_default_memory_limit_is_taken_from_the_profile(limit: int) -> None:
    raw = memory_raw(max_calls_per_job=limit)
    raw["gemini_vlm"]["max_calls_per_job"] = 12
    raw["gemini_vlm"]["stage_limits"][GEMINI_MODEL_MEMORY_STAGE] = 50
    settings_ = load(raw)
    assert settings_.generation_pipeline is not None
    assert settings_.generation_pipeline.model_memory_pass.max_calls_per_job == limit


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda r: other_stage(r), "lists model_memory exactly when"),
        (lambda r: with_path(r, "policy.allow_cloud", False), "allow_cloud"),
        (lambda r: with_path(r, "gemini_vlm.send_images", False), "send_images"),
        (lambda r: other_model(r), "must equal gemini_vlm.model"),
        (
            lambda r: with_path(r, "verification.attesting_providers", ["local"]),
            "attesting_providers",
        ),
        (
            lambda r: with_path(r, "verification.attesting_providers", ["local", "claude"]),
            "attesting_providers",
        ),
        (lambda r: with_path(r, f"{MEMORY}.max_calls_per_job", 1), "one call per confirmer"),
        (lambda r: with_path(r, "gemini_vlm.max_calls_per_job", 1), "cannot hold the per-job"),
        (lambda r: with_path(r, f"{MEMORY}.mode", "off"), "lists model_memory exactly"),
    ],
    ids=[
        "stage-not-granted",
        "cloud-forbidden",
        "no-image-transport",
        "model-id-differs-from-the-window",
        "gemini-not-attesting",
        "claude-listed-instead",
        "limit-below-one-call-per-confirmer",
        "window-job-cap-too-small",
        "stage-granted-but-pass-off",
    ],
)  # fmt: skip
def test_a_gemini_confirmer_is_refused_unless_every_gate_holds(mutate: Any, message: str) -> None:
    raw = memory_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_MODEL_MEMORY_STAGE] = 50
    refused(mutate(raw), message)


def test_a_claude_confirmer_must_be_listed_as_an_attester() -> None:
    from tests.unit.test_model_memory_config import runtime

    raw = runtime()
    assert load(raw).generation_pipeline is not None
    raw["verification"]["attesting_providers"] = ["local"]
    refused(raw, "claude listed in verification.attesting_providers")


@settings(max_examples=40, deadline=None)
@given(
    granted=st.booleans(),
    cloud=st.booleans(),
    images=st.booleans(),
    listed=st.booleans(),
    same_model=st.booleans(),
)
def test_property_a_gemini_confirmer_loads_iff_every_gate_holds(
    granted: bool, cloud: bool, images: bool, listed: bool, same_model: bool
) -> None:
    raw = memory_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_MODEL_MEMORY_STAGE] = 50
    if not granted:
        raw["gemini_vlm"]["stages"].remove(GEMINI_MODEL_MEMORY_STAGE)
        del raw["gemini_vlm"]["stage_limits"][GEMINI_MODEL_MEMORY_STAGE]
    raw["policy"]["allow_cloud"] = cloud
    raw["gemini_vlm"]["send_images"] = images
    if not images:
        raw["gemini_vlm"]["images"] = None
    raw["verification"]["attesting_providers"] = ["local", "gemini"] if listed else ["local"]
    if not same_model:
        raw = other_model(raw)
    expected = granted and cloud and images and listed and same_model
    try:
        load(raw)
    except ValidationError:
        assert not expected
    else:
        assert expected


# -------------------------------------------------------------- 3. the SAM English-concept call


def sam_raw(provider: str = "claude", cap: int | None = 2, **sam: Any) -> dict[str, Any]:
    """The Haiku-arm dev profile with the sam count route (window 514 granting ``sam_concept``)."""

    raw = overlaid("dev")
    arm = raw["claude"]["escalation"]["primary_vlm_arm"]
    arm["authorizing_decision"] = "514"
    arm["granted_roles"] = [
        "merged_vlm_primary",
        "verification_primary",
        "concept_select_primary",
        SAM_ROLE,
    ]
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 6
    raw["count_verification"].update(
        route="sam",
        use="qualify_only",
        qualification=dict(QUALIFICATION),
        relative_count={"method": "unverified"},
        sam={
            "max_count": 32,
            "timeout_seconds": 60.0,
            "verbatim_languages": ["en"],
            "concept_timeout_seconds": 30.0,
            "concept_provider_id": provider,
            "concept_max_calls_per_job": cap,
            **sam,
        },
    )
    # A new (non-legacy) window makes the arm model the placer: list the local verifier.
    add = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
    add["verifiers"] = [{"provider_id": "local", "model_id": "qwen35-2b"}]
    # Decision 659: dev's local count VLM belongs to a local concept provider only.
    if provider != "local":
        raw["count_verification"]["local_vlm"] = None
    return bind_used_roles(raw)


def sam_gemini_raw(cap: int | None = 2) -> dict[str, Any]:
    raw = sam_raw("gemini", cap)
    raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove(SAM_ROLE)
    return bind_used_roles(with_window(raw, GEMINI_SAM_CONCEPT_STAGE, images=False))


def sam_of(settings_: RuntimeSettings) -> Any:
    assert settings_.count_verification is not None and settings_.count_verification.sam
    return settings_.count_verification.sam


def test_a_claude_concept_provider_loads_when_the_window_grants_its_role() -> None:
    sam = sam_of(load(sam_raw()))
    assert (sam.concept_provider_id, sam.concept_max_calls_per_job) == ("claude", 2)


def test_a_gemini_concept_provider_loads_when_the_window_grants_its_stage() -> None:
    sam = sam_of(load(sam_gemini_raw()))
    assert (sam.concept_provider_id, sam.concept_max_calls_per_job) == ("gemini", 2)


@pytest.mark.parametrize("limit", [1, 2, 6])
def test_a_non_default_concept_limit_is_taken_from_the_profile(limit: int) -> None:
    assert sam_of(load(sam_raw(cap=limit))).concept_max_calls_per_job == limit
    assert sam_of(load(sam_gemini_raw(cap=limit))).concept_max_calls_per_job == limit


def test_an_unlimited_concept_limit_needs_an_unlimited_budget() -> None:
    refused(sam_raw(cap=None), "cannot hold count_verification.sam.concept_max_calls_per_job")
    refused(sam_gemini_raw(cap=None), "cannot hold the per-job limit")


def _arm_concept_with_sdk_retry(raw: dict[str, Any]) -> dict[str, Any]:
    raw = with_path(raw, "claude.escalation.budget.max_calls_per_job", 8)
    return with_path(raw, "claude.sdk_max_retries", 1)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda r: with_path(r, "claude.escalation.primary_vlm_arm.granted_roles",
                             ["merged_vlm_primary", "verification_primary",
                              "concept_select_primary"]), "granting sam_concept"),
        (_arm_concept_with_sdk_retry, "sdk_max_retries must be 0"),
        (lambda r: with_path(r, f"{SAM}.concept_max_calls_per_job", 7),
         "cannot hold count_verification.sam.concept_max_calls_per_job"),
        (lambda r: with_path(r, f"{SAM}.concept_provider_id", "Claude"), "concept_provider_id"),
        (lambda r: with_path(r, f"{SAM}.concept_provider_id", "claude "), "concept_provider_id"),
        (lambda r: with_path(r, f"{SAM}.concept_provider_id", "openai"), "concept_provider_id"),
        (lambda r: with_path(r, f"{SAM}.concept_max_calls_per_job", 0), "concept_max_calls"),
        (lambda r: with_path(r, f"{SAM}.concept_max_calls_per_job", False), "concept_max_calls"),
    ],
    ids=[
        "role-not-granted",
        "sdk-retries",
        "budget-too-small",
        "wrong-case-spelling",
        "trailing-space-spelling",
        "unknown-provider",
        "zero-limit",
        "bool-limit",
    ],
)  # fmt: skip
def test_a_claude_concept_provider_is_refused_unless_every_gate_holds(
    mutate: Any, message: str
) -> None:
    refused(mutate(sam_raw()), message)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda r: other_stage(r), "lists sam_concept exactly when"),
        (lambda r: with_path(r, "policy.allow_cloud", False), "allow_cloud"),
        (lambda r: with_path(r, "gemini_vlm.enabled", False), "needs an enabled gemini_vlm"),
        (lambda r: with_path(r, "gemini_vlm.max_calls_per_job", 1), "cannot hold the per-job"),
        (lambda r: with_path(r, f"{SAM}.concept_max_calls_per_job", 7), "cannot hold the per-job"),
    ],
    ids=["stage-not-granted", "cloud-forbidden", "window-off", "window-cap-small", "cap-above"],
)  # fmt: skip
def test_a_gemini_concept_provider_is_refused_unless_every_gate_holds(
    mutate: Any, message: str
) -> None:
    raw = sam_gemini_raw()
    raw["gemini_vlm"]["stage_limits"][GEMINI_SAM_CONCEPT_STAGE] = 6
    refused(mutate(raw), message)


def test_an_unused_concept_stage_is_refused() -> None:
    raw = sam_raw("local", None)
    raw["gemini_vlm"] = sam_gemini_raw()["gemini_vlm"]
    raw["gemini"] = sam_gemini_raw()["gemini"]
    refused(raw, "lists sam_concept exactly when")


def test_a_local_concept_provider_needs_no_cloud_and_no_limit() -> None:
    raw = sam_raw("local", None)
    raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove(SAM_ROLE)
    sam = sam_of(load(raw))
    assert (sam.concept_provider_id, sam.concept_max_calls_per_job) == ("local", None)


def attesting(provider: str, *, listed: bool) -> dict[str, Any]:
    """The cloud sam profile under ``use: attest`` with a (test-only) bound report digest.

    Decision 564: the model validator needs the provider listed as an attester; whether the
    report really names this translator is checked at load (``test_concept_qualification.py``).
    """

    raw = sam_raw() if provider == "claude" else sam_gemini_raw()
    raw["count_verification"]["use"] = "attest"
    raw["count_verification"]["qualification"].update(
        report_path="runs/count-qualification/report.json", report_sha256="2" * 64
    )
    raw["verification"]["attesting_providers"] = ["local", provider] if listed else ["local"]
    return raw


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_cloud_concept_provider_under_use_attest_needs_its_provider_listed(
    provider: str,
) -> None:
    refused(
        attesting(provider, listed=False),
        f"{provider} sam concept provider under use: attest needs {provider} listed",
    )
    block = load(attesting(provider, listed=True)).count_verification
    assert block is not None and block.use == "attest"
    assert block.sam is not None and block.sam.concept_provider_id == provider


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_listing_the_other_cloud_provider_does_not_admit_attestation(provider: str) -> None:
    other = "gemini" if provider == "claude" else "claude"
    raw = attesting(provider, listed=False)
    raw["verification"]["attesting_providers"] = ["local", other]
    refused(raw, f"under use: attest needs {provider} listed")


def test_a_qualify_only_cloud_concept_provider_needs_no_attesting_entry() -> None:
    for raw in (sam_raw(), sam_gemini_raw()):
        raw["verification"]["attesting_providers"] = ["local"]
        assert load(raw).count_verification is not None


def test_the_concept_keys_belong_exactly_with_the_concept_timeout() -> None:
    raw = sam_raw()
    del raw["count_verification"]["sam"]["concept_provider_id"]
    refused(raw, "concept_provider_id")
    raw = sam_raw()
    del raw["count_verification"]["sam"]["concept_max_calls_per_job"]
    refused(raw, "concept_max_calls_per_job")


@settings(max_examples=40, deadline=None)
@given(
    granted=st.booleans(),
    cloud=st.booleans(),
    retries=st.sampled_from([0, 1]),
    cap=st.sampled_from([1, 6, 7, None]),
)
def test_property_a_claude_concept_provider_loads_iff_every_gate_holds(
    granted: bool, cloud: bool, retries: int, cap: int | None
) -> None:
    raw = sam_raw(cap=cap)
    if not granted:
        raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove(SAM_ROLE)
    raw["policy"]["allow_cloud"] = cloud
    raw["claude"]["sdk_max_retries"] = retries
    expected = granted and cloud and retries == 0 and cap is not None and cap <= 6
    try:
        load(raw)
    except ValidationError:
        assert not expected
    else:
        assert expected
