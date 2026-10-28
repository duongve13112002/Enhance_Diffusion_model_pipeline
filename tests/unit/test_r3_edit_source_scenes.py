"""CPU tests for the edit source scenes and the approval writer (decision 485, R-258).

Nothing here generates an image: the scene plan is only parsed, and the approval writer runs on
tiny synthetic files. Decision 340 forbids an edit hint in a scene prompt, so a lexical guard
rejects the verbs the edit prompts use; it is a floor, not a proof that a scene is hint-free.

Fail-closed allowlist invariant: an approval is written only when every case of the edit template
is named, every source file exists (or is a verified deliverable of the named generation run), and
the strict parser accepts the result; any other input writes no source file and no approval.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from test_r3_e2e_generation_driver import drv

from image_correction.edit_source_approval import ZERO_SHA256, parse_source_approval

_REPOSITORY = Path(__file__).resolve().parents[2]
_EVALUATION = _REPOSITORY / "configs" / "evaluation"
_SCRIPT = _REPOSITORY / "scripts" / "r3_e2e" / "write_source_approval.py"
_SCENES = "r3-vast-edit-sources-generation-plan.json"
_TEMPLATE = "r3-vast-edit-plan.json"
# English edit verbs and the Vietnamese ones the edit prompts use; none may open a scene prompt.
_EDIT_WORDS = re.compile(
    r"\b(add|remove|replace|change|make|turn|move|put|give|keep|show|dress|swap"
    r"|thay|đổi|bớt|thêm|xóa|làm)\b",
    re.IGNORECASE,
)


def _load() -> ModuleType:
    name = "r3_write_source_approval_under_test"
    spec = importlib.util.spec_from_file_location(name, _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


writer = _load()


def _json(name: str) -> Any:
    return json.loads((_EVALUATION / name).read_text(encoding="utf-8"))


# --- the scene plan ---------------------------------------------------------------------------


def test_the_scene_plan_has_one_scene_per_edit_case_and_parses() -> None:
    document = _json(_SCENES)
    plan = drv.parse_plan(document)
    assert plan.edit is None and plan.gemini_success_budget == 0
    template = _json(_TEMPLATE)
    assert [case.case_id for case in plan.cases] == [case["case_id"] for case in template["cases"]]
    assert {case.n for case in plan.cases} == {1}
    assert {case.allow_cloud for case in plan.cases} == {False}
    assert {case.generator_id for case in plan.cases} == {"flux2-klein"}
    assert drv.UNFROZEN_PROPOSAL_MARKER not in document["registered_set"].casefold()
    assert len({case.prompt for case in plan.cases}) == 30


def test_no_scene_prompt_carries_an_edit_hint() -> None:
    template = {case["case_id"]: case["prompt"] for case in _json(_TEMPLATE)["cases"]}
    for case in _json(_SCENES)["cases"]:
        prompt = case["prompt"]
        assert _EDIT_WORDS.search(prompt) is None, case["case_id"]
        assert prompt != template[case["case_id"]]


def test_the_user_example_scene_is_five_birds_on_a_wire() -> None:
    cases = {case["case_id"]: case["prompt"] for case in _json(_SCENES)["cases"]}
    assert "five birds" in cases["edit-cnt-02"].lower() and "wire" in cases["edit-cnt-02"].lower()


# --- the approval writer ----------------------------------------------------------------------


def _project(root: Path, *, files: bool = True) -> list[tuple[str, str]]:
    (root / "configs").mkdir(parents=True)
    (root / "configs" / _TEMPLATE).write_bytes((_EVALUATION / _TEMPLATE).read_bytes())
    pairs = [(c["case_id"], c["source_image"]) for c in _json(_TEMPLATE)["cases"]]
    if files:
        for position, (_, image) in enumerate(pairs):
            target = root / image
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"png" + bytes([position]))
    return pairs


def _arguments(root: Path, **extra: Any) -> list[str]:
    arguments = [
        "--project-root",
        str(root),
        "--template",
        f"configs/{_TEMPLATE}",
        "--approved-by",
        "user",
        "--origin",
        "flux2-laptop",
        "--output",
        "data/r3-e2e-edit/approval.json",
        "--approved-at",
        "2026-10-24T08:00:00Z",
    ]
    if extra.get("all", True):
        arguments.append("--approve-all")
    for case_id in extra.get("cases", []):
        arguments += ["--approved-case", case_id]
    for case_id in extra.get("photos", []):
        arguments += ["--user-photo", case_id]
    if extra.get("from_run") is not None:
        arguments += ["--from-run", extra["from_run"]]
    return arguments


def test_an_approval_for_every_case_is_written_and_binds_the_template(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pairs = _project(tmp_path)
    assert writer.main(_arguments(tmp_path, photos=["edit-vn-01"])) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "written"
    data = (tmp_path / "data/r3-e2e-edit/approval.json").read_bytes()
    approval = parse_source_approval(data)
    assert [source.case_id for source in approval.sources] == [case_id for case_id, _ in pairs]
    by_case = approval.by_case()
    assert (
        by_case["edit-vn-01"].origin == "user-photo"
        and by_case["edit-obj-01"].origin == "flux2-laptop"
    )
    first = by_case["edit-obj-01"]
    assert (
        first.source_sha256
        == hashlib.sha256((tmp_path / first.source_image).read_bytes()).hexdigest()
    )
    assert ZERO_SHA256 not in {source.source_sha256 for source in approval.sources}


def test_an_explicit_case_list_that_covers_the_template_is_accepted(tmp_path: Path) -> None:
    pairs = _project(tmp_path)
    assert writer.main(_arguments(tmp_path, all=False, cases=[c for c, _ in pairs])) == 0


def test_a_partial_approval_writes_nothing_and_names_the_missing_cases(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pairs = _project(tmp_path)
    assert writer.main(_arguments(tmp_path, all=False, cases=[c for c, _ in pairs[:-2]])) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["reason"] == "not_every_case_approved"
    assert report["case_ids"] == [pairs[-2][0], pairs[-1][0]]
    assert not (tmp_path / "data/r3-e2e-edit/approval.json").exists()


def test_an_unknown_case_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _project(tmp_path)
    assert writer.main(_arguments(tmp_path, photos=["edit-nope-99"])) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "case_not_in_template"


def test_a_missing_source_file_is_refused_without_a_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pairs = _project(tmp_path)
    (tmp_path / pairs[4][1]).unlink()
    assert writer.main(_arguments(tmp_path)) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["reason"] == "source_missing" and report["case_ids"] == [pairs[4][0]]
    assert not (tmp_path / "data/r3-e2e-edit/approval.json").exists()


def test_an_existing_approval_is_never_overwritten(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    assert writer.main(_arguments(tmp_path)) == 0
    capsys.readouterr()
    assert writer.main(_arguments(tmp_path)) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "approval_exists"


def test_an_output_outside_data_and_runs_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    arguments = _arguments(tmp_path)
    arguments[arguments.index("data/r3-e2e-edit/approval.json")] = "configs/approval.json"
    assert writer.main(arguments) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "output_refused"


def test_a_blank_approver_is_refused_by_the_strict_parser(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    arguments = _arguments(tmp_path)
    arguments[arguments.index("user")] = " "
    assert writer.main(arguments) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "approval_approver_invalid"
    assert not (tmp_path / "data/r3-e2e-edit/approval.json").exists()


def _scene_run(root: Path, pairs: list[tuple[str, str]], *, break_case: str | None = None) -> None:
    run_dir = root / "runs" / "r3-vast-edit-sources" / "run-1"
    for position, (case_id, _) in enumerate(pairs):
        case_dir = run_dir / case_id
        case_dir.mkdir(parents=True)
        image = b"scene" + bytes([position])
        (case_dir / "deliverable.png").write_bytes(image)
        status = "failed" if case_id == break_case else "completed"
        (case_dir / "terminal.json").write_text(
            json.dumps(
                {
                    "status": status,
                    "driver_wall_seconds": 5,
                    "deliverable_file": "deliverable.png",
                    "deliverable_sha256": hashlib.sha256(image).hexdigest(),
                }
            ),
            encoding="utf-8",
        )


def test_missing_sources_are_copied_from_a_verified_scene_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pairs = _project(tmp_path, files=False)
    _scene_run(tmp_path, pairs)
    assert writer.main(_arguments(tmp_path, from_run="runs/r3-vast-edit-sources/run-1")) == 0
    capsys.readouterr()
    approval = parse_source_approval((tmp_path / "data/r3-e2e-edit/approval.json").read_bytes())
    assert (tmp_path / pairs[0][1]).read_bytes() == b"scene\x00"
    assert approval.by_case()[pairs[0][0]].source_sha256 == hashlib.sha256(b"scene\x00").hexdigest()


def test_an_unusable_scene_writes_no_source_and_no_approval(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pairs = _project(tmp_path, files=False)
    _scene_run(tmp_path, pairs, break_case=pairs[7][0])
    assert writer.main(_arguments(tmp_path, from_run="runs/r3-vast-edit-sources/run-1")) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["reason"] == "source_scene_unusable" and report["case_ids"] == [pairs[7][0]]
    assert not (tmp_path / "data").exists()


def test_the_written_approval_binds_the_template_end_to_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from image_correction.edit_source_approval import bind_template

    _project(tmp_path)
    assert writer.main(_arguments(tmp_path)) == 0
    capsys.readouterr()
    approval = parse_source_approval((tmp_path / "data/r3-e2e-edit/approval.json").read_bytes())
    bound = bind_template(_json(_TEMPLATE), approval)
    plan = drv.parse_plan(bound)
    assert ZERO_SHA256 not in {case.source_sha256 for case in plan.cases}
