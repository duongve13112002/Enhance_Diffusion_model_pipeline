"""N3 catalogue attacks on test-owned tiny images; scoring doubles are labelled."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

import image_correction.bounded_drift_scoring as scoring
from image_correction.bounded_drift_calibration import (
    THRESHOLD_FIELDS,
    CalibrationError,
    SampleResult,
    Scope,
    load_inputs,
    permissive_settings,
)
from image_correction.bounded_drift_realdata import (
    CSV_COLUMNS,
    GLOBAL_LABEL_QUESTION,
    GroupSpec,
    LabelItem,
    label_manifest,
    labels_csv,
)

ROOT = Path(__file__).resolve().parents[2]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(rows: list[dict[str, str]], *, ending: str = "\n") -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=(*CSV_COLUMNS, "package_id"), lineterminator=ending)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


@dataclass
class Package:
    root: Path
    directory: Path
    returned: Path
    rows: list[dict[str, str]]
    manifest: dict[str, Any]

    def save(self) -> None:
        self.returned.write_bytes(encode(self.rows))

    def rebind(self) -> None:
        """Create a NEW test package identity to exercise canonical validation too."""
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(
            {key: "" if key in ("label", "note") else row[key] for key in CSV_COLUMNS}
            for row in self.rows
        )
        data = stream.getvalue().encode()
        self.manifest["package_id"] = self.manifest["labels_csv_sha256"] = sha(data)
        for row in self.rows:
            row["package_id"] = sha(data)
        self.directory.joinpath("labels.csv").write_bytes(data)
        self.directory.joinpath("manifest.json").write_text(json.dumps(self.manifest))
        self.save()

    def ingest(self) -> scoring.IngestedLabels:
        return scoring.ingest_labels(
            project_root=self.root,
            package_dir=self.directory,
            returned_csv=self.returned,
            expected_package_id=self.manifest["package_id"],
            returned_sha256=sha(self.returned.read_bytes()),
        )

    def score(self, **overrides: Any) -> dict[str, Any]:
        options = {
            "project_root": self.root,
            "package_dir": self.directory,
            "returned_csv": self.returned,
            "expected_package_id": self.manifest["package_id"],
            "returned_sha256": sha(self.returned.read_bytes()),
            "synthetic_report": self.root / "synthetic.json",
            "output": self.root / ".tmp/calibration/custom.json",
            "max_image_pixels": 32768,
            "max_candidate_bytes": 1048576,
        }
        options.update(overrides)
        return scoring.score_labels(**options)


@pytest.fixture
def package(tmp_path: Path) -> Package:
    directory = tmp_path / "package"
    directory.mkdir()
    rgb = np.random.default_rng(7).integers(32, 224, (128, 128, 3), dtype=np.uint8)
    mask = np.zeros((128, 128), dtype=np.uint8)
    mask[48:80, 48:80] = 255
    candidate = rgb.copy()
    candidate[48:80, 48:80] = 127
    raw = candidate.copy()
    raw[8:16, 8:16] = 240
    assets = {"source": rgb, "raw": raw, "output": candidate, "mask": mask}
    digests = {}
    for name, pixels in assets.items():
        buffer = io.BytesIO()
        Image.fromarray(pixels).save(buffer, format="PNG")
        tmp_path.joinpath(name + ".png").write_bytes(buffer.getvalue())
        digests[name] = sha(buffer.getvalue())
    tmp_path.joinpath("request.blob").write_bytes(b"test-only authorization")
    items = []
    groups = []
    for group, (route, role, count) in scoring.GROUPS.items():
        groups.append(GroupSpec.parse(f"{group}={route}:{role}"))
        for number in range(1, count + 1):
            items.append(
                LabelItem(
                    item_id=f"{group}-{number:02d}",
                    group=group,
                    case=f"C{number:02d}",
                    route=route if route != "*" else "sdxl-images-edit",
                    role=role,
                    run="test",
                    row=f"row--C{number:02d}",
                    output_path="output.png" if role == "composite_final" else "raw.png",
                    output_sha256=digests["output"]
                    if role == "composite_final"
                    else digests["raw"],
                    source_path="source.png",
                    source_sha256=digests["source"],
                    mask_path="" if role == "global_raw" else "mask.png",
                    mask_sha256="" if role == "global_raw" else digests["mask"],
                    raw_path="raw.png",
                    raw_sha256=digests["raw"],
                    held_out_3_seen=True,
                    also_in=(),
                    edit_request="Test preservation, only.",
                    edit_request_evidence_path="request.blob",
                    edit_request_evidence_sha256=sha(b"test-only authorization"),
                )
            )
    sheet = labels_csv(items).encode()
    directory.joinpath("labels.csv").write_bytes(sheet)
    manifest = label_manifest(
        items,
        groups,
        {},
        runs=["test"],
        held_out_report="test.json",
        held_out_report_sha256="0" * 64,
        csv_sha256=sha(sheet),
    )
    directory.joinpath("manifest.json").write_text(json.dumps(manifest))
    rows = [dict(item.csv_row(), label="good", package_id=sha(sheet)) for item in items]
    result = Package(tmp_path, directory, directory / "returned.csv", rows, manifest)
    result.save()
    return result


def test_atk_id_01_package_id_mismatch(package: Package) -> None:
    package.rows[0]["package_id"] = "0" * 64
    package.save()
    with pytest.raises(CalibrationError, match="package_id"):
        package.ingest()


@pytest.mark.parametrize("column", CSV_COLUMNS[:20])
def test_atk_id_02_non_label_metadata(package: Package, column: str) -> None:
    package.rows[0][column] += "tampered"
    package.save()
    with pytest.raises(CalibrationError):
        package.ingest()


@pytest.mark.parametrize("index", [0, 24])
def test_atk_id_03_question_scope(package: Package, index: int) -> None:
    package.rows[index]["label_question"] = (
        GLOBAL_LABEL_QUESTION if index == 0 else "outside-support-noticeable-change-v3"
    )
    package.manifest["items"][index]["label_question"] = package.rows[index]["label_question"]
    package.rebind()
    with pytest.raises(CalibrationError, match="question scope"):
        package.ingest()


@pytest.mark.parametrize("question", ["overall-quality-v2", "preservation-labels-v2", "new-v4"])
def test_atk_id_04_old_question(package: Package, question: str) -> None:
    package.rows[0]["label_question"] = question
    package.save()
    with pytest.raises(CalibrationError):
        package.ingest()


def test_atk_id_05_image_tampering(package: Package) -> None:
    package.root.joinpath("output.png").write_bytes(b"changed")
    with pytest.raises(CalibrationError, match="digest mismatch"):
        package.ingest()


def test_atk_id_06_authorization_tampering(package: Package) -> None:
    package.root.joinpath("request.blob").write_bytes(b"changed")
    with pytest.raises(CalibrationError, match="digest mismatch"):
        package.ingest()


def test_atk_id_07_v2_csv(package: Package) -> None:
    package.returned.write_bytes(package.directory.joinpath("labels.csv").read_bytes())
    with pytest.raises(CalibrationError, match="column mismatch"):
        package.ingest()


def test_atk_id_08_duplicate_rows(package: Package) -> None:
    package.rows.append(dict(package.rows[0], label="bad"))
    package.save()
    with pytest.raises(CalibrationError, match="duplicate item_id"):
        package.ingest()


def test_atk_id_09_row_reordering(package: Package) -> None:
    package.rows[0], package.rows[1] = package.rows[1], package.rows[0]
    package.save()
    with pytest.raises(CalibrationError, match="row order"):
        package.ingest()


def test_atk_id_10_shared_raw_identity(package: Package) -> None:
    labels = package.ingest()
    composite, native = labels.rows[0], labels.rows[27]
    assert composite["raw_sha256"] == native["raw_sha256"]
    assert composite["item_id"] != native["item_id"]
    assert composite["output_path"] != native["output_path"]
    inputs = load_inputs(ROOT / "docs/note/N057-bounded-drift-calibration-inputs.json")
    loose = permissive_settings(inputs.geometry, inputs.seam_geometry)
    results = scoring._real(labels.root, [composite, native], loose, 32768, 1048576)
    assert results[0].metrics["leak_ratio"] == 0
    assert results[1].metrics["leak_ratio"] > 0


def test_atk_csv_01_bom(package: Package) -> None:
    package.returned.write_bytes(b"\xef\xbb\xbf" + package.returned.read_bytes())
    assert len(package.ingest().rows) == 36


def test_atk_csv_02_crlf(package: Package) -> None:
    package.returned.write_bytes(encode(package.rows, ending="\r\n"))
    assert len(package.ingest().package_id) == 64


def test_atk_csv_03_unquoted_commas(package: Package) -> None:
    package.rows[0]["note"] = "MARKER"
    package.save()
    package.returned.write_bytes(
        package.returned.read_bytes().replace(b"MARKER", b"unquoted,comma")
    )
    with pytest.raises(CalibrationError, match="width"):
        package.ingest()


def test_atk_csv_04_embedded_newlines(package: Package) -> None:
    note = 'first, "quoted"\r\nsecond\nthird'
    package.rows[0]["note"] = note
    package.save()
    assert package.ingest().rows[0]["note"] == note


@pytest.mark.parametrize("column,token", [("global_edit", "FALSE"), ("held_out_3_seen", "TRUE")])
def test_atk_csv_05_spreadsheet_booleans(package: Package, column: str, token: str) -> None:
    package.rows[0][column] = token
    package.rebind()
    with pytest.raises(CalibrationError, match="spreadsheet"):
        package.ingest()


def test_atk_csv_06_scientific_hash(package: Package) -> None:
    package.rows[0]["output_sha256"] = "0.00E+00"
    package.manifest["items"][0]["output_sha256"] = "0.00E+00"
    package.rebind()
    with pytest.raises(CalibrationError, match="64-hex"):
        package.ingest()


def test_atk_csv_07_formula_inert(package: Package) -> None:
    package.rows[0]["note"] = "=cmd|' /C calc'!A0"
    package.save()
    assert package.ingest().rows[0]["note"] == package.rows[0]["note"]
    package.rows[0]["label"] = "=good"
    package.save()
    with pytest.raises(CalibrationError, match="invalid label"):
        package.ingest()


@pytest.mark.parametrize("label", ["Good", "GOOD", "good ", " bad\t", "\tunsure\r"])
def test_atk_csv_08_label_taint(package: Package, label: str) -> None:
    package.rows[0]["label"] = label
    package.save()
    with pytest.raises(CalibrationError, match="invalid label"):
        package.ingest()


@pytest.mark.parametrize("path", ["../../outside", "..\\..\\outside", "/outside", "C:/outside"])
def test_atk_plat_01_path_traversal(package: Package, path: str) -> None:
    package.rows[0]["source_path"] = path
    package.rebind()
    with pytest.raises(CalibrationError, match="path"):
        package.ingest()


def test_atk_plat_02_symlink(package: Package) -> None:
    target = package.root.parent / (package.root.name + "-outside.png")
    target.write_bytes(b"test-only outside file")
    link = package.root / "linked.png"
    try:
        link.symlink_to(target)
    except OSError:
        target.unlink()
        pytest.skip("Windows symlink privilege unavailable")
    package.rows[0]["source_path"] = "linked.png"
    package.rebind()
    with pytest.raises(CalibrationError, match="links"):
        package.ingest()
    link.unlink()
    target.unlink()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows junction adapter")
def test_atk_plat_02_windows_junction(package: Package) -> None:
    target = package.root.parent / (package.root.name + "-outside")
    target.mkdir()
    link = package.root / "junction"
    try:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
            timeout=20,
        )
        with pytest.raises(CalibrationError, match="links"):
            scoring._guard(package.root, link / "never-open.png")
    finally:
        if link.exists():
            os.rmdir(link)
        target.rmdir()


def test_reparse_gate_before_read(package: Package, monkeypatch: pytest.MonkeyPatch) -> None:
    original = Path.lstat

    class Reparse:
        st_mode = stat.S_IFDIR
        st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT

    def lstat(path: Path) -> Any:
        return Reparse() if path == package.root else original(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(CalibrationError, match="links"):
        package.ingest()


def test_atk_plat_03_posix_paths(package: Package) -> None:
    assert package.ingest().rows[0]["source_path"] == "source.png"
    package.rows[0]["source_path"] = "folder\\source.png"
    package.rebind()
    with pytest.raises(CalibrationError, match="POSIX"):
        package.ingest()


def test_atk_plat_04_missing_file(package: Package) -> None:
    package.root.joinpath("mask.png").unlink()
    with pytest.raises(CalibrationError, match="unreadable"):
        package.ingest()


def test_atk_plat_05_global_null_mask(package: Package) -> None:
    assert package.ingest().rows[24]["mask_path"] == ""
    package.rows[24]["mask_path"] = "mask.png"
    package.rebind()
    with pytest.raises(CalibrationError, match="global mask"):
        package.ingest()


def good_metrics() -> dict[str, float | None]:
    return {
        **{spec.metric: 1.0 if spec.direction == "min" else 0.0 for spec in THRESHOLD_FIELDS},
        "shift_px": 0.0,
    }


def sample(scope: Scope, expected: str = "good", *, real: bool = False) -> SampleResult:
    metrics = good_metrics()
    if expected == "bad":
        metric = {
            "local": "leak_ratio",
            "global": "edge_dice",
            "protected": "protected_leak_ratio",
            "seam": "seam_excess_mean",
        }[scope]
        metrics[metric] = 0.0 if metric == "edge_dice" else 100.0
    return SampleResult(
        scope,
        expected,
        "real_preservation_v3" if real else "labelled_double",
        "test",
        True,
        metrics,
        (),
        (),
        "passed",
    )


@pytest.fixture
def scoring_double(monkeypatch: pytest.MonkeyPatch) -> list[SampleResult]:
    """Labelled scalar doubles; production run uses real verifier and pinned evidence."""
    inputs = load_inputs(ROOT / "docs/note/N057-bounded-drift-calibration-inputs.json")
    frozen = permissive_settings(inputs.geometry, inputs.seam_geometry)
    synthetic = [sample(scope) for scope in ("local", "global", "protected", "seam")]
    synthetic += [
        sample(scope, "bad") for scope in ("local", "global", "protected", "seam") for _ in range(3)
    ]
    monkeypatch.setattr(scoring, "_synthetic", lambda root, path: (synthetic, frozen))

    def measure(
        root: Path, rows: list[dict[str, str]], settings: Any, max_pixels: int, max_bytes: int
    ) -> list[SampleResult]:
        return [
            replace(
                scoring._replay(sample("local", row["label"], real=True), settings),
                source_name=row["item_id"],
            )
            for row in rows
            if row["label"] != "unsure"
        ]

    monkeypatch.setattr(scoring, "_real", measure)
    return synthetic


def test_atk_score_01_held_out_split(package: Package) -> None:
    package.rows[0]["split"] = "test"
    package.manifest["items"][0]["split"] = "test"
    package.rebind()
    with pytest.raises(CalibrationError, match="calibration"):
        package.ingest()


def test_atk_score_02_global_isolation(
    package: Package,
    scoring_double: list[SampleResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[SampleResult]] = []
    original = scoring.derive_thresholds

    def derive(results: list[SampleResult], common: Any, seam: Any) -> Any:
        seen.append(results)
        return original(results, common, seam)

    monkeypatch.setattr(scoring, "derive_thresholds", derive)
    result = package.score()
    assert result["routes"]["global_relight"]["thresholds"] is None
    assert all(
        item.scope != "global"
        for call in seen
        for item in call
        if item.generator == "real_preservation_v3"
    )
    assert len(seen) == 2


def test_atk_score_03_unsure_exclusion(
    package: Package,
    scoring_double: list[SampleResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package.rows[0]["label"] = "unsure"
    package.save()
    result = package.score()
    route = result["routes"]["sdxl_composite"]
    assert route["counts"]["unsure"] == 1
    assert route["agreement"]["good_passed"] == 8
    assert len(route["items"]) == 8
    assert not any(item["source"] == package.rows[0]["item_id"] for item in route["items"])


def test_atk_score_04_sample_floor(package: Package, scoring_double: list[SampleResult]) -> None:
    for row in package.rows[:5]:
        row["label"] = "unsure"
    package.save()
    result = package.score()
    assert result["routes"]["sdxl_composite"]["status"] == "insufficient_sample"
    assert result["routes"]["flux_native"]["status"] == "separated"
    assert result["routes"]["qwen_native"]["thresholds"] is None


@pytest.mark.parametrize("label", ["bad", "good"])
def test_atk_score_05_one_sided(
    package: Package,
    scoring_double: list[SampleResult],
    label: str,
) -> None:
    scoring_double[:] = [item for item in scoring_double if item.expected == "good"]
    for row in package.rows:
        row["label"] = label
    package.save()
    route = package.score()["routes"]["flux_native"]
    assert route["status"] == "insufficient_sample"
    assert route["preservation_mode"] == "pixel_exact"


def test_atk_score_06_resubstitution_disagreement(
    package: Package,
    scoring_double: list[SampleResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package.rows[10]["label"] = "bad"
    package.save()
    monkeypatch.setattr(
        scoring,
        "_real",
        lambda root, rows, settings, pixels, size: [
            replace(sample("local", real=True), expected=row["label"])
            for row in rows
            if row["label"] != "unsure"
        ],
    )
    route = package.score()["routes"]["flux_native"]
    assert route["status"] == "resubstitution_failed"
    assert route["thresholds"] is None
    assert route["agreement"]["bad_passed"] == 1


def test_atk_fail_01_partial_csv(package: Package) -> None:
    package.rows.pop()
    package.save()
    with pytest.raises(CalibrationError, match="expected 36 rows, found 35"):
        package.ingest()


def test_atk_fail_02_blank_labels(package: Package) -> None:
    package.rows[0]["label"] = package.rows[1]["label"] = ""
    package.save()
    with pytest.raises(CalibrationError, match="sdxl_composite-01, sdxl_composite-02"):
        package.ingest()


def test_atk_fail_03_extra_columns(package: Package) -> None:
    package.returned.write_bytes(
        package.returned.read_bytes().replace(b"note,package_id\n", b"note,package_id,extra\n", 1)
    )
    with pytest.raises(CalibrationError, match="column mismatch"):
        package.ingest()


@pytest.mark.parametrize("data", [b"", (",".join((*CSV_COLUMNS, "package_id")) + "\n").encode()])
def test_atk_fail_04_empty_csv(package: Package, data: bytes) -> None:
    package.returned.write_bytes(data)
    with pytest.raises(CalibrationError):
        package.ingest()


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(column=st.sampled_from(CSV_COLUMNS[:20]), suffix=st.text(min_size=1, max_size=12))
def test_property_non_label_csv_tampering(package: Package, column: str, suffix: str) -> None:
    original = package.rows[0][column]
    package.rows[0][column] = original + suffix
    package.save()
    with pytest.raises(CalibrationError):
        package.ingest()
    package.rows[0][column] = original


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(order=st.permutations(range(36)).filter(lambda values: list(values) != list(range(36))))
def test_property_row_permutations(package: Package, order: list[int]) -> None:
    original = package.rows
    package.rows = [original[index] for index in order]
    package.save()
    with pytest.raises(CalibrationError):
        package.ingest()
    package.rows = original


@pytest.mark.parametrize("data", [b'bad"quote', b'"unterminated', b'"closed"tail', b"\xff", b"\0"])
def test_strict_csv_grammar(package: Package, data: bytes) -> None:
    package.returned.write_bytes(data)
    with pytest.raises(CalibrationError):
        package.ingest()


def test_external_digests_and_manifest_binding(package: Package) -> None:
    package.directory.joinpath("labels.csv").write_bytes(b"replaced")
    with pytest.raises(CalibrationError, match="digest mismatch"):
        package.ingest()


def test_returned_digest_mismatch(package: Package) -> None:
    with pytest.raises(CalibrationError, match="digest mismatch"):
        scoring.ingest_labels(
            project_root=package.root,
            package_dir=package.directory,
            returned_csv=package.returned,
            expected_package_id=package.manifest["package_id"],
            returned_sha256="0" * 64,
        )


@pytest.mark.parametrize(
    "field",
    ["package_id", "labels_csv_sha256", "label_questions", "label_values", "schema_version"],
)
def test_manifest_binding_fields(package: Package, field: str) -> None:
    expected = package.manifest["package_id"]
    package.manifest[field] = "changed"
    package.directory.joinpath("manifest.json").write_text(json.dumps(package.manifest))
    with pytest.raises(CalibrationError, match="manifest binding"):
        scoring.ingest_labels(
            project_root=package.root,
            package_dir=package.directory,
            returned_csv=package.returned,
            expected_package_id=expected,
            returned_sha256=sha(package.returned.read_bytes()),
        )


def test_strict_unquoted_note_quote(package: Package) -> None:
    package.rows[0]["note"] = "MARKER"
    package.save()
    package.returned.write_bytes(package.returned.read_bytes().replace(b"MARKER", b'bad"quote'))
    with pytest.raises(CalibrationError, match="unquoted"):
        package.ingest()


@pytest.mark.parametrize(
    "option,value",
    [("max_image_pixels", 0), ("max_candidate_bytes", -1), ("max_image_pixels", True)],
)
def test_resource_validation_with_scoring_double(
    package: Package,
    scoring_double: list[SampleResult],
    option: str,
    value: Any,
) -> None:
    with pytest.raises(CalibrationError, match="positive int"):
        package.score(**{option: value})


def test_real_resource_bounds_are_effective(package: Package) -> None:
    inputs = load_inputs(ROOT / "docs/note/N057-bounded-drift-calibration-inputs.json")
    loose = permissive_settings(inputs.geometry, inputs.seam_geometry)
    with pytest.raises(CalibrationError, match="resources"):
        scoring._real(package.root, package.rows[:1], loose, 1, 1048576)
    result = scoring._real(package.root, package.rows[:1], loose, 32768, 1)
    assert result[0].verdict == "failed"


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    note=st.text(
        st.characters(blacklist_characters="\x00", blacklist_categories=("Cs",)), max_size=80
    )
)
def test_property_note_roundtrip(package: Package, note: str) -> None:
    package.rows[0]["note"] = note
    package.save()
    assert package.ingest().rows[0]["note"] == note


def test_pinned_synthetic_refused(package: Package) -> None:
    package.root.joinpath("synthetic.json").write_bytes(b"{}")
    with pytest.raises(CalibrationError, match="digest mismatch"):
        package.score()
    assert not package.root.joinpath(".tmp/calibration/custom.json").exists()


def test_bad_requires_own_scope_violation() -> None:
    result = replace(
        sample("local", "bad", real=True), violations=("protected_leak_ratio",), verdict="failed"
    )
    assert scoring._agreement([result])["bad_passed"] == 1


def test_scalar_replay_nonfinite_and_unavailable() -> None:
    inputs = load_inputs(ROOT / "docs/note/N057-bounded-drift-calibration-inputs.json")
    loose = permissive_settings(inputs.geometry, inputs.seam_geometry)
    result = replace(sample("local"), metrics={"leak_ratio": float("nan")})
    assert scoring._replay(result, loose).verdict == "failed"
    result = replace(sample("local"), unavailable=("alignment_empty",))
    assert scoring._replay(result, loose).verdict == "unverifiable"


def test_output_configuration_create_only(
    package: Package,
    scoring_double: list[SampleResult],
) -> None:
    report = package.score(
        max_image_pixels=65536,
        max_candidate_bytes=2097152,
        output=package.root / ".tmp/calibration/override.json",
    )
    assert report["resources"] == {"max_image_pixels": 65536, "max_candidate_bytes": 2097152}
    path = package.root / ".tmp/calibration/override.json"
    before = path.read_bytes()
    with pytest.raises(CalibrationError, match="create-only"):
        package.score(output=path)
    assert path.read_bytes() == before
    assert report["adopted"] is False
    assert report["routes"]["sdxl_native"]["status"] == "not_requested"


@pytest.mark.parametrize(
    "option,value",
    [
        ("output", Path("outside.json")),
        ("max_image_pixels", 0),
        ("max_candidate_bytes", -1),
        ("max_image_pixels", True),
        ("package_dir", Path("../outside")),
        ("returned_csv", Path("../outside.csv")),
        ("synthetic_report", Path("../outside.json")),
    ],
)
def test_configuration_failures(package: Package, option: str, value: Any) -> None:
    with pytest.raises(CalibrationError):
        package.score(**{option: value})


def test_library_real_verifier_cpu(package: Package) -> None:
    inputs = load_inputs(ROOT / "docs/note/N057-bounded-drift-calibration-inputs.json")
    settings = permissive_settings(inputs.geometry, inputs.seam_geometry)
    result = scoring._real(package.root, package.rows[:1], settings, 32768, 1048576)
    assert result[0].source_name == package.rows[0]["item_id"]
    assert result[0].metrics["seam_excess_mean"] is not None
    assert result[0].verdict == "passed"


def test_cli_options_origin_and_dispatch(
    package: Package,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = importlib.util.spec_from_file_location(
        "n3_cli", ROOT / "scripts/bounded_drift_realdata.py"
    )
    assert spec is not None and spec.loader is not None
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    captured: dict[str, Any] = {}

    def score(**options: Any) -> dict[str, Any]:
        captured.update(options)
        return {"schema_version": scoring.SCORING_SCHEMA_VERSION, "routes": {}, "adopted": False}

    monkeypatch.setattr(cli, "score_labels", score)

    def forbid_resolve(value: str) -> Path:
        raise AssertionError("N3 must guard the lexical root before resolving links")

    monkeypatch.setattr(cli, "resolve_project_root", forbid_resolve)
    args = ["ingest-labels", "--project-root", str(package.root)]
    for option, value in {
        "package-dir": str(package.directory),
        "returned-csv": str(package.returned),
        "expected-package-id": package.manifest["package_id"],
        "returned-sha256": "a" * 64,
        "synthetic-report": "synthetic.json",
        "output": ".tmp/calibration/cli.json",
        "max-image-pixels": "65536",
        "max-candidate-bytes": "2097152",
    }.items():
        args.extend(["--" + option, value])
    assert cli.main(args, checkout=ROOT) == 0
    assert captured["max_image_pixels"] == 65536
    assert captured["max_candidate_bytes"] == 2097152
    assert captured["returned_sha256"] == "a" * 64
    assert cli.main(args, checkout=package.root) == 2


def test_secret_path_refused_before_io(package: Package) -> None:
    package.rows[0]["source_path"] = ".secrets/never-open"
    package.rebind()
    with pytest.raises(CalibrationError, match="secret"):
        package.ingest()
