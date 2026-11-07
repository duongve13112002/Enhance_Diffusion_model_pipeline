"""Decision 555 (1B): the SAM English-concept call on a cloud provider.

The provider verifier (Claude or Gemini choke point) is a labelled double; the client, the call
counter, ``english_concept``, the concept record and the production reader are the real ones.
Nothing here is live evidence and no network is used.

Fail-closed allowlist invariant under test: a concept call is sent only by a client bound to a job
that allows cloud use and that the verifier admits, under the profile's per-job limit, with no
image; every other case raises ``QwenClientError`` and the concept record reads
``sam_concept_vlm_failed`` (or ``sam_concept_reply_invalid`` when a reply arrived and failed
validation). Nothing falls back to another provider.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_claude_count_attestation import CANDIDATE_PNG, SOURCE_PNG
from test_correction_pipeline import image_payload
from test_sam_count_attestation import IDENTITY, TRANSLATOR
from test_sam_count_route import ScriptedSam

from image_correction.concept_provider_clients import (
    CODE_CALL_CAP,
    CODE_IMAGE_REFUSED,
    CODE_NOT_ADMITTED,
    CODE_NOT_BOUND,
    CODE_PROVIDER_FAILED,
    CODE_REPLY_INVALID,
    CloudConceptClient,
    JobCallCounter,
)
from image_correction.concept_selection_schema import CLOUD_NOT_ALLOWED, JOB_NOT_REGISTERED
from image_correction.count_route_reading import CountRouteRow, SamCountRouteReader, SamRouteReading
from image_correction.editor_contracts import ImageRole
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.qwen_client import QwenClientError
from image_correction.sam_count_route import (
    SAM_CONCEPT_REVISION,
    english_concept,
    parse_concept_reply,
    render_concept_prompt,
)

ORIGINAL = hashlib.sha256(b"original prompt").hexdigest()
OTHER = hashlib.sha256(b"another prompt").hexdigest()
FRENCH = frozenset({"fr"})


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DoubleVerifier:
    """A labelled double of the metered provider call (the Claude or Gemini choke point)."""

    model_id = "double-model"

    def __init__(
        self,
        phrases: Mapping[str, str | None] | None = None,
        *,
        raw: str | None = None,
        error: Exception | None = None,
        registered: Sequence[str] = (ORIGINAL,),
        prior: int = 0,
        window: int | None = None,
        ledger_error: Exception | None = None,
    ) -> None:
        self.phrases = dict(phrases or {})
        self.raw = raw
        self.error = error
        self.registered = frozenset(registered)
        self.calls: list[dict[str, Any]] = []
        # The ledger side of the double: calls booked before this process (``prior``), the
        # window's total size (``None``: unlimited) and an unreadable ledger (``ledger_error``).
        self.prior = prior
        self.window = window
        self.ledger_error = ledger_error

    def booked_calls(self, job_prefix: str) -> int:
        if self.ledger_error is not None:
            raise self.ledger_error
        return self.prior + sum(call["job"].startswith(job_prefix) for call in self.calls)

    def window_remaining(self) -> int | None:
        if self.ledger_error is not None:
            raise self.ledger_error
        if self.window is None:
            return None
        return max(0, self.window - self.prior - len(self.calls))

    def admission_refusal(self, *, allow_cloud: bool, original_prompt_sha256: str) -> str | None:
        if allow_cloud is not True:
            return CLOUD_NOT_ALLOWED
        if original_prompt_sha256 not in self.registered:
            return JOB_NOT_REGISTERED
        return None

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[Any],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> VerifierReply:
        self.calls.append(
            {
                "images": tuple(images),
                "job": owner_run_id,
                "timeout": timeout_seconds,
                "user": user_text,
                "schema": dict(response_schema),
            }
        )
        if self.error is not None:
            raise self.error
        entity = json.loads(user_text)["entity"]
        content = self.raw or json.dumps({"english_noun_phrase": self.phrases.get(entity)})
        return VerifierReply(
            content, digest(content), self.model_id, call_id=f"call-{len(self.calls)}"
        )


def client(
    verifier: DoubleVerifier,
    *,
    limit: int | None = None,
    job: str = "job-1",
    allow_cloud: bool = True,
    original: str | None = ORIGINAL,
    counter: JobCallCounter | None = None,
    provider: str = "claude",
) -> CloudConceptClient:
    bound = CloudConceptClient(
        provider_id=provider, verifier=verifier, counter=counter or JobCallCounter(limit)
    )
    bound.bind_job(job_id=job, allow_cloud=allow_cloud, original_prompt_sha256=original)
    return bound


def concept(bound: CloudConceptClient | None, entity: str = "tasse") -> Any:
    return english_concept(
        job_id="job-1",
        entity=entity,
        languages=FRENCH,
        client=bound,
        vlm_identity_sha256=TRANSLATOR,
        owner_run_id="owner-1",
        timeout_seconds=30.0,
        copy_max_distance=1,
        verbatim_languages=frozenset({"en"}),
    )


def request(bound: CloudConceptClient, entity: str = "tasse", **changes: Any) -> Any:
    prompt, schema = render_concept_prompt(entity, FRENCH)
    arguments: dict[str, Any] = {
        "prompt": prompt,
        "images": (),
        "owner_run_id": "owner-1",
        "validator": parse_concept_reply,
        "expected_schema": schema,
        "timeout_seconds": 30.0,
    }
    return bound.request_validated(**(arguments | changes))


# --- the client ------------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_a_bound_admitted_job_makes_one_counted_call_and_returns_an_owned_reply(
    provider: str,
) -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    bound = client(verifier, provider=provider)

    result = request(bound)

    assert result.value == "cup" and result.repaired is False
    (call,) = verifier.calls
    assert call["images"] == () and call["job"] == "job-1" and call["timeout"] == 30.0
    (raw,) = result.raw_responses
    assert (raw.provider_id, raw.stage, raw.prompt_revision) == (
        provider,
        "sam_concept",
        SAM_CONCEPT_REVISION,
    )
    assert raw.identity_verified is True and raw.owner_run_id == "owner-1"
    assert raw.sha256 == digest(raw.content) and raw.call_id_sha256 == digest("call-1")
    assert raw.model == raw.model_identity == "double-model"


def test_the_concept_record_of_a_cloud_translation_is_the_local_one() -> None:
    record = concept(client(DoubleVerifier({"tasse": "cup"})))

    assert (record.phrase, record.refusal, record.concept_source) == ("cup", None, "vlm_english_v1")
    assert record.vlm_identity_sha256 == TRANSLATOR and record.response_sha256 is not None


@pytest.mark.parametrize(
    ("allow_cloud", "original", "code"),
    [
        (False, ORIGINAL, CODE_NOT_ADMITTED),
        (True, OTHER, CODE_NOT_ADMITTED),
        (True, None, CODE_NOT_BOUND),
        (True, "", CODE_NOT_BOUND),
    ],
)
def test_a_job_the_provider_does_not_admit_makes_no_call(
    allow_cloud: bool, original: str | None, code: str
) -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    bound = client(verifier, allow_cloud=allow_cloud, original=original)

    with pytest.raises(QwenClientError) as refused:
        request(bound)

    assert refused.value.code == code and refused.value.raw_responses == ()
    assert verifier.calls == []
    assert concept(bound).refusal == "sam_concept_vlm_failed"


def test_an_unbound_client_makes_no_call() -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    unbound = CloudConceptClient(
        provider_id="gemini", verifier=verifier, counter=JobCallCounter(None)
    )

    with pytest.raises(QwenClientError) as refused:
        request(unbound)

    assert refused.value.code == CODE_NOT_BOUND and verifier.calls == []


def test_an_image_is_never_sent() -> None:
    verifier = DoubleVerifier({"tasse": "cup"})

    with pytest.raises(QwenClientError) as refused:
        request(client(verifier), images=(object(),))

    assert refused.value.code == CODE_IMAGE_REFUSED and verifier.calls == []


@pytest.mark.parametrize("missing", ["expected_schema", "timeout_seconds"])
def test_a_call_without_its_schema_or_deadline_is_not_sent(missing: str) -> None:
    verifier = DoubleVerifier({"tasse": "cup"})

    with pytest.raises(QwenClientError) as refused:
        request(client(verifier), **{missing: None})

    assert refused.value.code == CODE_NOT_BOUND and verifier.calls == []


def test_the_per_job_limit_is_the_profiles_value_and_counts_every_attempt() -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    counter = JobCallCounter(2)
    first = client(verifier, counter=counter)

    request(first)
    request(first)
    with pytest.raises(QwenClientError) as refused:
        request(first)
    # A later client of the same factory shares the counter, and another job has its own.
    with pytest.raises(QwenClientError):
        request(client(verifier, counter=counter))
    request(client(verifier, counter=counter, job="job-2"))

    assert refused.value.code == CODE_CALL_CAP
    assert len(verifier.calls) == 3 and counter.spent("job-1") == 2


def test_the_job_table_is_bounded_and_the_least_recently_used_job_leaves_first() -> None:
    counter = JobCallCounter(1, tracked_jobs=2)
    assert counter.reserve("a") and counter.reserve("b")
    assert not counter.reserve("a")  # at its limit: refused, and not refreshed by the refusal
    assert counter.reserve("c")  # a third job evicts the oldest ("a")

    assert (counter.spent("a"), counter.spent("b"), counter.spent("c")) == (0, 1, 1)


def test_a_job_that_is_still_tracked_keeps_its_limit_over_many_other_jobs() -> None:
    counter = JobCallCounter(1, tracked_jobs=3)
    assert counter.reserve("live")
    for index in range(2):
        assert counter.reserve(f"other-{index}")
    assert not counter.reserve("live")
    assert counter.spent("live") == 1


def test_a_call_refreshes_its_job_so_a_running_job_is_not_the_one_evicted() -> None:
    counter = JobCallCounter(2, tracked_jobs=2)
    assert counter.reserve("running") and counter.reserve("finished")
    assert counter.reserve("running")  # the running job is now the most recent
    assert counter.reserve("new")  # evicts "finished", the least recently used

    assert (counter.spent("running"), counter.spent("finished"), counter.spent("new")) == (2, 0, 1)
    assert not counter.reserve("running")


@pytest.mark.parametrize("tracked", [0, -1, True, 1.5, None])
def test_a_counter_that_tracks_no_job_is_refused(tracked: Any) -> None:
    with pytest.raises(ValueError, match="at least one job"):
        JobCallCounter(1, tracked_jobs=tracked)


def test_a_non_default_tracked_job_bound_is_taken() -> None:
    counter = JobCallCounter(None, tracked_jobs=1)
    counter.reserve("a")
    counter.reserve("b")

    assert counter.spent("a") == 0 and counter.spent("b") == 1


def test_a_failed_call_still_counts_against_the_limit() -> None:
    verifier = DoubleVerifier(error=ReferenceVerifierError("provider_failure"))
    bound = client(verifier, limit=1)

    with pytest.raises(QwenClientError) as failed:
        request(bound)
    with pytest.raises(QwenClientError) as capped:
        request(bound)

    assert (failed.value.code, capped.value.code) == (CODE_PROVIDER_FAILED, CODE_CALL_CAP)
    assert len(verifier.calls) == 1


def test_an_unlimited_job_is_never_capped() -> None:
    verifier = DoubleVerifier({"tasse": "cup"})
    bound = client(verifier, limit=None)

    for _ in range(25):
        request(bound)

    assert len(verifier.calls) == 25


@pytest.mark.parametrize("error", [ReferenceVerifierError("rate_limited"), RuntimeError("boom")])
def test_a_provider_fault_is_a_failed_call_without_a_reply(error: Exception) -> None:
    bound = client(DoubleVerifier(error=error))

    with pytest.raises(QwenClientError) as failed:
        request(bound)

    assert failed.value.code == CODE_PROVIDER_FAILED and failed.value.raw_responses == ()
    assert concept(bound).refusal == "sam_concept_vlm_failed"


@pytest.mark.parametrize("raw", ['{"english_noun_phrase": 3}', "[]", "not json", "{}"])
def test_a_reply_that_does_not_validate_keeps_its_owned_raw_response(raw: str) -> None:
    verifier = DoubleVerifier(raw=raw)

    with pytest.raises(QwenClientError) as invalid:
        request(client(verifier))

    assert invalid.value.code == CODE_REPLY_INVALID
    (kept,) = invalid.value.raw_responses
    assert kept.content == raw and kept.sha256 == digest(raw)
    record = concept(client(DoubleVerifier(raw=raw)))
    assert record.refusal == "sam_concept_reply_invalid" and record.response_sha256 == digest(raw)


def test_a_null_or_refused_phrase_keeps_the_local_refusals() -> None:
    assert concept(client(DoubleVerifier({"tasse": None}))).refusal == "sam_concept_unavailable"
    assert (
        concept(client(DoubleVerifier({"tasse": "Cup of tea!"}))).refusal
        == "sam_concept_phrase_refused"
    )
    # The copy guard still refuses an untranslated entity text.
    assert (
        concept(client(DoubleVerifier({"tasse": "tasses"}))).refusal == "sam_concept_untranslated"
    )


def test_a_reply_whose_digest_disagrees_is_a_failed_call() -> None:
    class Tampered(DoubleVerifier):
        def __call__(self, **arguments: Any) -> VerifierReply:
            reply = super().__call__(**arguments)
            return VerifierReply(reply.content, digest("other"), reply.model, call_id="call-1")

    with pytest.raises(QwenClientError) as failed:
        request(client(Tampered({"tasse": "cup"})))

    assert failed.value.code == CODE_PROVIDER_FAILED and failed.value.raw_responses == ()


def test_a_provider_outside_the_cloud_vocabulary_is_refused() -> None:
    with pytest.raises(ValueError, match="claude or gemini"):
        CloudConceptClient(
            provider_id="local", verifier=DoubleVerifier(), counter=JobCallCounter(None)
        )


@given(
    limit=st.one_of(st.none(), st.integers(min_value=1, max_value=6)),
    jobs=st.lists(st.sampled_from(["a", "b", "c"]), max_size=30),
)
def test_the_job_counter_never_admits_more_than_the_limit(
    limit: int | None, jobs: list[str]
) -> None:
    # Decision 130: the counter's invariant against an independent tally.
    counter = JobCallCounter(limit)
    admitted: dict[str, int] = {}
    for job in jobs:
        if counter.reserve(job):
            admitted[job] = admitted.get(job, 0) + 1
    for job in "abc":
        assert counter.spent(job) == admitted.get(job, 0)
        assert limit is None or counter.spent(job) <= limit
        expected = jobs.count(job) if limit is None else min(jobs.count(job), limit)
        assert counter.spent(job) == expected


# --- the production reader -------------------------------------------------------------------


def reader_over(verifier: DoubleVerifier, *, limit: int | None = None) -> tuple[Any, ScriptedSam]:
    counter = JobCallCounter(limit)
    candidate = image_payload("candidate", ImageRole.CANDIDATE, CANDIDATE_PNG)
    source = image_payload("source", ImageRole.SOURCE, SOURCE_PNG)
    double = ScriptedSam(
        IDENTITY, {candidate.descriptor.sha256: {"cup": 2}, source.descriptor.sha256: {"cup": 4}}
    )

    @contextmanager
    def factory() -> Iterator[CloudConceptClient]:
        yield CloudConceptClient(provider_id="claude", verifier=verifier, counter=counter)

    reader = SamCountRouteReader(
        identity=IDENTITY,
        translator_sha256=TRANSLATOR,
        executor=double,
        concept_client=factory,
        timeout_seconds=30.0,
        concept_timeout_seconds=30.0,
        copy_max_distance=1,
        verbatim_languages=frozenset({"en"}),
    )
    return reader, double


def read(reader: Any, **changes: Any) -> Any:
    source = image_payload("source", ImageRole.SOURCE, SOURCE_PNG)
    candidate = image_payload("candidate", ImageRole.CANDIDATE, CANDIDATE_PNG)
    row = CountRouteRow(
        requirement_id="q1",
        kind="total",
        text="3 tasses",
        entity="tasses",
        source_total=None,
        languages=("fr",),
    )
    arguments: dict[str, Any] = {
        "job_id": "job-1",
        "service_id": "service",
        "rows": (row,),
        "source": source,
        "candidate": candidate,
        "planner_provider_id": "qwen",
        "planner_model_id": "planner",
        "allow_cloud": True,
        "original_prompt_sha256": ORIGINAL,
    }
    return asyncio.run(reader.read(**(arguments | changes)))


def test_the_reader_binds_the_job_and_counts_the_cloud_translation() -> None:
    verifier = DoubleVerifier({"tasses": "cup"})
    reader, sam = reader_over(verifier)

    readings = read(reader)

    (reading,) = readings.readings
    assert isinstance(reading, SamRouteReading)
    assert reading.concept.phrase == "cup" and reading.candidate is not None
    assert reading.candidate.count == 2 and readings.refusal is None
    assert len(verifier.calls) == 1 and verifier.calls[0]["job"] == "job-1"
    assert len(sam.requests) == 1


@pytest.mark.parametrize(
    "changes",
    [{"allow_cloud": False}, {"original_prompt_sha256": OTHER}, {"original_prompt_sha256": None}],
)
def test_the_reader_sends_nothing_for_a_job_the_provider_does_not_admit(
    changes: dict[str, Any],
) -> None:
    verifier = DoubleVerifier({"tasses": "cup"})
    reader, sam = reader_over(verifier)

    readings = read(reader, **changes)

    (reading,) = readings.readings
    assert reading.concept.refusal == "sam_concept_vlm_failed"
    assert verifier.calls == [] and sam.requests == []
    assert readings.refusal == "count_route_call_failed"


def test_the_reader_fails_closed_when_the_job_limit_is_spent() -> None:
    verifier = DoubleVerifier({"tasses": "cup"})
    reader, _sam = reader_over(verifier, limit=1)

    first = read(reader)
    second = read(reader)

    assert first.readings[0].concept.phrase == "cup"
    assert second.readings[0].concept.refusal == "sam_concept_vlm_failed"
    assert len(verifier.calls) == 1
