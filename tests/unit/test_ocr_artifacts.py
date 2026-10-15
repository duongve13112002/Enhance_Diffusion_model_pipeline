"""Exact-set weight verification and the pinned reader identities."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from image_correction.ocr_artifacts import verify_reader_weights
from image_correction.ocr_contracts import OcrError
from image_correction.ocr_identity import (
    ComponentPin,
    ReaderIdentity,
    identity_sha256,
    line_boxes_status,
    reader_identity,
)


def pin(subdirectory: str, files: dict[str, bytes]) -> ComponentPin:
    return ComponentPin(
        subdirectory,
        tuple((name, len(data), hashlib.sha256(data).hexdigest()) for name, data in files.items()),
        frozenset(),
    )


def identity(*components: ComponentPin) -> ReaderIdentity:
    return ReaderIdentity(
        reader="surya",
        label="t",
        model_id="t",
        source="t",
        revision="t",
        components=components,
        runtime=(),
        licence_name="t",
        licence_source="t",
        boxes="supported",
        confidence=True,
        polygon=True,
    )


FLAT = {"a.bin": b"alpha", "b.json": b"{}"}


def lay_out(root: Path, files: dict[str, bytes], subdirectory: str = "") -> Path:
    directory = root.joinpath(*subdirectory.split("/")) if subdirectory else root
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    return directory


def refused(root: Path, ident: ReaderIdentity) -> None:
    with pytest.raises(OcrError) as caught:
        verify_reader_weights(root, ident)
    assert caught.value.code == "setup_refused"


def test_exact_set_passes_and_returns_component_directories(tmp_path: Path) -> None:
    lay_out(tmp_path / "w", FLAT, "x/y")
    lay_out(tmp_path / "w", {"c": b"3"}, "x/z")
    ident = identity(pin("x/y", FLAT), pin("x/z", {"c": b"3"}))
    verified = verify_reader_weights(tmp_path / "w", ident)
    assert verified.components == (tmp_path / "w" / "x" / "y", tmp_path / "w" / "x" / "z")


@pytest.mark.parametrize("damage", ["missing", "extra", "size", "hash", "directory", "empty"])
def test_any_deviation_from_the_pinned_set_is_refused(tmp_path: Path, damage: str) -> None:
    root = tmp_path / "w"
    lay_out(root, FLAT)
    ident = identity(pin("", FLAT))
    if damage == "missing":
        (root / "a.bin").unlink()
    elif damage == "extra":
        (root / "extra.txt").write_bytes(b"x")
    elif damage == "size":
        (root / "a.bin").write_bytes(b"alphaa")
    elif damage == "hash":
        (root / "a.bin").write_bytes(b"alphb")
    elif damage == "directory":
        (root / "a.bin").unlink()
        (root / "a.bin").mkdir()
    else:
        for child in root.iterdir():
            child.unlink()
    refused(root, ident)


def test_missing_root_and_file_root_are_refused(tmp_path: Path) -> None:
    ident = identity(pin("", FLAT))
    refused(tmp_path / "absent", ident)
    (tmp_path / "file").write_bytes(b"x")
    refused(tmp_path / "file", ident)


def test_hf_cache_directory_is_tolerated_only_at_a_flat_root(tmp_path: Path) -> None:
    root = tmp_path / "w"
    lay_out(root, FLAT)
    (root / ".cache").mkdir()
    verify_reader_weights(root, identity(pin("", FLAT)))
    nested = tmp_path / "n"
    lay_out(nested, {"c": b"3"}, "x")
    (nested / "x" / ".cache").mkdir()
    refused(nested, identity(pin("x", {"c": b"3"})))


def test_unpinned_siblings_above_a_nested_component_are_refused(tmp_path: Path) -> None:
    root = tmp_path / "w"
    lay_out(root, {"c": b"3"}, "x/y")
    ident = identity(pin("x/y", {"c": b"3"}))
    verify_reader_weights(root, ident)
    (root / "x" / "other").mkdir()
    refused(root, ident)


def test_duplicate_component_directories_are_refused(tmp_path: Path) -> None:
    lay_out(tmp_path / "w", FLAT)
    refused(tmp_path / "w", identity(pin("", FLAT), pin("", FLAT)))


def test_linked_directories_are_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    lay_out(real, FLAT)
    link = tmp_path / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not permitted for this account")
    refused(link, identity(pin("", FLAT)))


@pytest.mark.skipif(os.name != "nt", reason="NTFS junctions exist on Windows only")
def test_a_junction_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    lay_out(real, FLAT)
    junction = tmp_path / "junction"
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(real)], capture_output=True, check=False
    )
    if made.returncode != 0:
        pytest.skip("junctions cannot be created here")
    refused(junction, identity(pin("", FLAT)))


def test_a_linked_file_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "w"
    lay_out(root, {"b.json": b"{}"})
    target = tmp_path / "outside.bin"
    target.write_bytes(b"alpha")
    try:
        os.symlink(target, root / "a.bin")
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not permitted for this account")
    refused(root, identity(pin("", FLAT)))


def test_pinned_identities_are_unique_and_well_formed() -> None:
    for reader in ("surya", "paddleocr_vl"):
        ident = reader_identity(reader)
        assert len({c.subdirectory for c in ident.components}) == len(ident.components)
        for component in ident.components:
            assert component.never_read <= {name for name, _, _ in component.files}
            for name, size, sha in component.files:
                assert size >= 0 and len(sha) == 64 and "/" not in name
        assert len(identity_sha256(ident)) == 64
    assert identity_sha256(reader_identity("surya")) != identity_sha256(
        reader_identity("paddleocr_vl")
    )
    with pytest.raises(ValueError):
        reader_identity("unknown")


def test_training_args_are_pinned_present_but_marked_never_read() -> None:
    surya = reader_identity("surya")
    marked = {name for c in surya.components for name in c.never_read}
    assert "training_args.bin" in marked


def test_box_claims_follow_what_was_verified() -> None:
    assert line_boxes_status("surya", None) == "supported"
    assert line_boxes_status("paddleocr_vl", "spotting") == "unverified"
    assert line_boxes_status("paddleocr_vl", "ocr") == "none"
    assert line_boxes_status("vlm", None) == "unverified"
    with pytest.raises(ValueError):
        line_boxes_status("other", None)
