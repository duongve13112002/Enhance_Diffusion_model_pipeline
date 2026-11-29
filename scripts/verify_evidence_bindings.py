"""Recompute every bound evidence digest in the named profiles (R2 P4a, from WP12-B2).

Walks each YAML profile for keys ending in ``_evidence_path`` and their sibling
``_evidence_sha256`` and prints one line per pair: ``OK``, ``MISMATCH``, ``MISSING``,
``UNBOUND``, ``OUTSIDE`` or ``PLACEHOLDER``. It exits 1 when any pair other than a
placeholder fails and 2 when a profile cannot be read as strict UTF-8 YAML, is larger than
``MAX_PROFILE_BYTES`` (checked from the file size before reading), or is cyclic,
too deep or too large to walk. It reads only the profile and the bound evidence
files under ``runs/``; it loads no model and makes no network call.

Usage: python scripts/verify_evidence_bindings.py [--project-root <root>] <profile>...
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
# Protocol-bound: profiles mark a deliberately unbound evidence slot with this digest.
PLACEHOLDER_SHA256 = "0" * 64
# Safety bounds: a profile is small YAML, and evidence is read in fixed-size chunks.
# YAML aliases can repeat a subtree or make it cyclic, so the walk is bounded by the
# active-path cycle check, its nesting depth and the number of visited nodes.
MAX_PROFILE_BYTES = 4 * 1024 * 1024
MAX_PROFILE_DEPTH = 64
MAX_PROFILE_NODES = 1_000_000
_CHUNK_BYTES = 1024 * 1024
_PATH_SUFFIX = "_evidence_path"
_DIGEST_SUFFIX = "_evidence_sha256"
PASSING_STATES = frozenset({"OK", "PLACEHOLDER"})


class BindingCheckError(ValueError):
    """A profile could not be read or parsed."""


@dataclass(frozen=True, slots=True)
class EvidenceBinding:
    trail: str
    path: str
    digest: str | None


@dataclass(frozen=True, slots=True)
class BindingResult:
    state: str
    profile: str
    binding: EvidenceBinding

    @property
    def failed(self) -> bool:
        return self.state not in PASSING_STATES

    def line(self) -> str:
        return f"{self.state:11} {self.profile} {self.binding.trail} {self.binding.path}"


@dataclass(slots=True)
class _Walk:
    """Bounded traversal state: the containers on the current path and the visit count."""

    found: list[EvidenceBinding] = field(default_factory=list)
    active: set[int] = field(default_factory=set)
    visited: int = 0


def collect_bindings(node: Any, trail: str = "") -> list[EvidenceBinding]:
    """Every non-empty ``*_evidence_path`` with its sibling digest, in document order.

    An acyclic alias is walked at each of its uses. A container that contains itself
    (a recursive alias), nesting deeper than ``MAX_PROFILE_DEPTH`` or more than
    ``MAX_PROFILE_NODES`` visited nodes raises ``BindingCheckError``.
    """

    walk = _Walk()
    _collect(node, trail, 0, walk)
    return walk.found


def _collect(node: Any, trail: str, depth: int, walk: _Walk) -> None:
    walk.visited += 1
    if walk.visited > MAX_PROFILE_NODES:
        raise BindingCheckError(f"profile has more than {MAX_PROFILE_NODES} nodes")
    if not isinstance(node, dict | list):
        return
    if id(node) in walk.active:
        raise BindingCheckError(f"profile contains a cyclic YAML alias at {trail or '<root>'}")
    if depth >= MAX_PROFILE_DEPTH:
        raise BindingCheckError(f"profile nests deeper than {MAX_PROFILE_DEPTH} levels")
    walk.active.add(id(node))
    try:
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and key.endswith(_PATH_SUFFIX) and value:
                    digest = node.get(key.removesuffix(_PATH_SUFFIX) + _DIGEST_SUFFIX)
                    walk.found.append(
                        EvidenceBinding(
                            trail=f"{trail}.{key}",
                            path=str(value),
                            digest=digest if isinstance(digest, str) else None,
                        )
                    )
                _collect(value, f"{trail}.{key}", depth + 1, walk)
        else:
            for index, item in enumerate(node):
                _collect(item, f"{trail}[{index}]", depth + 1, walk)
    finally:
        walk.active.discard(id(node))


def _inside(root: Path, value: str | Path, directory: str) -> Path | None:
    """Resolve ``value`` under ``root/directory``; ``None`` when it escapes or names secrets."""

    candidate = (root / value).resolve()
    approved = (root / directory).resolve()
    if not candidate.is_relative_to(approved) or ".secrets" in {
        part.casefold() for part in candidate.relative_to(root.resolve()).parts
    }:
        return None
    return candidate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def check_binding(root: Path, binding: EvidenceBinding) -> str:
    """The state of one binding; only ``OK`` and ``PLACEHOLDER`` pass."""

    if binding.digest == PLACEHOLDER_SHA256:
        return "PLACEHOLDER"
    if binding.digest is None:
        return "UNBOUND"
    target = _inside(root, binding.path, "runs")
    if target is None:
        return "OUTSIDE"
    if target.is_symlink() or not target.is_file():
        return "MISSING"
    return "OK" if _sha256(target) == binding.digest else "MISMATCH"


def load_profile(root: Path, profile: str | Path) -> Any:
    """Parse one profile under ``configs/``; its size is refused before any byte is read."""

    from image_correction.config import MAX_CONFIG_DEPTH, load_profile_yaml

    path = _inside(root, profile, "configs")
    if path is None or not path.is_file():
        raise BindingCheckError(f"profile must be a file under configs: {profile}")
    oversize = f"profile exceeds {MAX_PROFILE_BYTES} bytes: {profile}"
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size > MAX_PROFILE_BYTES:
            raise BindingCheckError(oversize)
        # A file that grows after the size check still yields at most one extra byte.
        data = stream.read(MAX_PROFILE_BYTES + 1)
    if len(data) > MAX_PROFILE_BYTES:
        raise BindingCheckError(oversize)
    try:
        return load_profile_yaml(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        if isinstance(error, yaml.constructor.ConstructorError):
            if error.problem == "recursive configuration alias":
                raise BindingCheckError(
                    f"profile contains a cyclic YAML alias: {profile}"
                ) from error
            if error.problem == "configuration depth exceeded":
                raise BindingCheckError(
                    f"profile nests deeper than {MAX_CONFIG_DEPTH} levels: {profile}"
                ) from error
        raise BindingCheckError(f"profile is not valid UTF-8 YAML: {profile}") from error
    except RecursionError as error:
        raise BindingCheckError(f"profile nests too deeply to parse: {profile}") from error


def check_profile(root: Path, profile: str) -> list[BindingResult]:
    document = load_profile(root, profile)
    return [
        BindingResult(check_binding(root, binding), profile, binding)
        for binding in collect_bindings(document)
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", type=Path, default=ROOT)
    parser.add_argument("profiles", nargs="+")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    failures = 0
    for profile in args.profiles:
        try:
            results = check_profile(root, profile)
        except (BindingCheckError, OSError) as error:
            print(f"ERROR       {profile} {error}")
            return 2
        for result in results:
            print(result.line())
            failures += result.failed
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
