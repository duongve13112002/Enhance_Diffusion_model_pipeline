"""ATK-01..22 CPU selection/enhancement regressions; all transports/resources are doubles."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.config import (
    RuntimeSettings,
    VisionSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.prompt_enhancement import (
    LEDGER_STAGE,
    EnhancementOutput,
    EnhancementResult,
    LedgerExtractionLimits,
    PromptEnhancer,
    ledger_mismatch,
    original_ledger_refusal,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import qwen_client_config_from_settings
from image_correction.requirement_ledger import (
    RequirementLedger,
)
from image_correction.vlm_runtime import runtime_adapter
from image_correction.vlm_selection import (
    PromptEnhancementSettings,
    UnsupportedVlmSetupError,
    VlmProviderDescriptor,
    VlmSelectionSettings,
    role_call_identity,
    role_settings,
    validate_role_call_identity,
)
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.model_text import FIXTURE_WRITER, clear_reader, fixture_reading_job
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_image_generation import client_settings, generated
from tests.unit.test_image_generation import settings as generation_settings
from tests.unit.test_prompt_enhancement_modes import reply as model_reply

ROOT = Path(__file__).resolve().parents[2]
_origin = __import__("image_correction").__file__
assert isinstance(_origin, str)
PYTHON_ORIGIN = Path(_origin).resolve()
assert PYTHON_ORIGIN.is_relative_to(ROOT / "src")


def payload() -> dict[str, Any]:
    return cast(
        dict[str, Any], yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    )


def descriptor(**updates: Any) -> VlmProviderDescriptor:
    raw = payload()["vlm"]["providers"]["qwen-requirement-planner"] | updates
    return VlmProviderDescriptor.model_validate(raw)


def ledger(original: str) -> RequirementLedger:
    envelope = build_prompt_envelope(
        prompt_id="original",
        role=PromptRole.ORIGINAL,
        raw_content=original,
        declared_format=PromptFormat.TAGS,
    )
    return annotated_model_ledger(envelope)


def settings(**updates: Any) -> PromptEnhancementSettings:
    return PromptEnhancementSettings.model_validate(
        payload()["vlm"]["enhancement"] | {"mode": "vlm"} | updates
    )


def test_atk01_projector_pairing_mismatch_refused() -> None:
    raw = descriptor().model_dump()
    raw["artifact_hashes"]["projector"] = "a" * 64
    bad = VlmProviderDescriptor.model_validate(raw)
    with pytest.raises(UnsupportedVlmSetupError, match="unqualified_artifact"):
        bad.require_supported(load_runtime_settings("configs/dev.yaml", ROOT).settings.vision)


@pytest.mark.parametrize(
    "updates",
    [
        {"family": "llava"},
        {"variant": "27b"},
        {"format": "safetensors"},
        {"runtime": "vllm"},
        {"quantization": "fp8"},
        {"task": "text_chat"},
    ],
)
def test_atk02_03_11_20_unqualified_tuple_refuses_before_load(updates: dict[str, str]) -> None:
    candidate = descriptor(**updates)  # Structural validity is not capability eligibility.
    with pytest.raises(UnsupportedVlmSetupError, match="unqualified_model_runtime"):
        candidate.require_supported(load_runtime_settings("configs/dev.yaml", ROOT).settings.vision)


def test_atk04_filename_never_supplies_missing_identity() -> None:
    raw = descriptor().model_dump()
    raw.pop("family")
    raw["gguf_filename"] = "qwen3.5-2b.gguf"
    with pytest.raises(ValueError, match="declare every setting"):
        VlmProviderDescriptor.model_validate(raw)


def test_atk05_output_locally_validated_even_if_http_schema_is_ignored() -> None:
    with pytest.raises(ValueError):
        EnhancementOutput.model_validate({"prompt": "x", "image_references": [], "accepted": True})
    with pytest.raises(ValueError):
        EnhancementOutput.model_validate({"prompt": 3, "image_references": []})
    with pytest.raises(ValueError):
        EnhancementOutput.model_validate({"prompt": "x"})


def test_atk06_09_runtime_thinking_and_sampling_allowlists() -> None:
    parameters = (
        load_runtime_settings("configs/dev.yaml", ROOT)
        .settings.require_vision()
        .request_parameters("planner")
    )
    llama = runtime_adapter("llama_cpp").request_fields(parameters).wire_payload()
    assert "repeat_penalty" in llama and "repetition_penalty" not in llama
    with pytest.raises(ValueError):
        runtime_adapter("llama_cpp").require_documented_fields({"repetition_penalty": 1.0})
    with pytest.raises(ValueError):
        runtime_adapter("sglang").validate(
            replace(parameters, thinking=True, thinking_budget_tokens=1)
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"image_max_tokens": 16384},
        {"context_size": 1024},
    ],
)
def test_atk07_08_managed_image_and_slot_context_bounds(updates: dict[str, int]) -> None:
    raw = payload()["vision"] | updates
    with pytest.raises(ValueError):
        VisionSettings.model_validate(raw)


@pytest.mark.parametrize("field", tuple(VlmProviderDescriptor.model_fields))
def test_atk10_each_descriptor_key_is_required(field: str) -> None:
    raw = descriptor().model_dump()
    raw.pop(field)
    with pytest.raises(ValueError, match="declare every setting"):
        VlmProviderDescriptor.model_validate(raw)


# Conditional keys are required by RuntimeSettings when their enhancement path is enabled.
@pytest.mark.parametrize(
    "field",
    tuple(
        name
        for name in PromptEnhancementSettings.model_fields
        if name not in {"deadline_margin_seconds", "rewrite_max_output_tokens"}
    ),
)
def test_atk10_each_enhancement_key_is_required(field: str) -> None:
    raw = settings().model_dump()
    raw.pop(field)
    with pytest.raises(ValueError):
        PromptEnhancementSettings.model_validate(raw)


@pytest.mark.parametrize("field", ("providers", "roles", "connections", "enhancement"))
def test_atk10_selection_missing_key_refused(field: str) -> None:
    raw = payload()["vlm"]
    raw.pop(field)
    with pytest.raises(ValueError):
        VlmSelectionSettings.model_validate(raw)


def test_legacy_keys_are_refused_without_mapping() -> None:
    from image_correction.config import RequirementPlannerSettings, VlmDiagnosticSettings

    raw = payload()
    for cls, section, old, new in [
        (RequirementPlannerSettings, "requirement_planner", "qwen_provider", "provider"),
        (VlmDiagnosticSettings, "vlm_diagnostic", "stage_providers", "stage_routes"),
    ]:
        changed = raw[section].copy()
        changed[old] = changed.pop(new)
        with pytest.raises(ValueError, match="legacy"):
            cast(Any, cls).model_validate(changed)
    missing = payload()
    missing.pop("vlm")
    with pytest.raises(ValueError, match="role descriptors"):
        RuntimeSettings.model_validate(missing)


def test_atk12_13_identity_mismatch_and_tampered_record_refused() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    identity = role_call_identity(resolved, "planner")
    validate_role_call_identity(identity, model="qwen35-2b", runtime="llama_cpp")
    for key, value in (("model_id", "another-model"), ("runtime_revision", "a" * 40)):
        changed = copy.deepcopy(identity)
        changed["descriptor"][key] = value
        with pytest.raises(ValueError):
            validate_role_call_identity(changed, model="qwen35-2b", runtime="llama_cpp")
    altered = descriptor(model_id="another-model")
    with pytest.raises(UnsupportedVlmSetupError, match="unqualified_model_identity"):
        altered.require_supported(resolved.settings.vision)
    config = qwen_client_config_from_settings(resolved, stage="planner")
    assert config.call_identity_json is not None
    assert json.loads(config.call_identity_json)["descriptor"] == descriptor().model_dump(
        mode="json"
    )


GENERATOR_LIMIT = 64
LIMITS = LedgerExtractionLimits(
    max_response_bytes=65536,
    image_reference_max_quote_characters=64,
    wire_revision="v15",
)


class GeneratorTokenizerDouble:
    """Labelled generator tokenizer contract double; no tokenization qualification."""

    identity: ClassVar[dict[str, str]] = {"provider_id": "generator-double"}
    limit = GENERATOR_LIMIT

    def __init__(self, count: int = 4) -> None:
        self._count = count

    def count(self, prompt: str) -> int:
        return self._count


@fixture_reading_job
async def run_enhancer(
    original: str,
    output: Any,
    *,
    candidate_items: tuple[tuple[int, str, str], ...] | None,
    budget: Any = None,
    delay: float = 0.0,
    enhancement_settings: Any = None,
) -> tuple[EnhancementResult, list[dict[str, Any]], list[bool]]:
    closed: list[bool] = []
    calls: list[dict[str, Any]] = []
    # The enhancer wire carries a required, possibly empty ``image_references`` list.
    wire = (
        {**output, "image_references": []}
        if isinstance(output, dict) and "prompt" in output and "image_references" not in output
        else output
    )

    class ClientDouble:
        async def request_inline_completion(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            if delay:
                await asyncio.sleep(delay)
            if kwargs["stage"] == LEDGER_STAGE:
                assert candidate_items is not None, "unexpected model planner call"
                payload = json.loads(
                    model_reply(tuple((kind, text) for _, kind, text in candidate_items))
                )
                for entry, (segment, _, _) in zip(
                    payload["requirements"], candidate_items, strict=True
                ):
                    entry["segment"] = segment
                content = json.dumps(payload)
            else:
                content = json.dumps(wire)
            return SimpleNamespace(
                content=content, sha256="e" * 64, model_identity=FIXTURE_WRITER.model_id
            )

    @asynccontextmanager
    async def context(_shutdown_deadline: float, _work_deadline: float) -> AsyncIterator[Any]:
        try:
            yield ClientDouble()
        finally:
            closed.append(True)

    instance = PromptEnhancer(
        enhancement_settings or settings(),
        client_context=context,
        call_identity={
            "test_double": True,
            "descriptor": {
                "provider_id": FIXTURE_WRITER.provider_id,
                "model_id": FIXTURE_WRITER.model_id,
                "runtime_revision": "r" * 40,
            },
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        model_text_reader=clear_reader(),
    )
    result = await instance.enhance(
        original,
        ledger=ledger(original),
        budget=budget,
        generator_identity=GeneratorTokenizerDouble.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="test",
        original_format=PromptFormat.TAGS,
    )
    return result, calls, closed


@pytest.mark.asyncio
async def test_atk15_16_ledger_and_verifier_authority_remain_original() -> None:
    original = "entity:cat"
    before = ledger(original)
    result, calls, closed = await run_enhancer(
        original,
        {"prompt": "entity:dog"},
        candidate_items=((0, "entity", "dog"),),
        budget=GeneratorTokenizerDouble(),
    )
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_requirements_differ"
    assert before.model_dump() == ledger(original).model_dump()
    assert before.enhanced_prompt_sha256 is None
    assert calls[0]["user_text"] == original
    assert closed == [True]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "original,candidate,reason,candidate_items",
    [
        (
            "entity:two cats",
            "entity:three cats",
            "candidate_requirements_differ",
            ((0, "entity", "three cats"),),
        ),
        (
            "negative:no logo",
            "entity:logo",
            "candidate_count_or_negation_differs",
            ((0, "entity", "logo"),),
        ),
        ("entity:猫", "entity:cat", "candidate_requirements_differ", ((0, "entity", "cat"),)),
        ("entity:cat", "entity:cat\u200b", "model_text_reader_binding_invalid", None),
        (
            "entity:cat,attribute:red cat",
            "entity:cat,attribute:blue dog",
            "candidate_requirements_differ",
            ((0, "entity", "cat"), (1, "attribute", "blue dog")),
        ),
    ],
)
async def test_atk17_18_unproven_counts_negation_binding_language_fallback(
    original: str,
    candidate: str,
    reason: str,
    candidate_items: tuple[tuple[int, str, str], ...] | None,
) -> None:
    result, calls, closed = await run_enhancer(
        original,
        {"prompt": candidate},
        candidate_items=candidate_items,
        budget=GeneratorTokenizerDouble(),
    )
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == reason
    if reason == "model_text_reader_binding_invalid":
        # The refusal carries the exception class name only, never the candidate text.
        assert result.lineage["reason_detail"] == "ValueError"
        assert "cat" not in result.lineage["reason_detail"]
        assert result.lineage["calls"] == len(calls) == 1
        assert result.lineage["verification_calls"] == 0
        assert result.lineage["candidate_ledger_sha256"] is None
        assert "model_text_reading" not in result.lineage
    else:
        assert result.lineage["calls"] == 1
        assert len(calls) == 2
        assert result.lineage["verification_calls"] == 1
        assert result.lineage["candidate_ledger_sha256"] is not None
    assert result.lineage["original_ledger_sha256"] == ledger(original).sha256
    assert closed == [True]


class SessionRevokingBudget(GeneratorTokenizerDouble):
    """Labelled double: a later failed reader batch revokes the job after the candidate read."""

    def count(self, prompt: str) -> int:
        from image_correction.model_text_reader import current_model_text_session

        session = current_model_text_session()
        if session.spent:
            session.invalidate("model_text_reader_failed", "RuntimeError")
        return super().count(prompt)


@pytest.mark.asyncio
async def test_a_job_revoked_after_an_accepted_read_falls_back_with_the_first_code_and_detail() -> (
    None
):
    original = "entity:cat"
    result, _, _ = await run_enhancer(
        original, {"prompt": original}, candidate_items=None, budget=SessionRevokingBudget(64)
    )
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "model_text_reader_failed"
    assert result.lineage["reason_detail"] == "RuntimeError"
    assert result.lineage["enhancement_status"] == "fallback"
    assert "model_text_reading" not in result.lineage


@pytest.mark.asyncio
async def test_atk19_selected_generator_token_budget_and_missing_check_fallback() -> None:
    original = "entity:cat"
    result, calls, _ = await run_enhancer(original, {"prompt": original}, candidate_items=None)
    assert result.lineage["reason"] == "generator_token_budget_unavailable" and calls == []
    result, calls, closed = await run_enhancer(
        original, {"prompt": original}, candidate_items=None, budget=GeneratorTokenizerDouble(65)
    )
    assert (
        result.enhanced_prompt is None
        and result.lineage["reason"] == "generator_token_budget_overflow"
    )
    assert len(calls) == 1 and closed == [True]
    result, _, _ = await run_enhancer(
        original, {"prompt": original}, candidate_items=None, budget=GeneratorTokenizerDouble(64)
    )
    assert result.enhanced_prompt == original
    assert result.lineage["enhancement_status"] == "accepted"
    assert result.lineage["reason"] == "preservation_proven"
    assert result.lineage["verified"] is True


@pytest.mark.asyncio
async def test_timeout_invalid_output_disabled_and_separate_budget() -> None:
    result, calls, closed = await run_enhancer(
        "entity:cat",
        {"prompt": "entity:cat"},
        candidate_items=None,
        budget=GeneratorTokenizerDouble(),
        delay=0.05,
        enhancement_settings=settings(call_timeout_seconds=0.01, timeout_seconds=0.02),
    )
    assert result.lineage["reason"] == "timeout" and len(calls) == 1 and closed == [True]
    result, calls, closed = await run_enhancer(
        "entity:cat",
        {"wrong": "entity:cat"},
        candidate_items=None,
        budget=GeneratorTokenizerDouble(),
    )
    assert result.lineage["reason"] == "invalid_output" and len(calls) == 1
    result, calls, _ = await run_enhancer(
        "entity:cat",
        {"prompt": "entity:cat"},
        candidate_items=None,
        budget=GeneratorTokenizerDouble(),
        enhancement_settings=settings(mode="off"),
    )
    assert result.lineage["reason"] == "disabled" and calls == []
    with pytest.raises(ValueError):
        settings(calls_per_request=2)  # One logical enhancement; schema repairs forbidden.
    with pytest.raises(ValueError):
        settings(verification_calls_per_request=2)  # R-187: exactly one check, no repair.
    with pytest.raises(ValueError):
        settings(verification_calls_per_request=0)


def test_role_specific_external_connection_and_source_config_are_independent() -> None:
    raw = payload()
    remote = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    raw["vlm"]["connections"]["remote"] = remote
    changed = descriptor(
        provider_id="remote-enhancer", endpoint_mode="external", connection="remote"
    ).model_dump()
    raw["vlm"]["providers"]["remote-enhancer"] = changed
    raw["vlm"]["roles"]["prompt_enhancer"] = "remote-enhancer"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    enhancer = role_settings(resolved, "prompt_enhancer")
    planner = role_settings(enhancer, "planner")
    assert enhancer.settings.vision.deployment_mode == "external"
    assert planner.settings.vision.deployment_mode == "managed_local"
    assert (
        role_call_identity(resolved, "planner")["config_sha256"]
        == role_call_identity(enhancer, "planner")["config_sha256"]
    )
    assert (
        role_call_identity(enhancer, "prompt_enhancer")["descriptor"]["provider_id"]
        == "remote-enhancer"
    )


def split_verifier_payload() -> dict[str, Any]:
    raw = payload()
    remote = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    raw["vlm"]["connections"]["remote"] = remote
    raw["vlm"]["providers"]["remote-verifier"] = descriptor(
        provider_id="remote-verifier", endpoint_mode="external", connection="remote"
    ).model_dump()
    raw["vlm_backends"]["remote_verifier"] = {
        **raw["vlm_backends"]["local_vlm"],
        "connection": "remote",
    }
    raw["vlm_role_backends"].update(edit_verifier="remote_verifier", count="remote_verifier")
    raw["generation_pipeline"]["enabled"] = True
    raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
        "qualification"
    )
    raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    return raw


def test_split_local_verifier_backends_reach_their_distinct_transport_connections() -> None:
    raw = bind_used_roles(split_verifier_payload())
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    edit = qwen_client_config_from_settings(
        resolved, stage="verification", backend_role="edit_verifier"
    )
    generation = qwen_client_config_from_settings(
        resolved, stage="verification", backend_role="generation_verifier"
    )
    assert edit.base_url != generation.base_url
    assert (
        role_settings(
            resolved, "verification", backend_role="edit_verifier"
        ).settings.vision.deployment_mode
        == "external"
    )
    assert (
        role_settings(
            resolved, "verification", backend_role="generation_verifier"
        ).settings.vision.deployment_mode
        == "managed_local"
    )
    assert edit.expected_model == generation.expected_model


def test_split_verifier_refuses_a_count_binding_that_does_not_lease_the_verdict() -> None:
    raw = split_verifier_payload()
    raw["vlm_role_backends"]["count"] = "local_vlm"
    with pytest.raises(ValueError, match="runtime leases"):
        RuntimeSettings.model_validate(bind_used_roles(raw))


@given(st.text(alphabet=st.characters(blacklist_categories=["Cs"]), min_size=0, max_size=40))
def test_descriptor_property_unknown_family_never_inherits_qwen(text: str) -> None:
    try:
        candidate = descriptor(family=text)
    except ValueError:
        return
    vision = VisionSettings.model_validate(payload()["vision"])
    if text == "qwen3.5":
        candidate.require_supported(vision)
    else:
        with pytest.raises(UnsupportedVlmSetupError):
            candidate.require_supported(vision)


@given(st.text(alphabet="abcXYZ0123456789猫犬é", min_size=1, max_size=20))
def test_enhancement_property_any_changed_raw_evidence_is_unproven(text: str) -> None:
    original = "entity:" + text
    original_ledger = ledger(original)
    assume(original_ledger_refusal(original, original_ledger) is None)
    assert ledger_mismatch(original_ledger, original_ledger) is None
    assert ledger_mismatch(original_ledger, ledger(original + " dog")) is not None


def test_enhancement_nondefault_transport_budgets_and_missing_or_untrusted_ledger() -> None:
    raw = payload()
    raw["vlm"]["enhancement"].update(
        mode="vlm",
        max_output_tokens=256,
        rewrite_max_output_tokens=256,
        call_timeout_seconds=17.0,
        timeout_seconds=40.0,
    )
    bind_used_roles(raw)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    config = qwen_client_config_from_settings(resolved, stage="prompt_enhancer")
    assert config.request.max_output_tokens == 256 and config.timeout_seconds == 17.0
    assert original_ledger_refusal("entity:dog", ledger("entity:cat")) == ("ledger_prompt_mismatch")


@pytest.mark.asyncio
async def test_enhancer_cancellation_and_concurrent_admission_are_owned() -> None:
    entered = 0
    closed = 0
    overlap = asyncio.Event()
    release = asyncio.Event()

    class ClientDouble:
        async def request_inline_completion(self, **kwargs: Any) -> Any:
            nonlocal entered
            entered += 1
            if entered == 2:
                overlap.set()
            await release.wait()
            return SimpleNamespace(
                content=json.dumps({"prompt": kwargs["user_text"], "image_references": []}),
                sha256="e" * 64,
                model_identity=FIXTURE_WRITER.model_id,
            )

    @asynccontextmanager
    async def context(_shutdown_deadline: float, _work_deadline: float) -> AsyncIterator[Any]:
        nonlocal closed
        try:
            yield ClientDouble()
        finally:
            closed += 1

    enhancer = PromptEnhancer(
        settings(),
        client_context=context,
        call_identity={
            "test_double": True,
            "descriptor": {
                "provider_id": FIXTURE_WRITER.provider_id,
                "model_id": FIXTURE_WRITER.model_id,
                "runtime_revision": "r" * 40,
            },
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        model_text_reader=clear_reader(),
    )

    @fixture_reading_job
    async def call(original: str = "entity:cat") -> EnhancementResult:
        return await enhancer.enhance(
            original,
            ledger=ledger(original),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            original_format=PromptFormat.TAGS,
        )

    first = asyncio.create_task(call())
    second = asyncio.create_task(call())
    await asyncio.wait_for(overlap.wait(), timeout=2.0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    result = await asyncio.wait_for(second, timeout=2.0)
    assert result.enhanced_prompt == "entity:cat" and entered == closed == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("supplied", [None, "entity:dog"])
async def test_generation_uses_plain_fallback_and_records_reason(
    tmp_path: Path, supplied: str | None
) -> None:
    from image_correction.image_generation import GenerationError, normalize_generation
    from image_correction.image_generation_client import AsyncImageGenerationClient

    config = client_settings()
    sent = []

    class GeneratorTransportDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raw = kwargs | kwargs.pop("extra_body")
            raw.pop("extra_body", None)
            sent.append(raw)
            request = normalize_generation(raw, generation_settings(), request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

        async def close(self) -> None:
            pass

    enhancer = PromptEnhancer(
        settings(),
        client_context=None,
        call_identity={"test_double": True},
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
    )
    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=GeneratorTransportDouble()
    ) as client:
        client._enhancer = enhancer  # Labelled internal composition seam.
        if supplied is not None:
            # R-188: a request cannot change the vlm mode; refused before admission.
            with pytest.raises(GenerationError, match="enhanced_prompt_refused_mode_vlm"):
                await client.generate(
                    "entity:cat", original_ledger=ledger("entity:cat"), enhanced_prompt=supplied
                )
            assert sent == []
            return
        result = await client.generate(
            "entity:cat",
            original_ledger=ledger("entity:cat"),
            original_prompt_format=PromptFormat.TAGS,
        )
    assert sent[0]["prompt"] == "entity:cat" and "enhanced_prompt" not in sent[0]
    assert result["prompt_enhancement"]["reason"] == "generator_token_budget_unavailable"
    assert result["request"]["plain_prompt_sha256"] == ledger("entity:cat").original_prompt_sha256
    assert result["request"]["enhanced_prompt_sha256"] is None
    with pytest.raises(ValueError, match="client_closed"):
        await client.generate("entity:cat", original_ledger=ledger("entity:cat"))


@pytest.mark.parametrize(
    "updates",
    [
        {"provider_id": "another-provider"},
        {"model_id": "another-alias"},
        {"artifact_repository": "other/repository"},
        {"artifact_revision": "a" * 40},
        {"runtime_revision": "b" * 40},
        {"endpoint_mode": "external"},
        {"connection": "remote"},
        {"artifact_hashes": {"checkpoint": "c" * 64, "projector": "d" * 64}},
    ],
)
def test_descriptor_nondefault_values_are_bound_or_refused(updates: dict[str, Any]) -> None:
    changed = descriptor(**updates)
    vision = load_runtime_settings("configs/dev.yaml", ROOT).settings.vision
    if set(updates) <= {"provider_id", "connection"}:
        # Registry alias is application identity; connection existence is selection-owned.
        changed.require_supported(vision)
        assert changed.digest != descriptor().digest
    else:
        with pytest.raises(UnsupportedVlmSetupError):
            changed.require_supported(vision)


@pytest.mark.parametrize("role", ("planner", "prompt_enhancer"))
def test_each_role_missing_unknown_and_nondefault_selection(role: str) -> None:
    raw = payload()["vlm"]
    absent = copy.deepcopy(raw)
    absent["roles"].pop(role)
    with pytest.raises(ValueError):
        VlmSelectionSettings.model_validate(absent)
    unknown = copy.deepcopy(raw)
    unknown["roles"][role] = "unknown-provider"
    with pytest.raises(ValueError, match="unknown provider"):
        VlmSelectionSettings.model_validate(unknown)
    raw["providers"]["other-provider"] = descriptor(provider_id="other-provider").model_dump()
    raw["roles"][role] = "other-provider"
    selected = VlmSelectionSettings.model_validate(raw)
    assert selected.descriptor(role).provider_id == "other-provider"


def test_managed_multiple_role_topologies_are_refused_before_second_pool() -> None:
    raw = payload()
    raw["vlm"]["providers"]["other"] = descriptor(
        provider_id="other", connection="second"
    ).model_dump()
    raw["vlm"]["roles"]["prompt_enhancer"] = "other"
    raw["vlm"]["connections"]["second"] = raw["vision"].copy()
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    with pytest.raises(UnsupportedVlmSetupError, match="multiple_managed"):
        role_settings(resolved, "planner")


def test_role_provenance_binds_the_existing_canonical_config_digest() -> None:
    from image_correction.reviewed_authorizations import runtime_config_sha256

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert role_call_identity(resolved, "planner")["config_sha256"] == runtime_config_sha256(
        resolved
    )


def test_selected_snapshot_refuses_later_configuration_mutation() -> None:
    resolved = role_settings(load_runtime_settings("configs/dev.yaml", ROOT), "planner")
    changed = replace(
        resolved, settings=resolved.settings.model_copy(update={"profile": "tampered"})
    )
    with pytest.raises(UnsupportedVlmSetupError, match="config_mutation"):
        role_settings(changed, "verification")
    changed = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "vision": resolved.settings.vision.model_copy(
                    update={"request_timeout_seconds": 1.0}
                )
            }
        ),
    )
    with pytest.raises(UnsupportedVlmSetupError, match="connection_mutation"):
        role_settings(changed, "verification")


def test_remote_artifact_expectation_cannot_reuse_another_model_pin() -> None:
    remote = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    remote_vision = VisionSettings.model_validate(remote)
    changed = descriptor(
        endpoint_mode="external", artifact_hashes={"checkpoint": "a" * 64, "projector": "b" * 64}
    )
    with pytest.raises(UnsupportedVlmSetupError, match="unqualified_artifact"):
        changed.require_supported(remote_vision)


def test_enhancer_context_output_budget_is_refused_before_pool_start() -> None:
    raw = payload()
    raw["vlm"]["enhancement"]["max_output_tokens"] = 14_336
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    with pytest.raises(UnsupportedVlmSetupError, match="output_context_overflow"):
        role_settings(resolved, "prompt_enhancer")


def test_generation_factory_forwards_the_owned_planner_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.external_openai_services import (
        create_async_openai_images_generation_client,
    )
    from image_correction.image_generation_client import AsyncImageGenerationClient

    sentinel = object()
    calls = []

    def factory(resolved: Any, *, generator_id: Any = None, managed_clients: Any = None) -> Any:
        calls.append((resolved, generator_id, managed_clients))
        return sentinel

    monkeypatch.setattr(AsyncImageGenerationClient, "from_resolved", factory)
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    pool = object()
    assert create_async_openai_images_generation_client(resolved, managed_clients=pool) is sentinel
    assert calls == [(resolved, None, pool)]


def test_external_role_refuses_plaintext_loopback_without_provider_call() -> None:
    raw = payload()
    remote = yaml.safe_load(
        (ROOT / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    remote["endpoints"] = [{"url": "http://127.0.0.1:8080/v1"}]
    remote["allow_remote_endpoint"] = True
    raw["vision"] = remote
    raw["vlm"]["providers"]["qwen-requirement-planner"]["endpoint_mode"] = "external"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    with pytest.raises(UnsupportedVlmSetupError, match="requires_https"):
        role_settings(resolved, "planner")


@pytest.mark.parametrize("wire_alias", ["transport-a", "transport-b"])
def test_wire_alias_and_registry_name_do_not_create_model_or_provider_independence(
    wire_alias: str,
) -> None:
    from image_correction.requirement_runtime import _qwen_descriptor
    from image_correction.verification_contracts import verification_relation, verification_trust
    from image_correction.vlm_selection import configured_planner_identity

    raw = payload()
    raw["vision"]["model_alias"] = wire_alias
    raw["vlm"]["providers"]["registry-alias"] = descriptor(
        provider_id="registry-alias"
    ).model_dump()
    raw["vlm"]["roles"]["planner"] = "registry-alias"
    raw["requirement_planner"]["provider"] = "registry-alias"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    planner = _qwen_descriptor(resolved)
    provider, model = configured_planner_identity(resolved)
    assert planner.provider_id == provider == "local"
    assert planner.model_id == model == "qwen35-2b"
    config = qwen_client_config_from_settings(resolved, stage="planner")
    assert config.expected_model == wire_alias
    assert config.call_identity_json is not None
    identity = json.loads(config.call_identity_json)
    assert identity["descriptor"]["model_id"] == "qwen35-2b"
    relation = verification_relation(provider, model, "qwen", "qwen35-2b")
    assert relation == "same_model"
    assert verification_trust(relation, "trust_all")
    assert not verification_trust(relation, "model")
    assert not verification_trust(relation, "provider")


def test_owned_response_retains_wire_alias_but_binds_the_qualified_model_identity() -> None:
    from image_correction.qwen_client import _normalize_completion_response

    raw = payload()
    raw["vision"]["model_alias"] = "transport-alias"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    config = qwen_client_config_from_settings(resolved, stage="audit")
    completion = {
        "id": "double",
        "model": "transport-alias",
        "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    owned = _normalize_completion_response(
        response=completion, config=config, owner_run_id="test", stage="audit", evidence_sink=None
    )
    assert owned.model == "transport-alias"
    assert owned.model_identity == "qwen35-2b"


def test_planner_simulation_cannot_relabel_a_transport_alias_as_a_stronger_model() -> None:
    from image_correction.vlm_selection import is_configured_planner_model

    raw = payload()
    raw["vision"]["model_alias"] = "transport-alias"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    assert is_configured_planner_model(resolved, "transport-alias")
    assert is_configured_planner_model(resolved, "qwen35-2b")
    assert not is_configured_planner_model(resolved, "gpt-6-luna")
