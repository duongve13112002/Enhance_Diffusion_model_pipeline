"""OpenAI adapter for the standalone generation and edit requirement planner."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from .audit_receipt import LiveGeneratedSource
from .claude_escalation import escalation_call_id
from .openai_planner_schema import planner_payload_from_wire, project_openai_planner_schema
from .openai_vlm_settings import (
    PLANNER_STAGE,
    SDK_VERSION,
    CallAdmission,
    JobKey,
    Mode,
    StageContract,
)
from .qwen_client import parse_single_json_object
from .reader_judges import _validate_reader_payload
from .requirement_ledger import MAX_LEDGER_REQUIREMENTS, PlannerAttemptKind, PlannerAttemptOutcome
from .requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderCompletion,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    RenderedPlannerPrompt,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
    require_prompt_source_image,
)
from .resources import run_non_abandonable_thread
from .route_a_reply_capture import ReplyCapture
from .vlm_backends import bound_backend
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import (
    JobIdentity,
    ProviderBuild,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
)

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings
    from .openai_vlm_provider import OpenAIVlmProvider, StageImage


_SYSTEM_SUFFIX: Final = (
    "\nIn the response format, an otherwise omitted field declared nullable must be null. "
    "Preserve all required declarations. An empty array makes a declaration and is not null."
)


PlannerSourceLookup = Callable[[], Awaitable[LiveGeneratedSource | None]]
_source_lookup: ContextVar[PlannerSourceLookup | None] = ContextVar(
    "openai_planner_source_lookup", default=None
)


@contextmanager
def planner_source_authority(lookup: PlannerSourceLookup | None) -> Iterator[None]:
    """Scope store-owned SOURCE lookup to the planner task, including subsequent attempts."""
    token = _source_lookup.set(lookup)
    try:
        yield
    finally:
        _source_lookup.reset(token)


def _mode(invocation: RequirementPlanningInvocation) -> Mode:
    return "edit" if invocation.edit_instruction else "generate"


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannerStageRequest(ProviderRequest):
    invocation: RequirementPlanningInvocation = field(repr=False)
    render: RenderedPlannerPrompt = field(repr=False)
    attempt: PlannerAttemptKind


def _images(
    invocation: RequirementPlanningInvocation, prompt: RenderedPlannerPrompt
) -> tuple[ProviderImage, ...]:
    source = require_prompt_source_image(invocation, prompt)
    return () if source is None else (ProviderImage(source.label, source.media_type, source.data),)


def _call_id(
    invocation: RequirementPlanningInvocation, attempt: PlannerAttemptKind, fresh_ordinal: int
) -> str:
    return escalation_call_id(
        PLANNER_STAGE,
        _mode(invocation),
        invocation.escalation_job_id or invocation.request_id,
        invocation.request_id,
        attempt.value,
        str(fresh_ordinal),
    )


def planner_stage_request(
    invocation: RequirementPlanningInvocation,
    prompt: RenderedPlannerPrompt,
    attempt: PlannerAttemptKind,
    identity: JobIdentity,
) -> PlannerStageRequest:
    return PlannerStageRequest(
        call_id=_call_id(invocation, attempt, prompt.fresh_ordinal),
        prompt_revision=prompt.prompt_revision,
        system_text=prompt.system_text + _SYSTEM_SUFFIX,
        user_text=prompt.user_text,
        schema=project_openai_planner_schema(prompt.response_schema),
        images=_images(invocation, prompt),
        identity=identity,
        invocation=invocation,
        render=prompt,
        attempt=attempt,
    )


class PlannerCodec:
    """Rebuild the trusted renderer's format under the selected planner profile."""

    def __init__(self, settings: RuntimeSettings) -> None:
        from .planner_wire_schema import (
            EXCERPT_CHARACTER_PATTERN,
            project_requirement_planner_wire_schema,
            require_generation_count_scopes,
            require_negation_inventories,
        )

        profile = settings.requirement_planner
        block = settings.openai_vlm
        if profile is None or block is None or block.planner is None:
            raise ValueError("OpenAI planner settings missing")
        self.profile = profile
        self.attempts = block.planner
        self.max_request_bytes = block.max_request_bytes
        self.fields = profile.language_fields.mode == "required"
        generation = settings.generation_pipeline
        self.inventories = (
            self.fields
            and generation is not None
            and generation.acceptance.predicate_negatives == "predicate"
        )
        count = settings.count_verification
        self.scope = count is not None and count.generation is not None
        if self.scope and not self.fields:
            raise ValueError("OpenAI generation count scopes require language fields")
        # Registration checks the largest dynamic index offer in each mode.
        schemas = []
        shapes = [(False, False), (True, False)]
        if self.fields:
            shapes.append((True, True))
        for edit, anchors in shapes:
            schema = project_requirement_planner_wire_schema(
                range(MAX_LEDGER_REQUIREMENTS),
                EXCERPT_CHARACTER_PATTERN,
                language_fields=self.fields,
                count_noun=self.fields,
                relation=self.fields,
                wire_revision=profile.wire_revision,
                edit_instruction=edit,
                anchor_roles=anchors,
            )
            if self.scope and not edit:
                require_generation_count_scopes(schema)
            if self.inventories and not edit:
                require_negation_inventories(schema)
            schemas.append(project_openai_planner_schema(schema))
        self.schemas = tuple(schemas)

    def _trusted_render(self, request: PlannerStageRequest) -> RenderedPlannerPrompt:
        invocation = request.invocation
        prompt = request.render
        repair = request.attempt is PlannerAttemptKind.REPAIR
        fresh = request.attempt is PlannerAttemptKind.FRESH
        if (
            type(prompt.fresh_ordinal) is not int
            or (repair and not self.attempts.repair_attempts)
            or (fresh and not 0 < prompt.fresh_ordinal <= self.attempts.fresh_attempts)
            or (not fresh and prompt.fresh_ordinal != 0)
            or request.attempt
            not in (PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR, PlannerAttemptKind.FRESH)
        ):
            raise ValueError("OpenAI planner attempt is outside the profile")
        args = parse_single_json_object(prompt.user_text, self.max_request_bytes)
        previous = args.get("previous_output_as_untrusted_json_string") if repair else None
        problems = args.get("schema_validation_problems", ()) if repair else ()
        if repair and (
            type(previous) is not str
            or not isinstance(problems, (list, tuple))
            or any(type(item) is not str for item in problems)
        ):
            raise ValueError("invalid OpenAI repair context")
        for retag in (False, True) if repair and invocation.edit_instruction else (False,):
            expected = render_requirement_planner_prompt(
                invocation,
                attempt=PlannerAttemptKind.REPAIR if repair else PlannerAttemptKind.NORMAL,
                previous_content=previous,
                schema_field_problems=tuple(problems),
                include_source_image=self.profile.include_source_image,
                language_fields=self.fields,
                count_noun=self.fields,
                relation=self.fields,
                scoped_generation=self.scope and not invocation.edit_instruction,
                predicate_generation=self.inventories
                and not invocation.edit_instruction
                and invocation.source_image is None,
                operation_retag_allowed=retag,
                wire_revision=self.profile.wire_revision,
            )
            if expected.prompt_revision == prompt.prompt_revision:
                break
        reference = parse_single_json_object(expected.user_text, self.max_request_bytes)
        # Only the trusted service's repair feedback is dynamic beyond this renderer replay.
        for name in ("problems", "schema_validation_codes"):
            if repair and name in args:
                feedback = args.pop(name)
                if type(feedback) is not list or any(type(item) is not str for item in feedback):
                    raise ValueError("invalid OpenAI repair feedback")
        if (
            json.dumps(args, sort_keys=True) != json.dumps(reference, sort_keys=True)
            or prompt.stage != expected.stage
            or prompt.system_text != expected.system_text
            or prompt.prompt_revision != expected.prompt_revision
            or prompt.wire_revision != expected.wire_revision
            or prompt.include_source_image != expected.include_source_image
            or prompt.anchor_roles != expected.anchor_roles
            or prompt.response_schema != expected.response_schema
            or prompt.sha256
            != hashlib.sha256(
                f"{prompt.prompt_revision}\n{prompt.system_text}\n{prompt.user_text}".encode()
            ).hexdigest()
        ):
            raise ValueError("OpenAI planner renderer mismatch")
        return expected

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if not isinstance(request, PlannerStageRequest):
            raise ValueError("OpenAI planner requires its bound renderer")
        invocation = request.invocation
        original = invocation.original_prompt
        identity = request.identity
        if (
            invocation.allow_cloud is not True
            or admission.role != PLANNER_STAGE
            or admission.mode != _mode(invocation)
            or original.sha256 != admission.original_sha256
            or hashlib.sha256(original.raw_content.encode()).hexdigest() != original.sha256
            or identity
            != JobIdentity(
                StageBinding(admission.role, admission.mode),
                original.sha256,
                admission.source_receipts,
            )
            or request.call_id
            != _call_id(invocation, request.attempt, request.render.fresh_ordinal)
            or request.user_text != request.render.user_text
        ):
            raise ValueError("OpenAI planner request identity mismatch")
        render = self._trusted_render(request)
        images = _images(invocation, render)
        if request.images != images or (images and admission.mode != "edit"):
            raise ValueError("OpenAI planner SOURCE scope mismatch")
        original_schema = render.response_schema

        def validate(payload: Mapping[str, Any]) -> None:
            normalized = planner_payload_from_wire(payload, original_schema)
            _validate_reader_payload(normalized, original_schema)

        return StageContract(
            render.prompt_revision,
            render.system_text + _SYSTEM_SUFFIX,
            project_openai_planner_schema(original_schema),
            tuple(image.label for image in images),
            validate,
        )


class OpenAIRequirementPlannerProvider:
    fresh_attempts = True

    def __init__(self, resolved: ResolvedRuntimeSettings) -> None:
        block = resolved.settings.openai_vlm
        profile = resolved.settings.requirement_planner
        backend = bound_backend(resolved.settings, PLANNER_STAGE)
        if block is None or block.planner is None or profile is None or backend is None:
            raise ValueError("OpenAI planner requires its named backend and window")
        self.resolved = resolved
        self.block = block
        self.profile = profile
        self.attempts = block.planner
        self.descriptor = PlannerProviderDescriptor(
            provider_id=PROVIDER_OPENAI,
            provider_kind=PlannerProviderKind.OPENAI,
            model_id=backend.model_id,
            runtime_revision=f"openai-{SDK_VERSION}",
            deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
            production_eligible=True,
            structured_repair=True,
            cloud_first=False,
            local_runtime=False,
            credential_ref=PROVIDER_OPENAI,
        )

    def _provider(self, mode: Mode) -> OpenAIVlmProvider:
        from .openai_vlm_provider import openai_provider_from_settings

        return openai_provider_from_settings(
            self.resolved,
            ProviderBuild(
                model_id=self.descriptor.model_id,
                call_prefix=PLANNER_STAGE,
                arm_role=PLANNER_STAGE,
                window_key=self.block.window.authorizing_decision,
                backend_role=PLANNER_STAGE,
                stage_identity=StageBinding(PLANNER_STAGE, mode),
            ),
        )

    @staticmethod
    def normalize_reply(payload: dict[str, Any], prompt: RenderedPlannerPrompt) -> dict[str, Any]:
        normalized: dict[str, Any] = planner_payload_from_wire(payload, prompt.response_schema)
        return normalized

    async def complete(
        self,
        *,
        invocation: RequirementPlanningInvocation,
        prompt: RenderedPlannerPrompt,
        attempt: PlannerAttemptKind,
        deadline: float | None = None,
        work_deadline: float | None = None,
        send_once: bool = False,
        capture_text: Callable[[str], None] | None = None,
    ) -> PlannerProviderCompletion:
        if invocation.allow_cloud is not True or (
            send_once and attempt is not PlannerAttemptKind.NORMAL
        ):
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE, request_sent=False)
        observed = ReplyCapture()
        job = invocation.escalation_job_id or invocation.request_id
        hard_deadline = min(
            value
            for value in (
                deadline,
                work_deadline,
                asyncio.get_running_loop().time() + self.profile.request_timeout_seconds,
            )
            if value is not None
        )
        try:
            provider = await run_non_abandonable_thread(self._provider, _mode(invocation))
            refusal = provider.admission_refusal(
                allow_cloud=invocation.allow_cloud,
                original_prompt_sha256=invocation.original_prompt.sha256,
            )
            if refusal is not None:
                raise ProviderSetupError("OpenAI planner job was not admitted")
            produced: dict[int, StageImage] = {}
            if provider.awaits_source(invocation.original_prompt.sha256):
                images = _images(invocation, prompt)
                lookup = _source_lookup.get()
                generated = None if not images or lookup is None else await lookup()
                if generated is None:
                    raise ProviderSetupError("OpenAI planner SOURCE provenance required")
                # Imported here so the local and Claude planner lanes, which import this
                # module only for the source lookup, never load the OpenAI transport.
                from .openai_vlm_provider import StageImage as _StageImage

                produced[0] = _StageImage(
                    job,
                    JobKey(
                        mode="generate", original_sha256=generated.proof.generation_prompt_sha256
                    ),
                    "source",
                    0,
                    images[0],
                    generated_source=generated,
                )
            identity = provider.bind_transfers(job_id=job, produced=produced)
            request = planner_stage_request(invocation, prompt, attempt, identity)
            reply = await provider.complete(
                request,
                lambda _: None,  # The registered codec owns both wire and original shape checks.
                job_id=job,
                deadline=hard_deadline,
                role_cap=self.block.window.role_limits[PLANNER_STAGE],
                seen=observed,
                send_once=send_once,
                capture_text=capture_text,
            )
        except (ProviderSetupError, ValueError):
            raise PlannerProviderError(
                PlannerAttemptOutcome.PROVIDER_FAILURE, request_sent=observed.sent
            ) from None
        if not reply.identity_verified:
            raise PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=reply.content,
            sha256=reply.sha256,
        )
