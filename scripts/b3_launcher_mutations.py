"""Serial, changed-line copied-source mutants; never launches models or providers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = "src/image_correction/b3_cluster_smoke.py"
TEST = "tests/unit/test_b3_cluster_smoke.py"


def main() -> int:
    source = (ROOT / MODULE).read_text(encoding="utf-8")
    mutants = (
        (
            "a3-editor-route-raw-key",
            'BEARER_ROUTES = frozenset({("editor", IMAGES_EDIT_PATH)})',
            "BEARER_ROUTES: frozenset[tuple[str, str]] = frozenset()",
            "authorization_scheme or real_images_edit",
        ),
        (
            "a3-sam-bearer-key",
            "if service in RAW_KEY_SERVICES and (service, path) not in BEARER_ROUTES:",
            'if service == "editor" and (service, path) not in BEARER_ROUTES:',
            "authorization_scheme or real_segment",
        ),
        (
            "a3-text-part-content-type",
            "if media is not None:",
            "if True:",
            "multipart_text or real_images_edit",
        ),
        (
            "a3-late-failure-ignored",
            "            if worker_error is not None:\n"
            "                raise worker_error\n"
            "            if not outstanding:",
            "            if worker_error is not None and not outstanding:\n"
            "                raise worker_error\n"
            "            if not outstanding:",
            "late_worker",
        ),
        (
            "a3-probe-deadline-ignored",
            "                if now >= probe_limit:",
            "                if False:",
            "stuck_probe",
        ),
    )
    scratch = ROOT / ".tmp/b3l/a3/mutants"
    if scratch.exists():
        raise RuntimeError("mutation scratch must be new")
    scratch.mkdir(parents=True)
    reports = ROOT / ".tmp/b3l/reports"
    reports.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, object]] = []
    try:
        for name, before, after, selection in mutants:
            copied = scratch / name
            copied.mkdir()
            shutil.copytree(
                ROOT / "src", copied / "src", ignore=shutil.ignore_patterns("__pycache__")
            )
            if source.count(before) != 1:
                raise RuntimeError(f"mutation anchor is not unique: {name}")
            changed = source.replace(before, after)
            (copied / MODULE).write_text(changed, encoding="utf-8")
            # The real-route tests import sibling test helpers, so the test tree is copied whole.
            shutil.copytree(
                ROOT / "tests", copied / "tests", ignore=shutil.ignore_patterns("__pycache__")
            )
            (copied / "configs/services").mkdir(parents=True)
            (copied / "scripts").mkdir()
            for relative in ("scripts/b3-launcher.example.json", "pyproject.toml"):
                shutil.copyfile(ROOT / relative, copied / relative)
            for profile in (ROOT / "configs/services").glob("*.example.yaml"):
                shutil.copyfile(profile, copied / "configs/services" / profile.name)
            copied_source = copied / "src"
            # The origin assertion executes before pytest imports any application module.
            bootstrap = (
                "import pathlib,sys; import image_correction.b3_cluster_smoke as m; "
                "import image_correction; "
                "assert pathlib.Path(image_correction.__file__).resolve().parent == "
                "pathlib.Path(m.__file__).resolve().parent; "
                "assert pathlib.Path(m.__file__).resolve() == "
                f"pathlib.Path({str(copied / MODULE)!r}).resolve(); "
                "import pytest; sys.exit(pytest.main(sys.argv[1:]))"
            )
            env = dict(os.environ)
            temp = copied / "env"
            temp.mkdir()
            env.update(
                PYTHONPATH=str(copied_source),
                PYTHONNOUSERSITE="1",
                PYTHONDONTWRITEBYTECODE="1",
                TMP=str(temp),
                TEMP=str(temp),
                TMPDIR=str(temp),
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    bootstrap,
                    "-p",
                    "no:cacheprovider",
                    "-o",
                    f"pythonpath={copied_source}",
                    f"--basetemp={copied / 'pytest'}",
                    str(copied / TEST),
                    "-k",
                    selection,
                    "-q",
                    "--tb=short",
                ],
                cwd=copied,
                env=env,
                capture_output=True,
                timeout=120,
                check=False,
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),  # decision 756; 0 off Windows
            )
            output = completed.stdout.decode("utf-8", errors="replace")
            killed = (
                completed.returncode == 1
                and "FAILED " in output
                and (
                    "AssertionError" in output
                    or "DID NOT RAISE" in output
                    or "\nE   assert " in output
                )
            )
            results.append(
                {
                    "name": name,
                    "test": selection,
                    "exit_code": completed.returncode,
                    "status": "killed" if killed else "invalid_or_survived",
                    "copied_import_origin_asserted": True,
                    "mutant_sha256": hashlib.sha256(changed.encode()).hexdigest(),
                }
            )
            # Logs contain only synthetic test data; no generated runtime material is printed.
            (reports / f"mutant-{name}.txt").write_text(output, encoding="utf-8")
            print(json.dumps(results[-1]))
    finally:
        shutil.rmtree(scratch)
    (reports / "attempt3-mutations.json").write_text(
        json.dumps(
            {
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "results": results,
                "old_mutants": "not_run: Attempt 2 mutants target lines unchanged in Attempt 3",
                "reviewer_mutants": "not_run: reviewer probes are now tracked regressions",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return 0 if all(item["status"] == "killed" for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
