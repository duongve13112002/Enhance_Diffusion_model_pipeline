"""The fixed failure label of the reference stage at the gate (decision 553, R-261, R-236).

``auto_reference_stage_failed`` stays the top-level reason code at all three gate sites; each site
adds one closed detail ``auto_reference_failure:<site>:<class>`` that never carries an exception
message, URL, credential or input text. The stage runs through the real gate with labelled
doubles that raise; nothing here calls a service.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.concept_retrieval_client import ConceptRetrievalClientError
from image_correction.correction_gate import (
    _REASON_DETAIL,
    AUTO_REFERENCE_FAILURE_CLASSES,
    AUTO_REFERENCE_FAILURE_PREFIX,
    AUTO_REFERENCE_FAILURE_SITES,
    PreEditorOutcome,
    PreEditorStatus,
    _auto_reference_failure_detail,
    _blocked,
    _client_failure_class,
)
from tests.unit.test_auto_reference_client import (
    NOW,
    REQUEST,
    Service,
    _built,
    _client,
    _raising,
)
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import PLANNER, _gate_stage, _gated, _references
from tests.unit.test_concept_retrieval_client import client_for as concept_client_for
from tests.unit.test_concept_retrieval_client import request as concept_request
from tests.unit.test_concept_retrieval_client import run as concept_run
from tests.unit.test_correction_gate import ScriptedAuditor, _gate_invocation

CLOSED = {
    f"{AUTO_REFERENCE_FAILURE_PREFIX}:{site}:{failure_class}"
    for site, failure_class in itertools.product(
        AUTO_REFERENCE_FAILURE_SITES, AUTO_REFERENCE_FAILURE_CLASSES
    )
}
SECRET = "Bearer sk-secret https://user:pw@internal.example/knowledge-v1 prompt: a red hat"


def _stage(tmp_path: Path, run: Any) -> AutoReferenceStage:
    harness = _gate_stage(tmp_path)

    class Scripted(AutoReferenceStage):
        def run(self, **kwargs: Any) -> Any:
            return run(**kwargs)

    return Scripted(
        settings=_references(),
        planner_settings=PLANNER,
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        project_root=tmp_path,
        max_source_bytes=1_000_000,
    )


def _assert_label(outcome: PreEditorOutcome, detail: str) -> None:
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == ("auto_reference_stage_failed", detail)
    assert detail in CLOSED
    assert outcome.review_bundle is None


@pytest.mark.asyncio
async def test_a_stage_exception_records_the_site_and_the_exception_class(tmp_path: Path) -> None:
    def broken(**_kwargs: Any) -> Any:
        raise RuntimeError(SECRET)

    outcome = await _gated(ScriptedAuditor(mode="edit"), _stage(tmp_path, broken)).run(
        _gate_invocation(tmp_path)
    )

    _assert_label(outcome, "auto_reference_failure:stage_run:runtime_error")
    assert "secret" not in repr(outcome.model_dump(mode="json")).lower()


@pytest.mark.asyncio
async def test_a_forbidden_knowledge_answer_is_labelled_http_403(tmp_path: Path) -> None:
    def forbidden(**_kwargs: Any) -> Any:
        raise AutoReferenceClientError("service_identity_forbidden")

    outcome = await _gated(ScriptedAuditor(mode="edit"), _stage(tmp_path, forbidden)).run(
        _gate_invocation(tmp_path)
    )

    _assert_label(outcome, "auto_reference_failure:stage_run:http_403")


@pytest.mark.asyncio
async def test_an_inconsistent_stage_result_has_its_own_label(tmp_path: Path) -> None:
    outcome = await _gated(
        ScriptedAuditor(mode="edit"), _stage(tmp_path, lambda **_kwargs: None)
    ).run(_gate_invocation(tmp_path))

    _assert_label(outcome, "auto_reference_failure:stage_result:inconsistent_result")


@pytest.mark.asyncio
async def test_a_concept_input_exception_has_its_own_label(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    def capture(**kwargs: Any) -> Any:
        seen.update(kwargs)
        raise RuntimeError("captured")

    class BrokenMerged:
        def concept_input(self, _plan: object, _ledger: object) -> Any:
            raise ConceptRetrievalClientError("knowledge_http_403")

    class CapturingAuditor(ScriptedAuditor):
        def audit(self, invocation):
            execution = super().audit(invocation)
            seen["execution"] = execution
            return execution

    coordinator = _gated(CapturingAuditor(mode="edit"), _stage(tmp_path, capture))
    invocation = _gate_invocation(tmp_path)
    await coordinator.run(invocation)
    # The merged planner is a collaborator of the coordinator; a double stands in for it here.
    coordinator._merged = BrokenMerged()  # type: ignore[assignment]

    outcome = await coordinator._run_auto_references(
        invocation,
        seen["ledger"],
        seen["execution"],
        merged_plan=object(),  # type: ignore[arg-type]
    )

    assert isinstance(outcome, PreEditorOutcome)
    _assert_label(outcome, "auto_reference_failure:concept_input:http_403")


def test_the_three_sites_and_every_class_form_a_valid_closed_reason_detail() -> None:
    classes = AUTO_REFERENCE_FAILURE_CLASSES
    assert len(AUTO_REFERENCE_FAILURE_SITES) == 3
    assert len(set(classes)) == len(classes)
    for detail in CLOSED:
        assert _REASON_DETAIL.fullmatch(detail)
        outcome = _blocked("req-1", "auto_reference_stage_failed", detail)
        assert outcome.reason_codes == ("auto_reference_stage_failed", detail)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AutoReferenceClientError("knowledge_http_401"), "http_401"),
        (AutoReferenceClientError("knowledge_http_403"), "http_403"),
        (AutoReferenceClientError("service_identity_forbidden"), "http_403"),
        (AutoReferenceClientError("knowledge_http_404"), "http_4xx"),
        (AutoReferenceClientError("knowledge_http_503"), "http_5xx"),
        (AutoReferenceClientError("knowledge_timeout"), "timeout"),
        (ConceptRetrievalClientError("deadline_exceeded"), "timeout"),
        (AutoReferenceClientError("redirect_refused"), "client_error"),
        (TimeoutError(SECRET), "timeout"),
        (ValueError(SECRET), "value_error"),
        (TypeError(SECRET), "type_error"),
        (KeyError(SECRET), "lookup_error"),
        (ConnectionError(SECRET), "os_error"),
        (RuntimeError(SECRET), "runtime_error"),
        (ZeroDivisionError(SECRET), "other"),
    ],
)
def test_each_exception_type_maps_to_one_fixed_class(error: Exception, expected: str) -> None:
    detail = _auto_reference_failure_detail("stage_run", error)

    assert detail == f"auto_reference_failure:stage_run:{expected}"
    assert "secret" not in detail.lower()


def _coded(status: int, code: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": "x"}})


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [
        (503, "embedding_timeout", "http_5xx"),
        (503, "managed_embedding_ram_unavailable", "http_5xx"),
        (502, "retrieval_timeout", "http_5xx"),
        (504, "embedding_timeout", "http_5xx"),
        (429, "embedding_overloaded", "http_4xx"),
        (409, "idempotency_conflict", "http_4xx"),
        (401, "key_rejected", "http_401"),
        (403, "some_forbidden_cause", "http_403"),
        (410, "whatever", "client_error"),
    ],
)
def test_a_coded_answer_through_the_real_client_keeps_its_code_and_its_status_class(
    status: int, code: str, expected: str
) -> None:
    service = Service(_built())
    service.queue = [lambda _request: _coded(status, code)] * 10

    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service, max_attempts=2).retrieve(REQUEST, now=NOW)

    assert (
        _auto_reference_failure_detail("stage_run", raised.value)
        == f"auto_reference_failure:stage_run:{expected}"
    )
    # A 410 is the fixed bundle_expired code, not a status class.
    assert raised.value.code == ("bundle_expired" if status == 410 else code)
    assert raised.value.status == (None if status == 410 else status)


def test_a_code_less_5xx_and_a_transport_failure_through_the_real_client() -> None:
    service = Service(_built())
    service.queue = [lambda _request: httpx.Response(503)] * 10
    with pytest.raises(AutoReferenceClientError) as bare:
        _client(service, max_attempts=2).retrieve(REQUEST, now=NOW)
    assert (bare.value.code, bare.value.status) == ("knowledge_http_503", 503)

    slow = Service(_built())
    slow.queue = [
        lambda _request: _coded(503, "embedding_timeout"),
        _raising(lambda request: httpx.ReadTimeout("slow", request=request)),
    ]
    with pytest.raises(AutoReferenceClientError) as timed_out:
        _client(slow, max_attempts=2).retrieve(REQUEST, now=NOW)
    # The last attempt decides: a transport failure carries no stale status from the 503.
    assert (timed_out.value.code, timed_out.value.status) == ("knowledge_timeout", None)
    assert _auto_reference_failure_detail("stage_run", timed_out.value).endswith(":timeout")


@pytest.mark.parametrize(
    ("status", "expected"),
    [(503, "http_5xx"), (504, "http_5xx"), (429, "http_4xx"), (403, "http_403")],
)
def test_the_concept_client_carries_the_status_of_a_coded_answer(
    status: int, expected: str
) -> None:
    client = concept_client_for(lambda _request: _coded(status, "embedding_timeout"))
    with pytest.raises(ConceptRetrievalClientError) as raised:
        concept_run(client, concept_request())

    assert (raised.value.code, raised.value.status) == ("embedding_timeout", status)
    assert (
        _auto_reference_failure_detail("concept_input", raised.value)
        == f"auto_reference_failure:concept_input:{expected}"
    )


@pytest.mark.parametrize(
    ("code", "status", "expected"),
    [
        ("embedding_timeout", 503, "http_5xx"),
        ("embedding_timeout", None, "client_error"),
        ("knowledge_http_503", None, "http_5xx"),
        ("knowledge_timeout", None, "timeout"),
        ("knowledge_timeout", 200, "timeout"),
        ("service_identity_forbidden", 503, "http_403"),
    ],
)
def test_the_failure_class_prefers_the_carried_status_over_the_code_shape(
    code: str, status: int | None, expected: str
) -> None:
    assert _client_failure_class(code, status) == expected


def test_an_out_of_range_status_is_not_carried() -> None:
    bad_statuses: tuple[Any, ...] = (0, 99, 600, True)  # True is a bool, not a status
    for bad in bad_statuses:
        assert AutoReferenceClientError("embedding_timeout", status=bad).status is None
        assert ConceptRetrievalClientError("embedding_timeout", status=bad).status is None


def test_an_unknown_site_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown reference stage failure site"):
        _auto_reference_failure_detail("elsewhere", RuntimeError("x"))


_BASES = (
    Exception,
    RuntimeError,
    ValueError,
    TypeError,
    KeyError,
    OSError,
    TimeoutError,
    ZeroDivisionError,
    AutoReferenceClientError,
    ConceptRetrievalClientError,
)


@given(
    site=st.sampled_from(AUTO_REFERENCE_FAILURE_SITES),
    base=st.sampled_from(_BASES),
    name=st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,15}", fullmatch=True),
    first=st.text(max_size=200),
    second=st.text(max_size=200),
)
def test_the_label_stays_in_the_closed_set_and_ignores_the_message(
    site: str, base: type[Exception], name: str, first: str, second: str
) -> None:
    custom = type(name, (base,), {})
    labels = []
    for message in (first, second):
        try:
            error = custom(message)
        except TypeError:
            error = custom()
        labels.append(_auto_reference_failure_detail(site, error))

    assert labels[0] in CLOSED
    if not issubclass(base, AutoReferenceClientError | ConceptRetrievalClientError):
        assert labels[0] == labels[1]
    assert _REASON_DETAIL.fullmatch(labels[0])


@given(code=st.text(max_size=100), site=st.sampled_from(AUTO_REFERENCE_FAILURE_SITES))
def test_any_client_code_maps_into_the_closed_set(code: str, site: str) -> None:
    for kind in (AutoReferenceClientError, ConceptRetrievalClientError):
        assert _auto_reference_failure_detail(site, kind(code)) in CLOSED
