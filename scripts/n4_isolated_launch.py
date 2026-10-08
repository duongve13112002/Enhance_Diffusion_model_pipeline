"""Stdlib admission for a clean Git-created N4 worktree, not a hostile-code sandbox.

Run with -I -B. Installed venv startup hooks have already run; their provenance
is recorded, but same-user replacement of Python, Git or this launcher is outside
the PM's accidental-drift threat model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import runpy
import stat
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

# Protocol-bound: admission closure and dispatch allowlist.
ADMISSION_FILES = (
    "scripts/n4_isolated_launch.py",
    "scripts/n4_gpu_comparison.py",
    "scripts/n4_artifact_bootstrap.py",
    "src/image_correction/n4_binding.py",
    "scripts/n4_gpu_release_fix2.ps1",
)
ENTRYPOINTS = {
    "bootstrap": "scripts/n4_artifact_bootstrap.py",
    "comparison": "scripts/n4_gpu_comparison.py",
}


def checked_bytes(path: Path) -> bytes:
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("launch path contains a link/reparse point")
    return path.read_bytes().replace(b"\r\n", b"\n")


def admit(root: Path, commit: str, powershell_path: Path) -> dict[str, str]:
    """Hash all launch bytes before executing the worktree verifier or package."""
    if not sys.flags.isolated:
        raise ValueError("N4 launcher requires python -I")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("full lowercase implementation commit required")
    hashes = {}
    for relative in ADMISSION_FILES:
        blob = subprocess.run(
            ["git", "-C", str(root), "show", f"{commit}:{relative}"],
            capture_output=True,
            check=True,
        ).stdout
        expected = hashlib.sha256(blob).hexdigest()
        if hashlib.sha256(checked_bytes(root / relative)).hexdigest() != expected:
            raise ValueError("launch hash mismatch: " + relative)
        if (
            relative.endswith(".ps1")
            and hashlib.sha256(checked_bytes(powershell_path)).hexdigest() != expected
        ):
            raise ValueError("executing PowerShell hash mismatch")
        hashes[relative] = expected
    return hashes


def verify_result(root: Path, freeze_path: Path, report_path: Path) -> None:
    seal = json.loads(freeze_path.read_bytes())
    report = json.loads(report_path.read_bytes())
    assert report["allocator_returned_to_baseline"] is True
    assert report["device_free_returned_to_baseline"] is True
    assert report["status"] in {"diagnostics_only", "completed_with_omissions"}
    assert report["gpu_execution"] == seal["gpu_execution"]
    assert report["precision"] == seal["precision"]
    assert report["variant_label"] == seal["variant_label"]
    precision = seal["precision"]
    for record in (report["warmup"], report["environment"], report["settings"]):
        assert record["dtype"] == precision["dtype"]
        assert record["allow_tf32"] is precision["allow_tf32"]
    for record in (report["warmup"], report["environment"]):
        assert record["matmul_allow_tf32"] is precision["allow_tf32"]
        assert record["cudnn_allow_tf32"] is precision["allow_tf32"]
    assert report["resource_admission"]["dtype"] == precision["dtype"]
    assert report["warmup"]["model_loaded"] is False
    assert report["environment"]["startup"]["python_isolated"] is True
    assert report["warmup"]["post"] == report["vram_before"]
    assert report["vram_before"]["allocated_bytes"] == 0
    assert report["vram_before"]["reserved_bytes"] == 0
    metrics_path = (root / report["pilot_report"]).resolve()
    if not metrics_path.is_relative_to(root.resolve() / ".tmp/calibration"):
        raise ValueError("metrics evidence escapes calibration directory")
    checked_bytes(metrics_path)
    metrics_data = metrics_path.read_bytes()
    assert hashlib.sha256(metrics_data).hexdigest() == report["pilot_report_sha256"]
    metrics = json.loads(metrics_data)
    assert metrics["gpu_execution"] == seal["gpu_execution"]
    assert metrics["precision"] == precision
    assert metrics["settings"]["dtype"] == precision["dtype"]
    assert metrics["settings"]["allow_tf32"] is precision["allow_tf32"]
    assert metrics["base_commit"] == seal["base_commit"]
    print(json.dumps({k: report[k] for k in ("status", "warmup", "vram_before", "vram_after")}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-root", type=Path, required=True)
    parser.add_argument("--implementation-commit", required=True)
    parser.add_argument("--powershell-path", type=Path, required=True)
    parser.add_argument("--entrypoint", choices=(*ENTRYPOINTS, "verify"), required=True)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = args.code_root.absolute()
    sys.dont_write_bytecode = True  # -I ignores PYTHONDONTWRITEBYTECODE; also pass -B.
    try:
        hashes = admit(root, args.implementation_commit, args.powershell_path.absolute())
        verifier = runpy.run_path(str(root / "src/image_correction/n4_binding.py"))
        verifier["execution_binding"](root, args.implementation_commit)
        print(json.dumps({"launch_sha256": hashes, "startup": verifier["startup_provenance"]()}))
        arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
        if args.entrypoint == "verify":
            if len(arguments) != 2:
                raise ValueError("verify requires freeze and report paths")
            verify_result(root, root / arguments[0], root / arguments[1])
            return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(2, f"N4 isolated launch refused: {error}\n")
    sys.path.insert(0, str(root / "src"))
    spec = find_spec("image_correction")
    if (
        spec is None
        or spec.origin is None
        or Path(spec.origin).parent != root / "src/image_correction"
    ):
        parser.exit(2, "N4 isolated package origin mismatch\n")
    entrypoint = root / ENTRYPOINTS[args.entrypoint]
    sys.argv = [str(entrypoint), *arguments]
    runpy.run_path(str(entrypoint), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
