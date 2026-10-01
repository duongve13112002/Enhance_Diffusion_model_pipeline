"""The artifact skip guard treats only genuine absence as absent."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support.artifact_presence import artifact_absent


def test_missing_path_and_missing_parent_are_absent(tmp_path: Path) -> None:
    assert artifact_absent(tmp_path / "processor")
    assert artifact_absent(tmp_path / "missing" / "processor")


def test_directory_is_present(tmp_path: Path) -> None:
    processor = tmp_path / "processor"
    processor.mkdir()
    assert not artifact_absent(processor)


def test_regular_file_in_place_of_directory_is_present(tmp_path: Path) -> None:
    processor = tmp_path / "processor"
    processor.write_bytes(b"not a directory")
    assert not artifact_absent(processor)


def test_dangling_link_is_present(tmp_path: Path) -> None:
    processor = tmp_path / "processor"
    try:
        processor.symlink_to(tmp_path / "gone", target_is_directory=True)
    except OSError:
        pytest.skip("this account cannot create a symlink")
    assert not processor.exists()
    assert not artifact_absent(processor)
