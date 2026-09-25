"""No-network tests for Qwen visual-verification production composition."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

import image_correction.visual_composition as composition_module
from image_correction.config import load_runtime_settings
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CanvasRequest,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    IdempotencySupport,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    PreservationBinding,
    PreservationMode,
    RawCandidateProvenance,
    ReferenceSupport,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.immutables import deep_thaw
from image_correction.qwen_client import (
    ManagedQwenClientPool,
    QwenClient,
    QwenClientError,
)
from image_correction.references import ReferenceRole
from image_correction.technical_verifier import (
    TechnicalCheck,
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    TechnicalVerificationReport,
)
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    QwenVisualVerifierTransport,
    ReviewedVisualContext,
    VisualCompositionError,
    VisualEvidenceStore,
    build_visual_verification_request,
    visual_pipeline_verifier_from_settings,
)
from image_correction.visual_verifier import (
    VerificationPreservationInput,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.config_factories import TestQwenClientConfig as QwenClientConfig


def _png(color: str) -> bytes:
    image = Image.new("RGB", (5, 3), color)
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def _image(image_id: str, role: ImageRole, color: str) -> ImagePayload:
    data = _png(color)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=5, height=3),
            byte_count=len(data),
        ),
        data=data,
    )


def _valid_output() -> dict[str, object]:
    return {
        "schema_version": "0.5",
        "stage": "verify",
        "checks": [
            {
                "requirement_id": "requirement-1",
                "status": "satisfied",
                "evidence": "The approved emblem is visible.",
            }
        ],
        "preservation_checks": [
            {
                "preservation_id": "preserve-1",
                "status": "passed",
                "evidence": "Identity and background remain consistent.",
            }
        ],
        "new_issues": [],
        "uncertainties": [],
        "recommendation": "accept",
    }


def _visual_request(*, request_id: str = "verify-1") -> VisualVerificationRequest:
    return VisualVerificationRequest(
        request_id=request_id,
        original_prompt="A person wearing a cap with the approved emblem.",
        requirements=(
            VerificationRequirementInput(
                requirement_id="requirement-1",
                text="The cap has the approved emblem.",
                mandatory=True,
            ),
        ),
        preservation_goals=(
            VerificationPreservationInput(
                preservation_id="preserve-1",
                text="Preserve identity and background.",
                mandatory=True,
            ),
        ),
        source=_image("source-image", ImageRole.SOURCE, "black"),
        candidate=_image("candidate-image", ImageRole.CANDIDATE, "red"),
        references=(
            VerificationReference(
                reference_id="reference-1",
                image=_image("reference-image", ImageRole.REFERENCE, "blue"),
                role_description="Approved emblem identity only.",
                requirement_ids=("requirement-1",),
            ),
        ),
        planner_provider_id="qwen",
        planner_model_id="qwen-model",
    )


def _response(content: str, *, model: str = "qwen-model") -> SimpleNamespace:
    return SimpleNamespace(
        id="completion-1",
        model=model,
        choices=(
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content=content),
            ),
        ),
    )


class CapturingCompletionTransport:
    def __init__(self, content: str | None = None) -> None:
        self.content = content or json.dumps(_valid_output())
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def create_completion(
        self,
        *,
        messages: Sequence[Mapping[str, Any]],
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        response_schema: Mapping[str, Any] | None,
    ) -> object:
        self.calls.append(
            {
                "messages": messages,
                "model": model,
                "timeout_seconds": timeout_seconds,
                "max_output_tokens": max_output_tokens,
                "response_schema": response_schema,
            }
        )
        return _response(self.content, model=model)

    def close(self) -> None:
        self.closed = True


class ObservationCompletionTransport(CapturingCompletionTransport):
    """Answer an observation-first schema with the first allowed (positive) answer."""

    def create_completion(self, **kwargs: Any) -> object:
        schema = kwargs["response_schema"]
        assert schema is not None and "checks" not in schema["properties"]
        reply: dict[str, Any] = {}
        for key, item in schema["properties"].items():
            properties = item["properties"]
            value = {
                "evidence": "The candidate matches.",
                "answer": properties["answer"]["enum"][0],
            }
            if "requirement" in properties:
                value = {"requirement": properties["requirement"]["const"], **value}
            reply[key] = value
        self.content = json.dumps(reply)
        return super().create_completion(**kwargs)


def _client_context(
    project_root: Path,
    transport: CapturingCompletionTransport,
    *,
    base_url: str = "http://127.0.0.1:8080/v1",
    expected_model: str = "qwen-model",
) -> Any:
    @contextmanager
    def open_client() -> Iterator[QwenClient]:
        with QwenClient(
            project_root=project_root,
            config=QwenClientConfig(
                base_url=base_url,
                expected_model=expected_model,
                allow_remote_endpoint=base_url.startswith("https://"),
            ),
            transport=transport,
        ) as client:
            yield client

    return open_client


@pytest.mark.asyncio
async def test_transport_maps_exact_openai_shape_schema_order_and_raw_evidence(
    project_root: Path,
) -> None:
    completion = CapturingCompletionTransport()
    evidence = VisualEvidenceStore()
    transport = QwenVisualVerifierTransport(
        client_context=_client_context(project_root, completion),
        expected_model_id="qwen-model",
        evidence_store=evidence,
    )
    verifier = VisualVerifier(
        project_root,
        VisualVerifierSettings(protocol="full_payload_v06", verifier_model_id="qwen-model"),
        transport,
    )

    report = await verifier.verify_live(_visual_request())

    assert report.payload.recommendation == "accept"
    assert len(completion.calls) == 1
    call = completion.calls[0]
    assert call["model"] == "qwen-model"
    assert call["response_schema"] == deep_thaw(
        verifier.build_call(_visual_request()).response_schema
    )
    assert isinstance(call["response_schema"]["properties"], dict)
    messages = call["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    content = messages[1]["content"]
    assert [item["text"] for item in content if item["type"] == "text"][:3] == [
        "IMAGE_LABEL: SOURCE",
        "IMAGE_LABEL: CANDIDATE",
        "IMAGE_LABEL: REFERENCE:reference-1",
    ]
    encoded_images = [item["image_url"]["url"] for item in content if item["type"] == "image_url"]
    expected = _visual_request()
    assert encoded_images == [
        _data_url(expected.source.data),
        _data_url(expected.candidate.data),
        _data_url(expected.references[0].image.data),
    ]
    retained = evidence.for_request("verify-1")
    assert retained is not None
    assert retained.response.response_id == "completion-1"
    assert retained.response.content == completion.content
    assert completion.closed


def _data_url(data: bytes) -> str:
    import base64

    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def _editor_inputs() -> tuple[
    ReviewedVisualContext,
    EditRequest,
    EditorResult,
    TechnicalVerificationReport,
]:
    source = _image("editor-source", ImageRole.SOURCE, "black")
    candidate = _image("editor-candidate", ImageRole.CANDIDATE, "red")
    reference = _image("editor-reference", ImageRole.REFERENCE, "blue")
    plan_sha256 = "a" * 64
    prompt = "portrait, approved emblem, outdoors"
    capabilities = EditorCapabilities(
        capability_id="capability-1",
        backend_id="backend-1",
        provider_id="provider-1",
        model_id="model-1",
        model_revision="model-revision-1",
        runtime_revision="runtime-revision-1",
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.SINGLE,
        max_reference_images=1,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.NONE,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
    )
    request = EditRequest(
        request_id="request-1",
        plan_id="plan-1",
        plan_sha256=plan_sha256,
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id="requirement-1",
                text="The cap has the approved emblem.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id="preserve-1",
                text="Preserve identity and background.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id="region-1",
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=("requirement-1",),
                edit_ids=("edit-1",),
                source_sha256=source.descriptor.sha256,
                description="Visible cap region.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id="edit-1",
                requirement_ids=("requirement-1",),
                region_ids=("region-1",),
                reference_ids=("reference-1",),
                preservation_ids=("preserve-1",),
                change_instruction="Repair the emblem only.",
            ),
        ),
        references=(
            EditorReferenceBinding(
                reference_id="reference-1",
                image=reference,
                role=ReferenceRole.IDENTITY_REFERENCE,
                role_description="Approved emblem identity only.",
                requirement_ids=("requirement-1",),
                edit_ids=("edit-1",),
                region_ids=("region-1",),
                allowed_transfers=("emblem geometry",),
                do_not_transfer=("person identity", "background"),
            ),
        ),
        selected_mask_transport=MaskTransport.NONE,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities,
    )
    result = EditorResult(
        request_id=request.request_id,
        capability_id=capabilities.capability_id,
        status=EditorResultStatus.COMPLETED,
        candidate=candidate,
        provenance=RawCandidateProvenance(
            provenance_id="provenance-1",
            request_id=request.request_id,
            capability_id=capabilities.capability_id,
            raw_candidate_image_id=candidate.descriptor.image_id,
            raw_candidate_sha256=candidate.descriptor.sha256,
            raw_candidate_byte_count=candidate.descriptor.byte_count,
            raw_candidate_retained=True,
        ),
    )
    technical = TechnicalVerificationReport(
        outcome=TechnicalOutcome.PASSED,
        source_sha256=source.descriptor.sha256,
        candidate_sha256=candidate.descriptor.sha256,
        checks=tuple(
            TechnicalCheck(
                check_id=check_id,
                status=TechnicalCheckStatus.PASSED,
                reason="Injected deterministic test evidence.",
            )
            for check_id in TechnicalCheckId
        ),
    )
    context = ReviewedVisualContext(
        plan_id=request.plan_id,
        plan_sha256=plan_sha256,
        original_prompt=prompt,
        original_prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        source_sha256=source.descriptor.sha256,
        config_sha256="b" * 64,
        planner_provider_id="qwen",
        planner_model_id="qwen-model",
        applicable_knowledge={"emblem": "approved geometry"},
        reviewed=True,
        frozen=True,
    )
    return context, request, result, technical


def test_builder_preserves_reviewed_bindings_and_default_deny_reference_role() -> None:
    context, request, result, technical = _editor_inputs()

    built = build_visual_verification_request(context, request, result, technical)

    assert built.original_prompt == context.original_prompt
    assert built.source.data is request.source.data
    assert built.candidate.data is result.candidate.data  # type: ignore[union-attr]
    assert [item.requirement_id for item in built.requirements] == ["requirement-1"]
    assert built.region_scope_summary["region-1"] == {
        "support_kind": "visible",
        "description": "Visible cap region.",
        "requirement_ids": ("requirement-1",),
        "edit_ids": ("edit-1",),
    }
    role = json.loads(built.references[0].role_description)
    assert role == {
        "allowed_transfers": ["emblem geometry"],
        "description": "Approved emblem identity only.",
        "do_not_transfer": ["person identity", "background"],
        "role": "identity_reference",
    }
    assert built.references[0].requirement_ids == ("requirement-1",)
    assert built.references[0].preservation_ids == ()

    stale_result = result.model_copy(update={"request_id": "other-request"})
    with pytest.raises(VisualCompositionError) as error:
        build_visual_verification_request(context, request, stale_result, technical)
    assert error.value.code == "visual_input_binding_mismatch"

    stale_context = context.model_copy(update={"source_sha256": "f" * 64})
    with pytest.raises(VisualCompositionError) as source_error:
        build_visual_verification_request(stale_context, request, result, technical)
    assert source_error.value.code == "visual_input_binding_mismatch"


def test_builder_judges_a_composite_final_bound_by_the_technical_report() -> None:
    context, request, result, technical = _editor_inputs()
    final = _image("editor-candidate.composite", ImageRole.CANDIDATE, "green")
    final_technical = technical.model_copy(update={"candidate_sha256": final.descriptor.sha256})

    built = build_visual_verification_request(
        context, request, result, final_technical, final_candidate=final
    )

    assert built.candidate.data is final.data
    # The raw candidate's digest no longer matches the report, so the raw is rejected.
    with pytest.raises(VisualCompositionError):
        build_visual_verification_request(context, request, result, final_technical)
    wrong_role = _image("final-source-role", ImageRole.SOURCE, "green")
    with pytest.raises(VisualCompositionError) as error:
        build_visual_verification_request(
            context, request, result, final_technical, final_candidate=wrong_role
        )
    assert error.value.code == "visual_input_binding_mismatch"
    no_raw = result.model_copy(update={"candidate": None})
    with pytest.raises(VisualCompositionError):
        build_visual_verification_request(
            context, request, no_raw, final_technical, final_candidate=final
        )


def test_builder_preserves_reviewed_requirement_applicability() -> None:
    context, request, result, technical = _editor_inputs()
    protected = RequirementBinding(
        requirement_id="requirement-not-applicable",
        text="An explicitly inapplicable alternative requirement.",
        disposition=RequirementDisposition.PROTECT,
        mandatory=True,
    )
    request_with_inapplicable = EditRequest.model_validate(
        request.model_dump(mode="python") | {"requirements": (*request.requirements, protected)}
    )
    reviewed_context = context.model_copy(
        update={"inapplicable_requirement_ids": (protected.requirement_id,)}
    )

    built = build_visual_verification_request(
        reviewed_context,
        request_with_inapplicable,
        result,
        technical,
    )

    assert [item.applicable for item in built.requirements] == [True, False]
    unknown_context = context.model_copy(
        update={"inapplicable_requirement_ids": ("unknown-requirement",)}
    )
    with pytest.raises(VisualCompositionError) as error:
        build_visual_verification_request(unknown_context, request, result, technical)
    assert error.value.code == "visual_input_binding_mismatch"


@pytest.mark.asyncio
async def test_sync_adapter_runs_in_worker_and_rejects_nested_event_loop(
    project_root: Path,
) -> None:
    context, request, result, technical = _editor_inputs()
    completion = CapturingCompletionTransport()
    transport = QwenVisualVerifierTransport(
        client_context=_client_context(project_root, completion),
        expected_model_id="qwen-model",
    )
    adapter = PipelineVisualVerifier(
        context=context,
        verifier=VisualVerifier(
            project_root,
            VisualVerifierSettings(protocol="full_payload_v06", verifier_model_id="qwen-model"),
            transport,
        ),
        transport=transport,
    )

    report = await asyncio.to_thread(adapter, request, result, technical)
    assert report.payload.recommendation == "accept"
    assert len(completion.calls) == 1

    with pytest.raises(VisualCompositionError) as error:
        adapter(request, result, technical)
    assert error.value.code == "visual_sync_event_loop_active"
    assert len(completion.calls) == 1


@pytest.mark.asyncio
async def test_managed_concurrent_calls_use_separate_dynamic_replica_leases(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    barrier = Barrier(2)
    lock = Lock()
    active = 0
    maximum = 0
    seen_urls: list[str] = []

    @dataclass
    class Supervisor:
        base_url: str

    class Pool:
        def __init__(self) -> None:
            self.next_replica = 0
            self.active_leases = 0
            self.stopped = False

        @contextmanager
        def lease(self) -> Iterator[Supervisor]:
            with lock:
                replica = self.next_replica
                self.next_replica += 1
                self.active_leases += 1
            try:
                yield Supervisor(f"http://127.0.0.1:{8083 + replica}/v1")
            finally:
                with lock:
                    self.active_leases -= 1

        def stop(self) -> None:
            assert self.active_leases == 0
            self.stopped = True

    class OverlapTransport(CapturingCompletionTransport):
        def create_completion(self, **kwargs: Any) -> object:
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
            try:
                barrier.wait(timeout=2)
                return super().create_completion(**kwargs)
            finally:
                with lock:
                    active -= 1

    pool = Pool()

    @contextmanager
    def build_client(config: QwenClientConfig) -> Iterator[QwenClient]:
        seen_urls.append(config.base_url)
        with QwenClient(
            project_root=project_root,
            config=config,
            transport=OverlapTransport(),
        ) as client:
            yield client

    clients = ManagedQwenClientPool(
        resolved,
        pool=pool,  # type: ignore[arg-type]
        client_context_builder=build_client,
    )
    transport = QwenVisualVerifierTransport(
        client_context=clients.lease_factory("verification"),
        expected_model_id=resolved.settings.vision.model_alias,
        owned_clients=clients,
    )
    verifier = VisualVerifier(
        project_root,
        VisualVerifierSettings(
            protocol="full_payload_v06", verifier_model_id=resolved.settings.vision.model_alias
        ),
        transport,
    )
    calls = [verifier.build_call(_visual_request(request_id=f"verify-{index}")) for index in (1, 2)]

    await asyncio.gather(*(transport(call) for call in calls))
    transport.close()

    assert maximum == 2
    assert set(seen_urls) == {
        "http://127.0.0.1:8083/v1",
        "http://127.0.0.1:8084/v1",
    }
    assert pool.active_leases == 0
    assert pool.stopped


def test_external_factory_uses_https_client_context_without_managed_pool(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", project_root)
    context, request, result, technical = _editor_inputs()
    completion = ObservationCompletionTransport()
    opened: list[str] = []

    def open_external(actual: object, *, stage: str) -> Any:
        assert actual is resolved
        assert stage == "verification"
        opened.append(resolved.settings.vision.base_url)
        return _client_context(
            project_root,
            completion,
            base_url=resolved.settings.vision.base_url,
            expected_model=resolved.settings.vision.model_alias,
        )()

    monkeypatch.setattr(composition_module, "qwen_client_from_settings", open_external)
    adapter = visual_pipeline_verifier_from_settings(resolved, context=context)

    report = adapter(request, result, technical)

    # Tracked profiles select the observation-first protocol; the app builds the report.
    assert resolved.settings.vision.verification_protocol == "observation_first_v1"
    assert report.provenance.prompt_revision == "OBSERVATION_VERIFY_V01"
    assert report.payload.recommendation == "accept"
    assert opened == ["https://qwen.internal.example:8443/v1"]
    adapter.close()


@pytest.mark.asyncio
async def test_transport_maps_timeout_without_retry_and_retains_failure_raw(
    project_root: Path,
) -> None:
    call = VisualVerifier(
        project_root,
        VisualVerifierSettings(protocol="full_payload_v06", verifier_model_id="qwen-model"),
        lambda _: asyncio.sleep(0),
    ).build_call(_visual_request())
    raw_content = json.dumps(_valid_output())

    class FailingClient:
        def request_inline_completion(self, **_: object) -> object:
            from image_correction.qwen_client import OwnedRawResponse

            raw = OwnedRawResponse(
                owner_run_id="verify-1",
                stage="verify",
                content=raw_content,
                sha256=hashlib.sha256(raw_content.encode()).hexdigest(),
                utf8_bytes=len(raw_content.encode()),
                response_id="failed-response",
                model="wrong-model",
                finish_reason="stop",
            )
            raise QwenClientError(
                "model_mismatch",
                "Qwen endpoint returned an unexpected model.",
                raw_responses=(raw,),
            )

    opens = 0

    @contextmanager
    def failing_context() -> Iterator[Any]:
        nonlocal opens
        opens += 1
        yield FailingClient()

    evidence = VisualEvidenceStore()
    transport = QwenVisualVerifierTransport(
        client_context=failing_context,
        expected_model_id="qwen-model",
        evidence_store=evidence,
    )
    with pytest.raises(VisualCompositionError) as error:
        await transport(call)
    assert error.value.code == "visual_qwen_failed"
    assert opens == 1
    assert evidence.for_request("verify-1") is not None

    class TimeoutClient:
        def request_inline_completion(self, **_: object) -> object:
            raise QwenClientError("deadline_exceeded", "fixed timeout")

    @contextmanager
    def timeout_context() -> Iterator[Any]:
        yield TimeoutClient()

    timed = QwenVisualVerifierTransport(
        client_context=timeout_context,
        expected_model_id="qwen-model",
    )
    verifier = VisualVerifier(
        project_root,
        VisualVerifierSettings(protocol="full_payload_v06", verifier_model_id="qwen-model"),
        timed,
    )
    with pytest.raises(VisualVerifierError) as timeout_error:
        await verifier.verify_live(_visual_request())
    assert timeout_error.value.code == "visual_verifier_timeout"


@pytest.mark.asyncio
async def test_cancelled_transport_releases_lease_after_inflight_call_drains(
    project_root: Path,
) -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    exited = asyncio.Event()
    loop = asyncio.get_running_loop()

    class BlockingClient:
        def request_inline_completion(self, **_: object) -> object:
            loop.call_soon_threadsafe(started.set)
            asyncio.run_coroutine_threadsafe(release.wait(), loop).result(timeout=2)
            return _response(json.dumps(_valid_output()))

    @contextmanager
    def blocking_context() -> Iterator[Any]:
        try:
            yield BlockingClient()
        finally:
            loop.call_soon_threadsafe(exited.set)

    transport = QwenVisualVerifierTransport(
        client_context=blocking_context,
        expected_model_id="qwen-model",
    )
    call = VisualVerifier(
        project_root,
        VisualVerifierSettings(protocol="full_payload_v06", verifier_model_id="qwen-model"),
        transport,
    ).build_call(_visual_request())
    task = asyncio.create_task(transport(call))
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not exited.is_set()
    release.set()
    await asyncio.wait_for(exited.wait(), timeout=1)
