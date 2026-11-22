"""Live qualification of the managed FLUX.2 listener's global-edit projection (decision 299c).

The editor-placed ADD default of FLUX.2 is a whole-image global edit: a mask-less
``/v1/images/edits`` request that the managed listener serves through its global projection
(``flux2_operations.global_edit_capability``: no mask, capacity one). A route bound to that
projection (``config.binds_flux_global_projection``) is orderable only once this driver
observed, on the real ``editor-serve`` it owns and through the shared runner of
``images_edit_qualification``:

* the wrong-model, size and reference-overflow refusals return their fixed codes before the
  scheduler admits anything;
* one instruction edit completes and visibly changes the source;
* while that edit holds the endpoint, a second global edit from another client is refused
  with HTTP 429 ``overloaded`` and never reaches the scheduler.

The listener enforces capacity one itself for the last point (decision 300): the global
branch of ``editor_service.images_edit_route`` holds its own non-blocking admission of the
projection's ``max_concurrent_requests``. A listener that instead admits the second global
edit is classified ``queued`` (a 200) or ``other`` and the driver fails closed: no report or
evidence is written, and the route stays inert.

After a passed run the driver writes, next to the report and the route evidence:

* the ``flux2-global-edit-v1`` listener evidence (``global-edit-listener-evidence.json``)
  that ``flux_global_edit.mode: qualified`` loads;
* a route summary binding the route identity, binding, configuration and implementation
  digests, the report and both evidence files.

This module is outside the import closure of every served-evidence hash scope, so adding it
does not stale existing evidence; its summary binds its own and the shared runner's files.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .config import (
    FLUX_IMAGES_MODEL_VARIANTS,
    OpenAIImagesEditorSettings,
    ResolvedRuntimeSettings,
    binds_flux_global_projection,
)
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskTransport,
    ReferenceSupport,
)
from .flux2_operations import GLOBAL_EDIT_EVIDENCE_SCHEMA, global_edit_capability
from .image_generation import implementation_digest, json_digest
from .images_edit_capacity_one_qualification import (
    OVERLOADED_CODE,
    OVERLOADED_STATUS,
    REJECTION_CASE,
    _held_edit_with_rejection,
)
from .images_edit_qualification import (
    _EXTENSION_FIELDS,
    WRONG_MODEL,
    CaseScope,
    CaseTimings,
    EndpointProbe,
    ExerciseResult,
    ImagesEditQualificationError,
    ImagesEditQualificationPlan,
    ServedQualificationMode,
    _call_edit,
    _no_case_scope,
    _openai_client,
    _write_new,
    implementation_sha256,
    overflow_reference,
    plan_images_edit_qualification,
    record_edit_case,
    require_candidate,
    run_images_edit_qualification,
    write_exercise_inputs,
)
from .images_edit_served_evidence import (
    GLOBAL_EDIT_IMPLEMENTATION_FILES,
    GLOBAL_EDIT_REPORT_SCHEMA_VERSION,
    GLOBAL_EDIT_REPORT_TEST,
    REPORT_NAME,
    served_runtime_identity,
)
from .managed_service_server import generation_listener_digest, global_edit_listener_projection
from .openai_images_editor import (
    OPENAI_IMAGES_EDIT_EVIDENCE_REVISION,
    ManagedListenerBudget,
    OpenAIImagesEditCapabilityEvidence,
)
from .qualification_settings import QualificationCriteria

# Protocol-bound identities of this driver's report and summary.
REPORT_SCHEMA_VERSION: Final = GLOBAL_EDIT_REPORT_SCHEMA_VERSION
REPORT_TEST: Final = GLOBAL_EDIT_REPORT_TEST
SUMMARY_SCHEMA_VERSION: Final = "flux2_global_edit_route_summary_v1"
LISTENER_EVIDENCE_NAME: Final = "global-edit-listener-evidence.json"
SUMMARY_NAME: Final = "global-edit-route-summary.json"
HELD_CASE: Final = "instruction"
# The outcomes the second concurrent global edit can have; only the first one qualifies.
REJECTED_OUTCOME: Final = "rejected_429"
QUEUED_OUTCOME: Final = "queued"
OTHER_OUTCOME: Final = "other"
IMPLEMENTATION_FILES: Final = GLOBAL_EDIT_IMPLEMENTATION_FILES
_REQUIRED_CASES: Final = frozenset(
    {"wrong_model", "size_mismatch", "reference_overflow", HELD_CASE, REJECTION_CASE}
)


def plan_global_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    *,
    route_id: str,
    source_path: Path,
    source_sha256: str,
    output_directory: Path,
    prompt: str,
    seed: int,
    poll_milliseconds: int,
) -> ImagesEditQualificationPlan:
    """Validate the operator inputs of one global-projection route before anything starts.

    The route must be bound to the managed FLUX listener's global projection with capacity
    one and no references, and the listener must serve that projection in ``qualification``
    mode: a disabled listener refuses it (503) and a qualified one needs no run.
    """

    plan = plan_images_edit_qualification(
        resolved,
        route_id=route_id,
        source_path=source_path,
        source_sha256=source_sha256,
        output_directory=output_directory,
        prompt=prompt,
        seed=seed,
        strength=None,
        # The shared plan bounds the round count; this exercise runs no round.
        concurrent_rounds=1,
        poll_milliseconds=poll_milliseconds,
        references=(),
        listener_mode="micro_batch",
    )
    policy = plan.local.flux_global_edit
    if not binds_flux_global_projection(plan.binding, plan.local) or policy is None:
        raise ImagesEditQualificationError("route is not bound to the FLUX global-edit projection")
    if policy.mode != "qualification":
        raise ImagesEditQualificationError("listener flux_global_edit.mode is not 'qualification'")
    if (
        plan.binding.max_concurrent_requests != 1
        or plan.binding.max_reference_images != 0
        or plan.binding.flux_prompt_contract is None
    ):
        raise ImagesEditQualificationError(
            "global-edit binding is not capacity one without references"
        )
    if plan.security_report is not None:
        raise ImagesEditQualificationError("loopback test security is not supported here")
    # The overflow probe targets the global reference limit, not the native listener's.
    probe = dataclasses.replace(
        plan.probe, concurrency=1, served_reference_limit=policy.reference_hard_limit
    )
    return dataclasses.replace(plan, probe=probe)


def _require_global_service(probe: EndpointProbe, before: dict[str, Any]) -> EditorCapabilities:
    """Refuse a service that already ran work or does not carry the mask-capable listener."""

    concurrency = before.get("concurrency")
    advertised = before.get("images_edit")
    if (
        before.get("status") != "configured"
        or not isinstance(concurrency, dict)
        or concurrency.get("admitted") != 0
        or before.get("recent_batches") != []
        or before.get("active_endpoint_requests") != 0
    ):
        raise ImagesEditQualificationError("served endpoint is not a fresh configured service")
    # The global projection rides on the native listener, which advertises its own mask.
    if (
        not isinstance(advertised, dict)
        or advertised.get("model") != probe.model
        or advertised.get("mask_encoding") in (None, "none")
        or "seed" not in set(advertised.get("extension_fields", ()))
    ):
        raise ImagesEditQualificationError("served endpoint is not the FLUX native-mask listener")
    try:
        served = EditorCapabilities.model_validate(before["capabilities"])
        projected = global_edit_capability(served)
    except (KeyError, ValueError) as error:
        raise ImagesEditQualificationError("served capabilities are invalid") from error
    if (
        projected.mask_transport is not MaskTransport.NONE
        or projected.concurrency_mode is not ConcurrencyMode.CAPACITY_ONE
        or projected.max_concurrent_requests != 1
        or probe.concurrency != 1
    ):
        raise ImagesEditQualificationError("global projection is not a capacity-one service")
    return served


def _run_global_refusals(
    client: Any, probe: EndpointProbe, result: ExerciseResult, *, check_alive: Callable[[], None]
) -> None:
    """Send the mask-less refusal probes and require their fixed status and code."""

    width, height = probe.width, probe.height
    overflow = tuple(
        overflow_reference(probe.fixture_plan) for _ in range(probe.served_reference_limit + 1)
    )
    refusals: tuple[tuple[str, dict[str, Any], str], ...] = (
        ("wrong_model", {"model": WRONG_MODEL}, "model_mismatch"),
        (
            "size_mismatch",
            {
                "size": f"{width // probe.fixture_plan.invalid_geometry_divisor}x"
                f"{height // probe.fixture_plan.invalid_geometry_divisor}"
            },
            "size_mismatch",
        ),
        ("reference_overflow", {"references": overflow}, "reference_limit_exceeded"),
    )
    for name, call, expected_code in refusals:
        check_alive()
        status, code, candidate, elapsed = _call_edit(
            client,
            probe,
            **{"mask": None, "model": probe.model, "extension": {"seed": probe.seed}, **call},
        )
        if status != 400 or code != expected_code or candidate is not None:
            raise ImagesEditQualificationError(f"{name} was not refused as {expected_code}")
        result.cases.append(
            {"case": name, "status": status, "code": code, "elapsed_seconds": round(elapsed, 3)}
        )


def classify_second_request(case: dict[str, Any]) -> str:
    """Name what a concurrent second global edit got; only a 429 ``overloaded`` qualifies."""

    if case.get("status") == OVERLOADED_STATUS and case.get("code") == OVERLOADED_CODE:
        return REJECTED_OUTCOME
    if case.get("status") == 200:
        return QUEUED_OUTCOME
    return OTHER_OUTCOME


def exercise_global_edit_endpoint(
    probe: EndpointProbe,
    output: Path,
    *,
    qualification: QualificationCriteria,
    fetch: Callable[[], dict[str, Any]],
    check_alive: Callable[[], None] = lambda: None,
    case_scope: CaseScope = _no_case_scope,
    result: ExerciseResult | None = None,
) -> ExerciseResult:
    """Exercise the refusals, one held global edit and the fate of a concurrent second one."""

    result = ExerciseResult() if result is None else result
    before = fetch()
    _require_global_service(probe, before)
    result.service_info_before = before
    timings = CaseTimings()
    timings.observe(before)
    write_exercise_inputs(probe, output)
    client = _openai_client(probe)
    try:
        _run_global_refusals(client, probe, result, check_alive=check_alive)
    finally:
        client.close()
    if fetch().get("concurrency", {}).get("admitted") != 0:
        raise ImagesEditQualificationError("a refused request reached the scheduler")
    check_alive()
    with case_scope(HELD_CASE):
        try:
            outcome = _held_edit_with_rejection(probe, result, fetch=fetch, check_alive=check_alive)
        except ImagesEditQualificationError as error:
            rejection = next((c for c in result.cases if c["case"] == REJECTION_CASE), None)
            if rejection is None:
                raise
            rejection["second_request_outcome"] = classify_second_request(rejection)
            if rejection["second_request_outcome"] == QUEUED_OUTCOME:
                raise ImagesEditQualificationError(
                    "the listener admitted a concurrent second global edit (queued); "
                    "it does not enforce capacity one"
                ) from error
            raise
        rejection = next(c for c in result.cases if c["case"] == REJECTION_CASE)
        rejection["second_request_outcome"] = classify_second_request(rejection)
        case, metrics = record_edit_case(
            probe,
            output,
            result,
            timings,
            name=HELD_CASE,
            outcome=outcome,
            extension={"seed": probe.seed},
            references=(),
            fetch=fetch,
        )
    require_candidate(
        probe,
        metrics,
        qualification=qualification,
    )
    case["candidate_check_passed"] = True
    result.service_info_after = fetch()
    return result


def build_global_edit_evidence(
    plan_binding: OpenAIImagesEditorSettings,
    capabilities: EditorCapabilities,
    exercise: ExerciseResult,
    *,
    report_sha256: str,
    listener_budget: ManagedListenerBudget | None,
) -> OpenAIImagesEditCapabilityEvidence:
    """Derive the capacity-one route evidence from the exercised behavior alone."""

    if capabilities.model_id != plan_binding.model:
        raise ImagesEditQualificationError("served model identity differs from the binding")
    if (
        plan_binding.model_variant not in FLUX_IMAGES_MODEL_VARIANTS
        or plan_binding.flux_prompt_contract is None
        or capabilities.flux_prompt_contract != plan_binding.flux_prompt_contract
        or plan_binding.prompt_projection not in capabilities.flux_prompt_projections
    ):
        raise ImagesEditQualificationError("served FLUX prompt contract differs from the binding")
    if (
        plan_binding.mask_encoding != "none"
        or plan_binding.max_reference_images != 0
        or exercise.observed_reference_images != 0
        or exercise.reference_prompt is not None
    ):
        raise ImagesEditQualificationError("global-edit evidence is instruction-only")
    if plan_binding.max_concurrent_requests != 1:
        raise ImagesEditQualificationError("bound capacity is not one request")
    # The global projection is derived exactly as the listener derives it.
    projected = global_edit_capability(capabilities, reference_cap=0)
    if not _REQUIRED_CASES.issubset({case["case"] for case in exercise.cases}):
        raise ImagesEditQualificationError("the exercise is missing a required case")
    rejection = next((c for c in exercise.cases if c["case"] == REJECTION_CASE), None)
    if (
        rejection is None
        or classify_second_request(rejection) != REJECTED_OUTCOME
        or not exercise.capacity_rejection_observed
        or exercise.completed_requests != 1
        or exercise.rounds
    ):
        raise ImagesEditQualificationError("capacity one was not observed")
    if not set(plan_binding.extension_fields).issubset(exercise.extension_fields_tested):
        raise ImagesEditQualificationError("a bound extension field was not exercised")
    try:
        return OpenAIImagesEditCapabilityEvidence(
            reference_manifest_required=plan_binding.reference_manifest_required,
            evidence_revision=OPENAI_IMAGES_EDIT_EVIDENCE_REVISION,
            report_sha256=report_sha256,
            protocol=plan_binding.protocol,
            protocol_revision=plan_binding.protocol_revision,
            endpoint_route=plan_binding.endpoint_route,
            base_url=plan_binding.base_url,
            data_boundary=plan_binding.data_boundary,
            model=plan_binding.model,
            model_variant=plan_binding.model_variant,
            provider_id=plan_binding.provider_id,
            capability_id=projected.capability_id,
            backend_id=capabilities.backend_id,
            model_revision=capabilities.model_revision,
            runtime_id=plan_binding.runtime_id,
            runtime_revision=plan_binding.runtime_revision,
            mask_transport=MaskTransport.NONE,
            mask_encoding="none",
            extension_fields_tested=frozenset(
                name for name in _EXTENSION_FIELDS if name in exercise.extension_fields_tested
            ),
            source_size_multiple=plan_binding.source_size_multiple,
            qualification_kind="live_endpoint",
            production_qualified=plan_binding.production_qualification == "live_endpoint",
            reference_support=ReferenceSupport.NONE,
            max_reference_images=0,
            canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
            fixed_output_size=None,
            cancellation=CancellationSupport.NONE,
            idempotency=IdempotencySupport.NONE,
            concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
            output_format="png",
            source_edit_tested=True,
            base64_output_tested=True,
            model_identity_verified=True,
            mask_empty_full_partial_tested=False,
            mask_source_canvas_tested=False,
            observed_reference_images=0,
            observed_concurrent_requests=1,
            capacity_rejection_observed=True,
            reference_prompt_projection=None,
            prompt_projection=plan_binding.prompt_projection,
            flux_prompt_contract=plan_binding.flux_prompt_contract,
            qwen_prompt_contract=None,
            reference_tag_style=plan_binding.reference_tag_style,
            managed_listener_budget=listener_budget,
        )
    except ValueError as error:
        raise ImagesEditQualificationError("exercised behavior does not form evidence") from error


GLOBAL_EDIT_MODE: Final = ServedQualificationMode(
    listener_mode="micro_batch",
    schema_version=REPORT_SCHEMA_VERSION,
    test=REPORT_TEST,
    implementation_files=IMPLEMENTATION_FILES,
    exercise=exercise_global_edit_endpoint,
    build_evidence=build_global_edit_evidence,
)


def listener_evidence_document(
    plan: ImagesEditQualificationPlan, capabilities: EditorCapabilities
) -> dict[str, Any]:
    """Build the exact ``flux2-global-edit-v1`` record ``require_global_edit_evidence`` loads.

    The loader compares the whole record with its own expectation, so this builds nothing
    beyond that shape: identity, configuration, implementation and deployment, as the
    listener computes them for a qualified policy.
    """

    local = plan.local
    return {
        "schema": GLOBAL_EDIT_EVIDENCE_SCHEMA,
        "evidence_type": "gpu_live",
        "identity": {
            "model": capabilities.model_id,
            "provider_id": capabilities.provider_id,
            "model_revision": capabilities.model_revision,
            "runtime_revision": capabilities.runtime_revision,
        },
        "configuration_sha256": json_digest(global_edit_listener_projection(local)),
        "implementation_sha256": implementation_digest(),
        "deployment": {
            "base_url": local.base_url,
            "gpu_ids": list(local.gpu_ids or ()),
            "dtype": local.dtype,
            "listener_sha256": generation_listener_digest(local),
            "runtime": served_runtime_identity(),
        },
        "passed": True,
    }


def route_summary_document(
    plan: ImagesEditQualificationPlan,
    *,
    report_sha256: str,
    route_evidence_sha256: str,
    listener_evidence_sha256: str,
) -> dict[str, Any]:
    """Bind the route identity, its configuration and the implementation to the evidence."""

    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "route_id": plan.route_id,
        "binding_sha256": json_digest(plan.binding.model_dump(mode="json")),
        "configuration_sha256": json_digest(global_edit_listener_projection(plan.local)),
        "implementation_sha256": implementation_sha256(IMPLEMENTATION_FILES),
        "report_sha256": report_sha256,
        "route_evidence_sha256": route_evidence_sha256,
        "listener_evidence_sha256": listener_evidence_sha256,
    }


def run_global_edit_qualification(
    resolved: ResolvedRuntimeSettings,
    plan: ImagesEditQualificationPlan,
    *,
    config_path: Path,
) -> dict[str, Any]:
    """Run the owned listener, then publish the listener evidence and the route summary."""

    summary = run_images_edit_qualification(
        resolved, plan, config_path=config_path, mode=GLOBAL_EDIT_MODE
    )
    output = plan.output_directory
    report = loads_bounded(
        (output / REPORT_NAME).read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH
    )
    capabilities = EditorCapabilities.model_validate(report["served"]["capabilities"])
    listener_bytes = (
        json.dumps(
            listener_evidence_document(plan, capabilities),
            sort_keys=True,
            indent=2,
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )
    listener_sha256 = _write_new(output / LISTENER_EVIDENCE_NAME, listener_bytes)
    summary_document = route_summary_document(
        plan,
        report_sha256=summary["report_sha256"],
        route_evidence_sha256=summary["evidence_sha256"],
        listener_evidence_sha256=listener_sha256,
    )
    summary_bytes = (
        json.dumps(summary_document, sort_keys=True, indent=2, allow_nan=False).encode("utf-8")
        + b"\n"
    )
    summary_sha256 = _write_new(output / SUMMARY_NAME, summary_bytes)
    root = resolved.project_paths.root
    return {
        **summary,
        "listener_evidence": (output / LISTENER_EVIDENCE_NAME).relative_to(root).as_posix(),
        "listener_evidence_sha256": listener_sha256,
        "route_summary": (output / SUMMARY_NAME).relative_to(root).as_posix(),
        "route_summary_sha256": summary_sha256,
    }


def main(argv: Sequence[str] | None = None) -> int:
    from .config import load_runtime_settings

    parser = argparse.ArgumentParser(
        prog="python -m image_correction.flux2_global_edit_qualification",
        description="Live qualification of the managed FLUX.2 global-edit route.",
    )
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--route-id", required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--poll-milliseconds", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        plan = plan_global_edit_qualification(
            resolved,
            route_id=args.route_id,
            source_path=args.source,
            source_sha256=args.source_sha256,
            output_directory=args.output_dir,
            prompt=args.prompt,
            seed=args.seed,
            poll_milliseconds=args.poll_milliseconds,
        )
        summary = run_global_edit_qualification(resolved, plan, config_path=args.config)
    except ImagesEditQualificationError as error:
        print(json.dumps({"status": "failed", "reason": str(error)[:200]}))
        return 2
    except Exception as error:
        # Setup failures (profile, artifact or process ownership) keep only their type.
        print(json.dumps({"status": "failed", "reason": type(error).__name__}))
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
