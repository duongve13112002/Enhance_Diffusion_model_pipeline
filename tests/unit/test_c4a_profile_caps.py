"""C4a CPU profile-schema and bounded file-reader witnesses; never provider calls."""

from __future__ import annotations

import copy
import importlib
import os
from pathlib import Path
from typing import Annotated, Any, get_origin

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, TypeAdapter, ValidationError

from image_correction.claude_settings import ClaudeNamedEscalationRoleLimits
from image_correction.config import OpenAIImagesEditorSettings, RuntimeSettings
from image_correction.test_ui.settings import UiSettings
from tests.support.le_cap_inventory import load as load_cap_inventory

ROOT = Path(__file__).resolve().parents[2]
# Decision 744 closeout fixtures are tracked profiles, never local configuration.
CLOSE_CASES = (
    (6, "config", "ManagedServiceApiSettings", "bind_host", "dev.yaml", "segmentation.service"),
    (
        9,
        "config",
        "VisionServiceSettings",
        "bind_host",
        "services/vlm-attached-sglang.example.yaml",
        "vision.service",
    ),
    (26, "config", "RequirementPlannerSettings", "provider", "dev.yaml", "requirement_planner"),
    (
        37,
        "config",
        "ManagedEmbeddingApiSettings",
        "bind_host",
        "services/embedding.example.yaml",
        "embedding.api",
    ),
    (
        38,
        "config",
        "DinoApiSettings",
        "bind_host",
        "services/dino-dev-8gb.example.yaml",
        "dino.api",
    ),
    (
        42,
        "config",
        "OcrApiSettings",
        "bind_host",
        "services/ocr-paddle-cpu.example.yaml",
        "ocr.api",
    ),
    (43, "config", "OcrVlmSettings", "base_url", "services/ocr-vlm-8gb.example.yaml", "ocr.vlm"),
    (48, "config", "KnowledgeApiSettings", "bind_host", "dev.yaml", "knowledge.api"),
    (57, "config", "CorrectionServiceSettings", "bind_host", "dev.yaml", "correction.service"),
    (
        60,
        "config",
        "CountVerifierQualificationSettings",
        "report_path",
        "dev.yaml",
        "count_verification.qualification",
    ),
    (
        64,
        "config",
        "CorrectionReferenceKnowledgeSettings",
        "base_url",
        "overlays/demo-8gb-edit-flow.yaml",
        "correction.references.knowledge",
    ),
    (
        82,
        "claude_settings",
        "ClaudeUsdBudget",
        "time_zone",
        "dev.yaml",
        "claude.escalation.budget.usd",
    ),
    (
        88,
        "gemini_vlm_settings",
        "GeminiUsdBudget",
        "time_zone",
        "overlays/gemini-edit-vlm.example.yaml",
        "gemini_vlm.usd",
    ),
)


def _close_payload(file: str, path: str) -> dict[str, Any]:
    from image_correction.config import MAX_CONFIG_BYTES

    with (ROOT / "configs" / file).open("rb") as stream:
        content = stream.read(MAX_CONFIG_BYTES + 1)
    assert len(content) <= MAX_CONFIG_BYTES
    block = _block(yaml.safe_load(content), path)
    if path == "requirement_planner":
        # Decision 1011: the loader compiles ``planner_provider_id`` from the role binding; a
        # block validated alone states it (the dev profile's planner backend is local).
        block["planner_provider_id"] = "local"
    return block


@pytest.mark.parametrize("row,module,name,field,file,path", CLOSE_CASES, ids=lambda x: str(x))
def test_close_profile_override(
    row: int, module: str, name: str, field: str, file: str, path: str
) -> None:
    from datetime import datetime, timedelta

    schema = _schema(module, name)
    raw = _close_payload(file, path)
    baseline = schema.model_validate(raw)
    if field == "bind_host":
        value = "::1"
    elif field == "base_url":
        value = raw[field].replace("127.0.0.1", "127.0.0.2")
    elif field == "time_zone":
        value = "Etc/GMT-1"
    elif field == "report_path":
        value = "runs/" + LONG_PATH + "/qualification.json"
        assert len(value) > 512
        raw["report_sha256"] = "a" * 64
    else:
        assert row == 26
        value = "planner-closeout-choice"
    raw[field] = value
    changed = schema.model_validate(raw)
    assert getattr(changed, field) == value != getattr(baseline, field)
    assert changed.model_dump()[field] == value
    if field == "time_zone":
        consumer = importlib.import_module(
            "image_correction." + ("claude_usd_budget" if row == 82 else "gemini_vlm_usd")
        )
        assert datetime(
            2026, 11, 26, tzinfo=consumer.resolve_time_zone(value)
        ).utcoffset() == timedelta(hours=1)
    if row == 26:
        # The selected role and descriptor must agree; exercise the real selector offline.
        document = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
        old = document["vlm"]["roles"]["planner"]
        descriptor = copy.deepcopy(document["vlm"]["providers"][old])
        descriptor["provider_id"] = value
        document["vlm"]["providers"][value] = descriptor
        document["vlm"]["roles"]["planner"] = value
        document["requirement_planner"]["provider"] = value
        settings = RuntimeSettings.model_validate(document)
        assert settings.vlm is not None
        assert settings.vlm.descriptor("planner").provider_id == value


@pytest.mark.parametrize("row,module,name,field,file,path", CLOSE_CASES, ids=lambda x: str(x))
@pytest.mark.parametrize("invalid", [False, True], ids=["missing", "invalid"])
def test_close_profile_refusal(
    row: int, module: str, name: str, field: str, file: str, path: str, invalid: bool
) -> None:
    schema = _schema(module, name)
    raw = _close_payload(file, path)
    schema.model_validate(raw)
    if invalid:
        raw[field] = 123
    else:
        del raw[field]
    with pytest.raises(ValidationError):
        schema.model_validate(raw)


@pytest.mark.parametrize("row,module,name,field,file,path", CLOSE_CASES, ids=lambda x: str(x))
def test_close_profile_has_no_source_ceiling(
    row: int, module: str, name: str, field: str, file: str, path: str
) -> None:
    from typing import Literal, get_args

    metadata = _schema(module, name).model_fields[field]
    assert metadata.is_required()
    assert get_origin(metadata.annotation) is not Literal
    assert not any(get_origin(arg) is Literal for arg in get_args(metadata.annotation))
    for constraint in metadata.metadata:
        assert all(getattr(constraint, cap, None) is None for cap in ("max_length", "le", "lt"))


@pytest.mark.parametrize("row", [43, 64])
def test_close_url_refuses_http_client_parser_overflow(row: int) -> None:
    from httpx import URL, InvalidURL
    from httpx._urlparse import MAX_URL_LENGTH

    _, module, name, field, file, path = next(case for case in CLOSE_CASES if case[0] == row)
    raw = _close_payload(file, path)
    raw[field] = "https://" + "host" * (MAX_URL_LENGTH // 4) + ":443"
    raw["allow_remote_endpoint"] = True
    with pytest.raises(InvalidURL, match="URL too long"):
        URL(raw[field])
    with pytest.raises(ValidationError, match=r"HTTP client.*URL too long"):
        _schema(module, name).model_validate(raw)


def test_close_qualification_profile_round_trip_preserves_identity() -> None:
    from image_correction.config import (
        runtime_settings_identity_payload,
        runtime_settings_profile_payload,
    )

    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    settings = RuntimeSettings.model_validate(raw)
    assert settings.model_dump()["count_verification"]["qualification"]["report_path"] is None
    assert (
        "report_path"
        not in runtime_settings_identity_payload(settings)["count_verification"]["qualification"]
    )
    payload = runtime_settings_profile_payload(settings)
    count_verification = payload["count_verification"]
    assert isinstance(count_verification, dict)
    assert count_verification["qualification"]["report_path"] is None
    rebuilt = RuntimeSettings.model_validate(payload)
    assert runtime_settings_identity_payload(settings) == runtime_settings_identity_payload(rebuilt)
    del count_verification["qualification"]["report_path"]
    with pytest.raises(ValidationError, match="report_path"):
        RuntimeSettings.model_validate(payload)
    raw["count_verification"]["use"] = "attest"
    raw["count_verification"]["qualification"].update(
        report_path="runs/count/explicit-report.json", report_sha256="a" * 64
    )
    attesting = RuntimeSettings.model_validate(raw)
    identity = runtime_settings_identity_payload(attesting)
    assert (
        identity["count_verification"]["qualification"]["report_path"]
        == "runs/count/explicit-report.json"
    )
    assert identity["count_verification"]["qualification"]["report_sha256"] == "a" * 64


@pytest.mark.parametrize("row", [82, 88])
def test_close_long_time_zone_reaches_real_resolver(row: int, tmp_path: Path) -> None:
    from datetime import datetime, timedelta
    from importlib.resources import files
    from zoneinfo import TZPATH, ZoneInfo, reset_tzpath

    _, module, name, field, file, path = next(case for case in CLOSE_CASES if case[0] == row)
    # A labelled, test-owned installed zone: valid TZif data, no network or OS mutation.
    key = "C4aTest/" + "zone" * 20
    target = tmp_path / key
    target.parent.mkdir()
    target.write_bytes(files("tzdata.zoneinfo").joinpath("UTC").read_bytes())
    assert len(key) > 64
    raw = _close_payload(file, path)
    raw[field] = key
    changed = _schema(module, name).model_validate(raw)
    consumer = importlib.import_module(
        "image_correction." + ("claude_usd_budget" if row == 82 else "gemini_vlm_usd")
    )
    try:
        reset_tzpath([str(tmp_path)])
        zone = consumer.resolve_time_zone(getattr(changed, field))
        assert zone.key == key
        assert datetime(2026, 11, 26, tzinfo=zone).utcoffset() == timedelta(0)
    finally:
        reset_tzpath(TZPATH)
        ZoneInfo.clear_cache(only_keys=[key])


# Test-only sizes: cross each removed width without creating a file at the declared path.
LONG_PART = "a" * 520
LONG_PATH = "/".join(["segment"] * 75)
CASES = (
    ("config", "GpuSharingSettings", "lease_directory", "sharing", ".tmp/" + LONG_PATH),
    (
        "config",
        "GpuSharingSettings",
        "host_service_set",
        "sharing",
        "configs/hosts/" + LONG_PART + ".yaml",
    ),
    ("config", "GpuLeaseSettings", "lease_directory", "vision.gpu_lease", ".tmp/" + LONG_PATH),
    (
        "config",
        "GpuLeaseSettings",
        "host_service_set",
        "vision.gpu_lease",
        "configs/hosts/" + LONG_PART + ".yaml",
    ),
    (
        "config",
        "VisionReasoningEvidenceSettings",
        "output_directory",
        "vision.reasoning_evidence",
        "runs/" + LONG_PATH,
    ),
    (
        "config",
        "PlannerSchemaFailureCaptureSettings",
        "directory",
        "requirement_planner.schema_failure_capture",
        "runs/" + LONG_PATH,
    ),
    ("config", "VlmDiagnosticSettings", "api_key_file", "vlm_diagnostic", ".secrets/" + LONG_PART),
    (
        "config",
        "VlmDiagnosticSettings",
        "call_ledger_path",
        "vlm_diagnostic",
        ".tmp/" + LONG_PATH + ".sqlite3",
    ),
    (
        "config",
        "VlmDiagnosticSettings",
        "evidence_directory",
        "vlm_diagnostic",
        "runs/" + LONG_PATH,
    ),
    ("claude_settings", "ClaudeNamedEscalationRoleLimits", "merged_vlm", "named_roles", 2**63),
    ("claude_settings", "ClaudeNamedEscalationRoleLimits", "sam_concept", "named_roles", 2**63),
    (
        "claude_settings",
        "ClaudeNamedEscalationRoleLimits",
        "prompt_enhancement_primary",
        "named_roles",
        2**63,
    ),
    (
        "claude_settings",
        "ClaudeNamedEscalationRoleLimits",
        "reference_verify_primary",
        "named_roles",
        2**63,
    ),
    (
        "claude_settings",
        "ClaudeLedgerSettings",
        "path",
        "claude.ledger",
        "runs/" + LONG_PATH + ".sqlite3",
    ),
    (
        "claude_settings",
        "ClaudeNamedSamConcept",
        "job_manifest_path",
        "named_sam",
        "configs/" + LONG_PATH + ".json",
    ),
    (
        "claude_settings",
        "ClaudeEscalationSettings",
        "disagreement_directory",
        "claude.escalation",
        "runs/" + LONG_PATH,
    ),
    ("claude_settings", "ClaudeSettings", "api_key_file", "claude", ".secrets/" + LONG_PART),
    (
        "claude_settings",
        "ClaudeSettings",
        "capability_snapshot_path",
        "claude",
        "configs/" + LONG_PATH + ".json",
    ),
    ("claude_settings", "ClaudeSettings", "evidence_directory", "claude", "runs/" + LONG_PATH),
    (
        "gemini_vlm_settings",
        "GeminiVlmLedgerSettings",
        "path",
        "gemini_vlm.ledger",
        "runs/" + LONG_PATH + ".sqlite3",
    ),
    (
        "gemini_vlm_settings",
        "GeminiVlmSettings",
        "api_key_file",
        "gemini_vlm",
        ".secrets/" + LONG_PART,
    ),
    (
        "endpoint_settings",
        "EndpointEntry",
        "url",
        "vision.endpoints.0",
        "http://127.0.0.1/" + "a" * 2050,
    ),
)


@pytest.fixture(scope="module")
def profiles() -> dict[str, Any]:
    dev = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/gemini-vlm.example.yaml").read_text(encoding="utf-8")
    )
    # Test-owned blocks exercise optional profile schemas without enabling them in dev.
    return {
        **dev,
        "gemini_vlm": overlay["gemini_vlm"],
        "sharing": {"mode": "host_lease", **dev["vision"]["gpu_lease"]},
        "named_roles": {
            "merged_vlm": 0,
            "sam_concept": 0,
            # Decision 755: the added named primary ceilings and the partition flag are required.
            "prompt_enhancement_primary": 0,
            "reference_verify_primary": 0,
            "concept_select_primary": 0,
            "role_ceilings_partition": False,
        },
        "named_sam": {
            "authorizing_decision": "589",
            "job_manifest_path": "configs/evaluation/jobs.json",
            "job_manifest_sha256": "0" * 64,
        },
    }


def _block(profiles: dict[str, Any], path: str) -> dict[str, Any]:
    node: Any = profiles
    for part in path.split("."):
        node = node[int(part)] if isinstance(node, list) else node[part]
    assert isinstance(node, dict)
    return copy.deepcopy(node)


def _schema(module: str, name: str) -> type[BaseModel]:
    loaded = importlib.import_module("image_correction." + module)
    expected = Path(os.environ.get("C4A_EXPECTED_SOURCE", str(ROOT / "src"))).resolve()
    assert loaded.__file__ is not None and Path(loaded.__file__).resolve().is_relative_to(expected)
    schema = getattr(loaded, name)
    assert isinstance(schema, type) and issubclass(schema, BaseModel)
    return schema


@pytest.mark.parametrize("module,name,field,path,value", CASES)
def test_profile_override_crosses_removed_cap(
    profiles: dict[str, Any], module: str, name: str, field: str, path: str, value: Any
) -> None:
    schema = _schema(module, name)
    raw = _block(profiles, path)
    baseline = schema.model_validate(raw)
    raw[field] = value
    changed = schema.model_validate(raw)
    assert getattr(changed, field) == value
    assert getattr(changed, field) != getattr(baseline, field)
    assert changed.model_dump()[field] == value
    if name == "ClaudeNamedEscalationRoleLimits":
        assert isinstance(changed, ClaudeNamedEscalationRoleLimits)
        assert changed.ceiling(field) == value
    # A complete runtime-profile override proves the active dev blocks also compose.
    if path.startswith(
        (
            "vision.gpu_lease",
            "vision.reasoning_evidence",
            "requirement_planner.schema_failure_capture",
            "vlm_diagnostic",
            "claude",
        )
    ):
        runtime = copy.deepcopy(
            {
                k: v
                for k, v in profiles.items()
                if k not in {"gemini_vlm", "sharing", "named_roles", "named_sam"}
            }
        )
        node = runtime
        for part in path.split("."):
            node = node[part]
        node[field] = value
        RuntimeSettings.model_validate(runtime)


@pytest.mark.parametrize("module,name,field,path,value", CASES)
@pytest.mark.parametrize("refusal", ["missing", "invalid"])
def test_profile_move_refuses_absent_or_invalid_key(
    profiles: dict[str, Any],
    module: str,
    name: str,
    field: str,
    path: str,
    value: Any,
    refusal: str,
) -> None:
    raw = _block(profiles, path)
    if refusal == "missing":
        del raw[field]
    else:
        raw[field] = -1 if type(value) is int else ""
    with pytest.raises(ValidationError):
        _schema(module, name).model_validate(raw)


# Test-only values cross the previous widths/count; no declared path is created.
RULING_CASES = (
    (
        92,
        "gpu_preflight_profile",
        "PreflightProfile",
        "runtime_profiles",
        "preflight",
        ["configs/" + LONG_PATH + ".yaml"],
    ),
    (
        93,
        "gpu_preflight_profile",
        "PreflightProfile",
        "runtime_profiles",
        "preflight",
        [f"configs/profile-{index}.yaml" for index in range(17)],
    ),
    (
        94,
        "sam_count_sweep_profile",
        "InputSettings",
        "runtime_profile",
        "sweep.inputs",
        "configs/" + LONG_PATH + ".yaml",
    ),
    (95, "test_ui.settings", "ProfileSettings", "label", "ui.profiles.0", LONG_PART),
)


@pytest.fixture(scope="module")
def ruling_profiles() -> dict[str, Any]:
    # Only these committed non-local examples are read; their own byte guards still apply.
    sources = {
        "preflight": ("configs/preflight/qwen21_condition_size_compare.example.yaml", 65_536),
        "sweep": ("configs/evaluation/r3-sam-count-sweep.example.yaml", 262_144),
        "ui": ("configs/evaluation/r3-test-ui.example.yaml", 262_144),
    }
    result = {}
    for name, (relative, bound) in sources.items():
        with (ROOT / relative).open("rb") as handle:
            encoded = handle.read(bound + 1)
        assert len(encoded) <= bound
        result[name] = yaml.safe_load(encoded)
    return result


@pytest.mark.parametrize("number,module,name,field,path,value", RULING_CASES)
def test_remaining_profile_override_above_old_cap(
    ruling_profiles: dict[str, Any],
    number: int,
    module: str,
    name: str,
    field: str,
    path: str,
    value: Any,
) -> None:
    raw = _block(ruling_profiles, path)
    schema = _schema(module, name)
    baseline = schema.model_validate(raw)
    raw[field] = value
    if name == "ProfileSettings" and field in {"aspect_ratio", "size"}:
        raw["size" if field == "aspect_ratio" else "aspect_ratio"] = None
    changed = schema.model_validate(raw)
    expected = tuple(value) if isinstance(value, list) else value
    assert getattr(changed, field) == expected
    assert getattr(changed, field) != getattr(baseline, field)
    if number in {92, 94}:
        alias = importlib.import_module("image_correction." + module).ProjectRelativePath
        assert TypeAdapter(alias).validate_python("configs/" + LONG_PATH) == "configs/" + LONG_PATH


@pytest.mark.parametrize("number,module,name,field,path,value", RULING_CASES)
@pytest.mark.parametrize("refusal", ["missing", "invalid"])
def test_remaining_profile_move_refuses_absent_or_invalid_key(
    ruling_profiles: dict[str, Any],
    number: int,
    module: str,
    name: str,
    field: str,
    path: str,
    value: Any,
    refusal: str,
) -> None:
    raw = _block(ruling_profiles, path)
    if refusal == "missing":
        del raw[field]
    else:
        raw[field] = [] if isinstance(value, list) else ""
    with pytest.raises(ValidationError):
        _schema(module, name).model_validate(raw)


def test_ui_bind_host_uses_the_loopback_grammar_without_a_width_cap(
    ruling_profiles: dict[str, Any],
) -> None:
    # Ruling 100 removed the field width. Valid unscoped loopback literals cannot exceed it.
    raw = _block(ruling_profiles, "ui")
    assert "maxLength" not in UiSettings.model_json_schema()["properties"]["bind_host"]
    ipv6_host = "0000:0000:0000:0000:0000:0000:0000:0001"
    changed = UiSettings.model_validate(raw | {"bind_host": ipv6_host})
    assert changed.bind_host == ipv6_host != raw["bind_host"]
    with pytest.raises(ValidationError, match="bind_host must be a loopback IP literal"):
        UiSettings.model_validate(raw | {"bind_host": "::1%" + LONG_PART})
    with pytest.raises(ValidationError, match="bind_host"):
        UiSettings.model_validate(raw | {"bind_host": ""})
    del raw["bind_host"]
    with pytest.raises(ValidationError, match="must declare every setting explicitly"):
        UiSettings.model_validate(raw)


def _ruling_retained_rows() -> list[dict[str, Any]]:
    rows = [
        row
        for row in load_cap_inventory()["rows"]
        if row["reason"].startswith(
            ("PM ruling C4A-UPSTREAM-01(b)", "orphan client schema, no constructor", "C4a QA F1/F2")
        )
    ]
    # Decision 889 moved these three C4a witnesses from field metadata to their effective owners.
    for scope, field in (
        ("LocalEditorSettings", "negative_prompt"),
        ("SqliteSettings", "sqlite_accepted_risk"),
        ("SqliteRuntimeIdentity", "accepted_risk"),
    ):
        rows.append(
            {
                "key": f"image_correction/config.py::{scope}::{field}::effective-width",
                "file": "image_correction/config.py",
                "scope": scope,
                "field": field,
                "reason": "C4a QA F1/F2; decision 889 effective runtime width",
                "class": "protocol-bound",
                "action": "keep",
                "effective_width": True,
            }
        )
    # Decision 1011 (T3) retired ``RequirementPlannerSettings.chain`` with its source symbol, so
    # its ruled row left the census with it (34 -> 33, protocol-bound 23 -> 22).
    assert len(rows) == 33
    assert all(
        row["class"] in {"protocol-bound", "artifact-bound", "safety-bound"}
        and row["action"] == "keep"
        for row in rows
    )
    assert {
        name: sum(row["class"] == name for row in rows)
        for name in {"protocol-bound", "artifact-bound", "safety-bound"}
    } == {"protocol-bound": 22, "artifact-bound": 7, "safety-bound": 4}
    return rows


@pytest.mark.parametrize("row", _ruling_retained_rows(), ids=lambda row: row["key"])
def test_ruling_external_and_mixed_widths_still_refuse_oversize(row: dict[str, Any]) -> None:
    module = row["file"].removeprefix("image_correction/").removesuffix(".py").replace("/", ".")
    name = row["scope"].split(".")[0]
    schema = _schema(module, name)
    if row.get("effective_width"):
        field_name = row["field"]
        if name == "LocalEditorSettings":
            raw = _close_payload("dev.yaml", "editor.local")
            limit = raw["max_negative_prompt_characters"]
        elif name == "SqliteSettings":
            raw = {"sqlite_driver": "stdlib", "sqlite_minimum_version": "3.0.0"}
            limit = 1024
        else:
            raw = {
                "driver": "stdlib",
                "module_version": "test",
                "distribution_version": "test",
                "sqlite_version": "3.49.1",
                "sqlite_source_id": "test source",
                "minimum_version": "3.0.0",
                "wal_reset_fixed": False,
            }
            limit = 1024
        assert getattr(schema.model_validate(raw | {field_name: "a" * limit}), field_name) == (
            "a" * limit
        )
        with pytest.raises(ValidationError, match=field_name.replace("sqlite_", "").split("_")[0]):
            schema.model_validate(raw | {field_name: "a" * (limit + 1)})
        return
    if row["field"] == "-":
        assert schema is OpenAIImagesEditorSettings
        with pytest.raises(ValueError, match="must match the editor model identity"):
            OpenAIImagesEditorSettings.reject_unsafe_raw_model_identity("a" * 129)
        return
    field = schema.model_fields[row["field"]]
    limits = [
        metadata.max_length
        for metadata in field.metadata
        if getattr(metadata, "max_length", None) is not None
    ]
    assert len(set(limits)) == 1, row["key"]
    limit = limits[0]
    adapter: TypeAdapter[object] = TypeAdapter(Annotated[field.annotation, *field.metadata])
    if get_origin(field.annotation) is tuple:
        value: Any = ["text/plain"] * (limit + 1)
    else:
        value = "a" * (limit + 1)
    with pytest.raises(ValidationError) as refused:
        adapter.validate_python(value)
    assert any(
        error["type"] in {"string_too_long", "too_long"}
        for error in refused.value.errors(include_input=False)
    )


# Test-only values and profile locations for the MIXED-02 moves.
MIXED02_CASES: tuple[tuple[int, str, str, str | None, list[str | int]], ...] = (
    (
        24,
        "LanguageFieldAuthorityIdentity",
        "report_path",
        "configs/overlays/c11-haiku-laptop-edit.example.yaml",
        ["requirement_planner", "language_fields", "authority", 0],
    ),
    (
        32,
        "KnowledgeEmbeddingSettings",
        "instruction",
        "configs/dev.yaml",
        ["knowledge", "embedding"],
    ),
    (39, "DinoSettings", "snapshot_path", "configs/services/dino-dev-8gb.example.yaml", ["dino"]),
    (40, "DinoSettings", "cache_path", "configs/services/dino-dev-8gb.example.yaml", ["dino"]),
    (41, "DinoSettings", "temp_path", "configs/services/dino-dev-8gb.example.yaml", ["dino"]),
    (44, "OcrSettings", "weights_path", "configs/services/ocr-paddle-cpu.example.yaml", ["ocr"]),
    (45, "OcrSettings", "venv_path", "configs/services/ocr-paddle-cpu.example.yaml", ["ocr"]),
    (46, "OcrSettings", "cache_path", "configs/services/ocr-paddle-cpu.example.yaml", ["ocr"]),
    (47, "OcrSettings", "temp_path", "configs/services/ocr-paddle-cpu.example.yaml", ["ocr"]),
    (
        53,
        "KnowledgeConceptRetrievalSettings",
        "model_pool_profile",
        "configs/overlays/concept-retrieval.example.yaml",
        ["knowledge", "concept_retrieval"],
    ),
    (
        54,
        "KnowledgeConceptRetrievalSettings",
        "catalogue_directory",
        "configs/overlays/concept-retrieval.example.yaml",
        ["knowledge", "concept_retrieval"],
    ),
    (
        55,
        "KnowledgeConceptPoolSettings",
        "model_pool_profile",
        "configs/overlays/concept-pool-route-a.example.yaml",
        ["knowledge", "concept_pool"],
    ),
    (62, "PreservationMetricCalibrationSettings", "manifest_path", None, []),
    (63, "PreservationMetricCalibrationSettings", "pre_registration_path", None, []),
    (
        65,
        "CorrectionReferenceKnowledgeSettings",
        "api_key_file",
        "configs/overlays/demo-8gb-edit-flow.yaml",
        ["correction", "references", "knowledge"],
    ),
    (
        72,
        "GenerationDinoClientSettings",
        "api_key_file",
        "configs/overlays/vast-generation.yaml",
        ["generation_pipeline", "acceptance", "dino"],
    ),
    (78, "RuntimeSettings", "profile", "configs/dev.yaml", []),
)


def _mixed02_block(file: str | None, path: list[str | int]) -> dict[str, Any]:
    if file is None:
        # Explicit test-only calibration DTO; no report or calibration is attested.
        return {
            "manifest_path": "configs/test-manifest.json",
            "manifest_sha256": "0" * 64,
            "pre_registration_path": "configs/test-preregistration.json",
            "max_miss_rate_upper_bound": 0.2,
            "confidence": 0.95,
        }
    with (ROOT / file).open("rb") as handle:
        encoded = handle.read(262_145)
    assert len(encoded) <= 262_144
    node = yaml.safe_load(encoded)
    for part in path:
        node = node[part]
    assert isinstance(node, dict)
    raw = copy.deepcopy(node)
    if path == ["knowledge", "embedding"]:
        # Test-owned client prompt policy makes instruction operational, not server-owned.
        raw.update(
            family="qwen3_embedding",
            model="test-embedding-model",
            prompt_owner="client",
            backend_extension_policy="forbid",
            instruction="test",
        )
    return raw


def _mixed02_value(field: str) -> str:
    if field == "instruction":
        return ("test instruction " * 260).strip()
    if field == "api_key_file":
        return ".secrets/" + "a" * 4100
    if field == "profile":
        return LONG_PART
    prefix = {
        "snapshot_path": "models/n4",
        "weights_path": "models/ocr",
        "venv_path": "reader-envs",
        "cache_path": ".cache",
        "temp_path": ".tmp",
        "catalogue_directory": "data",
    }.get(field, "configs")
    suffix = (
        ".json"
        if field in {"report_path", "manifest_path", "pre_registration_path"}
        else ".yaml"
        if field == "model_pool_profile"
        else ""
    )
    return prefix + "/" + LONG_PATH + suffix


@pytest.mark.parametrize("number,name,field,file,path", MIXED02_CASES)
def test_mixed02_profile_override(
    number: int, name: str, field: str, file: str | None, path: list[str | int]
) -> None:
    schema = _schema("config", name)
    raw = _mixed02_block(file, path)
    baseline = schema.model_validate(raw)
    value = _mixed02_value(field)
    raw[field] = value
    changed = schema.model_validate(raw)
    assert getattr(changed, field) == value != getattr(baseline, field)
    assert changed.model_dump()[field] == value
    # These owned loaders add containment checks; exercise their pure schema validation too.
    if name == "DinoSettings":
        _schema("dino_settings", name).model_validate(raw)
    if name == "OcrSettings":
        _schema("ocr_settings", name).model_validate(raw)


@pytest.mark.parametrize("number,name,field,file,path", MIXED02_CASES)
@pytest.mark.parametrize("refusal", ["missing", "invalid"])
def test_mixed02_profile_refusal(
    number: int, name: str, field: str, file: str | None, path: list[str | int], refusal: str
) -> None:
    raw = _mixed02_block(file, path)
    if refusal == "missing":
        del raw[field]
    else:
        raw[field] = ""
    with pytest.raises(ValidationError):
        _schema("config", name).model_validate(raw)


F1_INVALID = (
    ("generator_id", "a" * 129),
    ("generator_id", "a" * 65),
    ("generator_id", "bad/id"),
    ("edit_provider_profile_id", "a" * 129),
    ("edit_provider_profile_id", "bad/id"),
    ("aspect_ratio", "a" * 33),
    ("aspect_ratio", "10000:1"),
    ("aspect_ratio", "1:2\n"),
    ("size", "a" * 33),
    ("size", "10000x1"),
    ("size", "1x2\n"),
)


@pytest.mark.parametrize("field,value", F1_INVALID)
def test_ui_profile_load_refuses_downstream_invalid(
    ruling_profiles: dict[str, Any], tmp_path: Path, field: str, value: str
) -> None:
    from image_correction.config import ConfigurationError
    from image_correction.paths import ProjectPaths
    from image_correction.test_ui.settings import load_ui_settings

    raw = copy.deepcopy(ruling_profiles["ui"])
    raw["profiles"][0][field] = value
    if field in {"aspect_ratio", "size"}:
        raw["profiles"][0]["size" if field == "aspect_ratio" else "aspect_ratio"] = None
    target = tmp_path / "configs/ui.yaml"
    target.parent.mkdir()
    target.write_text(yaml.safe_dump(raw), encoding="utf-8", newline="\n")
    with pytest.raises(ConfigurationError, match="test UI configuration"):
        load_ui_settings(ProjectPaths(tmp_path), "configs/ui.yaml")


@pytest.mark.parametrize(
    "field,value",
    [
        ("generator_id", "a" * 64),
        ("edit_provider_profile_id", "a" * 128),
        ("aspect_ratio", "9999:9999"),
        ("size", "9999x9999"),
    ],
)
def test_ui_profile_contract_boundaries(
    ruling_profiles: dict[str, Any], field: str, value: str
) -> None:
    raw = _block(ruling_profiles, "ui.profiles.0")
    raw[field] = value
    if field in {"aspect_ratio", "size"}:
        raw["size" if field == "aspect_ratio" else "aspect_ratio"] = None
    assert (
        getattr(_schema("test_ui.settings", "ProfileSettings").model_validate(raw), field) == value
    )


@pytest.mark.parametrize(
    "field", ["generator_id", "edit_provider_profile_id", "aspect_ratio", "size"]
)
@pytest.mark.parametrize("refusal", ["missing", "invalid"])
def test_ui_protocol_fields_still_refuse_missing_or_empty(
    ruling_profiles: dict[str, Any], field: str, refusal: str
) -> None:
    raw = _block(ruling_profiles, "ui.profiles.0")
    if refusal == "missing":
        del raw[field]
    else:
        raw[field] = ""
    with pytest.raises(ValidationError):
        _schema("test_ui.settings", "ProfileSettings").model_validate(raw)


@settings(max_examples=40, derandomize=True)
@given(
    field=st.sampled_from(["generator_id", "aspect_ratio", "size"]),
    value=st.text(max_size=140),
)
def test_ui_profile_grammar_matches_consumer(
    ruling_profiles: dict[str, Any], field: str, value: str
) -> None:
    import re

    from image_correction.generation_registry import (
        ASPECT_RATIO_PATTERN,
        GENERATOR_ID_PATTERN,
        SIZE_PATTERN,
    )

    patterns = {
        "generator_id": GENERATOR_ID_PATTERN,
        "aspect_ratio": ASPECT_RATIO_PATTERN,
        "size": SIZE_PATTERN,
    }
    raw = _block(ruling_profiles, "ui.profiles.0")
    raw[field] = value
    if field in {"aspect_ratio", "size"}:
        raw["size" if field == "aspect_ratio" else "aspect_ratio"] = None
    schema = _schema("test_ui.settings", "ProfileSettings")
    if re.fullmatch(patterns[field], value) is None:
        with pytest.raises(ValidationError):
            schema.model_validate(raw)
    else:
        assert getattr(schema.model_validate(raw), field) == value
