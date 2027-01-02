"""The SAM English-concept call on a cloud provider (decision 555, part 1B).

``count_verification.sam.concept_provider_id`` names who converts the ENTITY text of a claim into
an English noun phrase for SAM: ``local`` (``count_verification.local_vlm``,
``count_source_counter``), ``claude`` (the arm role ``sam_concept``) or ``gemini`` (the stage
``sam_concept``). This module
is the cloud half. Its client has the exact ``request_validated`` shape ``english_concept``
calls, so the concept record, its refusals and the copy guard are unchanged; only the call moves.

Fail-closed invariant (an allowlist): a call is made only for a job bound with ``bind_job`` that
allows cloud use and that the pinned manifest lists (mode ``edit``), under the profile's per-job
limit, with no image, one counted provider call and no repair. A failed, refused, over-limit or
unverified call has no reply (``sam_concept_vlm_failed``); a reply that does not validate keeps
its owned raw response (``sam_concept_reply_invalid``). Nothing falls back to another provider.

A translation is not a verdict, so a qualify-only run needs no ``verification.attesting_providers``
entry; ``use: attest`` does (below). A count route that attests is bound to a qualification
report naming its translator. The route identity
names a cloud translator (provider, model, SDK revision and the settings that change the reply),
so ``scripts/count_verifier_qualification.py`` qualifies it with a client bound to the set's
qualification job (``count_qualification.bind_concept_client``). ``use: attest`` loads with a
cloud concept provider only when a passing report names exactly that translator and the
provider is listed in ``verification.attesting_providers`` (decision 564).
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from threading import Lock
from typing import TYPE_CHECKING, Any, Final, Protocol

from image_correction.call_limits import admits
from image_correction.count_source_counter import _handoff_deadline
from image_correction.generation_reference_verification import VerifierReply
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_tag import normalize_language_tag
from image_correction.openai_vlm_settings import SAM_CONCEPT_STAGE, CallAdmission, StageContract
from image_correction.qwen_client import (
    LocalImageAttachment,
    OwnedRawResponse,
    QwenClientError,
    QwenValidatedResult,
    parse_single_json_object,
)
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.sam_count_route import (
    CONCEPT_SCHEMA,
    SAM_CONCEPT_REVISION,
    concept_phrase,
    parse_concept_reply,
    render_concept_prompt,
)
from image_correction.vlm_prompts import RenderedVlmPrompt
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.openai_vlm_provider import OpenAIVlmProvider

# Protocol-bound: the stage name of the owned raw response and the Claude ledger call-id prefix.
CONCEPT_CALL_STAGE: Final = "sam_concept"
CLAUDE_SAM_CONCEPT_CALL_PREFIX: Final = "claude-sam-concept"
# Protocol-bound closed codes of a call that never reached (or never got) a reply.
CODE_NOT_BOUND: Final = "sam_concept_job_not_bound"
CODE_IMAGE_REFUSED: Final = "sam_concept_image_refused"
CODE_CALL_CAP: Final = "sam_concept_call_cap_reached"
CODE_REPLY_INVALID: Final = "sam_concept_reply_invalid"
CODE_PROVIDER_FAILED: Final = "sam_concept_provider_failed"
CODE_NOT_ADMITTED: Final = "sam_concept_job_not_admitted"
# Protocol-bound closed codes of the pre-call capacity check (decision 564).
CODE_CEILING_SHORT: Final = "sam_concept_ceiling_short"
CODE_WINDOW_SHORT: Final = "sam_concept_window_short"
CODE_LEDGER_UNREADABLE: Final = "sam_concept_ledger_unreadable"
# Safety-bound: the memory bound of the per-job call table (a job is a few bytes; the oldest
# job leaves a full table, and a job that many starts old has ended).
MAX_TRACKED_JOBS: Final = 4096
# Protocol-bound: the one key a run-wide ceiling counter books every call under.
RUN_CEILING_KEY: Final = "run"


class ConceptVerifier(Protocol):
    """The metered text call of a cloud provider (``ClaudeReferenceVerifier`` with the
    ``sam_concept`` role, or ``GeminiGenerationVerifier`` on the ``sam_concept`` stage)."""

    model_id: str

    def admission_refusal(
        self, *, allow_cloud: bool, original_prompt_sha256: str
    ) -> str | None: ...

    def booked_calls(self, job_prefix: str) -> int: ...

    def window_remaining(self) -> int | None: ...

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply: ...


class JobCallCounter:
    """Concept calls booked per job across the clients of one factory (thread-safe).

    The provider ledger enforces the window's own limits; this counter enforces the profile's
    ``concept_max_calls_per_job`` for every provider the same way, before the call is sent. A
    call is booked when it is attempted, so a failed call still counts."""

    def __init__(self, limit: int | None, *, tracked_jobs: int = MAX_TRACKED_JOBS) -> None:
        if type(tracked_jobs) is not int or tracked_jobs < 1:
            raise ValueError("the counter tracks at least one job")
        self._limit = limit
        self._tracked_jobs = tracked_jobs
        self._lock = Lock()
        # Least recently used first. The oldest job leaves when more than ``tracked_jobs`` are
        # held: the table stays bounded over a service lifetime (a job that old has long ended).
        self._spent: OrderedDict[str, int] = OrderedDict()

    def reserve(self, job_id: str) -> bool:
        with self._lock:
            spent = self._spent.get(job_id, 0)
            if not admits(spent + 1, self._limit):
                return False
            self._spent[job_id] = spent + 1
            self._spent.move_to_end(job_id)
            while len(self._spent) > self._tracked_jobs:
                self._spent.popitem(last=False)
            return True

    def spent(self, job_id: str) -> int:
        with self._lock:
            return self._spent.get(job_id, 0)

    def raise_to(self, job_id: str, spent: int) -> None:
        """Count at least ``spent`` calls for ``job_id`` (calls the ledger already booked)."""

        with self._lock:
            self._spent[job_id] = max(self._spent.get(job_id, 0), spent)
            self._spent.move_to_end(job_id)
            while len(self._spent) > self._tracked_jobs:
                self._spent.popitem(last=False)

    def holds(self, job_id: str, calls: int) -> bool:
        """Whether ``calls`` more calls still fit the limit (nothing is reserved)."""

        with self._lock:
            return admits(self._spent.get(job_id, 0) + calls, self._limit)


@dataclass(frozen=True, slots=True)
class _Job:
    job_id: str
    allow_cloud: bool
    original_prompt_sha256: str
    deadline_monotonic: float | None


class CloudConceptClient:
    """A cloud provider behind ``ConceptClient.request_validated`` for one read of one job."""

    def __init__(
        self,
        *,
        provider_id: str,
        verifier: ConceptVerifier,
        counter: JobCallCounter,
        ceiling: JobCallCounter | None = None,
    ) -> None:
        if provider_id not in {PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI}:
            raise ValueError("unsupported cloud concept provider")
        self.provider_id = provider_id
        self._verifier = verifier
        self._counter = counter
        # An operator's ceiling over every job of one run (a qualification run), or ``None``.
        self._ceiling = ceiling
        self._job: _Job | None = None

    def admission_refusal(self) -> str | None:
        """The closed code that refuses the bound job before any call, else ``None`` (no call)."""

        job = self._job
        if job is None:
            return CODE_NOT_BOUND
        return self._verifier.admission_refusal(
            allow_cloud=job.allow_cloud, original_prompt_sha256=job.original_prompt_sha256
        )

    def booked_calls(self, job_family: str) -> int:
        """Read-only: the calls the ledger window holds under jobs starting ``job_family``."""

        return self._verifier.booked_calls(job_family)

    def capacity_refusal(self, calls: int, *, job_family: str) -> str | None:
        """The closed code that refuses ``calls`` more calls before any is made, else ``None``.

        Read-only. The run ceiling (when the factory has one) is counted from the ledger: the
        calls this job family (``job_family`` is the shared prefix of a set's qualification
        jobs, the smoke and the run) already booked in the window count against it, so the two
        invocations share it. The window must also still hold ``calls``. An unreadable ledger
        refuses (fail closed)."""

        try:
            prior = self._verifier.booked_calls(job_family)
            room = self._verifier.window_remaining()
        except Exception:
            return CODE_LEDGER_UNREADABLE
        if self._ceiling is not None:
            self._ceiling.raise_to(RUN_CEILING_KEY, prior)
            if not self._ceiling.holds(RUN_CEILING_KEY, calls):
                return CODE_CEILING_SHORT
        if room is not None and room < calls:
            return CODE_WINDOW_SHORT
        return None

    def bind_job(
        self,
        *,
        job_id: str,
        allow_cloud: bool,
        original_prompt_sha256: str | None,
        deadline_monotonic: float | None = None,
    ) -> None:
        """Name the job whose calls this client books (a later call needs it admitted)."""

        self._job = (
            _Job(job_id, allow_cloud, original_prompt_sha256, deadline_monotonic)
            if type(original_prompt_sha256) is str and original_prompt_sha256 and job_id
            else None
        )

    def request_validated(
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], Any],
        expected_schema: Mapping[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> QwenValidatedResult[Any]:
        """One counted provider call over the ENTITY text; no repair, no retry."""

        job = self._job
        if job is None:
            raise _error(CODE_NOT_BOUND)
        if images:
            # Safety-bound: only the ENTITY text leaves the machine, never an image.
            raise _error(CODE_IMAGE_REFUSED)
        if expected_schema is None or timeout_seconds is None:
            raise _error(CODE_NOT_BOUND)
        if self.admission_refusal() is not None:
            raise _error(CODE_NOT_ADMITTED)
        if not self._counter.reserve(job.job_id):
            raise _error(CODE_CALL_CAP)
        if self._ceiling is not None and not self._ceiling.reserve(RUN_CEILING_KEY):
            raise _error(CODE_CALL_CAP)
        try:
            verifier = self._verifier
            invoke: Callable[..., VerifierReply] = verifier
            if self.provider_id == PROVIDER_OPENAI:
                if not isinstance(verifier, OpenAISamConceptVerifier):
                    raise ValueError("OpenAI concept verifier identity differs")
                invoke = partial(
                    verifier,
                    original_prompt_sha256=job.original_prompt_sha256,
                    allow_cloud=job.allow_cloud,
                    deadline_monotonic=job.deadline_monotonic,
                )
            elif self.provider_id == PROVIDER_CLAUDE:
                from image_correction.claude_reference_verifier import ClaudeReferenceVerifier

                if isinstance(verifier, ClaudeReferenceVerifier):
                    invoke = partial(
                        verifier,
                        original_prompt_sha256=job.original_prompt_sha256,
                        allow_cloud=job.allow_cloud,
                    )
            reply = invoke(
                system_text=prompt.system_text,
                user_text=prompt.user_text,
                images=(),
                owner_run_id=job.job_id,
                response_schema=expected_schema,
                timeout_seconds=timeout_seconds,
            )
        except Exception:  # Any provider fault, a ReferenceVerifierError included, fails the call.
            raise _error(CODE_PROVIDER_FAILED) from None
        try:
            encoded = reply.content.encode("utf-8")
        except UnicodeEncodeError:
            raise _error(CODE_PROVIDER_FAILED) from None
        if hashlib.sha256(encoded).hexdigest() != reply.sha256:
            raise _error(CODE_PROVIDER_FAILED)
        raw = OwnedRawResponse(
            owner_run_id=owner_run_id,
            stage=CONCEPT_CALL_STAGE,
            content=reply.content,
            sha256=reply.sha256,
            utf8_bytes=len(encoded),
            response_id=None,
            model=self._verifier.model_id,
            finish_reason="stop",
            model_identity=self._verifier.model_id,
            provider_id=self.provider_id,
            request_sha256=(
                reply.request_sha256
                if isinstance(reply, _OpenAISamReply)
                else _request_sha256(self.provider_id, self._verifier.model_id, prompt)
            ),
            call_id_sha256=hashlib.sha256((reply.call_id or "").encode("utf-8")).hexdigest(),
            prompt_revision=SAM_CONCEPT_REVISION,
            identity_verified=True,
        )
        try:
            payload = loads_bounded(reply.content, max_depth=MAX_STORED_JSON_DEPTH)
            if not isinstance(payload, dict):
                raise ValueError("the concept reply is not a JSON object")
            value = validator(payload)
        except Exception:
            raise _error(CODE_REPLY_INVALID, raw=(raw,)) from None
        return QwenValidatedResult(value, (raw,), False)


def _error(code: str, *, raw: Sequence[OwnedRawResponse] = ()) -> QwenClientError:
    return QwenClientError(code, "The cloud concept call failed.", raw_responses=raw)


def _request_sha256(provider_id: str, model_id: str, prompt: RenderedVlmPrompt) -> str:
    return hashlib.sha256(
        "\x00".join(
            (provider_id, model_id, SAM_CONCEPT_REVISION, prompt.system_text, prompt.user_text)
        ).encode("utf-8")
    ).hexdigest()


def cloud_translator_identity(resolved: ResolvedRuntimeSettings) -> dict[str, Any]:
    """The translator identity of a cloud concept provider (provider and configured model).

    One source with the route identity (``count_qualification.cloud_translator_identity``), so a
    qualification report that names it and a reading that carries its digest agree."""

    from image_correction.count_qualification import (
        CountQualificationError,
    )
    from image_correction.count_qualification import (
        cloud_translator_identity as route_translator_identity,
    )

    _sam_block(resolved)
    try:
        return route_translator_identity(resolved.settings)
    except CountQualificationError as error:
        raise ValueError(str(error)) from None


def _sam_block(resolved: ResolvedRuntimeSettings) -> Any:
    block = resolved.settings.count_verification
    sam = None if block is None else block.sam
    if sam is None or sam.concept_provider_id is None:
        raise ValueError("count_verification.sam with concept_provider_id is required")
    return sam


def cloud_concept_client_factory(
    resolved: ResolvedRuntimeSettings,
    *,
    claude_client_factory: Any = None,
    gemini_client_factory: Any = None,
    secret_loader: Any = None,
    call_ceiling: int | None = None,
) -> Callable[[], Any]:
    """A factory of one fresh, unbound cloud concept client per read, over one shared counter.

    Composition is inert (no credential read, nothing sent). The returned callable is a context
    manager factory, the shape ``SamCountRouteReader`` takes; the entered client still needs
    ``bind_job``. A profile that does not enable the provider's window or role is refused.
    ``call_ceiling`` (a qualification run's ``--max-concept-calls``) additionally caps the calls
    of every client the factory yields together; it is an operator value, never a default."""

    if call_ceiling is not None and (type(call_ceiling) is not int or call_ceiling < 1):
        raise ValueError("the concept call ceiling is a positive integer")

    sam = _sam_block(resolved)
    provider = sam.concept_provider_id
    cap = sam.concept_max_calls_per_job
    verifier: ConceptVerifier
    if provider == PROVIDER_OPENAI:
        from image_correction.openai_audit_enhancement import role_provider

        limits = sam.openai_concept
        if limits is None:
            raise ValueError("count_verification.sam.openai_concept is required")
        cap = limits.max_calls_per_job
        verifier = OpenAISamConceptVerifier(
            role_provider(resolved, SAM_CONCEPT_STAGE, "edit"),
            max_calls_per_job=limits.max_calls_per_job,
            timeout_seconds=float(limits.timeout_seconds),
        )
    elif provider == PROVIDER_GEMINI:
        from image_correction.gemini_generation_verifiers import (
            gemini_generation_verifier_from_settings,
        )
        from image_correction.gemini_vlm_settings import GEMINI_SAM_CONCEPT_STAGE

        verifier = gemini_generation_verifier_from_settings(
            resolved,
            stage=GEMINI_SAM_CONCEPT_STAGE,
            client_factory=gemini_client_factory,
            secret_loader=secret_loader,
            role_cap=cap,
        )
    elif provider == PROVIDER_CLAUDE:
        from image_correction.claude_call_ledger import ClaudeCallLedger
        from image_correction.claude_reference_verifier import (
            claude_reference_verifier_from_settings,
        )
        from image_correction.claude_settings import CLAUDE_SAM_CONCEPT_ROLE

        claude = resolved.settings.claude
        if claude is None:
            raise ValueError("a claude sam concept provider needs the claude block")
        verifier = claude_reference_verifier_from_settings(
            resolved,
            ledger=ClaudeCallLedger(resolved.project_paths, claude.ledger),
            client_factory=claude_client_factory,
            secret_loader=secret_loader,
            role=CLAUDE_SAM_CONCEPT_ROLE,
            call_prefix=CLAUDE_SAM_CONCEPT_CALL_PREFIX,
            job_mode="edit",
            prompt_revision=SAM_CONCEPT_REVISION,
        )
    else:
        raise ValueError("the sam concept provider is not a cloud provider")
    counter = JobCallCounter(cap)
    ceiling = None if call_ceiling is None else JobCallCounter(call_ceiling)

    @contextmanager
    def owned() -> Iterator[CloudConceptClient]:
        yield CloudConceptClient(
            provider_id=provider, verifier=verifier, counter=counter, ceiling=ceiling
        )

    return owned


def _validate_reply(value: Mapping[str, Any]) -> None:
    phrase = parse_concept_reply(value)
    if phrase is not None and concept_phrase(phrase) is None:
        raise ValueError("invalid English SAM concept")


class SamConceptCodec:
    @property
    def schemas(self) -> tuple[dict[str, Any], ...]:
        return (dict(CONCEPT_SCHEMA),)

    def __call__(self, request: ProviderRequest, admission: CallAdmission) -> StageContract:
        value = parse_single_json_object(request.user_text, len(request.user_text.encode()))
        entity, tags = value.get("entity"), value.get("languages")
        if (
            type(entity) is not str
            or not entity.strip()
            or type(tags) is not list
            or any(type(tag) is not str or normalize_language_tag(tag) != tag for tag in tags)
        ):
            raise ValueError("invalid OpenAI SAM concept input")
        prompt, schema = render_concept_prompt(entity, frozenset(tags))
        if (
            admission.role != SAM_CONCEPT_STAGE
            or request.prompt_revision != SAM_CONCEPT_REVISION
            or request.system_text != prompt.system_text
            or request.user_text != prompt.user_text
            or request.schema != schema
            or request.images
        ):
            raise ValueError("OpenAI SAM concept input differs from its codec")
        return StageContract(SAM_CONCEPT_REVISION, prompt.system_text, schema, (), _validate_reply)


@dataclass(frozen=True)
class _OpenAISamReply(VerifierReply):
    request_sha256: str = ""


class OpenAISamConceptVerifier:
    def __init__(
        self, provider: OpenAIVlmProvider, *, max_calls_per_job: int, timeout_seconds: float
    ) -> None:
        self._provider = provider
        self._cap = max_calls_per_job
        self._timeout = timeout_seconds
        self.model_id = provider.model_id

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        return self._provider.admission_refusal(
            allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
        )

    def booked_calls(self, job_prefix: str) -> int:
        return self._provider.booked_calls(job_prefix)

    def window_remaining(self) -> int:
        return self._provider.window_remaining()

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
        original_prompt_sha256: str = "",
        allow_cloud: bool = False,
        deadline_monotonic: float | None = None,
    ) -> VerifierReply:
        if images or not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ProviderSetupError("OpenAI SAM concept needs a bounded text-only request")
        timeout = min(timeout_seconds, self._timeout)
        if deadline_monotonic is not None and not math.isfinite(deadline_monotonic):
            raise ProviderSetupError("OpenAI SAM concept needs a finite job deadline")

        def active() -> bool:
            return deadline_monotonic is None or time.monotonic() < deadline_monotonic

        async def complete() -> VerifierReply:
            provider = self._provider
            refusal = self.admission_refusal(
                allow_cloud=allow_cloud, original_prompt_sha256=original_prompt_sha256
            )
            if refusal is not None:
                raise ProviderSetupError(refusal)
            identity = provider.bind_transfers(job_id=owner_run_id, produced={})
            keyword = hashlib.sha256(user_text.encode()).hexdigest()
            request = ProviderRequest(
                call_id=await provider.call_id(owner_run_id, keyword),
                prompt_revision=SAM_CONCEPT_REVISION,
                system_text=system_text,
                user_text=user_text,
                schema=response_schema,
                identity=identity,
            )
            deadline = (
                asyncio.get_running_loop().time() + timeout
                if deadline_monotonic is None
                else _handoff_deadline(deadline_monotonic, None, time.monotonic)
            )
            reply = await provider.complete(
                request,
                _validate_reply,
                job_id=owner_run_id,
                deadline=deadline,
                role_cap=self._cap,
                seen=ReplyCapture(),
                send_once=True,
                is_active=active,
                dispatch_is_active=active,
                handoff_timeout_seconds=timeout,
            )
            if (
                not active()
                or asyncio.get_running_loop().time() >= deadline
                or reply.identity_verified is not True
                or not reply.ledger_call_id
                or not reply.request_sha256
            ):
                raise ProviderSetupError("OpenAI SAM concept reply has no current binding")
            return _OpenAISamReply(
                reply.content,
                reply.sha256,
                self.model_id,
                call_id=reply.ledger_call_id,
                request_sha256=reply.request_sha256,
            )

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(complete())
        raise ProviderSetupError("OpenAI SAM concept requires a worker thread")


__all__ = [
    "CLAUDE_SAM_CONCEPT_CALL_PREFIX",
    "CODE_CALL_CAP",
    "CONCEPT_CALL_STAGE",
    "CloudConceptClient",
    "ConceptVerifier",
    "JobCallCounter",
    "cloud_concept_client_factory",
    "cloud_translator_identity",
]
