"""Decision 342: the optional named-person block (labelled doubles, no model, best effort).

Fail-closed invariant: with the block on, a request whose prompt or caller-supplied enhanced
prompt contains a listed name (case, diacritics and spacing folded, word-bounded) is refused at
admission as ``named_person_likeness_blocked`` before any job exists; with the block off every
prompt is served. Both profile fields are required and a block that is on needs a name.
"""

from __future__ import annotations

import string
import unicodedata
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import GenerationLikenessSettings, GenerationPipelineSettings
from image_correction.generation_pipeline import GenerationPipelineError, GenerationSubmission
from image_correction.likeness_block import (
    LIKENESS_REFUSAL_CODE,
    fold_text,
    matching_names,
    name_problem,
)
from tests.unit.generation_pipeline_doubles import ROOT, make_service, pipeline_settings

NAME = "Sơn Tùng M-TP"
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/qwen-image-2-1.example.yaml",
)


def blocking(*names: str) -> GenerationLikenessSettings:
    return GenerationLikenessSettings(block_named_persons=True, named_person_names=names)


def refusal(
    settings_: GenerationPipelineSettings, tmp_path: Path, **fields: Any
) -> tuple[str, int]:
    service = make_service(tmp_path, settings=settings_)[0]
    with pytest.raises(GenerationPipelineError) as refused:
        service._resolve(GenerationSubmission(**fields))
    return refused.value.code, refused.value.status


def raw_block() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    return dict(raw["generation_pipeline"])


# --- the committed profiles ----------------------------------------------------------------


@pytest.mark.parametrize("profile", PROFILES)
def test_every_committed_profile_declares_the_block_off_with_no_names(profile: str) -> None:
    raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
    assert raw["generation_pipeline"]["likeness"] == {
        "block_named_persons": False,
        "named_person_names": [],
    }


def test_the_dev_profile_loads_with_the_block_off() -> None:
    likeness = pipeline_settings().likeness
    assert likeness.block_named_persons is False
    assert likeness.named_person_names == ()


# --- refusal of a missing or invalid value -------------------------------------------------


def test_a_generation_pipeline_without_the_likeness_section_is_refused() -> None:
    block = raw_block()
    del block["likeness"]
    with pytest.raises(ValidationError, match="every section explicitly"):
        GenerationPipelineSettings.model_validate(block)


@pytest.mark.parametrize("missing", ["block_named_persons", "named_person_names"])
def test_a_likeness_section_missing_a_field_is_refused(missing: str) -> None:
    values = {"block_named_persons": False, "named_person_names": []}
    del values[missing]
    with pytest.raises(ValidationError, match="every field explicitly"):
        GenerationLikenessSettings.model_validate(values)


@pytest.mark.parametrize(
    "values",
    [
        {"block_named_persons": "false", "named_person_names": []},
        {"block_named_persons": 0, "named_person_names": []},
        {"block_named_persons": False, "named_person_names": "Sơn Tùng"},
        {"block_named_persons": False, "named_person_names": [3]},
        {"block_named_persons": False, "named_person_names": [""]},
        {"block_named_persons": False, "named_person_names": ["  "]},
        {"block_named_persons": False, "named_person_names": ["---"]},
        {"block_named_persons": False, "named_person_names": ["a\x00b"]},
        {"block_named_persons": False, "named_person_names": ["a​b"]},
        {"block_named_persons": False, "named_person_names": ["Son Tung", "SƠN  TÙNG"]},
        {"block_named_persons": False, "named_person_names": [], "extra": 1},
        {"block_named_persons": True, "named_person_names": []},
    ],
)
def test_an_invalid_likeness_section_is_refused(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GenerationLikenessSettings.model_validate(values)


# --- admission: off serves, on refuses -----------------------------------------------------


def test_block_off_serves_a_prompt_that_names_a_listed_person(tmp_path: Path) -> None:
    off = GenerationLikenessSettings(block_named_persons=False, named_person_names=(NAME,))
    service = make_service(tmp_path, settings=pipeline_settings(likeness=off))[0]
    resolved = service._resolve(GenerationSubmission(prompt=f"{NAME} đứng ở Hà Nội"))
    assert resolved.prompt == f"{NAME} đứng ở Hà Nội"


def test_block_on_refuses_a_listed_name_with_its_code_before_a_job_exists(
    tmp_path: Path,
) -> None:
    settings_ = pipeline_settings(likeness=blocking(NAME))
    assert refusal(settings_, tmp_path, prompt=f"{NAME} đứng ở Hà Nội") == (
        LIKENESS_REFUSAL_CODE,
        400,
    )
    assert LIKENESS_REFUSAL_CODE == "named_person_likeness_blocked"


@pytest.mark.asyncio
async def test_a_blocked_submit_creates_no_job_and_calls_no_stage(tmp_path: Path) -> None:
    service, stages, store = make_service(
        tmp_path, settings=pipeline_settings(likeness=blocking(NAME))
    )
    with pytest.raises(GenerationPipelineError) as refused:
        await service.submit(
            actor_id="actor",
            idempotency_key="k" * 16,
            submission=GenerationSubmission(prompt=f"a poster of {NAME}"),
        )
    assert refused.value.code == LIKENESS_REFUSAL_CODE
    assert store.count_open() == 0
    assert stages.events == []


@pytest.mark.parametrize(
    "prompt",
    [
        "son tung m-tp đứng ở Hà Nội",
        "SƠN TÙNG M-TP đứng ở Hà Nội",
        "Sơn   Tùng M-TP đứng ở Hà Nội",
        unicodedata.normalize("NFD", f"{NAME} đứng ở Hà Nội"),
        f"đứng ở Hà Nội cùng {NAME}.",
        f"({NAME})",
    ],
)
def test_block_on_catches_messy_spellings_of_a_listed_name(tmp_path: Path, prompt: str) -> None:
    settings_ = pipeline_settings(likeness=blocking(NAME))
    assert refusal(settings_, tmp_path, prompt=prompt)[0] == LIKENESS_REFUSAL_CODE


@pytest.mark.parametrize(
    "prompt",
    [
        "a man standing in Hanoi",
        "Sơn Tùng M-TPX đứng ở Hà Nội",
        "đứng ở Hà Nội cùng aSơn Tùng M-TP",
        "Sơn Tùng đứng ở Hà Nội",
        "the singer of a famous Vietnamese song stands in Hanoi",
    ],
)
def test_block_on_serves_generic_unbounded_and_unlisted_text(tmp_path: Path, prompt: str) -> None:
    service = make_service(tmp_path, settings=pipeline_settings(likeness=blocking(NAME)))[0]
    assert service._resolve(GenerationSubmission(prompt=prompt)).prompt == prompt


def test_block_on_refuses_a_name_only_in_the_caller_supplied_enhanced_prompt(
    tmp_path: Path,
) -> None:
    base = pipeline_settings(likeness=blocking(NAME))
    enhancement = base.enhancement.model_copy(update={"mode": "caller_supplied"})
    settings_ = base.model_copy(update={"enhancement": enhancement})
    assert refusal(
        settings_, tmp_path, prompt="a man in Hanoi", enhanced_prompt=f"{NAME} in Hanoi"
    ) == (LIKENESS_REFUSAL_CODE, 400)


def test_a_second_listed_name_blocks_too(tmp_path: Path) -> None:
    settings_ = pipeline_settings(likeness=blocking("Alpha Beta", NAME))
    assert refusal(settings_, tmp_path, prompt=f"x {NAME} y")[0] == LIKENESS_REFUSAL_CODE


# --- the matcher ---------------------------------------------------------------------------


def test_fold_text_drops_marks_case_and_the_stroked_d() -> None:
    assert fold_text("  Đặng   THÙY  Trâm ") == "dang thuy tram"


def test_name_problem_names_unusable_entries() -> None:
    assert name_problem(NAME) is None
    assert name_problem("a\x00") is not None
    assert name_problem("-- ..") is not None


def test_an_unspaced_script_name_matches_inside_running_text() -> None:
    assert matching_names(("周杰倫",), "我喜歡周杰倫的歌") == ("周杰倫",)


def test_matches_are_returned_as_written_in_the_profile_in_list_order() -> None:
    assert matching_names(("Zed Q", "Amy B"), "amy b met zed q") == ("Zed Q", "Amy B")


_TOKEN = st.text(alphabet=string.ascii_letters + "ơùđÂ", min_size=1, max_size=12)


@settings(max_examples=200, derandomize=True)
@given(
    token=_TOKEN,
    left=st.sampled_from([" ", ", ", "(", "\n"]),
    right=st.sampled_from([" ", ".", ")"]),
)
def test_property_a_bounded_token_is_always_found(token: str, left: str, right: str) -> None:
    assert matching_names((token,), f"x{left}{token}{right}y") == (token,)


@settings(max_examples=200, derandomize=True)
@given(token=_TOKEN, letter=st.sampled_from(string.ascii_lowercase))
def test_property_a_token_glued_to_a_letter_is_never_found(token: str, letter: str) -> None:
    glued = f"{letter}{token}{letter}"
    assert matching_names((token,), glued) == ()
