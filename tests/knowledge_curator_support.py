"""Test-only builders for the curator import tests: tiny images, profiles, catalogues, stores."""

from __future__ import annotations

import csv
import io
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from PIL import Image

from image_correction.knowledge_curator_import import CuratorImportProfile, load_import_profile
from image_correction.knowledge_import import KnowledgeImportLimits
from image_correction.knowledge_store import KnowledgeStore, KnowledgeStoreLimits
from tests.sqlite_support import TEST_SQLITE_POLICY

EXAMPLE_PROFILE = "configs/knowledge-curator-import.example.yml"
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
            max_read_connections=3,
            max_write_connections=2,
            failed_import_blob_policy="retain_content_addressed",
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
