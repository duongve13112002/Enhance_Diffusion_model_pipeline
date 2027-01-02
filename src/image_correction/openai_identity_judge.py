"""Generation candidate identity on OpenAI's independently granted vision role."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from .auto_reference_audit import (
    IDENTITY_VERDICTS,
    STORE_REFERENCE_FIELD,
    STORE_REFERENCE_IDENTITY_TEMPLATE_ID,
    _parse,
    identity_request,
    identity_template_id,
)
from .claude_reference_verifier import CANDIDATE_LABEL
from .generation_reference_verification import ReferenceVerifierError, VerifierReply
from .openai_audit_enhancement import role_provider
from .openai_reference_verifier import (
    _BUDGET_CODES,
    _OUTCOME_CODES,
    CODE_FAILED,
    CODE_IN_EVENT_LOOP,
    CODE_MODEL_UNVERIFIED,
    CODE_SETUP_REFUSED,
    _provider_image,
    _text,
)
from .openai_vlm_provider import OpenAIVlmProvider, StageImage, _document
from .openai_vlm_settings import (
    IDENTITY_STAGE,
    MAX_STRICT_ENUM_CHOICES,
    CallAdmission,
    JobKey,
    StageContract,
)
from .requirement_planner import PlannerProviderError
from .route_a_reply_capture import ReplyCapture
from .verifier_attestation import verifier_may_attest
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings
    from .qwen_client import InlineImageAttachment

# Protocol-bound labels follow generation acceptance's globally numbered references.
_REFERENCE_LABEL: Final = re.compile(r"REFERENCE:REF([1-9][0-9]*)")
# Protocol-bound refusal for a candidate whose generation origin is unproven.
OPENAI_IDENTITY_JOB_BINDING: Final = "openai_identity_job_binding"


@dataclass(frozen=True, slots=True)
class OpenAIIdentityCallEvidence:
    """One proved identity reply and the transfer receipts of its answering attempt."""

    logical_id: str
    attempt_id: str
    request_sha256: str
    response_sha256: str
    transfer_receipts: tuple[str, ...]


class IdentityCodec:
    """Rebuild the identity stage's exact roster, prompt and strict response contract."""

    def __init__(self, settings: RuntimeSettings) -> None:
        pipeline = settings.generation_pipeline
        if pipeline is None:
            raise ValueError("OpenAI identity needs the generation pipeline")
        self._max_references = pipeline.acceptance.max_identity_references_per_call
        if self._max_references > MAX_STRICT_ENUM_CHOICES:
            raise ValueError("OpenAI identity roster exceeds the structured-output enum budget")
        _, _, schema = identity_request(
            [(str(index), "", ()) for index in range(1, self._max_references + 1)]
        )
        self.schemas = (schema,)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if admission.role != IDENTITY_STAGE or admission.mode != "generate":
            raise ValueError("OpenAI identity requires a generation identity grant")
        payload = _document(request.user_text.encode())
        keywords = payload.get("keywords")
        if not isinstance(keywords, list) or not 0 < len(keywords) <= self._max_references:
            raise ValueError("invalid identity roster size")
        store_ids: set[str] | None = (
            set() if request.prompt_revision == STORE_REFERENCE_IDENTITY_TEMPLATE_ID else None
        )
        rows: list[tuple[str, str, list[str]]] = []
        for row in keywords:
            if not isinstance(row, dict):
                raise ValueError("invalid identity keyword")
            keyword_id = row.get("keyword_id")
            description = row.get("description")
            attributes = row.get("stated_attributes")
            if (
                type(keyword_id) is not str
                or not keyword_id
                or type(description) is not str
                or not isinstance(attributes, list)
                or any(type(item) is not str for item in attributes)
            ):
                raise ValueError("invalid identity keyword")
            if store_ids is not None:
                store_reference = row.get(STORE_REFERENCE_FIELD)
                if type(store_reference) is not bool:
                    raise ValueError("invalid identity reference provenance")
                if store_reference:
                    store_ids.add(keyword_id)
            rows.append((keyword_id, description, attributes))
        ids = [row[0] for row in rows]
        system, text, schema = identity_request(rows, store_ids=store_ids)
        if text != request.user_text or len(set(ids)) != len(ids):
            raise ValueError("OpenAI identity payload differs from the stage roster")
        if len(request.images) != 1 + len(ids):
            raise ValueError("OpenAI identity pictures differ from the stage roster")
        first = _REFERENCE_LABEL.fullmatch(request.images[1].label)
        if first is None:
            raise ValueError("invalid identity reference label")
        start = int(first[1])
        labels = (CANDIDATE_LABEL, *(f"REFERENCE:REF{i}" for i in range(start, start + len(ids))))

        def validate(reply: Mapping[str, Any]) -> None:
            if _parse(_text(reply), ids, IDENTITY_VERDICTS) is None:
                raise ValueError("invalid identity verdicts")

        return StageContract(identity_template_id(system), system, schema, labels, validate)


class OpenAIIdentityJudge:
    """Bridge the acceptance worker to one owned SDK exchange, with metered retries."""

    def __init__(self, provider: OpenAIVlmProvider, role_cap: int) -> None:
        self._provider = provider
        self._role_cap = role_cap

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        return self._provider.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        job_id: str,
        candidate_id: str,
        original_prompt_sha256: str,
        candidate_generated_here: bool,
        allow_cloud: bool,
        is_active: Callable[[], bool],
    ) -> tuple[VerifierReply, OpenAIIdentityCallEvidence]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise ReferenceVerifierError(CODE_IN_EVENT_LOOP)
        try:
            return asyncio.run(
                self._call(
                    system_text=system_text,
                    user_text=user_text,
                    images=images,
                    response_schema=response_schema,
                    timeout_seconds=timeout_seconds,
                    job_id=job_id,
                    candidate_id=candidate_id,
                    original_prompt_sha256=original_prompt_sha256,
                    candidate_generated_here=candidate_generated_here,
                    allow_cloud=allow_cloud,
                    is_active=is_active,
                )
            )
        except ProviderSetupError:
            raise ReferenceVerifierError(CODE_SETUP_REFUSED) from None
        except PlannerProviderError as error:
            code = (
                _OUTCOME_CODES.get(error.outcome, CODE_FAILED)
                if error.escalation_failure_code is None
                else _BUDGET_CODES.get(error.escalation_failure_code, CODE_FAILED)
            )
            raise ReferenceVerifierError(code) from None

    async def _call(
        self,
        *,
        system_text: str,
        user_text: str,
        images: tuple[InlineImageAttachment, ...],
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        job_id: str,
        candidate_id: str,
        original_prompt_sha256: str,
        candidate_generated_here: bool,
        allow_cloud: bool,
        is_active: Callable[[], bool],
    ) -> tuple[VerifierReply, OpenAIIdentityCallEvidence]:
        if not candidate_generated_here:
            raise ReferenceVerifierError(OPENAI_IDENTITY_JOB_BINDING)
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        provider = self._provider
        # Admission is context-local. The event-loop task renews it with the trusted job inputs.
        refusal = self.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )
        if refusal is not None:
            raise ReferenceVerifierError(refusal)
        if not is_active():
            raise ReferenceVerifierError("deadline_exceeded")
        sent = tuple(_provider_image(image) for image in images)
        origin = JobKey(mode="generate", original_sha256=original_prompt_sha256)
        identity = provider.bind_transfers(
            job_id=job_id,
            produced={
                index: StageImage(
                    job_id, origin, "reference" if index else "candidate", index, image
                )
                for index, image in enumerate(sent)
            },
        )
        key = hashlib.sha256(
            json.dumps([candidate_id, user_text, identity.source_receipts]).encode()
        ).hexdigest()
        logical_id = await provider.call_id(job_id, key)
        seen = ReplyCapture()
        reply = await provider.complete(
            ProviderRequest(
                logical_id,
                identity_template_id(system_text),
                system_text,
                user_text,
                dict(response_schema),
                sent,
                identity=identity,
            ),
            lambda _: None,
            job_id=job_id,
            deadline=deadline,
            role_cap=self._role_cap,
            seen=seen,
            is_active=is_active,
            dispatch_is_active=is_active,
        )
        receipts = tuple(item.get("receipt") for item in seen.image_transfers)
        if (
            not reply.identity_verified
            or reply.ledger_call_id is None
            or reply.request_sha256 is None
            or receipts != identity.source_receipts
        ):
            raise ReferenceVerifierError(CODE_MODEL_UNVERIFIED)
        return VerifierReply(
            reply.content, reply.sha256, provider.model_id
        ), OpenAIIdentityCallEvidence(
            logical_id,
            reply.ledger_call_id,
            reply.request_sha256,
            reply.sha256,
            identity.source_receipts,
        )


def openai_identity_judge_from_settings(resolved: ResolvedRuntimeSettings) -> OpenAIIdentityJudge:
    """Compose the reviewed identity role. No credential is loaded and nothing is sent."""

    settings = resolved.settings
    pipeline = settings.generation_pipeline
    if pipeline is None or not pipeline.enabled:
        raise ProviderSetupError("OpenAI identity requires enabled generation")
    identity = pipeline.acceptance.identity_judge
    if identity.provider_id != PROVIDER_OPENAI or not verifier_may_attest(
        PROVIDER_OPENAI, settings.verification.attesting_providers
    ):
        raise ProviderSetupError("OpenAI identity requires its listed provider")
    settings._require_openai_identity_window(pipeline, identity)
    if identity.max_calls_per_job is None:
        raise ProviderSetupError("OpenAI identity needs a finite call cap")
    return OpenAIIdentityJudge(
        role_provider(resolved, IDENTITY_STAGE, "generate"), identity.max_calls_per_job
    )
