"""hooks/question_guard.py (PreToolUse on ArtifactData, decision 503): a question with options needs verified evidence.

The input shape comes from PM session transcripts: `tool_input` = {action, url, collection, doc_id, data, if_version};
`action: "batch"` carries `writes: [{op, collection, doc_id, data, if_version}]`.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import guard_config as gc
import pytest
import question_guard as qg

HOOK = Path(qg.__file__).resolve()
URL = "https://claude.ai/artifact/x"
OPTIONS = [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]


def question(**data: Any) -> dict[str, Any]:
    return {"title": "t", "order": 1, "options": OPTIONS, **data}


def single(action: str, data: dict[str, Any], collection: str = "questions") -> dict[str, Any]:
    return {
        "tool_name": "ArtifactData",
        "tool_input": {
            "action": action,
            "url": URL,
            "collection": collection,
            "doc_id": "q-1",
            "data": data,
        },
    }


def batch(*writes: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_name": "ArtifactData",
        "tool_input": {"action": "batch", "url": URL, "writes": list(writes)},
    }


def item(op: str, data: dict[str, Any], collection: str = "questions") -> dict[str, Any]:
    return {"op": op, "collection": collection, "doc_id": "q-2", "data": data}


def _copy_tree(tmp: Path, cfg: dict[str, Any]) -> Path:
    """Copy the hook under `tmp` with `cfg` as its guard config; return the copied script."""
    tools = tmp / "tools" / "agent-workflow"
    (tools / "hooks").mkdir(parents=True)
    for name in ("guard_config.py", "question_guard.py"):
        (tools / "hooks" / name).write_bytes((HOOK.parent / name).read_bytes())
    (tools / "guard_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return tools / "hooks" / "question_guard.py"


BLOCK_SCRIPT: Path | None = None


@pytest.fixture(scope="module", autouse=True)
def _block_tree(tmp_path_factory: pytest.TempPathFactory) -> None:
    # The committed mode is a deployment choice (decision 509 runs it as `warn`); the default
    # tests pin the blocking behaviour on a copy so they do not depend on that choice.
    global BLOCK_SCRIPT
    cfg = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    cfg["question_guard"]["mode"] = "block"
    BLOCK_SCRIPT = _copy_tree(tmp_path_factory.mktemp("block"), cfg)


def run(
    event: Any, cfg: dict[str, Any] | None = None, tmp: Path | None = None
) -> tuple[int, str, str]:
    """Run the real hook process; `cfg` is a replacement guard config written into a copied tree under `tmp`."""
    assert BLOCK_SCRIPT is not None
    script = BLOCK_SCRIPT
    if cfg is not None:
        assert tmp is not None
        script = _copy_tree(tmp, cfg)
    proc = subprocess.run(
        [sys.executable, "-B", "-I", str(script)],
        input=event if isinstance(event, str) else json.dumps(event),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


GOOD = [
    ["tools/agent-workflow/hooks/tool_guard.py:123", "decision 148"],  # one per option
    ["user words: 'ok 3 hook'"],  # one for the whole question
]


@pytest.mark.parametrize("verified", GOOD)
def test_set_with_evidence_passes(verified: list[str]) -> None:
    assert run(single("set", question(verified=verified))) == (0, "", "")


@pytest.mark.parametrize(
    "data",
    [
        question(),
        question(verified=[]),
        question(verified=[""]),
        question(verified=["   "]),
        question(verified="decision 148"),
        question(verified=None),
        question(verified=[1]),
        question(verified=["a", ""]),
        question(verified=["a", "b", "c"]),  # three entries for two options
    ],
)
def test_set_without_valid_evidence_is_blocked(data: dict[str, Any]) -> None:
    code, out, err = run(single("set", data))
    assert code == 2, (out, err)
    assert "BLOCKED by question_guard" in err
    assert "q-1" in err


def test_batch_set_is_checked_and_names_the_bad_item() -> None:
    good = item("set", question(verified=["decision 1"]))
    bad = item("set", question())
    assert run(batch(good, good))[0] == 0
    code, _out, err = run(batch(good, bad))
    assert code == 2
    assert "q-2" in err


def test_status_answer_updates_pass() -> None:
    update = {"status": "answered", "answer": "A", "pm_status": "noted"}
    assert run(single("update", update))[0] == 0
    assert run(batch(item("update", update)))[0] == 0


def test_update_that_sets_options_needs_evidence_too() -> None:
    assert run(single("update", {"options": OPTIONS}))[0] == 2
    assert run(single("update", {"options": OPTIONS, "verified": ["decision 1"]}))[0] == 0


def test_set_without_options_passes() -> None:
    assert run(single("set", {"title": "free text question"}))[0] == 0


@pytest.mark.parametrize(
    "event",
    [
        single("set", question(), collection="notes"),  # another collection
        single("list", {}),
        single("get", {}),
        {"tool_name": "ArtifactData", "tool_input": {"action": "list", "collection": "questions"}},
        {"tool_name": "Bash", "tool_input": {"command": "x"}},
        {"tool_name": "ArtifactData", "tool_input": "not a dict"},
        {"tool_name": "ArtifactData", "tool_input": {"action": "batch", "writes": "no"}},
        {"tool_name": "ArtifactData", "tool_input": {"action": "batch", "writes": [3, None]}},
        {
            "tool_name": "ArtifactData",
            "tool_input": {"action": "set", "collection": "questions", "data": "x"},
        },
        {"tool_name": "ArtifactData"},
        [],
    ],
)
def test_other_calls_pass(event: Any) -> None:
    assert run(event) == (0, "", "")


@pytest.mark.parametrize("raw", ["", "not json", "{", "null", "﻿{}"])
def test_unreadable_input_passes_silently(raw: str) -> None:
    assert run(raw) == (0, "", "")


def test_batch_inherits_the_top_level_collection() -> None:
    event = batch({"op": "set", "doc_id": "q-3", "data": question()})
    event["tool_input"]["collection"] = "questions"
    assert run(event)[0] == 2


def test_override_collection_and_field(tmp_path: Path) -> None:
    cfg = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    cfg["question_guard"].update(
        {"mode": "block", "collection": "asks", "verified_field": "evidence"}
    )
    assert run(single("set", question(), "questions"), cfg, tmp_path)[0] == 0
    code = run(single("set", question(verified=["x"]), "asks"), cfg, tmp_path / "b")[0]
    assert code == 2  # the field is now `evidence`
    assert run(single("set", question(evidence=["x"]), "asks"), cfg, tmp_path / "c")[0] == 0


def test_mode_warn_and_off(tmp_path: Path) -> None:
    cfg = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    cfg["question_guard"]["mode"] = "warn"
    code, out, err = run(single("set", question()), cfg, tmp_path / "w")
    assert code == 0 and err == ""
    assert "question_guard" in json.loads(out)["hookSpecificOutput"]["additionalContext"]
    cfg = copy.deepcopy(cfg)
    cfg["question_guard"]["mode"] = "off"
    assert run(single("set", question()), cfg, tmp_path / "o") == (0, "", "")


def test_invalid_config_fails_open_with_one_line(tmp_path: Path) -> None:
    cfg = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    del cfg["question_guard"]["verified_field"]
    code, out, err = run(single("set", question()), cfg, tmp_path)
    assert code == 0 and err == ""
    assert (
        "question_guard config invalid"
        in json.loads(out)["hookSpecificOutput"]["additionalContext"]
    )


@pytest.mark.parametrize(
    ("field", "value"), [("mode", "maybe"), ("collection", ""), ("verified_field", 3)]
)
def test_invalid_question_guard_config_is_refused(field: str, value: Any) -> None:
    data = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    data["question_guard"][field] = value
    with pytest.raises(gc.ConfigError):
        gc.validate(data)


def test_missing_question_guard_section_is_refused() -> None:
    data = json.loads(gc.DEFAULT_PATH.read_text(encoding="utf-8"))
    del data["question_guard"]
    with pytest.raises(gc.ConfigError, match="question_guard"):
        gc.validate(data)
