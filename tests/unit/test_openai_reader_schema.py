"""Schema and identity parity checks for the offline OpenAI readers."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import auto_reference_negation_judge as edit
from image_correction import model_text_reader as model_text
from image_correction.config import RuntimeSettings
from image_correction.openai_reader_provider import ReaderCodec, _call_id, _ReaderRequest
from image_correction.openai_vlm_settings import CallAdmission, strict_format
from image_correction.reader_judges import ReaderJob, _validate_reader_payload
from tests.unit.test_openai_reader_provider import (
    EDIT_ORIGINAL,
    MODEL_TEXT,
    ORIGINAL,
    REVIEWED,
    digest,
    reader_profile,
    request,
)


@pytest.fixture(scope="module")
def settings() -> RuntimeSettings:
    return RuntimeSettings.model_validate(reader_profile())


def test_profile_reader_schemas_project(settings: RuntimeSettings) -> None:
    for role in (REVIEWED, MODEL_TEXT):
        for schema in ReaderCodec(settings, role).schemas:
            wire = strict_format(schema, role)
            assert wire["strict"] and wire["name"] == role


@given(
    reason=st.text(max_size=540), verdict=st.sampled_from(["unknown", "affirmed", "negated", "???"])
)
def test_edit_wire_and_original_negation_verdict_agree(
    settings: RuntimeSettings, reason: str, verdict: str
) -> None:
    codec = ReaderCodec(settings, REVIEWED)
    job = ReaderJob("edit", "job", digest(EDIT_ORIGINAL), lambda: True)
    system, user, schema = request("edit")
    contract = codec.render(job, system, user)
    reply = {
        "request_sha256": job.original_sha256,
        "verdicts": [{"keyword_id": "N1", "verdict": verdict, "reason": reason}],
    }
    assert contract.validate is not None
    expected = verdict in edit.NEGATION_VERDICTS and bool(reason.strip()) and len(reason) <= 512
    if expected:
        _validate_reader_payload(reply, strict_format(contract.schema, REVIEWED)["schema"])
        _validate_reader_payload(reply, schema)
        contract.validate(reply)
    else:
        with pytest.raises(ValueError):
            _validate_reader_payload(reply, contract.schema)
            contract.validate(reply)


def test_model_text_wire_preserves_null_and_refuses_reordered_fields(
    settings: RuntimeSettings,
) -> None:
    codec = ReaderCodec(settings, MODEL_TEXT)
    job = ReaderJob("generate", "job", digest(ORIGINAL), lambda: True)
    prompt = {
        "task": model_text.MODEL_TEXT_READER_REVISION,
        "request_sha256": job.original_sha256,
        "binding_sha256": digest("exact batch"),
        "fields": [{"field_id": f"F{n}", "image_indexes": [1]} for n in (1, 2)],
    }
    contract = codec.render(job, model_text._SYSTEM, json.dumps(prompt))
    assert contract.validate is not None
    reply: dict[str, Any] = {
        "request_sha256": job.original_sha256,
        "binding_sha256": prompt["binding_sha256"],
        "fields": [
            {
                "field_id": f"F{n}",
                "presence": "absent",
                "outside_roster": None,
                "indexes": [{"index": 1, "verdict": "absent"}],
            }
            for n in (1, 2)
        ],
    }
    wire = strict_format(contract.schema, MODEL_TEXT)["schema"]
    _validate_reader_payload(reply, wire)
    contract.validate(reply)
    for mutation in ("missing", "bool_index", "foreign_key", "wrong_batch"):
        invalid = copy.deepcopy(reply)
        match mutation:
            case "missing":
                del invalid["fields"][0]["outside_roster"]
            case "bool_index":
                invalid["fields"][0]["indexes"][0]["index"] = True
            case "foreign_key":
                invalid["fields"][0]["text"] = "prompt data"
            case "wrong_batch":
                invalid["binding_sha256"] = digest("another batch")
        with pytest.raises(ValueError):
            _validate_reader_payload(invalid, contract.schema)
    reply["fields"].reverse()
    _validate_reader_payload(reply, wire)
    with pytest.raises(ValueError, match="batch does not match"):
        contract.validate(reply)


@given(field=st.sampled_from(["call_id", "mode", "original_sha256", "role", "revision"]))
def test_codec_refuses_foreign_identity(settings: RuntimeSettings, field: str) -> None:
    codec = ReaderCodec(settings, REVIEWED)
    job = ReaderJob("generate", "job", digest(ORIGINAL), lambda: True)
    system, user, schema = request("generate", entity=True)
    contract = codec.render(job, system, user)
    req = _ReaderRequest(
        call_id=_call_id(REVIEWED, job, contract.revision, user, "nonce"),
        prompt_revision=contract.revision,
        system_text=system,
        user_text=user,
        schema=schema,
        job=job,
        nonce="nonce",
    )
    admitted = CallAdmission(role=REVIEWED, mode="generate", original_sha256=job.original_sha256)
    assert codec(req, admitted).schema == schema
    match field:
        case "call_id":
            req = replace(req, call_id=req.call_id + "-foreign")
        case "mode":
            admitted = admitted.model_copy(update={"mode": "edit"})
        case "original_sha256":
            admitted = admitted.model_copy(update={"original_sha256": digest("entity cohort")})
        case "role":
            admitted = admitted.model_copy(update={"role": MODEL_TEXT})
        case "revision":
            req = replace(req, prompt_revision="wrong-revision")
    with pytest.raises(ValueError, match="identity mismatch"):
        codec(req, admitted)
