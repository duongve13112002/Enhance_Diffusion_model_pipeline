"""The merged VLM step on OpenAI (decisions 1210, 1214): planning only, one lane, no fallback.

The bound ``merged_vlm`` role sends the merged request, its one strict repair and the text-only
checks of a rewrite through the ``openai_vlm`` window. Every call needs the job's own grant, and
each is reserved in the ledger before it is sent. The registered codec rebuilds every request with
the code-owned renderer, so only a request the service really rendered can leave the process.

The merged service keeps the parse, the plan binding and the repair rules. Evidence keeps the
exact reply text and its digest. This lane's strict output writes an omitted field as null, and
``merged_vlm_contract.parse_merged_reply`` reads exactly those nulls as omissions.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

from .audit_plan import RequirementKind
from .merged_concept_evidence import EscalationTrigger
from .merged_vlm_contract import (
    MergedRequest,
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    project_merged_reply_schema,
    render_merged_request,
)
from .merged_vlm_equivalence import (
    CANDIDATE_STAGE,
    EQUIVALENCE_STAGE,
    EquivalenceRequest,
    ShownRequirement,
    render_equivalence_request,
)
from .merged_vlm_repair import (
    MERGED_VLM_REPAIR_CONTRACT_VERSION,
    MERGED_VLM_RETAG_REPAIR_TEMPLATE_ID,
    render_merged_repair,
)
from .merged_vlm_service import MergedCheckContext, MergedEscalationError, MergedTransportReply
from .openai_planner_schema import (
    merged_wire_schema,
    planner_payload_from_wire,
    project_openai_planner_schema,
)
from .openai_requirement_provider import _SYSTEM_SUFFIX
from .openai_vlm_settings import (
    MERGED_STAGE,
    SDK_VERSION,
    CallAdmission,
    Mode,
    StageContract,
)
from .prompt_segments import PromptSegment
from .prompts import PromptFormat, PromptRole, build_prompt_envelope
from .qwen_client import parse_single_json_object
from .requirement_ledger import (
    MAX_LEDGER_REQUIREMENTS,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from .requirement_planner import (
    PlannerDeploymentMode,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    render_requirement_planner_prompt_for_envelopes,
)
from .route_a_reply_capture import ReplyCapture
from .secrets import SecretLoadError
from .vlm_backends import bound_backend
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import (
    ProviderBuild,
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
)

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings
    from .openai_vlm_provider import OpenAIVlmProvider

# Protocol-bound closed failure label of a call this lane refused before sending it.
OPENAI_SETUP_REFUSED: Final = "openai_setup_refused"
# Protocol-bound: a reply that does not prove the answering model is never accepted.
_UNVERIFIED_MODEL: Final = "unverified-response-model"


@dataclass(frozen=True, slots=True, kw_only=True)
class MergedStageRequest(ProviderRequest):
    """``purpose`` is None for the merged call and its repair, else the text check's stage."""

    purpose: str | None


def _accept_any(_: Mapping[str, Any]) -> None:
    """The merged service parses, binds and may repair its own reply."""


class MergedCodec:
    """Rebuild each request of the merged step from its own JSON under the loaded profile."""

    def __init__(self, settings: RuntimeSettings) -> None:
        planner, merged, block = (
            settings.requirement_planner,
            settings.merged_vlm,
            settings.openai_vlm,
        )
        if planner is None or merged is None or block is None or block.merged is None:
            raise ValueError("OpenAI merged planning settings missing")
        self._max_bytes = block.max_request_bytes
        self._repair_calls = block.merged.max_repair_calls
        self._check_calls = block.merged.max_check_calls
        self._limits = MergedVlmLimits.from_settings(merged)
        self._language_fields = planner.language_fields.mode == "required"
        self._wire_revision = planner.wire_revision
        generation = settings.generation_pipeline
        self._inventories = (
            self._language_fields
            and generation is not None
            and generation.acceptance.predicate_negatives == "predicate"
        )
        modes: tuple[Mode, ...] = ("generate", "edit")
        try:
            self.schemas = tuple(merged_wire_schema(self._largest_reply(mode)) for mode in modes)
        except RuntimeError:
            raise ValueError("OpenAI merged planning does not support the planner wire") from None

    def _largest_reply(self, mode: Mode) -> dict[str, Any]:
        """The largest reply shape of one mode, so an unsupported schema fails at load.

        It is built without the segmenter, whose key table is bound only after validation.
        """

        return project_merged_reply_schema(
            MergedRequest(
                mode=mode,
                original=build_prompt_envelope(
                    prompt_id="merged-schema-sample",
                    role=PromptRole.ORIGINAL,
                    raw_content="sample",
                    declared_format=PromptFormat.NATURAL_LANGUAGE,
                ),
                concepts=tuple(
                    RetrievedConcept(f"C{index}", "sample", "sample")
                    for index in range(self._limits.max_concepts_per_call)
                ),
                target_family="sample",
                max_prompt_tokens=1,
                limits=self._limits,
                plan_segments=tuple(
                    PromptSegment(index, f"text:{index}", 0, 6, "sample", None)
                    for index in range(MAX_LEDGER_REQUIREMENTS)
                ),
                plan_required=True,
                language_fields=self._language_fields,
                inventories=self._inventories and mode == "generate",
            )
        )

    def _merged_request(
        self, asked: Mapping[str, Any], request: ProviderRequest, admission: CallAdmission
    ) -> MergedRequest:
        plan_required = "original_prompt" in asked
        original = build_prompt_envelope(
            prompt_id="merged-original",
            role=PromptRole.ORIGINAL,
            raw_content=asked["prompt"],
            declared_format=PromptFormat(
                asked["original_prompt_format"] if plan_required else PromptFormat.NATURAL_LANGUAGE
            ),
        )
        if original.sha256 != admission.original_sha256:
            raise ValueError("OpenAI merged request belongs to another prompt")
        source = None
        if request.images:
            (image,) = request.images
            shown = asked["source_image"]
            source = PlannerImage(
                image_id=shown["image_id"],
                sha256=hashlib.sha256(image.data).hexdigest(),
                media_type=cast("Any", image.mime_type),
                width=shown["width"],
                height=shown["height"],
                data=image.data,
            )
        return build_merged_request(
            original,
            tuple(
                RetrievedConcept(item["concept_id"], item["name"], item["description"])
                for item in asked["concepts"]
            ),
            mode=admission.mode,
            target_family=asked["target"]["family"],
            max_prompt_tokens=asked["target"]["max_prompt_tokens"],
            plan_required=plan_required,
            limits=self._limits,
            source_image=source,
            language_fields=self._language_fields,
            predicate_generation=self._inventories,
        )

    def _merged(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        asked = parse_single_json_object(request.user_text, self._max_bytes)
        repair = asked.get("contract_version") == MERGED_VLM_REPAIR_CONTRACT_VERSION
        if repair and self._repair_calls < 1:
            raise ValueError("the profile allows no OpenAI merged repair")
        rebuilt = self._merged_request(asked["request"] if repair else asked, request, admission)
        # The typed edit marker changes only the code-owned planner rules.
        for edit_instruction in (True, False) if admission.mode == "edit" else (False,):
            base = render_merged_request(rebuilt, edit_instruction=edit_instruction)
            expected: Any = base
            if repair:
                expected = render_merged_repair(
                    base,
                    previous_reply=asked["previous_reply"],
                    issue_codes=tuple(asked["issues"]),
                    operation_retag_allowed=(
                        request.prompt_revision == MERGED_VLM_RETAG_REPAIR_TEMPLATE_ID
                    ),
                )
            system = expected.system_text + _SYSTEM_SUFFIX
            if (request.system_text, request.user_text) == (system, expected.user_text):
                return StageContract(
                    expected.prompt_revision,
                    system,
                    merged_wire_schema(base.response_schema),
                    () if rebuilt.source_image is None else (rebuilt.source_image.label,),
                    _accept_any,
                )
        raise ValueError("OpenAI merged request differs from its renderer")

    def _candidate(self, request: ProviderRequest) -> StageContract:
        asked = parse_single_json_object(request.user_text, self._max_bytes)
        expected = render_requirement_planner_prompt_for_envelopes(
            build_prompt_envelope(
                prompt_id="merged-candidate",
                role=PromptRole.ORIGINAL,
                raw_content=asked["original_prompt"],
                declared_format=PromptFormat(asked["original_prompt_format"]),
            ),
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            language_fields=self._language_fields,
            wire_revision=self._wire_revision,
        )
        original_schema = expected.response_schema

        def validate(reply: Mapping[str, Any]) -> None:
            from .reader_judges import _validate_reader_payload

            _validate_reader_payload(
                planner_payload_from_wire(reply, original_schema), original_schema
            )

        if request.user_text != expected.user_text:
            raise ValueError("OpenAI candidate extraction differs from its renderer")
        return StageContract(
            expected.prompt_revision,
            expected.system_text + _SYSTEM_SUFFIX,
            project_openai_planner_schema(original_schema),
            (),
            validate,
            followup_prompt_sha256=expected.sha256,
        )

    def _equivalence(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        asked = parse_single_json_object(request.user_text, self._max_bytes)

        def shown(name: str) -> tuple[ShownRequirement, ...]:
            return tuple(
                ShownRequirement(
                    code=item["id"],
                    requirement_id=item["id"],
                    kind=RequirementKind(item["kind"]),
                    text=item["text"],
                    depends_on=tuple(item["depends_on"]),
                    has_binding_evidence=False,
                    negative_target=item.get("negative_target"),
                )
                for item in asked[name]
            )

        original = asked["original_prompt"]
        if hashlib.sha256(original.encode()).hexdigest() != admission.original_sha256:
            raise ValueError("OpenAI equivalence check belongs to another prompt")
        expected = render_equivalence_request(
            EquivalenceRequest(
                original_prompt=original,
                candidate_prompt=asked["candidate_prompt"],
                original=shown("original_requirements"),
                candidate=shown("candidate_requirements"),
                max_reason_characters=self._limits.max_reason_characters,
            )
        )
        if request.user_text != expected.user_text:
            raise ValueError("OpenAI equivalence check differs from its renderer")
        return StageContract(
            expected.prompt_revision,
            expected.system_text,
            merged_wire_schema(expected.response_schema),
            (),
            _accept_any,
            followup_prompt_sha256=expected.sha256,
        )

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if type(request) is not MergedStageRequest or admission.role != MERGED_STAGE:
            raise ValueError("OpenAI merged planning requires its bound request")
        if request.purpose is None:
            return self._merged(request, admission)
        if self._check_calls < 1 or request.images:
            raise ValueError("OpenAI rewrite checks are text-only and need their allowance")
        if request.purpose == CANDIDATE_STAGE:
            return self._candidate(request)
        if request.purpose == EQUIVALENCE_STAGE:
            return self._equivalence(request, admission)
        raise ValueError("unknown OpenAI merged purpose")


class OpenAIMergedPrimary:
    """The merged step's one cloud route when ``merged_vlm`` is bound to an OpenAI backend."""

    primary = True

    def __init__(
        self,
        providers: Mapping[Mode, OpenAIVlmProvider],
        *,
        model_id: str,
        max_repair_calls: int,
        max_check_calls: int,
    ) -> None:
        if set(providers) != {"generate", "edit"} or any(
            (item.stage.role, item.stage.mode) != (MERGED_STAGE, mode)
            for mode, item in providers.items()
        ):
            raise ValueError("the OpenAI merged route needs its own role in both modes")
        self._providers = dict(providers)
        self._repair_calls = max_repair_calls
        self._check_calls = max_check_calls
        # The service admits and sends in one task, so a concurrent job never sees this grant.
        self._admitted: ContextVar[tuple[OpenAIVlmProvider, str] | None] = ContextVar(
            "openai_merged_admission", default=None
        )
        self.descriptor = PlannerProviderDescriptor(
            provider_id=PROVIDER_OPENAI,
            provider_kind=PlannerProviderKind.OPENAI,
            model_id=model_id,
            runtime_revision=f"openai-{SDK_VERSION}",
            deployment_mode=PlannerDeploymentMode.CLOUD_HOSTED,
            production_eligible=True,
            structured_repair=True,
            cloud_first=False,
            local_runtime=False,
            credential_ref=PROVIDER_OPENAI,
        )

    @property
    def repair_attempts(self) -> int:
        return self._repair_calls

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        """Whether the pinned manifest grants this job, in this mode, the merged role."""

        self._admitted.set(None)
        provider = self._providers.get(cast("Mode", mode))
        if provider is None or (
            provider.admission_refusal(allow_cloud=True, original_prompt_sha256=original_sha256)
            is not None
        ):
            return False
        self._admitted.set((provider, original_sha256))
        return True

    async def check_capacity(self, context: MergedCheckContext, calls: int) -> bool:
        provider = self._providers.get(cast("Mode", context.mode))
        return (
            provider is not None
            and calls <= self._check_calls
            and await provider.admits_calls(context.original_sha256, calls)
        )

    async def complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        image: PlannerImage | None,
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        repair: bool,
        deadline: float,
    ) -> MergedTransportReply:
        """The merged call or its repair. Every failure is a ``MergedEscalationError``."""

        if repair and self._repair_calls < 1:
            raise _setup_refused()
        return await self._send(
            system_text=system_text + _SYSTEM_SUFFIX,
            user_text=user_text,
            schema=merged_wire_schema(dict(response_schema)),
            images=() if image is None else (_provider_image(image),),
            prompt_revision=prompt_revision,
            job_id=job_id,
            keyword=(owner_run_id, trigger, *(("repair",) if repair else ())),
            deadline=deadline,
            purpose=None,
        )

    async def complete_text(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        stage: str,
        deadline: float,
    ) -> MergedTransportReply:
        """One text-only call of a rewrite check, inside the allowance of ``check_capacity``."""

        candidate = stage == CANDIDATE_STAGE
        if not candidate and stage != EQUIVALENCE_STAGE:
            raise _setup_refused()
        schema = dict(response_schema)
        return await self._send(
            system_text=system_text + (_SYSTEM_SUFFIX if candidate else ""),
            user_text=user_text,
            schema=(
                project_openai_planner_schema(schema) if candidate else merged_wire_schema(schema)
            ),
            images=(),
            prompt_revision=prompt_revision,
            job_id=job_id,
            keyword=(owner_run_id, trigger, stage),
            deadline=deadline,
            purpose=stage,
            # Only this local view drops nullable placeholders. Evidence keeps the wire digest.
            view=((lambda reply: planner_payload_from_wire(reply, schema)) if candidate else None),
        )

    async def _send(
        self,
        *,
        system_text: str,
        user_text: str,
        schema: Mapping[str, Any],
        images: tuple[ProviderImage, ...],
        prompt_revision: str,
        job_id: str,
        keyword: tuple[str, ...],
        deadline: float,
        purpose: str | None,
        view: Callable[[Mapping[str, Any]], Any] | None = None,
    ) -> MergedTransportReply:
        admitted = self._admitted.get()
        if admitted is None:
            raise _setup_refused()
        provider, original_sha256 = admitted
        seen = ReplyCapture()
        try:
            if (
                provider.admission_refusal(allow_cloud=True, original_prompt_sha256=original_sha256)
                is not None
            ):
                raise _setup_refused()
            identity = provider.bind_transfers(job_id=job_id, produced={})
            request = MergedStageRequest(
                call_id=await provider.call_id(job_id, "\x00".join(keyword)),
                prompt_revision=prompt_revision,
                system_text=system_text,
                user_text=user_text,
                schema=schema,
                images=images,
                identity=identity,
                purpose=purpose,
            )
            reply = await provider.complete(
                request, _accept_any, job_id=job_id, deadline=deadline, role_cap=None, seen=seen
            )
        except PlannerProviderError as error:
            code = error.escalation_failure_code
            raise MergedEscalationError(
                # A used-up budget and a cut reply keep their own closed label.
                f"openai_{(error.outcome if code is None else code).value}",
                error.outcome,
                # A refused retry follows an attempt that was sent.
                sent=seen.sent,
                response_sha256=error.response_sha256,
                escalation_failure_code=code,
            ) from None
        except (ProviderSetupError, SecretLoadError):
            raise _setup_refused(sent=seen.sent) from None
        content = reply.content
        if view is not None:
            # The transport already capped and validated these bytes.
            parsed = parse_single_json_object(content, len(content.encode("utf-8")))
            content = json.dumps(view(parsed), ensure_ascii=False, separators=(",", ":"))
        return MergedTransportReply(
            content=content,
            sha256=reply.sha256,
            model_id=self.descriptor.model_id if reply.identity_verified else _UNVERIFIED_MODEL,
            call_id=request.call_id,
        )


def _setup_refused(*, sent: bool = False) -> MergedEscalationError:
    return MergedEscalationError(
        OPENAI_SETUP_REFUSED, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=sent
    )


def _provider_image(image: PlannerImage) -> ProviderImage:
    return ProviderImage(image.label, image.media_type, image.data)


def openai_merged_route(resolved: ResolvedRuntimeSettings) -> OpenAIMergedPrimary:
    """Compose the bound OpenAI route: it opens the ledger and sends nothing."""

    from .openai_vlm_provider import openai_provider_from_settings

    block = resolved.settings.openai_vlm
    backend = bound_backend(resolved.settings, MERGED_STAGE)
    if (
        block is None
        or block.merged is None
        or backend is None
        or backend.provider != PROVIDER_OPENAI
    ):
        raise ValueError("OpenAI merged planning requires its named backend and window")
    model_id = backend.model_id

    def provider(mode: Mode) -> OpenAIVlmProvider:
        return openai_provider_from_settings(
            resolved,
            ProviderBuild(
                model_id=model_id,
                call_prefix=MERGED_STAGE,
                arm_role=MERGED_STAGE,
                window_key=block.window.authorizing_decision,
                backend_role=MERGED_STAGE,
                stage_identity=StageBinding(MERGED_STAGE, mode),
            ),
        )

    return OpenAIMergedPrimary(
        {"generate": provider("generate"), "edit": provider("edit")},
        model_id=model_id,
        max_repair_calls=block.merged.max_repair_calls,
        max_check_calls=block.merged.max_check_calls,
    )


__all__ = [
    "OPENAI_SETUP_REFUSED",
    "MergedCodec",
    "MergedStageRequest",
    "OpenAIMergedPrimary",
    "openai_merged_route",
]
