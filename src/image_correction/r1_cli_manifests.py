"""Versioned, project-local artifact contracts for the R1 CLI commands.

These contracts deliberately bind bytes and configured identities before a
live qualification or reviewed replay can reach any runtime implementation.
They are file artifacts, not request-shaped JSON accepted by a network API.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    KnowledgeApplicability,
    Recommendation,
    RegionKind,
    RequirementStatus,
)
from .contracts import FrozenJsonMapping, ImageSize, RegistryId, Sha256Digest
from .editor_contracts import ImageDescriptor, ImageMediaType, ImagePayload, ImageRole
from .evaluation_replay import ReplayExpectations, ReviewedPlanReplay, import_reviewed_plan_replay
from .image_headers import read_encoded_image_header, validate_encoded_image_header
from .immutables import deep_thaw
from .paths import ProjectPathError, resolve_project_path
from .verification_contracts import VerificationReport
from .visual_verifier import (
    ReviewedLunaReplay,
    VerificationPreservationInput,
    VerificationReference,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierCall,
    VisualVerifierSettings,
    import_reviewed_luna_replay,
)

EDITOR_LIVE_SMOKE_MANIFEST_VERSION: Literal["r1-editor-live-smoke-v1"] = "r1-editor-live-smoke-v1"
VERIFY_REPLAY_MANIFEST_VERSION: Literal["r1-verify-replay-v1"] = "r1-verify-replay-v1"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024


class R1ManifestError(RuntimeError):
    """Redacted artifact-validation failure for a command-line boundary."""


class _ManifestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def _validate_run_relative_path(value: str) -> str:
    if not value or "\\" in value or "://" in value:
        raise ValueError("artifact path must be a project-relative runs path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.parts[:1] != ("runs",)
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError("artifact path must be a project-relative runs path")
    return path.as_posix()


class RunImageArtifact(_ManifestModel):
    """One immutable image file referenced by a replay artifact."""

    path: str
    descriptor: ImageDescriptor

    @field_validator("path")
    @classmethod
    def require_project_local_run_path(cls, value: str) -> str:
        return _validate_run_relative_path(value)


class EditorLiveSmokeManifest(_ManifestModel):
    schema_version: Literal["r1-editor-live-smoke-v1"]
    service_id: RegistryId
    backend: Literal["sdxl_inpainting"]
    config_sha256: Sha256Digest
    source: RunImageArtifact

    @model_validator(mode="after")
    def require_source_role(self) -> EditorLiveSmokeManifest:
        if self.source.descriptor.role is not ImageRole.SOURCE:
            raise ValueError("editor smoke source must have source role")
        return self


class ReplayReferenceIdentity(_ManifestModel):
    """Trusted content identity for a reference admitted during plan review."""

    reference_id: RegistryId
    sha256: Sha256Digest
    role_description: str = Field(min_length=1, max_length=2_048)

    @field_validator("role_description")
    @classmethod
    def require_nonblank_role(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reviewed reference role must not be blank")
        return value


class PlannerReplayArtifact(_ManifestModel):
    """All independent inputs needed to re-import a frozen reviewed plan."""

    context: AuditPlanValidationContext
    expectations: ReplayExpectations
    reference_identities: tuple[ReplayReferenceIdentity, ...] = Field(max_length=64)
    artifact: FrozenJsonMapping

    @model_validator(mode="after")
    def bind_reference_identity_registry(self) -> PlannerReplayArtifact:
        identifiers = [item.reference_id for item in self.reference_identities]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("planner replay reference identities must be unique")
        if set(identifiers) != set(self.context.reference_ids):
            raise ValueError("planner replay must bind every trusted reference identity")
        return self


class ReplayReferenceArtifact(_ManifestModel):
    reference_id: RegistryId
    image: RunImageArtifact
    role_description: str = Field(min_length=1, max_length=2_048)
    requirement_ids: tuple[RegistryId, ...] = Field(max_length=512)
    preservation_ids: tuple[RegistryId, ...] = Field(max_length=512)

    @model_validator(mode="after")
    def require_reference_role(self) -> ReplayReferenceArtifact:
        if self.image.descriptor.role is not ImageRole.REFERENCE:
            raise ValueError("replay reference must have reference role")
        return self


class VisualReplayArtifact(_ManifestModel):
    """File-backed visual verification inputs plus one reviewed Luna result."""

    request_id: RegistryId
    original_prompt: str = Field(min_length=1, max_length=65_536)
    requirements: tuple[VerificationRequirementInput, ...] = Field(min_length=1, max_length=512)
    preservation_goals: tuple[VerificationPreservationInput, ...] = Field(max_length=512)
    applicable_knowledge: FrozenJsonMapping = Field(default_factory=dict)
    region_scope_summary: FrozenJsonMapping = Field(default_factory=dict)
    source: RunImageArtifact
    candidate: RunImageArtifact
    references: tuple[ReplayReferenceArtifact, ...] = Field(max_length=64)
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    replay: ReviewedLunaReplay

    @model_validator(mode="after")
    def require_source_and_candidate_roles(self) -> VisualReplayArtifact:
        if self.source.descriptor.role is not ImageRole.SOURCE:
            raise ValueError("visual replay source must have source role")
        if self.candidate.descriptor.role is not ImageRole.CANDIDATE:
            raise ValueError("visual replay candidate must have candidate role")
        return self


class VerifyReplayManifest(_ManifestModel):
    schema_version: Literal["r1-verify-replay-v1"]
    config_sha256: Sha256Digest
    planner: PlannerReplayArtifact
    visual: VisualReplayArtifact


@dataclass(frozen=True, slots=True)
class VerifiedReplayResult:
    verification_count: int
    luna_replay_count: int
    plan: ReviewedPlanReplay
    report: VerificationReport


def runtime_settings_sha256(resolved: object) -> str:
    """Hash the full validated runtime settings without reading any secret value."""
    from image_correction.config import runtime_settings_identity_payload

    settings = getattr(resolved, "settings", None)
    dump = getattr(settings, "model_dump", None)
    if settings is None or not callable(dump):
        raise R1ManifestError("resolved runtime settings are invalid")
    try:
        payload = runtime_settings_identity_payload(settings)
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise R1ManifestError("runtime settings cannot be bound to an artifact") from error
    return hashlib.sha256(encoded).hexdigest()


def load_editor_live_smoke_manifest(resolved: object, path: str | Path) -> EditorLiveSmokeManifest:
    manifest = cast(
        EditorLiveSmokeManifest, _load_manifest(resolved, path, EditorLiveSmokeManifest)
    )
    if manifest.config_sha256 != runtime_settings_sha256(resolved):
        raise R1ManifestError("editor smoke manifest is stale for the selected configuration")
    _load_image_artifact(resolved, manifest.source, pixel_bound=_editor_max_image_pixels)
    return manifest


def write_editor_live_smoke_manifest(
    resolved: object,
    *,
    service_id: str,
    source_path: str | Path,
    manifest_path: str | Path,
) -> EditorLiveSmokeManifest:
    """Write the ``editor-live-smoke`` request manifest for one project-local source.

    It binds the selected managed SDXL service, the hash of the full resolved settings
    and the exact source bytes, so an operator never hand-writes a settings digest. The
    source is bounded by that editor's own ``max_image_bytes`` and ``max_image_pixels``,
    so a standalone editor profile without a correction block works too. The file is
    created exclusively under the configured output root and is returned only after
    ``load_editor_live_smoke_manifest`` accepts it.
    """

    settings = getattr(resolved, "settings", None)
    local = getattr(getattr(settings, "editor", None), "local", None)
    service = getattr(local, "service", None)
    max_image_bytes = getattr(local, "max_image_bytes", None)
    if (
        getattr(local, "deployment_mode", None) != "managed_local"
        or getattr(local, "backend", None) != "sdxl_inpainting"
        or getattr(service, "service_id", None) != service_id
        or type(max_image_bytes) is not int
        or max_image_bytes < 1
    ):
        raise R1ManifestError("editor smoke manifest requires the selected managed SDXL service")
    root = _project_root(resolved)
    try:
        data = _read_bounded_regular_file(resolved, source_path, max_bytes=max_image_bytes)
        relative = _validate_run_relative_path(
            resolve_managed_output_path(resolved, source_path).relative_to(root).as_posix()
        )
        header = read_encoded_image_header(
            data, max_image_pixels=_editor_max_image_pixels(resolved)
        )
        digest = hashlib.sha256(data).hexdigest()
        manifest = EditorLiveSmokeManifest(
            schema_version=EDITOR_LIVE_SMOKE_MANIFEST_VERSION,
            service_id=service_id,
            backend="sdxl_inpainting",
            config_sha256=runtime_settings_sha256(resolved),
            source=RunImageArtifact(
                path=relative,
                descriptor=ImageDescriptor(
                    image_id=f"smoke-source-{digest[:24]}",
                    role=ImageRole.SOURCE,
                    sha256=digest,
                    media_type=ImageMediaType(header.media_type),
                    size=ImageSize(width=header.width, height=header.height),
                    byte_count=len(data),
                ),
            ),
        )
        target = resolve_managed_output_path(resolved, manifest_path)
    except (OSError, ProjectPathError, ValueError) as error:
        raise R1ManifestError("editor smoke manifest source is invalid") from error
    encoded = (
        json.dumps(manifest.model_dump(mode="json"), sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(encoded)
    except OSError as error:
        raise R1ManifestError("editor smoke manifest could not be created exclusively") from error
    if load_editor_live_smoke_manifest(resolved, target) != manifest:
        raise R1ManifestError("editor smoke manifest did not round-trip")
    return manifest


def resolve_managed_output_path(resolved: object, path: str | Path) -> Path:
    """Resolve a generated R1 artifact beneath the configured output root."""

    root = _project_root(resolved)
    output_root = _managed_path(resolved, "output_root")
    try:
        candidate = resolve_project_path(root, path, approved_directories={"runs"})
        candidate.relative_to(output_root)
    except (ProjectPathError, ValueError) as error:
        raise R1ManifestError("R1 artifact path is outside the configured output root") from error
    return candidate


def import_verify_replay_manifest(resolved: object, path: str | Path) -> VerifiedReplayResult:
    """Import one frozen plan and reviewed visual replay without a model call."""

    manifest = cast(VerifyReplayManifest, _load_manifest(resolved, path, VerifyReplayManifest))
    config_sha256 = runtime_settings_sha256(resolved)
    if manifest.config_sha256 != config_sha256:
        raise R1ManifestError("replay manifest is stale for the selected configuration")
    if manifest.planner.expectations.config_sha256 != config_sha256:
        raise R1ManifestError(
            "planner replay expectations are stale for the selected configuration"
        )
    try:
        plan = import_reviewed_plan_replay(
            manifest.planner.artifact,
            context=manifest.planner.context,
            expected=manifest.planner.expectations,
        )
    except Exception as error:
        raise R1ManifestError("reviewed planner replay is invalid") from error
    visual = manifest.visual
    provenance = plan.provenance
    if (
        visual.planner_provider_id != provenance.planner_provider_id
        or visual.planner_model_id != provenance.planner_model_id
        or hashlib.sha256(visual.original_prompt.encode("utf-8")).hexdigest()
        != provenance.prompt_sha256
    ):
        raise R1ManifestError("visual replay planner identity does not match the frozen plan")
    _validate_visual_plan_binding(
        plan.plan,
        visual,
        provenance.plan_sha256,
        manifest.planner.context,
        manifest.planner.reference_identities,
    )
    source = _load_image_artifact(resolved, visual.source, pixel_bound=_configured_max_image_pixels)
    candidate = _load_image_artifact(
        resolved, visual.candidate, pixel_bound=_configured_max_image_pixels
    )
    if source.descriptor.sha256 != provenance.source_sha256:
        raise R1ManifestError("visual replay source does not match the frozen plan")
    references = tuple(
        VerificationReference(
            reference_id=item.reference_id,
            image=_load_image_artifact(
                resolved, item.image, pixel_bound=_configured_max_image_pixels
            ),
            role_description=item.role_description,
            requirement_ids=item.requirement_ids,
            preservation_ids=item.preservation_ids,
        )
        for item in visual.references
    )
    request = VisualVerificationRequest(
        request_id=visual.request_id,
        original_prompt=visual.original_prompt,
        requirements=visual.requirements,
        preservation_goals=visual.preservation_goals,
        applicable_knowledge=deep_thaw(visual.applicable_knowledge),
        region_scope_summary=deep_thaw(visual.region_scope_summary),
        source=source,
        candidate=candidate,
        references=references,
        planner_provider_id=visual.planner_provider_id,
        planner_model_id=visual.planner_model_id,
    )
    verifier = _replay_verifier(resolved)
    try:
        report = import_reviewed_luna_replay(
            verifier=verifier, request=request, replay=visual.replay
        )
    except Exception as error:
        raise R1ManifestError("reviewed visual replay is invalid") from error
    return VerifiedReplayResult(verification_count=1, luna_replay_count=1, plan=plan, report=report)


def _load_manifest(
    resolved: object,
    path: str | Path,
    model: type[EditorLiveSmokeManifest] | type[VerifyReplayManifest],
) -> EditorLiveSmokeManifest | VerifyReplayManifest:
    try:
        raw = _read_bounded_regular_file(
            resolved,
            path,
            max_bytes=MAX_MANIFEST_BYTES,
        )
        value: object = loads_bounded(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, max_depth=MAX_STORED_JSON_DEPTH
        )
        return model.model_validate(value)
    except (OSError, ProjectPathError, UnicodeDecodeError, ValueError) as error:
        raise R1ManifestError("command manifest is invalid") from error


def _load_image_artifact(
    resolved: object,
    artifact: RunImageArtifact,
    *,
    pixel_bound: Callable[[object], int],
) -> ImagePayload:
    """Load one run image; ``pixel_bound`` selects the consuming service's bound."""

    try:
        descriptor = artifact.descriptor
        data = _read_bounded_regular_file(
            resolved,
            artifact.path,
            max_bytes=descriptor.byte_count,
            exact_bytes=descriptor.byte_count,
        )
        validate_encoded_image_header(
            data,
            expected_sha256=descriptor.sha256,
            expected_width=descriptor.size.width,
            expected_height=descriptor.size.height,
            expected_media_type=descriptor.media_type.value,
            max_image_pixels=pixel_bound(resolved),
        )
        return ImagePayload(descriptor=artifact.descriptor, data=data)
    except (OSError, ProjectPathError, ValueError) as error:
        raise R1ManifestError("replay image artifact is invalid") from error


def _read_bounded_regular_file(
    resolved: object,
    path: str | Path,
    *,
    max_bytes: int,
    exact_bytes: int | None = None,
) -> bytes:
    """Read once from a stable regular-file handle under the configured output root."""

    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("file byte limit is invalid")
    if exact_bytes is not None and (
        type(exact_bytes) is not int or exact_bytes < 0 or exact_bytes > max_bytes
    ):
        raise ValueError("exact file byte count is invalid")
    root = _project_root(resolved)
    supplied = Path(root, path)
    candidate = resolve_managed_output_path(resolved, path)
    if supplied.is_symlink():
        raise ValueError("artifact symlink is invalid")
    with candidate.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_size > max_bytes:
            raise ValueError("artifact file is invalid")
        if exact_bytes is not None and opened.st_size != exact_bytes:
            raise ValueError("artifact size does not match its descriptor")
        current = resolve_managed_output_path(resolved, path)
        current_stat = current.stat()
        if (current_stat.st_dev, current_stat.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError("artifact path changed during validation")
        data = stream.read(max_bytes + 1)
        after = os.fstat(stream.fileno())
    if len(data) > max_bytes or after.st_size != opened.st_size:
        raise ValueError("artifact changed during bounded read")
    if exact_bytes is not None and len(data) != exact_bytes:
        raise ValueError("artifact bytes do not match its descriptor")
    final = resolve_managed_output_path(resolved, path)
    final_stat = final.stat()
    if (final_stat.st_dev, final_stat.st_ino) != (opened.st_dev, opened.st_ino):
        raise ValueError("artifact path changed during validation")
    return data


def _validate_visual_plan_binding(
    plan: AuditPlan,
    visual: VisualReplayArtifact,
    plan_sha256: str,
    context: AuditPlanValidationContext,
    reference_identities: tuple[ReplayReferenceIdentity, ...],
) -> None:
    """Require every visual obligation to be derivable from one reviewed plan."""

    if plan.recommendation is not Recommendation.EDIT:
        raise R1ManifestError("visual replay requires an edit-authorizing frozen plan")
    if visual.request_id != f"edit-{plan_sha256[:24]}":
        raise R1ManifestError("visual replay request identity does not match the frozen plan")

    expected_requirements = tuple(
        (
            item.id,
            item.text,
            True,
            item.status is not RequirementStatus.NOT_APPLICABLE,
        )
        for item in plan.requirements
    )
    actual_requirements = tuple(
        (item.requirement_id, item.text, item.mandatory, item.applicable)
        for item in visual.requirements
    )
    if actual_requirements != expected_requirements:
        raise R1ManifestError("visual replay requirements do not match the frozen plan")

    preservation_texts = tuple(
        dict.fromkeys(text for edit in plan.edits for text in edit.preserve_content)
    )
    preservation_ids = {
        text: f"preserve-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:24]}"
        for text in preservation_texts
    }
    expected_preservations = tuple(
        (preservation_ids[text], text, True) for text in preservation_texts
    )
    actual_preservations = tuple(
        (item.preservation_id, item.text, item.mandatory) for item in visual.preservation_goals
    )
    if actual_preservations != expected_preservations:
        raise R1ManifestError("visual replay preservation goals do not match the frozen plan")

    ordered_reference_ids = tuple(
        dict.fromkeys(reference_id for edit in plan.edits for reference_id in edit.reference_ids)
    )
    references_by_id = {item.reference_id: item for item in visual.references}
    reference_sha256 = {item.reference_id: item.sha256 for item in reference_identities}
    reference_roles = {item.reference_id: item.role_description for item in reference_identities}
    if tuple(item.reference_id for item in visual.references) != ordered_reference_ids:
        raise R1ManifestError("visual replay references do not match the frozen plan")
    for reference_id in ordered_reference_ids:
        reference = references_by_id[reference_id]
        expected_requirement_ids = tuple(
            item.id
            for item in plan.requirements
            if item.id
            in {
                requirement_id
                for edit in plan.edits
                if reference_id in edit.reference_ids
                for requirement_id in edit.requirement_ids
            }
            and item.id in context.reference_requirement_allowlist.get(reference_id, frozenset())
        )
        # AuditPlan does not carry a reference-to-preservation authority edge.
        # Co-occurrence in one edit cannot authorize that semantic assignment.
        expected_preservation_ids: tuple[str, ...] = ()
        if (
            reference.image.descriptor.sha256 != reference_sha256[reference_id]
            or reference.role_description != reference_roles[reference_id]
            or reference.requirement_ids != expected_requirement_ids
            or reference.preservation_ids != expected_preservation_ids
        ):
            raise R1ManifestError(
                "visual replay reference assignments do not match the frozen plan"
            )

    expected_knowledge = {
        item.record_id: {
            "applicability": item.applicability.value,
            "reason": item.reason,
        }
        for item in plan.knowledge_decisions
        if item.applicability is KnowledgeApplicability.APPLIED
    }
    if deep_thaw(visual.applicable_knowledge) != expected_knowledge:
        raise R1ManifestError("visual replay knowledge does not match the frozen plan")

    support_kind = {
        RegionKind.EXISTING: "visible",
        RegionKind.HOST_SUBREGION: "host_subregion",
        RegionKind.PLACEMENT: "placement",
        RegionKind.GLOBAL: "global",
    }
    expected_regions = {
        region.id: {
            "support_kind": support_kind[region.kind],
            "description": region.purpose,
            "requirement_ids": list(
                dict.fromkeys(
                    requirement_id
                    for edit in plan.edits
                    if region.id in edit.region_ids
                    for requirement_id in edit.requirement_ids
                )
            ),
            "edit_ids": [edit.id for edit in plan.edits if region.id in edit.region_ids],
        }
        for region in plan.regions
    }
    if deep_thaw(visual.region_scope_summary) != expected_regions:
        raise R1ManifestError("visual replay regions do not match the frozen plan")


def _editor_max_image_pixels(resolved: object) -> int:
    """The selected local editor's request-image pixel bound (R2 P4a R4).

    ``editor-live-smoke`` sends the source to that editor, so the correction service's
    bound neither applies nor needs to exist (a standalone editor profile has none).
    """

    settings = getattr(resolved, "settings", None)
    local = getattr(getattr(settings, "editor", None), "local", None)
    value = getattr(local, "max_image_pixels", None)
    if type(value) is not int or value < 1:
        raise ValueError("editor image pixel bound is unavailable")
    return value


def _configured_max_image_pixels(resolved: object) -> int:
    settings = getattr(resolved, "settings", None)
    correction = getattr(settings, "correction", None)
    service = getattr(correction, "service", None)
    value = getattr(service, "max_image_pixels", None)
    if type(value) is not int or value < 1:
        raise ValueError("correction image pixel bound is unavailable")
    return value


def _project_root(resolved: object) -> Path:
    paths = getattr(resolved, "project_paths", None)
    root = getattr(paths, "root", None)
    if not isinstance(root, Path):
        raise R1ManifestError("resolved project paths are invalid")
    return root


def _managed_path(resolved: object, name: str) -> Path:
    managed_paths = getattr(resolved, "managed_paths", None)
    if not isinstance(managed_paths, Mapping):
        raise R1ManifestError("resolved managed paths are invalid")
    value = managed_paths.get(name)
    if not isinstance(value, Path):
        raise R1ManifestError("resolved managed path is invalid")
    return value


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


async def _disabled_transport(_: VisualVerifierCall) -> object:
    raise RuntimeError("reviewed replay must not call a live verifier")


def _replay_verifier(resolved: object) -> VisualVerifier:
    settings = getattr(resolved, "settings", None)
    vision = getattr(settings, "vision", None)
    paths = getattr(resolved, "project_paths", None)
    root = getattr(paths, "root", None)
    verification_settings = getattr(settings, "verification", None)
    if vision is None or verification_settings is None or not isinstance(root, Path):
        raise R1ManifestError("visual replay runtime settings are invalid")
    try:
        verifier_settings = VisualVerifierSettings(
            independence_scope=verification_settings.independence_scope,
            verifier_model_id=vision.model_alias,
            # Reviewed replays are bound to the V06 prompt hash by contract.
            protocol="full_payload_v06",
            timeout_seconds=vision.request_timeout_seconds,
            max_response_bytes=vision.max_response_bytes,
            max_image_bytes=vision.max_image_bytes,
            max_total_image_bytes=vision.max_total_image_bytes,
        )
        return VisualVerifier(root, verifier_settings, _disabled_transport)
    except (AttributeError, TypeError, ValueError) as error:
        raise R1ManifestError("visual replay runtime settings are invalid") from error
