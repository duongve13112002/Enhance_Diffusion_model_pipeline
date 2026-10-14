"""Profile of the SAM 3 count dump and the offline recount (R3-SAM-COUNT-SWEEP, decision 330).

One validated YAML file configures both tools. Every field is required (a missing field is
refused, never defaulted) and unknown fields are refused. The runtime profile it points to
supplies the SAM 3 artifact identity (snapshot, revision, attention backend, mask threshold,
``count_verification.sam.max_count``); the dtype, devices, floor threshold and the sweep
grid are this profile's own.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    model_validator,
)

from image_correction.config import UniqueKeySafeLoader
from image_correction.paths import ProjectPathError, ProjectPaths

PROFILE_SCHEMA: Final = "sam-count-sweep-profile/1"
# Parser bound for the profile file itself (a protocol limit, not a deployment choice).
MAX_PROFILE_BYTES: Final = 262_144

VariantKind = Literal["route", "singular", "plural", "oracle"]
OverlapMetric = Literal["iou", "containment"]
SelectionMetric = Literal["false_attestations", "attested_positives", "exact", "unverifiable"]

_TOKEN: Final = re.compile(r"[a-z]+(?:-[a-z]+)*\Z")
_NAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_POLICY_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")

DUMP_DIRECTORIES: Final = frozenset({"runs"})
INPUT_DIRECTORIES: Final = frozenset({"configs", "data", "runs"})
RUNTIME_PROFILE_DIRECTORIES: Final = frozenset({"configs"})


class SweepProfileError(ValueError):
    """The profile is missing, unreadable, invalid or points outside the project."""


class _Model(BaseModel):
    # Not model-strict: YAML lists become tuples; every scalar is strict per field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


ProjectRelativePath = Annotated[StrictStr, Field(min_length=1, max_length=512)]
Threshold = Annotated[StrictFloat, Field(ge=0.0, lt=1.0, allow_inf_nan=False)]


def _syntactic_path(value: str) -> str:
    text = value.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or ".." in text.split("/"):
        raise ValueError("a profile path is project-relative without traversal")
    return value


class InputSettings(_Model):
    runtime_profile: ProjectRelativePath
    count_set: ProjectRelativePath
    source_report: ProjectRelativePath

    @model_validator(mode="after")
    def validate_paths(self) -> Self:
        for value in (self.runtime_profile, self.count_set, self.source_report):
            _syntactic_path(value)
        return self


class VariantSettings(_Model):
    """The phrase variants the dump asks besides the concept phrase the route produced."""

    singular: StrictBool
    plural: StrictBool
    # Singular -> plural of the nouns the regular rules get wrong (last token of a phrase).
    irregular_plurals: dict[StrictStr, StrictStr]
    # Entity text -> hand-labelled English noun ("oracle" variant); empty means none is asked.
    oracle_nouns: dict[StrictStr, StrictStr]

    @model_validator(mode="after")
    def validate_tables(self) -> Self:
        for singular, plural in self.irregular_plurals.items():
            if not _TOKEN.fullmatch(singular) or not _TOKEN.fullmatch(plural):
                raise ValueError("irregular plurals are lowercase ASCII tokens")
        plurals = list(self.irregular_plurals.values())
        if len(plurals) != len(set(plurals)):
            raise ValueError("irregular plurals must be one-to-one")
        for entity, noun in self.oracle_nouns.items():
            if not entity.strip() or not noun.strip():
                raise ValueError("oracle nouns need a non-blank entity text and noun")
        return self


class DumpSettings(_Model):
    output: ProjectRelativePath
    dtype: Literal["bfloat16", "float16", "float32"]
    device: Literal["cpu", "cuda"]
    gpu_ids: tuple[StrictInt, ...]
    # The dump keeps every candidate scoring above this; the sweep thresholds start here.
    floor_threshold: Threshold
    # The route builds ``SamQuery`` with ``max_count + 1`` candidates (wire limit 128), so a
    # dump past 128 could never be read by the route: a protocol-bound ceiling by implication.
    max_candidates: StrictInt = Field(ge=1, le=128)
    max_queries_per_forward: StrictInt = Field(ge=1)
    queue_depth: StrictInt = Field(ge=1)
    # How often a blocked queue put re-checks stop, halt and worker liveness (seconds).
    queue_poll_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_attempts: StrictInt = Field(ge=1)
    run_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    variants: VariantSettings

    @model_validator(mode="after")
    def validate_topology(self) -> Self:
        _syntactic_path(self.output)
        if not self.output.endswith(".jsonl"):
            raise ValueError("the dump output is a .jsonl file")
        if self.device == "cpu":
            if self.dtype != "float32" or self.gpu_ids:
                raise ValueError("a cpu dump uses float32 and no gpu_ids")
        elif (
            not self.gpu_ids
            or len(set(self.gpu_ids)) != len(self.gpu_ids)
            or any(item < 0 for item in self.gpu_ids)
        ):
            raise ValueError("a cuda dump names distinct non-negative gpu_ids")
        return self


class DedupeSetting(_Model):
    metric: OverlapMetric
    # Candidates overlapping a higher-scoring kept candidate by more than this are dropped.
    threshold: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)


class PhrasePolicy(_Model):
    """Which phrase variants are counted; with several, their counts must all agree."""

    name: StrictStr
    kinds: tuple[VariantKind, ...] = Field(min_length=1)
    # false: reported as an upper-bound reference, never selected nor chosen in a fold
    # (hand-labelled nouns cannot be deployed).
    selectable: StrictBool

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        if not _POLICY_NAME.fullmatch(self.name):
            raise ValueError("a policy name is lowercase letters, digits and underscores")
        if len(set(self.kinds)) != len(self.kinds):
            raise ValueError("a policy lists each variant kind once")
        return self


class Baseline(_Model):
    policy: StrictStr
    threshold: Threshold


class SelectionCriterion(_Model):
    metric: SelectionMetric
    direction: Literal["min", "max"]


class SweepSettings(_Model):
    dump: ProjectRelativePath
    output_directory: ProjectRelativePath
    output_name: StrictStr
    allow_partial_dump: StrictBool
    max_dump_bytes: StrictInt = Field(ge=1)
    thresholds: tuple[Threshold, ...] = Field(min_length=1)
    # Each band: counts at all its thresholds must agree, else the reading is withheld.
    stability_bands: tuple[tuple[Threshold, ...], ...]
    dedupe: tuple[DedupeSetting, ...]
    phrase_policies: tuple[PhrasePolicy, ...] = Field(min_length=1)
    baseline: Baseline
    # Regex with a named group ``group`` over a case id: the leave-one-out entity.
    loeo_group_pattern: StrictStr
    # Pre-registered selection rule: ordered criteria, ties broken by grid order.
    selection: tuple[SelectionCriterion, ...] = Field(min_length=1)
    # The qualification gate's false-attestation limit, for the ``meets_gate`` column.
    max_false_attestations: StrictInt = Field(ge=0)
    markdown_top_configs: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def validate_sweep(self) -> Self:
        _syntactic_path(self.dump)
        _syntactic_path(self.output_directory)
        if not _NAME.fullmatch(self.output_name):
            raise ValueError("output_name is a plain file stem")
        if list(self.thresholds) != sorted(set(self.thresholds)):
            raise ValueError("thresholds are distinct and ascending")
        for band in self.stability_bands:
            if len(band) < 2 or list(band) != sorted(set(band)):
                raise ValueError("a stability band has two or more distinct ascending thresholds")
        names = [policy.name for policy in self.phrase_policies]
        if len(names) != len(set(names)):
            raise ValueError("phrase policy names are unique")
        if self.baseline.policy not in names:
            raise ValueError("the baseline names a configured phrase policy")
        if not any(item.selectable for item in self.phrase_policies):
            raise ValueError("at least one phrase policy is selectable")
        if self.baseline.threshold not in self.thresholds:
            raise ValueError("the baseline threshold is one of the thresholds")
        metrics = [item.metric for item in self.selection]
        if len(metrics) != len(set(metrics)):
            raise ValueError("selection criteria use each metric once")
        try:
            pattern = re.compile(self.loeo_group_pattern)
        except re.error as error:
            raise ValueError("loeo_group_pattern is not a regular expression") from error
        if "group" not in pattern.groupindex:
            raise ValueError("loeo_group_pattern needs a named group 'group'")
        return self


class SweepProfile(_Model):
    schema_id: Literal["sam-count-sweep-profile/1"] = Field(alias="schema")
    inputs: InputSettings
    dump: DumpSettings
    sweep: SweepSettings

    @model_validator(mode="after")
    def validate_cross(self) -> Self:
        floor = self.dump.floor_threshold
        grid = [*self.sweep.thresholds, *(t for band in self.sweep.stability_bands for t in band)]
        if any(item < floor for item in grid):
            raise ValueError("every sweep threshold is at or above dump.floor_threshold")
        enabled = {"route"}
        if self.dump.variants.singular:
            enabled.add("singular")
        if self.dump.variants.plural:
            enabled.add("plural")
        if self.dump.variants.oracle_nouns:
            enabled.add("oracle")
        for policy in self.sweep.phrase_policies:
            missing = set(policy.kinds) - enabled
            if missing:
                raise ValueError(
                    f"policy {policy.name} needs variants the dump does not ask: {sorted(missing)}"
                )
        return self


@dataclass(frozen=True, slots=True)
class LoadedProfile:
    profile: SweepProfile
    sha256: str


def profile_sha256(profile: SweepProfile) -> str:
    return hashlib.sha256(
        json.dumps(
            profile.model_dump(mode="json", by_alias=True),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def load_sweep_profile(paths: ProjectPaths, candidate: str | Path) -> LoadedProfile:
    """Read and validate the profile under ``configs/``; every refusal names its cause."""

    try:
        resolved = paths.resolve(candidate, approved_directories={"configs"}, require_exists=True)
        with resolved.open("rb") as handle:
            encoded = handle.read(MAX_PROFILE_BYTES + 1)
        if len(encoded) > MAX_PROFILE_BYTES:
            raise SweepProfileError("the sweep profile exceeds its size bound")
        raw: Any = yaml.load(encoded.decode("utf-8"), Loader=UniqueKeySafeLoader)
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise SweepProfileError(
            f"the sweep profile {str(candidate)!r} could not be loaded: {error}"
        ) from error
    try:
        profile = SweepProfile.model_validate(raw)
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "document"
        raise SweepProfileError(
            f"the sweep profile {str(candidate)!r} is invalid ({error.error_count()} error(s)); "
            f"first at {where}: {first['msg']}"
        ) from None
    return LoadedProfile(profile=profile, sha256=profile_sha256(profile))


def refusal_text(error: BaseException, subject: str) -> str:
    """A refusal naming ``subject`` (the file being loaded) and every cause in the chain.

    Validation causes list their field paths and messages, never the offending input value.
    """

    parts = [f"{subject}: {error}"]
    cause = error.__cause__ or error.__context__
    for _ in range(4):
        if cause is None:
            break
        if isinstance(cause, ValidationError):
            found = cause.errors(include_input=False, include_url=False, include_context=False)
            for item in found[:10]:
                where = ".".join(str(part) for part in item["loc"]) or "document"
                parts.append(f"field {where}: {item['msg']}")
            if len(found) > 10:
                parts.append(f"... {len(found) - 10} more field error(s)")
        else:
            parts.append(f"{type(cause).__name__}: {cause}")
        cause = cause.__cause__ or cause.__context__
    return "; ".join(parts)


def resolve_inside(
    paths: ProjectPaths, candidate: str, approved: frozenset[str], *, require_exists: bool = False
) -> Path:
    """Resolve ``candidate`` inside the project (links and junctions followed) or refuse."""

    try:
        return paths.resolve(
            candidate, approved_directories=approved, require_exists=require_exists
        )
    except ProjectPathError as error:
        raise SweepProfileError(f"path {candidate!r} is refused: {error}") from error
