"""The user and model-text readers share one semantic protocol; CPU labelled answers only."""

import json

import pytest

from image_correction.image_references import (
    IMAGE_READER_FAILED,
    IMAGE_READER_UNAVAILABLE,
    run_image_reader,
)
from image_correction.model_text_contract import UserTextField
from tests.unit.test_model_text_reader import READER, ScriptedReader, job, reader
from tests.unit.test_prompt_enhancement_modes import tags_ledger


def read_user(scripted, text, roster=()):
    configured = reader(scripted)
    return run_image_reader(
        scripted,
        ledger=tags_ledger(text),
        request_text=text,
        settings=configured.settings,
        attached_images=len(roster),
        reference_roster=roster,
        owner_run_id="user-job",
        reader_identity={"provider_id": READER.provider_id, "model_id": READER.model_id},
        max_envelope_bytes=configured.max_envelope_bytes,
        remaining_seconds=lambda: 5.0,
    )


def test_zero_attachment_user_text_still_gets_the_whole_text_question():
    scripted = ScriptedReader()
    result = read_user(scripted, "fox")
    assert result.review is None
    assert result.calls == 1
    assert json.loads(scripted.calls[0]["user_text"])["fields"][0]["image_indexes"] == []


@pytest.mark.parametrize(
    "corrupt", [lambda text: text[:-1], lambda text: text.replace('"absent"', '"unknown"')]
)
def test_failed_user_reading_cannot_be_reported_as_clean(corrupt):
    scripted = ScriptedReader(corrupt=corrupt)
    result = read_user(scripted, "a synthetic subject")
    assert result.review is not None
    assert result.failure is not None
    assert result.calls == 1


@pytest.mark.parametrize(
    "text",
    [
        "as in the second picture",
        "مثل الصورة الثانية",
        "第二張圖一樣",
        "use all images except the last one",
        "not the second image",
    ],
)
def test_omitted_or_outside_roster_user_reference_cannot_escape_presence_reading(text):
    scripted = ScriptedReader(
        [{"field_id": "F1", "presence": "present", "outside_roster": True, "indexes": []}]
    )
    result = read_user(scripted, text)
    assert result.review == IMAGE_READER_FAILED
    assert result.calls == 1


def test_human_authorship_is_explicit_and_not_an_invented_model_identity():
    scripted = ScriptedReader()
    configured = reader(scripted)
    fields = (UserTextField("user.request", "fox", ()),)
    with job():
        receipt = configured.read(fields, ())
    assert receipt.relations == ("user_text",)
    assert scripted.calls[0]["system_text"].startswith("MODEL_TEXT_IMAGE_READER_V1")


def test_missing_real_roster_or_reader_identity_refuses_instead_of_guessing():
    scripted = ScriptedReader()
    configured = reader(scripted)
    result = run_image_reader(
        scripted,
        ledger=tags_ledger("fox"),
        request_text="fox",
        settings=configured.settings,
        attached_images=0,
    )
    assert result.review == IMAGE_READER_UNAVAILABLE
    assert scripted.calls == []
