"""Fill the pre-PIN picture cache through the local managed embedding queue."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import Any

from image_correction.config import load_service_settings
from image_correction.embedding_families import (
    MISTRAL_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_FAMILY,
    EmbeddingRunIdentity,
)
from image_correction.embedding_inputs import (
    EmbeddingImageLimits,
    EmbeddingInputError,
    EncodedEmbeddingImage,
    decode_embedding_image,
)
from image_correction.embedding_server import served_embedding_identity
from image_correction.gpu_lease import (
    GpuLeaseError,
    LeasedBackendFactory,
    leased_embedding_backend_factory,
)
from image_correction.image_vector_cache import (
    IMAGE_VECTOR_FAMILIES,
    ImageVectorCache,
    resolve_cache_directory,
)
from image_correction.knowledge_curator_import import CuratorImportError, PlannedImport
from image_correction.knowledge_curator_manifest import read_curator_config
from image_correction.knowledge_production import _channel_preprocessing
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeSettings,
    assemble_embedding_service_settings,
)
from image_correction.knowledge_store_description import digest
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendFactory,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
)
from image_correction.resources import TorchPrecisionError, initialize_owned_torch_precision
from image_correction.rights_classes import RightsClassUse


def _backend(settings: ManagedEmbeddingSettings) -> ManagedEmbeddingBackendFactory:
    if settings.family == QWEN3_VL_EMBEDDING_FAMILY:
        from image_correction.qwen3_vl_embedding_backend import (
            TransformersQwen3VLEmbeddingBackendFactory,
        )

        return TransformersQwen3VLEmbeddingBackendFactory()
    if settings.family == MISTRAL_EMBEDDING_FAMILY:
        from image_correction.mistral_multimodal_embedding_backend import (
            MistralMultimodalEmbeddingBackendFactory,
        )

        return MistralMultimodalEmbeddingBackendFactory(settings)
    raise CuratorImportError("the configured local embedding backend cannot fill this image cache")


def fill_description_vectors(
    root: Path,
    embedding_profile: str,
    runtime: KnowledgeRuntimeSettings,
    rights_class: str,
    planned: PlannedImport,
    verify_input: Callable[[], None],
) -> dict[str, Any]:
    vector = runtime.image_vectors
    if vector is None or runtime.reference_selection is None:
        raise CuratorImportError(
            "vector fill requires knowledge.image_vectors and reference_selection"
        )
    if RightsClassUse.IMAGE_INDEX not in runtime.retrieval.rights_class_uses.get(
        rights_class, frozenset()
    ):
        raise CuratorImportError("vector fill requires the dataset image_index right")
    encoded = read_curator_config(root, embedding_profile)
    resolved = load_service_settings(embedding_profile, root, "embedding", encoded=encoded)
    settings, _ = assemble_embedding_service_settings(resolved)
    if settings.family not in IMAGE_VECTOR_FAMILIES or "image" not in settings.modalities:
        raise CuratorImportError("vector fill requires a supported local image embedding backend")
    assert settings.max_images_per_input is not None
    assert settings.max_image_bytes is not None
    assert settings.max_image_pixels is not None
    external, managed = runtime.external_embedding, runtime.managed_embedding
    configured = (
        (
            external.family,
            external.config.model,
            external.config.dimensions,
        )
        if external is not None
        else None
        if managed is None
        else (managed.family, managed.model, managed.dimensions)
    )
    if configured != (settings.family, settings.model, settings.dimensions) or (
        managed is not None and managed.revision != settings.revision
    ):
        raise CuratorImportError("vector fill embedding identity differs from knowledge")
    if settings.image_max_soft_tokens != vector.image_max_soft_tokens:
        raise CuratorImportError(
            "vector fill image_max_soft_tokens differs from knowledge.image_vectors"
        )
    identity = EmbeddingRunIdentity.model_validate(
        served_embedding_identity(settings, None).as_dict()
    )
    preprocessing = _channel_preprocessing(identity, vector.image_max_soft_tokens)
    binding = digest((identity.sha256(), vector.image_max_soft_tokens, preprocessing))
    cache = ImageVectorCache(
        resolve_cache_directory(root, vector.cache_directory),
        project_root=root,
        binding_sha256=binding,
        dimensions=settings.dimensions,
    )
    topics = Counter(draft["folder"] for draft in planned.origin["drafts"])
    hashes = sorted(
        {
            picture["sha256"]
            for picture in planned.origin["pictures"]
            if topics[picture["path"].split("/", 1)[0]] > 1
        }
    )
    by_sha = {source.sha256: source for source in planned.sources.values()}
    missing = [by_sha[key] for key in hashes if cache.read(key) is None]
    if len(missing) > vector.max_new_images_per_build:
        raise CuratorImportError(
            f"max_new_images_per_build={vector.max_new_images_per_build} is below "
            f"{len(missing)} uncached draft pictures"
        )
    limits = EmbeddingImageLimits(
        settings.max_images_per_input,
        min(settings.max_image_bytes, vector.max_image_bytes),
        min(settings.max_image_pixels, vector.max_image_pixels),
        frozenset(settings.allowed_image_media_types).intersection(vector.allowed_media_types),
    )
    for source in missing:
        raster = source.raster
        if (
            raster is None
            or source.size > limits.max_image_bytes
            or raster.width * raster.height > limits.max_image_pixels
            or source.content_type not in limits.allowed_media_types
        ):
            raise CuratorImportError("sealed draft picture exceeds the configured embedding bounds")

    verify_input()
    if missing:
        try:
            # Use the one-shot CLI owner before any embedding backend imports Torch.
            initialize_owned_torch_precision((settings.allow_tf32,), "cli")
        except (ImportError, OSError, RuntimeError):
            raise CuratorImportError(f"vector fill refused: {TorchPrecisionError.code}") from None
        factory = leased_embedding_backend_factory(resolved, _backend(settings))
        pending = iter(missing)

        async def fill() -> None:
            service = ManagedEmbeddingService(settings, factory)
            async with service:

                async def consume() -> None:
                    for source in pending:
                        data = source.read()
                        if len(data) != source.size or sha256(data).hexdigest() != source.sha256:
                            raise CuratorImportError(
                                "sealed draft picture changed before embedding"
                            )
                        image = decode_embedding_image(
                            EncodedEmbeddingImage(source.content_type, data, source.sha256),
                            limits,
                            alpha_on_white=settings.family == QWEN3_VL_EMBEDDING_FAMILY,
                        )
                        result = await service.embed_images((image,))
                        if (result.model, result.dimensions) != (
                            settings.model,
                            settings.dimensions,
                        ) or len(result.vectors) != 1:
                            raise CuratorImportError("draft picture embedding identity mismatch")
                        cache.write(source.sha256, result.vectors[0])

                concurrency = min(
                    len(missing),
                    settings.max_concurrent_requests,
                    settings.max_queue_requests,
                )
                async with asyncio.TaskGroup() as group:
                    for _ in range(concurrency):
                        group.create_task(consume())
            cleanup_error = service.snapshot().cleanup_error_code
            if cleanup_error is not None:
                raise CuratorImportError(f"draft embedding cleanup refused ({cleanup_error})")

        try:
            if isinstance(factory, LeasedBackendFactory):
                factory.manager.publish_protocol()
            asyncio.run(fill())
        except* (
            CuratorImportError,
            EmbeddingInputError,
            GpuLeaseError,
            ManagedEmbeddingError,
            OSError,
            ValueError,
        ) as errors:
            raise CuratorImportError(f"vector fill refused: {errors.exceptions[0]}") from None
        finally:
            if isinstance(factory, LeasedBackendFactory):
                factory.manager.retract_protocol()
    verify_input()
    if read_curator_config(root, embedding_profile) != encoded:
        raise CuratorImportError("embedding profile changed during vector fill")
    return {
        "vector_binding_sha256": binding,
        "pictures": len(hashes),
        "embedded": len(missing),
        "model": settings.model,
        "devices": settings.device_ids,
    }
