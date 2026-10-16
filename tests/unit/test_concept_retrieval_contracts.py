"""R3-CONCEPT-WIRING C2: the strict ``concept-retrieval-v1`` wire models and their invariants."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_retrieval_contracts import (
    CONCEPT_RETRIEVAL_CONTRACT_VERSION,
    RETRIEVAL_FAILURES,
    ConceptEvidenceWire,
    ConceptRetrievalIdentity,
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    MentionSpanWire,
    canonical_response_bytes,
    failed_response,
    request_sha256,
)

SHA = "a" * 64
IDENTITY = {
    "snapshot_id": "rev-1",
    "catalogue_sha256": SHA,
    "embedder_identity_sha256": SHA,
    "reranker_identity_sha256": SHA,
    "restorer_identity_sha256": SHA,
    "profile_sha256": SHA,
}


def evidence(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "concept_id": "c-1",
        "name": "pho",
        "description": "noodle soup",
        "origin": "plain",
        "check": "not_required",
        "rank": 1,
        "rerank_probability": 0.9,
        "raw_cosine": 0.5,
        "mention_spans": [{"start": 0, "end": 3}],
        "asset_ids": ["asset-1"],
    }
    return {**base, **changes}


def response(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "contract_version": CONCEPT_RETRIEVAL_CONTRACT_VERSION,
        "job_id": "job-1",
        "request_sha256": SHA,
        "status": "ok",
        "failure": None,
        "identity": IDENTITY,
        "concepts": [evidence()],
        "withheld": [],
        "seconds": 0.5,
    }
    return {**base, **changes}


def request() -> ConceptRetrievalRequest:
    return ConceptRetrievalRequest(
        contract_version="concept-retrieval-v1", job_id="job-1", text="bun bo hue"
    )


def test_a_well_formed_response_validates_and_round_trips_canonically() -> None:
    parsed = ConceptRetrievalResponse.model_validate(response())
    data = canonical_response_bytes(parsed)
    assert ConceptRetrievalResponse.model_validate(json.loads(data)) == parsed
    assert canonical_response_bytes(parsed) == data


@pytest.mark.parametrize("model", [ConceptRetrievalRequest, ConceptRetrievalIdentity])
def test_models_refuse_unknown_fields(model: Any) -> None:
    payload = (
        {"contract_version": "concept-retrieval-v1", "job_id": "j", "text": "t"}
        if model is ConceptRetrievalRequest
        else dict(IDENTITY)
    )
    with pytest.raises(ValidationError):
        model.model_validate({**payload, "extra": 1})


def test_a_response_refuses_unknown_fields_and_another_version() -> None:
    with pytest.raises(ValidationError):
        ConceptRetrievalResponse.model_validate(response(extra=1))
    with pytest.raises(ValidationError):
        ConceptRetrievalResponse.model_validate(response(contract_version="concept-retrieval-v2"))


@pytest.mark.parametrize(
    "changes",
    [
        {"origin": "plain", "check": "passed"},
        {"origin": "flagged_only", "check": "not_required"},
        {"origin": "whole_only", "check": "passed"},
        {"origin": "restored_only", "check": "failed"},
        {"rerank_probability": float("nan")},
        {"raw_cosine": 1.5},
        {"raw_cosine": float("inf")},
        {"asset_ids": ["asset-1", "asset-1"]},
        {"concept_id": "bad id"},
        {"rank": 0},
        {"mention_spans": [{"start": 3, "end": 3}]},
        {"mention_spans": [{"start": -1, "end": 3}]},
        {"mention_spans": [{"start": 0, "end": 3}] * 17},
        {"rerank_probability": "0.9"},
    ],
)
def test_an_evidence_entry_that_breaks_an_invariant_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConceptEvidenceWire.model_validate(evidence(**changes))


@pytest.mark.parametrize("origin", ["whole_only", "restored_only"])
def test_an_origin_without_a_source_window_carries_no_span(origin: str) -> None:
    with pytest.raises(ValidationError):
        ConceptEvidenceWire.model_validate(
            evidence(origin=origin, check="passed", mention_spans=[{"start": 0, "end": 2}])
        )
    spanless = ConceptEvidenceWire.model_validate(
        evidence(origin=origin, check="passed", mention_spans=[])
    )
    assert spanless.mention_spans == ()


def test_a_flagged_candidate_keeps_its_spans_and_its_check() -> None:
    flagged = ConceptEvidenceWire.model_validate(evidence(origin="flagged_only", check="failed"))
    assert flagged.check == "failed"
    assert flagged.mention_spans == (MentionSpanWire(start=0, end=3),)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "failed"},
        {"status": "ok", "failure": "internal_error"},
        {"identity": None},
        {"seconds": -0.1},
        {"seconds": float("nan")},
        {"concepts": [evidence(), evidence()]},
        {"concepts": [evidence(), evidence(concept_id="c-2", rank=1)]},
        {"concepts": [evidence(rank=2), evidence(concept_id="c-2", rank=1)]},
        {"withheld": [{"concept_id": "c-1", "origin": "flagged_only"}]},
        {"withheld": [{"concept_id": "c-9", "origin": "plain"}]},
        {"request_sha256": "A" * 64},
        {"job_id": "bad job"},
    ],
)
def test_a_response_that_breaks_an_invariant_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConceptRetrievalResponse.model_validate(response(**changes))


def test_a_failed_response_names_its_code_and_returns_no_concepts() -> None:
    with pytest.raises(ValidationError):
        ConceptRetrievalResponse.model_validate(
            response(status="failed", failure="no_mentions", concepts=[evidence()])
        )
    with pytest.raises(ValidationError):
        ConceptRetrievalResponse.model_validate(
            response(status="failed", failure="not_a_code", concepts=[])
        )
    for code in RETRIEVAL_FAILURES:
        failed = failed_response(request(), code, seconds=0.0)
        assert (failed.status, failed.failure, failed.concepts) == ("failed", code, ())
        assert failed.request_sha256 == request().sha256()
    with pytest.raises(ValueError, match="closed vocabulary"):
        failed_response(request(), "unknown_code", seconds=0.0)


def test_the_request_digest_binds_the_job_and_the_exact_text() -> None:
    assert request().sha256() == request_sha256("job-1", "bun bo hue")
    assert request_sha256("job-1", "bun bo hue") != request_sha256("job-2", "bun bo hue")
    assert request_sha256("job-1", "bun bo hue") != request_sha256("job-1", "bun bo hue ")


@given(
    job=st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,20}", fullmatch=True),
    first=st.text(min_size=1, max_size=40),
    second=st.text(min_size=1, max_size=40),
)
def test_property_distinct_texts_never_share_a_request_digest(
    job: str, first: str, second: str
) -> None:
    if first != second:
        assert request_sha256(job, first) != request_sha256(job, second)


@given(start=st.integers(min_value=0, max_value=500), end=st.integers(min_value=1, max_value=500))
def test_property_a_span_is_valid_exactly_when_it_is_non_empty(start: int, end: int) -> None:
    if end > start:
        assert MentionSpanWire(start=start, end=end).end == end
    else:
        with pytest.raises(ValidationError):
            MentionSpanWire(start=start, end=end)


def test_the_request_refuses_an_empty_text_a_bad_job_and_an_oversized_text() -> None:
    for payload in (
        {"contract_version": "concept-retrieval-v1", "job_id": "j", "text": ""},
        {"contract_version": "concept-retrieval-v1", "job_id": "a b", "text": "t"},
        {"contract_version": "concept-retrieval-v1", "job_id": "j", "text": "x" * 65_537},
        {"contract_version": "concept-retrieval-v0", "job_id": "j", "text": "t"},
        {"contract_version": "concept-retrieval-v1", "job_id": "j", "text": 7},
    ):
        with pytest.raises(ValidationError):
            ConceptRetrievalRequest.model_validate(payload)
