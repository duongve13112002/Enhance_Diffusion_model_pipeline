"""Produce the hash-bound capability evidence of one external knowledge embedding service.

``knowledge-serve`` refuses an ``openai_embeddings`` knowledge profile whose
``capability_evidence_path`` file is missing or does not match its digest (decision 364(3),
R-254/R-255/R-258). This module is the standalone producer: it assembles the runtime from the
validated profile, sends one real probe through the profile's own client policy and writes the
evidence under ``runs/``. It never edits a profile; the caller rebinds path and digest.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from .config import ResolvedRuntimeSettings, RuntimeServiceSecretLoader
from .knowledge_production import ProductionSecretLoader
from .knowledge_runtime import (
    MAX_EMBEDDING_EVIDENCE_BYTES,
    ExternalEmbeddingEvidence,
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
    load_external_embedding_capability_evidence,
    verify_external_embedding_capability_evidence,
)
from .openai_embeddings import OpenAIEmbeddingClient, OpenAIEmbeddingError
from .paths import ProjectPathError
from .secrets import SecretLoadError

# Protocol-bound: the file name the consumer profile points at inside the output directory.
EVIDENCE_FILENAME: Final = "embedding-probe.json"
# Safety-bound: the evidence directory must stay under this approved project directory.
EVIDENCE_PROJECT_DIRECTORY: Final = "runs"


class EmbeddingProbeError(ValueError):
    """A fixed, redacted refusal; ``code`` is the whole public vocabulary."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ExternalEmbeddingProbeResult:
    """What the operator rebinds: the project-relative evidence path and its digest."""

    evidence_path: str
    sha256: str
    probe_revision: str
    backend_extension_policy: str
    dimensions: int
    observed_batch_size: int


def run_external_embedding_probe(
    resolved: ResolvedRuntimeSettings,
    *,
    output_directory: str | Path,
    probe_text: str,
    probe_contrast_text: str | None = None,
    secret_loader: ProductionSecretLoader | None = None,
) -> ExternalEmbeddingProbeResult:
    """Probe the configured service once and persist the evidence in a new directory.

    The directory must not exist yet. Nothing is written until the response was validated
    and the evidence verified against the profile; a failed write leaves no directory.
    """

    try:
        runtime = assemble_knowledge_runtime_settings(resolved)
    except (KnowledgeRuntimeConfigurationError, ValueError):
        raise EmbeddingProbeError("probe_profile_unavailable") from None
    external = runtime.external_embedding
    if external is None:
        raise EmbeddingProbeError("probe_not_external")
    _require_probe_text(external, probe_text)
    output = _new_output_directory(resolved, output_directory)
    loader = secret_loader if secret_loader is not None else RuntimeServiceSecretLoader(resolved)
    evidence = _probe(external, loader, probe_text, probe_contrast_text)
    try:
        verify_external_embedding_capability_evidence(external, evidence)
    except KnowledgeRuntimeConfigurationError:
        raise EmbeddingProbeError("probe_evidence_mismatch") from None
    encoded = _encode_evidence(evidence)
    return _persist(resolved, external, output, encoded)


def _require_probe_text(external: ExternalEmbeddingRuntime, probe_text: str) -> None:
    if (
        not isinstance(probe_text, str)
        or not probe_text.strip()
        or "\x00" in probe_text
        or len(probe_text) > external.config.max_input_characters
    ):
        raise EmbeddingProbeError("probe_text_invalid")


def _new_output_directory(resolved: ResolvedRuntimeSettings, output_directory: str | Path) -> Path:
    """The not-yet-existing evidence directory below ``runs/`` (links and root refused)."""

    paths = resolved.project_paths
    supplied = Path(output_directory)
    try:
        output = paths.resolve(supplied, approved_directories={EVIDENCE_PROJECT_DIRECTORY})
    except (ProjectPathError, OSError, ValueError):
        raise EmbeddingProbeError("probe_output_invalid") from None
    unresolved = supplied if supplied.is_absolute() else paths.root / supplied
    # lexists also catches a dangling link, which resolve() would silently follow.
    if os.path.lexists(unresolved) or os.path.lexists(output):
        raise EmbeddingProbeError("probe_output_exists")
    return output


def _probe(
    external: ExternalEmbeddingRuntime,
    loader: ProductionSecretLoader,
    probe_text: str,
    probe_contrast_text: str | None,
) -> ExternalEmbeddingEvidence:
    from .embedding_families import MISTRAL_EMBEDDING_FAMILY

    mistral = external.family == MISTRAL_EMBEDDING_FAMILY
    if mistral:
        if probe_contrast_text is None or probe_text == probe_contrast_text:
            raise EmbeddingProbeError("probe_mistral_contrast_text_required")
        _require_probe_text(external, probe_contrast_text)
    elif probe_contrast_text is not None:
        raise EmbeddingProbeError("probe_contrast_text_unsupported")
    try:
        credential = loader.load(external.credential_configured_path).value
    except SecretLoadError:
        raise EmbeddingProbeError("probe_credential_unavailable") from None
    policy = external.config.backend_extension_policy
    try:
        client = OpenAIEmbeddingClient(external.config, lambda: credential)
    except (ValueError, RuntimeError, OSError):
        raise EmbeddingProbeError("probe_client_unavailable") from None
    try:
        with client:
            # The profile's policy selects the only probe that can qualify it.
            if mistral:
                if probe_contrast_text is None or external.mistral_role_parity_atol is None:
                    raise EmbeddingProbeError("probe_profile_unavailable")
                evidence: ExternalEmbeddingEvidence = client.probe_mistral_roles(
                    (probe_text, probe_contrast_text),
                    backend_revision=external.backend_revision,
                    parity_atol=external.mistral_role_parity_atol,
                )
            elif policy == "forbid":
                evidence = client.probe((probe_text,), backend_revision=external.backend_revision)
            elif policy == "input_kind_header_v1":
                evidence = client.probe_roles(
                    (probe_text,), backend_revision=external.backend_revision
                )
            else:
                raise EmbeddingProbeError("probe_policy_unsupported")
    except OpenAIEmbeddingError as error:
        raise EmbeddingProbeError("probe_service_refused", error.code) from None
    except ValueError:
        raise EmbeddingProbeError("probe_evidence_invalid") from None
    if credential in evidence.model_dump_json():
        raise EmbeddingProbeError("probe_credential_leak")
    return evidence


def _encode_evidence(evidence: ExternalEmbeddingEvidence) -> bytes:
    encoded = (
        json.dumps(evidence.model_dump(mode="json"), sort_keys=True, indent=2).encode("utf-8")
        + b"\n"
    )
    if len(encoded) > MAX_EMBEDDING_EVIDENCE_BYTES:
        raise EmbeddingProbeError("probe_evidence_too_large")
    return encoded


def _persist(
    resolved: ResolvedRuntimeSettings,
    external: ExternalEmbeddingRuntime,
    output: Path,
    encoded: bytes,
) -> ExternalEmbeddingProbeResult:
    digest = hashlib.sha256(encoded).hexdigest()
    path = output / EVIDENCE_FILENAME
    missing: list[Path] = []
    ancestor = output
    while not ancestor.exists():
        missing.append(ancestor)
        ancestor = ancestor.parent
    try:
        output.mkdir(parents=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(descriptor)
        finally:
            os.close(descriptor)
        # The consumer itself must accept the bytes that were just persisted.
        loaded = load_external_embedding_capability_evidence(
            replace(external, capability_evidence_path=path, capability_evidence_sha256=digest)
        )
    except (KnowledgeRuntimeConfigurationError, OSError, ValueError):
        _remove_new_tree(path, missing)
        raise EmbeddingProbeError("probe_evidence_not_persisted") from None
    return ExternalEmbeddingProbeResult(
        evidence_path=path.relative_to(resolved.project_paths.root).as_posix(),
        sha256=digest,
        probe_revision=loaded.probe_revision,
        backend_extension_policy=external.config.backend_extension_policy,
        dimensions=loaded.dimensions,
        observed_batch_size=loaded.observed_batch_size,
    )


def _remove_new_tree(path: Path, missing: list[Path]) -> None:
    """Undo only what this run created: the one evidence file and the new directories."""

    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)
        for directory in missing:
            directory.rmdir()
