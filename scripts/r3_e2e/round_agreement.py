"""Wire the judge-versus-user agreement to the R3 Vast round (decisions 483, 484; R-261, G14).

Two steps around the existing A0 tools (``scripts/r3_a0``):

``build-rubric``  makes the round rubric from the registered job sets and the runs that delivered
                  their images. Output feeds ``scripts/r3_a0/label_page.py`` (the user's labels)
                  and ``scripts/r3_a0/vlm_judge_reader.py`` (the 27B judge rows).
``compare``       pairs the user's labels with the judge rows through ``agreement.compare``, copies
                  the planner-verifier ``relation`` and ``independence_scope`` from the runs' job
                  records (refusing a missing, mixed or unexpected value), refuses any missing
                  label, and states the option-B rule when the agreement is not at the target.

A set is ``KEY=PLAN:RUN``: a registered plan (project-relative), and the run id of its finished
run under that plan's ``output_root``. The alpha, the target and the expected relation are command
line values, never source constants. Exit codes: 0 done; 1 the option-B rule applies (report
written); 2 a refusal (one JSON line with a closed code).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from image_correction.followup_edit_plan import FollowupPlanError, read_generation_outcomes
from image_correction.judging_evidence import part_a_labels_are_legacy
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.round_agreement import (
    RoundAgreementError,
    SetImage,
    build_round_rubric,
    check_relation,
    image_id,
    parse_requirements,
    require_complete_labels,
    round_report,
)

_A0 = Path(__file__).resolve().parents[1] / "r3_a0"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SET_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_DATA_DIRS = {"evaluation-data", "data", "runs"}
# Protocol-bound parser limits.
MAX_JSON_BYTES = 16_777_216
MAX_ROWS = 200_000


class RoundError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _a0(name: str) -> ModuleType:
    """An A0 script, loaded by path (the A0 scripts import their own siblings by directory)."""

    if str(_A0) not in sys.path:
        sys.path.insert(0, str(_A0))
    key = f"r3_round_a0_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, _A0 / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RoundError("a0_tool_unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


def _read_bytes(paths: ProjectPaths, path: Path | str, code: str) -> bytes:
    try:
        target = paths.resolve(
            path, approved_directories=_DATA_DIRS | {"configs"}, require_exists=True
        )
        with target.open("rb") as handle:
            data = handle.read(MAX_JSON_BYTES + 1)
    except (ProjectPathError, OSError):
        raise RoundError(f"{code}_unreadable") from None
    if len(data) > MAX_JSON_BYTES:
        raise RoundError(f"{code}_too_large")
    return data


def _json(data: bytes, code: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RoundError(f"{code}_not_json") from None


def parse_set(text: str) -> tuple[str, Path, str]:
    key, separator, rest = text.partition("=")
    plan, colon, run = rest.rpartition(":")
    if not separator or not colon or _SET_KEY.fullmatch(key) is None or not plan:
        raise RoundError("set_invalid")
    if _RUN_ID.fullmatch(run) is None:
        raise RoundError("run_id_invalid")
    return key, Path(plan), run


class _Set:
    def __init__(self, paths: ProjectPaths, key: str, plan_path: Path, run_id: str) -> None:
        document = _json(_read_bytes(paths, plan_path, "plan"), "plan")
        cases = document.get("cases") if isinstance(document, dict) else None
        output_root = document.get("output_root") if isinstance(document, dict) else None
        if not isinstance(cases, list) or not isinstance(output_root, str) or not cases:
            raise RoundError("plan_invalid")
        self.key, self.run_id, self.plan_path = key, run_id, plan_path
        self.prompts: dict[str, str] = {}
        for case in cases:
            prompt = case.get("prompt", case.get("edit_prompt")) if isinstance(case, dict) else None
            case_id = case.get("case_id") if isinstance(case, dict) else None
            if (
                not isinstance(case_id, str)
                or not isinstance(prompt, str)
                or case_id in self.prompts
            ):
                raise RoundError("plan_invalid")
            self.prompts[case_id] = prompt
        try:
            self.run_dir = paths.resolve(output_root, approved_directories={"runs"}) / run_id
        except ProjectPathError:
            raise RoundError("run_refused") from None
        if not self.run_dir.is_dir():
            raise RoundError("run_missing")
        self.plan_sha256 = _sha256(_read_bytes(paths, plan_path, "plan"))
        self.paths = paths

    def images(self) -> list[SetImage]:
        outcomes = read_generation_outcomes(self.run_dir, self.paths.root, list(self.prompts))
        return [
            SetImage(case_id, prompt, outcomes[case_id].deliverable_path)
            for case_id, prompt in self.prompts.items()
        ]

    def job_documents(self, case_id: str) -> list[object]:
        target = self.run_dir / case_id / "job.json"
        try:
            with target.open("rb") as handle:
                data = handle.read(MAX_JSON_BYTES + 1)
            return [json.loads(data.decode("utf-8"))] if len(data) <= MAX_JSON_BYTES else []
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return []


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sets(paths: ProjectPaths, specs: Sequence[str]) -> dict[str, _Set]:
    sets: dict[str, _Set] = {}
    for spec in specs:
        key, plan, run = parse_set(spec)
        if key in sets:
            raise RoundError("set_duplicate")
        sets[key] = _Set(paths, key, plan, run)
    if not sets:
        raise RoundError("set_missing")
    return sets


def _write_new(paths: ProjectPaths, output: Path, text: str) -> str:
    try:
        target = paths.resolve(output, approved_directories=_DATA_DIRS)
    except ProjectPathError:
        raise RoundError("output_refused") from None
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as handle:
            handle.write(text.encode("utf-8"))
    except FileExistsError:
        raise RoundError("output_exists") from None
    return target.relative_to(paths.root).as_posix()


def build_rubric_command(args: argparse.Namespace) -> dict[str, Any]:
    paths = ProjectPaths(args.project_root)
    base_bytes = _read_bytes(paths, args.base_rubric, "base_rubric")
    if _sha256(base_bytes) != args.base_rubric_sha256:
        raise RoundError("base_rubric_sha256_differs")
    sets = _sets(paths, args.set)
    requirements = parse_requirements(
        _read_bytes(paths, args.requirements, "requirements"),
        {key: list(value.prompts) for key, value in sets.items()},
    )
    rubric, without_image = build_round_rubric(
        _json(base_bytes, "base_rubric"),
        {key: value.images() for key, value in sets.items()},
        requirements,
    )
    for image in rubric["images"]:
        key, _, case_id = image["image_id"].partition(":")
        terminal = sets[key].run_dir / case_id / "terminal.json"
        image["terminal_path"] = terminal.relative_to(paths.root).as_posix()
    text = json.dumps(rubric, ensure_ascii=False, indent=1) + "\n"
    written = _write_new(paths, args.output, text)
    return {
        "status": "built",
        "rubric": written,
        "rubric_sha256": _sha256(text.encode("utf-8")),
        "images": len(rubric["images"]),
        "jobs_without_delivered_image": without_image,
    }


def compare_command(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    if not 0 < args.alpha < 1 or not 0 < args.target <= 1:
        raise RoundError("alpha_or_target_invalid")
    paths = ProjectPaths(args.project_root)
    agreement = _a0("agreement")
    rubric_bytes = _read_bytes(paths, args.rubric, "rubric")
    if _sha256(rubric_bytes) != args.rubric_sha256:
        raise RoundError("rubric_sha256_differs")
    rubric = _json(rubric_bytes, "rubric")
    labels_bytes = _read_bytes(paths, args.labels, "labels")
    labels_document = _json(labels_bytes, "labels")
    if (
        not isinstance(labels_document, dict)
        or labels_document.get("rubric_sha256") != args.rubric_sha256
    ):
        raise RoundError("labels_for_another_rubric")
    labels = labels_document.get("labels")
    if not isinstance(labels, dict):
        raise RoundError("labels_invalid")
    try:
        legacy = part_a_labels_are_legacy(
            paths.root, args.rubric_sha256, rubric["images"], labels_document
        )
    except (OSError, ValueError, TypeError, KeyError):
        raise RoundError("labels_display_evidence_differs") from None
    judge_bytes = _read_bytes(paths, args.judge, "judge")
    lines = judge_bytes.decode("utf-8", "replace").splitlines()
    if len(lines) > MAX_ROWS:
        raise RoundError("judge_too_large")
    try:
        judge = agreement.judge_answers([json.loads(line) for line in lines if line.strip()])
    except (ValueError, KeyError, TypeError):
        raise RoundError("judge_rows_invalid") from None
    sets = _sets(paths, args.set)
    judged = {image["image_id"] for image in rubric["images"]}
    documents: dict[str, list[object]] = {}
    for identifier in sorted(judged):
        key, _, case_id = identifier.partition(":")
        if key not in sets or case_id not in sets[key].prompts:
            raise RoundError("rubric_image_not_in_sets")
        documents[identifier] = sets[key].job_documents(case_id)
    if not legacy:
        for image in rubric["images"]:
            key, _, case_id = image["image_id"].partition(":")
            terminal = sets[key].run_dir / case_id / "terminal.json"
            if image.get("terminal_path") != terminal.relative_to(paths.root).as_posix():
                raise RoundError("labels_display_evidence_differs")
    relation, scope = check_relation(documents, args.expected_relation)
    comparison = agreement.compare(rubric, judge, labels, args.alpha, args.target)
    require_complete_labels(comparison)
    if legacy:
        for name in ("requirements", "intent_met", "quality"):
            comparison[name]["verdict"] = "legacy"
    report = round_report(
        comparison,
        relation=relation,
        independence_scope=scope,
        without_image=[
            image_id(key, case_id)
            for key, value in sets.items()
            for case_id in value.prompts
            if image_id(key, case_id) not in judged
        ],
        sets={
            key: {
                "plan": value.plan_path.as_posix(),
                "plan_sha256": value.plan_sha256,
                "run": value.run_id,
            }
            for key, value in sets.items()
        },
    )
    report.update(
        rubric_sha256=args.rubric_sha256,
        labels_sha256=_sha256(labels_bytes),
        judge_sha256=_sha256(judge_bytes),
        label_evidence="legacy" if legacy else "bound_v2",
        legacy_excluded=len(judged) if legacy else 0,
        alpha=args.alpha,
        target=args.target,
    )
    _write_new(paths, args.output, json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    return (1 if report["option_b_required"] else 0), report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--project-root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build-rubric")
    build.add_argument("--base-rubric", type=Path, required=True)
    build.add_argument("--base-rubric-sha256", required=True)
    build.add_argument("--requirements", type=Path, required=True)
    build.add_argument("--set", action="append", default=[], help="KEY=PLAN:RUN")
    build.add_argument("--output", type=Path, required=True)
    compare = commands.add_parser("compare")
    compare.add_argument("--rubric", type=Path, required=True)
    compare.add_argument("--rubric-sha256", required=True)
    compare.add_argument("--labels", type=Path, required=True)
    compare.add_argument("--judge", type=Path, required=True)
    compare.add_argument("--set", action="append", default=[], help="KEY=PLAN:RUN")
    compare.add_argument("--alpha", type=float, required=True)
    compare.add_argument("--target", type=float, required=True)
    compare.add_argument("--expected-relation", required=True)
    compare.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "build-rubric":
            print(json.dumps(build_rubric_command(args), ensure_ascii=False, sort_keys=True))
            return 0
        code, report = compare_command(args)
    except (RoundError, RoundAgreementError, FollowupPlanError) as error:
        print(json.dumps({"status": "refused", "reason": error.code}))
        return 2
    summary = {
        "status": "option_b" if code else "meets",
        "relation": report["relation"],
        "independence_scope": report["independence_scope"],
        "requirements": report["requirements"].get("verdict"),
        "intent_met": report["intent_met"].get("verdict"),
        "legacy_excluded": report["legacy_excluded"],
        "option_b_notice": report["option_b_notice"],
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
