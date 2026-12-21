"""Use the selected Vast listener's current-rental proofs for Images Edit qualification."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import signal
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import FrameType
from typing import Any
from uuid import uuid4

from image_correction import images_edit_qualification
from image_correction.config import (
    MAX_CONFIG_BYTES,
    WEELLM_EDITOR_BACKENDS,
    LocalEditorSettings,
    OpenAIImagesEditorSettings,
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
)
from image_correction.external_openai_services import (
    MAX_CAPABILITY_EVIDENCE_BYTES as MAX_IMAGES_EDIT_EVIDENCE_BYTES,
)
from image_correction.images_edit_served_evidence import MAX_REPORT_BYTES, REPORT_NAME
from image_correction.managed_service_server import MAX_CAPABILITY_EVIDENCE_BYTES
from image_correction.openai_images_editor import OpenAIImagesEditCapabilityEvidence
from image_correction.paths import resolve_project_path, resolve_project_root
from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.vast_flow_profile import (
    DEFAULT_SPEC,
    EvidenceRow,
    bind_qwen_http_output,
    dump_document,
    load_spec,
    lookup,
    sha_key,
)

_SCOPE_OPTIONS = ("project-root", "config", "run-dir", "route-id", "output-dir")
_DRIVER_OPTIONS = {
    "source": Path,
    "source-sha256": str,
    "prompt": str,
    "seed": int,
    "concurrent-rounds": int,
    "poll-milliseconds": int,
}


class RentalProofError(ValueError):
    """The qualification lacks a validated, current-rental binding."""


class _TerminationRequested(images_edit_qualification.ImagesEditQualificationError):
    """Stop the original driver at a checkpoint where it owns cleanup."""


def _rename_without_replace(
    attempt: Path, output: Path, check_cancelled: Callable[[], None]
) -> None:
    """Atomically admit the whole directory without replacing an existing destination."""
    if sys.platform == "win32":
        check_cancelled()
        attempt.rename(output)
        return
    if sys.platform != "linux":
        raise RentalProofError("atomic qualification publication is unavailable on this platform")
    try:
        renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as error:
        raise RentalProofError("atomic qualification publication needs Linux renameat2") from error
    renameat2.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    renameat2.restype = ctypes.c_int
    # Linux UAPI: absolute names with AT_FDCWD, and atomically refuse an existing target.
    at_fdcwd, rename_noreplace = -100, 1
    native_args = (at_fdcwd, os.fsencode(attempt), at_fdcwd, os.fsencode(output), rename_noreplace)
    with _defer_commit_signal():
        check_cancelled()
        if renameat2(*native_args):
            error_code = ctypes.get_errno()
            raise OSError(error_code, os.strerror(error_code), output)


@contextmanager
def _defer_commit_signal() -> Iterator[None]:
    if sys.platform != "linux":
        yield
        return
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        if signal.SIGTERM in signal.sigpending():
            raise _TerminationRequested("Vast Images Edit qualification cancelled")
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def _publication_summary(root: Path, attempt: Path, output: Path, summary: dict[str, Any]) -> str:
    attempt = _owned_path(root, attempt, "runs")
    output = _owned_path(root, output, "runs", must_exist=False)
    if attempt.parent != output.parent or not attempt.is_dir() or summary.get("status") != "passed":
        raise RentalProofError("qualification did not complete in its owned rental attempt")
    published = dict(summary)
    for key, name, bound in (
        ("report", REPORT_NAME, MAX_REPORT_BYTES),
        ("evidence", images_edit_qualification.EVIDENCE_NAME, MAX_IMAGES_EDIT_EVIDENCE_BYTES),
    ):
        staged_file = attempt / name
        digest = summary.get(f"{key}_sha256")
        if summary.get(key) != staged_file.relative_to(root).as_posix() or not isinstance(
            digest, str
        ):
            raise RentalProofError("qualification summary does not identify its exact staged proof")
        read_bounded_project_file(
            staged_file,
            project_root=root,
            max_bytes=bound,
            expected_sha256=digest,
            require_single_link=True,
        )
        published[key] = (output / name).relative_to(root).as_posix()
    return json.dumps(published, sort_keys=True)


def _owned_path(root: Path, path: str | Path, top: str, *, must_exist: bool = True) -> Path:
    resolved = resolve_project_path(
        root, path, approved_directories={top}, require_exists=must_exist
    )
    lexical = root / Path(path)
    if lexical != resolved:
        raise RentalProofError("qualification path redirects away from its configured location")
    return require_safe_project_artifact_path(
        lexical, project_root=root, must_exist=must_exist, require_file=False
    )


def _select_route(
    settings: RuntimeSettings, route_id: str
) -> tuple[str, OpenAIImagesEditorSettings, LocalEditorSettings]:
    binding, listener = images_edit_qualification.select_served_binding(settings, route_id)
    if listener.service is None or listener.backend not in WEELLM_EDITOR_BACKENDS:
        raise RentalProofError("the rental proof adapter requires a managed WeeLLM listener")
    editor = settings.editor
    matches = [
        (name, local)
        for name, local in editor.local_services.items()
        if local.service is not None and local.service.service_id == listener.service.service_id
    ]
    if len(matches) != 1 or matches[0][1] != listener:
        raise RentalProofError("the selected listener has no unique named route")
    name = matches[0][0]
    managed = editor.services.get(name)
    if (
        managed is None
        or not managed.enabled
        or managed.protocol != "project_editor_v1"
        or managed.backend != listener.backend
        or managed.base_url != listener.base_url
        or managed.reference_evaluation_enabled != listener.reference_evaluation_enabled
    ):
        raise RentalProofError("the selected listener differs from its named managed route")
    return name, binding, listener


def _bind_reports(
    root: Path, rental: Path, document: dict[str, Any], listener: str, *, needs_http: bool
) -> list[EvidenceRow]:
    require_safe_project_artifact_path(root / DEFAULT_SPEC, project_root=root, must_exist=True)
    spec = load_spec(root)
    rows = [row for group in spec.evidence.values() for row in group]
    if (
        needs_http
        and lookup(document, f"editor.local_services.{listener}.backend") == "qwen_image_2_1"
    ):
        bind_qwen_http_output(
            document, rows, rental.relative_to(root).as_posix(), route_id=listener
        )
    service = f"editor.local_services.{listener}.service"
    keys = [f"{service}.capability_evidence_path", f"{service}.concurrency_evidence_path"]
    if needs_http:
        keys.append(f"editor.services.{listener}.http_evidence_path")

    selected: dict[str, Path] = {}
    for key in keys:
        matches = [row for row in rows if row.path_key == key]
        if len(matches) != 1 or matches[0].report is None:
            raise RentalProofError(f"no unique same-rental report is declared for {key}")
        report = rental / matches[0].report
        if report in selected.values():
            raise RentalProofError("distinct evidence slots require distinct reports")
        selected[key] = report

    for key, report in selected.items():
        try:
            encoded = read_bounded_project_file(
                report,
                project_root=root,
                max_bytes=MAX_CAPABILITY_EVIDENCE_BYTES,
                require_single_link=True,
            )
        except (OSError, ValueError) as error:
            raise RentalProofError(f"same-rental report is unavailable for {key}") from error
        if not encoded:
            raise RentalProofError(f"same-rental report is empty for {key}")

        lookup(document, key)
        lookup(document, sha_key(key))
        # Copy the selected branch so YAML aliases cannot change a second listener's proof.
        *parents, leaf = key.split(".")
        node = document
        for part in parents:
            child = dict(node[part])
            node[part] = child
            node = child
        node[leaf] = f"./{report.relative_to(root).as_posix()}"
        node[sha_key(leaf)] = hashlib.sha256(encoded).hexdigest()
    return rows


@contextmanager
def _staged_profile(
    root: Path,
    config: Path,
    rental_path: Path,
    output_path: Path,
    route_id: str,
    references: Sequence[Path],
) -> Iterator[tuple[Path, Path, tuple[tuple[Path, str], ...]]]:
    rental = _owned_path(root, rental_path, "runs")
    if rental.parent != root / "runs" / "vast" or not rental.is_dir():
        raise RentalProofError("the rental must be a direct directory under runs/vast")
    output = _owned_path(root, output_path, "runs", must_exist=False)
    if output.parent != rental or output.exists():
        raise RentalProofError("qualification output must be new and directly under its rental")

    config = _owned_path(root, config, "configs")
    data = read_bounded_project_file(config, project_root=root, max_bytes=MAX_CONFIG_BYTES)
    resolved = load_runtime_settings(config, root, encoded=data)
    name, binding, listener = _select_route(resolved.settings, route_id)
    document = load_profile_yaml(data.decode("utf-8"))
    _bind_reports(root, rental, document, name, needs_http=listener.reference_evaluation_enabled)
    if len(references) != binding.max_reference_images:
        raise RentalProofError("ordered references must match the selected Images Edit binding")
    ref_proofs = []
    reference_image_limit = min(binding.max_input_image_bytes, listener.max_image_bytes)
    for reference in references:
        path = _owned_path(root, reference, "runs")
        encoded = read_bounded_project_file(
            path, project_root=root, max_bytes=reference_image_limit
        )
        ref_proofs.append((path, hashlib.sha256(encoded).hexdigest()))

    with _temporary_profile(root, document, prefix=".vast-images-edit-") as staged:
        checked = load_runtime_settings(staged, root)
        checked_name, checked_binding, _ = _select_route(checked.settings, route_id)
        if checked_name != name or checked_binding != binding:
            raise RentalProofError("the staged profile changed the selected Images Edit binding")
        yield staged, output, tuple(ref_proofs)


@contextmanager
def _temporary_profile(root: Path, document: dict[str, Any], *, prefix: str) -> Iterator[Path]:
    directory = _owned_path(root, "configs/evaluation", "configs")
    if not directory.is_dir():
        raise RentalProofError("the evaluation profile directory does not exist")
    staged: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=directory,
            prefix=prefix,
            suffix=".local.yaml",
            delete=False,
        ) as handle:
            staged = Path(handle.name)
            handle.write(dump_document(document))
        yield staged
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def _cancellable_mode(
    check_cancelled: Callable[[], None],
) -> images_edit_qualification.ServedQualificationMode:
    mode = images_edit_qualification.MICRO_BATCH_MODE

    def exercise(
        *args: Any,
        fetch: Callable[[], dict[str, Any]],
        check_alive: Callable[[], None],
        **kwargs: Any,
    ) -> images_edit_qualification.ExerciseResult:
        def live() -> None:
            check_cancelled()
            check_alive()

        def info() -> dict[str, Any]:
            check_cancelled()
            result = fetch()
            check_cancelled()
            return result

        check_cancelled()
        result = mode.exercise(*args, fetch=info, check_alive=live, **kwargs)
        check_cancelled()
        return result

    def build_evidence(*args: Any, **kwargs: Any) -> OpenAIImagesEditCapabilityEvidence:
        # The runner derives evidence once during verification and again after release.
        check_cancelled()
        evidence = mode.build_evidence(*args, **kwargs)
        check_cancelled()
        return evidence

    return replace(mode, exercise=exercise, build_evidence=build_evidence)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in _SCOPE_OPTIONS:
        parser.add_argument(f"--{name}", action="append", required=True)
    for name, value_type in _DRIVER_OPTIONS.items():
        parser.add_argument(f"--{name}", type=value_type, action="append", required=True)
    parser.add_argument("--strength", type=float, action="append", default=[])
    parser.add_argument("--reference", type=Path, action="append", default=[])
    parsed = vars(parser.parse_args(argv))
    for name in (*_SCOPE_OPTIONS, *_DRIVER_OPTIONS, "strength"):
        values = parsed[name.replace("-", "_")]
        if len(values) > 1:
            parser.error(f"--{name} may be supplied only once")
    scope = {name: parsed[name.replace("-", "_")][0] for name in _SCOPE_OPTIONS}
    cancelled = False

    def terminate(_signum: int, _frame: FrameType | None) -> None:
        nonlocal cancelled
        cancelled = True

    def check_cancelled() -> None:
        if cancelled:
            raise _TerminationRequested("Vast Images Edit qualification cancelled")

    summary: dict[str, Any] | None = None
    attempt: Path | None = None
    committed_summary: str | None = None
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        root = resolve_project_root(scope["project-root"])
        with _staged_profile(
            root,
            Path(scope["config"]),
            Path(scope["run-dir"]),
            Path(scope["output-dir"]),
            scope["route-id"],
            parsed["reference"],
        ) as (config, output, references):
            check_cancelled()
            attempt = output.with_name(f".images-edit-attempt-{uuid4().hex}")
            try:
                resolved = load_runtime_settings(config, root)
                plan = images_edit_qualification.plan_images_edit_qualification(
                    resolved,
                    route_id=scope["route-id"],
                    source_path=parsed["source"][0],
                    source_sha256=parsed["source_sha256"][0],
                    output_directory=attempt,
                    prompt=parsed["prompt"][0],
                    seed=parsed["seed"][0],
                    strength=next(iter(parsed["strength"]), None),
                    concurrent_rounds=parsed["concurrent_rounds"][0],
                    poll_milliseconds=parsed["poll_milliseconds"][0],
                    references=references,
                )
                check_cancelled()
                summary = images_edit_qualification.run_images_edit_qualification(
                    resolved, plan, config_path=config, mode=_cancellable_mode(check_cancelled)
                )
            except images_edit_qualification.ImagesEditQualificationError as error:
                print(json.dumps({"status": "failed", "reason": str(error)[:200]}))
            except Exception as error:
                print(json.dumps({"status": "failed", "reason": type(error).__name__}))
        if summary is not None:
            assert attempt is not None
            prepared_summary = _publication_summary(root, attempt, output, summary)
            _rename_without_replace(attempt, output, check_cancelled)
            committed_summary = prepared_summary
    except _TerminationRequested:
        pass
    except (OSError, ValueError, images_edit_qualification.ImagesEditQualificationError) as error:
        print(f"Vast Images Edit qualification refused: {error}", file=sys.stderr)
    finally:
        signal.signal(signal.SIGTERM, previous)
    if committed_summary is not None:
        print(committed_summary)
        return 0
    if attempt is not None and attempt.is_dir():
        print(f"Vast Images Edit attempt retained at {attempt.relative_to(root)}", file=sys.stderr)
    if cancelled:
        return 128 + signal.SIGTERM
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
