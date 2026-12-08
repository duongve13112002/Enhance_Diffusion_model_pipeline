"""WP8 scores, PM sample, gallery and private artifact packet (plan sections 8 and 9).

Scores are imported, never invented. ``import_scores`` accepts strict score and
adjudication records bound to this run, the row's latest candidate digest, the frozen
rubric and an exact configured scorer identity, and writes each one create-only. The PM
sample is frozen once over the primary-scored images before any PM score is accepted.

``render_report`` validates the sealed run first and writes one new version directory
``reports/vNNN/`` per call, never touching an earlier one: the local gallery
(``paths.html_name``), the private artifact packet (``paths.artifact_packet_directory``
with ``index.html``, hashed assets and ``packet.json``) and the ``report.json`` receipt
that binds them. ``record_delivery`` adds the PM's private-publication receipt.

Fail-closed invariants (decision 130 allowlists):

- an image counts as visually accepted only when its bound primary score passes the
  rubric and no PM score disagrees, or when a PM adjudication accepts it; an unscored
  image is ``unscored`` and a disagreement without adjudication is ``disputed``;
- every cell comes from this run's sealed receipts, so a deferred, refused or unreached
  Qwen phase renders its ``not_run`` reason and never a historical result;
- the delivery label is the sealed manifest's (``two_editor`` unless Qwen ran);
- ``approved_scope`` is never shown as enabled: the harness never enables it.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import posixpath
import random
import re
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator

from image_correction.contracts import Sha256Digest
from image_correction.evaluation_cases import EvaluationCase
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.support_preview import EnvelopeSupportEvidence, RelationEnvelopeEvidence
from image_correction.wp8_contracts import (
    REPORT_SCHEMA,
    SUITE_ID,
    SUPPLEMENT_SUITE_ID,
    ArtifactRef,
    C2Disposition,
    EditorFamily,
    Lane,
    MatrixSlot,
    Outcome,
    ReferenceVariant,
    RowRecord,
    RunId,
    ScoreRecord,
    ScorerIdentity,
    StageMeasurement,
    Stratum,
    ThinkingArm,
    WP8ContractError,
    WP8Rubric,
    canonical_json,
    load_strict_json,
    parse_wp8_rubric,
)
from image_correction.wp8_evaluation import (
    BASELINES_DIRECTORY,
    COMPARISONS_DIRECTORY,
    DEBITS_DIRECTORY,
    DILATION_SELECTION_NAME,
    FAMILY_SEAL_NAME,
    FORKS_DIRECTORY,
    FREEZE_NAME,
    JOBS_DIRECTORY,
    MAX_SOURCE_IMAGE_PIXELS,
    OWNER_NAME,
    PHASES_DIRECTORY,
    PLAN_DIRECTORY,
    PROFILES_DIRECTORY,
    QWEN_ADMISSION_NAME,
    RECEIPTS_DIRECTORY,
    REVIEW_DIRECTORY,
    REVIEW_REQUESTS_DIRECTORY,
    STORE_DIRECTORY,
    FrozenRun,
    ScoreRole,
    StoredFile,
    WP8EvaluationError,
    all_slots,
    candidate_artifacts,
    load_qwen_admission,
    load_receipts,
    load_score,
    read_project_file,
    score_path,
    utc_text,
    validate_run,
    validate_score_context,
)
from image_correction.wp8_live import (
    CANDIDATES_DIRECTORY,
    EDITOR_INPUT_REFUSAL_REASONS,
    REVIEW_REFUSED_REASON,
    LiveInputs,
    load_ground_record,
    load_live_inputs,
)

# Protocol-bound run-root layout owned by this module.
REPORTS_DIRECTORY = "reports"
ADJUDICATIONS_DIRECTORY = "adjudications"
PM_SAMPLE_NAME = "pm-sample.json"
REPORT_RECEIPT_NAME = "report.json"
DELIVERY_RECEIPT_NAME = "delivery-receipt.json"
PACKET_RECEIPT_NAME = "packet.json"
PACKET_HTML_NAME = "index.html"
PACKET_ASSETS_DIRECTORY = "assets"
# Protocol-bound record schema identifiers owned by this module.
SCORE_IMPORT_SCHEMA = "r2-wp8-score-import-v1"
PM_SAMPLE_SCHEMA = "r2-wp8-pm-sample-v1"
ADJUDICATION_SCHEMA = "r2-wp8-adjudication-v1"
PACKET_SCHEMA = "r2-wp8-artifact-packet-v1"
DELIVERY_SCHEMA = "r2-wp8-delivery-v1"
# Protocol-bound parity with candidate_coordinator: a reviewer-accepted evaluation-only
# candidate settles in needs_review with this reason (it passed the review gate).
EVALUATION_ACCEPTED_REASON = "evaluation_candidate_not_production_eligible"
# Protocol-bound bound of the three-digit report version directory.
MAX_REPORT_VERSIONS = 999
# Protocol-bound (decision 49): the private artifact host; paths match _ARTIFACT_PATH.
_ARTIFACT_HOST = "claude.ai"
# Parser-bound length of a recorded artifact URL.
_MAX_ARTIFACT_URL_CHARACTERS = 512
# Protocol-bound media types of deliverable images: (delivery format, file extension).
_IMAGE_FORMATS: Mapping[str, tuple[str, str]] = {
    "image/png": ("png", "png"),
    "image/jpeg": ("jpeg", "jpg"),
    "image/webp": ("webp", "webp"),
}
_VERSION = re.compile(r"^v(\d{3})$")
_ARTIFACT_PATH = re.compile(r"^/(?:code/)?artifact/[A-Za-z0-9_-]{1,128}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RUN_LAYOUT = frozenset(
    item.casefold()
    for item in (
        OWNER_NAME,
        FREEZE_NAME,
        STORE_DIRECTORY,
        PROFILES_DIRECTORY,
        PLAN_DIRECTORY,
        FORKS_DIRECTORY,
        COMPARISONS_DIRECTORY,
        REVIEW_REQUESTS_DIRECTORY,
        REVIEW_DIRECTORY,
        RECEIPTS_DIRECTORY,
        DEBITS_DIRECTORY,
        PHASES_DIRECTORY,
        BASELINES_DIRECTORY,
        JOBS_DIRECTORY,
        DILATION_SELECTION_NAME,
        FAMILY_SEAL_NAME,
        QWEN_ADMISSION_NAME,
        CANDIDATES_DIRECTORY,
        REPORTS_DIRECTORY,
        ADJUDICATIONS_DIRECTORY,
        PM_SAMPLE_NAME,
    )
)
_VERSION_LAYOUT = frozenset({REPORT_RECEIPT_NAME.casefold(), DELIVERY_RECEIPT_NAME.casefold()})
_SAFE_STOPS = frozenset({Outcome.NO_OP, Outcome.REVIEW, Outcome.UNSUPPORTED})
_LANE_NAMES: Mapping[Lane, str] = {
    Lane.AUTONOMOUS: "autonomous (A)",
    Lane.REVIEWED_PLAN: "reviewed plan (P)",
    Lane.REVIEW: "review (R)",
}
_ROLES: tuple[tuple[ScoreRole, str], ...] = (
    ("raw", "raw_candidate"),
    ("final", "composite_candidate"),
)
_STAGES: Mapping[ThinkingArm, str] = {
    ThinkingArm.PLANNER_ON: "planner",
    ThinkingArm.AUDIT_ON: "audit",
    ThinkingArm.VERIFICATION_ON: "verification",
}


class AdjudicationRecord(BaseModel):
    """The PM's reasoned decision on one primary/PM disagreement (never an overwrite)."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["r2-wp8-adjudication-v1"]
    run_id: RunId
    row_slug: str = Field(min_length=1, max_length=256)
    image_role: Literal["raw", "final"]
    candidate_sha256: Sha256Digest
    primary_score_sha256: Sha256Digest
    pm_score_sha256: Sha256Digest
    adjudicator: ScorerIdentity
    review_label: Literal["agent review under user delegation", "human review"]
    adjudicated_at: str = Field(min_length=20, max_length=40)
    visually_acceptable: StrictBool
    rationale: str = Field(min_length=1, max_length=4_096)

    @field_validator("adjudicated_at")
    @classmethod
    def aware_time(cls, value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as error:
            raise ValueError("adjudicated_at must be an ISO-8601 time") from error
        if parsed.utcoffset() is None:
            raise ValueError("adjudicated_at must include a timezone")
        return value


@dataclass(frozen=True, slots=True)
class _Image:
    slug: str
    role: ScoreRole
    artifact: ArtifactRef


def _require_layout(run: FrozenRun) -> None:
    """Configured output names must not shadow the run layout this module writes."""

    paths = run.settings.paths
    if {paths.manifest_name.casefold(), paths.score_directory.casefold()} & _RUN_LAYOUT:
        raise WP8EvaluationError("a configured output name shadows the WP8 run layout")
    if {paths.html_name.casefold(), paths.artifact_packet_directory.casefold()} & _VERSION_LAYOUT:
        raise WP8EvaluationError("a configured output name shadows a report receipt")


def _slots(run: FrozenRun) -> dict[str, MatrixSlot]:
    return {item.key.slug: item for item in all_slots(run)}


def emitted_images(run: FrozenRun) -> dict[tuple[str, ScoreRole], _Image]:
    """Every raw and final candidate image of each row's latest receipt."""

    images: dict[tuple[str, ScoreRole], _Image] = {}
    for slot in all_slots(run):
        artifacts = candidate_artifacts(load_receipts(run.store, slot.key.slug))
        for role, kind in _ROLES:
            artifact = artifacts.get(kind)
            if artifact is not None:
                images[(slot.key.slug, role)] = _Image(slot.key.slug, role, artifact)
    return images


def _mandatory_ids(case: EvaluationCase) -> frozenset[str]:
    return frozenset(item.requirement_id for item in case.requirements if item.mandatory)


def _verdict_map(items: Sequence[Any], key: str) -> dict[str, str]:
    return {str(getattr(item, key)): str(item.verdict) for item in items}


def disagree(primary: ScoreRecord, pm: ScoreRecord, rubric: WP8Rubric) -> bool:
    """A disagreement changes visual acceptance or a requirement/preservation verdict."""

    return (
        primary.visually_acceptable(rubric) != pm.visually_acceptable(rubric)
        or _verdict_map(primary.requirement_verdicts, "requirement_id")
        != _verdict_map(pm.requirement_verdicts, "requirement_id")
        or _verdict_map(primary.preservation_verdicts, "goal_id")
        != _verdict_map(pm.preservation_verdicts, "goal_id")
    )


def load_rubric(run: FrozenRun) -> WP8Rubric:
    data = read_project_file(
        run.store.project_root,
        run.settings.scoring.rubric_path,
        directories={"configs"},
        max_bytes=run.settings.limits.max_rubric_bytes,
    )
    if hashlib.sha256(data).hexdigest() != run.settings.scoring.rubric_sha256:
        raise WP8EvaluationError("rubric digest differs from the frozen profile")
    try:
        return parse_wp8_rubric(data, limits=run.settings.limits)
    except WP8ContractError as error:
        raise WP8EvaluationError("rubric is invalid") from error


def _adjudication_path(slug: str, role: ScoreRole) -> str:
    return f"{ADJUDICATIONS_DIRECTORY}/{slug}--{role}.json"


def load_adjudication(run: FrozenRun, slug: str, role: ScoreRole) -> AdjudicationRecord | None:
    relative = _adjudication_path(slug, role)
    if not run.store.exists(relative):
        return None
    value, _ = run.store.read_json(relative, max_bytes=run.settings.limits.max_score_bytes)
    try:
        record = AdjudicationRecord.model_validate(value)
    except ValidationError as error:
        raise WP8EvaluationError(f"adjudication {relative} is invalid") from error
    if record.run_id != run.run_id or record.row_slug != slug or record.image_role != role:
        raise WP8EvaluationError(f"adjudication {relative} binds another row")
    return record


def _score_digest(run: FrozenRun, scorer_id: str, slug: str, role: ScoreRole) -> str:
    return run.store.digest(score_path(run, scorer_id, slug, role))[0]


def load_pm_sample(run: FrozenRun) -> dict[tuple[str, ScoreRole], str] | None:
    """The frozen PM sample as {(slug, role): candidate digest}, or None before it."""

    if not run.store.exists(PM_SAMPLE_NAME):
        return None
    value, _ = run.store.read_json(PM_SAMPLE_NAME)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != PM_SAMPLE_SCHEMA
        or value.get("run_id") != run.run_id
        or value.get("freeze_sha256") != run.freeze_sha256
        or value.get("rubric_sha256") != run.settings.scoring.rubric_sha256
        or not isinstance(value.get("images"), list)
    ):
        raise WP8EvaluationError("the PM sample record is invalid")
    sample: dict[tuple[str, ScoreRole], str] = {}
    for item in value["images"]:
        if not isinstance(item, dict) or item.get("role") not in {"raw", "final"}:
            raise WP8EvaluationError("the PM sample lists an invalid image")
        role: ScoreRole = "raw" if item["role"] == "raw" else "final"
        sample[(str(item.get("slug")), role)] = str(item.get("candidate_sha256"))
    return sample


def _require_sealed(run: FrozenRun) -> dict[str, object]:
    if not run.store.exists(run.settings.paths.manifest_name):
        raise WP8EvaluationError("seal the run before sampling or reporting")
    return validate_run(run.store.project_root, run.run_root_relative)


def import_scores(run: FrozenRun, data: bytes) -> dict[str, int]:
    """Validate a whole score import, then write every record create-only.

    Nothing is written unless every record binds: this run, an emitted image's current
    candidate digest, the frozen rubric, an exact configured scorer identity (a PM score
    only for an image of the frozen PM sample), the fixture case's mandatory requirement
    IDs, and an absent target. An adjudication needs both scores and a disagreement.
    Primary scores may arrive before the seal (the dilation subset is selected from
    them); the PM sample, and so every PM score, needs the sealed run.
    """

    _require_layout(run)
    # The fixture digest is re-checked; image bytes are not needed for requirement IDs.
    inputs = load_live_inputs(run, require_verified_fixtures=False)
    settings = run.settings
    limits = settings.limits
    try:
        # Parser-bound: one import is bounded by the run's manifest byte limit.
        value = load_strict_json(data, max_bytes=limits.max_manifest_bytes)
    except WP8ContractError as error:
        raise WP8EvaluationError("score import is not strict bounded JSON") from error
    if not isinstance(value, dict) or set(value) != {
        "schema_version",
        "run_id",
        "scores",
        "adjudications",
    }:
        raise WP8EvaluationError("score import fields differ from the protocol")
    if value["schema_version"] != SCORE_IMPORT_SCHEMA or value["run_id"] != run.run_id:
        raise WP8EvaluationError("score import names another schema or run")
    raw_scores, raw_decisions = value["scores"], value["adjudications"]
    if not isinstance(raw_scores, list) or not isinstance(raw_decisions, list):
        raise WP8EvaluationError("score import lists are invalid")
    if not raw_scores and not raw_decisions:
        raise WP8EvaluationError("score import is empty")
    if len(raw_scores) > 4 * limits.max_rows or len(raw_decisions) > 2 * limits.max_rows:
        raise WP8EvaluationError("score import exceeds its record bound")
    try:
        scores = [ScoreRecord.model_validate(item) for item in raw_scores]
        decisions = [AdjudicationRecord.model_validate(item) for item in raw_decisions]
    except ValidationError as error:
        raise WP8EvaluationError("score import holds an invalid record") from error
    images = emitted_images(run)
    slots = _slots(run)
    primary_id = settings.scoring.primary_scorer
    pm_id = settings.scoring.pm_scorer
    sample = load_pm_sample(run)
    planned: dict[str, bytes] = {}
    pending: dict[tuple[str, str, ScoreRole], tuple[ScoreRecord, str]] = {}
    for record in scores:
        key = (record.row_slug, record.image_role)
        image = images.get(key)
        if record.run_id != run.run_id or image is None:
            raise WP8EvaluationError(f"score names no emitted image {key[0]} {key[1]}")
        if record.candidate_sha256 != image.artifact.sha256:
            raise WP8EvaluationError(f"score for {key[0]} {key[1]} binds another candidate")
        if record.rubric_sha256 != settings.scoring.rubric_sha256:
            raise WP8EvaluationError("score binds another rubric")
        if record.scorer == pm_id:
            if sample is None or sample.get(key) != record.candidate_sha256:
                raise WP8EvaluationError(f"PM score for {key[0]} {key[1]} is outside the sample")
        elif record.scorer != primary_id:
            raise WP8EvaluationError("score names an unconfigured scorer identity")
        validate_score_context(run, record)
        slot = slots[record.row_slug]
        if slot.key.suite_id == SUITE_ID:
            case = inputs.suite.case(slot.key.case_id)
            covered = {item.requirement_id for item in record.requirement_verdicts}
            if covered != _mandatory_ids(case):
                raise WP8EvaluationError(
                    f"score for {key[0]} must judge exactly the mandatory requirements"
                )
        target = score_path(run, record.scorer.scorer_id, record.row_slug, record.image_role)
        encoded = canonical_json(record.model_dump(mode="json"))
        if len(encoded) > limits.max_score_bytes:
            raise WP8EvaluationError("score record exceeds max_score_bytes")
        if target in planned or run.store.exists(target):
            raise WP8EvaluationError(f"score {target} is already recorded")
        planned[target] = encoded
        pending[(record.scorer.scorer_id, record.row_slug, record.image_role)] = (
            record,
            hashlib.sha256(encoded).hexdigest(),
        )
    rubric = load_rubric(run)

    def score_of(scorer: ScorerIdentity, slug: str, role: ScoreRole) -> tuple[ScoreRecord, str]:
        found = pending.get((scorer.scorer_id, slug, role))
        if found is not None:
            return found
        stored = load_score(run, scorer.scorer_id, slug, role)
        if stored is None:
            raise WP8EvaluationError(f"adjudication for {slug} {role} lacks a score")
        return stored, _score_digest(run, scorer.scorer_id, slug, role)

    for decision in decisions:
        key = (decision.row_slug, decision.image_role)
        image = images.get(key)
        if decision.run_id != run.run_id or image is None:
            raise WP8EvaluationError(f"adjudication names no emitted image {key[0]} {key[1]}")
        if decision.candidate_sha256 != image.artifact.sha256 or decision.adjudicator != pm_id:
            raise WP8EvaluationError("adjudication binds another candidate or adjudicator")
        if (decision.adjudicator.host == "human") != (decision.review_label == "human review"):
            raise WP8EvaluationError("adjudication review label does not match its host")
        primary, primary_sha = score_of(primary_id, *key)
        pm, pm_sha = score_of(pm_id, *key)
        if (decision.primary_score_sha256, decision.pm_score_sha256) != (primary_sha, pm_sha):
            raise WP8EvaluationError("adjudication binds other score records")
        if not disagree(primary, pm, rubric):
            raise WP8EvaluationError("adjudication needs a primary/PM disagreement")
        target = _adjudication_path(*key)
        encoded = canonical_json(decision.model_dump(mode="json"))
        if target in planned or run.store.exists(target):
            raise WP8EvaluationError(f"adjudication {target} is already recorded")
        if len(encoded) > limits.max_score_bytes:
            raise WP8EvaluationError("adjudication exceeds max_score_bytes")
        planned[target] = encoded
    for target, encoded in planned.items():
        run.store.create_bytes(target, encoded)
    return {"scores": len(scores), "adjudications": len(decisions)}


def _decisive_role(roles: Sequence[ScoreRole]) -> ScoreRole | None:
    """The final (composite) image decides a row; a raw-only candidate decides alone."""

    if "final" in roles:
        return "final"
    return "raw" if "raw" in roles else None


def _mandatory_success(score: ScoreRecord) -> bool:
    return bool(score.requirement_verdicts) and all(
        item.verdict == "met" for item in score.requirement_verdicts
    )


def select_pm_sample(run: FrozenRun, *, now: datetime) -> StoredFile:
    """Freeze the PM sample once: best and worst cases plus a seeded random fraction.

    Every emitted image needs its bound primary score first. Cases (main stratum of the
    Sprint 4 suite) rank by mandatory success, then mean naturalness, then case ID; the
    remaining images are sampled with ``ceil(fraction x count)`` from the frozen seed.
    """

    validation = _require_sealed(run)
    _require_layout(run)
    if run.store.exists(PM_SAMPLE_NAME):
        raise WP8EvaluationError("the PM sample is already frozen")
    scoring = run.settings.scoring
    images = emitted_images(run)
    if not images:
        raise WP8EvaluationError("the run emitted no image to sample")
    slots = _slots(run)
    scores: dict[tuple[str, ScoreRole], ScoreRecord] = {}
    missing = 0
    for key, image in sorted(images.items()):
        score = load_score(run, scoring.primary_scorer.scorer_id, *key)
        if score is None:
            missing += 1
            continue
        if score.candidate_sha256 != image.artifact.sha256:
            raise WP8EvaluationError(f"primary score for {key[0]} binds another candidate")
        scores[key] = score
    if missing:
        raise WP8EvaluationError(f"{missing} emitted images have no primary score")
    per_case: dict[str, list[ScoreRecord]] = {}
    for key, score in scores.items():
        slot = slots[key[0]]
        if slot.key.suite_id == SUITE_ID and slot.key.experiment_stratum is Stratum.MAIN:
            per_case.setdefault(slot.key.case_id, []).append(score)

    def standing(case_id: str) -> tuple[int, Fraction]:
        items = per_case[case_id]
        success = sum(1 for item in items if _mandatory_success(item))
        return success, Fraction(sum(item.naturalness for item in items), len(items))

    chosen: dict[str, str] = {}
    best: str | None = None
    worst: str | None = None
    if per_case:
        best = min(per_case, key=lambda case: (-standing(case)[0], -standing(case)[1], case))
        worst = min(per_case, key=lambda case: (standing(case)[0], standing(case)[1], case))
        chosen = {best: "best_case"}
        chosen.setdefault(worst, "worst_case")
    selected: list[dict[str, object]] = []
    remaining: list[tuple[str, ScoreRole]] = []
    for key in sorted(scores):
        slot = slots[key[0]]
        reason = (
            chosen.get(slot.key.case_id)
            if slot.key.suite_id == SUITE_ID and slot.key.experiment_stratum is Stratum.MAIN
            else None
        )
        if reason is None:
            remaining.append(key)
        else:
            selected.append(_sample_entry(run, key, scores[key], reason))
    count = math.ceil(Fraction(str(scoring.pm_sample_fraction)) * len(remaining))
    # Reproducible, not security-relevant: the frozen seed selects the PM review sample.
    drawn = random.Random(scoring.pm_sample_seed).sample(remaining, count)
    selected.extend(_sample_entry(run, key, scores[key], "random_sample") for key in drawn)
    selected.sort(key=lambda item: (str(item["slug"]), str(item["role"])))
    return run.store.create_json(
        PM_SAMPLE_NAME,
        {
            "schema_version": PM_SAMPLE_SCHEMA,
            "run_id": run.run_id,
            "created_at": utc_text(now),
            "freeze_sha256": run.freeze_sha256,
            "manifest_sha256": validation["manifest_sha256"],
            "rubric_sha256": scoring.rubric_sha256,
            "primary_scorer": scoring.primary_scorer.model_dump(mode="json"),
            "pm_scorer": scoring.pm_scorer.model_dump(mode="json"),
            "fraction": scoring.pm_sample_fraction,
            "seed": scoring.pm_sample_seed,
            "best_case": best,
            "worst_case": worst,
            "remaining_count": len(remaining),
            "sample_count": count,
            "images": selected,
        },
    )


def _sample_entry(
    run: FrozenRun, key: tuple[str, ScoreRole], score: ScoreRecord, reason: str
) -> dict[str, object]:
    return {
        "slug": key[0],
        "role": key[1],
        "candidate_sha256": score.candidate_sha256,
        "primary_score_sha256": _score_digest(
            run, run.settings.scoring.primary_scorer.scorer_id, *key
        ),
        "reason": reason,
    }


@dataclass(frozen=True, slots=True)
class _Asset:
    sha256: str
    media_type: str
    byte_count: int
    origin: Literal["run", "project"]
    relative_path: str
    width: int
    height: int
    deliverable: bool

    @property
    def packet_path(self) -> str:
        return f"{PACKET_ASSETS_DIRECTORY}/{self.sha256}.{_IMAGE_FORMATS[self.media_type][1]}"


@dataclass(frozen=True, slots=True)
class _ImageView:
    role: ScoreRole
    asset: _Asset
    primary: ScoreRecord | None
    pm: ScoreRecord | None
    adjudication: AdjudicationRecord | None
    verdict: str
    sampled: bool


@dataclass(frozen=True, slots=True)
class _RowView:
    slot: MatrixSlot
    outcome: Outcome
    reason: str | None
    calls: int
    record: RowRecord | None
    images: tuple[_ImageView, ...]
    mask: _Asset | None
    support_envelopes: tuple[EnvelopeSupportEvidence, ...] = ()
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = ()

    @property
    def pipeline_accept(self) -> bool:
        if (
            self.record is not None
            and self.record.watchdog is not None
            and self.record.watchdog.triggered
        ):
            return False
        return self.outcome is Outcome.COMPLETED or (
            self.outcome is Outcome.REVIEW
            and self.reason == EVALUATION_ACCEPTED_REASON
            and self.calls == 1
        )

    @property
    def decisive(self) -> _ImageView | None:
        role = _decisive_role([item.role for item in self.images])
        return next((item for item in self.images if item.role == role), None)

    @property
    def visual(self) -> str:
        if (
            self.record is not None
            and self.record.watchdog is not None
            and self.record.watchdog.triggered
        ):
            return "watchdog_failed"
        image = self.decisive
        return "no_image" if image is None else image.verdict


# Safety-bound allowlists: only these receipt meanings close accounting. New runtime
# reasons require an explicit accounting decision; unknowns never inherit terminality.
_FROZEN_STOPS = {
    Outcome.NOT_RUN: frozenset(
        {
            "stale_evidence_decision_121",
            "qwen_main_cases_only_decision_131",
            "reference_evidence_stale",
            "c2_blocked_no_continuation",
            "no_verification_replay_seam",
            "thinking_stage_not_measured",
        }
    ),
    Outcome.UNSUPPORTED: frozenset({"references_unsupported", "references_not_qualified"}),
    Outcome.REVIEW: frozenset({"reference_applicability_wrong_version"}),
}
_TERMINAL_STOPS = {
    Outcome.REVIEW: frozenset(
        {
            "placement_review_required",
            "planning_requires_review",
            "plan_ready_not_authorized_for_frozen_disposition",
            "candidate_routes_exhausted",
            "candidate_outcome_not_retry_safe",
        }
    ),
    Outcome.UNSUPPORTED: frozenset({"candidate_route_unsupported"}),
    Outcome.FAILED: frozenset(
        {
            "watchdog_triggered",
            "watchdog_escalated",
            "candidate_artifact_invalid",
            "plan_review_dispatch_refused",
            "candidate_support_probe_failed",
            *EDITOR_INPUT_REFUSAL_REASONS,
            REVIEW_REFUSED_REASON,
        }
    ),
    Outcome.TIMED_OUT: frozenset({"job_deadline_exceeded", "candidate_deadline_exceeded"}),
    Outcome.CANCELLED: frozenset({"cancellation_acknowledged"}),
}
_GROUND_STOPS = frozenset(
    {
        "c2_blocked_no_continuation",
        "c2_grounding_gate_not_passed",
        "continuation_requires_separate_freeze",
    }
)
_ADMISSION_STOPS = frozenset(
    {"requalification_failed", "qwen_profile_invalid", "qwen_planning_identity_differs"}
)
# All three work gates (and delivery, checked separately) are mandatory even when loading
# an older or incomplete report receipt.
_WORK_GATES = ("run_accounting", "scoring", "lifecycle")


def _row_processed(
    slot: MatrixSlot,
    record: RowRecord | None,
    *,
    ground: Mapping[str, Any] | None,
    admission: Mapping[str, Any] | None,
) -> bool:
    """Classify a sealed receipt, never its remapped presentation outcome.

    The current plan expresses optional work with named frozen exclusions. It gives
    no active row a generic phase_not_reached exemption, including planning-only rows.
    """

    if record is None:
        return False
    outcome, reason = record.outcome, record.reason_code
    if record.stage == "prepare" and record.generation_calls == 0:
        if (
            slot.disposition.value == outcome.value
            and reason == slot.reason_code
            and reason in _FROZEN_STOPS.get(outcome, frozenset())
        ):
            return True
        if outcome is Outcome.NOT_RUN:
            if slot.key.experiment_stratum is Stratum.PLACEMENT:
                return (
                    ground is not None
                    and reason in _GROUND_STOPS
                    and reason == ground.get("continuation_reason")
                )
            return (
                slot.family is EditorFamily.QWEN_IMAGE_2_1
                and slot.key.experiment_stratum is Stratum.MAIN
                and admission is not None
                and admission.get("status") == "refused"
                and reason in _ADMISSION_STOPS
                and reason == admission.get("reason_code")
            )
        return False
    if record.stage not in {"plan", "execute", "review"}:
        return False
    # A plan is still pending even if sealing displays it as NOT_RUN. Likewise,
    # producing a candidate does not discharge the required candidate review.
    if outcome is Outcome.NO_OP:
        return record.stage == "plan" and reason == "planning_no_op"
    if outcome is Outcome.COMPLETED:
        return record.generation_calls == 1 and (
            (record.stage == "review" and reason == "candidate_accepted_by_review")
            or (record.stage == "execute" and reason == "candidate_accepted_automatically")
        )
    if outcome is Outcome.REVIEW and reason == EVALUATION_ACCEPTED_REASON:
        return record.stage == "review" and record.generation_calls == 1
    if outcome is Outcome.REJECTED:
        return record.generation_calls == 1 and (
            (record.stage == "review" and reason == "candidate_rejected_by_review")
            or (
                record.stage == "execute"
                and reason in {"candidate_rejected_by_gate", EVALUATION_ACCEPTED_REASON}
            )
        )
    return reason in _TERMINAL_STOPS.get(outcome, frozenset())


@dataclass(frozen=True, slots=True)
class _Accounting:
    pending: tuple[str, ...]
    ground_processed: bool
    selection_processed: bool

    @property
    def complete(self) -> bool:
        return not self.pending and self.ground_processed and self.selection_processed


def _accounting_verdict(
    receipts: Sequence[tuple[MatrixSlot, RowRecord | None]],
    *,
    ground: Mapping[str, Any] | None,
    selection: Mapping[str, Any] | None,
    admission: Mapping[str, Any] | None,
) -> _Accounting:
    return _Accounting(
        tuple(
            slot.key.slug
            for slot, record in receipts
            if not _row_processed(slot, record, ground=ground, admission=admission)
        ),
        ground is not None,
        selection is not None,
    )


def _work_complete(completeness: Mapping[str, object]) -> bool:
    return all(completeness.get(key) is True for key in _WORK_GATES)


def _comparison_complete(completeness: Mapping[str, object]) -> bool:
    return _work_complete(completeness) and completeness.get("delivery") is True


class _Assets:
    """Image assets the gallery shows, each read once and bound to its digest."""

    def __init__(self, run: FrozenRun) -> None:
        self._run = run
        self._formats = set(run.settings.delivery.allowed_asset_formats)
        self.items: dict[str, _Asset] = {}

    def _add(
        self, data: bytes, *, sha256: str, origin: Literal["run", "project"], path: str
    ) -> _Asset:
        if hashlib.sha256(data).hexdigest() != sha256:
            raise WP8EvaluationError(f"image {path} differs from its bound digest")
        try:
            header = read_encoded_image_header(data, max_image_pixels=MAX_SOURCE_IMAGE_PIXELS)
        except ValueError as error:
            raise WP8EvaluationError(f"image {path} is not a bounded image") from error
        delivery = _IMAGE_FORMATS.get(header.media_type)
        if delivery is None:
            raise WP8EvaluationError(f"image {path} has an unsupported media type")
        asset = _Asset(
            sha256,
            header.media_type,
            len(data),
            origin,
            path,
            header.width,
            header.height,
            delivery[0] in self._formats,
        )
        return self.items.setdefault(sha256, asset)

    def artifact(self, ref: ArtifactRef) -> _Asset:
        cached = self.items.get(ref.sha256)
        if cached is not None:
            return cached
        data = self._run.store.read_bytes(ref.relative_path, max_bytes=ref.byte_count)
        if len(data) != ref.byte_count:
            raise WP8EvaluationError(f"image {ref.relative_path} differs from its byte count")
        return self._add(data, sha256=ref.sha256, origin="run", path=ref.relative_path)

    def project(self, path: str, sha256: str) -> _Asset:
        cached = self.items.get(sha256)
        if cached is not None:
            return cached
        data = read_project_file(
            self._run.store.project_root,
            path,
            directories={"outputs", "runs"},
            max_bytes=self._run.settings.limits.max_source_image_bytes,
        )
        return self._add(data, sha256=sha256, origin="project", path=path)

    def read(self, asset: _Asset) -> bytes:
        if asset.origin == "run":
            data = self._run.store.read_bytes(asset.relative_path, max_bytes=asset.byte_count)
        else:
            data = read_project_file(
                self._run.store.project_root,
                asset.relative_path,
                directories={"outputs", "runs"},
                max_bytes=self._run.settings.limits.max_source_image_bytes,
            )
        if hashlib.sha256(data).hexdigest() != asset.sha256:
            raise WP8EvaluationError(f"image {asset.relative_path} changed while reporting")
        return data


def _verdict(
    primary: ScoreRecord | None,
    pm: ScoreRecord | None,
    adjudication: AdjudicationRecord | None,
    rubric: WP8Rubric,
) -> str:
    if primary is None:
        return "unscored"
    if pm is not None and disagree(primary, pm, rubric):
        if adjudication is None:
            return "disputed"
        return "accepted" if adjudication.visually_acceptable else "not_accepted"
    return "accepted" if primary.visually_acceptable(rubric) else "not_accepted"


@dataclass(frozen=True, slots=True)
class _Model:
    run: FrozenRun
    manifest: Mapping[str, Any]
    manifest_sha256: str
    rubric: WP8Rubric
    inputs: LiveInputs
    rows: Mapping[str, _RowView]
    assets: _Assets
    sources: Mapping[str, _Asset | None]
    references: Mapping[str, tuple[tuple[str, _Asset | None], ...]]
    sample: Mapping[tuple[str, ScoreRole], str] | None
    ground: Mapping[str, Any] | None
    admission: Mapping[str, Any] | None
    selection: Mapping[str, Any] | None
    completeness: Mapping[str, bool]
    blocking: tuple[str, ...]
    now: datetime


def _build_model(run: FrozenRun, validation: Mapping[str, object], now: datetime) -> _Model:
    settings = run.settings
    manifest, manifest_sha = run.store.read_json(
        settings.paths.manifest_name, max_bytes=settings.limits.max_manifest_bytes
    )
    if manifest_sha != validation["manifest_sha256"]:
        raise WP8EvaluationError("the manifest changed during reporting")
    rubric = load_rubric(run)
    verified = run.freeze.get("fixture_bytes_verified") is True
    inputs = load_live_inputs(run, require_verified_fixtures=verified)
    assets = _Assets(run)
    sample = load_pm_sample(run)
    scoring = settings.scoring
    slots = _slots(run)
    ground = load_ground_record(run)
    admission = load_qwen_admission(run)
    selection = None
    if run.store.exists(DILATION_SELECTION_NAME):
        selection, _ = run.store.read_json(DILATION_SELECTION_NAME)
    chains = {slug: load_receipts(run.store, slug) for slug in slots}
    accounting = _accounting_verdict(
        [(slot, chains[slug][-1][2] if chains[slug] else None) for slug, slot in slots.items()],
        ground=ground,
        selection=selection,
        admission=admission,
    )
    rows: dict[str, _RowView] = {}
    for entry in manifest["rows"]:
        slug = str(entry["slug"])
        slot = slots[slug]
        chain = chains[slug]
        record = chain[-1][2] if chain else None
        artifacts = candidate_artifacts(chain)
        views: list[_ImageView] = []
        for role, kind in _ROLES:
            artifact = artifacts.get(kind)
            if artifact is None:
                continue
            primary = load_score(run, scoring.primary_scorer.scorer_id, slug, role)
            pm = load_score(run, scoring.pm_scorer.scorer_id, slug, role)
            for score in (primary, pm):
                if score is not None and score.candidate_sha256 != artifact.sha256:
                    raise WP8EvaluationError(f"score for {slug} {role} binds another candidate")
            adjudication = load_adjudication(run, slug, role)
            views.append(
                _ImageView(
                    role,
                    assets.artifact(artifact),
                    primary,
                    pm,
                    adjudication,
                    _verdict(primary, pm, adjudication, rubric),
                    sample is not None and sample.get((slug, role)) == artifact.sha256,
                )
            )
        mask_ref = None
        if record is not None:
            mask_ref = next(
                (item for item in record.artifacts if item.kind == "support_mask"), None
            )
        support_envelopes: tuple[EnvelopeSupportEvidence, ...] = ()
        relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = ()
        final_report = artifacts.get("final_report")
        if final_report is not None:
            summary_bytes = run.store.read_bytes(
                final_report.relative_path, max_bytes=final_report.byte_count
            )
            if hashlib.sha256(summary_bytes).hexdigest() != final_report.sha256:
                raise WP8EvaluationError("support report artifact changed")
            try:
                summary = loads_bounded(summary_bytes, max_depth=MAX_STORED_JSON_DEPTH)
            except (ValueError, RecursionError) as error:
                raise WP8EvaluationError("support report artifact is invalid") from error
            if isinstance(summary, dict) and "support_envelopes" in summary:
                support_envelopes = tuple(
                    validate_json_bounded(
                        EnvelopeSupportEvidence,
                        json.dumps(item),
                        strict=True,
                        max_depth=MAX_STORED_JSON_DEPTH,
                    )
                    for item in summary["support_envelopes"]
                )
            if isinstance(summary, dict) and "relation_envelopes" in summary:
                relation_envelopes = tuple(
                    validate_json_bounded(
                        RelationEnvelopeEvidence,
                        json.dumps(item),
                        strict=True,
                        max_depth=MAX_STORED_JSON_DEPTH,
                    )
                    for item in summary["relation_envelopes"]
                )
                if not relation_envelopes:
                    # The key is written only for a reviewed relation; empty is forged.
                    raise WP8EvaluationError("support report relation envelopes are invalid")
        rows[slug] = _RowView(
            slot,
            Outcome(str(entry["final_outcome"])),
            None if entry["final_reason_code"] is None else str(entry["final_reason_code"]),
            int(entry["generation_calls"]),
            record,
            tuple(views),
            None if mask_ref is None else assets.artifact(mask_ref),
            support_envelopes,
            relation_envelopes,
        )
    sources: dict[str, _Asset | None] = {}
    references: dict[str, tuple[tuple[str, _Asset | None], ...]] = {}
    for case_id in settings.suite.case_ids:
        case = inputs.suite.case(case_id)
        sources[case_id] = (
            assets.project(case.source.path, case.source.sha256) if verified else None
        )
        references[case_id] = tuple(
            (
                f"{item.role.value}: {item.asset.asset_id} ("
                + ("sent to the editor" if item.send_to_editor else "not sent to the editor")
                + ")",
                assets.project(item.asset.path, item.asset.sha256) if verified else None,
            )
            for item in case.references
        )
    for item in inputs.supplement:
        sources[f"{SUPPLEMENT_SUITE_ID}:{item.case_id}"] = (
            assets.project(item.source_path, item.source_sha256)
            if verified and item.source_sha256 is not None
            else None
        )
    images = [image for row in rows.values() for image in row.images]
    emitted = {
        (slug, image.role): image.asset.sha256 for slug, row in rows.items() for image in row.images
    }
    if sample is not None and any(emitted.get(key) != digest for key, digest in sample.items()):
        raise WP8EvaluationError("the PM sample names an image this run did not emit")
    if ground is not None and ground.get("approved_scope_enabled") is not False:
        # Decision 127 / plan section 7: the harness never enables approved_scope.
        raise WP8EvaluationError("the grounding gate record enables approved_scope")
    blocking: list[str] = []
    unscored = sum(1 for image in images if image.primary is None)
    if unscored:
        blocking.append(f"{unscored} emitted images have no primary score")
    if images and sample is None:
        blocking.append("the PM sample is not frozen")
    if sample is not None:
        unsampled = sum(
            1
            for (slug, role) in sample
            if not any(image.role == role and image.pm is not None for image in rows[slug].images)
        )
        if unsampled:
            blocking.append(f"{unsampled} sampled images lack a PM score")
    disputed = sum(1 for image in images if image.verdict == "disputed")
    if disputed:
        blocking.append(f"{disputed} primary/PM disagreements await adjudication")
    scoring_complete = not blocking
    if accounting.pending:
        blocking.append(f"{len(accounting.pending)} rows are unprocessed")
    if ground is None:
        blocking.append("grounding phase is unprocessed")
    if selection is None:
        blocking.append("dilation selection is unprocessed")
    lifecycle_complete = all(
        row.record is not None
        and row.record.release is not None
        and row.record.release.resources_returned
        and row.record.watchdog is not None
        for row in rows.values()
        if row.calls
    )
    # An unmatched begin is still active work, even when no image was emitted.
    begun: set[str] = set()
    ended: set[str] = set()
    for name in run.store.list(PHASES_DIRECTORY):
        phase, _ = run.store.read_json(f"{PHASES_DIRECTORY}/{name}")
        if phase.get("phase") == "job-begin":
            begun.add(f"{PHASES_DIRECTORY}/{name}")
        elif phase.get("phase") == "job-end":
            ended.add(str(phase.get("begin_receipt")))
        elif phase.get("phase") == "phase-stop" and phase.get("reason_code") in {
            "owned_cleanup_unverified",
            "resource_release_unverified",
        }:
            lifecycle_complete = False
    if begun - ended:
        lifecycle_complete = False
    if not lifecycle_complete:
        blocking.append("lifecycle evidence is incomplete")
    completeness = {
        "run_accounting": accounting.complete,
        "scoring": scoring_complete,
        "lifecycle": lifecycle_complete,
        # A rendered packet has not yet been delivered; record_delivery owns that receipt.
        "delivery": False,
    }
    return _Model(
        run,
        manifest,
        manifest_sha,
        rubric,
        inputs,
        rows,
        assets,
        sources,
        references,
        sample,
        ground,
        admission,
        selection,
        completeness,
        tuple(blocking),
        now,
    )


def _e(value: object) -> str:
    return html.escape("" if value is None else str(value), quote=True)


Href = Callable[[_Asset], str | None]

_CSS = """
:root{--bg:#ffffff;--fg:#1b1f24;--muted:#57606a;--line:#d0d7de;--card:#f6f8fa;
--ok:#1a7f37;--bad:#cf222e;--warn:#9a6700;--na:#6e7781}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#0d1117;
--fg:#e6edf3;--muted:#9da7b3;--line:#30363d;--card:#161b22;--ok:#3fb950;--bad:#f85149;
--warn:#d29922;--na:#8b949e}}
:root[data-theme="dark"]{--bg:#0d1117;--fg:#e6edf3;--muted:#9da7b3;--line:#30363d;
--card:#161b22;--ok:#3fb950;--bad:#f85149;--warn:#d29922;--na:#8b949e}
*{box-sizing:border-box}
body{margin:0;padding:16px;background:var(--bg);color:var(--fg);
font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1440px;margin:0 auto}
h1{font-size:22px;margin:0 0 8px}h2{font-size:18px;margin:28px 0 8px;
border-bottom:1px solid var(--line)}h3{font-size:15px;margin:16px 0 6px}
.banner{padding:8px 12px;border:1px solid var(--line);border-radius:6px;
background:var(--card);margin:8px 0}
.scroll{overflow-x:auto;max-width:100%}
table{border-collapse:collapse;width:100%}
th,td{border:1px solid var(--line);padding:4px 6px;text-align:left;vertical-align:top}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
@media (max-width:900px){.grid{grid-template-columns:minmax(0,1fr)}}
.cell{border:1px solid var(--line);border-radius:6px;padding:8px;background:var(--card);
min-width:0}
.cell h4{margin:0 0 4px;font-size:13px}
.badge{display:inline-block;padding:0 6px;border-radius:10px;border:1px solid currentColor;
font-size:12px}
.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.na{color:var(--na)}
figure{margin:4px 4px 4px 0;display:inline-block;max-width:100%;vertical-align:top}
figure img{display:block;max-width:100%;height:auto;max-height:240px;
border:1px solid var(--line)}
figcaption{font-size:12px;color:var(--muted)}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12px;word-break:break-all}
dl{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:0 8px;margin:4px 0;
font-size:12px}
dt{color:var(--muted)}dd{margin:0;min-width:0;overflow-wrap:anywhere}
.prompt{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
"""

_OUTCOME_CLASS: Mapping[Outcome, str] = {
    Outcome.COMPLETED: "ok",
    Outcome.CANDIDATE_PENDING_REVIEW: "warn",
    Outcome.PLAN_READY: "warn",
    Outcome.NO_OP: "ok",
    Outcome.REVIEW: "warn",
    Outcome.UNSUPPORTED: "na",
    Outcome.REJECTED: "bad",
    Outcome.FAILED: "bad",
    Outcome.TIMED_OUT: "bad",
    Outcome.CANCELLED: "bad",
    Outcome.NOT_RUN: "na",
}
_VERDICT_CLASS: Mapping[str, str] = {
    "accepted": "ok",
    "not_accepted": "bad",
    "disputed": "warn",
    "unscored": "na",
    "no_image": "na",
}


def _figure(asset: _Asset | None, caption: str, href: Href) -> str:
    if asset is None:
        return (
            f"<figure><figcaption>{_e(caption)}: bytes not verified in this freeze"
            "</figcaption></figure>"
        )
    target = href(asset)
    size = f"{asset.width}x{asset.height}"
    if target is None:
        return (
            f"<figure><figcaption>{_e(caption)} ({_e(size)}): format not approved for "
            f'delivery <span class="mono">{_e(asset.sha256[:12])}</span></figcaption></figure>'
        )
    return (
        f'<figure><a href="{_e(target)}"><img src="{_e(target)}" alt="{_e(caption)}" '
        f'loading="lazy" width="{asset.width}" height="{asset.height}"></a>'
        f'<figcaption>{_e(caption)} ({_e(size)}) <span class="mono">{_e(asset.sha256[:12])}'
        "</span></figcaption></figure>"
    )


def _score_text(score: ScoreRecord | None, label: str) -> str:
    if score is None:
        return f"{label}: none"
    met = sum(1 for item in score.requirement_verdicts if item.verdict == "met")
    return (
        f"{label} {score.scorer.scorer_id} ({score.scorer.model_id}, {score.review_label}, "
        f"{score.inspection_scale}): semantic {score.semantic}, preservation "
        f"{score.preservation}, naturalness {score.naturalness}, defect "
        f"{'n/a' if score.defect_severity is None else score.defect_severity}; mandatory met "
        f"{met}/{len(score.requirement_verdicts)}"
    )


def _image_html(image: _ImageView, href: Href) -> str:
    parts = [_figure(image.asset, f"{image.role} candidate", href)]
    verdict_class = _VERDICT_CLASS.get(image.verdict, "na")
    lines = [
        f'<span class="badge {verdict_class}">visual {image.role}: {_e(image.verdict)}</span>'
        + (" (PM sample)" if image.sampled else ""),
        _e(_score_text(image.primary, "primary")),
    ]
    if image.pm is not None:
        lines.append(_e(_score_text(image.pm, "PM")))
    if image.adjudication is not None:
        lines.append(
            _e(
                f"adjudication by {image.adjudication.adjudicator.scorer_id}: "
                f"{'accepted' if image.adjudication.visually_acceptable else 'not accepted'}"
                f" - {image.adjudication.rationale}"
            )
        )
    if image.primary is not None:
        lines.append(_e(f"primary rationale: {image.primary.rationale}"))
    return "".join(parts) + "<div>" + "<br>".join(lines) + "</div>"


def _seconds(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} s"


def _row_details(row: _RowView) -> str:
    record = row.record
    items: list[tuple[str, str]] = [
        (
            "calls",
            f"{row.calls}" + (" (no editor dispatch)" if row.calls == 0 else " generation"),
        ),
        ("lane", f"planned {_LANE_NAMES[row.slot.lane]}"),
    ]
    if record is not None:
        items.append(("actual lane", record.actual_lane.value))
        items.append(
            (
                "autonomy",
                "fully autonomous success"
                if record.fully_autonomous_success
                else ("operator-assisted" if record.operator_assisted else "not completed"),
            )
        )
        if record.seed is not None:
            items.append(("seed", str(record.seed)))
        if row.support_envelopes:
            items.append(
                (
                    "interaction envelopes",
                    json.dumps(
                        [item.model_dump(mode="json") for item in row.support_envelopes],
                        sort_keys=True,
                    ),
                )
            )
        if row.relation_envelopes:
            items.append(
                (
                    "reviewed relation envelopes",
                    json.dumps(
                        [item.model_dump(mode="json") for item in row.relation_envelopes],
                        sort_keys=True,
                    ),
                )
            )
        timings = record.timings
        items.append(
            (
                "time",
                f"planning {_seconds(timings.planning_seconds)}, candidate "
                f"{_seconds(timings.candidate_seconds)}, total {_seconds(timings.total_seconds)}",
            )
        )
        if record.watchdog is not None:
            watchdog = record.watchdog
            items.append(
                (
                    "watchdog",
                    f"{watchdog.baseline_status}, steps {watchdog.steps_completed}/"
                    f"{watchdog.total_steps if watchdog.total_steps is not None else '?'}, "
                    f"elapsed {_seconds(watchdog.elapsed_seconds)}"
                    + (
                        f", triggered {watchdog.trigger_reason}"
                        f" (cancel acknowledged {watchdog.cancel_acknowledged})"
                        if watchdog.triggered
                        else ""
                    ),
                )
            )
        if record.release is not None:
            release = record.release
            items.append(
                (
                    "release",
                    f"{release.terminal_state}, resources returned {release.resources_returned}"
                    f", host delta {release.host_available_delta_bytes} B, GPU delta "
                    f"{release.gpu_used_delta_mib} MiB, waited {_seconds(release.waited_seconds)}",
                )
            )
        if record.capability_annotation or record.applicability_annotation:
            items.append(
                (
                    "annotations",
                    ", ".join(
                        item
                        for item in (record.capability_annotation, record.applicability_annotation)
                        if item
                    ),
                )
            )
    if row.slot.reason_code and (record is None or record.reason_code != row.slot.reason_code):
        items.append(("frozen reason", row.slot.reason_code))
    return "<dl>" + "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in items) + "</dl>"


def _cell(row: _RowView | None, heading: str, href: Href) -> str:
    if row is None:
        return (
            f'<div class="cell"><h4>{_e(heading)}</h4>'
            '<span class="na">no row in the frozen matrix</span></div>'
        )
    outcome_class = _OUTCOME_CLASS.get(row.outcome, "na")
    head = (
        f'<div class="cell"><h4>{_e(heading)}</h4>'
        f'<span class="badge {outcome_class}">{_e(row.outcome.value)}</span> '
        f'<span class="mono">{_e(row.reason or "")}</span>'
    )
    accept = ""
    if row.calls:
        accept = (
            f"<div>pipeline accept: {'yes' if row.pipeline_accept else 'no'}; "
            f"visual accept: {_e(row.visual)}</div>"
        )
    images = "".join(_image_html(image, href) for image in row.images)
    mask = "" if row.mask is None else _figure(row.mask, "approved support mask", href)
    return head + accept + _row_details(row) + images + mask + "</div>"


def _family_columns(run: FrozenRun) -> list[tuple[str, EditorFamily, str]]:
    labels = run.settings.delivery.column_labels
    return [(item.route_id, item.family, labels[item.family]) for item in run.settings.routes]


def _qwen_status(model: _Model) -> str:
    status = str(model.manifest["qwen_phase_status"])
    if status == "excluded":
        return "excluded (decision 125, defer_stale): every row is not_run with its stale reason"
    admission = model.admission
    if status == "refused" and admission is not None:
        detail = admission.get("detail")
        return f"refused at admission: {admission.get('reason_code')}" + (
            f" ({detail})" if isinstance(detail, str) and detail else ""
        )
    if status == "not_reached":
        return "admission not reached: rows not_run"
    if status == "admitted_no_generation":
        return "admitted (fresh requalification evidence), no generation recorded"
    return "ran in its separate decision-131 phase after the SDXL/FLUX family seal"


def _row_key(
    model: _Model,
    *,
    suite: str,
    case: str,
    variant: ReferenceVariant,
    route: str,
    stratum: Stratum,
    arm: ThinkingArm = ThinkingArm.OFF,
    px: int = 0,
) -> _RowView | None:
    for row in model.rows.values():
        key = row.slot.key
        if (
            key.suite_id == suite
            and key.case_id == case
            and key.reference_variant is variant
            and key.editor_route_id == route
            and key.experiment_stratum is stratum
            and key.thinking_arm is arm
            and key.mask_dilation_px == px
        ):
            return row
    return None


def _family_stats(model: _Model, route: str, variant: ReferenceVariant) -> dict[str, object]:
    rows = [
        row
        for row in model.rows.values()
        if row.slot.key.editor_route_id == route
        and row.slot.key.suite_id == SUITE_ID
        and row.slot.key.experiment_stratum is Stratum.MAIN
        and row.slot.key.reference_variant is variant
    ]
    decisive = [row.decisive for row in rows]
    totals = [
        row.record.timings.total_seconds
        for row in rows
        if row.record is not None and row.record.timings.total_seconds is not None
    ]
    images = [image for row in rows for image in row.images]
    return {
        "rows": len(rows),
        "not_run": sum(1 for row in rows if row.outcome is Outcome.NOT_RUN),
        "editor_input_refused": sum(
            1
            for row in rows
            if row.outcome is Outcome.FAILED and row.reason in EDITOR_INPUT_REFUSAL_REASONS
        ),
        "review_refused": sum(
            1
            for row in rows
            if row.outcome is Outcome.FAILED and row.reason == REVIEW_REFUSED_REASON
        ),
        "generation_calls": sum(row.calls for row in rows),
        "pipeline_accept": sum(1 for row in rows if row.pipeline_accept),
        "visual_accept": sum(1 for row in rows if row.visual == "accepted"),
        "both_accept": sum(1 for row in rows if row.pipeline_accept and row.visual == "accepted"),
        "mandatory_success": sum(
            1
            for image in decisive
            if image is not None and image.primary is not None and _mandatory_success(image.primary)
        ),
        "raw_preservation_violations": sum(
            1 for image in images if image.role == "raw" and _violates(image)
        ),
        "final_preservation_violations": sum(
            1 for image in images if image.role == "final" and _violates(image)
        ),
        "autonomous_planning": sum(
            1
            for row in rows
            if row.record is not None and row.record.actual_lane.value == "autonomous_planning"
        ),
        "reviewed_plan": sum(
            1
            for row in rows
            if row.record is not None and row.record.actual_lane.value == "reviewed_plan"
        ),
        "fully_autonomous_success": sum(
            1 for row in rows if row.record is not None and row.record.fully_autonomous_success
        ),
        "safe_stops": sum(
            1 for row in rows if row.outcome in _SAFE_STOPS and not row.pipeline_accept
        ),
        "median_total_seconds": None if not totals else statistics.median(totals),
    }


def _violates(image: _ImageView) -> bool:
    score = image.primary
    return score is not None and any(
        item.verdict == "violated" for item in score.preservation_verdicts
    )


_STAT_LABELS: tuple[tuple[str, str], ...] = (
    ("rows", "rows (denominator)"),
    ("not_run", "not_run"),
    ("editor_input_refused", "editor input refused"),
    ("review_refused", "candidate review refused"),
    ("generation_calls", "generation calls"),
    ("pipeline_accept", "pipeline accept"),
    ("visual_accept", "visual accept"),
    ("both_accept", "pipeline and visual accept"),
    ("mandatory_success", "mandatory success"),
    ("raw_preservation_violations", "raw preservation violations"),
    ("final_preservation_violations", "final preservation violations"),
    ("autonomous_planning", "autonomous planning"),
    ("reviewed_plan", "reviewed plan"),
    ("fully_autonomous_success", "fully autonomous success"),
    ("safe_stops", "safe stops (no_op/review/unsupported)"),
    ("median_total_seconds", "median total time (s)"),
)


def _stats_table(model: _Model, variant: ReferenceVariant) -> str:
    columns = _family_columns(model.run)
    stats = [_family_stats(model, route, variant) for route, _, _ in columns]
    head = "".join(f"<th>{_e(label)}</th>" for _, _, label in columns)
    body = []
    for key, label in _STAT_LABELS:
        cells = []
        for item in stats:
            value = item[key]
            cells.append(f"<td>{_e('n/a' if value is None else value)}</td>")
        body.append(f"<tr><th>{_e(label)}</th>{''.join(cells)}</tr>")
    return (
        f'<div class="scroll"><table><thead><tr><th>measure</th>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


def _main_section(model: _Model, href: Href) -> str:
    columns = _family_columns(model.run)
    parts = []
    for case_id in model.run.settings.suite.case_ids:
        case = model.inputs.suite.case(case_id)
        parts.append(f'<h3 id="case-{_e(case_id)}">{_e(case_id)}: {_e(case.title)}</h3>')
        parts.append(
            f'<div class="prompt">{_e(case.prompt.original_prompt)}</div>'
            + _figure(model.sources.get(case_id), "SOURCE", href)
            + "".join(_figure(asset, label, href) for label, asset in model.references[case_id])
        )
        for variant in ReferenceVariant:
            cells = [
                _row_key(
                    model,
                    suite=SUITE_ID,
                    case=case_id,
                    variant=variant,
                    route=route,
                    stratum=Stratum.MAIN,
                )
                for route, _, _ in columns
            ]
            if all(item is None for item in cells):
                continue
            parts.append(f'<div>variant {_e(variant.value)}</div><div class="grid">')
            parts.extend(
                _cell(row, label, href) for row, (_, _, label) in zip(cells, columns, strict=True)
            )
            parts.append("</div>")
    return "".join(parts)


def _rows_table(rows: Sequence[_RowView], href: Href) -> str:
    if not rows:
        return '<p class="na">no rows</p>'
    parts = ['<div class="grid">']
    for row in rows:
        key = row.slot.key
        heading = (
            f"{key.case_id} {key.reference_variant.value} {key.editor_route_id} "
            f"{key.thinking_arm.value} {key.placement_phase.value} {key.mask_dilation_px}px"
        )
        parts.append(_cell(row, heading, href))
    parts.append("</div>")
    return "".join(parts)


def _stratum_rows(model: _Model, stratum: Stratum) -> list[_RowView]:
    return [row for row in model.rows.values() if row.slot.key.experiment_stratum is stratum]


def _placement_section(model: _Model, href: Href) -> str:
    c2 = model.run.settings.c2
    ground = model.ground
    lines = [
        f"C2 disposition: {c2.disposition.value}"
        + (f" ({c2.accepted_revision})" if c2.accepted_revision else ""),
        f"initial placement policy: {c2.initial_placement_policy}",
        "approved_scope: not enabled in this run"
        + (
            " (C2 BLOCKED: never enabled)"
            if c2.disposition is C2Disposition.BLOCKED
            else " (dev only, after a passed live gate and a separate continuation freeze)"
        ),
    ]
    if ground is None:
        lines.append("live grounding gate: not recorded")
    else:
        lines.append(
            f"live grounding gate: {ground.get('status')} ({ground.get('reason_code')}); "
            f"continuation: {ground.get('continuation_reason')}"
        )
    table = ""
    if ground is not None and isinstance(ground.get("cases"), list):
        body = "".join(
            f"<tr><td>{_e(item.get('case_id'))}</td><td>{_e(item.get('status'))}</td>"
            f"<td>{_e(item.get('reason_code'))}</td><td>{_e(item.get('job_state'))}</td>"
            f'<td class="mono">{_e(item.get("v08_proposal_sha256"))}</td></tr>'
            for item in ground["cases"]
            if isinstance(item, dict)
        )
        table = (
            '<div class="scroll"><table><thead><tr><th>case</th><th>gate status</th>'
            "<th>reason</th><th>job state</th><th>placement proposal</th></tr></thead>"
            f"<tbody>{body}</tbody></table></div>"
        )
    return (
        '<div class="banner">'
        + "<br>".join(_e(item) for item in lines)
        + "</div>"
        + table
        + "<h3>Continuation rows</h3>"
        + _rows_table(_stratum_rows(model, Stratum.PLACEMENT), href)
    )


def _diagnostic_section(model: _Model, href: Href) -> str:
    columns = _family_columns(model.run)
    parts = []
    for item in model.inputs.supplement:
        parts.append(f"<h3>{_e(item.case_id)} ({_e(item.role)})</h3>")
        parts.append(
            f'<div class="prompt">{_e(item.prompt)}</div>'
            + _figure(model.sources.get(f"{SUPPLEMENT_SUITE_ID}:{item.case_id}"), "SOURCE", href)
        )
        cells = [
            _row_key(
                model,
                suite=SUPPLEMENT_SUITE_ID,
                case=item.case_id,
                variant=ReferenceVariant.WITHOUT,
                route=route,
                stratum=Stratum.DIAGNOSTIC,
            )
            for route, _, _ in columns
        ]
        parts.append('<div class="grid">')
        parts.extend(
            _cell(row, label, href) for row, (_, _, label) in zip(cells, columns, strict=True)
        )
        parts.append("</div>")
    return "".join(parts)


def _dilation_section(model: _Model, href: Href) -> str:
    selection = model.selection
    if selection is None:
        return '<p class="na">dilation subset not frozen: no 2/4-px rows</p>'
    parts = []
    for family in selection.get("families", []):
        parts.append(
            f"<h3>{_e(family.get('route_id'))}: {_e(family.get('status'))}"
            f" {_e(family.get('reason') or '')}</h3>"
        )
        for chosen in family.get("selected", []):
            baseline = model.rows.get(str(chosen.get("baseline_slug")))
            if baseline is None:
                continue
            key = baseline.slot.key
            widths = [
                _row_key(
                    model,
                    suite=key.suite_id,
                    case=key.case_id,
                    variant=key.reference_variant,
                    route=key.editor_route_id,
                    stratum=Stratum.DILATION,
                    px=px,
                )
                for px in model.run.settings.dilation.probe_widths
            ]
            parts.append(
                f"<div>{_e(key.case_id)} {_e(key.reference_variant.value)} severity "
                f"{_e(chosen.get('severity'))}: each width compared independently with 0 px</div>"
                '<div class="grid">'
                + _cell(baseline, "0 px baseline", href)
                + "".join(
                    _cell(row, f"{px} px", href)
                    for row, px in zip(
                        widths, model.run.settings.dilation.probe_widths, strict=True
                    )
                )
                + "</div>"
            )
        excluded = family.get("excluded", [])
        if excluded:
            body = "".join(
                f'<tr><td class="mono">{_e(item.get("baseline_slug"))}</td>'
                f"<td>{_e(item.get('reason'))}</td></tr>"
                for item in excluded
            )
            parts.append(
                '<div class="scroll"><table><thead><tr><th>excluded baseline</th>'
                f"<th>reason</th></tr></thead><tbody>{body}</tbody></table></div>"
            )
    return "".join(parts)


def _planning(row: _RowView | None, stage: str) -> StageMeasurement | None:
    if row is None or row.record is None or row.record.planning is None:
        return None
    return next(
        (item for item in row.record.planning.stage_measurements if item.stage == stage), None
    )


@dataclass(frozen=True, slots=True)
class ThinkingPair:
    suite_id: str
    case_id: str
    outcome: str
    reason: str | None
    verdict: Literal["fixed", "regression", "unchanged", "unpaired", "not_run"]
    time_ratio: float | None


@dataclass(frozen=True, slots=True)
class ThinkingSummary:
    arm: str
    stage: str
    fixed: int
    regressions: int
    unpaired: int
    max_time_ratio: float | None
    gate: str
    pairs: tuple[ThinkingPair, ...]

    def receipt(self) -> dict[str, object]:
        return {
            "arm": self.arm,
            "stage": self.stage,
            "fixed": self.fixed,
            "regressions": self.regressions,
            "unpaired": self.unpaired,
            "max_time_ratio": self.max_time_ratio,
            "gate": self.gate,
        }


def _thinking_off_rows(model: _Model) -> dict[tuple[str, str], _RowView]:
    """The thinking-off planning row of each case: main N rows, diagnostic rows."""

    off: dict[tuple[str, str], _RowView] = {}
    for row in sorted(model.rows.values(), key=lambda item: item.slot.key.slug):
        key = row.slot.key
        baseline = (key.suite_id == SUITE_ID and key.experiment_stratum is Stratum.MAIN) or (
            key.suite_id == SUPPLEMENT_SUITE_ID and key.experiment_stratum is Stratum.DIAGNOSTIC
        )
        if (
            baseline
            and key.reference_variant is ReferenceVariant.WITHOUT
            and key.thinking_arm is ThinkingArm.OFF
            and row.record is not None
            and row.record.planning is not None
        ):
            off.setdefault((key.suite_id, key.case_id), row)
    return off


def thinking_summary(model: _Model) -> list[ThinkingSummary]:
    """Per thinking arm: fixed failures, regressions, time ratios and the dev-enable gate.

    Decision 37: a stage is a dev-enable candidate only when it fixes at least the
    configured number of real failures, breaks none, stays within the time ratio for
    every matched case, and every case of the arm ran and is paired. Anything else
    keeps it off; an arm whose rows are all ``not_run`` is reported as not measured.
    """

    settings = model.run.settings.thinking
    off = _thinking_off_rows(model)
    summaries: list[ThinkingSummary] = []
    for arm, stage in _STAGES.items():
        rows = sorted(
            (
                row
                for row in _stratum_rows(model, Stratum.THINKING)
                if row.slot.key.thinking_arm is arm
            ),
            key=lambda item: (item.slot.key.suite_id, item.slot.key.case_id),
        )
        if not rows:
            continue
        fixed = regressions = unpaired = 0
        ratios: list[float] = []
        pairs: list[ThinkingPair] = []
        for row in rows:
            key = row.slot.key
            verdict: Literal["fixed", "regression", "unchanged", "unpaired", "not_run"]
            ratio: float | None = None
            if row.outcome is Outcome.NOT_RUN:
                verdict = "not_run"
            else:
                on = _planning(row, stage)
                baseline = _planning(off.get((key.suite_id, key.case_id)), stage)
                if (
                    on is not None
                    and baseline is not None
                    and on.input_sha256 == baseline.input_sha256
                ):
                    ratio = on.seconds / baseline.seconds
                    ratios.append(ratio)
                if on is None or baseline is None or ratio is None:
                    unpaired += 1
                    verdict = "unpaired"
                elif baseline.failed and not on.failed:
                    fixed += 1
                    verdict = "fixed"
                elif on.failed and not baseline.failed:
                    regressions += 1
                    verdict = "regression"
                else:
                    verdict = "unchanged"
            pairs.append(
                ThinkingPair(
                    key.suite_id, key.case_id, row.outcome.value, row.reason, verdict, ratio
                )
            )
        worst = max(ratios, default=None)
        if all(item.verdict == "not_run" for item in pairs):
            reasons = sorted({item.reason or "not_run" for item in pairs})
            gate = "not measured: " + ", ".join(reasons)
        else:
            # Missing paired evidence keeps the stage off: a case that did not run is
            # as unproven as one that ran without a scored thinking-off partner.
            blockers = []
            not_run = sum(1 for item in pairs if item.verdict == "not_run")
            if not_run:
                blockers.append(f"{not_run} cases not run")
            if unpaired:
                blockers.append(f"{unpaired} cases lack paired evidence")
            if fixed < settings.min_fixed_failures:
                blockers.append(f"{fixed} fixed failures, below {settings.min_fixed_failures}")
            if regressions > settings.max_regressions:
                blockers.append(f"{regressions} regressions")
            if worst is not None and worst > settings.max_time_ratio:
                blockers.append(f"time ratio {worst:.2f} above {settings.max_time_ratio:g}")
            gate = (
                "keep off: " + "; ".join(blockers)
                if blockers
                else "dev-enable candidate (PM decision after the sealed report)"
            )
        summaries.append(
            ThinkingSummary(
                arm.value, stage, fixed, regressions, unpaired, worst, gate, tuple(pairs)
            )
        )
    return summaries


def _thinking_section(model: _Model) -> str:
    parts = []
    for summary in thinking_summary(model):
        body = "".join(
            f"<tr><td>{_e(item.suite_id)}</td><td>{_e(item.case_id)}</td>"
            f"<td>{_e(item.outcome)}</td><td>{_e(item.reason)}</td><td>{_e(item.verdict)}</td>"
            f"<td>{_e('n/a' if item.time_ratio is None else f'{item.time_ratio:.2f}')}</td></tr>"
            for item in summary.pairs
        )
        parts.append(
            f"<h3>{_e(summary.arm)} ({_e(summary.stage)}): {_e(summary.gate)}</h3>"
            '<div class="scroll"><table><thead><tr><th>suite</th><th>case</th><th>outcome</th>'
            "<th>reason</th><th>versus thinking off</th><th>time ratio</th></tr></thead>"
            f"<tbody>{body}</tbody></table></div>"
        )
    return "".join(parts) or '<p class="na">no thinking rows</p>'


def _header(model: _Model) -> str:
    run = model.run
    manifest = model.manifest
    label = str(manifest["delivery_label"])
    columns = _family_columns(run)
    qwen = EditorFamily.QWEN_IMAGE_2_1
    delivery = (
        "Three-editor scope: " if label == "three_editor" else "Two-editor scope: "
    ) + ", ".join(item[2] for item in columns if label == "three_editor" or item[1] is not qwen)
    sample_status = (
        "not applicable"
        if not any(row.images for row in model.rows.values())
        else "reviewed"
        if model.completeness["scoring"] and model.sample is not None
        else "incomplete"
    )
    completeness = (
        f"Gallery complete; PM sample: {sample_status}."
        if _work_complete(model.completeness)
        else "Gallery INCOMPLETE: " + "; ".join(model.blocking) + f"; PM sample: {sample_status}"
    )
    completeness += "; " + ", ".join(
        f"{name}: {'complete' if complete else 'incomplete'}"
        for name, complete in model.completeness.items()
    )
    legend = "".join(
        f"<li>{_e(text)}: "
        + (
            _e(_qwen_status(model))
            if family is EditorFamily.QWEN_IMAGE_2_1
            else "measured in this run"
            if any(
                row.slot.family is family
                and row.calls > 0
                and row.record is not None
                and row.record.watchdog is not None
                and row.record.watchdog.telemetry_generation is not None
                for row in model.rows.values()
            )
            else "not measured in this run"
        )
        + "</li>"
        for _, family, text in columns
    )
    return (
        "<h1>WP8 editor comparison</h1>"
        f'<div class="banner"><strong>{_e(delivery)}</strong><br>{_e(completeness)}<br>'
        f'run <span class="mono">{_e(run.run_id)}</span>, manifest '
        f'<span class="mono">{_e(model.manifest_sha256)}</span>, rubric '
        f'<span class="mono">{_e(run.settings.scoring.rubric_sha256)}</span>, rendered '
        f"{_e(utc_text(model.now))}<br>Private evidence: scores are labelled agent review "
        "under user delegation unless a human scored; review, unsupported, no_op and "
        "not_run cells carry no image score.</div>"
        f"<ul>{legend}</ul>"
    )


def render_html(model: _Model, href: Href) -> str:
    """The whole escaped gallery; every asset link comes from ``href`` (no remote URL)."""

    sections = [
        _header(model),
        "<h2>Main cases, N variant (denominator: frozen main rows)</h2>",
        _stats_table(model, ReferenceVariant.WITHOUT),
        "<h2>Reference stratum, W variant</h2>",
        _stats_table(model, ReferenceVariant.WITH),
        "<h2>Gallery</h2>",
        _main_section(model, href),
        "<h2>Placement and C2 grounding</h2>",
        _placement_section(model, href),
        "<h2>Diagnostic appendix</h2>",
        _diagnostic_section(model, href),
        "<h2>Mask dilation stratum</h2>",
        _dilation_section(model, href),
        "<h2>Cancellation probes</h2>",
        _rows_table(_stratum_rows(model, Stratum.CANCEL_PROBE), href),
        "<h2>Thinking (planner and audit, matched inputs)</h2>",
        _thinking_section(model),
    ]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>WP8 Editor Comparison</title>"
        f"<style>{_CSS}</style></head><body><main>{''.join(sections)}</main></body></html>"
    )


def _next_version(run: FrozenRun) -> str:
    numbers = [
        int(match.group(1))
        for name in run.store.list(REPORTS_DIRECTORY)
        if (match := _VERSION.fullmatch(name)) is not None
    ]
    following = max(numbers, default=0) + 1
    if following > MAX_REPORT_VERSIONS:
        raise WP8EvaluationError("the report version bound is exhausted")
    return f"v{following:03d}"


def render_report(run: FrozenRun, *, now: datetime) -> dict[str, object]:
    """Write one new create-only report version (gallery, packet, receipt)."""

    validation = _require_sealed(run)
    _require_layout(run)
    settings = run.settings
    model = _build_model(run, validation, now)
    version = _next_version(run)
    directory = f"{REPORTS_DIRECTORY}/{version}"
    report_dir = run.store.project_relative(directory)

    def local(asset: _Asset) -> str:
        target = (
            run.store.project_relative(asset.relative_path)
            if asset.origin == "run"
            else asset.relative_path
        )
        return quote(posixpath.relpath(target, start=report_dir), safe="/._-~")

    def packet(asset: _Asset) -> str | None:
        return asset.packet_path if asset.deliverable else None

    local_html = render_html(model, local).encode("utf-8")
    packet_html = render_html(model, packet).encode("utf-8")
    limit = settings.limits.max_report_bytes
    if len(local_html) > limit or len(packet_html) > limit:
        raise WP8EvaluationError("the gallery exceeds max_report_bytes")
    gallery = run.store.create_bytes(f"{directory}/{settings.paths.html_name}", local_html)
    packet_dir = f"{directory}/{settings.paths.artifact_packet_directory}"
    assets: list[dict[str, object]] = []
    for asset in sorted(model.assets.items.values(), key=lambda item: item.sha256):
        if not asset.deliverable:
            continue
        stored = run.store.create_bytes(
            f"{packet_dir}/{asset.packet_path}", model.assets.read(asset)
        )
        assets.append(
            {
                "path": asset.packet_path,
                "sha256": stored.sha256,
                "byte_count": stored.byte_count,
                "media_type": asset.media_type,
            }
        )
    index = run.store.create_bytes(f"{packet_dir}/{PACKET_HTML_NAME}", packet_html)
    packet_receipt = run.store.create_json(
        f"{packet_dir}/{PACKET_RECEIPT_NAME}",
        {
            "schema_version": PACKET_SCHEMA,
            "run_id": run.run_id,
            "report_version": version,
            "manifest_sha256": model.manifest_sha256,
            "delivery_mode": settings.delivery.private_delivery_mode,
            "html": {"path": PACKET_HTML_NAME, "sha256": index.sha256},
            "assets": assets,
            # Decision 49: published only by the PM in a private session (receipt later).
            "delivery_status": "not_published",
        },
    )
    scores = []
    for row in model.rows.values():
        for image in row.images:
            for score in (image.primary, image.pm):
                if score is None:
                    continue
                path = score_path(run, score.scorer.scorer_id, score.row_slug, score.image_role)
                scores.append({"path": path, "sha256": run.store.digest(path)[0]})
    receipt = run.store.create_json(
        f"{directory}/{REPORT_RECEIPT_NAME}",
        {
            "schema_version": REPORT_SCHEMA,
            "run_id": run.run_id,
            "report_version": version,
            "created_at": utc_text(now),
            "freeze_sha256": run.freeze_sha256,
            "manifest_sha256": model.manifest_sha256,
            "rubric_sha256": settings.scoring.rubric_sha256,
            "delivery_label": model.manifest["delivery_label"],
            "qwen_phase_status": model.manifest["qwen_phase_status"],
            "gallery_complete": _work_complete(model.completeness),
            "completeness": dict(model.completeness),
            "comparison_complete": _comparison_complete(model.completeness),
            "blocking": list(model.blocking),
            "gallery": {"path": gallery.relative_path, "sha256": gallery.sha256},
            "packet": {"path": packet_receipt.relative_path, "sha256": packet_receipt.sha256},
            "pm_sample_sha256": (
                run.store.read_json(PM_SAMPLE_NAME)[1] if run.store.exists(PM_SAMPLE_NAME) else None
            ),
            "scores": sorted(scores, key=lambda item: str(item["path"])),
            "thinking": [item.receipt() for item in thinking_summary(model)],
        },
    )
    return {
        "report_version": version,
        "gallery": run.store.project_relative(gallery.relative_path),
        "packet": run.store.project_relative(packet_receipt.relative_path),
        "receipt_sha256": receipt.sha256,
        "gallery_complete": _work_complete(model.completeness),
        "completeness": dict(model.completeness),
        "comparison_complete": _comparison_complete(model.completeness),
        "blocking": list(model.blocking),
        "delivery_label": model.manifest["delivery_label"],
    }


def _artifact_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname != _ARTIFACT_HOST
        or parsed.port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or _ARTIFACT_PATH.fullmatch(parsed.path) is None
        or len(value) > _MAX_ARTIFACT_URL_CHARACTERS
    ):
        raise WP8EvaluationError("the delivery URL is not a private claude.ai artifact link")
    return value


def record_delivery(
    run: FrozenRun, version: str, artifact_url: str, *, now: datetime
) -> StoredFile:
    """The PM's receipt that a report version's packet was published privately and matched."""

    if _VERSION.fullmatch(version) is None:
        raise WP8EvaluationError("report version must look like v001")
    _require_layout(run)
    directory = f"{REPORTS_DIRECTORY}/{version}"
    if not run.store.exists(f"{directory}/{REPORT_RECEIPT_NAME}"):
        raise WP8EvaluationError(f"report {version} does not exist")
    receipt, receipt_sha = run.store.read_json(f"{directory}/{REPORT_RECEIPT_NAME}")
    packet = receipt.get("packet") if isinstance(receipt, dict) else None
    if not isinstance(packet, dict) or receipt.get("run_id") != run.run_id:
        raise WP8EvaluationError(f"report {version} receipt is invalid")
    packet_value, packet_sha = run.store.read_json(str(packet["path"]))
    if packet_sha != packet.get("sha256") or not isinstance(packet_value, dict):
        raise WP8EvaluationError(f"report {version} packet changed after rendering")
    completeness = {**receipt.get("completeness", {}), "delivery": True}
    # The PM publishes exactly these bytes: every packet file must still match its digest.
    packet_dir = posixpath.dirname(str(packet["path"]))
    listed = [packet_value.get("html"), *list(packet_value.get("assets") or [])]
    for item in listed:
        if not isinstance(item, dict):
            raise WP8EvaluationError(f"report {version} packet lists an invalid file")
        if run.store.digest(f"{packet_dir}/{item.get('path')}")[0] != item.get("sha256"):
            raise WP8EvaluationError(f"report {version} packet file changed after rendering")
    return run.store.create_json(
        f"{directory}/{DELIVERY_RECEIPT_NAME}",
        {
            "schema_version": DELIVERY_SCHEMA,
            "run_id": run.run_id,
            "report_version": version,
            "report_sha256": receipt_sha,
            "packet_sha256": packet_sha,
            "artifact_url": _artifact_url(artifact_url),
            "visibility": "private",
            "pm_verified_matches_local": True,
            "completeness": completeness,
            "comparison_complete": _comparison_complete(completeness),
            "recorded_at": utc_text(now),
        },
    )


def score_import_path(project_root: Path, relative: str, *, max_bytes: int) -> bytes:
    """Read one reviewer-authored import file from ``runs/`` (bounded)."""

    return read_project_file(project_root, relative, directories={"runs"}, max_bytes=max_bytes)


__all__ = [
    "ADJUDICATIONS_DIRECTORY",
    "ADJUDICATION_SCHEMA",
    "DELIVERY_RECEIPT_NAME",
    "DELIVERY_SCHEMA",
    "EVALUATION_ACCEPTED_REASON",
    "PACKET_HTML_NAME",
    "PACKET_RECEIPT_NAME",
    "PACKET_SCHEMA",
    "PM_SAMPLE_NAME",
    "PM_SAMPLE_SCHEMA",
    "REPORTS_DIRECTORY",
    "REPORT_RECEIPT_NAME",
    "SCORE_IMPORT_SCHEMA",
    "AdjudicationRecord",
    "ThinkingPair",
    "ThinkingSummary",
    "disagree",
    "emitted_images",
    "import_scores",
    "load_adjudication",
    "load_pm_sample",
    "load_rubric",
    "record_delivery",
    "render_html",
    "render_report",
    "score_import_path",
    "select_pm_sample",
    "thinking_summary",
]
