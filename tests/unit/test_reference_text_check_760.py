"""Decision 760: the optional reference-text check of the image-aware rewrite (R-261, R-226).

The rewrite runs through the real ``PromptEnhancer`` checks. The VLM client, lease, model-text
reader, generator tokenizer and the OCR readers are labelled test doubles; no OCR model, GPU or
provider is called.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import GenerationEnhancementSettings, RuntimeSettings
from image_correction.merged_reference_leak import carries_image_text
from image_correction.prompt_enhancement import REWRITE_STAGE
from image_correction.reference_image_text import (
    REFERENCE_TEXT_UNREADABLE,
    ReferenceImageTextReader,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.config_factories import text_verification_payload
from tests.unit.test_generation_enhancement import (
    CLEAN,
    IDS,
    ROOT,
    GenHarness,
    attachment,
    dev_payload,
    enabled_payload,
    generation_settings,
)
from tests.unit.test_rewrite_reference_content_755 import (
    LEAK_BINDINGS,
    LEAK_ITEMS,
    LEAK_TEXT,
    WATERMARK,
    script,
)
from tests.unit.test_text_check import ocr_line, ocr_response

MIN_SPAN = 8
CHECK_ON = {"reference_text_check": True, "reference_text_min_span_bytes": MIN_SPAN}


class OcrDouble:
    """Labelled OCR reader double: returns a fixed text for every image and counts its calls."""

    def __init__(self, reader_id: str, text: str, **overrides: Any) -> None:
        self.reader_id = reader_id
        self.text = text
        self.overrides = overrides
        self.reads = 0

    def read(self, image_bytes: bytes) -> Any:
        self.reads += 1
        if self.overrides.get("fail"):
            raise RuntimeError("reader down")
        extra = {k: v for k, v in self.overrides.items() if k != "fail"}
        return ocr_response(self.reader_id, lines=(ocr_line(self.text),), **extra)


def harness(script_: dict[str, Any], *readers: OcrDouble, **updates: Any) -> GenHarness:
    built = GenHarness(script_, **(CHECK_ON | updates))
    if readers:
        built.enhancer._reference_text_reader = ReferenceImageTextReader(readers)
    return built


# The scenario-17 double: the strict xfail of part 8, now with the switch on.
@pytest.mark.asyncio
async def test_switch_on_refuses_a_rewrite_that_copies_reference_text() -> None:
    reader = OcrDouble("surya", WATERMARK)
    run = harness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS), reader)
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "reference_text_copied"
    assert result.lineage["verified"] is False
    # The rewrite was sent with the image; the refusal precedes the candidate-ledger call.
    assert [call["stage"] for call in run.calls] == [REWRITE_STAGE]
    assert run.calls[0]["images"] == (attachment(1),)
    row = result.lineage["reference_text_check"]
    assert row["status"] == "copied" and row["readers"] == ["surya"]
    assert row["min_span_bytes"] == MIN_SPAN
    assert row["images"] == [{"sha256": attachment(1).sha256, "characters": [len(WATERMARK)]}]
    # The read text never enters the record.
    assert WATERMARK not in repr(result.lineage).replace(LEAK_TEXT, "")
    assert reader.reads == 1


@pytest.mark.asyncio
async def test_switch_on_accepts_a_rewrite_that_copies_nothing() -> None:
    from tests.unit.test_generation_enhancement import COLLAR_BINDINGS, collar_script

    reader = OcrDouble("surya", WATERMARK)
    run = harness(collar_script(bindings=COLLAR_BINDINGS), reader)
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.lineage["reason"] == "ledger_additive_verified"
    assert result.lineage["reference_text_check"]["status"] == "passed"


@pytest.mark.asyncio
async def test_switch_off_keeps_todays_behaviour_and_reads_nothing() -> None:
    reader = OcrDouble("surya", WATERMARK)
    run = GenHarness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS))
    run.enhancer._reference_text_reader = ReferenceImageTextReader([reader])
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.enhanced_prompt == LEAK_TEXT
    assert result.lineage["reason"] == "ledger_additive_verified"
    assert "reference_text_check" not in result.lineage
    assert reader.reads == 0


def test_text_the_user_wrote_is_not_a_copy() -> None:
    original = f"{CLEAN}, {WATERMARK}"
    # The span rule must not refuse text the user's own prompt holds.
    assert not carries_image_text(
        original, original=original, image_texts=[WATERMARK], min_span_bytes=MIN_SPAN
    )


@pytest.mark.asyncio
async def test_a_failed_or_incomplete_reader_fails_closed() -> None:
    for reader in (
        OcrDouble("surya", WATERMARK, fail=True),
        OcrDouble("surya", WATERMARK, truncated=True),
        OcrDouble("surya", WATERMARK, complete=False),
        OcrDouble("surya", WATERMARK, malformed_rows=1),
    ):
        run = harness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS), reader)
        result = await run.run(CLEAN, references=(attachment(1),))
        assert result.enhanced_prompt is None
        assert result.lineage["reason"] == REFERENCE_TEXT_UNREADABLE
        assert result.lineage["reference_text_check"]["status"] == "unreadable"
        assert [call["stage"] for call in run.calls] == [REWRITE_STAGE]


@pytest.mark.asyncio
async def test_a_hand_built_enhancer_without_a_reader_fails_closed() -> None:
    run = harness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS))
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.lineage["reason"] == REFERENCE_TEXT_UNREADABLE
    assert result.lineage["reference_text_check"]["status"] == "reader_unavailable"


@pytest.mark.asyncio
async def test_any_reader_reading_a_copied_span_refuses() -> None:
    quiet, loud = OcrDouble("surya", "unrelated"), OcrDouble("paddleocr_vl", WATERMARK)
    run = harness(script(LEAK_TEXT, LEAK_ITEMS, LEAK_BINDINGS), quiet, loud)
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.lineage["reason"] == "reference_text_copied"
    assert result.lineage["reference_text_check"]["readers"] == ["surya", "paddleocr_vl"]


def test_each_image_is_read_once_per_cache() -> None:
    reader = OcrDouble("surya", WATERMARK)
    texts = ReferenceImageTextReader([reader])
    cache: dict[str, tuple[str, ...]] = {}
    image = attachment(1)

    async def twice() -> None:
        await texts.texts(image.sha256, image.data, cache)
        await texts.texts(image.sha256, image.data, cache)
        await texts.texts(attachment(2).sha256, attachment(2).data, cache)

    asyncio.run(twice())
    assert reader.reads == 2 and set(cache) == {image.sha256, attachment(2).sha256}


def test_the_reader_set_needs_a_reader_and_distinct_ids() -> None:
    with pytest.raises(ValueError, match="at least one"):
        ReferenceImageTextReader([])
    with pytest.raises(ValueError, match="distinct"):
        ReferenceImageTextReader([OcrDouble("surya", "a"), OcrDouble("surya", "b")])


@pytest.mark.parametrize(
    ("prompt", "text", "copied"),
    [
        (f"a fox {WATERMARK}", WATERMARK, True),
        ("a fox acme-stock-photo", WATERMARK, True),  # punctuation and case are folded
        # A no-break space is a spacing variant.
        ("a fox, ACME   STOCK PHOTO", WATERMARK, True),  # noqa: RUF001
        ("a fox in a meadow", WATERMARK, False),
        ("a fox ACME", WATERMARK, False),  # below the span bound
        ("a fox", "", False),
    ],
)
def test_the_span_rule_is_script_neutral(prompt: str, text: str, copied: bool) -> None:
    assert (
        carries_image_text(prompt, original="a fox", image_texts=[text], min_span_bytes=MIN_SPAN)
        is copied
    )


def test_the_span_bound_must_be_a_positive_integer() -> None:
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive integer"):
            carries_image_text(
                "a",
                original="b",
                image_texts=["c"],
                min_span_bytes=bad,  # type: ignore[arg-type]
            )


# Configuration: every key explicit, bool-typed, refused when contradictory or ignored.
def test_the_switch_pair_is_accepted_both_ways() -> None:
    assert generation_settings().reference_text_check is False
    on = generation_settings(**CHECK_ON)
    assert (on.reference_text_check, on.reference_text_min_span_bytes) == (True, MIN_SPAN)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"reference_text_check": "yes"}, "valid boolean"),
        ({"reference_text_check": 1}, "valid boolean"),
        ({"reference_text_check": None}, "valid boolean"),
        ({"reference_text_check": True}, "must be set when"),
        ({"reference_text_min_span_bytes": 8}, "null when it is false"),
        (CHECK_ON | {"reference_text_min_span_bytes": 0}, "greater than or equal"),
        (CHECK_ON | {"reference_text_min_span_bytes": True}, "valid integer"),
        (CHECK_ON | {"mode": "off"}, "needs a rewrite mode"),
        (CHECK_ON | {"mode": "caller_supplied"}, "needs a rewrite mode"),
        (CHECK_ON | {"max_reference_images": 0}, "needs a rewrite mode"),
    ],
)
def test_invalid_switch_values_are_refused(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        generation_settings(**updates)


def test_the_switch_true_without_an_ocr_reader_is_refused_at_load() -> None:
    raw = enabled_payload(**CHECK_ON)
    with pytest.raises(ValidationError, match="needs text_verification readers"):
        RuntimeSettings.model_validate(raw)
    raw["text_verification"] = text_verification_payload(readers=())
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_the_switch_true_with_readers_loads() -> None:
    raw = enabled_payload(**CHECK_ON)
    raw["text_verification"] = text_verification_payload()
    settings = RuntimeSettings.model_validate(copy.deepcopy(raw))
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.enhancement.reference_text_check is True


@pytest.mark.parametrize(
    "name",
    [
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/qwen-image-2-1.example.yaml",
        "configs/external-sglang-qwen-image-2-1.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    ],
)
def test_every_committed_profile_declares_the_switch_false(name: str) -> None:
    import yaml

    raw = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    block = raw["generation_pipeline"]["enhancement"]
    assert block["reference_text_check"] is False
    assert block["reference_text_min_span_bytes"] is None
    del block["reference_text_check"]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationEnhancementSettings.model_validate(block)


def test_dev_profile_payload_still_loads_with_the_switch_off() -> None:
    assert RuntimeSettings.model_validate(dev_payload()) is not None


@pytest.mark.parametrize("family", sorted(IDS))
def test_every_rewrite_template_forbids_copying_image_text(family: str) -> None:
    text = VlmPromptRenderer(ROOT).generation_enhancer_system(IDS[family])[0]
    assert "Never copy text that is visible inside an attached image" in text
