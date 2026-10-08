"""Typed model-package identity, registry, and fail-closed preflight."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from .config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REPOSITORY,
    FLUX2_KLEIN_REVISION,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY,
    FLUX2_KLEIN_TEXT_ENCODER_REVISION,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
    FLUX2_KLEIN_TRANSFORMER_REPOSITORY,
    FLUX2_KLEIN_TRANSFORMER_REVISION,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,127}$")
_REPOSITORY = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,95})/[A-Za-z0-9](?:[A-Za-z0-9._-]{0,95})$"
)
# Artifact-bound tensor contract: the BFL FLUX.2 Klein 4B GGUF remapped by the pinned
# WeeLLM ``Flux2KeyMap`` covers exactly this many Diffusers transformer tensors. v1 named
# the retired project-side ``time_in`` alias bridge; v2 names the pinned key map (R2 WP3).
FLUX2_TRANSFORMER_TENSOR_COUNT = 169
FLUX2_TRANSFORMER_CONTRACT = (
    "flux2-klein-4b-distilled-diffusers-0.41.0.dev0-transformer-169-bfl-weellm-flux2keymap-v2"
)


class EditorModelPackageError(ValueError):
    """Invalid descriptor, registry entry, or package preflight result."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ModelFamily(StrEnum):
    FLUX2 = "flux2"
    QWEN_IMAGE = "qwen_image"


class ModelVariant(StrEnum):
    FLUX2_KLEIN_4B_DISTILLED = "flux2_klein_4b_distilled"
    FLUX2_KLEIN_4B_BASE = "flux2_klein_4b_base"
    FLUX2_KLEIN_9B_DISTILLED = "flux2_klein_9b_distilled"
    FLUX2_KLEIN_9B_BASE = "flux2_klein_9b_base"
    QWEN_IMAGE = "qwen_image"
    QWEN_IMAGE_2_1 = "qwen_image_2_1"


class EditorTask(StrEnum):
    GENERATION = "generation"
    INSTRUCTION_EDIT = "instruction_edit"
    EDIT_PLUS = "edit_plus"
    NATIVE_MASK_EDIT = "native_mask_edit"
    REFERENCE_EDIT = "reference_edit"


class PackageLayout(StrEnum):
    COMPLETE_DIFFUSERS_SNAPSHOT = "complete_diffusers_snapshot"
    ARCHITECTURE_COMPONENTS = "architecture_components"


class WeightFormat(StrEnum):
    SAFETENSORS = "safetensors"
    GGUF = "gguf"


class Quantization(StrEnum):
    NONE = "none"
    BFLOAT16 = "bfloat16"
    FLOAT16 = "float16"
    FLOAT32 = "float32"
    Q4_K_M = "q4_k_m"
    Q5_K_M = "q5_k_m"


class KeyConvention(StrEnum):
    DIFFUSERS = "diffusers"
    BFL_FLUX2 = "bfl_flux2"
    HUGGING_FACE_GGUF = "hugging_face_gguf"
    COMFYUI = "comfyui"


class CompanionRole(StrEnum):
    PIPELINE_INDEX = "pipeline_index"
    MODEL_CONFIGS = "model_configs"
    PROCESSOR = "processor"
    TOKENIZER = "tokenizer"
    TRANSFORMER = "transformer"
    TEXT_ENCODER = "text_encoder"
    VAE = "vae"
    SCHEDULER = "scheduler"


class ArtifactKind(StrEnum):
    SNAPSHOT = "snapshot"
    COMPONENT_CLOSURE = "component_closure"
    TRANSFORMER = "transformer"
    TEXT_ENCODER = "text_encoder"
    VAE = "vae"


class ImplementationStatus(StrEnum):
    IMPLEMENTED = "implemented"
    UNSUPPORTED = "unsupported"


class QualificationStatus(StrEnum):
    EVIDENCE_BOUND = "evidence_bound"
    RELEASE_QUALIFIED = "release_qualified"
    NOT_APPLICABLE = "not_applicable"
    NOT_LIVE_QUALIFIED = "not_live_qualified"


class PreflightStatus(StrEnum):
    READY = "ready"
    UNSUPPORTED = "unsupported"
    REJECTED = "rejected"


class PreflightCode(StrEnum):
    READY = "ready"
    UNSUPPORTED_COMBINATION = "unsupported_combination"
    IDENTITY_MISMATCH = "identity_mismatch"
    LAYOUT_FORMAT_UNSUPPORTED = "layout_format_unsupported"
    MISSING_ARTIFACT = "missing_artifact"
    EXTRA_ARTIFACT = "extra_artifact"
    ARTIFACT_IDENTITY_MISMATCH = "artifact_identity_mismatch"
    MISSING_COMPANION = "missing_companion"
    EXTRA_COMPANION = "extra_companion"
    KEY_METADATA_MISSING = "key_metadata_missing"
    KEY_CONTRACT_MISMATCH = "key_contract_mismatch"
    MISSING_KEY = "missing_key"
    EXTRA_KEY = "extra_key"
    KEY_SHAPE_MISMATCH = "key_shape_mismatch"
    TIED_ALIAS_VALUE_MISMATCH = "tied_alias_value_mismatch"
    TIED_ALIAS_NAN_PAYLOAD = "tied_alias_nan_payload"


_VARIANT_FAMILY = {
    ModelVariant.FLUX2_KLEIN_4B_DISTILLED: ModelFamily.FLUX2,
    ModelVariant.FLUX2_KLEIN_4B_BASE: ModelFamily.FLUX2,
    ModelVariant.FLUX2_KLEIN_9B_DISTILLED: ModelFamily.FLUX2,
    ModelVariant.FLUX2_KLEIN_9B_BASE: ModelFamily.FLUX2,
    ModelVariant.QWEN_IMAGE: ModelFamily.QWEN_IMAGE,
    ModelVariant.QWEN_IMAGE_2_1: ModelFamily.QWEN_IMAGE,
}


@dataclass(frozen=True, slots=True)
class ModelPackageIdentity:
    family: ModelFamily
    variant: ModelVariant
    task: EditorTask
    layout: PackageLayout
    primary_format: WeightFormat
    quantization_profile: str
    compute_dtype: Quantization
    source_key_convention: KeyConvention

    def __post_init__(self) -> None:
        if _VARIANT_FAMILY.get(self.variant) is not self.family:
            raise EditorModelPackageError(
                PreflightCode.IDENTITY_MISMATCH,
                "Editor model family and variant are inconsistent.",
            )
        _require_identifier(self.quantization_profile, "quantization profile")


@dataclass(frozen=True, slots=True)
class TensorContract:
    contract_id: str
    required_key_count: int

    def __post_init__(self) -> None:
        _require_identifier(self.contract_id, "tensor contract")
        if type(self.required_key_count) is not int or self.required_key_count < 1:
            raise EditorModelPackageError(
                PreflightCode.KEY_CONTRACT_MISMATCH,
                "Tensor contract key count is invalid.",
            )


@dataclass(frozen=True, slots=True)
class ArtifactSpec:
    artifact_id: str
    kind: ArtifactKind
    configured_path: str
    repository: str
    revision: str
    manifest_sha256: str
    weight_format: WeightFormat
    quantization: Quantization
    key_convention: KeyConvention
    provides: frozenset[CompanionRole]
    tensor_contract: TensorContract | None = None

    def __post_init__(self) -> None:
        _require_identifier(self.artifact_id, "artifact id")
        object.__setattr__(self, "configured_path", _normalize_relative_path(self.configured_path))
        if not _REPOSITORY.fullmatch(self.repository):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                "Artifact repository identity is invalid.",
            )
        if not _REVISION.fullmatch(self.revision) or not _SHA256.fullmatch(self.manifest_sha256):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                "Artifact immutable identity is invalid.",
            )
        if not self.provides:
            raise EditorModelPackageError(
                PreflightCode.MISSING_COMPANION,
                "Artifact must declare its provided companions.",
            )


@dataclass(frozen=True, slots=True)
class AdapterBinding:
    adapter_id: str
    runtime_revision: str
    qualification: QualificationStatus

    def __post_init__(self) -> None:
        _require_identifier(self.adapter_id, "adapter id")
        _require_identifier(self.runtime_revision, "runtime revision")
        if self.qualification is QualificationStatus.NOT_APPLICABLE:
            raise EditorModelPackageError(
                PreflightCode.UNSUPPORTED_COMBINATION,
                "Implemented adapters require a qualification status.",
            )


@dataclass(frozen=True, slots=True)
class ModelPackageDescriptor:
    schema_version: str
    package_id: str
    identity: ModelPackageIdentity
    required_companions: frozenset[CompanionRole]
    artifacts: tuple[ArtifactSpec, ...]
    implementation_status: ImplementationStatus
    adapter: AdapterBinding | None
    unsupported_reason: str | None = None

    def __post_init__(self) -> None:
        if self.schema_version != "0.1":
            raise EditorModelPackageError(
                PreflightCode.IDENTITY_MISMATCH,
                "Editor model package schema version is unsupported.",
            )
        _require_identifier(self.package_id, "package id")
        if self.implementation_status is ImplementationStatus.IMPLEMENTED and (
            not self.required_companions or not self.artifacts
        ):
            raise EditorModelPackageError(
                PreflightCode.MISSING_COMPANION,
                "Editor model package closure is empty.",
            )
        artifact_ids = [item.artifact_id for item in self.artifacts]
        paths = [item.configured_path.casefold() for item in self.artifacts]
        if len(artifact_ids) != len(set(artifact_ids)) or len(paths) != len(set(paths)):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                "Editor package artifact identities must be unique.",
            )
        if self.implementation_status is ImplementationStatus.IMPLEMENTED:
            if self.adapter is None or self.unsupported_reason is not None:
                raise EditorModelPackageError(
                    PreflightCode.UNSUPPORTED_COMBINATION,
                    "Implemented editor package binding is incomplete.",
                )
        elif self.adapter is not None or not self.unsupported_reason:
            raise EditorModelPackageError(
                PreflightCode.UNSUPPORTED_COMBINATION,
                "Unsupported editor packages cannot bind a runtime adapter.",
            )


@dataclass(frozen=True, slots=True)
class ShapeMismatch:
    key: str
    expected: tuple[int, ...]
    observed: tuple[int, ...]

    def __post_init__(self) -> None:
        dimensions = (*self.expected, *self.observed)
        if (
            not self.key
            or not self.expected
            or not self.observed
            or any(type(value) is not int or value < 1 for value in dimensions)
        ):
            raise EditorModelPackageError(
                PreflightCode.KEY_SHAPE_MISMATCH,
                "Tensor shape mismatch metadata is invalid.",
            )


@dataclass(frozen=True, slots=True)
class TensorCoverage:
    contract_id: str
    observed_key_count: int
    missing_keys: tuple[str, ...] = ()
    extra_keys: tuple[str, ...] = ()
    shape_mismatches: tuple[ShapeMismatch, ...] = ()

    def __post_init__(self) -> None:
        _require_identifier(self.contract_id, "tensor contract")
        if type(self.observed_key_count) is not int or self.observed_key_count < 0:
            raise EditorModelPackageError(
                PreflightCode.KEY_CONTRACT_MISMATCH,
                "Observed tensor key count is invalid.",
            )
        for key in (*self.missing_keys, *self.extra_keys):
            if not isinstance(key, str) or not key or len(key) > 512:
                raise EditorModelPackageError(
                    PreflightCode.KEY_CONTRACT_MISMATCH,
                    "Tensor key metadata is invalid.",
                )


@dataclass(frozen=True, slots=True)
class ArtifactObservation:
    artifact_id: str
    kind: ArtifactKind
    configured_path: str
    repository: str
    revision: str
    manifest_sha256: str
    weight_format: WeightFormat
    quantization: Quantization
    key_convention: KeyConvention
    provides: frozenset[CompanionRole]
    tensor_coverage: TensorCoverage | None = None

    def __post_init__(self) -> None:
        _require_identifier(self.artifact_id, "artifact id")
        object.__setattr__(self, "configured_path", _normalize_relative_path(self.configured_path))

    @classmethod
    def from_spec(
        cls, spec: ArtifactSpec, *, tensor_coverage: TensorCoverage | None = None
    ) -> ArtifactObservation:
        return cls(
            artifact_id=spec.artifact_id,
            kind=spec.kind,
            configured_path=spec.configured_path,
            repository=spec.repository,
            revision=spec.revision,
            manifest_sha256=spec.manifest_sha256,
            weight_format=spec.weight_format,
            quantization=spec.quantization,
            key_convention=spec.key_convention,
            provides=spec.provides,
            tensor_coverage=tensor_coverage,
        )


@dataclass(frozen=True, slots=True)
class PackageInventory:
    identity: ModelPackageIdentity
    artifacts: tuple[ArtifactObservation, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.artifacts, tuple):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                "Editor package inventory artifacts must be an immutable tuple.",
            )
        artifact_ids = [item.artifact_id for item in self.artifacts]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise EditorModelPackageError(
                PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                "Editor package inventory contains duplicate artifact identities.",
            )


@dataclass(frozen=True, slots=True)
class PackagePreflightResult:
    status: PreflightStatus
    code: PreflightCode
    package_id: str | None
    qualification: QualificationStatus
    missing: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    shape_mismatches: tuple[ShapeMismatch, ...] = ()

    @property
    def ready(self) -> bool:
        return self.status is PreflightStatus.READY

    def require_ready(self) -> None:
        if not self.ready:
            raise EditorModelPackageError(self.code, "Editor model package preflight failed.")


class EditorModelPackageRegistry:
    """Exact-identity registry; absence never implies a compatible adapter."""

    def __init__(self) -> None:
        self._descriptors: dict[ModelPackageIdentity, ModelPackageDescriptor] = {}

    def register(self, descriptor: ModelPackageDescriptor) -> None:
        if descriptor.identity in self._descriptors:
            raise EditorModelPackageError(
                PreflightCode.IDENTITY_MISMATCH,
                "Editor model package identity is already registered.",
            )
        self._descriptors[descriptor.identity] = descriptor

    def describe(self, identity: ModelPackageIdentity) -> ModelPackageDescriptor | None:
        return self._descriptors.get(identity)

    def preflight(self, inventory: PackageInventory) -> PackagePreflightResult:
        descriptor = self._descriptors.get(inventory.identity)
        if (
            descriptor is None
            or descriptor.implementation_status is ImplementationStatus.UNSUPPORTED
        ):
            return _result(
                PreflightStatus.UNSUPPORTED,
                PreflightCode.UNSUPPORTED_COMBINATION,
                descriptor,
            )
        layout_error = _layout_error(descriptor)
        if layout_error is not None:
            return _result(PreflightStatus.REJECTED, layout_error, descriptor)
        observed = {item.artifact_id: item for item in inventory.artifacts}
        expected = {item.artifact_id: item for item in descriptor.artifacts}
        missing_artifacts = tuple(sorted(expected.keys() - observed.keys()))
        extra_artifacts = tuple(sorted(observed.keys() - expected.keys()))
        if missing_artifacts:
            return _result(
                PreflightStatus.REJECTED,
                PreflightCode.MISSING_ARTIFACT,
                descriptor,
                missing=missing_artifacts,
            )
        if extra_artifacts:
            return _result(
                PreflightStatus.REJECTED,
                PreflightCode.EXTRA_ARTIFACT,
                descriptor,
                extra=extra_artifacts,
            )
        for artifact_id, spec in expected.items():
            item = observed[artifact_id]
            if _artifact_identity(item) != _artifact_identity(spec):
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
                    descriptor,
                    missing=(artifact_id,),
                )
        provided = frozenset(role for item in inventory.artifacts for role in item.provides)
        missing_companions = tuple(
            sorted(role.value for role in descriptor.required_companions - provided)
        )
        extra_companions = tuple(
            sorted(role.value for role in provided - descriptor.required_companions)
        )
        if missing_companions:
            return _result(
                PreflightStatus.REJECTED,
                PreflightCode.MISSING_COMPANION,
                descriptor,
                missing=missing_companions,
            )
        if extra_companions:
            return _result(
                PreflightStatus.REJECTED,
                PreflightCode.EXTRA_COMPANION,
                descriptor,
                extra=extra_companions,
            )
        for artifact_id, spec in expected.items():
            contract = spec.tensor_contract
            if contract is None:
                continue
            coverage = observed[artifact_id].tensor_coverage
            if coverage is None:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.KEY_METADATA_MISSING,
                    descriptor,
                    missing=(artifact_id,),
                )
            if coverage.contract_id != contract.contract_id:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.KEY_CONTRACT_MISMATCH,
                    descriptor,
                    missing=(artifact_id,),
                )
            if coverage.missing_keys:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.MISSING_KEY,
                    descriptor,
                    missing=coverage.missing_keys,
                )
            if coverage.extra_keys:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.EXTRA_KEY,
                    descriptor,
                    extra=coverage.extra_keys,
                )
            if coverage.shape_mismatches:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.KEY_SHAPE_MISMATCH,
                    descriptor,
                    shape_mismatches=coverage.shape_mismatches,
                )
            if coverage.observed_key_count != contract.required_key_count:
                return _result(
                    PreflightStatus.REJECTED,
                    PreflightCode.KEY_CONTRACT_MISMATCH,
                    descriptor,
                    missing=(artifact_id,),
                )
        assert descriptor.adapter is not None
        return PackagePreflightResult(
            status=PreflightStatus.READY,
            code=PreflightCode.READY,
            package_id=descriptor.package_id,
            qualification=descriptor.adapter.qualification,
        )


def flux2_klein_gguf_descriptor(
    *, component_path: str, transformer_path: str, text_encoder_path: str
) -> ModelPackageDescriptor:
    """Return the historical BF16-qualified GGUF artifact descriptor.

    This artifact preflight baseline is not an active request's compute identity;
    the backend configuration and qualification hash bind that separate selection.
    """

    closure = frozenset(
        {
            CompanionRole.PIPELINE_INDEX,
            CompanionRole.MODEL_CONFIGS,
            CompanionRole.TOKENIZER,
            CompanionRole.VAE,
            CompanionRole.SCHEDULER,
        }
    )
    artifacts = (
        ArtifactSpec(
            artifact_id="component_closure",
            kind=ArtifactKind.COMPONENT_CLOSURE,
            configured_path=component_path,
            repository=FLUX2_KLEIN_REPOSITORY,
            revision=FLUX2_KLEIN_REVISION,
            manifest_sha256=FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
            weight_format=WeightFormat.SAFETENSORS,
            quantization=Quantization.NONE,
            key_convention=KeyConvention.DIFFUSERS,
            provides=closure,
        ),
        ArtifactSpec(
            artifact_id="transformer",
            kind=ArtifactKind.TRANSFORMER,
            configured_path=transformer_path,
            repository=FLUX2_KLEIN_TRANSFORMER_REPOSITORY,
            revision=FLUX2_KLEIN_TRANSFORMER_REVISION,
            manifest_sha256=FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
            weight_format=WeightFormat.GGUF,
            quantization=Quantization.Q4_K_M,
            key_convention=KeyConvention.BFL_FLUX2,
            provides=frozenset({CompanionRole.TRANSFORMER}),
            tensor_contract=TensorContract(
                FLUX2_TRANSFORMER_CONTRACT, FLUX2_TRANSFORMER_TENSOR_COUNT
            ),
        ),
        ArtifactSpec(
            artifact_id="text_encoder",
            kind=ArtifactKind.TEXT_ENCODER,
            configured_path=text_encoder_path,
            repository=FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY,
            revision=FLUX2_KLEIN_TEXT_ENCODER_REVISION,
            manifest_sha256=FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
            weight_format=WeightFormat.GGUF,
            quantization=Quantization.Q5_K_M,
            key_convention=KeyConvention.HUGGING_FACE_GGUF,
            provides=frozenset({CompanionRole.TEXT_ENCODER}),
        ),
    )
    return ModelPackageDescriptor(
        schema_version="0.1",
        package_id="flux2-klein-4b-distilled-native-mask-gguf-v1",
        identity=ModelPackageIdentity(
            family=ModelFamily.FLUX2,
            variant=ModelVariant.FLUX2_KLEIN_4B_DISTILLED,
            task=EditorTask.NATIVE_MASK_EDIT,
            layout=PackageLayout.ARCHITECTURE_COMPONENTS,
            primary_format=WeightFormat.GGUF,
            quantization_profile="transformer-q4-k-m-text-encoder-q5-k-m",
            compute_dtype=Quantization.BFLOAT16,
            source_key_convention=KeyConvention.BFL_FLUX2,
        ),
        required_companions=frozenset(
            {*closure, CompanionRole.TRANSFORMER, CompanionRole.TEXT_ENCODER}
        ),
        artifacts=artifacts,
        implementation_status=ImplementationStatus.IMPLEMENTED,
        adapter=AdapterBinding(
            adapter_id="flux2_klein_native_mask",
            runtime_revision="weellm-0.1.0-f9330d1edf9c-diffusers-0.41.0.dev0-e0118ade2f60",
            qualification=QualificationStatus.EVIDENCE_BOUND,
        ),
    )


def current_flux2_klein_inventory(
    descriptor: ModelPackageDescriptor,
) -> PackageInventory:
    """Bind the hash-verified current bundle to its reviewed tensor contract."""

    observations = []
    for spec in descriptor.artifacts:
        coverage = None
        if spec.tensor_contract is not None:
            coverage = TensorCoverage(
                contract_id=spec.tensor_contract.contract_id,
                observed_key_count=spec.tensor_contract.required_key_count,
            )
        observations.append(ArtifactObservation.from_spec(spec, tensor_coverage=coverage))
    return PackageInventory(identity=descriptor.identity, artifacts=tuple(observations))


def current_editor_model_package_registry(
    *, component_path: str, transformer_path: str, text_encoder_path: str
) -> EditorModelPackageRegistry:
    registry = EditorModelPackageRegistry()
    descriptors = (
        flux2_klein_gguf_descriptor(
            component_path=component_path,
            transformer_path=transformer_path,
            text_encoder_path=text_encoder_path,
        ),
        *schema_only_editor_model_packages(),
    )
    for descriptor in descriptors:
        registry.register(descriptor)
    return registry


def schema_only_editor_model_packages() -> tuple[ModelPackageDescriptor, ...]:
    """Known FLUX.2/Qwen Image identities without implemented runtime adapters."""

    identities = (
        (
            "flux2-klein-4b-distilled-generation-components",
            ModelPackageIdentity(
                family=ModelFamily.FLUX2,
                variant=ModelVariant.FLUX2_KLEIN_4B_DISTILLED,
                task=EditorTask.GENERATION,
                layout=PackageLayout.ARCHITECTURE_COMPONENTS,
                primary_format=WeightFormat.SAFETENSORS,
                quantization_profile="bfloat16",
                compute_dtype=Quantization.BFLOAT16,
                source_key_convention=KeyConvention.COMFYUI,
            ),
        ),
        *(
            (
                f"{variant.value}-generation-components",
                ModelPackageIdentity(
                    family=ModelFamily.FLUX2,
                    variant=variant,
                    task=EditorTask.GENERATION,
                    layout=PackageLayout.ARCHITECTURE_COMPONENTS,
                    primary_format=WeightFormat.SAFETENSORS,
                    quantization_profile="bfloat16",
                    compute_dtype=Quantization.BFLOAT16,
                    source_key_convention=KeyConvention.COMFYUI,
                ),
            )
            for variant in (
                ModelVariant.FLUX2_KLEIN_4B_BASE,
                ModelVariant.FLUX2_KLEIN_9B_DISTILLED,
                ModelVariant.FLUX2_KLEIN_9B_BASE,
            )
        ),
        *(
            (
                f"qwen-image-{task.value}-diffusers",
                ModelPackageIdentity(
                    family=ModelFamily.QWEN_IMAGE,
                    variant=ModelVariant.QWEN_IMAGE,
                    task=task,
                    layout=PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT,
                    primary_format=WeightFormat.SAFETENSORS,
                    quantization_profile="bfloat16",
                    compute_dtype=Quantization.BFLOAT16,
                    source_key_convention=KeyConvention.DIFFUSERS,
                ),
            )
            for task in EditorTask
        ),
    )
    return tuple(
        unsupported_descriptor(
            identity,
            package_id=package_id,
            reason="No source-verified runtime adapter is registered for this exact identity.",
        )
        for package_id, identity in identities
    )


def preflight_verified_flux2_klein_bundle(
    project_root: Path,
    component_path: Path,
    transformer_path: Path,
    text_encoder_path: Path,
) -> PackagePreflightResult:
    """Check artifact closure against the historical descriptor, not request compute."""

    configured = tuple(
        _project_relative(project_root, path)
        for path in (component_path, transformer_path, text_encoder_path)
    )
    descriptor = flux2_klein_gguf_descriptor(
        component_path=configured[0],
        transformer_path=configured[1],
        text_encoder_path=configured[2],
    )
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)
    result = registry.preflight(current_flux2_klein_inventory(descriptor))
    result.require_ready()
    return result


def unsupported_descriptor(
    identity: ModelPackageIdentity, *, package_id: str, reason: str
) -> ModelPackageDescriptor:
    """Create an explicit schema-only entry that can never bind compute."""

    return ModelPackageDescriptor(
        schema_version="0.1",
        package_id=package_id,
        identity=identity,
        required_companions=frozenset(),
        artifacts=(),
        implementation_status=ImplementationStatus.UNSUPPORTED,
        adapter=None,
        unsupported_reason=reason,
    )


def _layout_error(descriptor: ModelPackageDescriptor) -> PreflightCode | None:
    identity = descriptor.identity
    if identity.layout is PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT:
        if (
            identity.primary_format is not WeightFormat.SAFETENSORS
            or len(descriptor.artifacts) != 1
            or descriptor.artifacts[0].kind is not ArtifactKind.SNAPSHOT
        ):
            return PreflightCode.LAYOUT_FORMAT_UNSUPPORTED
    else:
        if any(item.kind is ArtifactKind.SNAPSHOT for item in descriptor.artifacts):
            return PreflightCode.LAYOUT_FORMAT_UNSUPPORTED
        if not any(item.weight_format is identity.primary_format for item in descriptor.artifacts):
            return PreflightCode.LAYOUT_FORMAT_UNSUPPORTED
    return None


def _artifact_identity(item: ArtifactSpec | ArtifactObservation) -> tuple[object, ...]:
    return (
        item.kind,
        item.configured_path,
        item.repository,
        item.revision,
        item.manifest_sha256,
        item.weight_format,
        item.quantization,
        item.key_convention,
        item.provides,
    )


def _result(
    status: PreflightStatus,
    code: PreflightCode,
    descriptor: ModelPackageDescriptor | None,
    *,
    missing: tuple[str, ...] = (),
    extra: tuple[str, ...] = (),
    shape_mismatches: tuple[ShapeMismatch, ...] = (),
) -> PackagePreflightResult:
    qualification = (
        descriptor.adapter.qualification
        if descriptor is not None and descriptor.adapter is not None
        else QualificationStatus.NOT_APPLICABLE
    )
    return PackagePreflightResult(
        status=status,
        code=code,
        package_id=descriptor.package_id if descriptor is not None else None,
        qualification=qualification,
        missing=missing,
        extra=extra,
        shape_mismatches=shape_mismatches,
    )


def _normalize_relative_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\x00" in value:
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
            "Editor package path is invalid.",
        )
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        path.is_absolute()
        or re.match(r"^[A-Za-z]:", normalized)
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
            "Editor package path must be project-relative.",
        )
    return path.as_posix()


def _project_relative(project_root: Path, path: Path) -> str:
    root = project_root.resolve(strict=True)
    resolved = path.resolve(strict=True)
    try:
        relative = resolved.relative_to(root)
    except ValueError as error:
        raise EditorModelPackageError(
            PreflightCode.ARTIFACT_IDENTITY_MISMATCH,
            "Verified editor package path escaped the project root.",
        ) from error
    return _normalize_relative_path(relative.as_posix())


def _require_identifier(value: str, label: str) -> None:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise EditorModelPackageError(
            PreflightCode.IDENTITY_MISMATCH,
            f"Editor model package {label} is invalid.",
        )
