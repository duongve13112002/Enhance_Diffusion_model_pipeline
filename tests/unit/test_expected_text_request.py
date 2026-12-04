"""The ``expected_text`` request field (T-E2d, decision 524; R-262 case 6).

The field carries verbatim prompt excerpts the final image must show. It is admitted by the
pipeline's own excerpt rule, bound into the request digest only when present (a request without it
keeps its digest) and stored as count and hash in the job record. A service needs an attesting
candidate text checker to admit the field.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_http_client import _encode_submission
from image_correction.generation_jobs_api import GenerationJobRequest
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    SUPPORTED_REQUEST_FIELDS,
    GenerationPipelineService,
    GenerationSubmission,
    submission_from_document,
)
from image_correction.generation_resume import ResumeRefusedError, parse_request
from image_correction.text_check import extract_prompt_excerpt
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_jobs_api import build_app, client_for, post
from tests.unit.test_generation_request_v2 import (
    ALL,
    edit_settings,
    full_service,
    receipt_capable_text_checker,
    reference_stages,
    refusal,
)

PROMPT = 'A bakery front with a sign that says "PHỞ BÒ" above the door.'
ALL_BUT = frozenset(OPTIONAL_REQUEST_FIELDS) - {"expected_text"}


def admit(service: GenerationPipelineService, texts: Any, prompt: str = PROMPT) -> Any:
    return service._resolve(GenerationSubmission(prompt, expected_text=texts))


# --- the capability gate ---------------------------------------------------------------------


def test_the_field_is_optional_and_omitted_from_the_base_capability_set() -> None:
    assert "expected_text" in OPTIONAL_REQUEST_FIELDS
    assert "expected_text" not in SUPPORTED_REQUEST_FIELDS


@pytest.mark.parametrize("texts", [("PHỞ BÒ",), ("not in the prompt",), ()])
def test_the_production_capabilities_refuse_it_by_name_whatever_the_value(
    tmp_path: Path, texts: Any
) -> None:
    service = make_service(tmp_path, request_capabilities=SUPPORTED_REQUEST_FIELDS)[0]
    assert refusal(service, GenerationSubmission(PROMPT, expected_text=texts)) == (
        "expected_text_unsupported",
        400,
    )


@pytest.mark.asyncio
async def test_the_http_route_refuses_it_before_any_work(tmp_path: Path) -> None:
    service, stages, store = make_service(tmp_path, request_capabilities=ALL_BUT)
    async with client_for(build_app(service)) as client:
        response = await post(client, {"prompt": PROMPT, "expected_text": ["PHỞ BÒ"]})
    assert (response.status_code, response.json()) == (400, {"error": "expected_text_unsupported"})
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


# --- admission (the consumer's capability set names the field) --------------------------------


def test_a_verbatim_excerpt_is_admitted_and_kept_as_sent(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    resolved = admit(service, ("PHỞ BÒ", '"PHỞ BÒ"', "bakery front"))
    assert resolved.expected_text == ("PHỞ BÒ", '"PHỞ BÒ"', "bakery front")
    assert resolved.requested.expected_text == resolved.expected_text


def test_nfd_and_nfc_spellings_of_a_verbatim_excerpt_are_both_admitted(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    decomposed = unicodedata.normalize("NFD", "PHỞ BÒ")
    assert decomposed != "PHỞ BÒ"
    assert admit(service, (decomposed,)).expected_text == (decomposed,)
    assert admit(service, ("PHỞ BÒ",), unicodedata.normalize("NFD", PROMPT)).expected_text == (
        "PHỞ BÒ",
    )


def test_an_equal_entry_twice_is_admitted_and_left_to_the_plan_to_merge(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    assert admit(service, ("PHỞ BÒ", "PHỞ BÒ")).expected_text == ("PHỞ BÒ", "PHỞ BÒ")


@pytest.mark.parametrize(
    "texts",
    [
        ("PHO BO",),  # unaccented: not the prompt's bytes
        ("pho bo",),
        ("BAKERY",),  # a case change is not verbatim
        ("akery",),  # inside a word: the judge would match it only by luck (R1-7)
        ("bak",),
        ("NOODLE SOUP",),  # translated or invented
        ("PHỞ BÒ", "CÀ PHÊ"),  # one good entry never covers a bad one
        ("",),
        ("   ",),
        ("\n\t",),
        ("\u202ePHỞ BÒ",),  # bidi override
        ("“PHỞ BÒ",),  # one quote only
        ("“PHỞ BÒ\u2019",),  # unmatched pair
        ("PHỞ BÒ\x00",),
        ("PHỞ BÒ".encode(),),
        (None,),
        (1,),
        (("PHỞ BÒ",),),
        (),  # an empty list asks for nothing: refused, not "no text"
        ["PHỞ BÒ"],  # a list is not the admitted shape
        "PHỞ BÒ",  # a bare string would iterate into letters
    ],
)
def test_an_entry_that_is_not_a_verbatim_prompt_excerpt_refuses_the_whole_field(
    tmp_path: Path, texts: Any
) -> None:
    service = full_service(tmp_path)
    assert refusal(service, GenerationSubmission(PROMPT, expected_text=texts)) == (
        "expected_text_invalid",
        400,
    )


def test_an_entry_is_checked_against_the_original_prompt_not_the_enhanced_one(
    tmp_path: Path,
) -> None:
    base = edit_settings()
    caller_settings = base.model_copy(
        update={"enhancement": base.enhancement.model_copy(update={"mode": "caller_supplied"})}
    )
    service = make_service(
        tmp_path,
        reference_stages(caller_settings),
        settings=caller_settings,
        corrector=StubCorrector(),
        request_capabilities=ALL,
        text_checker=receipt_capable_text_checker(),
    )[0]
    submission = GenerationSubmission(
        PROMPT, enhanced_prompt=PROMPT + " Golden light.", expected_text=("Golden light",)
    )
    assert refusal(service, submission) == ("expected_text_invalid", 400)


# --- the request digest and the job record -----------------------------------------------------


def test_a_request_without_the_field_keeps_its_digest_document(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    resolved = service._resolve(GenerationSubmission(PROMPT))
    document = resolved.document()
    assert "expected_text" not in document["requested"]
    assert "expected_text" not in document["resolved"]
    record = resolved.record_document()
    assert not any(key.startswith("expected_text") for key in record)
    assert resolved.sha256() == service._resolve(GenerationSubmission(PROMPT)).sha256()


def test_the_digest_follows_the_texts_and_their_order(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    digests = {
        admit(service, texts).sha256()
        for texts in (
            None,
            ("PHỞ BÒ",),
            ("bakery front",),
            ("PHỞ BÒ", "bakery front"),
            ("bakery front", "PHỞ BÒ"),
            ("PHỞ BÒ", "PHỞ BÒ"),
        )
    }
    assert len(digests) == 6


def test_an_empty_entry_list_and_an_absent_field_never_share_a_digest(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    absent = service._resolve(GenerationSubmission(PROMPT)).sha256()
    assert refusal(service, GenerationSubmission(PROMPT, expected_text=())) == (
        "expected_text_invalid",
        400,
    )
    assert admit(service, ("PHỞ BÒ",)).sha256() != absent


def test_the_job_record_keeps_a_count_and_a_hash_never_the_text(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    record = admit(service, ("PHỞ BÒ", "bakery front")).record_document()
    assert record["expected_text_count"] == 2
    assert len(record["expected_text_sha256"]) == 64
    assert "PHỞ" not in json.dumps(record, ensure_ascii=False)


# --- wire and resume ---------------------------------------------------------------------------


def test_the_client_wire_omits_the_field_when_none_and_sends_it_when_set() -> None:
    plain = json.loads(_encode_submission(GenerationSubmission(PROMPT)))
    assert "expected_text" not in plain
    sent = json.loads(_encode_submission(GenerationSubmission(PROMPT, expected_text=("PHỞ BÒ",))))
    assert sent["expected_text"] == ["PHỞ BÒ"]


def test_the_api_model_takes_a_list_of_strings_only() -> None:
    body = {"schema_version": "generation-jobs/2", "prompt": PROMPT}
    ok = GenerationJobRequest.model_validate({**body, "expected_text": ["PHỞ BÒ"]})
    assert ok.submission().expected_text == ("PHỞ BÒ",)
    assert GenerationJobRequest.model_validate(body).submission().expected_text is None
    for bad in ("PHỞ BÒ", [1], [None], {"a": "b"}, 5):
        with pytest.raises(ValueError):
            GenerationJobRequest.model_validate({**body, "expected_text": bad})


@pytest.mark.asyncio
async def test_the_same_key_with_a_changed_expected_text_is_409(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    body = {"prompt": PROMPT, "expected_text": ["PHỞ BÒ"]}
    async with client_for(build_app(service)) as client:
        created = await post(client, body)
        assert created.status_code == 202
        for change in ({"expected_text": ["bakery front"]}, {"expected_text": None}):
            response = await post(client, {**body, **change})
            assert (response.status_code, response.json()) == (
                409,
                {"error": "idempotency_key_reused"},
            ), change
        replay = await post(client, body)
        assert replay.status_code == 200 and replay.json()["job_id"] == created.json()["job_id"]
    await service.wait_idle()


def stored(resolved: Any) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(json.dumps({"submission": resolved.document()}))
    return document


def test_a_stored_request_with_the_field_resumes_under_the_same_digest(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    resolved = admit(service, ("PHỞ BÒ", "bakery front"))
    document = parse_request(stored(resolved))
    rebuilt = submission_from_document(document)
    assert rebuilt.expected_text == ("PHỞ BÒ", "bakery front")
    assert service._resolve(rebuilt).sha256() == resolved.sha256()


def test_a_stored_request_without_the_field_still_parses_and_resumes(tmp_path: Path) -> None:
    service = full_service(tmp_path)
    resolved = service._resolve(GenerationSubmission(PROMPT))
    document = parse_request(stored(resolved))
    rebuilt = submission_from_document(document)
    assert rebuilt.expected_text is None
    assert service._resolve(rebuilt).sha256() == resolved.sha256()


@pytest.mark.parametrize("bad", ["PHỞ BÒ", [1], [None], [["x"]], {"a": 1}, None, 3])
@pytest.mark.parametrize("place", ["requested", "resolved"])
def test_a_stored_request_with_a_mistyped_expected_text_is_refused(
    tmp_path: Path, place: str, bad: Any
) -> None:
    service = full_service(tmp_path)
    document = stored(admit(service, ("PHỞ BÒ",)))
    document["submission"][place]["expected_text"] = bad
    with pytest.raises(ResumeRefusedError):
        parse_request(document)


@pytest.mark.parametrize("place", ["requested", "resolved"])
def test_a_stored_request_with_an_unknown_extra_key_is_still_refused(
    tmp_path: Path, place: str
) -> None:
    service = full_service(tmp_path)
    document = stored(service._resolve(GenerationSubmission(PROMPT)))
    document["submission"][place]["expected_texts"] = ["PHỞ BÒ"]
    with pytest.raises(ResumeRefusedError):
        parse_request(document)


# --- property: admission never lets through an entry the plan's excerpt rule refuses ----------

ALPHABET = st.sampled_from(list("PHỞ BÒopen\"“”'\u2018\u2019 \n\u202e\u200b"))


@settings(max_examples=60, deadline=None)
@given(text=st.text(ALPHABET, max_size=12))
def test_property_an_admitted_entry_is_a_verbatim_prompt_excerpt(text: str) -> None:
    prompt = 'Sign says "PHỞ BÒ" and open'
    admitted = extract_prompt_excerpt(prompt, text).excerpt
    if admitted is not None:
        assert admitted.text and admitted.text in unicodedata.normalize("NFC", prompt)
