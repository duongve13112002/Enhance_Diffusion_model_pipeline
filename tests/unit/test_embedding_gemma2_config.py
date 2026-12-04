"""Profile schema, assembly and entry points of the embeddinggemma2 family (R3-E2).

Evidence class: ``unit``. The real profile schema, runtime assembler, CLI and live-smoke
entry points run; nothing loads a model, opens a port or reaches the network. Each
override below is a non-default value of the Gemma example profile and is asserted at
the injected ``ManagedEmbeddingSettings`` (acceptance criterion 2).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

import image_correction.cli as cli_module
from image_correction.cli import main
from image_correction.config import (
    EMBEDDING_IMAGE_REQUEST_ENVELOPE_BYTES,
    ConfigurationError,
    RuntimeSettings,
    load_runtime_settings,
    load_service_settings,
    resolve_runtime_settings,
)
from image_correction.embedding_gemma2_artifacts import EmbeddingGemma2ArtifactError
from image_correction.embedding_inputs import base64_encoded_length
from image_correction.embedding_live_smoke import (
    EmbeddingLiveSmokeError,
    run_managed_embedding_live_smoke,
)
from image_correction.gpu_lease import LeasedBackendFactory, leased_embedding_backend_factory
from image_correction.knowledge_production import compose_production_embedding_runtime
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_embedding_service_settings,
    assemble_knowledge_runtime_settings,
)
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.tracked_profiles import is_partial_overlay

GEMMA_EXAMPLE = "configs/services/embedding-gemma2.example.yaml"
KNOWLEDGE_EXAMPLE = "configs/services/knowledge.example.yaml"
_MODEL = "google/embeddinggemma-2"
_REVISION = "914f7f89142e33e77833254d9c9b90c3cef7303b"
_QWEN_MODEL = "Qwen/Qwen3-Embedding-0.6B"
_NO_IMAGES: dict[str, Any] = {
    "modalities": ("text",),
    "image_max_soft_tokens": None,
    "max_images_per_input": None,
    "max_image_bytes": None,
    "max_image_pixels": None,
    "allowed_image_media_types": (),
}


def _payload(project_root: Path, name: str = GEMMA_EXAMPLE) -> dict[str, Any]:
    return load_runtime_settings(name, project_root).settings.model_dump(mode="python")


def _gemma(project_root: Path, **engine: Any) -> dict[str, Any]:
    """The Gemma example with ``embedding.engine`` overrides; ``resources`` merges key by key."""
    payload = _payload(project_root)
    section = payload["embedding"]["engine"]
    for block in ("resources", "gpu_lease"):
        if isinstance(engine.get(block), dict):
            engine[block] = {**(section[block] or {}), **engine[block]}
    section.update(engine)
    return payload


def _managed(payload: dict[str, Any], runtime_root: Path) -> ManagedEmbeddingSettings:
    settings = RuntimeSettings.model_validate(payload)
    managed, _api = assemble_embedding_service_settings(
        resolve_runtime_settings(settings, runtime_root)
    )
    return managed


def _runtime(payload: dict[str, Any], runtime_root: Path) -> KnowledgeRuntimeSettings:
    settings = RuntimeSettings.model_validate(payload)
    return assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, runtime_root))


def _knowledge_with_managed_gemma(project_root: Path) -> dict[str, Any]:
    """A full profile whose knowledge service still describes a managed Gemma embedding.

    Only the test-only in-process path (decision 364) assembles this shape; knowledge-serve
    refuses it unless a test injects the backend factory.
    """

    payload = managed_knowledge_dev_payload(project_root)
    payload["knowledge"]["embedding"] = _payload(project_root)["embedding"]["engine"]
    payload["knowledge"]["embedding_service"]["max_request_bytes"] = 33_554_432
    return payload


def _external(project_root: Path, **embedding: Any) -> dict[str, Any]:
    """The knowledge example, pointed at an external embed-serve that owns the prompts."""

    payload = _payload(project_root, KNOWLEDGE_EXAMPLE)
    payload["knowledge"]["embedding"].update(
        family="embeddinggemma2",
        model=_MODEL,
        dimensions=512,
        instruction=None,
        tls_ca_bundle_file=None,
        backend_revision="embeddinggemma2-embed-serve-r3e2",
        backend_extension_policy="input_kind_header_v1",
        prompt_owner="server",
    )
    payload["knowledge"]["embedding"].update(embedding)
    return payload


def test_gemma_example_loads_and_reaches_the_managed_settings(project_root: Path) -> None:
    resolved = load_service_settings(GEMMA_EXAMPLE, project_root, "embedding")
    section = resolved.settings.embedding
    assert section is not None and resolved.settings.knowledge is None
    assert resolved.settings.service_profile == "embedding"
    assert section.engine.gpu_sharing is not None
    assert section.engine.gpu_sharing.mode == "host_lease"
    assert section.engine.resources is not None and section.engine.resources.share == "time_shared"

    managed, api = assemble_embedding_service_settings(resolved)

    assert (managed.family, managed.model, managed.revision) == (
        "embeddinggemma2",
        _MODEL,
        _REVISION,
    )
    assert managed.instruction is None
    assert (managed.query_prompt_name, managed.document_prompt_name) == ("SearchQuery", "Document")
    assert managed.dimensions == 768
    assert managed.modalities == ("text", "image")
    assert managed.image_max_soft_tokens == 280
    assert managed.max_images_per_input == 1
    assert (managed.max_image_bytes, managed.max_image_pixels) == (16_777_216, 16_777_216)
    assert managed.allowed_image_media_types == ("image/png", "image/jpeg", "image/webp")
    assert (managed.dtype, managed.max_length_tokens) == ("bfloat16", 8_192)
    assert (managed.device_ids, managed.worker_count) == (("CUDA0",), 1)
    assert managed.snapshot_path.name == f"embeddinggemma-2-{_REVISION}"
    assert managed.allow_download is False
    assert managed.idle_timeout_seconds == 0.0 and managed.resources.lifecycle.unload == "on_drain"
    assert managed.vram_budget_bytes("CUDA0") == 3_221_225_472
    assert (api.enabled, api.port, api.max_request_bytes) == (True, 8094, 33_554_432)
    assert api.default_input_kind == "query"


# (embedding overrides, expected ManagedEmbeddingSettings attributes). Paths are compared
# by their final component because the runtime root resolves them.
_OVERRIDES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "dimensions_512": ({"dimensions": 512}, {"dimensions": 512}),
    "dimensions_128": ({"dimensions": 128}, {"dimensions": 128}),
    "query_prompt_name": (
        {"query_prompt_name": "QuestionAnswering"},
        {"query_prompt_name": "QuestionAnswering"},
    ),
    "query_prompt_name_code": (
        {"query_prompt_name": "CodeRetrieval"},
        {"query_prompt_name": "CodeRetrieval"},
    ),
    "text_only": (_NO_IMAGES, _NO_IMAGES),
    "image_max_soft_tokens": ({"image_max_soft_tokens": 1_120}, {"image_max_soft_tokens": 1_120}),
    "max_image_bytes": ({"max_image_bytes": 1_048_576}, {"max_image_bytes": 1_048_576}),
    "max_image_pixels": ({"max_image_pixels": 1_000_000}, {"max_image_pixels": 1_000_000}),
    "allowed_image_media_types": (
        {"allowed_image_media_types": ("image/png",)},
        {"allowed_image_media_types": ("image/png",)},
    ),
    "dtype": ({"dtype": "float32"}, {"dtype": "float32"}),
    "max_batch_inputs": ({"max_batch_inputs": 7}, {"max_batch_inputs": 7}),
    "max_concurrent_requests": ({"max_concurrent_requests": 6}, {"max_concurrent_requests": 6}),
    "max_queue_requests": ({"max_queue_requests": 9}, {"max_queue_requests": 9}),
    "max_input_characters": ({"max_input_characters": 4_096}, {"max_input_characters": 4_096}),
    "max_total_characters": ({"max_total_characters": 65_536}, {"max_total_characters": 65_536}),
    "request_timeout_seconds": (
        {"request_timeout_seconds": 45.0},
        {"request_timeout_seconds": 45.0},
    ),
    "close_timeout_seconds": ({"close_timeout_seconds": 15.0}, {"close_timeout_seconds": 15.0}),
    "snapshot_path": (
        {"snapshot_path": "./models/embeddings/gemma2-operator-copy"},
        {"snapshot_path": "gemma2-operator-copy"},
    ),
    "gpu_ids_two_gpus": (
        {
            "resources": {
                "gpu_ids": [1, 2],
                "gpu_vram_budget_bytes": {1: 3_221_225_472, 2: 3_221_225_472},
            }
        },
        {"device_ids": ("CUDA1", "CUDA2"), "worker_count": 2},
    ),
    "cpu_device": (
        {
            "resources": {
                "device": "cpu",
                "gpu_ids": [],
                "gpu_vram_budget_bytes": {},
                "gpu_reserve_bytes": 0,
                "share": "exclusive",
                "lifecycle": {
                    "unload": "on_drain",
                    "idle_timeout_seconds": None,
                    "release_proof": "process_exit",
                },
            },
            "gpu_lease": None,
        },
        {"device_ids": ("cpu",)},
    ),
    "gpu_vram_budget_bytes": (
        {"resources": {"gpu_vram_budget_bytes": {0: 2_147_483_648}}},
        {"resources.gpu_vram_budget_bytes": {0: 2_147_483_648}},
    ),
    "gpu_reserve_bytes": (
        {"resources": {"gpu_reserve_bytes": 536_870_912}},
        {"resources.gpu_reserve_bytes": 536_870_912},
    ),
    "cpu_threads": ({"resources": {"cpu_threads": 11}}, {"resources.cpu_threads": 11}),
    "attention_implementation": (
        {"attention_implementation": "eager"},
        {"attention_implementation": "eager"},
    ),
    "max_length_tokens": ({"max_length_tokens": 2_048}, {"max_length_tokens": 2_048}),
    "backend_close_timeout_seconds": (
        {"backend_close_timeout_seconds": 5.0},
        {"backend_close_timeout_seconds": 5.0},
    ),
    "batch_window_seconds": ({"batch_window_seconds": 0.05}, {"batch_window_seconds": 0.05}),
    "ram_budget_bytes": (
        {"resources": {"ram_budget_bytes": 4_294_967_296}},
        {"max_ram_bytes": 4_294_967_296},
    ),
    "idle_ram_tolerance_bytes": (
        {"idle_ram_tolerance_bytes": 33_554_432},
        {"idle_ram_tolerance_bytes": 33_554_432},
    ),
    "resource_probe_timeout_seconds": (
        {"resource_probe_timeout_seconds": 3.5},
        {"resource_probe_timeout_seconds": 3.5},
    ),
    "cache_path": (
        {"cache_path": "./.cache/embeddings-gemma2-alt"},
        {"cache_path": "embeddings-gemma2-alt"},
    ),
    "temp_path": (
        {"temp_path": "./.tmp/embeddings-gemma2-alt"},
        {"temp_path": "embeddings-gemma2-alt"},
    ),
}


@pytest.mark.parametrize("case", sorted(_OVERRIDES))
def test_every_embedding_field_override_reaches_the_gemma_settings(
    project_root: Path,
    project_tmp: Path,
    case: str,
) -> None:
    overrides, expected = _OVERRIDES[case]
    default = _managed(_payload(project_root), project_tmp)

    managed = _managed(_gemma(project_root, **overrides), project_tmp)

    assert managed.family == "embeddinggemma2"
    for name, value in expected.items():
        actual, before = _attribute(managed, name), _attribute(default, name)
        if isinstance(actual, Path):
            assert actual.name == value and before.name != value
        else:
            assert actual == value and before != value


def _attribute(target: object, dotted: str) -> Any:
    for part in dotted.split("."):
        target = getattr(target, part)
    return target


def test_gpu_lease_override_selects_the_lease_wrapper(
    project_root: Path,
    project_tmp: Path,
) -> None:
    def factory(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("composition must not load a worker")

    leased = resolve_runtime_settings(
        RuntimeSettings.model_validate(
            _gemma(project_root, gpu_lease={"lease_timeout_seconds": 12.5})
        ),
        project_tmp,
    )
    wrapped = leased_embedding_backend_factory(leased, factory)
    assert isinstance(wrapped, LeasedBackendFactory)
    assert wrapped.manager.policy.timeout_seconds == 12.5

    cpu_resources = _OVERRIDES["cpu_device"][0]
    cpu = resolve_runtime_settings(
        RuntimeSettings.model_validate(_gemma(project_root, **cpu_resources)), project_tmp
    )
    assert leased_embedding_backend_factory(cpu, factory) is factory
    # A CUDA worker needs a lease block, and the lease wait stays below the deadline.
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(_gemma(project_root, gpu_lease=None))
    with pytest.raises(ValueError, match="shorter than its deadline"):
        RuntimeSettings.model_validate(
            _gemma(project_root, gpu_lease={"lease_timeout_seconds": 60.0})
        )


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"dtype": "float16"}, "rejects float16"),
        ({"modalities": ("text", "video")}, "'video' is unsupported"),
        ({"modalities": ("text", "audio")}, "'audio' is unsupported"),
        ({"modalities": ("image",)}, "must include text"),
        ({"modalities": ("text", "image", "text")}, "non-empty unique list"),
        ({"query_prompt_name": "Document"}, "query prompt name is outside the closed set"),
        ({"query_prompt_name": "searchquery"}, "query prompt name is outside the closed set"),
        ({"query_prompt_name": None}, "query prompt name is outside the closed set"),
        ({"document_prompt_name": "SearchQuery"}, "document prompt name is outside"),
        ({"document_prompt_name": None}, "document prompt name is outside"),
        ({"instruction": "Represent the query."}, "takes no instruction"),
        ({"model": _QWEN_MODEL}, "identity must match the approved artifact"),
        ({"revision": "0" * 40}, "identity must match the approved artifact"),
        ({"family": "qwen3_embedding"}, "identity must match the approved artifact"),
        ({"family": "gemma"}, "qwen3_embedding"),
        ({"dimensions": 1_024}, "dimensions must be one of 128, 256, 512 or 768"),
        ({"dimensions": 300}, "dimensions must be one of 128, 256, 512 or 768"),
        ({"max_length_tokens": 8_193}, "must not exceed 8192"),
        ({"image_max_soft_tokens": 100}, "must be one of 70, 140, 280, 560 or 1120"),
        (
            {"image_max_soft_tokens": 1_120, "max_length_tokens": 1_123},
            "plus 4 framing tokens",
        ),
        ({"image_max_soft_tokens": None}, "image_max_soft_tokens must be one of"),
        ({"allowed_image_media_types": ()}, "require every image bound"),
        ({"max_images_per_input": 2}, "must be 1"),
        ({"max_image_bytes": 0}, "max_image_bytes is outside its supported range"),
        ({"max_image_pixels": 0}, "max_image_pixels is outside its supported range"),
        ({"allowed_image_media_types": ("image/gif",)}, "unique PNG, JPEG or WebP"),
        ({"allowed_image_media_types": ("image/png", "image/png")}, "unique PNG, JPEG or WebP"),
        ({"modalities": ("text",)}, "require the image modality"),
        ({"prompt_owner": "server"}, "cannot claim an external endpoint"),
        ({"backend_extension_policy": "input_kind_header_v1"}, "cannot claim an external"),
        # Safety-bound offline load (R3 Batch 6): the key is gone, so it is refused by name.
        ({"allow_download": False}, "allow_download"),
        # The shared resources block: refused by the embedding service's own table.
        ({"resources": {"workers_per_gpu": 2}}, "exactly one worker per device slot"),
        ({"resources": {"cap": "allocator_fraction"}}, "does not support cap=allocator_fraction"),
        ({"resources": {"share": "budgeted"}}, "budgeted"),
        # Warm residency needs an approved warm-pool block, which the embedding service lacks.
        (
            {
                "resources": {
                    "lifecycle": {
                        "unload": "warm",
                        "idle_timeout_seconds": 1.5,
                        "release_proof": "allocator_zero",
                    }
                }
            },
            "does not support unload=warm",
        ),
        (
            {
                "resources": {
                    "lifecycle": {
                        "unload": "on_drain",
                        "idle_timeout_seconds": None,
                        "release_proof": "process_exit",
                    }
                }
            },
            "does not support release_proof=process_exit",
        ),
        ({"resources": {"gpu_ids": [0, 0]}}, "gpu_ids"),
        ({"resources": {"gpu_vram_budget_bytes": {1: 3_221_225_472}}}, "gpu_vram_budget_bytes"),
        ({"resources": {"cpu_threads": 0}}, "cpu_threads"),
        ({"resources": {"ram_budget_bytes": 0}}, "ram_budget_bytes"),
        ({"resources": {"share": "exclusive"}}, "host_service_set"),
        ({"resources": None}, "managed embedding requires every local setting"),
        ({"gpu_lease": None}, "explicit gpu_lease block"),
    ],
)
def test_gemma_profile_rejects_invalid_family_values(
    project_root: Path,
    overrides: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(_gemma(project_root, **overrides))


@pytest.mark.parametrize(
    "removed",
    [
        "device_ids",
        "gpu_sharing",
        "idle_timeout_seconds",
        "max_ram_bytes",
        "max_vram_bytes_per_worker",
        "unload_when_idle",
        "worker_count",
    ],
)
@pytest.mark.parametrize("section", ["embedding", "knowledge"])
def test_removed_embedding_keys_are_refused_by_name_without_fallback(
    project_root: Path, section: str, removed: str
) -> None:
    if section == "embedding":
        payload = _gemma(project_root)
        payload["embedding"]["engine"][removed] = None
    else:
        payload = _external(project_root)
        payload["knowledge"]["embedding"][removed] = None

    with pytest.raises(ValueError, match=rf"no longer accepts .*\b{removed}\b"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("key", ["resources", "gpu_lease"])
def test_embedding_binding_must_declare_the_resource_keys(project_root: Path, key: str) -> None:
    payload = _gemma(project_root)
    del payload["embedding"]["engine"][key]

    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


def test_request_body_bound_must_carry_one_maximum_size_image(project_root: Path) -> None:
    required = base64_encoded_length(16_777_216) + EMBEDDING_IMAGE_REQUEST_ENVELOPE_BYTES
    # The example's comment states this arithmetic; keep the two in lockstep.
    assert required == 22_373_720
    payload = _payload(project_root)
    payload["embedding"]["api"]["max_request_bytes"] = required
    accepted = RuntimeSettings.model_validate(payload)
    assert accepted.embedding is not None
    assert accepted.embedding.api.max_request_bytes == required

    payload["embedding"]["api"]["max_request_bytes"] = required - 1
    with pytest.raises(ValueError, match="cannot carry one maximum-size image"):
        RuntimeSettings.model_validate(payload)


def test_pixel_bound_must_fit_one_decoded_batch_in_the_ram_budget(project_root: Path) -> None:
    # Decision 457: no source ceiling; the engine's own RAM budget bounds the decoded batch
    # (3 bytes per RGB pixel x max_batch_inputs images).
    payload = _payload(project_root)
    engine = payload["embedding"]["engine"]
    budget = engine["resources"]["ram_budget_bytes"]
    fits = budget // (3 * engine["max_batch_inputs"])
    engine["max_image_pixels"] = fits
    accepted = RuntimeSettings.model_validate(payload)
    assert accepted.embedding is not None
    assert accepted.embedding.engine.max_image_pixels == fits

    engine["max_image_pixels"] = fits + 1
    with pytest.raises(ValueError, match=r"exceeds resources\.ram_budget_bytes"):
        RuntimeSettings.model_validate(payload)


def test_a_decoded_batch_exactly_filling_the_ram_budget_is_admitted(project_root: Path) -> None:
    payload = _payload(project_root)
    engine = payload["embedding"]["engine"]
    engine["max_image_pixels"] = 2**20
    exact = 3 * engine["max_batch_inputs"] * 2**20
    engine["resources"]["ram_budget_bytes"] = exact
    RuntimeSettings.model_validate(payload)

    engine["resources"]["ram_budget_bytes"] = exact - 1
    with pytest.raises(ValueError, match=r"exceeds resources\.ram_budget_bytes"):
        RuntimeSettings.model_validate(payload)


def test_a_larger_ram_budget_admits_a_larger_pixel_bound(project_root: Path) -> None:
    payload = _payload(project_root)
    engine = payload["embedding"]["engine"]
    engine["resources"]["ram_budget_bytes"] *= 4
    engine["max_image_pixels"] = 2**28
    RuntimeSettings.model_validate(payload)

    engine["max_image_pixels"] = 2**40
    with pytest.raises(ValueError, match=r"exceeds resources\.ram_budget_bytes"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("limit", "value", "message"),
    [
        ("max_asset_bytes", 8_388_608, "exceeds the knowledge asset limit"),
        ("max_image_pixels", 8_388_608, "exceeds the knowledge image limit"),
        (
            "allowed_media_types",
            ("text/plain", "application/json", "image/png", "image/jpeg"),
            "exceed the knowledge import types",
        ),
    ],
)
def test_image_bounds_cannot_exceed_the_knowledge_import_limits(
    project_root: Path,
    limit: str,
    value: object,
    message: str,
) -> None:
    payload = _knowledge_with_managed_gemma(project_root)
    RuntimeSettings.model_validate(payload)
    payload["knowledge"]["import_limits"][limit] = value

    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_every_tracked_profile_declares_its_embedding_family(project_root: Path) -> None:
    profiles = subprocess.check_output(
        ["git", "ls-files", "--", "configs/*.yaml"], cwd=project_root, text=True
    ).splitlines()
    families: dict[str, object] = {}
    for name in profiles:
        if is_partial_overlay(name):
            continue
        raw = yaml.safe_load((project_root / name).read_text(encoding="utf-8"))
        knowledge = raw.get("knowledge") if isinstance(raw, dict) else None
        if isinstance(knowledge, dict) and isinstance(knowledge.get("embedding"), dict):
            # A missing key fails here: no profile may rely on a source default.
            families[name] = knowledge["embedding"]["family"]

    assert "configs/dev.yaml" in families and KNOWLEDGE_EXAMPLE in families
    # Decision 560: one default everywhere; no committed profile with a knowledge embedding
    # keeps the 0.6B text family.
    assert set(families.values()) == {"qwen3_vl_embedding"}

    standalone = {
        name: yaml.safe_load((project_root / name).read_text(encoding="utf-8"))["embedding"][
            "engine"
        ]["family"]
        for name in subprocess.check_output(
            ["git", "ls-files", "--", "configs/services/embedding*.yaml"],
            cwd=project_root,
            text=True,
        ).splitlines()
    }
    vl_example = "configs/services/embedding-qwen3-vl.example.yaml"
    assert standalone[vl_example] == "qwen3_vl_embedding"
    # Decisions 560 and 839: only explicit standalone alternatives depart from Qwen3-VL.
    alternatives = {
        name: family for name, family in standalone.items() if family != "qwen3_vl_embedding"
    }
    mistral_example = "configs/services/embedding-mistral-multimodal.example.yaml"
    assert alternatives == {
        GEMMA_EXAMPLE: "embeddinggemma2",
        mistral_example: "mistral_multimodal_embedding",
    }


def test_external_embed_serve_with_server_owned_gemma_prompts_assembles(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _runtime(_external(project_root), project_tmp)

    external = runtime.external_embedding
    assert external is not None and runtime.managed_embedding is None
    assert (external.family, external.prompt_owner, external.instruction) == (
        "embeddinggemma2",
        "server",
        None,
    )
    assert external.config.backend_extension_policy == "input_kind_header_v1"
    assert (external.config.model, external.config.dimensions) == (_MODEL, 512)
    assert runtime.retrieval.embedding_revision == "embeddinggemma2-embed-serve-r3e2"


def test_external_qwen_embed_serve_can_own_the_prompts_too(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = _external(project_root, family="qwen3_embedding", model=_QWEN_MODEL, dimensions=1024)

    external = _runtime(payload, project_tmp).external_embedding

    assert external is not None
    assert (external.family, external.prompt_owner, external.instruction) == (
        "qwen3_embedding",
        "server",
        None,
    )
    # The shipped knowledge example uses the server-owned prompts of this project's embed-serve
    # (decision 426; its CA bundle file is operator-provided, so only the CA setting is cleared).
    shipped_payload = _payload(project_root, KNOWLEDGE_EXAMPLE)
    shipped_payload["knowledge"]["embedding"]["tls_ca_bundle_file"] = None
    shipped = _runtime(shipped_payload, project_tmp)
    assert shipped.external_embedding is not None
    assert shipped.external_embedding.prompt_owner == "server"
    assert shipped.external_embedding.config.backend_extension_policy == "input_kind_header_v1"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"prompt_owner": "client"}, "only qwen3_embedding prompts can be applied by the client"),
        ({"prompt_owner": None}, "requires every protocol setting"),
        ({"backend_extension_policy": "forbid"}, "require the input_kind_header_v1 policy"),
        ({"query_prompt_name": "SearchQuery"}, "owns its prompt names"),
        ({"document_prompt_name": "Document"}, "owns its prompt names"),
        ({"instruction": "Represent the query."}, "takes no instruction"),
        ({"dimensions": 1_024}, "dimensions must be one of 128, 256, 512 or 768"),
        ({"model": _QWEN_MODEL}, "does not match the model identity"),
        (
            {
                "modalities": ("text", "image"),
                "image_max_soft_tokens": 280,
                "max_images_per_input": 1,
                "max_image_bytes": 1_048_576,
                "max_image_pixels": 1_048_576,
                "allowed_image_media_types": ("image/png",),
            },
            "require an image-capable managed embedding service",
        ),
        (
            {"family": "qwen3_embedding", "model": _QWEN_MODEL, "dimensions": 1024},
            None,
        ),
        (
            {
                "family": "qwen3_embedding",
                "model": _QWEN_MODEL,
                "dimensions": 1024,
                "instruction": "Represent the query.",
            },
            "server-owned prompts require the input_kind_header_v1 policy and no instruction",
        ),
        (
            {
                "family": "qwen3_embedding",
                "model": _QWEN_MODEL,
                "dimensions": 1024,
                "instruction": "Represent the query.",
                "prompt_owner": "client",
            },
            "client-owned prompts require the forbid policy",
        ),
        (
            {
                "family": "qwen3_embedding",
                "model": _QWEN_MODEL,
                "dimensions": 1024,
                "prompt_owner": "client",
                "backend_extension_policy": "forbid",
            },
            "client-owned prompts require the forbid policy and an instruction",
        ),
        (
            {
                "family": "qwen3_embedding",
                "model": _QWEN_MODEL,
                "dimensions": 1024,
                "query_prompt_name": "SearchQuery",
            },
            "takes no embeddinggemma2 prompt names",
        ),
        ({"family": "qwen3_embedding", "dimensions": 1024}, "does not match the model identity"),
    ],
)
def test_external_prompt_ownership_fails_closed(
    project_root: Path,
    overrides: dict[str, Any],
    message: str | None,
) -> None:
    payload = _external(project_root, **overrides)
    if message is None:
        # Control row: a server-owned Qwen embed-serve is a valid binding.
        assert RuntimeSettings.model_validate(payload).knowledge is not None
        return
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


def test_in_process_managed_embedding_refuses_embeddinggemma2(project_root: Path) -> None:
    settings = RuntimeSettings.model_validate(_knowledge_with_managed_gemma(project_root))
    runtime = assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_root))

    class NeverFactory:
        async def __call__(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("the refusal must precede any backend")

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="supports only qwen3_embedding"):
        compose_production_embedding_runtime(runtime, managed_backend_factory=NeverFactory())


def test_embedding_environment_follows_the_configured_family(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_payload(project_root)), project_tmp
    )
    qwen = load_runtime_settings("configs/dev.yaml", project_root)
    without_knowledge = load_runtime_settings("configs/services/sam3.example.yaml", project_root)
    assert without_knowledge.settings.knowledge is None
    environment = project_tmp / ".venv-embedding-gemma2"
    monkeypatch.setattr(sys, "prefix", str(environment))
    # A missing environment directory fails closed before any comparison.
    with pytest.raises(ValueError):
        cli_module._require_embedding_environment(resolved)
    environment.mkdir()
    cli_module._require_embedding_environment(resolved)
    monkeypatch.setattr(sys, "prefix", str(project_tmp / ".venv"))
    with pytest.raises(ConfigurationError, match="embedding family environment"):
        cli_module._require_embedding_environment(resolved)

    delegated: list[object] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", delegated.append)
    cli_module._require_embedding_environment(qwen)
    cli_module._require_embedding_environment(without_knowledge)
    assert delegated == [qwen, without_knowledge]


def test_embedding_serve_refuses_the_gemma_profile_outside_its_environment(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def serve(_resolved: object) -> None:
        raise AssertionError("the environment check must refuse before serving")

    monkeypatch.setattr(cli_module, "serve_managed_embedding_service", serve)
    # This suite runs from the project .venv, never from .venv-embedding-gemma2.
    assert Path(sys.prefix).resolve().name != ".venv-embedding-gemma2"

    result = main(
        ["embedding-serve", "--project-root", str(project_root), "--config", GEMMA_EXAMPLE]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "embedding_service_setup",
    }


def test_embedding_bootstrap_dispatches_to_the_family_manifest(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[tuple[Any, dict[str, Any]]] = []

    def qwen(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("the Qwen manifest must not verify a Gemma profile")

    def gemma(settings: object, **kwargs: Any) -> object:
        observed.append((settings, kwargs))
        return SimpleNamespace(manifest_sha256="c" * 64, downloaded=False)

    monkeypatch.setattr(cli_module, "_require_embedding_environment", lambda _resolved: None)
    monkeypatch.setattr(cli_module, "bootstrap_qwen3_embedding_snapshot", qwen)
    monkeypatch.setattr(cli_module, "bootstrap_embeddinggemma2_snapshot", gemma)
    arguments = ["embedding-bootstrap", "--project-root", str(project_root), "--config"]

    result = main([*arguments, GEMMA_EXAMPLE])
    payload = json.loads(capsys.readouterr().out)

    assert result == 0 and len(observed) == 1
    settings, kwargs = observed[0]
    assert (settings.family, settings.revision) == ("embeddinggemma2", _REVISION)
    assert kwargs["policy"].enabled is False and kwargs["secret_loader"] is None
    assert payload["embedding"]["manifest_sha256"] == "c" * 64
    assert payload["model_loaded"] is False

    # The example does not authorise downloads, and a failed verification is a setup error.
    assert main([*arguments, GEMMA_EXAMPLE, "--download"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "embedding_artifact_setup"

    def failing(_settings: object, **_kwargs: object) -> object:
        raise EmbeddingGemma2ArtifactError()

    monkeypatch.setattr(cli_module, "bootstrap_embeddinggemma2_snapshot", failing)
    assert main([*arguments, GEMMA_EXAMPLE]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "embedding_artifact_setup"
    assert len(observed) == 1


async def test_live_smoke_refuses_embeddinggemma2_before_verification(
    project_root: Path,
) -> None:
    resolved = load_service_settings(GEMMA_EXAMPLE, project_root, "embedding")

    def verifier(_settings: object) -> Path:
        raise AssertionError("the refusal must precede artifact verification")

    with pytest.raises(EmbeddingLiveSmokeError, match="has no implementation for this family"):
        await run_managed_embedding_live_smoke(
            resolved,
            output_directory="runs/embedding-gemma2-refused",
            artifact_verifier=verifier,
        )
