"""Run the existing Qwen HTTP qualification using only this Vast rental's proofs."""

from __future__ import annotations

import argparse
import hashlib
import json
import signal
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from types import FrameType, MappingProxyType
from uuid import uuid4

from image_correction import qwen21_qualification as qualification
from image_correction.cli import _require_project_environment
from image_correction.config import MAX_CONFIG_BYTES, load_profile_yaml, load_runtime_settings
from image_correction.managed_service_server import MAX_CAPABILITY_EVIDENCE_BYTES
from image_correction.paths import resolve_project_root
from image_correction.safe_artifact_io import read_bounded_project_file
from image_correction.vast_flow_profile import (
    bind_qwen_http_output,
    dump_document,
    lookup,
)
from scripts.vast.qualify_images_edit import (
    RentalProofError,
    _bind_reports,
    _owned_path,
    _rename_without_replace,
    _temporary_profile,
    _TerminationRequested,
)


def _qualify(
    args: argparse.Namespace,
    root: Path,
    check_cancelled: Callable[[], None],
) -> str:
    rental = _owned_path(root, args.run_dir, "runs")
    if rental.parent != root / "runs" / "vast" or not rental.is_dir():
        raise RentalProofError("the rental must be a direct directory under runs/vast")
    config = _owned_path(root, args.config, "configs")
    data = read_bounded_project_file(config, project_root=root, max_bytes=MAX_CONFIG_BYTES)
    original = load_runtime_settings(config, root, encoded=data)
    _require_project_environment(original)
    route_id = args.route_id
    route = original.settings.editor.services.get(route_id)
    if route is None or route.backend != "qwen_image_2_1" or not route.reference_evaluation_enabled:
        raise RentalProofError("the rental HTTP proof requires the named Qwen reference route")
    document = load_profile_yaml(data.decode("utf-8"))
    rows = _bind_reports(root, rental, document, route_id, needs_http=False)
    configured = bind_qwen_http_output(
        document, rows, rental.relative_to(root).as_posix(), route_id=route_id
    )
    output = _owned_path(root, configured, "runs", must_exist=False)
    if output.parent != rental or output.exists():
        raise RentalProofError("Qwen HTTP output must be new and directly under its rental")
    selected = lookup(document, f"editor.services.{route_id}")
    # The owned qualification child can serve without its own report; ordinary listeners cannot.
    selected["http_evidence_path"] = None
    selected["http_evidence_sha256"] = None
    attempt = _owned_path(
        root, rental / f".qwen-http-attempt-{uuid4().hex}", "runs", must_exist=False
    )
    try:
        with _temporary_profile(root, document, prefix=".vast-qwen-http-") as staged:
            resolved = load_runtime_settings(staged, root)
            output_key = f"editor_route:{route_id}:http_output"
            if (
                resolved.component_paths[output_key] != output
                or not attempt.is_relative_to(resolved.managed_paths["output_root"])
                or attempt == output
                or attempt.exists()
            ):
                raise RentalProofError("Qwen HTTP staging is outside the configured rental output")
            # Keep the exact staged YAML for the child and the eventual consumers. Only the
            # parent's resolved physical writer path points at the private, unpublished attempt.
            projected = replace(
                resolved,
                component_paths=MappingProxyType({**resolved.component_paths, output_key: attempt}),
            )
            check_cancelled()
            report = qualification.run_qwen21_http_qualification(
                projected,
                config_path=staged,
                route_id=route_id,
                prompt=args.prompt,
                reference_prompt=args.reference_prompt,
                seed_a=args.seed_a,
                seed_b=args.seed_b,
            )
            check_cancelled()
            path = attempt / qualification.HTTP_REPORT
            data = read_bounded_project_file(
                path,
                project_root=root,
                max_bytes=MAX_CAPABILITY_EVIDENCE_BYTES,
                require_single_link=True,
            )
            digest = hashlib.sha256(data).hexdigest()
            # Validate the complete attempt through the real consumer with the canonical hashed
            # output setting still intact. The consumer resolves candidates beside the proof.
            selected["http_evidence_path"] = f"./{path.relative_to(root).as_posix()}"
            selected["http_evidence_sha256"] = digest
            consumer = load_runtime_settings(
                staged, root, encoded=dump_document(document).encode("utf-8")
            )
        check_cancelled()
        binding = qualification.load_qwen21_route_binding(consumer, route_id)
        if qualification.validate_qwen21_http_report(consumer, binding) != report:
            raise RentalProofError("Qwen HTTP qualification and staged proof differ")
        summary = json.dumps(
            {
                "status": "passed",
                "evidence_type": report.evidence_type,
                "two_http_callers_observed": True,
                "exercised_reference_count": report.exercised_reference_count,
                "pixel_exact_supported": False,
                "report": (output / qualification.HTTP_REPORT).relative_to(root).as_posix(),
                "report_sha256": digest,
            },
            sort_keys=True,
        )
        # Recheck the directory locations and exact attestation bytes at publication time.
        _owned_path(root, attempt, "runs")
        _owned_path(root, output, "runs", must_exist=False)
        read_bounded_project_file(
            path,
            project_root=root,
            max_bytes=MAX_CAPABILITY_EVIDENCE_BYTES,
            expected_sha256=digest,
            require_single_link=True,
        )
        _rename_without_replace(attempt, output, check_cancelled)
        return summary
    finally:
        if attempt.is_dir():
            print(
                f"Vast Qwen HTTP attempt retained at {attempt.relative_to(root)}", file=sys.stderr
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    options = {
        "project-root": Path,
        "config": Path,
        "run-dir": Path,
        "route-id": str,
        "prompt": str,
        "reference-prompt": str,
        "seed-a": int,
        "seed-b": int,
    }
    for name, kind in options.items():
        parser.add_argument(f"--{name}", type=kind, action="append", required=True)
    parser.add_argument("--confirm-live", action="count", default=0)
    args = parser.parse_args(argv)
    for name in options:
        attribute = name.replace("-", "_")
        values = getattr(args, attribute)
        if len(values) != 1:
            parser.error(f"--{name} may be supplied only once")
        setattr(args, attribute, values[0])
    if args.confirm_live != 1:
        parser.error("Qwen HTTP qualification requires exactly one --confirm-live")
    cancelled = False

    def terminate(_signum: int, _frame: FrameType | None) -> None:
        nonlocal cancelled
        cancelled = True

    def check_cancelled() -> None:
        if cancelled:
            raise _TerminationRequested("Vast Qwen HTTP qualification cancelled")

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        summary = _qualify(args, resolve_project_root(args.project_root), check_cancelled)
    except _TerminationRequested:
        pass
    except (OSError, ValueError, KeyError, qualification.Qwen21QualificationError) as error:
        print(f"Vast Qwen HTTP qualification refused: {type(error).__name__}", file=sys.stderr)
    else:
        print(summary)
        return 0
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 128 + signal.SIGTERM if cancelled else 2


if __name__ == "__main__":
    raise SystemExit(main())
