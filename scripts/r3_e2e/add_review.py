"""Offline ADD audit: hash-bound human evidence never changes pipeline status."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from pydantic import Field, StrictInt, StrictStr, model_validator

if TYPE_CHECKING or __package__:
    from .tool_config import (
        CONFIG_BYTES,
        PRIVATE_AREA,
        StrictModel,
        ToolError,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )
else:
    from tool_config import (
        CONFIG_BYTES,
        PRIVATE_AREA,
        StrictModel,
        ToolError,
        load_config,
        project_path,
        read_bounded,
        strict_json,
    )

# Protocol-bound human verdicts; cannot_judge is never a negative verdict.
Verdict = Literal[
    "added_correctly",
    "wrong_count",
    "wrong_placement_or_identity",
    "damaged_elsewhere",
    "cannot_judge",
]
VERDICTS = [
    "added_correctly",
    "wrong_count",
    "wrong_placement_or_identity",
    "damaged_elsewhere",
    "cannot_judge",
]
Hash = StrictStr
HASH_PATTERN = r"^[0-9a-f]{64}$"


class AddCase(StrictModel):
    case_id: StrictStr = Field(min_length=1)
    source_image_path: StrictStr = Field(min_length=1)
    candidate_image_path: StrictStr = Field(min_length=1)
    source_pixel_hash: Hash = Field(pattern=HASH_PATTERN)
    candidate_pixel_hash: Hash = Field(pattern=HASH_PATTERN)
    evidence_hash: Hash = Field(pattern=HASH_PATTERN)
    added_object_text: StrictStr = Field(min_length=1)
    target_count: StrictInt = Field(ge=1)
    target_placement: StrictStr | dict[StrictStr, Any]
    unverifiable_reasons: list[StrictStr] = Field(min_length=1)
    # 'passed' accepts historical erroneous automatic passes for audit only.
    job_status: Literal["completed_unverified", "passed"]

    @model_validator(mode="after")
    def nonblank(self) -> Self:
        if any(
            not s.strip()
            for s in [self.case_id, self.added_object_text, *self.unverifiable_reasons]
        ):
            raise ToolError("invalid_add_text")
        if not self.target_placement or (
            isinstance(self.target_placement, str) and not self.target_placement.strip()
        ):
            raise ToolError("invalid_add_placement")
        if isinstance(self.target_placement, dict):
            json.dumps(self.target_placement, allow_nan=False)
        return self


class AddVerdict(StrictModel):
    case_id: StrictStr = Field(min_length=1)
    binding_id: StrictStr = Field(pattern=r"^[0-9a-f]{32}$")
    verdict: Verdict
    rater_id: StrictStr = Field(min_length=1)
    timestamp: StrictStr
    source_pixel_hash: Hash = Field(pattern=HASH_PATTERN)
    candidate_pixel_hash: Hash = Field(pattern=HASH_PATTERN)
    evidence_hash: Hash = Field(pattern=HASH_PATTERN)

    @model_validator(mode="after")
    def metadata(self) -> Self:
        if not self.rater_id.strip() or datetime.fromisoformat(self.timestamp).tzinfo is None:
            raise ToolError("invalid_add_review_metadata")
        return self


def evidence_hash(inputs: dict[str, Any]) -> str:
    """Versioned canonical UTF-8 JSON: sorted keys, compact separators, ASCII escaping."""
    payload = {k: v for k, v in inputs.items() if k != "evidence_hash"}
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
    ).hexdigest()


def add_image_path(root: Path, manifest: Path, value: str) -> Path:
    path = Path(value)
    return project_path(root, path if path.is_absolute() else manifest.parent / path)


def load_add_cases(root: Path, manifest_path: str | Path) -> list[AddCase]:
    if TYPE_CHECKING or __package__:
        from .generate_label_page import decode_pixels, pixel_hash
    else:
        from generate_label_page import decode_pixels, pixel_hash
    manifest = project_path(root, manifest_path, area=PRIVATE_AREA)
    rows = strict_json(read_bounded(manifest, CONFIG_BYTES))
    if not isinstance(rows, list) or not rows:
        raise ToolError("invalid_add_manifest")
    cases = [AddCase.model_validate(row) for row in rows]
    if len({case.case_id for case in cases}) != len(cases):
        raise ToolError("duplicate_add_case")
    for case in cases:
        if evidence_hash(case.model_dump()) != case.evidence_hash:
            raise ToolError("add_evidence_hash_mismatch")
        for field in ("source", "candidate"):
            path = add_image_path(root, manifest, getattr(case, field + "_image_path"))
            with decode_pixels(path) as pixels:
                if pixel_hash(pixels) != getattr(case, field + "_pixel_hash"):
                    raise ToolError("add_pixel_hash_mismatch")
    return cases


def verify_add_reviews(
    root: Path,
    manifest_path: str | Path,
    export_path: str | Path,
    *,
    binding_dir: Path,
    confidence_alpha: float,
    false_pass_target_rate: float,
) -> dict[str, Any]:
    if not math.isfinite(confidence_alpha) or not 0 < confidence_alpha < 1:
        raise ToolError("invalid_confidence_alpha")
    if (
        type(false_pass_target_rate) not in {int, float}
        or not math.isfinite(false_pass_target_rate)
        or not 0 <= false_pass_target_rate <= 1
    ):
        raise ToolError("invalid_false_pass_target")
    cases = {case.case_id: case for case in load_add_cases(root, manifest_path)}
    export = project_path(root, export_path, area=PRIVATE_AREA)
    rows = strict_json(read_bounded(export, CONFIG_BYTES))
    if not isinstance(rows, list):
        raise ToolError("invalid_add_reviews")
    reviews = [AddVerdict.model_validate(row) for row in rows]
    if TYPE_CHECKING or __package__:
        from .display_binding import verify_binding
    else:
        from display_binding import verify_binding
    if not reviews or len({r.binding_id for r in reviews}) != 1:
        raise ToolError("add_display_binding_set_mismatch")
    mappings = verify_binding(
        root, binding_dir, project_path(root, manifest_path), reviews[0].binding_id
    )
    if len(mappings) != len(cases) or {v["case_id"] for v in mappings.values()} != cases.keys():
        raise ToolError("add_display_case_set_mismatch")
    for row in reviews:
        if row.case_id not in mappings:
            raise ToolError("add_review_case_set_mismatch")
        display = mappings[row.case_id]["display"]
        if any(
            getattr(row, field) != display[field]
            for field in ("source_pixel_hash", "candidate_pixel_hash", "evidence_hash")
        ):
            raise ToolError("add_review_display_hash_mismatch")
    reviews = [r.model_copy(update={"case_id": mappings[r.case_id]["case_id"]}) for r in reviews]
    if (
        len({r.case_id for r in reviews}) != len(reviews)
        or {r.case_id for r in reviews} != cases.keys()
    ):
        raise ToolError("add_review_case_set_mismatch")
    for row in reviews:
        case = cases[row.case_id]
        if any(
            getattr(row, field) != getattr(case, field)
            for field in ("source_pixel_hash", "candidate_pixel_hash", "evidence_hash")
        ):
            raise ToolError("add_review_hash_mismatch")
    judged = [r for r in reviews if r.verdict != "cannot_judge"]
    auto_passed = [r for r in judged if cases[r.case_id].job_status == "passed"]
    false_passes = sum(r.verdict != "added_correctly" for r in auto_passed)
    n = len(auto_passed)
    # Existing numerical CP implementation; 0/n has exact closed form.
    if TYPE_CHECKING or __package__:
        from .unblind_e2e_results import clopper_pearson_lower_bound
    else:
        from unblind_e2e_results import clopper_pearson_lower_bound
    upper = (
        (
            1 - math.pow(confidence_alpha, 1 / n)
            if not false_passes
            else 1 - clopper_pearson_lower_bound(n - false_passes, n, alpha=confidence_alpha)
        )
        if n
        else None
    )
    return {
        "schema_version": "r3-e2e-add-audit-v2",
        "evidence_class": "human_audit",
        "cases": [
            {**row.model_dump(), "job_status": cases[row.case_id].job_status} for row in reviews
        ],
        "cannot_judge": sum(r.verdict == "cannot_judge" for r in reviews),
        "human_judged": len(judged),
        "human_correct": sum(r.verdict == "added_correctly" for r in judged),
        "completed_unverified": sum(c.job_status == "completed_unverified" for c in cases.values()),
        "false_pass": {
            "k": false_passes,
            "n": n,
            "observed_rate": false_passes / n if n else None,
            "confidence_level": 1 - confidence_alpha,
            "cp_upper_bound": upper,
            "target": false_pass_target_rate,
            "passed": upper <= false_pass_target_rate if upper is not None else None,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("page", "verify"))
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    root = Path(args.project_root).absolute()
    cfg = load_config(root, args.config)
    if args.mode == "page":
        if TYPE_CHECKING or __package__:
            from .generate_label_page import generate_add_page
        else:
            from generate_label_page import generate_add_page
        generate_add_page(
            root,
            project_path(root, cfg.add_review.manifest_file, area=PRIVATE_AREA),
            project_path(root, cfg.add_review.page_directory, area=PRIVATE_AREA),
            binding_dir=project_path(root, cfg.add_review.binding_directory, area=PRIVATE_AREA),
        )
        return 0
    report = verify_add_reviews(
        root,
        cfg.add_review.manifest_file,
        cfg.add_review.export_file,
        binding_dir=project_path(root, cfg.add_review.binding_directory, area=PRIVATE_AREA),
        confidence_alpha=cfg.confidence_alpha,
        false_pass_target_rate=cfg.add_review.false_pass_target_rate,
    )
    target = project_path(root, cfg.add_review.report_file, area=PRIVATE_AREA)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, allow_nan=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
