"""R3-BUNDLE-TTL: an auto-reference bundle must outlive the job deadline its horizon uses.

Allocation drops the whole set (``dropped_rights_expiring``) when ``bundle.expires_at <=
horizon`` and the horizon is at most the job start plus the job deadline. A profile whose
``knowledge.auto_bundle.max_age_seconds`` does not exceed that deadline therefore loses every
matched set although the rights never expire (diagnosis A of the refpath diag). The rule lives in
``RuntimeSettings``; the runtime horizon check is untouched.
"""

from __future__ import annotations

import copy
from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import EditOperationKind
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.references import RightsDecision
from tests.unit.auto_reference_doubles import NOW, Ref, build_bundle, plan_double
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    keywords_for,
    material_for,
)
from tests.unit.test_auto_references import (
    ENTITIES,
    _covered,
    _evidence,
    _material,
    _outcomes,
)
from tests.unit.test_auto_references import (
    _allocate as correction_allocate,
)
from tests.unit.test_generation_retrieval_config import (
    PROFILES_WITH_KNOWLEDGE,
    ROOT,
    _combined_payload,
)

KEY = ".secrets/generation-retrieval.key"
MARGIN_SECONDS = 600
GENERATION_KEY = "generation_pipeline.deadlines.job_seconds"
CORRECTION_KEY = "correction.service.job_timeout_seconds"


def _payload() -> dict[str, Any]:
    """A combined profile with the auto bundle enabled, generation and correction present."""

    payload = _combined_payload(generation_key=KEY)
    assert payload["correction"] is not None and payload["generation_pipeline"] is not None
    return payload


def _deadlines(payload: dict[str, Any]) -> tuple[int, float]:
    return (
        payload["generation_pipeline"]["deadlines"]["job_seconds"],
        payload["correction"]["service"]["job_timeout_seconds"],
    )


def _only_correction(payload: dict[str, Any]) -> dict[str, Any]:
    payload["generation_pipeline"] = None
    return payload


def _only_generation(payload: dict[str, Any]) -> dict[str, Any]:
    payload["correction"] = None
    return payload


def _with_max_age(payload: dict[str, Any], value: int) -> dict[str, Any]:
    payload = copy.deepcopy(payload)
    payload["knowledge"]["auto_bundle"]["max_age_seconds"] = value
    return payload


def test_the_combined_fixture_has_both_deadlines_apart() -> None:
    generation, correction = _deadlines(_payload())
    assert correction < generation


@pytest.mark.parametrize(
    ("shape", "key"),
    [
        (lambda payload: payload, GENERATION_KEY),
        (_only_generation, GENERATION_KEY),
        (_only_correction, CORRECTION_KEY),
    ],
    ids=["both-sections", "generation-only", "correction-only"],
)
def test_a_ttl_not_above_the_deadline_is_refused_and_one_second_above_is_accepted(
    shape: Any, key: str
) -> None:
    payload = shape(_payload())
    raw = (
        payload["generation_pipeline"]["deadlines"]["job_seconds"]
        if key == GENERATION_KEY
        else payload["correction"]["service"]["job_timeout_seconds"]
    )
    deadline = int(raw)
    assert float(deadline) == raw  # whole seconds, so the integer TTL boundary is exact
    for refused in (deadline - 1, deadline):
        # Equality is refused: the runtime drop is ``expires_at <= horizon``.
        with pytest.raises(ValidationError) as error:
            RuntimeSettings.model_validate(_with_max_age(payload, refused))
        text = str(error.value)
        assert "knowledge.auto_bundle.max_age_seconds" in text and key in text
        assert f"({refused})" in text and f"({deadline:g})" in text
    accepted = RuntimeSettings.model_validate(_with_max_age(payload, deadline + 1))
    assert accepted.knowledge is not None
    assert accepted.knowledge.auto_bundle.max_age_seconds == deadline + 1


def test_the_stricter_of_the_two_deadlines_decides() -> None:
    payload = _payload()
    generation, correction = _deadlines(payload)
    assert correction < generation
    # Above the correction deadline but not above the generation deadline: generation refuses.
    with pytest.raises(ValidationError, match=r"generation_pipeline\.deadlines\.job_seconds"):
        RuntimeSettings.model_validate(_with_max_age(payload, int(correction) + 1))
    # Raise the correction deadline above the generation deadline: correction refuses.
    longer = copy.deepcopy(payload)
    longer["correction"]["service"]["job_timeout_seconds"] = float(generation + 100)
    for stage in ("planning", "reference", "support", "candidate", "request"):
        longer["correction"]["service"][f"{stage}_timeout_seconds"] = min(
            longer["correction"]["service"][f"{stage}_timeout_seconds"], 1.0 * generation
        )
    with pytest.raises(ValidationError, match=r"correction\.service\.job_timeout_seconds"):
        RuntimeSettings.model_validate(_with_max_age(longer, generation + 1))


def test_a_non_default_ttl_far_above_both_deadlines_flows_through() -> None:
    ceiling = 31_536_000
    settings = RuntimeSettings.model_validate(_with_max_age(_payload(), ceiling))
    assert settings.knowledge is not None
    assert settings.knowledge.auto_bundle.max_age_seconds == ceiling


def test_a_disabled_auto_bundle_or_a_profile_without_deadlines_is_not_constrained() -> None:
    disabled = _payload()
    disabled["knowledge"]["auto_bundle"]["enabled"] = False
    disabled["knowledge"]["auto_bundle"]["principals"] = {
        name: {**value, "api_key_file": None}
        for name, value in disabled["knowledge"]["auto_bundle"]["principals"].items()
    }
    disabled["generation_pipeline"] = None
    assert RuntimeSettings.model_validate(_with_max_age(disabled, 1)).knowledge is not None
    # A standalone knowledge service holds no sibling deadline; the runtime check guards it.
    bare = _payload()
    bare["generation_pipeline"] = None
    bare["correction"] = None
    assert RuntimeSettings.model_validate(_with_max_age(bare, 1)).correction is None


def _tracked(profile: str) -> RuntimeSettings:
    return load_runtime_settings(profile, ROOT).settings


def test_every_tracked_profile_ttl_exceeds_its_own_deadlines_with_the_margin() -> None:
    """Disabled blocks too: an operator who enables one must not meet the refusal."""

    checked = 0
    for profile in (
        *PROFILES_WITH_KNOWLEDGE,
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/external-sglang-qwen-image-2-1.example.yaml",
        "configs/external-vllm-omni-flux2-klein.example.yaml",
        "configs/external-vllm-omni-flux2-klein-9b.example.yaml",
        "configs/r1-c06-three-route-evaluation.example.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
        "configs/r1-private-flux-evaluation.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
    ):
        settings = _tracked(profile)
        assert settings.knowledge is not None, profile
        max_age = settings.knowledge.auto_bundle.max_age_seconds
        for deadline in (
            None
            if settings.generation_pipeline is None
            else settings.generation_pipeline.deadlines.job_seconds,
            None
            if settings.correction is None
            else settings.correction.service.job_timeout_seconds,
        ):
            if deadline is not None:
                assert max_age >= deadline + MARGIN_SECONDS, (profile, max_age, deadline)
                checked += 1
    assert checked >= 14


def test_a_standalone_knowledge_example_covers_the_longest_tracked_consumer() -> None:
    longest = max(
        deadline
        for profile in (
            "configs/dev.yaml",
            "configs/linux-h200.yaml",
            "configs/evaluation/r3-gen-8gb.example.yaml",
            "configs/external-sglang-qwen-image-2-1.example.yaml",
        )
        for deadline in (
            _tracked(profile).generation_pipeline.deadlines.job_seconds,  # type: ignore[union-attr]
            _tracked(profile).correction.service.job_timeout_seconds,  # type: ignore[union-attr]
        )
    )
    for profile in (
        "configs/services/knowledge.example.yaml",
        "configs/external-knowledge.example.yaml",
    ):
        knowledge = _tracked(profile).knowledge
        assert knowledge is not None
        assert knowledge.auto_bundle.max_age_seconds >= longest + MARGIN_SECONDS, profile


# The diag's proving test: the Vietnamese costume bundle, rights without expiry, a 7200 s job.

JOB_SECONDS = 7200
AO_TU_THAN = [("req-ao", "áo tứ thân", [Ref("ao-1", raw=0.9, expires_at=None)])]


def _generation_sent(max_age: int, *, frozen_after_start: int = 0) -> int:
    built = built_bundle(
        AO_TU_THAN, frozen_at=NOW + timedelta(seconds=frozen_after_start), max_age_seconds=max_age
    )
    entry = built.bundle.keywords[0].entries[0]
    assert entry.rights.expires_at is None
    result = allocate(
        material_for(built, keywords_for(AO_TU_THAN)),
        horizon=NOW + timedelta(seconds=JOB_SECONDS),
    )
    if not result.references:
        assert result.cap_reasons == ("reference_rights_expiring",)
    return len(result.references)


def test_generation_sends_references_only_when_the_ttl_exceeds_the_job_deadline() -> None:
    assert _generation_sent(3600) == 0  # the failing window profile
    assert _generation_sent(JOB_SECONDS - 1) == 0
    # Frozen exactly at the job start with ttl == deadline: expires_at == horizon, dropped.
    assert _generation_sent(JOB_SECONDS) == 0
    assert _generation_sent(JOB_SECONDS + 1) == 1
    assert _generation_sent(JOB_SECONDS + MARGIN_SECONDS) == 1
    # A bundle frozen after the job start has slack equal to the delay.
    assert _generation_sent(JOB_SECONDS, frozen_after_start=1) == 1


def test_correction_allocation_follows_the_same_boundary() -> None:
    edits = [("edit-hat", EditOperationKind.ATTRIBUTE, ["req-hat"])]
    specs = [("req-hat", "áo tứ thân", [Ref("hat-1", raw=0.9)])]

    def sent(max_age: int) -> int:
        built = build_bundle(specs, max_age_seconds=max_age)
        plan = plan_double(ENTITIES, edits)
        evidence = _evidence(_covered(edits, ["req-hat"], built=built), built=built)
        prepared = correction_allocate(
            _material(evidence, built), plan, horizon=NOW + timedelta(seconds=JOB_SECONDS)
        )
        return sum(1 for value in _outcomes(prepared).values() if value == "sent")

    assert sent(3600) == 0
    assert sent(JOB_SECONDS) == 0
    assert sent(JOB_SECONDS + 1) == 1


def test_denied_editor_rights_still_yield_nothing_whatever_the_ttl() -> None:
    """The TTL rule does not widen rights: a denied reference is never sent."""

    specs = [("req-ao", "áo tứ thân", [Ref("ao-1", raw=0.9, editor=RightsDecision.DENIED)])]
    built = built_bundle(specs, max_age_seconds=JOB_SECONDS + MARGIN_SECONDS)
    result = allocate(
        material_for(built, keywords_for(specs)), horizon=NOW + timedelta(seconds=JOB_SECONDS)
    )
    assert result.references == ()
