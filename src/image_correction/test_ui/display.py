"""Ordered image evidence shared by the test UI and its label verifier."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Final

from image_correction.judging_evidence import displayed_file_sha256, evidence_digest

_IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg", ".webp"})
# Safety-bound: how many stage images the page lists.
_MAX_IMAGES_PER_RUN: Final = 64
_DISPLAY_DOMAIN: Final = "r3-test-ui-display/2"


def stage_images(case_dir: Path) -> list[Path]:
    """Match the UI's index order without descending into links or junctions."""
    found: list[Path] = []
    if case_dir.is_symlink() or case_dir.is_junction() or not case_dir.is_dir():
        return found
    for base, names, files in os.walk(case_dir, followlinks=False):
        names[:] = sorted(
            name
            for name in names
            if not (Path(base) / name).is_symlink() and not (Path(base) / name).is_junction()
        )
        for name in sorted(files):
            path = Path(base) / name
            if path.suffix.lower() in _IMAGE_SUFFIXES and not path.is_symlink():
                found.append(path)
        if len(found) >= _MAX_IMAGES_PER_RUN:
            break
    return sorted(found)[:_MAX_IMAGES_PER_RUN]


def stage_display_digest(run_dir: Path, case_id: str, case_digest: str) -> str:
    artifacts = [
        [path.relative_to(run_dir).as_posix(), displayed_file_sha256(run_dir, path)]
        for path in stage_images(run_dir / case_id)
    ]
    return evidence_digest(_DISPLAY_DOMAIN, [case_digest, artifacts])
