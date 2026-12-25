"""Decision 1090: the V04 enhancer is told the referenced names; their looks come from pictures.

CPU contract tests: the VLM client, lease and Claude client are labelled doubles; nothing here is
live inference, and no test says whether a model follows the template.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import claude_escalation
from image_correction.config import load_runtime_settings
from image_correction.prompt_enhancement import REWRITE_STAGE
from image_correction.vlm_prompts import (
    GENERATION_ENHANCER_PROMPT_IDS,
    REFERENCED_NAMES_PROMPT_IDS,
    VlmPromptRenderer,
)
from tests.support.model_text import reading_job
from tests.unit.test_generation_enhancement import (
    CLEAN,
    IDS,
    ITEMS_BY_ORIGINAL,
    ROOT,
    V03_IDS,
    V04_IDS,
    GenHarness,
    attachment,
    collar_script,
    generation_settings,
)
from tests.unit.test_prompt_enhancement_modes import (
    GENERATOR_LIMIT,
    GeneratorTokenizerDouble,
    trusted_ledger,
)

COMMITTED_PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/qwen-image-2-1.example.yaml",
)
# A common word used as a name, a name in Latin script with marks, and names in other scripts.
HAT = "nón quai thao"
NAMES = ("sen", HAT, "下駄", "кокошник", "ชฎา")
HINTS = {"sen": "lotus"}


async def rewrite_call(harness: GenHarness, **kwargs: Any) -> dict[str, Any]:
    await harness.run(**kwargs)
    return harness.calls[0]


def labelled(*names: str) -> tuple[Any, ...]:
    return tuple(attachment(index, name) for index, name in enumerate(names, start=1))


def v04_harness(**updates: Any) -> GenHarness:
    return GenHarness(collar_script(), prompt_ids=dict(V04_IDS), **updates)


@pytest.mark.asyncio
async def test_without_references_the_message_stays_the_plain_prompt() -> None:
    call = await rewrite_call(v04_harness())
    assert call["user_text"] == CLEAN
    assert call["images"] == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", NAMES)
async def test_one_reference_name_is_sent_verbatim(name: str) -> None:
    harness = v04_harness()
    call = await rewrite_call(harness, references=labelled(name))
    assert call["user_text"] == (
        '{"original_prompt":"a red fox, twilight","referenced_names":["' + name + '"]}'
    )
    text, provenance = VlmPromptRenderer(ROOT).generation_enhancer_system(V04_IDS["flux2"])
    assert call["system_text"] == text
    assert provenance.revision == "V04"


@pytest.mark.asyncio
async def test_every_supplied_name_is_sent_once_in_roster_order_beyond_the_image_cap() -> None:
    refs = labelled(HAT, "sen", HAT, "下駄", "sen")
    harness = v04_harness(max_reference_images=1)
    result = await harness.run(references=refs)
    call = harness.calls[0]
    assert json.loads(call["user_text"]) == {
        "original_prompt": CLEAN,
        "referenced_names": [HAT, "sen", "下駄"],
    }
    assert call["images"] == refs[:1]
    assert result.lineage["references_omitted"] == 4


@pytest.mark.asyncio
async def test_a_zero_image_cap_still_sends_the_names() -> None:
    call = await rewrite_call(v04_harness(max_reference_images=0), references=labelled("sen"))
    assert call["images"] == ()
    assert json.loads(call["user_text"])["referenced_names"] == ["sen"]


@pytest.mark.asyncio
@pytest.mark.parametrize("family", sorted(IDS))
async def test_every_family_sends_names_and_glossary_hints_together(family: str) -> None:
    harness = v04_harness()
    await harness.enhancer.enhance(
        CLEAN,
        ledger=trusted_ledger(CLEAN, ITEMS_BY_ORIGINAL[CLEAN]),
        budget=GeneratorTokenizerDouble(),
        generator_identity=GeneratorTokenizerDouble.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="test",
        generator_family=family,
        references=labelled("sen"),
        glossary_hints=HINTS,
    )
    assert json.loads(harness.calls[0]["user_text"]) == {
        "original_prompt": CLEAN,
        "referenced_names": ["sen"],
        "glossary_hints": HINTS,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("ids", [IDS, V03_IDS], ids=["V02", "V03"])
@pytest.mark.parametrize(
    ("hints", "expected"),
    [
        (None, "a red fox, twilight"),
        (HINTS, '{"glossary_hints":{"sen":"lotus"},"original_prompt":"a red fox, twilight"}'),
    ],
    ids=["plain", "glossary"],
)
async def test_an_older_template_gets_its_earlier_request_byte_for_byte(
    ids: dict[str, str], hints: dict[str, str] | None, expected: str
) -> None:
    refs = labelled(HAT, "sen", "sen")
    harness = GenHarness(collar_script(), prompt_ids=dict(ids), max_reference_images=1)
    await harness.enhancer.enhance(
        CLEAN,
        ledger=trusted_ledger(CLEAN, ITEMS_BY_ORIGINAL[CLEAN]),
        budget=GeneratorTokenizerDouble(),
        generator_identity=GeneratorTokenizerDouble.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="test",
        generator_family="flux2",
        references=refs,
        glossary_hints=hints,
    )
    call = harness.calls[0]
    assert call["user_text"].encode() == expected.encode()
    assert call["images"] == refs[:1]


@pytest.mark.asyncio
async def test_a_label_naming_an_image_index_beyond_the_cap_is_refused_only_when_read() -> None:
    refs = labelled("sen", "image 2")
    named = v04_harness(max_reference_images=1)
    result = await named.run(references=refs)
    assert result.lineage["reason"] == "reference_label_contains_image_index"
    assert named.calls == []
    older = GenHarness(collar_script(), max_reference_images=1)
    await older.run(references=refs)
    assert older.calls[0]["user_text"] == CLEAN


@pytest.mark.asyncio
async def test_the_claude_route_sends_the_same_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real Claude attempt over a labelled client double; no provider call."""

    sent: list[dict[str, Any]] = []

    class ClientDouble:
        image_transfers = ()

        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def admission_refusal(self) -> None:
            return None

        async def request_inline_completion(self, **kwargs: Any) -> Any:
            sent.append(kwargs)
            raise TimeoutError

    monkeypatch.setattr(claude_escalation, "ClaudePrimaryRewriteClient", ClientDouble)
    monkeypatch.setattr(
        "image_correction.prompt_enhancement.external_media_permitted", lambda *_a, **_k: True
    )
    harness = v04_harness()
    harness.enhancer._claude_primary = SimpleNamespace(  # type: ignore[assignment]
        controller=SimpleNamespace(model_id="haiku", runtime_revision="test"),
        manifest=None,
        allow_cloud=True,
    )
    with reading_job(CLEAN, allow_cloud=True):
        result = await harness.enhancer.enhance(
            CLEAN,
            ledger=trusted_ledger(CLEAN, ITEMS_BY_ORIGINAL[CLEAN]),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="fixture-job",
            generator_family="flux2",
            references=labelled(HAT),
            allow_cloud=True,
        )
    assert result.lineage["reason"] == "timeout" and harness.calls == []
    assert [item["stage"] for item in sent] == [REWRITE_STAGE]
    assert json.loads(sent[0]["user_text"])["referenced_names"] == [HAT]


_LABELS = st.text(
    alphabet=st.characters(exclude_categories=("Cs", "Cc", "Nd", "No", "Nl")),
    min_size=1,
    max_size=24,
)


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(labels=st.lists(_LABELS, min_size=1, max_size=6), cap=st.integers(0, 3))
def test_the_names_are_the_ordered_unique_labels(labels: list[str], cap: int) -> None:
    harness = v04_harness(max_reference_images=cap)
    result = asyncio.run(harness.run(references=labelled(*labels)))
    if not harness.calls:
        assert result.lineage["reason"] == "reference_label_contains_image_index"
        return
    sent = json.loads(harness.calls[0]["user_text"])
    assert sent["original_prompt"] == CLEAN
    assert sent["referenced_names"] == list(dict.fromkeys(labels))


def test_only_the_v04_templates_take_referenced_names() -> None:
    assert set(V04_IDS.values()) == REFERENCED_NAMES_PROMPT_IDS
    assert {ids[-1] for ids in GENERATION_ENHANCER_PROMPT_IDS.values()} == set(V04_IDS.values())


@pytest.mark.parametrize("family", sorted(IDS))
def test_v04_is_v02_with_the_data_line_and_the_two_reference_lines(family: str) -> None:
    renderer = VlmPromptRenderer(ROOT)
    old = renderer.generation_enhancer_system(IDS[family])[0].split("\n")
    new = renderer.generation_enhancer_system(V04_IDS[family])[0].split("\n")
    assert len(old) == 5 and len(new) == 7
    assert new[1:3] == old[:2]
    assert new[5:] == old[3:]
    assert "referenced_names and glossary_hints" in new[0]
    assert new[3].startswith("referenced_names lists things")
    assert "no shape, colour, material" in new[3]
    assert "no word of your own that says what kind of thing it is" in new[3]
    assert "setting, lighting, composition and pose" in new[4]
    assert "take no clothing, colour or other detail from an attached image" in new[4]
    assert "Never add a count" in new[4]
    assert "taken from the attached reference images" not in "\n".join(new)


def test_the_three_families_share_the_reference_lines_apart_from_rendered_text() -> None:
    renderer = VlmPromptRenderer(ROOT)
    blocks = [
        renderer.generation_enhancer_system(V04_IDS[family])[0].split("\n") for family in V04_IDS
    ]
    assert len({block[0] for block in blocks}) == 1
    assert len({block[3] for block in blocks}) == 1
    assert len({block[4].replace(" new text to render,", "") for block in blocks}) == 1


@pytest.mark.parametrize("name", COMMITTED_PROFILES)
def test_every_committed_profile_loads_and_selects_v04(name: str) -> None:
    pipeline = load_runtime_settings(name, ROOT).settings.generation_pipeline
    assert pipeline is not None
    assert pipeline.enhancement.prompt_ids == V04_IDS


@pytest.mark.parametrize("ids", [IDS, V03_IDS], ids=["V02", "V03"])
def test_an_older_template_stays_selectable(ids: dict[str, str]) -> None:
    assert generation_settings(prompt_ids=dict(ids)).prompt_ids == ids


def test_an_unregistered_template_id_in_a_profile_is_refused() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    ids = raw["generation_pipeline"]["enhancement"]["prompt_ids"]
    with pytest.raises(ValueError, match="not an approved template"):
        generation_settings(prompt_ids=ids | {"flux2": "PROMPT_ENHANCER_GEN_FLUX2_V05"})
