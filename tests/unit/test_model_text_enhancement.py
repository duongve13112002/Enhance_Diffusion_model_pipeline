"""Reader 2 consumer checks with labelled VLM and tokenizer doubles (PM 10, 23-25)."""

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from image_correction.prompt_enhancement import PromptEnhancer
from image_correction.prompts import PromptFormat
from tests.unit.test_model_text_reader import REQUEST, WRITER, ScriptedReader, job, reader
from tests.unit.test_prompt_enhancement_modes import (
    LIMITS,
    GeneratorTokenizerDouble,
    enhancement_settings,
    tags_ledger,
)

ROOT = Path(__file__).resolve().parents[2]


def enhancer(configured):
    return PromptEnhancer(
        enhancement_settings(),
        client_context=None,
        call_identity={
            "descriptor": {"provider_id": WRITER.provider_id, "model_id": WRITER.model_id}
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1,
        model_text_reader=configured,
    )


async def call(instance, candidate, *, client=None, structured=False, writer=WRITER):
    original = "fox"
    lineage = {
        "origin": "merged_vlm" if candidate is not None else "vlm",
        "verified": False,
        "enhancer_provider_id": WRITER.provider_id,
        "enhancer_model_id": WRITER.model_id,
    }
    budget = GeneratorTokenizerDouble()
    answer = await instance._calls(
        client,
        original=original,
        supplied=candidate,
        ledger=tags_ledger(original),
        ledger_untrusted=False,
        budget=budget,
        generator_identity=budget.identity,
        generator_limit=budget.limit,
        request_id="enhance",
        original_format=PromptFormat.TAGS,
        work_deadline=time.monotonic() + 5,
        lineage=lineage,
        system_text="test-only",
        references=(),
        reference_count=0,
        reference_roster=(),
        compose=None,
        model_writer=writer,
        structured_only=structured,
    )
    return answer, lineage


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
async def test_equality_and_structured_paths_read_before_accepting(structured):
    scripted = ScriptedReader()
    with job():
        answer, lineage = await call(enhancer(reader(scripted)), "fox", structured=structured)
    assert answer == ("fox", "preservation_proven")
    assert lineage["model_text_reading"]["relations"] == ["same_provider_different_model"]
    assert len(scripted.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate", ["fox", "as in the second picture", "第二張圖一樣", ""])
async def test_missing_reader_never_promotes_model_text_even_equal_or_empty(candidate):
    with job():
        answer, lineage = await call(enhancer(None), candidate, structured=True)
    assert answer == (None, "model_text_reader_unavailable")
    assert not lineage["verified"]


@pytest.mark.asyncio
async def test_empty_writer_declaration_is_not_proof_and_no_ledger_call_follows():
    scripted = ScriptedReader(
        [{"field_id": "F1", "presence": "present", "outside_roster": True, "indexes": []}]
    )
    with job():
        answer, lineage = await call(
            enhancer(reader(scripted)), "as in the second picture", structured=True
        )
    assert answer[0] is None
    assert len(scripted.calls) == 1
    assert "model_text_reading" not in lineage
    assert not lineage["verified"]


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("candidate", ["fox", "a synthetic subject"])
@pytest.mark.parametrize(
    "corrupt", [lambda text: text[:-1], lambda text: text.replace('"absent"', '"unknown"')]
)
async def test_failed_reading_refuses_every_enhancement_acceptance_path(
    structured, candidate, corrupt
):
    scripted = ScriptedReader(corrupt=corrupt)
    with job():
        answer, lineage = await call(enhancer(reader(scripted)), candidate, structured=structured)
    assert answer[0] is None
    assert not lineage["verified"]
    assert "model_text_reading" not in lineage
    assert len(scripted.calls) == 1


@pytest.mark.asyncio
async def test_invalid_reader_reply_records_safe_diagnostic_in_enhancement_lineage():
    scripted = ScriptedReader(corrupt=lambda text: text.replace('"F1"', '"PRIVATE-REPLY-MARKER"'))
    with job():
        answer, lineage = await call(enhancer(reader(scripted)), "fox", structured=True)
    assert answer == (None, "model_text_reader_reply_invalid")
    assert lineage["reason_detail"] == "fields.field_id_order"
    assert "PRIVATE-REPLY-MARKER" not in json.dumps(lineage)
    assert "model_text_reading" not in lineage


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
async def test_null_outside_roster_on_an_empty_roster_falls_back_and_shows_the_values(structured):
    # retfix: live job lr779-gen-cnt-04-r15 kept only the code; the lineage now names the values.
    answers = [{"field_id": "F1", "presence": "absent", "outside_roster": None, "indexes": []}]
    with job():
        answer, lineage = await call(
            enhancer(reader(ScriptedReader(answers))), "PRIVATE-CANDIDATE", structured=structured
        )
    assert answer == (None, "model_text_reader_unbound")
    assert lineage["reason_detail"] == (
        "field=F1 presence=absent outside_roster=null unknown_indexes=-"
    )
    assert "PRIVATE-CANDIDATE" not in json.dumps(lineage)
    assert "model_text_reading" not in lineage and not lineage["verified"]


@pytest.mark.asyncio
@pytest.mark.parametrize("control", ["\u200b", "\u200c", "\u2060", "\ufeff"])
async def test_invisible_candidate_refuses_before_reader_or_ledger_call(control):
    scripted = ScriptedReader()
    with job():
        answer, lineage = await call(
            enhancer(reader(scripted)), f"image{control}2", structured=True
        )
    assert answer[0] is None
    assert not lineage["verified"]
    assert "model_text_reading" not in lineage
    assert not scripted.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", [None, "text", "roster", "writer", "request", "receipt"])
async def test_enhancement_replay_recomputes_receipt_bindings_without_a_call(mutation):
    scripted = ScriptedReader()
    instance = enhancer(reader(scripted))
    with job():
        answer, lineage = await call(instance, "fox", structured=True)
    assert answer[0] == "fox"
    candidate, roster, request = "fox", (), REQUEST
    if mutation == "text":
        candidate += " "
    elif mutation == "roster":
        roster = ("a" * 64,)
    elif mutation == "writer":
        lineage["model_text_writer"] = {"provider_id": "local", "model_id": "foreign"}
    elif mutation == "request":
        request = "b" * 64
    elif mutation == "receipt":
        lineage.pop("model_text_reading")
    assert instance.verify_model_text_reading(
        candidate=candidate,
        lineage=lineage,
        roster=roster,
        request_sha256=request,
        allow_cloud=False,
        merged_writer=WRITER,
    ) is (mutation is None)
    assert len(scripted.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("canonical", [None, "foreign-model", WRITER.model_id])
async def test_rewrite_requires_verified_actual_writer_metadata(canonical):
    content = json.dumps({"prompt": "fox", "image_references": []})

    class WriterDouble:
        async def request_inline_completion(self, **kwargs):
            return SimpleNamespace(
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                model_identity=canonical,
            )

    scripted = ScriptedReader()
    with job():
        answer, _ = await call(enhancer(reader(scripted)), None, client=WriterDouble())
    assert answer[0] == ("fox" if canonical == WRITER.model_id else None)
    assert len(scripted.calls) == int(canonical == WRITER.model_id)
