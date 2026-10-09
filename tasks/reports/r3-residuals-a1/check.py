"""Serial scoped check runner with explicit source origin and owned scratch."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
PYTHON = Path("D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe")
REPORTS = Path(__file__).resolve().parent
SCRATCH = ROOT / ".tmp/r3-residuals-a1"


def run(tag: str, arguments: list[str], *, root: Path = ROOT) -> int:
    temp = SCRATCH / "temp"
    temp.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment.pop("ANTHROPIC_BASE_URL", None)
    environment.update(
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONFAULTHANDLER="1",
        PYTHONPATH=(root / "src").as_posix(),
        MYPYPATH=(root / "src").as_posix(),
        TEMP=temp.as_posix(),
        TMP=temp.as_posix(),
        HYPOTHESIS_STORAGE_DIRECTORY=(SCRATCH / "hypothesis").as_posix(),
        RUFF_CACHE_DIR=(SCRATCH / "ruff").as_posix(),
        MYPY_CACHE_DIR=(SCRATCH / "mypy").as_posix(),
    )
    origin = subprocess.run(
        [
            str(PYTHON),
            "-s",
            "-B",
            "-c",
            "import image_correction, os; from pathlib import Path; "
            "assert Path(image_correction.__file__).resolve().parent.parent == "
            "Path(os.environ['PYTHONPATH']).resolve(); print(image_correction.__file__)",
        ],
        cwd=root,
        env=environment,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert origin.returncode == 0, origin.stderr
    command = [str(PYTHON), "-s", "-B", "-X", "faulthandler", *arguments]
    if arguments[:2] == ["-m", "pytest"]:
        command.extend(
            [
                "-n",
                "0",
                "-o",
                f"pythonpath={(root / 'src').as_posix()}",
                "-o",
                f"cache_dir={(SCRATCH / 'pytest-cache').as_posix()}",
                "--basetemp",
                (SCRATCH / f"pytest-{tag}").as_posix(),
            ]
        )
    receipt = {
        "argv": command,
        "cwd": root.as_posix(),
        "origin": origin.stdout.strip(),
        "environment": {
            key: environment[key]
            for key in ("PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "TEMP", "TMP")
        },
    }
    output = REPORTS / f"{tag}.txt"
    receipt_path = REPORTS / f"{tag}-command.json"
    with output.open("w", encoding="utf-8", newline="\n") as handle:
        process = subprocess.Popen(
            command,
            cwd=root,
            env=environment,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
        receipt["pid"] = process.pid
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        try:
            code = process.wait(timeout=1200)
        finally:
            if process.poll() is None:
                owner = psutil.Process(process.pid)
                for child in reversed(owner.children(recursive=True)):
                    child.kill()
                    child.wait(timeout=30)
                process.kill()
            process.wait(timeout=30)
    receipt["exit_code"] = code
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(output.read_text(encoding="utf-8")[-6500:])
    return code


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1], sys.argv[2:]))
