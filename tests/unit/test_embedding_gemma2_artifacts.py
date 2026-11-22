"""Offline tests for the pinned EmbeddingGemma 2 artifact contract (R3-E2).

Evidence class: ``unit``. A tiny fixture snapshot with the exact 14 role and filename
pairs stands in for the real 1.5 GB snapshot; the checked-in manifest itself is checked
for its canonical hash and pinned identity.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from image_correction import embedding_gemma2_artifacts as artifacts
from image_correction.embedding_gemma2_artifacts import (
    EMBEDDINGGEMMA2_MANIFEST_PATH,
    EMBEDDINGGEMMA2_MANIFEST_SHA256,
    EMBEDDINGGEMMA2_SNAPSHOT_BYTES,
    EmbeddingGemma2ArtifactError,
    EmbeddingGemma2Pooling,
    bootstrap_embeddinggemma2_snapshot,
    load_embeddinggemma2_pooling,
    load_embeddinggemma2_prompts,
    verify_embeddinggemma2_snapshot,
)
from image_correction.managed_embeddings import ManagedEmbeddingSettings
from image_correction.model_artifacts import (
    ArtifactBootstrapper,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactManifest,
    ArtifactRole,
    ArtifactSource,
    DownloadPolicy,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPaths
from tests.support.bootstrap_budgets import bootstrap_budgets
from tests.support.resource_profiles import embedding_resource_block

_REVISION = "914f7f89142e33e77833254d9c9b90c3cef7303b"
_ENTRIES = (
    (ArtifactRole.MODEL_CONFIG, "1_Pooling/config.json"),
    (ArtifactRole.MODEL_CONFIG, "2_Normalize/config.json"),
    (ArtifactRole.DOCUMENTATION, "README.md"),
    (ArtifactRole.PROCESSOR, "chat_template.jinja"),
    (ArtifactRole.MODEL_CONFIG, "config.json"),
    (ArtifactRole.MODEL_CONFIG, "config_sentence_transformers.json"),
    (ArtifactRole.MODEL, "model.safetensors"),
    (ArtifactRole.MODEL_CONFIG, "modules.json"),
    (ArtifactRole.PROCESSOR, "preprocessor_config.json"),
    (ArtifactRole.PROCESSOR, "processor_config.json"),
    (ArtifactRole.MODEL_CONFIG, "sentence_bert_config.json"),
    (ArtifactRole.TOKENIZER, "tokenizer.json"),
    (ArtifactRole.TOKENIZER, "tokenizer.model"),
    (ArtifactRole.TOKENIZER, "tokenizer_config.json"),
)
# The prompt map and pooling module of the pinned snapshot (read on CPU in R3-E2).
_PROMPTS = {
    "prompts": {
        "SearchQuery": "task: search result | query: ",
        "QuestionAnswering": "task: question answering | query: ",
        "FactChecking": "task: fact checking | query: ",
        "CodeRetrieval": "task: code retrieval | query: ",
        "Document": "title: none | text: ",
    },
    "default_prompt_name": None,
}
_POOLING = {"embedding_dimension": 768, "pooling_mode": "mean", "include_prompt": True}


def _settings(root: Path, **overrides: object) -> ManagedEmbeddingSettings:
    values: dict[str, object] = {
        "allow_tf32": False,
        "provider": "managed_local",
        "family": "embeddinggemma2",
        "model": "google/embeddinggemma-2",
        "revision": _REVISION,
        "project_root": root,
        "snapshot_path": root / "models/embeddings/test-gemma2",
        "allow_download": False,
        "dimensions": 768,
        "instruction": None,
        "query_prompt_name": "SearchQuery",
        "document_prompt_name": "Document",
        "modalities": ("text",),
        "resources": embedding_resource_block(ram=4_000_000_000),
        "dtype": "float32",
        "attention_implementation": "eager",
        "max_length_tokens": 512,
        "max_batch_inputs": 4,
        "max_concurrent_requests": 2,
        "max_queue_requests": 2,
        "max_input_characters": 128,
        "max_total_characters": 256,
        "request_timeout_seconds": 1.0,
        "close_timeout_seconds": 1.0,
        "backend_close_timeout_seconds": 1.0,
        "batch_window_seconds": 0.0,
        "idle_ram_tolerance_bytes": 64_000_000,
        "resource_probe_timeout_seconds": 1.0,
        "cache_path": root / ".cache/embedding-test",
        "temp_path": root / ".tmp/embedding-test",
    }
    values.update(overrides)
    return ManagedEmbeddingSettings.model_validate(values)


def _payloads(
    *,
    prompts: object = _PROMPTS,
    pooling: object = _POOLING,
) -> dict[str, bytes]:
    payloads = {name: f"fixture:{name}".encode() for _role, name in _ENTRIES}
    payloads["config_sentence_transformers.json"] = json.dumps(prompts).encode()
    payloads["1_Pooling/config.json"] = json.dumps(pooling).encode()
    return payloads


def _manifest(payloads: dict[str, bytes], *, revision: str = _REVISION) -> ArtifactManifest:
    return ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="google/embeddinggemma-2",
        revision=revision,
        destination="models/embeddings/test-gemma2",
        files=tuple(
            ArtifactFile(
                role=role,
                filename=name,
                sha256=hashlib.sha256(payloads[name]).hexdigest(),
                size_bytes=len(payloads[name]),
            )
            for role, name in _ENTRIES
        ),
    )


class _Downloader:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads
        self.requests: list[str] = []

    def download(self, request: ArtifactDownloadRequest) -> Path:
        self.requests.append(request.artifact.filename)
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        request.destination_file.write_bytes(self.payloads[request.artifact.filename])
        return request.destination_file


def _bind_manifest(
    monkeypatch: pytest.MonkeyPatch,
    manifest: ArtifactManifest,
    payloads: dict[str, bytes],
) -> None:
    monkeypatch.setattr(artifacts, "load_artifact_manifest", lambda *_args: manifest)
    monkeypatch.setattr(artifacts, "EMBEDDINGGEMMA2_MANIFEST_SHA256", manifest.sha256)
    monkeypatch.setattr(
        artifacts,
        "EMBEDDINGGEMMA2_SNAPSHOT_BYTES",
        sum(len(value) for value in payloads.values()),
    )


def _install_fixture(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    **payload_overrides: object,
) -> ManagedEmbeddingSettings:
    payloads = _payloads(**payload_overrides)
    manifest = _manifest(payloads)
    ArtifactBootstrapper(
        ProjectPaths(root),
        _Downloader(payloads),
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=3600.0,
        lock_timeout_seconds=30.0,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    ).ensure(manifest)
    _bind_manifest(monkeypatch, manifest, payloads)
    return _settings(root)


def test_checked_in_manifest_is_exact_and_hash_bound(project_root: Path) -> None:
    manifest = load_artifact_manifest(ProjectPaths(project_root), EMBEDDINGGEMMA2_MANIFEST_PATH)

    assert manifest.sha256 == EMBEDDINGGEMMA2_MANIFEST_SHA256
    assert manifest.source is ArtifactSource.HUGGING_FACE
    assert manifest.repository == "google/embeddinggemma-2"
    assert manifest.revision == _REVISION
    assert manifest.destination == (
        "models/embeddings/embeddinggemma-2-914f7f89142e33e77833254d9c9b90c3cef7303b"
    )
    assert {(item.role, item.filename) for item in manifest.files} == set(_ENTRIES)
    assert sum(item.size_bytes or 0 for item in manifest.files) == EMBEDDINGGEMMA2_SNAPSHOT_BYTES
    assert EMBEDDINGGEMMA2_SNAPSHOT_BYTES == 1_525_808_822
    assert manifest.archives == () and manifest.platform is None
    # The private validator accepts exactly this manifest.
    artifacts._validate_manifest(manifest)


def test_verifier_accepts_only_the_complete_exact_snapshot(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch)

    assert verify_embeddinggemma2_snapshot(settings) == settings.snapshot_path.resolve()


@pytest.mark.parametrize(
    "mutation",
    ["size", "hash", "extra", "missing", "nested_missing", "symlink"],
)
def test_verifier_rejects_a_mutated_snapshot(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch)
    snapshot = settings.snapshot_path
    weights = snapshot / "model.safetensors"
    if mutation == "size":
        weights.write_bytes(weights.read_bytes() + b"x")
    elif mutation == "hash":
        original = weights.read_bytes()
        weights.write_bytes(bytes([original[0] ^ 1]) + original[1:])
    elif mutation == "extra":
        (snapshot / "audio_tower.safetensors").write_bytes(b"unexpected")
    elif mutation == "missing":
        (snapshot / "tokenizer.model").unlink()
    elif mutation == "nested_missing":
        (snapshot / "2_Normalize" / "config.json").unlink()
    else:
        target = project_tmp / ".tmp/symlink-target.bin"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(weights.read_bytes())
        weights.unlink()
        try:
            weights.symlink_to(target)
        except OSError:
            pytest.skip("filesystem symlink creation is unavailable")

    with pytest.raises(EmbeddingGemma2ArtifactError):
        verify_embeddinggemma2_snapshot(settings)


@pytest.mark.parametrize(
    "drift",
    ["revision", "repository", "manifest_sha256", "snapshot_bytes", "file_set", "role"],
)
def test_verifier_rejects_a_manifest_that_is_not_the_approved_one(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch)
    payloads = _payloads()
    manifest = _manifest(payloads)
    if drift == "revision":
        manifest = _manifest(payloads, revision="0" * 40)
    elif drift == "repository":
        manifest = dataclasses.replace(manifest, repository="google/embeddinggemma-300m")
    elif drift == "file_set":
        files = tuple(item for item in manifest.files if item.filename != "tokenizer.model")
        manifest = dataclasses.replace(manifest, files=files)
    elif drift == "role":
        files = tuple(
            dataclasses.replace(item, role=ArtifactRole.TOKENIZER)
            if item.filename == "README.md"
            else item
            for item in manifest.files
        )
        manifest = dataclasses.replace(manifest, files=files)
    _bind_manifest(monkeypatch, manifest, payloads)
    if drift == "manifest_sha256":
        monkeypatch.setattr(artifacts, "EMBEDDINGGEMMA2_MANIFEST_SHA256", "f" * 64)
    elif drift == "snapshot_bytes":
        monkeypatch.setattr(artifacts, "EMBEDDINGGEMMA2_SNAPSHOT_BYTES", 1_525_808_822)

    with pytest.raises(EmbeddingGemma2ArtifactError):
        verify_embeddinggemma2_snapshot(settings)
    with pytest.raises(EmbeddingGemma2ArtifactError):
        load_embeddinggemma2_prompts(settings)


def test_verifier_and_loaders_refuse_another_family(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fixture(project_tmp, monkeypatch)
    qwen = ManagedEmbeddingSettings.model_validate(
        {
            **_settings(project_tmp).model_dump(),
            "family": "qwen3_embedding",
            "model": "Qwen/Qwen3-Embedding-0.6B",
            "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            "instruction": "Retrieve evidence.",
            "query_prompt_name": None,
            "document_prompt_name": None,
            "dimensions": 32,
        }
    )

    for call in (
        verify_embeddinggemma2_snapshot,
        load_embeddinggemma2_prompts,
        load_embeddinggemma2_pooling,
    ):
        with pytest.raises(EmbeddingGemma2ArtifactError):
            call(qwen)


def test_bootstrap_downloads_only_under_an_enabled_policy(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads = _payloads()
    manifest = _manifest(payloads)
    _bind_manifest(monkeypatch, manifest, payloads)
    settings = _settings(project_tmp)
    refused = _Downloader(payloads)

    with pytest.raises(EmbeddingGemma2ArtifactError):
        bootstrap_embeddinggemma2_snapshot(
            settings,
            policy=DownloadPolicy(enabled=False),
            downloader=refused,
        )
    assert refused.requests == []
    with pytest.raises(EmbeddingGemma2ArtifactError):
        # Acquisition without the configured lock bounds fails closed.
        bootstrap_embeddinggemma2_snapshot(
            settings,
            policy=DownloadPolicy(enabled=True),
            downloader=refused,
        )
    assert refused.requests == []
    with pytest.raises(EmbeddingGemma2ArtifactError):
        verify_embeddinggemma2_snapshot(settings)

    downloader = _Downloader(payloads)
    verified = bootstrap_embeddinggemma2_snapshot(
        settings,
        policy=DownloadPolicy(enabled=True),
        downloader=downloader,
        **bootstrap_budgets(),
    )

    assert verified.downloaded is True
    assert verified.directory == settings.snapshot_path.resolve()
    assert sorted(downloader.requests) == sorted(name for _role, name in _ENTRIES)
    assert verify_embeddinggemma2_snapshot(settings) == verified.directory


def test_prompt_and_pooling_loaders_read_the_verified_files(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch)

    prompts = load_embeddinggemma2_prompts(settings)
    assert (prompts.query_prompt_name, prompts.query) == (
        "SearchQuery",
        "task: search result | query: ",
    )
    assert (prompts.document_prompt_name, prompts.document) == ("Document", "title: none | text: ")
    other = _settings(project_tmp, query_prompt_name="CodeRetrieval")
    assert load_embeddinggemma2_prompts(other).query == "task: code retrieval | query: "
    assert load_embeddinggemma2_pooling(settings) == EmbeddingGemma2Pooling(
        embedding_dimension=768,
        pooling_mode="mean",
        include_prompt=True,
    )

    # A prompt file edited after verification no longer matches its manifest hash.
    prompt_file = settings.snapshot_path / "config_sentence_transformers.json"
    edited = json.loads(prompt_file.read_text(encoding="utf-8"))
    edited["prompts"]["SearchQuery"] = "task: search result | query:  "
    prompt_file.write_text(json.dumps(edited), encoding="utf-8")
    with pytest.raises(EmbeddingGemma2ArtifactError):
        load_embeddinggemma2_prompts(settings)


@pytest.mark.parametrize(
    "prompts",
    [
        {},
        {"prompts": ["task: search result | query: "]},
        {"prompts": {"Document": "title: none | text: "}},
        {"prompts": {"SearchQuery": "task: search result | query: "}},
        {"prompts": {"SearchQuery": "", "Document": "title: none | text: "}},
        {"prompts": {"SearchQuery": 7, "Document": "title: none | text: "}},
        {"prompts": {"SearchQuery": "q" * 1_025, "Document": "title: none | text: "}},
        [],
    ],
)
def test_prompt_loader_rejects_an_invalid_prompt_map(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    prompts: object,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch, prompts=prompts)

    with pytest.raises(EmbeddingGemma2ArtifactError):
        load_embeddinggemma2_prompts(settings)


@pytest.mark.parametrize(
    "pooling",
    [
        {"embedding_dimension": 512, "pooling_mode": "mean", "include_prompt": True},
        {"embedding_dimension": "768", "pooling_mode": "mean", "include_prompt": True},
        {"embedding_dimension": 768.0, "pooling_mode": "mean", "include_prompt": True},
        {"embedding_dimension": 768, "pooling_mode": "cls", "include_prompt": True},
        {"embedding_dimension": 768, "pooling_mode": "lasttoken", "include_prompt": True},
        {"embedding_dimension": 768, "pooling_mode": "mean", "include_prompt": False},
        {"embedding_dimension": 768, "pooling_mode": "mean", "include_prompt": 1},
        {"embedding_dimension": 768, "pooling_mode": "mean"},
        {**_POOLING, "pooling_mode_max_tokens": False},
        [768, "mean", True],
    ],
)
def test_pooling_loader_rejects_any_other_pooling(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    pooling: object,
) -> None:
    settings = _install_fixture(project_tmp, monkeypatch, pooling=pooling)

    with pytest.raises(EmbeddingGemma2ArtifactError):
        load_embeddinggemma2_pooling(settings)


def test_verification_imports_no_model_library(project_root: Path, project_tmp: Path) -> None:
    # Acceptance criterion 3: the manifest verifier runs before any optional library
    # import. A child process verifies (and fails on) a missing snapshot, then reports
    # which heavy libraries it imported.
    script = (
        "import json, pathlib, sys\n"
        "import image_correction\n"
        "from image_correction.embedding_gemma2_artifacts import (\n"
        "    EmbeddingGemma2ArtifactError, verify_embeddinggemma2_snapshot)\n"
        "from image_correction.managed_embeddings import ManagedEmbeddingSettings\n"
        "root = pathlib.Path(sys.argv[1])\n"
        "values = json.loads(sys.argv[2])\n"
        "values['project_root'] = root\n"
        "for key in ('snapshot_path', 'cache_path', 'temp_path'):\n"
        "    values[key] = root / values[key]\n"
        "values['allow_tf32'] = False\n"
        "settings = ManagedEmbeddingSettings.model_validate(values)\n"
        "try:\n"
        "    verify_embeddinggemma2_snapshot(settings)\n"
        "    outcome = 'verified'\n"
        "except EmbeddingGemma2ArtifactError:\n"
        "    outcome = 'refused'\n"
        "print(json.dumps({\n"
        "    'origin': str(pathlib.Path(image_correction.__file__).resolve()),\n"
        "    'outcome': outcome,\n"
        "    'loaded': sorted(name for name in ('torch', 'transformers', 'PIL', 'numpy')\n"
        "                     if name in sys.modules),\n"
        "}))\n"
    )
    values = _settings(project_root).model_dump(mode="json")
    relative = project_tmp.relative_to(project_root).as_posix()
    values.update(
        snapshot_path=f"{relative}/models-missing/embeddinggemma2",
        cache_path=f"{relative}/cache",
        temp_path=f"{relative}/temp",
    )
    del values["project_root"]
    source = project_root / "src"
    environment = {
        **os.environ,
        "PYTHONPATH": str(source),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    completed = subprocess.run(
        [sys.executable, "-c", script, str(project_root), json.dumps(values)],
        capture_output=True,
        check=True,
        cwd=project_tmp,
        env=environment,
        text=True,
        timeout=120,
    )
    report = json.loads(completed.stdout.strip().splitlines()[-1])

    assert Path(report["origin"]).is_relative_to(source.resolve())
    assert report["outcome"] == "refused"
    assert "torch" not in report["loaded"]
    assert "transformers" not in report["loaded"]
