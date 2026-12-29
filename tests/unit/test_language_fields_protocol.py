# ruff: noqa: RUF001
# Exact multilingual and confusable fixture text is intentional.
"""T-LANG-MODEL-FIRST S2: wire-v8, prompt V23, merged template v02, profile key and callers.

``language_fields.mode: off`` renders merged template ``merged_vlm_v11`` (wire-v13 since
``eba0ce82``); ``required`` (``merged_vlm_v12``) is the only mode that renders the new fields.
The profile key is required in every shipped profile, refused when inconsistent, and proven by
its report.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_schema import (
    project_claude_response_schema,
    simplify_claude_v16_planner_schema,
    validate_claude_schema_budget,
)
from image_correction.config import (
    LanguageFieldsSettings,
    RequirementPlannerSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.contracts import PlannerWireRevision
from image_correction.gemini_flash_lite_planner import _project_provider_json_schema
from image_correction.language_fields import (
    LMF_REPORT_KIND,
    LanguageFieldsAuthorityError,
    verify_authority_entries,
)
from image_correction.merged_vlm_contract import (
    MERGED_VLM_TEMPLATE_ID,
    MERGED_VLM_TEMPLATE_ID_V2,
    MergedReplyError,
    MergedVlmLimits,
    build_merged_request,
    render_merged_request,
    template_identity,
    validate_merged_payload,
    validate_merged_plan,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    PLANNER_WIRE_SCHEMA_REVISION,
    project_requirement_planner_wire_schema,
    require_negation_inventories,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    MAX_FIELD_IMAGE_INDEX,
    MAX_LEDGER_TEXT,
    NEGATION_INVENTORY_FIELDS,
    PlannerAttemptKind,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    PLANNER_REQUIRED_PROMPT_REVISION,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.tracked_configs import tracked_configs
from tests.support.vlm_backend_profiles import with_gemini_planner
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.test_language_fields_runtime import reply as runtime_reply
from tests.unit.test_merged_count_noun import LIMITS as COUNT_LIMITS
from tests.unit.test_merged_count_noun import original, reply_payload

ROOT = Path(__file__).resolve().parents[2]
PROMPT = "Şapkasız bir köpek ekle, 3 kuş çiz"
LIMITS = MergedVlmLimits(
    max_concepts_per_call=4, description_max_characters=200, max_reason_characters=200
)


def envelope() -> Any:
    return build_prompt_envelope(
        prompt_id="lang-fields",
        role=PromptRole.ORIGINAL,
        raw_content=PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def render(**kwargs: Any) -> Any:
    return render_requirement_planner_prompt_for_envelopes(
        envelope(),
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        **kwargs,
    )


def planner_raw() -> dict[str, Any]:
    raw: dict[str, Any] = copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["requirement_planner"]
    )
    # Decision 1011: standalone, the planner names its one provider (a profile compiles it).
    raw["planner_provider_id"] = "local"
    return raw


# A non-default value of every ``reviewed_second_reader`` key.
SECOND = {
    "mode": "judge",
    "provider_id": "gemini",
    "role": "prompt_enhancer",
    "require_different_model": True,
    "timeout_seconds": 7.5,
    "max_calls_per_job": 3,
}


def block(**overrides: Any) -> dict[str, Any]:
    if overrides.get("mode") == "required":
        # Test-only C11 e3 keys, required under mode required: no split call.
        overrides = {
            "mixed_span_repair_max_calls": 0,
            "mixed_span_repair_timeout_seconds": 30.0,
            "mixed_span_repair_max_split_items": 64,
            **overrides,
        }
    return {
        "mode": "off",
        "max_quote_characters": 64,
        "authority": [],
        "reviewed_second_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
        },
        "model_text_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
            "max_unbound_rereads": 1,
        },
        "image_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
            "max_unbound_rereads": 1,
        },
        **overrides,
    }


# ---- prompt and wire ---------------------------------------------------------------------------


def test_mode_off_matches_the_default_v30_render_byte_for_byte() -> None:
    default, off = render(), render(language_fields=False)
    assert default == off
    assert off.prompt_revision == PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V54"
    payload = json.loads(off.user_text)
    assert payload["output_schema_revision"] == PLANNER_WIRE_SCHEMA_REVISION
    assert "polarity" not in json.dumps(off.response_schema)
    assert "negation_quote" not in off.system_text


@pytest.mark.parametrize("wire", ["v15", "v16"])
@pytest.mark.parametrize("scoped", [True, False])
def test_predicate_generation_binds_the_complete_inventory_wire(wire: str, scoped: bool) -> None:
    options: dict[str, Any] = {
        "language_fields": True,
        "count_noun": True,
        "relation": True,
        "wire_revision": wire,
        "scoped_generation": scoped,
    }
    baseline = render(**options)
    current = render(predicate_generation=True, **options)
    suffix = {"v15": "_GEN_NEGATIONS_V04", "v16": "_GEN_NEGATIONS_V03"}[wire]
    assert current.prompt_revision == baseline.prompt_revision + suffix
    assert current.inventories and not baseline.inventories
    body = json.loads(current.user_text)
    assert body["output_schema_revision"] == (
        json.loads(baseline.user_text)["output_schema_revision"] + ".generation-negations-3"
    )
    assert current.sha256 != baseline.sha256
    digests = {
        ("v15", False): "ea0b5a134ca093dde9c6db802211c97145588a6ef3af79a0d0b87cdbba85e70f",
        ("v15", True): "21baf6e1bdfb2da8454e8f50d6fcaade1d8659e00c2965e60ff7a992695a7f33",
        ("v16", False): "349869c3fb4adb5a49d06534ce5508646586ae51775109c4f87bc28915aefe2a",
        ("v16", True): "232e992e179099bbad358c84b486d8c22d8088cfefb8234c0fc796439240eabc",
    }
    assert current.sha256 == digests[wire, scoped]
    assert "negation_quote" in baseline.system_text
    assert all(field in current.system_text for field in NEGATION_INVENTORY_FIELDS)
    for branch in current.response_schema["properties"]["requirements"]["items"]["anyOf"]:
        assert "negation_quote" not in branch["properties"]
        assert set(NEGATION_INVENTORY_FIELDS) <= set(branch["required"])
        assert "negation_evidence" not in branch["properties"]
    projected = project_claude_response_schema(current.response_schema)
    if wire == "v16":
        simplify_claude_v16_planner_schema(projected)
    validate_claude_schema_budget(
        projected,
        max_optional_parameters_per_object=claude_settings().max_optional_parameters_per_object,
    )
    assert "negation_complete" in json.dumps(projected)
    assert "negation_complete" in json.dumps(
        _project_provider_json_schema(current.response_schema, {})
    )


def _expanded_kind_cells(branches: list[dict[str, Any]]) -> set[str]:
    return {
        json.dumps(
            {
                **branch,
                "properties": {
                    **branch["properties"],
                    "kind": {"type": "string", "enum": [kind]},
                },
            },
            sort_keys=True,
        )
        for branch in branches
        for kind in branch["properties"]["kind"]["enum"]
    }


@given(
    segments=st.lists(st.integers(0, 100), min_size=1, max_size=8, unique=True),
    wire=st.sampled_from(("v15", "v16")),
)
def test_inventory_projection_only_erases_audited_grammar_keywords(
    segments: list[int], wire: PlannerWireRevision
) -> None:
    schema = project_requirement_planner_wire_schema(
        segments,
        EXCERPT_CHARACTER_PATTERN,
        language_fields=True,
        count_noun=True,
        relation=True,
        wire_revision=wire,
        edit_instruction=False,
    )
    legacy = copy.deepcopy(schema)
    legacy_root = legacy["properties"]
    legacy_items = legacy_root["requirements"]["items"]
    legacy_branches = legacy_items.pop("anyOf")
    singleton = legacy_branches[0]["properties"]["negation_quote"]
    require_negation_inventories(schema)
    root = schema["properties"]
    assert root["source_selectors"] == {"type": "array", "items": {"type": "string"}, "maxItems": 0}
    root["source_selectors"] = legacy_root["source_selectors"]
    branches = root["requirements"]["items"].pop("anyOf")
    for branch in branches:
        properties = branch["properties"]
        assert "enum" not in properties["image_index"]
        properties["image_index"]["enum"] = list(range(1, MAX_FIELD_IMAGE_INDEX + 1))
        assert properties.pop("negation_complete") == {"type": "boolean"}
        assert properties.pop("negation_count") == {"type": "integer"}
        assert properties.pop("negation_quotes") == {"type": "array", "items": {"type": "string"}}
        assert set(NEGATION_INVENTORY_FIELDS) <= set(branch["required"])
        for field in NEGATION_INVENTORY_FIELDS:
            branch["required"].remove(field)
        assert "negation_quote" not in properties
        properties["negation_quote"] = singleton
    assert schema == legacy
    assert _expanded_kind_cells(branches) == _expanded_kind_cells(legacy_branches)


EMPTY_INVENTORY = {"negation_complete": True, "negation_count": 0, "negation_quotes": []}


def test_inventory_reply_shape_cannot_cross_revisions() -> None:
    prompt = "three cups"
    raw = reply_payload(prompt, "three", "cups")
    plan = raw["plan"]
    full = {"contract_version": "5", "stage": "requirement_planning", **plan}
    request = build_merged_request(
        original(prompt),
        (),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=COUNT_LIMITS,
        language_fields=True,
        predicate_generation=True,
    )
    rendered = render_merged_request(request)
    assert rendered.prompt_revision == "merged_vlm_v31"
    assert template_identity(rendered.prompt_revision) == (
        rendered.prompt_revision,
        "50bef41f10ce39d0249c303cd367672ba162b7dcbd7d45f2485d4540918f2179",
    )
    assert template_identity("merged_vlm_v30") == (
        "merged_vlm_v30",
        "6a534d9fa78f1331414c8e201b779700af95f604c21a35825b37c4c63455bbb3",
    )
    assert template_identity("merged_vlm_v29") == (
        "merged_vlm_v29",
        "2b0a1d8370531414f913bf4749c1cefc5a6b714cd09d129232d1520b12d34a05",
    )
    assert template_identity("merged_vlm_v28") == (
        "merged_vlm_v28",
        "6bcece8ac41a25844128b5db037b6de7e3103684c88b469407ac776a223ac3a6",
    )
    assert "generation-negations-3" in rendered.user_text
    assert "negation_complete" in rendered.system_text
    validate_claude_schema_budget(
        project_claude_response_schema(rendered.response_schema),
        max_optional_parameters_per_object=claude_settings().max_optional_parameters_per_object,
    )
    with pytest.raises(ValidationError):
        decode_planner_reply(full, "v15", inventories=True)
    with pytest.raises(MergedReplyError, match="plan_invalid"):
        validate_merged_payload(raw, request, reply_sha256="0" * 64)
    row = plan["requirements"][0]
    row["negation_evidence"] = {"complete": True, "count": 0, "quotes": []}
    with pytest.raises(ValidationError, match="negation_evidence"):
        decode_planner_reply(full, "v15", inventories=True)
    with pytest.raises(MergedReplyError, match="plan_invalid"):
        validate_merged_payload(raw, request, reply_sha256="0" * 64)
    del row["negation_evidence"]
    row.update(EMPTY_INVENTORY)
    evidence = decode_planner_reply(full, "v15", inventories=True).requirements[0].negation_evidence
    assert evidence is not None and (evidence.complete, evidence.count, evidence.quotes) == (
        True,
        0,
        (),
    )
    assert validate_merged_payload(raw, request, reply_sha256="0" * 64).plan
    with pytest.raises(ValidationError):
        decode_planner_reply(full, "v15")
    with pytest.raises(MergedReplyError, match="plan_invalid"):
        validate_merged_plan(plan, language_fields=True)
    for invalid in (
        {"negation_count": 1},
        {"negation_complete": 1},
        {"negation_count": True},
        {"negation_quotes": [""]},
        {"negation_count": 1, "negation_quotes": [b"cue"]},
        {"negation_count": 1, "negation_quotes": ["x" * (MAX_LEDGER_TEXT + 1)]},
        {"negation_quotes": "cue"},
        {"negation_evidence": {"count": 0, "complete": True, "quotes": []}},
        {"negation_quote": "cue"},
    ):
        row.update(invalid)
        with pytest.raises(ValidationError):
            decode_planner_reply(full, "v15", inventories=True)
        with pytest.raises(MergedReplyError, match="plan_invalid"):
            validate_merged_payload(raw, request, reply_sha256="0" * 64)
        for key in invalid:
            del row[key]
        row.update(EMPTY_INVENTORY)
    for field in EMPTY_INVENTORY:
        del row[field]
        with pytest.raises(ValidationError):
            decode_planner_reply(full, "v15", inventories=True)
        with pytest.raises(MergedReplyError, match="plan_invalid"):
            validate_merged_payload(raw, request, reply_sha256="0" * 64)
        row.update(EMPTY_INVENTORY)
    full["source_selectors"] = plan["source_selectors"] = ["not a selector"]
    with pytest.raises(ValidationError, match="source_selectors"):
        decode_planner_reply(full, "v15", inventories=True)
    with pytest.raises(MergedReplyError, match="plan_invalid"):
        validate_merged_payload(raw, request, reply_sha256="0" * 64)


@pytest.mark.parametrize(
    ("change", "path", "error_type"),
    [
        ({"count": -1}, ("negation_evidence", "count"), "greater_than_equal"),
        ({"count": MAX_LEDGER_TEXT + 1}, ("negation_evidence", "count"), "less_than_equal"),
        (
            {"quotes": ["cue"] * (MAX_LEDGER_TEXT + 1)},
            ("negation_evidence", "quotes"),
            "too_long",
        ),
        ({"image_index": 0}, ("image_index",), "greater_than_equal"),
        ({"image_index": MAX_FIELD_IMAGE_INDEX + 1}, ("image_index",), "less_than_equal"),
        ({"image_index": True}, ("image_index",), "int_type"),
    ],
)
def test_inventory_decoder_refuses_each_projected_bound(
    change: dict[str, Any], path: tuple[str, ...], error_type: str
) -> None:
    plan = reply_payload("three cups", "three", "cups")["plan"]
    raw = {"contract_version": "5", "stage": "requirement_planning", **plan}
    row = plan["requirements"][0]
    row.update(EMPTY_INVENTORY)
    decode_planner_reply(raw, "v15", inventories=True)
    if path[0] == "negation_evidence":
        row.update({f"negation_{field}": value for field, value in change.items()})
    else:
        row.update(change)
    with pytest.raises(ValidationError) as caught:
        decode_planner_reply(raw, "v15", inventories=True)
    assert [(error["loc"], error["type"]) for error in caught.value.errors()] == [
        (("requirements", 0, *path), error_type)
    ]


@pytest.mark.parametrize(
    ("mode", "plan", "fields"),
    [("generate", True, False), ("edit", True, True), ("generate", False, True)],
)
def test_inventory_opt_in_keeps_unchecked_edits_and_planless_requests_identical(
    mode: Any, plan: bool, fields: bool
) -> None:
    def request(active: bool) -> Any:
        return render_merged_request(
            build_merged_request(
                envelope(),
                (),
                mode=mode,
                target_family="flux2",
                max_prompt_tokens=512,
                plan_required=plan,
                limits=LIMITS,
                language_fields=fields,
                predicate_generation=active,
            )
        )

    before, after = request(False), request(True)
    assert before == after
    assert "negation_complete" not in after.system_text + after.user_text


@pytest.mark.parametrize("bound", [1, 2])
@pytest.mark.asyncio
async def test_repair_keeps_the_requested_wire_and_checks_each_quote_bound(bound: int) -> None:
    from image_correction.requirement_planner import PlannerProviderKind, RequirementPlannerService
    from tests.unit.test_requirement_planner import ScriptedProvider, invocation

    previous = runtime_reply()
    body = json.loads(previous)
    for row in body["requirements"]:
        cue = row.pop("negation_quote", None)
        row.update(
            negation_complete=True,
            negation_count=int(cue is not None),
            negation_quotes=[] if cue is None else [cue],
        )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [previous, json.dumps(body)])
    service: RequirementPlannerService = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        language_fields_mode="required",
        language_fields_max_quote_characters=bound,
        predicate_generation=True,
    )
    generation = invocation().model_copy(update={"source_image": None, "enhanced_prompt": None})
    result = await service.plan(generation)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.ledger.language_fields is not None
    negative = result.ledger.language_fields.items[3]
    assert negative.negation_evidence is None
    assert (negative.negation_span is not None) == (bound == len("no"))
    assert negative.status == ("ok" if bound == len("no") else "refused")


def test_mode_required_renders_v31_and_wire_v14() -> None:
    rendered = render(language_fields=True)
    assert rendered.prompt_revision == PLANNER_REQUIRED_PROMPT_REVISION == "REQUIREMENT_LEDGER_V54"
    payload = json.loads(rendered.user_text)
    assert payload["output_schema_revision"] == "requirement-planner-wire-v15"
    assert payload["output_schema_sha256"] != json.loads(render().user_text)["output_schema_sha256"]
    assert "negation_quote" in rendered.system_text
    schema = rendered.response_schema
    assert "language" in schema["properties"]
    for branch in schema["properties"]["requirements"]["items"]["anyOf"]:
        assert "polarity" in branch["required"]
    assert rendered.sha256 != render().sha256


def test_wire_v10_adds_only_scalars_so_provider_projections_need_no_new_construct() -> None:
    schema = project_requirement_planner_wire_schema(
        [0], EXCERPT_CHARACTER_PATTERN, language_fields=True
    )
    old = project_requirement_planner_wire_schema([0], EXCERPT_CHARACTER_PATTERN)
    added = set()
    old_names = set().union(
        *(set(b["properties"]) for b in old["properties"]["requirements"]["items"]["anyOf"])
    )
    for new_branch in schema["properties"]["requirements"]["items"]["anyOf"]:
        for name in set(new_branch["properties"]) - old_names:
            added.add(name)
            prop = new_branch["properties"][name]
            assert set(prop) <= {"type", "enum", "const", "pattern", "minimum", "maximum"}, (
                name,
                prop,
            )
            assert prop["type"] in {"string", "integer", "boolean"}
    assert added == {
        "polarity",
        "negation_quote",
        "count_basis",
        "count_value",
        "count_value_high",
        "count_unit",
        "count_quote",
        "image_index",
        "image_index_quote",
        "plain_noun_phrase",
    }
    assert schema["properties"]["language"]["type"] == "array"


# ---- merged template ---------------------------------------------------------------------------


def merged(**kwargs: Any) -> Any:
    return build_merged_request(
        envelope(),
        (),
        mode="edit",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=LIMITS,
        **kwargs,
    )


def test_merged_template_is_v15_under_off_and_v17_under_required() -> None:
    off, on = render_merged_request(merged()), render_merged_request(merged(language_fields=True))
    assert off.prompt_revision == MERGED_VLM_TEMPLATE_ID == "merged_vlm_v26"
    assert on.prompt_revision == MERGED_VLM_TEMPLATE_ID_V2 == "merged_vlm_v27"
    assert "requirement-planner-wire-v15" in off.system_text
    assert "requirement-planner-wire-v15" in on.system_text
    assert "relation_anchor" in on.system_text and "relation_anchor" not in off.system_text
    assert "count_noun_quote" in on.system_text and "count_noun_quote" not in off.system_text
    assert "negation_quote" in on.system_text and "negation_quote" not in off.system_text
    assert off == render_merged_request(merged(language_fields=False))
    assert off.sha256 != on.sha256


def test_a_merged_request_without_a_plan_ignores_the_fields_flag() -> None:
    request = build_merged_request(
        envelope(),
        (),
        mode="edit",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=LIMITS,
        language_fields=True,
    )
    assert render_merged_request(request).prompt_revision == MERGED_VLM_TEMPLATE_ID


def test_a_merged_plan_carries_language_fields_only_under_required() -> None:
    item = {
        "segment": 0,
        "kind": "entity",
        "excerpt": "köpek",
        "polarity": "affirmative",
        "atomic": True,
    }
    plan = {
        "coverage_complete": True,
        "requirements": [item],
        "non_visual": [],
        "source_selectors": [],
        "language": ["tr"],
    }
    assert validate_merged_plan(plan, language_fields=True).language == ("tr",)
    with pytest.raises(MergedReplyError):
        validate_merged_plan(plan)
    with pytest.raises(MergedReplyError):
        validate_merged_plan({"requirements": [item], "non_visual": []})
    bare = {
        "coverage_complete": True,
        "requirements": [{k: v for k, v in item.items() if k != "polarity"}],
        "non_visual": [],
        "source_selectors": [],
    }
    assert validate_merged_plan(bare).requirements[0].polarity is None


# ---- profile key -------------------------------------------------------------------------------


def test_every_shipped_profile_commits_language_fields_off() -> None:
    seen = 0
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        planner = raw.get("requirement_planner") if isinstance(raw, dict) else None
        if not isinstance(planner, dict) or "sqlite_driver" not in planner:
            continue
        seen += 1
        assert planner["language_fields"] == block(), path
    assert seen >= 21


def test_a_non_default_value_of_each_key_reaches_the_settings() -> None:
    raw = planner_raw()
    raw["language_fields"] = block(
        mode="required",
        max_quote_characters=17,
        reviewed_second_reader=SECOND,
    )
    settings = RequirementPlannerSettings.model_validate(raw).language_fields
    assert (settings.mode, settings.max_quote_characters) == ("required", 17)
    reader = settings.reviewed_second_reader
    assert (
        reader.mode,
        reader.provider_id,
        reader.role,
        reader.require_different_model,
        reader.timeout_seconds,
    ) == ("judge", "gemini", "prompt_enhancer", True, 7.5)


def test_a_missing_planner_key_is_refused_not_defaulted() -> None:
    raw = planner_raw()
    del raw["language_fields"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        RequirementPlannerSettings.model_validate(raw)


def entry(**overrides: Any) -> dict[str, Any]:
    return {
        "provider_id": "local",
        "model": "planner-model",
        "report_path": "runs/lmf1/report.json",
        "report_sha256": "0" * 64,
        **overrides,
    }


@pytest.mark.parametrize(
    "key",
    ["mode", "max_quote_characters", "authority", "reviewed_second_reader", "image_reader"],
)
def test_a_missing_leaf_is_refused_not_defaulted(key: str) -> None:
    leaves = block()
    del leaves[key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        LanguageFieldsSettings.model_validate(leaves)


READER = {
    "mode": "judge",
    "provider_id": "claude",
    "role": "planner",
    "require_different_model": True,
    "timeout_seconds": 4.5,
    "max_calls": 3,
    "max_unbound_rereads": 2,
}


def test_a_non_default_value_of_each_image_reader_key_reaches_the_settings() -> None:
    raw = planner_raw()
    raw["language_fields"] = block(mode="required", image_reader=READER)
    reader = RequirementPlannerSettings.model_validate(raw).language_fields.image_reader
    assert (
        reader.mode,
        reader.provider_id,
        reader.role,
        reader.require_different_model,
        reader.timeout_seconds,
        reader.max_calls,
    ) == ("judge", "claude", "planner", True, 4.5, 3)


@pytest.mark.parametrize(
    "key",
    ["mode", "provider_id", "role", "require_different_model", "timeout_seconds", "max_calls"],
)
def test_a_missing_image_reader_key_is_refused_not_defaulted(key: str) -> None:
    reader = {key_: value for key_, value in READER.items() if key_ != key}
    with pytest.raises(ValidationError, match="image_reader must declare every setting"):
        LanguageFieldsSettings.model_validate(block(mode="required", image_reader=reader))


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "maybe"},
        {"mode": True},
        {"role": "sam"},
        {"role": ""},
        {"role": 3},
        {"provider_id": "qwen"},
        {"provider_id": ""},
        {"provider_id": 3},
        {"require_different_model": "yes"},
        {"require_different_model": 1},
        {"timeout_seconds": 0.0},
        {"timeout_seconds": float("inf")},
        {"max_calls": 0},
        {"max_calls": True},
        {"max_calls": 1.5},
        {"extra": 1},
    ],
)
def test_an_invalid_image_reader_value_is_refused(bad: dict[str, Any]) -> None:
    leaves = block(mode="required", image_reader={**READER, **bad})
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(leaves)


def test_an_image_reader_under_mode_off_is_refused_not_kept() -> None:
    with pytest.raises(ValidationError, match=r"image_reader\.mode off"):
        LanguageFieldsSettings.model_validate(block(image_reader=READER))


@pytest.mark.parametrize(
    "leaves",
    [
        block(mode="on"),
        block(mode=False),
        block(max_quote_characters=0),
        block(max_quote_characters=True),
        block(max_quote_characters=1.5),
        block(extra=1),
        block(reviewed_second_reader={"mode": "judge"}),
        block(reviewed_second_reader={**SECOND, "mode": "maybe"}),
        block(reviewed_second_reader={**SECOND, "mode": "off", "timeout_seconds": 0.0}),
        block(reviewed_second_reader={**SECOND, "role": "sam"}),
        block(reviewed_second_reader={**SECOND, "role": 3}),
        block(reviewed_second_reader={**SECOND, "provider_id": "qwen"}),
        block(reviewed_second_reader={**SECOND, "provider_id": None}),
        block(reviewed_second_reader={**SECOND, "require_different_model": "yes"}),
        block(reviewed_second_reader={**SECOND, "require_different_model": 0}),
        block(reviewed_second_reader={**SECOND, "extra": 1}),
        # ``off`` has nothing to list or read: an ignored value is refused, not kept.
        block(reviewed_second_reader={**SECOND, "timeout_seconds": 5.0}),
        block(authority=[entry()]),
    ],
)
def test_an_invalid_or_inconsistent_block_is_refused(leaves: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(leaves)


@pytest.mark.parametrize(
    "bad",
    [
        {"report_path": "/abs/report.json"},
        {"report_path": "../report.json"},
        {"report_path": "C:/report.json"},
        {"report_path": "runs/report.txt"},
        {"report_sha256": "A" * 64},
        {"report_sha256": "0" * 63},
        {"provider_id": "qwen"},
        {"model": ""},
    ],
)
def test_a_bad_authority_entry_is_refused(bad: dict[str, Any]) -> None:
    leaves = block(
        mode="required",
        authority=[entry(**bad)],
        reviewed_second_reader=SECOND,
    )
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(leaves)


@pytest.mark.parametrize(
    "key", ["mode", "provider_id", "role", "require_different_model", "timeout_seconds"]
)
def test_a_missing_second_reader_key_is_refused_not_defaulted(key: str) -> None:
    reader = {key_: value for key_, value in SECOND.items() if key_ != key}
    with pytest.raises(ValidationError, match="reviewed_second_reader must declare every setting"):
        LanguageFieldsSettings.model_validate(block(mode="required", reviewed_second_reader=reader))


def test_a_repeated_authority_identity_is_refused() -> None:
    leaves = block(mode="required", authority=[entry(), entry(report_path="runs/b.json")])
    with pytest.raises(ValidationError, match="repeats an identity"):
        LanguageFieldsSettings.model_validate(leaves)


def test_required_with_a_gemini_chain_member_is_refused_at_load() -> None:
    raw = planner_raw()
    raw["language_fields"] = block(mode="required")
    assert raw["planner_provider_id"] == "local"
    RequirementPlannerSettings.model_validate(raw)  # the local planner is fine
    dev = yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))
    raw = with_gemini_planner(dev)["requirement_planner"]
    raw["language_fields"] = block(mode="required")
    with pytest.raises(ValidationError, match="no Gemini acceptance evidence"):
        RequirementPlannerSettings.model_validate(raw)


def test_the_identity_payload_omits_an_off_block_and_keeps_a_required_one() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert (
        "language_fields" not in runtime_settings_identity_payload(settings)["requirement_planner"]
    )
    raw = settings.requirement_planner.model_dump(mode="python")  # type: ignore[union-attr]
    raw["language_fields"] = block(mode="required")
    changed = settings.model_copy(
        update={"requirement_planner": RequirementPlannerSettings.model_validate(raw)}
    )
    kept = runtime_settings_identity_payload(changed)["requirement_planner"]["language_fields"]
    assert kept["mode"] == "required"


def test_the_service_refuses_an_unknown_mode_and_keeps_the_mode_it_was_given() -> None:
    with pytest.raises(ValueError, match="off or required"):
        make_requirement_planner_service(
            primary=object(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
            language_fields_mode="maybe",
        )


# ---- authority report --------------------------------------------------------------------------


@pytest.fixture
def paths() -> Iterator[ProjectPaths]:
    directory = ROOT / ".tmp" / "lmf-authority-test"
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    try:
        yield ProjectPaths(ROOT)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


# Test-only stand-ins of the active vision pins and of the runtime's Gemini client pin.
GGUF, MMPROJ, PIN = "a" * 64, "b" * 64, "https://pin.test/"
ACTIVE = (GGUF, MMPROJ)


def matching_artifacts(**overrides: Any) -> dict[str, Any]:
    """The ``artifacts`` block of a live 691-style report run on the active weights."""

    return {
        "gguf_path": "models/x.gguf",
        "gguf_sha256_pinned": GGUF,
        "gguf_sha256": GGUF,
        "mmproj_path": "models/x-mmproj.gguf",
        "mmproj_sha256_pinned": MMPROJ,
        "mmproj_sha256": MMPROJ,
        **overrides,
    }


def write_report(**overrides: Any) -> tuple[str, str]:
    report = {
        "kind": LMF_REPORT_KIND,
        "provider_id": "local",
        "model": "planner-model",
        "report_only": False,
        "passed": True,
        "artifacts": matching_artifacts(),
        **overrides,
    }
    data = json.dumps(report).encode()
    location = ".tmp/lmf-authority-test/report.json"
    (ROOT / location).write_bytes(data)
    return location, hashlib.sha256(data).hexdigest()


def verify(
    provider: str,
    model: str,
    location: str,
    digest: str,
    paths: ProjectPaths,
    *,
    local_artifacts: Any = ACTIVE,
    gemini_client_pin: str | None = PIN,
) -> tuple[tuple[str, str], ...]:
    return verify_authority_entries(
        [(provider, model, location, digest)],
        paths,
        local_artifacts=local_artifacts,
        gemini_client_pin=gemini_client_pin,
    )


def test_a_passing_pinned_report_lists_its_identity(paths: ProjectPaths) -> None:
    location, digest = write_report()
    assert verify("local", "planner-model", location, digest, paths) == (
        ("local", "planner-model"),
    )


@pytest.mark.parametrize(
    "artifacts",
    [
        # A swapped GGUF or projector: measured and recorded pin agree, the runtime differs.
        matching_artifacts(gguf_sha256="c" * 64, gguf_sha256_pinned="c" * 64),
        matching_artifacts(mmproj_sha256="c" * 64, mmproj_sha256_pinned="c" * 64),
        # The measured file differs from the report's own recorded pin and from the runtime.
        matching_artifacts(gguf_sha256="c" * 64),
        matching_artifacts(mmproj_sha256="c" * 64),
        # Measured equals the runtime, but the report recorded another pin (inconsistent report).
        matching_artifacts(gguf_sha256_pinned="c" * 64),
        matching_artifacts(mmproj_sha256_pinned="c" * 64),
        # A dry run measured nothing.
        matching_artifacts(gguf_sha256=None),
        matching_artifacts(mmproj_sha256=None),
        {k: v for k, v in matching_artifacts().items() if k != "gguf_sha256"},
        {k: v for k, v in matching_artifacts().items() if k != "mmproj_sha256"},
        "not-a-block",
        None,
    ],
)
def test_a_local_report_off_the_active_weights_refuses(paths: ProjectPaths, artifacts: Any) -> None:
    location, digest = write_report(artifacts=artifacts)
    with pytest.raises(LanguageFieldsAuthorityError):
        verify("local", "planner-model", location, digest, paths)


def test_a_local_report_without_artifacts_or_without_a_local_runtime_refuses(
    paths: ProjectPaths,
) -> None:
    report = {
        "kind": LMF_REPORT_KIND,
        "provider_id": "local",
        "model": "planner-model",
        "report_only": False,
        "passed": True,
    }
    data = json.dumps(report).encode()
    location = ".tmp/lmf-authority-test/report.json"
    (ROOT / location).write_bytes(data)
    with pytest.raises(LanguageFieldsAuthorityError, match="records no artifacts"):
        verify("local", "planner-model", location, hashlib.sha256(data).hexdigest(), paths)
    location, digest = write_report()
    with pytest.raises(LanguageFieldsAuthorityError, match="local vision runtime"):
        verify("local", "planner-model", location, digest, paths, local_artifacts=None)
    # Active pins that are unset never match a measured digest.
    with pytest.raises(LanguageFieldsAuthorityError, match="measured gguf"):
        verify("local", "planner-model", location, digest, paths, local_artifacts=(None, MMPROJ))
    # Unset everywhere (no measurement, no pin, no active pin) is never a match.
    location, digest = write_report(
        artifacts=matching_artifacts(gguf_sha256=None, gguf_sha256_pinned=None)
    )
    with pytest.raises(LanguageFieldsAuthorityError, match="measured gguf"):
        verify("local", "planner-model", location, digest, paths, local_artifacts=(None, MMPROJ))


def test_a_cloud_report_binds_identity_only_and_refuses_local_weight_hashes(
    paths: ProjectPaths,
) -> None:
    cloud = {"provider_id": "claude", "model": "claude-haiku-5-5"}
    location, digest = write_report(**cloud, artifacts=None)
    assert verify("claude", "claude-haiku-5-5", location, digest, paths, local_artifacts=None) == (
        ("claude", "claude-haiku-5-5"),
    )
    for artifacts in (
        matching_artifacts(),
        {"gguf_sha256": None, "gguf_sha256_pinned": GGUF},
        {"mmproj_sha256": MMPROJ},
    ):
        location, digest = write_report(**cloud, artifacts=artifacts)
        with pytest.raises(LanguageFieldsAuthorityError, match="local weight hashes"):
            verify("claude", "claude-haiku-5-5", location, digest, paths)


@pytest.mark.parametrize(
    ("recorded", "runtime", "accepted"),
    [
        (PIN, PIN, True),
        (None, PIN, False),
        ("https://other.test/", PIN, False),
        (PIN, None, False),
        # No pin anywhere is never a match.
        (None, None, False),
    ],
)
def test_a_gemini_entry_needs_the_runtime_client_pin(
    paths: ProjectPaths, recorded: str | None, runtime: str | None, accepted: bool
) -> None:
    extra = {} if recorded is None else {"gemini_client_pin": recorded}
    location, digest = write_report(provider_id="gemini", model="gemini-x", artifacts=None, **extra)
    if accepted:
        assert verify("gemini", "gemini-x", location, digest, paths, gemini_client_pin=runtime) == (
            ("gemini", "gemini-x"),
        )
        return
    with pytest.raises(LanguageFieldsAuthorityError, match="client pin"):
        verify("gemini", "gemini-x", location, digest, paths, gemini_client_pin=runtime)


@pytest.mark.parametrize(
    "overrides",
    [
        {"passed": False},
        {"report_only": True},
        {"kind": "other"},
        {"model": "other-model"},
        {"provider_id": "claude"},
    ],
)
def test_a_failing_or_foreign_report_refuses_the_profile(
    paths: ProjectPaths, overrides: dict[str, Any]
) -> None:
    location, digest = write_report(**overrides)
    with pytest.raises(LanguageFieldsAuthorityError, match="passing LMF-1 report"):
        verify("local", "planner-model", location, digest, paths)


def test_an_edited_missing_or_unreadable_report_refuses_the_profile(paths: ProjectPaths) -> None:
    location, digest = write_report()
    (ROOT / location).write_bytes(b'{"kind": "lmf1-report", "passed": true}')
    with pytest.raises(LanguageFieldsAuthorityError, match="pinned sha256"):
        verify("local", "planner-model", location, digest, paths)
    with pytest.raises(LanguageFieldsAuthorityError, match="not readable"):
        verify("local", "planner-model", ".tmp/lmf-authority-test/none.json", digest, paths)
    (ROOT / location).write_bytes(b"not json")
    with pytest.raises(LanguageFieldsAuthorityError, match="not JSON"):
        verify("local", "planner-model", location, hashlib.sha256(b"not json").hexdigest(), paths)


# ---- every production caller states the mode explicitly ---------------------------------------


def calls(tree: ast.AST, names: set[str]) -> Iterator[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in names:
                yield node


@pytest.mark.parametrize(
    ("names", "keyword"),
    [
        (
            {
                "render_requirement_planner_prompt",
                "render_requirement_planner_prompt_for_envelopes",
            },
            "language_fields",
        ),
        ({"build_merged_request"}, "language_fields"),
        ({"RequirementPlannerService"}, "language_fields_mode"),
    ],
)
def test_no_production_call_relies_on_the_protocol_default(names: set[str], keyword: str) -> None:
    missing = []
    for path in sorted((ROOT / "src" / "image_correction").rglob("*.py")):
        for call in calls(ast.parse(path.read_text("utf-8")), names):
            if keyword not in {item.arg for item in call.keywords}:
                missing.append(f"{path.relative_to(ROOT)}:{call.lineno}")
    assert not missing, missing
