"""Live qualification of a capacity-one managed Images Edit endpoint (R2 WP12-B2b).

Decision 56: a Qwen-Image-2.1 listener that serves one request at a time (2048x2048 on the
8 GB profile) binds ``openai_images_edit_probe_v7`` evidence (v6 before R3-A1) with
``CAPACITY_ONE`` concurrency. That evidence claims only what this driver observes on the real
``editor-serve`` it owns, through the shared runner of ``images_edit_qualification``:

* the served capability is ``capacity_one`` with one request, and the served capacity has
  one request, one batch and one worker;
* the wrong-model, mask, size and reference-overflow refusals return their fixed codes
  before the scheduler admits anything;
* one instruction edit completes and visibly changes the source;
* while that edit holds the endpoint's only admission (``active_endpoint_requests`` is 1),
  a second request from another client receives HTTP 429 ``overloaded`` with no candidate,
  and the scheduler never sees it;
* afterwards the scheduler has admitted and completed exactly one request and released the
  model.

There is no micro-batching and no concurrent round to measure. The listener passes no uvicorn
``limit_concurrency`` (``service-signals/1``, S1): uvicorn counts every open connection, signal
polls included, and answers a plain-text 503, so the one admission is the application's alone
and the status read and the refused request always reach the application (its 429). The driver
still closes its status connection and waits one poll interval before it sends that request.
A status read that fails while the edit is held ends the run as a qualification error.

This module is outside the micro-batch driver's hash scope, so adding it does not stale
micro-batch served evidence; its own report binds both drivers.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final

import httpx

from image_correction.wait_limits import bounded_wait

from .config import OpenAIImagesEditorSettings, ResolvedRuntimeSettings
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskTransport,
    ReferenceSupport,
)
from .images_edit_qualification import (
    _EXTENSION_FIELDS,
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
    plan_images_edit_qualification,
    record_edit_case,
    require_candidate,
    require_fresh_service,
    run_images_edit_qualification,
    run_refusals,
    write_exercise_inputs,
)
from .images_edit_served_evidence import (
    CAPACITY_ONE_IMPLEMENTATION_FILES,
    CAPACITY_ONE_REPORT_SCHEMA_VERSION,
    CAPACITY_ONE_REPORT_TEST,
)
from .openai_images_editor import (
    ManagedListenerBudget,
    OpenAIImagesEditCapabilityEvidence,
)
from .prompt_contract import family_for_variant
from .qualification_settings import QualificationCriteria
from .qwen_prompt_contract import QWEN_MODEL_FAMILY

# The report identity and hash scope live in ``images_edit_served_evidence``, which
# composition re-checks without importing this driver (R2 WP12-B2d).
REPORT_SCHEMA_VERSION: Final = CAPACITY_ONE_REPORT_SCHEMA_VERSION
REPORT_TEST: Final = CAPACITY_ONE_REPORT_TEST
# Protocol-bound case names of this exercise.
HELD_CASE: Final = "instruction"
REJECTION_CASE: Final = "capacity_rejection"
# Protocol-bound refusal a capacity-one endpoint gives a second concurrent request.
OVERLOADED_STATUS: Final = 429
OVERLOADED_CODE: Final = "overloaded"
IMPLEMENTATION_FILES: Final = CAPACITY_ONE_IMPLEMENTATION_FILES
_REQUIRED_CASES: Final = frozenset(
    {
        "wrong_model",
        "mask_unsupported",
        "size_mismatch",
        "reference_overflow",
        HELD_CASE,
        REJECTION_CASE,
    }
)


def plan_capacity_one_qualification(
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
    """Validate the operator inputs of one capacity-one route before anything starts.

    The shared plan checks the binding, listener and inputs; a capacity-one binding has
    no references, no strength field and exactly one request.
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
        listener_mode="capacity_one",
    )
    if (
        plan.binding.max_concurrent_requests != 1
        or plan.local.max_concurrent_requests != 1
        or plan.probe.served_reference_limit != 0
        or plan.probe.native_mask
    ):
        raise ImagesEditQualificationError("route is not a capacity-one Images Edit binding")
    return plan


def _require_capacity_one_service(probe: EndpointProbe, before: dict[str, Any]) -> None:
    capacity = before.get("capacity")
    try:
        served = EditorCapabilities.model_validate(before["capabilities"])
    except (KeyError, ValueError) as error:
        raise ImagesEditQualificationError("served capabilities are invalid") from error
    if (
        served.concurrency_mode is not ConcurrencyMode.CAPACITY_ONE
        or served.max_concurrent_requests != 1
        or probe.concurrency != 1
        or not isinstance(capacity, dict)
        or (
            capacity.get("max_concurrent_requests"),
            capacity.get("max_batch_size"),
            capacity.get("worker_count"),
        )
        != (1, 1, 1)
        or before.get("active_endpoint_requests") != 0
    ):
        raise ImagesEditQualificationError("served endpoint is not a capacity-one service")


def exercise_capacity_one_endpoint(
    probe: EndpointProbe,
    output: Path,
    *,
    qualification: QualificationCriteria,
    fetch: Callable[[], dict[str, Any]],
    check_alive: Callable[[], None] = lambda: None,
    case_scope: CaseScope = _no_case_scope,
    result: ExerciseResult | None = None,
) -> ExerciseResult:
    """Exercise the refusals, one held edit and the 429 of a concurrent second request."""

    result = ExerciseResult() if result is None else result
    before = fetch()
    require_fresh_service(probe, before)
    _require_capacity_one_service(probe, before)
    result.service_info_before = before
    timings = CaseTimings()
    timings.observe(before)
    masks, edit_mask = write_exercise_inputs(probe, output)
    client = _openai_client(probe)
    try:
        run_refusals(client, probe, masks, edit_mask, result, check_alive=check_alive)
    finally:
        client.close()
    if fetch().get("concurrency", {}).get("admitted") != 0:
        raise ImagesEditQualificationError("a refused request reached the scheduler")
    check_alive()
    with case_scope(HELD_CASE):
        outcome = _held_edit_with_rejection(probe, result, fetch=fetch, check_alive=check_alive)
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


def _held_edit_with_rejection(
    probe: EndpointProbe,
    result: ExerciseResult,
    *,
    fetch: Callable[[], dict[str, Any]],
    check_alive: Callable[[], None],
) -> tuple[int, str | None, bytes | None, float]:
    """Hold the one admission with an edit and send a second request meanwhile.

    The rejection is recorded as soon as it returns, before the held edit completes, so
    a run that fails later keeps it.
    """

    outcome: list[tuple[int, str | None, bytes | None, float] | BaseException] = []

    def held() -> None:
        client = _openai_client(probe)
        try:
            outcome.append(
                _call_edit(
                    client, probe, mask=None, model=probe.model, extension={"seed": probe.seed}
                )
            )
        except BaseException as error:  # reported below; the thread must not die silently
            outcome.append(error)
        finally:
            client.close()

    started = time.monotonic()
    thread = threading.Thread(target=held, daemon=True)
    thread.start()
    deadline = started + probe.request_timeout_seconds
    while True:
        check_alive()
        try:
            active = fetch().get("active_endpoint_requests")
        except (httpx.HTTPError, ValueError) as error:
            raise ImagesEditQualificationError(
                "the service status could not be read while the edit was held"
            ) from error
        if active == 1:
            break
        if not thread.is_alive():
            raise ImagesEditQualificationError("the held edit ended before it was observed")
        if time.monotonic() >= deadline:
            raise ImagesEditQualificationError("the held edit was never admitted")
        time.sleep(bounded_wait(probe.poll_seconds))
    # Each status read closes its connection. One poll interval lets the listener release
    # that connection's uvicorn slot before the second request arrives.
    time.sleep(bounded_wait(probe.poll_seconds))
    sent_after = time.monotonic() - started
    client = _openai_client(probe)
    try:
        status, code, candidate, elapsed = _call_edit(
            client, probe, mask=None, model=probe.model, extension={"seed": probe.seed}
        )
    finally:
        client.close()
    held_in_flight = thread.is_alive()
    result.cases.append(
        {
            "case": REJECTION_CASE,
            "status": status,
            "code": code,
            "elapsed_seconds": round(elapsed, 3),
            "sent_after_held_start_seconds": round(sent_after, 3),
            "held_request_in_flight": held_in_flight,
        }
    )
    if (
        status != OVERLOADED_STATUS
        or code != OVERLOADED_CODE
        or candidate is not None
        or not held_in_flight
    ):
        raise ImagesEditQualificationError(
            "a concurrent second request was not refused as overloaded"
        )
    result.capacity_rejection_observed = True
    thread.join(timeout=bounded_wait(probe.request_timeout_seconds + probe.settle_timeout_seconds))
    if thread.is_alive():
        raise ImagesEditQualificationError("the held edit did not finish in its bound")
    (value,) = outcome
    if isinstance(value, BaseException):
        raise ImagesEditQualificationError("the held edit failed") from value
    return value


def build_capacity_one_evidence(
    plan_binding: OpenAIImagesEditorSettings,
    capabilities: EditorCapabilities,
    exercise: ExerciseResult,
    *,
    report_sha256: str,
    listener_budget: ManagedListenerBudget | None,
) -> OpenAIImagesEditCapabilityEvidence:
    """Derive capacity-one v7 evidence from the exercised behavior alone."""

    if capabilities.model_id != plan_binding.model:
        raise ImagesEditQualificationError("served model identity differs from the binding")
    family = family_for_variant(plan_binding.model_variant)
    if (
        family is None
        or family.model_family != QWEN_MODEL_FAMILY
        or plan_binding.prompt_contract is None
        or capabilities.prompt_contract != plan_binding.prompt_contract
    ):
        raise ImagesEditQualificationError("served Qwen prompt contract differs from the binding")
    if (
        plan_binding.mask_encoding != "none"
        or capabilities.mask_transport is not MaskTransport.NONE
        or plan_binding.max_reference_images != 0
        or capabilities.max_reference_images != 0
        or exercise.observed_reference_images != 0
        or exercise.reference_prompt is not None
    ):
        raise ImagesEditQualificationError("capacity-one evidence is instruction-only")
    if (
        capabilities.concurrency_mode is not ConcurrencyMode.CAPACITY_ONE
        or plan_binding.max_concurrent_requests != 1
    ):
        raise ImagesEditQualificationError("served or bound capacity is not one request")
    if not _REQUIRED_CASES.issubset({case["case"] for case in exercise.cases}):
        raise ImagesEditQualificationError("the exercise is missing a required case")
    if (
        not exercise.capacity_rejection_observed
        or exercise.completed_requests != 1
        or exercise.rounds
    ):
        raise ImagesEditQualificationError("capacity one was not observed")
    if not set(plan_binding.extension_fields).issubset(exercise.extension_fields_tested):
        raise ImagesEditQualificationError("a bound extension field was not exercised")
    try:
        return OpenAIImagesEditCapabilityEvidence(
            reference_manifest_required=plan_binding.reference_manifest_required,
            evidence_revision=family.current_evidence_revision,
            report_sha256=report_sha256,
            protocol=plan_binding.protocol,
            protocol_revision=plan_binding.protocol_revision,
            endpoint_route=plan_binding.endpoint_route,
            base_url=plan_binding.base_url,
            data_boundary=plan_binding.data_boundary,
            model=plan_binding.model,
            model_variant=plan_binding.model_variant,
            provider_id=plan_binding.provider_id,
            capability_id=capabilities.capability_id,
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
            prompt_contract=plan_binding.prompt_contract,
            reference_tag_style=plan_binding.reference_tag_style,
            managed_listener_budget=listener_budget,
        )
    except ValueError as error:
        raise ImagesEditQualificationError("exercised behavior does not form evidence") from error


CAPACITY_ONE_MODE: Final = ServedQualificationMode(
    listener_mode="capacity_one",
    schema_version=REPORT_SCHEMA_VERSION,
    test=REPORT_TEST,
    implementation_files=IMPLEMENTATION_FILES,
    exercise=exercise_capacity_one_endpoint,
    build_evidence=build_capacity_one_evidence,
)


def run_capacity_one_qualification(
    resolved: ResolvedRuntimeSettings,
    plan: ImagesEditQualificationPlan,
    *,
    config_path: Path,
) -> dict[str, Any]:
    """Run the owned capacity-one endpoint and publish its report and evidence."""

    return run_images_edit_qualification(
        resolved, plan, config_path=config_path, mode=CAPACITY_ONE_MODE
    )


def main(argv: Sequence[str] | None = None) -> int:
    from .config import load_runtime_settings

    parser = argparse.ArgumentParser(
        prog="python -m image_correction.images_edit_capacity_one_qualification",
        description="Live qualification of a capacity-one managed Images Edit endpoint.",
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
        plan = plan_capacity_one_qualification(
            resolved,
            route_id=args.route_id,
            source_path=args.source,
            source_sha256=args.source_sha256,
            output_directory=args.output_dir,
            prompt=args.prompt,
            seed=args.seed,
            poll_milliseconds=args.poll_milliseconds,
        )
        summary = run_capacity_one_qualification(resolved, plan, config_path=args.config)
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
