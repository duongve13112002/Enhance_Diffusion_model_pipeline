"""CPU tests for scripts/wp9_gemini_diagnostic.py (R2 WP9).

Each test builds a scratch project root with a copy of ``configs/dev.yaml``. Qwen and
Gemini are labelled test doubles (a scripted OpenAI-compatible transport and the real
google-genai SDK over ``httpx.MockTransport``); no network, credential, GPU or paid
call is used.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, ClassVar

import httpx
import pytest
import yaml

import image_correction.qwen_client as qwen_client_module
import image_correction.vlm_diagnostic as diagnostic_module
from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClient
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from tests.config_factories import TestQwenClientConfig as QwenConfig
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.count_wire import typed_count_fields
from tests.unit.test_requirement_planner import valid_payload
from tests.unit.test_vlm_diagnostic import (
    FakeSecretLoader,
    MockGemini,
    gemini_body,
    png_bytes,
    reply,
)

# Test-only: the dev profile's diagnostic paid-call cap (user decisions 18, 47, 48).
CAP = 25
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "wp9_gemini_diagnostic.py"
ORIGINAL_FOX_PROMPT = "A red fox with exactly two tails and no hat."
# Scripted full-run doubles need all text covered to reach the downstream audit stage.
FOX_PROMPT = "red fox, exactly two tails, no hat"
LEDGER = ".tmp/gemini-diagnostic-call-ledger.sqlite3"


@pytest.mark.parametrize("coverage_complete", [False, True])
def test_natural_language_coverage_is_decided_by_explicit_model_fields(coverage_complete) -> None:
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=ORIGINAL_FOX_PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = json.loads(valid_payload())
    payload["coverage_complete"] = coverage_complete
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=original,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(payload),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-test",
        attempts=(),
        order_verdicts=None,
    )
    assert ledger.model_coverage_complete is coverage_complete
    assert ledger.coverage_verdict.value == ("trusted" if coverage_complete else "needs_review")
    assert (ledger.status.value == "complete") is coverage_complete


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wp9_gemini_diagnostic", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


wp9 = load_script()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "configs" / "evaluation").mkdir(parents=True)
    shutil.copy2(ROOT / "configs" / "dev.yaml", root / "configs" / "dev.yaml")
    images = root / "runs" / "cases"
    images.mkdir(parents=True)
    (images / "fox.png").write_bytes(png_bytes((200, 60, 20)))
    (images / "fox-candidate.png").write_bytes(png_bytes((200, 70, 20)))
    cases = {
        "schema": "r2-wp9-diagnostic-cases-v1",
        "cases": [
            {
                "case_id": "fox",
                "role": "finding",
                "source": "./runs/cases/fox.png",
                "prompt": FOX_PROMPT,
                "verification": {
                    "candidate": "./runs/cases/fox-candidate.png",
                    "preservation_goals": ["background"],
                    "change_scope": {"target": "tails"},
                },
            }
        ],
    }
    (root / "configs" / "evaluation" / "cases.yaml").write_text(
        yaml.safe_dump(cases, sort_keys=False), encoding="utf-8"
    )
    return root


def make_profile(
    root: Path, label: str = "unit", stages: str = "planner,audit,verification"
) -> str:
    code = wp9.main(
        [
            "profile",
            "--base",
            "configs/dev.yaml",
            "--label",
            label,
            "--output-root",
            "runs/wp9",
            "--gemini-stages",
            stages,
        ],
        root=root,
    )
    assert code == 0
    return f"configs/evaluation/wp9-{label}.local.yaml"


def edit_profile(root: Path, relative: str, **diagnostic: Any) -> None:
    path = root / relative
    payload = yaml.safe_load(path.read_text("utf-8"))
    payload["vlm_diagnostic"].update(diagnostic)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def run_args(profile: str, *extra: str, label: str = "unit") -> list[str]:
    return [
        "run",
        "--config",
        profile,
        "--cases",
        "configs/evaluation/cases.yaml",
        "--label",
        label,
        "--output-root",
        "runs/wp9",
        "--qwen-thinking-budget",
        "1024",
        *extra,
    ]


def test_profile_payload_enables_only_the_named_stages() -> None:
    base = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text("utf-8"))
    payload = wp9.build_profile_payload(
        base, label="x1", output_root="runs/wp9", gemini_stages=("audit",)
    )
    diagnostic = payload["vlm_diagnostic"]
    assert diagnostic["enabled"] is True
    assert diagnostic["stage_routes"] == {
        "planner": "configured_vision",
        "audit": "gemini_diagnostic",
        "verification": "configured_vision",
    }
    assert diagnostic["evidence_directory"] == "./runs/wp9/x1/diagnostic-evidence"
    assert payload["vision"]["reasoning_evidence"]["output_directory"] == (
        "./runs/wp9/x1/vlm-evidence"
    )
    assert payload["policy"]["allow_cloud"] is True and payload["correction"] is None
    assert payload["profile"] == "wp9-gemini-diagnostic-x1"
    assert base["vlm_diagnostic"]["enabled"] is False
    with pytest.raises(wp9.DiagnosticDriverError, match="vlm_diagnostic block"):
        wp9.build_profile_payload(
            {**base, "vlm_diagnostic": None}, label="x", output_root="runs", gemini_stages=()
        )
    with pytest.raises(wp9.DiagnosticDriverError, match="managed_local"):
        wp9.build_profile_payload(
            {**base, "vision": {"deployment_mode": "external"}},
            label="x",
            output_root="runs",
            gemini_stages=(),
        )


def test_profile_command_writes_a_validated_ignored_profile(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    relative = make_profile(project, stages="planner,audit")
    assert capsys.readouterr().out.strip() == relative
    from image_correction.config import load_runtime_settings

    diagnostic = load_runtime_settings(relative, project).settings.vlm_diagnostic
    assert diagnostic is not None and diagnostic.enabled
    assert diagnostic.stage_routes.gemini_stages() == ("planner", "audit")
    # A second profile with the same label never overwrites the first.
    assert (
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "unit",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "audit",
            ],
            root=project,
        )
        == 2
    )
    assert "already exists" in capsys.readouterr().err
    for base, output in (("../dev.yaml", "runs/wp9"), ("configs/dev.yaml", ".tmp/out")):
        assert (
            wp9.main(
                [
                    "profile",
                    "--base",
                    base,
                    "--label",
                    "other",
                    "--output-root",
                    output,
                    "--gemini-stages",
                    "audit",
                ],
                root=project,
            )
            == 2
        )
    with pytest.raises(SystemExit):
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "bad label",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "audit",
            ],
            root=project,
        )
    with pytest.raises(SystemExit):
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "ok",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "planner,judge",
            ],
            root=project,
        )


def test_profile_command_removes_a_profile_that_does_not_load(project: Path) -> None:
    dev = project / "configs" / "dev.yaml"
    payload = yaml.safe_load(dev.read_text("utf-8"))
    payload["vlm_diagnostic"]["max_paid_calls"] = 0
    dev.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    assert (
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "bad",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "audit",
            ],
            root=project,
        )
        == 2
    )
    assert not (project / "configs" / "evaluation" / "wp9-bad.local.yaml").exists()


def test_dry_run_prints_the_plan_and_touches_nothing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = make_profile(project)
    capsys.readouterr()
    before = sorted(path.relative_to(project) for path in project.rglob("*"))
    assert wp9.main(run_args(profile, "--dry-run"), root=project) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["mode"] == "dry_run"
    assert plan["planned_gemini_calls"] == 3 and plan["planned_qwen_calls"] == 6
    assert plan["within_cap"] is True
    assert (plan["network_called"], plan["credential_loaded"], plan["ledger_opened"]) == (
        False,
        False,
        False,
    )
    assert plan["gpu_used"] is False
    assert plan["gemini"]["model"] == "gemini-3.1-flash-lite"
    assert plan["gemini"]["transport_retries"] == 0
    assert plan["qwen_arms"]["qwen_thinking_off"]["planner"]["thinking"] is False
    assert plan["qwen_arms"]["qwen_thinking_on"]["audit"]["thinking_budget_tokens"] == 1024
    assert plan["cases"]["fox"]["planner"]["prompt_revision"]
    assert sorted(path.relative_to(project) for path in project.rglob("*")) == before
    assert not (project / LEDGER).exists()


def test_dry_run_refuses_a_plan_over_the_cap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = make_profile(project)
    edit_profile(project, profile, max_paid_calls=2)
    capsys.readouterr()
    assert wp9.main(run_args(profile, "--dry-run"), root=project) == 2
    captured = capsys.readouterr()
    assert json.loads(captured.out)["within_cap"] is False
    assert "exceed the cap of 2" in captured.err
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 2
    )
    assert not (project / LEDGER).exists()


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ((), "exactly one"),
        (("--dry-run", "--confirm-live"), "exactly one"),
        (("--confirm-live", "--confirm-paid-calls", "2"), "must equal the planned"),
        (("--confirm-live", "--confirm-paid-calls", "4"), "must equal the planned"),
        (("--confirm-live",), "must equal the planned"),
    ],
)
def test_live_run_requires_explicit_matching_confirmation(
    project: Path, capsys: pytest.CaptureFixture[str], extra: tuple[str, ...], message: str
) -> None:
    profile = make_profile(project)
    assert wp9.main(run_args(profile, *extra), root=project) == 2
    assert message in capsys.readouterr().err
    assert not (project / LEDGER).exists()


def test_run_refuses_a_bad_budget_profile_location_and_thinking_setting(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = make_profile(project)
    arguments = run_args(profile, "--dry-run")
    arguments[arguments.index("1024")] = "0"
    assert wp9.main(arguments, root=project) == 2
    arguments[arguments.index("0")] = "8192"
    assert wp9.main(arguments, root=project) == 2
    assert "thinking-on arm is invalid" in capsys.readouterr().err
    assert wp9.main(run_args("configs/dev.yaml", "--dry-run"), root=project) == 2
    path = project / profile
    payload = yaml.safe_load(path.read_text("utf-8"))
    payload["vision"]["thinking"] = True
    payload["vision"]["thinking_budget_tokens"] = 512
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    assert wp9.main(run_args(profile, "--dry-run"), root=project) == 2
    assert "decision 21" in capsys.readouterr().err


def test_live_run_refuses_label_mismatch_reused_label_and_spent_ledger(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = make_profile(project)
    live = ("--confirm-live", "--confirm-paid-calls", "3")
    assert wp9.main(run_args(profile, *live, label="other"), root=project) == 2
    assert "does not match the label" in capsys.readouterr().err
    manifest = project / "runs" / "wp9" / "unit" / "wp9-manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}", encoding="utf-8")
    assert wp9.main(run_args(profile, *live), root=project) == 2
    assert "use a new label" in capsys.readouterr().err
    manifest.unlink()
    ledger = GeminiCallLedger(
        project,
        project / LEDGER,
        diagnostic_limit=CAP,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    for index in range(CAP - 2):
        asyncio.run(ledger.reserve(GeminiCallRole.DIAGNOSTIC, f"earlier-{index}"))
    assert wp9.main(run_args(profile, *live), root=project) == 2
    assert f"already records {CAP - 2}" in capsys.readouterr().err
    assert not manifest.exists()


def answer_for(schema: dict[str, Any]) -> str:
    """Scripted reply: the planner payload, or first-choice answers for audit/verify."""

    properties = schema["properties"]
    if "requirements" in properties:
        reply = json.loads(valid_payload())
        # Wire v5 (R-259) requires a change kind on every item.
        change_kinds = {"entity": "object_add", "count": "count"}
        for item in reply["requirements"]:
            item["change_kind"] = change_kinds.get(item["kind"], "attribute")
        # Explicit target IDs of this authored fox fixture, not inferred from its prose.
        reply["requirements"][2]["depends_on"] = [0]
        reply["non_visual"] = []  # The abbreviated diagnostic fixture has no separate glue spans.
        return json.dumps(reply)
    reply: dict[str, Any] = {}
    for key, item in properties.items():
        fields = item["properties"]
        entry: dict[str, Any] = {"evidence": "Visible in the image."}
        if "answer" in fields:
            entry["answer"] = fields["answer"]["enum"][0]
        if "requirement" in fields:
            requirement = fields["requirement"]
            entry["requirement"] = requirement.get("const", (requirement.get("enum") or [None])[0])
        if "counted" in fields:
            # Decision 295 F1: a COUNT item also reads the count; the double cannot count.
            entry.update(typed_count_fields({"counted": "unknown"}))
        reply[key] = entry
    return json.dumps(reply)


class ScriptedQwen:
    """OpenAI-compatible transport double; ``invalid_planner`` returns prose."""

    def __init__(self, *, invalid_planner: bool) -> None:
        self.invalid_planner = invalid_planner
        self.stages: list[str] = []

    def create_completion(self, **kwargs: Any) -> dict[str, Any]:
        schema = kwargs["response_schema"]
        planner = "requirements" in schema["properties"]
        self.stages.append("planner" if planner else "other")
        content = "not json" if planner and self.invalid_planner else answer_for(schema)
        return {
            "model": "qwen-test",
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    def close(self) -> None:
        return None


class FakePool:
    """Stand-in for ManagedQwenClientPool; never starts a server."""

    instances: ClassVar[list[FakePool]] = []
    invalid_planner = False

    def __init__(self, resolved: Any, *, pool: Any = None, client_context_builder: Any = None):
        self.pool = pool or object()
        self.builder = client_context_builder
        self.transport = ScriptedQwen(invalid_planner=FakePool.invalid_planner)
        self.leases: list[str] = []
        self.stopped = False
        FakePool.instances.append(self)

    @contextmanager
    def lease(self, *, stage: str) -> Iterator[QwenClient]:
        self.leases.append(stage)
        yield QwenClient(
            project_root=Path.cwd(),
            config=QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test"),
            transport=self.transport,
        )

    def stop(self) -> None:
        self.stopped = True


def gemini_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    schema = body["generationConfig"]["responseJsonSchema"]
    return httpx.Response(200, json=gemini_body(answer_for(schema)), request=request)


@pytest.mark.parametrize(
    ("invalid_qwen_planner", "ledger_source"),
    [(False, "qwen_thinking_off"), (True, "gemini_diagnostic")],
)
def test_live_run_with_test_doubles_writes_a_complete_manifest(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    invalid_qwen_planner: bool,
    ledger_source: str,
) -> None:
    profile = make_profile(project)
    FakePool.instances = []
    FakePool.invalid_planner = invalid_qwen_planner
    mock = MockGemini(gemini_handler)
    real_client = diagnostic_module.GeminiDiagnosticStageClient

    def client_with_doubles(settings: Any, **kwargs: Any) -> Any:
        kwargs.update(secret_loader=FakeSecretLoader(), client_factory=mock.factory)
        return real_client(settings, **kwargs)

    monkeypatch.setattr(qwen_client_module, "ManagedQwenClientPool", FakePool)
    monkeypatch.setattr(qwen_client_module, "vlm_evidence_sink_from_settings", lambda _: None)
    monkeypatch.setattr(diagnostic_module, "GeminiDiagnosticStageClient", client_with_doubles)
    monkeypatch.setattr(wp9, "board_memory_used_mib", lambda: None)
    live = ("--confirm-live", "--confirm-paid-calls", "3")
    assert wp9.main(run_args(profile, *live), root=project) == 0
    manifest_path = project / "runs" / "wp9" / "unit" / "wp9-manifest.json"
    assert capsys.readouterr().out.strip().endswith("runs/wp9/unit/wp9-manifest.json")
    manifest = json.loads(manifest_path.read_text("utf-8"))
    assert manifest["status"] == "completed" and manifest["mode"] == "live"
    assert {
        key: value for key, value in manifest["ledger"].items() if key != "sqlite_identity"
    } == {"path": LEDGER, "used_before": 0, "used_after": 3}
    assert manifest["ledger"]["sqlite_identity"]["driver"] == "pysqlite3"
    assert manifest["ledger"]["sqlite_identity"]["wal_reset_fixed"] is True
    assert manifest["evidence_class"] == {"gemini_diagnostic": "cloud_live", "qwen": "gpu_live"}
    (case,) = manifest["results"]
    assert case["audit_ledger_source"] == ledger_source
    stages = case["stages"]
    assert set(stages["planner"]) == {"qwen_thinking_off", "qwen_thinking_on", "gemini_diagnostic"}
    assert stages["planner"]["gemini_diagnostic"]["valid"] is True
    assert stages["planner"]["gemini_diagnostic"]["paid_call_dispatched"] is True
    assert stages["planner"]["qwen_thinking_off"]["valid"] is (not invalid_qwen_planner)
    for stage in ("audit", "verification"):
        assert set(stages[stage]) == set(stages["planner"])
        for summary in stages[stage].values():
            record = project / summary["evidence_record"]
            assert record.is_file()
            assert json.loads(record.read_text("utf-8"))["stage_role"] == stage
    assert len(mock.requests) == 3
    off_pool, on_pool = FakePool.instances
    assert off_pool.stopped and on_pool.pool is off_pool.pool
    assert off_pool.leases == on_pool.leases == ["planner", "audit", "verification"]
    # The thinking-on arm is built by the driver's context builder with the CLI budget.
    built = on_pool.builder(
        QwenConfig(base_url="http://127.0.0.1:8081/v1", expected_model="qwen-test")
    )
    assert built._config.request.thinking is True
    assert built._config.request.thinking_budget_tokens == 1024
    # A second run with the same label is refused before any call.
    assert wp9.main(run_args(profile, *live), root=project) == 2


def test_live_run_records_an_aborted_manifest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project)

    def boom(*_: Any) -> Any:
        raise RuntimeError("interrupted")

    monkeypatch.setattr(wp9, "_execute", boom)
    monkeypatch.setattr(wp9, "board_memory_used_mib", lambda: None)
    with pytest.raises(RuntimeError, match="interrupted"):
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
    manifest = json.loads(
        (project / "runs" / "wp9" / "unit" / "wp9-manifest.json").read_text("utf-8")
    )
    assert manifest["status"] == "aborted" and manifest["abort_reason"] == "RuntimeError"
    assert manifest["ledger"]["used_after"] == 0


def test_incomplete_planner_ledgers_skip_audit_and_verification(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project, stages="audit")
    FakePool.instances = []
    FakePool.invalid_planner = True
    monkeypatch.setattr(qwen_client_module, "ManagedQwenClientPool", FakePool)
    monkeypatch.setattr(qwen_client_module, "vlm_evidence_sink_from_settings", lambda _: None)
    monkeypatch.setattr(wp9, "board_memory_used_mib", lambda: None)
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "1"), root=project)
        == 0
    )
    manifest = json.loads(
        (project / "runs" / "wp9" / "unit" / "wp9-manifest.json").read_text("utf-8")
    )
    (case,) = manifest["results"]
    assert set(case["stages"]["planner"]) == {"qwen_thinking_off", "qwen_thinking_on"}
    assert case["audit_ledger_source"] is None
    assert case["stages"]["audit"] == {"status": "not_run", "reason": "no_complete_ledger"}
    assert manifest["ledger"]["used_after"] == 0


def test_gpu_probe_is_bounded_and_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(wp9.subprocess, "run", missing)
    assert wp9.board_memory_used_mib() is None

    class Done:
        stdout = "1234\n"

    seen: dict[str, Any] = {}

    def fake_run(*args: Any, **kwargs: Any) -> Done:
        seen.update(kwargs)
        return Done()

    monkeypatch.setattr(wp9.subprocess, "run", fake_run)
    assert wp9.board_memory_used_mib() == 1234
    assert seen["timeout"] == 5


def use_doubles(
    monkeypatch: pytest.MonkeyPatch,
    mock: MockGemini,
    *,
    secret_fail: bool = False,
    factory: Any = None,
) -> None:
    """Route the driver to labelled test doubles: FakePool, MockGemini, fake secrets."""

    FakePool.instances = []
    FakePool.invalid_planner = False
    real_client = diagnostic_module.GeminiDiagnosticStageClient

    def client_with_doubles(settings: Any, **kwargs: Any) -> Any:
        kwargs.update(
            secret_loader=FakeSecretLoader(fail=secret_fail),
            client_factory=factory or mock.factory,
        )
        return real_client(settings, **kwargs)

    monkeypatch.setattr(qwen_client_module, "ManagedQwenClientPool", FakePool)
    monkeypatch.setattr(qwen_client_module, "vlm_evidence_sink_from_settings", lambda _: None)
    monkeypatch.setattr(diagnostic_module, "GeminiDiagnosticStageClient", client_with_doubles)
    monkeypatch.setattr(wp9, "board_memory_used_mib", lambda: None)


def read_manifest(project: Path, label: str = "unit") -> dict[str, Any]:
    path = project / "runs" / "wp9" / label / "wp9-manifest.json"
    return json.loads(path.read_text("utf-8"))


def error_reply(status: int) -> Any:
    return reply({"error": {"code": status, "message": "rejected"}}, status)


@pytest.mark.parametrize(
    ("respond", "secret_fail", "outcome", "code", "used"),
    [
        (error_reply(400), False, "provider_failure", "http_400", 1),
        (error_reply(403), False, "provider_failure", "http_403", 1),
        (error_reply(429), False, "rate_limited", "http_429", 1),
        (gemini_handler, True, "credential_failure", "credential_unavailable", 0),
    ],
)
def test_a_systemic_rejection_stops_the_run_before_any_later_call(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    respond: Any,
    secret_fail: bool,
    outcome: str,
    code: str,
    used: int,
) -> None:
    profile = make_profile(project)
    mock = MockGemini(respond)
    use_doubles(monkeypatch, mock, secret_fail=secret_fail)
    live = ("--confirm-live", "--confirm-paid-calls", "3")
    assert wp9.main(run_args(profile, *live), root=project) == 3
    assert len(mock.requests) == used
    manifest = read_manifest(project)
    assert manifest["status"] == "stopped_systemic_rejection"
    assert manifest["stop_reason"] == {
        "case_id": "fox",
        "stage": "planner",
        "outcome": outcome,
        "failure_code": code,
    }
    assert manifest["gemini_results_recorded"] == 1
    assert manifest["gemini_calls_dispatched"] == used
    assert manifest["gemini_model_replies"] == 0
    assert manifest["unspent_planned_calls"] == 3 - used
    assert manifest["remaining_ledger_slots"] == CAP - used
    (case,) = manifest["results"]
    assert set(case["stages"]) == {"planner"}
    off_pool, _on_pool = FakePool.instances
    assert off_pool.stopped and off_pool.leases == ["planner"]


def test_a_server_error_is_recorded_and_the_run_continues(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project)
    mock = MockGemini(error_reply(500))
    use_doubles(monkeypatch, mock)
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 0
    )
    manifest = read_manifest(project)
    assert manifest["status"] == "completed" and "stop_reason" not in manifest
    # A 5xx is not systemic: the Qwen ledger feeds audit and verification, and both run.
    assert len(mock.requests) == 3
    stages = manifest["results"][0]["stages"]
    assert {stage["gemini_diagnostic"]["failure_code"] for stage in stages.values()} == {"http_500"}
    assert manifest["gemini_calls_dispatched"] == 3 and manifest["unspent_planned_calls"] == 0


@pytest.mark.parametrize(
    ("outcome", "code", "stops"),
    [
        ("provider_failure", "http_400", True),
        ("provider_failure", "http_499", True),
        ("provider_failure", "http_500", False),
        ("provider_failure", "network", False),
        ("provider_failure", None, False),
        ("rate_limited", "http_429", True),
        ("credential_failure", "credential_unavailable", True),
        ("budget_exhausted", "cap_reached", True),
        ("timeout", "http_408", False),
        ("refused", "finish_blocked", False),
        ("schema_invalid", "validation_failed", False),
        ("request_rejected_locally", "inline_request_too_large", False),
        ("provider_failure", "local_request_error", True),
        ("provider_failure", "local_transport_error", True),
    ],
)
def test_systemic_rejection_classification(outcome: str, code: str | None, stops: bool) -> None:
    from image_correction.vlm_diagnostic import DiagnosticOutcome

    class Result:
        pass

    result = Result()
    result.outcome = DiagnosticOutcome(outcome)  # type: ignore[attr-defined]
    result.failure_code = code  # type: ignore[attr-defined]
    assert wp9.systemic_rejection(result) is stops


def test_one_call_canary_plans_exactly_one_gemini_call_and_reports_the_reply(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The fixture case file already holds one case, as a local canary file would.
    profile = make_profile(project, label="canary", stages="planner")
    capsys.readouterr()
    assert wp9.main(run_args(profile, "--dry-run", label="canary"), root=project) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["planned_gemini_calls"] == 1
    mock = MockGemini(gemini_handler)
    use_doubles(monkeypatch, mock)
    live = ("--confirm-live", "--confirm-paid-calls", "1")
    assert wp9.main(run_args(profile, *live, label="canary"), root=project) == 0
    manifest = read_manifest(project, "canary")
    assert manifest["gemini_model_replies"] == 1 and len(mock.requests) == 1
    assert manifest["remaining_ledger_slots"] == CAP - 1
    assert manifest["unspent_planned_calls"] == 0


def _integer_enums(node: Any) -> list[Any]:
    if isinstance(node, dict):
        found = [node["enum"]] if node.get("type") == "integer" and "enum" in node else []
        return found + [item for value in node.values() for item in _integer_enums(value)]
    if isinstance(node, list):
        return [item for value in node for item in _integer_enums(value)]
    return []


def test_a_schema_omission_reaches_the_provider_request_and_the_manifest(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = make_profile(project, label="probe", stages="planner")
    omit = ("--provider-schema-omit", "integer_enum")
    capsys.readouterr()
    assert wp9.main(run_args(profile, "--dry-run", *omit, label="probe"), root=project) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["gemini"]["provider_schema_omissions"] == ["integer_enum"]
    mock = MockGemini(gemini_handler)
    use_doubles(monkeypatch, mock)
    live = ("--confirm-live", "--confirm-paid-calls", "1", *omit)
    assert wp9.main(run_args(profile, *live, label="probe"), root=project) == 0
    (sent,) = mock.requests
    schema = json.loads(sent.content)["generationConfig"]["responseJsonSchema"]
    assert _integer_enums(schema) == []
    assert "enum" in json.dumps(schema)  # string enums are still sent
    manifest = read_manifest(project, "probe")
    assert manifest["gemini"]["provider_schema_omissions"] == ["integer_enum"]
    (case,) = manifest["results"]
    record = json.loads(
        (project / case["stages"]["planner"]["gemini_diagnostic"]["evidence_record"]).read_text(
            "utf-8"
        )
    )
    assert record["request_settings"]["provider_schema_omissions"] == ["integer_enum"]
    assert "enum" in record["provider_schema"]["dropped_keywords"]


def test_a_schema_omission_is_refused_without_the_provider_schema(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "prose",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "planner",
                "--response-format",
                "prompt_only",
            ],
            root=project,
        )
        == 0
    )
    prose = "configs/evaluation/wp9-prose.local.yaml"
    omit = ("--provider-schema-omit", "array_bounds")
    assert wp9.main(run_args(prose, "--dry-run", *omit, label="prose"), root=project) == 2
    assert "provider_json_schema" in capsys.readouterr().err
    for bad in ("", "integer_enum,unknown"):
        with pytest.raises(SystemExit):
            wp9.main(run_args(prose, "--dry-run", "--provider-schema-omit", bad), root=project)


def test_profile_response_format_choice_and_disabled_planner_fallback(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from image_correction.config import load_runtime_settings

    default = make_profile(project, label="schema")
    prompt_only = "configs/evaluation/wp9-prose.local.yaml"
    assert (
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "prose",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "planner",
                "--response-format",
                "prompt_only",
            ],
            root=project,
        )
        == 0
    )
    formats = {
        relative: load_runtime_settings(relative, project).settings.vlm_diagnostic
        for relative in (default, prompt_only)
    }
    assert formats[default].response_format_mode == "provider_json_schema"
    assert formats[prompt_only].response_format_mode == "prompt_only"
    base = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text("utf-8"))
    payload = wp9.build_profile_payload(
        base, label="x", output_root="runs/wp9", gemini_stages=("audit",)
    )
    # Decision 1011: the diagnostic profile has no Gemini planner; a base that has one is refused.
    assert payload["requirement_planner"].get("gemini_planner") is None
    gemini_base = copy.deepcopy(base)
    gemini_base["requirement_planner"]["gemini_planner"] = {"model": "gemini-3.1-flash-lite"}
    with pytest.raises(wp9.DiagnosticDriverError, match="no Gemini planner"):
        wp9.build_profile_payload(
            gemini_base, label="x", output_root="runs/wp9", gemini_stages=("audit",)
        )
    assert payload["vlm_diagnostic"]["response_format_mode"] == "provider_json_schema"
    with pytest.raises(wp9.DiagnosticDriverError, match="response format"):
        wp9.build_profile_payload(
            base, label="x", output_root="runs", gemini_stages=(), response_format="json"
        )
    with pytest.raises(wp9.DiagnosticDriverError, match="requirement_planner"):
        wp9.build_profile_payload(
            {**base, "requirement_planner": None},
            label="x",
            output_root="runs",
            gemini_stages=(),
        )
    with pytest.raises(SystemExit):
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "bad",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "audit",
                "--response-format",
                "json",
            ],
            root=project,
        )


def test_ledger_busy_timeout_reaches_the_ledger_and_open_failure_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import image_correction.gemini_call_ledger as ledger_module

    profile = make_profile(project)
    edit_profile(project, profile, ledger_busy_timeout_ms=2_500)
    seen: dict[str, Any] = {}

    class Unreadable:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            seen.update(kwargs)
            raise ledger_module.GeminiCallLedgerError("locked")

    monkeypatch.setattr(ledger_module, "GeminiCallLedger", Unreadable)
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 2
    )
    assert seen == {
        "image_edit_limit": None,
        "planner_limit": None,
        "diagnostic_limit": 25,
        "busy_timeout_ms": 2_500,
        "sqlite_policy": diagnostic_module.VlmDiagnosticSettings.model_validate(
            yaml.safe_load((project / profile).read_text("utf-8"))["vlm_diagnostic"]
        ).sqlite_policy,
    }
    assert "could not be read" in capsys.readouterr().err
    assert not (project / "runs" / "wp9" / "unit" / "wp9-manifest.json").exists()


def test_a_ledger_failure_after_the_run_is_recorded_in_the_manifest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.gemini_call_ledger as ledger_module

    profile = make_profile(project)

    def execute(_args: Any, _root: Any, _context: Any, ledger: Any, *_: Any) -> list[Any]:
        async def broken(_role: Any) -> int:
            raise ledger_module.GeminiCallLedgerError("disk gone")

        ledger.used = broken
        return []

    monkeypatch.setattr(wp9, "_execute", execute)
    monkeypatch.setattr(wp9, "board_memory_used_mib", lambda: None)
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 0
    )
    manifest = read_manifest(project)
    assert manifest["status"] == "completed"
    assert manifest["ledger"]["used_after"] is None
    assert manifest["ledger"]["error"] == "GeminiCallLedgerError"
    assert manifest["unspent_planned_calls"] is None


def test_plan_states_the_parity_caveats(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    profile = make_profile(project)
    capsys.readouterr()
    assert wp9.main(run_args(profile, "--dry-run"), root=project) == 0
    caveats = json.loads(capsys.readouterr().out)["parity_caveats"]
    assert caveats["max_output_tokens"]["gemini"] == 8192
    assert caveats["max_output_tokens"]["qwen"]["qwen_thinking_on"]["audit"] == 8192
    assert caveats["max_response_bytes"] == {"gemini": 1_048_576, "qwen": 1_048_576}
    assert any("thinking tokens" in note for note in caveats["notes"])


def test_every_certified_implementation_source_exists() -> None:
    for relative in wp9.IMPLEMENTATION_SOURCES:
        assert (ROOT / relative).is_file(), relative
    for name in (
        "production_prompt_formats",
        "vlm_prompts",
        "qwen_service",
        "audit_plan",
        # Finding G4: the count observation decides the verification stage's count status.
        "count_observation",
        # Its digit and Han numeral reader (``observation_audit`` imports it too).
        "add_counts",
    ):
        assert f"src/image_correction/{name}.py" in wp9.IMPLEMENTATION_SOURCES


def two_case_file(project: Path) -> str:
    cases = yaml.safe_load((project / "configs" / "evaluation" / "cases.yaml").read_text("utf-8"))
    second = {**cases["cases"][0], "case_id": "fox2", "verification": None}
    cases["cases"].append(second)
    relative = "configs/evaluation/two-cases.yaml"
    (project / relative).write_text(yaml.safe_dump(cases, sort_keys=False), encoding="utf-8")
    return relative


def with_cases(arguments: list[str], cases: str) -> list[str]:
    arguments = list(arguments)
    arguments[arguments.index("--cases") + 1] = cases
    return arguments


def failing_after(successes: int, status: int) -> Any:
    calls = {"count": 0}

    def respond(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] > successes:
            return error_reply(status)(request)
        return gemini_handler(request)

    return respond


def test_a_stop_on_a_later_case_keeps_the_earlier_cases(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project)
    cases = two_case_file(project)
    mock = MockGemini(failing_after(3, 400))
    use_doubles(monkeypatch, mock)
    live = ("--confirm-live", "--confirm-paid-calls", "5")
    assert wp9.main(with_cases(run_args(profile, *live), cases), root=project) == 3
    manifest = read_manifest(project)
    first, second = manifest["results"]
    assert first["case_id"] == "fox" and set(first["stages"]) == {
        "planner",
        "audit",
        "verification",
    }
    assert all(stage["gemini_diagnostic"]["valid"] for stage in first["stages"].values())
    assert second["case_id"] == "fox2" and set(second["stages"]) == {"planner"}
    assert manifest["stop_reason"]["case_id"] == "fox2"
    assert manifest["gemini_results_recorded"] == 4
    assert manifest["gemini_calls_dispatched"] == 4
    assert manifest["gemini_model_replies"] == 3
    assert manifest["unspent_planned_calls"] == 1
    assert len(mock.requests) == 4


@pytest.mark.parametrize(
    ("respond", "status", "unspent", "used_after"),
    [(gemini_handler, 0, 0, 4), (error_reply(400), 3, 2, 2)],
)
def test_unspent_calls_are_counted_from_this_run_after_a_canary(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    respond: Any,
    status: int,
    unspent: int,
    used_after: int,
) -> None:
    profile = make_profile(project)
    canary = GeminiCallLedger(
        project,
        project / LEDGER,
        diagnostic_limit=CAP,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    asyncio.run(canary.reserve(GeminiCallRole.DIAGNOSTIC, "vlm-diagnostic:canary:fox:planner"))
    mock = MockGemini(respond)
    use_doubles(monkeypatch, mock)
    live = ("--confirm-live", "--confirm-paid-calls", "3")
    assert wp9.main(run_args(profile, *live), root=project) == status
    manifest = read_manifest(project)
    assert manifest["ledger"]["used_before"] == 1
    assert manifest["ledger"]["used_after"] == used_after
    assert manifest["unspent_planned_calls"] == unspent
    assert manifest["remaining_ledger_slots"] == CAP - used_after


def test_an_aborted_run_keeps_its_partial_results(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project)
    mock = MockGemini(gemini_handler)
    use_doubles(monkeypatch, mock)
    doubled = diagnostic_module.GeminiDiagnosticStageClient

    def interrupting(settings: Any, **kwargs: Any) -> Any:
        client = doubled(settings, **kwargs)
        real_complete = client.complete
        calls = {"count": 0}

        async def complete(*args: Any, **kw: Any) -> Any:
            calls["count"] += 1
            if calls["count"] == 2:
                raise KeyboardInterrupt
            return await real_complete(*args, **kw)

        client.complete = complete
        return client

    monkeypatch.setattr(diagnostic_module, "GeminiDiagnosticStageClient", interrupting)
    with pytest.raises(KeyboardInterrupt):
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
    manifest = read_manifest(project)
    assert manifest["status"] == "aborted" and manifest["abort_reason"] == "KeyboardInterrupt"
    (case,) = manifest["results"]
    assert case["stages"]["planner"]["gemini_diagnostic"]["valid"] is True
    # The audit stage's Qwen arms finished before the interrupt and are kept.
    assert set(case["stages"]["audit"]) == {"qwen_thinking_off", "qwen_thinking_on"}
    assert manifest["gemini_calls_dispatched"] == 1
    assert manifest["gemini_model_replies"] == 1
    assert manifest["unspent_planned_calls"] == 2
    assert FakePool.instances[0].stopped


def test_a_deterministic_local_failure_stops_the_run(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = make_profile(project)
    mock = MockGemini(gemini_handler)

    def broken_factory(**_: Any) -> Any:
        raise RuntimeError("client construction failed")

    use_doubles(monkeypatch, mock, factory=broken_factory)
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 3
    )
    manifest = read_manifest(project)
    assert manifest["stop_reason"]["failure_code"] == "local_request_error"
    assert manifest["gemini_calls_dispatched"] == 0
    assert manifest["unspent_planned_calls"] == 2 and mock.requests == []


def canary_manifest(**fields: Any) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "gemini": {"response_format_mode": "provider_json_schema"},
        "gemini_model_replies": 0,
        "status": "stopped_systemic_rejection",
    }
    manifest.update(fields)
    return manifest


@pytest.mark.parametrize(
    ("fields", "action", "response_format"),
    [
        (
            {"gemini_model_replies": 1, "status": "completed"},
            "run_full_plan",
            "provider_json_schema",
        ),
        (
            {"stop_reason": {"outcome": "provider_failure", "failure_code": "http_400"}},
            "run_full_plan",
            "prompt_only",
        ),
        (
            {"stop_reason": {"outcome": "provider_failure", "failure_code": "http_422"}},
            "run_full_plan",
            "prompt_only",
        ),
        (
            {"stop_reason": {"outcome": "provider_failure", "failure_code": "http_401"}},
            "stop_and_report_to_user",
            "provider_json_schema",
        ),
        (
            {"stop_reason": {"outcome": "provider_failure", "failure_code": "http_403"}},
            "stop_and_report_to_user",
            "provider_json_schema",
        ),
        (
            {"stop_reason": {"outcome": "rate_limited", "failure_code": "http_429"}},
            "stop_and_report_to_user",
            "provider_json_schema",
        ),
        (
            {
                "stop_reason": {
                    "outcome": "credential_failure",
                    "failure_code": "credential_unavailable",
                }
            },
            "stop_and_report_to_user",
            "provider_json_schema",
        ),
        (
            {"stop_reason": {"outcome": "provider_failure", "failure_code": "local_request_error"}},
            "stop_and_report_to_user",
            "provider_json_schema",
        ),
        ({"status": "completed"}, "stop_and_report_to_user", "provider_json_schema"),
        (
            {
                "gemini": {"response_format_mode": "prompt_only"},
                "stop_reason": {"outcome": "provider_failure", "failure_code": "http_400"},
            },
            "stop_and_report_to_user",
            "prompt_only",
        ),
    ],
)
def test_canary_next_step_follows_user_decision_42(
    fields: dict[str, Any], action: str, response_format: str
) -> None:
    step = wp9.canary_next_step(canary_manifest(**fields))
    assert (step["action"], step["response_format"]) == (action, response_format)


@pytest.mark.parametrize(
    ("respond", "exit_code", "action", "response_format"),
    [
        (gemini_handler, 0, "run_full_plan", "provider_json_schema"),
        (error_reply(400), 3, "run_full_plan", "prompt_only"),
        (error_reply(403), 3, "stop_and_report_to_user", "provider_json_schema"),
    ],
)
def test_a_live_canary_prints_its_next_step(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    respond: Any,
    exit_code: int,
    action: str,
    response_format: str,
) -> None:
    profile = make_profile(project, label="canary", stages="planner")
    capsys.readouterr()
    use_doubles(monkeypatch, MockGemini(respond))
    live = ("--confirm-live", "--confirm-paid-calls", "1")
    assert wp9.main(run_args(profile, *live, label="canary"), root=project) == exit_code
    step = read_manifest(project, "canary")["next_step"]
    assert (step["action"], step["response_format"]) == (action, response_format)
    assert f"canary next step: {action} (response format {response_format})" in (
        capsys.readouterr().out
    )


def test_a_full_run_has_no_canary_next_step(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = make_profile(project)
    use_doubles(monkeypatch, MockGemini(gemini_handler))
    assert (
        wp9.main(run_args(profile, "--confirm-live", "--confirm-paid-calls", "3"), root=project)
        == 0
    )
    assert "next_step" not in read_manifest(project)
