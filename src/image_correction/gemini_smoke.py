"""Bounded create-only live qualification for Gemini Flash Lite image editing."""

from __future__ import annotations

import asyncio
import base64
import contextvars
import hashlib
import json
import os
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Self

from google import genai
from google.genai import types
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.config import SqliteRuntimeIdentity
from image_correction.editor_contracts import (
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorResult,
    EditRequest,
    MaskTransport,
)
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiCallLedger,
    GeminiCallRole,
)
from image_correction.gemini_client_pin import pinned_gemini_client_from_options
from image_correction.gemini_editor import (
    GEMINI_BACKEND_ID,
    GEMINI_RUNTIME_REVISION,
    GeminiEditorAdapter,
    gemini_adapter_settings_from_runtime,
    gemini_editor_capabilities_from_settings,
)
from image_correction.gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_reviewed_evidence_identity,
)
from image_correction.image_headers import validate_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPathError, resolve_project_path
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from image_correction.secrets import SecretLoader
from image_correction.sqlite_driver import SqliteDriver, SqlitePolicy, SqliteSetupError

_REPORT_NAME = "gemini-flash-lite-live-qualification.json"
_DIAGNOSTIC_REPORT_NAME = "gemini-flash-lite-live-diagnostic.json"
_FAILURE_REPORT_NAME = "gemini-flash-lite-live-qualification-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_CASE_ID = re.compile(r"^[a-z][a-z0-9-]{0,127}$")
_ACTIVE_CASE: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "gemini_live_case", default=None
)


class GeminiLiveSmokeError(RuntimeError):
    """Redacted live-harness failure safe for CLI reporting."""


@dataclass(frozen=True, slots=True)
class GeminiQualificationCase:
    """One reviewed request in a bounded qualification subset."""

    case_id: str
    variant: Literal["instruction_only_ab", "soft_guide_ab", "standard"]
    request: EditRequest

    def __post_init__(self) -> None:
        if not _CASE_ID.fullmatch(self.case_id) or not isinstance(self.request, EditRequest):
            raise ValueError("Gemini qualification case is invalid")


class _EvidenceModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class GeminiCandidateEvidence(_EvidenceModel):
    image_id: str = Field(min_length=1, max_length=128)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    byte_count: StrictInt = Field(ge=1)
    media_type: Literal["image/jpeg"]
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    output_file: str = Field(pattern=r"^candidate-[a-z][a-z0-9-]{0,127}\.jpg$")
    raw_candidate_retained: Literal[True]
    client_postprocessing: Literal["none"]


class GeminiCallEvidence(_EvidenceModel):
    case_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,127}$")
    variant: Literal["instruction_only_ab", "soft_guide_ab", "standard"]
    request_id: str = Field(min_length=1, max_length=128)
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mask_transport: Literal["none", "visual_hint"]
    attempt_number: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    provider_started_monotonic: StrictFloat = Field(ge=0)
    provider_ended_monotonic: StrictFloat = Field(ge=0)
    provider_response_id: str | None = Field(default=None, max_length=128)
    result_status: Literal[
        "completed",
        "unsupported",
        "failed",
        "cancelled",
        "timed_out",
        "provider_blocked",
    ]
    reason_codes: tuple[str, ...] = Field(max_length=64)
    async_client_closed: StrictBool
    sync_client_closed: StrictBool
    candidate: GeminiCandidateEvidence | None = None

    @model_validator(mode="after")
    def validate_call(self) -> Self:
        if self.provider_ended_monotonic < self.provider_started_monotonic:
            raise ValueError("Gemini provider timing is invalid")
        if (self.result_status == "completed") != (self.candidate is not None):
            raise ValueError("Gemini candidate evidence does not match its result")
        if self.result_status == "completed" and self.reason_codes:
            raise ValueError("completed Gemini result cannot have a failure reason")
        if self.result_status != "completed" and not self.reason_codes:
            raise ValueError("non-completed Gemini result requires a reason")
        return self


class GeminiLiveDiagnosticReport(_EvidenceModel):
    """One-call diagnostic that cannot mint concurrency capability evidence."""

    schema_version: Literal["0.1"]
    evidence_type: Literal["cloud_live"]
    test: Literal["gemini_flash_lite_diagnostic"]
    passed: StrictBool
    provider_id: Literal["gemini"]
    backend_id: Literal["gemini-interactions"]
    # The model the run used: a reviewed image row (checked below), never one pinned id.
    model_id: StrictStr
    model_revision: StrictStr
    sqlite_identity: SqliteRuntimeIdentity
    sdk_version: Literal["2.23.0"]
    runtime_revision: Literal["google-genai-2.23.0"]
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    requested_output_resolution: StrictInt = Field(ge=1)
    image_edit_budget_max: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    image_edit_budget_used_before: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND - 1)
    image_edit_budget_used_after: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    call: GeminiCallEvidence
    clients_created: Literal[1]
    clients_closed: StrictBool
    retries: Literal[0]
    cloud_called: Literal[True]
    credential_recorded: Literal[False]
    concurrency_evidence_created: Literal[False]

    @model_validator(mode="after")
    def validate_diagnostic(self) -> Self:
        require_reviewed_evidence_identity(
            self.model_id,
            self.model_revision,
            self.requested_output_resolution,
            kind=GeminiModelKind.IMAGE,
            what="Gemini diagnostic report",
        )
        if (
            self.image_edit_budget_used_after != self.image_edit_budget_used_before + 1
            or self.image_edit_budget_used_after > self.image_edit_budget_max
        ):
            raise ValueError("Gemini diagnostic call budget is inconsistent")
        if self.request_sha256 != self.call.request_sha256:
            raise ValueError("Gemini diagnostic request identity changed")
        expected_passed = (
            self.call.result_status == "completed"
            and self.call.candidate is not None
            and self.call.async_client_closed
            and self.call.sync_client_closed
            and self.clients_closed
        )
        if self.passed != expected_passed:
            raise ValueError("Gemini diagnostic outcome is inconsistent")
        return self


class GeminiLiveQualificationReport(_EvidenceModel):
    schema_version: Literal["0.3"]
    evidence_type: Literal["cloud_live"]
    test: Literal["gemini_flash_lite_bounded_qualification"]
    passed: StrictBool
    provider_id: Literal["gemini"]
    backend_id: Literal["gemini-interactions"]
    # The model the run used: a reviewed image row (checked below), never one pinned id.
    model_id: StrictStr
    model_revision: StrictStr
    sqlite_identity: SqliteRuntimeIdentity
    sdk_version: Literal["2.23.0"]
    runtime_revision: Literal["google-genai-2.23.0"]
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    requested_output_resolution: StrictInt = Field(ge=1)
    image_edit_budget_max: StrictInt = Field(ge=2, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    image_edit_budget_used_before: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    image_edit_budget_used_this_run: StrictInt = Field(ge=2, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    image_edit_budget_used_after: StrictInt = Field(ge=2, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    calls: tuple[GeminiCallEvidence, ...] = Field(
        min_length=2,
        max_length=GEMINI_CALL_LIMIT_STORAGE_BOUND,
    )
    overlap_case_ids: tuple[str, str]
    ab_case_ids: tuple[str, str] | None
    provider_overlap_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    clients_created: StrictInt = Field(ge=2, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    clients_closed: StrictBool
    retries: Literal[0]
    cloud_called: Literal[True]
    credential_recorded: Literal[False]

    @model_validator(mode="after")
    def validate_bounded_matrix(self) -> Self:
        require_reviewed_evidence_identity(
            self.model_id,
            self.model_revision,
            self.requested_output_resolution,
            kind=GeminiModelKind.IMAGE,
            what="Gemini qualification report",
        )
        call_count = len(self.calls)
        case_ids = [item.case_id for item in self.calls]
        request_ids = [item.request_id for item in self.calls]
        if (
            len(case_ids) != len(set(case_ids))
            or len(request_ids) != len(set(request_ids))
            or {item.attempt_number for item in self.calls} != set(range(1, call_count + 1))
        ):
            raise ValueError("Gemini qualification identities are incomplete")
        if (
            self.image_edit_budget_used_this_run != call_count
            or self.clients_created != call_count
            or self.image_edit_budget_used_before + call_count != self.image_edit_budget_used_after
            or self.image_edit_budget_used_after > self.image_edit_budget_max
        ):
            raise ValueError("Gemini cumulative call budget is inconsistent")
        if set(self.overlap_case_ids) != set(case_ids[:2]):
            raise ValueError("Gemini overlap pair binding changed")
        by_variant = {
            variant: [item for item in self.calls if item.variant == variant]
            for variant in ("instruction_only_ab", "soft_guide_ab")
        }
        ab_present = any(by_variant.values())
        if ab_present:
            if any(len(items) != 1 for items in by_variant.values()):
                raise ValueError("Gemini qualification A/B evidence is incomplete")
            instruction = by_variant["instruction_only_ab"][0]
            guide = by_variant["soft_guide_ab"][0]
            if (
                instruction.mask_transport != "none"
                or guide.mask_transport != "visual_hint"
                or self.ab_case_ids is None
                or set(self.ab_case_ids) != {instruction.case_id, guide.case_id}
            ):
                raise ValueError("Gemini A/B mask profiles changed")
        elif self.ab_case_ids is not None:
            raise ValueError("Gemini report claims an absent A/B pair")
        overlap_calls = [item for item in self.calls if item.case_id in self.overlap_case_ids]
        if len(overlap_calls) != 2:
            raise ValueError("Gemini overlap pair is incomplete")
        overlap = min(
            overlap_calls[0].provider_ended_monotonic,
            overlap_calls[1].provider_ended_monotonic,
        ) - max(
            overlap_calls[0].provider_started_monotonic,
            overlap_calls[1].provider_started_monotonic,
        )
        if round(max(0.0, overlap), 6) != self.provider_overlap_seconds:
            raise ValueError("Gemini overlap measurement changed")
        expected_manifest_sha256 = _canonical_sha256(
            [
                {
                    "case_id": item.case_id,
                    "variant": item.variant,
                    "request_sha256": item.request_sha256,
                }
                for item in self.calls
            ]
        )
        if self.request_manifest_sha256 != expected_manifest_sha256:
            raise ValueError("Gemini request manifest binding changed")
        if self.passed and (
            self.provider_overlap_seconds <= 0
            or any(item.result_status != "completed" for item in self.calls)
            or any(item.candidate is None for item in self.calls)
            or not self.clients_closed
            or any(
                not item.async_client_closed or not item.sync_client_closed for item in self.calls
            )
        ):
            raise ValueError("Gemini live qualification lacks successful overlap evidence")
        return self


@dataclass(slots=True)
class _ClientTrace:
    case_id: str
    attempt_number: int
    started: float | None = None
    ended: float | None = None
    response_id: str | None = None
    async_closed: bool = False
    sync_closed: bool = False


class _TrackingInteractions:
    def __init__(self, interactions: Any, trace: _ClientTrace) -> None:
        self._interactions = interactions
        self._trace = trace

    async def create(self, **kwargs: Any) -> Any:
        self._trace.started = time.monotonic()
        try:
            response = await self._interactions.create(**kwargs)
            response_id = _field(response, "id")
            if isinstance(response_id, str) and response_id:
                self._trace.response_id = (
                    "gemini-response-" + hashlib.sha256(response_id.encode()).hexdigest()[:32]
                )
            return response
        finally:
            self._trace.ended = time.monotonic()


class _TrackingAsyncClient:
    def __init__(self, aio: Any, trace: _ClientTrace) -> None:
        self._aio = aio
        self._trace = trace
        self.interactions = _TrackingInteractions(aio.interactions, trace)

    async def aclose(self) -> None:
        await self._aio.aclose()
        self._trace.async_closed = True


class _TrackingClient:
    def __init__(self, client: Any, trace: _ClientTrace) -> None:
        self._client = client
        self._trace = trace
        self.aio = _TrackingAsyncClient(client.aio, trace)

    def close(self) -> None:
        self._client.close()
        self._trace.sync_closed = True


class _TrackingClientFactory:
    def __init__(self, factory: Any) -> None:
        self._factory = factory
        self.traces: dict[str, _ClientTrace] = {}

    def __repr__(self) -> str:
        return "_TrackingClientFactory(<credential-redacted>)"

    def __call__(self, *, api_key: str, http_options: types.HttpOptions) -> _TrackingClient:
        case_id = _ACTIVE_CASE.get()
        if case_id is None or case_id in self.traces:
            raise GeminiLiveSmokeError("Gemini client ownership is invalid")
        trace = _ClientTrace(case_id, len(self.traces) + 1)
        self.traces[case_id] = trace
        return _TrackingClient(
            self._factory(api_key=api_key, http_options=http_options),
            trace,
        )


async def run_gemini_live_diagnostic(
    resolved: object,
    case: GeminiQualificationCase,
    output_directory: str | Path,
    *,
    client_factory: Any = pinned_gemini_client_from_options,
    secret_loader: SecretLoader | None = None,
    call_ledger: GeminiCallLedger,
) -> Any:
    """Spend exactly one durable call before any concurrent qualification is allowed."""

    from image_correction.cli import EditorLiveSmokeResult

    paths = getattr(resolved, "project_paths", None)
    if paths is None:
        raise GeminiLiveSmokeError("Gemini diagnostic settings are invalid")
    try:
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise GeminiLiveSmokeError("Gemini diagnostic output must be under runs") from error
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise GeminiLiveSmokeError("Gemini diagnostic output must be empty")
    _validate_case(resolved, case)
    if case.variant != "standard":
        raise GeminiLiveSmokeError("Gemini diagnostic requires one standard reviewed case")
    if not isinstance(call_ledger, GeminiCallLedger):
        raise GeminiLiveSmokeError("Gemini diagnostic call ledger is invalid")
    if call_ledger.sqlite_policy != _ledger_policy(resolved):
        raise GeminiLiveSmokeError("Gemini producer ledger SQLite policy differs from profile")
    budget_max = call_ledger.limit_for(GeminiCallRole.IMAGE_EDIT)
    budget_before = await call_ledger.used(GeminiCallRole.IMAGE_EDIT)
    if budget_before >= budget_max:
        raise GeminiLiveSmokeError("Gemini diagnostic call budget is exhausted")

    tracking = _TrackingClientFactory(client_factory)
    adapter_settings = gemini_adapter_settings_from_runtime(resolved)
    adapter = GeminiEditorAdapter(
        adapter_settings,
        secret_loader or SecretLoader(paths),
        call_ledger,
        client_factory=tracking,
    )
    token = _ACTIVE_CASE.set(case.case_id)
    failure: BaseException | None = None
    result: EditorResult | None = None
    try:
        result = await adapter.edit(case.request, compile_gemini_instruction(case.request))
    except BaseException as error:
        failure = error
    finally:
        _ACTIVE_CASE.reset(token)
    used_after = await call_ledger.used(GeminiCallRole.IMAGE_EDIT)
    trace = tracking.traces.get(case.case_id)
    if failure is not None or result is None or trace is None or used_after != budget_before + 1:
        _write_failure(output, failure, used_after, len(tracking.traces))
        if isinstance(failure, asyncio.CancelledError):
            raise failure
        raise GeminiLiveSmokeError("Gemini diagnostic did not complete exactly one provider call")

    call = _call_evidence(output, case, result, trace)
    all_closed = trace.async_closed and trace.sync_closed
    passed = result.status.value == "completed" and result.candidate is not None and all_closed
    report = GeminiLiveDiagnosticReport(
        schema_version="0.1",
        evidence_type="cloud_live",
        test="gemini_flash_lite_diagnostic",
        passed=passed,
        provider_id="gemini",
        backend_id=GEMINI_BACKEND_ID,
        model_id=adapter_settings.model_id,
        model_revision=GEMINI_REVIEWED_MODELS[adapter_settings.model_id].hosted_revision,
        sqlite_identity=SqliteRuntimeIdentity.model_validate(
            (await call_ledger.read_sqlite_identity()).as_dict()
        ),
        sdk_version="2.23.0",
        runtime_revision=GEMINI_RUNTIME_REVISION,
        implementation_sha256=_implementation_sha256(),
        config_sha256=_config_sha256(resolved),
        request_sha256=_request_sha256(case.request),
        requested_output_resolution=adapter_settings.output_resolution,
        image_edit_budget_max=budget_max,
        image_edit_budget_used_before=budget_before,
        image_edit_budget_used_after=used_after,
        call=call,
        clients_created=1,
        clients_closed=all_closed,
        retries=0,
        cloud_called=True,
        credential_recorded=False,
        concurrency_evidence_created=False,
    )
    _write_new_json(output / _DIAGNOSTIC_REPORT_NAME, report.model_dump(mode="json"))
    return EditorLiveSmokeResult(
        passed=report.passed,
        case_count=1,
        concurrent_overlap_observed=False,
        service_stopped=all_closed,
    )


async def run_gemini_live_qualification(
    resolved: object,
    cases: Sequence[GeminiQualificationCase],
    output_directory: str | Path,
    *,
    client_factory: Any = pinned_gemini_client_from_options,
    secret_loader: SecretLoader | None = None,
    call_ledger: GeminiCallLedger,
) -> Any:
    """Run a reviewed 2-5 call subset through the durable image-edit ledger."""

    from image_correction.cli import EditorLiveSmokeResult

    paths = getattr(resolved, "project_paths", None)
    if paths is None:
        raise GeminiLiveSmokeError("Gemini qualification settings are invalid")
    try:
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise GeminiLiveSmokeError("Gemini qualification output must be under runs") from error
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise GeminiLiveSmokeError("Gemini qualification output must be empty")
    matrix = _validate_cases(resolved, cases)
    if not isinstance(call_ledger, GeminiCallLedger):
        raise GeminiLiveSmokeError("Gemini qualification call ledger is invalid")
    if call_ledger.sqlite_policy != _ledger_policy(resolved):
        raise GeminiLiveSmokeError("Gemini producer ledger SQLite policy differs from profile")
    budget_max = call_ledger.limit_for(GeminiCallRole.IMAGE_EDIT)
    budget_before = await call_ledger.used(GeminiCallRole.IMAGE_EDIT)
    if budget_before + len(matrix) > budget_max:
        raise GeminiLiveSmokeError("Gemini reviewed subset exceeds the remaining call budget")
    tracking = _TrackingClientFactory(client_factory)
    adapter_settings = gemini_adapter_settings_from_runtime(resolved)
    adapter = GeminiEditorAdapter(
        adapter_settings,
        secret_loader or SecretLoader(paths),
        call_ledger,
        client_factory=tracking,
    )
    results: dict[str, EditorResult] = {}
    failure: BaseException | None = None

    async def execute(case: GeminiQualificationCase) -> None:
        token = _ACTIVE_CASE.set(case.case_id)
        try:
            results[case.case_id] = await adapter.edit(
                case.request,
                compile_gemini_instruction(case.request),
            )
        finally:
            _ACTIVE_CASE.reset(token)

    try:
        overlap_first, overlap_second = matrix[:2]
        await asyncio.gather(execute(overlap_first), execute(overlap_second))
        for case in matrix:
            if case is not overlap_first and case is not overlap_second:
                await execute(case)
    except BaseException as error:
        failure = error
    used_after = await call_ledger.used(GeminiCallRole.IMAGE_EDIT)
    used_this_run = used_after - budget_before
    if failure is not None or used_this_run != len(matrix) or len(tracking.traces) != len(matrix):
        _write_failure(output, failure, used_after, len(tracking.traces))
        if isinstance(failure, asyncio.CancelledError):
            raise failure
        raise GeminiLiveSmokeError(
            "Gemini qualification did not complete the reviewed provider-call subset"
        ) from (failure if isinstance(failure, Exception) else None)

    calls = tuple(
        _call_evidence(output, case, results[case.case_id], tracking.traces[case.case_id])
        for case in matrix
    )
    overlap_calls = calls[:2]
    overlap = round(
        max(
            0.0,
            min(
                overlap_calls[0].provider_ended_monotonic,
                overlap_calls[1].provider_ended_monotonic,
            )
            - max(
                overlap_calls[0].provider_started_monotonic,
                overlap_calls[1].provider_started_monotonic,
            ),
        ),
        6,
    )
    all_closed = all(item.async_closed and item.sync_closed for item in tracking.traces.values())
    passed = overlap > 0 and all(item.result_status == "completed" for item in calls) and all_closed
    ab_cases = _optional_ab_cases(matrix)
    report = GeminiLiveQualificationReport(
        schema_version="0.3",
        evidence_type="cloud_live",
        test="gemini_flash_lite_bounded_qualification",
        passed=passed,
        provider_id="gemini",
        backend_id=GEMINI_BACKEND_ID,
        model_id=adapter_settings.model_id,
        model_revision=GEMINI_REVIEWED_MODELS[adapter_settings.model_id].hosted_revision,
        sqlite_identity=SqliteRuntimeIdentity.model_validate(
            (await call_ledger.read_sqlite_identity()).as_dict()
        ),
        sdk_version="2.23.0",
        runtime_revision=GEMINI_RUNTIME_REVISION,
        implementation_sha256=_implementation_sha256(),
        config_sha256=_config_sha256(resolved),
        request_manifest_sha256=_request_manifest_sha256(matrix),
        requested_output_resolution=adapter_settings.output_resolution,
        image_edit_budget_max=budget_max,
        image_edit_budget_used_before=budget_before,
        image_edit_budget_used_this_run=used_this_run,
        image_edit_budget_used_after=used_after,
        calls=calls,
        overlap_case_ids=(overlap_first.case_id, overlap_second.case_id),
        ab_case_ids=(ab_cases[0].case_id, ab_cases[1].case_id) if ab_cases else None,
        provider_overlap_seconds=overlap,
        clients_created=len(tracking.traces),
        clients_closed=all_closed,
        retries=0,
        cloud_called=True,
        credential_recorded=False,
    )
    _write_new_json(output / _REPORT_NAME, report.model_dump(mode="json"))
    return EditorLiveSmokeResult(
        passed=report.passed,
        case_count=len(matrix),
        concurrent_overlap_observed=overlap > 0,
        service_stopped=all_closed,
    )


def load_gemini_concurrency_evidence(
    resolved: object,
    report_path: str | Path,
) -> ConcurrencyEvidence:
    """Load successful exact-runtime overlap evidence; invalid reports never downgrade."""

    paths = resolved.project_paths  # type: ignore[attr-defined]
    try:
        path = resolve_project_path(
            paths.root,
            report_path,
            approved_directories={"runs"},
            require_exists=True,
        )
    except ProjectPathError as error:
        raise GeminiLiveSmokeError("Gemini capability evidence must be under runs") from error
    if path.is_symlink() or not path.is_file():
        raise GeminiLiveSmokeError("Gemini capability evidence is not a regular file")
    raw = _read_bounded(path)
    report = _validate_report(raw)
    try:
        current_sqlite = SqliteDriver(_ledger_policy(resolved)).identity.as_dict()
    except SqliteSetupError as error:
        raise GeminiLiveSmokeError("Gemini evidence SQLite runtime is unavailable") from error
    if (
        report.sqlite_identity.model_dump(mode="json") != current_sqlite
        or not report.passed
        or report.model_id != gemini_adapter_settings_from_runtime(resolved).model_id
        or report.sdk_version != genai.__version__
        or report.implementation_sha256 != _implementation_sha256()
        or report.config_sha256 != _config_sha256(resolved)
    ):
        raise GeminiLiveSmokeError("Gemini capability evidence is stale or unsuccessful")
    for call in report.calls:
        if call.candidate is None:
            raise GeminiLiveSmokeError("Gemini capability evidence lacks a candidate")
        candidate = call.candidate
        candidate_path = resolve_project_path(
            paths.root,
            path.parent / candidate.output_file,
            approved_directories={"runs"},
            require_exists=True,
        )
        data = candidate_path.read_bytes()
        if candidate_path.is_symlink() or len(data) != candidate.byte_count:
            raise GeminiLiveSmokeError("Gemini raw candidate evidence changed")
        try:
            validate_encoded_image_header(
                data,
                expected_sha256=candidate.sha256,
                expected_width=candidate.width,
                expected_height=candidate.height,
                expected_media_type=candidate.media_type,
                max_image_pixels=candidate.width * candidate.height,
            )
        except ValueError as error:
            raise GeminiLiveSmokeError("Gemini raw candidate evidence changed") from error
    report_sha256 = hashlib.sha256(raw).hexdigest()
    return ConcurrencyEvidence(
        binding=CapabilityEvidenceBinding(
            evidence_id=f"gemini-live-{report_sha256[:24]}",
            report_sha256=report_sha256,
            backend_id=GEMINI_BACKEND_ID,
            model_revision=report.model_revision,
            runtime_revision=GEMINI_RUNTIME_REVISION,
        ),
        mode=ConcurrencyMode.REQUEST_OVERLAP,
        observed_concurrent_requests=2,
    )


def _validate_cases(
    resolved: object,
    cases: Sequence[GeminiQualificationCase],
) -> tuple[GeminiQualificationCase, ...]:
    matrix = tuple(cases)
    if not 2 <= len(matrix) <= GEMINI_CALL_LIMIT_STORAGE_BOUND:
        raise GeminiLiveSmokeError("Gemini qualification requires at least two reviewed cases")
    if len({item.case_id for item in matrix}) != len(matrix):
        raise GeminiLiveSmokeError("Gemini qualification case IDs must be unique")
    ab_cases = _optional_ab_cases(matrix)
    if ab_cases and _ab_identity(ab_cases[0].request) != _ab_identity(ab_cases[1].request):
        raise GeminiLiveSmokeError("Gemini A/B requests do not share one reviewed edit identity")
    for case in matrix:
        _validate_case(resolved, case)
    return matrix


def _validate_case(resolved: object, case: GeminiQualificationCase) -> None:
    expected = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=case.request.selected_mask_transport,  # type: ignore[arg-type]
    )
    if (
        case.request.capabilities != expected
        or case.request.canvas.mode.value != "fixed_size"
        or case.request.preservation_mode.value != "semantic"
        or (
            case.variant == "instruction_only_ab"
            and (
                case.request.selected_mask_transport is not MaskTransport.NONE
                or case.request.region_guide is not None
            )
        )
        or (
            case.variant == "soft_guide_ab"
            and (
                case.request.selected_mask_transport is not MaskTransport.VISUAL_HINT
                or case.request.region_guide is None
            )
        )
    ):
        raise GeminiLiveSmokeError("Gemini qualification request profile is invalid")


def _optional_ab_cases(
    matrix: Sequence[GeminiQualificationCase],
) -> tuple[GeminiQualificationCase, GeminiQualificationCase] | None:
    instruction = [item for item in matrix if item.variant == "instruction_only_ab"]
    guide = [item for item in matrix if item.variant == "soft_guide_ab"]
    if not instruction and not guide:
        return None
    if len(instruction) != 1 or len(guide) != 1:
        raise GeminiLiveSmokeError("Gemini qualification A/B pair must be complete and unique")
    return instruction[0], guide[0]


def _ab_identity(request: EditRequest) -> str:
    payload = request.model_dump(mode="python")
    for key in (
        "request_id",
        "capabilities",
        "selected_mask_transport",
        "region_guide",
        "native_mask",
    ):
        payload.pop(key, None)
    return _canonical_sha256(payload)


def _request_sha256(request: EditRequest) -> str:
    return _canonical_sha256(request.model_dump(mode="python"))


def _request_manifest_sha256(matrix: Sequence[GeminiQualificationCase]) -> str:
    return _canonical_sha256(
        [
            {
                "case_id": item.case_id,
                "variant": item.variant,
                "request_sha256": _request_sha256(item.request),
            }
            for item in matrix
        ]
    )


def _call_evidence(
    output: Path,
    case: GeminiQualificationCase,
    result: EditorResult,
    trace: _ClientTrace,
) -> GeminiCallEvidence:
    if trace.started is None or trace.ended is None:
        raise GeminiLiveSmokeError("Gemini provider timing evidence is incomplete")
    candidate_evidence = None
    if result.candidate is not None:
        candidate = result.candidate
        provenance = result.provenance
        if (
            provenance is None
            or provenance.request_id != result.request_id
            or provenance.raw_candidate_sha256 != candidate.descriptor.sha256
            or provenance.raw_candidate_image_id != candidate.descriptor.image_id
            or provenance.raw_candidate_byte_count != len(candidate.data)
        ):
            raise GeminiLiveSmokeError("Gemini raw candidate ownership changed")
        output_file = f"candidate-{case.case_id}.jpg"
        _write_new_bytes(output / output_file, candidate.data)
        candidate_evidence = GeminiCandidateEvidence(
            image_id=candidate.descriptor.image_id,
            sha256=candidate.descriptor.sha256,
            byte_count=candidate.descriptor.byte_count,
            media_type="image/jpeg",
            width=candidate.descriptor.size.width,
            height=candidate.descriptor.size.height,
            output_file=output_file,
            raw_candidate_retained=True,
            client_postprocessing=provenance.client_postprocessing,
        )
    return GeminiCallEvidence(
        case_id=case.case_id,
        variant=case.variant,
        request_id=case.request.request_id,
        request_sha256=_request_sha256(case.request),
        mask_transport=case.request.selected_mask_transport.value,  # type: ignore[arg-type]
        attempt_number=trace.attempt_number,
        provider_started_monotonic=trace.started,
        provider_ended_monotonic=trace.ended,
        provider_response_id=trace.response_id,
        result_status=result.status.value,
        reason_codes=result.reason_codes,
        async_client_closed=trace.async_closed,
        sync_client_closed=trace.sync_closed,
        candidate=candidate_evidence,
    )


def _ledger_policy(resolved: object) -> SqlitePolicy:
    planner = resolved.settings.requirement_planner  # type: ignore[attr-defined]
    if planner is None:
        raise GeminiLiveSmokeError("Gemini SQLite ledger policy is unavailable")
    policy: SqlitePolicy = planner.sqlite_policy
    return policy


def _config_sha256(resolved: object) -> str:
    configured = resolved.settings.editor.gemini  # type: ignore[attr-defined]
    if configured is None:
        raise GeminiLiveSmokeError("Gemini editor is not configured")
    adapter = gemini_adapter_settings_from_runtime(resolved)
    payload = {
        "sqlite_policy": {
            "driver": _ledger_policy(resolved).driver,
            "minimum_version": _ledger_policy(resolved).minimum_version,
            "accepted_risk": _ledger_policy(resolved).accepted_risk,
        },
        "application": configured.model_dump(mode="json"),
        "adapter": adapter.model_dump(mode="json"),
        "sdk_version": genai.__version__,
    }
    payload["application"].pop("api_key_file")
    payload["adapter"].pop("secret_path")
    return _canonical_sha256(payload)


def _implementation_sha256() -> str:
    # Every project module imported directly by the editor or this harness; a test
    # derives that set from the sources and fails if one is missing here.
    names = (
        "qualification_settings.py",
        "admitted_threads.py",
        "auto_reference_access.py",
        "edit_compiler.py",
        "editor_contracts.py",
        "editor_reference_transfer.py",
        "editor_source_media.py",
        "gemini_editor.py",
        "reference_dispatch.py",
        "gemini_smoke.py",
        "sqlite_driver.py",
        "config.py",
        "gemini_call_ledger.py",
        "gemini_client_pin.py",
        "gemini_models.py",
        "generation_registry.py",
        "json_depth.py",
        "wait_limits.py",
        "reference_prompt_compiler.py",
        "contracts.py",
        "csv_glossary.py",
        "image_headers.py",
        "image_transfer.py",
        "paths.py",
        "resources.py",
        "secrets.py",
    )
    material = bytearray()
    for name in names:
        material.extend(name.encode())
        material.extend(b"\0")
        material.extend(Path(__file__).with_name(name).read_bytes())
        material.extend(b"\0")
    return hashlib.sha256(material).hexdigest()


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
        default=_json_default,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _json_default(value: object) -> object:
    if isinstance(value, bytes):
        return {"base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, (tuple, set, frozenset)):
        return list(value)
    raise TypeError("Gemini evidence contains unsupported data")


def _field(value: object, name: str) -> Any:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def _write_new_json(path: Path, payload: Mapping[str, object]) -> None:
    _write_new_bytes(path, json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n")


def _write_new_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _write_failure(
    output: Path,
    failure: BaseException | None,
    budget_used: int,
    clients_created: int,
) -> None:
    _write_new_json(
        output / _FAILURE_REPORT_NAME,
        {
            "schema_version": "0.3",
            "evidence_type": "cloud_live",
            "test": "gemini_flash_lite_bounded_qualification",
            "passed": False,
            "error_type": type(failure).__name__ if failure is not None else "incomplete_calls",
            "image_edit_budget_used": budget_used,
            "clients_created": clients_created,
            "credential_recorded": False,
            "retries": 0,
        },
    )


def _read_bounded(path: Path) -> bytes:
    size = path.stat().st_size
    if not 0 < size <= _MAX_REPORT_BYTES:
        raise GeminiLiveSmokeError("Gemini evidence exceeds its bound")
    data = path.read_bytes()
    if len(data) != size:
        raise GeminiLiveSmokeError("Gemini evidence changed while reading")
    return data


def _validate_report(data: bytes) -> GeminiLiveQualificationReport:
    try:
        payload = loads_bounded(
            data,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        return GeminiLiveQualificationReport.model_validate(payload)
    except Exception as error:
        raise GeminiLiveSmokeError("Gemini evidence is invalid") from error


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate Gemini evidence field")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("non-finite Gemini evidence value")
