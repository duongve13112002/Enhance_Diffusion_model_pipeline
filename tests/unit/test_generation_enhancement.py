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
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.config import (
    GenerationEnhancementSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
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
from tests.unit.test_prompt_enhancement_modes import (
    FOX_ITEMS,
    GENERATOR_LIMIT,
    LIMITS,
    ORIGINAL,
    GeneratorTokenizerDouble,
    enhancement_settings,
    reply,
    rewrite,
    tags_ledger,
    trusted_ledger,
)

ROOT = Path(__file__).resolve().parents[2]
IDS = {
    "flux2": "PROMPT_ENHANCER_GEN_FLUX2_V01",
    "qwen_image": "PROMPT_ENHANCER_GEN_QWEN_IMAGE_V01",
    "gemini": "PROMPT_ENHANCER_GEN_GEMINI_V01",
}
COLLAR_TEXT = "a red fox, no hat, twilight, a silver collar"
COLLAR_ITEMS = (*FOX_ITEMS, ("entity", "collar"), ("attribute", "a silver collar"))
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
        "prompt_ids": dict(IDS),
        "max_reference_images": 2,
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
                    content=step, sha256=hashlib.sha256(step.encode()).hexdigest()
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
        )

    async def run(
        self,
        original: str = ORIGINAL,
        *,
        supplied: str | None = None,
        ledger: RequirementLedger | str | None = "default",
        budget: Any = "default",
        references: tuple[InlineImageAttachment, ...] = (),
        family: str | None = "flux2",
        compose: Any = None,
    ) -> EnhancementResult:
        return await self.enhancer.enhance(
            original,
            supplied=supplied,
            ledger=trusted_ledger(original) if ledger == "default" else ledger,  # type: ignore[arg-type]
            budget=GeneratorTokenizerDouble() if budget == "default" else budget,
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
            references=references,
            generator_family=family,
            compose=compose,
        )


def collar_script(candidate: str = COLLAR_TEXT, items: Any = COLLAR_ITEMS) -> dict[str, list[Any]]:
    return {REWRITE_STAGE: [rewrite(candidate)], LEDGER_STAGE: [reply(items)]}


# References reach the VLM, with hashes in the lineage (R-226, Q-2).


@pytest.mark.asyncio
async def test_references_reach_the_rewrite_call_and_their_hashes_enter_the_lineage() -> None:
    refs = tuple(attachment(index) for index in (1, 2, 3))
    harness = GenHarness(collar_script(), max_reference_images=2)
    result = await harness.run(references=refs)
    rewrite_call, ledger_call = harness.calls
    assert rewrite_call["images"] == refs[:2]  # roster order, bounded by the setting
    assert ledger_call["images"] == ()  # the candidate ledger call never carries images
    assert rewrite_call["user_text"] == ORIGINAL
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
        "revision": "V01",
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
    for prompt_id in ("PROMPT_ENHANCER_V06", "PROMPT_ENHANCER_GEN_FLUX2_V02", "", "VLM_BASE_V06"):
        with pytest.raises(VlmPromptError):
            renderer.generation_enhancer_system(prompt_id)
    assert renderer.prompt_enhancer_system()[1].prompt_id == "PROMPT_ENHANCER_V06"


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
    harness = GenHarness(collar_script())
    result = await harness.run()
    lineage = result.lineage
    assert result.enhanced_prompt == COLLAR_TEXT
    assert (lineage["reason"], lineage["verified"]) == ("ledger_additive_verified", True)
    assert lineage["ledger_check"] == "additive"
    assert lineage["added_details"] == [
        {"kind": "attribute", "value": "a silver collar", "mandatory": False},
        {"kind": "entity", "value": "collar", "mandatory": False},
    ]
    assert lineage["original_ledger_sha256"] == trusted_ledger(ORIGINAL).sha256
    assert lineage["candidate_ledger_sha256"] != lineage["original_ledger_sha256"]
    assert (lineage["calls"], lineage["verification_calls"]) == (1, 1)
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_the_additive_check_also_runs_without_any_reference() -> None:
    harness = GenHarness(collar_script())
    result = await harness.run(references=())
    assert result.enhanced_prompt == COLLAR_TEXT and harness.calls[0]["images"] == ()


@pytest.mark.asyncio
async def test_an_identical_rewrite_is_proven_without_a_ledger_call() -> None:
    harness = GenHarness({REWRITE_STAGE: [rewrite(ORIGINAL)]})
    result = await harness.run()
    assert result.enhanced_prompt == ORIGINAL
    assert (result.lineage["reason"], result.lineage["added_details"]) == (
        "preservation_proven",
        [],
    )
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


ADDITIVE_REJECTIONS = {
    "dropped_global": (
        "a red fox, no hat",
        FOX_ITEMS[:3],
        "requirement_dropped",
    ),
    "changed_entity": (
        "a red dog, no hat, twilight",
        (
            ("entity", "dog"),
            ("attribute", "a red dog"),
            ("negative", "no hat"),
            ("global", "twilight"),
        ),
        "requirement_changed",
    ),
    "negation_added": (
        "a red fox, no hat, no collar, twilight",
        (*FOX_ITEMS, ("negative", "no collar")),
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
            ("negative", "no cap"),
            ("global", "twilight"),
        ),
        "negation_added",
    ),
    "identity_added": (
        "a red fox, no hat, twilight, Tom",
        (*FOX_ITEMS, ("identity", "Tom")),
        "identity_added",
    ),
    "foreign_script_added": (
        f"a red fox, no hat, twilight, a s{CYRILLIC_I}lver collar",
        (*FOX_ITEMS, ("entity", "collar"), ("attribute", f"a s{CYRILLIC_I}lver collar")),
        "script_changed",
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ADDITIVE_REJECTIONS))
async def test_additive_rewrites_that_break_an_original_requirement_fall_back(name: str) -> None:
    candidate, items, reason = ADDITIVE_REJECTIONS[name]
    harness = GenHarness(collar_script(candidate, items))
    result = await harness.run()
    lineage = result.lineage
    assert result.enhanced_prompt is None
    assert lineage["reason"] == reason
    assert lineage["rejection_class"] == "ledger_additive_mismatch"
    assert (lineage["enhancement_status"], lineage["verified"]) == ("fallback", False)
    assert lineage["added_details"] == [] and lineage["enhanced_prompt_sha256"] is None
    assert lineage["candidate_ledger_sha256"] is not None
    assert harness.closed == 1


COUNT_ORIGINAL = "three apples, a bowl"
COUNT_ITEMS = (("count", "three apples"), ("entity", "apples"), ("entity", "a bowl"))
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
async def test_a_detail_beside_an_unchanged_count_is_accepted() -> None:
    harness = GenHarness(
        collar_script("three apples, a bowl, a pear", (*COUNT_ITEMS, ("entity", "a pear")))
    )
    result = await harness.run(COUNT_ORIGINAL, ledger=trusted_ledger(COUNT_ORIGINAL, COUNT_ITEMS))
    assert result.enhanced_prompt == "three apples, a bowl, a pear"
    assert result.lineage["added_details"] == [
        {"kind": "entity", "value": "a pear", "mandatory": False}
    ]


@pytest.mark.asyncio
async def test_the_strict_setting_in_the_generation_block_keeps_r187_exactly() -> None:
    harness = GenHarness(collar_script(), ledger_check="strict")
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_requirements_differ"
    assert "rejection_class" not in result.lineage and result.lineage["ledger_check"] == "strict"


def test_the_strict_function_still_rejects_what_the_additive_one_accepts() -> None:
    original = trusted_ledger(ORIGINAL)
    candidate = trusted_ledger(COLLAR_TEXT, COLLAR_ITEMS)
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
        max_atomic_excerpt_units=8,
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
    original = trusted_ledger(text, items)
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


@given(NAME_SETS, st.lists(st.tuples(ADDABLE, WORDS), min_size=1, max_size=3, unique=True))
def test_property_non_mandatory_additions_are_accepted_and_labelled(
    names: list[str], extras: list[tuple[str, str]]
) -> None:
    extras = [(kind, f"{word}zz") for kind, word in extras]
    original = tags_ledger(",".join(f"entity:{name}" for name in names))
    candidate = tags_ledger(
        ",".join([*(f"entity:{name}" for name in names), *(f"{k}:{v}" for k, v in extras)])
    )
    assert ledger_additive_mismatch(original, candidate) is None
    assert set(ledger_added_details(original, candidate)) == set(extras)
    assert ledger_additive_mismatch(candidate, original) is not None  # the reverse drops


@given(NAME_SETS, WORDS)
def test_property_dropping_or_changing_an_original_requirement_is_refused(
    names: list[str], other: str
) -> None:
    original = tags_ledger(",".join(f"entity:{name}" for name in names))
    renamed = tags_ledger(",".join(f"entity:{name}q" for name in names))
    assert ledger_additive_mismatch(original, renamed) == "requirement_changed"
    kept = [f"entity:{name}" for name in names[1:]]
    candidate = tags_ledger(",".join([*kept, f"attribute:{other}zz"]))
    assert ledger_additive_mismatch(original, candidate) == "requirement_dropped"


@given(NAME_SETS, WORDS, WORDS)
def test_property_negations_are_never_added_dropped_or_swapped(
    names: list[str], first: str, second: str
) -> None:
    assume(first != second)
    base = ",".join(f"entity:{name}" for name in names)
    plain = tags_ledger(base)
    negated = tags_ledger(f"{base},negative:no {first}")
    other = tags_ledger(f"{base},negative:no {second}")
    assert ledger_additive_mismatch(plain, negated) == "negation_added"
    assert ledger_additive_mismatch(negated, plain) == "requirement_dropped"
    assert ledger_additive_mismatch(negated, other) == "negation_added"
    assert ledger_additive_mismatch(negated, negated) is None


@given(NAME_SETS, st.integers(1, 9), st.integers(1, 9))
def test_property_counts_are_never_added_dropped_or_changed(
    names: list[str], first: int, second: int
) -> None:
    assume(first != second)
    base = ",".join(f"entity:{name}" for name in names)
    plain = tags_ledger(base)
    counted = tags_ledger(f"{base},count:{first}")
    recounted = tags_ledger(f"{base},count:{second}")
    assert ledger_additive_mismatch(plain, counted) == "count_changed"
    assert ledger_additive_mismatch(counted, plain) == "count_changed"
    assert ledger_additive_mismatch(counted, recounted) == "count_changed"
    assert ledger_additive_mismatch(counted, counted) is None


@given(NAME_SETS, WORDS)
def test_property_a_new_identity_is_never_a_detail(names: list[str], name: str) -> None:
    base = ",".join(f"entity:{item}" for item in names)
    original = tags_ledger(base)
    assert ledger_additive_mismatch(original, tags_ledger(f"{base},identity:{name}zz")) == (
        "identity_added"
    )


INDEX_FORMS = ["image {n}", "<image{n}>", "Picture {n}", "reference #{n}", "img {n}", "IMAGES {n}"]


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
        (f"a red fox, no hat, twilight, image {FULLWIDTH_TWO}", "candidate_contains_image_index"),
        (
            f"a red fox, no hat, twilight, ima{ZERO_WIDTH_SPACE}ge 1",
            "candidate_contains_image_index",
        ),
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
    harness = GenHarness(collar_script(), mode="caller_or_vlm")
    refs = (attachment(1),)
    result = await harness.run(references=refs)
    assert result.enhanced_prompt == COLLAR_TEXT
    assert (result.lineage["mode"], result.lineage["origin"]) == ("caller_or_vlm", "vlm")
    assert harness.calls[0]["images"] == refs


@pytest.mark.asyncio
async def test_a_verified_caller_prompt_uses_one_additive_ledger_call_and_no_rewrite() -> None:
    harness = GenHarness(
        {LEDGER_STAGE: [reply(COLLAR_ITEMS)]},
        mode="caller_or_vlm",
        verify_caller_supplied=True,
    )
    result = await harness.run(supplied=COLLAR_TEXT)
    assert result.enhanced_prompt == COLLAR_TEXT
    assert result.lineage["reason"] == "ledger_additive_verified"
    assert (result.lineage["calls"], result.lineage["verification_calls"]) == (0, 1)
    assert [call["stage"] for call in harness.calls] == [LEDGER_STAGE]
    dropped = GenHarness(
        {LEDGER_STAGE: [reply(FOX_ITEMS[:3])]}, mode="caller_supplied", verify_caller_supplied=True
    )
    refused = await dropped.run(supplied="a red fox, no hat")
    assert refused.enhanced_prompt is None and refused.lineage["reason"] == "requirement_dropped"


@pytest.mark.asyncio
async def test_a_trusted_caller_prompt_with_an_index_token_is_refused() -> None:
    harness = GenHarness(mode="caller_or_vlm")
    result = await harness.run(supplied="a fox as in image 1", references=(attachment(1),))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_contains_image_index"


@pytest.mark.asyncio
async def test_caller_or_vlm_is_admitted_by_the_legacy_generation_client_check(
    tmp_path: Path,
) -> None:
    from tests.unit.test_prompt_enhancement_modes import make_client

    enhancer = GenHarness(mode="caller_or_vlm").enhancer
    client, _sent = make_client(tmp_path, enhancer)
    async with client:
        assert client.enhancement_mode == "caller_or_vlm"
        client._validate_before_admission("plain", "an enhanced one", {})  # no refusal


# Budget on the composed prompt (ATK-ENH-PROT-02).


@pytest.mark.asyncio
async def test_the_budget_is_measured_on_the_composed_prompt() -> None:
    roster = " ".join(f"image{i} shows a thing" for i in range(1, 21))

    def compose(candidate: str) -> str:
        return f"{candidate} {roster}"

    harness = GenHarness(collar_script())
    fits = await harness.run(budget=WordTokenizerDouble(), compose=lambda text: text)
    assert fits.lineage["composed_prompt_fits"] is True
    harness = GenHarness(collar_script())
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

    harness = GenHarness(collar_script())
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
    harness = GenHarness(
        {REWRITE_STAGE: [rewrite(COLLAR_TEXT)], LEDGER_STAGE: [reply((("entity", "fox"),))]}
    )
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
    foreign = trusted_ledger("a blue cat, no dog", (("entity", "cat"), ("negative", "no dog")))
    assert (await harness.run(ledger=foreign)).lineage["reason"] == "ledger_prompt_mismatch"
    assert (await harness.run(budget=None)).lineage["reason"] == (
        "generator_token_budget_unavailable"
    )
    assert harness.calls == []


# Settings: validation, override and refusal (Configuration audit rows).


def dev_payload() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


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
        ({"max_reference_images": 33}, "less than or equal"),
        ({"max_reference_images": True}, "valid integer"),
        (
            {"prompt_ids": {"flux2": IDS["flux2"], "qwen_image": IDS["qwen_image"]}},
            "every generator",
        ),
        ({"prompt_ids": IDS | {"sdxl": "PROMPT_ENHANCER_V06"}}, "every generator"),
        ({"prompt_ids": IDS | {"flux2": "PROMPT_ENHANCER_V06"}}, "not an approved template"),
        ({"prompt_ids": IDS | {"flux2": IDS["qwen_image"]}}, "not an approved template"),
        ({"unknown": 1}, "Extra inputs"),
    ],
)
def test_invalid_enhancement_settings_are_refused(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        generation_settings(**updates)


def test_the_registry_names_one_template_file_per_family() -> None:
    assert {family: ids[-1] for family, ids in GENERATION_ENHANCER_PROMPT_IDS.items()} == IDS
    for family in IDS:
        text = (ROOT / f"prompts/vlm/prompt-enhancer-{family.replace('_', '-')}.md").read_text(
            encoding="utf-8"
        )
        assert text.startswith(f"# {IDS[family]}\n")


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_committed_profiles_declare_enhancement_off_and_keep_their_digest_inputs(name: str) -> None:
    raw = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
    declared = raw["generation_pipeline"]["enhancement"]
    assert declared["mode"] == "off" and declared["prompt_ids"] == IDS
    settings = RuntimeSettings.model_validate(raw)
    assert settings.generation_pipeline is not None
    assert "generation_pipeline" not in settings.model_dump(mode="json")  # digest unchanged


def test_enabling_enhancement_in_the_dev_profile_loads_and_enters_the_dump() -> None:
    settings = RuntimeSettings.model_validate(enabled_payload(max_reference_images=5))
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.enhancement.max_reference_images == 5
    assert "generation_pipeline" in settings.model_dump(mode="json")


def test_references_must_fit_the_enhancer_roles_slot_context() -> None:
    with pytest.raises(ValueError, match="does not fit the enhancer role"):
        RuntimeSettings.model_validate(enabled_payload(max_reference_images=6))
    raw = enabled_payload(max_reference_images=6)
    raw["vision"]["context_size"] = 32768  # a larger slot admits the same request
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
    return raw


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


# Pre-mortem table: every ENHANCE-WIRING attack has a tracked test or a justified rejection.

PREMORTEM_TABLE: dict[str, str] = {
    "ATK-ENH-UNI-01": "test_vietnamese_tone_mark_spellings_compare_equal",
    "ATK-ENH-UNI-02": "test_additive_rewrites_that_break_an_original_requirement_fall_back",
    "ATK-ENH-NEG-01": "test_property_negations_are_never_added_dropped_or_swapped",
    "ATK-ENH-NEG-02": "test_a_dropped_changed_or_added_count_falls_back",
    "ATK-ENH-NEG-03": "test_additive_rewrites_that_break_an_original_requirement_fall_back",
    "ATK-ENH-ID-01": "test_a_vlm_candidate_with_an_index_token_is_refused_before_any_ledger_call",
    "ATK-ENH-ID-02": "test_a_swapped_binding_is_refused_even_when_every_value_is_equal",
    "ATK-ENH-ID-03": "rejected: acceptance is GEN-SELECT-ACCEPT; here the lineage keeps "
    "original_ledger_sha256 and labels additions mandatory=false "
    "(test_a_non_mandatory_addition_is_accepted_and_labelled)",
    "ATK-ENH-CYC-01": "test_a_ledger_call_that_runs_out_of_window_falls_back_and_closes_the_lease",
    "ATK-ENH-CYC-02": "test_caller_or_vlm_prefers_the_caller_prompt_and_never_calls_the_role",
    "ATK-ENH-PROT-01": "test_caller_or_vlm_prefers_the_caller_prompt_and_never_calls_the_role",
    "ATK-ENH-PROT-02": "test_the_budget_is_measured_on_the_composed_prompt",
    "ATK-ENH-FAIL-01": "test_a_generic_service_error_falls_back_without_raising",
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
