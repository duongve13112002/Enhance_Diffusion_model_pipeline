"""Text-only reviewed and model-text readers in the shared OpenAI VLM window."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from . import auto_reference_negation_judge as negation
from . import generation_untrusted_keywords as generation
from . import model_text_reader as model_text
from .claude_escalation import escalation_call_id
from .image_references import USER_REQUEST_PATH
from .model_text_contract import ReadingReply, parse_reply
from .openai_vlm_settings import (
    IMAGE_READER_STAGE,
    MAX_STRICT_ENUM_CHOICES,
    MODEL_TEXT_READER_STAGE,
    REVIEWED_READER_STAGE,
    CallAdmission,
    StageContract,
)
from .qwen_client import QwenClientError, parse_single_json_object
from .reader_judges import (
    READER_CLOUD_NOT_ALLOWED,
    READER_JOB,
    READER_REQUEST_ALLOW_CLOUD,
    READER_REQUEST_UNBOUND,
    ReaderJob,
    _thaw_schema,
)
from .requirement_ledger import MAX_LEDGER_REQUIREMENTS, PlannerAttemptOutcome
from .requirement_planner import PlannerProviderError
from .resources import run_non_abandonable_thread
from .route_a_reply_capture import ReplyCapture
from .vlm_backends import bound_backend
from .vlm_provider_ids import PROVIDER_OPENAI
from .vlm_providers import (
    JobIdentity,
    ProviderBuild,
    ProviderRequest,
    ProviderSetupError,
    StageBinding,
    provider_from_registry,
)

if TYPE_CHECKING:
    from .config import ResolvedRuntimeSettings, RuntimeSettings

ReaderRole = Literal["reviewed_second_reader", "model_text_reader", "image_reader"]
# Protocol-bound: these roles share the ``ModelTextReader`` question and its reply contract.
_IMAGE_NUMBER_ROLES = (MODEL_TEXT_READER_STAGE, IMAGE_READER_STAGE)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _reply_document(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _model_text_schema(original: str, binding: str) -> dict[str, Any]:
    schema = ReadingReply.model_json_schema()
    schema["properties"]["request_sha256"]["enum"] = [original]
    schema["properties"]["binding_sha256"]["enum"] = [binding]
    return schema


def _rows(document: Mapping[str, Any], key: str, name: str, prefix: str) -> list[dict[str, Any]]:
    rows = document[key]
    if not isinstance(rows, list) or not rows:
        raise ValueError("OpenAI reader requires a nonempty batch")
    if any(
        not isinstance(row, dict) or row.get(name) != f"{prefix}{index}"
        for index, row in enumerate(rows, 1)
    ):
        raise ValueError("OpenAI reader batch IDs are invalid")
    return rows


@dataclass(frozen=True, slots=True, kw_only=True)
class _ReaderRequest(ProviderRequest):
    job: ReaderJob = field(repr=False)
    nonce: str


def _call_id(role: ReaderRole, job: ReaderJob, revision: str, user: str, nonce: str) -> str:
    return escalation_call_id(
        role, job.mode, job.job_id, job.original_sha256, revision, _digest(user), nonce
    )


class ReaderCodec:
    """Recognize a fixed reader renderer and rebuild its exact reply contract."""

    def __init__(self, settings: RuntimeSettings, role: ReaderRole) -> None:
        planner = settings.requirement_planner
        block = settings.openai_vlm
        if planner is None or block is None:
            raise ValueError("OpenAI reader needs a planner profile and a window")
        self.role = role
        self.max_request_bytes = block.max_request_bytes
        self.schemas: tuple[dict[str, Any], ...]
        if role in _IMAGE_NUMBER_ROLES:
            self.schemas = (_model_text_schema("0" * 64, "1" * 64),)
        else:
            pipeline = settings.generation_pipeline
            max_generation_rows = 2 * pipeline.retrieval.max_keywords if pipeline else 0
            language = planner.language_fields
            max_split_rows = (language.mixed_span_repair_max_calls or 0) * (
                language.mixed_span_repair_max_split_items or 0
            )
            # An enum above the wire limit is unrepresentable. Reject before allocating it.
            count = max(max_generation_rows, max_split_rows, MAX_LEDGER_REQUIREMENTS)
            if count > MAX_STRICT_ENUM_CHOICES:
                raise ValueError("OpenAI reader batch exceeds the strict schema enum limit")
            ids = [f"N{index}" for index in range(1, count + 1)]
            self.schemas = (
                negation.response_schema(ids, "0" * 64),
                generation.judge_response_schema(ids),
            )

    def render(self, job: ReaderJob, system: str, user: str) -> StageContract:
        document = parse_single_json_object(user, self.max_request_bytes)
        reply_pin = document["request_sha256"]
        if self.role in _IMAGE_NUMBER_ROLES:
            return self._model_text_contract(job, system, document)
        request_hash = _digest(document["request_text"])
        if request_hash != job.original_sha256:
            raise ValueError("OpenAI reader original text does not match its grant")
        if system == negation._SYSTEM and job.mode == "edit":
            ids = [row["keyword_id"] for row in _rows(document, "keywords", "keyword_id", "N")]
            if (
                set(document)
                != {"task", "request_text", "request_sha256", "requirements", "keywords"}
                or document["task"] != "correction_negation_judgement"
                or reply_pin != request_hash
            ):
                raise ValueError("OpenAI edit reader input is invalid")
            schema = negation.response_schema(ids, reply_pin)

            def validate(payload: Mapping[str, Any]) -> None:
                if (
                    negation.parse_negation_verdicts(_reply_document(payload), ids, reply_pin)
                    is None
                ):
                    raise ValueError("OpenAI edit reader verdicts are incomplete")

            return StageContract(
                negation.CORRECTION_NEGATION_JUDGE_TEMPLATE_ID, system, schema, (), validate
            )
        if system not in (generation._JUDGE_SYSTEM, generation._ENTITY_JUDGE_SYSTEM):
            raise ValueError("OpenAI reviewed reader revision is invalid")
        if set(document) - {"request_text", "request_sha256", "segments", "caller_prompt_text"} or (
            system == generation._JUDGE_SYSTEM and reply_pin != request_hash
        ):
            raise ValueError("OpenAI segment reader input is invalid")
        ids = [row["id"] for row in _rows(document, "segments", "id", "N")]
        schema = generation.judge_response_schema(ids)
        schema["properties"]["request_sha256"] = {"type": "string", "enum": [reply_pin]}
        revision = (
            generation.ENTITY_JUDGE_TEMPLATE_ID
            if system == generation._ENTITY_JUDGE_SYSTEM
            else generation.JUDGE_TEMPLATE_ID
        )

        def validate_segments(payload: Mapping[str, Any]) -> None:
            answers = generation._parse(
                _reply_document(payload), reply_pin, {key: key for key in ids}
            )
            if answers is None:
                raise ValueError("OpenAI segment reader verdicts are incomplete")

        return StageContract(revision, system, schema, (), validate_segments)

    def _model_text_contract(
        self, job: ReaderJob, system: str, document: Mapping[str, Any]
    ) -> StageContract:
        binding = document["binding_sha256"]
        if (
            system != model_text._SYSTEM
            or set(document) != {"task", "request_sha256", "binding_sha256", "fields"}
            or document["task"] != model_text.MODEL_TEXT_READER_REVISION
            or document["request_sha256"] != job.original_sha256
        ):
            raise ValueError("OpenAI model text reader input is invalid")
        rows = _rows(document, "fields", "field_id", "F")
        if self.role == IMAGE_READER_STAGE and [row["path"] for row in rows] != [USER_REQUEST_PATH]:
            raise ValueError("the OpenAI image reader reads the user's request alone")
        schema = _model_text_schema(job.original_sha256, binding)

        offered = [(row["field_id"], row["image_indexes"]) for row in rows]

        def validate(payload: Mapping[str, Any]) -> None:
            reply = parse_reply(_reply_document(payload))
            answered = [
                (answer.field_id, [item.index for item in answer.indexes])
                for answer in reply.fields
            ]
            if answered != offered:
                raise ValueError("OpenAI model text reader batch does not match")

        return StageContract(model_text.MODEL_TEXT_READER_REVISION, system, schema, (), validate)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        if (
            not isinstance(request, _ReaderRequest)
            or admission.role != self.role
            or admission.mode != request.job.mode
            or admission.original_sha256 != request.job.original_sha256
            or admission.source_receipts
            or request.images
            or request.max_output_tokens is not None
            or request.call_id
            != _call_id(
                self.role, request.job, request.prompt_revision, request.user_text, request.nonce
            )
        ):
            raise ValueError("OpenAI reader request identity mismatch")
        return self.render(request.job, request.system_text, request.user_text)


class OpenAIReader:
    def __init__(self, resolved: ResolvedRuntimeSettings, role: ReaderRole) -> None:
        block = resolved.settings.openai_vlm
        backend = bound_backend(resolved.settings, role)
        if block is None or backend is None or backend.provider != PROVIDER_OPENAI:
            raise ValueError("OpenAI reader needs its named backend and window")
        self.resolved = resolved
        self.block = block
        self.role = role
        self.model_id = backend.model_id
        self.codec = ReaderCodec(resolved.settings, role)

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> negation.NegationJudgeReply:
        if (
            self.resolved.settings.policy.allow_cloud is not True
            or READER_REQUEST_ALLOW_CLOUD.get() is not True
        ):
            raise negation.NegationJudgeError(READER_CLOUD_NOT_ALLOWED)
        job = READER_JOB.get()
        # Existing correction and operator callers have a dedicated edit renderer and
        # consent scope. Its original text is checked against the reply pin and the grant.
        if job is None and self.role == REVIEWED_READER_STAGE and system_text == negation._SYSTEM:
            from .reader_judges import _request_digest

            original = _request_digest(response_schema)
            cancelled = negation.NEGATION_READER_CANCELLED.get()
            if original is not None and cancelled is not None:
                job = ReaderJob("edit", owner_run_id, original, lambda: not cancelled())
        if (
            job is None
            or job.job_id != owner_run_id
            or not job.job_id.strip()
            or not job.active()
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise negation.NegationJudgeError(READER_REQUEST_UNBOUND)
        deadline = time.monotonic() + timeout_seconds
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            raise negation.NegationJudgeError("reader_requires_worker")
        try:
            contract = self.codec.render(job, system_text, user_text)
            if _thaw_schema(response_schema) != contract.schema:
                raise ValueError("OpenAI reader response schema is unbound")
            return asyncio.run(self._complete(job, user_text, contract, deadline))
        except PlannerProviderError as error:
            raise negation.NegationJudgeError(error.outcome.value) from None
        except (KeyError, TypeError, ValueError, QwenClientError, ProviderSetupError):
            raise negation.NegationJudgeError("reader_request_refused") from None

    async def _complete(
        self, job: ReaderJob, user: str, contract: StageContract, deadline: float
    ) -> negation.NegationJudgeReply:
        from .openai_vlm_provider import OpenAIVlmProvider

        stage = StageBinding(self.role, job.mode)
        provider = await run_non_abandonable_thread(
            provider_from_registry,
            PROVIDER_OPENAI,
            self.resolved,
            ProviderBuild(
                model_id=self.model_id,
                call_prefix=self.role,
                arm_role=self.role,
                window_key=self.block.window.authorizing_decision,
                backend_role=self.role,
                stage_identity=stage,
            ),
        )
        if (
            not isinstance(provider, OpenAIVlmProvider)
            or provider.admission_refusal(
                allow_cloud=True, original_prompt_sha256=job.original_sha256
            )
            is not None
        ):
            raise ProviderSetupError("OpenAI reader job was not admitted")
        identity: JobIdentity = provider.bind_transfers(job_id=job.job_id, produced={})
        nonce = uuid4().hex
        request = _ReaderRequest(
            call_id=_call_id(self.role, job, contract.revision, user, nonce),
            prompt_revision=contract.revision,
            system_text=contract.system,
            user_text=user,
            schema=contract.schema,
            identity=identity,
            job=job,
            nonce=nonce,
        )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED, request_sent=False)
        loop = asyncio.get_running_loop()
        dispatch_deadline = loop.time() + remaining
        reply = await provider.complete(
            request,
            lambda _: None,  # The registered codec validates the full reader contract.
            job_id=job.job_id,
            deadline=dispatch_deadline,
            role_cap=self.block.window.role_limits[self.role],
            seen=ReplyCapture(),
            send_once=job.send_once,
            is_active=lambda: job.active() and loop.time() < dispatch_deadline,
        )
        if not reply.identity_verified or _digest(reply.content) != reply.sha256:
            raise negation.NegationJudgeError("reader_reply_unbound")
        return negation.NegationJudgeReply(
            content=reply.content,
            sha256=reply.sha256,
            model=self.model_id,
            model_identity=self.model_id,
        )
