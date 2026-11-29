"""S25 evidence tests with no images, knowledge service or model calls."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.r3_e2e import list_zero_reference_jobs as zero
from scripts.r3_e2e import preflight_check, previous_job_gate
from tests.unit.test_r3_previous_job_gate import gate_config

_REPLAY: Final = Path(__file__).parents[1] / "fixtures" / "zr799_keyword_judge_job.json"
_ABSENT: Final = object()


def _measured_shape() -> dict[str, Any]:
    return json.loads(_REPLAY.read_text(encoding="utf-8"))


def _new_reply(document: dict[str, Any]) -> dict[str, Any]:
    retrieval = document["record"]["retrieval"]
    # Synthetic success evidence for the replay. The historical record held no pool counts.
    retrieval["keyword_resolution"] = {
        "record_version": "1",
        "bundle_sha256": retrieval["bundle_sha256"],
        "request_sha256": "a" * 64,
        "service_bundle_sha256": "b" * 64,
        "above_threshold_counts": [0, 0],
    }
    return retrieval


def test_laptop_keyword_judge_record_replay_requires_new_proof(tmp_path: Path) -> None:
    job_path = tmp_path / "gen-cnt-01" / zero.JOB_FILE
    job_path.parent.mkdir()
    job_path.write_bytes(_REPLAY.read_bytes())
    initial = zero.describe(job_path, tmp_path)
    assert initial["cause"] == zero.CAUSE_NONE_SENT
    assert initial["zero_reason"] == zero.REASON_UNRECORDED

    document = _measured_shape()
    _new_reply(document)
    job_path.write_text(json.dumps(document), encoding="utf-8")
    row = zero.describe(job_path, tmp_path)
    assert row["zero_reason"] == zero.REASON_NO_CONCEPT
    assert previous_job_gate._zero_finding(row, document["record"], gate_config()) is None
    finding = previous_job_gate._zero_finding(
        row, document["record"], gate_config(zero_reference_allowed_reasons=[])
    )
    assert finding is not None and finding.code == previous_job_gate.CODE_ZERO


def test_preflight_uses_its_existing_allowlist_for_the_new_proof() -> None:
    document = _measured_shape()
    retrieval = _new_reply(document)
    terminal = {"reference_trim": retrieval["reference_trim"]}

    def no_asset_lookup(_ids: object) -> Any:
        raise AssertionError("an empty pool needs no asset lookup")

    with pytest.raises(preflight_check._CheckError) as refused:
        preflight_check.check_references(
            document, terminal, no_asset_lookup, (), retrieval_mode="auto"
        )
    assert refused.value.code == "references_zero"
    assert refused.value.detail["zero_reason"] == zero.REASON_NO_CONCEPT
    accepted = preflight_check.check_references(
        document,
        terminal,
        no_asset_lookup,
        (),
        retrieval_mode="auto",
        zero_reference_allowed_reasons=[zero.REASON_NO_CONCEPT],
    )
    assert accepted["zero_reason"] == zero.REASON_NO_CONCEPT


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("retrieval.keyword_judge.requested", 0, zero.REASON_UNRECORDED),
        ("retrieval.keyword_judge.requested", True, zero.REASON_UNRECORDED),
        ("retrieval.keyword_judge.requested", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.keyword_judge.ledger_mode", "unknown", zero.REASON_UNRECORDED),
        ("retrieval.keyword_judge.judge.status", "failed", zero.REASON_UNRECORDED),
        ("retrieval.keyword_judge.judge.failure", "unavailable", zero.REASON_UNRECORDED),
        ("retrieval.status", "skipped", None),
        ("retrieval.status", "unavailable", zero.REASON_UNRECORDED),
        ("retrieval.status", "off", zero.REASON_UNRECORDED),
        ("retrieval.references", False, zero.REASON_UNRECORDED),
        ("retrieval.references", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.failure", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.failure", "retrieval_failed", "retrieval_failed_contradicted:retrieval_failed"),
        ("retrieval.keyword_resolution", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.record_version", "2", zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.record_version", 1, zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.bundle_sha256", "f" * 64, zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.request_sha256", "BAD", zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.service_bundle_sha256", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.above_threshold_counts", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.above_threshold_counts", [0], zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.above_threshold_counts", [0, 0, 0], zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.above_threshold_counts", [1, 0], zero.REASON_UNRECORDED),
        ("retrieval.keyword_resolution.above_threshold_counts", [False, 0], zero.REASON_UNRECORDED),
        ("retrieval.reference_trim.sent", ["asset"], zero.REASON_UNRECORDED),
        ("retrieval.reference_trim.dropped", [{}], zero.REASON_ALL_DROPPED),
        ("retrieval.reference_trim.dropped", _ABSENT, zero.REASON_UNRECORDED),
        ("retrieval.reference_trim.bundle_sha256", "f" * 64, zero.REASON_UNRECORDED),
        ("retrieval.untrusted", {}, zero.REASON_UNRECORDED),
        ("merged_vlm", {}, zero.REASON_UNRECORDED),
    ],
)
def test_only_complete_planner_knowledge_proof_can_explain_a_zero(
    field: str, value: object, reason: str | None
) -> None:
    document = _measured_shape()
    _new_reply(document)
    record = document["record"]
    target = record
    *parents, leaf = field.split(".")
    for parent in parents:
        target = target[parent]
    if value is _ABSENT:
        del target[leaf]
    else:
        target[leaf] = value
    assert zero.zero_reference_reason(record) == reason


@given(
    requested=st.one_of(st.integers(-1, 5), st.booleans(), st.none()),
    counts=st.lists(st.one_of(st.integers(-1, 2), st.booleans(), st.none()), max_size=5),
    failure=st.booleans(),
    drops=st.booleans(),
)
def test_no_concept_requires_a_positive_complete_zero_pool_cohort(
    requested: object, counts: list[object], failure: bool, drops: bool
) -> None:
    document = _measured_shape()
    retrieval = _new_reply(document)
    retrieval["keyword_judge"]["requested"] = requested
    retrieval["keyword_resolution"]["above_threshold_counts"] = counts
    if failure:
        retrieval["failure"] = "retrieval_failed"
    if drops:
        retrieval["reference_trim"]["dropped"] = [{}]

    allowed = (
        type(requested) is int
        and requested > 0
        and len(counts) == requested
        and all(type(count) is int and count == 0 for count in counts)
        and not failure
        and not drops
    )
    assert (zero.zero_reference_reason(document["record"]) == zero.REASON_NO_CONCEPT) is allowed
