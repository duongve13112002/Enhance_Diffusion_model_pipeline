"""Configuration and assembly tests for the Sprint 6 knowledge runtime."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

import image_correction.safe_artifact_io as safe_artifact_io
from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.knowledge_runtime import (
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
    load_external_embedding_capability_evidence,
)
from image_correction.openai_embeddings import EmbeddingProbeEvidence, OpenAIEmbeddingConfig
from image_correction.paths import ProjectPathError
from tests.support.embedding_service_profile import managed_knowledge_dev_payload


def _payload(project_root: Path, profile: str | None = None) -> dict[str, object]:
    """The named profile, or ``configs/dev.yaml`` with its managed knowledge embedding."""

    if profile is None:
        return managed_knowledge_dev_payload(project_root)
    return load_runtime_settings(profile, project_root).settings.model_dump(mode="python")


def test_managed_profile_consumes_store_embedding_index_bundle_and_api_settings(
    project_root: Path,
) -> None:
    runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(
            RuntimeSettings.model_validate(_payload(project_root)), project_root
        )
    )

    assert runtime.database_path.is_relative_to(project_root)
    assert runtime.blob_root.is_relative_to(project_root)
    assert runtime.import_limits.max_records == 1_000
    assert runtime.import_limits.max_image_pixels == 16_777_216
    assert runtime.store_limits.max_read_connections == 8
    assert runtime.managed_embedding is not None
    assert runtime.external_embedding is None
    assert runtime.managed_embedding.dimensions == 1_024
    assert runtime.managed_embedding.device_ids == ("CUDA0",)
    assert runtime.managed_embedding.attention_implementation == "sdpa"
    assert runtime.managed_embedding.max_length_tokens == 8_192
    assert runtime.managed_embedding.resource_probe_timeout_seconds == 10.0
    assert runtime.managed_embedding.resources.lifecycle.unload == "on_drain"
    assert runtime.managed_embedding.idle_timeout_seconds == 0.0
    assert runtime.managed_embedding.worker_count == 1
    assert runtime.retrieval.candidate_limit == 20
    assert runtime.bundle.max_entries == 64
    assert runtime.api.port == 8092


def test_external_profile_is_disjoint_and_preserves_capability_identity(
    project_root: Path,
) -> None:
    runtime = assemble_knowledge_runtime_settings(
        load_runtime_settings("configs/external-knowledge.example.yaml", project_root)
    )

    assert runtime.managed_embedding is None
    assert runtime.external_embedding is not None
    assert runtime.external_embedding.config.protocol == "openai_embeddings"
    assert runtime.external_embedding.config.max_concurrent_requests == 8
    assert runtime.retrieval.embedding_revision == "qwen3-vl-embedding-service-2026-11-04"
    assert Path(runtime.external_embedding.credential_configured_path).parts[0] == ".secrets"


def test_external_embedding_transport_retries_reach_the_runtime_config(
    project_root: Path,
) -> None:
    payload = _payload(project_root, "configs/external-knowledge.example.yaml")
    assert payload["knowledge"]["embedding"]["transport_retries"] == 0
    payload["knowledge"]["embedding"]["transport_retries"] = 1
    settings = RuntimeSettings.model_validate(payload)

    runtime = assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_root))

    assert runtime.external_embedding is not None
    assert runtime.external_embedding.config.transport_retries == 1


def test_non_default_knowledge_overrides_reach_runtime(project_root: Path) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    embedding = knowledge["embedding"]
    index = knowledge["index"]
    bundle = knowledge["bundle"]
    api = knowledge["api"]
    assert all(isinstance(item, dict) for item in (embedding, index, bundle, api))
    embedding["dimensions"] = 768
    embedding["max_batch_inputs"] = 7
    embedding["max_concurrent_requests"] = 3
    embedding["attention_implementation"] = "eager"
    embedding["max_length_tokens"] = 4_096
    embedding["resource_probe_timeout_seconds"] = 3.5
    knowledge["import_limits"]["max_records"] = 777
    knowledge["import_limits"]["max_image_pixels"] = 8_192
    knowledge["store"]["max_records_per_transaction"] = 777
    knowledge["store"]["scan_page_rows"] = 41
    knowledge["store"]["scan_page_bytes"] = 131072
    knowledge["store"]["scan_timeout_seconds"] = 20.5
    index["max_snapshot_file_bytes"] = 4194304
    index["lexical_weight"] = 0.7
    index["dense_weight"] = 0.3
    index["candidate_limit"] = 25
    bundle["max_entries"] = 17
    api["port"] = 18092
    api["server_backlog"] = 128
    api["keep_alive_timeout_seconds"] = 7
    api["server_graceful_shutdown_seconds"] = 30
    api["access_log_enabled"] = False
    api["server_header_enabled"] = True
    api["record_scan_limit"] = 999
    api["public_max_payload_bytes"] = 8_192
    api["curation_limits"] = {
        "max_regions_per_asset": 7,
        "region_min_normalized_area": 0.01,
        "max_region_links": 3,
        "max_conflict_members": 3,
        "max_conflict_summary_chars": 123,
        "max_conflict_payload_bytes": 8_192,
    }
    api["public_request_timeout_ms"] = 5_000
    api["public_page_size"] = 10
    api["public_retrieval_default_limit"] = 4
    api["public_retrieval_max_limit"] = 9
    api["enable_audit_history"] = False
    settings = RuntimeSettings.model_validate(payload)

    runtime = assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_root))

    assert runtime.managed_embedding is not None
    assert runtime.managed_embedding.dimensions == 768
    assert runtime.managed_embedding.max_batch_inputs == 7
    assert runtime.managed_embedding.max_concurrent_requests == 3
    assert runtime.managed_embedding.attention_implementation == "eager"
    assert runtime.managed_embedding.max_length_tokens == 4_096
    assert runtime.managed_embedding.resource_probe_timeout_seconds == 3.5
    assert runtime.import_limits.max_records == 777
    assert runtime.import_limits.max_image_pixels == 8_192
    assert runtime.store_limits.max_records_per_transaction == 777
    assert runtime.store_limits.scan_page_rows == 41
    assert runtime.store_limits.scan_page_bytes == 131072
    assert runtime.store_limits.scan_timeout_seconds == 20.5
    assert runtime.max_snapshot_file_bytes == 4194304
    assert runtime.retrieval.lexical_weight == 0.7
    assert runtime.retrieval.candidate_limit == 25
    assert runtime.bundle.max_entries == 17
    assert runtime.api.port == 18092
    assert runtime.api.server_backlog == 128
    assert runtime.api.keep_alive_timeout_seconds == 7
    assert runtime.api.server_graceful_shutdown_seconds == 30
    assert runtime.api.access_log_enabled is False
    assert runtime.api.server_header_enabled is True
    assert runtime.api.record_scan_limit == 999
    assert runtime.api.public_max_payload_bytes == 8_192
    assert runtime.api.curation_limits.model_dump() == api["curation_limits"]
    assert runtime.api.public_request_timeout_ms == 5_000
    assert runtime.api.public_page_size == 10
    assert runtime.api.public_retrieval_default_limit == 4
    assert runtime.api.public_retrieval_max_limit == 9
    assert runtime.api.enable_audit_history is False


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("embedding", "max_concurrent_requests", 1),
        ("embedding", "allow_download", True),
        # Old keys are refused by name (no fallback); resources rows: test_embedding_resources.
        ("embedding", "device_ids", ("CUDA0",)),
        ("embedding", "unload_when_idle", False),
        ("embedding", "max_length_tokens", 0),
        ("embedding", "resource_probe_timeout_seconds", 0.0),
        ("import_limits", "max_image_pixels", 0),
        ("import_limits", "allowed_media_types", ("application/pdf",)),
        ("index", "candidate_limit", 19),
        ("index", "per_requirement_limit", 21),
        ("api", "bind_host", "0.0.0.0"),
        ("api", "cleanup_timeout_seconds", 120.0),
        ("api", "server_workers", 2),
        ("api", "proxy_headers_enabled", True),
        # No source ceiling (decision 315): the transport boundary is the only upper bound.
        ("api", "public_max_payload_bytes", 10**18),
        ("api", "public_request_timeout_ms", 120_001),
        ("api", "public_page_size", 0),
        ("api", "public_retrieval_default_limit", 21),
        ("api", "record_scan_limit", 10_001),
    ],
)
def test_knowledge_profile_rejects_unsafe_or_sequential_values(
    project_root: Path,
    section: str,
    field: str,
    value: object,
) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    selected = knowledge[section]
    assert isinstance(selected, dict)
    selected[field] = value

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("page_size", [101, 1_000])
def test_the_public_page_size_has_no_source_ceiling(project_root: Path, page_size: int) -> None:
    # Decisions 315/628, ``cd343b60`` (removed ``_MAX_PAGE_SIZE``, the former refusal at 101): the
    # page size is a deployment choice; only the floor of 1 and the relation to the record scan
    # limit are refused (the 0 row above; the scan limit holds its own configured value).
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["public_page_size"] = page_size
    parsed = RuntimeSettings.model_validate(payload).knowledge
    assert parsed is not None and parsed.api.public_page_size == page_size


@pytest.mark.parametrize("tokens", [32_769, 10**6])
def test_the_embedding_token_window_has_no_source_ceiling(project_root: Path, tokens: int) -> None:
    # Decision 315: the window follows the deployed embedder (a different model is a different
    # profile); only the floor is refused (row above).
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    knowledge["embedding"]["max_length_tokens"] = tokens
    parsed = RuntimeSettings.model_validate(payload).knowledge
    assert parsed is not None and parsed.embedding.max_length_tokens == tokens


@pytest.mark.parametrize("payload_bytes", [16_777_217, 10**12])
def test_the_public_payload_limit_loads_above_16_mib_once_the_transport_allows_it(
    project_root: Path, payload_bytes: int
) -> None:
    # Decision 315: the former 16 MiB ceiling is gone; the API request and response budgets
    # are the only upper bound (the 10**18 row above is refused by that relation).
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api.update(
        max_request_bytes=payload_bytes,
        max_response_bytes=payload_bytes,
        public_max_payload_bytes=payload_bytes,
    )
    parsed = RuntimeSettings.model_validate(payload).knowledge
    assert parsed is not None and parsed.api.public_max_payload_bytes == payload_bytes
    api["public_max_payload_bytes"] = payload_bytes + 1
    with pytest.raises(ValueError, match="transport boundary"):
        RuntimeSettings.model_validate(payload)


def test_knowledge_embedding_profile_rejects_missing_operational_field(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    embedding = knowledge["embedding"]
    assert isinstance(embedding, dict)
    del embedding["max_queue_requests"]

    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


def test_index_retrieval_and_bundle_capabilities_must_move_together(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["enable_index"] = False

    with pytest.raises(ValueError, match="index, retrieval and bundle"):
        RuntimeSettings.model_validate(payload)


def test_knowledge_import_limit_cannot_exceed_atomic_transaction(
    project_root: Path,
) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    import_limits = knowledge["import_limits"]
    store = knowledge["store"]
    assert isinstance(import_limits, dict)
    assert isinstance(store, dict)
    import_limits["max_records"] = 1_001
    store["max_records_per_transaction"] = 1_000

    with pytest.raises(ValueError, match="atomic store transaction"):
        RuntimeSettings.model_validate(payload)


def test_knowledge_paths_cannot_escape_project(project_root: Path) -> None:
    payload = _payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    store = knowledge["store"]
    assert isinstance(store, dict)
    store["database_path"] = "../outside.sqlite3"
    settings = RuntimeSettings.model_validate(payload)

    with pytest.raises(ProjectPathError, match="traversal"):
        resolve_runtime_settings(settings, project_root)


def test_external_capability_evidence_is_hash_and_identity_bound(
    project_root: Path,
    project_tmp: Path,
) -> None:
    config = OpenAIEmbeddingConfig(
        protocol="openai_embeddings",
        protocol_revision="openai-3.13.0",
        endpoint_route="/embeddings",
        base_url="https://embedding.internal.example:8443/v1",
        model="external-model",
        dimensions=4,
        encoding_format="float",
        max_batch_size=2,
        max_concurrent_requests=2,
        request_timeout_seconds=5.0,
        max_input_characters=100,
        max_response_bytes=100_000,
        transport_retries=0,
        backend_extension_policy="forbid",
    )
    evidence = EmbeddingProbeEvidence(
        probe_revision="openai_embeddings_probe_v2",
        protocol="openai_embeddings",
        protocol_revision="openai-3.13.0",
        endpoint_route="/embeddings",
        base_url=config.base_url,
        model=config.model,
        backend_revision="revision-1",
        dimensions=4,
        encoding_format="float",
        observed_batch_size=2,
        response_sha256="b" * 64,
    )
    encoded = evidence.model_dump_json().encode("utf-8")
    path = project_tmp / "embedding-evidence.json"
    path.write_bytes(encoded)
    runtime = ExternalEmbeddingRuntime(
        config=config,
        project_root=project_root,
        instruction="Represent the query for retrieval:",
        credential_configured_path=".secrets/opaque.key",
        capability_evidence_path=path,
        capability_evidence_sha256=hashlib.sha256(encoded).hexdigest(),
        backend_revision="revision-1",
        close_timeout_seconds=5.0,
        max_queue_requests=4,
        max_total_characters=200,
        family="qwen3_embedding",
        prompt_owner="client",
    )

    assert load_external_embedding_capability_evidence(runtime) == evidence

    wrong_hash = ExternalEmbeddingRuntime(
        config=runtime.config,
        project_root=runtime.project_root,
        instruction=runtime.instruction,
        credential_configured_path=runtime.credential_configured_path,
        capability_evidence_path=runtime.capability_evidence_path,
        capability_evidence_sha256="0" * 64,
        backend_revision=runtime.backend_revision,
        close_timeout_seconds=runtime.close_timeout_seconds,
        max_queue_requests=runtime.max_queue_requests,
        max_total_characters=runtime.max_total_characters,
        family=runtime.family,
        prompt_owner=runtime.prompt_owner,
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="hash"):
        load_external_embedding_capability_evidence(wrong_hash)

    wrong_revision = replace(runtime, backend_revision="revision-2")
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not match"):
        load_external_embedding_capability_evidence(wrong_revision)

    oversized_path = project_tmp / "oversized-evidence.json"
    with oversized_path.open("wb") as handle:
        handle.truncate(1_048_577)
    oversized = replace(runtime, capability_evidence_path=oversized_path)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="size limit"):
        load_external_embedding_capability_evidence(oversized)


def test_capability_evidence_does_not_depend_on_the_transport_retries(
    project_root: Path,
    project_tmp: Path,
) -> None:
    # R3 Batch 6 (PM Q4): unpinning ``transport_retries`` leaves the evidence digest check as
    # it was; the recorded probe names the endpoint, model and policy, never the retry count.
    runtime, encoded = _external_evidence_runtime(project_root, project_tmp)
    retried = replace(runtime, config=runtime.config.model_copy(update={"transport_retries": 2}))

    assert retried.config.transport_retries == 2 != runtime.config.transport_retries
    assert load_external_embedding_capability_evidence(
        retried
    ) == load_external_embedding_capability_evidence(runtime)
    assert (
        retried.capability_evidence_sha256
        == runtime.capability_evidence_sha256
        == hashlib.sha256(encoded).hexdigest()
    )


def test_external_capability_evidence_rejects_replacement_before_open(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, evidence_bytes = _external_evidence_runtime(project_root, project_tmp)
    replacement = project_tmp / "replacement-evidence.json"
    replacement.write_bytes(evidence_bytes)
    real_open = safe_artifact_io.os.open
    replaced = False

    def replace_then_open(
        path: str | bytes | int | Path,
        flags: int,
        mode: int = 0o777,
        *,
        dir_fd: int | None = None,
    ) -> int:
        nonlocal replaced
        if not replaced and Path(path) == runtime.capability_evidence_path:
            replacement.replace(runtime.capability_evidence_path)
            replaced = True
        if dir_fd is None:
            return real_open(path, flags, mode)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(safe_artifact_io.os, "open", replace_then_open)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="read safely"):
        load_external_embedding_capability_evidence(runtime)
    assert replaced is True


def test_external_capability_evidence_rejects_symlink(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime, evidence_bytes = _external_evidence_runtime(project_root, project_tmp)
    target = project_tmp / "evidence-target.json"
    target.write_bytes(evidence_bytes)
    runtime.capability_evidence_path.unlink()
    try:
        runtime.capability_evidence_path.symlink_to(target)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable on this host: {error}")

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="read safely"):
        load_external_embedding_capability_evidence(runtime)


def test_external_capability_evidence_rejects_junction_metadata(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, _ = _external_evidence_runtime(project_root, project_tmp)
    evidence_path = runtime.capability_evidence_path
    original_is_junction = getattr(Path, "is_junction", None)

    def is_junction(path: Path) -> bool:
        if path == evidence_path:
            return True
        return bool(original_is_junction is not None and original_is_junction(path))

    monkeypatch.setattr(Path, "is_junction", is_junction, raising=False)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="read safely"):
        load_external_embedding_capability_evidence(runtime)


def _external_evidence_runtime(
    project_root: Path,
    project_tmp: Path,
) -> tuple[ExternalEmbeddingRuntime, bytes]:
    config = OpenAIEmbeddingConfig(
        protocol="openai_embeddings",
        protocol_revision="openai-3.13.0",
        endpoint_route="/embeddings",
        base_url="https://embedding.internal.example:8443/v1",
        model="external-model",
        dimensions=4,
        encoding_format="float",
        max_batch_size=2,
        max_concurrent_requests=2,
        request_timeout_seconds=5.0,
        max_input_characters=100,
        max_response_bytes=100_000,
        transport_retries=0,
        backend_extension_policy="forbid",
    )
    evidence = EmbeddingProbeEvidence(
        probe_revision="openai_embeddings_probe_v2",
        protocol=config.protocol,
        protocol_revision=config.protocol_revision,
        endpoint_route=config.endpoint_route,
        base_url=config.base_url,
        model=config.model,
        backend_revision="revision-1",
        dimensions=config.dimensions,
        encoding_format=config.encoding_format,
        observed_batch_size=2,
        response_sha256="b" * 64,
    )
    encoded = evidence.model_dump_json().encode("utf-8")
    evidence_path = project_tmp / "embedding-evidence.json"
    evidence_path.write_bytes(encoded)
    runtime = ExternalEmbeddingRuntime(
        config=config,
        project_root=project_root,
        instruction="Represent the query for retrieval:",
        credential_configured_path=".secrets/opaque.key",
        capability_evidence_path=evidence_path,
        capability_evidence_sha256=hashlib.sha256(encoded).hexdigest(),
        backend_revision=evidence.backend_revision,
        close_timeout_seconds=5.0,
        max_queue_requests=4,
        max_total_characters=200,
        family="qwen3_embedding",
        prompt_owner="client",
    )
    return runtime, encoded
