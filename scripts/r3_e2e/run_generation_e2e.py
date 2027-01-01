"""R3-E2E generation driver: run a configured prompt list through the real generation service.

The driver has two modes. In-process mode (the default) starts the generation pipeline service
in this process from a validated runtime profile (``--config``). HTTP mode (``--service-client``
names a validated client configuration under ``configs/``) drives a running ``correction-serve``
through its generation-jobs routes and loads no model stack; a profile that asks for
``correction.mode: after_generation`` is refused in-process (``correction_requires_http_mode``),
because only the service process hosts the correction application, and HTTP mode never falls back
to in-process. For each case of a plan file (``--plan``) the driver submits once and in order,
waits for the job to reach a terminal state under bounded deadlines, and writes one evidence
folder per case under ``runs/``. It is the evaluation harness for the final 8 GB batch.

An edit plan (``r3-e2e-edit-plan/1``, decision 305) runs the same loop over the correction
flow: each case is an edit prompt on a source image (a project path checked against its
digest), submitted once to this host's correction service, started in this process through its
own app lifespan (``image_correction.edit_e2e_service``). It needs a correction profile with
automatic review, never permits a cloud edit, and writes the same evidence files, so
``method_comparison`` compares edit runs exactly as generation runs.

Rules the driver keeps:

* This script never repeats a submission: each case gets one idempotency key and one submit
  call. In HTTP mode the client may re-send that same call, with the same key, after a transport
  error or a 429/502/503/504 (the service deduplicates by key, so no paid call repeats).
* A step whose outcome cannot be proven stops the run: an unknown submit outcome (timeout,
  transport error, 5xx, an unparseable reply), a job that will not answer or cancel, a record
  the service omitted or that cannot be read (the paid-call count is then unknowable). Only a
  refusal the service proved (a 4xx with its own error code) lets the next case start.
* The hosted-image budget counts successful Gemini image calls across the whole run (failed
  calls are not counted). A case that may call the cloud is skipped when the remaining budget
  cannot cover its worst case (``n`` images), and the run stops if a job overspends.
* The pipeline's verdict (``completed``, ``completed_unverified``, ...) is recorded as it is.
  Whether an image is good enough is judged by the user on the registered R3-E2E criteria; no
  file written here says that a result is quality-accepted.
* The service, its managed model servers and the requirement runtime are closed on every
  exit path (success, refusal, deadline, interrupt).

Exit codes: 0 every case ended ``completed``; 1 the run finished but some case did not end
``completed`` or was skipped; 2 a refused or failed setup (a JSON line names the reason);
3 an unexpected runtime error (one JSON line ``{"status": "error", "error_class": ...}``; a
run folder that already exists keeps a ``run-summary.json`` marked ``incomplete``). Exit 1 is
never an error: it is a finished run whose cases the user reads.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Final, Protocol, TypedDict, runtime_checkable

from pydantic import TypeAdapter, ValidationError

from image_correction.config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from image_correction.contracts import CorrectionPolicy, RegistryId
from image_correction.deliverable_label import NO_VERDICT_JOB_STATES
from image_correction.e2e_job_evidence import (
    CASE_ID as _CASE_ID,
)
from image_correction.e2e_job_evidence import (
    DEADLINE_CANCELLED,
    DEADLINE_NOT_TERMINAL,
    EVIDENCE_INCOMPLETE,
    JOB_DEADLINE_SCOPE,
    RUN_DEADLINE_SCOPE,
    edit_record,
    edit_request_id,
    prompt_sha256,
)
from image_correction.e2e_job_evidence import (
    EDIT_CASE_KEYS as _EDIT_CASE_KEYS,
)
from image_correction.e2e_job_evidence import (
    EDIT_PLAN_SCHEMA as EDIT_PLAN_SCHEMA,
)
from image_correction.e2e_job_evidence import (
    GENERATION_CASE_KEYS as _CASE_KEYS,
)
from image_correction.e2e_job_evidence import (
    IMAGE_CASE_KEYS as _IMAGE_CASE_KEYS,
)
from image_correction.e2e_job_evidence import (
    INPUT_IMAGE_KEYS as _INPUT_IMAGE_KEYS,
)
from image_correction.e2e_job_evidence import (
    PLAN_SCHEMA as PLAN_SCHEMA,
)
from image_correction.e2e_job_evidence import (
    REFERENCE_KEYS as _REFERENCE_KEYS,
)
from image_correction.e2e_job_evidence import (
    RESTORE_CASE_KEY as _RESTORE_KEY,
)
from image_correction.e2e_job_evidence import (
    RUN_ID as _RUN_ID,
)
from image_correction.edit_e2e_service import (
    EditJob,
    EditOutputs,
    EditRefusedError,
    EditRequestSettings,
    EditServiceError,
    EditSubmission,
)
from image_correction.edit_source_approval import (
    MAX_APPROVAL_BYTES,
    ZERO_SHA256,
    SourceApprovalError,
    parse_source_approval,
    verify_plan_sources,
)
from image_correction.generation_http_client import (
    GenerationHttpClientError,
    GenerationHttpClientSettings,
    GenerationRefusedError,
    HttpGenerationService,
    RemoteGenerationJob,
    load_generation_http_client_settings,
    loopback_endpoint,
)
from image_correction.generation_jobs import GenerationJob
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    RequestImage,
    StageFailureError,
)
from image_correction.generation_references import reference_drop_codes, reference_trim_problem
from image_correction.generation_registry import ASPECT_RATIO_PATTERN, SIZE_PATTERN
from image_correction.gpu_preflight import RunBinding, add_preflight_argument, enforce_preflight
from image_correction.image_generation import SEED_LIMIT
from image_correction.method_comparison import method_labels
from image_correction.outbound_tls import OutboundTlsError
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.planner_attribution import summarize_attributions
from image_correction.provider_windows import edit_cloud_refusal
from image_correction.sqlite_driver import SqliteDriver
from image_correction.vlm_arm import (
    ARM_UNLABELLED,
    VlmArm,
    row_arm_label,
    vlm_arm_from_settings,
)
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

# Single local operator, as in ``generation-run``: the job store scopes by actor.
ACTOR_ID: Final = "r3-e2e-driver"
# Protocol-bound parser limits: a plan, a prompt or a case count outside these is not a plan.
MAX_PLAN_BYTES: Final = 1_048_576
MAX_PROMPT_CHARACTERS: Final = 65_536
# Protocol-bound: the job store's identifier limit (``generation_jobs._IDENTIFIER``).
MAX_IDEMPOTENCY_KEY_CHARACTERS: Final = 128
# Protocol-bound marker (decision 483 batch C): a job set the user has not approved carries it in
# its file name and at the start of ``registered_set``; no plan reader accepts such a set.
UNFROZEN_PROPOSAL_MARKER: Final = "proposal-unfrozen"
_PLAN_KEYS: Final = frozenset(
    {
        "schema",
        "registered_set",
        "output_root",
        "job_deadline_seconds",
        "run_deadline_seconds",
        "cancel_grace_seconds",
        "poll_interval_seconds",
        "inter_job_cooldown_seconds",
        "gemini_success_budget",
        "cases",
    }
)
# Protocol-bound: the request grammar; the generator's profile table and bounds decide at
# submit whether a value is served.
_ASPECT_RATIO: Final = re.compile(ASPECT_RATIO_PATTERN, re.ASCII)
_SIZE: Final = re.compile(SIZE_PATTERN, re.ASCII)
# An edit plan has no hosted-image budget (it never permits a cloud edit) and states the
# request fields every case sends.
_EDIT_PLAN_KEYS: Final = (_PLAN_KEYS - {"gemini_success_budget"}) | {
    "provider_profile_id",
    "policy",
}
# Every request permission of ``CorrectionPolicy``, stated in full (so none falls back to a
# deployment default); its three safety invariants are always false and never plan input. The
# restore choice (``_RESTORE_KEY``) may be left out: the route's profile then decides it.
_EDIT_POLICY_KEYS: Final = frozenset(
    {
        "allow_cloud",
        "allow_pose_change",
        "allow_layout_change",
        "allow_global_edit",
        "placement_approval",
        "preservation_mode",
        "require_same_size",
        "max_edit_rounds",
        "max_reference_images",
        "max_extra_vlm_calls",
    }
)
# Protocol-bound: ``CorrectionJobSubmissionEnvelope.source_byte_count`` and the contract's
# ``output_dir`` length bound a source image and its path.
MAX_SOURCE_BYTES: Final = 134_217_728
MAX_SOURCE_PATH_CHARACTERS: Final = 4_096
_SHA256: Final = re.compile(r"^[0-9a-f]{64}$")
_REGISTRY_ID: Final = TypeAdapter(RegistryId)
_MEDIA_EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_TIMING_FIELDS: Final = (
    "vlm_load_seconds",
    "gpu_lease_wait_seconds",
    "rewrite_call_seconds",
    "local_total_seconds",
)


class E2EError(RuntimeError):
    """A setup or input refusal of the driver, with a fixed ``code``."""

    def __init__(self, code: str, *, reason: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        # The closed cause behind a generic code (for example a cloud-permission rung); never text.
        self.reason = reason


@dataclass(frozen=True, slots=True)
class CaseSpec:
    case_id: str
    prompt: str
    n: int | None
    generator_id: str | None
    seed: int | None
    allow_cloud: bool | None
    # At most one; both null take the generator's profile default geometry.
    aspect_ratio: str | None
    size: str | None
    # An edit through the generation pipeline: the image to edit and the user references, in the
    # order they are sent. ``None``: a text-to-image case.
    input_image: CaseImage | None = None
    user_references: tuple[CaseImage, ...] = ()
    # The user's restore choice for the edit; ``None``: the correction route's profile decides.
    keep_unchanged: bool | None = None

    @property
    def may_generate_in_cloud(self) -> bool:
        """Whether the case may call a hosted image generator: an input image is itself the one
        candidate, so such a case calls no generator whatever ``allow_cloud`` says."""

        return self.allow_cloud is True and self.input_image is None


@dataclass(frozen=True, slots=True)
class CaseImage:
    """One request image of a case: a project path, the digest of its bytes and what is declared."""

    path: str
    sha256: str
    media_type: str
    label: str | None = None
    allow_cloud_comparison: bool = False


@dataclass(frozen=True, slots=True)
class EditCaseSpec:
    """One edit case: the prompt edits the source image (a project path and its digest)."""

    case_id: str
    prompt: str
    source_image: str
    source_sha256: str
    # The generation fields the run loop reads: an edit case never calls a hosted generator.
    n: ClassVar[None] = None
    may_generate_in_cloud: ClassVar[bool] = False


@dataclass(frozen=True, slots=True)
class RunPlan:
    registered_set: str
    output_root: str
    job_deadline_seconds: float
    run_deadline_seconds: float
    cancel_grace_seconds: float
    poll_interval_seconds: float
    inter_job_cooldown_seconds: float
    gemini_success_budget: int
    cases: tuple[CaseSpec | EditCaseSpec, ...]
    # Set exactly for an edit plan (whose cases are all ``EditCaseSpec``).
    edit: EditRequestSettings | None = None


# The in-process store row, or the job as the HTTP service reports it (no actor id).
type AnyJob = GenerationJob | RemoteGenerationJob


class _JobLike(Protocol):
    @property
    def job_id(self) -> str: ...

    @property
    def terminal(self) -> bool: ...


class _Poller[J: _JobLike](Protocol):
    """The polling slice both service kinds share."""

    async def get(self, actor_id: str, job_id: str) -> J: ...

    async def cancel(self, actor_id: str, job_id: str) -> J: ...


class GenerationServiceLike(Protocol):
    """The slice of ``GenerationPipelineService`` the driver calls (doubles implement it)."""

    async def submit(
        self,
        *,
        actor_id: str,
        idempotency_key: str,
        submission: GenerationSubmission,
        images: Sequence[bytes] = (),
    ) -> tuple[AnyJob, bool]: ...

    async def get(self, actor_id: str, job_id: str) -> AnyJob: ...

    async def cancel(self, actor_id: str, job_id: str) -> AnyJob: ...

    async def candidate_bytes(
        self, actor_id: str, job_id: str, index: int
    ) -> tuple[bytes, str]: ...


@runtime_checkable
class DeliverableService(GenerationServiceLike, Protocol):
    """A service that also serves the job's deliverable (the corrected image when the
    correction is the pass): the HTTP adapter. HTTP mode downloads and digest-checks it."""

    async def deliverable_bytes(self, actor_id: str, job_id: str) -> tuple[bytes, str]: ...


@runtime_checkable
class EditServiceLike(Protocol):
    """The slice of ``CorrectionEditService`` an edit plan calls (doubles implement it)."""

    async def submit_edit(self, *, actor_id: str, submission: EditSubmission) -> EditJob: ...

    async def get(self, actor_id: str, job_id: str) -> EditJob: ...

    async def cancel(self, actor_id: str, job_id: str) -> EditJob: ...

    async def outputs(
        self, actor_id: str, job_id: str, *, diagnostics: bool = False
    ) -> EditOutputs: ...


class CallCounter(Protocol):
    """Read-only Claude call counts: the whole ledger and one job's escalation calls."""

    def snapshot(self) -> Mapping[str, int]: ...

    def job(self, job_id: str) -> Mapping[str, int]: ...


class CallCountUnmeasuredError(Exception):
    """A paid-call count that cannot be read: evidence says ``unmeasured`` and why, never 0."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class GeminiJobCounter(Protocol):
    """Read-only Gemini call counts of one job, keyed ``<stage>.<state>`` (ledger rows)."""

    def job(self, job_id: str) -> Mapping[str, int]: ...


Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]
Now = Callable[[], datetime]


# --- plan ------------------------------------------------------------------------------


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise E2EError("plan_duplicate_key")
        result[key] = value
    return result


def _reject_constant(_name: str) -> Any:
    raise E2EError("plan_not_json")


def _number(value: object, code: str, *, low: float, allow_low: bool) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise E2EError(code)
    try:
        number = float(value)
    except OverflowError as error:
        raise E2EError(code) from error
    if not math.isfinite(number) or number < low or (number == low and not allow_low):
        raise E2EError(code)
    return number


def _integer(value: object, code: str, *, low: int, high: int | None = None) -> int:
    if type(value) is not int or value < low or (high is not None and value > high):
        raise E2EError(code)
    return value


def _optional_text(value: object, code: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise E2EError(code)
    return value


def _case_text(raw: Mapping[str, Any]) -> tuple[str, str]:
    case_id = raw["case_id"]
    if not isinstance(case_id, str) or _CASE_ID.fullmatch(case_id) is None:
        raise E2EError("plan_case_id_invalid")
    prompt = raw["prompt"]
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARACTERS:
        raise E2EError("plan_prompt_invalid")
    return case_id, prompt


def _parse_image(raw: object, keys: frozenset[str]) -> CaseImage:
    if not isinstance(raw, dict) or set(raw) != keys:
        raise E2EError("plan_request_image_invalid")
    path, digest, media_type = raw["path"], raw["sha256"], raw["media_type"]
    label, comparison = raw.get("label"), raw.get("allow_cloud_comparison", False)
    # The pipeline checks the label's length and text; only its type is a matter of the plan.
    if (
        not isinstance(path, str)
        or not path.strip()
        or len(path) > MAX_SOURCE_PATH_CHARACTERS
        or not isinstance(digest, str)
        or _SHA256.fullmatch(digest) is None
        or not isinstance(media_type, str)
        or media_type not in _MEDIA_EXTENSIONS
        or not (label is None or isinstance(label, str))
        or type(comparison) is not bool
    ):
        raise E2EError("plan_request_image_invalid")
    return CaseImage(path, digest, media_type, label, comparison)


def _parse_case(raw: object) -> CaseSpec:
    image_keys = _CASE_KEYS | _IMAGE_CASE_KEYS
    if not isinstance(raw, dict) or set(raw) not in (
        _CASE_KEYS,
        image_keys,
        image_keys | {_RESTORE_KEY},
    ):
        raise E2EError("plan_case_keys_invalid")
    if _RESTORE_KEY in raw and type(raw[_RESTORE_KEY]) is not bool:
        raise E2EError("plan_keep_unchanged_invalid")
    input_image: CaseImage | None = None
    references: tuple[CaseImage, ...] = ()
    if "input_image" in raw:
        input_image = _parse_image(raw["input_image"], _INPUT_IMAGE_KEYS)
        if not isinstance(raw["user_references"], list):
            raise E2EError("plan_request_image_invalid")
        references = tuple(_parse_image(item, _REFERENCE_KEYS) for item in raw["user_references"])
    case_id, prompt = _case_text(raw)
    n = raw["n"]
    count = None if n is None else _integer(n, "plan_n_invalid", low=1)
    seed = raw["seed"]
    seed_value = (
        None if seed is None else _integer(seed, "plan_seed_invalid", low=0, high=SEED_LIMIT)
    )
    allow_cloud = raw["allow_cloud"]
    # null takes the profile's default cloud permission (decision 296d); the Gemini budget
    # guard below treats only an explicit true as a cloud-generator case.
    if allow_cloud is not None and type(allow_cloud) is not bool:
        raise E2EError("plan_allow_cloud_invalid")
    if allow_cloud and count is None:
        # The budget guard needs the worst case, so a cloud-capable case names its n.
        raise E2EError("plan_cloud_case_needs_n")
    aspect_ratio, size = raw["aspect_ratio"], raw["size"]
    if aspect_ratio is not None and (
        type(aspect_ratio) is not str or _ASPECT_RATIO.fullmatch(aspect_ratio) is None
    ):
        raise E2EError("plan_aspect_ratio_invalid")
    if size is not None and (type(size) is not str or _SIZE.fullmatch(size) is None):
        raise E2EError("plan_size_invalid")
    if aspect_ratio is not None and size is not None:
        raise E2EError("plan_geometry_conflict")
    return CaseSpec(
        case_id=case_id,
        prompt=prompt,
        n=count,
        generator_id=_optional_text(raw["generator_id"], "plan_generator_id_invalid"),
        seed=seed_value,
        allow_cloud=allow_cloud,
        aspect_ratio=aspect_ratio,
        size=size,
        input_image=input_image,
        user_references=references,
        keep_unchanged=raw.get(_RESTORE_KEY),
    )


def _parse_edit_case(raw: object) -> EditCaseSpec:
    if not isinstance(raw, dict) or set(raw) != _EDIT_CASE_KEYS:
        raise E2EError("plan_case_keys_invalid")
    case_id, prompt = _case_text(raw)
    source = raw["source_image"]
    if (
        not isinstance(source, str)
        or not source.strip()
        or len(source) > MAX_SOURCE_PATH_CHARACTERS
    ):
        raise E2EError("plan_source_image_invalid")
    digest = raw["source_sha256"]
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise E2EError("plan_source_sha256_invalid")
    return EditCaseSpec(case_id=case_id, prompt=prompt, source_image=source, source_sha256=digest)


def _parse_edit_settings(raw: Mapping[str, Any]) -> EditRequestSettings:
    profile = raw["provider_profile_id"]
    try:
        if not isinstance(profile, str):
            raise ValueError("provider profile id is not text")
        _REGISTRY_ID.validate_python(profile)
    except ValueError:
        raise E2EError("plan_provider_profile_invalid") from None
    policy_raw = raw["policy"]
    if not isinstance(policy_raw, dict) or set(policy_raw) - {_RESTORE_KEY} != _EDIT_POLICY_KEYS:
        raise E2EError("plan_policy_keys_invalid")
    try:
        policy = CorrectionPolicy.model_validate(policy_raw)
    except ValidationError:
        raise E2EError("plan_policy_invalid") from None
    # Form only: a plan reader holds no profile. ``allow_cloud`` is authorized against the loaded
    # profile by ``require_edit_cloud_permission`` before any service starts.
    return EditRequestSettings(provider_profile_id=profile, policy=policy)


def _plan_names(raw: Mapping[str, Any]) -> tuple[str, str]:
    registered_set = raw["registered_set"]
    output_root = raw["output_root"]
    if not isinstance(registered_set, str) or not registered_set.strip():
        raise E2EError("plan_registered_set_invalid")
    if not isinstance(output_root, str) or not output_root.strip():
        raise E2EError("plan_output_root_invalid")
    if registered_set.strip().casefold().startswith(UNFROZEN_PROPOSAL_MARKER):
        raise E2EError("plan_unfrozen_proposal")
    return registered_set, output_root


def _plan_cases(
    raw: Mapping[str, Any], parse: Callable[[object], CaseSpec | EditCaseSpec]
) -> tuple[CaseSpec | EditCaseSpec, ...]:
    cases_raw = raw["cases"]
    if not isinstance(cases_raw, list) or not cases_raw:
        raise E2EError("plan_cases_invalid")
    cases = tuple(parse(item) for item in cases_raw)
    if len({case.case_id for case in cases}) != len(cases):
        raise E2EError("plan_case_id_duplicate")
    return cases


def parse_plan(raw: object) -> RunPlan:
    """Validate a decoded plan strictly: closed keys, exact types, no defaults.

    A generation plan (``PLAN_SCHEMA``) runs prompts through the generation pipeline; an edit
    plan (``EDIT_PLAN_SCHEMA``) runs edit prompts on source images through the correction
    service, with the same deadlines and evidence."""

    if isinstance(raw, dict) and raw.get("schema") == EDIT_PLAN_SCHEMA:
        if set(raw) != _EDIT_PLAN_KEYS:
            raise E2EError("plan_keys_invalid")
        registered_set, output_root = _plan_names(raw)
        cases = _plan_cases(raw, _parse_edit_case)
        return RunPlan(
            registered_set=registered_set,
            output_root=output_root,
            **_plan_numbers(raw),
            # Safety-bound: no edit case may call a hosted image model, whatever ``allow_cloud``
            # says (``require_edit_cloud_permission`` refuses a profile that could).
            gemini_success_budget=0,
            cases=cases,
            edit=_parse_edit_settings(raw),
        )
    if not isinstance(raw, dict) or set(raw) != _PLAN_KEYS:
        raise E2EError("plan_keys_invalid")
    if raw["schema"] != PLAN_SCHEMA:
        raise E2EError("plan_schema_unsupported")
    registered_set, output_root = _plan_names(raw)
    cases = _plan_cases(raw, _parse_case)
    return RunPlan(
        registered_set=registered_set,
        output_root=output_root,
        **_plan_numbers(raw),
        gemini_success_budget=_integer(
            raw["gemini_success_budget"], "plan_gemini_budget_invalid", low=0
        ),
        cases=cases,
    )


class _PlanNumbers(TypedDict):
    job_deadline_seconds: float
    run_deadline_seconds: float
    cancel_grace_seconds: float
    poll_interval_seconds: float
    inter_job_cooldown_seconds: float


def _plan_numbers(raw: Mapping[str, Any]) -> _PlanNumbers:
    return {
        "job_deadline_seconds": _number(
            raw["job_deadline_seconds"],
            "plan_job_deadline_invalid",
            low=0.0,
            allow_low=False,
        ),
        "run_deadline_seconds": _number(
            raw["run_deadline_seconds"],
            "plan_run_deadline_invalid",
            low=0.0,
            allow_low=False,
        ),
        "cancel_grace_seconds": _number(
            raw["cancel_grace_seconds"],
            "plan_cancel_grace_invalid",
            low=0.0,
            allow_low=False,
        ),
        "poll_interval_seconds": _number(
            raw["poll_interval_seconds"],
            "plan_poll_interval_invalid",
            low=0.0,
            allow_low=False,
        ),
        "inter_job_cooldown_seconds": _number(
            raw["inter_job_cooldown_seconds"],
            "plan_cooldown_invalid",
            low=0.0,
            allow_low=True,
        ),
    }


def read_plan(paths: ProjectPaths, plan_path: Path) -> tuple[RunPlan, str]:
    """Read and validate a plan file under the project; return it with its SHA-256."""

    if UNFROZEN_PROPOSAL_MARKER in plan_path.name.casefold():
        raise E2EError("plan_unfrozen_proposal")
    try:
        target = paths.resolve(
            plan_path,
            approved_directories={"configs", "data", "runs", ".tmp"},
            require_exists=True,
        )
    except ProjectPathError:
        raise E2EError("plan_path_refused") from None
    with target.open("rb") as handle:
        data = handle.read(MAX_PLAN_BYTES + 1)
    if len(data) > MAX_PLAN_BYTES:
        raise E2EError("plan_too_large")
    if data.startswith(b"\xef\xbb\xbf"):
        raise E2EError("plan_has_bom")
    try:
        decoded = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except UnicodeDecodeError:
        raise E2EError("plan_not_utf8") from None
    except json.JSONDecodeError:
        raise E2EError("plan_not_json") from None
    plan = parse_plan(decoded)
    for case in plan.cases:
        if isinstance(case, CaseSpec) and case.input_image is not None:
            # Only the test UI builds such a case (from the user's own upload). A plan file would
            # edit a source that no approval has bound (decision 485 covers edit plans only).
            raise E2EError("plan_request_images_unsupported")
        if isinstance(case, EditCaseSpec):
            if case.source_sha256 == ZERO_SHA256:
                # The registered edit plans are templates until the user's source approval has
                # bound the digests (``bind_edit_sources.py``); a zero digest never runs.
                raise E2EError("plan_source_digest_unset")
            # Every source is checked before the first model starts.
            try:
                source = read_source(paths, case.source_image)
            except E2EError as error:
                raise E2EError(f"plan_{error.code}", reason=error.reason) from None
            if hashlib.sha256(source).hexdigest() != case.source_sha256:
                raise E2EError("plan_source_digest_mismatch")
    return plan, hashlib.sha256(data).hexdigest()


def check_source_approval(
    paths: ProjectPaths, plan: RunPlan, approval_path: Path, *, allow_subset: bool = False
) -> str:
    """Refuse unless every case of an edit plan is exactly an approved source (decision 485).

    ``allow_subset`` accepts a derived plan of the first N approved cases (an experiment arm,
    decision 505); each named case must still match its approved path and digest.
    Returns the SHA-256 of the approval file, recorded in the run environment. Every refusal is
    a closed code; no path or digest value is reported."""

    if plan.edit is None:
        raise E2EError("source_approval_unexpected")
    try:
        target = paths.resolve(
            approval_path, approved_directories={"data", "runs"}, require_exists=True
        )
        with target.open("rb") as handle:
            data = handle.read(MAX_APPROVAL_BYTES + 1)
    except ProjectPathError:
        raise E2EError("source_approval_path_refused") from None
    except OSError:
        raise E2EError("source_approval_unreadable") from None
    try:
        approval = parse_source_approval(data)
        verify_plan_sources(
            approval,
            [
                (case.case_id, case.source_image, case.source_sha256)
                for case in plan.cases
                if isinstance(case, EditCaseSpec)
            ],
            allow_subset=allow_subset,
        )
    except SourceApprovalError as error:
        raise E2EError(f"source_{error.code}") from None
    return approval.sha256


def read_source(paths: ProjectPaths, source_image: str) -> bytes:
    """The bytes of an edit case's source image (under ``data/`` or ``runs/``)."""

    try:
        target = paths.resolve(
            source_image, approved_directories={"data", "runs"}, require_exists=True
        )
        with target.open("rb") as handle:
            data = handle.read(MAX_SOURCE_BYTES + 1)
    except ProjectPathError:
        raise E2EError("source_path_refused") from None
    except OSError:
        raise E2EError("source_unreadable") from None
    if len(data) > MAX_SOURCE_BYTES:
        raise E2EError("source_too_large")
    return data


# --- evidence files --------------------------------------------------------------------


def _json_bytes(document: object, *, ensure_ascii: bool = False) -> bytes:
    text = json.dumps(
        document, ensure_ascii=ensure_ascii, indent=2, sort_keys=True, allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def _write_new(path: Path, data: bytes) -> None:
    # Exclusive create: evidence is never overwritten.
    with path.open("xb") as handle:
        handle.write(data)


def _write_json(path: Path, document: object) -> None:
    _write_new(path, _json_bytes(document))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- per-job facts ---------------------------------------------------------------------


def gemini_successes(record: Mapping[str, Any]) -> tuple[int, int]:
    """``(successful image calls, unfinished or failed dispatches)`` the job record shows.

    A call counts as successful when the provider returned a response id for it. A record
    that cannot be read is a fail-closed error: a paid budget never rests on a guess. A record
    the service replaced by a ``record_omitted`` marker (response limit) shows no calls at all.
    """

    if "record_omitted" in record:
        raise E2EError("cloud_call_record_unreadable")
    entries = record.get("cloud_generation")
    if entries is None:
        return 0, 0
    if not isinstance(entries, list):
        raise E2EError("cloud_call_record_unreadable")
    successes = 0
    dispatched = 0
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise E2EError("cloud_call_record_unreadable")
        ids = entry.get("provider_response_ids")
        sent = entry.get("dispatched_calls")
        if not isinstance(ids, list) or type(sent) is not int or sent < len(ids):
            raise E2EError("cloud_call_record_unreadable")
        successes += len(ids)
        dispatched += sent
    return successes, dispatched - successes


def timing_document(record: Mapping[str, Any], wall_seconds: float) -> dict[str, Any]:
    """The enhancement-stage timing of a job (decision 250b) beside the driver's own clock."""

    prompt = record.get("prompt")
    lineage = prompt.get("lineage") if isinstance(prompt, Mapping) else None
    timing = lineage.get("timing") if isinstance(lineage, Mapping) else None
    path = lineage.get("path") if isinstance(lineage, Mapping) else None
    fields: dict[str, Any] = dict.fromkeys(_TIMING_FIELDS)
    if isinstance(timing, Mapping):
        fields = {name: timing.get(name) for name in _TIMING_FIELDS}
    return {
        "enhancement_lineage_path": path,
        "enhancement_timing_present": isinstance(timing, Mapping),
        **fields,
        "enhancement_timing": dict(timing) if isinstance(timing, Mapping) else None,
        "driver_wall_seconds": round(wall_seconds, 3),
    }


def job_document(job: AnyJob) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        # The HTTP service never echoes the actor: its credential, not the driver, names it.
        "actor_id": job.actor_id if isinstance(job, GenerationJob) else None,
        "state": job.state.value,
        "reason_code": job.reason_code,
        "version": job.version,
        "created_at": _iso(job.created_at),
        "updated_at": _iso(job.updated_at),
        "deadline_at": None if job.deadline_at is None else _iso(job.deadline_at),
        "terminal_at": None if job.terminal_at is None else _iso(job.terminal_at),
        "cancel_requested": job.cancel_requested,
        "request_sha256": job.request_sha256,
        "config_sha256": job.config_sha256,
        "record": dict(job.record),
    }


# --- waiting ---------------------------------------------------------------------------


def _consume_outcome(task: asyncio.Future[Any]) -> None:
    """Retrieve the result of an abandoned task so the loop logs no unretrieved exception."""

    if not task.cancelled():
        task.exception()


async def _wait_for_terminal[J: _JobLike](
    service: _Poller[J],
    job: J,
    *,
    limit_seconds: float,
    poll_seconds: float,
    clock: Clock,
    sleep: Sleep,
) -> J:
    started = clock()
    current = job
    while not current.terminal:
        left = limit_seconds - (clock() - started)
        if left <= 0:
            return current
        await sleep(min(poll_seconds, left))
        current = await service.get(ACTOR_ID, job.job_id)
    return current


async def _await_job[J: _JobLike](
    service: _Poller[J],
    job: J,
    *,
    limit_seconds: float,
    plan: RunPlan,
    clock: Clock,
    sleep: Sleep,
) -> tuple[J, str]:
    """Wait for ``job``; on the deadline cancel it once and grant a bounded grace period.

    An edit job is settled when terminal or paused for a person (``EditJob.terminal``)."""

    settled = await _wait_for_terminal(
        service,
        job,
        limit_seconds=limit_seconds,
        poll_seconds=plan.poll_interval_seconds,
        clock=clock,
        sleep=sleep,
    )
    if settled.terminal:
        return settled, "terminal"
    # ``cancel`` awaits the runner, which may sit in a blocking model call: the grace period
    # bounds the call itself, not only the polling after it. The shield keeps the cancel task
    # alive on a timeout; the service close at the end of the run settles it.
    cancel_task = asyncio.ensure_future(service.cancel(ACTOR_ID, job.job_id))
    try:
        await asyncio.wait_for(asyncio.shield(cancel_task), plan.cancel_grace_seconds)
    except TimeoutError:
        cancel_task.add_done_callback(_consume_outcome)
        return await service.get(ACTOR_ID, job.job_id), DEADLINE_NOT_TERMINAL
    except GenerationPipelineError as error:
        if error.code != "job_already_terminal":
            raise
    settled = await _wait_for_terminal(
        service,
        settled,
        limit_seconds=plan.cancel_grace_seconds,
        poll_seconds=plan.poll_interval_seconds,
        clock=clock,
        sleep=sleep,
    )
    settled = await service.get(ACTOR_ID, job.job_id)
    return settled, (DEADLINE_CANCELLED if settled.terminal else DEADLINE_NOT_TERMINAL)


# --- the run ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Totals:
    gemini_successes: int = 0
    gemini_unfinished: int = 0
    abort_code: str | None = None


async def _claude_snapshot(counter: CallCounter | None) -> dict[str, Any]:
    if counter is None:
        return {"status": "not_configured"}
    try:
        result: dict[str, Any] = {
            "status": "ok",
            "counts": dict(await asyncio.to_thread(counter.snapshot)),
        }
    except Exception as error:
        return {"status": "unreadable", "error_type": type(error).__name__}
    # Decision 297c: month-to-date USD, today's allowance and the remaining credit.
    reader = getattr(counter, "usd", None)
    if callable(reader):
        try:
            result["usd"] = dict(await asyncio.to_thread(reader))
        except Exception as error:
            result["usd"] = {"status": "unreadable", "error_type": type(error).__name__}
    return result


async def _claude_job(counter: CallCounter | None, job_id: str) -> dict[str, Any]:
    if counter is None:
        return {"status": "not_configured"}
    try:
        return {"status": "ok", "counts": dict(await asyncio.to_thread(counter.job, job_id))}
    except CallCountUnmeasuredError as error:
        return {"status": "unmeasured", "reason": error.reason}
    except Exception as error:
        return {"status": "unreadable", "error_type": type(error).__name__}


def _claude_delta(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """The Claude ledger's change across one case: the two snapshots' difference (never a guess).

    Cases run one at a time, so the difference is what the case's calls added. A snapshot that
    could not be read makes the delta ``unmeasured``; no counter at all is ``not_configured``.
    """

    statuses = (before.get("status"), after.get("status"))
    if statuses != ("ok", "ok"):
        if "not_configured" in statuses:
            return {"status": "not_configured"}
        return {"status": "unmeasured", "reason": "claude_snapshot_unreadable"}
    start = before.get("counts")
    end = after.get("counts")
    if not isinstance(start, Mapping) or not isinstance(end, Mapping):
        return {"status": "unmeasured", "reason": "claude_snapshot_unreadable"}
    return {
        "status": "ok",
        "counts_delta": {
            key: value - start.get(key, 0)
            for key, value in end.items()
            if type(value) is int and value != start.get(key, 0)
        },
    }


async def _gemini_job(counter: GeminiJobCounter | None, job_id: str) -> dict[str, Any]:
    """One job's Gemini calls from the ledger that booked them (``ok``), or why they are unknown."""

    if counter is None:
        return {"status": "not_configured"}
    try:
        counts = dict(await asyncio.to_thread(counter.job, job_id))
    except CallCountUnmeasuredError as error:
        return {"status": "unmeasured", "reason": error.reason}
    except Exception as error:
        return {
            "status": "unmeasured",
            "reason": "ledger_unreadable",
            "error_type": type(error).__name__,
        }
    # Protocol-bound: the call states of ``gemini_vlm_ledger``. A call that was sent (or may have
    # been sent) and did not succeed is unfinished or failed; ``cancelled`` was never sent.
    succeeded = "succeeded"
    unfinished = {"reserved", "dispatch_started", "api_error", "ambiguous", "no_response"}
    states = {key: key.rpartition(".")[2] for key in counts}
    return {
        "status": "ok",
        "source": "gemini_vlm_ledger",
        "counts": counts,
        "successful_calls": sum(count for key, count in counts.items() if states[key] == succeeded),
        "unfinished_or_failed_calls": sum(
            count for key, count in counts.items() if states[key] in unfinished
        ),
    }


def _gemini_edit_fields(measured: Mapping[str, Any]) -> dict[str, Any]:
    """The edit row's Gemini fields: real counts when read, else ``None`` and the reason."""

    ok = measured["status"] == "ok"
    fields: dict[str, Any] = {
        "gemini_call_record": "ledger_read" if ok else measured["status"],
        "gemini_successful_calls": measured["successful_calls"] if ok else None,
        "gemini_unfinished_or_failed_calls": measured["unfinished_or_failed_calls"] if ok else None,
    }
    if "reason" in measured:
        fields["gemini_call_unmeasured_reason"] = measured["reason"]
    return fields


def _result_gate(outputs: EditOutputs) -> dict[str, Any]:
    """The stored result-gate decision of each final report, or why none is available."""

    reports = [
        {"report_sha256": report.get("report_sha256"), **gate}
        for report in outputs.final_reports
        if isinstance(gate := report.get("gate_decision"), Mapping)
    ]
    if reports:
        return {"status": "ok", "reports": reports}
    reason = "gate_decision_not_in_outputs" if outputs.final_reports else "no_final_report"
    return {"status": "unmeasured", "reason": reason}


def _edit_gemini_summary(plan: RunPlan, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The run's Gemini block of an edit plan, summed from its cases' ledger reads."""

    records = {row["gemini_call_record"] for row in rows if "gemini_call_record" in row}
    # A row that names a job (or the key it was submitted under) but has no call record failed
    # after submit: the job may still book paid calls, so its count is unknown, never zero.
    unmeasured_cases = sorted(
        str(row.get("case_id"))
        for row in rows
        if "gemini_call_record" not in row
        and (row.get("job_id") is not None or row.get("idempotency_key") is not None)
    )
    if unmeasured_cases:
        records.add("case_not_measured")
    if records != {"ledger_read"}:
        # Nothing ran, or some case's count is unknown or not configured: a sum would be a guess.
        label = "unmeasured" if len(records) != 1 or unmeasured_cases else next(iter(records))
        summary: dict[str, Any] = {
            "success_budget": plan.gemini_success_budget,
            "call_record": label if records else "no_case_ran",
            "successful_calls": None,
            "remaining": None,
            "unfinished_or_failed_calls_not_counted": None,
            "case_call_records": sorted(records),
        }
        if unmeasured_cases:
            summary["cases_not_measured"] = unmeasured_cases
        return summary
    successes = sum(row["gemini_successful_calls"] for row in rows if "gemini_call_record" in row)
    return {
        "success_budget": plan.gemini_success_budget,
        "call_record": "ledger_read",
        "successful_calls": successes,
        "remaining": max(0, plan.gemini_success_budget - successes),
        "unfinished_or_failed_calls_not_counted": sum(
            row["gemini_unfinished_or_failed_calls"] for row in rows if "gemini_call_record" in row
        ),
    }


def _skipped(case: CaseSpec | EditCaseSpec, status: str) -> dict[str, Any]:
    return {
        "case_id": case.case_id,
        "status": status,
        "state": None,
        "job_id": None,
        "reason_code": None,
        "pipeline_passed": None,
        "planner_attribution": None,
    }


def _record_digests(job: AnyJob) -> dict[int, str]:
    """The raw candidate digests the job record states, by candidate index."""

    generation = job.record.get("generation")
    items = generation.get("candidates") if isinstance(generation, Mapping) else None
    digests: dict[int, str] = {}
    for item in items if isinstance(items, list) else []:
        if isinstance(item, Mapping) and type(item.get("index")) is int:
            digest = item.get("sha256")
            if isinstance(digest, str):
                digests[item["index"]] = digest
    return digests


async def _write_candidates(
    service: GenerationServiceLike, job: AnyJob, case_dir: Path
) -> dict[str, Any]:
    http = isinstance(service, DeliverableService)
    if http and "record_omitted" in job.record:
        # The reply replaced an oversized record by a marker: no digest can be checked.
        return {
            "candidate_files": [],
            "deliverable_file": None,
            "deliverable_sha256": None,
            "error": "record_omitted",
        }
    produced = job.record.get("generation", {}).get("produced", 0)
    count = produced if type(produced) is int else 0
    result = job.record.get("result")
    selected = result.get("selected_candidate") if isinstance(result, Mapping) else None
    if http and not isinstance(result, Mapping):
        # A job that ended without a result (failed or timed out after a candidate existed)
        # serves no candidate route (409 ``job_has_no_result``); ``/deliverable`` is the only
        # route to its image, so it is read on its own and bound to the record (B2 F8).
        count = 0
    written: list[str] = []
    deliverable: str | None = None
    deliverable_digest: str | None = None
    error_code: str | None = None
    directory = case_dir / "candidates"
    stated = _record_digests(job)
    hashes: dict[int, str] = {}
    for index in range(count):
        try:
            data, media_type = await service.candidate_bytes(ACTOR_ID, job.job_id, index)
        except GenerationPipelineError as error:
            error_code = error.code
            break
        extension = _MEDIA_EXTENSIONS.get(media_type)
        if extension is None:
            error_code = "candidate_media_unsupported"
            break
        digest = hashlib.sha256(data).hexdigest()
        if http and stated.get(index) != digest:
            # The record is the only authority for what a candidate must be.
            error_code = "candidate_digest_mismatch"
            break
        directory.mkdir(exist_ok=True)
        _write_new(directory / f"candidate-{index}.{extension}", data)
        written.append(f"candidates/candidate-{index}.{extension}")
        hashes[index] = digest
        if selected == index and not http:
            name = f"deliverable.{extension}"
            _write_new(case_dir / name, data)
            deliverable = name
            deliverable_digest = digest
    files: dict[str, Any] = {
        "candidate_files": written,
        "deliverable_file": deliverable,
        "deliverable_sha256": deliverable_digest,
        "error": error_code,
    }
    if isinstance(service, DeliverableService) and error_code is None:
        files.update(await _write_deliverable(service, job, case_dir, selected, hashes, stated))
    return files


async def _write_deliverable(
    service: DeliverableService,
    job: AnyJob,
    case_dir: Path,
    selected: object,
    raw_hashes: Mapping[int, str],
    stated: Mapping[int, str],
) -> dict[str, Any]:
    """Download the job's deliverable (HTTP mode) and bind it to the record's own digest.

    The deliverable is the corrected image when the record names a correction as the pass,
    otherwise the selected generation candidate; either way the digest the record states must
    equal the bytes received, and the raw candidate is reported beside it. Every job with a
    result declares its deliverable (R3-ALWAYS-IMAGE): a record that selects a candidate but
    declares none is ``no_deliverable``, never filled in from a downloaded candidate. A job
    with no result (failed or timed out with a stored candidate) is bound through the digests
    its own record states (``stated``), since no candidate route serves it."""

    declared = job.record.get("deliverable")
    digest = declared.get("sha256") if isinstance(declared, Mapping) else None
    kind = declared.get("kind") if isinstance(declared, Mapping) else None
    raw: str | None
    if type(selected) is int:
        raw = raw_hashes.get(selected)
    else:
        index = declared.get("candidate_index") if isinstance(declared, Mapping) else None
        raw = stated.get(index) if type(index) is int else None
    document: dict[str, Any] = {
        "deliverable_kind": kind,
        "deliverable_sha256": None,
        "raw_candidate_sha256": raw,
        "deliverable_error": None,
    }
    if not isinstance(declared, Mapping):
        if type(selected) is int:
            document["deliverable_error"] = "no_deliverable"
        return document
    if not isinstance(digest, str):
        document["deliverable_error"] = "deliverable_digest_missing"
        return document
    mismatch = _deliverable_binding_error(declared, kind, digest, selected, raw)
    if mismatch is not None:
        document["deliverable_error"] = mismatch
        return document
    try:
        data, media_type = await service.deliverable_bytes(ACTOR_ID, job.job_id)
    except GenerationPipelineError as error:
        document["deliverable_error"] = error.code
        return document
    extension = _MEDIA_EXTENSIONS.get(media_type)
    actual = hashlib.sha256(data).hexdigest()
    if extension is None:
        document["deliverable_error"] = "deliverable_media_unsupported"
    elif actual != digest:
        document["deliverable_error"] = "deliverable_digest_mismatch"
    else:
        name = f"deliverable.{extension}"
        _write_new(case_dir / name, data)
        document["deliverable_file"] = name
        document["deliverable_sha256"] = actual
    return document


def _label_fields(declared: object) -> dict[str, Any]:
    """The label, reason codes and unmet requirement ids of the record's deliverable, flat on
    the case row (``None`` for a job that is imageless by contract). They are the record's own
    values: the HTTP client already refused a response whose headers disagree with them."""

    if not isinstance(declared, Mapping):
        return {
            "deliverable_label": None,
            "deliverable_reason_codes": None,
            "deliverable_unmet_requirement_ids": None,
        }
    return {
        "deliverable_label": declared.get("label"),
        "deliverable_reason_codes": declared.get("reason_codes"),
        "deliverable_unmet_requirement_ids": declared.get("unmet_requirement_ids"),
    }


def _deliverable_binding_error(
    declared: Mapping[str, Any], kind: object, digest: str, selected: object, raw: str | None
) -> str | None:
    """Why the record's deliverable does not belong to its selected candidate, else ``None``.

    The server builds both documents, so a mismatch means a buggy or lying server: the pair
    written beside each other must be one candidate and its correction. A job with no result
    (failed or timed out with a stored candidate) delivers that generation candidate itself,
    bound to the digest its own record states."""

    if type(selected) is not int:
        if (
            kind != "generation"
            or declared.get("state") not in NO_VERDICT_JOB_STATES
            or type(declared.get("candidate_index")) is not int
            or raw is None
        ):
            return "deliverable_selection_mismatch"
        return None if digest == raw else "deliverable_source_mismatch"
    if declared.get("candidate_index") != selected or raw is None:
        return "deliverable_selection_mismatch"
    if kind == "generation":
        return None if digest == raw else "deliverable_source_mismatch"
    if kind == "correction":
        if declared.get("source_sha256") != raw:
            return "deliverable_source_mismatch"
        return "deliverable_not_corrected" if digest == raw else None
    return "deliverable_kind_unknown"


def _request_images(paths: ProjectPaths, case: CaseSpec) -> tuple[bytes, ...]:
    """The planned bytes of a case's images, source first; a file that changed since is refused."""

    if case.input_image is None:
        return ()
    data = []
    for image in (case.input_image, *case.user_references):
        content = read_source(paths, image.path)
        if hashlib.sha256(content).hexdigest() != image.sha256:
            raise E2EError("source_digest_mismatch")
        data.append(content)
    return tuple(data)


def generation_submission(case: CaseSpec) -> GenerationSubmission:
    source, references = case.input_image, case.user_references
    return GenerationSubmission(
        prompt=case.prompt,
        n=case.n,
        generator_id=case.generator_id,
        seed=case.seed,
        allow_cloud=case.allow_cloud,
        aspect_ratio=case.aspect_ratio,
        size=case.size,
        input_image=None if source is None else RequestImage(source.sha256, source.media_type),
        user_references=tuple(
            RequestImage(item.sha256, item.media_type, item.label, item.allow_cloud_comparison)
            for item in references
        )
        or None,
        keep_unchanged=case.keep_unchanged,
    )


async def _run_case(
    case: CaseSpec,
    *,
    service: GenerationServiceLike,
    paths: ProjectPaths,
    plan: RunPlan,
    claude: CallCounter | None,
    run_id: str,
    run_dir: Path,
    limit_seconds: float,
    deadline_kind: str,
    clock: Clock,
    sleep: Sleep,
    totals: _Totals,
) -> dict[str, Any]:
    case_dir = run_dir / case.case_id
    case_dir.mkdir()
    started = clock()
    idempotency_key = f"{run_id}-{case.case_id}"
    try:
        images = _request_images(paths, case)
    except E2EError as error:
        row = _skipped(case, "submit_refused")
        row["reason_code"] = error.code
        _write_json(case_dir / "terminal.json", row)
        return row
    try:
        job, _created = await service.submit(
            actor_id=ACTOR_ID,
            idempotency_key=idempotency_key,
            submission=generation_submission(case),
            **({"images": images} if images else {}),
        )
    except GenerationPipelineError as error:
        if isinstance(service, DeliverableService) and not isinstance(
            error, GenerationRefusedError
        ):
            # HTTP mode: the call ended without a refusal the service proved, so a job may
            # exist (and hold the GPU or spend a paid call). The key lets the PM look it up.
            row = _skipped(case, "service_error")
            row["reason_code"] = error.code
            row["idempotency_key"] = idempotency_key
            _write_json(case_dir / "terminal.json", row)
            totals.abort_code = "service_error"
            return row
        row = _skipped(case, "submit_refused")
        row["reason_code"] = error.code
        _write_json(case_dir / "terminal.json", row)
        return row
    try:
        job, how = await _await_job(
            service, job, limit_seconds=limit_seconds, plan=plan, clock=clock, sleep=sleep
        )
    except GenerationPipelineError as error:
        if not isinstance(service, DeliverableService):
            raise  # in-process: an unexpected error keeps its partial-summary handling
        # HTTP mode: a poll or cancel the service could not answer (transport, auth, 5xx after
        # the bounded retries). The job may still run, so no further case starts.
        row = _skipped(case, "service_error")
        row["job_id"] = job.job_id
        row["reason_code"] = error.code
        _write_json(case_dir / "terminal.json", row)
        totals.abort_code = "service_error"
        return row
    wall = clock() - started
    successes: int | None
    unfinished: int | None
    try:
        successes, unfinished = gemini_successes(job.record)
        call_record = "readable"
        totals.gemini_successes += successes
        totals.gemini_unfinished += unfinished
    except E2EError as error:
        # The evidence is still written; the paid budget is unknowable, so the run stops. The
        # counts are unmeasured (``None``), never a made-up zero.
        successes, unfinished = None, None
        call_record = error.code
        totals.abort_code = error.code
    files = await _write_candidates(service, job, case_dir)
    claude_job = await _claude_job(claude, job.job_id)
    result = job.record.get("result")
    status = job.state.value if how == "terminal" else f"{how}_{deadline_kind}"
    retrieval = job.record.get("retrieval")
    trim_problem = reference_trim_problem(retrieval)
    if isinstance(service, DeliverableService) and (
        files["error"] is not None
        or files.get("deliverable_error") is not None
        or (job.record.get("deliverable") is not None and files.get("deliverable_file") is None)
    ):
        # A result whose bytes could not be bound to the record's digests is never a pass.
        status = EVIDENCE_INCOMPLETE
    if trim_problem is not None:
        # A trim record that is missing or does not match its own digest is no evidence.
        status = EVIDENCE_INCOMPLETE
    row = {
        "case_id": case.case_id,
        "status": status,
        "state": job.state.value,
        "job_id": job.job_id,
        "reason_code": job.reason_code,
        # The pipeline's own pass decision, not a quality judgement.
        "pipeline_passed": result.get("passed") if isinstance(result, Mapping) else None,
        "caps": job.record.get("caps", []),
        # Decision 296e: the planner that authored the final ledger and why it is untrusted.
        "planner_attribution": job.record.get("planner_attribution"),
        "generator_route": job.record.get("generator_route"),
        "generation": job.record.get("generation"),
        "result": result,
        "driver_wall_seconds": round(wall, 3),
        "gemini_call_record": call_record,
        "gemini_successful_calls": successes,
        "gemini_unfinished_or_failed_calls": unfinished,
        "claude_job_escalation": claude_job,
        # R-225 trim record (E12): sent, dropped and why, as the service stored it; the error
        # names a missing or digest-mismatched record.
        "reference_trim": (
            retrieval.get("reference_trim") if isinstance(retrieval, Mapping) else None
        ),
        "reference_trim_error": trim_problem,
        # Audit row 27: one visible code per dropped outcome, derived from the trim itself.
        "reference_drop_codes": reference_drop_codes(
            retrieval.get("reference_trim") if isinstance(retrieval, Mapping) else None
        ),
        **files,
    }
    if isinstance(service, DeliverableService):
        # The pipeline's own correction and deliverable documents, as the service stored them.
        row["correction"] = job.record.get("correction")
        row["deliverable"] = job.record.get("deliverable")
        row.update(_label_fields(job.record.get("deliverable")))
    _write_json(case_dir / "job.json", job_document(job))
    _write_json(case_dir / "terminal.json", row)
    _write_json(case_dir / "timing.json", timing_document(job.record, wall))
    _write_json(
        case_dir / "calls.json",
        {
            "gemini": {
                "call_record": call_record,
                "successful_calls": successes,
                "unfinished_or_failed_calls": unfinished,
                "cloud_generation": job.record.get("cloud_generation", []),
            },
            "claude": claude_job,
        },
    )
    if totals.abort_code is None:
        if how == DEADLINE_NOT_TERMINAL:
            # The job still runs, so a heavy slot may be held: do not start another model.
            totals.abort_code = "job_not_terminal_after_cancel"
        elif totals.gemini_successes > plan.gemini_success_budget:
            totals.abort_code = "gemini_budget_exceeded"
    return row


def edit_job_document(job: EditJob, record: Mapping[str, str]) -> dict[str, Any]:
    return {
        "job_id": job.job_id,
        "actor_id": job.actor_id,
        "state": job.state.value,
        "reason_code": job.reason_code,
        "version": job.version,
        # An HTTP-read job has no row facts (``EditJob``): null, never a made-up time.
        "created_at": None if job.created_at is None else _iso(job.created_at),
        "updated_at": None if job.updated_at is None else _iso(job.updated_at),
        "deadline_at": None if job.deadline_at is None else _iso(job.deadline_at),
        "cancel_requested": job.cancel_requested,
        "request_sha256": job.request_sha256,
        "candidate_review_mode": job.candidate_review_mode,
        **(
            {"vlm_backend_sharing": list(job.vlm_backend_sharing)}
            if job.vlm_backend_sharing is not None
            else {}
        ),
        "record": dict(record),
    }


def _write_edit_images(outputs: EditOutputs, case_dir: Path) -> dict[str, Any]:
    """Write a settled edit job's stored final images and its verified deliverable."""

    written: list[str] = []
    deliverable: str | None = None
    error = outputs.error
    for index, image in enumerate(outputs.images):
        extension = _MEDIA_EXTENSIONS.get(image.media_type)
        if extension is None:
            error = "candidate_media_unsupported"
            continue
        if hashlib.sha256(image.data).hexdigest() != image.sha256:
            error = "candidate_digest_mismatch"
            continue
        name = f"candidates/candidate-{index}-{image.kind}.{extension}"
        (case_dir / "candidates").mkdir(exist_ok=True)
        _write_new(case_dir / name, image.data)
        written.append(name)
        # Only a stored automatic pass names a deliverable; a digest alone never does.
        if deliverable is None and outputs.passed and image.sha256 == outputs.delivered_sha256:
            deliverable = f"deliverable.{extension}"
            _write_new(case_dir / deliverable, image.data)
    return {
        "candidate_files": written,
        "deliverable_file": deliverable,
        "deliverable_sha256": outputs.delivered_sha256 if deliverable is not None else None,
        "error": error,
    }


def _service_error(
    case: EditCaseSpec, case_dir: Path, totals: _Totals, code: str, **known: str
) -> dict[str, Any]:
    # A job of this case may still run (and hold the GPU): no further case starts.
    row = {**_skipped(case, "service_error"), **known, "reason_code": code}
    _write_json(case_dir / "terminal.json", row)
    totals.abort_code = "service_error"
    return row


def edit_submission(
    case: EditCaseSpec,
    settings: EditRequestSettings,
    source: bytes,
    *,
    request_id: str,
    output_dir: str,
    registered_set: str,
) -> EditSubmission:
    return EditSubmission(
        request_id=request_id,
        prompt=case.prompt,
        source_image_id=request_id,
        source_bytes=source,
        source_sha256=case.source_sha256,
        output_dir=output_dir,
        upstream_metadata={
            "registered_set": registered_set,
            "case_id": case.case_id,
            "source_image": case.source_image,
        },
        settings=settings,
    )


async def _run_edit_case(
    case: EditCaseSpec,
    *,
    service: EditServiceLike,
    settings: EditRequestSettings,
    paths: ProjectPaths,
    plan: RunPlan,
    claude: CallCounter | None,
    gemini: GeminiJobCounter | None,
    run_id: str,
    run_dir: Path,
    limit_seconds: float,
    deadline_kind: str,
    clock: Clock,
    sleep: Sleep,
    totals: _Totals,
) -> dict[str, Any]:
    """One edit case: submit once, wait under the same deadlines, record the stored outcome."""

    case_dir = run_dir / case.case_id
    case_dir.mkdir()
    started = clock()
    request_id = edit_request_id(run_id, case.case_id)
    claude_before = await _claude_snapshot(claude)
    # The correction job writes its own files (e.g. VLM records) below this case's folder.
    output_dir = f"{run_dir.relative_to(paths.root).as_posix()}/{case.case_id}/correction"
    try:
        try:
            digest = prompt_sha256(case.prompt)
        except UnicodeEncodeError:
            raise E2EError("edit_prompt_utf8_invalid") from None
        source = read_source(paths, case.source_image)
        if hashlib.sha256(source).hexdigest() != case.source_sha256:
            # The file changed after the plan was read: only the planned bytes are edited.
            raise E2EError("source_digest_mismatch")
        submission = edit_submission(
            case,
            settings,
            source,
            request_id=request_id,
            output_dir=output_dir,
            registered_set=plan.registered_set,
        )
        record = edit_record(submission.request_id, digest, submission.source_sha256)
        job = await service.submit_edit(actor_id=ACTOR_ID, submission=submission)
    except (E2EError, EditRefusedError) as error:
        row = _skipped(case, "submit_refused")
        row["reason_code"] = error.code
        _write_json(case_dir / "terminal.json", row)
        return row
    except EditServiceError as error:
        return _service_error(case, case_dir, totals, error.code, idempotency_key=request_id)
    if job.job_id != request_id:
        return _service_error(
            case, case_dir, totals, "edit_receipt_id_mismatch", idempotency_key=request_id
        )
    try:
        job, how = await _await_job(
            service, job, limit_seconds=limit_seconds, plan=plan, clock=clock, sleep=sleep
        )
        wall = clock() - started
        if job.job_id != request_id:
            return _service_error(
                case, case_dir, totals, "edit_receipt_id_mismatch", idempotency_key=request_id
            )
        outputs = await service.outputs(ACTOR_ID, job.job_id, diagnostics=True)
    except EditServiceError as error:
        return _service_error(case, case_dir, totals, error.code, job_id=job.job_id)
    files = _write_edit_images(outputs, case_dir)
    claude_job = await _claude_job(claude, job.job_id)
    claude_delta = _claude_delta(claude_before, await _claude_snapshot(claude))
    gemini_job = await _gemini_job(gemini, job.job_id)
    status = job.state.value if how == "terminal" else f"{how}_{deadline_kind}"
    if status == "completed" and (not outputs.passed or files["deliverable_file"] is None):
        # ``completed`` is a pass only with the stored automatic disposition and its delivered
        # image written here; a completion without them is never counted as a pass.
        status = EVIDENCE_INCOMPLETE
    planning = outputs.planning or {}
    planning_status = planning.get("status", "unavailable")
    row = {
        "case_id": case.case_id,
        "status": status,
        "state": job.state.value,
        "job_id": job.job_id,
        "reason_code": job.reason_code,
        # The pipeline's own pass decision (its automatic disposition), not a quality judgement.
        "pipeline_passed": outputs.passed,
        "unverified_reason": outputs.unverified_reason,
        "caps": list(outputs.cap_reasons),
        "planner_attribution": planning.get("planner_attribution"),
        "provider_failures": planning.get("provider_failures", []),
        # ``None`` (unmeasured) when the planning evidence is not available, never an empty list.
        "audit_reason_codes": planning.get("audit_codes")
        if planning_status == "available"
        else None,
        "planning_evidence_status": planning_status,
        "driver_wall_seconds": round(wall, 3),
        # Real counts from the ledger that booked the job's Gemini calls, else ``None`` + reason.
        **_gemini_edit_fields(gemini_job),
        "claude_job_escalation": claude_job,
        "claude_call_delta": claude_delta,
        # The stored result-gate decision: why a candidate passed, was held for review or failed.
        "result_gate": _result_gate(outputs),
        **files,
    }
    _write_json(
        case_dir / "job.json",
        {**edit_job_document(job, record), "provider_failures": row["provider_failures"]},
    )
    _write_json(case_dir / "terminal.json", row)
    _write_json(
        case_dir / "timing.json",
        {
            # Decision 305.1: each final report's stage timings (``final-N`` attempts).
            "final_reports": [dict(item) for item in outputs.final_reports],
            "driver_wall_seconds": round(wall, 3),
        },
    )
    _write_json(
        case_dir / "calls.json",
        {
            "gemini": {
                "call_record": row["gemini_call_record"],
                "successful_calls": row["gemini_successful_calls"],
                "unfinished_or_failed_calls": row["gemini_unfinished_or_failed_calls"],
                **{key: value for key, value in gemini_job.items() if key != "status"},
            },
            "claude": claude_job,
            "claude_delta": claude_delta,
        },
    )
    if totals.abort_code is None and how == DEADLINE_NOT_TERMINAL:
        totals.abort_code = "job_not_terminal_after_cancel"
    return row


async def run_plan(
    plan: RunPlan,
    *,
    paths: ProjectPaths,
    service: GenerationServiceLike | EditServiceLike,
    claude: CallCounter | None,
    run_id: str,
    environment: Mapping[str, Any],
    plan_sha256: str,
    clock: Clock = time.monotonic,
    sleep: Sleep = asyncio.sleep,
    now: Now = lambda: datetime.now(UTC),
    vlm_arm: VlmArm | None = None,
    gemini: GeminiJobCounter | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run every case in order and write the evidence; return ``(exit_code, summary)``.

    ``gemini`` reads an edit job's Gemini calls from the ledger that booked them; without it the
    edit evidence says ``not_configured`` (never a zero).

    ``vlm_arm`` (decision 412) labels the whole run: one run is one arm, written beside the
    environment before the first case, and a summary never mixes arms. A run without it (an HTTP
    run, whose profile this process does not hold) is ``unlabelled_legacy``, never an arm.
    """

    if _RUN_ID.fullmatch(run_id) is None:
        raise E2EError("run_id_invalid")
    if (plan.edit is not None) != isinstance(service, EditServiceLike):
        # An edit plan runs only on the correction service, a generation plan never does.
        raise E2EError("plan_service_mismatch")
    longest_case = max(len(case.case_id) for case in plan.cases)
    if len(run_id) + 1 + longest_case > MAX_IDEMPOTENCY_KEY_CHARACTERS:
        # The key is ``<run_id>-<case_id>``; the job store refuses a longer one, which would
        # otherwise surface as a refused submission after the first model start.
        raise E2EError("idempotency_key_too_long")
    try:
        root = paths.resolve(plan.output_root, approved_directories={"runs"})
    except ProjectPathError:
        raise E2EError("output_root_refused") from None
    run_dir = root / run_id
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise E2EError("run_directory_exists") from None
    run_dir = paths.resolve(run_dir, approved_directories={"runs"}, require_exists=True)
    started_at = now()
    run_started = clock()
    _write_json(run_dir / "environment.json", {**environment, "started_at": _iso(started_at)})
    if vlm_arm is not None:
        _write_json(run_dir / "vlm-arm.json", vlm_arm.as_record())
    plan_document = {"plan_sha256": plan_sha256, "plan": _plan_document(plan)}
    try:
        plan_bytes = _json_bytes(plan_document)
    except UnicodeEncodeError:
        # Keep the invalid input visible as JSON so the case can refuse it before dispatch.
        plan_bytes = _json_bytes(plan_document, ensure_ascii=True)
    _write_new(run_dir / "plan.json", plan_bytes)
    claude_before = await _claude_snapshot(claude)
    totals = _Totals()
    rows: list[dict[str, Any]] = []
    started_text = _iso(started_at)
    try:
        await _run_cases(
            plan,
            service=service,
            claude=claude,
            gemini=gemini,
            paths=paths,
            run_id=run_id,
            run_dir=run_dir,
            run_started=run_started,
            clock=clock,
            sleep=sleep,
            totals=totals,
            rows=rows,
        )
    except BaseException as error:
        # An unexpected error must not leave a folder that looks like a run that never
        # happened: the rows so far and the paid-call totals are kept, marked incomplete.
        partial = _summary(
            plan,
            run_id=run_id,
            started=started_text,
            finished=_iso(now()),
            wall=clock() - run_started,
            totals=totals,
            rows=rows,
            claude_before=claude_before,
            claude_after={"status": "not_read_after_error"},
            vlm_arm=vlm_arm,
        )
        partial["abort_code"] = "unexpected_error"
        partial["incomplete"] = {"error_class": type(error).__name__}
        _write_json(run_dir / "run-summary.json", partial)
        raise
    summary = _summary(
        plan,
        run_id=run_id,
        started=started_text,
        finished=_iso(now()),
        wall=clock() - run_started,
        totals=totals,
        rows=rows,
        claude_before=claude_before,
        claude_after=await _claude_snapshot(claude),
        vlm_arm=vlm_arm,
    )
    _write_json(run_dir / "run-summary.json", summary)
    summary["run_directory"] = run_dir.relative_to(paths.root).as_posix()
    exit_code = (
        0
        if summary["cases_completed"] == len(rows)
        and totals.abort_code is None
        and summary["arm_conflicts"] == 0
        else 1
    )
    return exit_code, summary


async def _run_cases(
    plan: RunPlan,
    *,
    service: GenerationServiceLike | EditServiceLike,
    claude: CallCounter | None,
    gemini: GeminiJobCounter | None,
    paths: ProjectPaths,
    run_id: str,
    run_dir: Path,
    run_started: float,
    clock: Clock,
    sleep: Sleep,
    totals: _Totals,
    rows: list[dict[str, Any]],
) -> None:
    ran_any = False
    for case in plan.cases:
        skip: str | None = None
        if totals.abort_code is not None:
            skip = "skipped_after_abort"
        elif case.may_generate_in_cloud and (
            case.n is None or plan.gemini_success_budget - totals.gemini_successes < case.n
        ):
            skip = "skipped_gemini_budget"
        elif plan.run_deadline_seconds - (clock() - run_started) <= 0:
            skip = "skipped_run_deadline"
        if skip is None and ran_any and plan.inter_job_cooldown_seconds > 0:
            await sleep(plan.inter_job_cooldown_seconds)
            if plan.run_deadline_seconds - (clock() - run_started) <= 0:
                skip = "skipped_run_deadline"
        if skip is not None:
            row = _skipped(case, skip)
            (run_dir / case.case_id).mkdir()
            _write_json(run_dir / case.case_id / "terminal.json", row)
            rows.append(row)
            continue
        remaining_run = plan.run_deadline_seconds - (clock() - run_started)
        ran_any = True
        limit_seconds = min(plan.job_deadline_seconds, remaining_run)
        deadline_kind = (
            JOB_DEADLINE_SCOPE if remaining_run >= plan.job_deadline_seconds else RUN_DEADLINE_SCOPE
        )
        if isinstance(case, EditCaseSpec):
            if not isinstance(service, EditServiceLike) or plan.edit is None:
                raise E2EError("plan_service_mismatch")
            row = await _run_edit_case(
                case,
                service=service,
                settings=plan.edit,
                paths=paths,
                plan=plan,
                claude=claude,
                gemini=gemini,
                run_id=run_id,
                run_dir=run_dir,
                limit_seconds=limit_seconds,
                deadline_kind=deadline_kind,
                clock=clock,
                sleep=sleep,
                totals=totals,
            )
        else:
            if isinstance(service, EditServiceLike):
                raise E2EError("plan_service_mismatch")
            row = await _run_case(
                case,
                service=service,
                paths=paths,
                plan=plan,
                claude=claude,
                run_id=run_id,
                run_dir=run_dir,
                limit_seconds=limit_seconds,
                deadline_kind=deadline_kind,
                clock=clock,
                sleep=sleep,
                totals=totals,
            )
        rows.append(row)


def _summary(
    plan: RunPlan,
    *,
    run_id: str,
    started: str,
    finished: str,
    wall: float,
    totals: _Totals,
    rows: list[dict[str, Any]],
    claude_before: dict[str, Any],
    claude_after: dict[str, Any],
    vlm_arm: VlmArm | None = None,
) -> dict[str, Any]:
    label = ARM_UNLABELLED if vlm_arm is None else vlm_arm.arm
    stamped: list[dict[str, Any]] = []
    conflicts = 0
    for row in rows:
        if row.get("vlm_arm", label) != label:
            # One run is one arm: a row of another arm never joins this summary.
            raise E2EError("run_mixed_arms")
        # The row's label is the route that planned it (planner attribution), not the profile's.
        row_label, conflict = (label, None) if vlm_arm is None else row_arm_label(vlm_arm, row)
        conflicts += conflict is not None
        stamped.append(
            {**row, "vlm_arm": row_label, **({"vlm_arm_conflict": conflict} if conflict else {})}
        )
    rows = stamped
    return {
        "run_id": run_id,
        "vlm_arm": {"arm": ARM_UNLABELLED} if vlm_arm is None else vlm_arm.as_record(),
        # A failed job stays in its arm's denominator: cases_total counts every row.
        "arm_conflicts": conflicts,
        "registered_set": plan.registered_set,
        "started_at": started,
        "finished_at": finished,
        "driver_wall_seconds": round(wall, 3),
        "abort_code": totals.abort_code,
        "cases": rows,
        "cases_total": len(rows),
        "cases_completed": sum(1 for row in rows if row["status"] == "completed"),
        "gemini": (
            _edit_gemini_summary(plan, rows)
            if plan.edit is not None
            else {
                "success_budget": plan.gemini_success_budget,
                "successful_calls": totals.gemini_successes,
                "remaining": max(0, plan.gemini_success_budget - totals.gemini_successes),
                "unfinished_or_failed_calls_not_counted": totals.gemini_unfinished,
            }
        ),
        "claude": {"before": claude_before, "after": claude_after},
        # Counts reconcile with `cases`: by_provider plus unattributed equals cases_total.
        "planner_attribution": summarize_attributions(
            row.get("planner_attribution") for row in rows
        ),
        # The user judges the registered R3-E2E criteria; the driver never accepts quality.
        "quality": {"judged": False, "judge": "user", "criteria": plan.registered_set},
    }


def _case_document(case: CaseSpec | EditCaseSpec) -> dict[str, Any]:
    if isinstance(case, EditCaseSpec):
        return {
            "case_id": case.case_id,
            "prompt": case.prompt,
            "source_image": case.source_image,
            "source_sha256": case.source_sha256,
        }
    document: dict[str, Any] = {
        "case_id": case.case_id,
        "prompt": case.prompt,
        "n": case.n,
        "generator_id": case.generator_id,
        "seed": case.seed,
        "allow_cloud": case.allow_cloud,
        "aspect_ratio": case.aspect_ratio,
        "size": case.size,
    }
    if case.input_image is None:
        return document
    # An image case records which images go out (project path and digest) and, of the prompt, the
    # digest only. A file whose bytes no longer match stops the case before anything is sent.
    del document["prompt"]
    source = asdict(case.input_image)
    return {
        **document,
        "prompt_sha256": hashlib.sha256(
            case.prompt.encode("utf-8", errors="surrogatepass")
        ).hexdigest(),
        "input_image": {key: source[key] for key in sorted(_INPUT_IMAGE_KEYS)},
        "user_references": [asdict(item) for item in case.user_references],
        **({} if case.keep_unchanged is None else {_RESTORE_KEY: case.keep_unchanged}),
    }


def _plan_document(plan: RunPlan) -> dict[str, Any]:
    """The validated plan as ``parse_plan`` reads it back (same schema, same fields); a case with
    images is a record only: it holds the prompt's digest, so it cannot be run again."""

    document: dict[str, Any] = {
        "schema": PLAN_SCHEMA if plan.edit is None else EDIT_PLAN_SCHEMA,
        "registered_set": plan.registered_set,
        "output_root": plan.output_root,
        "job_deadline_seconds": plan.job_deadline_seconds,
        "run_deadline_seconds": plan.run_deadline_seconds,
        "cancel_grace_seconds": plan.cancel_grace_seconds,
        "poll_interval_seconds": plan.poll_interval_seconds,
        "inter_job_cooldown_seconds": plan.inter_job_cooldown_seconds,
        "cases": [_case_document(case) for case in plan.cases],
    }
    if plan.edit is None:
        document["gemini_success_budget"] = plan.gemini_success_budget
    else:
        document["provider_profile_id"] = plan.edit.provider_profile_id
        document["policy"] = plan.edit.policy.model_dump(include={*_EDIT_POLICY_KEYS, _RESTORE_KEY})
    return document


# --- production wiring -----------------------------------------------------------------


def probe_gpu(timeout_seconds: float) -> list[str] | None:
    """Best-effort ``nvidia-smi`` inventory (name, memory, driver); ``None`` when absent."""

    try:
        completed = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def environment_document(
    resolved: ResolvedRuntimeSettings,
    *,
    config_path: Path,
    config_sha256: str,
    runtime_config_sha256: str,
    gpu: Sequence[str] | None,
    methods: Mapping[str, str],
    generation_service: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    import image_correction

    return {
        "python": sys.version,
        "platform": platform.platform(),
        "sys_prefix": Path(sys.prefix).as_posix(),
        "image_correction_origin": Path(image_correction.__file__).resolve().as_posix(),
        "project_root": resolved.project_paths.root.as_posix(),
        "pythonnousersite": os.environ.get("PYTHONNOUSERSITE"),
        "pythondontwritebytecode": os.environ.get("PYTHONDONTWRITEBYTECODE"),
        "config": config_path.as_posix(),
        "config_file_sha256": config_sha256,
        "runtime_config_sha256": runtime_config_sha256,
        "gpu": None if gpu is None else list(gpu),
        "driver_pid": os.getpid(),
        # How the service was reached; HTTP mode binds the endpoint and the server's identity.
        "generation_service": dict(generation_service or {"mode": "in_process"}),
        # Decision 305: the speed-versus-certainty methods of this profile, read from the same
        # validated settings that ``runtime_config_sha256`` binds (method_comparison.py).
        "methods": dict(methods),
    }


class ClaudeLedgerCounter:
    """``CallCounter`` over the project's Claude call ledger (read-only queries).

    With ``arm_decision`` (decision 412) the snapshot also reads that window's ceiling and the
    calls it counts, so a run's evidence shows how much of the 40 it spent.
    """

    def __init__(self, ledger: Any, budget: Any = None, arm_decision: str | None = None) -> None:
        self._ledger = ledger
        self._budget = budget
        self._arm_decision = arm_decision

    def usd(self) -> Mapping[str, Any]:
        if self._budget is None:
            return {"status": "not_configured"}
        return dict(self._ledger.usd_status(self._budget).as_record())

    def snapshot(self) -> Mapping[str, int]:
        merged: dict[str, int] = dict(self._ledger.counts())
        merged.update(
            {f"escalation_{key}": value for key, value in self._ledger.escalation_counts().items()}
        )
        if self._arm_decision is not None:
            window = self._ledger.arm_window_status(self._arm_decision)
            merged["arm_window_used"] = 0 if window is None else window.used
            if window is not None:
                # An explicit no-limit window (decision 457) has no ceiling to print: the
                # snapshot holds integers only, so it carries a flag instead.
                if window.ceiling is None:
                    merged["arm_window_unlimited"] = 1
                else:
                    merged["arm_window_ceiling"] = window.ceiling
        return merged

    def job(self, job_id: str) -> Mapping[str, int]:
        return dict(self._ledger.escalation_counts(job_id))


def _require_project_environment(paths: ProjectPaths) -> None:
    try:
        expected = paths.resolve(".venv", approved_directories={".venv"}, require_exists=True)
    except ProjectPathError:
        raise E2EError("project_venv_missing") from None
    if Path(sys.prefix).resolve() != expected:
        raise E2EError("not_running_in_project_venv")


def _mode_document(
    settings: GenerationHttpClientSettings,
    identity: Mapping[str, Any],
    *,
    client_config: str,
    client_config_sha256: str,
    local_runtime_sha256: str,
) -> dict[str, Any]:
    return {
        "mode": "http",
        "contract": identity["contract"],
        "base_url": settings.base_url,
        "authenticated": settings.api_key_file is not None,
        "client_config": client_config,
        "client_config_sha256": client_config_sha256,
        "service_id": identity["service_id"],
        "server_runtime_config_sha256": identity["config_sha256"],
        "local_runtime_config_sha256": local_runtime_sha256,
        "profile_digest_match": identity["config_sha256"] == local_runtime_sha256,
        "correction_mode": identity["correction_mode"],
        "correction_provider_profile_id": identity["correction_provider_profile_id"],
    }


async def _start_http_service(
    resolved: ResolvedRuntimeSettings,
    paths: ProjectPaths,
    client_path: Path,
    *,
    runtime_sha256: str,
    correction: Any,
) -> tuple[HttpGenerationService, GenerationHttpClientSettings, dict[str, Any]]:
    """Open the HTTP service and bind it to this run's profile; no fallback on any failure."""

    try:
        resolved_client = paths.resolve(
            client_path, approved_directories={"configs"}, require_exists=True
        )
        settings = load_generation_http_client_settings(paths, client_path)
    except (ConfigurationError, ProjectPathError):
        raise E2EError("service_client_config_invalid") from None
    try:
        service = HttpGenerationService.from_resolved(settings, resolved)
    except GenerationHttpClientError as error:
        raise E2EError(error.code) from None
    except OutboundTlsError:
        raise E2EError("service_client_tls_invalid") from None
    try:
        reported = await service.start()
    except GenerationHttpClientError as error:
        raise E2EError(error.code) from None
    except GenerationPipelineError as error:
        raise E2EError(error.code) from None
    try:
        identity = reported.document()
        if identity["config_sha256"] != runtime_sha256:
            # The server runs another profile than the one this run's evidence would name.
            raise E2EError("server_profile_mismatch")
        if identity["correction_mode"] != getattr(correction, "mode", None) or identity[
            "correction_provider_profile_id"
        ] != getattr(correction, "provider_profile_id", None):
            raise E2EError("server_correction_mismatch")
        document = _mode_document(
            settings,
            identity,
            client_config=resolved_client.relative_to(paths.root).as_posix(),
            client_config_sha256=hashlib.sha256(resolved_client.read_bytes()).hexdigest(),
            local_runtime_sha256=runtime_sha256,
        )
    except BaseException:
        await service.aclose()
        raise
    return service, settings, document


async def _run_http(
    resolved: ResolvedRuntimeSettings,
    paths: ProjectPaths,
    plan: RunPlan,
    plan_sha256: str,
    run_id: str,
    client_path: Path,
    *,
    gpu_probe_timeout_seconds: float,
    correction: Any,
    config_path: Path,
    config_sha256: str,
    runtime_sha256: str,
    methods: Mapping[str, str],
) -> tuple[int, dict[str, Any]]:
    """HTTP mode: the service is a running ``correction-serve``; this process loads no model.

    The Claude ledger is the server's, so no counter is read here (the evidence says
    ``not_configured``); each job record still carries its own paid-call counts."""

    service, settings, mode = await _start_http_service(
        resolved, paths, client_path, runtime_sha256=runtime_sha256, correction=correction
    )
    try:
        # Only a loopback server shares this host's GPU.
        gpu = (
            await asyncio.to_thread(probe_gpu, gpu_probe_timeout_seconds)
            if loopback_endpoint(settings.base_url)
            else None
        )
        environment = environment_document(
            resolved,
            config_path=config_path,
            config_sha256=config_sha256,
            runtime_config_sha256=runtime_sha256,
            gpu=gpu,
            methods=methods,
            generation_service=mode,
        )
        return await run_plan(
            plan,
            paths=paths,
            service=service,
            claude=None,
            run_id=run_id,
            environment=environment,
            plan_sha256=plan_sha256,
            # The server runs this profile (the digest was checked above), so it runs this arm.
            vlm_arm=vlm_arm_from_settings(resolved.settings, generation=True),
        )
    finally:
        await service.aclose()


def _claude_counter(resolved: ResolvedRuntimeSettings) -> CallCounter | None:
    from image_correction.claude_call_ledger import ClaudeCallLedger

    claude_settings = resolved.settings.claude
    if claude_settings is None or not claude_settings.enabled:
        return None
    if resolved.settings.named_edit_verification is not None:
        return NamedEditLedgerCounter(resolved)
    return ClaudeLedgerCounter(
        ClaudeCallLedger(resolved.project_paths, claude_settings.ledger),
        claude_settings.escalation.budget,
        claude_settings.escalation.primary_vlm_arm.authorizing_decision,
    )


class NamedEditLedgerCounter:
    """Observe named edit attempts without initializing a ledger."""

    def __init__(self, resolved: ResolvedRuntimeSettings) -> None:
        from image_correction.claude_settings import normalized_ledger_path

        claude = resolved.settings.claude
        assert claude is not None
        self._settings = claude.ledger
        self._path = resolved.project_paths.resolve(
            normalized_ledger_path(claude.ledger.path), approved_directories={"runs"}
        )

    def snapshot(self) -> Mapping[str, int]:
        from image_correction.claude_call_ledger import read_named_edit_counts

        return read_named_edit_counts(self._path, self._settings)

    def job(self, job_id: str) -> Mapping[str, int]:
        # Slot ids are hashed from window, arm and case, not from a job id, and a slot's lifetime
        # spans several run ids: no per-job count exists. Say so; ``claude_call_delta`` carries
        # the case's real before/after difference.
        raise CallCountUnmeasuredError("named_edit_slots_are_arm_wide")


class GeminiVlmLedgerCounter:
    """``GeminiJobCounter`` over the profile's Gemini VLM call ledger (read-only ``mode=ro``).

    Every row of the ledger names its job and stage, so a job's calls are counted exactly as the
    ledger admitted them. A ledger file that is absent or unreadable is ``unmeasured``: the reader
    never creates the file and never reports a zero it could not read.
    """

    def __init__(self, paths: ProjectPaths, block: Any) -> None:
        self._settings = block.ledger
        self._path = paths.resolve(
            str(block.ledger.path).replace("\\", "/"), approved_directories={"runs", ".tmp"}
        )

    def job(self, job_id: str) -> Mapping[str, int]:
        if not self._path.exists():
            raise CallCountUnmeasuredError("gemini_ledger_file_absent")
        driver = SqliteDriver(self._settings.sqlite_policy())
        try:
            with closing(
                driver.connect(
                    f"{self._path.as_uri()}?mode=ro",
                    uri=True,
                    timeout=bounded_wait(milliseconds_to_seconds(self._settings.busy_timeout_ms)),
                )
            ) as connection:
                rows = connection.execute(
                    "SELECT stage, state, COUNT(*) FROM gemini_vlm_reservations WHERE job_id=? "
                    "GROUP BY stage, state",
                    (job_id,),
                ).fetchall()
        except driver.Error:
            raise CallCountUnmeasuredError("gemini_ledger_unreadable") from None
        return {f"{stage}.{state}": int(total) for stage, state, total in rows}


def _gemini_counter(resolved: ResolvedRuntimeSettings) -> GeminiJobCounter | None:
    block = getattr(resolved.settings, "gemini_vlm", None)
    if block is None or not block.enabled:
        return None
    return GeminiVlmLedgerCounter(resolved.project_paths, block)


def edit_cloud_permitted(settings: Any) -> bool:
    """Fail-closed allowlist: may an edit plan carry ``allow_cloud: true`` on this profile?

    The rules live in ``provider_windows.edit_cloud_refusal`` (decisions 526, 527): a provider
    window the profile declares, ledgers and grants the edit planner to, and every other hosted
    surface owned by a provider whose adapter and window grant its role. Any provider (Claude
    today; Gemini is the closed ``edit_provider_unsupported`` refusal until it has an adapter) opens
    it by profile values; nothing here names one.
    """

    return edit_cloud_refusal(settings) is None


def require_edit_cloud_permission(settings: Any, plan: RunPlan) -> None:
    """Authorize an edit plan's ``allow_cloud`` against the loaded profile, or refuse the run."""

    if plan.edit is None or not plan.edit.policy.allow_cloud:
        return
    reason = edit_cloud_refusal(settings)
    if reason is not None:
        raise E2EError("plan_cloud_edit_unsupported", reason=reason)


def _require_edit_profile(
    resolved: ResolvedRuntimeSettings,
    service_client: Path | None,
    plan: RunPlan,
    *,
    planner_slots: list[dict[str, object]] | None = None,
) -> None:
    """An edit plan runs the profile's correction service in this process, automatically."""

    if service_client is not None:
        # The generation-jobs client has no edit route; never a silent switch of service.
        raise E2EError("edit_plan_needs_in_process")
    correction = resolved.settings.correction
    if correction is None or not correction.service.enabled:
        raise E2EError("correction_service_disabled")
    pipeline = resolved.settings.generation_pipeline
    if pipeline is not None and pipeline.enabled:
        # Such a profile composes the generation service too; edit runs use a correction one.
        raise E2EError("edit_plan_needs_correction_profile")
    if correction.review.mode != "automatic":
        # A review pause would end every case unverified; only an automatic pass is measured.
        raise E2EError("edit_review_mode_not_automatic")
    block = getattr(resolved.settings, "named_edit_verification", None)
    if block is None:
        require_edit_cloud_permission(resolved.settings, plan)
        return
    from image_correction.claude_call_ledger import (
        ClaudeNamedEditSlotReservedError,
        read_ledger_call_ids,
    )
    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.named_edit_manifest import read_edit_artifact
    from image_correction.named_edit_verification import (
        admit_edit_source,
        named_edit_call_id,
        named_edit_planner_normal_index,
    )

    if plan.edit is None or plan.edit.provider_profile_id != block.editor_route:
        raise E2EError("named_edit_route_refused")
    claude = resolved.settings.claude
    assert claude is not None
    held: frozenset[str] = frozenset()
    if claude.roles.planner_primary.enabled:
        try:
            ledger_path = resolved.project_paths.resolve(
                block.window.ledger_path, approved_directories={"runs"}
            )
            held = read_ledger_call_ids(ledger_path, claude.ledger)
        except (OSError, RuntimeError, ValueError):
            raise E2EError("named_edit_slot_check_failed") from None
    for case in plan.cases:
        if not isinstance(case, EditCaseSpec):
            raise E2EError("named_edit_case_refused")
        try:
            source = read_edit_artifact(
                resolved.project_paths,
                case.source_image,
                {"data"},
                correction.service.max_image_bytes,
            )
            binding = admit_edit_source(
                resolved,
                arm="flux",
                owner=case.case_id,
                allow_cloud=plan.edit.policy.allow_cloud,
                source=source,
                original_prompt=case.prompt,
                case_id=case.case_id,
                source_path=case.source_image,
            )
        except (ClaudeSetupError, OSError, ValueError):
            raise E2EError("named_edit_case_refused") from None
        if not claude.roles.planner_primary.enabled:
            continue
        grants = binding.job.planner_rerun_grants
        current = named_edit_call_id(
            binding, "planner", named_edit_planner_normal_index(len(grants)), None
        )
        if planner_slots is not None:
            normal_slots = []
            for generation, decision in enumerate((None, *grants)):
                index = named_edit_planner_normal_index(generation)
                slot_id = named_edit_call_id(binding, "planner", index, None)
                normal_slots.append(
                    {
                        "generation": generation,
                        "grant_id": decision,
                        "status": "spent" if slot_id in held else "free",
                    }
                )
            planner_slots.append({"case_id": case.case_id, "normal_slots": normal_slots})
        if current in held:
            raise E2EError(ClaudeNamedEditSlotReservedError.code)


async def _run_edit_live(
    resolved: ResolvedRuntimeSettings,
    paths: ProjectPaths,
    plan: RunPlan,
    plan_sha256: str,
    run_id: str,
    *,
    environment: Mapping[str, Any],
) -> tuple[int, dict[str, Any]]:
    """Edit plan: this host's correction composition, started through its own lifespan.

    The driver owns the correction store for the run (recovery resumes its open jobs), so no
    ``correction-serve`` may use the same store meanwhile."""

    from image_correction.correction_production import CorrectionProductionError
    from image_correction.edit_e2e_service import CorrectionEditService

    try:
        service = CorrectionEditService.from_resolved(resolved)
    except CorrectionProductionError:
        # The class name only: a message may carry a path or a provider detail.
        raise E2EError("correction_composition_refused") from None
    except EditServiceError as error:
        raise E2EError(error.code) from None
    await service.start()
    try:
        return await run_plan(
            plan,
            paths=paths,
            service=service,
            claude=_claude_counter(resolved),
            gemini=_gemini_counter(resolved),
            run_id=run_id,
            environment=environment,
            plan_sha256=plan_sha256,
            vlm_arm=vlm_arm_from_settings(resolved.settings),
        )
    finally:
        await service.aclose()


async def run_live(
    *,
    project_root: Path,
    config_path: Path,
    plan_path: Path,
    run_id: str,
    gpu_probe_timeout_seconds: float,
    require_venv: bool = True,
    service_client: Path | None = None,
    source_approval: Path | None = None,
    approved_subset: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Run the plan against the real generation service and always close everything.

    Without ``service_client`` the service starts in this process; with it, the driver talks to
    a running ``correction-serve`` over HTTP and never starts a model. ``source_approval`` (the
    user's approval of the edit sources, decision 485) is checked against an edit plan before
    any service starts; the command line makes it mandatory for an edit plan.
    ``approved_subset`` lets a derived plan name only the first cases of the approved set."""

    gpu_probe_timeout_seconds = _number(
        gpu_probe_timeout_seconds, "gpu_probe_timeout_invalid", low=0.0, allow_low=False
    )
    resolved = load_runtime_settings(config_path, project_root)
    paths = resolved.project_paths
    if require_venv:
        _require_project_environment(paths)
    plan, plan_sha256 = read_plan(paths, plan_path)
    approval_sha256: str | None = None
    block = getattr(resolved.settings, "named_edit_verification", None)
    if block is not None and (source_approval is not None or approved_subset):
        raise E2EError("named_edit_uses_profile_approvals")
    if source_approval is not None:
        approval_sha256 = check_source_approval(
            paths, plan, source_approval, allow_subset=approved_subset
        )
    pipeline = resolved.settings.generation_pipeline
    correction: Any = None
    if plan.edit is not None:
        _require_edit_profile(resolved, service_client, plan)
    else:
        if pipeline is None or not pipeline.enabled:
            raise E2EError("generation_pipeline_disabled")
        if pipeline.acceptance.selection != "automatic":
            # A manual wait needs a live service; this process would end it as a restart does.
            raise E2EError("manual_selection_needs_the_service")
        correction = getattr(pipeline, "correction", None)
        if service_client is None and getattr(correction, "mode", None) == "after_generation":
            # Only the service process hosts the correction application; never a silent "off".
            raise E2EError("correction_requires_http_mode")
    # Imported late: these modules pull the model stacks, which a plan check never needs.
    from image_correction.reviewed_authorizations import runtime_config_sha256

    resolved_config = paths.resolve(
        config_path, approved_directories={"configs"}, require_exists=True
    )
    config_sha256 = hashlib.sha256(resolved_config.read_bytes()).hexdigest()
    runtime_sha256 = runtime_config_sha256(resolved)
    methods = method_labels(resolved.settings)
    if plan.edit is not None:
        return await _run_edit_live(
            resolved,
            paths,
            plan,
            plan_sha256,
            run_id,
            environment={
                **environment_document(
                    resolved,
                    config_path=resolved_config.relative_to(paths.root),
                    config_sha256=config_sha256,
                    runtime_config_sha256=runtime_sha256,
                    gpu=await asyncio.to_thread(probe_gpu, gpu_probe_timeout_seconds),
                    methods=methods,
                ),
                "source_approval_sha256": approval_sha256,
                **(
                    {
                        "named_edit_manifest_sha256": block.manifest.sha256,
                        "named_edit_approval_sha256": [pin.sha256 for pin in block.approvals],
                        "named_edit_window": block.window.reader_window,
                    }
                    if block is not None
                    else {}
                ),
            },
        )
    if service_client is not None:
        return await _run_http(
            resolved,
            paths,
            plan,
            plan_sha256,
            run_id,
            service_client,
            correction=correction,
            gpu_probe_timeout_seconds=gpu_probe_timeout_seconds,
            config_path=resolved_config.relative_to(paths.root),
            config_sha256=config_sha256,
            runtime_sha256=runtime_sha256,
            methods=methods,
        )
    from image_correction.generation_pipeline_runtime import generation_service_from_runtime
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings

    counter = _claude_counter(resolved)
    environment = environment_document(
        resolved,
        config_path=resolved_config.relative_to(paths.root),
        config_sha256=config_sha256,
        runtime_config_sha256=runtime_sha256,
        gpu=await asyncio.to_thread(probe_gpu, gpu_probe_timeout_seconds),
        methods=methods,
    )
    runtime = requirement_audit_runtime_from_settings(resolved)
    try:
        try:
            service = generation_service_from_runtime(
                resolved, requirement_runtime=runtime, config_sha256=runtime_sha256
            )
        except StageFailureError as error:
            # e.g. correction_not_wired: generate-then-correct needs the service process.
            raise E2EError(error.code) from None
        if service is None:
            raise E2EError("generation_pipeline_disabled")
        await service.start()
        try:
            return await run_plan(
                plan,
                paths=paths,
                service=service,
                claude=counter,
                run_id=run_id,
                environment=environment,
                plan_sha256=plan_sha256,
                vlm_arm=vlm_arm_from_settings(resolved.settings, generation=True),
            )
        finally:
            await service.aclose()
    finally:
        runtime.close()


def _previous_job_gate() -> Any:
    """The sibling gate module (scripts are self-contained: import by package or sibling path)."""

    if TYPE_CHECKING or __package__:
        from . import previous_job_gate as module
    else:
        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import previous_job_gate as module  # type: ignore[no-redef]
    return module


def verdict_gate_refusal(
    paths: ProjectPaths, gate_config: Path, *, output_root: str, run_id: str, runtime_profile: Path
) -> None:
    """S08 and S25 (T-AUDIT-GATES): refuse a run while an earlier job lacks its PM verdict.

    Also refuses a latest generation attempt that sent no reference without an allowed reason when
    the upcoming profile has retrieval on. Reads records only; prints the report on stderr.
    """

    try:
        config = paths.resolve(gate_config, approved_directories={"configs"}, require_exists=True)
    except ProjectPathError:
        raise E2EError("verdict_gate_binding_refused") from None
    try:
        report = _previous_job_gate().enforce(
            paths.root,
            config,
            output_root=output_root,
            run_id=run_id,
            runtime_profile=runtime_profile,
        )
    except ValueError as error:  # the gate's ToolError: bad config, unsafe path, too many jobs
        raise E2EError("verdict_gate_unusable", reason=str(error)) from None
    if report["verdict"] != "PASS":
        # The closed code of the first finding; the full report is on stderr.
        raise E2EError("verdict_gate_refused", reason=str(report["failures"][0]["code"]))


def _preflight_refusal(args: argparse.Namespace, run_id: str) -> None:
    """Step 1 of every GPU run (decision 337(2)): the CPU preflight, before any service start."""

    paths = ProjectPaths(args.project_root)
    plan, _ = read_plan(paths, args.plan)
    resolved = load_runtime_settings(args.config, paths.root) if plan.edit is not None else None
    named_edit = resolved is not None and resolved.settings.named_edit_verification is not None
    if named_edit:
        assert resolved is not None
        if args.source_approval is not None or args.approved_subset:
            raise E2EError("named_edit_uses_profile_approvals")
        _require_edit_profile(resolved, args.service_client, plan)
    elif plan.edit is not None and args.source_approval is None:
        # Decision 485: an edit plan runs only on sources the user approved.
        raise E2EError("source_approval_required")
    if plan.edit is None and args.source_approval is not None:
        raise E2EError("source_approval_unexpected")
    if args.approved_subset and args.source_approval is None:
        raise E2EError("approved_subset_needs_source_approval")
    if args.source_approval is not None:
        check_source_approval(paths, plan, args.source_approval, allow_subset=args.approved_subset)
    try:
        profile = paths.resolve(args.config, approved_directories={"configs"}, require_exists=True)
        run_dir = paths.resolve(plan.output_root, approved_directories={"runs"}) / run_id
    except ProjectPathError:
        raise E2EError("preflight_binding_refused") from None
    verdict_gate_refusal(
        paths,
        args.verdict_gate,
        output_root=plan.output_root,
        run_id=run_id,
        runtime_profile=profile,
    )
    refused = enforce_preflight(
        paths.root,
        args.preflight_profile,
        RunBinding(
            "r3_e2e_generation",
            (profile.relative_to(paths.root).as_posix(),),
            (run_dir.relative_to(paths.root).as_posix(),),
        ),
    )
    if refused is not None:
        raise E2EError("gpu_preflight_failed")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run an R3-E2E generation or edit plan (live).")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="runtime profile under configs/")
    parser.add_argument("--plan", type=Path, required=True, help="generation or edit plan JSON")
    parser.add_argument("--gpu-probe-timeout-seconds", type=float)
    parser.add_argument("--run-id", default=None, help="evidence folder name (default: UTC stamp)")
    parser.add_argument(
        "--service-client",
        type=Path,
        default=None,
        help=(
            "HTTP mode: client configuration under configs/ for a running correction-serve "
            "(required for a profile with correction.mode: after_generation)"
        ),
    )
    parser.add_argument(
        "--source-approval",
        type=Path,
        default=None,
        help=(
            "required for an edit plan: the user's source approval "
            "(r3-e2e-edit-source-approval/1) under data/ or runs/; refused for a generation plan"
        ),
    )
    parser.add_argument(
        "--approved-subset",
        action="store_true",
        help=(
            "an edit plan may name only the first cases of the approved set (a derived "
            "experiment-arm plan, decision 505); each named case must still match its approval"
        ),
    )
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="required: the run starts real model stages and may call paid services",
    )
    parser.add_argument(
        "--verdict-gate",
        type=Path,
        help=(
            "verdict-gate YAML under configs/ (configs/evaluation/r3-verdict-gate.example.yaml): "
            "the run is refused while an earlier job has no PM verdict (S08) or sent no "
            "reference without an allowed reason (S25)"
        ),
    )
    parser.add_argument(
        "--check-named-edit-slots",
        action="store_true",
        help="Check registered edit source and planner slots before starting services.",
    )
    add_preflight_argument(parser, required=False)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    planner_slots: list[dict[str, object]] = []
    try:
        if args.check_named_edit_slots:
            paths = ProjectPaths(args.project_root)
            plan, _ = read_plan(paths, args.plan)
            resolved = load_runtime_settings(args.config, paths.root)
            if plan.edit is None or resolved.settings.named_edit_verification is None:
                raise E2EError("named_edit_profile_required")
            if args.source_approval is not None or args.approved_subset:
                raise E2EError("named_edit_uses_profile_approvals")
            _require_edit_profile(resolved, args.service_client, plan, planner_slots=planner_slots)
            print(json.dumps({"status": "ready", "planner_slots": planner_slots}))
            return 0
        if not args.confirm_live:
            raise E2EError("confirm_live_required")
        if (
            args.gpu_probe_timeout_seconds is None
            or args.verdict_gate is None
            or args.preflight_profile is None
        ):
            raise E2EError("live_preflight_arguments_required")
        run_id = args.run_id or datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        _preflight_refusal(args, run_id)
        code, summary = asyncio.run(
            run_live(
                project_root=args.project_root,
                config_path=args.config,
                plan_path=args.plan,
                run_id=run_id,
                gpu_probe_timeout_seconds=args.gpu_probe_timeout_seconds,
                service_client=args.service_client,
                source_approval=args.source_approval,
                approved_subset=args.approved_subset,
            )
        )
    except E2EError as error:
        failure: dict[str, object] = {"status": "failed", "reason": error.code}
        if error.reason is not None:
            # The closed rung of the refusal (e.g. the edit-cloud gate), beside the stable code.
            failure["detail"] = error.reason
        if planner_slots:
            failure["planner_slots"] = planner_slots
        print(json.dumps(failure))
        return 2
    except (ConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "generation_e2e_setup"}))
        return 2
    except RuntimeError as error:
        # e.g. GenerationJobStoreError or GenerationPipelineError from the service: the class
        # name only, as a message may carry a path or provider text.
        print(json.dumps({"status": "error", "error_class": type(error).__name__}))
        return 3
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
