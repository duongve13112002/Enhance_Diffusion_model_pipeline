"""Private, create-only ADD display receipts; public exports identify a receipt."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from image_correction.judging_evidence import displayed_file_sha256, evidence_digest

if TYPE_CHECKING or __package__:
    from .tool_config import (
        CONFIG_BYTES,
        PRIVATE_AREA,
        ToolError,
        project_path,
        read_bounded,
        strict_json,
    )
else:
    from tool_config import (
        CONFIG_BYTES,
        PRIVATE_AREA,
        ToolError,
        project_path,
        read_bounded,
        strict_json,
    )


_BLIND_DISPLAY_DOMAIN = "r3-e2e-blind-display/2"


def blind_display_digest(
    root: Path, output: Path, key: dict[str, Any], rows: list[dict[str, Any]]
) -> str:
    """Bind the private case mapping to the exact bytes in the public A/B page."""
    cases = []
    for row in rows:
        case = row["display"]
        paths = (
            case["image_a"],
            case["image_b"],
            *(reference["path"] for reference in case["references"]),
        )
        assets = []
        for relative in paths:
            path = Path(relative)
            if path.parts != ("assets", path.name) or path.suffix != ".png":
                raise ValueError("Invalid blind display asset path.")
            assets.append(displayed_file_sha256(root, output / path))
        terminals = [
            [relative, displayed_file_sha256(root, root / relative)]
            for relative in row["terminal_files"]
        ]
        cases.append([row["case_id"], case, terminals, assets])
    return evidence_digest(
        _BLIND_DISPLAY_DOMAIN,
        [{name: value for name, value in key.items() if name != "display_evidence"}, cases],
    )


def binding_destination(root: Path, directory: Path, output: Path, identity: str) -> Path:
    directory = project_path(root, directory, area=PRIVATE_AREA)
    output = project_path(root, output)
    if output.is_relative_to(directory) or directory.is_relative_to(output):
        raise ToolError("display_binding_not_private")
    return project_path(root, directory / (identity + ".json"), area=PRIVATE_AREA)


def new_binding_id() -> str:
    return uuid4().hex


def persist_binding(
    root: Path, directory: Path, manifest: Path, page: Path, display: list[dict[str, Any]]
) -> None:
    if TYPE_CHECKING or __package__:
        from .add_review import load_add_cases
    else:
        from add_review import load_add_cases
    cases = load_add_cases(root, manifest)
    identity = display[0]["binding_id"]
    target = binding_destination(root, directory, page.parent, identity)
    receipt = {
        "schema_version": "r3-e2e-add-display-v1",
        "binding_id": identity,
        "manifest": project_path(root, manifest).relative_to(root).as_posix(),
        "manifest_sha256": hashlib.sha256(read_bounded(manifest, CONFIG_BYTES)).hexdigest(),
        "page": project_path(root, page).relative_to(root).as_posix(),
        "page_sha256": hashlib.sha256(page.read_bytes()).hexdigest(),
        "cases": {
            row["case_id"]: {"case_id": case.case_id, "display": row}
            for case, row in zip(cases, display, strict=True)
        },
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, ensure_ascii=True, sort_keys=True, allow_nan=False)


def verify_binding(root: Path, directory: Path, manifest: Path, identity: str) -> dict[str, Any]:
    if TYPE_CHECKING or __package__:
        from .generate_label_page import decode_pixels, pixel_hash
    else:
        from generate_label_page import decode_pixels, pixel_hash
    receipt = strict_json(
        read_bounded(
            project_path(root, directory / (identity + ".json"), area=PRIVATE_AREA), CONFIG_BYTES
        )
    )
    page = project_path(root, receipt["page"])
    binding_destination(root, directory, page.parent, identity)
    if (
        receipt["schema_version"] != "r3-e2e-add-display-v1"
        or receipt["binding_id"] != identity
        or project_path(root, receipt["manifest"]) != project_path(root, manifest)
        or receipt["manifest_sha256"]
        != hashlib.sha256(read_bounded(manifest, CONFIG_BYTES)).hexdigest()
        or receipt["page_sha256"] != hashlib.sha256(page.read_bytes()).hexdigest()
    ):
        raise ToolError("display_binding_mismatch")
    for display_id, item in receipt["cases"].items():
        row = item["display"]
        if row["case_id"] != display_id or row["binding_id"] != identity:
            raise ToolError("display_binding_mismatch")
        for kind in ("source", "candidate"):
            asset = project_path(root, page.parent / row[kind + "_asset"])
            if not asset.is_relative_to(page.parent / "assets"):
                raise ToolError("display_asset_outside_page")
            with decode_pixels(asset) as pixels:
                if pixel_hash(pixels) != row[kind + "_pixel_hash"]:
                    raise ToolError("display_pixel_hash_mismatch")
    return dict(receipt["cases"])
