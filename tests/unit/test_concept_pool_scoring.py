"""R3-ROUTE-A W1: the pure pool scorer, the binding registry and the wire contract.

Pure functions and real contract models; no model, store or network. The harness parity checks
prove the spike harness and the service call one implementation.
"""

from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import concept_pool_scoring as scoring
from image_correction.concept_pool_binding import (
    PoolBinding,
    PoolBindingError,
    PoolBindingRegistry,
)
from image_correction.concept_pool_contracts import (
    CONCEPT_POOL_CONTRACT_VERSION,
    MAX_WIRE_POOL_CONCEPTS,
    POOL_FAILURES,
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolSettingsWire,
    canonical_pool_response_bytes,
    failed_pool_response,
    ok_pool_response,
    pool_request_sha256,
    pool_sha256,
    query_sha256,
)
from image_correction.concept_retrieval_contracts import MAX_WIRE_TEXT_CHARACTERS
from scripts.retrieval_eval import concept_route

SHA = "c" * 64


# Scoring.


def test_first_sentence_cuts_at_the_sentence_end_then_at_a_word_boundary() -> None:
    assert scoring.first_sentence("Beef noodle soup. Served hot.", 300) == "Beef noodle soup."
    assert scoring.first_sentence("No end here", 300) == "No end here"
    assert scoring.first_sentence("one two three four", 9) == "one two"
    assert scoring.first_sentence("abcdefghij", 4) == "abcd"
    assert scoring.first_sentence("  spaced \n out   text.  Next", 300) == "spaced out text."
    assert scoring.first_sentence("", 10) == ""
    assert scoring.first_sentence("v1.2 is a version. Next", 300) == "v1.2 is a version."


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3"])
def test_the_description_cut_must_be_a_positive_integer(bad: Any) -> None:
    with pytest.raises(scoring.PoolScoringError):
        scoring.first_sentence("text", bad)


def test_the_second_vector_is_the_label_plus_the_marked_short_description() -> None:
    assert scoring.vector_texts("Pho", "") == ("Pho",)
    assert scoring.vector_texts("Pho", "Beef soup.") == (
        "Pho",
        "Pho\nDescription: Beef soup.",
    )
    assert scoring.DESCRIPTION_MARK == "\nDescription: "


def test_a_concept_scores_by_its_best_vector_and_ties_break_by_id() -> None:
    ranked = scoring.rank_concepts(
        (1.0, 0.0),
        {"b": [(0.0, 1.0), (1.0, 0.0)], "a": [(1.0, 0.0)], "c": [(0.0, 1.0)]},
    )
    assert [concept for concept, _ in ranked] == ["a", "b", "c"]
    assert [score for _, score in ranked] == pytest.approx([1.0, 1.0, 0.0])


_NONZERO_VECTOR = st.tuples(st.integers(-3, 3), st.integers(-3, 3)).filter(any)


@given(
    original=_NONZERO_VECTOR,
    restored=_NONZERO_VECTOR,
    concepts=st.dictionaries(
        st.sampled_from(["z", "c", "a"]), st.lists(_NONZERO_VECTOR, min_size=1, max_size=2)
    ),
)
def test_combined_ranking_takes_the_max_for_each_concept(
    original: tuple[int, int],
    restored: tuple[int, int],
    concepts: dict[str, list[tuple[int, int]]],
) -> None:
    original_scores = dict(scoring.rank_concepts(original, concepts))
    restored_scores = dict(scoring.rank_concepts(restored, concepts))
    expected = sorted(
        ((key, max(original_scores[key], restored_scores[key])) for key in concepts),
        key=lambda item: (-item[1], item[0]),
    )
    assert scoring.rank_concepts(original, concepts, restored_vector=restored) == expected
    assert scoring.rank_concepts(original, concepts, restored_vector=original) == list(
        original_scores.items()
    )


def test_a_concept_without_a_vector_or_with_a_bad_vector_is_refused() -> None:
    with pytest.raises(scoring.PoolScoringError, match="at least one vector"):
        scoring.rank_concepts((1.0, 0.0), {"a": []})
    for bad in ((0.0, 0.0), (math.nan, 1.0), (math.inf, 1.0)):
        with pytest.raises(Exception, match="cosine"):
            scoring.rank_concepts((1.0, 0.0), {"a": [bad]})


def test_the_pool_is_the_top_k_at_or_above_the_threshold() -> None:
    ranked = [("a", 0.9), ("b", 0.5), ("c", 0.35), ("d", 0.2)]
    assert scoring.pool_of(ranked, 2, 0.35) == [("a", 0.9), ("b", 0.5)]
    assert scoring.pool_of(ranked, 3, 0.35) == [("a", 0.9), ("b", 0.5), ("c", 0.35)]
    assert scoring.pool_of(ranked, 4, 0.35) == [("a", 0.9), ("b", 0.5), ("c", 0.35)]
    assert scoring.pool_of(ranked, 4, None) == ranked
    assert scoring.pool_of(ranked, 1, 0.95) == []


@pytest.mark.parametrize("k", [0, -1, True, 1.0])
def test_a_non_positive_or_non_integer_k_is_refused(k: Any) -> None:
    with pytest.raises(scoring.PoolScoringError):
        scoring.pool_of([("a", 1.0)], k, 0.0)


@pytest.mark.parametrize("threshold", [math.nan, math.inf, -math.inf, True, "0.3"])
def test_a_non_finite_or_non_numeric_threshold_is_refused(threshold: Any) -> None:
    with pytest.raises(scoring.PoolScoringError):
        scoring.pool_of([("a", 1.0)], 1, threshold)


@given(
    scores=st.dictionaries(
        st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True),
        st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
        max_size=12,
    ),
    k=st.integers(min_value=1, max_value=6),
    threshold=st.floats(min_value=-1.0, max_value=1.0, allow_nan=False),
)
def test_property_a_pool_is_at_most_k_descending_and_never_below_the_threshold(
    scores: dict[str, float], k: int, threshold: float
) -> None:
    ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    chosen = scoring.pool_of(ranked, k, threshold)
    assert len(chosen) <= k
    assert chosen == ranked[: len(chosen)]
    assert all(score >= threshold for _, score in chosen)
    # Nothing at or above the threshold is skipped inside the top k.
    assert len(chosen) == len([pair for pair in ranked[:k] if pair[1] >= threshold])


def test_the_spike_harness_calls_the_service_implementation() -> None:
    assert concept_route.DESCRIPTION_MARK == scoring.DESCRIPTION_MARK
    text = "Beef noodle soup. Served hot, with herbs."
    assert concept_route.first_sentence(text, 12) == scoring.first_sentence(text, 12)
    vectors = {"b": [(0.0, 1.0)], "a": [(1.0, 0.0), (0.5, 0.5)]}
    assert concept_route.rank_concepts((1.0, 0.0), vectors) == scoring.rank_concepts(
        (1.0, 0.0), vectors
    )
    ranked = [("a", 0.9), ("b", 0.1)]
    assert concept_route.pool_of(ranked, 2, 0.35) == scoring.pool_of(ranked, 2, 0.35)


CONCEPT_TEXTS = (
    Path(__file__).resolve().parents[2] / "evaluation-data/r3-concept-route-a/concept-texts-v1.csv"
)


def measured_rows() -> list[concept_route.ConceptText]:
    digest = hashlib.sha256(CONCEPT_TEXTS.read_bytes()).hexdigest()
    return concept_route.load_concept_csv(CONCEPT_TEXTS, digest)


def test_the_service_texts_equal_the_measured_vector_texts_of_every_frozen_concept() -> None:
    rows = measured_rows()
    assert len(rows) == 27
    assert [bool(row.short_description) for row in rows].count(True) == 16
    for row in rows:
        label, short = scoring.concept_texts(row.label, row.short_description, 300)
        assert scoring.vector_texts(label, short) == row.vector_texts(), row.concept_id


def test_a_longer_store_description_cuts_to_the_measured_first_sentence() -> None:
    # The frozen rows hold the cut text; the store holds the whole description after it.
    ended = [row for row in measured_rows() if row.short_description.endswith((".", "!", "?"))]
    assert ended
    for row in ended:
        whole = f"{row.short_description} Một câu khác. Và thêm nữa."
        label, short = scoring.concept_texts(row.label, whole, 300)
        assert scoring.vector_texts(label, short) == row.vector_texts(), row.concept_id


def test_an_empty_or_label_equal_description_has_no_second_vector() -> None:
    assert scoring.concept_texts("Basenji", "", 300) == ("Basenji", "")
    assert scoring.concept_texts("Basenji", "  BASENJI ", 300) == ("Basenji", "")
    assert scoring.concept_texts("Basenji", "Basenji dog.", 300) == ("Basenji", "Basenji dog.")


def test_label_and_description_are_nfc_cleaned_before_the_sentence_cut() -> None:
    nfd = unicodedata.normalize("NFD", "Phở bò")
    label, short = scoring.concept_texts(f" {nfd}\n", f"{nfd}  nóng .  Hai.", 300)
    assert label == "Phở bò"
    assert short == "Phở bò nóng ."
    assert unicodedata.is_normalized("NFC", short)
    nfc = scoring.concept_texts("Phở bò", "Phở bò nóng . Hai.", 300)
    assert scoring.vector_texts(label, short) == scoring.vector_texts(*nfc)


# Binding registry.


def binding(**changes: Any) -> PoolBinding:
    values: dict[str, Any] = {
        "job_id": "job-1",
        "query_sha256": SHA,
        "snapshot_id": "rev-1",
        "catalogue_sha256": SHA,
        "concepts": {"c1": ("a1",)},
    }
    return PoolBinding(**{**values, **changes})


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_a_recorded_binding_is_found_for_its_principal_and_digest_only() -> None:
    registry = PoolBindingRegistry(max_entries=4, ttl_seconds=10.0)
    registry.record("p1", "d" * 64, binding())

    assert registry.lookup("p1", "d" * 64) == binding()
    assert registry.lookup("p2", "d" * 64) is None
    assert registry.lookup("p1", "e" * 64) is None


def test_an_entry_expires_at_its_ttl_and_the_purge_is_exact() -> None:
    clock = Clock()
    registry = PoolBindingRegistry(max_entries=4, ttl_seconds=10.0, monotonic=clock)
    registry.record("p1", "d" * 64, binding())
    clock.now = 109.999
    assert registry.lookup("p1", "d" * 64) is not None
    clock.now = 110.0
    assert registry.lookup("p1", "d" * 64) is None
    assert len(registry) == 0


def test_the_oldest_entry_is_evicted_beyond_the_entry_bound() -> None:
    registry = PoolBindingRegistry(max_entries=2, ttl_seconds=10.0)
    for index in range(3):
        registry.record("p1", f"{index}" * 64, binding(job_id=f"job-{index}"))

    assert len(registry) == 2
    assert registry.lookup("p1", "0" * 64) is None
    assert registry.lookup("p1", "1" * 64) is not None
    assert registry.lookup("p1", "2" * 64) is not None


def test_recording_again_refreshes_the_age_and_keeps_one_entry() -> None:
    clock = Clock()
    registry = PoolBindingRegistry(max_entries=2, ttl_seconds=10.0, monotonic=clock)
    registry.record("p1", "d" * 64, binding())
    clock.now = 108.0
    registry.record("p1", "d" * 64, binding(job_id="job-2"))
    clock.now = 115.0
    found = registry.lookup("p1", "d" * 64)

    assert found is not None and found.job_id == "job-2" and len(registry) == 1


@pytest.mark.parametrize("entries", [0, -1, True, 1.5])
def test_the_registry_refuses_a_bad_entry_bound(entries: Any) -> None:
    with pytest.raises(PoolBindingError):
        PoolBindingRegistry(max_entries=entries, ttl_seconds=1.0)


@pytest.mark.parametrize("ttl", [0, -1.0, math.nan, math.inf, True, "5"])
def test_the_registry_refuses_a_bad_ttl(ttl: Any) -> None:
    with pytest.raises(PoolBindingError):
        PoolBindingRegistry(max_entries=1, ttl_seconds=ttl)


def test_a_record_needs_its_principal_and_digest() -> None:
    registry = PoolBindingRegistry(max_entries=1, ttl_seconds=1.0)
    for principal, digest in (("", "d" * 64), ("p1", "")):
        with pytest.raises(PoolBindingError):
            registry.record(principal, digest, binding())


# Wire contract.


def request(**changes: Any) -> dict[str, Any]:
    return {
        "contract_version": CONCEPT_POOL_CONTRACT_VERSION,
        "job_id": "job-1",
        "text": "phở bò",
        **changes,
    }


def identity() -> ConceptPoolIdentity:
    return ConceptPoolIdentity(
        snapshot_id="rev-1",
        catalogue_sha256=SHA,
        embedder_identity_sha256=SHA,
        restorer_identity_sha256=None,
        profile_sha256=SHA,
    )


def concept(concept_id: str = "c1", rank: int = 1, score: float = 0.9) -> PoolConceptWire:
    return PoolConceptWire(
        concept_id=concept_id,
        name="Pho",
        description="Beef soup.",
        rank=rank,
        score=score,
        asset_ids=("a1",),
    )


def ok_response(pool: tuple[PoolConceptWire, ...] | None = None, **settings: Any) -> Any:
    values = {"k": 2, "t": 0.35, "restoration": False, "description_max_characters": 300}
    return ok_pool_response(
        ConceptPoolRequest.model_validate(request()),
        query="phở bò",
        identity=identity(),
        settings=PoolSettingsWire(**{**values, **settings}),
        restoration="off",
        restored_text=None,
        pool=(concept(),) if pool is None else pool,
        seconds=0.5,
    )


def test_pool_wire_bounds() -> None:
    ConceptPoolRequest.model_validate(request())
    ConceptPoolRequest.model_validate(request(contract_version="concept-pool-v2"))
    ConceptPoolRequest.model_validate(request(text="x" * MAX_WIRE_TEXT_CHARACTERS))
    for bad in (
        request(text=""),
        request(text="x" * (MAX_WIRE_TEXT_CHARACTERS + 1)),
        request(job_id=""),
        request(job_id="a b"),
        request(job_id="j" * 129),
        request(contract_version="concept-pool-v3"),
        request(extra=1),
        {key: value for key, value in request().items() if key != "text"},
    ):
        with pytest.raises(ValidationError):
            ConceptPoolRequest.model_validate(bad)


def test_the_pool_cap_and_failure_vocabulary_are_the_documented_ones() -> None:
    assert MAX_WIRE_POOL_CONCEPTS == 256
    assert set(POOL_FAILURES) == {
        "text_unusable",
        "prompt_too_long",
        "catalogue_unusable",
        "embedder_failed",
        "restorer_failed",
        "retrieval_timeout",
        "retrieval_busy",
        "internal_error",
    }
    for code in POOL_FAILURES:
        answer = failed_pool_response(
            ConceptPoolRequest.model_validate(request()), code, seconds=0.1
        )
        assert answer.status == "failed" and answer.failure == code and answer.pool == ()
    with pytest.raises(ValueError):
        failed_pool_response(ConceptPoolRequest.model_validate(request()), "made_up", seconds=0.1)


def test_an_ok_pool_validates_and_its_digest_covers_everything_but_timing() -> None:
    first, second = ok_response(), ok_response()
    assert first.pool_sha256 == pool_sha256(first)
    again = ok_pool_response(
        ConceptPoolRequest.model_validate(request()),
        query="phở bò",
        identity=identity(),
        settings=PoolSettingsWire(k=2, t=0.35, restoration=False, description_max_characters=300),
        restoration="off",
        restored_text=None,
        pool=(concept(),),
        seconds=9.0,
    )
    assert again.pool_sha256 == first.pool_sha256 == second.pool_sha256
    for changed in (
        ok_response(k=3),
        ok_response(t=0.5),
        ok_response(description_max_characters=100),
        ok_response(pool=(concept(score=0.8),)),
        ok_response(pool=(concept(concept_id="c2"),)),
    ):
        assert changed.pool_sha256 != first.pool_sha256


def test_the_request_digest_binds_job_and_raw_text() -> None:
    assert pool_request_sha256("job-1", "a") != pool_request_sha256("job-2", "a")
    assert pool_request_sha256("job-1", "a") != pool_request_sha256("job-1", "b")
    assert query_sha256("phở bò") == hashlib.sha256("phở bò".encode()).hexdigest()


def test_pool_digest_is_pinned() -> None:
    """The canonical bytes are platform-neutral, so the digest is one fixed value."""

    response = ok_response()
    assert response.pool_sha256 == PINNED_POOL_SHA256
    text = canonical_pool_response_bytes(response).decode("utf-8")
    assert "\n" not in text and ", " not in text and '": ' not in text
    assert json.loads(text) == response.model_dump(mode="json")


# A drift detector: the value was produced by this implementation, so it proves stability across
# platforms and releases, and the independent re-derivation in the test below proves the rule.
PINNED_POOL_SHA256 = "68c1a8b5725a7229608b424cc4b63e1ae3008b48ca12c3ef48ae87280ae46762"


def test_pool_digest_matches_an_independent_derivation() -> None:
    body = {
        "contract_version": "concept-pool-v1",
        "job_id": "job-1",
        "request_sha256": pool_request_sha256("job-1", "phở bò"),
        "query_sha256": hashlib.sha256("phở bò".encode()).hexdigest(),
        "identity": {
            "snapshot_id": "rev-1",
            "catalogue_sha256": SHA,
            "embedder_identity_sha256": SHA,
            "restorer_identity_sha256": None,
            "profile_sha256": SHA,
        },
        "settings": {"k": 2, "t": 0.35, "restoration": False, "description_max_characters": 300},
        "restoration": "off",
        "restored_text": None,
        "pool": [
            {
                "concept_id": "c1",
                "name": "Pho",
                "description": "Beef soup.",
                "rank": 1,
                "score": 0.9,
                "asset_ids": ["a1"],
            }
        ],
    }
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert ok_response().pool_sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    "tamper",
    [
        {"pool_sha256": "0" * 64},
        {"status": "failed"},
        {"failure": "internal_error"},
        {"seconds": -1.0},
        {"restoration": "restored"},
        {"restored_text": "x"},
        {"extra": 1},
    ],
)
def test_a_tampered_ok_response_is_refused(tamper: dict[str, Any]) -> None:
    body = ok_response().model_dump(mode="json")
    with pytest.raises(ValidationError):
        ConceptPoolResponse.model_validate({**body, **tamper})


def test_an_ok_pool_must_be_consistent_in_size_rank_order_and_threshold() -> None:
    with pytest.raises(ValidationError, match="larger than its k"):
        ok_response(pool=(concept("c1", 1, 0.9), concept("c2", 2, 0.8)), k=1)
    with pytest.raises(ValidationError, match="consecutive"):
        ok_response(pool=(concept("c1", 2, 0.9),))
    with pytest.raises(ValidationError, match="descending"):
        ok_response(pool=(concept("c1", 1, 0.5), concept("c2", 2, 0.8)))
    with pytest.raises(ValidationError, match="threshold"):
        ok_response(pool=(concept("c1", 1, 0.1),))
    with pytest.raises(ValidationError, match="unique"):
        ok_response(pool=(concept("c1", 1, 0.9), concept("c1", 2, 0.8)))


def test_a_pooled_concept_has_assets_and_a_finite_bounded_score() -> None:
    body = concept().model_dump(mode="json")
    for bad in (
        {"asset_ids": []},
        {"asset_ids": ["a1", "a1"]},
        {"asset_ids": ["bad id"]},
        {"score": 1.5},
        {"score": math.nan},
        {"rank": 0},
        {"concept_id": "bad id"},
        {"concept_id": "x" * 65},
    ):
        with pytest.raises(ValidationError):
            PoolConceptWire.model_validate({**body, **bad})
