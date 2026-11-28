"""Generate, review and register the count-verifier set and the edit sources (R-073, R-253, R-252).

Tooling for GPU-round step 5a(a) (decisions 308a, 309, 280; R3-COUNT-SET-GEN). One plan file
(``count-verifier-generation-plan/1``) names every FLUX.2 image: 60 count images in one cycle per
entity type (each image is the CANDIDATE of exactly one case and the SOURCE of the next case of its
cycle) and the edit sources that no count image can serve. Modes (exclusive; default: generate):

``--dry-run``
    Validate the plan (layout, seeds, claims against the production readers) and list the work.
``generate``
    Generate the pending images through the configured FLUX.2 generator (the dev profile's
    ``generation_pipeline`` client, one image per call) in chunks, cooling the GPU between chunks,
    resumable by SHA-256. Requires ``--config`` and ``--confirm-live``.
``--review``
    Write ``review.csv`` (counts EMPTY) and ``review.html`` so the user confirms every count.
``--build-set``
    Read the filled CSV and write the ``count-verifier-set/1`` file (``/2`` when the CSV lists
    accepted alternative counts, decision 325); true counts come only from it.
``--resolve-edit``
    Copy confirmed count images to the edit sources they serve and report what needs a fallback.

Exit codes: 0 done; 1 finished with unfinished, failed or unresolved items (resumable); 2 refused
(a JSON line on stderr names the reason); 3 unexpected error. Nothing here reads ``.secrets/``, uses
the network beyond the configured loopback generator, or fills in a count.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import html
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from string import Template
from typing import Annotated, Any, Final, Literal, Self

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.count_qualification import (
    SET_SCHEMA_LABELLED,
    ClaimLabel,
    CountQualificationError,
    CountVerifierSet,
    load_set,
    registered_label,
    set_digest,
    tag_languages,
)
from image_correction.gpu_preflight import RunBinding, add_preflight_argument, enforce_preflight
from image_correction.image_generation import GenerationError
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.process_origin import child_origin_environment
from image_correction.wait_limits import bounded_wait

# Protocol-bound schema names written and read by this script.
PLAN_SCHEMA: Final = "count-verifier-generation-plan/1"
GENERATION_MANIFEST_SCHEMA: Final = "count-verifier-generation-manifest/1"
EDIT_MANIFEST_SCHEMA: Final = "r3-e2e-edit-sources-manifest/1"
# Protocol-bound project areas (brief): the set directory and the edit sources, both ignored by Git.
SET_AREA: Final = "runs/count-verifier"
EDIT_SOURCE_AREA: Final = "runs/r3-e2e-edit/sources"
APPROVED_AREAS: Final = frozenset({"runs"})
# Protocol-bound parser limits: a plan, a manifest and a CSV are small bounded records.
MAX_PLAN_BYTES: Final = 4 * 1024 * 1024
MAX_MANIFEST_BYTES: Final = 4 * 1024 * 1024
MAX_CSV_BYTES: Final = 4 * 1024 * 1024
# Protocol-bound wire columns. The first seven are the user-facing contract (decision 309); the
# last three bind each count to the bytes the user saw and list an image the user cannot count.
COUNT_COLUMNS: Final = (
    "case_id",
    "language",
    "entity",
    "source_image",
    "candidate_image",
    "source_count",
    "candidate_count",
    "source_sha256",
    "candidate_sha256",
    "unusable_images",
)
# Protocol-bound optional trailing columns (decision 325): counts the user also accepts for an
# ambiguous image, ';'-separated, ascending, without the registered count; blank for none.
ALTERNATIVE_COLUMNS: Final = ("source_alternatives", "candidate_alternatives")
EDIT_COLUMNS: Final = (
    "case_id",
    "source_image",
    "source_sha256",
    "stated_start_count",
    "confirmed",
)
# Protocol-bound: unsigned decimal counts and positive WIDTHxHEIGHT wire syntax.
_COUNT_TEXT: Final = re.compile(r"[0-9]+")
_SIZE_TEXT: Final = re.compile(r"([1-9][0-9]*)x([1-9][0-9]*)")
# Safety-bound: a transport error that may succeed again; every other generator refusal is final.
_RETRYABLE_STATUSES: Final = frozenset({429, 500, 502, 503, 504})

Identifier = Annotated[StrictStr, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
Tag = Identifier
Kind = Literal["total", "relative"]
Text = Annotated[StrictStr, Field(min_length=1)]


class PlanError(Exception):
    """A plan, CSV, manifest or run precondition failed; the message names it."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class GeneratorResources(_Model):
    """Required operator limits, separate from the preregistered case plan."""

    max_image_bytes: Annotated[StrictInt, Field(gt=0)]
    max_seed: Annotated[StrictInt, Field(ge=0)]
    max_validation_errors: Annotated[StrictInt, Field(gt=0)]


class Defaults(_Model):
    """Every operational value of a run; the plan sets each one.

    The CLI overrides ``size``, ``chunk_size``, ``image_timeout_seconds``, ``image_retries``,
    ``cool_below_celsius``, ``cool_max_wait_seconds``, ``cool_poll_seconds``, ``gpu_index`` and
    ``listener_start_timeout_seconds``; ``listener_poll_seconds``, ``listener_stop_seconds``,
    ``reseed_stride``, ``max_regenerations`` and ``min_candidate_images`` are plan-only.
    """

    # Run values are plan choices without a source ceiling (decision 315). The last hop that
    # hands a wait to the operating system caps it (``bounded_wait``); a seed stays inside the
    # listener's range because the plan check below refuses a stride that would leave it.
    size: StrictStr
    chunk_size: Annotated[StrictInt, Field(ge=1)]
    image_timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    image_retries: Annotated[StrictInt, Field(ge=0)]
    # Null explicitly disables cooling; the selected threshold is never clamped.
    cool_below_celsius: StrictInt | None
    cool_max_wait_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    cool_poll_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    gpu_index: Annotated[StrictInt, Field(ge=0)]
    listener_start_timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    listener_poll_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    listener_stop_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    reseed_stride: Annotated[StrictInt, Field(ge=1)]
    max_regenerations: Annotated[StrictInt, Field(ge=0)]
    min_candidate_images: Annotated[StrictInt, Field(ge=1)]

    @field_validator("size")
    @classmethod
    def require_size(cls, value: str) -> str:
        if _SIZE_TEXT.fullmatch(value) is None:
            raise ValueError("size must be WIDTHxHEIGHT")
        return value


class ClaimForm(_Model):
    """Artifact-authored claim templates; no spelling or grammar is inferred."""

    total: StrictStr | None
    add: StrictStr
    remove: StrictStr

    @model_validator(mode="after")
    def require_placeholders(self) -> Self:
        for name in ("total", "add", "remove"):
            text = getattr(self, name)
            if text is None:
                continue
            if text.count("{n}") != 1 or text.count("{noun}") != 1 or text != text.strip():
                raise ValueError(f"form {name} needs exactly one {{n}} and one {{noun}}")
        return self


Noun = Annotated[StrictStr, Field(min_length=1, pattern=r"^[^{}\s](?:[^{}]*[^{}\s])?$")]


class ClaimNumeral(_Model):
    """One artifact/model-authored numeric span, bound to this claim's structured value.

    This record is evidence supplied with one case, never a language spelling dictionary.
    Its semantic correctness needs the labelled-set review; source validates only structure.
    """

    value: Annotated[StrictInt, Field(ge=1)]
    quote: Annotated[StrictStr, Field(min_length=1)]

    @field_validator("quote")
    @classmethod
    def require_exact_quote(cls, value: str) -> str:
        if value != value.strip() or "{" in value or "}" in value:
            raise ValueError("claim numeral quote must be exact, trimmed and without braces")
        return value


class CaseSpec(_Model):
    """The claims of the case whose CANDIDATE is one image (the SOURCE is the previous image)."""

    language: StrictStr
    entity: Noun
    # Decision 637: the plan author's declared quote of the thing every claim counts. Required;
    # never derived from ``entity`` or from the ``{noun}`` slot (each claim must quote it once).
    noun_quote: Noun
    numerals: Literal["digits", "words"]
    claim_numerals: tuple[ClaimNumeral, ...] | None = None
    claim_kinds: Annotated[tuple[Kind, ...], Field(min_length=1, max_length=2)]
    claims: Annotated[tuple[StrictStr, ...], Field(min_length=1)]

    @field_validator("language")
    @classmethod
    def require_language(cls, value: str) -> str:
        if not tag_languages((value,)):
            raise ValueError(f"language {value!r} is not a well-formed language tag")
        return value

    @field_validator("claim_kinds")
    @classmethod
    def require_unique_kinds(cls, value: tuple[Kind, ...]) -> tuple[Kind, ...]:
        if len(set(value)) != len(value):
            raise ValueError("claim kinds must be unique")
        return value


class CycleImage(_Model):
    image_id: Identifier
    planned_count: Annotated[StrictInt, Field(ge=0)]
    seed: Annotated[StrictInt, Field(ge=0)]
    tag: Tag
    prompt: Text
    case: CaseSpec


class Cycle(_Model):
    cycle_id: Identifier
    entity_kind: Annotated[StrictStr, Field(min_length=1)]
    images: Annotated[tuple[CycleImage, ...], Field(min_length=2)]


class Reuse(_Model):
    entity_kind: Annotated[StrictStr, Field(min_length=1)]
    tag: Tag


class EditSource(_Model):
    case_id: Identifier
    language: StrictStr
    scene: Text
    edit_prompt: Text
    start_count: Annotated[StrictInt, Field(ge=0)] | None
    prompt: Text
    seed: Annotated[StrictInt, Field(ge=0)]
    reuse: Reuse | None

    @model_validator(mode="after")
    def require_count_for_reuse(self) -> Self:
        if self.reuse is not None and self.start_count is None:
            raise ValueError(
                f"edit source {self.case_id} reuses a count image without a start count"
            )
        return self


class Plan(_Model):
    schema_version: Literal["count-verifier-generation-plan/1"]
    set_id: Identifier
    defaults: Defaults
    resources: GeneratorResources
    claim_forms: Mapping[StrictStr, ClaimForm]
    cycles: Annotated[tuple[Cycle, ...], Field(min_length=1)]
    edit_sources: tuple[EditSource, ...]

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        images = [image for cycle in self.cycles for image in cycle.images]
        ids = [image.image_id for image in images] + [edit.case_id for edit in self.edit_sources]
        if len(ids) != len(set(ids)):
            raise ValueError("image ids and edit case ids must be unique over the whole plan")
        if len({cycle.cycle_id for cycle in self.cycles}) != len(self.cycles):
            raise ValueError("cycle ids must be unique")
        if len(images) < self.defaults.min_candidate_images:
            raise ValueError(
                f"the plan has {len(images)} count images, below min_candidate_images "
                f"{self.defaults.min_candidate_images} (decision 309: each image is one case)"
            )
        seeds = [image.seed for image in images] + [edit.seed for edit in self.edit_sources]
        if len(seeds) != len(set(seeds)):
            raise ValueError("every image needs its own seed")
        stride = self.defaults.reseed_stride
        spread = max(seeds) - min(seeds)
        if (
            stride <= spread
            or max(seeds) + self.defaults.max_regenerations * stride > self.resources.max_seed
        ):
            raise ValueError(
                "reseed_stride must exceed the seed spread and keep every re-seed within the "
                "seed range"
            )
        for cycle in self.cycles:
            counts = [image.planned_count for image in cycle.images]
            if any(counts[index] == counts[index - 1] for index in range(len(counts))):
                raise ValueError(
                    f"cycle {cycle.cycle_id}: consecutive counts (wrapping) must differ so a "
                    "relative claim has a real source count and true count"
                )
        for case in plan_cases(self):
            _validate_case(case, self.claim_forms)
        self._validate_edit_reuse()
        return self

    def _validate_edit_reuse(self) -> None:
        kinds = {cycle.entity_kind for cycle in self.cycles}
        by_kind = {cycle.entity_kind: cycle for cycle in self.cycles}
        taken: set[str] = set()
        for edit in self.edit_sources:
            if edit.reuse is None:
                continue
            if edit.reuse.entity_kind not in kinds:
                raise ValueError(f"edit source {edit.case_id} reuses an unknown entity kind")
            match = next(
                (
                    image.image_id
                    for image in by_kind[edit.reuse.entity_kind].images
                    if image.tag == edit.reuse.tag
                    and image.planned_count == edit.start_count
                    and image.image_id not in taken
                ),
                None,
            )
            if match is None:
                raise ValueError(
                    f"edit source {edit.case_id}: no planned count image serves its reuse"
                )
            taken.add(match)


@dataclass(frozen=True, slots=True)
class CasePlan:
    """One case: the CANDIDATE image, its SOURCE (the previous image of the cycle) and claims."""

    case_id: str
    cycle_id: str
    entity_kind: str
    spec: CaseSpec
    source: CycleImage
    candidate: CycleImage


def plan_cases(plan: Plan) -> tuple[CasePlan, ...]:
    """Case k of a cycle: image k is the CANDIDATE and image k-1 (wrapping) the SOURCE."""

    return tuple(
        CasePlan(
            case_id=image.image_id,
            cycle_id=cycle.cycle_id,
            entity_kind=cycle.entity_kind,
            spec=image.case,
            source=cycle.images[index - 1],
            candidate=image,
        )
        for cycle in plan.cycles
        for index, image in enumerate(cycle.images)
    )


@dataclass(frozen=True, slots=True)
class LadderClaim:
    text: str
    kind: Kind
    expected_total: int


def claim_ladder(
    spec: CaseSpec, forms: Mapping[str, ClaimForm], source_count: int, candidate_count: int
) -> tuple[LadderClaim, ...]:
    """The claims for positive totals N-1, N and N+1 of each kind the case uses.

    A total claim names T; a relative claim names the change from the SOURCE count M to T, so it
    never names T = M and needs M >= 1 (the set model's probe rule, ``count_qualification``).
    """

    form = forms[spec.language]
    totals = [
        value for value in (candidate_count - 1, candidate_count, candidate_count + 1) if value >= 1
    ]
    claims: list[LadderClaim] = []
    if spec.numerals == "words" and spec.claim_numerals is None:
        raise ValueError("a words case requires explicit claim_numerals records")
    if spec.numerals == "digits" and spec.claim_numerals is not None:
        raise ValueError("a digits case takes no claim_numerals records")
    authored = iter(spec.claim_numerals or ())

    def render(template: str, value: int) -> str:
        # The claim quotes the case entity as registered (``registered_label``): no singular
        # form is derived, since no grammar reads a claim any more (decisions 576, 577).
        numeral_text = str(value)
        if spec.numerals == "words":
            record = next(authored, None)
            if record is None or record.value != value:
                raise ValueError("claim_numerals must bind each claim's structured value in order")
            numeral_text = record.quote
        return template.replace("{n}", numeral_text).replace("{noun}", spec.entity)

    if "total" in spec.claim_kinds and form.total is not None:
        claims.extend(LadderClaim(render(form.total, value), "total", value) for value in totals)
    if "relative" in spec.claim_kinds and source_count >= 1:
        for value in totals:
            if value == source_count:
                continue
            template = form.add if value > source_count else form.remove
            claims.append(
                LadderClaim(render(template, abs(value - source_count)), "relative", value)
            )
    if next(authored, None) is not None:
        raise ValueError("claim_numerals has unused records")
    return tuple(claims)


def _validate_case(case: CasePlan, forms: Mapping[str, ClaimForm]) -> None:
    spec = case.spec
    if spec.language not in forms:
        raise ValueError(f"case {case.case_id}: no claim forms for language {spec.language}")
    if "total" in spec.claim_kinds and forms[spec.language].total is None:
        raise ValueError(f"case {case.case_id}: {spec.language} has no total claim form")
    planned = tuple(
        item.text
        for item in claim_ladder(
            spec, forms, case.source.planned_count, case.candidate.planned_count
        )
    )
    if not planned or planned != spec.claims:
        raise ValueError(
            f"case {case.case_id}: claims differ from the forms applied to the planned counts "
            f"(expected {list(planned)})"
        )


def check_claims_readable(plan: Plan) -> None:
    """Every planned claim is a valid registered label of its case (structure, no grammar).

    The ladder states each claim's kind and total; ``registered_label`` checks that the claim
    quotes the case's entity and that a change names a SOURCE of at least one (decisions 576, 577).
    """

    problems: list[str] = []
    for case in plan_cases(plan):
        ladder = claim_ladder(
            case.spec, plan.claim_forms, case.source.planned_count, case.candidate.planned_count
        )
        for item in ladder:
            try:
                label = ClaimLabel(
                    text=item.text,
                    kind=item.kind,
                    expected_total=item.expected_total,
                    noun_quote=case.spec.noun_quote,
                )
            except ValueError as error:
                problems.append(f"{case.case_id}: {error}")
                continue
            try:
                registered_label(label, case.spec.entity, case.source.planned_count)
            except ValueError as error:
                problems.append(f"{case.case_id}: {error}")
    if problems:
        raise PlanError("claims not registrable as labels: " + "; ".join(problems[:8]))


def _bounded_read(path: Path, limit: int, label: str) -> bytes:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as error:
        raise PlanError(f"{label} could not be read: {error.__class__.__name__}") from error
    if len(data) > limit:
        raise PlanError(f"{label} exceeds the {limit}-byte bound")
    return data


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PlanError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise PlanError(f"non-finite JSON number {name}")


def read_json(path: Path, limit: int, label: str) -> Any:
    text = _bounded_read(path, limit, label).decode("utf-8", errors="strict")
    try:
        return json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
    except json.JSONDecodeError as error:
        raise PlanError(f"{label} is not valid JSON: {error.msg}") from error


def load_resources(paths: ProjectPaths, candidate: str | Path) -> GeneratorResources:
    """Load the required, contained script resource profile without a source fallback."""
    try:
        path = paths.resolve(
            candidate,
            approved_directories={"scripts", "configs", "runs", "tests"},
            require_exists=True,
        )
        return GeneratorResources.model_validate(
            read_json(path, MAX_PLAN_BYTES, "resource profile")
        )
    except (ProjectPathError, ValidationError) as error:
        raise PlanError("generator_resources_refused") from error


def load_plan(paths: ProjectPaths, candidate: str | Path, *, resources: GeneratorResources) -> Plan:
    """Read and validate the plan file (a project path under ``configs/`` or ``runs/``)."""

    if not isinstance(resources, GeneratorResources):
        raise PlanError("generator_resources_required")
    try:
        path = paths.resolve(
            candidate, approved_directories={"configs", "runs", "tests"}, require_exists=True
        )
    except ProjectPathError as error:
        raise PlanError(f"plan path is refused: {error}") from error
    try:
        document = read_json(path, MAX_PLAN_BYTES, "plan")
        if not isinstance(document, dict) or (
            "resources" in document and document["resources"] != resources.model_dump()
        ):
            raise PlanError("generator_resources_mismatch")
        return Plan.model_validate({**document, "resources": resources})
    except ValidationError as error:
        raise PlanError(
            "plan is invalid: " + _validation_text(error, resources.max_validation_errors)
        ) from None


def _validation_text(error: ValidationError, max_errors: int) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
        for item in error.errors()[:max_errors]
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


@dataclass(frozen=True, slots=True)
class Layout:
    """Where one plan's files live (project-relative POSIX paths)."""

    set_dir: str
    images_dir: str
    manifest: str
    review_csv: str
    review_html: str
    set_file: str
    edit_dir: str
    edit_manifest: str

    def image(self, image_id: str) -> str:
        return f"{self.images_dir}/{image_id}.png"

    def edit_image(self, case_id: str) -> str:
        return f"{self.edit_dir}/{case_id}.png"


def layout_of(plan: Plan) -> Layout:
    root = f"{SET_AREA}/{plan.set_id}"
    return Layout(
        set_dir=root,
        images_dir=f"{root}/images",
        manifest=f"{root}/generation-manifest.json",
        review_csv=f"{root}/review.csv",
        review_html=f"{root}/review.html",
        set_file=f"{root}/set.json",
        edit_dir=EDIT_SOURCE_AREA,
        edit_manifest=f"{EDIT_SOURCE_AREA}/sources-manifest.json",
    )


def project_path(paths: ProjectPaths, relative: str, *, exists: bool = False) -> Path:
    try:
        return paths.resolve(relative, approved_directories=APPROVED_AREAS, require_exists=exists)
    except ProjectPathError as error:
        raise PlanError(f"project path {relative} is refused: {error}") from error


def write_new_atomic(path: Path, data: bytes, *, replace: bool) -> None:
    """Write ``data`` beside ``path`` and move it into place; create-only unless ``replace``."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if not replace and path.exists():
        raise PlanError(f"{path.name} already exists; it is never overwritten here")
    partial = path.with_name(f".{path.name}.partial")
    try:
        partial.write_bytes(data)
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def read_manifest(path: Path, schema: str, set_id: str | None) -> dict[str, dict[str, Any]]:
    """The images recorded by a manifest; a missing file is an empty record."""

    if not path.exists():
        return {}
    document = read_json(path, MAX_MANIFEST_BYTES, "manifest")
    if not isinstance(document, dict) or document.get("schema") != schema:
        raise PlanError(f"manifest {path.name} has an unknown schema")
    if set_id is not None and document.get("set_id") != set_id:
        raise PlanError(f"manifest {path.name} belongs to set {document.get('set_id')!r}")
    images = document.get("images")
    if not isinstance(images, dict) or not all(isinstance(item, dict) for item in images.values()):
        raise PlanError(f"manifest {path.name} has no image table")
    return images


def write_manifest(
    path: Path, schema: str, set_id: str | None, images: Mapping[str, Mapping[str, Any]]
) -> None:
    document: dict[str, Any] = {"schema": schema, "images": dict(sorted(images.items()))}
    if set_id is not None:
        document["set_id"] = set_id
    body = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    write_new_atomic(path, body.encode("utf-8"), replace=True)


@dataclass(frozen=True, slots=True)
class GeneratorBinding:
    """The generator a run used: the registry id plus the profile's model identity block."""

    generator_id: str
    identity: Mapping[str, str]

    def record(self) -> dict[str, Any]:
        return {"generator_id": self.generator_id, "generator_identity": dict(self.identity)}


@dataclass(frozen=True, slots=True)
class ImageJob:
    """One image to generate: a count image (``kind`` count) or an edit source (``edit``)."""

    key: str
    kind: Literal["count", "edit"]
    prompt: str
    base_seed: int
    relative_path: str
    state: Literal["done", "pending", "conflict"] = "pending"
    attempt: int = 0


def jobs_of(plan: Plan, layout: Layout, *, include_edit: Iterable[str] = ()) -> list[ImageJob]:
    """Every image the plan owns: count images, then edit sources without a count counterpart."""

    wanted = set(include_edit)
    jobs = [
        ImageJob(image.image_id, "count", image.prompt, image.seed, layout.image(image.image_id))
        for cycle in plan.cycles
        for image in cycle.images
    ]
    jobs.extend(
        ImageJob(edit.case_id, "edit", edit.prompt, edit.seed, layout.edit_image(edit.case_id))
        for edit in plan.edit_sources
        if edit.reuse is None or edit.case_id in wanted
    )
    return jobs


def classify_jobs(
    plan: Plan,
    layout: Layout,
    paths: ProjectPaths,
    jobs: Sequence[ImageJob],
    *,
    size: str,
    regenerate: frozenset[str] = frozenset(),
    generator: GeneratorBinding | None = None,
) -> list[ImageJob]:
    """Mark each job done, pending or conflict from the files and the two manifests.

    ``done`` needs the file's SHA-256, prompt, size and seed (base seed plus attempt times the
    stride) to equal the manifest record, and, when the run knows its ``generator``, the recorded
    generator id and model identity too (a dry run without a profile cannot compare them); a file
    that differs (or has no record) is a conflict and is never overwritten unless the user names
    it in ``regenerate``.
    """

    records = {
        "count": read_manifest(
            project_path(paths, layout.manifest), GENERATION_MANIFEST_SCHEMA, plan.set_id
        ),
        "edit": read_manifest(
            project_path(paths, layout.edit_manifest), EDIT_MANIFEST_SCHEMA, None
        ),
    }
    stride = plan.defaults.reseed_stride
    result: list[ImageJob] = []
    for job in jobs:
        record = records[job.kind].get(job.key)
        attempt = int(record["attempt"]) if record and isinstance(record.get("attempt"), int) else 0
        path = project_path(paths, job.relative_path)
        if job.key in regenerate:
            if attempt + 1 > plan.defaults.max_regenerations:
                raise PlanError(f"{job.key} is already at max_regenerations")
            result.append(_replaced(job, "pending", attempt + 1 if path.exists() else attempt))
            continue
        if not path.exists():
            result.append(_replaced(job, "pending", attempt))
            continue
        matches = (
            record is not None
            and record.get("origin", "generated") == "generated"
            and record.get("sha256")
            == sha256_bytes(_bounded_read(path, plan.resources.max_image_bytes, job.key))
            and record.get("prompt_sha256") == sha256_text(job.prompt)
            and record.get("size") == size
            and record.get("seed") == job.base_seed + attempt * stride
            and (generator is None or _record_names(record, generator))
        )
        result.append(_replaced(job, "done" if matches else "conflict", attempt))
    return result


def _record_names(record: Mapping[str, Any], generator: GeneratorBinding) -> bool:
    bound = generator.record()
    return all(record.get(name) == value for name, value in bound.items())


def _replaced(
    job: ImageJob, state: Literal["done", "pending", "conflict"], attempt: int
) -> ImageJob:
    return ImageJob(job.key, job.kind, job.prompt, job.base_seed, job.relative_path, state, attempt)


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    data: bytes
    qualified: bool | None = None


Generate = Callable[[str, int, str], Awaitable[GeneratedImage]]


def validate_png(data: bytes, size: str) -> None:
    """The generator reply is a decodable PNG of the requested geometry, else ``PlanError``."""

    width, height = (int(part) for part in size.split("x"))
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            found = (image.format, image.size)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise PlanError(
            f"the generator reply is not a decodable image: {error.__class__.__name__}"
        ) from error
    if found != ("PNG", (width, height)):
        raise PlanError(
            f"the generator reply is {found[0]} {found[1]}, not PNG {width}x{height} "
            "(set the listener request output_format to png and the size to the plan size)"
        )


async def generate_one(
    job: ImageJob,
    seed: int,
    size: str,
    generate: Generate,
    *,
    timeout: float,
    retries: int,
) -> GeneratedImage:
    """One image with a per-call deadline and bounded retries of transport-type failures."""

    failure = "unknown"
    for _ in range(retries + 1):
        try:
            async with asyncio.timeout(bounded_wait(timeout)):
                reply = await generate(job.prompt, seed, size)
        except TimeoutError:
            failure = "timeout"
            continue
        except GenerationError as error:
            if error.status not in _RETRYABLE_STATUSES:
                raise PlanError(
                    f"{job.key}: the generator refused the request: {error.code}"
                ) from None
            failure = error.code
            continue
        validate_png(reply.data, size)
        return reply
    raise PlanError(f"{job.key}: no image after {retries + 1} attempt(s) (last failure: {failure})")


async def cool_down(
    read_temperature: Callable[[], int],
    sleep: Callable[[float], Awaitable[None]],
    *,
    below: int | None,
    max_wait: float,
    poll: float,
) -> float:
    """Wait until the GPU is below ``below`` degrees (the runbook ``Cool`` rule); returns seconds.

    Unlike the runbook, a GPU still hot after ``max_wait`` stops the run (resumable).
    """

    if below is None:
        return 0.0
    waited = 0.0
    while read_temperature() >= below:
        if waited >= max_wait:
            raise PlanError(f"the GPU stayed at or above {below} C for {max_wait:.0f} s")
        await sleep(poll)
        waited += poll
    return waited


def nvidia_temperature(gpu_index: int) -> Callable[[], int]:
    """Read one GPU's temperature with ``nvidia-smi`` (inspected, never modified)."""

    def read() -> int:
        try:
            done = subprocess.run(
                [
                    "nvidia-smi",
                    "-i",
                    str(gpu_index),
                    "--query-gpu=temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),  # decision 756; 0 off Windows
            )
            return int(done.stdout.strip().splitlines()[0])
        except (OSError, subprocess.SubprocessError, ValueError, IndexError) as error:
            raise PlanError(
                f"the GPU temperature could not be read ({error.__class__.__name__}); "
                "pass --cool-below-celsius off to disable the cool-down"
            ) from error

    return read


def check_limit(limit: int, jobs: int) -> int:
    """``--limit`` is a whole number of images, 1..jobs of this run (a slice never wraps)."""

    if not 1 <= limit <= jobs:
        raise PlanError(f"--limit must be from 1 to {jobs} (the images of this run), not {limit}")
    return limit


@dataclass(slots=True)
class RunResult:
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failure: str | None = None
    cooled_seconds: float = 0.0


async def run_generation(
    plan: Plan,
    layout: Layout,
    paths: ProjectPaths,
    jobs: Sequence[ImageJob],
    generate: Generate,
    *,
    size: str,
    chunk_size: int,
    timeout: float,
    retries: int,
    cool: Callable[[], Awaitable[float]],
    limit: int | None,
    generator: GeneratorBinding,
    log: Callable[[dict[str, Any]], None],
) -> RunResult:
    """Generate the pending jobs in chunks; stop at the first image that cannot be produced.

    An image is written before its manifest record, so a crash between the two leaves a file with
    no record; the next run reports it as a conflict and ``--regenerate`` replaces it. A pending
    record could not tell such a file from the previous image of a regeneration without adopting
    bytes nobody hashed, so none is written.
    """

    result = RunResult(skipped=[job.key for job in jobs if job.state == "done"])
    pending = [job for job in jobs if job.state == "pending"]
    if limit is not None:
        check_limit(limit, len(jobs))
        pending = pending[:limit]
    manifests = {
        "count": (
            project_path(paths, layout.manifest),
            GENERATION_MANIFEST_SCHEMA,
            plan.set_id,
        ),
        "edit": (project_path(paths, layout.edit_manifest), EDIT_MANIFEST_SCHEMA, None),
    }
    tables = {
        kind: read_manifest(path, schema, set_id)
        for kind, (path, schema, set_id) in manifests.items()
    }
    for path in {project_path(paths, job.relative_path).parent for job in pending}:
        if path.is_dir():
            for stale in path.glob(".*.partial"):
                stale.unlink()
    for start in range(0, len(pending), chunk_size):
        chunk = pending[start : start + chunk_size]
        try:
            result.cooled_seconds += await cool()
            for job in chunk:
                seed = job.base_seed + job.attempt * plan.defaults.reseed_stride
                reply = await generate_one(
                    job, seed, size, generate, timeout=timeout, retries=retries
                )
                target = project_path(paths, job.relative_path)
                write_new_atomic(target, reply.data, replace=True)
                tables[job.kind][job.key] = {
                    "file": job.relative_path,
                    "sha256": sha256_bytes(reply.data),
                    "seed": seed,
                    "attempt": job.attempt,
                    "prompt_sha256": sha256_text(job.prompt),
                    "size": size,
                    "origin": "generated",
                    "generator_qualified": reply.qualified,
                    **generator.record(),
                }
                path, schema, set_id = manifests[job.kind]
                write_manifest(path, schema, set_id, tables[job.kind])
                result.written.append(job.key)
                log(
                    {
                        "event": "image",
                        "id": job.key,
                        "seed": seed,
                        "sha256": sha256_bytes(reply.data),
                    }
                )
        except PlanError as error:
            result.failure = str(error)
            break
    return result


class ManagedListener:
    """The FLUX.2 listener this script started (``editor-serve``); stopped by its recorded PID."""

    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        stdout: Path,
        stderr: Path,
        health_url: str,
        start_timeout: float,
        poll: float,
        stop_timeout: float,
    ) -> None:
        self._argv = list(argv)
        self._cwd = cwd
        self._logs = (stdout, stderr)
        self._health_url = health_url
        self._start_timeout = start_timeout
        self._poll = poll
        # The wait handed to ``subprocess`` is capped at what the platform accepts.
        self._stop_timeout = bounded_wait(stop_timeout)
        self._process: subprocess.Popen[bytes] | None = None
        self._handles: list[Any] = []

    @property
    def pid(self) -> int | None:
        return None if self._process is None else self._process.pid

    def _healthy(self) -> bool:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(self._health_url, timeout=5) as reply:
                return bool(reply.status == 200)
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _port_in_use(self) -> bool:
        url = urllib.parse.urlsplit(self._health_url)
        try:
            with socket.create_connection((url.hostname or "", url.port or 80), timeout=2):
                return True
        except OSError:
            return False

    async def start(self) -> None:
        if self._port_in_use():
            raise PlanError(
                f"{self._health_url} already answers; stop that listener first "
                "(this run only uses a listener it started)"
            )
        for path in self._logs:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._handles = [path.open("wb") for path in self._logs]
        options: dict[str, Any] = {}
        if sys.platform == "win32":
            # decision 756: OR into the existing flag, the listener gets no console window
            options["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        else:
            options["start_new_session"] = True
        # The child runs this process's source tree and refuses another one (process_origin).
        self._process = subprocess.Popen(
            self._argv,
            cwd=self._cwd,
            env={**os.environ, **child_origin_environment()},
            stdin=subprocess.DEVNULL,
            stdout=self._handles[0],
            stderr=self._handles[1],
            **options,
        )
        waited = 0.0
        while waited <= self._start_timeout:
            if self._process.poll() is not None:
                code = self._process.returncode
                self.stop()
                raise PlanError(f"the listener exited with code {code} during startup")
            if await asyncio.to_thread(self._healthy):
                if self._process.poll() is not None:
                    code = self._process.returncode
                    self.stop()
                    raise PlanError(
                        f"the listener exited with code {code}; another process answers health"
                    )
                return
            await asyncio.sleep(self._poll)
            waited += self._poll
        self.stop()
        raise PlanError(f"the listener was not healthy within {self._start_timeout:.0f} s")

    def stop(self) -> None:
        """Stop the listener process tree started here; safe to call twice."""

        process, self._process = self._process, None
        try:
            if process is not None and process.poll() is None:
                if sys.platform == "win32":
                    try:
                        subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            capture_output=True,
                            timeout=self._stop_timeout,
                            check=False,
                            creationflags=subprocess.CREATE_NO_WINDOW,  # decision 756 (Windows)
                        )
                    except subprocess.TimeoutExpired:
                        process.kill()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=self._stop_timeout)
                except subprocess.TimeoutExpired:
                    if sys.platform != "win32":
                        os.killpg(process.pid, signal.SIGKILL)
                    process.kill()
                    process.wait(timeout=self._stop_timeout)
        finally:
            for handle in self._handles:
                handle.close()
            self._handles = []


def count_rows(plan: Plan, layout: Layout) -> list[dict[str, str]]:
    """The static columns of every case, in plan order (counts and hashes are added later)."""

    return [
        {
            "case_id": case.case_id,
            "language": case.spec.language,
            "entity": case.spec.entity,
            "source_image": layout.image(case.source.image_id),
            "candidate_image": layout.image(case.candidate.image_id),
        }
        for case in plan_cases(plan)
    ]


def finished_hashes(plan: Plan, layout: Layout, paths: ProjectPaths) -> dict[str, str]:
    """image id -> SHA-256 of every count image, each proven equal to its manifest record."""

    table = read_manifest(
        project_path(paths, layout.manifest), GENERATION_MANIFEST_SCHEMA, plan.set_id
    )
    found: dict[str, str] = {}
    missing: list[str] = []
    for cycle in plan.cycles:
        for image in cycle.images:
            path = project_path(paths, layout.image(image.image_id))
            record = table.get(image.image_id)
            if not path.is_file() or record is None:
                missing.append(image.image_id)
                continue
            digest = sha256_bytes(
                _bounded_read(path, plan.resources.max_image_bytes, image.image_id)
            )
            if record.get("sha256") != digest:
                raise PlanError(
                    f"{image.image_id} differs from its generation record; regenerate it"
                )
            found[image.image_id] = digest
    if missing:
        raise PlanError(
            f"{len(missing)} count image(s) are not generated yet: {', '.join(missing[:8])}"
        )
    return found


def parse_count(text: str, label: str) -> int:
    """A count the user typed: ASCII digits only (no sign, point, space, exponent or blank)."""

    if _COUNT_TEXT.fullmatch(text) is None:
        raise PlanError(f"{label}: not a whole number (unsigned ASCII digits required)")
    return int(text)


def parse_alternatives(text: str, label: str) -> tuple[int, ...]:
    """Accepted alternative counts (decision 325): blank, or ';'-separated whole numbers."""

    if not text.strip():
        return ()
    return tuple(parse_count(item.strip(), label) for item in text.split(";"))


def read_csv_rows(
    path: Path, columns: Sequence[str], label: str, optional: Sequence[str] = ()
) -> list[dict[str, str]]:
    """The rows of a CSV with exactly ``columns``, or ``columns`` then all of ``optional``
    (absent optional columns read as blank)."""

    text = _bounded_read(path, MAX_CSV_BYTES, label).decode("utf-8-sig", errors="strict")
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    names = None if reader.fieldnames is None else tuple(reader.fieldnames)
    if names not in {tuple(columns), (*columns, *optional)}:
        tail = f" (optionally followed by {', '.join(optional)})" if optional else ""
        raise PlanError(f"{label} needs exactly these columns in order: {', '.join(columns)}{tail}")
    rows: list[dict[str, str]] = []
    try:
        for row in reader:
            if None in row or None in row.values():
                raise PlanError(f"{label} line {reader.line_num} has the wrong number of fields")
            rows.append(
                {**dict.fromkeys(optional, ""), **{k: v for k, v in row.items() if k is not None}}
            )
    except csv.Error as error:
        raise PlanError(f"{label} is not valid CSV: {error}") from error
    return rows


def write_csv(rows: Sequence[Mapping[str, str]], columns: Sequence[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(columns), lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def carried_counts(path: Path | None) -> dict[str, int]:
    """Counts the user already gave, keyed by the SHA-256 of the image they counted."""

    if path is None:
        return {}
    carried: dict[str, int] = {}
    # Accepted alternative counts are not carried: a new review asks for them again.
    for row in read_csv_rows(path, COUNT_COLUMNS, "previous CSV", ALTERNATIVE_COLUMNS):
        for side in ("source", "candidate"):
            text = row[f"{side}_count"].strip()
            if text == "" or row[f"{side}_sha256"] == "":
                continue
            value = parse_count(text, f"previous CSV {row['case_id']} {side}")
            if carried.setdefault(row[f"{side}_sha256"], value) != value:
                raise PlanError("the previous CSV gives one image two different counts")
    return carried


def review_rows(
    plan: Plan, layout: Layout, hashes: Mapping[str, str], carried: Mapping[str, int]
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for row, case in zip(count_rows(plan, layout), plan_cases(plan), strict=True):
        source_sha, candidate_sha = hashes[case.source.image_id], hashes[case.candidate.image_id]
        rows.append(
            {
                **row,
                "source_count": str(carried[source_sha]) if source_sha in carried else "",
                "candidate_count": str(carried[candidate_sha]) if candidate_sha in carried else "",
                "source_sha256": source_sha,
                "candidate_sha256": candidate_sha,
                "unusable_images": "",
            }
        )
    return rows


def _relative_to(page_dir: str, target: str) -> str:
    return PurePosixPath(os.path.relpath(target, page_dir).replace("\\", "/")).as_posix()


# Protocol-bound: the static page skeleton (CSS and JavaScript, no network use) beside this script.
PAGE_TEMPLATE: Final = Path(__file__).with_name("count_review_page.template.html")


def _json_in_script(document: Any) -> str:
    # "</" cannot close the script element, and U+2028/U+2029 stay escaped for old parsers.
    return json.dumps(document, ensure_ascii=True).replace("</", "<\\/").replace("<!--", "<\\!--")


def _image_side(role: str, image: CycleImage, case: CasePlan, layout: Layout, sha: str) -> str:
    name = html.escape(image.image_id)
    src = html.escape(_relative_to(layout.set_dir, layout.image(image.image_id)), quote=True)
    entity = html.escape(case.spec.entity)
    return (
        f'<div class="side"><div class="muted">{role} <code>{name}</code></div>'
        f'<a href="{src}" target="_blank"><img src="{src}" alt="{role} {name}"></a>'
        f"<label>How many {entity} in the {role.lower()} image? "
        '<input type="number" min="0" step="1" '
        f'inputmode="numeric" data-sha="{sha}"></label>'
        f'<label><input type="checkbox" data-sha="{sha}"> unusable (regenerate)</label></div>'
    )


def _case_section(
    index: int, row: Mapping[str, str], case: CasePlan, layout: Layout, hashes: Mapping[str, str]
) -> str:
    sides = "".join(
        _image_side(role, image, case, layout, hashes[image.image_id])
        for role, image in (("SOURCE", case.source), ("CANDIDATE", case.candidate))
    )
    return (
        f'<section class="case"><h3>{index}. {html.escape(row["case_id"])} '
        f'<span class="muted">language {html.escape(row["language"])}</span></h3>'
        f'<div class="entity">{html.escape(case.spec.entity)} '
        f'<span class="muted">({html.escape(case.entity_kind)})</span></div>'
        f'<div class="pair">{sides}</div></section>'
    )


def _edit_section(card: Mapping[str, Any], layout: Layout) -> str:
    stated = "none (scene edit)" if card["stated"] is None else str(card["stated"])
    header = (
        f"<h3>{html.escape(card['case_id'])}</h3>"
        f'<div class="muted">Edit prompt: {html.escape(card["edit_prompt"])}</div>'
        f'<div class="muted">Scene: {html.escape(card["scene"])}</div>'
        f'<div class="entity">Stated start count: {html.escape(stated)}</div>'
    )
    if card["file"] is None:
        note = html.escape(card["note"])
        return f'<section class="case">{header}<div class="muted">{note}</div></section>'
    src = html.escape(_relative_to(layout.set_dir, card["file"]), quote=True)
    name = html.escape(card["case_id"], quote=True)
    return (
        f'<section class="case">{header}<div class="side">'
        f'<a href="{src}" target="_blank"><img src="{src}" alt="{name}"></a>'
        f'<label><input type="checkbox" data-confirm="{name}"> '
        "the stated start is visibly true</label></div></section>"
    )


def render_review_page(
    plan: Plan,
    layout: Layout,
    rows: Sequence[Mapping[str, str]],
    hashes: Mapping[str, str],
    carried: Mapping[str, int],
    edit_cards: Sequence[Mapping[str, Any]],
) -> str:
    """The self-contained review page: relative image paths, no network, no external script."""

    cases = plan_cases(plan)
    image_table = [
        {"id": image.image_id, "sha256": hashes[image.image_id]}
        for cycle in plan.cycles
        for image in cycle.images
    ]
    data = {
        "set_id": plan.set_id,
        "columns": list(COUNT_COLUMNS),
        "edit_columns": list(EDIT_COLUMNS),
        "images": image_table,
        "carried": dict(carried),
        "cases": [
            {"row": dict(row), "source": case.source.image_id, "candidate": case.candidate.image_id}
            for row, case in zip(rows, cases, strict=True)
        ],
        "edit": [
            {
                "case_id": card["case_id"],
                "file": card["file"],
                "sha256": card["sha256"],
                "stated": card["stated"],
            }
            for card in edit_cards
            if card["file"] is not None
        ],
    }
    parts = [
        _case_section(index, row, case, layout, hashes)
        for index, (row, case) in enumerate(zip(rows, cases, strict=True), start=1)
    ]
    edit_parts = [_edit_section(card, layout) for card in edit_cards]
    edit_block = (
        '<h2>Edit sources</h2><p class="muted">A source whose stated start you cannot confirm is '
        "regenerated, never edited.</p>"
        + "".join(edit_parts)
        + '<p><button id="export-edit">Export edit-source CSV</button></p>'
        if edit_cards
        else ""
    )
    template = Template(PAGE_TEMPLATE.read_text(encoding="utf-8"))
    return template.substitute(
        set_id=html.escape(plan.set_id),
        cases="".join(parts),
        edit=edit_block,
        data=_json_in_script(data),
    )


def edit_cards_of(plan: Plan, layout: Layout, paths: ProjectPaths) -> list[dict[str, Any]]:
    """The edit sources for the page: generated ones with their image, reused ones as a note."""

    table = read_manifest(project_path(paths, layout.edit_manifest), EDIT_MANIFEST_SCHEMA, None)
    cards: list[dict[str, Any]] = []
    for edit in plan.edit_sources:
        record = table.get(edit.case_id)
        card: dict[str, Any] = {
            "case_id": edit.case_id,
            "edit_prompt": edit.edit_prompt,
            "scene": edit.scene,
            "stated": edit.start_count,
            "file": None,
            "sha256": None,
            "note": "",
        }
        if record is not None and record.get("origin") == "generated":
            path = project_path(paths, layout.edit_image(edit.case_id))
            if path.is_file():
                digest = sha256_bytes(
                    _bounded_read(path, plan.resources.max_image_bytes, edit.case_id)
                )
                if record.get("sha256") != digest:
                    raise PlanError(f"{edit.case_id} differs from its generation record")
                card.update(file=layout.edit_image(edit.case_id), sha256=digest)
        if card["file"] is None:
            card["note"] = (
                "Served by a confirmed count image of this entity and count (resolved after the "
                "counts are confirmed)."
                if edit.reuse
                else "Not generated yet."
            )
        cards.append(card)
    return cards


def command_review(plan: Plan, paths: ProjectPaths, previous_csv: Path | None) -> dict[str, Any]:
    layout = layout_of(plan)
    hashes = finished_hashes(plan, layout, paths)
    carried = carried_counts(previous_csv)
    rows = review_rows(plan, layout, hashes, carried)
    cards = edit_cards_of(plan, layout, paths)
    write_new_atomic(
        project_path(paths, layout.review_csv), write_csv(rows, COUNT_COLUMNS), replace=True
    )
    page = render_review_page(plan, layout, rows, hashes, carried, cards)
    write_new_atomic(project_path(paths, layout.review_html), page.encode("utf-8"), replace=True)
    return {
        "status": "written",
        "csv": layout.review_csv,
        "html": layout.review_html,
        "cases": len(rows),
        "images": len(hashes),
        "carried_counts": sum(
            1 for row in rows for side in ("source", "candidate") if row[f"{side}_count"]
        ),
        "edit_sources_shown": sum(1 for card in cards if card["file"] is not None),
    }


@dataclass(frozen=True, slots=True)
class Confirmed:
    """The user's filled count CSV after every check: true counts per image, hashes per image."""

    counts: Mapping[str, int]
    hashes: Mapping[str, str]
    # Decision 325: image id -> the counts the user also accepts (none for most images).
    alternatives: Mapping[str, tuple[int, ...]] = field(default_factory=dict)


def load_confirmed(plan: Plan, paths: ProjectPaths, csv_path: Path) -> Confirmed:
    """Read the filled CSV; refuse anything but a complete, consistent, current confirmation."""

    layout = layout_of(plan)
    current = finished_hashes(plan, layout, paths)
    rows = read_csv_rows(csv_path, COUNT_COLUMNS, "filled CSV", ALTERNATIVE_COLUMNS)
    expected = {row["case_id"]: row for row in count_rows(plan, layout)}
    if [row["case_id"] for row in rows if row["case_id"] in expected] != list(expected) or len(
        rows
    ) != len(expected):
        raise PlanError("the CSV rows must be exactly the plan's cases, once each")
    cases = {case.case_id: case for case in plan_cases(plan)}
    counts: dict[str, int] = {}
    alternatives: dict[str, tuple[int, ...]] = {}
    unusable: list[str] = []
    for row in rows:
        case = cases[row["case_id"]]
        for name, planned in expected[row["case_id"]].items():
            if row[name] != planned:
                raise PlanError(f"{row['case_id']}: column {name} differs from the plan")
        if row["unusable_images"].strip():
            unusable.extend(item for item in row["unusable_images"].split(";") if item)
            continue
        for side, image in (("source", case.source), ("candidate", case.candidate)):
            if row[f"{side}_sha256"] != current[image.image_id]:
                raise PlanError(
                    f"{row['case_id']}: the {side} image changed since the review page; "
                    "run --review again and have it counted"
                )
            value = parse_count(row[f"{side}_count"].strip(), f"{row['case_id']} {side}_count")
            if counts.setdefault(image.image_id, value) != value:
                raise PlanError(f"image {image.image_id} was given two different counts")
            accepted = parse_alternatives(
                row[f"{side}_alternatives"], f"{row['case_id']} {side}_alternatives"
            )
            # One image, one decision: every row that shows it lists the same alternatives.
            if alternatives.setdefault(image.image_id, accepted) != accepted:
                raise PlanError(
                    f"image {image.image_id} was given two different alternative counts; "
                    "list them on every row that shows it"
                )
    if unusable:
        raise PlanError(
            "unusable image(s) need regeneration (generate --regenerate), then a new review: "
            + ", ".join(sorted(set(unusable)))
        )
    return Confirmed(counts, current, {key: value for key, value in alternatives.items() if value})


def build_set(
    plan: Plan, paths: ProjectPaths, csv_path: Path, output: str | None
) -> dict[str, Any]:
    """Write the count set file from the user's confirmed counts (``/2`` with alternatives)."""

    layout = layout_of(plan)
    confirmed = load_confirmed(plan, paths, csv_path)
    cases: list[dict[str, Any]] = []
    for case in plan_cases(plan):
        source_count = confirmed.counts[case.source.image_id]
        candidate_count = confirmed.counts[case.candidate.image_id]
        claims = [
            {
                "text": item.text,
                "kind": item.kind,
                "expected_total": item.expected_total,
                "noun_quote": case.spec.noun_quote,
            }
            for item in claim_ladder(case.spec, plan.claim_forms, source_count, candidate_count)
        ]
        if not claims:
            raise PlanError(
                f"{case.case_id}: no claim can be made for the confirmed counts "
                f"({source_count} -> {candidate_count}); regenerate the source or the candidate"
            )
        accepted = {
            f"{side}_alternatives": list(confirmed.alternatives[image.image_id])
            for side, image in (("source", case.source), ("candidate", case.candidate))
            if image.image_id in confirmed.alternatives
        }
        cases.append(
            {
                "case_id": case.case_id,
                "language": case.spec.language,
                "entity": case.spec.entity,
                "source_image": layout.image(case.source.image_id),
                "source_sha256": confirmed.hashes[case.source.image_id],
                "source_count": source_count,
                "candidate_image": layout.image(case.candidate.image_id),
                "candidate_sha256": confirmed.hashes[case.candidate.image_id],
                "candidate_count": candidate_count,
                "claims": claims,
                **accepted,
            }
        )
    document = {"schema_version": SET_SCHEMA_LABELLED, "set_id": plan.set_id, "cases": cases}
    try:
        count_set = CountVerifierSet.model_validate(document)
    except ValidationError as error:
        raise PlanError(
            "the confirmed set is invalid: "
            + _validation_text(error, plan.resources.max_validation_errors)
        ) from None
    if len(count_set.cases) < plan.defaults.min_candidate_images:
        raise PlanError(f"the set has {len(count_set.cases)} cases, below the plan minimum")
    target = output or layout.set_file
    body = json.dumps(count_set.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    write_new_atomic(project_path(paths, target), body.encode("utf-8"), replace=False)
    try:
        reloaded = load_set(paths, target)
    except CountQualificationError as error:
        raise PlanError(f"the written set does not reload: {error}") from error
    return {
        "status": "written",
        "set": target,
        "set_id": reloaded.set_id,
        "cases": len(reloaded.cases),
        "trials": len(reloaded.trials()),
        "set_sha256": set_digest(reloaded),
    }


def _rebound_reuse(
    edit: EditSource,
    record: Mapping[str, Any],
    target: Path,
    confirmed: Confirmed,
    by_kind: Mapping[str, Cycle],
    *,
    max_image_bytes: int,
) -> dict[str, Any]:
    """Re-bind a reuse record to today's confirmation; anything stale names its remedy.

    The record is trusted only while the confirmed digest of its count image, the digest of the
    copy and the confirmed count all still equal what the edit case states.
    """

    from_image = str(record.get("from_image"))
    reported: dict[str, Any] = {"origin": "reused", "from_image": from_image}
    remedy = (
        f"; delete {edit.case_id}.png and its sources-manifest entry to match again, or run "
        f"generate --edit-fallback {edit.case_id} --regenerate {edit.case_id}"
    )
    problem: str | None = None
    served = (
        {
            image.image_id
            for image in by_kind[edit.reuse.entity_kind].images
            if image.tag == edit.reuse.tag
        }
        if edit.reuse is not None and edit.reuse.entity_kind in by_kind
        else set()
    )
    if from_image not in served:
        problem = "the plan no longer serves this edit source from that count image"
    elif record.get("sha256") != confirmed.hashes[from_image]:
        problem = "the count image changed since the copy was made"
    elif not target.is_file() or (
        sha256_bytes(_bounded_read(target, max_image_bytes, edit.case_id)) != record.get("sha256")
    ):
        problem = "the copy is missing or differs from its record"
    elif confirmed.counts.get(from_image) != edit.start_count:
        problem = (
            f"the confirmed count of {from_image} is {confirmed.counts.get(from_image)}, "
            f"not the stated start count {edit.start_count}"
        )
    if problem is not None:
        return {**reported, "status": "stale", "note": problem + remedy}
    return {**reported, "status": "resolved", "sha256": record["sha256"]}


def resolve_edit_sources(
    plan: Plan, paths: ProjectPaths, csv_path: Path, edit_csv: Path | None
) -> tuple[dict[str, Any], bool]:
    """Serve each reuse entry from a CONFIRMED count image; report the rest (never guess)."""

    layout = layout_of(plan)
    confirmed = load_confirmed(plan, paths, csv_path)
    ticks: dict[str, str] = {}
    if edit_csv is not None:
        for row in read_csv_rows(edit_csv, EDIT_COLUMNS, "edit CSV"):
            if row["confirmed"] not in ("yes", "no"):
                raise PlanError(f"edit CSV {row['case_id']}: confirmed must be yes or no")
            ticks[row["case_id"]] = row["confirmed"]
            ticks[f"{row['case_id']}#sha"] = row["source_sha256"]
    manifest_path = project_path(paths, layout.edit_manifest)
    table = read_manifest(manifest_path, EDIT_MANIFEST_SCHEMA, None)
    by_kind = {cycle.entity_kind: cycle for cycle in plan.cycles}
    taken: set[str] = {
        str(record["from_image"]) for record in table.values() if record.get("origin") == "reused"
    }
    report: list[dict[str, Any]] = []
    done = True
    for edit in plan.edit_sources:
        record = table.get(edit.case_id)
        target = project_path(paths, layout.edit_image(edit.case_id))
        entry: dict[str, Any] = {"case_id": edit.case_id}
        if record is not None and record.get("origin") == "generated":
            digest = sha256_bytes(
                _bounded_read(target, plan.resources.max_image_bytes, edit.case_id)
            )
            ok = ticks.get(edit.case_id) == "yes" and ticks.get(f"{edit.case_id}#sha") == digest
            entry.update(
                status="confirmed"
                if ok
                else ("rejected" if ticks.get(edit.case_id) == "no" else "needs_confirmation"),
                origin="generated",
                sha256=digest,
            )
        elif record is not None and record.get("origin") == "reused":
            entry.update(
                _rebound_reuse(
                    edit,
                    record,
                    target,
                    confirmed,
                    by_kind,
                    max_image_bytes=plan.resources.max_image_bytes,
                )
            )
        elif edit.reuse is not None:
            match = next(
                (
                    image
                    for image in by_kind[edit.reuse.entity_kind].images
                    if image.tag == edit.reuse.tag
                    and confirmed.counts[image.image_id] == edit.start_count
                    and image.image_id not in taken
                ),
                None,
            )
            if match is None:
                entry.update(
                    status="needs_fallback",
                    note=f"no confirmed {edit.reuse.entity_kind} image has count "
                    f"{edit.start_count}; generate --edit-fallback {edit.case_id}",
                )
            else:
                data = _bounded_read(
                    project_path(paths, layout.image(match.image_id)),
                    plan.resources.max_image_bytes,
                    match.image_id,
                )
                write_new_atomic(target, data, replace=False)
                taken.add(match.image_id)
                table[edit.case_id] = {
                    "file": layout.edit_image(edit.case_id),
                    "sha256": sha256_bytes(data),
                    "origin": "reused",
                    "from_image": match.image_id,
                    "confirmed_count": edit.start_count,
                }
                write_manifest(manifest_path, EDIT_MANIFEST_SCHEMA, None, table)
                entry.update(
                    status="resolved",
                    origin="reused",
                    from_image=match.image_id,
                    sha256=sha256_bytes(data),
                )
        else:
            entry.update(status="needs_confirmation", note="generated source not confirmed yet")
        done = done and entry["status"] in ("resolved", "confirmed")
        report.append(entry)
    return {"status": "resolved" if done else "incomplete", "edit_sources": report}, done


def dry_run(plan: Plan, paths: ProjectPaths, size: str, jobs: Sequence[ImageJob]) -> dict[str, Any]:
    check_claims_readable(plan)
    cases = plan_cases(plan)
    states = Counter(job.state for job in jobs)
    return {
        "status": "valid",
        "set_id": plan.set_id,
        "cycles": {cycle.entity_kind: len(cycle.images) for cycle in plan.cycles},
        "count_images": sum(len(cycle.images) for cycle in plan.cycles),
        "cases": len(cases),
        "claims": sum(len(case.spec.claims) for case in cases),
        "languages": dict(Counter(case.spec.language for case in cases)),
        "planned_counts": dict(
            sorted(Counter(case.candidate.planned_count for case in cases).items())
        ),
        "edit_sources": len(plan.edit_sources),
        "edit_sources_generated_by_default": sum(
            1 for edit in plan.edit_sources if edit.reuse is None
        ),
        "size": size,
        "jobs": {
            "total": len(jobs),
            **{state: states.get(state, 0) for state in ("done", "pending", "conflict")},
        },
        "chunks": -(-states.get("pending", 0) // plan.defaults.chunk_size),
    }


def _override(
    defaults: Defaults, args: argparse.Namespace, *, resources: GeneratorResources
) -> Defaults:
    values = defaults.model_dump()
    for name in (
        "size",
        "chunk_size",
        "image_timeout_seconds",
        "image_retries",
        "cool_max_wait_seconds",
        "cool_poll_seconds",
        "gpu_index",
        "listener_start_timeout_seconds",
    ):
        given = getattr(args, name, None)
        if given is not None:
            values[name] = given
    if args.cool_below_celsius is not None:
        try:
            values["cool_below_celsius"] = (
                None if args.cool_below_celsius == "off" else int(args.cool_below_celsius)
            )
        except ValueError:
            raise PlanError("--cool-below-celsius must be whole degrees or off") from None
    try:
        return Defaults.model_validate(values)
    except ValidationError as error:
        raise PlanError(
            "an option is invalid: " + _validation_text(error, resources.max_validation_errors)
        ) from None


def _log(record: dict[str, Any]) -> None:
    print(json.dumps(record, ensure_ascii=False), flush=True)


@dataclass(frozen=True, slots=True)
class Selection:
    """The profile's generator for this run: nothing falls back to another one."""

    resolved: Any
    generator_id: str
    client: Any

    @property
    def binding(self) -> GeneratorBinding:
        return GeneratorBinding(self.generator_id, dict(self.client.identity))


def select_profile_generator(args: argparse.Namespace) -> Selection:
    from image_correction.config import ConfigurationError, load_runtime_settings

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        pipeline = resolved.settings.generation_pipeline
        if pipeline is None:
            raise PlanError("the profile has no generation_pipeline")
        generator_id, generator = pipeline.select_generator(args.generator)
        client_settings = getattr(generator, "client", None)
        if client_settings is None:
            raise PlanError(f"generator {generator_id} is not a self-hosted image generator")
    except (ConfigurationError, GenerationError) as error:
        raise PlanError(f"profile refused: {error}") from error
    return Selection(resolved, generator_id, client_settings)


async def generate_live(
    plan: Plan,
    paths: ProjectPaths,
    args: argparse.Namespace,
    defaults: Defaults,
    jobs: Sequence[ImageJob],
    selection: Selection,
) -> RunResult:
    from image_correction.image_generation_client import AsyncImageGenerationClient

    client_settings = selection.client
    listener: ManagedListener | None = None
    root = paths.root
    if args.listener_service_id:
        base = urllib.parse.urlsplit(client_settings.base_url)
        listener = ManagedListener(
            [
                sys.executable,
                "-B",
                "-m",
                "image_correction",
                "editor-serve",
                "--project-root",
                str(root),
                "--config",
                args.config,
                "--service-id",
                args.listener_service_id,
            ],
            cwd=root,
            stdout=project_path(paths, f"{layout_of(plan).set_dir}/listener.out.log"),
            stderr=project_path(paths, f"{layout_of(plan).set_dir}/listener.err.log"),
            health_url=f"{base.scheme}://{base.netloc}/health",
            start_timeout=defaults.listener_start_timeout_seconds,
            poll=defaults.listener_poll_seconds,
            stop_timeout=defaults.listener_stop_seconds,
        )
    read_temperature = nvidia_temperature(defaults.gpu_index)

    async def cool() -> float:
        return await cool_down(
            read_temperature,
            asyncio.sleep,
            below=defaults.cool_below_celsius,
            max_wait=defaults.cool_max_wait_seconds,
            poll=defaults.cool_poll_seconds,
        )

    try:
        if listener is not None:
            await listener.start()
            _log({"event": "listener_started", "pid": listener.pid})
        async with AsyncImageGenerationClient.from_resolved(
            selection.resolved, generator_id=selection.generator_id, with_enhancer=False
        ) as client:

            async def generate(prompt: str, seed: int, size: str) -> GeneratedImage:
                reply = await client.generate(prompt, n=1, seed=seed, size=size)
                images = reply["images"]
                if len(images) != 1:
                    raise PlanError(
                        "the generator returned a different number of images than asked"
                    )
                qualified = reply["qualified"]
                return GeneratedImage(
                    bytes(images[0]), None if qualified is None else bool(qualified)
                )

            return await run_generation(
                plan,
                layout_of(plan),
                paths,
                jobs,
                generate,
                size=defaults.size,
                chunk_size=defaults.chunk_size,
                timeout=defaults.image_timeout_seconds,
                retries=defaults.image_retries,
                cool=cool,
                limit=args.limit,
                generator=selection.binding,
                log=_log,
            )
    finally:
        if listener is not None:
            listener.stop()
            _log({"event": "listener_stopped"})


def profile_check(plan: Plan, selection: Selection, defaults: Defaults) -> dict[str, Any]:
    """Dry-run check of every prompt, seed and size against the profile's generator limits."""

    from image_correction.image_generation import normalize_generation

    try:
        prompts = [
            (image.image_id, image.prompt, image.seed)
            for cycle in plan.cycles
            for image in cycle.images
        ] + [(edit.case_id, edit.prompt, edit.seed) for edit in plan.edit_sources]
        for _key, prompt, seed in prompts:
            normalize_generation(
                {"prompt": prompt, "size": defaults.size, "n": 1, "seed": seed},
                selection.client.request,
                request_id="plan-check",
            )
    except GenerationError as error:
        raise PlanError(f"profile check refused: {error}") from error
    return {"generator": selection.generator_id, "prompts_checked": len(prompts)}


def run(args: argparse.Namespace) -> int:
    paths = ProjectPaths(args.project_root)
    plan = load_plan(paths, args.plan, resources=load_resources(paths, args.resource_config))
    defaults = _override(plan.defaults, args, resources=plan.resources)
    plan = plan.model_copy(update={"defaults": defaults})
    layout = layout_of(plan)
    if (args.build_set or args.resolve_edit) and args.csv is None:
        raise PlanError("--csv (the user's filled count CSV) is required")
    if args.review:
        _log(
            command_review(
                plan,
                paths,
                None if args.previous_csv is None else _csv_path(paths, args.previous_csv),
            )
        )
        return 0
    if args.build_set:
        _log(build_set(plan, paths, _csv_path(paths, args.csv), args.output))
        return 0
    if args.resolve_edit:
        report, done = resolve_edit_sources(
            plan,
            paths,
            _csv_path(paths, args.csv),
            None if args.edit_csv is None else _csv_path(paths, args.edit_csv),
        )
        _log(report)
        return 0 if done else 1
    regenerate = frozenset(args.regenerate or ())
    fallback = tuple(args.edit_fallback or ())
    unknown = (set(regenerate) | set(fallback)) - {
        job.key
        for job in jobs_of(plan, layout, include_edit=[e.case_id for e in plan.edit_sources])
    }
    if unknown:
        raise PlanError(f"unknown image or edit case id(s): {', '.join(sorted(unknown))}")
    selection = select_profile_generator(args) if args.config else None
    jobs = classify_jobs(
        plan,
        layout,
        paths,
        jobs_of(plan, layout, include_edit=fallback),
        size=defaults.size,
        regenerate=regenerate,
        generator=None if selection is None else selection.binding,
    )
    if args.limit is not None:
        check_limit(args.limit, len(jobs))
    conflicts = [job.key for job in jobs if job.state == "conflict"]
    if args.dry_run:
        summary = dry_run(plan, paths, defaults.size, jobs)
        if selection is not None:
            summary["profile"] = profile_check(plan, selection, defaults)
        _log(summary)
        return 0
    if conflicts:
        raise PlanError(
            "existing file(s) differ from their generation record, the plan or the selected "
            "generator (never overwritten unless named in --regenerate): "
            f"{', '.join(conflicts[:8])}"
        )
    if not args.confirm_live or selection is None:
        raise PlanError("generation makes live FLUX.2 calls; pass --config and --confirm-live")
    check_claims_readable(plan)
    _require_resume_for_existing_output(paths, layout, args)
    refused = _preflight_refusal(paths, plan, layout, defaults, args)
    if refused is not None:
        return refused
    result = asyncio.run(generate_live(plan, paths, args, defaults, jobs, selection))
    _log(
        {
            "status": "complete"
            if result.failure is None
            and all(job.state == "done" or job.key in result.written for job in jobs)
            else "incomplete",
            "written": len(result.written),
            "already_done": len(result.skipped),
            "failure": result.failure,
            "cooled_seconds": result.cooled_seconds,
        }
    )
    complete = result.failure is None and all(
        job.state == "done" or job.key in result.written for job in jobs
    )
    return 0 if complete else 1


def _resume_identity(
    paths: ProjectPaths, plan: Plan, layout: Layout
) -> Callable[[Path], str | None]:
    """The run's own meaning of "the same run": its generation manifest names this set."""

    def check(images_dir: Path) -> str | None:
        manifest = project_path(paths, layout.manifest)
        try:
            records = read_manifest(manifest, GENERATION_MANIFEST_SCHEMA, plan.set_id)
        except PlanError as error:
            return str(error)
        if not records:
            return f"images exist but {layout.manifest} records none of set {plan.set_id!r}"
        return None

    return check


def _require_resume_for_existing_output(
    paths: ProjectPaths, layout: Layout, args: argparse.Namespace
) -> None:
    """A non-empty image directory is continued only on purpose (``--resume``)."""

    if args.resume:
        return
    images = project_path(paths, layout.images_dir)
    if images.is_symlink() or (images.exists() and (not images.is_dir() or any(images.iterdir()))):
        raise PlanError(
            f"{layout.images_dir} already holds files; pass --resume to continue this run "
            "(its manifest must name this set), or use a new set id"
        )


def _preflight_refusal(
    paths: ProjectPaths, plan: Plan, layout: Layout, defaults: Defaults, args: argparse.Namespace
) -> int | None:
    """Step 1 of every live generation (decision 337(2)): the CPU preflight, before a listener."""

    listener = bool(args.listener_service_id)
    return enforce_preflight(
        paths.root,
        args.preflight_profile,
        RunBinding(
            "r3_e2e_count_sets",
            (
                paths.resolve(args.config, approved_directories={"configs"}, require_exists=True)
                .relative_to(paths.root)
                .as_posix(),
            ),
            (layout.images_dir,),
            groups=("editor_local",) if listener else (),
            gpu_ids=(defaults.gpu_index,) if listener else (),
            # An existing output is continued only under the explicit --resume flag; the
            # identity check is the generator's own manifest of this set.
            resume=args.resume,
            resume_identity=_resume_identity(paths, plan, layout),
        ),
    )


def _csv_path(paths: ProjectPaths, candidate: str) -> Path:
    try:
        return paths.resolve(candidate, approved_directories=None, require_exists=True)
    except ProjectPathError as error:
        raise PlanError(f"CSV path is refused: {error}") from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--plan", required=True, help="project-relative generation plan")
    parser.add_argument(
        "--resource-config", required=True, help="project-relative generator resource profile"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="validate the plan; no GPU")
    mode.add_argument("--review", action="store_true", help="write review.csv and review.html")
    mode.add_argument("--build-set", action="store_true", help="write the set from the filled CSV")
    mode.add_argument(
        "--resolve-edit", action="store_true", help="serve edit sources from confirmed counts"
    )
    parser.add_argument("--config", help="runtime profile with the FLUX.2 generator")
    parser.add_argument(
        "--generator", help="registered generator id (default: the profile default)"
    )
    parser.add_argument(
        "--listener-service-id", help="start and stop editor-serve for this service id"
    )
    parser.add_argument("--confirm-live", action="store_true")
    add_preflight_argument(parser, required=False)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="continue a run whose image directory already holds files (default: refused); "
        "the manifest must name this set",
    )
    parser.add_argument(
        "--limit", type=int, help="generate at most this many pending images (1..images of the run)"
    )
    parser.add_argument(
        "--regenerate", nargs="+", metavar="ID", help="regenerate these images alone (new seed)"
    )
    parser.add_argument(
        "--edit-fallback", nargs="+", metavar="ID", help="generate these reuse edit sources"
    )
    parser.add_argument("--csv", help="the user's filled count CSV (project path)")
    parser.add_argument("--edit-csv", help="the user's confirmed edit-source CSV")
    parser.add_argument("--previous-csv", help="carry counts of unchanged images into --review")
    parser.add_argument("--output", help="set file for --build-set (default: the set directory)")
    parser.add_argument("--size")
    parser.add_argument("--chunk-size", type=int)
    parser.add_argument("--image-timeout-seconds", type=float)
    parser.add_argument("--image-retries", type=int)
    parser.add_argument("--cool-below-celsius", help="degrees, or off")
    parser.add_argument("--cool-max-wait-seconds", type=float)
    parser.add_argument("--cool-poll-seconds", type=float)
    parser.add_argument("--gpu-index", type=int)
    parser.add_argument("--listener-start-timeout-seconds", type=float)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except PlanError as error:
        print(
            json.dumps({"status": "refused", "error": str(error)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    except Exception as error:
        print(
            json.dumps({"status": "error", "error_class": error.__class__.__name__}),
            file=sys.stderr,
        )
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
