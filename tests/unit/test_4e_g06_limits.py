"""4E group G06 (R-261): source widths removed from the automatic-bundle and curator-import models.

Closed rows: ``AutoBundleDrop.reason_codes`` count, ``AutoThresholdSet.embedding_model`` and
``embedding_revision`` widths, and the ``staging_dir``, ``approval_file`` and ``table_file`` path
widths of the curator import profile. Each width now follows an owner that already states it: the
approved embedding artifact identity, the project containment check, or no bound at all.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction
from image_correction.knowledge_auto_bundles import (
    AutoBundleDrop,
    AutoKeywordResolution,
    AutoThresholdSet,
    _drop,
    threshold_set_digest,
)
from image_correction.knowledge_concept_labels import ConceptLabelError, load_label_inputs
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.knowledge_curator_import import ConceptLabelRule, CuratorImportProfile
from image_correction.paths import ProjectPathError, resolve_project_path
from tests.knowledge_curator_support import example_profile, import_profile_payload
from tests.unit.auto_reference_doubles import threshold_set

# Historical digests computed on d7ff4128. Removing the widths did not change these bytes.
BASE_THRESHOLD_DIGEST = "91961f3813ee99556bb9034ae1f9c6f12044e8209ef435979e55730d250abbc9"
CASEFOLD_V4_THRESHOLD_DIGEST = "384bc053f8dcf4c772670029b22025a5f75147c4c1e803736874781c8c887525"
BASE_DROP_DIGEST = "b8418f7ad290b1626aa1b39031934e2f1ee2fcf60440b82a8d7384200168fa28"
OLD_CODE_LIMIT = 64
OLD_PATH_LIMIT = 1_024
OLD_IDENTITY_LIMIT = 256
INVALID_TEXT: tuple[Any, ...] = ("", None, 0, -1, True, 1.5)


_ITEM = SimpleNamespace(record=SimpleNamespace(record_id="r1"), raw_cosine=0.5, fusion_score=0.25)


def test_import_origin_is_this_checkout_source() -> None:
    source = Path(__file__).resolve().parents[2] / "src"
    assert Path(image_correction.__file__).resolve().is_relative_to(source)


def _drop_digest(drop: AutoBundleDrop) -> str:
    return hashlib.sha256(canonical_json_bytes(drop.model_dump(mode="python"))).hexdigest()


def test_reason_codes_above_the_old_count_are_kept_and_round_trip() -> None:
    codes = tuple(f"code_{index}" for index in range(OLD_CODE_LIMIT + 6))
    drop = _drop(_ITEM, "dropped_gate_failed", codes)  # type: ignore[arg-type]
    assert drop.reason_codes == codes
    resolution = AutoKeywordResolution(
        requirement_id="req-1",
        query_text="q",
        stated_facets=(),
        status="no_match_above_threshold",
        entries=(),
        drops=(drop,),
        multiplicity_clamped=False,
        clamped_record_ids=(),
        above_threshold_count=0,
        evaluated_count=1,
    )
    again = AutoKeywordResolution.model_validate_json(resolution.model_dump_json())
    assert again.drops[0].reason_codes == codes
    assert "maxItems" not in AutoBundleDrop.model_json_schema()["properties"]["reason_codes"]


def test_old_drop_record_reads_with_an_unchanged_digest() -> None:
    drop = AutoBundleDrop(
        record_id="r1",
        reason="dropped_gate_failed",
        raw_cosine=0.5,
        fusion_score=0.25,
        reason_codes=("a", "b:c"),
    )
    assert _drop_digest(drop) == BASE_DROP_DIGEST
    # A record frozen at exactly the old limit still reads.
    edge = tuple(f"c{index}" for index in range(OLD_CODE_LIMIT))
    assert (
        AutoBundleDrop.model_validate({**drop.model_dump(), "reason_codes": edge}).reason_codes
        == edge
    )


def test_reason_codes_key_is_still_required() -> None:
    payload = AutoBundleDrop(
        record_id="r1",
        reason="dropped_gate_failed",
        raw_cosine=0.5,
        fusion_score=0.25,
        reason_codes=(),
    ).model_dump()
    del payload["reason_codes"]
    with pytest.raises(ValidationError):
        AutoBundleDrop.model_validate(payload)
    for bad in (None, 1.5, True, "text"):
        with pytest.raises(ValidationError):
            AutoBundleDrop.model_validate({**payload, "reason_codes": bad})


def _threshold_payload() -> dict[str, Any]:
    return threshold_set(2, 0.5).model_dump(mode="python")


def test_only_the_normalization_revision_changes_the_historical_threshold_digest() -> None:
    current = threshold_set(2, 0.5)
    assert threshold_set_digest(current) == CASEFOLD_V4_THRESHOLD_DIGEST
    historical = current.model_dump(mode="python")
    historical["query_normalization"] = "nfc-blank-space-drop-ignorable-casefold-final-sigma-v3"
    assert hashlib.sha256(canonical_json_bytes(historical)).hexdigest() == BASE_THRESHOLD_DIGEST
    with pytest.raises(ValidationError, match="query_normalization"):
        AutoThresholdSet.model_validate(historical)


def test_embedding_identity_widths_are_gone_from_the_schema() -> None:
    properties = AutoThresholdSet.model_json_schema()["properties"]
    for name in ("embedding_model", "embedding_revision"):
        assert "maxLength" not in properties[name]
        assert properties[name]["minLength"] == 1


@pytest.mark.parametrize("name", ["embedding_model", "embedding_revision"])
def test_identity_above_the_old_width_is_refused_by_the_approved_identity(name: str) -> None:
    payload = _threshold_payload()
    payload[name] = "x" * (OLD_IDENTITY_LIMIT + 1)
    with pytest.raises(ValidationError, match="identities disagree"):
        AutoThresholdSet.model_validate(payload)


@pytest.mark.parametrize("name", ["embedding_model", "embedding_revision"])
def test_identity_key_is_required_and_invalid_values_are_refused(name: str) -> None:
    payload = _threshold_payload()
    del payload[name]
    with pytest.raises(ValidationError):
        AutoThresholdSet.model_validate(payload)
    for bad in INVALID_TEXT:
        with pytest.raises(ValidationError):
            AutoThresholdSet.model_validate({**_threshold_payload(), name: bad})


def _profile_payload(project_root: Path) -> dict[str, Any]:
    return import_profile_payload(example_profile(project_root), mode="json")


def _with(payload: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {**payload, **changes}


def _label_rule(project_root: Path, **changes: Any) -> dict[str, Any]:
    rule = {
        "table_file": "evaluation-data/table.csv",
        "table_sha256": "0" * 64,
        "approval_file": "evaluation-data/approval.json",
        "approval_sha256": "1" * 64,
        "max_concepts": 10,
        "max_aliases_per_concept": 3,
        "max_alias_characters": 40,
        "max_table_bytes": 1_000,
        "banned_aliases": [],
    }
    return {**rule, **changes}


def _long_relative(length: int) -> str:
    parts: list[str] = []
    while sum(len(part) + 1 for part in parts) < length:
        parts.append("d" * 60)
    return "/".join(parts)[:length].rstrip("/") or "d"


def test_staging_dir_above_the_old_width_loads_and_resolves(project_root: Path) -> None:
    long_dir = _long_relative(OLD_PATH_LIMIT + 400)
    assert len(long_dir) > OLD_PATH_LIMIT
    profile = CuratorImportProfile.model_validate(
        _with(_profile_payload(project_root), staging_dir=long_dir)
    )
    resolved = resolve_project_path(
        project_root, profile.staging_dir, approved_directories=None, allow_root=False
    )
    assert resolved.is_relative_to(project_root.resolve())


def test_label_paths_above_the_old_width_load_and_reach_the_reader(project_root: Path) -> None:
    long_name = _long_relative(OLD_PATH_LIMIT + 400) + "/file.bin"
    rule = ConceptLabelRule.model_validate(
        _label_rule(project_root, table_file=long_name, approval_file=long_name)
    )
    assert len(rule.table_file) > OLD_PATH_LIMIT
    # The reader accepts the width and fails only because the file does not exist.
    with pytest.raises(ConceptLabelError) as caught:
        load_label_inputs(rule, project_root)
    assert caught.value.code == "table_unreadable"


def _pinned_table(root: Path) -> dict[str, Any]:
    """A rule whose table file exists under ``root`` (a test temp dir, never the checkout) and
    matches its pin; the reader then moves on to the approval."""

    table = root / "evaluation-data" / "table.csv"
    table.parent.mkdir(parents=True, exist_ok=True)
    table.write_bytes(b"pinned table bytes")
    return _label_rule(root, table_sha256=hashlib.sha256(b"pinned table bytes").hexdigest())


def test_approval_path_above_the_old_width_reaches_the_approval_reader(tmp_path: Path) -> None:
    long_name = _long_relative(OLD_PATH_LIMIT + 400) + "/approval.json"
    rule = ConceptLabelRule.model_validate({**_pinned_table(tmp_path), "approval_file": long_name})
    assert len(rule.approval_file) > OLD_PATH_LIMIT
    # The table read succeeds, so this refusal comes from the approval reader, not the table's.
    with pytest.raises(ConceptLabelError) as caught:
        load_label_inputs(rule, tmp_path)
    assert caught.value.code == "approval_unreadable"


@pytest.mark.parametrize("name", ["table_file", "approval_file"])
def test_label_path_traversal_is_refused_for_both_files(tmp_path: Path, name: str) -> None:
    outside = "../" * 3 + "outside/file.bin"
    with pytest.raises(ProjectPathError, match="traversal"):
        resolve_project_path(tmp_path, outside, approved_directories=None, allow_root=False)
    rule = ConceptLabelRule.model_validate({**_pinned_table(tmp_path), name: outside})
    with pytest.raises(ConceptLabelError) as caught:
        load_label_inputs(rule, tmp_path)
    assert caught.value.code == f"{name.removesuffix('_file')}_unreadable"


def test_path_keys_are_required_and_invalid_values_are_refused(project_root: Path) -> None:
    base = _profile_payload(project_root)
    for name in ("staging_dir",):
        missing = {key: value for key, value in base.items() if key != name}
        with pytest.raises(ValidationError):
            CuratorImportProfile.model_validate(missing)
        for bad in INVALID_TEXT:
            with pytest.raises(ValidationError):
                CuratorImportProfile.model_validate(_with(base, **{name: bad}))
    for name in ("table_file", "approval_file"):
        rule = _label_rule(project_root)
        del rule[name]
        with pytest.raises(ValidationError):
            ConceptLabelRule.model_validate(rule)
        for bad in INVALID_TEXT:
            with pytest.raises(ValidationError):
                ConceptLabelRule.model_validate(_label_rule(project_root, **{name: bad}))


def test_network_locator_and_containment_refusals_survive(project_root: Path) -> None:
    for name in ("table_file", "approval_file"):
        with pytest.raises(ValidationError, match="network locator"):
            ConceptLabelRule.model_validate(_label_rule(project_root, **{name: "https://x/y"}))
    with pytest.raises(ValidationError, match="network locator"):
        CuratorImportProfile.model_validate(
            _with(_profile_payload(project_root), staging_dir="//host/share")
        )
    outside = "../" * 3 + "outside"
    profile = CuratorImportProfile.model_validate(
        _with(_profile_payload(project_root), staging_dir=outside)
    )
    with pytest.raises(ProjectPathError, match="traversal"):
        resolve_project_path(
            project_root, profile.staging_dir, approved_directories=None, allow_root=False
        )


def test_committed_example_profile_keeps_todays_path_values(project_root: Path) -> None:
    profile = example_profile(project_root)
    assert profile.staging_dir == ".tmp/knowledge-import-staging"
    assert profile.concept_labels is not None
    assert (
        profile.concept_labels.table_file
        == "evaluation-data/r3-vn-aliases/vn-concept-labels-v1.csv"
    )
    assert profile.concept_labels.approval_file == "evaluation-data/r3-vn-aliases/approval-v1.json"
