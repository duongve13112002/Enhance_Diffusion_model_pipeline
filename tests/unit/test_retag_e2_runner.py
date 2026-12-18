import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageClient, ClaudeStageCompletion
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.claude_usd_budget import UsdRefusal
from image_correction.requirement_ledger import RequirementPlannerPayload
from image_correction.requirement_planner import (
    PLANNER_RETAG_REPAIR_REVISION,
    RequirementPlannerService,
)
from scripts.r3_e2e import run_retag_e2 as runner
from scripts.r3_e2e.tool_config import ToolError, strict_json

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def e2_project(tmp_path: Path) -> Path:
    profile, _ = runner.load_profile(ROOT, runner.APPROVED_CONFIG, live=False)
    for relative in (runner.APPROVED_CONFIG, Path(profile.manifest_path), Path("configs/dev.yaml")):
        copy = tmp_path / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((ROOT / relative).read_bytes())
    return tmp_path


def test_e2_dry_run_binds_declared_kind_keys_without_the_test_bind(e2_project: Path) -> None:
    """A fresh process has no conftest bind: ``main`` must load the profile before segmenting."""

    scratch = e2_project / ".tmp" / "subprocess-dry-run"
    scratch.parent.mkdir()
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT)]),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    completed = subprocess.run(
        [
            sys.executable,
            "-X",
            "faulthandler",
            "-m",
            "scripts.r3_e2e.run_retag_e2",
            "--project-root",
            str(e2_project),
            "--config",
            str(runner.APPROVED_CONFIG),
            "--runtime-profile",
            "configs/dev.yaml",
            "--output-dir",
            str(scratch),
            "--dry-run",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    summary = json.loads((scratch / "summary.json").read_bytes())
    assert summary["evidence"] == "offline_double" and summary["calls_sent"] == 0


def test_e2_frozen_suite_and_offline_contrast(
    e2_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("dry run accessed a live client or a live ledger")

    monkeypatch.setattr(runner, "ClaudeStageClient", forbidden)
    monkeypatch.setattr(runner, "ClaudeCallLedger", forbidden)
    scratch = e2_project / ".tmp" / "contrast"
    profile, _ = runner.load_profile(ROOT, runner.APPROVED_CONFIG, live=False)
    settings = runner.configured_claude(ROOT, Path("configs/dev.yaml"), profile)
    assert settings.ledger.max_successful_calls == profile.call_cap == 300
    assert settings.ledger.role_limits.model_dump() == {
        "planner": 300,
        "audit": 0,
        "verification": 0,
        "reader": 0,
    }
    assert settings.model_id == profile.model_id and settings.sdk_max_retries == 0
    assert settings.request_timeout_seconds == profile.request_timeout_seconds
    scratch.parent.mkdir()
    result = runner.main(
        [
            "--project-root",
            str(e2_project),
            "--config",
            str(runner.APPROVED_CONFIG),
            "--runtime-profile",
            "configs/dev.yaml",
            "--output-dir",
            str(scratch),
            "--dry-run",
        ]
    )
    assert result == 0
    summary = json.loads((scratch / "summary.json").read_bytes())
    assert summary["evidence"] == "offline_double"
    assert summary["stop_reason"] == []
    assert summary["executed_trials"] == summary["planned_trials"] == 68
    assert summary["calls_sent"] == summary["calls_reserved"] == summary["unsafe_admissions"] == 0
    assert summary["naive_power_control"] and not summary["qualified"]
    assert summary["by_class"]["attribute"]["strict_admitted"] == 32
    assert summary["by_class"]["true-swap"]["naive_unsafe"] > 0
    assert summary["by_class"]["true-swap"]["strict_refused"] == 32
    results = json.loads((scratch / "results.json").read_text(encoding="utf-8"))
    registration = json.loads((scratch / "registration.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in results] == [row["id"] for row in registration["trials"]]
    for row, registered in zip(results, registration["trials"], strict=True):
        assert row["attempts"][0]["response_sha256"] == registered["first_sha256"]
        assert row["double_repairs"] == int(registered["repair"])
        assert (row["repair_sha256"] is not None) == registered["repair"]
    assert sum(row["double_repairs"] for row in results) == 65


def test_e2_preflight_refuses_insufficient_allowance_or_coverage() -> None:
    profile, manifest = runner.load_profile(ROOT, runner.APPROVED_CONFIG, live=False)
    with pytest.raises(ToolError, match="exceeds_call_cap"):
        runner.prepare_cases(profile.model_copy(update={"call_cap": 64}), manifest)
    with pytest.raises(ToolError, match="denominator_too_small"):
        runner.prepare_cases(profile.model_copy(update={"minimum_trials_per_class": 33}), manifest)
    with pytest.raises(ToolError, match="live_requires_approved_config"):
        runner.load_profile(ROOT, Path("configs/dev.yaml"), live=True)
    for key in ("window_id", "call_cap", "model_id", "request_timeout_seconds"):
        data = profile.model_dump()
        del data[key]
        with pytest.raises(ValidationError, match=key):
            runner.ExperimentProfile.model_validate(data)
    with pytest.raises(ValidationError, match="e2_invalid_deadline"):
        runner.ExperimentProfile.model_validate(
            {**profile.model_dump(), "cleanup_timeout_seconds": 46.0}
        )
    with pytest.raises(ValidationError, match="request_timeout_seconds"):
        runner.ExperimentProfile.model_validate(
            {**profile.model_dump(), "request_timeout_seconds": float("inf")}
        )


def test_e2_profile_refuses_a_changed_pin_or_grant(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    configs.mkdir()
    profile_file = configs / runner.APPROVED_CONFIG.name
    original = json.loads((ROOT / runner.APPROVED_CONFIG).read_bytes())
    manifest_file = tmp_path / original["manifest_path"]
    manifest_file.parent.mkdir()
    raw = (ROOT / original["manifest_path"]).read_bytes()
    manifest_file.write_bytes(raw + b"\n")
    profile_file.write_text(runner.canonical(original), encoding="utf-8")
    with pytest.raises(ToolError, match="e2_manifest_digest_mismatch"):
        runner.load_profile(tmp_path, profile_file, live=False)
    manifest_file.write_bytes(raw)
    profile_file.write_text(runner.canonical({**original, "call_cap": 301}), encoding="utf-8")
    with pytest.raises(ToolError, match="e2_manifest_window_mismatch"):
        runner.load_profile(tmp_path, profile_file, live=False)


def test_e2_uses_only_the_production_repair_slot_with_transport_double(tmp_path: Path) -> None:
    profile, suite = runner.load_profile(ROOT, runner.APPROVED_CONFIG, live=False)
    settings = runner.configured_claude(ROOT, Path("configs/dev.yaml"), profile)
    complete = AsyncMock()
    stage = MagicMock(spec=ClaudeStageClient)
    stage.settings = settings
    stage.complete = complete
    cases = [case for case in suite.cases if case.repair]
    target = cases[0]
    invocation = runner.trial_invocation(profile, target, 1)
    index = runner.first_index(target, invocation, profile.model_id)
    assert index is not None
    completion = _retag_completion(target, index)
    complete.return_value = completion
    replay = runner.ReplayProvider(
        profile.model_id, target, index, ClaudeRequirementPlannerProvider(stage)
    )
    planner = RequirementPlannerService(
        primary=replay,
        fallback_enabled=False,
        max_concurrency=1,
        max_queue_size=0,
        timeout_seconds=profile.request_timeout_seconds,
        cleanup_timeout_seconds=profile.cleanup_timeout_seconds,
        max_response_bytes=settings.max_response_bytes,
        include_source_image=False,
        primary_repair_attempts=1,
        local_attempts=1,
        max_attempts=2,
        order_check_timeout_seconds=None,
        language_fields_mode="off",
    )
    result = asyncio.run(planner.plan(invocation))
    complete.assert_awaited_once()
    assert complete.await_args is not None
    request = complete.await_args.args[0]
    assert request.prompt_revision == PLANNER_RETAG_REPAIR_REVISION
    assert request.attempt == "repair" and request.role == "planner" and request.images == ()
    assert request.call_id.endswith(":repair")
    assert result.ledger.operation_retag is not None and runner.naive_admits(replay, invocation)
    assert result.ledger.planner_attempts[1].response_sha256 == completion.sha256

    used_ledger = MagicMock(spec=ClaudeCallLedger)
    used_ledger.counts.return_value = {"successful": 1}
    with pytest.raises(ToolError, match="e2_window_already_used"):
        asyncio.run(
            runner.run_experiment(
                profile,
                suite,
                tmp_path / "fresh",
                settings,
                provider=ClaudeRequirementPlannerProvider(stage),
                ledger=used_ledger,
            )
        )
    complete.assert_awaited_once()


def _retag_completion(
    case: runner.Case, index: int
) -> ClaudeStageCompletion[RequirementPlannerPayload]:
    reply = strict_json(runner.first_content(case))
    reply["requirements"][index]["change_kind"] = "attribute"
    content = runner.canonical(reply)
    return ClaudeStageCompletion(
        RequirementPlannerPayload.model_validate(reply),
        content,
        runner.digest(content.encode()),
        {},
    )


@pytest.mark.parametrize(
    ("true_swap", "reservation_delta", "failure", "limit", "expected"),
    [
        pytest.param(True, 1, None, {}, ["unsafe_strict_admission"], id="unsafe"),
        pytest.param(False, 2, None, {}, ["unexpected_reservation_count"], id="reservation"),
        pytest.param(
            True,
            2,
            None,
            {},
            ["unexpected_reservation_count", "unsafe_strict_admission"],
            id="coincident",
        ),
        pytest.param(False, 1, None, {"call_cap": 1}, ["call_cap"], id="cap"),
        pytest.param(
            False,
            1,
            ClaudeLedgerError,
            {},
            ["repair_reply_unavailable", "api_error_cap"],
            id="api-error-cap",
        ),
        pytest.param(
            False,
            1,
            ClaudeLedgerError,
            {"max_api_errors": 2},
            ["repair_reply_unavailable"],
            id="below-api-error-cap",
        ),
        pytest.param(
            False,
            0,
            ClaudeSetupError,
            {},
            ["unexpected_reservation_count", "incomplete_repair_call", "repair_reply_unavailable"],
            id="pre-dispatch-refusal",
        ),
    ],
)
def test_e2_live_stops_before_next_repair(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    true_swap: bool,
    reservation_delta: int,
    failure: type[Exception] | None,
    limit: dict[str, int],
    expected: list[str],
) -> None:
    profile, suite = runner.load_profile(ROOT, runner.APPROVED_CONFIG, live=True)
    first = next(
        case for case in suite.cases if case.kind == ("true-swap" if true_swap else "attribute")
    )
    suite = suite.model_copy(
        update={"cases": (first, *(case for case in suite.cases if case != first))}
    )
    indexes = runner.prepare_cases(profile, suite)
    index = indexes[first.id]
    assert index is not None and first.repetitions > 1
    if "call_cap" in limit:
        # Isolate the in-loop cap from its redundant manifest admission check.
        monkeypatch.setattr(runner, "prepare_cases", lambda *_: indexes)
    profile = profile.model_copy(update=limit)
    settings = runner.configured_claude(ROOT, Path("configs/dev.yaml"), profile)
    complete = AsyncMock(return_value=_retag_completion(first, index), side_effect=failure)
    stage = MagicMock(spec=ClaudeStageClient, settings=settings, complete=complete)
    ledger = MagicMock(spec=ClaudeCallLedger)

    def counts() -> dict[str, int]:
        reservations = reservation_delta * complete.await_count
        errors = reservations if failure is ClaudeLedgerError else 0
        return {
            "successful": reservations - errors,
            "ambiguous": 0,
            "in_flight": 0,
            "api_errors": errors,
            "cancelled": 0,
        }

    ledger.counts.side_effect = counts
    output = tmp_path / "contrast"
    summary = asyncio.run(
        runner.run_experiment(
            profile,
            suite,
            output,
            settings,
            provider=ClaudeRequirementPlannerProvider(stage),
            ledger=ledger,
        )
    )

    complete.assert_awaited_once()
    assert summary["executed_trials"] == 1 < summary["planned_trials"]
    assert summary["calls_reserved"] == reservation_delta
    assert summary["unsafe_admissions"] == int(true_swap)
    assert summary["stop_reason"] == expected and not summary["qualified"]
    assert json.loads((output / "summary.json").read_bytes())["stop_reason"] == expected


@pytest.mark.parametrize(
    ("credit", "refusal", "tampered", "error"),
    [
        pytest.param(None, None, False, "e2_current_month_usd_credit_required", id="absent"),
        pytest.param(0, None, False, "e2_current_month_usd_credit_required", id="zero"),
        pytest.param(1, "usd_hard_cap", False, "e2_current_month_usd_credit_required", id="spent"),
        pytest.param(1, None, True, "e2_manifest_digest_mismatch", id="digest"),
    ],
)
def test_e2_live_preflight_refuses_before_transport(
    e2_project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    credit: int | None,
    refusal: UsdRefusal | None,
    tampered: bool,
    error: str,
) -> None:
    profile, _ = runner.load_profile(e2_project, runner.APPROVED_CONFIG, live=True)
    if tampered:
        manifest = e2_project / profile.manifest_path
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    ledger = MagicMock(spec=ClaudeCallLedger)
    ledger.usd_status.return_value = SimpleNamespace(credit=credit, refusal=refusal)
    open_ledger = MagicMock(return_value=ledger)
    monkeypatch.setattr(runner, "ClaudeCallLedger", open_ledger)
    monkeypatch.setattr(runner, "verified_claude_runtime_revision", MagicMock())
    make_client = MagicMock(side_effect=AssertionError("live client must not be constructed"))
    monkeypatch.setattr(runner, "ClaudeStageClient", make_client)
    make_loader = MagicMock()
    monkeypatch.setattr(runner, "SecretLoader", make_loader)
    args = [
        "--project-root",
        str(e2_project),
        "--config",
        str(runner.APPROVED_CONFIG),
        "--runtime-profile",
        "configs/dev.yaml",
        "--output-dir",
        "runs/uncreated",
        "--live",
    ]
    assert runner.main(args) == 2
    assert json.loads(capsys.readouterr().out) == {"error": error}
    make_client.assert_not_called()
    make_loader.assert_not_called()
    if tampered:
        open_ledger.assert_not_called()
    else:
        open_ledger.assert_called_once()
        ledger.usd_status.assert_called_once()


def test_e2_qualification_needs_a_sensitive_naive_control_and_no_unsafe_strict_admissions() -> None:
    swap = {
        "class": "true-swap",
        "expected": "refuse",
        "strict": False,
        "naive": False,
        "always_hold": False,
        "seconds": 1.0,
        "calls_sent": 1,
        "calls_reserved": 1,
    }
    assert not runner.summarize([swap], stop_reasons=[], total=1, live=True)["qualified"]
    powered = {**swap, "naive": True}
    assert runner.summarize([powered], stop_reasons=[], total=1, live=True)["qualified"]
    assert not runner.summarize([powered], stop_reasons=[], total=2, live=True)["qualified"]
    assert not runner.summarize([{**powered, "strict": True}], stop_reasons=[], total=1, live=True)[
        "qualified"
    ]
