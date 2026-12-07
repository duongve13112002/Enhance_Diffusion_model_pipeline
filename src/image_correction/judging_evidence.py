"""Canonical byte identity for offline judging evidence."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from image_correction.safe_artifact_io import require_safe_project_artifact_path

PART_A_LABEL_SCHEMA: Final = "r3-a0-user-labels-v2"
LEGACY_PART_A_LABEL_SCHEMA: Final = "r3-a0-user-labels-v1"
_PART_A_DISPLAY_DOMAIN: Final = "r3-a0-part-a-display/2"


def evidence_digest(domain: str, preimage: object) -> str:
    """Frame the protocol domain and structured preimage without delimiter ambiguity."""
    encoded = json.dumps(
        [domain, preimage],
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def displayed_file_sha256(root: Path, path: Path) -> str:
    """Hash a contained regular file and refuse a change observed during the read."""
    safe = require_safe_project_artifact_path(path, project_root=root, must_exist=True)
    before = safe.stat()
    flags = (
        os.O_RDONLY
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(os.open(safe, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
            raise ValueError("displayed evidence changed before read")
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
        current = require_safe_project_artifact_path(
            safe, project_root=root, must_exist=True
        ).stat()
        # Compare timestamps from the same API. Windows can round fstat timestamps
        # differently from the path-based stat call.
        if (
            not os.path.samestat(after, current)
            or (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns)
            != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            != (current.st_size, current.st_mtime_ns, current.st_ctime_ns)
        ):
            raise ValueError("displayed evidence changed during read")
    return digest


def part_a_display_digest(
    root: Path, rubric_sha256: str, images: Sequence[Mapping[str, str]]
) -> str:
    """Bind Part A rubric identity and the displayed image bytes per case."""
    rows = {}
    for image in images:
        case_id, path = image["image_id"], image["path"]
        if case_id in rows:
            raise ValueError("Duplicate Part A display identity.")
        terminal = image.get("terminal_path")
        rows[case_id] = [
            displayed_file_sha256(root, root / path),
            None if terminal is None else displayed_file_sha256(root, root / terminal),
        ]
    return evidence_digest(_PART_A_DISPLAY_DOMAIN, [rubric_sha256, rows])


def part_a_labels_are_legacy(
    root: Path,
    rubric_sha256: str,
    images: Sequence[Mapping[str, str]],
    labels: Mapping[str, object],
) -> bool:
    """Verify v2 Part A binding and recognize the historical rubric-only export."""
    schema = labels.get("schema")
    if schema in (None, LEGACY_PART_A_LABEL_SCHEMA) and "display_digest" not in labels:
        return True
    if schema != PART_A_LABEL_SCHEMA or labels.get("display_digest") != part_a_display_digest(
        root, rubric_sha256, images
    ):
        raise ValueError("Part A labels do not bind the current display.")
    return False
