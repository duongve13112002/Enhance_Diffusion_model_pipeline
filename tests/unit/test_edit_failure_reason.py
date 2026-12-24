"""A failed edit keeps its reason: the served code on 429/5xx and the codes in the job record.

Labelled doubles only: the served editor app runs with its ``edit`` call replaced by one that
raises, client errors are built by hand, and the generation pipeline runs scripted stages with
a ``StubCorrector``. Nothing is a live server, model or network call.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from generation_leg_rig import LegRig
from hypothesis import given, settings
from hypothesis import strategies as st
from openai import APIStatusError
from test_images_edit_endpoint import (
    KEY,
    Settings,
    _client_config,
    _client_request,
    _record,
    _route_instruction,
    _sdxl_app,
    _service,
    sdxl_capabilities,
)
from wp12_tls_material import loopback_server

from image_correction.editor_contracts import EditorResultStatus
from image_correction.editor_process import WorkerStartupTimeoutError
from image_correction.editor_service import ServiceBusyError, create_editor_app
from image_correction.generation_correction import _last_candidate_reasons
from image_correction.generation_pipeline import job_document
from image_correction.local_editor import LocalEditorError
from image_correction.openai_images_editor import (
    _BUSY_OR_SERVER_ERROR_CODES,
    AsyncOpenAIImagesEditorAdapter,
    _transport_failure,
    recordable_reason_codes,
)
from image_correction.requirement_ledger import CoverageVerdict
from image_correction.service_drain import DRAIN_CANCELLED_CODE, DRAINING_CODE, DrainController
from image_correction.service_signal_front import SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_correction_adapter import (
    CorrectionJobState,
    CorrectionJobStoreError,
    FakeDispatcher,
    FakeStore,
    adapter,
    handoff,
)
from tests.unit.test_generation_correction_stage import StubCorrector, corrected, run_job

PREFIX = "openai_images_server_code_"
CODES = ("planning_dispatch_unplanned_implied", "editor_failed", "openai_images_server_error")
CONFIG = _client_config("http://127.0.0.1:9")
REQUEST = _client_request(CONFIG, "edit-failure-reason")


def _generic(status: int) -> str:
    named = {
        400: "openai_images_request_rejected",
        413: "openai_images_request_too_large",
        422: "openai_images_request_unprocessable",
        429: "openai_images_rate_limited",
    }
    if status in named:
        return named[status]
    return "openai_images_server_error" if status >= 500 else "openai_images_http_error"


def _failure(status: int, body: object) -> tuple[str, ...]:
    http_request = httpx.Request("POST", "http://127.0.0.1:9/v1/images/edits")
    error = APIStatusError(
        "failed", response=httpx.Response(status, request=http_request), body=body
    )
    result = _transport_failure(REQUEST, error)
    assert result.status is EditorResultStatus.FAILED
    assert KEY not in repr(result)
    return result.reason_codes


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, "overloaded"),
        (429, "resource_limited"),
        (500, "runtime_failed"),
        (500, "flux_non_finite_decode"),
        (502, "invalid_output"),
        (503, "gpu_lease_conflict"),
        (503, "global_edit_disabled"),
        (503, "global_edit_evidence_invalid"),
        (504, "startup_timed_out"),
        (504, "deadline_exceeded"),
        (504, "edit_deadline_infeasible"),
        (500, "mask_encoding_mismatch"),
        (507, "out_of_memory"),
    ],
)
def test_a_listed_code_is_kept_beside_the_generic_code(status: int, code: str) -> None:
    for body in ({"code": code}, {"error": {"code": code, "message": f"private {KEY}"}}):
        assert _failure(status, body) == (_generic(status), PREFIX + code)


@pytest.mark.parametrize("status", [429, 500, 504])
@pytest.mark.parametrize(
    "body",
    [
        {"code": "not_a_project_code"},
        {"code": "Startup Timed Out"},
        {"code": "/srv/models/flux.gguf"},
        {"code": "x" * 65},
        {"code": 504},
        {"code": ["startup_timed_out"]},
        {"error": "startup_timed_out"},
        {"detail": "injected failure"},
        {},
        "startup_timed_out",
        None,
    ],
)
def test_an_unlisted_or_malformed_body_keeps_the_generic_code(status: int, body: object) -> None:
    assert _failure(status, body) == (_generic(status),)


@pytest.mark.parametrize("status", [400, 401, 413, 418])
def test_other_refusals_keep_no_server_code(status: int) -> None:
    assert _failure(status, {"code": "startup_timed_out"}) == (_generic(status),)


def test_the_422_path_is_unchanged() -> None:
    assert _failure(422, {"code": "not_a_project_code"}) == (
        "openai_images_request_unprocessable",
        PREFIX + "not_a_project_code",
    )


@settings(deadline=None)
@given(
    status=st.integers(min_value=400, max_value=599),
    code=st.one_of(st.sampled_from(sorted(_BUSY_OR_SERVER_ERROR_CODES)), st.text(max_size=80)),
)
def test_property_no_unlisted_code_is_recorded_for_429_or_5xx(status: int, code: str) -> None:
    reasons = _failure(status, {"code": code})
    assert reasons[0] == _generic(status)
    if status == 429 or status >= 500:
        listed = code in _BUSY_OR_SERVER_ERROR_CODES
        assert reasons[1:] == ((PREFIX + code,) if listed else ())


@pytest.mark.parametrize(
    ("raised", "reasons"),
    [
        (
            WorkerStartupTimeoutError("test-owned"),
            ("openai_images_server_error", PREFIX + "startup_timed_out"),
        ),
        (ServiceBusyError("test-owned"), ("openai_images_rate_limited", PREFIX + "overloaded")),
        (
            LocalEditorError("out_of_memory", "test-owned"),
            ("openai_images_server_error", PREFIX + "out_of_memory"),
        ),
    ],
)
@pytest.mark.asyncio
async def test_the_served_failure_code_reaches_the_edit_result(
    raised: Exception, reasons: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, managed = _sdxl_app(_record())

    def fail(*_arguments: Any, **_options: Any) -> Any:
        raise raised

    monkeypatch.setattr(managed, "edit", fail)
    try:
        with loopback_server(app) as base_url:
            config = _client_config(base_url)
            request = _client_request(config, "served-failure")
            async with AsyncOpenAIImagesEditorAdapter(config, lambda: KEY) as client:
                result = await client.edit(request, _route_instruction(config, request))
    finally:
        managed.close()
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == reasons


@pytest.mark.parametrize("code", [DRAINING_CODE, DRAIN_CANCELLED_CODE])
@pytest.mark.asyncio
async def test_the_drain_gate_code_reaches_the_edit_result(
    code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate answers outside the route handlers: refused while draining, or cut."""

    managed = _service(_record(), sdxl_capabilities())
    drain = DrainController(deadline_seconds=1)
    app = create_editor_app(
        managed,
        authorization_value=KEY,
        images_edit=Settings("openai_alpha", ("seed", "strength")),  # type: ignore[arg-type]
        signals=SignalContext(SignalPolicy(19, False, False), Replication(True, ()), drain),
    )
    entered, release = threading.Event(), threading.Event()

    def held(*_arguments: Any, **_options: Any) -> Any:
        entered.set()
        release.wait(20)
        raise RuntimeError("test-owned late end")

    monkeypatch.setattr(managed, "edit", held)

    def cut(url: str) -> None:
        assert entered.wait(20)
        httpx.post(url + "/v1/drain", headers={"Authorization": KEY}, timeout=20)
        # Past the one-second drain deadline, so the gate has cut the running request.
        release.wait(4)
        release.set()

    try:
        with loopback_server(app) as base_url:
            thread = threading.Thread(target=cut, args=(base_url,))
            if code == DRAINING_CODE:
                drain.request("http")
            else:
                thread.start()
            config = _client_config(base_url)
            request = _client_request(config, "drain-failure")
            async with AsyncOpenAIImagesEditorAdapter(config, lambda: KEY) as client:
                result = await client.edit(request, _route_instruction(config, request))
            release.set()
            if thread.ident is not None:
                thread.join(20)
    finally:
        release.set()
        managed.close()
    assert result.status is EditorResultStatus.FAILED
    assert result.reason_codes == ("openai_images_server_error", PREFIX + code)


def test_the_record_filter_drops_only_unlisted_server_codes() -> None:
    kept = ("editor_failed", "openai_images_request_unprocessable", PREFIX + "prompt_too_long")
    assert recordable_reason_codes((*kept, PREFIX + "not_a_project_code", PREFIX)) == kept


@pytest.mark.parametrize(
    ("code", "recorded"),
    [("reference_too_large", True), ("red_dress_for_a_named_person", False)],
    ids=["listed", "unlisted"],
)
@pytest.mark.asyncio
async def test_a_422_code_reaches_the_job_record_only_when_listed(
    code: str,
    recorded: bool,
    project_tmp: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real client mapping, corrector and store; the record is built from their outcome."""

    rig = LegRig(project_tmp, monkeypatch)
    results: list[tuple[str, ...]] = []

    async def edit(sent: Any, _instruction: Any) -> Any:
        request = httpx.Request("POST", "http://127.0.0.1:9/v1/images/edits")
        response = httpx.Response(422, request=request)
        error = APIStatusError("failed", response=response, body={"code": code})
        result = _transport_failure(sent, error)
        results.append(result.reason_codes)
        return result

    monkeypatch.setattr(rig.editor, "edit", edit)
    untrusted = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    outcome = await rig.correct(ledger=untrusted)
    await rig.close()
    job = await _correction_job(
        tmp_path,
        _corrector(
            outcome.state,
            reason_code=outcome.reason_code,
            candidate_reason_codes=outcome.candidate_reason_codes,
        ),
    )

    # The client result keeps the code either way; only the record is filtered.
    assert results == [("openai_images_request_unprocessable", PREFIX + code)]
    codes = job_document(job)["correction"]["candidate_reason_codes"]
    assert "openai_images_request_unprocessable" in codes
    assert (PREFIX + code in codes) is recorded


class _CandidateStore(FakeStore):
    def __init__(self, *attempts: tuple[str, ...], broken: bool = False) -> None:
        super().__init__()
        self.attempts = attempts
        self.broken = broken

    def candidates_for_job(self, job_id: str) -> tuple[Any, ...]:
        if self.broken:
            raise CorrectionJobStoreError("test-owned unreadable candidate row")
        (template,) = super().candidates_for_job(job_id)
        return tuple(
            type(template)(**{**vars(template), "ordinal": ordinal, "reason_codes": codes})
            for ordinal, codes in enumerate(self.attempts)
        )


@pytest.mark.asyncio
async def test_the_corrector_reports_the_last_candidate_reason_codes() -> None:
    store = _CandidateStore(("editor_timed_out",), CODES)
    dispatcher = FakeDispatcher(store, final=CorrectionJobState.FAILED, disposition=None)
    outcome = await adapter(dispatcher, store).correct(handoff())
    assert outcome.candidate_reason_codes == CODES


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (EditorResultStatus.FAILED, "editor_failed"),
        (EditorResultStatus.TIMED_OUT, "editor_timed_out"),
    ],
)
@pytest.mark.asyncio
async def test_a_failed_edit_through_the_real_store_reports_its_codes(
    status: EditorResultStatus, code: str, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real corrector, coordinator and store; only the VLM transport and editor are doubles."""

    rig = LegRig(project_tmp, monkeypatch)
    rig.editor.status = status
    untrusted = rig.ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    outcome = await rig.correct(ledger=untrusted)
    await rig.close()

    assert len(rig.editor.calls) == 1 and outcome.passed is False
    assert {code, "editor_double_fault"} <= set(outcome.candidate_reason_codes)


def test_unreadable_or_absent_candidates_give_no_codes() -> None:
    broken = _CandidateStore(broken=True)
    assert _last_candidate_reasons(broken, "job-1") == ()  # type: ignore[arg-type]
    assert _last_candidate_reasons(_CandidateStore(), "job-1") == ()  # type: ignore[arg-type]


def _corrector(state: str, **echo: Any) -> StubCorrector:
    corrector = StubCorrector(state=state)
    corrector.echo = echo
    return corrector


async def _correction_job(tmp_path: Path, corrector: StubCorrector) -> Any:
    service, _stages, _store = make_service(
        tmp_path, settings=corrected(correct_when="always"), corrector=corrector
    )
    job = await run_job(service)
    await service.aclose()
    return job


@pytest.mark.asyncio
async def test_the_job_record_keeps_the_codes_of_a_failed_correction(tmp_path: Path) -> None:
    job = await _correction_job(
        tmp_path / "with",
        _corrector("failed", reason_code="editor_failed", candidate_reason_codes=CODES),
    )
    before = await _correction_job(
        tmp_path / "without", _corrector("failed", reason_code="editor_failed")
    )
    record = job.record["correction"]
    assert record["reason"] == "editor_failed"
    assert record["candidate_reason_codes"] == list(CODES)
    assert job_document(job)["correction"]["candidate_reason_codes"] == list(CODES)
    # Only the record gains the codes: the job ends as it did, and a record without the
    # field (every record stored before it existed) still reads.
    assert (job.state, job.reason_code) == (before.state, before.reason_code)
    assert "candidate_reason_codes" not in before.record["correction"]
    assert job_document(before)["correction"]["reason"] == "editor_failed"


@pytest.mark.parametrize(
    "echo",
    [{}, {"source_sha256": "0" * 64}],
    ids=["verified-pass", "binding-mismatch"],
)
@pytest.mark.asyncio
async def test_a_verified_or_unbound_outcome_records_no_candidate_codes(
    echo: dict[str, Any], tmp_path: Path
) -> None:
    job = await _correction_job(
        tmp_path, _corrector("completed", candidate_reason_codes=CODES, **echo)
    )
    record = job.record["correction"]
    assert record["status"] == ("binding_mismatch" if echo else "corrected")
    assert "candidate_reason_codes" not in record
