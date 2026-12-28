"""Offline size and identity pins for the generation inventory transport schemas."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_schema import (
    project_claude_response_schema,
    validate_claude_schema_budget,
)
from image_correction.contracts import PlannerWireRevision
from image_correction.gemini_flash_lite_planner import _project_provider_json_schema
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    render_merged_request,
)
from image_correction.merged_vlm_repair import render_merged_repair
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import PlannerAttemptKind, planner_payload_version
from image_correction.requirement_planner import (
    RenderedPlannerPrompt,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.unit.claude_fixtures import client, settings
from tests.unit.test_gemini_flash_lite_planner import FakeModels, provider, response
from tests.unit.test_requirement_planner import invocation


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _schema_nodes(
    schema: dict[str, Any], *, parameter: bool = False
) -> Iterator[tuple[dict[str, Any], bool]]:
    yield schema, parameter
    for node in schema.get("properties", {}).values():
        yield from _schema_nodes(node, parameter=True)
    for node in schema.get("$defs", {}).values():
        yield from _schema_nodes(node)
    if "items" in schema:
        yield from _schema_nodes(schema["items"], parameter=True)
    for keyword in ("anyOf", "oneOf", "allOf", "prefixItems"):
        for node in schema.get(keyword, ()):
            yield from _schema_nodes(node)


def _schema_size(schema: dict[str, Any]) -> tuple[int, int, int]:
    optional = unions = nodes = 0
    for node, parameter in _schema_nodes(schema):
        nodes += 1
        optional += len(node.get("properties", {}).keys() - set(node.get("required", ())))
        unions += parameter and (
            "anyOf" in node
            or "oneOf" in node
            or isinstance(node.get("type"), list)
            or node.get("nullable") is True
        )
    return optional, unions, nodes


def _assert_budget(
    schema: dict[str, Any], max_bytes: int, legacy_size: tuple[int, int, int]
) -> None:
    # Use independent ceilings. A decrease in one dimension cannot buy growth in another.
    actual = _schema_size(schema)
    assert all(value <= limit for value, limit in zip(actual, legacy_size, strict=True)), (
        actual,
        legacy_size,
    )
    assert len(_canonical(schema)) <= max_bytes


def _envelope() -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="gramfix",
        role=PromptRole.ORIGINAL,
        raw_content="A canvas. Avoid: the lid not closed",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _planner(wire: PlannerWireRevision, *, inventories: bool) -> RenderedPlannerPrompt:
    return render_requirement_planner_prompt_for_envelopes(
        _envelope(),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision=wire,
        predicate_generation=inventories,
    )


@pytest.mark.parametrize(
    ("wire", "max_bytes", "legacy_size", "legacy_schema", "legacy_request", "new_schema"),
    [
        (
            "v15",
            4154,
            (24, 2, 66),
            "c556eddb5372173d7afbf000144fa359f7f0626aa2ba148c1328753373cc806f",
            "4e31e3c2b058fb5e37c489c2652f9e01fcfb989f478df59c52eb5c4a9b2694ab",
            "dcf2a5ccf7bb3880b7ea3f4cec53134d19ea6048b47e3674576978180732ddb6",
        ),
        (
            "v16",
            3356,
            (24, 2, 76),
            "1f4d29d7399230ef7b349af86209c90a1e9027a7edcb6daebdddd36b91f51899",
            "86821a48f9a0171baaf34520a237202aee5b35ab0eda7dceac62d464b3b7f149",
            "f96c7cb7f81d42bbdc75dc5c9f2b6c12c5a072165590c0a96f298add73217291",
        ),
    ],
)
def test_claude_size_and_legacy_bytes_at_request_preparation(
    tmp_path: Path,
    wire: PlannerWireRevision,
    max_bytes: int,
    legacy_size: tuple[int, int, int],
    legacy_schema: str,
    legacy_request: str,
    new_schema: str,
) -> None:
    transport, _, factory = client(tmp_path)
    kwargs_by_inventory = {}
    for inventories in (False, True):
        rendered = _planner(wire, inventories=inventories)
        stage = ClaudeStageRequest(
            "planner",
            "gramfix-normal",
            rendered.prompt_revision,
            rendered.system_text,
            rendered.user_text,
            rendered.response_schema,
            planner_payload_version=planner_payload_version(wire),
        )
        kwargs, _ = transport.prepare(stage)
        kwargs_by_inventory[inventories] = kwargs
    legacy = kwargs_by_inventory[False]
    assert _sha256(legacy) == legacy_request
    assert _sha256(legacy["output_config"]["format"]["schema"]) == legacy_schema
    assert _schema_size(legacy["output_config"]["format"]["schema"]) == legacy_size
    active = kwargs_by_inventory[True]
    body = json.loads(active["messages"][0]["content"][0]["text"])
    assert body["output_schema_sha256"] == new_schema
    active_wire = active["output_config"]["format"]["schema"]
    _assert_budget(active_wire, max_bytes, legacy_size)
    if wire == "v16":
        assert _sha256(active_wire) == (
            "fc9b509b36f00780a6a27b2d194e6379f0005623e29ddb95ac12d7290e1e9feb"
        )
    assert not factory.calls


@pytest.mark.parametrize(
    ("wire", "max_bytes", "legacy_size", "legacy_schema"),
    [
        (
            "v15",
            4533,
            (24, 2, 66),
            "7c30ad91e95a74f8e1e9b81110ee248e03225d44ce0582b929878779b082cb32",
        ),
        (
            "v16",
            15567,
            (92, 6, 232),
            "5e1f661011d2b437f332716620cdc820f7755a0ceb28e5c5f4a2c44b8e45f886",
        ),
    ],
)
@pytest.mark.asyncio
async def test_gemini_size_at_sdk_boundary(
    wire: PlannerWireRevision, max_bytes: int, legacy_size: tuple[int, int, int], legacy_schema: str
) -> None:
    models = FakeModels(response())
    transport, _, _ = provider(models)
    work = invocation(allow_cloud=True).model_copy(
        update={"original_prompt": _envelope(), "source_image": None, "enhanced_prompt": None}
    )
    for inventories in (False, True):
        await transport.complete(
            invocation=work,
            prompt=_planner(wire, inventories=inventories),
            attempt=PlannerAttemptKind.NORMAL,
        )
    legacy, active = (call["config"].response_json_schema for call in models.calls)
    assert _sha256(legacy) == legacy_schema
    if wire == "v15":
        # The generic legacy SDK schema has no language fields. Profile validation
        # currently rules out required language fields on Gemini. Compare that
        # inventory projection with its language-matched singleton schema.
        assert _schema_size(legacy) == (4, 3, 52)
        legacy = _project_provider_json_schema(
            _planner(wire, inventories=False).response_schema, {}
        )
    assert _schema_size(legacy) == legacy_size
    _assert_budget(active, max_bytes, legacy_size)
    assert (
        "negation_complete" in active["properties"]["requirements"]["items"]["anyOf"][0]["required"]
    )


def test_merged_claude_and_its_repair_share_the_bounded_inventory_schema() -> None:
    for inventories in (False, True):
        merged = render_merged_request(
            build_merged_request(
                _envelope(),
                (RetrievedConcept("canvas", "Canvas", "A blank canvas."),),
                mode="generate",
                target_family="flux2",
                max_prompt_tokens=512,
                plan_required=True,
                language_fields=True,
                predicate_generation=inventories,
                limits=MergedVlmLimits(
                    max_concepts_per_call=8, description_max_characters=40, max_reason_characters=60
                ),
            )
        )
        normal = project_claude_response_schema(merged.response_schema)
        repair = render_merged_repair(merged, previous_reply="{}", issue_codes=("plan_invalid",))
        repair_schema = project_claude_response_schema(repair.base.response_schema)
        validate_claude_schema_budget(
            normal, max_optional_parameters_per_object=settings().max_optional_parameters_per_object
        )
        assert normal == repair_schema
        if inventories:
            _assert_budget(normal, 6045, (24, 3, 95))
            assert merged.response_schema_sha256 == (
                "61db743bf7e81f882175d40f1bce7be19e4c862b7a5b468a2b8cffbc9a3c8dd8"
            )
            assert (
                repair.sha256 == "de6064c9dde2e6859b49fb951c99674ace890a50228d2b575af65fe21ea385d3"
            )
        else:
            assert _schema_size(normal) == (24, 3, 95)
            assert _sha256(normal) == (
                "fd1989a368931bf88b0934dbea77ce08c3ea0131c75bf9c13ba52b17fbd5c51c"
            )
            assert (
                merged.sha256 == "503000b8ca937d23fbb603744425ced012ad8c3a43adb03d1430130c5edc0e86"
            )
            assert (
                repair.sha256 == "d5acda00755fa4ee4a8e7bd9d6cda3ce4d00c851baefdb41c3a5e022a3a2ab80"
            )
