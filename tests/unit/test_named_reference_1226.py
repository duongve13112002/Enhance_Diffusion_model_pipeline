"""R-261, R-267. Saved G09/G02 binding shapes, with offline provider doubles."""

import asyncio
import json
import unicodedata
from typing import Any
from unittest.mock import Mock

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.generation_retrieval import build_generation_keyword_set
from image_correction.planner_attribution import attribute_ledger
from image_correction.reference_prompt_compiler import reference_subject
from image_correction.requirement_ledger import RequirementPlannerPayload
from image_correction.requirement_planner import _trusted, merged_repair_drops_bindings
from tests.support.generation_polarity import stated_ledger
from tests.unit.generation_pipeline_doubles import pipeline_settings
from tests.unit.test_generation_pipeline_runtime import (
    context,
    enabled_references,
    references_and_images,
    stages,
    tags_plan,
)
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings
from tests.unit.test_planner_binding_invariants import PROVIDERS, dropped_code, typed_wire
from tests.unit.test_planner_contract_v3 import Item, build, env, planner_service
from tests.unit.test_requirement_planner import invocation

BRIDGE = "mot co gai dung tren cau vang o ba na, troi nang dep"


@pytest.mark.asyncio
async def test_original_keeps_typed_text_and_sent_roster_even_with_glossary() -> None:
    settings = enabled_references(pipeline_settings())
    enhancement = settings.enhancement.model_copy(update={"with_references": "original"})
    runtime, _, _ = stages(settings=settings.model_copy(update={"enhancement": enhancement}))
    glossary = Mock()
    runtime._glossary = glossary
    records, images = references_and_images(1)
    record = records[0].model_copy(update={"subject": "cau vang"})
    outcome = await runtime.prepare_prompt(
        context(BRIDGE, enhanced="image 2"), tags_plan(), (record,), images
    )
    assert outcome.send_references and not outcome.cap_reasons
    assert outcome.generator_prompt.splitlines() == [BRIDGE, "Image 1 shows the cau vang."]
    glossary.render_with_matches.assert_not_called()


def named(text: str, noun: str, name: str, *, denied: bool = False) -> tuple[str, str | None]:
    ledger = build(text, [(noun, "entity", None), (name, "identity", [0])])
    identity = next(row for row in ledger.requirements if row.kind.value == "identity")
    ledger = stated_ledger(ledger, negative_ids={identity.id} if denied else set())
    prompt = env(text)
    found = build_generation_keyword_set(
        ledger, original=prompt, planner_settings=PLANNER, settings=retrieval_settings()
    )
    (candidate,) = found.keywords
    correction = extract_reference_keywords(
        ledger, None, original=prompt, planner_settings=PLANNER, max_keywords=1
    )
    assert correction.requested[0].query == candidate.query
    assert candidate.stated_attributes == ()
    if not denied:
        assert candidate.entity_span_query is None
    return candidate.query, candidate.subject


def test_g09_identity_reaches_store_and_reference() -> None:
    hat = "sombrero nón quai thao"
    assert named(hat, "sombrero", hat) == (hat, hat)
    assert named("sombrero X", "sombrero", "X", denied=True) == ("sombrero", "sombrero")
    ledger = build(hat, [("sombrero", "entity", None), (hat, "identity", [0])])
    assert reference_subject(ledger.requirements, (ledger.requirements[0].id,)) == hat


def test_correction_excludes_a_directly_denied_name() -> None:
    text = "hat X"
    ledger = build(text, [("hat", "entity", None), ("X", "identity", [0])])
    entity, identity = ledger.requirements
    denied = frozenset({identity.id})
    assert reference_subject(ledger.requirements, (entity.id,), excluded=denied) == "hat"


def test_split_of_a_tagged_entity_on_the_merged_path() -> None:
    text = "cup bowl"
    first = typed_wire([(text, "entity", None)])
    first["requirements"][0].update(atomic=False, change_kind="object_add")
    repaired = build(text, [("cup", "entity", None), ("bowl", "entity", None)])
    assert not merged_repair_drops_bindings(
        env(text),
        RequirementPlannerPayload.model_validate(first),
        repaired,
        None,
        edit_instruction=False,
    )


def test_a_name_does_not_move_to_another_noun_or_include_a_property() -> None:
    text = "red boat Đà Nẵng hat"
    ledger = stated_ledger(
        build(
            text,
            [
                ("boat", "entity", None),
                ("hat", "entity", None),
                ("Đà Nẵng", "identity", [0]),
                ("red", "attribute", [0]),
            ],
        )
    )
    selection = build_generation_keyword_set(
        ledger, original=env(text), planner_settings=PLANNER, settings=retrieval_settings()
    )
    assert {row.query: row.subject for row in selection.keywords} == {
        "red boat Đà Nẵng": "boat Đà Nẵng",
        "hat": "hat",
    }
    assert reference_subject(ledger.requirements, [ledger.requirements[2].id]) == "boat Đà Nẵng"


@given(st.sampled_from(["Å", "nón", "狐", "π"]), st.booleans(), st.booleans())
def test_name_uses_exact_union_in_source_order(token: str, prefix: bool, overlap: bool) -> None:
    text = token + " hat" if prefix else "hat " + token
    name = text if overlap else token
    assert named(text, "hat", name) == (text, text)
    decomposed = unicodedata.normalize("NFD", text)
    assert named(decomposed, "hat", name) == (text, text)


def bridge(split: bool) -> dict[str, Any]:
    rows: list[Item] = [
        ("mot co gai", "entity", None),
        ("dung", "event", [0]),
        ("cau vang", "entity", None),
        ("tren cau vang", "relation", [0, 2]),
        ("ba na", "entity", None),
        ("o ba na", "relation", [2, 4]),
        ("troi nang" if split else "troi nang dep", "global", None),
    ]
    if split:
        rows.append(("dep", "global", None))
    body = typed_wire(rows)
    tags = ["object_add", "pose", "object_add", "layout", "identity", "layout", "lighting_or_time"]
    if split:
        tags.append("style")
    for row, tag in zip(body["requirements"], tags, strict=True):
        row["change_kind"] = tag
    body["requirements"][6]["atomic"] = split
    return body


@pytest.mark.parametrize("provider", sorted(PROVIDERS))
def test_g02_split_is_trusted_on_both_repair_paths(provider: str) -> None:
    first, second = bridge(False), bridge(True)
    scripted = PROVIDERS[provider]([json.dumps(first), json.dumps(second)])
    work = invocation(raw=BRIDGE, allow_cloud=True).model_copy(update={"enhanced_prompt": None})
    result = asyncio.run(planner_service(scripted, repair=int(provider == "claude")).plan(work))
    assert _trusted(result.ledger), [item.code for item in result.ledger.diagnostics]
    attribution = attribute_ledger(result.ledger, trusted=_trusted(result.ledger))
    assert attribution.reason_code is None and attribution.cause is None
    assert not dropped_code(result)
    assert not merged_repair_drops_bindings(
        env(BRIDGE),
        RequirementPlannerPayload.model_validate(first),
        result.ledger,
        None,
        edit_instruction=False,
    )


@pytest.mark.parametrize(
    "damage", ["drop", "gap", "kind", "atomic", "missing", "outside", "child", "other_prompt"]
)
def test_repair_split_refused(damage: str) -> None:
    first = bridge(False)
    text = BRIDGE
    if damage == "atomic":
        first["requirements"][6]["atomic"] = True
    if damage == "missing":
        first["requirements"][6].pop("atomic")
    parts: list[Item] = [("troi nang", "global", None), ("dep", "global", None)]
    if damage == "drop":
        parts.pop()
    elif damage == "gap":
        parts[0] = ("troi nan", "global", None)
    elif damage == "kind":
        parts[1] = ("dep", "entity", None)
    elif damage == "outside":
        parts[0] = (", troi nang", "global", None)
    elif damage == "other_prompt":
        text = text.replace("gai", "abc")
    # Isolate the last item so no unrelated obligation can mask a false pass.
    first["requirements"] = first["requirements"][6:]
    repaired = build(text, parts)
    if damage == "child":
        repaired = repaired.model_copy(
            update={
                "requirements": tuple(
                    item.model_copy(update={"model_atomic": False})
                    for item in repaired.requirements
                )
            }
        )
    assert merged_repair_drops_bindings(
        env(BRIDGE),
        RequirementPlannerPayload.model_validate(first),
        repaired,
        None,
        edit_instruction=False,
    )


@given(st.text(alphabet=" \t\u2003+界42", max_size=12), st.booleans())
def test_split_requires_every_nonspace_character(gap: str, atomic: bool) -> None:
    text = "café" + gap + "東京"
    # Keep the first quote in one segment. Sentence breaks prevent binding.
    first = typed_wire([(text, "global", None)])
    first["requirements"][0]["atomic"] = atomic
    repaired = build(text, [("café", "global", None), ("東京", "global", None)])
    dropped = merged_repair_drops_bindings(
        env(text),
        RequirementPlannerPayload.model_validate(first),
        repaired,
        None,
        edit_instruction=False,
    )
    assert dropped == (atomic or bool(gap.strip()))
