"""Three targeted copied-source mutants; sequential pytest with explicit child source binding."""

from pathlib import Path
import hashlib
import json
import shutil
import subprocess

from evidence import ROOT, REPORT, SCRATCH, PYTHON, environment

changed = ["src/image_correction/image_generation.py", "src/image_correction/editor_process.py",
           "src/image_correction/image_generation_client.py", "src/image_correction/qwen21_editor.py",
           "tests/unit/test_claude_call_ledger.py", "tests/unit/test_r3_sqlite_generation_json.py"]
cases = [
    ("control", None, None, None, ["tests/unit/test_r3_sqlite_generation_json.py", "tests/unit/test_claude_call_ledger.py::test_child_exit_after_dispatch_claim_is_durably_charged"]),
    ("M1-policy-byte", "src/image_correction/qwen21_editor.py", "len(value.encode(\"utf-8\")) > MAX_CONFIG_BYTES", "len(value.encode(\"utf-8\")) > MAX_CONFIG_BYTES * 2", ["tests/unit/test_r3_sqlite_generation_json.py", "-k", "bytes"]),
    ("M2-request-depth", "src/image_correction/image_generation.py", "GenerationRequest, json.dumps(row, allow_nan=False), max_depth=MAX_STORED_JSON_DEPTH", "GenerationRequest, json.dumps(row, allow_nan=False), max_depth=MAX_STORED_JSON_DEPTH * 2", ["tests/unit/test_r3_sqlite_generation_json.py::test_worker_request_depth_refuses_before_model_parser"]),
    ("M3-child-origin", "tests/unit/test_claude_call_ledger.py", '        PYTHONPATH=(Path(__file__).resolve().parents[2] / "src").as_posix(),\n', "", ["tests/unit/test_claude_call_ledger.py::test_child_exit_after_dispatch_claim_is_durably_charged"]),
]
receipts = []
for label, relative, old, new, selection in cases:
    tree = SCRATCH / label
    assert not tree.exists()
    shutil.copytree(SCRATCH / "before", tree)
    for member in changed:
        shutil.copyfile(ROOT / member, tree / member)
    env = environment(tree / "src")
    code = "import image_correction; from pathlib import Path; assert Path(image_correction.__file__).resolve() == Path(" + repr(str(tree / "src/image_correction/__init__.py")) + ")"
    subprocess.run([str(PYTHON), "-s", "-B", "-X", "faulthandler", "-c", code], env=env, check=True, cwd=tree)
    if relative:
        path = tree / relative
        text = path.read_text(encoding="utf-8")
        assert text.count(old) == 1, label
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    args = [str(PYTHON), "-s", "-B", "-X", "faulthandler", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", f"pythonpath={(tree / 'src').as_posix()}", f"--basetemp={SCRATCH / ('pytest-' + label)}", *selection]
    with (REPORT / f"{label}.txt").open("w", encoding="utf-8", newline="\n") as output:
        result = subprocess.run(args, cwd=tree, env=env, stdout=output, stderr=subprocess.STDOUT)
    text = (REPORT / f"{label}.txt").read_text(encoding="utf-8")
    if relative is None:
        assert result.returncode == 0, text
    else:
        assert result.returncode == 1 and "FAILED" in text and "ERROR collecting" not in text, text
        assert ("DID NOT RAISE" in text or "unguarded request parser" in text or "assert 1 == 7" in text), text
    receipts.append({"label": label, "relative": relative, "old": old, "new": new,
                     "args": args, "exit_code": result.returncode, "origin_verified": True,
                     "last_lines": text.splitlines()[-4:]})
    print(label, result.returncode, text.splitlines()[-1], flush=True)
(REPORT / "mutants.json").write_text(json.dumps(receipts, indent=2) + "\n", encoding="utf-8", newline="\n")
