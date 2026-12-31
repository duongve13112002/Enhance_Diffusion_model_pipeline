"""Test-only builders for the curator import tests: tiny images, profiles, catalogues, stores."""

from __future__ import annotations

import csv
import io
import os
import subprocess
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

import pytest
from PIL import Image

from image_correction.knowledge_curator_import import CuratorImportProfile, load_import_profile
from image_correction.knowledge_curator_pin import CuratorPinError, PinVault, ScryptCost
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreLimits
from image_correction.paths import ProjectPaths
from tests.sqlite_support import TEST_SQLITE_POLICY

EXAMPLE_PROFILE = "configs/knowledge-curator-import.example.yaml"
CATALOGUE_HEADER = ("file", "concept", "aliases", "source_url", "author", "license")
COMMONS = "https://commons.wikimedia.org/wiki/File:"


def png_bytes(color: tuple[int, int, int] = (200, 30, 30), size: tuple[int, int] = (8, 8)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def jpeg_bytes(color: tuple[int, int, int] = (20, 160, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, "JPEG")
    return buffer.getvalue()


def animated_png_bytes() -> bytes:
    frames = [Image.new("RGB", (8, 8), color) for color in ((255, 0, 0), (0, 0, 255))]
    buffer = io.BytesIO()
    frames[0].save(buffer, "PNG", save_all=True, append_images=frames[1:], duration=50, loop=0)
    return buffer.getvalue()


def example_profile(project_root: Path, **overrides: Any) -> CuratorImportProfile:
    profile = load_import_profile(EXAMPLE_PROFILE, project_root)
    return profile.model_copy(update=overrides) if overrides else profile


def import_profile_payload(
    profile: CuratorImportProfile, *, mode: Literal["python", "json"] = "python"
) -> dict[str, Any]:
    """Rebuild an editable profile while keeping the record-identity dump unchanged."""
    payload = profile.model_dump(mode=mode)
    if profile.infor_import is not None:
        payload["infor_import"]["declared_names"] = profile.infor_import.declared_names
    return payload


def import_limits(**overrides: int) -> KnowledgeImportLimits:
    values: dict[str, Any] = {
        "max_jsonl_bytes": 1_048_576,
        "max_line_bytes": 65_536,
        "max_records": 200,
        "max_archive_bytes": 1_048_576,
        "max_archive_members": 50,
        "max_archive_uncompressed_bytes": 2_097_152,
        "max_asset_bytes": 65_536,
        "max_total_asset_bytes": 1_048_576,
        "max_compression_ratio": 100.0,
        "max_image_pixels": 4_096,
        "allowed_media_types": ("text/plain", "application/json", "image/png", "image/jpeg"),
    }
    values.update(overrides)
    return KnowledgeImportLimits(**values)


def make_store(
    project_root: Path, project_tmp: Path, *, max_records_per_transaction: int = 200
) -> KnowledgeStore:
    return KnowledgeStore(
        project_root,
        project_tmp / "kcurator.sqlite3",
        project_tmp / "kcurator-blobs",
        KnowledgeStoreLimits(
            busy_timeout_ms=500,
            max_records_per_transaction=max_records_per_transaction,
            max_read_records=2_000,
            scan_page_rows=64,
            scan_page_bytes=1048576,
            scan_timeout_seconds=30.0,
            max_read_connections=3,
            max_write_connections=2,
            sqlite_policy=TEST_SQLITE_POLICY,
        ),
    )


def catalogue_text(rows: Sequence[Sequence[str]], header: Sequence[str] = CATALOGUE_HEADER) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def csv_row(
    file: str,
    concept: str = "Corgi dog",
    aliases: str = "welsh corgi|corgi",
    source_url: str | None = None,
    author: str = "A. Photographer",
    license_id: str = "CC-BY-SA-4.0",
) -> tuple[str, ...]:
    return (
        file,
        concept,
        aliases,
        source_url or f"{COMMONS}{Path(file).name}",
        author,
        license_id,
    )


def write_folder(
    folder: Path,
    images: Mapping[str, bytes],
    rows: Sequence[Sequence[str]],
    *,
    catalogue_name: str = "catalogue.csv",
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in images.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (folder / catalogue_name).write_text(catalogue_text(rows), encoding="utf-8")
    return folder


def link_directory(link: Path, target: Path) -> None:
    """A directory symlink, or an NTFS junction on Windows hosts without symlink privilege."""

    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except OSError:
        if os.name != "nt":
            pytest.skip("symbolic links are not available on this host")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        check=False,
        timeout=30,
    )
    if completed.returncode != 0:
        pytest.skip("neither symbolic links nor junctions can be created on this host")


def remove_link(link: Path) -> None:
    """Remove a link or junction itself; never recurse into the directory it points at."""

    if link.is_symlink():
        link.unlink()
    else:
        os.rmdir(link)


def write_import_set(
    directory: Path, lines: Sequence[str], assets: Mapping[str, bytes]
) -> tuple[Path, Path]:
    """Write a knowledge-import JSONL and ZIP the way the 285-record export does."""

    directory.mkdir(parents=True, exist_ok=True)
    jsonl = directory / "knowledge-import.jsonl"
    jsonl.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    archive = directory / "knowledge-assets.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as bundle:
        for name, data in assets.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100600 << 16
            bundle.writestr(info, data)
    return jsonl, archive


# Cheapest cost the PIN parser accepts; the default-cost path has its own tests.
CHEAP_PIN_COST = ScryptCost(n=2**14, r=8, p=1)
TEST_PIN = "correct horse"


class ScriptedConsole:
    """A labelled test double for the terminal: scripted secrets, recorded prompts."""

    def __init__(self, *secrets: str, interactive: bool = True) -> None:
        self.secrets = list(secrets)
        self.interactive = interactive
        self.prompts: list[str] = []

    def is_interactive(self) -> bool:
        return self.interactive

    def read_secret(self, prompt: str) -> str:
        if not self.secrets:
            raise CuratorPinError("no scripted secret left")
        self.prompts.append(prompt)
        return self.secrets.pop(0)


def secrets_dir(root: Path) -> Path:
    """The test project's own ``.secrets/``; never the real one."""

    target = root / ".secrets"
    target.mkdir(exist_ok=True)
    return target


def store_test_pin(root: Path, curator_id: str, pin: str = TEST_PIN, **vault: Any) -> PinVault:
    secrets_dir(root)
    options: dict[str, Any] = {"max_attempts": 3, "min_length": 8, "cost": CHEAP_PIN_COST}
    options.update(vault)
    pin_vault = PinVault(ProjectPaths(root), ".secrets/curator-pin", **options)
    pin_vault.set_pin(ScriptedConsole(pin, pin), curator_id=curator_id)
    return pin_vault
