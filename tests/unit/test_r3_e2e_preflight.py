"""CPU tests for the one-job preflight gate (``scripts/r3_e2e/preflight_check.py``).

Tiny synthetic records in a temporary directory, a tiny real ``KnowledgeStore`` for the asset
facts, no model, GPU, network or ``runs/`` read. The ``REAL_*`` constants copy only the fields of
the 2026-10-17 haiku-gen ``req-gen-07`` record that the gate reads.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_references import reference_trim_record
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
)
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoreError,
    KnowledgeStoreLimits,
)
from image_correction.references import (
    AssertionStatus,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)
from scripts.r3_e2e import preflight_check as pf
from scripts.r3_e2e.tool_config import ToolError
from tests.sqlite_support import TEST_SQLITE_POLICY

NOW = datetime(2026, 9, 19, 10, 0, tzinfo=UTC)
ORIGINAL = "5aa87187776a4cb260cda974a8db5d579111183d4e8167c15a358bc17cb5686a"
ENHANCED = "e" * 64
PROFILE_SHA = "c24e210defd28dfaef937d053fd4efd75dce9ac54324cf25635c3ea691d75e95"
ASSET_A = "asset-7775f4b6cd75a643"
ASSET_B = "asset-b88ca3c4eb527c18"

CONFIG_TEXT = """\
allowed_prompt_reasons: [preservation_proven]
require_enhancement: true
edit_not_applicable_checks: [references, prompt]
arm_file_name: vlm-arm.json
environment_file_name: environment.json
arm_file_search_depth: 3
max_record_bytes: 1048576
scratch_dir: .tmp/r3-run-preflight
"""

# The real req-gen-07 trim, copied verbatim (the digest binds these exact values).
REAL_TRIM: dict[str, Any] = {
    "bundle_sha256": "fd1bb9bc8b8d92981db4d3b85ff2314430f38f6101a75e2c40299f9eb4c970c2",
    "dropped": [
        {
            "keyword_id": "G2",
            "outcome": "dropped_rights_expiring",
            "reference_asset_id": ASSET_A,
        },
        {
            "keyword_id": "G2",
            "outcome": "dropped_rights_expiring",
            "reference_asset_id": ASSET_B,
        },
    ],
    "limit": 4,
    "sent": [],
    "sha256": "b5b42570f89e403ada37d89819f4142327f2af972edaf79534ca8fb3b2da1860",
}


def real_job() -> dict[str, Any]:
    """The fields of the 2026-10-17 req-gen-07 ``job.json`` that the gate reads."""

    return {
        "job_id": "gen-19dd06b563904903b9ab367d",
        "state": "needs_review",
        "record": {
            "generator_route": "self_hosted",
            "generation": {"produced": 2, "requested": 2},
            "merged_vlm": {"failure": None, "retrieval": {"sent": 5, "status": "ok"}},
            "original_prompt_sha256": ORIGINAL,
            "prompt": {
                "enhanced_prompt_sha256": None,
                "generator_prompt_sha256": ORIGINAL,
                "lineage": {
                    "enhancement_status": "fallback",
                    "origin": "merged_vlm",
                    "original_prompt_sha256": ORIGINAL,
                    "reason": "candidate_ledger_structured_incomplete",
                },
            },
            "request": {"prompt_sha256": ORIGINAL},
            "retrieval": {
                "bundle_sha256": REAL_TRIM["bundle_sha256"],
                "references": 0,
                "reference_trim": copy.deepcopy(REAL_TRIM),
                "status": "text_only",
            },
            "timeline": [
                {"stage": "generation", "started_at": 260463.0, "finished_at": 260515.656},
                {"stage": "verification", "started_at": 260515.671, "finished_at": 260530.703},
            ],
        },
    }


def real_terminal() -> dict[str, Any]:
    return {
        "deliverable_kind": "generation",
        "reference_trim": copy.deepcopy(REAL_TRIM),
        "claude_job_escalation": {"status": "not_configured"},
    }


def good_job() -> dict[str, Any]:
    """A job whose references, prompt and verification all reached the model."""

    job = real_job()
    record = job["record"]
    trim = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=4, sent=[ASSET_A], allocations=[]
    )
    record["retrieval"]["reference_trim"] = trim
    record["retrieval"]["references"] = 1
    record["retrieval"]["status"] = "ok"
    record["prompt"]["generator_prompt_sha256"] = ENHANCED
    record["prompt"]["enhanced_prompt_sha256"] = ENHANCED
    record["prompt"]["lineage"]["enhancement_status"] = "accepted"
    record["prompt"]["lineage"]["reason"] = "enhanced"
    return job


def good_terminal(job: dict[str, Any]) -> dict[str, Any]:
    terminal = real_terminal()
    terminal["reference_trim"] = copy.deepcopy(job["record"]["retrieval"]["reference_trim"])
    return terminal


def write_json(path: Path, document: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def make_tree(
    root: Path,
    job: dict[str, Any],
    terminal: dict[str, Any],
    *,
    provider: str = "qwen",
    model: str = "qwen35-2b",
    arm: bool = True,
) -> Path:
    job_dir = root / "arms" / "haiku-gen" / "req-gen-07"
    write_json(job_dir / "job.json", job)
    write_json(job_dir / "terminal.json", terminal)
    arm_dir = root / "arms" / "haiku-gen"
    if arm:
        write_json(
            arm_dir / "vlm-arm.json",
            {"roles": [{"role": "verification", "provider": provider, "model": model}]},
        )
        write_json(arm_dir / "environment.json", {"config_file_sha256": PROFILE_SHA})
    return job_dir


def config(**changes: Any) -> pf.PreflightConfig:
    import yaml

    values = yaml.safe_load(CONFIG_TEXT)
    values.update(changes)
    return pf.PreflightConfig.model_validate(values)


PROFILE = pf.ProfileView(PROFILE_SHA, "qwen", "qwen35-2b")


def usable(*asset_ids: str) -> Any:
    def lookup(requested: Any) -> dict[str, pf.AssetFacts]:
        return {
            item: pf.AssetFacts(item in asset_ids, () if item in asset_ids else ("x",), None)
            for item in requested
        }

    return lookup


def run(
    job_dir: Path,
    *,
    cfg: pf.PreflightConfig | None = None,
    profile: pf.ProfileView = PROFILE,
    lookup: Any = None,
    kind: str = "auto",
) -> dict[str, Any]:
    return pf.evaluate(
        job_dir,
        config=cfg or config(),
        profile=profile,
        lookup=lookup or usable(),
        kind=kind,
    )


def codes(verdict: dict[str, Any]) -> list[tuple[str, str]]:
    return [(item["check"], item["code"]) for item in verdict["failures"]]


def test_good_job_passes_every_check(tmp_path: Path) -> None:
    job = good_job()
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert verdict["verdict"] == "PASS"
    assert verdict["failures"] == []
    assert {name: item["status"] for name, item in verdict["checks"].items()} == {
        "references": "pass",
        "prompt": "pass",
        "verifier": "pass",
    }


def test_real_2026_10_17_shape_fails_references_missing(tmp_path: Path) -> None:
    job_dir = make_tree(tmp_path, real_job(), real_terminal())
    verdict = run(job_dir, lookup=usable(ASSET_A, ASSET_B))
    assert verdict["verdict"] == "FAIL"
    assert ("references", "references_missing") in codes(verdict)
    detail = verdict["checks"]["references"]["detail"]
    assert detail["references_sent"] == 0
    assert [item["outcome"] for item in detail["dropped"]] == ["dropped_rights_expiring"] * 2
    assert all(item["store"]["usable"] for item in detail["dropped"])
    # The same record also fails the prompt check; the other checks are reported, not hidden.
    assert ("prompt", "prompt_unenhanced") in codes(verdict)


def test_dropped_assets_the_store_does_not_hold_usable_do_not_fail_references(
    tmp_path: Path,
) -> None:
    job_dir = make_tree(tmp_path, real_job(), real_terminal())
    verdict = run(job_dir, lookup=usable())
    assert verdict["checks"]["references"]["status"] == "pass"
    assert not any(
        item["store"]["usable"] for item in verdict["checks"]["references"]["detail"]["dropped"]
    )


def test_one_usable_dropped_asset_is_enough_to_fail(tmp_path: Path) -> None:
    job_dir = make_tree(tmp_path, real_job(), real_terminal())
    assert ("references", "references_missing") in codes(run(job_dir, lookup=usable(ASSET_B)))


def test_references_unexplained_when_retrieval_matched_but_nothing_is_recorded(
    tmp_path: Path,
) -> None:
    job = real_job()
    trim = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=4, sent=[], allocations=[]
    )
    job["record"]["retrieval"]["reference_trim"] = trim
    terminal = real_terminal()
    terminal["reference_trim"] = trim
    verdict = run(make_tree(tmp_path, job, terminal))
    assert ("references", "references_unexplained") in codes(verdict)


def test_nothing_matched_and_nothing_dropped_is_not_a_reference_failure(tmp_path: Path) -> None:
    job = real_job()
    trim = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=4, sent=[], allocations=[]
    )
    job["record"]["retrieval"]["reference_trim"] = trim
    job["record"]["merged_vlm"]["retrieval"]["sent"] = 0
    terminal = real_terminal()
    terminal["reference_trim"] = trim
    assert run(make_tree(tmp_path, job, terminal))["checks"]["references"]["status"] == "pass"


def test_skipped_retrieval_and_skipped_enhancement_are_named(tmp_path: Path) -> None:
    job = real_job()
    job["record"]["retrieval"] = {"reason": "ledger_untrusted", "status": "skipped"}
    job["record"]["merged_vlm"]["failure"] = "claude_deadline_exceeded"
    job["record"]["prompt"]["lineage"] = {"skipped": "ledger_untrusted"}
    verdict = run(make_tree(tmp_path, job, real_terminal()))
    assert ("references", "retrieval_skipped") in codes(verdict)
    assert ("prompt", "prompt_enhancement_skipped") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["merged_vlm_failure"] == (
        "claude_deadline_exceeded"
    )


def test_tampered_trim_digest_is_refused(tmp_path: Path) -> None:
    job = real_job()
    job["record"]["retrieval"]["reference_trim"]["limit"] = 5
    assert ("references", "reference_trim_invalid") in codes(
        run(make_tree(tmp_path, job, real_terminal()))
    )


def test_reference_count_must_agree_with_the_trim(tmp_path: Path) -> None:
    job = real_job()
    job["record"]["retrieval"]["references"] = 2
    assert ("references", "field_inconsistent") in codes(
        run(make_tree(tmp_path, job, real_terminal()))
    )


def test_terminal_trim_must_agree_with_the_job_trim(tmp_path: Path) -> None:
    terminal = real_terminal()
    terminal["reference_trim"]["limit"] = 9
    assert ("references", "terminal_job_mismatch") in codes(
        run(make_tree(tmp_path, real_job(), terminal))
    )


def test_unreadable_store_fails_with_its_own_code(tmp_path: Path) -> None:
    def broken(_: Any) -> Any:
        raise KnowledgeStoreError("boom")

    verdict = run(make_tree(tmp_path, real_job(), real_terminal()), lookup=broken)
    assert ("references", "store_unreadable") in codes(verdict)


@pytest.mark.parametrize(
    ("path", "code"),
    [
        (("record", "retrieval"), "field_missing"),
        (("record", "prompt", "lineage"), "field_missing"),
        (("record", "timeline"), "field_missing"),
    ],
)
def test_missing_fields_fail_closed(tmp_path: Path, path: tuple[str, ...], code: str) -> None:
    job = good_job()
    parent: Any = job
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]
    verdict = run(make_tree(tmp_path, job, good_terminal(good_job())))
    assert verdict["verdict"] == "FAIL"
    assert code in {item["code"] for item in verdict["failures"]}


def test_wrong_type_fails_closed(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["retrieval"]["references"] = True
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert ("references", "field_invalid") in codes(verdict)


def test_unreadable_records_fail_with_record_unreadable(tmp_path: Path) -> None:
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    assert codes(run(job_dir)) == [("record", "record_unreadable")]
    (job_dir / "job.json").write_text('{"a": 1, "a": 2}', encoding="utf-8")
    (job_dir / "terminal.json").write_text("{}", encoding="utf-8")
    assert codes(run(job_dir)) == [("record", "record_unreadable")]
    (job_dir / "job.json").write_text("[1]", encoding="utf-8")
    assert codes(run(job_dir)) == [("record", "record_unreadable")]


def test_oversized_record_is_refused_by_the_configured_bound(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    assert run(job_dir)["verdict"] == "PASS"
    assert codes(run(job_dir, cfg=config(max_record_bytes=100))) == [
        ("record", "record_unreadable")
    ]


def test_prompt_reason_allowlist_is_a_configured_value(tmp_path: Path) -> None:
    job = good_job()
    record = job["record"]
    record["prompt"]["generator_prompt_sha256"] = ORIGINAL
    record["prompt"]["enhanced_prompt_sha256"] = None
    record["prompt"]["lineage"].update(enhancement_status="accepted", reason="preservation_proven")
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    assert run(job_dir)["checks"]["prompt"]["status"] == "pass"
    # Non-default override: the reason is no longer allowlisted -> refused.
    refused = run(job_dir, cfg=config(allowed_prompt_reasons=[]))
    assert ("prompt", "prompt_unenhanced") in codes(refused)
    # Non-default override: another reason is allowlisted -> accepted.
    record["prompt"]["lineage"]["reason"] = "operator_reason"
    write_json(job_dir / "job.json", job)
    assert ("prompt", "prompt_unenhanced") in codes(run(job_dir))
    assert (
        run(job_dir, cfg=config(allowed_prompt_reasons=["operator_reason"]))["checks"]["prompt"][
            "status"
        ]
        == "pass"
    )


def test_a_fallback_never_passes_even_with_an_allowlisted_reason(tmp_path: Path) -> None:
    job = real_job()
    job["record"]["prompt"]["lineage"]["reason"] = "preservation_proven"
    assert ("prompt", "prompt_unenhanced") in codes(run(make_tree(tmp_path, job, real_terminal())))


def test_changed_prompt_must_be_the_accepted_enhanced_prompt(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["prompt"]["enhanced_prompt_sha256"] = "f" * 64
    assert ("prompt", "prompt_binding_mismatch") in codes(
        run(make_tree(tmp_path, job, good_terminal(job)))
    )


def test_prompt_hashes_must_agree_across_the_record(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["request"]["prompt_sha256"] = "d" * 64
    assert ("prompt", "prompt_binding_mismatch") in codes(
        run(make_tree(tmp_path, job, good_terminal(job)))
    )


def test_prompt_check_can_be_switched_off_by_configuration(tmp_path: Path) -> None:
    job_dir = make_tree(tmp_path, real_job(), real_terminal())
    assert ("prompt", "prompt_unenhanced") in codes(run(job_dir))
    assert (
        run(job_dir, cfg=config(require_enhancement=False))["checks"]["prompt"]["status"] == "pass"
    )


def test_verifier_route_mismatch_is_named(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job), provider="claude-api", model="x")
    assert ("verifier", "verifier_route_mismatch") in codes(run(job_dir))
    assert ("verifier", "verifier_route_mismatch") in codes(
        run(job_dir, profile=pf.ProfileView(PROFILE_SHA, "claude-api", "claude-haiku-5-5"))
    )


def test_missing_arm_file_is_unrecorded_identity(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False)
    assert ("verifier", "verifier_identity_unrecorded") in codes(run(job_dir))


def test_arm_file_search_depth_is_a_configured_value(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    assert (
        run(job_dir, cfg=config(arm_file_search_depth=1))["checks"]["verifier"]["status"] == "pass"
    )
    assert ("verifier", "verifier_identity_unrecorded") in codes(
        run(job_dir, cfg=config(arm_file_search_depth=0))
    )


def test_profile_must_be_the_one_the_run_used(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    other = pf.ProfileView("0" * 64, "qwen", "qwen35-2b")
    assert ("verifier", "profile_not_the_run_profile") in codes(run(job_dir, profile=other))


def test_two_verification_roles_are_ambiguous(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    role = {"role": "verification", "provider": "qwen", "model": "qwen35-2b"}
    write_json(job_dir.parent / "vlm-arm.json", {"roles": [role, role]})
    assert ("verifier", "verifier_identity_unrecorded") in codes(run(job_dir))


def test_configured_verifier_with_no_recorded_call_fails(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["timeline"] = [job["record"]["timeline"][0]]
    assert ("verifier", "verifier_not_called") in codes(
        run(make_tree(tmp_path, job, good_terminal(job)))
    )
    job["record"]["timeline"].append(
        {"stage": "verification", "started_at": 5.0, "finished_at": 5.0}
    )
    assert ("verifier", "verifier_not_called") in codes(
        run(make_tree(tmp_path / "again", job, good_terminal(job)))
    )


def test_no_candidate_needs_no_verifier_call(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["generation"]["produced"] = 0
    job["record"]["timeline"] = []
    assert (
        run(make_tree(tmp_path, job, good_terminal(job)))["checks"]["verifier"]["status"] == "pass"
    )


def test_claude_verifier_needs_a_counted_call(tmp_path: Path) -> None:
    job = good_job()
    profile = pf.ProfileView(PROFILE_SHA, "claude-api", "claude-haiku-5-5")
    terminal = good_terminal(job)
    job_dir = make_tree(tmp_path, job, terminal, provider="claude-api", model="claude-haiku-5-5")
    assert ("verifier", "verifier_not_called") in codes(run(job_dir, profile=profile))
    terminal["claude_job_escalation"] = {"status": "ok", "counts": {"job_consumed_or_held": 0}}
    write_json(job_dir / "terminal.json", terminal)
    assert ("verifier", "verifier_not_called") in codes(run(job_dir, profile=profile))
    terminal["claude_job_escalation"]["counts"]["job_consumed_or_held"] = 1
    write_json(job_dir / "terminal.json", terminal)
    assert run(job_dir, profile=profile)["checks"]["verifier"]["status"] == "pass"


def test_edit_records_skip_only_the_declared_checks(tmp_path: Path) -> None:
    job = {"job_id": "haiku-edit-req-edit-a1", "state": "completed_unverified"}
    terminal = {"case_id": "req-edit-a1", "claude_job_escalation": {"status": "ok"}}
    job_dir = make_tree(tmp_path, job, terminal)
    verdict = run(job_dir)
    assert verdict["kind"] == "edit"
    assert verdict["checks"]["references"]["status"] == "not_applicable"
    assert verdict["checks"]["prompt"]["status"] == "not_applicable"
    # The verifier check still runs and fails closed on the missing timeline.
    assert codes(verdict) == [("verifier", "field_missing")]
    # An edit check not declared not applicable runs and fails closed.
    strict = run(job_dir, cfg=config(edit_not_applicable_checks=["prompt"]))
    assert ("references", "field_missing") in codes(strict)


def test_kind_can_be_forced(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job))
    assert run(job_dir, kind="edit")["checks"]["references"]["status"] == "not_applicable"


@given(
    status=st.sampled_from(["accepted", "fallback", "other"]),
    reason=st.text(min_size=0, max_size=12),
    allowed=st.lists(st.text(min_size=1, max_size=12), max_size=3),
)
@settings(max_examples=60, deadline=None)
def test_identical_prompt_passes_only_for_an_accepted_allowlisted_reason(
    status: str, reason: str, allowed: list[str]
) -> None:
    job = real_job()
    lineage = job["record"]["prompt"]["lineage"]
    lineage.update(enhancement_status=status, reason=reason)
    cfg = config(allowed_prompt_reasons=allowed)
    try:
        pf.check_prompt(job, cfg)
        passed = True
    except pf._CheckError as failure:
        assert failure.code == "prompt_unenhanced"
        passed = False
    assert passed == (status == "accepted" and reason in allowed)


def test_config_refusals() -> None:
    import yaml

    base = yaml.safe_load(CONFIG_TEXT)
    for key in base:
        broken = {name: value for name, value in base.items() if name != key}
        with pytest.raises(ValueError):
            pf.PreflightConfig.model_validate(broken)
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "surprise": 1})
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "arm_file_name": "../vlm-arm.json"})
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "max_record_bytes": 0})
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "edit_not_applicable_checks": ["verifier"]})


def test_load_config_reports_unreadable_and_invalid_files(tmp_path: Path) -> None:
    good = tmp_path / "good.yaml"
    good.write_text(CONFIG_TEXT, encoding="utf-8")
    assert pf.load_config(good).scratch_dir == ".tmp/r3-run-preflight"
    for name, text in (("bad.yaml", "- a\n- b\n"), ("short.yaml", "require_enhancement: true\n")):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ToolError, match="preflight_config_invalid"):
            pf.load_config(path)
    with pytest.raises(ToolError, match="preflight_config_unreadable"):
        pf.load_config(tmp_path / "absent.yaml")


@pytest.mark.parametrize("scratch", ["../escape", "configs/elsewhere"])
def test_scratch_dir_outside_dot_tmp_is_refused_before_any_write(
    tmp_path: Path, scratch: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "preflight.yaml"
    path.write_text(CONFIG_TEXT.replace(".tmp/r3-run-preflight", scratch), encoding="utf-8")
    exit_code = pf.main([str(tmp_path), "--profile", "configs/x.yaml", "--config", str(path)])
    assert exit_code == pf.EXIT_UNUSABLE
    assert json.loads(capsys.readouterr().out)["verdict"] == "FAIL"


def test_main_exit_codes_and_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg_path = tmp_path / "preflight.yaml"
    cfg_path.write_text(CONFIG_TEXT, encoding="utf-8")
    monkeypatch.setattr(pf, "load_profile", lambda root, profile: (PROFILE, object()))
    monkeypatch.setattr(pf, "store_lookup", lambda resolved, scratch: usable(ASSET_A, ASSET_B))
    argv = ["--profile", "configs/x.yaml", "--config", str(cfg_path)]
    job = good_job()
    good_dir = make_tree(tmp_path / "good", job, good_terminal(job))
    assert pf.main([str(good_dir), *argv]) == pf.EXIT_PASS
    assert json.loads(capsys.readouterr().out)["verdict"] == "PASS"
    bad_dir = make_tree(tmp_path / "bad", real_job(), real_terminal())
    assert pf.main([str(bad_dir), *argv]) == pf.EXIT_FAIL
    assert json.loads(capsys.readouterr().out)["verdict"] == "FAIL"


# --- knowledge store facts and the scratch copy -------------------------------------------


def store_limits() -> KnowledgeStoreLimits:
    return KnowledgeStoreLimits.model_validate(
        {
            "sqlite_policy": TEST_SQLITE_POLICY,
            "busy_timeout_ms": 2_000,
            "max_records_per_transaction": 10,
            "max_read_records": 100,
            "max_read_connections": 2,
            "max_write_connections": 2,
        }
    )


def stored(payload: Any, record_id: str) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=record_id,
        version_id=f"{record_id}-v1",
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=KnowledgeLifecycleState.ACTIVE,
        review=ReviewDecision(state=ReviewState.APPROVED, reviewed_by="user", reviewed_at=NOW),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def seed_asset(
    store: KnowledgeStore,
    asset_id: str,
    *,
    status: AssertionStatus = AssertionStatus.USER_APPROVED,
    editor_use: RightsDecision = RightsDecision.GRANTED,
    withdrawn: bool = False,
) -> None:
    claim = ReferenceAssertion(
        assertion_id=f"{asset_id}-claim",
        subject_id=asset_id,
        predicate="depicts",
        object_or_value="subject",
        source_document_id="source-1",
        selector="whole-image",
        publisher_id="publisher-1",
        authority_tier="user",
        extraction_activity_id="activity-1",
        asserted_by="user",
        status=status,
        version_id=f"{asset_id}-claim-v1",
        sha256="a" * 64,
        withdrawn=withdrawn,
    )
    policy = RightsPolicy(
        policy_id=f"{asset_id}-rights",
        version_id=f"{asset_id}-rights-v1",
        permissions={RightsAction.USE_AS_EDITOR_INPUT: editor_use},
    )
    asset = ReferenceAsset(
        asset_id=asset_id,
        version_id=f"{asset_id}-v1",
        sha256=hashlib.sha256(asset_id.encode()).hexdigest(),
        content_type="image/png",
        roles=(ReferenceRole.ILLUSTRATION,),
        assertion_ids=(claim.assertion_id,),
        rights_policy_id=policy.policy_id,
    )
    # The active graph is validated per batch, so the asset and its links go in together.
    records = (
        stored(
            PublisherPayload(publisher_id="publisher-1", name="Publisher", authority_tier="user"),
            "publisher-1",
        ),
        stored(
            SourceDocumentPayload(
                source_document_id="source-1",
                title="Source",
                publisher_id="publisher-1",
                asset_id=asset_id,
                source_locator="urn:example:source-1",
                selector="whole-image",
            ),
            "source-1",
        ),
        stored(
            ProvenanceActivityPayload(
                activity_id="activity-1",
                activity_type="curation",
                agent_id="user",
                method="manual review",
            ),
            "activity-1",
        ),
        stored(
            ApplicabilityPayload(
                applicability_id=f"{asset_id}-applicability",
                subject_id=asset_id,
                facets={"domain": FacetValue(state=FacetState.KNOWN, value="pilot")},
            ),
            f"{asset_id}-applicability",
        ),
        stored(
            TransferPolicyPayload(
                transfer_policy_id=f"{asset_id}-transfer",
                subject_id=asset_id,
                transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
            ),
            f"{asset_id}-transfer",
        ),
        stored(RightsPolicyPayload(rights_policy=policy), policy.policy_id),
        stored(AssertionPayload(assertion=claim), claim.assertion_id),
        stored(
            AssetPayload(
                asset=asset,
                bundle_path="assets/a.png",
                applicability_id=f"{asset_id}-applicability",
                transfer_policy_id=f"{asset_id}-transfer",
            ),
            asset_id,
        ),
    )
    store.create_versions(
        records,
        actor_id="curator-1",
        idempotency_key=f"seed-{asset_id}",
        expected_heads={item.record_id: None for item in records},
    )


def new_store(project_root: Path, project_tmp: Path) -> KnowledgeStore:
    return KnowledgeStore(
        project_root, project_tmp / "knowledge.sqlite3", project_tmp / "blobs", store_limits()
    )


def test_asset_facts_accept_an_active_user_approved_editor_granted_asset(
    project_root: Path, project_tmp: Path
) -> None:
    store = new_store(project_root, project_tmp)
    seed_asset(store, "asset-ok")
    facts = pf.asset_facts(store, "asset-ok")
    assert facts == pf.AssetFacts(True, (), None)


@pytest.mark.parametrize(
    ("kwargs", "problem"),
    [
        ({"status": AssertionStatus.UNVERIFIED}, "asset_not_user_approved"),
        ({"status": AssertionStatus.OFFICIAL}, "asset_not_user_approved"),
        ({"withdrawn": True}, "asset_not_user_approved"),
        ({"editor_use": RightsDecision.DENIED}, "editor_use_not_granted"),
        ({"editor_use": RightsDecision.UNKNOWN}, "editor_use_not_granted"),
    ],
)
def test_asset_facts_name_every_reason_an_asset_is_not_usable(
    project_root: Path, project_tmp: Path, kwargs: dict[str, Any], problem: str
) -> None:
    store = new_store(project_root, project_tmp)
    seed_asset(store, "asset-bad", **kwargs)
    facts = pf.asset_facts(store, "asset-bad")
    assert not facts.usable
    assert facts.problems == (problem,)


def test_asset_facts_for_an_unknown_asset(project_root: Path, project_tmp: Path) -> None:
    store = new_store(project_root, project_tmp)
    assert pf.asset_facts(store, "asset-absent") == pf.AssetFacts(False, ("asset_not_found",), None)


def test_scratch_store_leaves_the_source_untouched_and_removes_its_copy(
    project_root: Path, project_tmp: Path
) -> None:
    live = project_tmp / "live"
    live.mkdir()
    store = KnowledgeStore(live, live / "knowledge.sqlite3", live / "blobs", store_limits())
    seed_asset(store, "asset-ok")
    source = live / "knowledge.sqlite3"
    before = (source.read_bytes(), source.stat().st_mtime_ns)
    wal = live / "knowledge.sqlite3-wal"
    wal_before = (wal.read_bytes(), wal.stat().st_mtime_ns) if wal.exists() else None
    scratch = project_tmp / "scratch"
    with pf.scratch_store(source, scratch, store_limits()) as copy:
        assert copy.database_path.parent.parent == scratch
        assert copy.database_path != source
        assert pf.asset_facts(copy, "asset-ok").usable
        copy_dir = copy.database_path.parent
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    if wal_before is not None:
        assert (wal.read_bytes(), wal.stat().st_mtime_ns) == wal_before
    assert not copy_dir.exists()
    assert list(scratch.iterdir()) == []


def test_scratch_copy_is_removed_when_the_body_raises(
    project_root: Path, project_tmp: Path
) -> None:
    live = project_tmp / "live"
    live.mkdir()
    KnowledgeStore(live, live / "knowledge.sqlite3", live / "blobs", store_limits())
    scratch = project_tmp / "scratch"
    with (
        pytest.raises(RuntimeError, match="boom"),
        pf.scratch_store(live / "knowledge.sqlite3", scratch, store_limits()),
    ):
        raise RuntimeError("boom")
    assert list(scratch.iterdir()) == []


def test_scratch_store_refuses_a_missing_source_and_leaves_no_copy(project_tmp: Path) -> None:
    scratch = project_tmp / "scratch"
    with (
        pytest.raises(OSError),
        pf.scratch_store(project_tmp / "absent.sqlite3", scratch, store_limits()),
    ):
        pass
    assert list(scratch.iterdir()) == []


def test_repo_shipped_example_config_loads() -> None:
    path = (
        Path(__file__).resolve().parents[2] / "configs" / "evaluation" / "r3-preflight.example.yaml"
    )
    loaded = pf.load_config(path)
    assert loaded.allowed_prompt_reasons == ("preservation_proven",)
    assert Path(loaded.scratch_dir).parts[0] == ".tmp"
