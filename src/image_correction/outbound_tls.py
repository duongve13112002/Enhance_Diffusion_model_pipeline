"""Outbound TLS trust for project HTTP clients (R2 WP12-A1 QA P1-1).

Every outbound binding (vision, segmentation, embeddings, editors and Images Edit routes)
declares ``tls_ca_bundle_file``. ``null`` keeps the default trust store that httpx
uses (certifi). A configured bundle is public CA material: a project-local PEM file
outside ``.secrets/`` that is size-bounded and preflighted with
``ssl.create_default_context(cafile=...)``. The resulting context keeps hostname and
certificate verification on; the project never builds an unverified client.
"""

from __future__ import annotations

import ipaddress
import os
import ssl
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .paths import ProjectPathError, ProjectPaths, _without_extended_drive_prefix

# Parser-bound: a CA bundle is a small PEM file (the certifi bundle is about 0.3 MB).
MAX_CA_BUNDLE_BYTES = 4_194_304
# Protocol-bound: accepted PEM file suffixes.
CA_BUNDLE_SUFFIXES = frozenset({".pem", ".crt"})
# Safety-bound: the credential root that trust material must never share.
_SECRETS_DIRECTORY = ".secrets"


class OutboundTlsError(ValueError):
    """A configured CA bundle is unusable; the message never names the file."""


def _unsupported_ipv6(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return isinstance(address, ipaddress.IPv6Address) and (
        address.ipv4_mapped is not None or address.scope_id is not None
    )


def is_loopback_ip_literal(host: str) -> bool:
    """Recognize an unscoped, unmapped loopback IP without resolving names."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback and not _unsupported_ipv6(address)


def _needs_loopback_bundle(host: str, label: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost"
    if _unsupported_ipv6(address):
        raise ValueError(f"{label} endpoint uses an unsupported IP literal")
    return address.is_loopback


def validate_ca_bundle_setting(value: str | None, *, base_url: str | None, label: str) -> None:
    """Validate the shape and URL coupling of one ``tls_ca_bundle_file`` setting.

    ``null`` is required for plain HTTP and for an absent endpoint. An HTTPS URL on a
    loopback host needs an explicit bundle, because no public CA certifies a loopback
    address (PM decision pending user review).
    """

    parsed = urlsplit(base_url) if base_url is not None else None
    https = parsed is not None and parsed.scheme == "https"
    host = parsed.hostname if parsed is not None else None
    loopback = host is not None and _needs_loopback_bundle(host, label)
    if value is None:
        if https and loopback:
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
    if _lexical_component_key(path.parts[0]) == _SECRETS_DIRECTORY:
        # Public trust material never shares the credential root (PM decision pending
        # user review): agents and tools must never read .secrets. ``casefold`` closes
        # the case-insensitive Windows and macOS spelling ``.Secrets`` (QA round 2).
        raise ValueError(f"{label} tls_ca_bundle_file must not be under .secrets")


def _private_identity_spelling(path: str | Path) -> str:
    """Normalize equivalent Windows identities only for private-location checks."""

    text = _without_extended_drive_prefix(path)
    # Safety-bound: the extended UNC namespace denotes the same server/share.
    # Configured device inputs still refuse before these comparisons.
    if text[:8].casefold() == "\\\\?\\unc\\":
        return "\\\\" + text[8:]
    return text


def _under_secrets(root: Path, path: Path) -> bool:
    """Whether a resolved path lies below ``root/.secrets``, compared case-insensitively."""

    secrets = Path(_private_identity_spelling((root / _SECRETS_DIRECTORY).resolve(strict=False)))
    path = Path(_private_identity_spelling(path))
    prefix = [part.casefold() for part in secrets.parts]
    return [part.casefold() for part in path.parts[: len(prefix)]] == prefix


def _under_secrets_lexically(root: Path, path: Path) -> bool:
    """Whether an absolute normalized spelling lies below the named private root."""

    secrets = Path(_private_identity_spelling(os.path.abspath(root / _SECRETS_DIRECTORY)))
    path = Path(_private_identity_spelling(path))
    prefix = [_lexical_component_key(part) for part in secrets.parts]
    return [_lexical_component_key(part) for part in path.parts[: len(prefix)]] == prefix


def _lexical_component_key(component: str) -> str:
    """Compare Win32-equivalent names; conservatively refuse them on POSIX too."""

    # Safety-bound: Win32 ignores trailing ASCII dots/spaces in directory names.
    return component.casefold().rstrip(" .")


def _is_generated_run_root(project_root: Path, run_root: Path) -> bool:
    """Whether ``run_root`` is a generated ``.tmp/<run>`` credential root."""

    project_root = Path(_private_identity_spelling(project_root.resolve(strict=False)))
    run_root = Path(_private_identity_spelling(run_root.resolve(strict=False)))
    root_parts = [part.casefold() for part in project_root.parts]
    candidate_parts = [part.casefold() for part in run_root.parts]
    suffix = candidate_parts[len(root_parts) :]
    return (
        candidate_parts[: len(root_parts)] == root_parts
        and len(suffix) == 2
        and suffix[0] == ".tmp"
        and bool(suffix[1])
    )


def _under_generated_run_secrets(project_root: Path, path: Path) -> bool:
    """Whether ``path`` lies inside any generated run's private directory."""

    project_root = Path(_private_identity_spelling(project_root.resolve(strict=False)))
    path = Path(_private_identity_spelling(path))
    root_parts = [_lexical_component_key(part) for part in project_root.parts]
    candidate_parts = [_lexical_component_key(part) for part in path.parts]
    suffix = candidate_parts[len(root_parts) :]
    return (
        candidate_parts[: len(root_parts)] == root_parts
        and len(suffix) >= 4
        and suffix[0] == ".tmp"
        and bool(suffix[1])
        and suffix[2] == _SECRETS_DIRECTORY
    )


def _is_windows_device_path(configured: str) -> bool:
    """Reject Windows device namespace spellings before shared path resolution."""

    normalized_separators = configured.replace("/", "\\")
    return normalized_separators.startswith(("\\\\?\\", "\\\\.\\"))


def _lexical_absolute_path(project_root: Path, configured: str) -> Path:
    """Make an absolute normalized path without resolving links or junctions."""

    supplied = Path(configured).expanduser()
    combined = supplied if supplied.is_absolute() else project_root / supplied
    absolute = Path(os.path.abspath(combined))
    if sys.platform == "win32":
        # Safety-bound: alternate streams are not ordinary CA files. Exclude the
        # drive/UNC anchor, whose colon is part of the absolute path grammar.
        if any(":" in part for part in absolute.parts[1:]):
            raise OutboundTlsError("TLS CA bundle is unavailable")
        absolute = _windows_long_spelling(absolute)
    return absolute


def _windows_long_spelling(path: Path) -> Path:
    """Expand DOS aliases without erasing outward junction directory names."""

    if sys.platform != "win32":
        raise OutboundTlsError("TLS CA bundle is unavailable")

    import ctypes

    get_long = ctypes.WinDLL("kernel32", use_last_error=True).GetLongPathNameW
    get_long.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    get_long.restype = ctypes.c_uint
    tail: list[str] = []
    prefix = path
    while True:
        size = get_long(str(prefix), None, 0)
        if size:
            buffer = ctypes.create_unicode_buffer(size)
            length = get_long(str(prefix), buffer, size)
            if not 0 < length < size:
                raise OutboundTlsError("TLS CA bundle is unavailable")
            return Path(buffer.value).joinpath(*reversed(tail))
        # Protocol-bound: only missing-file/path errors permit an absent tail.
        # Access/namespace errors fail closed; never fall back to an alias.
        if ctypes.get_last_error() not in {2, 3} or prefix.parent == prefix:
            raise OutboundTlsError("TLS CA bundle is unavailable")
        tail.append(prefix.name)
        prefix = prefix.parent


def _is_forbidden_location(
    project_root: Path,
    paths: tuple[Path, ...],
    forbidden_secret_root: Path | None,
) -> bool:
    """Check lexical and resolved spellings against all private CA locations."""

    generated_run_root = forbidden_secret_root is not None and _is_generated_run_root(
        project_root, forbidden_secret_root
    )
    return any(
        _under_secrets_lexically(project_root, path)
        or _under_secrets(project_root, path)
        or (
            forbidden_secret_root is not None
            and (
                _under_secrets_lexically(forbidden_secret_root, path)
                or _under_secrets(forbidden_secret_root, path)
            )
        )
        or (generated_run_root and _under_generated_run_secrets(project_root, path))
        for path in paths
    )


def validate_ca_bundle_location(
    project_paths: ProjectPaths,
    configured: str,
    *,
    forbidden_secret_root: Path | None = None,
) -> Path:
    """Reject public trust material inside either private credential directory."""

    try:
        if _is_windows_device_path(configured):
            raise OutboundTlsError("TLS CA bundle is unavailable")
        lexical_path = _lexical_absolute_path(project_paths.root, configured)
        if _is_forbidden_location(project_paths.root, (lexical_path,), forbidden_secret_root):
            raise OutboundTlsError("TLS CA bundle is unavailable")
        path = project_paths.resolve(configured, approved_directories=None)
    except (OSError, ProjectPathError, ValueError):
        raise OutboundTlsError("TLS CA bundle is unavailable") from None
    if _is_forbidden_location(project_paths.root, (lexical_path, path), forbidden_secret_root):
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
        lexical_path = _lexical_absolute_path(project_paths.root, configured)
        # Re-check after symlinks and junctions are resolved, before any stat or read:
        # Either spelling may identify a private directory through an alias.
        if _is_forbidden_location(project_paths.root, (lexical_path, path), forbidden_secret_root):
            raise OutboundTlsError("TLS CA bundle is unavailable")
        size = path.stat().st_size
    except (OSError, ProjectPathError, ValueError):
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
    "is_loopback_ip_literal",
    "require_https_for_bundle",
    "resolve_ca_bundle",
    "validate_ca_bundle_location",
    "validate_ca_bundle_setting",
]
