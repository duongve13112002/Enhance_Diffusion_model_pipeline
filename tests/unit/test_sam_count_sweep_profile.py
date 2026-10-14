"""The SAM count sweep profile (R-256; decision 330/331): complete, validated, contained.

Fail-closed invariants: a missing or unknown field is refused (never defaulted), a path leaves
the project only by being refused, and every configurable value reads back from the profile.
CPU only, no model.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_automatic_config import ROOT

from image_correction.paths import ProjectPaths
from image_correction.sam_count_sweep_profile import (
    DUMP_DIRECTORIES,
    SweepProfileError,
    load_sweep_profile,
    resolve_inside,
)

EXAMPLE = "configs/evaluation/r3-sam-count-sweep.example.yaml"


def example() -> dict[str, Any]:
    document = yaml.safe_load((ROOT / EXAMPLE).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def load(root: Path, document: dict[str, Any], name: str = "profile.yaml") -> Any:
    target = root / "configs" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    return load_sweep_profile(ProjectPaths(root), f"configs/{name}")


def set_path(document: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    changed = copy.deepcopy(document)
    target = changed
    keys = path.split(".")
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    return changed


def drop_path(document: dict[str, Any], path: str) -> dict[str, Any]:
    changed = copy.deepcopy(document)
    target = changed
    keys = path.split(".")
    for key in keys[:-1]:
        target = target[key]
    del target[keys[-1]]
    return changed


def test_the_example_profile_loads_and_binds_bf16_only(project_tmp: Path) -> None:
    loaded = load(project_tmp, example())
    profile = loaded.profile
    assert len(loaded.sha256) == 64
    # Decision 331: the live dump is bf16 on one GPU; dtype stays a profile value.
    assert profile.dump.dtype == "bfloat16" and profile.dump.device == "cuda"
    assert profile.dump.gpu_ids == (0,)
    assert profile.dump.floor_threshold <= min(profile.sweep.thresholds)
    assert profile.sweep.baseline.policy == "route" and profile.sweep.baseline.threshold == 0.5
    assert profile.dump.output.startswith("runs/") and profile.sweep.dump == profile.dump.output


def test_every_value_is_read_from_the_profile_not_from_source(project_tmp: Path) -> None:
    document = example()
    for path, value in (
        ("dump.dtype", "float16"),
        ("dump.gpu_ids", [1, 3]),
        ("dump.floor_threshold", 0.2),
        ("dump.max_candidates", 100),
        ("dump.max_queries_per_forward", 2),
        ("dump.queue_depth", 7),
        ("dump.queue_poll_seconds", 0.5),
        ("dump.max_attempts", 3),
        ("dump.run_deadline_seconds", 12.5),
        ("dump.variants.oracle_nouns", {"apples": "apples"}),
        ("sweep.allow_partial_dump", True),
        ("sweep.max_dump_bytes", 12345),
        ("sweep.thresholds", [0.25, 0.75]),
        ("sweep.stability_bands", [[0.25, 0.75]]),
        ("sweep.markdown_top_configs", 3),
        ("sweep.max_false_attestations", 4),
        ("sweep.output_name", "other-stem"),
    ):
        document = set_path(document, path, value)
    # The baseline must stay a grid cell; the thresholds changed, so move it too.
    document = set_path(document, "sweep.baseline", {"policy": "route", "threshold": 0.25})
    profile = load(project_tmp, document).profile
    assert profile.dump.dtype == "float16" and profile.dump.gpu_ids == (1, 3)
    assert profile.dump.floor_threshold == 0.2 and profile.dump.max_candidates == 100
    assert profile.dump.queue_depth == 7 and profile.dump.run_deadline_seconds == 12.5
    assert profile.dump.queue_poll_seconds == 0.5
    assert profile.dump.variants.oracle_nouns == {"apples": "apples"}
    assert profile.sweep.thresholds == (0.25, 0.75) and profile.sweep.stability_bands == (
        (0.25, 0.75),
    )
    assert profile.sweep.max_false_attestations == 4 and profile.sweep.output_name == "other-stem"


def test_the_digest_binds_every_value(project_tmp: Path) -> None:
    base = load(project_tmp, example()).sha256
    changed = load(project_tmp, set_path(example(), "dump.dtype", "float16"), "b.yaml").sha256
    assert base != changed
    assert load(project_tmp, example(), "c.yaml").sha256 == base


@pytest.mark.parametrize(
    "path",
    [
        "schema",
        "inputs",
        "inputs.source_report",
        "dump.output",
        "dump.dtype",
        "dump.device",
        "dump.gpu_ids",
        "dump.floor_threshold",
        "dump.max_candidates",
        "dump.max_queries_per_forward",
        "dump.queue_depth",
        "dump.queue_poll_seconds",
        "dump.max_attempts",
        "dump.run_deadline_seconds",
        "dump.variants",
        "dump.variants.irregular_plurals",
        "dump.variants.oracle_nouns",
        "sweep.dump",
        "sweep.allow_partial_dump",
        "sweep.max_dump_bytes",
        "sweep.thresholds",
        "sweep.stability_bands",
        "sweep.dedupe",
        "sweep.phrase_policies",
        "sweep.baseline",
        "sweep.loeo_group_pattern",
        "sweep.selection",
        "sweep.max_false_attestations",
        "sweep.markdown_top_configs",
    ],
)
def test_a_missing_field_is_refused_never_defaulted(project_tmp: Path, path: str) -> None:
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, drop_path(example(), path))


@pytest.mark.parametrize("value", [0.0, -1.0, "0.25", None, float("inf")])
def test_the_queue_poll_interval_is_a_positive_finite_float(project_tmp: Path, value: Any) -> None:
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, set_path(example(), "dump.queue_poll_seconds", value))


def test_selectable_is_required_per_policy_and_one_policy_must_be_selectable(
    project_tmp: Path,
) -> None:
    document = example()
    policies = document["sweep"]["phrase_policies"]
    by_name = {item["name"]: item["selectable"] for item in policies}
    assert by_name["oracle"] is False and by_name["route"] is True  # hand labels never compete
    missing = copy.deepcopy(document)
    del missing["sweep"]["phrase_policies"][0]["selectable"]
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, missing)
    nothing = copy.deepcopy(document)
    for item in nothing["sweep"]["phrase_policies"]:
        item["selectable"] = False
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, nothing, "none.yaml")
    flipped = copy.deepcopy(document)
    flipped["sweep"]["phrase_policies"][-1]["selectable"] = True
    loaded = load(project_tmp, flipped, "flip.yaml").profile
    assert all(item.selectable for item in loaded.sweep.phrase_policies)


def test_an_unknown_field_and_a_wrong_scalar_type_are_refused(project_tmp: Path) -> None:
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, set_path(example(), "dump.surprise", 1))
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, set_path(example(), "dump.queue_depth", "4"), "d.yaml")
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, set_path(example(), "dump.floor_threshold", 1), "e.yaml")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("dump.output", "../outside.jsonl"),
        ("dump.output", "/etc/dump.jsonl"),
        ("dump.output", "C:/dump.jsonl"),
        ("dump.output", "runs/dump.txt"),
        ("sweep.dump", "runs/../../x.jsonl"),
        ("sweep.output_directory", "../out"),
        ("inputs.count_set", "..\\set.json"),
        ("sweep.output_name", "../escape"),
        ("sweep.output_name", "a/b"),
    ],
)
def test_a_path_that_could_leave_the_project_is_refused(
    project_tmp: Path, path: str, value: str
) -> None:
    with pytest.raises(SweepProfileError, match="invalid"):
        load(project_tmp, set_path(example(), path, value))


def test_the_profile_must_live_under_configs(project_tmp: Path) -> None:
    (project_tmp / "runs").mkdir()
    (project_tmp / "runs" / "profile.yaml").write_text("schema: x", encoding="utf-8")
    with pytest.raises(SweepProfileError, match="could not be loaded"):
        load_sweep_profile(ProjectPaths(project_tmp), "runs/profile.yaml")
    with pytest.raises(SweepProfileError, match="could not be loaded"):
        load_sweep_profile(ProjectPaths(project_tmp), "configs/absent.yaml")


def test_a_resolved_output_stays_inside_an_approved_project_directory(project_tmp: Path) -> None:
    paths = ProjectPaths(project_tmp)
    inside = resolve_inside(paths, "runs/count/sweep/dump.jsonl", DUMP_DIRECTORIES)
    assert inside == (project_tmp / "runs" / "count" / "sweep" / "dump.jsonl").resolve()
    for refused in ("models/dump.jsonl", "../dump.jsonl", "runs/../models/dump.jsonl"):
        with pytest.raises(SweepProfileError, match="is refused"):
            resolve_inside(paths, refused, DUMP_DIRECTORIES)
    outside = project_tmp.parent / "elsewhere.jsonl"
    with pytest.raises(SweepProfileError, match="is refused"):
        resolve_inside(paths, str(outside), DUMP_DIRECTORIES)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ([("dump.device", "cpu")], "invalid"),  # cpu needs float32 and no gpu_ids
        ([("dump.gpu_ids", [])], "invalid"),
        ([("dump.gpu_ids", [0, 0])], "invalid"),
        ([("dump.gpu_ids", [-1])], "invalid"),
        ([("dump.max_candidates", 129)], "invalid"),
        ([("dump.floor_threshold", 0.4)], "at or above"),  # a threshold below the floor
        ([("sweep.thresholds", [0.5, 0.4])], "ascending"),
        ([("sweep.stability_bands", [[0.5]])], "two or more"),
        ([("sweep.baseline", {"policy": "nope", "threshold": 0.5})], "configured phrase policy"),
        ([("sweep.baseline", {"policy": "route", "threshold": 0.55})], "thresholds"),
        ([("dump.variants.plural", False)], "does not ask"),  # the plural policy needs it
        ([("sweep.loeo_group_pattern", "^[a-z]+-[0-9]+$")], "named group"),
        ([("sweep.loeo_group_pattern", "(")], "regular expression"),
        ([("sweep.selection", [{"metric": "exact", "direction": "max"}] * 2)], "once"),
        ([("dump.variants.irregular_plurals", {"Person": "people"})], "lowercase"),
        ([("dump.variants.irregular_plurals", {"a": "xs", "b": "xs"})], "one-to-one"),
    ],
)
def test_inconsistent_values_are_refused_by_name(
    project_tmp: Path, changes: list[tuple[str, Any]], message: str
) -> None:
    document = example()
    for path, value in changes:
        document = set_path(document, path, value)
    with pytest.raises(SweepProfileError, match=message):
        load(project_tmp, document)


def test_a_cpu_profile_is_valid_with_float32_and_no_gpu_ids(project_tmp: Path) -> None:
    document = set_path(example(), "dump.device", "cpu")
    document = set_path(document, "dump.dtype", "float32")
    document = set_path(document, "dump.gpu_ids", [])
    profile = load(project_tmp, document).profile
    assert profile.dump.device == "cpu" and profile.dump.gpu_ids == ()


def test_duplicate_yaml_keys_are_refused(project_tmp: Path) -> None:
    text = (
        (ROOT / EXAMPLE)
        .read_text(encoding="utf-8")
        .replace("  queue_depth: 4\n", "  queue_depth: 4\n  queue_depth: 5\n")
    )
    target = project_tmp / "configs" / "dup.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    with pytest.raises(SweepProfileError, match="could not be loaded"):
        load_sweep_profile(ProjectPaths(project_tmp), "configs/dup.yaml")
