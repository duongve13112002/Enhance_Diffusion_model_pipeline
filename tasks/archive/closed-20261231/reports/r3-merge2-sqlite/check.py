"""Sequential CPU checks with canonical Python and worktree-local temporary storage."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time

from evidence import environment, dump, ROOT, REPORT, SCRATCH, PYTHON


def main() -> None:
    source = SCRATCH / "before/src" if sys.argv[1] == "before" else ROOT / "src"
    env = environment(source)
    sys.path.insert(0, str(source))
    import image_correction
    import pip

    assert Path(sys.executable).resolve() == PYTHON.resolve()
    assert Path(image_correction.__file__).resolve() == source / "image_correction/__init__.py"
    origin = {"python": sys.executable, "version": sys.version, "pip": pip.__version__, "origin": image_correction.__file__}
    dump(REPORT / "environment.json", origin)
    print(json.dumps(origin), flush=True)
    label = sys.argv[1]
    if label in {"ruff", "format"}:
        changed = subprocess.check_output(["git", "diff", "--name-only", "HEAD", "--", "src", "tests", "scripts"], cwd=ROOT).decode().splitlines()
        paths = [relative for relative in changed if relative.endswith(".py")]
        paths += ["tests/unit/test_r3_sqlite_generation_json.py"]
        args = [str(PYTHON), "-B", "-X", "faulthandler", "-m", "ruff"]
        args += ["check"] if label == "ruff" else ["format", "--check"]
        args += paths
    elif label == "mypy":
        args = [str(PYTHON), "-B", "-X", "faulthandler", "-m", "mypy", "--config-file", "pyproject.toml", "src"]
    elif label in {"pytest", "before"}:
        selection = "before" if label == "before" else sys.argv[2]
        files = (REPORT / f"{selection}-selection.txt").read_text(encoding="utf-8").splitlines()
        args = [str(PYTHON), "-B", "-X", "faulthandler", "-m", "pytest", "-q", "-n", "2", "-p", "no:cacheprovider", "-o", f"pythonpath={source.as_posix()}", f"--basetemp={SCRATCH / ('pytest-' + selection)}", f"--junitxml={REPORT / (selection + '.xml')}", *files]
        if selection == "shared-unused":
            args += ["-k", "not test_windows_venv_launcher_and_real_child_share_the_owned_job and not test_two_loopback_listeners_keep_dummy_keys_isolated_during_overlap and not test_each_service_inbound_uses_scoped_dummy_key_and_tls and not test_loopback_tls_verifies_ca_hostname_and_key_without_plaintext and not test_loopback_tls_rejects_expired_leaf"]
        if selection == "core":
            args += ["--deselect=tests/unit/test_claude_call_ledger.py::test_child_exit_after_dispatch_claim_is_durably_charged"]
        label = selection
    else:
        raise AssertionError(label)
    started = time.monotonic()
    with (REPORT / f"{label}.txt").open("w", encoding="utf-8", newline="\n") as handle:
        result = subprocess.run(args, cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT)
    receipt = {"label": label, "args": args, "exit_code": result.returncode, "seconds": time.monotonic() - started}
    dump(REPORT / f"{label}-command.json", receipt)
    print(json.dumps(receipt), flush=True)
    print((REPORT / f"{label}.txt").read_text(encoding="utf-8")[-10000:], flush=True)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
