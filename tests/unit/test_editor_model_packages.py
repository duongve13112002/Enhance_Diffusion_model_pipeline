"""CPU-only contracts for editor model-package identity and preflight."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
)
from image_correction.editor_model_packages import (
    AdapterBinding,
    ArtifactKind,
    ArtifactObservation,
    ArtifactSpec,
    CompanionRole,
    EditorModelPackageError,
    EditorModelPackageRegistry,
    EditorTask,
    ImplementationStatus,
    KeyConvention,
    ModelFamily,
    ModelPackageDescriptor,
    ModelPackageIdentity,
    ModelVariant,
    PackageInventory,
    PackageLayout,
    PreflightCode,
    PreflightStatus,
    QualificationStatus,
    Quantization,
    ShapeMismatch,
    TensorContract,
    TensorCoverage,
    WeightFormat,
    current_editor_model_package_registry,
    current_flux2_klein_inventory,
    flux2_klein_gguf_descriptor,
    preflight_verified_flux2_klein_bundle,
    unsupported_descriptor,
)
from image_correction.flux2_editor import FLUX2_RUNTIME_REVISION

_REVISION = "1" * 40
_MANIFEST = "2" * 64
_ALL_COMPANIONS = frozenset(CompanionRole)


def _identity(
    *,
    family: ModelFamily = ModelFamily.FLUX2,
    variant: ModelVariant = ModelVariant.FLUX2_KLEIN_4B_BASE,
    task: EditorTask = EditorTask.GENERATION,
    layout: PackageLayout = PackageLayout.ARCHITECTURE_COMPONENTS,
    primary_format: WeightFormat = WeightFormat.SAFETENSORS,
    quantization_profile: str = "bfloat16",
    key_convention: KeyConvention = KeyConvention.DIFFUSERS,
) -> ModelPackageIdentity:
    return ModelPackageIdentity(
        family=family,
        variant=variant,
        task=task,
        layout=layout,
        primary_format=primary_format,
        quantization_profile=quantization_profile,
        compute_dtype=Quantization.BFLOAT16,
        source_key_convention=key_convention,
    )


def _artifact(
    *,
    artifact_id: str = "snapshot",
    kind: ArtifactKind = ArtifactKind.SNAPSHOT,
    path: str = "models/editors/package",
    weight_format: WeightFormat = WeightFormat.SAFETENSORS,
    quantization: Quantization = Quantization.BFLOAT16,
    convention: KeyConvention = KeyConvention.DIFFUSERS,
    provides: frozenset[CompanionRole] = _ALL_COMPANIONS,
    contract: TensorContract | None = None,
) -> ArtifactSpec:
    return ArtifactSpec(
        artifact_id=artifact_id,
        kind=kind,
        configured_path=path,
        repository="owner/model",
        revision=_REVISION,
        manifest_sha256=_MANIFEST,
        weight_format=weight_format,
        quantization=quantization,
        key_convention=convention,
        provides=provides,
        tensor_contract=contract,
    )


def _implemented(
    identity: ModelPackageIdentity,
    artifacts: tuple[ArtifactSpec, ...],
    *,
    required: frozenset[CompanionRole] = _ALL_COMPANIONS,
) -> ModelPackageDescriptor:
    return ModelPackageDescriptor(
        schema_version="0.1",
        package_id="synthetic-package",
        identity=identity,
        required_companions=required,
        artifacts=artifacts,
        implementation_status=ImplementationStatus.IMPLEMENTED,
        adapter=AdapterBinding(
            adapter_id="synthetic_adapter",
            runtime_revision="synthetic-runtime-v1",
            qualification=QualificationStatus.EVIDENCE_BOUND,
        ),
    )


def _preflight(
    descriptor: ModelPackageDescriptor,
    observations: tuple[ArtifactObservation, ...] | None = None,
):
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)
    inventory = PackageInventory(
        identity=descriptor.identity,
        artifacts=(
            observations
            if observations is not None
            else tuple(ArtifactObservation.from_spec(item) for item in descriptor.artifacts)
        ),
    )
    return registry.preflight(inventory)


def test_current_flux2_klein_registration_binds_exact_manifests_and_adapter() -> None:
    descriptor = flux2_klein_gguf_descriptor(
        component_path="models/editors/flux/components",
        transformer_path="models/editors/flux/transformer/model.gguf",
        text_encoder_path="models/editors/flux/text_encoder/model.gguf",
    )
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)

    result = registry.preflight(current_flux2_klein_inventory(descriptor))

    assert result.ready
    assert result.qualification is QualificationStatus.EVIDENCE_BOUND
    assert descriptor.identity == ModelPackageIdentity(
        family=ModelFamily.FLUX2,
        variant=ModelVariant.FLUX2_KLEIN_4B_DISTILLED,
        task=EditorTask.NATIVE_MASK_EDIT,
        layout=PackageLayout.ARCHITECTURE_COMPONENTS,
        primary_format=WeightFormat.GGUF,
        quantization_profile="transformer-q4-k-m-text-encoder-q5-k-m",
        compute_dtype=Quantization.BFLOAT16,
        source_key_convention=KeyConvention.BFL_FLUX2,
    )
    assert descriptor.adapter is not None
    assert descriptor.adapter.adapter_id == "flux2_klein_native_mask"
    assert descriptor.adapter.runtime_revision == FLUX2_RUNTIME_REVISION
    assert {item.manifest_sha256 for item in descriptor.artifacts} == {
        FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
        FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256,
        FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256,
    }
    transformer = next(item for item in descriptor.artifacts if item.artifact_id == "transformer")
    assert transformer.quantization is Quantization.Q4_K_M
    assert transformer.tensor_contract == TensorContract(
        "flux2-klein-4b-distilled-diffusers-0.41.0.dev0-transformer-169-bfl-weellm-flux2keymap-v2",
        169,
    )


def test_verified_flux_bundle_preflight_accepts_only_project_local_paths(
    project_tmp: Path,
) -> None:
    root = project_tmp / "root"
    components = root / "models" / "flux" / "components"
    transformer = root / "models" / "flux" / "transformer.bin"
    text_encoder = root / "models" / "flux" / "text-encoder.bin"
    components.mkdir(parents=True)
    transformer.write_bytes(b"fixture")
    text_encoder.write_bytes(b"fixture")

    result = preflight_verified_flux2_klein_bundle(root, components, transformer, text_encoder)

    assert result.ready
    outside = project_tmp / "outside.bin"
    outside.write_bytes(b"fixture")
    with pytest.raises(EditorModelPackageError):
        preflight_verified_flux2_klein_bundle(root, components, transformer, outside)


@pytest.mark.parametrize(
    "identity",
    [
        _identity(task=EditorTask.INSTRUCTION_EDIT),
        _identity(variant=ModelVariant.FLUX2_KLEIN_9B_BASE),
        _identity(primary_format=WeightFormat.GGUF, quantization_profile="q4-k-m"),
        _identity(
            family=ModelFamily.QWEN_IMAGE,
            variant=ModelVariant.QWEN_IMAGE,
            task=EditorTask.EDIT_PLUS,
        ),
    ],
)
def test_unregistered_family_variant_task_format_and_quantization_are_unsupported(
    identity: ModelPackageIdentity,
) -> None:
    registry = EditorModelPackageRegistry()
    current = flux2_klein_gguf_descriptor(
        component_path="models/flux/components",
        transformer_path="models/flux/transformer.bin",
        text_encoder_path="models/flux/text.bin",
    )
    registry.register(current)

    result = registry.preflight(PackageInventory(identity=identity, artifacts=()))

    assert result.status is PreflightStatus.UNSUPPORTED
    assert result.code is PreflightCode.UNSUPPORTED_COMBINATION
    assert result.qualification is QualificationStatus.NOT_APPLICABLE


def test_qwen_image_schema_entry_is_explicitly_unsupported_and_has_no_adapter() -> None:
    descriptor = unsupported_descriptor(
        _identity(
            family=ModelFamily.QWEN_IMAGE,
            variant=ModelVariant.QWEN_IMAGE,
            task=EditorTask.NATIVE_MASK_EDIT,
            layout=PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT,
        ),
        package_id="qwen-image-inpaint-schema-only",
        reason="No Qwen Image inpaint adapter is implemented.",
    )
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)

    result = registry.preflight(PackageInventory(descriptor.identity, ()))

    assert descriptor.adapter is None
    assert result.status is PreflightStatus.UNSUPPORTED
    assert result.code is PreflightCode.UNSUPPORTED_COMBINATION


def test_current_registry_lists_known_qwen_tasks_without_runtime_capability() -> None:
    registry = current_editor_model_package_registry(
        component_path="models/flux/components",
        transformer_path="models/flux/transformer.gguf",
        text_encoder_path="models/flux/text-encoder.gguf",
    )

    for task in EditorTask:
        identity = _identity(
            family=ModelFamily.QWEN_IMAGE,
            variant=ModelVariant.QWEN_IMAGE,
            task=task,
            layout=PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT,
        )
        descriptor = registry.describe(identity)
        assert descriptor is not None
        assert descriptor.implementation_status is ImplementationStatus.UNSUPPORTED
        assert descriptor.adapter is None
        result = registry.preflight(PackageInventory(identity, ()))
        assert result.status is PreflightStatus.UNSUPPORTED
        assert result.package_id == descriptor.package_id


def test_complete_diffusers_snapshot_and_component_layouts_preflight_independently() -> None:
    snapshot_identity = _identity(
        family=ModelFamily.QWEN_IMAGE,
        variant=ModelVariant.QWEN_IMAGE,
        task=EditorTask.INSTRUCTION_EDIT,
        layout=PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT,
    )
    snapshot = _implemented(snapshot_identity, (_artifact(),))
    safetensors_components = _implemented(
        _identity(),
        (
            _artifact(
                artifact_id="closure",
                kind=ArtifactKind.COMPONENT_CLOSURE,
                provides=_ALL_COMPANIONS - {CompanionRole.TRANSFORMER},
            ),
            _artifact(
                artifact_id="transformer",
                kind=ArtifactKind.TRANSFORMER,
                path="models/editors/package/transformer.weights",
                provides=frozenset({CompanionRole.TRANSFORMER}),
            ),
        ),
    )

    assert _preflight(snapshot).ready
    assert _preflight(safetensors_components).ready
    assert (
        flux2_klein_gguf_descriptor(
            component_path="models/flux/components",
            transformer_path="models/flux/transformer.weights",
            text_encoder_path="models/flux/text-encoder.weights",
        ).identity.primary_format
        is WeightFormat.GGUF
    )


def test_pipeline_level_gguf_snapshot_is_rejected_without_loader_inference() -> None:
    identity = _identity(
        layout=PackageLayout.COMPLETE_DIFFUSERS_SNAPSHOT,
        primary_format=WeightFormat.GGUF,
        quantization_profile="q4-k-m",
        key_convention=KeyConvention.BFL_FLUX2,
    )
    descriptor = _implemented(
        identity,
        (
            _artifact(
                weight_format=WeightFormat.GGUF,
                quantization=Quantization.Q4_K_M,
                convention=KeyConvention.BFL_FLUX2,
            ),
        ),
    )

    result = _preflight(descriptor)

    assert result.code is PreflightCode.LAYOUT_FORMAT_UNSUPPORTED


def test_component_layout_requires_an_explicit_primary_format_component() -> None:
    identity = _identity(
        primary_format=WeightFormat.GGUF,
        quantization_profile="q4-k-m",
    )
    descriptor = _implemented(
        identity,
        (_artifact(kind=ArtifactKind.COMPONENT_CLOSURE),),
    )

    assert _preflight(descriptor).code is PreflightCode.LAYOUT_FORMAT_UNSUPPORTED


def test_required_companion_closure_rejects_missing_and_extra_roles() -> None:
    missing = _implemented(
        _identity(),
        (
            _artifact(
                kind=ArtifactKind.COMPONENT_CLOSURE,
                provides=_ALL_COMPANIONS - {CompanionRole.PROCESSOR},
            ),
        ),
    )
    extra = _implemented(
        _identity(),
        (_artifact(kind=ArtifactKind.COMPONENT_CLOSURE),),
        required=_ALL_COMPANIONS - {CompanionRole.PROCESSOR},
    )

    assert _preflight(missing).code is PreflightCode.MISSING_COMPANION
    assert _preflight(extra).code is PreflightCode.EXTRA_COMPANION


def test_missing_and_extra_artifacts_are_reported_before_compute() -> None:
    descriptor = _implemented(
        _identity(),
        (
            _artifact(artifact_id="closure", kind=ArtifactKind.COMPONENT_CLOSURE),
            _artifact(
                artifact_id="transformer",
                kind=ArtifactKind.TRANSFORMER,
                path="models/editor/transformer",
            ),
        ),
    )
    only_closure = (ArtifactObservation.from_spec(descriptor.artifacts[0]),)
    extra = ArtifactObservation.from_spec(
        _artifact(artifact_id="unexpected", path="models/editor/unexpected")
    )

    assert _preflight(descriptor, only_closure).code is PreflightCode.MISSING_ARTIFACT
    assert (
        _preflight(
            descriptor,
            (
                *(ArtifactObservation.from_spec(item) for item in descriptor.artifacts),
                extra,
            ),
        ).code
        is PreflightCode.EXTRA_ARTIFACT
    )


def test_duplicate_observed_artifact_identity_is_rejected() -> None:
    descriptor = _implemented(
        _identity(),
        (_artifact(kind=ArtifactKind.COMPONENT_CLOSURE),),
    )
    observation = ArtifactObservation.from_spec(descriptor.artifacts[0])

    with pytest.raises(EditorModelPackageError) as caught:
        PackageInventory(descriptor.identity, (observation, observation))

    assert caught.value.code == PreflightCode.ARTIFACT_IDENTITY_MISMATCH


@pytest.mark.parametrize(
    ("coverage", "expected_code"),
    [
        (None, PreflightCode.KEY_METADATA_MISSING),
        (
            TensorCoverage("tensor-contract", 1, missing_keys=("missing.weight",)),
            PreflightCode.MISSING_KEY,
        ),
        (
            TensorCoverage("tensor-contract", 3, extra_keys=("extra.weight",)),
            PreflightCode.EXTRA_KEY,
        ),
        (
            TensorCoverage(
                "tensor-contract",
                2,
                shape_mismatches=(ShapeMismatch("weight", (2, 2), (2, 3)),),
            ),
            PreflightCode.KEY_SHAPE_MISMATCH,
        ),
    ],
)
def test_tensor_metadata_missing_extra_and_shape_mismatch_fail_closed(
    coverage: TensorCoverage | None,
    expected_code: PreflightCode,
) -> None:
    artifact = _artifact(
        kind=ArtifactKind.COMPONENT_CLOSURE,
        contract=TensorContract("tensor-contract", 2),
    )
    descriptor = _implemented(_identity(), (artifact,))
    observation = ArtifactObservation.from_spec(artifact, tensor_coverage=coverage)

    result = _preflight(descriptor, (observation,))

    assert result.code is expected_code
    assert not result.ready


def test_filename_and_extension_never_select_or_change_the_declared_format() -> None:
    identity = _identity(
        primary_format=WeightFormat.GGUF,
        quantization_profile="q4-k-m",
        key_convention=KeyConvention.COMFYUI,
    )
    artifact = _artifact(
        kind=ArtifactKind.COMPONENT_CLOSURE,
        path="models/editor/looks-like-safetensors.safetensors",
        weight_format=WeightFormat.GGUF,
        quantization=Quantization.Q4_K_M,
        convention=KeyConvention.COMFYUI,
    )
    descriptor = _implemented(identity, (artifact,))
    exact = ArtifactObservation.from_spec(artifact)
    mislabeled = replace(exact, weight_format=WeightFormat.SAFETENSORS)

    assert _preflight(descriptor, (exact,)).ready
    assert _preflight(descriptor, (mislabeled,)).code is PreflightCode.ARTIFACT_IDENTITY_MISMATCH


def test_paths_are_windows_linux_neutral_and_project_relative() -> None:
    windows_style = _artifact(path=r"models\editors\package\transformer.gguf")
    posix_observation = ArtifactObservation.from_spec(windows_style)

    assert windows_style.configured_path == "models/editors/package/transformer.gguf"
    assert posix_observation.configured_path == windows_style.configured_path
    with pytest.raises(EditorModelPackageError):
        _artifact(path=r"C:\models\outside.gguf")
    with pytest.raises(EditorModelPackageError):
        _artifact(path="../outside.gguf")


def test_family_and_variant_cannot_be_mixed_even_when_names_look_compatible() -> None:
    with pytest.raises(EditorModelPackageError) as caught:
        _identity(
            family=ModelFamily.QWEN_IMAGE,
            variant=ModelVariant.FLUX2_KLEIN_4B_BASE,
        )

    assert caught.value.code == PreflightCode.IDENTITY_MISMATCH


@pytest.mark.parametrize(
    "factory",
    [
        lambda: _identity(quantization_profile=""),
        lambda: TensorContract("tensor-contract", 0),
        lambda: _artifact(provides=frozenset()),
        lambda: replace(_artifact(), repository="not-a-repository"),
        lambda: replace(_artifact(), revision="not-a-revision"),
        lambda: AdapterBinding(
            "adapter",
            "runtime-v1",
            QualificationStatus.NOT_APPLICABLE,
        ),
        lambda: ShapeMismatch("", (1,), (1,)),
        lambda: TensorCoverage("tensor-contract", -1),
        lambda: TensorCoverage("tensor-contract", 1, missing_keys=("",)),
    ],
)
def test_invalid_package_metadata_constructors_fail_closed(factory) -> None:
    with pytest.raises(EditorModelPackageError):
        factory()


def test_descriptor_rejects_invalid_schema_closure_uniqueness_and_binding() -> None:
    identity = _identity()
    artifact = _artifact(kind=ArtifactKind.COMPONENT_CLOSURE)
    valid = _implemented(identity, (artifact,))
    mutations = (
        lambda: replace(valid, schema_version="1.0"),
        lambda: replace(valid, artifacts=()),
        lambda: replace(valid, artifacts=(artifact, artifact)),
        lambda: replace(valid, adapter=None),
        lambda: replace(valid, unsupported_reason="not allowed for implemented"),
        lambda: replace(
            valid,
            implementation_status=ImplementationStatus.UNSUPPORTED,
            unsupported_reason=None,
        ),
        lambda: replace(
            valid,
            implementation_status=ImplementationStatus.UNSUPPORTED,
            unsupported_reason="unsupported",
        ),
    )

    for mutation in mutations:
        with pytest.raises(EditorModelPackageError):
            mutation()


def test_registry_rejects_duplicate_identity_and_require_ready_preserves_code() -> None:
    descriptor = _implemented(
        _identity(),
        (_artifact(kind=ArtifactKind.COMPONENT_CLOSURE),),
    )
    registry = EditorModelPackageRegistry()
    registry.register(descriptor)
    with pytest.raises(EditorModelPackageError):
        registry.register(descriptor)
    rejected = registry.preflight(PackageInventory(descriptor.identity, ()))

    with pytest.raises(EditorModelPackageError) as caught:
        rejected.require_ready()

    assert caught.value.code is PreflightCode.MISSING_ARTIFACT


@pytest.mark.parametrize(
    ("coverage", "expected"),
    [
        (TensorCoverage("wrong-contract", 2), PreflightCode.KEY_CONTRACT_MISMATCH),
        (TensorCoverage("tensor-contract", 1), PreflightCode.KEY_CONTRACT_MISMATCH),
    ],
)
def test_tensor_contract_identity_and_count_mismatch_reject(
    coverage: TensorCoverage,
    expected: PreflightCode,
) -> None:
    artifact = _artifact(
        kind=ArtifactKind.COMPONENT_CLOSURE,
        contract=TensorContract("tensor-contract", 2),
    )
    descriptor = _implemented(_identity(), (artifact,))

    result = _preflight(
        descriptor,
        (ArtifactObservation.from_spec(artifact, tensor_coverage=coverage),),
    )

    assert result.code is expected


def test_component_layout_rejects_snapshot_artifact_even_with_matching_format() -> None:
    descriptor = _implemented(_identity(), (_artifact(),))

    assert _preflight(descriptor).code is PreflightCode.LAYOUT_FORMAT_UNSUPPORTED


def test_inventory_requires_tuple_and_verified_paths_cannot_escape_project(
    project_tmp: Path,
) -> None:
    descriptor = _implemented(
        _identity(),
        (_artifact(kind=ArtifactKind.COMPONENT_CLOSURE),),
    )
    with pytest.raises(EditorModelPackageError):
        PackageInventory(descriptor.identity, [])  # type: ignore[arg-type]
    with pytest.raises(EditorModelPackageError):
        _artifact(path="")

    root = project_tmp / "root"
    components = root / "models" / "components"
    transformer = root / "models" / "transformer.gguf"
    outside = project_tmp / "outside.gguf"
    components.mkdir(parents=True)
    transformer.parent.mkdir(parents=True, exist_ok=True)
    transformer.write_bytes(b"fixture")
    outside.write_bytes(b"fixture")
    with pytest.raises(EditorModelPackageError):
        preflight_verified_flux2_klein_bundle(root, components, transformer, outside)
