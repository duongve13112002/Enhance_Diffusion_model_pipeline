"""CPU contracts for decision 839 using synthetic artifacts and labelled backend doubles."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import stat
import sys
import threading
import weakref
from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction import cli, embedding_server, managed_embeddings
from image_correction import mistral_multimodal_embedding_artifacts as artifacts
from image_correction import mistral_multimodal_embedding_backend as backend
from image_correction.config import (
    KnowledgeEmbeddingSettings,
    ManagedEmbeddingApiSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
    resolve_runtime_settings,
)
from image_correction.embedding_families import (
    EMBEDDING_IDENTITY_REQUEST_HEADER,
    EMBEDDING_IDENTITY_RESPONSE_HEADER,
    EMBEDDING_IDENTITY_SCHEMA,
    MISTRAL_EMBEDDING_FAMILY,
    MISTRAL_EMBEDDING_MODEL,
    MISTRAL_EMBEDDING_REVISION,
    EmbeddingRunIdentity,
    MistralImageSettings,
    qwen3_vl_prompt_identity,
)
from image_correction.embedding_server import (
    create_managed_embedding_app,
    served_embedding_identity,
)
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy, LeasedBackendFactory
from image_correction.knowledge_runtime import (
    assemble_embedding_service_settings,
    build_managed_embedding_settings,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
    ManagedEmbeddingWorkerExhaustedError,
)
from image_correction.mistral_multimodal_embedding_artifacts import (
    MistralArtifactError,
    open_mistral_snapshot,
)
from image_correction.mistral_multimodal_embedding_backend import (
    MistralMultimodalEmbeddingBackend,
    MistralMultimodalEmbeddingBackendFactory,
    _reviewed_modules,
)
from image_correction.openai_embeddings import (
    EmbeddingRoleProbeEvidence,
    MistralRoleProbeEvidence,
)
from image_correction.qwen_embedding_backend import _parse_device
from image_correction.service_boundary import InboundSecurity

_ROOT = Path(__file__).resolve().parents[2]
_PROFILE = _ROOT / "configs/services/embedding-mistral-multimodal.example.yaml"
_WORKER_TEST_TIMEOUT_SECONDS = 30.0
_SNAPSHOT_METADATA = "fixture-config.json"


def _engine() -> dict[str, Any]:
    profile = load_profile_yaml(_PROFILE.read_text(encoding="utf-8"))
    engine: dict[str, Any] = profile["embedding"]["engine"]
    return engine


def _settings(root: Path, **updates: Any) -> ManagedEmbeddingSettings:
    engine = KnowledgeEmbeddingSettings.model_validate({**_engine(), **updates})
    return build_managed_embedding_settings(
        engine,
        project_root=root,
        snapshot_path=root / "models/fixture",
        cache_path=root / ".cache/mistral",
        temp_path=root / ".tmp/mistral",
    )


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("family", "not_a_family"),
        ("model", "Qwen/Qwen3-VL-Embedding-2B"),
        ("revision", "a" * 40),
        ("dimensions", 768),
        ("instruction", "prefix"),
        ("image_max_soft_tokens", 32),
        ("attention_implementation", "eager"),
        ("dtype", "float16"),
        ("max_length_tokens", True),
        ("max_images_per_input", 2),
        ("max_batch_inputs", 0),
        ("mistral_oom_split_limit", -1),
        ("mistral_oom_split_limit", True),
        ("max_queue_requests", 1),
        ("max_concurrent_requests", 1),
        ("request_timeout_seconds", 0.0),
        ("backend_close_timeout_seconds", -1.0),
        ("batch_window_seconds", -1.0),
        ("mistral_manifest_path", "configs/../outside.json"),
        (
            "mistral_image",
            {"transform": "squash", "size": 29, "use_cv2_resize": False, "opencv_version": None},
        ),
    ],
)
def test_invalid_and_missing_profile_values_are_refused(key: str, invalid: Any) -> None:
    payload = _engine()
    with pytest.raises(ValueError):
        KnowledgeEmbeddingSettings.model_validate({**payload, key: invalid})
    del payload[key]
    with pytest.raises(ValueError):
        KnowledgeEmbeddingSettings.model_validate(payload)


@pytest.mark.parametrize(
    "name",
    [
        "configs/services/embedding-mistral-multimodal.example.yaml",
        "configs/evaluation/embedding-mistral-multimodal-laptop.example.yaml",
        "configs/evaluation/embedding-mistral-multimodal-l40s.example.yaml",
    ],
)
def test_profiles_select_pinned_mistral(name: str) -> None:
    payload = load_profile_yaml((_ROOT / name).read_text(encoding="utf-8"))
    resolved = RuntimeSettings.model_validate(payload)
    assert resolved.embedding is not None
    schema = resolved.embedding.engine
    assert schema.family == MISTRAL_EMBEDDING_FAMILY
    assert schema.mistral_image is not None and schema.mistral_image.max_edge == 448


def test_mistral_cli_serve_and_bootstrap_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(load_profile_yaml(_PROFILE.read_text(encoding="utf-8"))),
        tmp_path,
    )
    venv = tmp_path / ".venv"
    venv.mkdir()
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(cli, "load_service_settings", lambda *_args: resolved)
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_args: resolved)
    served: list[ResolvedRuntimeSettings] = []
    monkeypatch.setattr(cli, "serve_managed_embedding_service", served.append)
    args = argparse.Namespace(config=_PROFILE, project_root=tmp_path)
    assert cli._embedding_serve(args) == 0
    assert served == [resolved]

    settings = _snapshot(tmp_path, monkeypatch)
    monkeypatch.setattr(
        cli, "assemble_embedding_service_settings", lambda _resolved: (settings, None)
    )
    args.download = args.use_hf_token = False
    assert cli._embedding_bootstrap(args) == 0
    assert settings.mistral_manifest_path is not None
    manifest_bytes = (tmp_path / settings.mistral_manifest_path).read_bytes()
    assert json.loads(capsys.readouterr().out)["embedding"] == {
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "acquired": False,
        "runtime_offline_only": True,
    }
    (settings.snapshot_path / "model.safetensors").write_bytes(b"Synthetic weights")
    assert cli._embedding_bootstrap(args) == 2
    for download, token in ((True, False), (False, True), (True, True)):
        args.download, args.use_hf_token = download, token
        assert cli._embedding_bootstrap(args) == 2

    smoke_calls = []

    async def smoke(selected: Any, *, output_directory: str) -> Any:
        smoke_calls.append((selected, output_directory))
        return SimpleNamespace(
            passed=True,
            schema_version="embedding-live-smoke-v3",
            semantic_smoke_passed=True,
            concurrency_passed=True,
            vram_released=True,
            service_closed=True,
            evidence_path=output_directory,
        )

    monkeypatch.setattr(cli, "run_managed_embedding_live_smoke", smoke)
    args.output_dir = "runs/mistral-smoke"
    args.confirm_live = False
    assert cli._embedding_live_smoke(args) == 2
    args.confirm_live = True
    assert cli._embedding_live_smoke(args) == 0
    assert smoke_calls == [(resolved, args.output_dir)]


def test_mistral_listener_and_asgi_use_one_family_specific_composition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = load_profile_yaml(_PROFILE.read_text(encoding="utf-8"))
    payload["embedding"]["preload_libraries_at_startup"] = False
    payload["embedding"]["startup_priming_timeout_seconds"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), tmp_path)
    assembled = []
    factories = []
    apps = []

    def assemble(settings: Any) -> Any:
        result = assemble_embedding_service_settings(settings)
        assembled.append(result)
        return result

    def factory(settings: ManagedEmbeddingSettings) -> object:
        factories.append(settings.family)
        return object()

    monkeypatch.setattr(embedding_server, "assemble_embedding_service_settings", assemble)
    monkeypatch.setattr(backend, "MistralMultimodalEmbeddingBackendFactory", factory)
    monkeypatch.setattr(backend, "mistral_embedding_environment", lambda _: nullcontext())
    monkeypatch.setattr(
        embedding_server, "load_inbound_security", lambda *a, **kw: InboundSecurity("local")
    )
    embedding_server.serve_managed_embedding_service(
        resolved, run_server=lambda app, **_kwargs: apps.append(app)
    )
    direct = embedding_server.compose_managed_embedding_service(resolved)
    assert len(apps) == 1 and len(assembled) == 2
    assert direct.service.settings.family == MISTRAL_EMBEDDING_FAMILY
    assert factories == [MISTRAL_EMBEDDING_FAMILY] * 2


@pytest.mark.parametrize("link_kind", ("symlink", "junction"))
@pytest.mark.parametrize("alias_parent", (False, True))
def test_profile_resolution_refuses_original_snapshot_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link_kind: str, alias_parent: bool
) -> None:
    payload = load_profile_yaml(_PROFILE.read_text(encoding="utf-8"))
    payload["embedding"]["engine"]["snapshot_path"] = "models/alias/fixture"
    directory = tmp_path / "models/alias/fixture"
    directory.mkdir(parents=True)
    settings = RuntimeSettings.model_validate(payload)
    assert (
        resolve_runtime_settings(settings, tmp_path).component_paths["embedding_snapshot"]
        == directory
    )
    original_lstat = Path.lstat
    original_resolve = Path.resolve
    alias = directory.parent if alias_parent else directory
    target = tmp_path / "models/reviewed"
    (target / directory.relative_to(alias)).mkdir(parents=True)

    def lstat(path: Path) -> Any:
        actual = original_lstat(path)
        if path != alias:
            return actual
        return SimpleNamespace(
            st_mode=stat.S_IFLNK if link_kind == "symlink" else actual.st_mode,
            st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if link_kind == "junction" else 0,
        )

    def resolve(path: Path, strict: bool = False) -> Path:
        if path.is_relative_to(alias):
            return original_resolve(target / path.relative_to(alias), strict=strict)
        return original_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(ValueError, match=r"link|reparse"):
        resolve_runtime_settings(settings, tmp_path)


@pytest.mark.parametrize("owner", ("client", "server"))
def test_external_qwen_refuses_reserved_mistral_ids(owner: str) -> None:
    payload = load_profile_yaml((_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    engine = {
        **payload["knowledge"]["embedding"],
        "family": "qwen3_embedding",
        "model": "third-party/custom",
        "prompt_owner": owner,
        "backend_extension_policy": "forbid" if owner == "client" else "input_kind_header_v1",
        "instruction": "Find relevant text." if owner == "client" else None,
    }
    assert KnowledgeEmbeddingSettings.model_validate(engine).family == "qwen3_embedding"
    for reserved in (MISTRAL_EMBEDDING_MODEL, MISTRAL_EMBEDDING_MODEL.swapcase()):
        with pytest.raises(ValueError, match="family does not match"):
            KnowledgeEmbeddingSettings.model_validate({**engine, "model": reserved})


def test_external_mistral_image_preset_agrees_with_modalities() -> None:
    payload = load_profile_yaml((_ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    engine = {
        **payload["knowledge"]["embedding"],
        "family": MISTRAL_EMBEDDING_FAMILY,
        "model": MISTRAL_EMBEDDING_MODEL,
        "backend_revision": MISTRAL_EMBEDDING_REVISION,
        "mistral_role_parity_atol": 0.0001,
        "mistral_image": _engine()["mistral_image"],
    }
    with pytest.raises(ValueError, match="image settings must match"):
        KnowledgeEmbeddingSettings.model_validate(engine)
    text = KnowledgeEmbeddingSettings.model_validate({**engine, "mistral_image": None})
    assert text.modalities == ("text",)
    image = KnowledgeEmbeddingSettings.model_validate(
        {
            **engine,
            "modalities": ["text", "image"],
            "mistral_image": {**engine["mistral_image"], "size": 420},
        }
    )
    assert image.mistral_image is not None and image.mistral_image.size == 420
    with pytest.raises(ValueError, match="image settings must match"):
        KnowledgeEmbeddingSettings.model_validate(
            {**engine, "modalities": ["text", "image"], "mistral_image": None}
        )


def test_served_mistral_identity_binds_precision_and_device_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    before = EmbeddingRunIdentity.model_validate(
        served_embedding_identity(settings, None).as_dict()
    )
    original_read = Path.read_bytes
    original_digest = artifacts.mistral_implementation_sha256()
    for source in ("resources.py", "qwen_embedding_backend.py", "resource_envelope.py"):
        with monkeypatch.context() as change:
            change.setattr(
                Path,
                "read_bytes",
                lambda path, name=source: (
                    original_read(path) + (b"\n# synthetic edit" if path.name == name else b"")
                ),
            )
            assert artifacts.mistral_implementation_sha256() != original_digest, source
            after = EmbeddingRunIdentity.model_validate(
                served_embedding_identity(settings, None).as_dict()
            )
            assert after != before, source
            assert after.sha256() != before.sha256(), source


@given(size=st.integers(min_value=1, max_value=4096))
def test_image_grid_rounds_up_without_aliasing_the_profile(size: int) -> None:
    image = MistralImageSettings(
        transform="keep_ratio", size=size, use_cv2_resize=False, opencv_version=None
    )
    assert 0 <= image.max_edge - size < 28
    assert image.max_edge % 28 == 0
    assert image.evidence()["size"] == size


def _snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, weights: bytes = b"synthetic weights"
) -> ManagedEmbeddingSettings:
    settings = _settings(tmp_path)
    snapshot = settings.snapshot_path
    snapshot.mkdir(parents=True)
    inventory = {artifacts.WEIGHTS_FILE: weights, _SNAPSHOT_METADATA: b"{}"}
    manifest = {
        "schema_version": 1,
        "source": "hugging_face",
        "repository": MISTRAL_EMBEDDING_MODEL,
        "revision": MISTRAL_EMBEDDING_REVISION,
        "platform": None,
        "archives": [],
        "destination": "models/fixture",
        "files": [
            {
                "role": "model",
                "filename": name,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            for name, data in inventory.items()
        ],
    }
    for name, data in inventory.items():
        (snapshot / name).write_bytes(data)
    assert settings.mistral_manifest_path is not None
    path = tmp_path / settings.mistral_manifest_path
    path.parent.mkdir(parents=True)
    encoded = json.dumps(manifest).encode()
    path.write_bytes(encoded)
    monkeypatch.setattr(artifacts, "MISTRAL_MANIFEST_SHA256", hashlib.sha256(encoded).hexdigest())
    return settings


@pytest.mark.parametrize("changed", [b"[]", b"[] "])
def test_snapshot_bytes_are_rechecked_at_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: bytes
) -> None:
    settings = _snapshot(tmp_path, monkeypatch)
    verified = open_mistral_snapshot(settings)
    assert verified.read_metadata()[_SNAPSHOT_METADATA] == b"{}"
    (settings.snapshot_path / _SNAPSHOT_METADATA).write_bytes(changed)
    with pytest.raises(MistralArtifactError):
        verified.read_metadata()


@pytest.mark.parametrize("mutation", ["extra", "missing", "manifest", "hardlink"])
def test_snapshot_inventory_is_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    settings = _snapshot(tmp_path, monkeypatch)
    open_mistral_snapshot(settings)
    target = settings.snapshot_path / _SNAPSHOT_METADATA
    link = tmp_path / "hardlink"
    try:
        if mutation == "extra":
            (settings.snapshot_path / "extra.py").write_text("pass", encoding="utf-8")
        elif mutation == "missing":
            target.unlink()
        elif mutation == "manifest":
            assert settings.mistral_manifest_path is not None
            path = tmp_path / settings.mistral_manifest_path
            path.write_bytes(path.read_bytes() + b" ")
        else:
            link.hardlink_to(target)
            assert target.samefile(link)
            assert target.lstat().st_nlink == 2
        with pytest.raises(MistralArtifactError):
            open_mistral_snapshot(settings)
    finally:
        if mutation == "hardlink":
            link.unlink(missing_ok=True)


@pytest.mark.parametrize("mutation", [None, "truncated", "extended", "same-size"])
def test_checkpoint_stream_checks_bytes_after_inventory_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str | None
) -> None:
    weights = b"x" * (1024 * 1024) + b"y"
    settings = _snapshot(tmp_path, monkeypatch, weights=weights)
    if mutation is None:
        assert artifacts.verify_mistral_snapshot(settings) == artifacts.MISTRAL_MANIFEST_SHA256
        return

    verified = open_mistral_snapshot(settings)
    monkeypatch.setattr(artifacts, "open_mistral_snapshot", lambda _: verified)
    changed = {
        "truncated": weights[:-1],
        "extended": weights + b"z",
        "same-size": weights[:-1] + b"z",
    }
    (settings.snapshot_path / artifacts.WEIGHTS_FILE).write_bytes(changed[mutation])
    with pytest.raises(MistralArtifactError, match="checkpoint could not be verified"):
        artifacts.verify_mistral_snapshot(settings)


@pytest.mark.parametrize("invalid", ["archives", "envelope-key", "member-key", "oversized"])
def test_pinned_manifest_envelope_rejects_invalid_structure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    settings = _snapshot(tmp_path, monkeypatch)
    assert settings.mistral_manifest_path is not None
    path = tmp_path / settings.mistral_manifest_path
    document = json.loads(path.read_bytes())
    if invalid == "archives":
        document["archives"] = [{}]
    elif invalid == "envelope-key":
        document["unreviewed"] = False
    elif invalid == "member-key":
        document["files"][0]["unreviewed"] = False
    payload = json.dumps(document).encode()
    if invalid == "oversized":
        payload = payload.ljust(artifacts._MAX_MANIFEST_BYTES + 1)

        def unexpected_decode(*args: object, **kwargs: object) -> None:
            pytest.fail("oversized manifest reached the JSON parser")

        monkeypatch.setattr(artifacts, "validate_json_bounded", unexpected_decode)
    path.write_bytes(payload)
    monkeypatch.setattr(artifacts, "MISTRAL_MANIFEST_SHA256", hashlib.sha256(payload).hexdigest())
    with pytest.raises(MistralArtifactError, match="manifest or snapshot is invalid"):
        open_mistral_snapshot(settings)


def test_reviewed_modules_do_not_resolve_sibling_files_from_cache() -> None:
    source = dict.fromkeys((f"{name}.py" for name in backend._MODULES), b"")
    source["modeling_mistral_contrastive.py"] = b"from .unexpected import value"
    with pytest.raises(ModuleNotFoundError), _reviewed_modules(source):
        pytest.fail("unexpected package code ran")


def test_loader_passes_only_authenticated_state_and_applies_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(
        tmp_path,
        dtype="float32",
        mistral_image={
            "transform": "squash",
            "size": 420,
            "use_cv2_resize": False,
            "opencv_version": None,
        },
    )
    trace: list[str] = []
    model = SimpleNamespace()
    model.eval = lambda: model

    class VerifiedSnapshotDouble:
        def read_metadata(self) -> dict[str, bytes]:
            trace.append("metadata")
            return {"config.json": b"{}", "tokenizer_config.json": b"{}", "tokenizer.json": b"{}"}

        def read(self, name: str) -> bytes:
            assert name == "model.safetensors"
            trace.append("verified state bytes")
            return b"verified synthetic data"

    def deserialize(payload: bytes) -> dict[str, object]:
        assert payload == b"verified synthetic data"
        trace.append("deserialize")
        return {"synthetic": object()}

    def deserialize_model(path: None, **kwargs: Any) -> tuple[object, dict[str, list[object]]]:
        assert path is None and "synthetic" in kwargs["state_dict"]
        assert kwargs["local_files_only"] and kwargs["use_safetensors"]
        assert kwargs["output_loading_info"] and kwargs["dtype"] == "f32"
        trace.append("construct model")
        return model, {
            key: [] for key in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")
        }

    compiled = {
        "configuration_mistral_contrastive": SimpleNamespace(
            MistralContrastiveConfig=lambda **kwargs: SimpleNamespace(
                projection_dim=1024, eos_token_id=2
            )
        ),
        "modeling_mistral_contrastive": SimpleNamespace(
            MistralContrastiveModel=SimpleNamespace(from_pretrained=deserialize_model)
        ),
        "image_processing_mistral_contrastive": SimpleNamespace(
            MistralContrastiveImageProcessor=SimpleNamespace
        ),
    }
    imports = {
        "safetensors.torch": SimpleNamespace(load=deserialize),
        "tokenizers": SimpleNamespace(Tokenizer=SimpleNamespace(from_str=lambda _value: object())),
        "transformers.tokenization_utils_tokenizers": SimpleNamespace(
            TokenizersBackend=lambda **kwargs: SimpleNamespace(
                padding_side=kwargs["padding_side"], eos_token_id=2, pad_token_id=11
            )
        ),
    }
    monkeypatch.setattr(
        backend, "open_mistral_snapshot", lambda _settings: VerifiedSnapshotDouble()
    )
    monkeypatch.setattr(backend, "_reviewed_modules", lambda _metadata: nullcontext(compiled))
    monkeypatch.setattr(backend, "importlib", SimpleNamespace(import_module=imports.__getitem__))

    loaded, tokenizer, processor = backend._load_components(
        settings, _parse_device("cpu"), SimpleNamespace(float32="f32")
    )
    assert loaded is model
    assert tokenizer.padding_side == "right"
    assert (processor.transform, processor.size, processor.use_cv2_resize) == ("squash", 420, False)
    assert trace == ["metadata", "verified state bytes", "deserialize", "construct model"]


def test_image_preset_exceeding_host_memory_is_refused() -> None:
    payload = _engine()
    preset = {**payload["mistral_image"], "size": 500_000}
    with pytest.raises(ValueError, match=r"exceeds resources\.ram_budget_bytes"):
        KnowledgeEmbeddingSettings.model_validate({**payload, "mistral_image": preset})


def test_mistral_identity_changes_with_image_preset_and_does_not_relax_qwen(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    payload = served_embedding_identity(settings, None).as_dict()
    identity = EmbeddingRunIdentity.model_validate(payload)
    assert identity.query_prompt_sha256 == identity.document_prompt_sha256
    image = payload["mistral_image"]
    alternate = EmbeddingRunIdentity.model_validate(
        {**payload, "mistral_image": {**image, "size": 420}}
    )
    assert identity.sha256() != alternate.sha256()
    with pytest.raises(ValueError, match="Extra inputs are not permitted"):
        EmbeddingRunIdentity.model_validate(
            {**payload, "mistral_image": {**image, "unreviewed": False}}
        )
    qwen = qwen3_vl_prompt_identity(
        instruction="Retrieve the matching object.",
        dtype="bfloat16",
        allow_tf32=False,
        max_length_tokens=2048,
        dimensions=1024,
        modalities=("text", "image"),
    ).as_dict()
    assert EmbeddingRunIdentity.model_validate(qwen).sha256() != identity.sha256()
    with pytest.raises(ValueError, match="Mistral embedding run identity is invalid"):
        EmbeddingRunIdentity.model_validate(
            {**payload, "prompt_template_id": qwen["prompt_template_id"]}
        )
    with pytest.raises(ValueError, match="Mistral identity fields"):
        EmbeddingRunIdentity.model_validate({**qwen, "mistral_image": None})
    with pytest.raises(ValueError):
        EmbeddingRunIdentity.model_validate({**payload, "family": "qwen3_vl_embedding"})


def test_raw_mistral_evidence_is_family_specific(tmp_path: Path) -> None:
    identity = served_embedding_identity(_settings(tmp_path), None).as_dict()
    roles = [
        {
            "input_kind": kind,
            "header_value": f"{kind}-v1",
            "acknowledged_value": f"{kind}-v1",
            "response_sha256": "a" * 64,
            "vectors_sha256": "b" * 64,
        }
        for kind in ("query", "document")
    ]
    fields = {
        "protocol": "openai_embeddings",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/embeddings",
        "base_url": "http://127.0.0.1:8100/v1",
        "model": MISTRAL_EMBEDDING_MODEL,
        "backend_revision": MISTRAL_EMBEDDING_REVISION,
        "dimensions": 1024,
        "encoding_format": "float",
        "backend_extension_policy": "input_kind_header_v1",
        "observed_batch_size": 2,
        "roles": roles,
    }
    qualified = {
        **fields,
        "probe_revision": "openai_embeddings_mistral_role_probe_v1",
        "identity": identity,
        "parity_atol": 0.001,
        "observed_max_delta": 0.0,
        "contrast_vector_sha256": ("a" * 64, "b" * 64),
    }
    assert (
        MistralRoleProbeEvidence.model_validate(qualified).identity.family
        == MISTRAL_EMBEDDING_FAMILY
    )
    with pytest.raises(ValueError):
        EmbeddingRoleProbeEvidence.model_validate(
            {**fields, "probe_revision": "openai_embeddings_role_probe_v1"}
        )
    with pytest.raises(ValueError):
        MistralRoleProbeEvidence.model_validate({**qualified, "observed_max_delta": 0.002})


class _TensorDouble:
    """CPU-only stand-in carrying just the tensor operations used by the adapter."""

    def __init__(self, values: Sequence[Sequence[float]], dtype: str = "f32") -> None:
        self.values = values
        self.dtype = dtype
        self.shape = (len(values), len(values[0]))

    def to(self, *args: Any, **kwargs: Any) -> _TensorDouble:
        return self

    def cpu(self) -> _TensorDouble:
        return self

    def tolist(self) -> Sequence[Sequence[float]]:
        return self.values


class _TokenizerDouble:
    eos_token_id = 2
    pad_token_id = 11
    all_special_tokens = ("</s>",)

    def __call__(self, texts: list[str], **kwargs: object) -> SimpleNamespace:
        assert kwargs["truncation"] is False
        rows = [[1, *map(ord, text), 2] for text in texts]
        longest = max(map(len, rows))
        return SimpleNamespace(
            input_ids=_TensorDouble([row + [11] * (longest - len(row)) for row in rows]),
            attention_mask=_TensorDouble(
                [[1] * len(row) + [0] * (longest - len(row)) for row in rows]
            ),
        )


class _ModelDouble:
    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions
        self.text_calls: list[int] = []
        self.image_calls: list[int] = []
        self.bad_vectors = False

    def _vectors(self, values: list[int]) -> _TensorDouble:
        return _TensorDouble(
            [
                [float(not self.bad_vectors and index == value) for index in range(self.dimensions)]
                for value in values
            ]
        )

    def get_text_features(self, ids: _TensorDouble, mask: _TensorDouble) -> _TensorDouble:
        self.text_calls.append(len(ids.values))
        return self._vectors([int(sum(row)) for row in mask.values])

    def get_image_features(self, pixels: list[_TensorDouble]) -> _TensorDouble:
        self.image_calls.append(len(pixels))
        return self._vectors([int(pixel.values[0][0]) for pixel in pixels])


class _OutOfMemoryDoubleError(RuntimeError):
    """CPU-only stand-in for the allocator's typed exhaustion."""


class _OOMModelDouble(_ModelDouble):
    def __init__(self, dimensions: int, max_inputs: int) -> None:
        super().__init__(dimensions)
        self.max_inputs = max_inputs

    def get_text_features(self, ids: _TensorDouble, mask: _TensorDouble) -> _TensorDouble:
        if len(ids.values) > self.max_inputs:
            self.text_calls.append(len(ids.values))
            raise _OutOfMemoryDoubleError("synthetic allocator exhaustion")
        return super().get_text_features(ids, mask)


@pytest.fixture
def doubles(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(backend, "torch_tf32_scope", lambda _torch, _policy: nullcontext())
    monkeypatch.setattr(backend, "_release", lambda _torch, _device, _fraction: None)
    yield


def _worker(
    settings: ManagedEmbeddingSettings, model: _ModelDouble
) -> MistralMultimodalEmbeddingBackend:
    torch = SimpleNamespace(
        Tensor=_TensorDouble,
        float32="f32",
        bfloat16="bf16",
        inference_mode=nullcontext,
        OutOfMemoryError=_OutOfMemoryDoubleError,
    )
    return MistralMultimodalEmbeddingBackend(
        settings,
        _parse_device("cpu"),
        torch,
        model,
        _TokenizerDouble(),
        lambda images: {"pixel_values": [_TensorDouble([[image.width]]) for image in images]},
        None,
    )


@pytest.mark.asyncio
async def test_batched_text_is_scalar_equivalent_and_ordered(tmp_path: Path, doubles: None) -> None:
    settings = _settings(tmp_path)
    model = _ModelDouble(settings.dimensions)
    worker = _worker(settings, model)
    try:
        items = ("a", "abcd", "a")
        batched = await worker.encode_role(items, role="query")
        scalar = [await worker.encode_role((text,), role="document") for text in items]
        assert isinstance(batched, ManagedEmbeddingBackendResult)
        assert batched.token_counts == (3, 6, 3)
        assert all(isinstance(result, ManagedEmbeddingBackendResult) for result in scalar)
        assert batched.vectors == tuple(
            result.vectors[0]
            for result in scalar
            if isinstance(result, ManagedEmbeddingBackendResult)
        )
        assert model.text_calls == [3, 1, 1, 1]
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_real_scheduler_microbatches_the_cpu_double(tmp_path: Path, doubles: None) -> None:
    settings = _settings(tmp_path, batch_window_seconds=0.05)
    model = _ModelDouble(settings.dimensions)

    async def load(settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        assert device_id == "CUDA0"
        return _worker(settings, model)

    async with ManagedEmbeddingService(settings, load) as service:
        result = await asyncio.gather(service.embed(("a",)), service.embed(("abc",)))
        assert [item.prompt_tokens for item in result] == [3, 5]
        assert model.text_calls == [2]


@pytest.mark.asyncio
async def test_mistral_merged_oom_splits_in_order(tmp_path: Path, doubles: None) -> None:
    settings = _settings(tmp_path, batch_window_seconds=0.05)
    model = _OOMModelDouble(settings.dimensions, max_inputs=2)

    async def load(settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        return _worker(settings, model)

    async with ManagedEmbeddingService(settings, load) as service:
        first, second = await asyncio.gather(
            service.embed(("a", "abc")), service.embed(("abcdef", "ab"))
        )
        assert [first.prompt_tokens, second.prompt_tokens] == [8, 12]
        assert [vector.index(1.0) for vector in (*first.vectors, *second.vectors)] == [3, 5, 8, 4]
        assert model.text_calls == [4, 2, 2]
        assert service.snapshot().max_observed_batch_requests == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("limit", "model_capacity", "timeout_drain"),
    [
        pytest.param(0, 1, False, id="split-budget"),
        pytest.param(2, 0, False, id="singleton"),
        pytest.param(2, 0, True, id="timeout-drain"),
    ],
)
async def test_mistral_oom_limit_or_singleton_exhaustion_retires_worker(
    tmp_path: Path,
    doubles: None,
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    model_capacity: int,
    timeout_drain: bool,
) -> None:
    settings = _settings(tmp_path, mistral_oom_split_limit=limit)
    assert settings.mistral_oom_split_limit == limit
    models = [
        _OOMModelDouble(settings.dimensions, model_capacity),
        _ModelDouble(settings.dimensions),
    ]
    workers: list[MistralMultimodalEmbeddingBackend] = []
    first_loading = asyncio.Event()
    continue_loading = asyncio.Event()
    follower_started = asyncio.Event()
    draining = asyncio.Event()

    async def delayed_exhaustion(*args: Any, **kwargs: Any) -> None:
        await draining.wait()
        raise ManagedEmbeddingWorkerExhaustedError(
            "managed_embedding_backend_unavailable", "synthetic exhaustion during timeout drain"
        )

    async def load(
        settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> MistralMultimodalEmbeddingBackend:
        if workers:
            close = workers[0]._close_task
            assert close is not None and close.done() and close.exception() is None
        worker = _worker(settings, models[len(workers)])
        workers.append(worker)
        if len(workers) == 1:
            if timeout_drain:
                monkeypatch.setattr(worker, "encode_role_before", delayed_exhaustion)
            first_loading.set()
            await continue_loading.wait()
        return worker

    service = ManagedEmbeddingService(settings, load)

    async def first_request() -> str:
        with pytest.raises(ManagedEmbeddingError) as failure:
            await service.embed(("a", "ab"))
        return failure.value.code

    async def follower_request() -> int | None:
        follower_started.set()
        result = await service.embed(("abc",), input_kind="document")
        return result.prompt_tokens

    if timeout_drain:
        remaining = service._remaining_seconds
        drain = managed_embeddings._drain_backend_operation

        def first_encode_deadline(batch: Any) -> float:
            if workers and batch[0].input_kind == "query":
                return 0.01
            return remaining(batch)

        async def observe_drain(task: asyncio.Task[object]) -> bool:
            draining.set()
            return await drain(task)

        monkeypatch.setattr(service, "_remaining_seconds", first_encode_deadline)
        monkeypatch.setattr(managed_embeddings, "_drain_backend_operation", observe_drain)

    async with service, asyncio.timeout(_WORKER_TEST_TIMEOUT_SECONDS), asyncio.TaskGroup() as group:
        first = group.create_task(first_request())
        try:
            await first_loading.wait()
            follower = group.create_task(follower_request())
            await follower_started.wait()
            assert service.snapshot().queue_depth == 1
        finally:
            continue_loading.set()
        expected = "managed_embedding_backend_unavailable"
        if timeout_drain:
            expected = "managed_embedding_timeout"
        assert await first == expected
        assert await follower == 5
        assert len(workers) == 2

    expected_attempts = [2] if limit == 0 else [2, 1]
    assert models[0].text_calls == ([] if timeout_drain else expected_attempts)
    assert models[1].text_calls == [1]


@pytest.mark.asyncio
async def test_mistral_oom_split_deadline_prevents_next_forward(
    tmp_path: Path, doubles: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    model = _OOMModelDouble(settings.dimensions, 1)
    worker = _worker(settings, model)
    times = iter((0.0, 1.0))
    monkeypatch.setattr(backend, "monotonic", lambda: next(times))
    try:
        with pytest.raises(ManagedEmbeddingError) as failure:
            await worker.encode_role_before(("a", "ab"), role="document", deadline=1.0)
        assert failure.value.code == "managed_embedding_timeout"
        assert model.text_calls == [2]
    finally:
        await worker.aclose()


@pytest.mark.asyncio
async def test_mistral_cancelled_forward_retains_lease_until_worker_drops_model(
    tmp_path: Path, doubles: None
) -> None:
    started = threading.Event()
    finish = threading.Event()

    class BlockingModel(_ModelDouble):
        def get_text_features(self, ids: _TensorDouble, mask: _TensorDouble) -> _TensorDouble:
            started.set()
            if not finish.wait(5):
                raise RuntimeError("test did not release the CPU forward")
            return super().get_text_features(ids, mask)

    settings = _settings(tmp_path)
    manager = GpuLeaseManager(GpuLeasePolicy("host_lease", tmp_path / "leases", 1.0))
    models = []

    async def load(_settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        model = BlockingModel(settings.dimensions)
        models.append(weakref.ref(model))
        return _worker(settings, model)

    service = ManagedEmbeddingService(settings, LeasedBackendFactory(load, manager))
    caller = asyncio.create_task(service.embed(("text",)))
    try:
        assert await asyncio.to_thread(started.wait, 5)
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        assert manager.snapshot()["held_gpu_ids"] == [0] and models[0]() is not None
    finally:
        finish.set()
        await service.close()
    assert manager.snapshot()["held_gpu_ids"] == [] and models[0]() is None


@pytest.mark.asyncio
async def test_mistral_load_oom_runs_cleanup_before_releasing_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, doubles: None
) -> None:
    settings = _settings(tmp_path)
    manager = GpuLeaseManager(GpuLeasePolicy("host_lease", tmp_path / "leases", 1.0))
    factory = MistralMultimodalEmbeddingBackendFactory(settings)
    fractions = []
    cleanup = []
    torch = SimpleNamespace(
        cuda=SimpleNamespace(
            get_device_properties=lambda _: SimpleNamespace(total_memory=16_000_000_000),
            get_per_process_memory_fraction=lambda _: 1.0,
            set_per_process_memory_fraction=lambda value, index: fractions.append((value, index)),
        ),
        set_num_threads=lambda _: None,
    )
    inventory = SimpleNamespace(
        host=SimpleNamespace(available_bytes=settings.max_ram_bytes),
        devices=(SimpleNamespace(device_id=0, available_bytes=16_000_000_000),),
    )

    def fail_load(*args: Any) -> None:
        raise _OutOfMemoryDoubleError("synthetic load exhaustion")

    monkeypatch.setattr(factory, "preload_libraries", lambda: None)
    monkeypatch.setattr(backend, "importlib", SimpleNamespace(import_module=lambda _: torch))
    monkeypatch.setattr(backend, "require_owned_torch_precision", lambda _: None)
    monkeypatch.setattr(backend, "validate_managed_cuda_environment", lambda: None)
    monkeypatch.setattr(backend, "discover_resource_inventory", lambda *_: inventory)
    monkeypatch.setattr(backend, "validate_device_dtype", lambda *_: None)
    monkeypatch.setattr(backend, "open_mistral_snapshot", lambda _: SimpleNamespace(weight_bytes=1))
    monkeypatch.setattr(backend, "_load_components", fail_load)
    monkeypatch.setattr(
        backend,
        "_release",
        lambda _torch, _device, fraction: cleanup.append(
            (manager.snapshot()["held_gpu_ids"], fraction)
        ),
    )
    with pytest.raises(ManagedEmbeddingError) as failure:
        await LeasedBackendFactory(factory, manager)(settings, device_id="CUDA0")
    assert failure.value.code == "managed_embedding_backend_unavailable"
    assert cleanup == [([0], 1.0)] and len(fractions) == 1
    assert manager.snapshot()["held_gpu_ids"] == []


@pytest.mark.asyncio
async def test_bad_tokens_bad_vectors_and_close_are_refused(tmp_path: Path, doubles: None) -> None:
    settings = _settings(tmp_path, max_length_tokens=4)
    model = _ModelDouble(settings.dimensions)
    worker = _worker(settings, model)
    try:
        for text in ("more than four tokens", "a</s>"):
            with pytest.raises(ManagedEmbeddingError):
                await worker.encode_role((text,), role="query")
        assert not model.text_calls
        model.bad_vectors = True
        with pytest.raises(ManagedEmbeddingError, match="non-unit"):
            await worker.encode_role(("a",), role="query")
    finally:
        await worker.aclose()
    with pytest.raises(ManagedEmbeddingError, match="closed"):
        await worker.encode_role(("a",), role="query")


@pytest.mark.asyncio
async def test_factory_does_not_default_to_a_different_family(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    factory = MistralMultimodalEmbeddingBackendFactory(settings)
    with pytest.raises(ManagedEmbeddingError, match="selection"):
        await factory(settings.model_copy(update={"family": "embeddinggemma2"}), device_id="CUDA0")
    with pytest.raises(ManagedEmbeddingError, match="selection"):
        await factory(settings, device_id="CUDA1")


def test_http_ragged_images_bind_the_identity_and_count_zero_text_tokens(
    tmp_path: Path, doubles: None
) -> None:
    settings = _settings(tmp_path)
    model = _ModelDouble(settings.dimensions)

    async def load(settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        return _worker(settings, model)

    payload = load_profile_yaml(_PROFILE.read_text(encoding="utf-8"))
    api = ManagedEmbeddingApiSettings.model_validate(payload["embedding"]["api"])
    app = create_managed_embedding_app(
        service=ManagedEmbeddingService(settings, load),
        api_settings=api,
        model=settings.model,
        dimensions=settings.dimensions,
    )
    messages = []
    for width in (9, 17, 9):
        encoded = io.BytesIO()
        Image.new("RGBA", (width, 7), (127, 23, 70, 0)).save(encoded, "PNG")
        uri = "data:image/png;base64," + base64.b64encode(encoded.getvalue()).decode("ascii")
        messages.append(
            [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": uri}}]}]
        )
    with TestClient(app) as client:
        info = client.get("/v1/service-info")
        response = client.post(
            "/v1/embeddings",
            json={"model": settings.model, "messages": messages},
            headers={EMBEDDING_IDENTITY_REQUEST_HEADER: EMBEDDING_IDENTITY_SCHEMA},
        )
    assert info.status_code == 200
    identity = EmbeddingRunIdentity.from_service_info(info.json())
    assert response.status_code == 200, response.json()
    assert response.headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] == identity.sha256()
    body = response.json()
    assert body["usage"] == {"prompt_tokens": 0, "total_tokens": 0}
    assert [item["embedding"].index(1.0) for item in body["data"]] == [9, 17, 9]
    assert model.image_calls == [3]
    assert identity.mistral_image == settings.mistral_image
