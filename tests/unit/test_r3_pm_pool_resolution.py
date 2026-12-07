"""Decision 893. CPU contracts with synthetic r12-shaped receipts and a Git double."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_selection_schema import POOL_UNAVAILABLE
from image_correction.generation_references import reference_trim_record
from scripts.r3_e2e import pm_resolution as writer
from scripts.r3_e2e import previous_job_gate as gate
from scripts.r3_e2e import resolution_check as res
from tests.unit.test_concept_pool_config import KNOWLEDGE_PROFILE, _payload, _raw
from tests.unit.test_r3_pm_resolution import (
    DECIDED,
    EVIDENCE,
    TERMINAL_AT,
    FakeFix,
    block,
    cfg,
    evidence,
    failed_job,
    flip,
    resolution_codes,
    run,
)
from tests.unit.test_r3_previous_job_gate import EXAMPLE, codes, judge

PROFILE = "configs/evaluation/fixed-knowledge.yaml"
BUNDLE_SHA = "b" * 64
JOB_ID = "job-gen-1"
REQUESTED = ("req_first", "req_second")
MISSING = object()


def _job_record() -> dict[str, Any]:
    return {
        "retrieval": {
            "status": "text_only",
            "references": 0,
            "failure": None,
            "bundle_sha256": BUNDLE_SHA,
            "catalogue_selection": dict.fromkeys(REQUESTED, POOL_UNAVAILABLE),
            "cap_reasons": ["query_unsupported", "retrieval_unavailable"],
            "excluded": [{"reason": "query_unsupported"}],
            "stages": {
                "requested": list(REQUESTED),
                "kept": [],
                "job_id": JOB_ID,
                "bundle_sha256": BUNDLE_SHA,
            },
            "reference_trim": reference_trim_record(
                bundle_sha256=BUNDLE_SHA, limit=None, sent=[], allocations=[]
            ),
        },
        "reference_payload": {"sent": 0, "user_sent": 0, "wire_sent": 0, "dropped": {}},
    }


def _set(document: dict[str, Any], keys: Sequence[str], value: Any) -> None:
    for key in keys[:-1]:
        document = document[key]
    if value is MISSING:
        document.pop(keys[-1])
    else:
        document[keys[-1]] = value


def _job(root: Path, *, record: dict[str, Any] | None = None) -> Path:
    full = _job_record() if record is None else record
    return failed_job(root, retrieval=full["retrieval"], record=full, job_id=JOB_ID)


def _profile(root: Path, name: str = PROFILE, *, pool: object = MISSING) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _raw(KNOWLEDGE_PROFILE) if pool is None else _payload()
    if pool is MISSING:
        restorer = Path(payload["knowledge"]["concept_pool"]["model_pool_profile"])
        (root / restorer.parent).mkdir(parents=True, exist_ok=True)
        (root / restorer).write_bytes((EXAMPLE.parents[2] / restorer).read_bytes())
    else:
        payload["knowledge"]["concept_pool"] = pool
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return path


def _prepare(
    root: Path,
    job: Path,
    config: gate.VerdictGateConfig,
    *,
    profile: str = PROFILE,
    git: FakeFix | None = None,
) -> dict[str, Any]:
    return writer.prepare(
        root,
        job,
        config.pm_resolution,
        record_limit=config.max_record_bytes,
        knowledge_profile=profile,
        evidence=EVIDENCE,
        reason="validated the restored concept pool profile",
        decided_at=DECIDED,
        git=git if git is not None else FakeFix(error=AssertionError("no commit lookup")),
    )


def _write(job: Path, config: gate.VerdictGateConfig, document: dict[str, Any]) -> None:
    writer.write_resolution(job / config.pm_resolution.file_name, document, replace=False)


def test_r12_shape_through_the_writer_cli_and_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(tmp_path)
    profile = _profile(tmp_path)
    evidence(tmp_path)
    config = cfg()
    judge(job, config)
    assert [code for code, _ in codes(run(tmp_path, config))] == ["references_zero"]
    git = FakeFix(error=AssertionError("no commit lookup"))
    monkeypatch.setattr(writer, "Git", lambda *_: git)
    gate_path = tmp_path / "configs/gate.yaml"
    gate_path.write_bytes(EXAMPLE.read_bytes())
    assert (
        writer.main(
            [
                "--project-root",
                str(tmp_path),
                "--config",
                str(gate_path),
                "--job-dir",
                str(job),
                "--knowledge-profile",
                PROFILE,
                "--evidence",
                EVIDENCE,
                "--reason",
                "Restored pool",
            ]
        )
        == 0
    )

    report = run(tmp_path, config, fix=git, now=datetime.now(UTC))
    assert report["verdict"] == "PASS"
    (applied,) = report["resolutions_applied"]
    assert applied["kind"] == res.CONCEPT_POOL_UNAVAILABLE
    assert applied["failure_code"] == POOL_UNAVAILABLE
    assert applied["knowledge_profile"] == {
        "path": PROFILE,
        "sha256": hashlib.sha256(profile.read_bytes()).hexdigest(),
    }
    assert "fix_commit" not in applied
    assert git.tracked_asked == [EVIDENCE, EVIDENCE] and not git.calls


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        (("retrieval", "references"), 1),
        (("retrieval", "references"), False),
        (("retrieval", "references"), 0.0),
        (("retrieval", "failure"), "knowledge_timeout"),
        (("retrieval", "failure"), MISSING),
        (("retrieval", "status"), "skipped"),
        (("retrieval", "catalogue_selection", REQUESTED[1]), "no_candidates"),
        (("retrieval", "catalogue_selection", REQUESTED[1]), "Pool_Unavailable"),
        (("retrieval", "catalogue_selection", REQUESTED[1]), MISSING),
        (("retrieval", "catalogue_selection", "extra"), POOL_UNAVAILABLE),
        (("retrieval", "stages", "requested"), [REQUESTED[0], REQUESTED[0]]),
        (("retrieval", "stages", "requested"), []),
        (("retrieval", "stages", "requested"), [[], REQUESTED[1]]),
        (("retrieval", "stages", "job_id"), "foreign"),
        (("retrieval", "stages", "bundle_sha256"), "c" * 64),
        (("retrieval", "stages", "kept"), ["ref"]),
        (("retrieval", "reference_trim", "sha256"), "c" * 64),
        (("retrieval", "reference_trim", "sent"), ["ref"]),
        (("retrieval", "reference_trim", "dropped"), [{}]),
        (("reference_payload", "wire_sent"), 1),
        (("reference_payload", "user_sent"), False),
        (("reference_payload", "dropped"), {"dropped_by_cap": 1}),
    ],
)
def test_inconsistent_job_is_refused_by_the_writer(
    tmp_path: Path, keys: Sequence[str], value: Any
) -> None:
    record = _job_record()
    _set(record, keys, value)
    job = _job(tmp_path, record=record)
    config = cfg()
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_INELIGIBLE):
        _prepare(tmp_path, job, config)
    assert not (job / config.pm_resolution.file_name).exists()


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (None, "knowledge_concept_pool_missing"),
        ({"k": 1}, "knowledge_profile_invalid"),
    ],
)
def test_writer_requires_a_loadable_non_null_pool(
    tmp_path: Path, value: object, error: str
) -> None:
    job = _job(tmp_path)
    _profile(tmp_path, pool=value)
    evidence(tmp_path)
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_CONFIG) as refusal:
        _prepare(tmp_path, job, cfg())
    assert refusal.value.detail == {"error": error}


@pytest.mark.parametrize("value", [[], ["../configs"], ["configs", "CONFIGS"], [1]])
def test_invalid_knowledge_profile_roots_are_refused(value: object) -> None:
    with pytest.raises(ValidationError, match="knowledge_profile_roots"):
        res.PmResolutionConfig.model_validate(block(knowledge_profile_roots=value))


def test_knowledge_profile_roots_are_required() -> None:
    data = block()
    del data["knowledge_profile_roots"]
    with pytest.raises(ValidationError, match="knowledge_profile_roots"):
        res.PmResolutionConfig.model_validate(data)


def test_non_default_profile_roots_control_writer_and_gate(tmp_path: Path) -> None:
    path = "configs/approved/fixed.yaml"
    job = _job(tmp_path)
    _profile(tmp_path, path)
    evidence(tmp_path)
    config = cfg(knowledge_profile_roots=["configs/approved"])
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_CONFIG) as refusal:
        _prepare(tmp_path, job, cfg(), profile=path)
    assert refusal.value.detail == {"error": "knowledge_profile_path_invalid"}
    _write(job, config, _prepare(tmp_path, job, config, profile=path))
    judge(job, config)
    assert run(tmp_path, config, fix=FakeFix())["verdict"] == "PASS"
    assert resolution_codes(run(tmp_path, cfg(), fix=FakeFix())) == [res.CODE_CONFIG]


def test_profile_uses_the_configured_evidence_byte_limit(tmp_path: Path) -> None:
    job = _job(tmp_path)
    profile = _profile(tmp_path)
    evidence(tmp_path)
    size = profile.stat().st_size
    assert (
        _prepare(tmp_path, job, cfg(max_evidence_bytes=size))["knowledge_profile"]["path"]
        == PROFILE
    )
    with pytest.raises(res.ResolutionRefusal, match=res.CODE_CONFIG):
        _prepare(tmp_path, job, cfg(max_evidence_bytes=size - 1))
    with pytest.raises(ValidationError, match="max_evidence_bytes"):
        res.PmResolutionConfig.model_validate(block(max_evidence_bytes=0))


@pytest.mark.parametrize(
    ("keys", "value", "code"),
    [
        (("kind",), "planner_failure", res.CODE_INVALID),
        (("fix_commit",), "a" * 40, res.CODE_INVALID),
        (
            ("knowledge_profile", "path"),
            "configs/evaluation/../evaluation/fixed-knowledge.yaml",
            res.CODE_CONFIG,
        ),
        (("knowledge_profile", "sha256"), "f" * 64, res.CODE_CONFIG),
        (("terminal_sha256",), "f" * 64, res.CODE_MISMATCH),
        (("decided_at",), TERMINAL_AT, res.CODE_TIME),
        (("evidence", "sha256"), "f" * 64, res.CODE_EVIDENCE_HASH),
    ],
)
def test_gate_keeps_zero_for_a_contradictory_sidecar(
    tmp_path: Path, keys: Sequence[str], value: object, code: str
) -> None:
    job, config = _job(tmp_path), cfg()
    _profile(tmp_path)
    evidence(tmp_path)
    judge(job, config)
    document = _prepare(tmp_path, job, config)
    _set(document, keys, value)
    _write(job, config, document)
    report = run(tmp_path, config, fix=FakeFix())
    assert report["verdict"] == "FAIL" and report["resolutions_applied"] == []
    assert [finding for finding, _ in codes(report)] == ["references_zero", code]


def test_profile_is_reread_and_evidence_must_be_untracked(tmp_path: Path) -> None:
    job, config = _job(tmp_path), cfg()
    profile = _profile(tmp_path)
    evidence(tmp_path)
    judge(job, config)
    _write(job, config, _prepare(tmp_path, job, config))
    assert resolution_codes(run(tmp_path, config, fix=FakeFix(tracked=True))) == [res.CODE_EVIDENCE]
    with profile.open("ab") as file:
        file.write(b"\n# Still valid YAML, different bytes\n")
    assert resolution_codes(run(tmp_path, config, fix=FakeFix())) == [res.CODE_CONFIG]


@settings(max_examples=20)
@given(
    key=st.sampled_from(
        ["job_id", "case_id", "original_prompt_sha256", "job_record_sha256", "terminal_sha256"]
    ),
    extra=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12),
)
def test_property_a_pool_resolution_cannot_lift_with_a_changed_job_binding(
    tmp_path_factory: pytest.TempPathFactory, key: str, extra: str
) -> None:
    root = tmp_path_factory.mktemp("pool-binding")
    job, config = _job(root), cfg()
    _profile(root)
    evidence(root)
    judge(job, config)
    document = _prepare(root, job, config)
    document[key] = flip(document[key]) if key.endswith("sha256") else document[key] + extra
    _write(job, config, document)
    git = FakeFix()
    assert resolution_codes(run(root, config, fix=git)) == [res.CODE_MISMATCH]
    assert not git.tracked_asked and not git.calls
