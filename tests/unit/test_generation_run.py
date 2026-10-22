"""The ``generation-run`` command over the scripted pipeline (no model, network or GPU).

Covers UN-01..UN-03 (exact UTF-8 prompt, BOM and bad bytes refused), the exit-code contract
(0 only for a verified pass), no-overwrite candidate files and the refusal paths. The real
service composition is replaced by the labelled ``ScriptedStages`` doubles.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.cli as cli_module
import image_correction.generation_entry as entry_module
import image_correction.generation_run as run_module
from image_correction.config import ConfigurationError
from image_correction.generation_run import (
    MAX_PROMPT_FILE_BYTES,
    GenerationRunError,
    GenerationRunRequest,
    read_prompt_file,
    run_generation,
)
from image_correction.paths import ProjectPaths
from tests.unit.generation_acceptance_doubles import MISSING, PROMPT_TAGS, ScriptedTransport
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings


class FakeRuntime:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


def project(tmp_path: Path, settings: Any = None) -> Any:
    (tmp_path / "data").mkdir(exist_ok=True)
    return SimpleNamespace(
        settings=SimpleNamespace(generation_pipeline=settings or pipeline_settings()),
        project_paths=ProjectPaths(tmp_path),
    )


def write_prompt(tmp_path: Path, data: bytes, name: str = "prompt.txt") -> Path:
    (tmp_path / "data").mkdir(exist_ok=True)
    path = tmp_path / "data" / name
    path.write_bytes(data)
    return Path("data") / name


def request(tmp_path: Path, prompt: Path, **updates: Any) -> GenerationRunRequest:
    values: dict[str, Any] = {
        "prompt_file": prompt,
        "enhanced_prompt_file": None,
        "n": 2,
        "generator_id": None,
        "seed": None,
        "allow_cloud": False,
        "idempotency_key": "cli-key-1",
        "output_dir": Path("runs") / "cli",
    }
    values.update(updates)
    return GenerationRunRequest(**values)


@pytest.fixture
def composed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """Route the command's service composition to a scripted service built per test."""

    state: dict[str, Any] = {"runtime": FakeRuntime(), "stages": None, "service": None}

    def build(resolved: Any, *, requirement_runtime: Any, config_sha256: str) -> Any:
        assert requirement_runtime is state["runtime"] and len(config_sha256) == 64
        pipeline = resolved.settings.generation_pipeline
        if not pipeline.enabled:
            return None
        service, stages, _ = make_service(tmp_path / "store", state["stages"], settings=pipeline)
        state["service"], state["stages"] = service, stages
        return service

    monkeypatch.setattr(
        run_module, "requirement_audit_runtime_from_settings", lambda _r: state["runtime"]
    )
    monkeypatch.setattr(run_module, "generation_service_from_runtime", build)
    monkeypatch.setattr(run_module, "runtime_config_sha256", lambda _r: "c" * 64)
    return state


# --- the prompt file (UN-01 .. UN-03) ------------------------------------------------------------


def test_the_prompt_is_read_exactly_without_normalization(tmp_path: Path) -> None:
    text = "entity:con mèo, attribute:màu đen"
    nfc, nfd = unicodedata.normalize("NFC", text), unicodedata.normalize("NFD", text)
    assert nfc != nfd
    resolved = project(tmp_path)
    assert read_prompt_file(resolved, write_prompt(tmp_path, nfc.encode(), "a.txt")) == nfc
    assert read_prompt_file(resolved, write_prompt(tmp_path, nfd.encode(), "b.txt")) == nfd
    with_newline = write_prompt(tmp_path, b"entity:cat\r\n", "c.txt")
    assert read_prompt_file(resolved, with_newline) == "entity:cat\r\n"


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xef\xbb\xbfentity:cat", "prompt_file_has_bom"),
        (b"entity:\xff\xfe", "prompt_file_not_utf8"),
        ("entity:cat".encode("utf-16"), "prompt_file_not_utf8"),
        (b"entity:\xed\xa0\x80", "prompt_file_not_utf8"),
        (b"too-large", "prompt_file_too_large"),
    ],
)
def test_un03_bad_prompt_bytes_are_refused_not_repaired(
    tmp_path: Path, data: bytes, code: str
) -> None:
    if data == b"too-large":  # built here: a megabyte parameter would overflow the test id
        data = b"x" * (MAX_PROMPT_FILE_BYTES + 1)
    with pytest.raises(GenerationRunError) as raised:
        read_prompt_file(project(tmp_path), write_prompt(tmp_path, data))
    assert raised.value.code == code


def test_a_prompt_outside_the_approved_directories_is_refused(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "p.txt").write_text("entity:cat", encoding="utf-8")
    resolved = project(tmp_path)
    for bad in (Path("models/p.txt"), Path("../outside.txt"), Path("missing/none.txt")):
        with pytest.raises(Exception) as raised:
            read_prompt_file(resolved, bad)
        assert not isinstance(raised.value, AssertionError)


# --- the run --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_passing_job_exits_zero_and_writes_every_candidate_once(
    tmp_path: Path, composed: dict[str, Any]
) -> None:
    resolved = project(tmp_path)
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    code, summary = await run_generation(resolved, request(tmp_path, prompt))
    assert code == 0 and summary["passed"] is True and summary["status"] == "completed"
    files = [tmp_path / item for item in summary["candidate_files"]]
    assert len(files) == 2 and all(item.read_bytes().startswith(b"\x89PNG") for item in files)
    assert all(tmp_path.resolve() in item.resolve().parents for item in files)
    assert composed["runtime"].closed == 1 and composed["stages"].closed
    assert composed["stages"].released == [summary["job_id"]]


@pytest.mark.asyncio
async def test_a_failed_check_exits_one_and_never_reports_a_pass(
    tmp_path: Path, composed: dict[str, Any]
) -> None:
    composed["stages"] = ScriptedStages(
        pipeline_settings(), transport=ScriptedTransport({"r0": MISSING})
    )
    code, summary = await run_generation(
        project(tmp_path), request(tmp_path, write_prompt(tmp_path, PROMPT_TAGS.encode()))
    )
    assert code == 1 and summary["passed"] is False and summary["status"] == "not_completed"
    assert composed["runtime"].closed == 1


@pytest.mark.asyncio
async def test_a_second_run_with_the_same_key_never_overwrites_files(
    tmp_path: Path, composed: dict[str, Any]
) -> None:
    resolved = project(tmp_path)
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    code, first = await run_generation(resolved, request(tmp_path, prompt, n=1))
    assert code == 0
    existing = tmp_path / first["candidate_files"][0]
    before = existing.read_bytes()
    composed["stages"] = None
    with pytest.raises(FileExistsError):
        await run_generation(resolved, request(tmp_path, prompt, n=1, idempotency_key="cli-key-1"))
    assert existing.read_bytes() == before


@pytest.mark.asyncio
async def test_a_disabled_pipeline_and_manual_selection_are_refused_before_any_stage(
    tmp_path: Path, composed: dict[str, Any]
) -> None:
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    off = pipeline_settings().model_copy(update={"enabled": False})
    with pytest.raises(GenerationRunError) as disabled:
        await run_generation(project(tmp_path, off), request(tmp_path, prompt))
    assert disabled.value.code == "generation_pipeline_disabled"
    base = pipeline_settings()
    manual = base.model_copy(
        update={"acceptance": base.acceptance.model_copy(update={"selection": "manual"})}
    )
    with pytest.raises(GenerationRunError) as refused:
        await run_generation(project(tmp_path, manual), request(tmp_path, prompt))
    assert refused.value.code == "manual_selection_needs_the_service"
    assert composed["runtime"].closed == 0 and composed["stages"] is None


@pytest.mark.asyncio
async def test_an_admission_refusal_surfaces_its_code_and_still_releases_everything(
    tmp_path: Path, composed: dict[str, Any]
) -> None:
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    with pytest.raises(GenerationRunError) as raised:
        await run_generation(project(tmp_path), request(tmp_path, prompt, generator_id="nope"))
    assert raised.value.code == "generator_unknown"
    assert composed["runtime"].closed == 1 and composed["stages"].closed
    assert composed["stages"].events == []


@pytest.mark.asyncio
async def test_a_profile_that_needs_the_correction_service_fails_closed_with_its_code(
    tmp_path: Path, composed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.generation_pipeline import StageFailureError

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise StageFailureError("correction_not_wired")

    monkeypatch.setattr(run_module, "generation_service_from_runtime", refuse)
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    with pytest.raises(GenerationRunError) as raised:
        await run_generation(project(tmp_path), request(tmp_path, prompt))
    assert raised.value.code == "correction_not_wired"
    assert composed["runtime"].closed == 1


@pytest.mark.asyncio
async def test_the_source_scope_is_frozen_before_the_service_is_composed(
    tmp_path: Path, composed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    monkeypatch.setattr(run_module, "freeze_source_scope", lambda: events.append("freeze"))
    build = run_module.generation_service_from_runtime

    def traced(*args: Any, **kwargs: Any) -> Any:
        events.append("compose")
        return build(*args, **kwargs)

    monkeypatch.setattr(run_module, "generation_service_from_runtime", traced)
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    code, _ = await run_generation(project(tmp_path), request(tmp_path, prompt))
    assert code == 0 and events == ["freeze", "compose"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OSError("read"), ValueError("scope"), SyntaxError("parse")])
async def test_an_unhashable_source_scope_is_a_setup_error_and_starts_nothing(
    tmp_path: Path,
    composed: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
) -> None:
    def refuse() -> None:
        raise failure

    monkeypatch.setattr(run_module, "freeze_source_scope", refuse)
    prompt = write_prompt(tmp_path, PROMPT_TAGS.encode())
    with pytest.raises(GenerationRunError) as raised:
        await run_generation(project(tmp_path), request(tmp_path, prompt))
    assert raised.value.code == "generation_run_setup"
    assert composed["service"] is None and composed["runtime"].closed == 0
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
async def test_a_disabled_pipeline_is_refused_before_the_source_scope_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden() -> None:
        raise AssertionError("the scope was frozen for a disabled pipeline")

    monkeypatch.setattr(run_module, "freeze_source_scope", forbidden)
    resolved = project(tmp_path, settings=SimpleNamespace(enabled=False))
    with pytest.raises(GenerationRunError) as raised:
        await run_generation(resolved, request(tmp_path, Path("data/prompt.txt")))
    assert raised.value.code == "generation_pipeline_disabled"


# --- the argv surface -----------------------------------------------------------------------------


def argv(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "generation-run",
        "--project-root",
        str(tmp_path),
        "--prompt-file",
        "data/prompt.txt",
        "--idempotency-key",
        "k1",
        "--output-dir",
        "runs/cli",
        *extra,
    ]


def test_the_command_needs_the_explicit_live_confirmation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert entry_module.main(argv(tmp_path)) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "confirm_live_required",
    }


def test_the_command_without_the_installed_entry_fails_closed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # ``cli.main`` alone (no ``generation_entry.install``) must not pretend to run a job.
    monkeypatch.setattr(cli_module, "_COMMAND_EXTENSIONS", {})
    assert cli_module.main(argv(tmp_path, "--confirm-live")) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "generation_entry_not_loaded",
    }


def test_setup_errors_print_a_fixed_reason_not_the_exception(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise ConfigurationError("/secret/path/inside.yaml is broken")

    monkeypatch.setattr(entry_module, "load_runtime_settings", boom)
    assert entry_module.main(argv(tmp_path, "--confirm-live")) == 2
    out = capsys.readouterr().out
    assert json.loads(out) == {"status": "failed", "reason": "generation_run_setup"}
    assert "secret" not in out


def test_the_summary_is_printed_as_utf8_json_and_the_exit_code_is_returned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake(_resolved: Any, _request: Any) -> tuple[int, dict[str, Any]]:
        return 1, {"status": "not_completed", "note": "ảnh"}

    monkeypatch.setattr(entry_module, "load_runtime_settings", lambda *_a, **_k: object())
    monkeypatch.setattr(entry_module, "_require_project_environment", lambda _r: None)
    monkeypatch.setattr(run_module, "run_generation", fake)
    assert entry_module.main(argv(tmp_path, "--confirm-live", "--n", "3", "--seed", "7")) == 1
    assert json.loads(capsys.readouterr().out)["note"] == "ảnh"


@pytest.mark.asyncio
async def test_generation_run_refuses_unsupported_planner_logical_calls_before_service(
    monkeypatch: pytest.MonkeyPatch, project_root: Path, project_tmp: Path
) -> None:
    # Decision 322: the real planner-fallback builder runs here (no stub), so a configured
    # count the fallback cannot consume stops the one-shot run before any service is composed.
    from dataclasses import replace

    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from image_correction.contracts import CloudLogicalCallCapabilityError

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["correction"]["cloud_budget"]["max_planner_logical_calls"] = 2
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    # model_copy skips validation: the enabled pipeline block comes from the shared double.
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"generation_pipeline": pipeline_settings()}),
    )
    prompt = project_tmp / "prompt.txt"
    prompt.write_bytes(b"entity:cat")

    def service_must_not_start(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("service composed despite an unsupported logical-call count")

    monkeypatch.setattr(run_module, "generation_service_from_runtime", service_must_not_start)
    with pytest.raises(CloudLogicalCallCapabilityError, match="fallback planner"):
        await run_generation(resolved, request(project_root, prompt.relative_to(project_root)))
