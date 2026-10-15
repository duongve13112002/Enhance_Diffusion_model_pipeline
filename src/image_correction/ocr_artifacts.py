"""Verify an OCR reader's weight directory against its pinned file set before any launch.

The check is exact: every pinned file must be present as a regular file of the pinned size
and SHA-256, and nothing else may sit next to them. The one tolerated extra is the Hugging
Face ``.cache`` bookkeeping directory at the PaddleOCR-VL root, which is never opened.
Pickle-bearing files (``training_args.bin``) are hash-checked and never read by a worker.
Verification reads files in place: a same-user replacement between this check and the
worker's load is outside the service threat boundary (recorded residual, not defended).
"""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from .ocr_contracts import OcrError
from .ocr_identity import ComponentPin, ReaderIdentity

# Protocol-bound streaming buffer for hashing; not a deployment choice.
HASH_CHUNK_BYTES: Final = 1_048_576
# Artifact-bound: Hugging Face download bookkeeping that may sit in a snapshot root.
TOLERATED_EXTRAS: Final = frozenset({".cache"})


@dataclass(frozen=True, slots=True)
class VerifiedWeights:
    """Directories whose contents matched the pin, in ``identity.components`` order."""

    root: Path
    components: tuple[Path, ...]


def _refuse() -> OcrError:
    return OcrError("setup_refused")


def _names(directory: Path) -> set[str]:
    try:
        return {entry.name for entry in os.scandir(directory)}
    except OSError:
        raise _refuse() from None


def _real_directory(path: Path) -> None:
    # Links and junctions are refused: the resolved path must equal the spelled one.
    try:
        if not path.is_dir() or os.path.normcase(path.resolve()) != os.path.normcase(path):
            raise _refuse()
    except OSError:
        raise _refuse() from None


def _digest(path: Path, size: int) -> str:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise _refuse()
        digest, count = hashlib.sha256(), 0
        with path.open("rb") as handle:
            while chunk := handle.read(HASH_CHUNK_BYTES):
                count += len(chunk)
                if count > size:
                    raise _refuse()
                digest.update(chunk)
    except OSError:
        raise _refuse() from None
    if count != size:
        raise _refuse()
    return digest.hexdigest()


def _verify_files(directory: Path, pin: ComponentPin, *, tolerate: frozenset[str]) -> None:
    present = _names(directory)
    expected = {name for name, _, _ in pin.files}
    if not expected <= present or present - expected - tolerate:
        raise _refuse()
    for name, size, sha256 in pin.files:
        if _digest(directory / name, size) != sha256:
            raise _refuse()


def _check_ancestors(weights: Path, pins: tuple[ComponentPin, ...]) -> None:
    """Every directory above a component holds exactly the pinned child names."""
    children: dict[PurePosixPath, set[str]] = {}
    for pin in pins:
        parts = PurePosixPath(pin.subdirectory).parts if pin.subdirectory else ()
        for depth in range(len(parts)):
            children.setdefault(PurePosixPath(*parts[:depth]), set()).add(parts[depth])
    for relative, names in children.items():
        directory = weights.joinpath(*relative.parts)
        _real_directory(directory)
        if _names(directory) != names:
            raise _refuse()


def verify_reader_weights(weights: Path, identity: ReaderIdentity) -> VerifiedWeights:
    """Raise ``OcrError("setup_refused")`` unless the directory is exactly the pinned set."""
    pins = identity.components
    if len({pin.subdirectory for pin in pins}) != len(pins):
        raise _refuse()
    _real_directory(weights)
    _check_ancestors(weights, pins)
    directories: list[Path] = []
    for pin in pins:
        directory = weights.joinpath(*pin.subdirectory.split("/")) if pin.subdirectory else weights
        _real_directory(directory)
        tolerate = frozenset() if pin.subdirectory else TOLERATED_EXTRAS
        _verify_files(directory, pin, tolerate=tolerate)
        directories.append(directory)
    return VerifiedWeights(weights, tuple(directories))
