"""R3-COUNT-ROUTES slice 2c: the ``sam`` count route (R-256; decisions 316(5), 318).

Fail-closed allowlist invariants under test:
- SAM is asked only for a concept ``concept_phrase`` accepts: the verbatim ENTITY text of a
  claim read in exactly English, or the configured VLM's English phrase; every other outcome
  is a closed refusal and no SAM query;
- a SAM count is a reading only when it is clean (``detected`` with at most ``max_count``
  candidates, or ``not_detected``) from a contract-0.2 response whose provenance and applied
  thresholds equal the qualified identity;
- the application builds the observation from its own reading of the stored text and the
  F4 functions judge it; a failed VLM or SAM call is a failed row (the run cannot pass).

CPU only: SAM and the VLM are labelled doubles; nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import yaml
from count_qualification_doubles import label, write_case_images
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError
from test_automatic_config import ROOT

import image_correction.correction_production as production_module
import image_correction.count_qualification as qualification_module
from image_correction.audit_plan import RequirementStatus
from image_correction.config import RuntimeSettings
from image_correction.count_qualification import (
    SAM_KIND_REVISIONS,
    CountQualificationError,
    CountQualificationReport,
    CountVerifierSet,
    concept_verbatim_languages,
    reader_identity,
    route_differences,
    route_identity,
    run_sam_qualification,
    sam_count_identity,
    set_digest,
    write_report,
)
from image_correction.language_fields import CountReading
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientError, QwenValidatedResult
from image_correction.sam3_client import Sam3ClientError, validate_sam_response
from image_correction.sam3_contracts import (
    SamCandidate,
    SamQuery,
    SamQueryResult,
    SamRequest,
    SamResponse,
    SamThresholds,
)
from image_correction.sam_count_route import (
    CONCEPT_REFUSALS,
    SamConceptRecord,
    SamCountIdentity,
    concept_phrase,
    concept_source,
    count_on_image,
    english_concept,
    parse_concept_reply,
    render_concept_prompt,
    sam_count,
    sam_reading,
)
from scripts import count_verifier_qualification as script
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

PROFILE = "configs/evaluation/r3-gen-8gb.example.yaml"
# Test-only thresholds of the tiny sets here (the profiles use decision 308b: 60 and 1).
LENIENT = {"min_cases": 1, "max_false_attestations": 0, "confidence": 0.95}
# Test-only sam block values (non-default: the profile's source counter uses 127 and 300 s).
SAM_BLOCK = {
    "max_count": 32,
    "timeout_seconds": 60.0,
    "verbatim_languages": ["en"],
    "concept_timeout_seconds": 30.0,
    "concept_copy_max_distance": 1,
    "concept_provider_id": "local",
    "concept_max_calls_per_job": None,
}
REPORT = "runs/count/sam.json"
SIDE = 4
COC = "cốc"  # Vietnamese "cup", kept verbatim as multilingual fixture text
TASSES = "tasses"  # French "cups", multilingual fixture text
# Test-only language tags a claim may be read in (``en`` among them: it may be English).
TAGS = ("de", "en", "es", "fr", "it", "vi")


def sam_document(count_set: CountVerifierSet | None = None, **sam: Any) -> dict[str, Any]:
    """The 8 GB example profile with the sam count route on (test-only set digest)."""

    document: dict[str, Any] = yaml.safe_load((ROOT / PROFILE).read_text(encoding="utf-8"))
    digest = "1" * 64 if count_set is None else set_digest(count_set)
    document["count_verification"].update(
        route="sam",
        use="qualify_only",
        qualification={"set_sha256": digest, **LENIENT},
        relative_count={"method": "unverified"},
        sam={**SAM_BLOCK, **sam},
    )
    return document


def runtime(document: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(document))


def mask_candidate(query_id: str, index: int, candidate_id: str | None = None) -> SamCandidate:
    image = Image.new("L", (SIDE, SIDE), 0)
    image.putpixel((index % SIDE, (index // SIDE) % SIDE), 255)
    mask = validate_mask_png(encode_binary_mask(image), width=SIDE, height=SIDE)
    return SamCandidate(
        candidate_id=candidate_id or f"c-{index}",
        query_id=query_id,
        score=0.9,
        box=mask.box,
        area_pixels=mask.area_pixels,
        mask_png_base64=base64.b64encode(mask.png).decode(),
        mask_sha256=mask.sha256,
    )


class ScriptedSam:
    """Labelled SAM double: answers each query from ``truth`` (image digest -> phrase -> n)."""

    def __init__(
        self,
        identity: SamCountIdentity,
        truth: dict[str, dict[str, int]],
        *,
        thresholds: SamThresholds | None = None,
        version: str = "0.2",
        fail: bool = False,
    ) -> None:
        self.identity = identity
        self.truth = truth
        self.thresholds = thresholds or identity.thresholds
        self.version = version
        self.fail = fail
        self.requests: list[SamRequest] = []

    def segment(self, work_item: Any, *, timeout_seconds: float) -> SamResponse:
        request = work_item.request
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("labelled injected SAM failure")
        results = []
        for query in request.queries:
            shown = min(self.truth[request.image_sha256][query.text], query.max_candidates)
            results.append(
                SamQueryResult(
                    query_id=query.query_id,
                    status="detected" if shown else "not_detected",
                    candidates=tuple(mask_candidate(query.query_id, i) for i in range(shown)),
                )
            )
        return SamResponse(
            schema_version=self.version,  # type: ignore[arg-type]
            thresholds=self.thresholds if self.version == "0.2" else None,
            request_id=request.request_id,
            image_id=request.image_id,
            results=tuple(results),
            provenance=self.identity.provenance,
        )


class Raw:
    """Labelled stand-in of an owned raw response (only its digest is read)."""

    def __init__(self, digest: str) -> None:
        self.sha256 = digest


class ScriptedConcepts:
    """Labelled VLM double of ``QwenClient.request_validated`` for the concept call."""

    def __init__(self, replies: dict[str, Any], *, error: Exception | None = None) -> None:
        self.replies = replies
        self.error = error
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def request_validated(self, *, prompt: Any, images: Any, validator: Any, **_: Any) -> Any:
        assert images == () and prompt.images == ()
        payload = json.loads(prompt.user_text)
        self.calls.append((payload["entity"], tuple(payload["languages"])))
        if self.error is not None:
            raise self.error
        return QwenValidatedResult(
            value=validator({"english_noun_phrase": self.replies[payload["entity"]]}),
            raw_responses=(Raw("e" * 64),),  # type: ignore[arg-type]
            repaired=False,
        )


# --- contract 0.2: the applied thresholds travel with the response ----------------------------


def test_contract_0_2_reports_thresholds_and_0_1_stays_byte_identical() -> None:
    identity = sam_count_identity(runtime(sam_document()))
    base: dict[str, Any] = {
        "request_id": "r",
        "image_id": "i",
        "results": (),
        "provenance": identity.provenance,
    }
    old = SamResponse(**base)
    assert "thresholds" not in old.model_dump(mode="json")
    new = SamResponse(**base, schema_version="0.2", thresholds=identity.thresholds)
    assert new.model_dump(mode="json")["thresholds"] == {
        "instance_threshold": 0.5,
        "mask_threshold": 0.5,
    }
    for broken in ({**base, "schema_version": "0.2"}, {**base, "thresholds": identity.thresholds}):
        with pytest.raises(ValidationError, match=r"contract 0.2 exactly"):
            SamResponse(**broken)
    request = SamRequest(
        schema_version="0.2",
        request_id="r",
        image_id="i",
        image_sha256="a" * 64,
        image_width=4,
        image_height=4,
        queries=(SamQuery(query_id="q", text="cups", max_candidates=1),),
        timeout_seconds=30.0,
    )
    # An old server answering a 0.2 request with a 0.1 response is refused by the client.
    with pytest.raises(Sam3ClientError, match="contract"):
        validate_sam_response(old, request)


# --- the English concept (316(5)) -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("cups", "cups"),
        ("  Red   Cups ", "red cups"),
        ("coffee-mugs", "coffee-mugs"),
        ("ﬁsh", "fish"),  # NFKC folds the ligature to ASCII
        ("3 cups", None),  # a token of digits alone is a number, not a noun
        ("f-16", "f-16"),  # a digit inside a name is English SAM can take
        ("3d glasses", "3d glasses"),
        ("2x4 lumber", "2x4 lumber"),
        ("007", None),
        ("-", None),
        ("٣ cups", None),  # a numeral of another script is not ASCII
        # No word of any language is read (decisions 576, 577): a spelled number, a quantity word
        # or a determiner is the planner's business (``plain_noun_phrase``), not a list here.
        ("three cups", "three cups"),
        ("a red small wooden toy car", None),
        ("tách", None),
        ("cups!", None),
        ("-cups", None),
        ("", None),
        ("x" * 65, None),
        (None, None),
    ],
)
def test_the_concept_phrase_is_short_ascii_with_a_letter_in_every_token(
    text: Any, phrase: str | None
) -> None:
    assert concept_phrase(text) == phrase


@given(st.text(max_size=80))
def test_an_accepted_phrase_is_folded_ascii_and_stable(text: str) -> None:
    phrase = concept_phrase(text)
    if phrase is not None:
        assert phrase.isascii() and phrase == phrase.casefold()
        assert 1 <= len(phrase.split()) <= 5 and len(phrase) <= 64
        assert all(any(c.isalpha() for c in token) for token in phrase.split())
        assert concept_phrase(phrase) == phrase


EN_ONLY = frozenset({"en"})


def test_only_a_claim_wholly_in_the_profiles_verbatim_languages_is_verbatim() -> None:
    assert concept_source(frozenset({"en"}), EN_ONLY) == "verbatim_en"
    for languages in (frozenset(), frozenset({"vi"}), frozenset({"en", "fr"})):
        assert concept_source(languages, EN_ONLY) == "vlm_english_v1"


def test_the_verbatim_languages_are_the_profiles_not_a_constant() -> None:
    # A non-default override: a profile that lets SAM read en and fr as written.
    both = frozenset({"en", "fr"})
    assert concept_source(frozenset({"fr"}), both) == "verbatim_en"
    assert concept_source(frozenset({"en", "fr"}), both) == "verbatim_en"
    assert concept_source(frozenset({"en", "vi"}), both) == "vlm_english_v1"
    # The English tag is not special: a set that omits it converts an English claim.
    assert concept_source(frozenset({"en"}), frozenset({"fr"})) == "vlm_english_v1"
    assert concept_source(frozenset({"en"}), frozenset()) == "vlm_english_v1"


def concept(
    client: Any,
    entity: str,
    languages: frozenset[str],
    copy_max_distance: int | None = 1,
    verbatim_languages: frozenset[str] = EN_ONLY,
) -> SamConceptRecord:
    return english_concept(
        job_id="job-1",
        entity=entity,
        languages=languages,
        client=client,
        vlm_identity_sha256="d" * 64,
        owner_run_id="run-1",
        timeout_seconds=30.0,
        copy_max_distance=copy_max_distance,
        verbatim_languages=verbatim_languages,
    )


def test_an_english_claim_makes_no_call_and_another_converts() -> None:
    client = ScriptedConcepts({COC: "cups"})
    verbatim = concept(client, "cups", frozenset({"en"}))
    assert (verbatim.phrase, verbatim.concept_source, verbatim.prompt_revision) == (
        "cups",
        "verbatim_en",
        None,
    )
    converted = concept(client, COC, frozenset({"vi"}))
    assert (converted.phrase, converted.refusal, converted.response_sha256) == (
        "cups",
        None,
        "e" * 64,
    )
    assert converted.prompt_revision == "SAM_CONCEPT_EN_V01"
    assert client.calls == [(COC, ("vi",))]
    refused = concept(client, "3 cups", frozenset({"en"}))
    assert (refused.phrase, refused.refusal) == (None, "sam_concept_phrase_refused")
    assert len(client.calls) == 1


@pytest.mark.parametrize(
    ("client", "refusal"),
    [
        (ScriptedConcepts({COC: None}), "sam_concept_unavailable"),
        (ScriptedConcepts({COC: "3 cups"}), "sam_concept_phrase_refused"),
        (ScriptedConcepts({COC: "tách"}), "sam_concept_phrase_refused"),
        (
            ScriptedConcepts(
                {},
                error=QwenClientError(
                    "response_validation_failed", "test-only", raw_responses=(Raw("f" * 64),)
                ),
            ),
            "sam_concept_reply_invalid",
        ),
        (
            ScriptedConcepts({}, error=QwenClientError("timeout", "test-only")),
            "sam_concept_vlm_failed",
        ),
        (ScriptedConcepts({}, error=RuntimeError("test-only")), "sam_concept_vlm_failed"),
        (None, "sam_concept_vlm_failed"),
    ],
)
def test_every_concept_failure_is_a_closed_refusal(client: Any, refusal: str) -> None:
    record = concept(client, COC, frozenset({"vi"}))
    assert record.phrase is None and record.refusal == refusal and refusal in CONCEPT_REFUSALS
    assert (record.response_sha256 is None) == (refusal == "sam_concept_vlm_failed")


def test_the_concept_prompt_is_text_only_and_the_reply_strict() -> None:
    prompt, schema = render_concept_prompt(COC, frozenset({"vi", "en"}))
    assert prompt.images == () and json.loads(prompt.user_text)["languages"] == ["en", "vi"]
    assert schema["required"] == ["english_noun_phrase"]
    assert parse_concept_reply({"english_noun_phrase": None}) is None
    for broken in ({}, {"english_noun_phrase": 3}, {"english_noun_phrase": "a", "x": 1}):
        with pytest.raises(ValidationError):
            parse_concept_reply(broken)


@pytest.mark.parametrize(
    "change",
    [
        {"phrase": "Cups"},
        {"refusal": "sam_concept_unavailable"},
        {"prompt_revision": None},
        {"languages": ("vi", "en")},
        {"concept_source": "verbatim_en"},
        {"response_sha256": None},
    ],
)
def test_a_concept_record_refuses_incoherent_fields(change: dict[str, Any]) -> None:
    good = concept(ScriptedConcepts({COC: "cups"}), COC, frozenset({"en", "vi"}))
    with pytest.raises(ValidationError):
        SamConceptRecord.model_validate(good.model_dump() | change)


# --- the count rule sam_count_v1 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "shown", "duplicate", "expected"),
    [
        ("detected", 3, False, ("counted", 3)),
        ("detected", 4, False, ("counted", 4)),
        ("detected", 5, False, ("over_limit", None)),
        ("not_detected", 0, False, ("not_detected", 0)),
        ("review_required", 2, False, ("review_required", None)),
        ("resource_limited", 0, False, ("resource_limited", None)),
        ("detected", 2, True, ("review_required", None)),
    ],
)
def test_the_count_rule(status: str, shown: int, duplicate: bool, expected: Any) -> None:
    result = SamQueryResult.model_construct(
        query_id="q",
        status=status,
        candidates=tuple(
            mask_candidate("q", index, "c-0" if duplicate else None) for index in range(shown)
        ),
    )
    assert sam_count(result, 4) == expected


def _count(sam: Any, identity: SamCountIdentity, **changes: Any) -> Any:
    arguments: dict[str, Any] = {
        "executor": sam,
        "identity": identity,
        "request_id": "count-r",
        "image_id": "count-i",
        "image_sha256": "a" * 64,
        "image_bytes": b"test-only",
        "width": SIDE,
        "height": SIDE,
        "phrases": ("cups", "cups", "red cups"),
        "timeout_seconds": 30.0,
    }
    return count_on_image(**(arguments | changes))


def test_one_request_per_image_reads_each_distinct_concept() -> None:
    identity = sam_count_identity(runtime(sam_document()))
    sam = ScriptedSam(identity, {"a" * 64: {"cups": 3, "red cups": 200}})
    first, second = _count(sam, identity)
    assert (first.phrase, first.status, first.count) == ("cups", "counted", 3)
    assert (second.phrase, second.status, second.count) == ("red cups", "over_limit", None)
    (request,) = sam.requests
    assert request.schema_version == "0.2"
    assert [query.max_candidates for query in request.queries] == [33, 33]
    assert {query.selection for query in request.queries} == {"all"}


@pytest.mark.parametrize(
    ("change", "status"),
    [
        (
            {"thresholds": SamThresholds(instance_threshold=0.4, mask_threshold=0.5)},
            "provenance_mismatch",
        ),
        (
            {"thresholds": SamThresholds(instance_threshold=0.5, mask_threshold=0.6)},
            "provenance_mismatch",
        ),
        ({"version": "0.1"}, "provenance_mismatch"),
        ({"fail": True}, "sam_failed"),
    ],
)
def test_a_response_of_another_identity_or_a_failure_is_no_reading(
    change: dict[str, Any], status: str
) -> None:
    identity = sam_count_identity(runtime(sam_document()))
    sam = ScriptedSam(identity, {"a" * 64: {"cups": 3, "red cups": 1}}, **change)
    records = _count(sam, identity)
    assert {item.status for item in records} == {status}
    assert {item.count for item in records} == {None}


def test_a_response_of_another_provenance_is_no_reading() -> None:
    identity = sam_count_identity(runtime(sam_document()))
    other = identity.provenance.model_copy(update={"model_revision": "f" * 40})
    assert other != identity.provenance
    sam = ScriptedSam(
        SamCountIdentity(other, identity.thresholds, identity.max_count), {"a" * 64: {"cups": 3}}
    )
    (record,) = _count(sam, identity, phrases=("cups",))
    assert record.status == "provenance_mismatch"


def test_no_executor_or_no_time_left_is_unavailable() -> None:
    identity = sam_count_identity(runtime(sam_document()))
    assert {item.status for item in _count(None, identity)} == {"sam_unavailable"}
    sam = ScriptedSam(identity, {})
    late = _count(sam, identity, deadline_monotonic=0.0, monotonic=lambda: 5.0)
    assert {item.status for item in late} == {"sam_unavailable"} and sam.requests == []
    with pytest.raises(ValueError, match="accepted concept"):
        _count(sam, identity, phrases=("3 cups",))


# --- the reading: the application's observation -----------------------------------------------


@pytest.mark.parametrize(
    ("text", "candidate", "source", "relative", "reading", "status"),
    [
        (
            "3 cups",
            3,
            None,
            False,
            CountReading("total", 3, None, "single", True, "cups"),
            RequirementStatus.SATISFIED,
        ),
        (
            "three cups",
            3,
            None,
            False,
            CountReading("total", 3, None, "single", False, "cups"),
            RequirementStatus.SATISFIED,
        ),
        (
            "3 cups",
            4,
            None,
            False,
            CountReading("total", 3, None, "single", True, "cups"),
            RequirementStatus.VIOLATED,
        ),
        (
            "3 cups",
            0,
            None,
            False,
            CountReading("total", 3, None, "single", True, "cups"),
            RequirementStatus.VIOLATED,
        ),
        (
            "3 cups",
            None,
            None,
            False,
            CountReading("total", 3, None, "single", True, "cups"),
            RequirementStatus.UNVERIFIABLE,
        ),
        (
            "add 1 more cups",
            3,
            2,
            True,
            CountReading("added", 1, None, "single", True, "cups"),
            RequirementStatus.SATISFIED,
        ),
        (
            "add 1 more cups",
            4,
            2,
            True,
            CountReading("added", 1, None, "single", True, "cups"),
            RequirementStatus.VIOLATED,
        ),
        (
            "add 1 more cups",
            3,
            None,
            True,
            CountReading("added", 1, None, "single", True, "cups"),
            RequirementStatus.UNVERIFIABLE,
        ),
    ],
)
def test_the_reading_is_the_applications(
    text: str,
    candidate: int | None,
    source: int | None,
    relative: bool,
    reading: CountReading,
    status: Any,
) -> None:
    # The number is the planner's checked reading (a test-only oracle here), never a word of text.
    found, observation = sam_reading(
        text,
        "cups",
        candidate,
        relative=relative,
        source=source,
        fields=True,
        reading=reading,
    )
    assert found is status
    if status is not RequirementStatus.UNVERIFIABLE:
        assert observation is not None and observation.observed == candidate


# --- configuration and identity ---------------------------------------------------------------


def test_the_concept_settings_belong_to_every_sam_use() -> None:
    document = sam_document()
    runtime(document)
    for field in ("concept_timeout_seconds", "concept_copy_max_distance"):
        missing = copy.deepcopy(document)
        missing["count_verification"]["sam"].pop(field)
        with pytest.raises(ValidationError, match="concept_copy_max_distance belongs exactly"):
            runtime(missing)
    document["count_verification"]["sam"].pop("concept_copy_max_distance")
    document["count_verification"]["sam"].pop("concept_timeout_seconds")
    with pytest.raises(ValidationError, match="concept_timeout_seconds"):
        runtime(document)


def source_counter_document() -> dict[str, Any]:
    # A profile whose SAM block serves only method B's source counter (G2j).
    document = yaml.safe_load((ROOT / PROFILE).read_text(encoding="utf-8"))
    sam = document["count_verification"]["sam"]
    sam.update(
        concept_timeout_seconds=30.0,
        concept_copy_max_distance=1,
        concept_provider_id="local",
        concept_max_calls_per_job=None,
    )
    return document


def test_the_source_counter_sam_loads_with_its_concept_settings_and_honours_an_override() -> None:
    document = source_counter_document()
    sam = runtime(document).count_verification.sam
    assert sam is not None and sam.concept_timeout_seconds == 30.0
    document["count_verification"]["sam"].update(
        concept_timeout_seconds=12.5, concept_copy_max_distance=2, concept_max_calls_per_job=3
    )
    sam = runtime(document).count_verification.sam
    assert sam is not None
    assert (sam.concept_timeout_seconds, sam.concept_copy_max_distance) == (12.5, 2)
    assert sam.concept_max_calls_per_job == 3


@pytest.mark.parametrize(
    "field",
    [
        "concept_timeout_seconds",
        "concept_copy_max_distance",
        "concept_provider_id",
        "concept_max_calls_per_job",
    ],
)
def test_a_source_counter_sam_without_a_concept_setting_is_refused(field: str) -> None:
    document = source_counter_document()
    document["count_verification"]["sam"].pop(field)
    with pytest.raises(ValidationError, match=r"concept_"):
        runtime(document)


def test_verbatim_languages_is_a_required_profile_value_with_no_default() -> None:
    document = sam_document()
    assert document["count_verification"]["sam"]["verbatim_languages"] == ["en"]
    document["count_verification"]["sam"].pop("verbatim_languages")
    with pytest.raises(ValidationError, match="verbatim_languages"):
        runtime(document)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ([], "at least 1"),
        (["en-GB"], "primary language subtags"),
        (["en", "en"], "distinct"),
        (["en", "EN"], "distinct"),
        (["e"], "RFC 5646"),
        ([""], "RFC 5646"),
        ("en", "valid tuple|valid list|tuple"),
        ([1], "RFC 5646|string"),
    ],
)
def test_verbatim_languages_refuses_a_malformed_value(value: Any, message: str) -> None:
    document = sam_document()
    document["count_verification"]["sam"]["verbatim_languages"] = value
    with pytest.raises(ValidationError, match=message):
        runtime(document)


def test_verbatim_languages_override_reaches_the_reader_and_the_route_identity() -> None:
    document = sam_document()
    document["count_verification"]["sam"]["verbatim_languages"] = ["fr", "en"]
    settings = runtime(document)
    sam = settings.count_verification.sam
    assert sam is not None and sam.verbatim_languages == ("en", "fr")
    concept = route_identity(settings)["sam"]["concept"]
    assert list(concept["verbatim_languages"]) == ["en", "fr"]
    assert concept_verbatim_languages(route_identity(settings)["sam"]) == frozenset({"en", "fr"})


@pytest.mark.parametrize("value", [None, [], [""], ["fr", "en"], "en"])
def test_a_route_identity_without_a_sorted_tag_list_is_refused(value: Any) -> None:
    identity = {"concept": {} if value is None else {"verbatim_languages": value}}
    with pytest.raises(ValueError, match="verbatim_languages"):
        concept_verbatim_languages(identity)


@pytest.mark.parametrize("distance", [0, 2])
def test_the_production_reader_guards_copies_at_the_configured_distance(
    monkeypatch: pytest.MonkeyPatch, distance: int
) -> None:
    from types import SimpleNamespace

    from image_correction import count_source_counter

    # Labelled doubles: the SAM executor and the VLM client stand in for the services.
    monkeypatch.setattr(production_module, "_support_preview_executor", lambda _resolved: None)
    monkeypatch.setattr(count_source_counter, "verification_client_context", lambda _r: None)
    settings = runtime(sam_document(concept_copy_max_distance=distance))
    reader = production_module._member_reader(SimpleNamespace(settings=settings), "sam")
    assert reader._copy_max_distance == distance  # type: ignore[attr-defined]
    assert reader._verbatim_languages == frozenset({"en"})  # type: ignore[attr-defined]
    guard = route_identity(settings)["sam"]["concept"]["copy_guard"]
    assert guard["max_distance"] == distance


@pytest.mark.parametrize("missing", ["instance_threshold", "mask_threshold"])
def test_a_sam_route_takes_its_thresholds_from_the_profile(missing: str) -> None:
    document = sam_document()
    document["segmentation"].pop(missing)
    # R-255 (R3-EXPLICIT-CONFIG) refuses any missing segmentation setting before the route check.
    with pytest.raises(ValidationError, match="segmentation profile must declare every setting"):
        runtime(document)


def test_a_sam_route_converts_with_the_local_qwen_verifier_only() -> None:
    document = sam_document()
    document["verification"]["provider_id"] = "claude-api"
    with pytest.raises(ValidationError):
        runtime(document)


@pytest.mark.parametrize(
    ("path", "value", "field"),
    [
        (("segmentation", "instance_threshold"), 0.4, "sam.thresholds.instance_threshold"),
        (("segmentation", "mask_threshold"), 0.6, "sam.thresholds.mask_threshold"),
        (("count_verification", "sam", "max_count"), 16, "sam.max_count"),
        (("vision", "image_min_tokens"), 512, "sam.concept.translator.vision.image_min_tokens"),
        (
            ("vision", "image_transfer", "max_edge_px"),
            1000,
            "sam.concept.translator.vision.image_transfer.max_edge_px",
        ),
        (
            ("vision", "image_transfer", "max_transfer_bytes"),
            500_000,
            "sam.concept.translator.vision.image_transfer.max_transfer_bytes",
        ),
        (("segmentation", "attention_backend"), "eager", "sam.attention_backend"),
        (
            ("count_verification", "sam", "concept_copy_max_distance"),
            2,
            "sam.concept.copy_guard.max_distance",
        ),
        (
            ("count_verification", "sam", "verbatim_languages"),
            ["en", "fr"],
            "sam.concept.verbatim_languages",
        ),
    ],
)
def test_every_identity_field_changes_the_route(
    path: tuple[str, ...], value: Any, field: str
) -> None:
    document = sam_document()
    before = route_identity(runtime(document))
    target = document
    for key in path[:-1]:
        target = target[key]
    assert target[path[-1]] != value
    target[path[-1]] = value
    after = route_identity(runtime(document))
    assert field in route_differences(before, after)


def test_a_sam_route_names_its_rule_concept_and_no_single_reader() -> None:
    route = route_identity(runtime(sam_document()))
    sam = route["sam"]
    assert route["kind"] == "sam" and sam["rule"] == "sam_count_v1"
    assert sam["max_count"] == 32 and sam["attention_backend"]
    assert sam["concept"]["prompt_revision"] == "SAM_CONCEPT_EN_V01"
    assert sam["concept"]["translator"]["verification"]["provider_id"] == "local"
    assert sam["concept"]["copy_guard"] == {"rule": "entity_copy_v3", "max_distance": 1}
    # No single verifier reader: F4 holds a sam reading to the route's SAM identity instead.
    with pytest.raises(CountQualificationError, match="no single reader"):
        reader_identity(route)


# --- the runner -------------------------------------------------------------------------------


def words_case(index: int) -> dict[str, Any]:
    """An English case whose claims read in exactly English (verbatim concept, no call)."""

    return {
        "case_id": f"case-{index:03d}",
        "language": "en",
        "entity": "cups",
        "source_image": f"data/count-set/{index:03d}/source.png",
        "source_count": 2,
        "candidate_image": f"data/count-set/{index:03d}/candidate.png",
        "candidate_count": 3,
        "claims": [
            label("two cups", "total", 2),
            label("three cups", "total", 3),
            label("four cups", "total", 4),
            label("add one more cups", "relative", 3),
            label("add two more cups", "relative", 4),
        ],
    }


def foreign_case(index: int) -> dict[str, Any]:
    """A French case of totals: a digit claim of a non-English entity (it converts)."""

    case = words_case(index)
    case.update(
        language="fr", entity=TASSES, claims=[label(f"{n} {TASSES}", "total", n) for n in (2, 3, 4)]
    )
    return case


def registered(root: Path, cases: list[dict[str, Any]]) -> CountVerifierSet:
    write_case_images(root, cases)
    return CountVerifierSet.model_validate(
        {"schema_version": "count-verifier-set/3", "set_id": "sam-set", "cases": cases}
    )


def sam_truth(count_set: CountVerifierSet) -> dict[str, dict[str, int]]:
    truth: dict[str, dict[str, int]] = {}
    for case in count_set.cases:
        truth[case.candidate_sha256] = {"cups": case.candidate_count}
        truth[case.source_sha256] = {"cups": case.source_count}
    return truth


@pytest.fixture
def english_only_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let a test run the SAM route on an exactly-English set (the pre-guard report shape).

    A run whose translator would read nothing is refused (decision 564, T-CONCEPT-QUAL); the
    tests that use this fixture exercise the report, combination and dump mechanics on such a
    report and not the translator, which the T-CONCEPT-QUAL tests cover. Test-only switch."""

    monkeypatch.setattr(qualification_module, "require_translator_reading", lambda _calls: None)


def run_sam(
    root: Path,
    count_set: CountVerifierSet,
    sam: Any,
    concepts: Any,
    order: list[str] | None = None,
) -> CountQualificationReport:
    settings = runtime(sam_document(count_set))

    @contextmanager
    def client() -> Iterator[Any]:
        if order is not None:
            order.append("vlm_start")
        yield concepts
        if order is not None:
            order.append("vlm_stop")

    return asyncio.run(
        run_sam_qualification(
            settings,
            ProjectPaths(root),
            count_set,
            concept_client=client,
            sam_executor=sam,
            concurrency=2,
            owner_run_id="run-1",
        )
    )


def test_the_runner_converts_first_then_counts_once_per_image(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0), foreign_case(1)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    order: list[str] = []

    class Ordered(ScriptedSam):
        def segment(self, work_item: Any, *, timeout_seconds: float) -> SamResponse:
            order.append("sam")
            return super().segment(work_item, timeout_seconds=timeout_seconds)

    sam = Ordered(identity, sam_truth(count_set))
    concepts = ScriptedConcepts({TASSES: "cups"})
    report = run_sam(project_tmp, count_set, sam, concepts, order)
    # The VLM phase ends before SAM starts (one heavy model at a time).
    assert order[:2] == ["vlm_start", "vlm_stop"] and set(order[2:]) == {"sam"}
    # English words are verbatim; each distinct (entity, language set) converts once. The set is
    # the case's registered tag (``fr``), not a reading of the claim.
    assert concepts.calls == [(TASSES, ("fr",))]
    # One request per image: both candidates and the SOURCE the English changes need.
    assert len(sam.requests) == 3 and {len(item.queries) for item in sam.requests} == {1}
    assert report.passed and report.route["kind"] == "sam"
    assert [item.prompt_revision for item in report.summary.kinds] == [
        SAM_KIND_REVISIONS["total"],
        SAM_KIND_REVISIONS["relative"],
    ]
    rows = {(row.case_id, row.claim): row for row in report.rows}
    french = rows[("case-001", f"3 {TASSES}")]
    assert french.sam is not None and french.sam.phrase == "cups"
    assert french.sam.concept_source == "vlm_english_v1" and french.sam.source is None
    assert french.status is RequirementStatus.SATISFIED and french.prompt_sha256 is None
    probe = rows[("case-000", "four cups")]
    assert probe.status is RequirementStatus.VIOLATED and not probe.false_attestation
    # The report re-validates on load: flags, readings and the summary recompute.
    path = project_tmp / REPORT
    write_report(report, path)
    loaded = CountQualificationReport.model_validate_json(path.read_text(encoding="utf-8"))
    assert loaded.passed and loaded.rows == report.rows


@pytest.mark.usefixtures("english_only_reports")
def test_a_wrong_sam_count_is_a_false_attestation_that_fails_the_run(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    truth = sam_truth(count_set)
    truth[count_set.cases[0].candidate_sha256] = {"cups": 4}  # SAM over-counts by one
    report = run_sam(project_tmp, count_set, ScriptedSam(identity, truth), ScriptedConcepts({}))
    assert not report.passed and report.summary.false_attestations >= 1


def test_a_refused_concept_is_a_measured_unverifiable_row(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [foreign_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    sam = ScriptedSam(identity, sam_truth(count_set))
    report = run_sam(project_tmp, count_set, sam, ScriptedConcepts({TASSES: None}))
    assert sam.requests == [] and report.summary.failed_calls == 0 and report.passed
    assert {row.status for row in report.rows} == {RequirementStatus.UNVERIFIABLE}
    assert {row.sam.concept_refusal for row in report.rows if row.sam} == {
        "sam_concept_unavailable"
    }


@pytest.mark.parametrize("failure", ["vlm", "sam", "identity"])
def test_a_failed_call_is_a_failed_row_and_the_run_cannot_pass(
    project_tmp: Path, failure: str
) -> None:
    count_set = registered(project_tmp, [foreign_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    sam = ScriptedSam(
        identity,
        sam_truth(count_set),
        fail=failure == "sam",
        version="0.1" if failure == "identity" else "0.2",
    )
    concepts = ScriptedConcepts(
        {TASSES: "cups"},
        error=QwenClientError("timeout", "test-only") if failure == "vlm" else None,
    )
    report = run_sam(project_tmp, count_set, sam, concepts)
    expected = {
        "vlm": "sam_concept_vlm_failed",
        "sam": "sam_failed",
        "identity": "provenance_mismatch",
    }[failure]
    assert {row.error_code for row in report.rows} == {expected} and not report.passed
    assert report.summary.failed_calls == len(report.rows)
    # A failed row re-validates too.
    CountQualificationReport.model_validate_json(report.model_dump_json())


@pytest.mark.usefixtures("english_only_reports")
def test_a_tampered_sam_row_does_not_load(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    identity = sam_count_identity(runtime(sam_document(count_set)))
    report = run_sam(
        project_tmp, count_set, ScriptedSam(identity, sam_truth(count_set)), ScriptedConcepts({})
    )
    document = json.loads(report.model_dump_json())
    row = document["rows"][1]
    assert row["claim"] == "three cups" and row["sam"]["candidate"]["count"] == 3
    row["sam"]["candidate"]["count"] = 2
    with pytest.raises(ValidationError, match="route's reading"):
        CountQualificationReport.model_validate(document)
    document = json.loads(report.model_dump_json())
    document["rows"][0].pop("sam")
    with pytest.raises(ValidationError):
        CountQualificationReport.model_validate(document)


def test_a_run_of_another_route_is_refused(project_tmp: Path) -> None:
    count_set = registered(project_tmp, [words_case(0)])
    document = sam_document(count_set)
    document["count_verification"]["route"] = "vlm"
    document["count_verification"].pop("sam")
    with pytest.raises(CountQualificationError, match="not sam"):
        asyncio.run(
            run_sam_qualification(
                runtime(document),
                ProjectPaths(project_tmp),
                count_set,
                concept_client=None,
                sam_executor=None,
                concurrency=1,
                owner_run_id="run-1",
            )
        )


# --- the script -------------------------------------------------------------------------------


def _script_project(root: Path, document: dict[str, Any], count_set: CountVerifierSet) -> None:
    copy_tracked_tree(ROOT, root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    (root / "configs/sam-qual.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    (root / "data/set.json").write_text(count_set.model_dump_json(), encoding="utf-8")


def test_the_script_runs_the_sam_route_with_its_concurrency(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # One English case (verbatim concept) and one French case (one conversion): a set that
    # converts nothing is refused before the run, so the translator is always exercised here.
    count_set = registered(project_tmp, [words_case(0), foreign_case(1)])
    document = sam_document(count_set)
    _script_project(project_tmp, document, count_set)
    sam = ScriptedSam(sam_count_identity(runtime(document)), sam_truth(count_set))
    opened: list[str] = []

    def no_concepts(_resolved: Any, _call_ceiling: int | None = None) -> Any:
        @contextmanager
        def owned() -> Iterator[Any]:
            opened.append("vlm")
            yield ScriptedConcepts({TASSES: "cups"})

        return owned

    # Labelled doubles: SAM and the VLM stand in for the configured services.
    monkeypatch.setattr(production_module, "_support_preview_executor", lambda _resolved: sam)
    monkeypatch.setattr(script, "_concept_client", no_concepts)
    preflight_gate_passes(monkeypatch, script)
    argv = ["--project-root", str(project_tmp), "run", "--config", "configs/sam-qual.yaml"]
    argv += ["--route", "sam", "--set", "data/set.json", "--output", REPORT, "--confirm-live"]
    argv += ["--preflight-profile", DOUBLE_PROFILE]
    with pytest.raises(SystemExit) as missing:
        script.main(argv)
    assert missing.value.code == 2
    assert "--concurrency" in capsys.readouterr().err and sam.requests == []
    assert script.main([*argv, "--concurrency", "2"]) == 0
    capsys.readouterr()
    # The English case is copied verbatim; the French case is converted by the one VLM start.
    assert len(sam.requests) == 3 and opened == ["vlm"]
    stored = json.loads((project_tmp / REPORT).read_text(encoding="utf-8"))
    assert stored["route"]["kind"] == "sam" and stored["passed"] is True
