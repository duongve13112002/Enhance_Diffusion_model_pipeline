"""``correction.service.max_prompt_characters`` is a required profile key (decisions 731, 589).

It replaces the ``max_length=65_536`` that the correction request record and its derived records
carried: the budget is the profile's, enforced at ``CorrectionRuntime.submit`` with a named
refusal, and the records hold no source ceiling of their own.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from test_correction_runtime import composed_runtime, png_bytes, runtime_settings

from image_correction import (
    audit_plan,
    contracts,
    evaluation_cases,
    r1_cli_manifests,
    visual_composition,
    visual_verifier,
)
from image_correction.config import (
    CorrectionServiceSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.vast_flow_profile import merge_overlay
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
TODAY = 65_536  # test-only: the committed profiles' value (the old schema ceiling)


def _documents() -> list[tuple[Path, dict]]:
    found = []
    for path in tracked_configs(ROOT):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        correction = document.get("correction") if isinstance(document, dict) else None
        if isinstance(correction, dict) and isinstance(correction.get("service"), dict):
            found.append((path, document))
    return found


def _request(source: bytes, original: str, enhanced: str | None) -> CorrectionRequest:
    return CorrectionRequest(
        request_id="runtime-job",
        original_prompt=original,
        enhanced_prompt=enhanced,
        source_image_id="source-1",
        source_sha256=hashlib.sha256(source).hexdigest(),
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(max_extra_vlm_calls=0),
        provider_profile_id="test-profile",
        output_dir="runs/runtime-job",
        upstream_metadata={"fixture": "runtime"},
    )


async def _submit(project_tmp: Path, limit: int, original: str, enhanced: str | None):
    runtime = composed_runtime(project_tmp)
    runtime._settings = replace(runtime_settings(), max_prompt_characters=limit)
    source = png_bytes()
    try:
        return runtime.submit(
            _request(source, original, enhanced),
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="prompt-budget",
            evaluated_at=datetime.now(UTC),
        )
    finally:
        await runtime.close()


def test_every_tracked_root_profile_declares_the_key_and_overlays_inherit_it() -> None:
    documents = _documents()
    roots = [(p, d) for p, d in documents if p.parent.name != "overlays"]
    overlays = [(p, d) for p, d in documents if p.parent.name == "overlays"]
    assert roots
    for path, document in roots:
        assert document["correction"]["service"]["max_prompt_characters"] == TODAY, path
    base = roots[0][1]
    for path, overlay in overlays:
        merged = copy.deepcopy(base)
        merge_overlay(merged, overlay)
        assert merged["correction"]["service"]["max_prompt_characters"] == (
            overlay["correction"]["service"].get("max_prompt_characters", TODAY)
        ), path


def test_the_default_profile_loads_with_the_value() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert resolved.settings.correction.service.max_prompt_characters == TODAY


def _service_payload() -> dict:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    return resolved.settings.correction.service.model_dump(mode="python")


def test_the_unchanged_payload_validates() -> None:
    CorrectionServiceSettings.model_validate(_service_payload())


@pytest.mark.parametrize("bad", [0, -1, True, 2.0, "65536", None])
def test_the_key_refuses_an_invalid_value(bad: object) -> None:
    payload = _service_payload()
    payload["max_prompt_characters"] = bad
    with pytest.raises(ValidationError):
        CorrectionServiceSettings.model_validate(payload)


def test_a_missing_key_is_refused() -> None:
    payload = _service_payload()
    del payload["max_prompt_characters"]
    with pytest.raises(ValidationError):
        CorrectionServiceSettings.model_validate(payload)


def test_two_prompts_of_the_budget_must_fit_the_metadata_bound() -> None:
    payload = _service_payload()
    fits = payload["max_metadata_bytes"] // 8
    CorrectionServiceSettings.model_validate({**payload, "max_prompt_characters": fits})
    with pytest.raises(ValidationError, match="metadata"):
        CorrectionServiceSettings.model_validate({**payload, "max_prompt_characters": fits + 1})


def test_generation_admission_cannot_exceed_the_correction_budget() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    admission = settings.generation_pipeline.admission.max_prompt_characters
    payload = settings.model_dump(mode="python")
    payload["correction"]["service"]["max_prompt_characters"] = admission
    RuntimeSettings.model_validate(payload)
    payload["correction"]["service"]["max_prompt_characters"] = admission - 1
    with pytest.raises(ValidationError, match="admission"):
        RuntimeSettings.model_validate(payload)


def test_the_record_classes_hold_no_source_prompt_ceiling() -> None:
    models = (
        (contracts.CorrectionRequest, ("original_prompt", "enhanced_prompt")),
        (contracts.CorrectionRequestV06, ("original_prompt", "enhanced_prompt")),
        (visual_verifier.VisualVerificationRequest, ("original_prompt",)),
        (visual_verifier.GenerationVerificationRequest, ("original_prompt",)),
        (visual_composition._ParsedVisualContext, ("original_prompt",)),
        (audit_plan.AuditPlanValidationContext, ("original_prompt",)),
        (r1_cli_manifests.VisualReplayArtifact, ("original_prompt",)),
        (evaluation_cases.PromptRecord, ("original_prompt", "enhanced_prompt")),
    )
    for model, names in models:
        for name in names:
            metadata = model.model_fields[name].metadata
            assert not any(getattr(meta, "max_length", None) for meta in metadata), (model, name)


@pytest.mark.parametrize(
    ("limit", "original", "enhanced", "refused"),
    [
        (10, "entity:cat", None, None),
        (9, "entity:cat", None, "original_prompt"),
        (10, "cat", "x" * 10, None),
        (10, "cat", "x" * 11, "enhanced_prompt"),
    ],
)
@pytest.mark.asyncio
async def test_submit_enforces_the_profile_prompt_budget(
    project_tmp: Path, limit: int, original: str, enhanced: str | None, refused: str | None
) -> None:
    if refused is None:
        assert (await _submit(project_tmp, limit, original, enhanced)).created is True
        return
    with pytest.raises(CorrectionRuntimeError, match=f"{refused} exceeds"):
        await _submit(project_tmp, limit, original, enhanced)


@pytest.mark.asyncio
async def test_recovery_rechecks_the_stored_request_against_the_profile_budget(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    try:
        submission = runtime.submit(
            _request(source, "entity:cat", None),
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="prompt-budget-recovery",
            evaluated_at=datetime.now(UTC),
        )
        runtime.load_request_assets(
            submission.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        runtime._settings = replace(runtime._settings, max_prompt_characters=9)
        with pytest.raises(CorrectionRuntimeError, match="original_prompt exceeds"):
            runtime.load_request_assets(
                submission.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
            )
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_a_prompt_above_the_old_ceiling_is_admitted_when_the_profile_allows_it(
    project_tmp: Path,
) -> None:
    long_prompt = "x" * 70_000
    assert (await _submit(project_tmp, 100_000, long_prompt, long_prompt)).created is True
