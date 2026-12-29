"""OpenAI contracts for source observation and trusted-ledger prompt enhancement."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from .audit_receipt import (
    AUDIT_UNSUPPORTED,
    STAGE_EDIT_PROPOSALS,
    STAGE_OBSERVATIONS,
    STAGE_PLACEMENT,
)
from .claude_escalation import EscalatedRawResponse
from .observation_audit import (
    ANCHOR_OBSERVE_REVISION,
    ANCHOR_PATTERN,
    ANCHOR_ROLE_PLACEMENT_REVISION,
    ATTRIBUTE_EDIT_REVISION,
    ATTRIBUTE_OBSERVE_REVISION,
    BOUND_CONSTRAINT_EDIT_REVISION,
    BOUND_CONSTRAINT_OBSERVE_REVISION,
    EVIDENCE_PATTERN,
    OBSERVATION_AUDIT_OBSERVE_REVISION,
    OBSERVATION_AUDIT_REVISION,
    PLACEMENT_REVISION,
    REFERENCE_EDIT_REVISION,
    REFERENCE_OBSERVE_REVISION,
    REFERENCE_REGION_EDIT_REVISION,
    REFERENCE_REGION_OBSERVE_REVISION,
)
from .openai_planner_schema import planner_payload_from_wire, project_openai_planner_schema
from .openai_vlm_provider import OpenAIVlmProvider, _document
from .openai_vlm_settings import CallAdmission, Mode, StageContract
from .reader_judges import _validate_reader_payload
from .route_a_reply_capture import ReplyCapture
from .vlm_backends import bound_backend
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import (
    ProviderBuild,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
    provider_from_registry,
)

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings
    from .prompts import PromptEnvelope
    from .qwen_client import InlineImageAttachment
    from .requirement_planner import RenderedPlannerPrompt
    from .vlm_prompts import RenderedVlmPrompt

ENHANCEMENT_STAGE: Final = "prompt_enhancement"

# Renderer revisions this lane supports. Counted removal, count repair and attested removal have
# their own revisions and stay refused.
_AUDIT_REVISIONS: Final = {
    STAGE_OBSERVATIONS: (
        OBSERVATION_AUDIT_OBSERVE_REVISION,
        ATTRIBUTE_OBSERVE_REVISION,
        BOUND_CONSTRAINT_OBSERVE_REVISION,
        REFERENCE_OBSERVE_REVISION,
        REFERENCE_REGION_OBSERVE_REVISION,
        ANCHOR_OBSERVE_REVISION,
    ),
    STAGE_EDIT_PROPOSALS: (
        OBSERVATION_AUDIT_REVISION,
        ATTRIBUTE_EDIT_REVISION,
        BOUND_CONSTRAINT_EDIT_REVISION,
        REFERENCE_EDIT_REVISION,
        REFERENCE_REGION_EDIT_REVISION,
    ),
    STAGE_PLACEMENT: (PLACEMENT_REVISION, ANCHOR_ROLE_PLACEMENT_REVISION),
}
# A wrapping revision names what it wraps. The wrapped contract must be a supported one too.
_WRAPPED_REVISION_KEYS: Final = ("base_protocol_revision", "wrapped_protocol_revision")
# The strict wire has no such patterns. The reply is still checked against the full schema here.
_LOCAL_PATTERNS: Final = frozenset({EVIDENCE_PATTERN, ANCHOR_PATTERN})


def role_provider(resolved: ResolvedRuntimeSettings, role: str, mode: Mode) -> OpenAIVlmProvider:
    block = resolved.settings.openai_vlm
    backend = bound_backend(resolved.settings, role)
    if block is None or backend is None or backend.provider != PROVIDER_OPENAI:
        raise ProviderSetupError("OpenAI role is unavailable")
    provider = provider_from_registry(
        PROVIDER_OPENAI,
        resolved,
        ProviderBuild(
            model_id=backend.model_id,
            call_prefix=f"openai-{role}",
            arm_role=role,
            window_key=block.window.authorizing_decision,
            backend_role=role,
            stage_identity=StageBinding(role, mode),
        ),
    )
    if not isinstance(provider, OpenAIVlmProvider):
        raise ProviderSetupError("OpenAI role registry mismatch")
    return provider


def audit_projection(schema: dict[str, Any]) -> dict[str, Any]:
    """Leave the renderer's project-specific text patterns to their local validator."""
    projected = schema.copy()
    if projected.get("pattern") in _LOCAL_PATTERNS:
        del projected["pattern"]
    if projected.get("type") == "object":
        projected["properties"] = {
            key: audit_projection(value) for key, value in schema["properties"].items()
        }
    if projected.get("type") == "array":
        projected["items"] = audit_projection(schema["items"])
    if "anyOf" in projected:
        projected["anyOf"] = [audit_projection(value) for value in schema["anyOf"]]
    return projected


@dataclass(frozen=True, slots=True)
class AuditRequest(ProviderRequest):
    kind: str = ""
    render: RenderedVlmPrompt | None = field(default=None, repr=False)


class AuditCodec:
    # Each invocation's ledger defines its exact requirement keys and enum strings.
    schemas: tuple[dict[str, Any], ...] = ()

    def __init__(self, settings: RuntimeSettings) -> None:
        profile = settings.requirement_planner
        if profile is None or profile.audit_protocol != "observation_first_v1":
            raise ValueError(AUDIT_UNSUPPORTED)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if type(request) is not AuditRequest or request.render is None:
            raise ValueError(AUDIT_UNSUPPORTED)
        render = request.render
        payload = _document(render.user_text.encode())
        original = payload.get("original_prompt")
        revision = payload.get("protocol_revision")
        supported = _AUDIT_REVISIONS.get(request.kind, ())
        references = render.images[1:]
        compared = payload.get("user_reference_comparisons", [])
        if (
            type(original) is not str
            or hashlib.sha256(original.encode()).hexdigest() != admission.original_sha256
            or revision not in supported
            or any(payload.get(key, revision) not in supported for key in _WRAPPED_REVISION_KEYS)
            or request.user_text != render.user_text
            or not render.images
            or render.images[0].label != "SOURCE"
            or (request.kind == STAGE_PLACEMENT and references)
            or [(item.label, hashlib.sha256(item.data).hexdigest()) for item in request.images]
            != [(item.label, item.sha256) for item in render.images]
            or payload.get("image") != render.images[0].as_json_value(1)
            or type(compared) is not list
            or len(compared) != len(references)
            or any(
                type(stated) is not dict or not shown.as_json_value(order).items() <= stated.items()
                for order, (stated, shown) in enumerate(
                    zip(compared, references, strict=True), start=2
                )
            )
        ):
            raise ValueError(AUDIT_UNSUPPORTED)
        original_schema = payload["output_schema"]
        system_digest = hashlib.sha256(render.system_text.encode()).hexdigest()[:16]

        def validate(reply: Mapping[str, Any]) -> None:
            _validate_reader_payload(reply, original_schema)

        return StageContract(
            f"{request.kind}:{revision}:{system_digest}",
            render.system_text,
            audit_projection(original_schema),
            tuple(item.label for item in render.images),
            validate,
        )


@dataclass(frozen=True, slots=True, repr=False)
class EnhancementRequest(ProviderRequest):
    check: RenderedPlannerPrompt | None = field(default=None, repr=False)
    original: str = field(default="", repr=False)
    candidate: PromptEnvelope | None = field(default=None, repr=False)


class EnhancementCodec:
    def __init__(self, settings: RuntimeSettings) -> None:
        from .planner_wire_schema import (
            EXCERPT_CHARACTER_PATTERN,
            project_requirement_planner_wire_schema,
        )
        from .prompt_enhancement import EnhancementOutput
        from .requirement_ledger import MAX_LEDGER_REQUIREMENTS

        profile = settings.requirement_planner
        if profile is None:
            raise ValueError("OpenAI enhancement requires a planner ledger")
        self._rewrite = EnhancementOutput.model_json_schema()
        self._wire_revision = profile.wire_revision
        self._language_fields = profile.language_fields.mode == "required"
        self.schemas = (
            self._rewrite,
            project_openai_planner_schema(
                project_requirement_planner_wire_schema(
                    range(MAX_LEDGER_REQUIREMENTS),
                    EXCERPT_CHARACTER_PATTERN,
                    language_fields=self._language_fields,
                    wire_revision=self._wire_revision,
                    edit_instruction=False,
                )
            ),
        )

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        from .requirement_ledger import PlannerAttemptKind
        from .requirement_planner import render_requirement_planner_prompt_for_envelopes

        if (
            type(request) is not EnhancementRequest
            or hashlib.sha256(request.original.encode()).hexdigest() != admission.original_sha256
        ):
            raise ValueError("OpenAI enhancement admission mismatch")
        if request.check is None:
            if request.user_text != request.original and (
                _document(request.user_text.encode()).get("original_prompt") != request.original
            ):
                raise ValueError("OpenAI rewrite prompt mismatch")
            labels = tuple(f"REFERENCE:{i}" for i in range(1, len(request.images) + 1))
            original_schema = self._rewrite
            schema = original_schema
            revision = ENHANCEMENT_STAGE
            system = request.system_text
            followup = None
        else:
            if request.candidate is None or request.images:
                raise ValueError("OpenAI candidate extraction is text only")
            render = render_requirement_planner_prompt_for_envelopes(
                request.candidate,
                None,
                source_image=None,
                attempt=PlannerAttemptKind.NORMAL,
                previous_content=None,
                language_fields=self._language_fields,
                wire_revision=self._wire_revision,
            )
            if request.check != render or request.user_text != render.user_text:
                raise ValueError("OpenAI candidate extraction prompt mismatch")
            labels = ()
            original_schema = render.response_schema
            schema = project_openai_planner_schema(original_schema)
            revision = render.prompt_revision
            system = render.system_text
            followup = hashlib.sha256(request.candidate.raw_content.encode()).hexdigest()

        def validate(reply: Mapping[str, Any]) -> None:
            _validate_reader_payload(
                planner_payload_from_wire(reply, original_schema), original_schema
            )

        return StageContract(
            revision, system, schema, labels, validate, followup_prompt_sha256=followup
        )


def reference_images(attachments: tuple[InlineImageAttachment, ...]) -> tuple[ProviderImage, ...]:
    result = []
    for index, attachment in enumerate(attachments, start=1):
        data = attachment.data
        if hashlib.sha256(data).hexdigest() != attachment.sha256:
            raise ValueError("OpenAI enhancement reference bytes changed")
        result.append(ProviderImage(f"REFERENCE:{index}", attachment.media_type, data))
    return tuple(result)


class EnhancementClient:
    """A single rewrite and its optional text-only ledger extraction for one admitted job."""

    def __init__(
        self,
        provider: OpenAIVlmProvider,
        *,
        job_id: str,
        original: str,
        allow_cloud: bool,
        timeout_seconds: float,
        deadline: float,
        check_output_tokens: int,
    ) -> None:
        from .openai_vlm_settings import SDK_VERSION

        self._provider = provider
        self._job_id = job_id
        self._original = original
        self._deadline = deadline
        self._timeout_seconds = timeout_seconds
        self._check_output_tokens = check_output_tokens
        self._rewrite: str | None = None
        self._owner: str | None = None
        self._check_started = False
        self.planner_identity = (PROVIDER_OPENAI, provider.model_id, f"openai-{SDK_VERSION}")
        self.image_transfers: tuple[Mapping[str, Any], ...] = ()
        self.attempted_rewrite = False
        self.attempted_check = False
        refusal = provider.admission_refusal(
            allow_cloud=allow_cloud,
            original_prompt_sha256=hashlib.sha256(original.encode()).hexdigest(),
        )
        if refusal is not None:
            raise ProviderSetupError(f"OpenAI enhancement admission refused: {refusal}")
        self._identity = provider.bind_transfers(job_id=job_id, produced={})

    async def request_inline_completion(
        self,
        *,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        owner_run_id: str,
        stage: str,
        response_schema: dict[str, Any],
        timeout_seconds: float,
        max_output_tokens: int | None = None,
    ) -> EscalatedRawResponse:
        if stage != ENHANCEMENT_STAGE or self._owner is not None:
            raise ProviderSetupError("OpenAI enhancement rewrite is unavailable")
        self._owner = owner_run_id
        sent = reference_images(images)
        seen = ReplyCapture()
        try:
            reply = await self._provider.complete(
                EnhancementRequest(
                    await self._provider.call_id(self._job_id, f"{owner_run_id}:{stage}"),
                    stage,
                    system_text,
                    user_text,
                    response_schema,
                    sent,
                    max_output_tokens=max_output_tokens,
                    identity=self._identity,
                    original=self._original,
                ),
                lambda _: None,
                job_id=self._job_id,
                deadline=self._call_deadline(timeout_seconds),
                role_cap=None,
                seen=seen,
            )
        finally:
            self.attempted_rewrite = seen.sent
            transfers = seen.image_transfers
            if seen.sent and len(transfers) == len(images):
                self.image_transfers = tuple(
                    dict(transfer)
                    | {
                        "label": sent_image.label,
                        "image_id": image.image_id,
                        "original_sha256": image.sha256,
                        "transfer_sha256": image.sha256,
                        "transfer_bytes": len(sent_image.data),
                    }
                    for transfer, image, sent_image in zip(transfers, images, sent, strict=True)
                )
        if not reply.identity_verified:
            raise ProviderSetupError("OpenAI enhancement model identity is unverified")
        self._rewrite = _document(reply.content.encode())["prompt"]
        return EscalatedRawResponse(reply.content, reply.sha256, self._provider.model_id)

    async def request_candidate_ledger(
        self,
        envelope: PromptEnvelope,
        rendered: RenderedPlannerPrompt,
        *,
        owner_run_id: str,
        timeout_seconds: float,
    ) -> EscalatedRawResponse:
        if (
            self._owner != owner_run_id
            or self._rewrite != envelope.raw_content
            or self._check_started
        ):
            raise ProviderSetupError("OpenAI enhancement candidate is outside its rewrite")
        self._check_started = True
        from .prompt_enhancement import LEDGER_STAGE

        seen = ReplyCapture()
        try:
            reply = await self._provider.complete(
                EnhancementRequest(
                    await self._provider.call_id(self._job_id, f"{owner_run_id}:{LEDGER_STAGE}"),
                    rendered.prompt_revision,
                    rendered.system_text,
                    rendered.user_text,
                    project_openai_planner_schema(rendered.response_schema),
                    max_output_tokens=self._check_output_tokens,
                    identity=self._identity,
                    original=self._original,
                    check=rendered,
                    candidate=envelope,
                ),
                lambda _: None,
                job_id=self._job_id,
                deadline=self._call_deadline(timeout_seconds),
                role_cap=None,
                seen=seen,
            )
        finally:
            self.attempted_check = seen.sent
        if not reply.identity_verified or seen.image_transfers:
            raise ProviderSetupError("OpenAI enhancement ledger evidence is unverified")
        # Only this local view drops nullable placeholders. Evidence keeps the wire hash.
        normalized = planner_payload_from_wire(
            _document(reply.content.encode()), rendered.response_schema
        )
        return EscalatedRawResponse(
            json.dumps(normalized, ensure_ascii=False, separators=(",", ":")),
            reply.sha256,
            self._provider.model_id,
        )

    def _call_deadline(self, timeout_seconds: float) -> float:
        return min(
            self._deadline,
            asyncio.get_running_loop().time() + min(timeout_seconds, self._timeout_seconds),
        )
