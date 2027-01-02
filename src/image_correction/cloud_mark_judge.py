"""The cloud lanes of the non-text source-mark inventory (decisions 840, 1214; R-261, R-267).

``mark_inventory`` owns the prompts, schemas, parsers and verdict rules; this module only carries
one of its calls to the provider the profile names: OpenAI (role ``mark_inventory``), the primary
Claude arm (role ``mark_inventory``) or the Gemini window (stage ``mark_inventory``). Each lane
uses its family's existing client, pinned job manifest and spend ledger.

Fail-closed allowlist invariant: a call is made only for a job whose route stated its consent and
original prompt digest (``MarkJobScope``), that the lane's pinned manifest grants in mode
``edit``, with exactly the pictures the request digest binds, in the order SOURCE, CANDIDATE and
in the displayed frame their sizes name, before the job deadline. Everything else raises
``CloudMarkCallError``, which the capability reads as no reading. There is no retry and no other
lane or model to fall back to.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from PIL import Image

from image_correction.audit_receipt import LiveGeneratedSource
from image_correction.count_source_counter import (
    SourceCountExpiredError,
    _handoff_deadline,
    _job_active,
)
from image_correction.image_headers import read_image_orientation
from image_correction.image_transfer import oriented_size
from image_correction.mark_inventory import (
    _COMPARE_SYSTEM,
    _INVENTORY_SYSTEM,
    CODE_GENERATED_SOURCE_PROOF,
    CODE_JOB_MISBOUND,
    COMPARE_LABELS,
    INVENTORY_LABELS,
    MARK_COMPARE_TEMPLATE_ID,
    MARK_INVENTORY_TEMPLATE_ID,
    CloudMarkCallError,
    CloudMarkJudge,
    compare_response_schema,
    inventory_over_limit,
    inventory_request_sha256,
    inventory_response_schema,
    parse_compare_reply,
    parse_inventory_reply,
)
from image_correction.openai_vlm_settings import (
    MARK_INVENTORY_STAGE,
    CallAdmission,
    JobKey,
    StageContract,
)
from image_correction.qwen_client import InlineImageAttachment, parse_single_json_object
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.openai_vlm_provider import OpenAIVlmProvider, StageImage

# Protocol-bound ledger call-id prefixes (``[A-Za-z0-9._-]{1,64}``) and the shared job mode.
CLAUDE_MARK_CALL_PREFIX: Final = "claude-mark-inventory"
GEMINI_MARK_CALL_PREFIX: Final = "gemini-mark-inventory"
MARK_JOB_MODE: Final = "edit"


def _never() -> bool:
    return False


@dataclass(frozen=True, slots=True)
class MarkJobScope:
    """What a route knows about the job a cloud inventory may spend for. Never model output."""

    job_id: str
    allow_cloud: bool
    original_prompt_sha256: str
    # The generation service's live word for the SOURCE of a linked edit, else ``None``.
    generated_source: LiveGeneratedSource | None = None
    # ``cancelled`` may read the job store. ``dispatch_cancelled`` is asked under a ledger lock,
    # so it reads only state in memory.
    cancelled: Callable[[], bool] = _never
    dispatch_cancelled: Callable[[], bool] = _never


class MarkInventoryCodec:
    """Accept only the two code-owned mark prompts around the pictures they bind."""

    def __init__(self, settings: Any) -> None:
        inventory = settings.correction.source_marks.mark_inventory
        self._max_marks: int = inventory.max_marks
        self._max_bytes: int = inventory.max_response_bytes

    @property
    def schemas(self) -> tuple[dict[str, Any], ...]:
        digest = "0" * 64
        return (
            inventory_response_schema(digest, self._max_marks),
            compare_response_schema(digest, self._max_marks),
        )

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        text = request.user_text
        payload = parse_single_json_object(text, len(text.encode("utf-8")))
        digest = payload.get("request_sha256")
        if admission.role != MARK_INVENTORY_STAGE or type(digest) is not str:
            raise ValueError("OpenAI mark inventory request has no binding")
        if request.prompt_revision == MARK_INVENTORY_TEMPLATE_ID:
            return self._inventory(request, payload, digest)
        if request.prompt_revision == MARK_COMPARE_TEMPLATE_ID:
            return self._compare(payload, digest)
        raise ValueError("OpenAI mark inventory has no such prompt")

    def _inventory(
        self, request: ProviderRequest, payload: Mapping[str, Any], digest: str
    ) -> StageContract:
        size = (payload.get("width"), payload.get("height"))
        call_scope = payload.get("call_scope")
        if (
            set(payload) != {"image", "width", "height", "request_sha256", "call_scope"}
            or type(call_scope) is not str
            or type(size[0]) is not int
            or type(size[1]) is not int
            or len(request.images) != 1
            or digest
            != inventory_request_sha256(
                source_sha256=hashlib.sha256(request.images[0].data).hexdigest(),
                size=(size[0], size[1]),
                max_marks=self._max_marks,
                call_scope=call_scope,
            )
        ):
            raise ValueError("OpenAI mark inventory request differs from its codec")
        frame = (size[0], size[1])

        def validate(value: Mapping[str, Any]) -> None:
            if (
                parse_inventory_reply(
                    json.dumps(value, ensure_ascii=False),
                    request_sha256=digest,
                    size=frame,
                    max_marks=self._max_marks,
                    max_bytes=self._max_bytes,
                )
                is None
            ):
                raise ValueError("OpenAI mark inventory reply is invalid")

        return StageContract(
            MARK_INVENTORY_TEMPLATE_ID,
            _INVENTORY_SYSTEM,
            inventory_response_schema(digest, self._max_marks),
            INVENTORY_LABELS,
            validate,
        )

    def _compare(self, payload: Mapping[str, Any], digest: str) -> StageContract:
        marks = payload.get("marks")
        if (
            set(payload) != {"images", "marks", "request_sha256"}
            or payload["images"] != list(COMPARE_LABELS)
            or type(marks) is not list
            or not 0 < len(marks) <= self._max_marks
        ):
            raise ValueError("OpenAI mark compare request differs from its codec")
        count = len(marks)

        def validate(value: Mapping[str, Any]) -> None:
            if (
                parse_compare_reply(
                    json.dumps(value, ensure_ascii=False),
                    request_sha256=digest,
                    count=count,
                    max_bytes=self._max_bytes,
                )
                is None
            ):
                raise ValueError("OpenAI mark compare reply is invalid")

        return StageContract(
            MARK_COMPARE_TEMPLATE_ID,
            _COMPARE_SYSTEM,
            compare_response_schema(digest, count),
            COMPARE_LABELS,
            validate,
        )


@dataclass(frozen=True, slots=True)
class _Call:
    """One checked mark call, ready for a lane."""

    revision: str
    system_text: str
    user_text: str
    images: tuple[InlineImageAttachment, ...]
    schema: Mapping[str, Any]
    key: str
    # The job deadline, and the job deadline with the caller's own cancellation.
    current: Callable[[], bool]
    active: Callable[[], bool]
    # Evaluated when the prepared call is handed over: the call timeout starts there.
    handoff: Callable[[], float]


def _in_displayed_frame(image: InlineImageAttachment) -> bool:
    """Whether the declared size is the frame the lane shows (it sends rotated photos upright)."""

    with Image.open(io.BytesIO(image.data)) as opened:
        shown = oriented_size(opened.size, read_image_orientation(image.data, opened))
    return shown == (image.width, image.height)


class _LaneJudge(CloudMarkJudge):
    """The checks every cloud lane shares; a lane adds its admission and its transport."""

    def __init__(self, resolved: ResolvedRuntimeSettings, scope: MarkJobScope) -> None:
        correction = resolved.settings.correction
        assert correction is not None
        self._resolved = resolved
        self._scope = scope
        self.job_id = scope.job_id
        # ``None`` is no cap of the role itself; the lane's own job and window limits still hold.
        self._cap = correction.source_marks.mark_inventory.max_calls_per_job

    async def _send(self, call: _Call, seen: ReplyCapture) -> tuple[str, str]:
        raise NotImplementedError

    def ask(
        self,
        *,
        job_id: str,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        pictures: tuple[str, ...],
        request_sha256: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        deadline_monotonic: float,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> tuple[str, str]:
        scope = self._scope
        if not job_id or job_id != scope.job_id:
            raise CloudMarkCallError(sent=False, reason=CODE_JOB_MISBOUND)
        current = _job_active(deadline_monotonic, monotonic)

        def dispatchable() -> bool:
            return current() and not scope.dispatch_cancelled()

        def active() -> bool:
            return dispatchable() and not scope.cancelled()

        labels, revision = {
            _INVENTORY_SYSTEM: (INVENTORY_LABELS, MARK_INVENTORY_TEMPLATE_ID),
            _COMPARE_SYSTEM: (COMPARE_LABELS, MARK_COMPARE_TEMPLATE_ID),
        }.get(system_text, ((), ""))
        shown = tuple(images)
        try:
            bound = (
                bool(labels)
                and tuple(item.label for item in shown) == labels
                and tuple(hashlib.sha256(item.data).hexdigest() for item in shown) == pictures
                and all(_in_displayed_frame(item) for item in shown)
            )
        except Exception:
            bound = False
        if not bound or scope.allow_cloud is not True:
            raise CloudMarkCallError(sent=False)
        if not active():
            raise CloudMarkCallError(sent=False, expired=True)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            pass
        else:
            # A synchronous call inside a running loop would block it for the whole call.
            raise CloudMarkCallError(sent=False)
        call = _Call(
            revision=revision,
            system_text=system_text,
            user_text=user_text,
            images=shown,
            schema=response_schema,
            key=request_sha256,
            current=dispatchable,
            active=active,
            handoff=lambda: _handoff_deadline(deadline_monotonic, timeout_seconds, monotonic),
        )
        seen = ReplyCapture()
        try:
            content, digest = asyncio.run(self._send(call, seen))
        except CloudMarkCallError:
            raise
        except SourceCountExpiredError:
            raise CloudMarkCallError(sent=False, expired=True) from None
        except PlannerProviderError as error:
            raise CloudMarkCallError(
                sent=seen.sent,
                expired=error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED,
                invalid=error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE,
            ) from None
        except (Exception, asyncio.CancelledError):
            # ``asyncio.run`` owns this private loop, so a cancelled SDK call is this failed
            # call, never the caller's cancellation.
            raise CloudMarkCallError(sent=seen.sent, expired=not active()) from None
        if not active():
            raise CloudMarkCallError(sent=True, expired=True)
        if hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest() != digest:
            raise CloudMarkCallError(sent=True)
        return content, digest


def _accept_any(payload: Mapping[str, Any]) -> None:
    """The capability parses its own reply; the transport only reads a JSON object."""


def _wire_images(call: _Call) -> tuple[ProviderImage, ...]:
    return tuple(ProviderImage(item.label, item.media_type, item.data) for item in call.images)


class OpenAIMarkJudge(_LaneJudge):
    def _produced(
        self, provider: OpenAIVlmProvider, images: tuple[ProviderImage, ...]
    ) -> dict[int, StageImage]:
        """The pictures the grant leaves to run time: a linked SOURCE and the candidate."""

        from image_correction.openai_vlm_provider import StageImage

        scope = self._scope
        produced: dict[int, StageImage] = {}
        if provider.awaits_source(scope.original_prompt_sha256):
            generated = scope.generated_source
            if (
                type(generated) is not LiveGeneratedSource
                or generated.guard is None
                or not generated.proof.binds(
                    job_id=scope.job_id,
                    source_sha256=hashlib.sha256(images[0].data).hexdigest(),
                )
            ):
                raise CloudMarkCallError(sent=False, reason=CODE_GENERATED_SOURCE_PROOF)
            origin = JobKey(
                mode="generate", original_sha256=generated.proof.generation_prompt_sha256
            )
            produced[0] = StageImage(
                scope.job_id, origin, "source", 0, images[0], generated_source=generated
            )
        if len(images) > 1:
            origin = JobKey(mode=MARK_JOB_MODE, original_sha256=scope.original_prompt_sha256)
            produced[1] = StageImage(scope.job_id, origin, "candidate", 1, images[1])
        return produced

    async def _send(self, call: _Call, seen: ReplyCapture) -> tuple[str, str]:
        from image_correction.openai_audit_enhancement import role_provider

        scope = self._scope
        provider = role_provider(self._resolved, MARK_INVENTORY_STAGE, MARK_JOB_MODE)
        refusal = provider.admission_refusal(
            allow_cloud=scope.allow_cloud, original_prompt_sha256=scope.original_prompt_sha256
        )
        if refusal is not None:
            raise ProviderSetupError(refusal)
        images = _wire_images(call)
        identity = provider.bind_transfers(
            job_id=scope.job_id,
            produced=self._produced(provider, images),
            source_only=len(images) == 1,
        )
        request = ProviderRequest(
            call_id=await provider.call_id(scope.job_id, call.key),
            prompt_revision=call.revision,
            system_text=call.system_text,
            user_text=call.user_text,
            schema=call.schema,
            images=images,
            identity=identity,
        )
        received: list[str] = []
        try:
            reply = await provider.complete(
                request,
                _accept_any,
                job_id=scope.job_id,
                deadline=call.handoff(),
                role_cap=self._cap,
                seen=seen,
                send_once=True,
                capture_text=received.append,
                is_active=call.active,
                dispatch_is_active=call.current,
            )
        except PlannerProviderError as error:
            # This transport validates the reply itself and names no cause, so measure it here.
            if (
                error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
                and call.revision == MARK_INVENTORY_TEMPLATE_ID
                and received
            ):
                reason = inventory_over_limit(
                    received[-1], request_sha256=call.key, schema=call.schema
                )
                if reason is not None:
                    raise CloudMarkCallError(sent=seen.sent, invalid=True, reason=reason) from None
            raise
        if reply.identity_verified is not True or not reply.ledger_call_id:
            raise ProviderSetupError("the OpenAI mark reply has no current binding")
        return reply.content, reply.sha256


class ClaudeMarkJudge(_LaneJudge):
    async def _send(self, call: _Call, seen: ReplyCapture) -> tuple[str, str]:
        from image_correction.claude_arm_manifest import admit_primary_job, load_arm_job_manifest
        from image_correction.claude_client import ClaudeImage, ClaudeStageRequest
        from image_correction.claude_escalation import (
            escalation_call_id,
            escalation_controller_from_settings,
        )
        from image_correction.claude_settings import (
            CLAUDE_MARK_INVENTORY_ROLE,
            CLAUDE_PRIMARY_VLM_TRIGGER,
            ArmLimits,
        )

        scope, resolved = self._scope, self._resolved
        claude = resolved.settings.claude
        controller = escalation_controller_from_settings(resolved, CLAUDE_MARK_INVENTORY_ROLE)
        if claude is None or controller is None:
            raise ProviderSetupError("the Claude mark_inventory role is not enabled")
        manifest = load_arm_job_manifest(
            resolved.project_paths, claude.escalation.primary_vlm_arm, ArmLimits.of(claude)
        )
        if (
            manifest.authorizing_decision != controller.arm_admission().authorizing_decision
            or not admit_primary_job(
                manifest, claude, mode=MARK_JOB_MODE, original_sha256=scope.original_prompt_sha256
            ).admitted
        ):
            raise ProviderSetupError("the Claude arm does not list this job")
        request = ClaudeStageRequest(
            CLAUDE_MARK_INVENTORY_ROLE,
            escalation_call_id(CLAUDE_MARK_CALL_PREFIX, scope.job_id, call.key),
            call.revision,
            call.system_text,
            call.user_text,
            call.schema,
            tuple(
                # The label is the id: two pictures of one call always differ in it.
                ClaudeImage(
                    item.label,
                    item.label.lower(),
                    item.media_type,
                    item.width,
                    item.height,
                    item.sha256,
                    item.data,
                )
                for item in call.images
            ),
        )
        if not call.active():
            raise SourceCountExpiredError
        try:
            completed = await controller.complete(
                request,
                _accept_any,
                job_id=scope.job_id,
                trigger=CLAUDE_PRIMARY_VLM_TRIGGER,
                deadline=call.handoff(),
                role_cap=self._cap,
                is_active=call.current,
            )
        except PlannerProviderError as error:
            seen.sent = error.request_sent
            raise
        seen.sent = True
        return completed.content, completed.sha256


class GeminiMarkJudge(_LaneJudge):
    async def _send(self, call: _Call, seen: ReplyCapture) -> tuple[str, str]:
        from image_correction.gemini_vlm_provider import gemini_provider_from_settings
        from image_correction.gemini_vlm_settings import GEMINI_MARK_INVENTORY_STAGE

        scope = self._scope
        block = self._resolved.settings.gemini_vlm
        if block is None:
            raise ProviderSetupError("the Gemini mark_inventory stage is not enabled")
        provider = gemini_provider_from_settings(
            self._resolved,
            stage=GEMINI_MARK_INVENTORY_STAGE,
            model_id=block.model,
            call_prefix=GEMINI_MARK_CALL_PREFIX,
        )
        refusal = provider.admission_refusal(
            allow_cloud=scope.allow_cloud,
            original_prompt_sha256=scope.original_prompt_sha256,
            mode=MARK_JOB_MODE,
        )
        if refusal is not None:
            raise ProviderSetupError(refusal)
        request = ProviderRequest(
            call_id=await provider.call_id(scope.job_id, call.key),
            prompt_revision=call.revision,
            system_text=call.system_text,
            user_text=call.user_text,
            schema=dict(call.schema),
            images=_wire_images(call),
        )
        if not call.active():
            raise SourceCountExpiredError
        reply = await provider.complete(
            request,
            _accept_any,
            job_id=scope.job_id,
            deadline=call.handoff(),
            role_cap=self._cap,
            seen=seen,
            is_active=call.current,
        )
        if reply.identity_verified is not True:
            # Billed, but a reply that does not prove the profile's model is no evidence.
            raise ProviderSetupError("the Gemini mark reply does not prove its model")
        return reply.content, reply.sha256


_LANES: Final[Mapping[str, type[_LaneJudge]]] = {
    PROVIDER_OPENAI: OpenAIMarkJudge,
    PROVIDER_CLAUDE: ClaudeMarkJudge,
    PROVIDER_GEMINI: GeminiMarkJudge,
}


def cloud_mark_judge(
    resolved: ResolvedRuntimeSettings, provider_id: str, scope: MarkJobScope
) -> CloudMarkJudge:
    """The lane the profile names. Inert: a ledger, a manifest or a key is opened by a call only."""

    lane = _LANES.get(provider_id)
    if lane is None:
        raise ValueError("mark_inventory has no such cloud lane")
    return lane(resolved, scope)


__all__ = [
    "CLAUDE_MARK_CALL_PREFIX",
    "GEMINI_MARK_CALL_PREFIX",
    "MarkInventoryCodec",
    "MarkJobScope",
    "cloud_mark_judge",
]
