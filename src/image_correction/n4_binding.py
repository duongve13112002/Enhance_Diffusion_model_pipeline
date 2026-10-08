"""Stdlib-only GPU execution preflight, also loaded before the package import.

Canonical LF text bytes bind the committed blobs, independently of checkout EOL.
The clean detached checkout is the execution boundary; concurrent mutation is
unsupported and checked again at each owner entry and before report publication.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import sysconfig
from pathlib import Path
from typing import Any

# Protocol-bound: version and complete execution/configuration trees.
BINDING_SCHEMA = "n4-gpu-execution-v2"
TREES = ("src", "scripts", "configs")


def startup_provenance() -> dict[str, Any]:
    """Record installed startup declarations and CUDA tuning without loading GPU code."""
    site = Path(sysconfig.get_path("purelib"))
    return {
        "python_isolated": bool(sys.flags.isolated),
        "venv_pth": [
            {"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in sorted(site.glob("*.pth"))
        ],
        "cuda_environment": {
            name: value
            for name, value in sorted(os.environ.items())
            if name.startswith(("CUDA_", "PYTORCH_CUDA_", "TORCH_CUDA_"))
            or name in {"CUBLAS_WORKSPACE_CONFIG", "NVIDIA_VISIBLE_DEVICES"}
        },
    }


class N4BindingError(ValueError):
    """Execution differs from the reviewed, committed continuation."""


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True).stdout


def safe_bytes(root: Path, relative: str) -> bytes:
    path = root / relative
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise N4BindingError("binding path escapes root")
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise N4BindingError("binding path contains a link/reparse point")
        if component == root:
            break
    return path.read_bytes()


def canonical_bytes(data: bytes) -> bytes:
    """Protocol-bound LF normalization for repository text, never archival data."""
    return data.replace(b"\r\n", b"\n")


def gpu_profile_bytes(root: Path, path: Path, expected: str) -> bytes:
    relative = path.relative_to(root) if path.is_absolute() else path
    data = canonical_bytes(safe_bytes(root, relative.as_posix()))
    if hashlib.sha256(data).hexdigest() != expected:
        raise N4BindingError("GPU committed profile digest mismatch")
    return data


def execution_binding(root: Path, implementation_commit: str) -> dict[str, Any]:
    root = root.absolute()
    if Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()) != root:
        raise N4BindingError("code-root must be the repository worktree root")
    if len(implementation_commit) != 40 or any(
        char not in "0123456789abcdef" for char in implementation_commit
    ):
        raise N4BindingError("full lowercase implementation commit required")
    head = _git(root, "rev-parse", "HEAD").decode().strip()
    if head != implementation_commit:
        raise N4BindingError("GPU implementation commit mismatch")
    if _git(root, "status", "--porcelain", "--untracked-files=all", "--", *TREES):
        raise N4BindingError("GPU src/scripts/configs tree is not clean")
    # Include ignored untracked files too: no bytecode or hidden executable additions.
    if _git(root, "ls-files", "--others", "--", *TREES):
        raise N4BindingError("GPU tree contains untracked files")
    records = _git(
        root, "ls-tree", "-r", "-z", "HEAD", "--", "src/image_correction", "scripts", "configs"
    ).split(b"\0")
    entries = [record.split(b"\t", 1) for record in records if record]
    objects = []
    for metadata, _name in entries:
        mode, kind, oid = metadata.split()
        if mode not in {b"100644", b"100755"} or kind != b"blob":
            raise N4BindingError("execution tree must contain regular committed files")
        objects.append(oid)
    payload = subprocess.run(
        ["git", "-C", str(root), "cat-file", "--batch"],
        input=b"\n".join(objects) + b"\n",
        capture_output=True,
        check=True,
    ).stdout
    hashes: dict[str, str] = {}
    offset = 0
    for (_, name), oid in zip(entries, objects, strict=True):
        end = payload.index(b"\n", offset)
        actual_oid, kind, length = payload[offset:end].split()
        if actual_oid != oid or kind != b"blob":
            raise N4BindingError("committed blob lookup mismatch")
        offset = end + 1
        blob = payload[offset : offset + int(length)]
        offset += int(length) + 1
        relative = name.decode("utf-8")
        data = safe_bytes(root, relative)
        # Git text blobs use LF; binary blobs require exact bytes.
        if data != blob and (b"\0" in blob or canonical_bytes(data) != blob):
            raise N4BindingError("execution bytes differ from commit: " + relative)
        hashes[relative] = hashlib.sha256(blob).hexdigest()
    if not hashes or "src/image_correction/masking.py" not in hashes:
        raise N4BindingError("complete image_correction execution tree required")
    return {
        "schema_version": BINDING_SCHEMA,
        "implementation_commit": head,
        "clean_tree": True,
        "hash_basis": "committed blobs; CRLF checkout text normalized to LF",
        "files_sha256": hashes,
        "code_state_sha256": hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest(),
    }


def verify_execution(root: Path, freeze: dict[str, Any]) -> dict[str, Any]:
    expected = freeze.get("gpu_execution")
    if not isinstance(expected, dict):
        raise N4BindingError("GPU seal lacks enforced execution binding")
    actual = execution_binding(root, expected.get("implementation_commit", ""))
    if actual != expected:
        raise N4BindingError("GPU seal execution map mismatch")
    return actual


# Artifact-bound canonical predecessors from the PM-reviewed immutable records.
PREDECESSORS = {
    "primary_cpu_report": (
        ".tmp/worktrees/r3-bounded-drift/.tmp/calibration/"
        "r3p-n4-archive-pilot-report-20261008.json",
        "6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3",
    ),
    "prior_failed_gpu_report": (
        ".tmp/worktrees/r3-n4-gpu/.tmp/calibration/r3p-n4-gpu-small-report-20261008-r3.json",
        "5c91266a2b6e155754b2d2a868083b9fba1cf359eb481bfc7833cd64c546b3b4",
    ),
}


def predecessor_binding(project_root: Path, freeze_digest: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, (relative, expected) in PREDECESSORS.items():
        data = safe_bytes(project_root.absolute(), relative)
        if hashlib.sha256(data).hexdigest() != expected:
            raise N4BindingError("canonical predecessor digest mismatch: " + name)
        report = json.loads(data)
        if name == "primary_cpu_report":
            if report.get("freeze_sha256") != freeze_digest or report.get("device") != "cpu":
                raise N4BindingError("CPU predecessor freeze/device mismatch")
        elif report.get("status") != "failed_release":
            raise N4BindingError("GPU predecessor is not the reviewed release failure")
        result[name] = {"canonical_path": relative, "sha256": expected}
    return result


def preimport(argv: list[str], root: Path) -> None:
    """Refuse mismatches and write run failure evidence before any project import."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("command", choices=("seal", "run"))
    parser.add_argument("--code-root", type=Path, required=True)
    parser.add_argument("--implementation-commit", required=True)
    parser.add_argument("--freeze", type=Path)
    parser.add_argument("--freeze-sha256")
    parser.add_argument("--output", type=Path, required=True)
    args, _ = parser.parse_known_args(argv)
    freeze: dict[str, Any] = {}
    actual: dict[str, Any] | None = None
    try:
        if args.code_root.absolute() != root.absolute():
            raise N4BindingError("entrypoint and code-root differ")
        if args.command == "run":
            if args.freeze is None:
                raise N4BindingError("GPU freeze required")
            relative = args.freeze.relative_to(root) if args.freeze.is_absolute() else args.freeze
            data = safe_bytes(root, relative.as_posix())
            if hashlib.sha256(data).hexdigest() != args.freeze_sha256:
                raise N4BindingError("GPU freeze digest mismatch")
            freeze = json.loads(data)
        actual = execution_binding(root, args.implementation_commit)
        if args.command == "run" and verify_execution(root, freeze) != actual:
            raise N4BindingError("CLI implementation commit differs from GPU seal")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        if args.command == "run":
            output = args.output if args.output.is_absolute() else root / args.output
            relative = output.relative_to(root)
            if relative.parts[:2] != (".tmp", "calibration"):
                raise N4BindingError("failure evidence must be under .tmp/calibration") from error
            if ".." in relative.parts:
                raise N4BindingError("failure output escapes root") from error
            # Verify the existing parent chain before creating any directory.
            for parent in (output.parent, *output.parent.parents):
                if not parent.exists():
                    continue
                info = parent.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise N4BindingError("failure output contains a link/reparse point") from error
                if parent == root:
                    break
            output.parent.mkdir(parents=True, exist_ok=True)
            report = {
                "schema_version": "n4-gpu-comparison-v3",
                "precision": freeze.get("precision"),
                "variant_label": freeze.get("variant_label"),
                "status": "failed_binding",
                "gpu_execution": freeze.get("gpu_execution"),
                "observed_gpu_execution": actual,
                "requested_implementation_commit": args.implementation_commit,
                "base_commit": freeze.get("base_commit"),
                "freeze_sha256": args.freeze_sha256,
                "error": {"type": type(error).__name__, "reason": str(error)},
                "model_loaded": False,
                "environment": {"startup": startup_provenance()},
            }
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
        raise
