"""Decision 798 registration and shared-window capacity checks."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    StringConstraints,
    model_validator,
)

from image_correction.claude_arm_manifest import load_named_primary_manifest
from image_correction.claude_call_ledger import claude_window_budget_hash
from image_correction.claude_settings import CLAUDE_ARM_DECISION, normalized_ledger_path
from image_correction.edit_source_approval import (
    MAX_APPROVAL_BYTES,
    MAX_ENTRIES,
    ApprovedSource,
    parse_source_approval,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.safe_artifact_io import publish_no_clobber, read_at_most

if TYPE_CHECKING:
    from image_correction.config import RuntimeSettings
    from image_correction.paths import ProjectPaths

EDIT_MANIFEST_SCHEMA: Final = "claude-named-edit-manifest-v1"
EditArm = Literal["flux", "codex"]
ReaderSurface = Literal["reviewed_second_reader", "image_reader", "model_text_reader"]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$", strict=True)]
CaseId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$", strict=True)]
Positive = Annotated[StrictInt, Field(gt=0)]
Nonnegative = Annotated[StrictInt, Field(ge=0)]


class EditDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ArtifactPin(EditDocument):
    path: str = Field(min_length=1)
    sha256: Digest


class NamedEditWindow(EditDocument):
    reader_window: str = Field(min_length=1)
    ledger_path: str = Field(min_length=1)
    budget_sha256: Digest


class NamedEditSlots(EditDocument):
    arm: EditArm
    verification: Nonnegative
    planner: Nonnegative
    readers: dict[ReaderSurface, Positive]
    audit: Nonnegative = Field(default=0, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_roles(self) -> NamedEditSlots:
        if self.arm == "codex" and (
            self.planner or self.audit or self.readers or self.verification != 1
        ):
            raise ValueError("Codex intake grants one verification per registered case")
        if any(count != 1 for count in self.readers.values()):
            raise ValueError("a named edit reader supports one slot per registered case")
        return self


class NamedEditSettings(EditDocument):
    authorizing_decision: str = Field(min_length=1)
    manifest: ArtifactPin
    approvals: tuple[ArtifactPin, ...] = Field(min_length=1, max_length=MAX_ENTRIES)
    generation_profile: ArtifactPin
    window: NamedEditWindow
    editor_route: str = Field(min_length=1)
    diagnostic_directory: str = Field(min_length=1)
    slots: tuple[NamedEditSlots, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique(self) -> NamedEditSettings:
        if len({slot.arm for slot in self.slots}) != len(self.slots):
            raise ValueError("named edit slot arms must be unique")
        if len({pin.sha256 for pin in self.approvals}) != len(self.approvals):
            raise ValueError("named edit approval pins must be unique")
        return self


class NamedEditJob(EditDocument):
    mode: Literal["edit"]
    arm: EditArm
    case_id: CaseId
    source_sha256: Digest
    prompt_sha256: Digest
    approval_sha256: Digest
    planner_rerun_grants: tuple[StrictStr, ...] = Field(
        default=(), exclude_if=lambda grants: not grants
    )

    @model_validator(mode="after")
    def validate_planner_reruns(self) -> NamedEditJob:
        grants = self.planner_rerun_grants
        if not grants:
            return self
        if self.arm != "flux":
            raise ValueError("planner rerun grants require the FLUX edit arm")
        if any(CLAUDE_ARM_DECISION.fullmatch(grant) is None for grant in grants):
            raise ValueError("planner rerun grants must be decision numbers")
        if any(int(first) >= int(second) for first, second in pairwise(grants)):
            raise ValueError("planner rerun grants must be unique and in decision order")
        return self


class NamedEditManifest(EditDocument):
    schema_id: Literal["claude-named-edit-manifest-v1"] = Field(alias="schema")
    authorizing_decision: str
    window: NamedEditWindow
    slots: tuple[NamedEditSlots, ...]
    jobs: tuple[NamedEditJob, ...] = Field(min_length=1, max_length=MAX_ENTRIES)

    @model_validator(mode="after")
    def validate_jobs(self) -> NamedEditManifest:
        by_case: dict[str, tuple[str, str, str]] = {}
        by_prompt: dict[str, str] = {}
        seen: set[tuple[str, str]] = set()
        for job in self.jobs:
            slot = (job.arm, job.case_id)
            identity = (job.source_sha256, job.prompt_sha256, job.approval_sha256)
            if (
                slot in seen
                or by_case.setdefault(job.case_id, identity) != identity
                or by_prompt.setdefault(job.prompt_sha256, job.case_id) != job.case_id
            ):
                raise ValueError("named edit jobs are ambiguous")
            seen.add(slot)
        if {job.arm for job in self.jobs} != {slots.arm for slots in self.slots}:
            raise ValueError("named edit arms and slot grants differ")
        return self


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("named edit document has duplicate keys")
    return result


def _reject_constant(_: str) -> object:
    raise ValueError("named edit document contains a JSON constant")


def edit_document(data: bytes) -> object:
    if len(data) > MAX_APPROVAL_BYTES or data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("named edit document exceeds its parser bounds")
    return loads_bounded(
        data.decode("utf-8"),
        max_depth=MAX_STORED_JSON_DEPTH,
        object_pairs_hook=_unique,
        parse_constant=_reject_constant,
    )


def edit_path(
    paths: ProjectPaths, relative: str, directories: set[str], *, exists: bool = True
) -> Path:
    """Refuse links and non-canonical path components on both platforms."""
    value = Path(relative)
    if (
        value.anchor
        or "\\" in relative
        or any(not part or part != part.rstrip(" .") or ":" in part for part in relative.split("/"))
    ):
        raise ValueError("named edit artifact path must be project relative")
    path = paths.resolve(value, approved_directories=directories, require_exists=exists)
    cursor = paths.root
    for part in value.parts:
        cursor /= part
        if cursor.is_symlink() or cursor.is_junction():
            raise ValueError("named edit artifact path crosses a link")
    return path


def read_edit_artifact(
    paths: ProjectPaths, relative: str, directories: set[str], maximum: int
) -> bytes:
    path = edit_path(paths, relative, directories)
    with path.open("rb") as handle:
        data = read_at_most(handle, maximum + 1)
    if len(data) > maximum:
        raise ValueError("named edit artifact exceeds its byte limit")
    return data


def read_edit_pin(
    paths: ProjectPaths, pin: ArtifactPin, directories: set[str], maximum: int = MAX_APPROVAL_BYTES
) -> bytes:
    data = read_edit_artifact(paths, pin.path, directories, maximum)
    if sha256(data) != pin.sha256:
        raise ValueError("named edit artifact digest mismatch")
    return data


def create_edit_document(
    paths: ProjectPaths, relative: str, directories: set[str], document: BaseModel
) -> str:
    data = (
        json.dumps(document.model_dump(mode="json", by_alias=True), indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    edit_document(data)
    path = edit_path(paths, relative, directories, exists=False)
    create_edit_bytes(path, data)
    return sha256(data)


def create_edit_bytes(path: Path, data: bytes) -> None:
    """Publish complete bytes at a validated path, refusing any existing artifact."""
    staging = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            staging = Path(handle.name)
            handle.write(data)
        if not publish_no_clobber(staging, path):
            raise FileExistsError(path)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)


def load_approved_sources(
    paths: ProjectPaths, pins: Sequence[ArtifactPin]
) -> dict[str, tuple[ApprovedSource, str]]:
    sources: dict[str, tuple[ApprovedSource, str]] = {}
    seen_paths: set[str] = set()
    for pin in pins:
        approval = parse_source_approval(read_edit_pin(paths, pin, {"data"}), named_edit=True)
        for source in approval.sources:
            key = source.source_image.casefold()
            if source.case_id in sources or key in seen_paths:
                raise ValueError("named edit approvals overlap")
            seen_paths.add(key)
            sources[source.case_id] = (source, approval.sha256)
    return sources


def load_edit_manifest(
    paths: ProjectPaths, block: NamedEditSettings
) -> tuple[NamedEditManifest, Mapping[str, tuple[ApprovedSource, str]]]:
    manifest = NamedEditManifest.model_validate(
        edit_document(read_edit_pin(paths, block.manifest, {"configs"}))
    )
    if (
        manifest.authorizing_decision != block.authorizing_decision
        or manifest.window != block.window
        or manifest.slots != block.slots
    ):
        raise ValueError("named edit manifest grants a different window or slot set")
    sources = load_approved_sources(paths, block.approvals)
    for job in manifest.jobs:
        source, digest = sources.get(job.case_id, (None, ""))
        if (
            source is None
            or source.source_sha256 != job.source_sha256
            or digest != job.approval_sha256
        ):
            raise ValueError("named edit job has no matching source approval")
    return manifest, sources


def window_identity(settings: RuntimeSettings) -> NamedEditWindow:
    claude = settings.claude
    if claude is None or claude.ledger.reader_window is None:
        raise ValueError("named edit requires a Claude window")
    return NamedEditWindow(
        reader_window=claude.ledger.reader_window,
        ledger_path=normalized_ledger_path(claude.ledger.path),
        budget_sha256=claude_window_budget_hash(claude.ledger),
    )


def validate_edit_capacity(paths: ProjectPaths, settings: RuntimeSettings) -> None:
    from image_correction.config import MAX_CONFIG_BYTES, RuntimeSettings, load_profile_yaml
    from image_correction.generation_verifier_route import named_verifier_refusal

    block = settings.named_edit_verification
    claude = settings.claude
    assert block is not None and claude is not None
    directory = edit_path(paths, block.diagnostic_directory, {"runs"}, exists=False)
    correction = settings.correction
    assert correction is not None
    store = paths.resolve(correction.store.artifact_root, approved_directories={"runs"})
    if (
        directory == paths.root / "runs"
        or directory.is_relative_to(store)
        or store.is_relative_to(directory)
    ):
        raise ValueError("named edit diagnostics require a separate output directory")
    manifest, _ = load_edit_manifest(paths, block)
    generation_raw = load_profile_yaml(
        read_edit_pin(paths, block.generation_profile, {"configs"}, MAX_CONFIG_BYTES).decode(
            "utf-8"
        )
    )
    generation = RuntimeSettings.model_validate(generation_raw)
    if (
        generation.named_edit_verification is not None
        or generation.claude is None
        or generation.claude.model_id != claude.model_id
        or window_identity(generation) != block.window
        or named_verifier_refusal(generation, allow_cloud=True, registered=True, bound=True)
        is not None
    ):
        raise ValueError("named edit generation share refers to a different window")
    registered_generation = load_named_primary_manifest(paths, generation.claude)
    generation_weight = len(registered_generation.jobs) * generation.claude.attempts_per_call
    costs = {
        role: generation_weight * calls
        for role, calls in generation.named_generation_call_demand(max_candidates=True).items()
    }
    for grant in block.slots:
        jobs = [job for job in manifest.jobs if job.arm == grant.arm]
        # Budget for potentially spent earlier generations as well as the active one: a rerun
        # grant renews every per-case role slot, so each role scales with the generations.
        generations = len(jobs) + sum(len(job.planner_rerun_grants) for job in jobs)
        for role, calls in (
            ("verification", generations * grant.verification),
            ("planner", generations * grant.planner),
            ("audit", generations * grant.audit),
            ("reader", generations * sum(grant.readers.values())),
        ):
            key = ("evaluation", role)
            costs[key] = costs.get(key, 0) + calls * claude.attempts_per_call
    for (purpose, role), cost in costs.items():
        limits = claude.ledger.named_escalation_role_limits
        ceiling = (
            getattr(claude.ledger.role_limits, role)
            if purpose == "evaluation"
            else None
            if limits is None
            else limits.ceiling(role)
        )
        if ceiling is None or cost > ceiling:
            raise ValueError(f"named edit registered slots exceed the {role} ceiling")
    total = claude.ledger.max_successful_calls
    if total is None or sum(costs.values()) > total:
        raise ValueError("named edit registered slots exceed the window total")
