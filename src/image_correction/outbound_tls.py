"""Outbound TLS trust for project HTTP clients (R2 WP12-A1 QA P1-1).

Every outbound binding (vision, segmentation, embeddings, editors and Images Edit routes)
declares ``tls_ca_bundle_file``. ``null`` keeps the default trust store that httpx
uses (certifi). A configured bundle is public CA material: a project-local PEM file
outside ``.secrets/`` that is size-bounded and preflighted with
``ssl.create_default_context(cafile=...)``. The resulting context keeps hostname and
certificate verification on; the project never builds an unverified client.
"""

from __future__ import annotations

import ssl
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .paths import ProjectPathError, ProjectPaths

# Parser-bound: a CA bundle is a small PEM file (the certifi bundle is about 0.3 MB).
MAX_CA_BUNDLE_BYTES = 4_194_304
# Protocol-bound: accepted PEM file suffixes.
CA_BUNDLE_SUFFIXES = frozenset({".pem", ".crt"})
# Protocol-bound: loopback hosts no public CA can certify.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
# Safety-bound: the credential root that trust material must never share.
_SECRETS_DIRECTORY = ".secrets"


class OutboundTlsError(ValueError):
    """A configured CA bundle is unusable; the message never names the file."""


def validate_ca_bundle_setting(value: str | None, *, base_url: str | None, label: str) -> None:
    """Validate the shape and URL coupling of one ``tls_ca_bundle_file`` setting.

    ``null`` is required for plain HTTP and for an absent endpoint. An HTTPS URL on a
    loopback host needs an explicit bundle, because no public CA certifies a loopback
    address (PM decision pending user review).
    """

    parsed = urlsplit(base_url) if base_url is not None else None
    https = parsed is not None and parsed.scheme == "https"
    if value is None:
        if https and parsed is not None and parsed.hostname in _LOOPBACK_HOSTS:
            raise ValueError(f"{label} loopback HTTPS endpoint requires tls_ca_bundle_file")
        return
    if not https:
        raise ValueError(f"{label} tls_ca_bundle_file is valid only for an HTTPS endpoint")
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized.removeprefix("./"))
    if (
        normalized.startswith("/")
        or ":" in normalized
        or not path.parts
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.suffix.lower() not in CA_BUNDLE_SUFFIXES
    ):
        raise ValueError(f"{label} tls_ca_bundle_file must be a project-relative PEM file")
    if path.parts[0].casefold() == _SECRETS_DIRECTORY:
        # Public trust material never shares the credential root (PM decision pending
        # user review): agents and tools must never read .secrets. ``casefold`` closes
        # the case-insensitive Windows and macOS spelling ``.Secrets`` (QA round 2).
        raise ValueError(f"{label} tls_ca_bundle_file must not be under .secrets")


def _under_secrets(root: Path, path: Path) -> bool:
    """Whether a resolved path lies below ``root/.secrets``, compared case-insensitively."""

    secrets = (root / _SECRETS_DIRECTORY).resolve(strict=False)
    prefix = [part.casefold() for part in secrets.parts]
    return [part.casefold() for part in path.parts[: len(prefix)]] == prefix


def validate_ca_bundle_location(
    project_paths: ProjectPaths,
    configured: str,
    *,
    forbidden_secret_root: Path | None = None,
) -> Path:
    """Reject public trust material inside either private credential directory."""

    try:
        path = project_paths.resolve(configured, approved_directories=None)
    except (OSError, ProjectPathError):
        raise OutboundTlsError("TLS CA bundle is unavailable") from None
    if _under_secrets(project_paths.root, path) or (
        forbidden_secret_root is not None and _under_secrets(forbidden_secret_root, path)
    ):
        raise OutboundTlsError("TLS CA bundle is unavailable")
    return path


def resolve_ca_bundle(
    project_paths: ProjectPaths,
    configured: str | None,
    *,
    forbidden_secret_root: Path | None = None,
) -> Path | None:
    """Resolve, bound and preflight one configured CA bundle; ``None`` keeps defaults."""

    if configured is None:
        return None
    try:
        validate_ca_bundle_location(
            project_paths, configured, forbidden_secret_root=forbidden_secret_root
        )
        path = project_paths.resolve(configured, approved_directories=None, require_exists=True)
        # Re-check after symlinks and junctions are resolved, before any stat or read:
        # a link outside .secrets may still point into it (QA round 2).
        if _under_secrets(project_paths.root, path) or (
            forbidden_secret_root is not None and _under_secrets(forbidden_secret_root, path)
        ):
            raise OutboundTlsError("TLS CA bundle is unavailable")
        size = path.stat().st_size
    except (OSError, ProjectPathError):
        raise OutboundTlsError("TLS CA bundle is unavailable") from None
    if not path.is_file() or not 0 < size <= MAX_CA_BUNDLE_BYTES:
        raise OutboundTlsError("TLS CA bundle is unavailable")
    client_verify(path)
    return path


def client_verify(ca_bundle: Path | None) -> ssl.SSLContext | bool:
    """Return the httpx ``verify`` value: a verifying context, or the default store."""

    if ca_bundle is None:
        return True
    try:
        context = ssl.create_default_context(cafile=str(ca_bundle))
    except (OSError, ssl.SSLError, ValueError):
        raise OutboundTlsError("TLS CA bundle is invalid") from None
    if context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        raise OutboundTlsError("TLS client context does not verify its peer")
    return context


def require_https_for_bundle(ca_bundle: Path | None, base_url: str, label: str) -> None:
    """Client-config invariant: a CA bundle is only meaningful for an HTTPS endpoint."""

    if ca_bundle is None:
        return
    if not isinstance(ca_bundle, Path) or not ca_bundle.is_absolute():
        raise ValueError(f"{label} CA bundle must be a resolved absolute path")
    if urlsplit(base_url).scheme != "https":
        raise ValueError(f"{label} CA bundle requires an HTTPS endpoint")


__all__ = [
    "CA_BUNDLE_SUFFIXES",
    "MAX_CA_BUNDLE_BYTES",
    "OutboundTlsError",
    "client_verify",
    "require_https_for_bundle",
    "resolve_ca_bundle",
    "validate_ca_bundle_location",
    "validate_ca_bundle_setting",
]
