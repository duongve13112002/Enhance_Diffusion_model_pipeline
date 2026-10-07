"""Displacement diagnosis and the labelling package (R3-P attempt 3, decision 159b).

Evidence class: ``unit``. Every image is a tiny synthetic texture; no stored WP8 file is
read. The diagnosis is offline tooling: these tests pin its sign convention, sub-pixel
accuracy, robust fit and the pinned Qwen-Image-2.1 canvas arithmetic, and that the
labelling package binds every image by digest and keeps attempt-2 held-out items out of
a future test split.
"""

from __future__ import annotations

import base64
import csv
import dataclasses
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.bounded_drift_calibration import (
    CalibrationError,
    StoredCandidate,
    discover_candidates,
)
from image_correction.bounded_drift_realdata import (
    CSV_COLUMNS,
    GLOBAL_LABEL_QUESTION,
    LOCAL_LABEL_QUESTION,
    MISSING_EDIT_REQUEST,
    DisplacementSettings,
    GroupSpec,
    TileShift,
    build_label_items,
    contact_sheet_html,
    diagnose_pair,
    fit_displacement,
    fourier_shift,
    labels_csv,
    luma,
    phase_correlation,
    qwen21_condition_geometry,
    seen_identities,
)
from image_correction.masking import encode_binary_mask
from tests.bounded_drift_fixtures import box_mask

ROOT = Path(__file__).resolve().parents[2]
FloatArray = npt.NDArray[np.float64]
UInt8Array = npt.NDArray[np.uint8]

SETTINGS = DisplacementSettings(
    tile_px=64, stride_px=32, min_peak=0.1, exclude_margin_px=4, far_px=8, pixel_tolerance=16
)


def _texture(height: int, width: int, *, seed: int) -> FloatArray:
    """Band-limited noise in 16..240, so a Fourier shift stays meaningful."""

    rng = np.random.default_rng(seed)
    spectrum = np.fft.fft2(rng.normal(size=(height, width)))
    fy = np.fft.fftfreq(height)[:, None]
    fx = np.fft.fftfreq(width)[None, :]
    smooth = np.fft.ifft2(spectrum * np.exp(-((fx**2 + fy**2) / 0.02))).real
    smooth = (smooth - smooth.min()) / (smooth.max() - smooth.min())
    result: FloatArray = 16.0 + 224.0 * smooth
    return result


def _rgb(gray: FloatArray) -> UInt8Array:
    value = np.clip(np.rint(gray), 0, 255).astype(np.uint8)
    result: UInt8Array = np.stack([value, value, value], axis=-1)
    return result


def test_phase_correlation_recovers_integer_and_subpixel_shifts() -> None:
    reference = _texture(96, 128, seed=3)
    # moved(x) = reference(x - d): a positive dx moves content to the right.
    rolled = phase_correlation(reference, np.roll(reference, (-2, 3), axis=(0, 1)))
    assert (rolled.dx, rolled.dy) == pytest.approx((3.0, -2.0), abs=0.051)
    assert rolled.peak > 0.5
    shifted = phase_correlation(reference, fourier_shift(reference, 1.35, -0.6))
    assert (shifted.dx, shifted.dy) == pytest.approx((1.35, -0.6), abs=0.08)
    same = phase_correlation(reference, reference)
    assert (same.dx, same.dy) == pytest.approx((0.0, 0.0), abs=0.051)


def test_phase_correlation_refuses_bad_input_and_flat_tiles_have_no_peak() -> None:
    flat = np.full((32, 32), 7.0)
    assert phase_correlation(flat, flat).peak == 0.0
    with pytest.raises(ValueError, match="one shape"):
        phase_correlation(flat, flat[:16])
    with pytest.raises(ValueError, match="8 px"):
        phase_correlation(flat[:4, :4], flat[:4, :4])


@given(dx=st.integers(min_value=-8, max_value=8), dy=st.integers(min_value=-8, max_value=8))
def test_integer_shifts_are_recovered_to_one_refinement_step(dx: int, dy: int) -> None:
    # The Hann window biases large shifts on small tiles (a 5 px shift on a 64 px tile
    # reads 4.9); on a 128 px tile every shift up to 8 px is within one 0.05 px step.
    reference = _texture(128, 128, seed=11)
    result = phase_correlation(reference, np.roll(reference, (dy, dx), axis=(0, 1)))
    assert (result.dx, result.dy) == pytest.approx((float(dx), float(dy)), abs=0.051)


def test_sub_pixel_shifts_with_new_edge_content_stay_within_three_hundredths() -> None:
    # Realistic case: the moved tile is cropped from a shifted larger image, so content
    # enters at the edge instead of wrapping (attempt-3 research probe: worst 0.025 px).
    big = _texture(256, 256, seed=4)
    reference = big[64:192, 64:192]
    for shift in (-2.5, -1.85, 0.4, 2.7):
        moved = fourier_shift(big, shift, -shift / 2)[64:192, 64:192]
        result = phase_correlation(reference, moved)
        assert (result.dx, result.dy) == pytest.approx((shift, -shift / 2), abs=0.03)


def _tiles(tx: float, ty: float, sx: float, sy: float) -> list[TileShift]:
    tiles = []
    for y in (64.0, 192.0, 320.0):
        for x in (64.0, 192.0, 320.0, 448.0):
            tiles.append(
                TileShift(x=x, y=y, dx=tx + sx * (x - 256), dy=ty + sy * (y - 192), peak=0.5)
            )
    return tiles


def test_fit_recovers_translation_and_scale_and_drops_outliers() -> None:
    tiles = _tiles(-2.0, 0.5, -0.002, 0.001)
    tiles[0] = TileShift(x=64.0, y=64.0, dx=9.0, dy=-7.0, peak=0.9)
    fit = fit_displacement(tiles, 512, 384)
    assert fit is not None
    assert fit.translation_x == pytest.approx(-2.0, abs=1e-6)
    assert fit.translation_y == pytest.approx(0.5, abs=1e-6)
    assert fit.scale_x == pytest.approx(0.998, abs=1e-6)
    assert fit.scale_y == pytest.approx(1.001, abs=1e-6)
    assert fit.edge_displacement_px == pytest.approx(0.512, abs=1e-6)
    assert (fit.tiles_used, fit.tiles_fitted) == (11, 12)
    assert fit.residual_rms_px == pytest.approx(0.0, abs=1e-6)


def test_fit_needs_four_tiles_and_reports_no_scale_without_spread() -> None:
    assert fit_displacement(_tiles(1.0, 1.0, 0.0, 0.0)[:3], 512, 384) is None
    column = [TileShift(x=100.0, y=float(y), dx=1.0, dy=2.0, peak=0.4) for y in range(4)]
    fit = fit_displacement(column, 512, 384)
    assert fit is not None and fit.scale_x is None and fit.scale_y is not None
    assert fit.translation_x == pytest.approx(1.0)


def test_diagnose_pair_measures_the_shift_away_from_the_edit() -> None:
    gray = _texture(192, 256, seed=5)
    source = _rgb(gray)
    support = box_mask(256, 192, (96, 64, 160, 128))
    moved = fourier_shift(gray, -1.5, 0.75)
    edited = np.where(support, 255.0 - moved, moved)
    report = diagnose_pair(source, _rgb(edited), support=support, settings=SETTINGS)
    fit = report["fit"]
    assert fit is not None
    assert fit["translation_x"] == pytest.approx(-1.5, abs=0.1)
    assert fit["translation_y"] == pytest.approx(0.75, abs=0.1)
    far = report["far_field"]
    assert far["mean_after"] < far["mean_before"]
    assert report["tiles_measured"] < 35  # tiles over the dilated support are skipped
    unshifted = diagnose_pair(source, source, support=None, settings=SETTINGS)
    assert unshifted["fit"]["translation_x"] == pytest.approx(0.0, abs=0.06)
    assert unshifted["far_field"]["over_before"] == 0.0
    with pytest.raises(ValueError, match="differ in size"):
        diagnose_pair(source, source[:64], support=None, settings=SETTINGS)


def test_luma_matches_pillow() -> None:
    rgb = np.random.default_rng(2).integers(0, 256, size=(8, 9, 3), dtype=np.uint8)
    expected = np.asarray(Image.fromarray(rgb).convert("L"), dtype=np.float64)
    assert np.array_equal(luma(rgb), expected)
    with pytest.raises(ValueError):
        luma(rgb[..., :2])


def test_qwen21_condition_geometry_follows_the_pinned_arithmetic() -> None:
    portrait = qwen21_condition_geometry(1024, 1536, 1024)
    assert (portrait.condition_width, portrait.condition_height) == (832, 1248)
    assert not portrait.canvases_match
    assert portrait.half_token_dx == pytest.approx(-24 / 13)
    square = qwen21_condition_geometry(2048, 2048, 1024)
    assert (square.condition_width, square.half_token_dx, square.half_token_dy) == (
        1024,
        -8.0,
        -8.0,
    )
    # A condition resolution whose canvas equals the target predicts no displacement.
    matched = qwen21_condition_geometry(1536, 1024, 1248)
    assert matched.canvases_match and (matched.half_token_dx, matched.half_token_dy) == (0.0, 0.0)
    with pytest.raises(ValueError):
        qwen21_condition_geometry(0, 1024, 1024)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tile_px", 16),
        ("stride_px", 0),
        ("min_peak", 0.0),
        ("min_peak", float("nan")),
        ("exclude_margin_px", -1),
        ("far_px", -1),
        ("pixel_tolerance", 256),
    ],
)
def test_displacement_settings_are_validated(field: str, value: float) -> None:
    values = {
        "tile_px": 64,
        "stride_px": 32,
        "min_peak": 0.1,
        "exclude_margin_px": 4,
        "far_px": 8,
        "pixel_tolerance": 16,
        field: value,
    }
    with pytest.raises(ValueError, match=field):
        DisplacementSettings(**values)  # type: ignore[arg-type]


@given(st.text(max_size=40))
def test_group_specs_parse_only_name_route_role(value: str) -> None:
    pattern = re.compile(r"^([A-Za-z0-9_]+)=([^:]+):(native_raw|composite_final|global_raw)$")
    match = pattern.fullmatch(value)
    try:
        spec = GroupSpec.parse(value)
    except ValueError:
        assert match is None or not match.group(1).replace("_", "")
        return
    assert match is not None
    assert f"{spec.name}={spec.route}:{spec.role}" == value


def _png(rgb: UInt8Array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="PNG")
    return buffer.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


GLOBAL_CHECKS = [
    {
        "check_id": "outside_support_changes",
        "status": "not_applicable",
        "reason": "outside-support leakage is not applicable to an approved global edit",
    }
]


def _row(
    run: Path, row: str, source: bytes, raw: bytes, support: bytes | None, final: bytes | None
) -> None:
    directory = run / "candidates" / row
    directory.mkdir(parents=True)
    (directory / f"raw_candidate-{_sha(raw)[:16]}.png").write_bytes(raw)
    composite = None
    if support is not None and final is not None:
        (directory / f"support_mask-{_sha(support)[:16]}.png").write_bytes(support)
        (directory / f"composite_candidate-{_sha(final)[:16]}.png").write_bytes(final)
        composite = {
            "provenance": {
                "support_mask_sha256": _sha(support),
                "final_sha256": _sha(final),
                "raw_candidate_sha256": _sha(raw),
            }
        }
    report = {
        "candidate": {"sha256": _sha(raw)},
        "preservation_strategy": "deterministic_composite",
        "composite": composite,
        "technical_report": {
            "source_sha256": _sha(source),
            "checks": [] if composite else GLOBAL_CHECKS,
        },
    }
    (directory / "final_report-0000000000000000.json").write_text(
        json.dumps(report), encoding="utf-8"
    )


def _project(root: Path) -> dict[str, bytes]:
    """Two runs; ``run-b`` repeats ``run-a``'s route-a C01 bytes (a deterministic rerun)."""

    gray = _texture(128, 192, seed=9)
    source = _png(_rgb(gray))
    mask = box_mask(192, 128, (64, 32, 128, 96))
    support = encode_binary_mask(Image.fromarray(mask.astype(np.uint8) * 255))
    raw = _png(_rgb(np.where(mask, 255.0 - gray, fourier_shift(gray, 1.0, 0.0))))
    final = _png(np.where(mask[..., None], _rgb(255.0 - gray), _rgb(gray)).astype(np.uint8))
    other = _png(_rgb(np.where(mask, 128.0, gray)))
    relit = _png(_rgb(np.clip(gray * 1.2, 0, 255)))
    for name in ("run-a", "run-b"):
        run = root / "runs" / name
        store = run / "store" / "artifacts" / "job"
        store.mkdir(parents=True)
        (store / f"source_image-{_sha(source)}.blob").write_bytes(source)
        _row(run, "main--C01--N--route-a--off--initial--0px", source, raw, support, final)
    run_a = root / "runs" / "run-a"
    _row(run_a, "main--C02--N--route-b--off--initial--0px", source, other, support, final)
    _row(run_a, "main--C06--N--route-a--off--initial--0px", source, relit, None, None)
    return {"source": source, "raw": raw, "final": final, "support": support}


def _candidates(root: Path) -> list[StoredCandidate]:
    found: list[StoredCandidate] = []
    for name in ("run-a", "run-b"):
        found.extend(discover_candidates(root / "runs" / name)[0])
    return found


GROUPS = [
    GroupSpec.parse("a_native=route-a:native_raw"),
    GroupSpec.parse("a_final=route-a:composite_final"),
    GroupSpec.parse("any_global=*:global_raw"),
    GroupSpec.parse("b_native=route-b:native_raw"),
]


def test_label_items_dedupe_reruns_flag_seen_items_and_bind_digests(tmp_path: Path) -> None:
    data = _project(tmp_path)
    candidates = _candidates(tmp_path)
    seen = seen_identities(
        candidates, ["run-a/main--C01--N--route-a--off--initial--0px/native_raw"]
    )
    items, omitted = build_label_items(candidates, GROUPS, seen, root=tmp_path, max_per_group=5)
    by_id = {item.item_id: item for item in items}
    assert sorted(by_id) == ["a_final-01", "a_native-01", "any_global-01", "b_native-01"]
    native = by_id["a_native-01"]
    # The run-b rerun has the same bytes: one item, recorded in also_in, flagged as seen.
    assert native.also_in == ("run-b/main--C01--N--route-a--off--initial--0px",)
    assert native.held_out_3_seen and native.split == "calibration"
    assert native.output_sha256 == _sha(data["raw"]) and native.mask_sha256 == _sha(data["support"])
    assert native.output_path.startswith("runs/run-a/candidates/")
    final = by_id["a_final-01"]
    assert final.output_sha256 == _sha(data["final"]) and not final.held_out_3_seen
    assert final.split == "unassigned"
    assert by_id["any_global-01"].mask_path == "" and by_id["any_global-01"].role == "global_raw"
    assert omitted == {"a_native": 0, "a_final": 0, "any_global": 0, "b_native": 0}
    every_native = [GroupSpec.parse("all_native=*:native_raw")]
    capped, capped_out = build_label_items(
        candidates, every_native, seen, root=tmp_path, max_per_group=1
    )
    assert [item.case for item in capped] == ["C01"] and capped_out == {"all_native": 1}
    rows = list(csv.DictReader(io.StringIO(labels_csv(items))))
    assert tuple(rows[0]) == CSV_COLUMNS and {row["label"] for row in rows} == {""}


def test_label_items_refuse_unknown_held_out_keys_and_bad_arguments(tmp_path: Path) -> None:
    _project(tmp_path)
    candidates = _candidates(tmp_path)
    with pytest.raises(CalibrationError, match="not found"):
        seen_identities(candidates, ["run-z/main--C01--N--route-a--off--initial--0px/native_raw"])
    with pytest.raises(ValueError, match="unique"):
        build_label_items(candidates, [GROUPS[0], GROUPS[0]], set(), root=tmp_path, max_per_group=5)
    with pytest.raises(ValueError, match="positive"):
        build_label_items(candidates, GROUPS, set(), root=tmp_path, max_per_group=0)


@pytest.mark.parametrize(
    "pattern",
    [
        "store/artifacts/job/source_image-*.blob",
        "candidates/*C01*/raw_candidate-*.png",
        "candidates/*C01*/support_mask-*.png",
        "candidates/*C01*/composite_candidate-*.png",
    ],
)
def test_label_items_refuse_any_tampered_referenced_file(tmp_path: Path, pattern: str) -> None:
    # Sibling sweep of the digest binding: the composite item references all four files
    # (output, source, raw, mask), and a change to any one of them is refused.
    _project(tmp_path)
    candidates = _candidates(tmp_path)
    target = next((tmp_path / "runs" / "run-a").glob(pattern))
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(CalibrationError, match="digest mismatch"):
        build_label_items(candidates, GROUPS[1:2], set(), root=tmp_path, max_per_group=5)


def test_contact_sheet_links_images_relatively_and_escapes_its_data(tmp_path: Path) -> None:
    _project(tmp_path)
    candidates = _candidates(tmp_path)
    items, _ = build_label_items(candidates, GROUPS, set(), root=tmp_path, max_per_group=5)
    sheet_dir = tmp_path / ".tmp" / "labels"
    hostile = dataclasses.replace(items[0], case="</script><b>x</b>")
    page = contact_sheet_html(
        [hostile, *items[1:]],
        root=tmp_path,
        sheet_dir=sheet_dir,
        package_id="a" * 64,
        max_image_pixels=100_000,
    )
    data = json.loads(page.split("const items = ", 1)[1].split(";\nconst columns", 1)[0])
    for record in data:
        assert (sheet_dir / record["output_link"]).resolve().is_file()
        assert record["output_link"].startswith("../../runs/")
    # The "</" escape keeps item text from closing the script element (review 3 F4).
    assert page.count("</script>") == 1 and data[0]["case"] == "</script><b>x</b>"


@pytest.mark.parametrize(
    "text", ["<!--<script>", "<!--<SCRIPT>", "<!-- a --><ScRiPt x>", "a & b > c"]
)
def test_contact_sheet_script_data_has_no_raw_markup(tmp_path: Path, text: str) -> None:
    # Label page review F1: "<!--<script>" switched the HTML tokenizer into the double-escaped
    # script state, so the closing tag was swallowed and the whole page failed to load.
    _project(tmp_path)
    candidates = _candidates(tmp_path)
    items, _ = build_label_items(candidates, GROUPS, set(), root=tmp_path, max_per_group=5)
    hostile = dataclasses.replace(items[0], case=text, edit_request=text)
    page = contact_sheet_html(
        [hostile, *items[1:]],
        root=tmp_path,
        sheet_dir=tmp_path / ".tmp" / "labels",
        package_id="a" * 64,
        max_image_pixels=100_000,
    )
    script = page.split("<script>\n", 1)[1].split("</script>", 1)[0]
    assert "<" not in script.split("const items = ", 1)[1].split(";\nconst columns", 1)[0]
    assert page.count("</script>") == 1
    data = json.loads(page.split("const items = ", 1)[1].split(";\nconst columns", 1)[0])
    assert data[0]["case"] == text and data[0]["edit_request"] == text


def test_saved_labels_are_bound_to_the_package_and_the_output_bytes(tmp_path: Path) -> None:
    # Review 3 F1: item ids repeat across packages, so labels saved by one page must
    # never prefill another package or attach to different output bytes.
    _project(tmp_path)
    items, _ = build_label_items(
        _candidates(tmp_path), GROUPS, set(), root=tmp_path, max_per_group=5
    )
    sheet_dir = tmp_path / ".tmp" / "labels"
    first = contact_sheet_html(
        items, root=tmp_path, sheet_dir=sheet_dir, package_id="a" * 64, max_image_pixels=100_000
    )
    second = contact_sheet_html(
        items, root=tmp_path, sheet_dir=sheet_dir, package_id="b" * 64, max_image_pixels=100_000
    )
    assert 'const PACKAGE = "' + "a" * 64 + '";' in first
    assert 'const KEY = "preservation-labels-v3:" + PACKAGE;' in first
    assert first.replace("a" * 64, "b" * 64) == second
    assert "preservation-labels-v1" not in first
    # A saved label is dropped unless it was given for the item's exact output digest,
    # each new label records that digest, and the export carries the package id.
    assert "if (!owns(st, item)) delete saved[item.item_id];" in first
    assert "state.output_sha256 = item.output_sha256;" in first
    assert 'const exported = columns.concat(["package_id"]);' in first
    assert "own ? st.label" in first and "package_id: PACKAGE" in first
    for bad in ("", "A" * 64, "a" * 63, "g" * 64, "a" * 64 + "\n"):
        with pytest.raises(CalibrationError, match="package id"):
            contact_sheet_html(
                items, root=tmp_path, sheet_dir=sheet_dir, package_id=bad, max_image_pixels=100_000
            )


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "bounded_drift_realdata_script", ROOT / "scripts" / "bounded_drift_realdata.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _request(root: Path, *, job: str = "job", source_digest: str | None = None) -> Path:
    """Synthetic recorded request, bound to the same row/job/source as WP8."""
    run = root / "runs" / "run-a"
    report_path = next((run / "candidates").glob("*C01*/final_report-*.json"))
    report = json.loads(report_path.read_bytes())
    report["job_id"] = job
    report_path.write_text(json.dumps(report), encoding="utf-8")
    source = source_digest or report["technical_report"]["source_sha256"]
    payload = {
        "job_id": job,
        "support_request": {
            "evidence": {"source_sha256": source},
            "reviewed_plan": {
                "provenance": {"source_sha256": source},
                "plan": {
                    "edits": [
                        {
                            "change_instruction": 'Add "a sun".\nKeep the rest. '
                            "</script> __PACKAGE__"
                        },
                        {"change_instruction": "Use gold."},
                    ]
                },
            },
        },
    }
    data = json.dumps(payload).encode()
    directory = run / "store" / "artifacts" / job
    directory.mkdir(exist_ok=True)
    path = directory / f"reviewed_authorization-{_sha(data)}.blob"
    path.write_bytes(data)
    return path


def _page(root: Path) -> str:
    items, _ = build_label_items(_candidates(root), GROUPS, set(), root=root, max_per_group=5)
    return contact_sheet_html(
        items,
        root=root,
        sheet_dir=root / ".tmp" / "labels",
        package_id=_sha(labels_csv(items).encode()),
        max_image_pixels=100_000,
    )


def _page_records(page: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = json.loads(
        page.split("const items = ", 1)[1].split(";\nconst columns", 1)[0]
    )
    return records


def _data_pixels(data: str) -> UInt8Array:
    with Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))) as image:
        return np.asarray(image).copy()


def test_label_request_question_scope_and_outline_data_are_bound(tmp_path: Path) -> None:
    data = _project(tmp_path)
    request = _request(tmp_path)
    page = _page(tmp_path)
    records = {record["item_id"]: record for record in _page_records(page)}
    local = records["a_native-01"]
    assert local["edit_request"] == 'Add "a sun".\nKeep the rest. </script> __PACKAGE__\nUse gold.'
    assert local["edit_request_evidence_path"] == request.relative_to(tmp_path).as_posix()
    assert local["edit_request_evidence_sha256"] == _sha(request.read_bytes())
    assert local["global_edit"] == "no" and local["label_question"] == LOCAL_LABEL_QUESTION
    assert records["a_final-01"]["edit_request"] == local["edit_request"]
    assert page.count("</script>") == 1
    outline = _data_pixels(local["mask_outline_data"])
    expected = np.zeros((128, 192), dtype=bool)
    expected[32, 64:128] = expected[95, 64:128] = True
    expected[32:96, 64] = expected[32:96, 127] = True
    assert np.array_equal(outline[..., 3] > 0, expected)
    assert np.all(outline[expected] == (255, 0, 255, 255))
    with (
        Image.open(io.BytesIO(data["source"])) as source,
        Image.open(io.BytesIO(data["raw"])) as raw,
    ):
        difference = np.abs(np.asarray(raw).astype(np.int16) - np.asarray(source).astype(np.int16))
    assert np.array_equal(_data_pixels(local["absolute_difference_data"]), difference)
    global_item = records["any_global-01"]
    assert global_item["edit_request"] == MISSING_EDIT_REQUEST
    assert global_item["global_edit"] == "yes"
    assert global_item["label_question"] == GLOBAL_LABEL_QUESTION
    assert global_item["mask_outline_data"] == ""
    # A composite changes only inside the support; no source pixels are pasted for display.
    final_difference = _data_pixels(records["a_final-01"]["absolute_difference_data"])
    assert not final_difference[:32].any()


def test_mask_outline_retains_holes_and_frame_edges(tmp_path: Path) -> None:
    data = _project(tmp_path)
    mask = np.ones((128, 192), dtype=np.uint8) * 255
    mask[40:60, 50:70] = 0
    buffer = io.BytesIO()
    Image.fromarray(mask).save(buffer, format="PNG")
    path = tmp_path / "runs" / "mask.png"
    path.write_bytes(buffer.getvalue())
    items, _ = build_label_items(
        _candidates(tmp_path), GROUPS, set(), root=tmp_path, max_per_group=5
    )
    item = dataclasses.replace(
        items[0], mask_path="runs/mask.png", mask_sha256=_sha(path.read_bytes())
    )
    page = contact_sheet_html(
        [item],
        root=tmp_path,
        sheet_dir=tmp_path / ".tmp",
        package_id=_sha(data["source"]),
        max_image_pixels=100_000,
    )
    outline = _data_pixels(_page_records(page)[0]["mask_outline_data"])[..., 3] > 0
    assert outline[0].all() and outline[-1].all() and outline[:, 0].all() and outline[:, -1].all()
    assert outline[39, 50:70].all() and outline[60, 50:70].all()
    assert not outline[40:60, 50:70].any() and not outline[20:30, 20:30].any()


@pytest.mark.parametrize("failure", ["digest", "source", "job", "multiple"])
def test_recorded_edit_request_refuses_unbound_evidence(tmp_path: Path, failure: str) -> None:
    _project(tmp_path)
    path = _request(tmp_path, source_digest="f" * 64 if failure == "source" else None)
    if failure == "digest":
        path.write_bytes(path.read_bytes() + b" ")
    elif failure == "job":
        payload = json.loads(path.read_bytes())
        payload["job_id"] = "different-job"
        path.unlink()
        data = json.dumps(payload).encode()
        path = path.with_name(f"reviewed_authorization-{_sha(data)}.blob")
        path.write_bytes(data)
    elif failure == "multiple":
        path.with_name("reviewed_authorization-other.blob").write_bytes(path.read_bytes())
    with pytest.raises(CalibrationError):
        _page(tmp_path)


def test_contact_sheet_refuses_duplicate_ids_and_bad_pixel_budget(tmp_path: Path) -> None:
    _project(tmp_path)
    items, _ = build_label_items(
        _candidates(tmp_path), GROUPS, set(), root=tmp_path, max_per_group=5
    )
    for chosen, pixels, reason in (
        ([items[0], items[0]], 100_000, "unique"),
        (items, 0, "positive"),
    ):
        with pytest.raises(CalibrationError, match=reason):
            contact_sheet_html(
                chosen,
                root=tmp_path,
                sheet_dir=tmp_path / ".tmp",
                package_id="a" * 64,
                max_image_pixels=pixels,
            )


# Labelled DOM/storage double: execute the actual generated script, without a browser,
# network, file writes by JS, or evaluating hostile item text as markup.
_DOM_PROBE = r"""
const vm = require("node:vm");
let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", chunk => input += chunk);
process.stdin.on("end", () => {
  const {script, seed, select, tamper} = JSON.parse(input);
  class Element {
    constructor(tag) {
      this.tag = tag; this.children = []; this.dataset = {}; this.textContent = "";
      this.className = ""; this.value = "";
      this.classList = {add() {}, toggle() {}};
    }
    append(...children) { this.children.push(...children); }
    querySelectorAll(selector) {
      return this.children.filter(x => x.tag === "button" && x.dataset.v);
    }
    click() { if (this.onclick) this.onclick(); }
  }
  const dom = {items: new Element("main"), count: new Element("span"),
    export: new Element("button")};
  const storage = {...seed}, reads = [];
  let exported = "";
  const context = vm.createContext({
    document: {getElementById: id => dom[id], createElement: tag => new Element(tag)},
    localStorage: {
      getItem: key => {reads.push(key); return storage[key] || null;},
      setItem: (key, value) => storage[key] = value
    },
    Blob: class {constructor(parts) {exported = parts.join("");}},
    URL: {createObjectURL: () => "blob:test", revokeObjectURL() {}}
  });
  vm.runInContext(script, context);
  if (select) {
    for (const section of dom.items.children) {
      const choice = section.children.at(-1);
      choice.children.find(x => x.dataset.v === "good").click();
      const note = choice.children.at(-1);
      note.value = 'note, with "quotes"\rand\nnewlines'; note.oninput();
    }
  }
  if (tamper) vm.runInContext('saved[items[0].item_id].output_sha256 = "changed";', context);
  dom.export.click();
  const sections = dom.items.children.map(section => {
    const frames = section.children.find(x => x.className === "frames");
    const choice = section.children.at(-1);
    const output = frames.children[1].children[0].children[0];
    const before = output.src;
    choice.children[0].click(); const diff = output.src;
    choice.children[0].click();
    return {
      questions: section.children.filter(x => x.className === "question").map(x => x.textContent),
      request: section.children.find(x => x.className === "request").textContent,
      scope: section.children[3].textContent,
      answers: choice.children.filter(x => x.dataset.v).map(x => x.textContent),
      outlines: frames.children.map(f => f.children[0].children
        .filter(x => x.className === "outline").map(x => x.src)),
      toggle: before !== diff && diff.startsWith("data:image/png;base64,") && output.src === before
    };
  });
  process.stdout.write(JSON.stringify({exported, reads, count: dom.count.textContent, sections}));
});
"""


def _probe(
    page: str, seed: dict[str, str], *, select: bool = False, tamper: bool = False
) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node unavailable: generated JavaScript behavioural probe not_run")
    script = page.split("<script>\n", 1)[1].split("</script>", 1)[0]
    result = subprocess.run(
        [node, "-e", _DOM_PROBE],
        input=json.dumps({"script": script, "seed": seed, "select": select, "tamper": tamper}),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
        cwd=ROOT,
    )
    payload: dict[str, Any] = json.loads(result.stdout)
    return payload


def test_page_behaviour_question_answers_outlines_toggle_and_export(tmp_path: Path) -> None:
    _project(tmp_path)
    _request(tmp_path)
    page = _page(tmp_path)
    result = _probe(page, {}, select=True)
    rows = list(csv.DictReader(io.StringIO(result["exported"])))
    assert len(rows) == 4 and all(row["label"] == "good" for row in rows)
    assert all(row["note"] == 'note, with "quotes"\rand\nnewlines' for row in rows)
    assert {row["label_question"] for row in rows} == {LOCAL_LABEL_QUESTION, GLOBAL_LABEL_QUESTION}
    assert {row["package_id"] for row in rows} == {result["reads"][0].split(":")[1]}
    for section, row in zip(result["sections"], rows, strict=True):
        assert len(section["questions"]) == 1 and section["toggle"]
        if row["global_edit"] == "yes":
            assert section["scope"] == "global edit: the whole image may change"
            assert section["questions"] == [
                "Were the scene identity and layout kept compared with the source?"
            ]
            assert section["answers"] == ["kept", "changed", "unsure"]
            assert section["outlines"] == [[], []]
        else:
            assert section["questions"] == [
                "Outside the outlined region, did anything change noticeably "
                "compared with the source?"
            ]
            assert section["answers"] == ["no visible change", "changed", "unsure"]
            assert len(section["outlines"][0]) == 1
            assert section["outlines"][0] == section["outlines"][1]


def test_page_rejects_v2_labels_wrong_questions_digests_and_saved_shapes(tmp_path: Path) -> None:
    _project(tmp_path)
    page = _page(tmp_path)
    item = _page_records(page)[0]
    package = _sha(
        labels_csv(
            build_label_items(_candidates(tmp_path), GROUPS, set(), root=tmp_path, max_per_group=5)[
                0
            ]
        ).encode()
    )
    state = {
        "output_sha256": item["output_sha256"],
        "label_question": item["label_question"],
        "label": "good",
        "note": "previous",
    }
    key = "preservation-labels-v3:" + package
    valid = json.dumps({item["item_id"]: state})
    assert _probe(page, {key: valid})["count"] == "1 / 4 labelled"
    seeds = [
        {"preservation-labels-v2:" + package: valid},
        {"preservation-labels-v3:" + "b" * 64: valid},
        {key: json.dumps({item["item_id"]: {**state, "output_sha256": "wrong"}})},
        {key: json.dumps({item["item_id"]: {**state, "label_question": "quality-v2"}})},
        {
            key: json.dumps(
                {item["item_id"]: {k: v for k, v in state.items() if k != "label_question"}}
            )
        },
        *[{key: value} for value in ("null", "[]", '"text"', "false", "broken")],
        {key: json.dumps({item["item_id"]: "wrong type"})},
        {key: json.dumps({item["item_id"]: {**state, "label": "excellent quality"}})},
    ]
    for seed in seeds:
        result = _probe(page, seed)
        assert result["reads"] == [key]
        assert result["count"] == "0 / 4 labelled"
        assert all(not row["label"] for row in csv.DictReader(io.StringIO(result["exported"])))
    tampered = _probe(page, {key: valid}, tamper=True)
    row = next(csv.DictReader(io.StringIO(tampered["exported"])))
    assert row["label"] == row["note"] == ""


def _main() -> Callable[..., int]:
    main: Callable[..., int] = _script().main
    return main


def _held_out(root: Path) -> None:
    (root / ".tmp").mkdir(exist_ok=True)
    report = {"results": [{"key": "run-a/main--C01--N--route-a--off--initial--0px/native_raw"}]}
    (root / ".tmp" / "held-out.json").write_text(json.dumps(report), encoding="utf-8")


def test_cli_displacement_reports_rows_and_reaches_every_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    main = _main()
    common = ["displacement", "--project-root", str(tmp_path), "--run", "runs/run-a"]
    small = ["--tile-px", "64", "--stride-px", "32", "--exclude-margin-px", "0", "--far-px", "4"]
    resolution = ["--route-condition-resolution", "route-a=1024"]
    assert (
        main([*common, "--run", "runs/run-b", *small, *resolution, "--output", ".tmp/d.json"]) == 0
    )
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    payload = json.loads((tmp_path / ".tmp" / "d.json").read_text(encoding="utf-8"))
    # run-b repeats run-a's C01 bytes: measured once.
    assert summary["rows"] == 3 and len(payload["rows"]) == 3
    assert payload["settings"]["tile_px"] == 64 and payload["settings"]["far_px"] == 4
    by_key = {row["key"].split("--")[1]: row for row in payload["rows"]}
    assert by_key["C01"]["qwen21_prediction"]["condition_canvas"] == [1248, 832]
    assert by_key["C01"]["qwen21_prediction"]["target_canvas"] == [192, 128]
    assert by_key["C02"]["qwen21_prediction"] is None
    assert by_key["C01"]["fit"]["translation_x"] == pytest.approx(1.0, abs=0.15)
    # A peak floor of 1.0 keeps no tile, so no fit; a pixel tolerance changes the counts.
    strict = ["--min-peak", "1.0", "--pixel-tolerance", "0"]
    assert main([*common, *small, *strict, "--output", ".tmp/strict.json"]) == 0
    strict_rows = json.loads((tmp_path / ".tmp" / "strict.json").read_text(encoding="utf-8"))[
        "rows"
    ]
    assert all(row["fit"] is None for row in strict_rows)
    # A pixel budget below the 192 x 128 test images refuses the run and writes nothing.
    tiny = ["--max-image-pixels", "1000", "--output", ".tmp/tiny.json"]
    assert main([*common, *small, *tiny]) == 1
    assert not (tmp_path / ".tmp" / "tiny.json").exists()
    source = next((tmp_path / "runs" / "run-a" / "store" / "artifacts" / "job").glob("*.blob"))
    pair = [
        "--pair",
        "q",
        source.relative_to(tmp_path).as_posix(),
        source.relative_to(tmp_path).as_posix(),
        "896",
    ]
    assert (
        main(
            [
                "displacement",
                "--project-root",
                str(tmp_path),
                *small,
                *pair,
                "--output",
                ".tmp/p.json",
            ]
        )
        == 0
    )
    pair_row = json.loads((tmp_path / ".tmp" / "p.json").read_text(encoding="utf-8"))["rows"][0]
    assert pair_row["key"] == "q" and pair_row["qwen21_prediction"]["condition_resolution"] == 896
    capsys.readouterr()


def test_cli_label_package_writes_three_bound_files_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = _project(tmp_path)
    _held_out(tmp_path)
    main = _main()
    command = [
        "label-package",
        "--project-root",
        str(tmp_path),
        "--run",
        "runs/run-a",
        "--run",
        "runs/run-b",
        "--held-out-report",
        ".tmp/held-out.json",
        "--group",
        "a_native=route-a:native_raw",
        "--group",
        "any_global=*:global_raw",
        "--output-dir",
        ".tmp/labels",
    ]
    assert main(command) == 0
    summary = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert summary["items"] == 2 and summary["per_group"]["a_native"]["held_out_3_seen"] == 1
    directory = tmp_path / ".tmp" / "labels"
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    sheet = (directory / "labels.csv").read_bytes()
    assert manifest["labels_csv_sha256"] == _sha(sheet) and b"\r" not in sheet
    assert manifest["held_out_report_sha256"] == _sha(
        (tmp_path / ".tmp" / "held-out.json").read_bytes()
    )
    assert manifest["items"][0]["output_sha256"] == _sha(data["raw"])
    assert manifest["schema_version"] == "bounded-drift-label-package-v3"
    assert manifest["package_id"] == _sha(sheet)
    assert manifest["items"][0]["label_question"] == LOCAL_LABEL_QUESTION
    assert manifest["items"][1]["global_edit"] is True
    assert manifest["items"][1]["label_question"] == GLOBAL_LABEL_QUESTION
    page = (directory / "index.html").read_text(encoding="utf-8")
    assert 'const PACKAGE = "' + _sha(sheet) + '";' in page
    # Create-only: a second run refuses; a cap of one leaves nothing out here.
    assert main(command) == 2
    capped = [*command[:-1], ".tmp/labels-2", "--max-per-group", "1"]
    assert main(capped) == 0
    tiny = [*command[:-1], ".tmp/tiny-labels", "--max-image-pixels", "1000"]
    assert main(tiny) == 1
    assert not (tmp_path / ".tmp" / "tiny-labels").exists()
    override = [*command[:-1], ".tmp/override-labels", "--max-image-pixels", "24576"]
    assert main(override) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "change",
    [
        ["--output-dir", "outputs/labels"],
        ["--group", "bad group"],
        ["--group", "x=route-a:other_role"],
        ["--group", "a_native=route-a:native_raw"],
        ["--max-per-group", "0"],
        ["--max-image-pixels", "0"],
    ],
)
def test_cli_label_package_refuses_bad_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], change: list[str]
) -> None:
    _project(tmp_path)
    _held_out(tmp_path)
    base = {
        "--project-root": str(tmp_path),
        "--run": "runs/run-a",
        "--held-out-report": ".tmp/held-out.json",
        "--output-dir": ".tmp/labels",
        "--max-per-group": "20",
        "--max-image-pixels": "16777216",
    }
    groups = ["--group", "a_native=route-a:native_raw"]
    if change[0] in base:
        base[change[0]] = change[1]
    else:
        groups += change
    argv = ["label-package", *[part for pair in base.items() for part in pair], *groups]
    assert _main()(argv) == 2
    capsys.readouterr()


def test_cli_refuses_unknown_held_out_keys_other_checkouts_and_bad_resolutions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    (tmp_path / ".tmp").mkdir()
    (tmp_path / ".tmp" / "held-out.json").write_text(
        json.dumps({"results": [{"key": "run-z/x/native_raw"}]}), encoding="utf-8"
    )
    script = _script()
    main: Callable[..., int] = script.main
    labels = [
        "label-package",
        "--project-root",
        str(tmp_path),
        "--run",
        "runs/run-a",
        "--held-out-report",
        ".tmp/held-out.json",
        "--group",
        "a=route-a:native_raw",
        "--output-dir",
        ".tmp/labels",
    ]
    assert main(labels) == 1
    assert "not found" in capsys.readouterr().out
    displacement = ["displacement", "--project-root", str(tmp_path), "--run", "runs/run-a"]
    assert (
        main(
            [*displacement, "--route-condition-resolution", "route-a=0", "--output", ".tmp/x.json"]
        )
        == 2
    )
    assert (
        main([*displacement, "--route-condition-resolution", "noequals", "--output", ".tmp/x.json"])
        == 2
    )
    assert main([*displacement, "--tile-px", "8", "--output", ".tmp/x.json"]) == 2
    assert main(["displacement", "--project-root", str(tmp_path), "--output", ".tmp/x.json"]) == 2
    assert main([*displacement, "--output", "runs/x.json"]) == 2
    assert main([*displacement, "--output", ".tmp/y.json"], checkout=tmp_path) == 2
    assert "imported from" in capsys.readouterr().out
