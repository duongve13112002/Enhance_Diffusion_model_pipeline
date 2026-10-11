"""Label-round kit tests on synthetic rasters in a temporary project root (R-060, decision 184)."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction.preservation_calibration import (
    RowSplit,
    canonical_manifest_bytes,
    load_manifest,
)
from image_correction.preservation_label_kit import (
    SHEET_COLUMNS,
    EvidenceRecord,
    LabelKitError,
    LabelRoundConfig,
    assign_split,
    build_manifest_from_sheet,
    load_round_config,
    order_records,
    select_records,
    write_manifest_file,
    write_sheet,
)

ROUTE = "route-a"
PRE_REGISTRATION_PATH = "docs/note/pre-registration.md"
PRE_REGISTRATION_BYTES = b"label round pre-registration\n"
PRE_REGISTRATION_SHA256 = hashlib.sha256(PRE_REGISTRATION_BYTES).hexdigest()
SIZE = 112
ROWS = 12
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "preservation_label_round.py"


def _metric() -> dict[str, Any]:
    # Test-only starting values; the kit has no source defaults.
    return {
        "metric_id": "aligned_tiled_residual_v1",
        "tile_px": 16,
        "exterior_margin_px": 0,
        "max_registration_shift_px": 8.0,
        "registration_min_overlap_fraction": 0.5,
        "registration_trim_fraction": 0.15,
        "local_shift_radius_px": 1,
        "colour_fit_trim_fraction": 0.1,
        "colour_fit_max_samples": 100_000,
        "max_colour_gain_deviation": 0.3,
        "max_colour_offset": 40.0,
        "min_exterior_tiles": 2,
        "min_tile_exterior_fraction": 0.5,
        "min_measured_exterior_fraction": 0.5,
        "tile_delta_e_threshold": 2.3,
        "tile_structure_threshold": 2.0,
        "pass_max_flagged_tile_ratio": 0.0,
        "reject_above_flagged_tile_ratio": 0.1,
    }


def _config_data(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "label_protocol_id": "test-protocol",
        "pre_registration_sha256": PRE_REGISTRATION_SHA256,
        "pre_registration_path": PRE_REGISTRATION_PATH,
        "selection_seed": 7,
        "confidence": 0.95,
        "output_directory": "runs/label-round",
        "routes": {
            ROUTE: {
                "evidence_index": "runs/evidence/index.json",
                "rows": ROWS,
                "evaluation_fraction": 0.5,
                "max_image_pixels": 1_000_000,
                "max_image_bytes": 5_000_000,
                "metric": _metric(),
            }
        },
    }
    data.update(overrides)
    return data


def _field(seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (14, 14, 3), dtype=np.uint8)
    return (
        Image.fromarray(small)
        .resize((160, 160), Image.Resampling.BICUBIC)
        .crop((16, 16, 16 + SIZE, 16 + SIZE))
    )


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _mask_png() -> bytes:
    flags = np.zeros((SIZE, SIZE), dtype=np.uint8)
    flags[40:70, 40:70] = 255
    return _png(Image.fromarray(flags, mode="L"))


def _build_evidence(root: Path, count: int = ROWS) -> list[dict[str, Any]]:
    evidence = root / "runs" / "evidence"
    evidence.mkdir(parents=True)
    (evidence / "mask.png").write_bytes(_mask_png())
    records: list[dict[str, Any]] = []
    for index in range(count):
        source = _field(100 + index)
        pixels = np.asarray(source).copy()
        if index % 2:
            pixels[0:32, 0:32] = 255 - pixels[0:32, 0:32]
        (evidence / f"s{index}.png").write_bytes(_png(source))
        (evidence / f"c{index}.png").write_bytes(_png(Image.fromarray(pixels)))
        records.append(
            {
                "row_id": f"row-{index}",
                "source_path": f"runs/evidence/s{index}.png",
                "candidate_path": f"runs/evidence/c{index}.png",
                "support_mask_path": "runs/evidence/mask.png",
                "editor_identity": "editor-x",
            }
        )
    (evidence / "index.json").write_text(json.dumps(records), encoding="utf-8")
    return records


def _write_config(
    root: Path, data: dict[str, Any], *, pre_registration: bytes | None = PRE_REGISTRATION_BYTES
) -> LabelRoundConfig:
    if pre_registration is not None:
        (root / PRE_REGISTRATION_PATH).parent.mkdir(parents=True, exist_ok=True)
        (root / PRE_REGISTRATION_PATH).write_bytes(pre_registration)
    configs = root / "configs"
    configs.mkdir(exist_ok=True)
    (configs / "round.json").write_text(json.dumps(data), encoding="utf-8")
    return load_round_config(root, Path("configs/round.json"))


@pytest.fixture
def project(tmp_path: Path) -> tuple[Path, LabelRoundConfig]:
    _build_evidence(tmp_path)
    return tmp_path, _write_config(tmp_path, _config_data())


def _read_sheet(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or ()), rows


def _fill(sheet: Path, key: Path, labels: dict[str, str] | None = None) -> Path:
    """Fill the label column like a person: bad where the candidate visibly differs."""

    header, rows = _read_sheet(sheet)
    root = sheet.parents[2]
    for line in rows:
        source = np.asarray(Image.open(root / line["source_path"]))
        candidate = np.asarray(Image.open(root / line["candidate_path"]))
        visible = "bad" if (source != candidate).any() else "good"
        line["label"] = (labels or {}).get(line["row_id"], visible)
    filled = sheet.with_name("filled.csv")
    with filled.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    assert key.exists()
    return filled


def test_sheet_is_blind_and_carries_hashes_and_identity(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    header, rows = _read_sheet(files.sheet_path)
    assert tuple(header) == SHEET_COLUMNS
    assert len(rows) == files.rows == ROWS
    assert all(line["label"] == "" for line in rows)
    assert all(line["route_id"] == ROUTE for line in rows)
    first = rows[0]
    source = root / first["source_path"]
    assert first["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert files.sheet_sha256 == hashlib.sha256(files.sheet_path.read_bytes()).hexdigest()
    # The metric decision lives only in the hidden key, never in the sheet the user labels.
    assert "metric_decision" not in files.sheet_path.read_text(encoding="utf-8")
    key = json.loads(files.key_path.read_text(encoding="utf-8"))
    assert key["sheet_sha256"] == files.sheet_sha256
    assert {item["metric_decision"] for item in key["rows"]} <= {"pass", "review", "reject"}


def test_sheet_is_reproducible_byte_for_byte(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    first = write_sheet(root, config, ROUTE).sheet_path.read_bytes()
    second = write_sheet(root, config, ROUTE).sheet_path.read_bytes()
    assert first == second


def test_selection_is_deterministic_seeded_and_exact_count() -> None:
    records = [
        EvidenceRecord(
            row_id=f"r{i}", source_path="runs/s", candidate_path="runs/c", editor_identity="e"
        )
        for i in range(20)
    ]
    first = select_records(records, count=5, seed=1, route_id=ROUTE)
    assert first == select_records(list(reversed(records)), count=5, seed=1, route_id=ROUTE)
    assert len(first) == 5
    assert first != select_records(records, count=5, seed=2, route_id=ROUTE)
    assert first != select_records(records, count=5, seed=1, route_id="route-b")


def test_split_depends_on_source_digest_only() -> None:
    digest = hashlib.sha256(b"one-source").hexdigest()
    assert assign_split(digest, seed=3, evaluation_fraction=0.5) == assign_split(
        digest, seed=3, evaluation_fraction=0.5
    )
    splits = {
        assign_split(hashlib.sha256(str(i).encode()).hexdigest(), seed=3, evaluation_fraction=0.5)
        for i in range(64)
    }
    assert splits == {RowSplit.FIT, RowSplit.EVALUATION}
    # The fraction is a configured value: 0.0001 sends almost everything to fit.
    low = [
        assign_split(
            hashlib.sha256(str(i).encode()).hexdigest(), seed=3, evaluation_fraction=0.0001
        )
        for i in range(64)
    ]
    assert low.count(RowSplit.EVALUATION) <= 1


def test_one_source_never_lands_in_both_splits(tmp_path: Path) -> None:
    records = _build_evidence(tmp_path)
    # Two rows share one source image, so they must share one split.
    shared = tmp_path / "runs" / "evidence" / "s0.png"
    (tmp_path / "runs" / "evidence" / "s1.png").write_bytes(shared.read_bytes())
    pixels = np.asarray(_field(100)).copy()
    pixels[0:32, 0:32] = 255 - pixels[0:32, 0:32]
    (tmp_path / "runs" / "evidence" / "c1.png").write_bytes(_png(Image.fromarray(pixels)))
    assert records[0]["source_path"] != records[1]["source_path"]
    config = _write_config(tmp_path, _config_data())
    files = write_sheet(tmp_path, config, ROUTE)
    key = {
        item["row_id"]: item["split"]
        for item in json.loads(files.key_path.read_text(encoding="utf-8"))["rows"]
    }
    assert key["row-0"] == key["row-1"]


def _first_selected(records: list[dict[str, Any]]) -> str:
    """The row the seeded order meets first, so a broken row is certain to be encountered."""

    ordered = order_records(
        [EvidenceRecord.model_validate(item) for item in records], seed=7, route_id=ROUTE
    )
    return ordered[0].row_id


def _rewrite_index(root: Path, records: list[dict[str, Any]]) -> None:
    (root / "runs" / "evidence" / "index.json").write_text(json.dumps(records), encoding="utf-8")


def test_unmeasurable_row_is_excluded_never_calibration_evidence(tmp_path: Path) -> None:
    records = _build_evidence(tmp_path, count=ROWS + 3)
    victim = _first_selected(records)
    # A candidate on another canvas cannot be measured.
    index = int(victim.split("-")[1])
    (tmp_path / "runs" / "evidence" / f"c{index}.png").write_bytes(
        _png(Image.new("RGB", (64, 64), (10, 20, 30)))
    )
    config = _write_config(tmp_path, _config_data())
    files = write_sheet(tmp_path, config, ROUTE)
    key = json.loads(files.key_path.read_text(encoding="utf-8"))
    assert victim not in {item["row_id"] for item in key["rows"]}
    assert [item["row_id"] for item in key["excluded_rows"]] == [victim]
    assert key["excluded_rows"][0]["metric_state"] == "unverifiable"
    assert [item.row_id for item in files.excluded] == [victim]
    assert files.rows == len(key["rows"]) == ROWS
    assert victim not in files.sheet_path.read_text(encoding="utf-8")


def test_global_edit_row_is_excluded_never_calibration_evidence(tmp_path: Path) -> None:
    records = _build_evidence(tmp_path, count=ROWS + 3)
    victim = _first_selected(records)
    for item in records:
        if item["row_id"] == victim:
            item["global_edit"] = True
            item.pop("support_mask_path")
    _rewrite_index(tmp_path, records)
    config = _write_config(tmp_path, _config_data())
    files = write_sheet(tmp_path, config, ROUTE)
    key = json.loads(files.key_path.read_text(encoding="utf-8"))
    assert victim not in {item["row_id"] for item in key["rows"]}
    assert key["excluded_rows"] == [
        {"row_id": victim, "metric_state": "not_applicable", "reason_code": "global_edit"}
    ]


@pytest.mark.parametrize("kind", ["missing_mask", "full_canvas_mask", "margin_swallowed"])
def test_each_unmeasurable_kind_is_excluded(tmp_path: Path, kind: str) -> None:
    records = _build_evidence(tmp_path, count=ROWS + 3)
    victim = _first_selected(records)
    data = _config_data()
    if kind == "missing_mask":
        for item in records:
            if item["row_id"] == victim:
                item.pop("support_mask_path")
    elif kind == "full_canvas_mask":
        full = tmp_path / "runs" / "evidence" / "full.png"
        full.write_bytes(_png(Image.new("L", (SIZE, SIZE), 255)))
        for item in records:
            if item["row_id"] == victim:
                item["support_mask_path"] = "runs/evidence/full.png"
    else:
        data["routes"][ROUTE]["metric"]["exterior_margin_px"] = 60
    _rewrite_index(tmp_path, records)
    config = _write_config(tmp_path, data)
    if kind == "margin_swallowed":
        with pytest.raises(LabelKitError, match="measurable rows"):
            write_sheet(tmp_path, config, ROUTE)
        return
    files = write_sheet(tmp_path, config, ROUTE)
    assert victim in {item.row_id for item in files.excluded}
    assert victim not in {
        item["row_id"] for item in json.loads(files.key_path.read_text(encoding="utf-8"))["rows"]
    }


def test_padding_with_unmeasurable_rows_cannot_lower_the_bound(tmp_path: Path) -> None:
    # Gemini F1: unmeasurable rows labelled bad must not become unmissable bad rows.
    records = _build_evidence(tmp_path, count=ROWS)
    evidence = tmp_path / "runs" / "evidence"
    for index in range(ROWS, ROWS + 40):
        (evidence / f"s{index}.png").write_bytes(_png(_field(500 + index)))
        (evidence / f"c{index}.png").write_bytes(_png(Image.new("RGB", (32, 32), (index, 0, 0))))
        records.append(
            {
                "row_id": f"row-{index}",
                "source_path": f"runs/evidence/s{index}.png",
                "candidate_path": f"runs/evidence/c{index}.png",
                "support_mask_path": "runs/evidence/mask.png",
                "editor_identity": "editor-x",
            }
        )
    _rewrite_index(tmp_path, records)
    config = _write_config(tmp_path, _config_data())
    files = write_sheet(tmp_path, config, ROUTE)
    _, rows = _read_sheet(files.sheet_path)
    assert all(int(line["row_id"].split("-")[1]) < ROWS for line in rows)
    manifest = build_manifest_from_sheet(
        tmp_path,
        config,
        ROUTE,
        filled_sheet=_fill(files.sheet_path, files.key_path),
        key_path=files.key_path,
    )
    assert {row.metric_state for row in manifest.rows} == {"diagnostic_uncalibrated"}
    assert len(manifest.rows) == ROWS
    measured_bad = sum(
        1 for row in manifest.rows if row.label.value == "bad" and row.split is RowSplit.EVALUATION
    )
    assert manifest.summary.evaluation_bad_rows == measured_bad


def test_a_key_row_the_metric_did_not_measure_is_refused(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    key = json.loads(files.key_path.read_text(encoding="utf-8"))
    key["rows"][0]["metric_state"] = "unverifiable"
    files.key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError, match="did not measure"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_too_few_measurable_rows_are_refused(tmp_path: Path) -> None:
    _build_evidence(tmp_path, count=ROWS - 1)
    config = _write_config(tmp_path, _config_data())
    with pytest.raises(LabelKitError, match="measurable rows"):
        write_sheet(tmp_path, config, ROUTE)


def test_unknown_route_is_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    with pytest.raises(LabelKitError, match="not configured"):
        write_sheet(root, config, "route-z")


def test_duplicate_candidate_digest_is_refused(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    evidence = tmp_path / "runs" / "evidence"
    (evidence / "s3.png").write_bytes((evidence / "s2.png").read_bytes())
    (evidence / "c3.png").write_bytes((evidence / "c2.png").read_bytes())
    config = _write_config(tmp_path, _config_data())
    with pytest.raises(LabelKitError, match="share one candidate digest"):
        write_sheet(tmp_path, config, ROUTE)


def test_duplicate_row_ids_in_the_index_are_refused(tmp_path: Path) -> None:
    records = _build_evidence(tmp_path)
    records[1]["row_id"] = records[0]["row_id"]
    (tmp_path / "runs" / "evidence" / "index.json").write_text(
        json.dumps(records), encoding="utf-8"
    )
    config = _write_config(tmp_path, _config_data())
    with pytest.raises(LabelKitError, match="unique"):
        write_sheet(tmp_path, config, ROUTE)


@pytest.mark.parametrize(
    "source_path",
    ["data/private/secret.png", "../outside.png", "models/x.png", "C:/Windows/win.ini"],
)
def test_evidence_outside_runs_is_refused(tmp_path: Path, source_path: str) -> None:
    records = _build_evidence(tmp_path)
    records[0]["source_path"] = source_path
    (tmp_path / "runs" / "evidence" / "index.json").write_text(
        json.dumps(records), encoding="utf-8"
    )
    config = _write_config(tmp_path, _config_data())
    with pytest.raises(LabelKitError, match="approved project path"):
        write_sheet(tmp_path, config, ROUTE)


def test_private_data_directory_is_never_an_evidence_index(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    private = tmp_path / "data" / "private"
    private.mkdir(parents=True)
    (private / "index.json").write_text("[]", encoding="utf-8")
    data = _config_data()
    data["routes"][ROUTE]["evidence_index"] = "data/private/index.json"
    config = _write_config(tmp_path, data)
    with pytest.raises(LabelKitError, match="approved project path"):
        write_sheet(tmp_path, config, ROUTE)


def test_output_directory_outside_the_project_is_refused(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    config = _write_config(tmp_path, _config_data(output_directory="../escape"))
    with pytest.raises(LabelKitError, match="output_directory"):
        write_sheet(tmp_path, config, ROUTE)
    assert not (tmp_path.parent / "escape").exists()


def test_round_config_must_live_inside_the_project(tmp_path: Path) -> None:
    (tmp_path / "configs").mkdir()
    with pytest.raises(LabelKitError, match="approved project path"):
        load_round_config(tmp_path, Path("../round.json"))


@pytest.mark.parametrize(
    "mutation",
    [
        {"selection_seed": -1},
        {"confidence": 1.0},
        {"confidence": 0.0},
        {"pre_registration_sha256": "xyz"},
        {"pre_registration_path": ""},
        {"label_protocol_id": ""},
        {"unexpected": 1},
        {"routes": {}},
    ],
)
def test_round_config_refuses_invalid_values(tmp_path: Path, mutation: dict[str, Any]) -> None:
    with pytest.raises(LabelKitError, match="invalid"):
        _write_config(tmp_path, _config_data(**mutation))


@pytest.mark.parametrize(
    "key",
    [
        "evidence_index",
        "rows",
        "evaluation_fraction",
        "max_image_pixels",
        "max_image_bytes",
        "metric",
    ],
)
def test_every_route_key_is_required(tmp_path: Path, key: str) -> None:
    data = _config_data()
    del data["routes"][ROUTE][key]
    with pytest.raises(LabelKitError, match="invalid"):
        _write_config(tmp_path, data)


def test_route_ids_must_be_unique_ignoring_case(tmp_path: Path) -> None:
    data = _config_data()
    data["routes"]["ROUTE-A"] = data["routes"][ROUTE]
    with pytest.raises(LabelKitError, match="invalid"):
        _write_config(tmp_path, data)


def test_pixel_bound_override_refuses_a_large_image(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    data = _config_data()
    data["routes"][ROUTE]["max_image_pixels"] = 100
    config = _write_config(tmp_path, data)
    with pytest.raises(LabelKitError, match="pixel bound"):
        write_sheet(tmp_path, config, ROUTE)


def test_byte_bound_override_refuses_a_large_file(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    data = _config_data()
    data["routes"][ROUTE]["max_image_bytes"] = 100
    config = _write_config(tmp_path, data)
    with pytest.raises(LabelKitError, match="size bound"):
        write_sheet(tmp_path, config, ROUTE)


def test_undecodable_evidence_is_refused(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    (tmp_path / "runs" / "evidence" / "s0.png").write_bytes(b"not an image")
    config = _write_config(tmp_path, _config_data())
    with pytest.raises(LabelKitError, match="could not be decoded"):
        write_sheet(tmp_path, config, ROUTE)


def test_filled_sheet_builds_a_hash_bound_manifest(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    manifest = build_manifest_from_sheet(
        root, config, ROUTE, filled_sheet=filled, key_path=files.key_path
    )
    assert manifest.route_id == ROUTE
    assert manifest.pre_registration_sha256 == config.pre_registration_sha256
    assert len(manifest.rows) == ROWS
    assert {row.label_origin for row in manifest.rows} == {"user_label"}
    assert {row.evidence_origin for row in manifest.rows} == {"real_editor_output"}
    target = Path("runs/label-round/manifest.json")
    digest = write_manifest_file(root, manifest, target)
    written = (root / target).read_bytes()
    assert digest == hashlib.sha256(written).hexdigest()
    assert written == canonical_manifest_bytes(manifest)
    assert load_manifest(root / target, expected_sha256=digest).rows == manifest.rows


@pytest.mark.parametrize("label", ["", "  ", "maybe", "pass", "1"])
def test_missing_or_unknown_label_is_refused(
    project: tuple[Path, LabelRoundConfig], label: str
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path, {"row-3": label})
    with pytest.raises(LabelKitError, match="no valid user label"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_blank_sheet_never_becomes_a_manifest(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    with pytest.raises(LabelKitError, match="no valid user label"):
        build_manifest_from_sheet(
            root, config, ROUTE, filled_sheet=files.sheet_path, key_path=files.key_path
        )


def test_label_text_is_case_and_space_insensitive(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    labels = {f"row-{i}": (" BAD " if i % 2 else "Good") for i in range(ROWS)}
    filled = _fill(files.sheet_path, files.key_path, labels)
    manifest = build_manifest_from_sheet(
        root, config, ROUTE, filled_sheet=filled, key_path=files.key_path
    )
    assert {row.label.value for row in manifest.rows} == {"bad", "good"}


def test_changed_columns_are_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    text = filled.read_text(encoding="utf-8").replace(
        "editor_identity,label", "label,editor_identity", 1
    )
    filled.write_text(text, encoding="utf-8")
    with pytest.raises(LabelKitError, match="columns"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_added_or_removed_rows_are_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    lines = filled.read_text(encoding="utf-8").splitlines()
    filled.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    with pytest.raises(LabelKitError, match="rows were added or removed"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_reordered_rows_are_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    lines = filled.read_text(encoding="utf-8").splitlines()
    lines[1], lines[2] = lines[2], lines[1]
    filled.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LabelKitError, match="rows were added or removed"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_swapped_candidate_image_invalidates_the_labels(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    _, rows = _read_sheet(filled)
    victim = root / rows[0]["candidate_path"]
    victim.write_bytes(_png(Image.new("RGB", (SIZE, SIZE), (1, 2, 3))))
    with pytest.raises(LabelKitError, match="no longer matches its sheet hash"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_key_for_another_route_is_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    key = json.loads(files.key_path.read_text(encoding="utf-8"))
    key["route_id"] = "route-z"
    files.key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError, match="different route"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_malformed_key_is_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    files.key_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(LabelKitError, match="label key is invalid"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


def test_manifest_output_outside_the_project_is_refused(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    manifest = build_manifest_from_sheet(
        root,
        config,
        ROUTE,
        filled_sheet=_fill(files.sheet_path, files.key_path),
        key_path=files.key_path,
    )
    with pytest.raises(LabelKitError, match="approved project path"):
        write_manifest_file(root, manifest, Path("../manifest.json"))
    with pytest.raises(LabelKitError, match="approved project path"):
        write_manifest_file(root, manifest, Path("src/manifest.json"))


def _cli(arguments: list[str]) -> int:
    spec = importlib.util.spec_from_file_location("preservation_label_round", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return int(module.main(arguments))


def test_cli_writes_a_sheet_then_a_manifest(
    project: tuple[Path, LabelRoundConfig], capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = project
    base = ["--project-root", str(root)]
    common = ["--config", "configs/round.json", "--route", ROUTE]
    assert _cli([*base, "sheet", *common]) == 0
    sheet = root / "runs" / "label-round" / f"{ROUTE}.label_sheet.csv"
    key = root / "runs" / "label-round" / f"{ROUTE}.label_key.json"
    assert sheet.exists() and key.exists()
    filled = _fill(sheet, key)
    code = _cli(
        [
            *base,
            "manifest",
            *common,
            "--filled-sheet",
            str(filled),
            "--key",
            str(key),
            "--output",
            "runs/label-round/manifest.json",
        ]
    )
    assert code == 0
    assert "miss_rate_upper_bound=" in capsys.readouterr().out
    assert (root / "runs" / "label-round" / "manifest.json").exists()


def test_cli_exit_code_two_on_a_refused_round(
    project: tuple[Path, LabelRoundConfig], capsys: pytest.CaptureFixture[str]
) -> None:
    root, _ = project
    code = _cli(
        ["--project-root", str(root), "sheet", "--config", "configs/round.json", "--route", "nope"]
    )
    assert code == 2
    assert "label round refused" in capsys.readouterr().err


def test_cli_refuses_a_blank_sheet(
    project: tuple[Path, LabelRoundConfig], capsys: pytest.CaptureFixture[str]
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    code = _cli(
        [
            "--project-root",
            str(root),
            "manifest",
            "--config",
            "configs/round.json",
            "--route",
            ROUTE,
            "--filled-sheet",
            str(files.sheet_path),
            "--key",
            str(files.key_path),
            "--output",
            "runs/label-round/manifest.json",
        ]
    )
    assert code == 2
    assert not (root / "runs" / "label-round" / "manifest.json").exists()


def test_pre_registration_path_is_a_required_config_key(tmp_path: Path) -> None:
    data = _config_data()
    del data["pre_registration_path"]
    with pytest.raises(LabelKitError, match="invalid"):
        _write_config(tmp_path, data)


def test_sheet_is_refused_when_the_pre_registration_file_changed(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    (root / PRE_REGISTRATION_PATH).write_bytes(PRE_REGISTRATION_BYTES + b"edited")
    with pytest.raises(LabelKitError, match="digest differs"):
        write_sheet(root, config, ROUTE)
    assert not (root / "runs" / "label-round").exists()


def test_sheet_is_refused_when_the_pre_registration_file_is_missing(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    (root / PRE_REGISTRATION_PATH).unlink()
    with pytest.raises(LabelKitError, match="approved project path"):
        write_sheet(root, config, ROUTE)


def test_placeholder_pre_registration_digest_is_refused_on_use(tmp_path: Path) -> None:
    _build_evidence(tmp_path)
    config = _write_config(tmp_path, _config_data(pre_registration_sha256="0" * 64))
    with pytest.raises(LabelKitError, match="digest differs"):
        write_sheet(tmp_path, config, ROUTE)


def test_manifest_is_refused_when_the_pre_registration_file_changed_after_the_sheet(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    files = write_sheet(root, config, ROUTE)
    filled = _fill(files.sheet_path, files.key_path)
    (root / PRE_REGISTRATION_PATH).write_bytes(b"rewritten after the labels were seen")
    with pytest.raises(LabelKitError, match="digest differs"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=files.key_path)


@pytest.mark.parametrize("location", ["models/pre.md", "../pre.md", "tmp-absolute"], ids=str)
def test_pre_registration_path_outside_the_approved_directories_is_refused(
    tmp_path: Path, location: str
) -> None:
    _build_evidence(tmp_path)
    if location == "tmp-absolute":
        location = str((tmp_path.parent / "elsewhere.md").resolve())
    config = _write_config(tmp_path, _config_data(pre_registration_path=location))
    with pytest.raises(LabelKitError, match="approved project path"):
        write_sheet(tmp_path, config, ROUTE)


def _filled_round(root: Path, config: LabelRoundConfig) -> tuple[Path, Path]:
    files = write_sheet(root, config, ROUTE)
    return _fill(files.sheet_path, files.key_path), files.key_path


def _rewrite_sheet(path: Path, edit: Any) -> None:
    header, rows = _read_sheet(path)
    edit(rows)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _round_with_metric(root: Path, **overrides: Any) -> LabelRoundConfig:
    data = _config_data()
    data["routes"][ROUTE]["metric"].update(overrides)
    return _write_config(root, data)


@pytest.mark.parametrize(
    "overrides",
    [
        {"tile_delta_e_threshold": 9.0},
        {"pass_max_flagged_tile_ratio": 0.05},
        {"min_tile_exterior_fraction": 0.6},
        {"min_measured_exterior_fraction": 0.6},
    ],
    ids=str,
)
def test_labels_are_refused_under_other_metric_settings(
    project: tuple[Path, LabelRoundConfig], overrides: dict[str, Any]
) -> None:
    # Opus F1 probe A: the same sheet and key built into a manifest under looser settings.
    root, config = project
    filled, key = _filled_round(root, config)
    swapped = _round_with_metric(root, **overrides)
    with pytest.raises(LabelKitError, match="parameters_sha256"):
        build_manifest_from_sheet(root, swapped, ROUTE, filled_sheet=filled, key_path=key)


def test_labels_are_refused_under_another_label_protocol(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    filled, key = _filled_round(root, config)
    other = _write_config(root, _config_data(label_protocol_id="another-protocol"))
    with pytest.raises(LabelKitError, match="label_protocol_id"):
        build_manifest_from_sheet(root, other, ROUTE, filled_sheet=filled, key_path=key)


def test_labels_are_refused_under_another_evaluation_fraction(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    filled, key = _filled_round(root, config)
    data = _config_data()
    data["routes"][ROUTE]["evaluation_fraction"] = 0.05
    other = _write_config(root, data)
    with pytest.raises(LabelKitError, match="split differs"):
        build_manifest_from_sheet(root, other, ROUTE, filled_sheet=filled, key_path=key)


@pytest.mark.parametrize(
    "field",
    [
        "key_version",
        "metric_id",
        "metric_implementation_version",
        "parameters_sha256",
        "pre_registration_sha256",
        "label_protocol_id",
        "selection_seed",
    ],
)
def test_every_bound_key_field_is_checked(
    project: tuple[Path, LabelRoundConfig], field: str
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    key = json.loads(key_path.read_text(encoding="utf-8"))
    key[field] = 12345 if field == "selection_seed" else "tampered"
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError, match=field):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


def test_swapped_candidate_with_a_rewritten_sheet_hash_is_refused(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    # Opus F1 probe B: new candidate, new hash in the sheet row, recheck would pass.
    root, config = project
    filled, key_path = _filled_round(root, config)
    _, rows = _read_sheet(filled)
    victim = rows[0]
    replacement = _png(Image.new("RGB", (SIZE, SIZE), (9, 9, 9)))
    (root / victim["candidate_path"]).write_bytes(replacement)

    def rewrite(lines: list[dict[str, str]]) -> None:
        lines[0]["candidate_sha256"] = hashlib.sha256(replacement).hexdigest()

    _rewrite_sheet(filled, rewrite)
    with pytest.raises(LabelKitError, match="outside the label column"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


@pytest.mark.parametrize("swapped", ["candidate", "support_mask"])
def test_swapped_candidate_with_a_matching_sheet_digest_still_fails_the_row_binding(
    project: tuple[Path, LabelRoundConfig], swapped: str
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    _, rows = _read_sheet(filled)
    index = next(i for i, line in enumerate(rows) if line[f"{swapped}_path"])
    if swapped == "candidate":
        replacement = _png(Image.new("RGB", (SIZE, SIZE), (9, 9, 9)))
    else:
        replacement = _png(Image.new("L", (SIZE, SIZE), 0))
    (root / rows[index][f"{swapped}_path"]).write_bytes(replacement)

    def rewrite(lines: list[dict[str, str]]) -> None:
        lines[index][f"{swapped}_sha256"] = hashlib.sha256(replacement).hexdigest()

    _rewrite_sheet(filled, rewrite)
    # An attacker who also rewrites the key's sheet digest still meets the per-row hashes.
    blanked = filled.with_name("blanked.csv")
    _, blank_rows = _read_sheet(filled)
    for line in blank_rows:
        line["label"] = ""
    with blanked.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(SHEET_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(blank_rows)
    key = json.loads(key_path.read_text(encoding="utf-8"))
    key["sheet_sha256"] = hashlib.sha256(blanked.read_bytes()).hexdigest()
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError, match="sheet hashes differ from the label key"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


@pytest.mark.parametrize("column", [c for c in SHEET_COLUMNS if c != "label"])
def test_an_edited_non_label_column_is_refused(
    project: tuple[Path, LabelRoundConfig], column: str
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)

    def rewrite(lines: list[dict[str, str]]) -> None:
        lines[1][column] = lines[1][column] + "x"

    _rewrite_sheet(filled, rewrite)
    with pytest.raises(LabelKitError):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


def test_key_with_unknown_or_missing_fields_is_refused(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    original = json.loads(key_path.read_text(encoding="utf-8"))
    missing = {k: v for k, v in original.items() if k != "parameters_sha256"}
    key_path.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(LabelKitError, match="incomplete or unknown"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)
    key_path.write_text(json.dumps({**original, "extra": 1}), encoding="utf-8")
    with pytest.raises(LabelKitError, match="incomplete or unknown"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)
    rows = [{k: v for k, v in item.items() if k != "candidate_sha256"} for item in original["rows"]]
    key_path.write_text(json.dumps({**original, "rows": rows}), encoding="utf-8")
    with pytest.raises(LabelKitError, match="rows are incomplete"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


@pytest.mark.parametrize("decision", ["maybe", "", None, ["pass"]], ids=repr)
def test_key_row_with_an_unknown_metric_decision_is_a_kit_error(
    project: tuple[Path, LabelRoundConfig], decision: Any
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    key = json.loads(key_path.read_text(encoding="utf-8"))
    key["rows"][0]["metric_decision"] = decision
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


@pytest.mark.parametrize(
    "excluded",
    [
        "garbage",
        ["garbage"],
        [{"row_id": "r1", "metric_state": "unverifiable"}],
        [{"row_id": "r1", "metric_state": "unverifiable", "reason_code": "x", "extra": "y"}],
        [{"row_id": "r1", "metric_state": "unverifiable", "reason_code": 3}],
    ],
    ids=repr,
)
def test_key_with_malformed_excluded_rows_is_refused(
    project: tuple[Path, LabelRoundConfig], excluded: Any
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    key = json.loads(key_path.read_text(encoding="utf-8"))
    key["excluded_rows"] = excluded
    key_path.write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(LabelKitError, match="excluded rows are malformed"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


def test_a_row_with_an_extra_cell_is_refused(project: tuple[Path, LabelRoundConfig]) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    lines = filled.read_text(encoding="utf-8").splitlines()
    lines[2] += ",extra"
    filled.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LabelKitError, match="wrong number of columns"):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=filled, key_path=key_path)


def test_a_spreadsheet_resave_with_crlf_and_quotes_still_builds(
    project: tuple[Path, LabelRoundConfig],
) -> None:
    root, config = project
    filled, key_path = _filled_round(root, config)
    header, rows = _read_sheet(filled)
    with filled.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=header, lineterminator="\r\n", quoting=csv.QUOTE_ALL
        )
        writer.writeheader()
        writer.writerows(rows)
    manifest = build_manifest_from_sheet(
        root, config, ROUTE, filled_sheet=filled, key_path=key_path
    )
    assert len(manifest.rows) == ROWS


def test_sheet_paths_are_root_relative_posix_even_for_absolute_index_paths(
    tmp_path: Path,
) -> None:
    records = _build_evidence(tmp_path)
    for item in records:
        for name in ("source_path", "candidate_path", "support_mask_path"):
            item[name] = str((tmp_path / item[name]).resolve())
    _rewrite_index(tmp_path, records)
    config = _write_config(tmp_path, _config_data())
    files = write_sheet(tmp_path, config, ROUTE)
    text = files.sheet_path.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "\\" not in text and ":" not in text.replace("sha256", "")
    _, rows = _read_sheet(files.sheet_path)
    assert all(line["source_path"].startswith("runs/evidence/") for line in rows)
    manifest = build_manifest_from_sheet(
        tmp_path,
        config,
        ROUTE,
        filled_sheet=_fill(files.sheet_path, files.key_path),
        key_path=files.key_path,
    )
    assert len(manifest.rows) == ROWS


@pytest.fixture(scope="module")
def shared_round(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, LabelRoundConfig, Path, Path]:
    root = tmp_path_factory.mktemp("label-property")
    _build_evidence(root)
    config = _write_config(root, _config_data())
    filled, key = _filled_round(root, config)
    return root, config, filled, key


@settings(
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    row=st.integers(0, ROWS - 1),
    column=st.sampled_from([c for c in SHEET_COLUMNS if c != "label"]),
    suffix=st.text(alphabet="abcxyz0123 ", min_size=1, max_size=4),
)
def test_property_no_non_label_edit_ever_builds_a_manifest(
    shared_round: tuple[Path, LabelRoundConfig, Path, Path], row: int, column: str, suffix: str
) -> None:
    # Binding invariant: only the label column may differ between the written and filled sheet.
    root, config, filled, key = shared_round
    mutated = filled.with_name("mutated.csv")
    header, rows = _read_sheet(filled)
    rows[row][column] = rows[row][column] + suffix
    with mutated.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(LabelKitError):
        build_manifest_from_sheet(root, config, ROUTE, filled_sheet=mutated, key_path=key)


@settings(deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    labels=st.lists(st.sampled_from(["good", "bad", " Good ", "BAD"]), min_size=ROWS, max_size=ROWS)
)
def test_property_any_valid_label_vector_builds_with_every_hash_bound(
    shared_round: tuple[Path, LabelRoundConfig, Path, Path], labels: list[str]
) -> None:
    root, config, filled, key = shared_round
    relabelled = filled.with_name("relabelled.csv")
    header, rows = _read_sheet(filled)
    for line, label in zip(rows, labels, strict=True):
        line["label"] = label
    with relabelled.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    manifest = build_manifest_from_sheet(root, config, ROUTE, filled_sheet=relabelled, key_path=key)
    assert len(manifest.rows) == ROWS
    assert {row.metric_state for row in manifest.rows} == {"diagnostic_uncalibrated"}
