"""Prove inherited authorization-pin drift on an isolated archived parent."""

from pathlib import Path
import json
import subprocess
import sys
import zipfile

from evidence import ROOT, REPORT, SCRATCH, PYTHON, PARENT, environment, flatten, dump

if sys.argv[1] == "prepare":
    archive = SCRATCH / "parent-tests.zip"
    args = ["git", "archive", "--format=zip", f"--output={archive}", PARENT, "tests", "scripts"]
    subprocess.run(args, cwd=ROOT, check=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(SCRATCH / "parent")
    dump(REPORT / "parent-control-archive.json", args)
elif sys.argv[1] == "test":
    tree = SCRATCH / "parent"
    env = environment(tree / "src")
    code = "import image_correction; from pathlib import Path; assert Path(image_correction.__file__).resolve() == Path(" + repr(str(tree / "src/image_correction/__init__.py")) + ")"
    subprocess.run([str(PYTHON), "-s", "-B", "-X", "faulthandler", "-c", code], env=env, check=True, cwd=tree)
    args = [str(PYTHON), "-s", "-B", "-X", "faulthandler", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", f"pythonpath={(tree / 'src').as_posix()}", f"--basetemp={SCRATCH / 'pytest-parent-pin'}", "tests/unit/test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields"]
    with (REPORT / "parent-authorization-pin.txt").open("w", encoding="utf-8", newline="\n") as output:
        result = subprocess.run(args, cwd=tree, env=env, stdout=output, stderr=subprocess.STDOUT)
    dump(REPORT / "parent-authorization-pin-command.json", {"args": args, "exit_code": result.returncode})
    assert result.returncode == 1
    print((REPORT / "parent-authorization-pin.txt").read_text(encoding="utf-8")[-4000:])
elif sys.argv[1] == "diff":
    tree = SCRATCH / "parent"
    sys.path[:0] = [str(tree / "src"), str(tree / "tests/unit"), str(tree)]
    import image_correction
    assert Path(image_correction.__file__).resolve() == tree / "src/image_correction/__init__.py"
    from test_reviewed_authorizations import _stored_review_probe
    from image_correction.reviewed_authorizations import encode_reviewed_execution_authorization
    from dataclasses import replace
    from datetime import datetime, UTC
    _, _, authorization, _ = _stored_review_probe()
    authorization = replace(authorization, created_at=datetime(2028, 1, 1, tzinfo=UTC))
    actual = flatten(json.loads(encode_reviewed_execution_authorization(authorization)))
    expected = flatten(json.loads((tree / "tests/fixtures/reviewed-authorization-v2-a3-pin.json").read_bytes()))
    changes = [{"path": key, "expected": expected.get(key), "actual": actual.get(key)} for key in sorted(actual.keys() | expected.keys()) if actual.get(key) != expected.get(key)]
    dump(REPORT / "authorization-pin-drift.json", {"parent": PARENT, "fields": changes})
    print(json.dumps(changes, indent=2))
