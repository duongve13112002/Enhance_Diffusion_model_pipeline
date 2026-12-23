"""A failed live step names its cause on stderr and in its report, without any error text."""

from __future__ import annotations

import argparse
import ast
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, StrictInt

import image_correction.cli as cli
import image_correction.editor_concurrency_smoke as editor_concurrency_smoke
import image_correction.flux2_service_concurrency_smoke as flux2_service_smoke
import image_correction.flux2_smoke as flux2_smoke
import image_correction.qwen21_qualification as qwen21
from image_correction.concurrency import (
    QualificationCheck,
    QualificationCheckError,
    failure_cause,
)
from image_correction.config import ConfigurationError
from image_correction.editor_smoke import EditorLiveSmokeError
from image_correction.embedding_live_smoke import EmbeddingLiveSmokeError
from image_correction.flux2_private_http import FluxHttpError
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.qwen_smoke import QwenLiveSmokeError
from image_correction.sam3_smoke import Sam3LiveSmokeError

# Shaped like what an error text can carry: a header, an outside path and a prompt.
SECRET = "Authorization: Bearer sk-planted-0123456789 C:/Users/someone/cat.png a red fox"


class _StrictPart(BaseModel, extra="forbid"):
    steps: StrictInt


# handler, its unchanged stdout reason, and the error class its step raises
LIVE_HANDLERS: tuple[tuple[str, str, type[Exception]], ...] = (
    ("_qwen_live_smoke", "qwen_live_smoke", QwenLiveSmokeError),
    ("_qwen_audit_smoke", "qwen_audit_smoke", QwenLiveSmokeError),
    ("_qwen_concurrency_smoke", "qwen_concurrency_smoke", QwenLiveSmokeError),
    ("_sam3_live_smoke", "sam3_live_smoke", Sam3LiveSmokeError),
    ("_editor_live_smoke", "editor_live_smoke", EditorLiveSmokeError),
    ("_editor_live_smoke_manifest", "editor_live_smoke_manifest", ConfigurationError),
    ("_sdxl_service_qualification", "sdxl_service_qualification", EditorLiveSmokeError),
    (
        "_flux2_live_qualification",
        "flux2_live_qualification",
        flux2_smoke.Flux2QualificationError,
    ),
    (
        "_flux2_service_qualification",
        "flux2_service_qualification",
        flux2_service_smoke.Flux2ServiceConcurrencyError,
    ),
    ("_flux2_http_qualification", "flux2_http_qualification", FluxHttpError),
    ("_qwen21_live_qualification", "qwen21_live_qualification", qwen21.Qwen21QualificationError),
    (
        "_qwen21_service_qualification",
        "qwen21_service_qualification",
        qwen21.Qwen21QualificationError,
    ),
    ("_qwen21_http_qualification", "qwen21_http_qualification", qwen21.Qwen21QualificationError),
    ("_embedding_probe", "embedding_probe_setup", KnowledgeRuntimeConfigurationError),
    ("_embedding_live_smoke", "embedding_live_smoke", EmbeddingLiveSmokeError),
)


def _fail_every_loader(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error from RuntimeError(SECRET)

    monkeypatch.setattr(cli, "load_runtime_settings", fail)
    monkeypatch.setattr(cli, "load_service_settings", fail)


@pytest.mark.parametrize(
    ("handler", "reason", "error_type"), LIVE_HANDLERS, ids=[row[1] for row in LIVE_HANDLERS]
)
def test_live_handler_names_the_cause_and_keeps_its_fixed_message(
    handler: str,
    reason: str,
    error_type: type[Exception],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _fail_every_loader(monkeypatch, error_type(SECRET))
    args = argparse.Namespace(confirm_live=True, config=Path("c.yaml"), project_root=Path("."))
    run: Callable[[argparse.Namespace], int] = getattr(cli, handler)

    assert run(args) == 2

    captured = capsys.readouterr()
    assert captured.out == json.dumps({"status": "failed", "reason": reason}) + "\n"
    assert captured.err.startswith(f"failure_cause: {error_type.__name__}")
    assert captured.err.endswith(" <- RuntimeError\n") and captured.err.count("\n") == 1
    assert " at cli:" in captured.err
    for piece in (SECRET, "Bearer", "sk-planted", "someone", "red fox"):
        assert piece not in captured.err


def test_embedding_precision_check_names_its_cause(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _fail_every_loader(monkeypatch, ConfigurationError(SECRET))
    args = argparse.Namespace(
        command="embedding-live-smoke",
        confirm_live=True,
        config=Path("c.yaml"),
        project_root=Path("."),
    )
    parser = argparse.ArgumentParser()
    monkeypatch.setattr(parser, "parse_args", lambda _argv: args)
    monkeypatch.setattr(cli, "_build_parser", lambda: parser)

    assert cli.main([]) == 2

    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"status": "failed", "reason": "embedding_live_smoke"}
    assert captured.err.startswith("failure_cause: ConfigurationError")
    assert "sk-planted" not in captured.err


def test_every_live_command_handler_that_fails_prints_its_cause() -> None:
    """A new live command that hides its cause fails here, not on the GPU host."""

    tree = ast.parse(Path(cli.__file__).read_text(encoding="utf-8"))
    silent: list[str] = []
    checked = 0
    for function in tree.body:
        if not isinstance(function, ast.FunctionDef):
            continue
        if not function.name.startswith("_") or not any(
            word in function.name for word in ("smoke", "qualification", "probe")
        ):
            continue
        for handler in (n for n in ast.walk(function) if isinstance(n, ast.ExceptHandler)):
            source = ast.unparse(handler)
            if "return 2" not in source:
                continue
            checked += 1
            # The probe's own error already prints its closed code and detail on stdout.
            if "_print_failure_cause(error)" not in source and "error.code" not in source:
                silent.append(function.name)
    assert silent == [] and checked >= len(LIVE_HANDLERS)


def test_project_code_and_check_are_shown() -> None:
    error = QualificationCheckError(SECRET, failed_check=QualificationCheck.RESOURCE_SAMPLING)
    assert failure_cause(error) == ("QualificationCheckError(resource_sampling)",)


def test_code_that_is_not_a_plain_word_is_withheld() -> None:
    error = QualificationCheckError("x", failed_check=QualificationCheck.EXECUTION)
    for value in ("sk-planted-0123456789", "Bearer", "C:/Users/someone", "a red fox", "a" * 65):
        error.failed_check = value  # type: ignore[assignment]
        assert failure_cause(error) == ("QualificationCheckError(code_withheld)",)


def test_foreign_error_code_is_not_read() -> None:
    error = RuntimeError(SECRET)
    error.code = "sk_planted"  # type: ignore[attr-defined]
    assert failure_cause(error) == ("RuntimeError",)


def test_operating_system_error_shows_its_name_only() -> None:
    error = FileNotFoundError(2, SECRET, "C:/Users/someone/cat.png")
    assert failure_cause(error) == ("FileNotFoundError(ENOENT)",)


def test_validation_error_shows_kinds_but_no_input_or_typed_key() -> None:
    with pytest.raises(ValueError) as caught:
        _StrictPart.model_validate({"sk_planted_key": SECRET})
    (link,) = failure_cause(caught.value)
    assert link == "ValidationError(missing:steps,extra_forbidden)"
    with pytest.raises(ValueError) as caught:
        _StrictPart.model_validate({"steps": SECRET})
    assert failure_cause(caught.value) == ("ValidationError(int_type)",)


def test_long_and_cyclic_chains_stay_bounded_and_keep_both_ends() -> None:
    innermost: BaseException = KeyError(SECRET)
    error = innermost
    for _ in range(20):
        outer = RuntimeError(SECRET)
        outer.__cause__ = error
        error = outer
    top = ValueError(SECRET)
    top.__cause__ = error
    chain = failure_cause(top)
    assert len(chain) == 6 and chain[0] == "ValueError" and chain[-1] == "KeyError"

    first, second = RuntimeError(SECRET), TypeError(SECRET)
    first.__cause__, second.__cause__ = second, first
    assert failure_cause(first) == ("RuntimeError", "TypeError")
    assert failure_cause(None) == ()


@pytest.mark.parametrize("number", [[SECRET], {}, SECRET, 1.5, 10**9])
def test_an_error_number_that_is_no_known_errno_is_withheld(number: Any) -> None:
    (link,) = failure_cause(OSError(number, SECRET))
    assert link == "OSError(code_withheld)"


@given(st.lists(st.text(), max_size=3), st.text())
def test_no_error_text_ever_changes_the_cause(args: list[str], note: str) -> None:
    error = flux2_smoke.Flux2QualificationError(*args)
    error.add_note(note)
    cause = OSError(*args[:1])
    cause.filename = note
    error.__cause__ = cause
    plain = flux2_smoke.Flux2QualificationError("x")
    plain.__cause__ = OSError("x")
    assert failure_cause(error) == failure_cause(plain)


@given(st.text(max_size=80))
def test_any_shown_code_has_the_plain_word_form(value: str) -> None:
    error = QualificationCheckError("x", failed_check=QualificationCheck.EXECUTION)
    error.failed_check = value  # type: ignore[assignment]
    (link,) = failure_cause(error)
    shown = link.removeprefix("QualificationCheckError(").removesuffix(")")
    assert shown == "code_withheld" or (
        shown == value and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in shown)
    )


def _flux_error() -> flux2_smoke.Flux2QualificationError:
    error = flux2_smoke.Flux2QualificationError(SECRET)
    error.__cause__ = RuntimeError(SECRET)
    return error


@pytest.mark.parametrize("step", ["qwen_base", "flux_base", "flux_service", "sdxl_service"])
def test_failure_report_holds_the_same_bounded_cause(step: str, project_tmp: Path) -> None:
    error: Any = _flux_error()
    if step == "qwen_base":
        qwen21._write_failure(project_tmp / "failure.json", error, True, True)
    elif step == "flux_base":
        flux2_smoke._write_failure(project_tmp, type(error).__name__, True, failure_cause(error))
    elif step == "flux_service":
        flux2_service_smoke._write_failure(project_tmp, error, None, None)
    else:
        editor_concurrency_smoke._write_failure(project_tmp, error, None, None)
    (path,) = project_tmp.iterdir()
    raw = path.read_text(encoding="utf-8")
    assert json.loads(raw)["failure_cause"] == ["Flux2QualificationError", "RuntimeError"]
    assert "sk-planted" not in raw and "someone" not in raw
