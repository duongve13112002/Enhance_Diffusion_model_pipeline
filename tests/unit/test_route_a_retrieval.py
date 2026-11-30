"""R3-ROUTE-A-W2: the freeze request carries the picks (request v3) and degrades without them.

Pre-mortem w2-premortem items 10, 11, 37, 41 (decision 130). The knowledge client is the labelled
``Service`` double of the GEN-RETRIEVAL tests behind ``httpx.MockTransport`` (no socket) or a
labelled refusing wrapper. Nothing here is live evidence of the knowledge service.

Invariant under test (fail closed): the request is ``auto-bundle-request-v3`` exactly when a pick
rides it and carries each pick on its own keyword only; a closed binding refusal freezes the job
once more WITHOUT any pick and records the code; any other failure stays the unchanged text-only
outcome; with no pick the request, its digest and the outcome equal the pre-route-A ones.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.config import KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
from image_correction.generation_references import GenerationReferenceError
from image_correction.generation_retrieval import (
    ROUTE_A_BINDING_REFUSALS,
    RetrievalFailureDetail,
    build_retrieval_request,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_REQUEST_VERSION,
    AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
    AutoBundleRequest,
    auto_bundle_request_sha256,
    normalize_auto_bundle_request,
)
from image_correction.route_a_evidence import RouteAPick
from tests.unit.auto_reference_doubles import build_bundle
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_generation_retrieval import (
    LIMITS,
    PREFIX,
    Service,
    _client,
    _refs,
    _retrieve,
    _two_keywords,
    retrieval_settings,
)

POOL = "d" * 64
OTHER_POOL = "e" * 64


def _pick(keyword_set: Any, index: int, concept: str, pool: str = POOL) -> RouteAPick:
    keyword = keyword_set.requested[index]
    return RouteAPick(keyword.requirement_id, concept, pool, (f"asset-{concept}",))


class V3Service(Service):
    """Labelled service double that echoes the actual concept and pool digest."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == PREFIX:
            parsed = AutoBundleRequest.model_validate(json.loads(request.content))
            if parsed.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT:
                keywords = normalize_auto_bundle_request(
                    parsed,
                    max_keywords=256,
                    max_query_characters=KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
                )
                self.requests.append(request)
                self.built = build_bundle(
                    [
                        (
                            item.requirement_id,
                            item.query_text,
                            self.refs.get(item.requirement_id, []),
                        )
                        for item in keywords
                    ],
                    job_id=parsed.job_id,
                    ledger_sha256=parsed.ledger_sha256,
                    principal_id=self.signer,
                    min_cosine=self.min_cosine,
                    per_keyword=parsed.per_keyword_max_references,
                    reserve_per_keyword=parsed.reserve_per_keyword,
                    request_digest=auto_bundle_request_sha256(self.signer, parsed, keywords),
                    concepts={
                        item.requirement_id: (item.concept_id, item.pool_sha256)
                        for item in parsed.keywords
                        if item.concept_id is not None and item.pool_sha256 is not None
                    },
                )
                return httpx.Response(
                    200,
                    content=self.built.bundle_bytes,
                    headers={"content-type": "application/json"},
                )
        return super().__call__(request)


class Recorder:
    """A labelled client wrapper: records each request and refuses a v3 one with ``code``."""

    principal_id = "generation_retrieval"

    def __init__(self, inner: Any, refuse: str | Exception | None = None) -> None:
        self.inner = inner
        self.refuse = refuse
        self.requests: list[Any] = []

    def retrieve(self, request: Any, **kwargs: Any) -> Any:
        self.requests.append(request)
        if (
            self.refuse is not None
            and request.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT
        ):
            if isinstance(self.refuse, Exception):
                raise self.refuse
            raise AutoReferenceClientError(self.refuse)
        return self.inner.retrieve(request, **kwargs)


# --- the request --------------------------------------------------------------------------------


def test_picks_make_a_v3_request_with_each_pick_on_its_own_keyword_only() -> None:
    keyword_set = _two_keywords()
    cat = _pick(keyword_set, 0, "concept-cat")

    request = build_retrieval_request(
        keyword_set, job_id="job-1", picks={cat.requirement_id: cat}, **LIMITS
    )

    assert request.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT
    first, second = request.keywords
    assert (first.concept_id, first.pool_sha256) == ("concept-cat", POOL)
    assert (second.concept_id, second.pool_sha256) == (None, None)


def test_two_picks_keep_their_own_pool_digest() -> None:
    keyword_set = _two_keywords()
    cat, hat = (
        _pick(keyword_set, 0, "concept-cat"),
        _pick(keyword_set, 1, "concept-hat", OTHER_POOL),
    )

    request = build_retrieval_request(
        keyword_set,
        job_id="job-1",
        picks={cat.requirement_id: cat, hat.requirement_id: hat},
        **LIMITS,
    )

    assert [(k.concept_id, k.pool_sha256) for k in request.keywords] == [
        ("concept-cat", POOL),
        ("concept-hat", OTHER_POOL),
    ]


@pytest.mark.parametrize("picks", [None, {}])
def test_without_picks_the_request_is_the_unchanged_v1_request(
    picks: dict[str, Any] | None,
) -> None:
    keyword_set = _two_keywords()

    request = build_retrieval_request(keyword_set, job_id="job-1", picks=picks, **LIMITS)

    assert request.request_version == AUTO_BUNDLE_REQUEST_VERSION
    assert request == build_retrieval_request(keyword_set, job_id="job-1", **LIMITS)
    assert all(item.concept_id is None and item.pool_sha256 is None for item in request.keywords)
    assert "concept_id" not in request.model_dump(mode="json")["keywords"][0]


def test_a_pick_for_a_keyword_that_is_not_requested_is_refused() -> None:
    keyword_set = _two_keywords()
    ghost = RouteAPick("req_ghost", "concept-x", POOL, ("asset-x",))

    with pytest.raises(GenerationReferenceError):
        build_retrieval_request(keyword_set, job_id="job-1", picks={"req_ghost": ghost}, **LIMITS)


# --- the freeze ---------------------------------------------------------------------------------


def test_a_pick_rides_the_one_freeze_and_the_outcome_names_it() -> None:
    keyword_set = _two_keywords()
    service = V3Service(_refs(keyword_set))
    wrapper = Recorder(_client(service))
    cat = _pick(keyword_set, 0, "concept-cat")

    outcome = _retrieve(keyword_set, lambda: wrapper, picks=(cat,))

    assert [r.request_version for r in wrapper.requests] == [AUTO_BUNDLE_REQUEST_VERSION_CONCEPT]
    sent = json.loads(service.requests[0].content)["keywords"]
    assert (sent[0]["concept_id"], sent[0]["pool_sha256"]) == ("concept-cat", POOL)
    assert "concept_id" not in sent[1]
    assert outcome.route_a_picks == (cat,) and outcome.route_a_refusal is None
    assert outcome.bundle.status == "references"


def test_catalogue_stage_submits_only_picked_keywords() -> None:
    keywords = _two_keywords()
    service = V3Service(_refs(keywords))
    wrapper = Recorder(_client(service))
    chosen = RouteAPick(
        keywords.requested[0].requirement_id, "concept-cat", POOL, ("asset-cat-1", "asset-cat-2")
    )
    settings = retrieval_settings(concept_selection=selection_settings())
    result = _retrieve(keywords, lambda: wrapper, picks=(chosen,), config=settings)
    assert [row.requirement_id for row in wrapper.requests[0].keywords] == [chosen.requirement_id]
    assert [row.resolution for row in result.bundle.keywords] == ["matched", "not_retrieved"]


def test_catalogue_stage_binding_refusal_does_not_retry_as_dense_search() -> None:
    keywords = _two_keywords()
    service = Service(_refs(keywords))
    wrapper = Recorder(_client(service), refuse="concept_binding_stale")
    chosen = _pick(keywords, 0, "concept-cat")
    settings = retrieval_settings(concept_selection=selection_settings())
    result = _retrieve(keywords, lambda: wrapper, picks=(chosen,), config=settings)
    assert len(wrapper.requests) == 1
    assert result.bundle.retrieval_failure == "concept_binding_stale"
    assert not result.bundle.references


def test_catalogue_abstention_keeps_the_candidate_reason_separate_from_service_failure() -> None:
    keywords = _two_keywords()
    settings = retrieval_settings(concept_selection=selection_settings())
    result = _retrieve(
        keywords,
        lambda: pytest.fail("a catalogue abstention must make no freeze request"),
        picks=(),
        config=settings,
    )
    assert not result.bundle.references
    assert result.bundle.retrieval_failure is None
    assert result.catalogue_unselected == tuple(item.requirement_id for item in keywords.requested)


def test_echoed_request_digest_does_not_prove_the_catalogue_selection() -> None:
    keywords = _two_keywords()
    unbound_service = Service(_refs(keywords))
    chosen = _pick(keywords, 0, "concept-cat")
    settings = retrieval_settings(concept_selection=selection_settings())
    result = _retrieve(keywords, lambda: _client(unbound_service), picks=(chosen,), config=settings)
    assert result.bundle.retrieval_failure == "bundle_concept_binding_mismatch"
    assert [call.method for call in unbound_service.requests] == ["POST"]


@pytest.mark.parametrize("code", sorted(ROUTE_A_BINDING_REFUSALS))
def test_a_binding_refusal_freezes_the_job_again_without_any_pick(code: str) -> None:
    keyword_set = _two_keywords()
    service = Service(_refs(keyword_set))
    wrapper = Recorder(_client(service), refuse=code)
    picks = (_pick(keyword_set, 0, "concept-cat"), _pick(keyword_set, 1, "concept-hat"))

    outcome = _retrieve(keyword_set, lambda: wrapper, picks=picks)

    versions = [r.request_version for r in wrapper.requests]
    assert versions == [AUTO_BUNDLE_REQUEST_VERSION_CONCEPT, AUTO_BUNDLE_REQUEST_VERSION]
    assert all(k.concept_id is None for k in wrapper.requests[1].keywords)
    assert outcome.route_a_refusal == code and outcome.route_a_picks == ()
    assert outcome.bundle.status == "references" and outcome.bundle.retrieval_failure is None
    plain = _retrieve(keyword_set, lambda: _client(Service(_refs(keyword_set))))
    assert outcome.bundle.request_sha256 == plain.bundle.request_sha256


@pytest.mark.parametrize(
    "failure",
    [
        "knowledge_http_503",
        "knowledge_timeout",
        "bundle_invalid",
        "idempotency_conflict",
        AutoReferenceClientError("redirect_refused"),
        RuntimeError("boom"),
    ],
)
def test_any_other_failure_stays_the_unchanged_text_only_outcome(failure: Any) -> None:
    keyword_set = _two_keywords()
    wrapper = Recorder(_client(Service(_refs(keyword_set))), refuse=failure)
    cat = _pick(keyword_set, 0, "concept-cat")

    outcome = _retrieve(keyword_set, lambda: wrapper, picks=(cat,))

    assert len(wrapper.requests) == 1  # no second freeze, no silent degrade
    assert outcome.bundle.status == "text_only" and outcome.bundle.retrieval_failure is not None
    assert outcome.route_a_picks == () and outcome.route_a_refusal is None


def test_a_refusal_of_the_second_freeze_is_the_ordinary_failure() -> None:
    keyword_set = _two_keywords()

    class Always(Recorder):
        def retrieve(self, request: Any, **kwargs: Any) -> Any:
            self.requests.append(request)
            raise AutoReferenceClientError(
                "concept_binding_stale"
                if request.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT
                else "knowledge_http_503"
            )

    wrapper = Always(None)
    outcome = _retrieve(keyword_set, lambda: wrapper, picks=(_pick(keyword_set, 0, "concept-cat"),))

    assert len(wrapper.requests) == 2
    assert outcome.bundle.status == "text_only"
    assert outcome.bundle.retrieval_failure == "knowledge_http_503"
    assert outcome.route_a_picks == ()


def test_the_size_refusal_of_the_second_freeze_records_its_numbers() -> None:
    """Review gap 19: the retry branch records the detail like the first branch does."""
    keyword_set = _two_keywords()

    class SizeOnRetry(Recorder):
        def retrieve(self, request: Any, **kwargs: Any) -> Any:
            self.requests.append(request)
            if request.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT:
                raise AutoReferenceClientError("concept_binding_stale")
            raise AutoReferenceClientError(
                "bundle_exceeds_client_bound", measured_bytes=900, bound_bytes=500
            )

    wrapper = SizeOnRetry(None)
    outcome = _retrieve(keyword_set, lambda: wrapper, picks=(_pick(keyword_set, 0, "concept-cat"),))

    assert [r.request_version for r in wrapper.requests] == [
        AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
        AUTO_BUNDLE_REQUEST_VERSION,
    ]
    assert all(k.concept_id is None for k in wrapper.requests[1].keywords)
    assert outcome.bundle.status == "text_only"
    assert outcome.bundle.retrieval_failure == "bundle_exceeds_client_bound"
    assert outcome.bundle.retrieval_failure_detail == RetrievalFailureDetail(
        bound_bytes=500, measured_bytes=900
    )
    assert outcome.route_a_picks == ()


def test_two_picks_for_one_keyword_or_an_unknown_keyword_are_refused_before_the_client() -> None:
    keyword_set = _two_keywords()
    created: list[int] = []

    def factory() -> Any:
        created.append(1)
        return Recorder(_client(Service(_refs(keyword_set))))

    cat = _pick(keyword_set, 0, "concept-cat")
    twin = _pick(keyword_set, 0, "concept-twin")
    ghost = RouteAPick("req_ghost", "concept-x", POOL, ("asset-x",))
    for picks in ((cat, twin), (ghost,)):
        with pytest.raises(GenerationReferenceError):
            _retrieve(keyword_set, factory, picks=picks)
    assert created == []


def test_mode_off_retrieval_is_byte_identical_with_and_without_the_new_argument() -> None:
    keyword_set = _two_keywords()
    first = _retrieve(keyword_set, lambda: _client(Service(_refs(keyword_set))))
    second = _retrieve(keyword_set, lambda: _client(Service(_refs(keyword_set))), picks=())

    assert first.bundle == second.bundle and first.bundle.sha256 == second.bundle.sha256
    assert (second.route_a_picks, second.route_a_refusal) == ((), None)
    assert "route_a" not in second.bundle.model_dump(mode="json")
    assert retrieval_settings().concept_selection is None
    assert "concept_selection" not in retrieval_settings().model_dump(mode="json")


@given(st.lists(st.sampled_from(sorted(ROUTE_A_BINDING_REFUSALS)), min_size=1, max_size=1))
def test_property_the_refusal_vocabulary_is_closed_lowercase_codes(codes: list[str]) -> None:
    assert all(code == code.lower() and code.startswith("concept_") for code in codes)
    assert len(ROUTE_A_BINDING_REFUSALS) == 6
