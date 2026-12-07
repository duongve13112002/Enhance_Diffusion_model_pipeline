"""R3-PHASE-A0 item a: judge-versus-user agreement, exactly per the frozen rubric.

``rubric-v1.json`` rules: agreement is computed per requirement and per image ``intent_met``
(pass when every requirement is pass, fail when any is fail, otherwise unsure); an item where
either side answered unsure (an unparsed or failed judge call counts as unsure) is reported
separately and left out of the denominator. The quality question is reported on its own.
Bounds are exact (Clopper-Pearson) binomial intervals; the R-261 target is a CLI value and the
verdict uses the one-sided ``1 - alpha`` bounds (``meets`` / ``below`` / ``undetermined``).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, require_inside, sha256_file
from label_page import QUALITY_KEY

from image_correction.judging_evidence import part_a_labels_are_legacy

ANSWERS = ("pass", "fail", "unsure")
_BISECTION_STEPS = 200  # protocol-bound: far below float resolution after 200 halvings


def binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p), summed exactly term by term."""

    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def _bisect(below_root: Callable[[float], bool], low: float = 0.0, high: float = 1.0) -> float:
    """Root of a monotone condition on [0, 1]: ``below_root(p)`` is true left of the root."""

    for _ in range(_BISECTION_STEPS):
        middle = (low + high) / 2
        if below_root(middle):
            low = middle
        else:
            high = middle
    return (low + high) / 2


def clopper_pearson(k: int, n: int, alpha: float) -> tuple[float, float]:
    """Exact two-sided ``1 - alpha`` interval for a binomial proportion ``k / n``."""

    if n < 1 or not 0 <= k <= n or not 0 < alpha < 1:
        raise ValueError("need n >= 1, 0 <= k <= n and 0 < alpha < 1")
    # Lower: P(X >= k | p) = alpha / 2; P(X >= k) grows with p.
    lower = 0.0 if k == 0 else _bisect(lambda p: 1 - binomial_cdf(k - 1, n, p) < alpha / 2)
    # Upper: P(X <= k | p) = alpha / 2; P(X <= k) falls with p.
    upper = 1.0 if k == n else _bisect(lambda p: binomial_cdf(k, n, p) > alpha / 2)
    return lower, upper


def one_sided(k: int, n: int, alpha: float) -> tuple[float, float]:
    """Exact one-sided ``1 - alpha`` lower and upper confidence bounds (Clopper-Pearson)."""

    return clopper_pearson(k, n, 2 * alpha)


def intent(answers: Sequence[str]) -> str:
    if any(answer not in ANSWERS for answer in answers) or not answers:
        raise ValueError("intent needs one known answer per requirement")
    if "fail" in answers:
        return "fail"
    return "pass" if all(answer == "pass" for answer in answers) else "unsure"


def judge_answers(rows: Sequence[Mapping[str, object]]) -> dict[tuple[str, str], str]:
    """``(image_id, question_id) -> answer``; unparsed or failed calls count as unsure."""

    answers: dict[tuple[str, str], str] = {}
    for row in rows:
        key = (str(row["image_id"]), str(row["question_id"]))
        if key in answers:
            raise ValueError(f"duplicate judge row {key}")
        answer = row.get("answer")
        answers[key] = answer if answer in ANSWERS and not row.get("error") else "unsure"
    return answers


def _tally(pairs: Sequence[dict[str, object]], alpha: float, target: float) -> dict[str, object]:
    decided = [pair for pair in pairs if "unsure" not in (pair["judge"], pair["user"])]
    agree = sum(pair["judge"] == pair["user"] for pair in decided)
    n = len(decided)
    result: dict[str, object] = {
        "items": len(pairs),
        "excluded_unsure": len(pairs) - n,
        "decided": n,
        "agree": agree,
        "false_pass": sum(p["judge"] == "pass" and p["user"] == "fail" for p in decided),
        "false_reject": sum(p["judge"] == "fail" and p["user"] == "pass" for p in decided),
        "user_fail": sum(pair["user"] == "fail" for pair in decided),
        "agreement": None,
    }
    if n:
        lower, upper = one_sided(agree, n, alpha)
        result.update(
            agreement=agree / n,
            ci_two_sided=list(clopper_pearson(agree, n, alpha)),
            one_sided_bounds=[lower, upper],
            target=target,
            # One-sided tests against the target: shown above it, shown below it, or neither.
            verdict="meets" if lower >= target else "below" if upper < target else "undetermined",
        )
    return result


def compare(
    rubric: Mapping[str, object],
    judge: Mapping[tuple[str, str], str],
    labels: Mapping[str, str],
    alpha: float,
    target: float,
) -> dict[str, object]:
    requirement_pairs: list[dict[str, object]] = []
    intent_pairs: list[dict[str, object]] = []
    quality_pairs: list[dict[str, object]] = []
    missing: list[str] = []
    images = rubric["images"]
    if not isinstance(images, list):
        raise ValueError("rubric images must be a list")
    for image in images:
        image_id = image["image_id"]
        requirements = rubric["cases"][image["case"]]["requirements"]  # type: ignore[index]
        judge_side, user_side = [], []
        for index, requirement in enumerate(requirements):
            label_key = f"a|{image_id}|{index}"
            user = labels.get(label_key)
            jud = judge.get((image_id, f"r{index + 1}"))
            if user not in ANSWERS or jud is None:
                missing.append(label_key)
                user = user if user in ANSWERS else "unsure"
                jud = jud or "unsure"
            judge_side.append(jud)
            user_side.append(user)
            requirement_pairs.append(
                {
                    "image_id": image_id,
                    "index": index,
                    "requirement": requirement,
                    "judge": jud,
                    "user": user,
                }
            )
        intent_pairs.append(
            {"image_id": image_id, "judge": intent(judge_side), "user": intent(user_side)}
        )
        quality_key = f"a|{image_id}|{QUALITY_KEY}"
        user_quality = labels.get(quality_key)
        if user_quality not in ANSWERS or (image_id, QUALITY_KEY) not in judge:
            missing.append(quality_key)
        quality_pairs.append(
            {
                "image_id": image_id,
                "judge": judge.get((image_id, QUALITY_KEY), "unsure"),
                "user": user_quality if user_quality in ANSWERS else "unsure",
            }
        )
    return {
        "alpha": alpha,
        "requirements": _tally(requirement_pairs, alpha, target),
        "intent_met": _tally(intent_pairs, alpha, target),
        "quality": _tally(quality_pairs, alpha, target),
        "missing_or_unlabelled": missing,
        "unsure_items": [
            pair
            for pair in requirement_pairs + quality_pairs
            if "unsure" in (pair["judge"], pair["user"])
        ],
        "disagreements": {
            name: [
                pair
                for pair in pairs
                if "unsure" not in (pair["judge"], pair["user"]) and pair["judge"] != pair["user"]
            ]
            for name, pairs in (
                ("requirements", requirement_pairs),
                ("intent_met", intent_pairs),
                ("quality", quality_pairs),
            )
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--rubric-sha256", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--judge", type=Path, required=True)
    parser.add_argument("--alpha", type=float, required=True)
    parser.add_argument("--target", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 0 < args.alpha < 1 or not 0 < args.target <= 1:
        parser.error("alpha must be in (0, 1) and target in (0, 1]")
    root = args.project_root.resolve(strict=True)
    rubric_path = require_inside(root, args.rubric)
    if sha256_file(rubric_path) != args.rubric_sha256:
        raise SystemExit("the rubric does not match its frozen sha256")
    labels_path = require_inside(root, args.labels)
    labels_doc = load_json(labels_path)
    if not isinstance(labels_doc, dict) or labels_doc.get("rubric_sha256") != args.rubric_sha256:
        raise SystemExit("the user labels were not made against this rubric")
    rubric = load_json(rubric_path)
    if not isinstance(rubric, dict):
        raise SystemExit("the rubric must be an object")
    try:
        legacy = part_a_labels_are_legacy(root, args.rubric_sha256, rubric["images"], labels_doc)
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("the user labels do not bind the current Part A display") from None
    judge_path = require_inside(root, args.judge)
    rows = [json.loads(line) for line in judge_path.read_text(encoding="utf-8").splitlines()]
    report = {
        "rubric_sha256": args.rubric_sha256,
        "labels_sha256": sha256_file(labels_path),
        "judge_sha256": sha256_file(judge_path),
        "label_evidence": "legacy" if legacy else "bound_v2",
        **compare(
            rubric,
            judge_answers(rows),
            labels_doc["labels"],
            args.alpha,
            args.target,
        ),
    }
    if legacy:
        for name in ("requirements", "intent_met", "quality"):
            report[name]["verdict"] = "legacy"
    output = require_inside(root, args.output)
    output.write_text(json.dumps(report, indent=1, ensure_ascii=False), "utf-8", newline="\n")
    for name in ("requirements", "intent_met", "quality"):
        print(name, json.dumps(report[name]))
    print("missing", report["missing_or_unlabelled"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
