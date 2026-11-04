"""Assembly of the merged VLM step and its eight keys on the served path (R3-MERGED-VLM M3a).

Pre-mortem attack class 6 (configuration): ``merged_vlm.mode: on`` without a concept source
(neither injected nor composed from ``merged_vlm.concepts``), the prompt target or a local-only
planner chain is refused at assembly (no empty fallback, no silent ``off``), and each of the eight
keys changes what the assembled runtime does. The Qwen transport is the labelled
``TransportDouble``; nothing here is a live call.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import MergedVlmSettings, ResolvedRuntimeSettings
from image_correction.merged_concept_source import KnowledgeConceptSource
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_service import (
    MergedStep,
    MergedTarget,
    MergedVlmService,
    QwenMergedTransport,
)
from image_correction.requirement_runtime import (
    RequirementAuditRuntime,
    requirement_audit_runtime_from_settings,
)
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.merged_vlm_service_doubles import (
    SETTINGS,
    TARGET,
    ConceptSourceDouble,
    TransportDouble,
    natural,
    oracle,
)
from tests.unit.test_requirement_runtime import (
    _resolved,
    _unused_async_qwen_context,
    _unused_qwen_context,
)


def _on(resolved: ResolvedRuntimeSettings, **updates: Any) -> ResolvedRuntimeSettings:
    block = MergedVlmSettings.model_validate({**SETTINGS, **updates})
    return replace(resolved, settings=resolved.settings.model_copy(update={"merged_vlm": block}))


def _assemble(
    resolved: ResolvedRuntimeSettings,
    *,
    source: Any = "default",
    target: MergedTarget | None = TARGET,
    transport: Any = None,
) -> RequirementAuditRuntime:
    return requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        merged_concept_source=ConceptSourceDouble() if source == "default" else source,
        merged_target=target,
        merged_transport=transport,
    )


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _step(count: int = 1, text: str = "a red cat") -> MergedStep:
    return MergedStep(
        edit_instruction=False,
        mode="generate",
        job_id="job-1",
        original=natural(text),
        enhanced=None,
        source_image=None,
        concepts=tuple(
            RetrievedConcept(f"c{index}", f"Concept {index}", "d" * 40) for index in range(count)
        ),
        target=TARGET,
        allow_cloud=False,
        escalation_job_id=None,
    )


# ----------------------------------------------------------------------------- refusals


def _without_concepts_block(resolved: ResolvedRuntimeSettings) -> ResolvedRuntimeSettings:
    """A mode-on block that skipped validation and lacks ``concepts`` (never loadable from YAML)."""

    block = resolved.settings.merged_vlm
    assert block is not None
    broken = block.model_copy(update={"concepts": None})
    return replace(resolved, settings=resolved.settings.model_copy(update={"merged_vlm": broken}))


def test_mode_on_without_a_concept_source_is_refused_at_assembly(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match=r"merged_vlm\.concepts is required"):
        _assemble(_without_concepts_block(_on(_resolved(project_tmp))), source=None)


def test_mode_on_composes_the_product_source_when_none_is_injected(project_tmp: Path) -> None:
    runtime = _assemble(_on(_resolved(project_tmp)), source=None)

    assert isinstance(runtime.merged_concept_source, KnowledgeConceptSource)
    assert runtime.merged_concept_source is not None
    # Assembly is inert: the key file does not exist and the first retrieval, not the assembly,
    # reports it as the closed failure that caps the job.
    found = _run(runtime.merged_concept_source.concepts(original=natural("a red cat"), job_id="j"))
    assert tuple(found) == ()
    assert found.retrieval is not None and found.retrieval.failure == "client_unavailable"
    runtime.close()


def test_the_product_source_deadline_is_the_profile_retrieval_seconds(project_tmp: Path) -> None:
    resolved = _on(_resolved(project_tmp))
    block = resolved.settings.merged_vlm
    assert block is not None and block.concepts is not None
    for seconds in (block.concepts.retrieval_seconds, 7.5):
        changed = block.model_copy(
            update={"concepts": block.concepts.model_copy(update={"retrieval_seconds": seconds})}
        )
        runtime = _assemble(
            replace(
                resolved, settings=resolved.settings.model_copy(update={"merged_vlm": changed})
            ),
            source=None,
        )
        assert isinstance(runtime.merged_concept_source, KnowledgeConceptSource)
        assert runtime.merged_concept_source._deadline == seconds
        runtime.close()


def test_mode_on_without_the_prompt_target_is_refused_at_assembly(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="needs the edit prompt target"):
        _assemble(_on(_resolved(project_tmp)), target=None)


def test_mode_on_over_a_cloud_planner_chain_is_refused_at_assembly(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="must be exactly local_vlm"):
        _assemble(_on(_resolved(project_tmp, fallback=True)))


def test_a_refused_assembly_leaves_no_runtime_to_close(project_tmp: Path) -> None:
    # The refusal comes before any pool or ledger is built: nothing is half-owned.
    with pytest.raises(ValueError):
        _assemble(_without_concepts_block(_on(_resolved(project_tmp))), source=None)
    with pytest.raises(ValueError):
        _assemble(_on(_resolved(project_tmp)), target=None)


# ----------------------------------------------------------------------------- mode


def test_mode_off_builds_no_merged_service_even_when_a_source_is_supplied(
    project_tmp: Path,
) -> None:
    resolved = _on(_resolved(project_tmp), mode="off", concepts=None)

    runtime = _assemble(resolved)

    assert runtime.merged_service is None and runtime.merged_concept_source is None
    runtime.close()


def test_a_profile_without_the_block_builds_no_merged_service(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    bare = replace(resolved, settings=resolved.settings.model_copy(update={"merged_vlm": None}))

    runtime = _assemble(bare, source=None, target=None)

    assert runtime.merged_service is None
    runtime.close()


def test_mode_on_shares_one_service_and_the_injected_source_with_the_runtime(
    project_tmp: Path,
) -> None:
    source = ConceptSourceDouble()
    runtime = _assemble(_on(_resolved(project_tmp)), source=source)

    assert isinstance(runtime.merged_service, MergedVlmService)
    assert runtime.merged_concept_source is source
    assert isinstance(runtime.merged_service._transport, QwenMergedTransport)
    runtime.close()


# ----------------------------------------------------------------------------- the eight keys


def test_local_timeout_reaches_the_transport_and_the_derived_stage_budget(
    project_tmp: Path,
) -> None:
    resolved = _on(_resolved(project_tmp), local_timeout_seconds=7.5)
    cleanup = resolved.settings.requirement_planner.cleanup_timeout_seconds

    runtime = _assemble(resolved)

    service = runtime.merged_service
    assert service is not None
    assert service._transport._request_timeout_seconds == 7.5  # type: ignore[attr-defined]
    assert service.stage_seconds == 7.5 + SETTINGS["escalation_timeout_seconds"] + cleanup
    runtime.close()


def test_escalation_timeout_reaches_the_derived_stage_budget_only(project_tmp: Path) -> None:
    resolved = _on(_resolved(project_tmp), escalation_timeout_seconds=4.25)
    cleanup = resolved.settings.requirement_planner.cleanup_timeout_seconds

    runtime = _assemble(resolved)

    assert runtime.merged_service is not None
    assert runtime.merged_service.stage_seconds == (
        SETTINGS["local_timeout_seconds"] + 4.25 + cleanup
    )
    runtime.close()


@pytest.mark.parametrize("attempts", [1, 2])
def test_local_attempts_is_the_number_of_calls_before_the_step_gives_up(
    project_tmp: Path, attempts: int
) -> None:
    transport = TransportDouble(default=MergedVlmDouble.malformed({"c0": "wanted"}, "not_json"))
    runtime = _assemble(_on(_resolved(project_tmp), local_attempts=attempts), transport=transport)
    assert runtime.merged_service is not None

    outcome = _run(runtime.merged_service.run(_step()))

    assert outcome.call.calls == attempts and len(transport.attempts) == attempts
    assert outcome.failure == "not_json"
    runtime.close()


def test_max_concepts_per_call_bounds_the_concepts_a_step_may_carry(project_tmp: Path) -> None:
    transport = TransportDouble(default=oracle({}))
    runtime = _assemble(_on(_resolved(project_tmp), max_concepts_per_call=2), transport=transport)
    assert runtime.merged_service is not None

    assert runtime.merged_service.limits.max_concepts_per_call == 2
    with pytest.raises(ValueError, match="max_concepts_per_call"):
        _run(runtime.merged_service.run(_step(3)))
    assert transport.attempts == []
    runtime.close()


def test_description_max_characters_cuts_what_the_model_is_shown(project_tmp: Path) -> None:
    gold = {"c0": "wanted"}
    double = oracle(gold)
    transport = TransportDouble(default=double)
    runtime = _assemble(
        _on(_resolved(project_tmp), description_max_characters=7), transport=transport
    )
    assert runtime.merged_service is not None

    _run(runtime.merged_service.run(_step(1)))

    (rendered,) = double.requests
    assert "d" * 7 in rendered.user_text and "d" * 8 not in rendered.user_text
    runtime.close()


def test_max_reason_characters_is_the_schema_bound_of_the_reasons(project_tmp: Path) -> None:
    double = oracle({"c0": "wanted"})
    runtime = _assemble(
        _on(_resolved(project_tmp), max_reason_characters=11),
        transport=TransportDouble(default=double),
    )
    assert runtime.merged_service is not None

    _run(runtime.merged_service.run(_step(1)))

    (rendered,) = double.requests
    reason = rendered.response_schema["properties"]["concepts"]["items"]["properties"]["reason"]
    assert reason["maxLength"] == 11
    runtime.close()


def test_a_reply_with_a_longer_reason_than_the_profile_allows_is_unavailable(
    project_tmp: Path,
) -> None:
    class Long(MergedVlmDouble):
        def _payload(self, rendered: Any, *, flip: bool) -> dict[str, Any]:
            payload = super()._payload(rendered, flip=flip)
            for item in payload["concepts"]:
                item["reason"] = "r" * 12
            return payload

    transport = TransportDouble(default=Long(gold={"c0": "wanted"}))
    runtime = _assemble(_on(_resolved(project_tmp), max_reason_characters=11), transport=transport)
    assert runtime.merged_service is not None

    outcome = _run(runtime.merged_service.run(_step(1)))

    assert outcome.reply is None and outcome.failure is not None
    runtime.close()


def test_candidate_check_is_read_by_the_generation_stage_assembly(project_tmp: Path) -> None:
    from types import SimpleNamespace

    from image_correction.generation_pipeline_runtime import merged_generation_step

    runtime = _assemble(_on(_resolved(project_tmp), candidate_check="structured_then_vlm"))
    settings = runtime_settings(project_tmp, candidate_check="structured_then_vlm")

    with pytest.raises(ValueError, match="needs a configured prompt enhancer"):
        merged_generation_step(settings, runtime, None)  # type: ignore[arg-type]
    step = merged_generation_step(
        settings,
        runtime,
        SimpleNamespace(can_check_with_vlm=True),  # type: ignore[arg-type]
    )
    assert step is not None and step.structured_only is False
    runtime.close()


def runtime_settings(project_tmp: Path, **updates: Any) -> Any:
    return _on(_resolved(project_tmp), **updates).settings
