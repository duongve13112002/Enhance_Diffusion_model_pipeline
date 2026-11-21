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
from pydantic import ValidationError

from image_correction.config import (
    LanguageFieldsSettings,
    RequirementPlannerSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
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
    validate_merged_plan,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    PLANNER_WIRE_SCHEMA_REVISION,
    PLANNER_WIRE_SCHEMA_REVISION_V13,
    project_requirement_planner_wire_schema,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.tracked_configs import tracked_configs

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
    return copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["requirement_planner"]
    )


# A non-default value of every ``reviewed_second_reader`` key.
SECOND = {
    "mode": "judge",
    "provider_id": "gemini",
    "role": "prompt_enhancer",
    "require_different_model": True,
    "timeout_seconds": 7.5,
}


def block(**overrides: Any) -> dict[str, Any]:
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
        },
        "image_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
        },
        **overrides,
    }


# ---- prompt and wire ---------------------------------------------------------------------------


def test_mode_off_renders_the_shipped_v22_protocol_byte_for_byte() -> None:
    default, off = render(), render(language_fields=False)
    assert default == off
    assert off.prompt_revision == PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V27"
    payload = json.loads(off.user_text)
    assert payload["output_schema_revision"] == PLANNER_WIRE_SCHEMA_REVISION
    assert "polarity" not in json.dumps(off.response_schema)
    assert "negation_quote" not in off.system_text


def test_mode_required_renders_v23_and_wire_v10() -> None:
    rendered = render(language_fields=True)
    assert rendered.prompt_revision == PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V27"
    payload = json.loads(rendered.user_text)
    assert payload["output_schema_revision"] == PLANNER_WIRE_SCHEMA_REVISION_V13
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


def test_merged_template_is_v01_under_off_and_v02_under_required() -> None:
    off, on = render_merged_request(merged()), render_merged_request(merged(language_fields=True))
    # Decision-638 re-pin: eba0ce82 (decisions 628-633) moved v03/v06 to v09/v10 and both modes
    # to planner wire v13; ae6a52c2 (decision 628) moved them to v11/v12. The mode split stays.
    assert off.prompt_revision == MERGED_VLM_TEMPLATE_ID == "merged_vlm_v11"
    assert on.prompt_revision == MERGED_VLM_TEMPLATE_ID_V2 == "merged_vlm_v12"
    assert "requirement-planner-wire-v13" in off.system_text
    assert "requirement-planner-wire-v13" in on.system_text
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
    plan = {"coverage_complete": True, "requirements": [item], "non_visual": [], "language": ["tr"]}
    assert validate_merged_plan(plan, language_fields=True).language == ("tr",)
    with pytest.raises(MergedReplyError):
        validate_merged_plan(plan)
    with pytest.raises(MergedReplyError):
        validate_merged_plan({"requirements": [item], "non_visual": []})
    bare = {
        "coverage_complete": True,
        "requirements": [{k: v for k, v in item.items() if k != "polarity"}],
        "non_visual": [],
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
    assert "gemini" not in [member["member"] for member in raw["chain"]]
    RequirementPlannerSettings.model_validate(raw)  # a local chain is fine
    gemini = yaml.safe_load(
        (ROOT / "configs/r1-gemini-planner-e2e.example.yaml").read_text("utf-8")
    )
    raw = copy.deepcopy(gemini["requirement_planner"])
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


def write_report(**overrides: Any) -> tuple[str, str]:
    report = {
        "kind": LMF_REPORT_KIND,
        "provider_id": "local",
        "model": "planner-model",
        "report_only": False,
        "passed": True,
        **overrides,
    }
    data = json.dumps(report).encode()
    location = ".tmp/lmf-authority-test/report.json"
    (ROOT / location).write_bytes(data)
    return location, hashlib.sha256(data).hexdigest()


def test_a_passing_pinned_report_lists_its_identity(paths: ProjectPaths) -> None:
    location, digest = write_report()
    assert verify_authority_entries([("local", "planner-model", location, digest)], paths) == (
        ("local", "planner-model"),
    )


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
    with pytest.raises(LanguageFieldsAuthorityError):
        verify_authority_entries([("local", "planner-model", location, digest)], paths)


def test_an_edited_missing_or_unreadable_report_refuses_the_profile(paths: ProjectPaths) -> None:
    location, digest = write_report()
    (ROOT / location).write_bytes(b'{"kind": "lmf1-report", "passed": true}')
    with pytest.raises(LanguageFieldsAuthorityError, match="pinned sha256"):
        verify_authority_entries([("local", "planner-model", location, digest)], paths)
    with pytest.raises(LanguageFieldsAuthorityError, match="not readable"):
        verify_authority_entries(
            [("local", "planner-model", ".tmp/lmf-authority-test/none.json", digest)], paths
        )
    (ROOT / location).write_bytes(b"not json")
    with pytest.raises(LanguageFieldsAuthorityError, match="not JSON"):
        verify_authority_entries(
            [("local", "planner-model", location, hashlib.sha256(b"not json").hexdigest())], paths
        )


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
