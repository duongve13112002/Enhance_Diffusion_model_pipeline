"""Decision 882 authorizes only a bound Claude planner configuration fix."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_requirement_provider import planner_call_id_prefix
from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings
from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import previous_job_gate as gate
from scripts.r3_e2e import resolution_check as res
from scripts.r3_e2e.tool_config import ToolError
from tests.unit.test_r3_pm_resolution import (
    DECIDED,
    FakeFix,
    block,
    cfg,
    claude_planning_abort_job,
    evidence,
    resolution_codes,
)
from tests.unit.test_r3_previous_job_gate import OUTPUT_ROOT, judge

PROFILE = "configs/evaluation/fix.local.yaml"
ARCHIVE = "runs/archive/before.yaml"
FAILED = "runs/claude-evidence/original.json"
DIAGNOSTIC = "runs/claude-evidence/diagnosis.json"
BEFORE = b"claude:\n  response_format_mode: json_schema\n"
SCHEMA_MODE = b"  response_format_mode: json_schema\n"
PROMPT_MODE = b"  response_format_mode: prompt_only\n"
READER_MAP = b"  role_response_format_modes: {reader: json_schema}\n"
PLANNER_MAP = b"  role_response_format_modes: {planner: json_schema}\n"
REPOSITORY = Path(__file__).resolve().parents[2]
EXAMPLE_PROFILE = REPOSITORY / "configs/evaluation/r3-gen-8gb.example.yaml"
CLAUDE_CAPABILITIES = "configs/providers/claude-capabilities-20261008.json"
RUNTIME_SHA = "8" * 64
WIRE_SHA = "7" * 64


def _fixed_profile() -> bytes:
    example = EXAMPLE_PROFILE.read_text(encoding="utf-8").encode()
    assert example.count(SCHEMA_MODE) == 1
    return example.replace(SCHEMA_MODE, PROMPT_MODE)


def _run(
    root: Path,
    config: gate.VerdictGateConfig,
    *,
    profile: ResolvedRuntimeSettings | None,
) -> dict[str, Any]:
    git = FakeFix(error=AssertionError("configuration resolution requires no Git"))
    report = gate.check_previous_jobs(
        root,
        config,
        output_root=OUTPUT_ROOT,
        run_id="run-1",
        references_enabled=True,
        runtime_profile=profile,
        git_source=git,
    )
    assert not git.calls and not git.tracked_asked
    return report


def _load(path: Path) -> dict[str, Any]:
    document = json.loads(path.read_bytes())
    assert isinstance(document, dict)
    return document


def _write(path: Path, document: dict[str, Any]) -> None:
    path.write_text(json.dumps(document), encoding="utf-8")


def _scenario(root: Path, *, timeout: bool = True, full_profile: bool = False) -> Path:
    job = claude_planning_abort_job(root)
    document = _load(job / "job.json")
    document["config_sha256"] = RUNTIME_SHA
    failure = document["record"]["failure_evidence"]
    attempt = failure["attempts"][0]
    attempt["attempt"] = "normal"
    if timeout:
        failure["attribution"]["untrusted_reason"] = "claude_deadline_exceeded"
        attempt.update(outcome="deadline_exceeded", provider_failure_detail="TimeoutError")
    _write(job / "job.json", document)
    _write(
        job.parent / "environment.json",
        {
            "config": PROFILE,
            "config_file_sha256": hashlib.sha256(BEFORE).hexdigest(),
            "runtime_config_sha256": RUNTIME_SHA,
        },
    )
    if full_profile:
        evidence(root, PROFILE, _fixed_profile())
        evidence(root, CLAUDE_CAPABILITIES, (REPOSITORY / CLAUDE_CAPABILITIES).read_bytes())
    else:
        evidence(root, PROFILE, b"claude:\n" + PROMPT_MODE)
    evidence(root, ARCHIVE, BEFORE)
    original_id = planner_call_id_prefix(document["job_id"]) + "normal"
    common = {
        "schema_version": "claude-call-evidence-v1",
        "request_sha256": WIRE_SHA,
        "role": "planner",
    }
    evidence(
        root,
        FAILED,
        json.dumps(
            dict(common, state="ambiguous", call_id=original_id, receipt={"provider_id": "claude"})
        ).encode(),
    )
    evidence(
        root,
        DIAGNOSTIC,
        json.dumps(
            dict(
                common,
                state="api_error",
                call_id="claude-planner:diagnostic" if timeout else original_id,
                receipt={
                    "provider_id": "claude",
                    "api_error": {
                        "type": "invalid_request_error",
                        "message": "Schema is too complex.",
                        "request_id": "req_test",
                    },
                },
            )
        ).encode(),
    )
    judge(job, cfg())
    return job


def _prepare(root: Path, job: Path, **overrides: Any) -> dict[str, Any]:
    config = cfg()
    kwargs: dict[str, Any] = {
        "record_limit": config.max_record_bytes,
        "fix_config": PROFILE,
        "archived_config": ARCHIVE,
        "failed_call_evidence": FAILED,
        "evidence": DIAGNOSTIC,
        "reason": "Use prompt-only responses after the schema compiler refusal",
        "decided_at": DECIDED,
        "git": FakeFix(error=AssertionError("configuration resolution requires no Git")),
    }
    return writer.prepare(root, job, config.pm_resolution, **(kwargs | overrides))


@pytest.mark.parametrize("timeout", [False, True])
def test_configuration_override_lifts_the_gate(tmp_path: Path, timeout: bool) -> None:
    job = _scenario(tmp_path, timeout=timeout, full_profile=True)
    loaded = load_runtime_settings(PROFILE, tmp_path)
    assert _run(tmp_path, cfg(), profile=loaded)["verdict"] == "FAIL"
    document = _prepare(tmp_path, job, failed_call_evidence=FAILED if timeout else None)
    assert "fix_commit" not in document
    assert document["fix_config"]["old_value"] == "json_schema"
    assert document["fix_config"]["new_value"] == "prompt_only"
    writer.write_resolution(job / "pm-resolution.json", document, replace=False)
    report = _run(tmp_path, cfg(), profile=loaded)
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["fix_config"] == document["fix_config"]


@pytest.mark.parametrize(
    ("case", "expected_error"),
    [
        ("same_profile", None),
        ("incoming_profile_differs", "incoming_profile_mismatch"),
        ("overlay_reverts_value", "incoming_profile_value_mismatch"),
        ("planner_override_reverts_value", "incoming_profile_value_mismatch"),
    ],
)
def test_driver_binds_incoming_effective_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, expected_error: str | None
) -> None:
    job = _scenario(tmp_path, full_profile=True)
    writer.write_resolution(job / "pm-resolution.json", _prepare(tmp_path, job), replace=False)
    config = cfg()
    if case == "overlay_reverts_value":
        config = cfg(
            planner_provider_config_fixes={res.CLAUDE_FORMAT_KEY: ["prompt_only", "json_schema"]}
        )
    config_path = tmp_path / evidence(
        tmp_path, "configs/gate.yaml", config.model_dump_json().encode()
    )
    # The shipped CPU fixture leaves retrieval off. Exercise S25 without a knowledge service.
    monkeypatch.setattr(gate, "_references_enabled", lambda _loaded: True)
    profile = Path(PROFILE)
    if case == "incoming_profile_differs":
        profile = Path(evidence(tmp_path, "configs/other.yaml", _fixed_profile()))
    elif case in {"overlay_reverts_value", "planner_override_reverts_value"}:
        # Use the loader's composed-byte input to retain the same profile identity.
        overlay = (tmp_path / profile).read_bytes()
        if case == "overlay_reverts_value":
            overlay = overlay.replace(PROMPT_MODE, SCHEMA_MODE)
        else:
            # Base stays prompt_only, but the per-role map sends the planner back to json_schema.
            assert overlay.count(READER_MAP) == 1
            overlay = overlay.replace(READER_MAP, PLANNER_MAP)

        def load_with_overlay(path: Path, root: Path) -> ResolvedRuntimeSettings:
            return load_runtime_settings(path, root, encoded=overlay)

        monkeypatch.setattr("image_correction.config.load_runtime_settings", load_with_overlay)

    report = gate.enforce(
        tmp_path,
        config_path,
        output_root=OUTPUT_ROOT,
        run_id="run-1",
        runtime_profile=profile,
        stream=io.StringIO(),
    )
    assert report["references_enabled"] is True
    if expected_error is None:
        assert report["verdict"] == "PASS"
        assert len(report["resolutions_applied"]) == 1
    else:
        _assert_incoming_refusal(report, expected_error)


def _assert_incoming_refusal(report: dict[str, Any], expected_error: str) -> None:
    assert report["verdict"] == "FAIL"
    assert report["resolutions_applied"] == []
    assert "references_zero" in [finding["code"] for finding in report["failures"]]
    (refusal,) = [finding for finding in report["failures"] if finding["code"] == res.CODE_CONFIG]
    assert refusal["detail"]["error"] == expected_error


@pytest.mark.parametrize(
    ("map_line", "expected"),
    [
        (b"", "prompt_only"),
        (b"  role_response_format_modes: {}\n", "prompt_only"),
        (b"  role_response_format_modes: {reader: json_schema}\n", "prompt_only"),
        (b"  role_response_format_modes: {planner: json_schema}\n", "json_schema"),
        (b"  role_response_format_modes: {planner: prompt_only}\n", "prompt_only"),
    ],
)
def test_profile_format_resolves_the_planners_effective_mode(
    map_line: bytes, expected: str
) -> None:
    assert res._profile_format(b"claude:\n" + PROMPT_MODE + map_line) == expected


@pytest.mark.parametrize(
    "map_line",
    [
        b"  role_response_format_modes: json_schema\n",
        b"  role_response_format_modes: [planner]\n",
        b"  role_response_format_modes: {invented: json_schema}\n",
        b"  role_response_format_modes: {planner: invented}\n",
        b"  role_response_format_modes: {planner: null}\n",
        b"  role_response_format_modes: {1: json_schema}\n",
    ],
)
def test_profile_format_refuses_an_invalid_per_role_map(map_line: bytes) -> None:
    with pytest.raises(res.ResolutionRefusal) as caught:
        res._profile_format(b"claude:\n" + PROMPT_MODE + map_line)
    assert caught.value.detail["error"] == "profile_value_invalid"


def test_config_fix_refuses_a_current_profile_whose_planner_override_reverts_the_fix(
    tmp_path: Path,
) -> None:
    job = _scenario(tmp_path, full_profile=True)
    evidence(
        tmp_path,
        PROFILE,
        _fixed_profile().replace(READER_MAP, PLANNER_MAP),
    )
    with pytest.raises(res.ResolutionRefusal) as caught:
        _prepare(tmp_path, job)
    # The planner still resolves to json_schema, so no prompt_only transition exists to authorize.
    assert caught.value.detail["error"] == "profile_transition_not_allowed"


def test_config_resolution_requires_incoming_profile(tmp_path: Path) -> None:
    job = _scenario(tmp_path)
    writer.write_resolution(job / "pm-resolution.json", _prepare(tmp_path, job), replace=False)
    _assert_incoming_refusal(_run(tmp_path, cfg(), profile=None), "incoming_profile_missing")


@pytest.mark.parametrize(
    "overrides",
    [
        {"planner_provider_config_fixes": {}},
        {"planner_provider_config_fixes": {"claude.model_id": ["prompt_only"]}},
        {"planner_provider_config_fixes": {"claude.response_format_mode": ["unsupported"]}},
        {"planner_provider_config_fixes": {"claude.response_format_mode": []}},
    ],
)
def test_invalid_allowlist_is_refused(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="planner_provider_config_fixes"):
        res.PmResolutionConfig.model_validate(block(**overrides))


def test_missing_allowlist_is_refused() -> None:
    config = block()
    del config["planner_provider_config_fixes"]
    with pytest.raises(ValidationError, match="planner_provider_config_fixes"):
        res.PmResolutionConfig.model_validate(config)


def test_target_allowlist_override_is_used_at_the_gate(tmp_path: Path) -> None:
    job = _scenario(tmp_path, full_profile=True)
    document = _prepare(tmp_path, job)
    writer.write_resolution(job / "pm-resolution.json", document, replace=False)
    other = cfg(planner_provider_config_fixes={"claude.response_format_mode": ["json_schema"]})
    assert res.CODE_CONFIG in resolution_codes(
        _run(tmp_path, other, profile=load_runtime_settings(PROFILE, tmp_path))
    )


@pytest.mark.parametrize(
    "case",
    [
        "other_key", "other_target", "unchanged", "digest_drift", "profile_outside_configs",
        "archive_drift", "wrong_config_digest", "environment_drift", "wrong_profile",
        "missing_failed_call", "missing_diagnostic", "foreign_call", "different_request",
        "other_error", "duplicate_yaml", "both_fix_forms",
    ],
)  # fmt: skip
def test_configuration_gate_refuses_changed_or_unproven_binding(tmp_path: Path, case: str) -> None:
    job = _scenario(tmp_path, full_profile=True)
    loaded = load_runtime_settings(PROFILE, tmp_path)
    document = _prepare(tmp_path, job)
    fix = document["fix_config"]
    environment_path = job.parent / "environment.json"
    environment = _load(environment_path)

    if case == "other_key":
        fix["key"] = "claude.model_id"
    elif case == "other_target":
        fix["new_value"] = "unsupported"
    elif case == "unchanged":
        fix["old_value"] = "prompt_only"
    elif case == "digest_drift":
        evidence(tmp_path, PROFILE, _fixed_profile() + b"# a comment changes the bound bytes\n")
    elif case == "profile_outside_configs":
        fix["path"] = evidence(tmp_path, "runs/archive/copy.yaml", _fixed_profile())
    elif case == "archive_drift":
        evidence(tmp_path, ARCHIVE, BEFORE + b"# drift\n")
    elif case in {"wrong_config_digest", "environment_drift", "wrong_profile"}:
        if case == "wrong_config_digest":
            environment["runtime_config_sha256"] = "9" * 64
        elif case == "wrong_profile":
            environment["config"] = "configs/another-profile.yaml"
        else:
            environment["started_at"] = "changed"
        _write(environment_path, environment)
        if case != "environment_drift":
            fix["environment_sha256"] = hashlib.sha256(environment_path.read_bytes()).hexdigest()
    elif case == "missing_failed_call":
        (tmp_path / FAILED).unlink()
    elif case == "missing_diagnostic":
        (tmp_path / DIAGNOSTIC).unlink()
    elif case == "foreign_call":
        original = _load(tmp_path / FAILED)
        original["call_id"] = planner_call_id_prefix("another-job") + "normal"
        _write(tmp_path / FAILED, original)
        fix["failed_call"] = res.file_binding(tmp_path, FAILED, 10_000)
    elif case in {"different_request", "other_error"}:
        diagnostic = _load(tmp_path / DIAGNOSTIC)
        if case == "different_request":
            diagnostic["request_sha256"] = "9" * 64
        else:
            diagnostic["receipt"]["api_error"]["message"] = "Another bad request."
        _write(tmp_path / DIAGNOSTIC, diagnostic)
        document["evidence"] = res.file_binding(tmp_path, DIAGNOSTIC, 10_000)
    elif case == "duplicate_yaml":
        raw = _fixed_profile().replace(PROMPT_MODE, PROMPT_MODE * 2)
        evidence(tmp_path, PROFILE, raw)
        fix["sha256"] = hashlib.sha256(raw).hexdigest()
    else:
        document["fix_commit"] = "a" * 40

    writer.write_resolution(job / "pm-resolution.json", document, replace=False)
    report = _run(tmp_path, cfg(), profile=loaded)
    assert report["verdict"] == "FAIL"
    assert resolution_codes(report)


@pytest.mark.parametrize(
    "case", ["other_failure", "other_job_failure", "other_stage", "other_provider", "later_stage"]
)
def test_configuration_writer_refuses_other_planner_failures(tmp_path: Path, case: str) -> None:
    job = _scenario(tmp_path)
    record = _load(job / "job.json")
    evidence = record["record"]["failure_evidence"]
    if case == "other_failure":
        evidence["attempts"][0]["provider_failure_detail"] = "APIConnectionError"
    elif case == "other_job_failure":
        record["reason_code"] = "unrelated_failure"
    elif case == "other_stage":
        record["record"]["timeline"][0]["stage"] = "generation"
    elif case == "other_provider":
        evidence["attempts"][0]["provider_id"] = "local"
    else:
        record["record"]["timeline"].append({"stage": "generation"})
    _write(job / "job.json", record)
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_INELIGIBLE):
        _prepare(tmp_path, job)


def test_configuration_writer_requires_archive_and_excludes_commit(tmp_path: Path) -> None:
    job = _scenario(tmp_path)
    with pytest.raises(ToolError, match="fix_config_requires_archived_config"):
        _prepare(tmp_path, job, archived_config=None)
    with pytest.raises(ToolError, match="exactly_one_fix_form_required"):
        _prepare(tmp_path, job, fix_commit="a" * 40)


@settings(max_examples=12)
@given(foreign_id=st.text(max_size=24).filter(lambda value: value != "job-gen-1"))
def test_configuration_never_accepts_a_foreign_job_with_the_same_wire_digest(
    tmp_path_factory: pytest.TempPathFactory, foreign_id: str
) -> None:
    root = tmp_path_factory.mktemp("foreign-job")
    job = _scenario(root)
    original = _load(root / FAILED)
    original["call_id"] = planner_call_id_prefix(foreign_id) + "normal"
    _write(root / FAILED, original)
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_MISMATCH):
        _prepare(root, job)
