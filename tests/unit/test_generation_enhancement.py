"""R3-ENHANCE-WIRING a1: references, per-family templates and the additive ledger check.

CPU contract tests: the VLM client, lease and generator tokenizer are labelled doubles;
nothing here is live inference. The pre-mortem table at the end maps every ENHANCE-WIRING
attack (``gen-w2-premortem-gemini-20261010.md`` section 2) to a tracked test or a
justified rejection, and a meta-test fails if a named test disappears.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import unicodedata
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import (
    GenerationEnhancementSettings,
    RuntimeSettings,
    UniqueKeySafeLoader,
    resolve_runtime_settings,
)
from image_correction.image_generation import GenerationError
from image_correction.prompt_enhancement import (
    LEDGER_STAGE,
    REWRITE_STAGE,
    EnhancementResult,
    PromptEnhancer,
    image_index_refusal,
    ledger_added_details,
    ledger_additive_mismatch,
    ledger_mismatch,
)
from image_correction.qwen_client import InlineImageAttachment, QwenClientError
from image_correction.requirement_ledger import RequirementLedger
from image_correction.vlm_prompts import (
    GENERATION_ENHANCER_PROMPT_IDS,
    VlmPromptError,
    VlmPromptRenderer,
)
from tests.support.model_text import clear_reader, fixture_reading_job
from tests.support.partial_off import without_partial_results
from tests.unit.test_prompt_enhancement_modes import (
    FOX_ITEMS,
    GENERATOR_LIMIT,
    LIMITS,
    ORIGINAL,
    GeneratorTokenizerDouble,
    enhancement_settings,
    make_client,
    plain_enhancer,
    reply,
    rewrite,
    tags_ledger,
    trusted_ledger,
)

ROOT = Path(__file__).resolve().parents[2]
IDS = {
    "flux2": "PROMPT_ENHANCER_GEN_FLUX2_V02",
    "qwen_image": "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V02",
    "gemini": "PROMPT_ENHANCER_GEN_GEMINI_V02",
}
V03_IDS = {
    "flux2": "PROMPT_ENHANCER_GEN_FLUX2_V03",
    "qwen_image": "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V03",
    "gemini": "PROMPT_ENHANCER_GEN_GEMINI_V03",
}
V04_IDS = {
    "flux2": "PROMPT_ENHANCER_GEN_FLUX2_V04",
    "qwen_image": "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V04",
    "gemini": "PROMPT_ENHANCER_GEN_GEMINI_V04",
}
# The happy-path original has no negation and no count: additions beside either are
# restricted (see ``_addition_scope_refusal``), so ORIGINAL (with "no hat") is used where
# a negation is the point of the test.
CLEAN = "a red fox, twilight"
CLEAN_ITEMS = (("entity", "fox"), ("attribute", "a red fox"), ("global", "twilight"))
COLLAR_TEXT = "a red fox, twilight, a silver collar"
COLLAR_ITEMS = (*CLEAN_ITEMS, ("entity", "collar"), ("attribute", "a silver collar"))
COLLAR_BINDINGS = {1: (0,), 4: (3,)}
FOX_BINDINGS = {1: (0,)}
ITEMS_BY_ORIGINAL = {CLEAN: CLEAN_ITEMS, ORIGINAL: FOX_ITEMS}
# Built from code points so the source stays free of ambiguous and invisible characters.
CYRILLIC_I = chr(0x456)
FULLWIDTH_TWO = chr(0xFF12)
ZERO_WIDTH_SPACE = chr(0x200B)


def test_import_origin_is_this_worktree() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")


def png(shade: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (shade, shade, shade)).save(buffer, "PNG")
    return buffer.getvalue()


def attachment(index: int, label: str | None = None) -> InlineImageAttachment:
    data = png(index * 20)
    return InlineImageAttachment(
        label or f"REFERENCE:ref-{index}",
        f"ref-{index}",
        hashlib.sha256(data).hexdigest(),
        "image/png",
        8,
        8,
        data,
    )


def generation_settings(**updates: Any) -> GenerationEnhancementSettings:
    raw: dict[str, Any] = {
        "mode": "vlm",
        "verify_caller_supplied": False,
        "ledger_check": "additive",
        "untrusted_ledger": "skip",
        "with_references": "enhance",
        "prompt_ids": dict(IDS),
        "max_reference_images": 2,
        "reference_text_check": False,
        "reference_text_min_span_bytes": None,
    }
    return GenerationEnhancementSettings.model_validate(raw | updates)


class WordTokenizerDouble:
    """Labelled tokenizer double: one token per whitespace-separated word."""

    identity = GeneratorTokenizerDouble.identity
    limit = GENERATOR_LIMIT

    def count(self, prompt: str) -> int:
        return len(prompt.split())


class GenHarness:
    """A scripted enhancer lease built with generation settings (R-226)."""

    def __init__(
        self,
        script: dict[str, list[Any]] | None = None,
        *,
        role_mode: str = "off",
        **updates: Any,
    ) -> None:
        self.script = {key: list(value) for key, value in (script or {}).items()}
        self.calls: list[dict[str, Any]] = []
        self.entered = 0
        self.closed = 0
        harness = self

        class ClientDouble:
            async def request_inline_completion(self, **kwargs: Any) -> Any:
                harness.calls.append(kwargs)
                step = harness.script[kwargs["stage"]].pop(0)
                if isinstance(step, tuple):
                    await asyncio.sleep(step[0])
                    step = step[1]
                if isinstance(step, BaseException):
                    raise step
                return SimpleNamespace(
                    content=step,
                    sha256=hashlib.sha256(step.encode()).hexdigest(),
                    model_identity="qwen35-2b",
                )

        @asynccontextmanager
        async def context(_shutdown: float, _work: float) -> AsyncIterator[Any]:
            harness.entered += 1
            try:
                yield ClientDouble()
            finally:
                harness.closed += 1

        self.enhancer = PromptEnhancer(
            enhancement_settings(mode=role_mode),
            client_context=context,
            call_identity={
                "descriptor": {
                    "provider_id": "qwen-requirement-planner",
                    "model_id": "qwen35-2b",
                    "runtime_revision": "r" * 40,
                }
            },
            project_root=ROOT,
            limits=LIMITS,
            cleanup_timeout_seconds=1.0,
            generation=generation_settings(**updates),
            model_text_reader=clear_reader(),
        )

    @fixture_reading_job
    async def run(
        self,
        original: str = CLEAN,
        *,
        supplied: str | None = None,
        merged_candidate: str | None = None,
        ledger: RequirementLedger | str | None = "default",
        budget: Any = "default",
        references: tuple[InlineImageAttachment, ...] = (),
        family: str | None = "flux2",
        compose: Any = None,
    ) -> EnhancementResult:
        return await self.enhancer.enhance(
            original,
            supplied=supplied,
            ledger=(
                trusted_ledger(original, ITEMS_BY_ORIGINAL[original])
                if ledger == "default"
                else ledger  # type: ignore[arg-type]
            ),
            budget=GeneratorTokenizerDouble() if budget == "default" else budget,
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            references=references,
            generator_family=family,
            compose=compose,
            merged_candidate=merged_candidate,
            merged_image_references=() if merged_candidate is not None else None,
        )


def collar_script(
    candidate: str = COLLAR_TEXT,
    items: Any = COLLAR_ITEMS,
    *,
    bindings: Mapping[int, tuple[int, ...]] | None = None,
) -> dict[str, list[Any]]:
    return {REWRITE_STAGE: [rewrite(candidate)], LEDGER_STAGE: [reply(items, bindings=bindings)]}


# References reach the VLM, with hashes in the lineage (R-226, Q-2).


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(IDS))
@pytest.mark.parametrize("policy", ["original", "enhance"])
async def test_reference_rewrite_policy(family: str, policy: str) -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS), with_references=policy)
    result = await harness.run(references=(attachment(1),), family=family)
    if policy == "original":
        assert result.enhanced_prompt is None
        assert result.lineage["reason"] == "original_with_references"
        assert harness.calls == []
    else:
        assert result.enhanced_prompt == COLLAR_TEXT
        assert harness.calls[0]["user_text"] == CLEAN


@pytest.mark.asyncio
async def test_reference_policy_discards_a_merged_rewrite() -> None:
    harness = GenHarness(with_references="original", max_reference_images=0)
    result = await harness.run(
        original="mot co gai dung tren cau vang o ba na, troi nang dep",
        ledger=None,
        merged_candidate="a new setting",
        references=(attachment(1),),
    )
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "original_with_references"
    assert result.lineage["origin"] == "merged_vlm"
    assert harness.calls == []


@pytest.mark.asyncio
async def test_reference_policy_allows_rewrite_without_a_reference() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS), with_references="original")
    assert (await harness.run()).enhanced_prompt == COLLAR_TEXT


def test_invalid_reference_rewrite_policy_is_refused() -> None:
    with pytest.raises(ValueError, match="with_references"):
        generation_settings(with_references="unknown")
    data = generation_settings().model_dump()
    del data["with_references"]
    with pytest.raises(ValidationError, match="generation enhancement must declare every setting"):
        GenerationEnhancementSettings.model_validate(data)


@pytest.mark.asyncio
async def test_references_reach_the_rewrite_call_and_their_hashes_enter_the_lineage() -> None:
    refs = tuple(attachment(index) for index in (1, 2, 3))
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS), max_reference_images=2)
    result = await harness.run(references=refs)
    rewrite_call, ledger_call = harness.calls
    assert rewrite_call["images"] == refs[:2]  # roster order, bounded by the setting
    assert ledger_call["images"] == ()  # the candidate ledger call never carries images
    assert rewrite_call["user_text"] == CLEAN
    lineage = result.lineage
    assert [item["sha256"] for item in lineage["reference_images"]] == [
        item.sha256 for item in refs[:2]
    ]
    assert [item["order"] for item in lineage["reference_images"]] == [1, 2]
    assert (lineage["references_available"], lineage["references_omitted"]) == (3, 1)
    assert result.enhanced_prompt == COLLAR_TEXT


@pytest.mark.asyncio
async def test_a_zero_reference_limit_shows_the_role_no_image() -> None:
    harness = GenHarness(collar_script(), max_reference_images=0)
    await harness.run(references=(attachment(1),))
    assert harness.calls[0]["images"] == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(IDS))
async def test_each_generator_family_uses_its_own_template(family: str) -> None:
    harness = GenHarness(collar_script())
    result = await harness.run(family=family)
    text, provenance = VlmPromptRenderer(ROOT).generation_enhancer_system(IDS[family])
    assert harness.calls[0]["system_text"] == text
    assert result.lineage["enhancer_prompt"] == {
        "prompt_id": IDS[family],
        "revision": "V02",
        "sha256": provenance.sha256,
    }
    assert result.lineage["generator_family"] == family
    template = (ROOT / f"prompts/vlm/prompt-enhancer-{family.replace('_', '-')}.md").read_bytes()
    assert provenance.sha256 == hashlib.sha256(template).hexdigest()


def test_templates_differ_and_every_one_forbids_added_counts_negations_and_index_words() -> None:
    renderer = VlmPromptRenderer(ROOT)
    texts = {family: renderer.generation_enhancer_system(IDS[family])[0] for family in IDS}
    assert len(set(texts.values())) == 3
    for text in texts.values():
        assert "Never add a count" in text and "negation" in text
        assert "Never mention the images" in text
        assert text != renderer.prompt_enhancer_system()[0]


def test_unregistered_or_legacy_template_ids_are_refused() -> None:
    renderer = VlmPromptRenderer(ROOT)
    for prompt_id in (
        "PROMPT_ENHANCER_V07",
        "PROMPT_ENHANCER_GEN_FLUX2_V01",
        "PROMPT_ENHANCER_GEN_FLUX2_V05",
        "",
        "VLM_BASE_V06",
    ):
        with pytest.raises(VlmPromptError):
            renderer.generation_enhancer_system(prompt_id)
    assert renderer.prompt_enhancer_system()[1].prompt_id == "PROMPT_ENHANCER_V07"


def test_every_enhancer_template_asks_for_the_stated_image_references() -> None:
    renderer = VlmPromptRenderer(ROOT)
    texts = [renderer.prompt_enhancer_system()[0]] + [
        renderer.generation_enhancer_system(IDS[family])[0] for family in IDS
    ]
    for text in texts:
        assert "image_references" in text and "index" in text and "quote" in text


@pytest.mark.asyncio
async def test_a_family_outside_the_configured_set_and_stray_generation_inputs_raise() -> None:
    harness = GenHarness(collar_script())
    with pytest.raises(ValueError, match="generator_family"):
        await harness.run(family="sdxl")
    with pytest.raises(ValueError, match="generator_family"):
        await harness.run(family=None)
    with pytest.raises(ValueError, match="InlineImageAttachment"):
        await harness.run(references=("not-an-attachment",))  # type: ignore[arg-type]
    assert harness.calls == []
    legacy = PromptEnhancer(
        enhancement_settings(mode="vlm"),
        client_context=None,
        call_identity={"descriptor": {}},
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
    )
    for extra in ({"generator_family": "flux2"}, {"references": (attachment(1),)}):
        with pytest.raises(ValueError, match="need generation settings"):
            await legacy.enhance(
                ORIGINAL,
                ledger=trusted_ledger(ORIGINAL),
                budget=GeneratorTokenizerDouble(),
                generator_identity=GeneratorTokenizerDouble.identity,
                generator_limit=GENERATOR_LIMIT,
                request_id="test",
                **extra,
            )


@pytest.mark.asyncio
async def test_duplicate_reference_ids_and_index_bearing_labels_never_reach_the_role() -> None:
    harness = GenHarness(collar_script())
    twin = attachment(1)
    result = await harness.run(references=(twin, twin))
    assert result.lineage["reason"] == "reference_images_duplicate"
    for label in ("REFERENCE:image 2", "<image1>", "Picture 3"):
        result = await harness.run(references=(attachment(1, label),))
        assert result.lineage["reason"] == "reference_label_contains_image_index", label
    assert harness.calls == [] and harness.entered == 0


# Additive ledger check (R-226): additions accepted and labelled; everything else refused.


@pytest.mark.asyncio
async def test_a_non_mandatory_addition_is_accepted_and_labelled() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    result = await harness.run()
    lineage = result.lineage
    assert result.enhanced_prompt == COLLAR_TEXT
    assert (lineage["reason"], lineage["verified"]) == ("ledger_additive_verified", True)
    assert lineage["ledger_check"] == "additive"
    assert lineage["added_details"] == [
        {"kind": "attribute", "value": "a silver collar", "mandatory": False},
        {"kind": "entity", "value": "collar", "mandatory": False},
    ]
    assert lineage["original_ledger_sha256"] == trusted_ledger(CLEAN, CLEAN_ITEMS).sha256
    assert lineage["candidate_ledger_sha256"] != lineage["original_ledger_sha256"]
    assert (lineage["calls"], lineage["verification_calls"]) == (1, 1)
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_the_additive_check_also_runs_without_any_reference() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    result = await harness.run(references=())
    assert result.enhanced_prompt == COLLAR_TEXT and harness.calls[0]["images"] == ()


@pytest.mark.asyncio
async def test_an_identical_rewrite_is_proven_without_a_ledger_call() -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(CLEAN)]})
    result = await harness.run()
    assert result.enhanced_prompt == CLEAN
    assert (result.lineage["reason"], result.lineage["added_details"]) == (
        "preservation_proven",
        [],
    )
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


ADDITIVE_REJECTIONS = {
    "dropped_global": (
        "a red fox, no hat",
        FOX_ITEMS[:-1],
        "requirement_dropped",
    ),
    "changed_entity": (
        "a red dog, no hat, twilight",
        (
            ("entity", "dog"),
            ("attribute", "a red dog"),
            ("entity", "hat"),
            ("negative", "no hat", 2),
            ("global", "twilight"),
        ),
        "requirement_changed",
    ),
    "negation_added": (
        "a red fox, no hat, no collar, twilight",
        (*FOX_ITEMS, ("entity", "collar"), ("negative", "no collar", len(FOX_ITEMS))),
        "negation_added",
    ),
    "negation_inverted": (
        "a red fox, a hat, twilight",
        (
            ("entity", "fox"),
            ("attribute", "a red fox"),
            ("entity", "a hat"),
            ("global", "twilight"),
        ),
        "requirement_dropped",
    ),
    "negation_swapped": (
        "a red fox, no cap, twilight",
        (
            ("entity", "fox"),
            ("attribute", "a red fox"),
            ("entity", "cap"),
            ("negative", "no cap", 2),
            ("global", "twilight"),
        ),
        "negation_added",
    ),
    "identity_added": (
        "a red fox, no hat, twilight, Tom",
        (*FOX_ITEMS, ("identity", "Tom")),
        "identity_added",
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ADDITIVE_REJECTIONS))
async def test_additive_rewrites_that_break_an_original_requirement_fall_back(name: str) -> None:
    candidate, items, reason = ADDITIVE_REJECTIONS[name]
    harness = GenHarness(collar_script(candidate, items))
    result = await harness.run(ORIGINAL)
    lineage = result.lineage
    assert result.enhanced_prompt is None
    assert lineage["reason"] == reason
    assert lineage["rejection_class"] == "ledger_additive_mismatch"
    assert (lineage["enhancement_status"], lineage["verified"]) == ("fallback", False)
    assert lineage["added_details"] == [] and lineage["enhanced_prompt_sha256"] is None
    assert lineage["candidate_ledger_sha256"] is not None
    assert harness.closed == 1


@pytest.mark.asyncio
async def test_a_model_approved_mixed_script_detail_has_no_script_veto() -> None:
    candidate = f"a red fox, twilight, a s{CYRILLIC_I}lver collar"
    items = (*CLEAN_ITEMS, ("entity", "collar"), ("attribute", f"a s{CYRILLIC_I}lver collar"))
    harness = GenHarness(collar_script(candidate, items, bindings=COLLAR_BINDINGS))
    result = await harness.run()
    assert result.enhanced_prompt == candidate
    assert result.lineage["reason"] == "ledger_additive_verified"


COUNT_ORIGINAL = "three apples, a bowl"
COUNT_ITEMS = (("count", "three apples"), ("entity", "apples"), ("entity", "a bowl"))
COUNT_BINDINGS = {0: (1,)}
COUNT_REJECTIONS = {
    "count_dropped": (
        "apples, a bowl, a pear",
        (("entity", "apples"), ("entity", "a bowl"), ("entity", "a pear")),
    ),
    "count_changed": (
        "four apples, a bowl",
        (("count", "four apples"), ("entity", "apples"), ("entity", "a bowl")),
    ),
    "count_added": (
        "three apples, a bowl, two pears",
        (*COUNT_ITEMS, ("count", "two pears"), ("entity", "pears")),
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(COUNT_REJECTIONS))
async def test_a_dropped_changed_or_added_count_falls_back(name: str) -> None:
    candidate, items = COUNT_REJECTIONS[name]
    harness = GenHarness(collar_script(candidate, items))
    result = await harness.run(COUNT_ORIGINAL, ledger=trusted_ledger(COUNT_ORIGINAL, COUNT_ITEMS))
    assert result.enhanced_prompt is None and result.lineage["reason"] == "count_changed"


@pytest.mark.asyncio
async def test_a_detail_bound_to_an_original_entity_beside_an_unchanged_count_is_accepted() -> None:
    candidate = "three apples, a bowl on a wooden table"
    items = (*COUNT_ITEMS, ("relation", "a bowl on a wooden table"))
    harness = GenHarness(collar_script(candidate, items, bindings={**COUNT_BINDINGS, 3: (2,)}))
    ledger = trusted_ledger(COUNT_ORIGINAL, COUNT_ITEMS, bindings=COUNT_BINDINGS)
    result = await harness.run(COUNT_ORIGINAL, ledger=ledger)
    assert result.enhanced_prompt == candidate
    assert result.lineage["added_details"] == [
        {"kind": "relation", "value": "a bowl on a wooden table", "mandatory": False}
    ]


@pytest.mark.asyncio
async def test_the_strict_setting_in_the_generation_block_keeps_r187_exactly() -> None:
    harness = GenHarness(collar_script(), ledger_check="strict")
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_requirements_differ"
    assert "rejection_class" not in result.lineage and result.lineage["ledger_check"] == "strict"


def test_the_strict_function_still_rejects_what_the_additive_one_accepts() -> None:
    original = trusted_ledger(CLEAN, CLEAN_ITEMS)
    candidate = trusted_ledger(COLLAR_TEXT, COLLAR_ITEMS, bindings=COLLAR_BINDINGS)
    assert ledger_mismatch(original, candidate) == "candidate_requirements_differ"
    assert ledger_additive_mismatch(original, candidate) is None
    assert ledger_additive_mismatch(original, original) is None


def test_untrusted_ledgers_are_refused_by_the_additive_check_too() -> None:
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import build_structured_requirement_ledger

    review = build_structured_requirement_ledger(
        build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content=ORIGINAL,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
    )
    good = trusted_ledger(ORIGINAL)
    assert ledger_additive_mismatch(good, review) == "candidate_ledger_untrusted"
    assert ledger_additive_mismatch(review, good) == "original_ledger_untrusted"


def test_a_swapped_binding_is_refused_even_when_every_value_is_equal() -> None:
    text = "a yellow raincoat, a blue umbrella"
    items = (
        ("entity", "raincoat"),
        ("entity", "umbrella"),
        ("attribute", "a yellow raincoat"),
        ("attribute", "a blue umbrella"),
    )
    original = trusted_ledger(text, items, bindings={2: (0,), 3: (1,)})
    by_text = {item.text: item for item in original.requirements}
    swapped = original.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(
                    update={
                        "depends_on": (
                            by_text["umbrella"].id
                            if item.text == "a yellow raincoat"
                            else by_text["raincoat"].id,
                        )
                    }
                )
                if item.kind.value == "attribute"
                else item
                for item in original.requirements
            )
        }
    )
    assert ledger_additive_mismatch(original, swapped) == "binding_changed"
    assert ledger_additive_mismatch(swapped, original) == "binding_changed"
    assert ledger_additive_mismatch(original, original) is None


def test_vietnamese_tone_mark_spellings_compare_equal() -> None:
    composed = unicodedata.normalize("NFC", "xe đạp màu đỏ")
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    original, candidate = tags_ledger(f"entity:{composed}"), tags_ledger(f"entity:{decomposed}")
    assert ledger_additive_mismatch(original, candidate) is None
    assert (
        ledger_additive_mismatch(original, tags_ledger(f"entity:{decomposed},attribute:silver"))
        is None
    )


# Hypothesis properties of the additive check.

WORDS = st.text(alphabet="abcdefghij", min_size=2, max_size=6)
NAME_SETS = st.lists(WORDS, min_size=1, max_size=4, unique=True)
ADDABLE = st.sampled_from(["entity", "attribute", "relation", "event", "global"])


type GoldTag = tuple[str, str, tuple[int, ...]]


def entity_tags(names: list[str]) -> tuple[GoldTag, ...]:
    return tuple(("entity", name, ()) for name in names)


def declared_tags(
    *items: GoldTag, negative_targets: dict[int, str] | None = None
) -> RequirementLedger:
    return tags_ledger(
        ",".join(value for _, value, _ in items),
        kinds=[kind for kind, _, _ in items],
        bindings={index: targets for index, (_, _, targets) in enumerate(items)},
        negative_targets=negative_targets,
    )


@given(NAME_SETS, st.lists(st.tuples(ADDABLE, WORDS), min_size=1, max_size=3, unique=True))
def test_property_non_mandatory_additions_are_accepted_and_labelled(
    names: list[str], extras: list[tuple[str, str]]
) -> None:
    extras = [(kind, f"{word}zz") for kind, word in extras]
    base = entity_tags(names)
    original = declared_tags(*base)
    candidate = declared_tags(*base, *((kind, value, ()) for kind, value in extras))
    assert ledger_additive_mismatch(original, candidate) is None
    assert set(ledger_added_details(original, candidate)) == set(extras)
    assert ledger_additive_mismatch(candidate, original) is not None  # the reverse drops


@given(NAME_SETS, WORDS)
def test_property_dropping_or_changing_an_original_requirement_is_refused(
    names: list[str], other: str
) -> None:
    base = entity_tags(names)
    original = declared_tags(*base)
    renamed = declared_tags(*entity_tags([f"{name}q" for name in names]))
    assert ledger_additive_mismatch(original, renamed) == "requirement_changed"
    candidate = declared_tags(*base[1:], ("attribute", f"{other}zz", ()))
    assert ledger_additive_mismatch(original, candidate) == "requirement_dropped"


@given(NAME_SETS, WORDS, WORDS)
def test_property_negations_are_never_added_dropped_or_swapped(
    names: list[str], first: str, second: str
) -> None:
    assume(first != second)
    base = entity_tags(names)
    plain = declared_tags(*base)
    negated = declared_tags(
        *base, ("negative", f"no {first}", ()), negative_targets={len(base): first}
    )
    other = declared_tags(
        *base, ("negative", f"no {second}", ()), negative_targets={len(base): second}
    )
    assert ledger_additive_mismatch(plain, negated) == "negation_added"
    assert ledger_additive_mismatch(negated, plain) == "requirement_dropped"
    assert ledger_additive_mismatch(negated, other) == "negation_added"
    assert ledger_additive_mismatch(negated, negated) is None


@given(NAME_SETS, st.integers(1, 9), st.integers(1, 9))
def test_property_counts_are_never_added_dropped_or_changed(
    names: list[str], first: int, second: int
) -> None:
    assume(first != second)
    base = entity_tags(names)
    plain = declared_tags(*base)
    counted = declared_tags(*base, ("count", str(first), (0,)))
    recounted = declared_tags(*base, ("count", str(second), (0,)))
    assert ledger_additive_mismatch(plain, counted) == "count_changed"
    assert ledger_additive_mismatch(counted, plain) == "count_changed"
    assert ledger_additive_mismatch(counted, recounted) == "count_changed"
    assert ledger_additive_mismatch(counted, counted) is None


@given(NAME_SETS, WORDS)
def test_property_a_new_identity_is_never_a_detail(names: list[str], name: str) -> None:
    base = entity_tags(names)
    original = declared_tags(*base)
    candidate = declared_tags(*base, ("identity", f"{name}zz", (0,)))
    assert ledger_additive_mismatch(original, candidate) == "identity_added"


INDEX_FORMS = ["image {n}", "<image{n}>", "Picture {n}", "Image {n}"]


@given(st.sampled_from(INDEX_FORMS), st.integers(1, 9), st.integers(0, 9), WORDS)
def test_property_any_index_token_is_refused_and_a_plain_prompt_is_not(
    form: str, number: int, count: int, word: str
) -> None:
    text = f"a {word} fox {form.format(n=number)} in the snow"
    reason = image_index_refusal(text, count, subject="candidate")
    expected = (
        "candidate_image_index_unbound" if number > count else "candidate_contains_image_index"
    )
    assert reason == expected
    assert image_index_refusal(f"a {word} fox in the snow", count, subject="candidate") is None


# Image index tokens: the code roster is the only source (ATK-ENH-ID-01).


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("candidate", "reason"),
    [
        ("a red fox, no hat, twilight, as shown in image 1", "candidate_contains_image_index"),
        ("a red fox, no hat, twilight, <image2> collar", "candidate_contains_image_index"),
        ("a red fox, no hat, twilight, Picture 2", "candidate_contains_image_index"),
        ("a red fox, no hat, twilight, image 9", "candidate_image_index_unbound"),
    ],
)
async def test_a_vlm_candidate_with_an_index_token_is_refused_before_any_ledger_call(
    candidate: str, reason: str
) -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(candidate)]})
    result = await harness.run(references=(attachment(1), attachment(2)))
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert result.lineage["image_index_tokens"]
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]  # no ledger call


@pytest.mark.asyncio
async def test_an_index_token_names_no_reference_when_none_is_supplied() -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite("a red fox, image 1")]})
    result = await harness.run(references=())
    assert result.lineage["reason"] == "candidate_image_index_unbound"


@pytest.mark.asyncio
async def test_an_original_prompt_that_names_an_index_makes_no_role_call() -> None:
    original = "a fox like image 2"
    harness = GenHarness({})
    result = await harness.run(
        original,
        ledger=trusted_ledger(original, (("entity", "fox"), ("attribute", "a fox like image 2"))),
    )
    assert result.lineage["reason"] == "original_prompt_image_index_unbound"
    assert harness.calls == [] and harness.entered == 0
    bound = await harness.run(
        original,
        ledger=trusted_ledger(original, (("entity", "fox"), ("attribute", "a fox like image 2"))),
        references=(attachment(1), attachment(2)),
    )
    assert bound.lineage["reason"] == "original_prompt_contains_image_index"
    assert harness.calls == []


# Modes: the configuration chooses, caller priority per mode (R-188, R-231, ATK-ENH-CYC-02).

CALLER = "twilight, a red fox, no hat, silver collar"


@pytest.mark.asyncio
async def test_off_mode_never_calls_the_role_even_when_the_role_setting_is_vlm() -> None:
    harness = GenHarness(mode="off", role_mode="vlm")
    result = await harness.run(references=(attachment(1),))
    assert result.lineage["reason"] == "disabled" and result.lineage["mode"] == "off"
    assert harness.calls == [] and harness.entered == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["off", "vlm"])
async def test_modes_without_a_caller_prompt_refuse_one(mode: str) -> None:
    harness = GenHarness(mode=mode)
    with pytest.raises(ValueError, match="caller_or_vlm or caller_supplied mode"):
        await harness.run(supplied=CALLER)
    assert harness.calls == []


@pytest.mark.asyncio
async def test_caller_supplied_mode_uses_only_the_caller_prompt() -> None:
    harness = GenHarness(mode="caller_supplied")
    plain = await harness.run()
    assert plain.enhanced_prompt is None
    assert plain.lineage["reason"] == "no_enhanced_prompt_supplied"
    trusted = await harness.run(supplied=CALLER)
    assert trusted.enhanced_prompt == CALLER and trusted.lineage["origin"] == "caller"
    assert trusted.lineage["reason"] == "caller_supplied_trusted"
    assert harness.calls == [] and harness.entered == 0


@pytest.mark.asyncio
async def test_caller_or_vlm_prefers_the_caller_prompt_and_never_calls_the_role() -> None:
    harness = GenHarness(mode="caller_or_vlm")
    result = await harness.run(supplied=CALLER, references=(attachment(1),))
    assert result.enhanced_prompt == CALLER
    assert (result.lineage["mode"], result.lineage["origin"]) == ("caller_or_vlm", "caller")
    assert result.lineage["reason"] == "caller_supplied_trusted"
    assert harness.calls == [] and harness.entered == 0
    assert (result.lineage["calls"], result.lineage["verification_calls"]) == (0, 0)


@pytest.mark.asyncio
async def test_caller_or_vlm_without_a_caller_prompt_asks_the_role_with_references() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS), mode="caller_or_vlm")
    refs = (attachment(1),)
    result = await harness.run(references=refs)
    assert result.enhanced_prompt == COLLAR_TEXT
    assert (result.lineage["mode"], result.lineage["origin"]) == ("caller_or_vlm", "vlm")
    assert harness.calls[0]["images"] == refs


@pytest.mark.asyncio
async def test_a_verified_caller_prompt_uses_one_additive_ledger_call_and_no_rewrite() -> None:
    harness = GenHarness(
        {LEDGER_STAGE: [reply(COLLAR_ITEMS, bindings=COLLAR_BINDINGS)]},
        mode="caller_or_vlm",
        verify_caller_supplied=True,
    )
    result = await harness.run(supplied=COLLAR_TEXT)
    assert result.enhanced_prompt == COLLAR_TEXT
    assert result.lineage["reason"] == "ledger_additive_verified"
    assert (result.lineage["calls"], result.lineage["verification_calls"]) == (0, 1)
    assert [call["stage"] for call in harness.calls] == [LEDGER_STAGE]
    dropped = GenHarness(
        {LEDGER_STAGE: [reply(FOX_ITEMS[:-1])]}, mode="caller_supplied", verify_caller_supplied=True
    )
    refused = await dropped.run(ORIGINAL, supplied="a red fox, no hat")
    assert refused.enhanced_prompt is None and refused.lineage["reason"] == "requirement_dropped"


@pytest.mark.asyncio
async def test_a_trusted_caller_prompt_with_an_index_token_is_refused() -> None:
    harness = GenHarness(mode="caller_or_vlm")
    result = await harness.run(supplied="a fox as in image 1", references=(attachment(1),))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_contains_image_index"


# Budget on the composed prompt (ATK-ENH-PROT-02).


@pytest.mark.asyncio
async def test_the_budget_is_measured_on_the_composed_prompt() -> None:
    roster = " ".join(f"image{i} shows a thing" for i in range(1, 21))

    def compose(candidate: str) -> str:
        return f"{candidate} {roster}"

    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    fits = await harness.run(budget=WordTokenizerDouble(), compose=lambda text: text)
    assert fits.lineage["composed_prompt_fits"] is True
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    over = await harness.run(budget=WordTokenizerDouble(), compose=compose)
    composed = compose(COLLAR_TEXT)
    assert len(COLLAR_TEXT.split()) <= GENERATOR_LIMIT < len(composed.split())
    assert over.enhanced_prompt == COLLAR_TEXT  # the candidate stands; the caller drops the roster
    assert over.lineage["composed_prompt_fits"] is False
    assert over.lineage["roster_over_budget"] is True
    assert over.lineage["composed_prompt_sha256"] == hashlib.sha256(composed.encode()).hexdigest()


@pytest.mark.asyncio
async def test_a_candidate_over_the_budget_alone_is_still_refused() -> None:
    harness = GenHarness(collar_script())
    result = await harness.run(budget=GeneratorTokenizerDouble(GENERATOR_LIMIT + 1))
    assert result.lineage["reason"] == "generator_token_budget_overflow"
    assert result.enhanced_prompt is None


@pytest.mark.asyncio
async def test_a_trusted_caller_prompt_is_measured_composed_too() -> None:
    harness = GenHarness(mode="caller_supplied")
    long_roster = " ".join("word" for _ in range(GENERATOR_LIMIT))
    result = await harness.run(
        supplied=CALLER, budget=WordTokenizerDouble(), compose=lambda text: f"{text} {long_roster}"
    )
    assert result.enhanced_prompt == CALLER
    assert result.lineage["composed_prompt_fits"] is False
    assert result.lineage["roster_over_budget"] is True


@pytest.mark.asyncio
async def test_a_failing_composer_falls_back_to_the_plain_prompt() -> None:
    def broken(_text: str) -> str:
        raise ValueError("roster failed")

    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    result = await harness.run(compose=broken)
    assert result.enhanced_prompt is None and result.lineage["reason"] == "invalid_output"
    assert harness.closed == 1


# Failure paths stay fail-closed (ATK-ENH-FAIL-01/02, ATK-ENH-CYC-01).


@pytest.mark.asyncio
async def test_a_generic_service_error_falls_back_without_raising() -> None:
    harness = GenHarness({REWRITE_STAGE: [RuntimeError("HTTP 500")]})
    result = await harness.run(references=(attachment(1),))
    assert result.enhanced_prompt is None and result.lineage["reason"] == "enhancer_failed"
    assert harness.closed == 1
    harness = GenHarness({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    refused = await harness.run()
    assert refused.lineage["reason"] == "refused_service_unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    ["not json", '{"contract_version":"2"}', json.dumps({"requirements": [], "extra": 1})],
)
async def test_an_unusable_candidate_ledger_never_accepts_the_candidate(content: str) -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(COLLAR_TEXT)], LEDGER_STAGE: [content]})
    result = await harness.run()
    assert result.enhanced_prompt is None and result.lineage["verified"] is False
    assert result.lineage["added_details"] == []
    assert len(harness.calls) == 2  # one rewrite, one ledger call, no repair


@pytest.mark.asyncio
async def test_a_partial_candidate_ledger_never_accepts_the_candidate() -> None:
    incomplete = reply((("entity", "fox"),), bindings={}, coverage_complete=False)
    harness = GenHarness({REWRITE_STAGE: [rewrite(COLLAR_TEXT)], LEDGER_STAGE: [incomplete]})
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert str(result.lineage["reason"]).startswith("candidate_")


@pytest.mark.asyncio
async def test_a_ledger_call_that_runs_out_of_window_falls_back_and_closes_the_lease() -> None:
    harness = GenHarness(
        {REWRITE_STAGE: [rewrite(COLLAR_TEXT)], LEDGER_STAGE: [(1.0, reply(COLLAR_ITEMS))]}
    )
    harness.enhancer.settings = enhancement_settings(call_timeout_seconds=0.05, timeout_seconds=0.1)
    result = await harness.run()
    assert result.enhanced_prompt is None and result.lineage["reason"] == "timeout"
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_original_ledger_preconditions_still_fall_back_before_any_call() -> None:
    harness = GenHarness(collar_script())
    assert (await harness.run(ledger=None)).lineage["reason"] == "original_ledger_unavailable"
    foreign = trusted_ledger(
        "a blue cat, no dog",
        (("entity", "a blue cat"), ("entity", "dog"), ("negative", "no dog", 1)),
    )
    assert (await harness.run(ledger=foreign)).lineage["reason"] == "ledger_prompt_mismatch"
    assert (await harness.run(budget=None)).lineage["reason"] == (
        "generator_token_budget_unavailable"
    )
    assert harness.calls == []


# Settings: validation, override and refusal (Configuration audit rows).


def dev_payload() -> dict[str, Any]:
    return yaml.load(  # type: ignore[no-any-return]
        (ROOT / "configs/dev.yaml").read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )


def enabled_payload(**updates: Any) -> dict[str, Any]:
    raw = dev_payload()
    raw["generation_pipeline"]["enhancement"].update({"mode": "vlm"} | updates)
    return raw


def test_non_default_enhancement_settings_are_accepted_and_visible() -> None:
    settings = generation_settings(
        mode="caller_or_vlm",
        verify_caller_supplied=True,
        ledger_check="strict",
        max_reference_images=7,
    )
    assert (settings.mode, settings.verify_caller_supplied) == ("caller_or_vlm", True)
    assert (settings.ledger_check, settings.max_reference_images) == ("strict", 7)
    assert settings.prompt_ids == IDS


@pytest.mark.parametrize("field", sorted(GenerationEnhancementSettings.model_fields))
def test_every_enhancement_setting_is_required(field: str) -> None:
    raw = generation_settings().model_dump()
    raw.pop(field)
    with pytest.raises(ValueError, match="declare every setting"):
        GenerationEnhancementSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mode": False}, "must be a string"),
        ({"mode": "auto"}, "Input should be"),
        ({"ledger_check": "loose"}, "Input should be"),
        ({"verify_caller_supplied": True, "mode": "vlm"}, "admits a caller prompt"),
        ({"verify_caller_supplied": True, "mode": "off"}, "admits a caller prompt"),
        ({"max_reference_images": -1}, "greater than or equal"),
        ({"max_reference_images": None}, "valid integer"),
        ({"max_reference_images": True}, "valid integer"),
        (
            {"prompt_ids": {"flux2": IDS["flux2"], "qwen_image": IDS["qwen_image"]}},
            "every generator",
        ),
        ({"prompt_ids": IDS | {"sdxl": "PROMPT_ENHANCER_V07"}}, "every generator"),
        ({"prompt_ids": IDS | {"flux2": "PROMPT_ENHANCER_V07"}}, "not an approved template"),
        ({"prompt_ids": IDS | {"flux2": IDS["qwen_image"]}}, "not an approved template"),
        ({"unknown": 1}, "Extra inputs"),
    ],
)
def test_invalid_enhancement_settings_are_refused(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        generation_settings(**updates)


@pytest.mark.parametrize("count", [33, 10**6])
def test_the_enhancement_reference_cap_has_no_source_ceiling(count: int) -> None:
    # Decision 315: the number of references shown to the enhancer is a profile value.
    assert generation_settings(max_reference_images=count).max_reference_images == count


def test_the_registry_names_one_template_file_per_family() -> None:
    assert {family: ids[0] for family, ids in GENERATION_ENHANCER_PROMPT_IDS.items()} == IDS
    assert {family: ids[1] for family, ids in GENERATION_ENHANCER_PROMPT_IDS.items()} == V03_IDS
    assert {family: ids[-1] for family, ids in GENERATION_ENHANCER_PROMPT_IDS.items()} == V04_IDS
    renderer = VlmPromptRenderer(ROOT)
    for family in IDS:
        v02_text = (ROOT / f"prompts/vlm/prompt-enhancer-{family.replace('_', '-')}.md").read_text(
            encoding="utf-8"
        )
        assert v02_text.startswith(f"# {IDS[family]}\n")
        v03_text = (
            ROOT / f"prompts/vlm/prompt-enhancer-{family.replace('_', '-')}-v03.md"
        ).read_text(encoding="utf-8")
        assert v03_text.startswith(f"# {V03_IDS[family]}\n")
        assert renderer.generation_enhancer_system(V03_IDS[family])[1].prompt_id == V03_IDS[family]


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_committed_profiles_declare_enhancement_off_and_keep_their_digest_inputs(name: str) -> None:
    raw = yaml.load(
        (ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )
    declared = raw["generation_pipeline"]["enhancement"]
    assert declared["mode"] == "off" and declared["prompt_ids"] == V04_IDS
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    # The declared block carries the generator registry, so it is in the digest; off stays off.
    assert settings.model_dump(mode="json")["generation_pipeline"]["enhancement"]["mode"] == "off"


def test_enabling_enhancement_in_the_dev_profile_loads_and_enters_the_dump() -> None:
    settings = RuntimeSettings.model_validate(enabled_payload(max_reference_images=5))
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.enhancement.max_reference_images == 5
    assert "generation_pipeline" in settings.model_dump(mode="json")


def enhancer_slot_overflow_payload() -> tuple[dict[str, Any], dict[str, Any], int]:
    raw = enabled_payload(max_reference_images=0)
    settings = RuntimeSettings.model_validate(raw)
    assert settings.vlm is not None
    role = settings.vlm.descriptor("prompt_enhancer")
    vision = (
        raw["vision"] if role.connection == "vision" else raw["vlm"]["connections"][role.connection]
    )
    slots = vision["server_parallel_slots"]
    per_image = vision["image_max_tokens"]
    budget = settings.vlm.enhancement
    rewrite_tokens = budget.rewrite_max_output_tokens or budget.max_output_tokens
    per_slot = vision["context_size"] // slots
    count = -(-(per_slot - rewrite_tokens) // per_image)
    assert count > 0
    raw["generation_pipeline"]["enhancement"]["max_reference_images"] = count
    return raw, vision, (count * per_image + rewrite_tokens + 1) * slots


def test_references_must_fit_the_enhancer_roles_slot_context() -> None:
    raw, vision, admitting_context = enhancer_slot_overflow_payload()
    with pytest.raises(ValueError, match="does not fit the enhancer role"):
        RuntimeSettings.model_validate(raw)
    vision["context_size"] = admitting_context
    assert RuntimeSettings.model_validate(raw).generation_pipeline is not None
    # Zero references need no context and an off block is not checked.
    RuntimeSettings.model_validate(enabled_payload(max_reference_images=0))
    off = dev_payload()
    off["generation_pipeline"]["enhancement"]["max_reference_images"] = 32
    RuntimeSettings.model_validate(off)


def without_planner(raw: dict[str, Any]) -> dict[str, Any]:
    raw["requirement_planner"] = None
    # Placement planning and the correction runtime themselves need the planner.
    raw.pop("placement_planning", None)
    raw["correction"] = None
    return without_partial_results(raw)  # a partial result needs the correction runtime


def test_an_enabled_enhancement_needs_the_planner_profile_for_its_ledger_check() -> None:
    with pytest.raises(ValueError, match="requirement_planner"):
        RuntimeSettings.model_validate(without_planner(enabled_payload()))
    with pytest.raises(ValueError, match="requirement_planner"):
        RuntimeSettings.model_validate(without_planner(enabled_payload(mode="caller_or_vlm")))
    # A trusted caller prompt runs no ledger call, so it needs no planner.
    trusted = without_planner(enabled_payload(mode="caller_supplied"))
    assert RuntimeSettings.model_validate(trusted).generation_pipeline is not None
    verified = enabled_payload(mode="caller_supplied", verify_caller_supplied=True)
    with pytest.raises(ValueError, match="requirement_planner"):
        RuntimeSettings.model_validate(without_planner(verified))


def test_the_legacy_role_settings_are_untouched_by_the_generation_block() -> None:
    raw = dev_payload()
    assert raw["vlm"]["enhancement"]["mode"] == "off"
    settings = RuntimeSettings.model_validate(enabled_payload(mode="caller_or_vlm"))
    assert settings.vlm is not None and settings.vlm.enhancement.mode == "off"


def test_from_resolved_takes_the_generation_mode_over_the_role_mode() -> None:
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(dev_payload()), ROOT)
    off = PromptEnhancer.from_resolved(resolved, generation=generation_settings(mode="off"))
    assert off.mode == "off" and off._generation is not None
    unverified = PromptEnhancer.from_resolved(
        resolved, generation=generation_settings(mode="caller_supplied")
    )
    assert unverified._setup_reason == "enhancer_instance_unavailable"
    vlm = PromptEnhancer.from_resolved(
        resolved, generation=generation_settings(mode="caller_or_vlm")
    )
    assert vlm.mode == "caller_or_vlm" and vlm.settings.mode == "off"
    legacy = PromptEnhancer.from_resolved(resolved)
    assert legacy.mode == "off" and legacy._generation is None


# Attempt 2: additions are checked against the original's negations and counts (F1).

ROOM = "a red room, no clutter"
ROOM_ITEMS = (
    ("entity", "room"),
    ("attribute", "a red room"),
    ("entity", "clutter"),
    ("negative", "no clutter", 2),
)
ROOM_BINDINGS = {1: (0,)}
BOTH = "three apples, no pear"
BOTH_ITEMS = (
    ("count", "three apples"),
    ("entity", "apples"),
    ("entity", "pear"),
    ("negative", "no pear", 2),
)
# name -> (original text, original items, candidate text, candidate items, reason)
SCOPE_REJECTIONS: dict[str, tuple[str, Any, str, Any, str]] = {
    # The two reviewer probes of attempt 1 (the kinds are correct; the rule admitted them).
    "negated_entity_readded": (
        ORIGINAL,
        FOX_ITEMS,
        "a red fox, no hat, twilight, a straw fedora on its head",
        (*FOX_ITEMS, ("entity", "a straw fedora"), ("relation", "on its head")),
        "entity_added_in_negation_scope",
    ),
    "counted_entity_extra_instance": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        "three apples, a bowl, another apple",
        (*COUNT_ITEMS, ("entity", "another apple")),
        "entity_added_beside_count",
    ),
    # Sibling forms: a count worded differently, a quantifier, a double negation.
    "count_worded_as_entity": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        "three apples, a bowl, two more pears",
        (*COUNT_ITEMS, ("entity", "two more pears")),
        "entity_added_beside_count",
    ),
    "several_as_entity": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        "three apples, a bowl, several pears",
        (*COUNT_ITEMS, ("entity", "several pears")),
        "entity_added_beside_count",
    ),
    "several_as_count": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        "three apples, a bowl, several pears",
        (*COUNT_ITEMS, ("count", "several pears"), ("entity", "pears")),
        "count_changed",
    ),
    "pair_of_as_count": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        "three apples, a bowl, a pair of pears",
        (*COUNT_ITEMS, ("count", "a pair of pears"), ("entity", "pears")),
        "count_changed",
    ),
    "double_negation_as_negative": (
        ROOM,
        ROOM_ITEMS,
        "a red room, no clutter, not lacking a rug",
        (*ROOM_ITEMS, ("entity", "rug"), ("negative", "not lacking a rug", len(ROOM_ITEMS))),
        "negation_added",
    ),
    "entity_beside_a_negation": (
        ROOM,
        ROOM_ITEMS,
        "a red room, no clutter, a rug",
        (*ROOM_ITEMS, ("entity", "a rug")),
        "entity_added_in_negation_scope",
    ),
    "negation_wins_over_count": (
        BOTH,
        BOTH_ITEMS,
        "three apples, no pear, a plum",
        (*BOTH_ITEMS, ("entity", "a plum")),
        "entity_added_in_negation_scope",
    ),
}
# Additions that stay inside the allowlist even beside a negation or a count.
SCOPE_ACCEPTANCES = {
    "global_beside_negation": (
        ORIGINAL,
        FOX_ITEMS,
        FOX_BINDINGS,
        "a red fox, no hat, twilight, golden light",
        (*FOX_ITEMS, ("global", "golden light")),
        FOX_BINDINGS,
    ),
    "event_bound_to_an_original_entity": (
        ORIGINAL,
        FOX_ITEMS,
        FOX_BINDINGS,
        "a red fox sitting, no hat, twilight",
        (*FOX_ITEMS, ("event", "a red fox sitting")),
        {**FOX_BINDINGS, len(FOX_ITEMS): (0,)},
    ),
    "relation_bound_to_a_counted_entity": (
        COUNT_ORIGINAL,
        COUNT_ITEMS,
        COUNT_BINDINGS,
        "three apples on a wooden table, a bowl",
        (*COUNT_ITEMS, ("relation", "apples on a wooden table")),
        {**COUNT_BINDINGS, 3: (1,)},
    ),
    # Known residual: a negation word inside an unbound ATTRIBUTE is not visible to a
    # ledger-anchored rule. Verification still judges the original prompt only.
    "unbound_attribute_with_a_negation_word_residual": (
        ORIGINAL,
        FOX_ITEMS,
        FOX_BINDINGS,
        "a red fox, no hat, twilight, without a tail",
        (*FOX_ITEMS, ("attribute", "without a tail")),
        {**FOX_BINDINGS, len(FOX_ITEMS): ()},
    ),
}


@pytest.mark.parametrize("name", sorted(SCOPE_REJECTIONS))
def test_an_addition_beside_a_negation_or_a_count_is_refused_by_the_ledger(name: str) -> None:
    original_text, original_items, text, items, reason = SCOPE_REJECTIONS[name]
    original = trusted_ledger(original_text, original_items)
    assert ledger_additive_mismatch(original, trusted_ledger(text, items)) == reason


from tests.unit.test_prompt_enhancement_modes import FixtureItem  # noqa: E402

type ScopeCase = tuple[str, tuple[FixtureItem, ...], Mapping[int, tuple[int, ...]]]


@pytest.mark.parametrize("name", sorted(SCOPE_ACCEPTANCES))
def test_additions_inside_the_scope_allowlist_are_accepted(name: str) -> None:
    original_text, original_items, original_bindings, text, items, bindings = cast(
        "tuple[*ScopeCase, *ScopeCase]", SCOPE_ACCEPTANCES[name]
    )
    original = trusted_ledger(original_text, original_items, bindings=original_bindings)
    candidate = trusted_ledger(text, items, bindings=bindings)
    assert ledger_additive_mismatch(original, candidate) is None
    assert ledger_added_details(original, candidate)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["negated_entity_readded", "counted_entity_extra_instance"])
async def test_the_reviewer_probes_fall_back_to_the_plain_prompt(name: str) -> None:
    original_text, original_items, text, items, reason = SCOPE_REJECTIONS[name]
    harness = GenHarness(collar_script(text, items))
    result = await harness.run(original_text, ledger=trusted_ledger(original_text, original_items))
    lineage = result.lineage
    assert result.enhanced_prompt is None
    assert (lineage["reason"], lineage["rejection_class"]) == (reason, "ledger_additive_mismatch")
    assert (lineage["verified"], lineage["added_details"]) == (False, [])
    assert lineage["enhancement_status"] == "fallback"


def rebound(ledger: RequirementLedger, text: str, target_text: str) -> RequirementLedger:
    """Return a copy whose requirement ``text`` depends only on the one ``target_text``."""
    by_text = {item.text: item for item in ledger.requirements}
    return ledger.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"depends_on": (by_text[target_text].id,)})
                if item.text == text
                else item
                for item in ledger.requirements
            )
        }
    )


def test_an_addition_may_bind_only_to_entities_that_no_original_negation_binds() -> None:
    original = trusted_ledger(ROOM, ROOM_ITEMS, bindings=ROOM_BINDINGS)
    texts = "a red room, no clutter, tidy shelves"
    candidate = trusted_ledger(
        texts, (*ROOM_ITEMS, ("attribute", "tidy shelves")), bindings={**ROOM_BINDINGS, 4: ()}
    )
    assert ledger_additive_mismatch(original, candidate) is None  # unbound: inside the scope
    on_room = rebound(candidate, "tidy shelves", "room")
    assert ledger_additive_mismatch(original, on_room) is None
    on_negated = rebound(candidate, "tidy shelves", "clutter")
    assert ledger_additive_mismatch(original, on_negated) == "addition_bound_to_negated_entity"
    on_attribute = rebound(candidate, "tidy shelves", "a red room")
    assert ledger_additive_mismatch(original, on_attribute) == "addition_binding_not_entity"
    # The negation really binds that entity in the original (the rule has something to find).
    by_text = {item.text: item for item in original.requirements}
    assert by_text["no clutter"].depends_on == (by_text["clutter"].id,)


def test_a_duplicated_count_value_is_a_changed_count() -> None:
    original = trusted_ledger(COUNT_ORIGINAL, COUNT_ITEMS, bindings=COUNT_BINDINGS)
    count = next(item for item in original.requirements if item.text == "three apples")
    twin = count.model_copy(update={"id": "req-count-twin"})
    duplicated = original.model_copy(update={"requirements": (*original.requirements, twin)})
    # The distinct values are equal, so only a multiset comparison sees the second count.
    assert {item.text for item in duplicated.requirements} == {
        item.text for item in original.requirements
    }
    assert ledger_additive_mismatch(original, duplicated) == "count_changed"
    assert ledger_additive_mismatch(duplicated, original) == "count_changed"
    assert ledger_additive_mismatch(duplicated, duplicated) is None


ORIGINAL_SCOPES = st.sampled_from(["negative", "count"])


@given(NAME_SETS, ORIGINAL_SCOPES, WORDS, st.lists(WORDS, min_size=1, max_size=3, unique=True))
def test_property_no_entity_is_ever_added_beside_a_negation_or_a_count(
    names: list[str], scope: str, subject: str, extras: list[str]
) -> None:
    base = entity_tags(names)
    marker: GoldTag = (
        ("negative", f"no {subject}", ()) if scope == "negative" else ("count", "3", (0,))
    )
    targets = {len(base): subject} if scope == "negative" else None
    original = declared_tags(*base, marker, negative_targets=targets)
    added = entity_tags([f"{word}zz" for word in extras])
    candidate = declared_tags(*base, marker, *added, negative_targets=targets)
    expected = (
        "entity_added_in_negation_scope" if scope == "negative" else "entity_added_beside_count"
    )
    assert ledger_additive_mismatch(original, candidate) == expected
    # The same entities are fine when the original has neither (the scope is the trigger).
    plain = declared_tags(*base)
    assert ledger_additive_mismatch(plain, declared_tags(*base, *added)) is None


@given(NAME_SETS, ORIGINAL_SCOPES, WORDS, WORDS)
def test_property_an_unbound_non_entity_addition_stays_allowed_beside_either(
    names: list[str], scope: str, subject: str, extra: str
) -> None:
    base = entity_tags(names)
    marker: GoldTag = (
        ("negative", f"no {subject}", ()) if scope == "negative" else ("count", "3", (0,))
    )
    targets = {len(base): subject} if scope == "negative" else None
    original = declared_tags(*base, marker, negative_targets=targets)
    candidate = declared_tags(*base, marker, ("global", f"{extra}zz", ()), negative_targets=targets)
    assert ledger_additive_mismatch(original, candidate) is None


# Attempt 2: binding evidence is compared normalized, and a real change still refuses.


def with_evidence(ledger: RequirementLedger, text: str, evidence: str) -> RequirementLedger:
    return ledger.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"binding_evidence": evidence})
                if item.text == text
                else item
                for item in ledger.requirements
            )
        }
    )


def test_binding_evidence_case_and_space_changes_are_not_silently_folded() -> None:
    base = trusted_ledger(CLEAN, CLEAN_ITEMS)
    original = with_evidence(base, "a red fox", "explicit_agrees")
    drifted = with_evidence(base, "a red fox", "  Explicit_Agrees ")
    assert ledger_additive_mismatch(original, drifted) == "binding_changed"
    assert ledger_mismatch(original, drifted) == "candidate_binding_structure_differs"
    changed = with_evidence(base, "a red fox", "explicit_no_inference")
    assert ledger_additive_mismatch(original, changed) == "binding_changed"
    assert ledger_mismatch(original, changed) == "candidate_binding_structure_differs"


# Attempt 2: a composer that fails, is missing or comes last (F2, F3, F4, F7).


def raising_composer(error: Exception) -> Any:
    def compose(_text: str) -> str:
        raise error

    return compose


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason"),
    [(ValueError("roster failed"), "invalid_output"), (RuntimeError("boom"), "enhancer_failed")],
)
async def test_a_failing_composer_on_the_trusted_caller_path_is_a_recorded_fallback(
    error: Exception, reason: str
) -> None:
    harness = GenHarness(mode="caller_or_vlm")
    result = await harness.run(
        supplied=CALLER, budget=WordTokenizerDouble(), compose=raising_composer(error)
    )
    lineage = result.lineage
    assert result.enhanced_prompt is None
    assert (lineage["reason"], lineage["enhancement_status"]) == (reason, "fallback")
    assert (lineage["verified"], lineage["enhanced_prompt_sha256"]) == (False, None)
    assert lineage["composed_prompt_fits"] is None
    assert harness.calls == [] and harness.entered == 0


@pytest.mark.asyncio
async def test_an_unmeasured_composed_prompt_is_never_recorded_as_fitting() -> None:
    # VLM path without a composer.
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    vlm = await harness.run()
    assert vlm.enhanced_prompt == COLLAR_TEXT
    assert vlm.lineage["composed_prompt_fits"] is False
    assert vlm.lineage["composed_prompt_refusal"] == "composed_prompt_unmeasured"
    assert vlm.lineage["composed_prompt_sha256"] is None
    assert "roster_over_budget" not in vlm.lineage
    # Trusted caller path: no composer, and no budget.
    trusted = GenHarness(mode="caller_supplied")
    for kwargs in ({"compose": None}, {"budget": None, "compose": lambda text: text}):
        result = await trusted.run(supplied=CALLER, **kwargs)
        assert result.enhanced_prompt == CALLER
        assert result.lineage["composed_prompt_fits"] is False, kwargs
        assert result.lineage["composed_prompt_refusal"] == "composed_prompt_unmeasured"
    measured = await trusted.run(supplied=CALLER, compose=lambda text: text)
    assert measured.lineage["composed_prompt_fits"] is True
    assert "composed_prompt_refusal" not in measured.lineage


@pytest.mark.asyncio
async def test_a_failing_composer_leaves_no_accepted_looking_lineage() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS))
    result = await harness.run(compose=raising_composer(ValueError("roster failed")))
    lineage = result.lineage
    assert result.enhanced_prompt is None and lineage["reason"] == "invalid_output"
    assert lineage["verified"] is False and lineage["added_details"] == []
    assert lineage["enhanced_prompt_sha256"] is None
    assert lineage["composed_prompt_fits"] is None and lineage["composed_prompt_sha256"] is None
    # The preservation path measures the composition before it claims verification too.
    proven = GenHarness({REWRITE_STAGE: [rewrite(CLEAN)]})
    result = await proven.run(compose=raising_composer(RuntimeError("boom")))
    assert result.enhanced_prompt is None and result.lineage["verified"] is False
    assert result.lineage["reason"] == "enhancer_failed"


@pytest.mark.asyncio
async def test_a_proven_unchanged_rewrite_is_measured_composed_too() -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(CLEAN)]})
    result = await harness.run(compose=lambda text: f"{text} image roster")
    assert result.lineage["reason"] == "preservation_proven"
    assert result.lineage["composed_prompt_fits"] is True
    assert (
        result.lineage["composed_prompt_sha256"]
        == hashlib.sha256(f"{CLEAN} image roster".encode()).hexdigest()
    )


@pytest.mark.asyncio
async def test_the_duplicate_check_covers_every_supplied_reference_not_only_those_sent() -> None:
    harness = GenHarness(collar_script(bindings=COLLAR_BINDINGS), max_reference_images=1)
    twin = attachment(1)
    result = await harness.run(references=(twin, twin))  # the second never reaches the role
    assert result.lineage["reason"] == "reference_images_duplicate"
    assert harness.calls == [] and harness.entered == 0
    fine = await harness.run(references=(attachment(1), attachment(2)))
    assert fine.enhanced_prompt == COLLAR_TEXT and len(harness.calls[0]["images"]) == 1


# Attempt 2: reference phrasing beyond the compiler grammar (F5).

# Batch 6: the code reads no number word. The code's own tag styles (above) are the only text
# grammar; every other phrasing reaches the code only as the model's own ``image_references``
# statement (the multilingual cases are in ``test_enhancer_image_references.py``).


@pytest.mark.asyncio
async def test_a_stated_reference_refuses_the_candidate_before_any_ledger_call() -> None:
    candidate = "a red fox, twilight, a collar as in the second picture"
    reply = rewrite(candidate, [(2, "the second picture")])
    harness = GenHarness({REWRITE_STAGE: [reply]})
    result = await harness.run(references=(attachment(1), attachment(2)))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_contains_image_index"
    assert result.lineage["image_index_tokens"] == [2]
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


@pytest.mark.asyncio
async def test_a_label_a_trusted_prompt_and_the_original_are_read_by_tag_styles_only() -> None:
    harness = GenHarness(mode="caller_or_vlm")
    trusted = await harness.run(supplied="a fox like <image1>", references=(attachment(1),))
    assert trusted.lineage["reason"] == "candidate_contains_image_index"
    label = await harness.run(references=(attachment(1, "REFERENCE:photo <image2>"),))
    assert label.lineage["reason"] == "reference_label_contains_image_index"
    original = "a fox like image 9"
    ledger = trusted_ledger(original, (("entity", "fox"), ("attribute", "a fox like image 9")))
    plain = await harness.run(original, ledger=ledger)
    assert plain.lineage["reason"] == "original_prompt_image_index_unbound"
    assert harness.calls == [] and harness.entered == 0


# Attempt 2: admission is never wider than execution (F8).


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["caller_or_vlm", "caller_supplied", "vlm", "off"])
async def test_the_legacy_client_refuses_a_generation_pipeline_enhancer_at_admission(
    tmp_path: Path, mode: str
) -> None:

    client, sent = make_client(tmp_path, GenHarness(mode=mode).enhancer)
    async with client:
        for enhanced in (None, "an enhanced one"):
            with pytest.raises(GenerationError) as caught:
                await client.generate("plain", enhanced_prompt=enhanced)
            assert caught.value.code == "enhancer_requires_generation_pipeline"
            assert caught.value.status == 503
    assert sent == []


@pytest.mark.asyncio
async def test_the_legacy_client_still_admits_a_role_mode_enhancer(tmp_path: Path) -> None:

    enhancer = plain_enhancer("caller_supplied")
    assert enhancer.generation_pipeline is False
    client, _sent = make_client(tmp_path, enhancer)
    async with client:
        client._validate_before_admission("plain", "an enhanced one", {})  # no refusal
        refusing, _ = make_client(tmp_path, plain_enhancer("vlm"))
        async with refusing:
            with pytest.raises(GenerationError, match="enhanced_prompt_refused_mode_vlm"):
                refusing._validate_before_admission("plain", "an enhanced one", {})


# Attempt 2: profile tests use the strict project loader (merge note).


def test_the_committed_profiles_load_with_the_strict_loader_and_one_generation_block() -> None:
    for name in ("dev", "linux-h200"):
        text = (ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8")
        raw = yaml.load(text, Loader=UniqueKeySafeLoader)
        assert text.count("\ngeneration_pipeline:") == 1, name
        assert raw["generation_pipeline"]["enhancement"]["mode"] == "off"
    duplicated = (ROOT / "configs/dev.yaml").read_text(encoding="utf-8") + (
        "\ngeneration_pipeline:\n  enhancement: {}\n"
    )
    with pytest.raises(yaml.YAMLError, match="duplicate configuration key"):
        yaml.load(duplicated, Loader=UniqueKeySafeLoader)


# Pre-mortem table: every ENHANCE-WIRING attack has a tracked test or a justified rejection.

PREMORTEM_TABLE: dict[str, str] = {
    "ATK-ENH-UNI-01": "test_vietnamese_tone_mark_spellings_compare_equal",
    "ATK-ENH-UNI-02": "test_additive_rewrites_that_break_an_original_requirement_fall_back",
    "ATK-ENH-NEG-01": "test_property_negations_are_never_added_dropped_or_swapped",
    "ATK-ENH-NEG-02": "test_an_addition_beside_a_negation_or_a_count_is_refused_by_the_ledger",
    "ATK-ENH-NEG-03": "test_an_addition_beside_a_negation_or_a_count_is_refused_by_the_ledger",
    "ATK-ENH-ID-01": "test_a_stated_reference_refuses_the_candidate_before_any_ledger_call",
    "ATK-ENH-ID-02": "test_a_swapped_binding_is_refused_even_when_every_value_is_equal",
    "ATK-ENH-ID-03": "rejected: acceptance is GEN-SELECT-ACCEPT; here the lineage keeps "
    "original_ledger_sha256 and labels additions mandatory=false "
    "(test_a_non_mandatory_addition_is_accepted_and_labelled)",
    "ATK-ENH-CYC-01": "test_a_ledger_call_that_runs_out_of_window_falls_back_and_closes_the_lease",
    "ATK-ENH-CYC-02": "test_caller_or_vlm_prefers_the_caller_prompt_and_never_calls_the_role",
    "ATK-ENH-PROT-01": "test_the_legacy_client_refuses_a_generation_pipeline_enhancer_at_admission",
    "ATK-ENH-PROT-02": "test_an_unmeasured_composed_prompt_is_never_recorded_as_fitting",
    "ATK-ENH-FAIL-01": "test_a_failing_composer_on_the_trusted_caller_path_is_a_recorded_fallback",
    "ATK-ENH-FAIL-02": "test_an_unusable_candidate_ledger_never_accepts_the_candidate",
}


def test_every_premortem_attack_has_a_tracked_test_or_a_justified_rejection() -> None:
    assert sorted(PREMORTEM_TABLE) == sorted(
        f"ATK-ENH-{kind}-{number:02d}"
        for kind, count in (("UNI", 2), ("NEG", 3), ("ID", 3), ("CYC", 2), ("PROT", 2), ("FAIL", 2))
        for number in range(1, count + 1)
    )
    names = globals()
    for attack, target in PREMORTEM_TABLE.items():
        if target.startswith("rejected: "):
            assert "(test_" in target and target.split("(")[-1].rstrip(")") in names, attack
        else:
            assert callable(names.get(target)), (attack, target)
