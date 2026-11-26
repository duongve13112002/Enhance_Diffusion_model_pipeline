"""Decision 740, chunk 2: the request carries the client byte budget and per-keyword k.

Pre-mortem items (``.tmp/bundle4/PREMORTEM.md``) -> tests:
7 digest binding: ``test_every_limit_and_the_concept_binding_change_the_request_digest``;
10 strict fields: ``test_limit_fields_are_required_strict_positive_integers``;
11 k refusal/selection: ``test_request_k_*``; 12/13 size boundary: ``test_the_size_boundary_*``;
14/15 error hops: ``test_the_size_refusal_survives_*``, ``test_hostile_error_details_*``;
16 legacy peer: ``test_a_peer_that_ignores_the_budget_*``; 19/20 record: ``test_generation_*``,
``test_failure_detail_*``; 21/22 gate: ``test_gate_*``; 24 lifecycle: the refusal test asserts no
operation file and a same-request retry with a larger budget succeeds.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.generation_references import (
    build_generation_bundle,
    generation_bundle_sha256,
)
from image_correction.generation_retrieval import RetrievalFailureDetail
from image_correction.knowledge_api import KnowledgeApiError, _json_error
from image_correction.knowledge_auto_bundles import (
    AutoBundleRequest,
    auto_bundle_request_sha256,
    canonical_bundle_response_bytes,
    normalize_auto_bundle_request,
)
from scripts.r3_e2e import list_zero_reference_jobs as gate
from tests.unit.test_auto_reference_client import REQUEST, Service, _client, _code
from tests.unit.test_auto_reference_client import _built as _client_built
from tests.unit.test_generation_retrieval import _retrieve, _two_keywords
from tests.unit.test_knowledge_auto_bundle_service import (
    _expect_error,
    _operation_files,
    _request_body,
    _service,
)

BIG = 16_777_216


def _limited(job_id: str, budget: int, k: int) -> AutoBundleRequest:
    body = _request_body(job_id=job_id)
    return AutoBundleRequest.model_validate(
        {**body, "max_bundle_bytes": budget, "per_keyword_max_references": k}
    )


def _digest(request: AutoBundleRequest) -> str:
    keywords = normalize_auto_bundle_request(request, max_keywords=16, max_query_characters=128)
    return auto_bundle_request_sha256("principal", request, keywords)


def test_every_limit_and_the_concept_binding_change_the_request_digest() -> None:
    base = _limited("job-1", 4_096, 2)
    assert _digest(base) == _digest(_limited("job-1", 4_096, 2))
    assert _digest(base) != _digest(_limited("job-1", 4_097, 2))
    assert _digest(base) != _digest(_limited("job-1", 4_096, 1))


@pytest.mark.parametrize("field", ["max_bundle_bytes", "per_keyword_max_references"])
@pytest.mark.parametrize("value", [None, 0, -1, True, "5", 1.5, 2.0])
def test_limit_fields_are_required_strict_positive_integers(field: str, value: Any) -> None:
    body = {**_request_body(), "max_bundle_bytes": 4_096, "per_keyword_max_references": 2}
    if value is None:
        del body[field]
    else:
        body[field] = value
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(body)
    # A budget of exactly 1 is a valid request value (the profile minimum is a separate rule).
    AutoBundleRequest.model_validate({**body, field: 1})


async def test_the_size_boundary_refuses_with_both_integers_and_publishes_nothing(
    project_root: Any, project_tmp: Any
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        first = await service.freeze_auto_bundle(
            _limited("job-a1", BIG, 3), principal_id="correction_retrieval"
        )
        measured = len(canonical_bundle_response_bytes(first))
        before = _operation_files(service)
        with pytest.raises(KnowledgeApiError) as refused:
            await service.freeze_auto_bundle(
                _limited("job-a2", measured - 1, 3), principal_id="correction_retrieval"
            )
        assert (refused.value.status_code, refused.value.code) == (
            422,
            "bundle_exceeds_client_bound",
        )
        assert refused.value.details == {"measured_bytes": measured, "bound_bytes": measured - 1}
        assert _operation_files(service) == before
        exact = await service.freeze_auto_bundle(
            _limited("job-a3", measured, 3), principal_id="correction_retrieval"
        )
        assert len(canonical_bundle_response_bytes(exact)) == measured
        again = await service.freeze_auto_bundle(
            _limited("job-a2", measured + 1, 3), principal_id="correction_retrieval"
        )
        assert again.job_id == "job-a2"


def _published(service: Any) -> list[Any]:
    """Every operation, bundle and sidecar file the service has published."""
    paths = service._paths
    return sorted(
        item
        for directory in (paths.auto_bundle_operations, paths.auto_bundles)
        if directory.exists()
        for item in directory.rglob("*")
        if item.is_file()
    )


async def test_the_server_response_cap_is_measured_on_the_canonical_served_bytes(
    project_root: Any, project_tmp: Any
) -> None:
    """Codex C2: the HTTP route serves canonical bytes, which are larger than the stored JSON."""
    async with _service(project_root, project_tmp) as env:
        service = env.service
        runtime = service._runtime
        first = await service.freeze_auto_bundle(
            _limited("job-c1", BIG, 3), principal_id="correction_retrieval"
        )
        served = len(canonical_bundle_response_bytes(first))
        stored = (service._paths.auto_bundles / f"{first.bundle_id}.json").stat().st_size
        # Precondition of the defect: the stored form is smaller, so a cap between them passes
        # a stored-bytes check while the route answers 502 response_too_large.
        assert stored < served

        def cap(limit: int) -> None:
            api = runtime.api.model_copy(update={"max_response_bytes": limit})
            service._runtime = replace(runtime, api=api)

        before = _published(service)
        cap(served - 1)
        with pytest.raises(KnowledgeApiError) as refused:
            await service.freeze_auto_bundle(
                _limited("job-c2", BIG, 3), principal_id="correction_retrieval"
            )
        assert (refused.value.status_code, refused.value.code) == (500, "auto_bundle_too_large")
        assert _published(service) == before  # a refusal publishes nothing to replay
        for job_id, limit in (("job-c3", served), ("job-c4", served + 1)):
            cap(limit)
            bundle = await service.freeze_auto_bundle(
                _limited(job_id, BIG, 3), principal_id="correction_retrieval"
            )
            assert len(canonical_bundle_response_bytes(bundle)) <= limit
            # The stored operation can be read back under the same cap (no replayed 502).
            assert (
                await service.get_auto_bundle(bundle.bundle_id, principal_id="correction_retrieval")
                == bundle
            )


async def test_the_storage_bound_is_checked_separately_on_the_stored_bytes(
    project_root: Any, project_tmp: Any
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        first = await service.freeze_auto_bundle(
            _limited("job-s1", BIG, 3), principal_id="correction_retrieval"
        )
        stored = (service._paths.auto_bundles / f"{first.bundle_id}.json").stat().st_size
        before = _published(service)
        service._auto_bundle_file_max_bytes = lambda: stored - 1
        with pytest.raises(KnowledgeApiError) as refused:
            await service.freeze_auto_bundle(
                _limited("job-s2", BIG, 3), principal_id="correction_retrieval"
            )
        assert (refused.value.status_code, refused.value.code) == (500, "auto_bundle_too_large")
        assert _published(service) == before
        service._auto_bundle_file_max_bytes = lambda: stored
        exact = await service.freeze_auto_bundle(
            _limited("job-s3", BIG, 3), principal_id="correction_retrieval"
        )
        assert exact.job_id == "job-s3"


async def test_request_k_below_the_profile_governs_and_above_it_is_refused(
    project_root: Any, project_tmp: Any
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        wide = await service.freeze_auto_bundle(
            _limited("job-k3", BIG, 3), principal_id="correction_retrieval"
        )
        narrow = await service.freeze_auto_bundle(
            _limited("job-k1", BIG, 1), principal_id="correction_retrieval"
        )
        assert narrow.threshold_set.per_keyword_max_references == 1
        assert wide.threshold_set.per_keyword_max_references == 3
        assert all(len(keyword.entries) <= 1 for keyword in narrow.keywords)
        assert [k.entries[0].blob.blob_id for k in narrow.keywords if k.entries] == [
            k.entries[0].blob.blob_id for k in wide.keywords if k.entries
        ]
        await _expect_error(
            service.freeze_auto_bundle(
                _limited("job-k4", BIG, 4), principal_id="correction_retrieval"
            ),
            422,
            "per_keyword_limit_exceeded",
        )


def test_the_size_refusal_survives_the_error_hop_and_the_client_keeps_two_integers() -> None:
    sent = REQUEST.max_bundle_bytes
    details = {"measured_bytes": sent + 400, "bound_bytes": sent}
    wire = _json_error(422, "bundle_exceeds_client_bound", "too big", details)
    body = json.loads(bytes(wire.body))
    assert body["error"]["details"] == details
    assert len(bytes(wire.body)) < 200
    service = Service(_client_built())
    service.queue = [lambda _r: httpx.Response(422, json=body)]
    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service).retrieve(
            REQUEST, now=__import__("tests.unit.test_auto_reference_client", fromlist=["NOW"]).NOW
        )
    assert (raised.value.code, raised.value.measured_bytes, raised.value.bound_bytes) == (
        "bundle_exceeds_client_bound",
        sent + 400,
        sent,
    )


@pytest.mark.parametrize("delta", [-1, 1, 1_000])
def test_a_refusal_naming_another_bound_than_the_one_sent_is_refused(delta: int) -> None:
    """Review S-F1: the echoed bound must be the budget the client sent."""
    from tests.unit.test_auto_reference_client import NOW

    sent = REQUEST.max_bundle_bytes
    details = {"measured_bytes": sent + 5_000, "bound_bytes": sent + delta}
    body = {"error": {"code": "bundle_exceeds_client_bound", "message": "x", "details": details}}
    service = Service(_client_built())
    service.queue = [lambda _r: httpx.Response(422, json=body)]
    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service).retrieve(REQUEST, now=NOW)
    assert raised.value.code == "bundle_bound_mismatch"
    assert (raised.value.measured_bytes, raised.value.bound_bytes) == (None, None)


@pytest.mark.parametrize(
    "details",
    [
        {"measured_bytes": True, "bound_bytes": 500},
        {"measured_bytes": "900", "bound_bytes": 500},
        {"measured_bytes": -1, "bound_bytes": 500},
        {"measured_bytes": 400, "bound_bytes": 500},
        {"measured_bytes": 900, "bound_bytes": 500, "message": "hostile"},
        {"measured_bytes": 900},
        [900, 500],
    ],
)
def test_hostile_error_details_keep_the_code_and_no_number(details: Any) -> None:
    body = {"error": {"code": "bundle_exceeds_client_bound", "message": "x", "details": details}}
    service = Service(_client_built())
    service.queue = [lambda _r: httpx.Response(422, json=body)]
    from tests.unit.test_auto_reference_client import NOW

    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service).retrieve(REQUEST, now=NOW)
    assert raised.value.code == "bundle_exceeds_client_bound"
    assert (raised.value.measured_bytes, raised.value.bound_bytes) == (None, None)


def test_a_client_request_for_another_budget_is_never_sent() -> None:
    service = Service(_client_built())
    other = REQUEST.model_copy(update={"max_bundle_bytes": 2_048})
    assert _code(_client(service), other) == "request_invalid"
    assert service.requests == []


def test_a_peer_that_ignores_the_budget_is_refused_with_the_client_bound() -> None:
    service = Service(_client_built())
    service.queue = [
        lambda _r: httpx.Response(
            200, headers={"content-type": "application/json"}, content=b"x" * 4_096
        )
    ]
    small = REQUEST.model_copy(update={"max_bundle_bytes": 1_024})
    from tests.unit.test_auto_reference_client import NOW

    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service, max_bundle_bytes=1_024).retrieve(small, now=NOW)
    assert raised.value.code == "response_too_large"
    assert (raised.value.measured_bytes, raised.value.bound_bytes) == (None, 1_024)


class _Failing:
    principal_id = "generation_retrieval"

    def __init__(self, error: AutoReferenceClientError) -> None:
        self._error = error

    def retrieve(self, *_: Any, **__: Any) -> Any:
        raise self._error


def test_generation_records_the_size_numbers_in_the_frozen_bundle() -> None:
    error = AutoReferenceClientError(
        "bundle_exceeds_client_bound", status=422, measured_bytes=3_000, bound_bytes=1_000
    )
    outcome = _retrieve(_two_keywords(), lambda: _Failing(error))
    bundle = outcome.bundle
    assert bundle.retrieval_failure == "bundle_exceeds_client_bound"
    assert bundle.retrieval_failure_detail == RetrievalFailureDetail(
        bound_bytes=1_000, measured_bytes=3_000
    )
    assert bundle.status == "text_only"


def test_failure_detail_is_absent_without_a_size_failure_and_keeps_old_digests() -> None:
    other = AutoReferenceClientError("index_not_active", status=409)
    bundle = _retrieve(_two_keywords(), lambda: _Failing(other)).bundle
    assert bundle.retrieval_failure_detail is None
    dumped = bundle.model_dump(mode="json")
    assert "retrieval_failure_detail" not in dumped
    # An old record (no field) rebuilds to the same digest.
    assert generation_bundle_sha256(bundle) == bundle.sha256


@pytest.mark.parametrize(
    ("failure", "detail"),
    [
        ("index_not_active", {"bound_bytes": 10}),
        ("bundle_exceeds_client_bound", {"bound_bytes": 10}),
        ("bundle_exceeds_client_bound", {"bound_bytes": 10, "measured_bytes": 10}),
        ("response_too_large", {"bound_bytes": 10, "measured_bytes": 20}),
        ("response_too_large", {"bound_bytes": 0}),
    ],
)
def test_failure_detail_must_agree_with_its_failure(failure: str, detail: dict[str, int]) -> None:
    error = AutoReferenceClientError("index_not_active", status=409)
    base = _retrieve(_two_keywords(), lambda: _Failing(error)).bundle.model_dump(mode="python")
    base.pop("sha256", None)
    with pytest.raises((ValidationError, ValueError)):
        build_generation_bundle(
            {**base, "retrieval_failure": failure, "retrieval_failure_detail": detail}
        )


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        ("response_too_large", "retrieval_failed:response_too_large"),
        ("bundle_exceeds_client_bound", "retrieval_failed:bundle_exceeds_client_bound"),
        ("knowledge_http_502", "retrieval_failed:knowledge_http_502"),
        ("some_unlisted_code", "retrieval_failed:unknown"),
        (["response_too_large"], "retrieval_failed:unknown"),
        ({"x": 1}, "retrieval_failed:unknown"),
    ],
)
def test_gate_names_a_recorded_retrieval_failure_and_never_allows_it(
    failure: Any, expected: str
) -> None:
    record = {
        "retrieval": {"status": "text_only", "failure": failure, "references": 0},
        # Contradicting evidence must not turn the failure into an allowed zero.
        "merged_vlm": {"retrieval": {"status": "ok", "sent": 0}},
    }
    reason = gate.zero_reference_reason(record)
    assert reason == expected.replace("retrieval_failed:", "retrieval_failed_contradicted:")
    clean = gate.zero_reference_reason({"retrieval": record["retrieval"]})
    assert clean == expected
    assert clean not in gate.KNOWN_ZERO_REASONS
    assert reason not in gate.KNOWN_ZERO_REASONS
    assert reason != gate.REASON_UNRECORDED
    assert gate.zero_reference_reason({"retrieval": {"status": "text_only"}}) == (
        gate.REASON_UNRECORDED
    )


def test_the_contradicted_form_is_never_allowed_and_never_resolution_eligible() -> None:
    record = {
        "retrieval": {"status": "text_only", "failure": "response_too_large"},
        "merged_vlm": {"retrieval": {"status": "ok", "sent": 0}},
    }
    reason = gate.zero_reference_reason(record)
    assert reason == "retrieval_failed_contradicted:response_too_large"
    assert reason not in gate.KNOWN_ZERO_REASONS
    # The resolution check accepts only the unrecorded reason and the pure prefix; the
    # contradicted prefix must not start with the pure one (the colon makes them disjoint).
    assert not reason.startswith(gate.RETRIEVAL_FAILED_PREFIX)
    assert reason != gate.REASON_UNRECORDED
    dropped = {
        "retrieval": {
            "status": "text_only",
            "failure": "response_too_large",
            "reference_trim": {"dropped": [{"id": "x"}]},
        }
    }
    assert gate.zero_reference_reason(dropped).startswith(gate.RETRIEVAL_FAILED_CONTRADICTED_PREFIX)


def test_gate_vocabulary_is_closed_and_free_of_allowed_zero_reasons() -> None:
    assert set(gate.RETRIEVAL_FAILURE_CODES).isdisjoint(gate.KNOWN_ZERO_REASONS)
    assert "bundle_exceeds_client_bound" in gate.RETRIEVAL_FAILURE_CODES


async def test_a_changed_limit_is_an_idempotency_conflict_and_measured_equals_served(
    project_root: Any, project_tmp: Any
) -> None:
    from image_correction.knowledge_api import _canonical_bundle_response

    async with _service(project_root, project_tmp) as env:
        service = env.service
        first = await service.freeze_auto_bundle(
            _limited("job-r1", BIG, 3), principal_id="correction_retrieval"
        )
        # Pre-mortem 12: the measured size is the length of the exact bytes the route serves.
        served = bytes(_canonical_bundle_response(first).body)
        assert served == canonical_bundle_response_bytes(first)
        # Pre-mortem 7: same job, ledger and destination with another limit is another request.
        for budget, k in ((BIG + 1, 3), (BIG, 2)):
            await _expect_error(
                service.freeze_auto_bundle(
                    _limited("job-r1", budget, k), principal_id="correction_retrieval"
                ),
                409,
                "idempotency_conflict",
            )
        again = await service.freeze_auto_bundle(
            _limited("job-r1", BIG, 3), principal_id="correction_retrieval"
        )
        assert again == first


def test_the_service_error_conversion_keeps_the_integer_details() -> None:
    from image_correction.knowledge_auto_bundles import AutoBundleError
    from image_correction.knowledge_production import _auto_api_error

    converted = _auto_api_error(
        AutoBundleError(422, "bundle_exceeds_client_bound", "m", details={"measured_bytes": 9})
    )
    assert (converted.status_code, converted.code, converted.details) == (
        422,
        "bundle_exceeds_client_bound",
        {"measured_bytes": 9},
    )
    assert _auto_api_error(AutoBundleError(422, "x", "m")).details is None
