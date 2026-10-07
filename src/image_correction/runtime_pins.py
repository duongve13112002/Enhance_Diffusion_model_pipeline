"""Exact third-party runtime identities that editor adapters and evidence bind.

Every constant here is artifact-bound (CLAUDE.md section 5): it names one approved
dependency build, not a user setting. Diffusers is pinned to an unreleased Git
commit because no PyPI release exports the Qwen-Image-2.1 classes, so its
version string alone (``0.41.0.dev0``) is ambiguous. The verifier therefore
binds the installed distribution's PEP 610 ``direct_url.json`` commit as well as
the imported module. Changing a value is a dependency migration that invalidates
every report bound to the old runtime label (R2 WP1, N031).
"""

from __future__ import annotations

import importlib.metadata
import os
from pathlib import Path
from types import ModuleType

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

DIFFUSERS_DISTRIBUTION = "diffusers"
DIFFUSERS_VERSION = "0.41.0.dev0"
DIFFUSERS_COMMIT = "e0118ade2f60234c41bacf40330a7e2f61108849"
DIFFUSERS_SOURCE_URL = "https://github.com/huggingface/diffusers"
DIFFUSERS_RUNTIME_LABEL = "diffusers-0.41.0.dev0-e0118ade2f60"


class RuntimePinError(RuntimeError):
    """The installed runtime does not match its approved exact identity."""


def normalized_source_url(url: str) -> str:
    """Return a comparable form of a Git source URL (scheme, case and suffix insensitive)."""

    normalized = url.strip().casefold().removeprefix("git+").rstrip("/")
    return normalized.removesuffix(".git")


def verify_vcs_distribution(
    distribution: importlib.metadata.Distribution,
    *,
    version: str,
    source_url: str,
    commit: str,
) -> None:
    """Require one exact Git-installed distribution recorded by PEP 610 metadata."""

    if distribution.version != version:
        raise RuntimePinError("Installed runtime version is not approved.")
    try:
        data = loads_bounded(
            distribution.read_text("direct_url.json") or "", max_depth=MAX_STORED_JSON_DEPTH
        )
        vcs = data["vcs_info"]
        url = str(data["url"])
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimePinError("Installed runtime provenance is unavailable.") from error
    if (
        not isinstance(vcs, dict)
        or normalized_source_url(url) != normalized_source_url(source_url)
        or vcs.get("vcs") != "git"
        or vcs.get("commit_id") != commit
        or vcs.get("requested_revision") not in {None, commit}
    ):
        raise RuntimePinError("Installed runtime source commit is not approved.")


def verify_pinned_diffusers(
    module: ModuleType,
    *,
    distribution: importlib.metadata.Distribution | None = None,
) -> None:
    """Fail closed unless ``module`` is the approved Diffusers Git build."""

    if distribution is None:
        try:
            distribution = importlib.metadata.distribution(DIFFUSERS_DISTRIBUTION)
        except importlib.metadata.PackageNotFoundError as error:
            raise RuntimePinError("Pinned Diffusers is not installed.") from error
    verify_vcs_distribution(
        distribution,
        version=DIFFUSERS_VERSION,
        source_url=DIFFUSERS_SOURCE_URL,
        commit=DIFFUSERS_COMMIT,
    )
    if getattr(module, "__version__", None) != DIFFUSERS_VERSION:
        raise RuntimePinError("Imported Diffusers version is not approved.")
    if not module_is_from_distribution(module, distribution, "diffusers/__init__.py"):
        raise RuntimePinError("Imported Diffusers is not the verified distribution.")


def module_is_from_distribution(
    module: ModuleType,
    distribution: importlib.metadata.Distribution,
    relative_init: str,
) -> bool:
    """Return whether ``module`` was imported from ``distribution``'s own files."""

    module_file = getattr(module, "__file__", None)
    if not isinstance(module_file, str):
        return False
    expected = Path(str(distribution.locate_file(relative_init)))
    return _canonical_path(module_file) == _canonical_path(str(expected))


def _canonical_path(path: str) -> str:
    return os.path.normcase(str(Path(path).resolve()))
