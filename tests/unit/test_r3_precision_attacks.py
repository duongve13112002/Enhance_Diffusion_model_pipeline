"""Additional R3-PREC identity attack: correct files with a mislabeled manifest."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from image_correction import editor_artifacts
from image_correction.paths import ProjectPaths
from tests.unit.test_r3_precision import fixture_snapshot


def test_manifest_variant_label_is_authority_even_when_files_match(tmp_path: Path) -> None:
    manifest, directory = fixture_snapshot(tmp_path, "fp16")
    mislabeled = replace(manifest, weights_variant="none")
    (tmp_path / "configs/manifest.json").write_text(
        json.dumps(mislabeled.as_dict()), encoding="utf-8"
    )
    (directory / ".artifact-manifest.json").write_text(
        json.dumps(mislabeled.as_dict()), encoding="utf-8"
    )
    with pytest.raises(editor_artifacts.SdxlArtifactError):
        editor_artifacts.verify_sdxl_inpaint_snapshot(
            ProjectPaths(tmp_path),
            snapshot_path=directory,
            weights_variant="fp16",
            manifest_path="configs/manifest.json",
            manifest_sha256=mislabeled.sha256,
        )
