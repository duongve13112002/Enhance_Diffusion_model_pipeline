"""CPU tests for the one-job preflight gate (``scripts/r3_e2e/preflight_check.py``).

Tiny synthetic records in a temporary directory, a tiny real ``KnowledgeStore`` for the asset
facts, no model, GPU, network or ``runs/`` read. The ``REAL_*`` constants copy only the fields of
the 2026-10-17 haiku-gen ``req-gen-07`` record that the gate reads.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from image_correction.claude_settings import ClaudePrimaryVlmArm
from image_correction.generation_references import AllocationOutcome, reference_trim_record
from image_correction.generation_verifier_route import VerifierJobRecord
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
from image_correction.paths import ProjectPaths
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
from tests.unit.claude_fixtures import escalation_budget

NOW = datetime(2026, 9, 19, 10, 0, tzinfo=UTC)
ORIGINAL = "5aa87187776a4cb260cda974a8db5d579111183d4e8167c15a358bc17cb5686a"
ENHANCED = "e" * 64
PROFILE_SHA = "c24e210defd28dfaef937d053fd4efd75dce9ac54324cf25635c3ea691d75e95"
ASSET_A = "asset-7775f4b6cd75a643"
ASSET_B = "asset-b88ca3c4eb527c18"

CONFIG_TEXT = """\
allowed_prompt_reasons: [preservation_proven]
allowed_fallback_reasons: [candidate_ledger_structured_incomplete]
plan_file_name: plan.json
require_enhancement: true
edit_not_applicable_checks: [references, prompt]
arm_file_name: vlm-arm.json
environment_file_name: environment.json
arm_file_search_depth: 3
max_record_bytes: 1048576
job_verifier_path: [record, verifier]
route_a_accepted_outcomes: [picked, picked_none, pick_ambiguous, pool_empty]
route_a_min_bound_keywords: 0
store_copy_retries: 2
expected_concepts: []
zero_reference_allowed_reasons: []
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
                "send_references": False,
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
        "job_id": "gen-19dd06b563904903b9ab367d",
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
    record["retrieval"]["status"] = "references"
    record["prompt"]["generator_prompt_sha256"] = ENHANCED
    record["prompt"]["enhanced_prompt_sha256"] = ENHANCED
    record["prompt"]["send_references"] = True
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
    environment: bool | None = None,
) -> Path:
    """`arm` writes the arm file and `environment.json`; `environment` alone (the job-record
    path) writes only the run profile digest."""

    job_dir = root / "arms" / "haiku-gen" / "req-gen-07"
    write_json(job_dir / "job.json", job)
    write_json(job_dir / "terminal.json", terminal)
    arm_dir = root / "arms" / "haiku-gen"
    if arm:
        write_json(
            arm_dir / "vlm-arm.json",
            {"roles": [{"role": "verification", "provider": provider, "model": model}]},
        )
    if arm if environment is None else environment:
        write_json(arm_dir / "environment.json", {"config_file_sha256": PROFILE_SHA})
    return job_dir


def config(**changes: Any) -> pf.PreflightConfig:
    import yaml

    values = yaml.safe_load(CONFIG_TEXT)
    values.update(changes)
    return pf.PreflightConfig.model_validate(values)


PROFILE = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b")


SUMMARY = pf.StoreSummary(records=10, approved_assets=3, complete=True)


def usable(
    *asset_ids: str, absent: tuple[str, ...] = (), summary: pf.StoreSummary = SUMMARY
) -> Any:
    """A lookup: listed assets are usable, `absent` ones are not in the store, others unusable."""

    def lookup(requested: Any) -> pf.StoreFacts:
        return pf.StoreFacts(
            {
                item: pf.AssetFacts(item in asset_ids, () if item in asset_ids else ("x",), None)
                for item in requested
                if item not in absent
            },
            summary,
        )

    return lookup


def trimmed(
    sent: list[str], dropped: list[tuple[str, str]], *, limit: int | None = 4
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A good job and terminal whose trim sent `sent` and dropped `(asset, outcome)` pairs."""

    job = good_job()
    # `reference_trim_record` reads three attributes of an allocation; a namespace stands in.
    allocations: list[Any] = [
        SimpleNamespace(keyword_id="G2", reference_asset_id=asset, outcome=outcome)
        for asset, outcome in dropped
    ]
    trim = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=limit, sent=sent, allocations=allocations
    )
    job["record"]["retrieval"]["reference_trim"] = trim
    job["record"]["retrieval"]["references"] = len(sent)
    return job, good_terminal(job)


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
        "arm_window": "pass",
        "route_a": "not_applicable",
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
    # The same record also fails the prompt check (a fallback record with no `caps` field);
    # the other checks are reported, not hidden.
    assert ("prompt", "field_missing") in codes(verdict)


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


def test_partial_delivery_fails_and_names_the_missing_assets(tmp_path: Path) -> None:
    # F2 regression: one reference sent, a second usable one dropped (rights expiring) used to
    # PASS because the lookup was skipped whenever anything was sent.
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_rights_expiring")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_B))
    assert ("references", "references_partial") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["missing_asset_ids"] == [ASSET_B]


def test_a_dropped_asset_that_was_also_sent_for_another_keyword_is_not_missing(
    tmp_path: Path,
) -> None:
    job, terminal = trimmed([ASSET_A], [(ASSET_A, "dropped_binding_conflict")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A))
    assert verdict["checks"]["references"]["status"] == "pass"


def test_partial_delivery_with_an_unusable_dropped_asset_passes(tmp_path: Path) -> None:
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_not_editor_input")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable())
    assert verdict["checks"]["references"]["status"] == "pass"


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"absent": (ASSET_B,)}, "asset_not_in_store"),
        ({"summary": pf.StoreSummary(0, 0, True)}, "store_empty"),
        ({"summary": pf.StoreSummary(5, 0, True)}, "store_has_no_approved_assets"),
        ({"summary": pf.StoreSummary(5, 0, False)}, "store_scan_incomplete"),
    ],
)
def test_a_store_that_cannot_explain_a_drop_fails(
    tmp_path: Path, kwargs: dict[str, Any], code: str
) -> None:
    # F3 regression: an unknown asset, an empty copy and a copy without approved assets used to
    # read as "not usable" and PASS.
    job, terminal = trimmed([], [(ASSET_B, "dropped_rights_expiring")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A, **kwargs))
    assert ("references", code) in codes(verdict)


def test_a_store_scan_that_hit_its_limit_still_passes_when_it_found_approved_assets(
    tmp_path: Path,
) -> None:
    job, terminal = trimmed([], [(ASSET_B, "dropped_not_editor_input")])
    lookup = usable(summary=pf.StoreSummary(100, 2, False))
    assert run(make_tree(tmp_path, job, terminal), lookup=lookup)["verdict"] == "PASS"


def test_a_lookup_that_names_the_asset_not_found_is_an_unknown_asset(tmp_path: Path) -> None:
    job, terminal = trimmed([], [(ASSET_B, "dropped_rights_expiring")])

    def lookup(requested: Any) -> pf.StoreFacts:
        facts = {item: pf.AssetFacts(False, ("asset_not_found",), None) for item in requested}
        return pf.StoreFacts(facts, SUMMARY)

    verdict = run(make_tree(tmp_path, job, terminal), lookup=lookup)
    assert ("references", "asset_not_in_store") in codes(verdict)


def test_an_unstable_store_copy_has_its_own_code(tmp_path: Path) -> None:
    def unstable(_: Any) -> Any:
        raise pf.StoreCopyUnstableError("changed")

    verdict = run(make_tree(tmp_path, real_job(), real_terminal()), lookup=unstable)
    assert ("references", "store_copy_unstable") in codes(verdict)


def test_drop_table_covers_exactly_the_pipeline_outcomes() -> None:
    # F4: a pipeline outcome without a class must be noticed here, not pass in production.
    emitted = set(get_args(AllocationOutcome)) - {"sent"}
    assert set(pf.DROP_OUTCOMES) == emitted
    assert set(pf.DROP_OUTCOMES.values()) == {pf.LOSS, pf.DELIBERATE}
    deliberate = {name for name, kind in pf.DROP_OUTCOMES.items() if kind == pf.DELIBERATE}
    assert set(pf.DELIBERATE_PROOFS) == deliberate


@pytest.mark.parametrize(
    "outcome", sorted(name for name, kind in pf.DROP_OUTCOMES.items() if kind == pf.LOSS)
)
def test_every_loss_outcome_of_a_usable_asset_fails(tmp_path: Path, outcome: str) -> None:
    job, terminal = trimmed([], [(ASSET_A, outcome)])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A))
    assert ("references", "references_missing") in codes(verdict)
    # The same loss on an asset the store proves unusable is explained.
    assert run(make_tree(tmp_path / "x", job, terminal), lookup=usable())["verdict"] == "PASS"


def test_an_outcome_outside_the_table_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = {name: kind for name, kind in pf.DROP_OUTCOMES.items() if name != "dropped_by_cap"}
    monkeypatch.setattr(pf, "DROP_OUTCOMES", table)
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_by_cap")], limit=1)
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable())
    assert ("references", "drop_outcome_unknown") in codes(verdict)


def with_record(job: dict[str, Any], **fields: Any) -> dict[str, Any]:
    job["record"].update(fields)
    return job


def verification(*verdicts: str) -> dict[str, Any]:
    return {"status": "verified", "verdicts": {f"R{i}": v for i, v in enumerate(verdicts, 1)}}


@pytest.mark.parametrize(
    ("outcome", "sent", "limit", "fields", "proven"),
    [
        ("dropped_by_cap", [ASSET_A], 1, {}, True),
        ("dropped_by_cap", [ASSET_A], 4, {}, False),
        ("dropped_by_cap", [ASSET_A], None, {}, False),
        ("dropped_by_keyword_limit", [ASSET_A], 4, {}, True),
        ("dropped_by_keyword_limit", [], 4, {}, False),
        ("dropped_cloud_destination", [], 4, {"generator_route": "cloud"}, True),
        ("dropped_cloud_destination", [], 4, {"generator_route": "self_hosted"}, False),
        (
            "dropped_reference_conflict",
            [],
            4,
            {"reference_verification": verification("drop_conflict")},
            True,
        ),
        (
            "dropped_reference_conflict",
            [],
            4,
            {"reference_verification": verification("keep")},
            False,
        ),
        ("dropped_reference_conflict", [], 4, {}, False),
        (
            "dropped_reference_off_concept",
            [],
            4,
            {"reference_verification": verification("drop_off_concept")},
            True,
        ),
        (
            "dropped_reference_off_concept",
            [],
            4,
            {"reference_verification": verification("drop_conflict")},
            False,
        ),
    ],
)
def test_a_deliberate_drop_passes_only_with_its_recorded_reason(
    tmp_path: Path,
    outcome: str,
    sent: list[str],
    limit: int | None,
    fields: dict[str, Any],
    proven: bool,
) -> None:
    job, terminal = trimmed(sent, [(ASSET_B, outcome)], limit=limit)
    with_record(job, **fields)
    # A deliberate drop is never looked up; a lookup would read it as a usable loss and fail.
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_B))
    if proven:
        assert verdict["checks"]["references"]["status"] == "pass"
    else:
        assert ("references", "drop_reason_unproven") in codes(verdict)


def test_a_verdict_count_below_the_dropped_assets_is_unproven(tmp_path: Path) -> None:
    dropped = [(ASSET_A, "dropped_reference_conflict"), (ASSET_B, "dropped_reference_conflict")]
    job, terminal = trimmed([], dropped)
    with_record(job, reference_verification=verification("drop_conflict"))
    verdict = run(make_tree(tmp_path / "short", job, terminal))
    assert ("references", "drop_reason_unproven") in codes(verdict)
    with_record(job, reference_verification=verification("drop_conflict", "drop_conflict"))
    assert run(make_tree(tmp_path / "full", job, terminal))["checks"]["references"]["status"] == (
        "pass"
    )


def test_a_concept_excluded_drop_has_no_recorded_reason_today(tmp_path: Path) -> None:
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_concept_excluded")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable())
    assert ("references", "drop_reason_unrecorded") in codes(verdict)


@pytest.mark.parametrize(
    ("row", "proven"),
    [
        ({"reason": "named", "chosen": "leaf", "tags": ["leaf", "bare"], "kept": 1}, True),
        ({"reason": "most_references", "chosen": "bare", "tags": ["bare"], "kept": 2}, True),
        ({"reason": "tie_highest_ranked", "chosen": "leaf", "tags": [], "kept": 1}, True),
        ({"reason": "tie_dropped", "chosen": None, "tags": [], "kept": 0}, False),
        ({"reason": "all_negated", "chosen": None, "tags": [], "kept": 0}, False),
        ({"reason": "named", "chosen": "leaf", "tags": [], "kept": 0}, False),
        ({"reason": "named", "chosen": "leaf", "tags": [], "kept": True}, False),
        ({"reason": "unknown_reason", "chosen": "leaf", "tags": [], "kept": 1}, False),
        (None, False),
    ],
)
def test_a_not_selected_variant_passes_only_when_the_record_shows_a_kept_variant(
    tmp_path: Path, row: dict[str, Any] | None, proven: bool
) -> None:
    # Decision 357 (E1b): `dropped_variant_not_selected` is deliberate, proven by the keyword's
    # recorded variant decision (keyword `G2` in the `trimmed` fixture).
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_variant_not_selected")])
    if row is not None:
        job["record"]["retrieval"]["variants"] = {"G2": row}
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_B))
    if proven:
        assert verdict["checks"]["references"]["status"] == "pass"
    else:
        assert ("references", "drop_reason_unproven") in codes(verdict)


def test_a_variant_row_of_another_keyword_proves_nothing(tmp_path: Path) -> None:
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_variant_not_selected")])
    job["record"]["retrieval"]["variants"] = {
        "OTHER": {"reason": "named", "chosen": "leaf", "tags": [], "kept": 1}
    }
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_B))
    assert ("references", "drop_reason_unproven") in codes(verdict)


def test_an_ambiguous_variant_drop_is_a_loss_even_beside_a_variants_row(tmp_path: Path) -> None:
    job, terminal = trimmed([], [(ASSET_B, "dropped_variant_ambiguous")])
    job["record"]["retrieval"]["variants"] = {
        "G2": {"reason": "tie_dropped", "chosen": None, "tags": [], "kept": 0}
    }
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_B))
    assert ("references", "references_missing") in codes(verdict)


def test_the_chosen_variant_reasons_are_the_selectors_non_ambiguous_ones() -> None:
    from typing import get_args

    from image_correction.variant_selection import AMBIGUOUS_REASONS, VariantReason

    chosen = set(get_args(VariantReason)) - AMBIGUOUS_REASONS - {"no_variants"}
    assert set(pf.VARIANT_CHOSEN_REASONS) == chosen


def test_concept_count_alone_never_proves_that_no_asset_was_found(tmp_path: Path) -> None:
    # F5: `merged_vlm.retrieval.sent` counts concepts, not assets (the 2026-10-17 req-gen-03
    # shape: 5 concepts, an empty trim). The asset count is unavailable -> FAIL, never PASS.
    job, terminal = trimmed([], [])
    job["record"]["merged_vlm"] = {"failure": None, "retrieval": {"sent": 5, "status": "ok"}}
    verdict = run(make_tree(tmp_path, job, terminal))
    assert ("references", "asset_count_unavailable") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["concepts"] == 5


@pytest.mark.parametrize(
    "merged",
    [
        None,
        {"failure": None},
        {"failure": None, "retrieval": {"sent": 0, "status": "unavailable"}},
        {"failure": None, "retrieval": {"status": "ok"}},
    ],
)
def test_an_unprovable_asset_count_fails_closed(tmp_path: Path, merged: Any) -> None:
    job, terminal = trimmed([], [])
    if merged is None:
        del job["record"]["merged_vlm"]
    else:
        job["record"]["merged_vlm"] = merged
    assert run(make_tree(tmp_path, job, terminal))["checks"]["references"]["status"] == "fail"


def test_expected_concepts_are_matched_only_when_the_record_names_them(tmp_path: Path) -> None:
    # The smoke job's concept ids are a configured value; an unmatched one FAILs.
    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_not_editor_input")])
    job_dir = make_tree(tmp_path, job, terminal)
    assert run(job_dir, lookup=usable())["checks"]["references"]["status"] == "pass"
    matched = run(job_dir, cfg=config(expected_concepts=["G2"]), lookup=usable())
    assert matched["checks"]["references"]["status"] == "pass"
    verdict = run(job_dir, cfg=config(expected_concepts=["G2", "G9"]), lookup=usable())
    assert ("references", "expected_concept_unmatched") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["unmatched"] == ["G9"]


def test_an_expected_concept_with_nothing_dropped_is_unmatched(tmp_path: Path) -> None:
    # A sent reference carries no concept id in the record, so it cannot prove a concept.
    job, terminal = trimmed([ASSET_A], [])
    job_dir = make_tree(tmp_path, job, terminal)
    assert run(job_dir)["checks"]["references"]["status"] == "pass"
    verdict = run(job_dir, cfg=config(expected_concepts=["G1"]))
    assert ("references", "expected_concept_unmatched") in codes(verdict)
    # Also when the retrieval returned no concept at all.
    job, terminal = trimmed([], [])
    job["record"]["merged_vlm"] = {"failure": None, "retrieval": {"sent": 0, "status": "ok"}}
    job_dir = make_tree(tmp_path / "zero", job, terminal)
    assert run(job_dir)["checks"]["references"]["status"] == "pass"
    assert ("references", "expected_concept_unmatched") in codes(
        run(job_dir, cfg=config(expected_concepts=["G1"]))
    )


def test_a_loss_is_reported_before_an_unmatched_concept(tmp_path: Path) -> None:
    job, terminal = trimmed([], [(ASSET_B, "dropped_rights_expiring")])
    verdict = run(
        make_tree(tmp_path, job, terminal),
        cfg=config(expected_concepts=["G9"]),
        lookup=usable(ASSET_B),
    )
    assert ("references", "references_missing") in codes(verdict)


def test_no_concept_and_nothing_dropped_is_proven_without_assets(tmp_path: Path) -> None:
    job, terminal = trimmed([], [])
    job["record"]["merged_vlm"] = {"failure": None, "retrieval": {"sent": 0, "status": "ok"}}
    assert run(make_tree(tmp_path, job, terminal))["checks"]["references"]["status"] == "pass"


AUTO_PROFILE = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", retrieval_mode="auto")
ALL_ZERO_REASONS = ["no_concept_matched", "all_references_dropped"]


def zero_concept_job() -> tuple[dict[str, Any], dict[str, Any]]:
    job, terminal = trimmed([], [])
    job["record"]["merged_vlm"] = {"failure": None, "retrieval": {"sent": 0, "status": "ok"}}
    return job, terminal


def test_s25_the_gen_vn_02_record_is_refused_whatever_reasons_are_allowed(tmp_path: Path) -> None:
    # The 2026-10-29 smoke: retrieval skipped on an untrusted ledger, references 0. A skipped
    # retrieval is a pipeline defect, never an allowed reason (decisions 531, 532).
    job = real_job()
    job["record"]["retrieval"] = {"reason": "ledger_untrusted", "status": "skipped"}
    job_dir = make_tree(tmp_path, job, real_terminal())
    for allowed in ([], ALL_ZERO_REASONS):
        verdict = run(
            job_dir,
            cfg=config(zero_reference_allowed_reasons=allowed),
            profile=AUTO_PROFILE,
        )
        assert ("references", "retrieval_skipped") in codes(verdict)
        assert verdict["verdict"] == "FAIL"


def test_s25_zero_references_with_retrieval_on_need_an_allowed_reason(tmp_path: Path) -> None:
    job, terminal = zero_concept_job()
    job_dir = make_tree(tmp_path, job, terminal)
    # Retrieval off or undeclared in the profile: references are not enabled, nothing changes.
    assert run(job_dir)["checks"]["references"]["status"] == "pass"
    off = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", retrieval_mode="off")
    assert run(job_dir, profile=off)["checks"]["references"]["status"] == "pass"
    refused = run(job_dir, profile=AUTO_PROFILE, cfg=config(zero_reference_allowed_reasons=[]))
    assert ("references", "references_zero") in codes(refused)
    detail = refused["checks"]["references"]["detail"]
    assert detail["zero_reason"] == "no_concept_matched" and detail["allowed_reasons"] == []
    other = run(
        job_dir,
        profile=AUTO_PROFILE,
        cfg=config(zero_reference_allowed_reasons=["all_references_dropped"]),
    )
    assert ("references", "references_zero") in codes(other)
    allowed = run(
        job_dir,
        profile=AUTO_PROFILE,
        cfg=config(zero_reference_allowed_reasons=["no_concept_matched"]),
    )
    assert allowed["checks"]["references"]["status"] == "pass"
    assert allowed["checks"]["references"]["detail"]["zero_reason"] == "no_concept_matched"


def test_s25_all_dropped_is_its_own_reason_and_a_sent_reference_is_untouched(
    tmp_path: Path,
) -> None:
    job, terminal = trimmed([], [(ASSET_B, "dropped_not_editor_input")])
    job_dir = make_tree(tmp_path / "dropped", job, terminal)
    only_concept = config(zero_reference_allowed_reasons=["no_concept_matched"])
    verdict = run(job_dir, profile=AUTO_PROFILE, cfg=only_concept)
    assert ("references", "references_zero") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["zero_reason"] == "all_references_dropped"
    both = config(zero_reference_allowed_reasons=ALL_ZERO_REASONS)
    assert run(job_dir, profile=AUTO_PROFILE, cfg=both)["checks"]["references"]["status"] == "pass"
    sent, sent_terminal = trimmed([ASSET_A], [])
    sent_dir = make_tree(tmp_path / "sent", sent, sent_terminal)
    clean = run(sent_dir, profile=AUTO_PROFILE, cfg=config(zero_reference_allowed_reasons=[]))
    assert clean["checks"]["references"]["status"] == "pass"


def test_s25_unproven_zero_reason_is_refused_even_when_listed(tmp_path: Path) -> None:
    # No merged record and no drops: the premise cannot be proven, so the core already FAILs.
    job, terminal = trimmed([], [])
    job["record"].pop("merged_vlm")
    verdict = run(
        make_tree(tmp_path, job, terminal),
        profile=AUTO_PROFILE,
        cfg=config(zero_reference_allowed_reasons=ALL_ZERO_REASONS),
    )
    assert ("references", "asset_count_unavailable") in codes(verdict)


def test_s25_the_wrapper_refuses_a_record_that_names_no_reason_even_if_the_core_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Defence in depth: should the core ever pass a skipped retrieval, no listed reason admits it.
    monkeypatch.setattr(
        pf, "_check_references_core", lambda *args, **kwargs: {"references_sent": 0}
    )
    job = {"record": {"retrieval": {"status": "skipped", "reason": "ledger_untrusted"}}}
    with pytest.raises(pf._CheckError) as refused:
        pf.check_references(
            job,
            {},
            SimpleNamespace(),  # type: ignore[arg-type]
            [],
            retrieval_mode="auto",
            zero_reference_allowed_reasons=ALL_ZERO_REASONS,
        )
    assert refused.value.code == "references_zero"
    assert refused.value.detail["zero_reason"] is None


@pytest.mark.parametrize(
    "sent",
    [None, True, -1, "1", 1.0, [1]],
    ids=["missing", "bool", "negative", "str", "float", "list"],
)
def test_s25_the_wrapper_counts_only_a_positive_integer_as_sent(
    monkeypatch: pytest.MonkeyPatch, sent: Any
) -> None:
    # A job that proves the zero-concept reason must still be refused when the count itself is odd.
    detail = {} if sent is None else {"references_sent": sent}
    monkeypatch.setattr(pf, "_check_references_core", lambda *args, **kwargs: detail)
    job = {"record": {"merged_vlm": {"retrieval": {"status": "ok", "sent": 0}}, "retrieval": {}}}
    with pytest.raises(pf._CheckError) as refused:
        pf.check_references(
            job,
            {},
            SimpleNamespace(),  # type: ignore[arg-type]
            [],
            retrieval_mode="auto",
            zero_reference_allowed_reasons=ALL_ZERO_REASONS,
        )
    assert refused.value.code == "references_zero" and refused.value.detail["zero_reason"] is None
    # Retrieval off: the check is unchanged, whatever the count.
    lookup: Any = SimpleNamespace()
    assert pf.check_references(job, {}, lookup, [], retrieval_mode="off") == detail


def test_s25_the_wrapper_passes_a_positive_count_and_a_proven_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lookup: Any = SimpleNamespace()
    job = {"record": {"merged_vlm": {"retrieval": {"status": "ok", "sent": 0}}, "retrieval": {}}}
    for sent, expected in (
        (2, {"references_sent": 2}),
        (0, {"references_sent": 0, "zero_reason": "no_concept_matched"}),
    ):
        monkeypatch.setattr(
            pf, "_check_references_core", lambda *args, _s=sent, **kwargs: {"references_sent": _s}
        )
        result = pf.check_references(
            job,
            {},
            lookup,
            [],
            retrieval_mode="auto",
            zero_reference_allowed_reasons=["no_concept_matched"],
        )
        assert result == expected


def test_s25_zero_reference_reasons_are_a_required_known_list() -> None:
    import yaml

    base = yaml.safe_load(CONFIG_TEXT)
    del base["zero_reference_allowed_reasons"]
    with pytest.raises(ValueError, match="zero_reference_allowed_reasons"):
        pf.PreflightConfig.model_validate(base)
    for bad in (["reason_unrecorded"], ["no_concept_matched", "no_concept_matched"], ["x"], [1]):
        with pytest.raises(ValueError):
            pf.PreflightConfig.model_validate({**base, "zero_reference_allowed_reasons": bad})
    for good in ([], ["no_concept_matched"], ALL_ZERO_REASONS):
        assert pf.PreflightConfig.model_validate({**base, "zero_reference_allowed_reasons": good})


def test_s25_the_committed_example_config_lists_its_reasons_and_the_profile_mode_is_read() -> None:
    loaded = pf.load_config(Path("configs/evaluation/r3-preflight.example.yaml"))
    assert loaded.zero_reference_allowed_reasons == ("no_concept_matched",)
    view, _ = pf.load_profile(Path.cwd(), "configs/evaluation/r3-gen-8gb.example.yaml")
    assert view.retrieval_mode == "off"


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


def test_a_fallback_never_passes_on_the_accepted_reason_allowlist(tmp_path: Path) -> None:
    # `allowed_prompt_reasons` admits an accepted rewrite only; a fallback is judged by
    # `allowed_fallback_reasons`, which does not hold this reason.
    job = real_job()
    job["record"]["prompt"]["lineage"]["reason"] = "preservation_proven"
    verdict = run(make_tree(tmp_path, job, real_terminal()))
    assert ("prompt", "prompt_fallback_reason_not_allowed") in codes(verdict)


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
    assert ("prompt", "field_missing") in codes(run(job_dir))
    assert (
        run(job_dir, cfg=config(require_enhancement=False))["checks"]["prompt"]["status"] == "pass"
    )


def test_verifier_route_mismatch_is_named(tmp_path: Path) -> None:
    job = good_job()
    job_dir = make_tree(tmp_path, job, good_terminal(job), provider="claude-api", model="x")
    assert ("verifier", "verifier_route_mismatch") in codes(run(job_dir))
    assert ("verifier", "verifier_route_mismatch") in codes(
        run(job_dir, profile=pf.ProfileView(PROFILE_SHA, "claude", "claude-haiku-5-5"))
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
    other = pf.ProfileView("0" * 64, "local", "qwen35-2b")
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


def test_no_candidate_fails_the_verifier_check(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["generation"]["produced"] = 0
    job["record"]["timeline"] = []
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert ("verifier", "no_candidates") in codes(verdict)
    assert verdict["verdict"] == "FAIL"


def test_missing_candidate_count_fails_closed(tmp_path: Path) -> None:
    job = good_job()
    del job["record"]["generation"]
    assert ("verifier", "field_missing") in codes(run(make_tree(tmp_path, job, good_terminal(job))))


def verifier_block(
    provider: str,
    model: str,
    *,
    route: str = "local",
    dispatched: Any = 2,
    ok: Any = 2,
    ledger: int | None = 2,
) -> dict[str, Any]:
    """The block T3 really writes: `VerifierJobRecord.as_record()`, not a hand-written copy (a
    hand-written local block once hid the null `arm_id`)."""

    cloud = route == "primary_cloud"
    return VerifierJobRecord(
        provider,
        model,
        route,
        arm_id=ARM_ID if cloud else None,
        window_decision=WINDOW if cloud else None,
        calls_dispatched=dispatched,
        calls_ok=ok,
        ledger_calls=ledger,
    ).as_record()


ARM_ID = "haiku-gen"
WINDOW = "439"
ARM = pf.ArmView(ARM_ID, WINDOW, frozenset({("generate", ORIGINAL)}))
CLOUD_PROFILE = pf.ProfileView(PROFILE_SHA, "claude", "claude-haiku-5-5", ARM)


def test_claude_verifier_without_an_attributed_count_fails(tmp_path: Path) -> None:
    # F7: the ledger's per-job count covers every escalation call (the merged-VLM Haiku call
    # too), so it never proves a verifier call; a count of 1 used to pass.
    job = good_job()
    profile = pf.ProfileView(PROFILE_SHA, "claude", "claude-haiku-5-5")
    terminal = good_terminal(job)
    terminal["claude_job_escalation"] = {"status": "ok", "counts": {"job_consumed_or_held": 1}}
    job_dir = make_tree(tmp_path, job, terminal, provider="claude-api", model="claude-haiku-5-5")
    assert ("verifier", "verifier_calls_unattributed") in codes(run(job_dir, profile=profile))


def test_cloud_verifier_block_needs_a_dispatch_per_candidate_and_one_success(
    tmp_path: Path,
) -> None:
    job = good_job()  # two candidates
    block = verifier_block("claude-api", "claude-haiku-5-5", route="primary_cloud")
    job["record"]["verifier"] = block
    # No arm file: the job record carries the identity, `environment.json` the run profile.
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    verdict = run(job_dir, profile=CLOUD_PROFILE)
    assert verdict["checks"]["verifier"]["status"] == "pass"
    detail = verdict["checks"]["verifier"]["detail"]
    assert detail["identity_source"] == "job_record"
    assert detail["route"] == "primary_cloud"
    for changes, reason in (
        ({"dispatched": 1, "ok": 1}, "dispatched_below_candidates"),
        ({"dispatched": 2, "ok": 0}, "no_successful_call"),
    ):
        job["record"]["verifier"] = verifier_block(
            "claude-api", "claude-haiku-5-5", route="primary_cloud", **changes
        )
        write_json(job_dir / "job.json", job)
        verdict = run(job_dir, profile=CLOUD_PROFILE)
        assert ("verifier", "verifier_not_called") in codes(verdict)
        assert verdict["checks"]["verifier"]["detail"]["reason"] == reason
    # More dispatches than candidates (a repair) with one success passes.
    job["record"]["verifier"] = verifier_block(
        "claude-api", "claude-haiku-5-5", route="primary_cloud", dispatched=3, ok=1
    )
    write_json(job_dir / "job.json", job)
    assert run(job_dir, profile=CLOUD_PROFILE)["checks"]["verifier"]["status"] == "pass"


def test_job_block_identity_is_checked_against_the_profile(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["verifier"] = verifier_block("qwen", "qwen35-2b", route="local")
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    assert ("verifier", "verifier_route_mismatch") in codes(run(job_dir, profile=CLOUD_PROFILE))
    job["record"]["verifier"] = verifier_block("claude-api", "other-model", route="primary_cloud")
    write_json(job_dir / "job.json", job)
    assert ("verifier", "verifier_route_mismatch") in codes(run(job_dir, profile=CLOUD_PROFILE))


def test_local_job_block_still_needs_the_verification_stage(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["verifier"] = verifier_block("qwen", "qwen35-2b")
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    assert run(job_dir)["checks"]["verifier"]["status"] == "pass"
    job["record"]["timeline"] = [job["record"]["timeline"][0]]
    write_json(job_dir / "job.json", job)
    assert ("verifier", "verifier_not_called") in codes(run(job_dir))


def test_a_cloud_provider_claiming_the_local_route_cannot_pass(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["verifier"] = verifier_block("claude-api", "claude-haiku-5-5", route="local")
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    assert ("verifier", "field_inconsistent") in codes(run(job_dir, profile=CLOUD_PROFILE))


def test_job_record_verifier_block_path_is_a_configured_value(tmp_path: Path) -> None:
    job = good_job()
    job["record"]["audit"] = {"verifier": verifier_block("qwen", "qwen35-2b")}
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    assert ("verifier", "verifier_identity_unrecorded") in codes(run(job_dir))
    other = config(job_verifier_path=["record", "audit", "verifier"])
    assert run(job_dir, cfg=other)["checks"]["verifier"]["status"] == "pass"


def broken_blocks() -> list[Any]:
    good = verifier_block("qwen", "qwen35-2b")
    cloud = verifier_block("claude-api", "claude-haiku-5-5", route="primary_cloud")
    renamed = {("provider" if key == "provider_id" else key): v for key, v in good.items()}
    return [
        "qwen",
        renamed,
        {key: value for key, value in good.items() if key != "arm_id"},
        {key: value for key, value in good.items() if key != "window_decision"},
        {**good, "route": "cloud"},
        {**good, "calls_ok": True},
        {**good, "calls_dispatched": -1},
        {**good, "arm_id": 3},
        {**good, "provider_id": None},
        # Contradictions between keys (field_inconsistent) and cloud-only keys.
        {**good, "arm_id": "haiku-gen", "window_decision": WINDOW},
        {**good, "calls_ok": 3, "calls_dispatched": 2},
        verifier_block("qwen", "qwen35-2b", route="primary_cloud"),
        {**cloud, "arm_id": None},
        {**cloud, "window_decision": ""},
        {**cloud, "refusal": 3},
        {key: value for key, value in cloud.items() if key != "ledger_calls"},
    ]


BLOCK_FIELD_CODES = {"field_invalid", "field_missing", "field_inconsistent"}


@pytest.mark.parametrize("block", broken_blocks())
def test_a_malformed_verifier_block_fails_closed(tmp_path: Path, block: Any) -> None:
    job = good_job()
    job["record"]["verifier"] = block
    # The block is refused on its own keys, whichever profile it is compared with.
    verdict = run(make_tree(tmp_path, job, good_terminal(job)), profile=CLOUD_PROFILE)
    assert verdict["checks"]["verifier"]["status"] == "fail"
    assert {code for check, code in codes(verdict) if check == "verifier"} & BLOCK_FIELD_CODES


def test_edit_records_skip_only_the_declared_checks(tmp_path: Path) -> None:
    job = {
        "job_id": "haiku-edit-req-edit-a1",
        "state": "completed_unverified",
        "candidate_review_mode": "automatic",
    }
    terminal = {
        "job_id": "haiku-edit-req-edit-a1",
        "case_id": "req-edit-a1",
        "claude_job_escalation": {"status": "ok"},
    }
    job_dir = make_tree(tmp_path, job, terminal)
    verdict = run(job_dir)
    assert verdict["kind"] == "edit"
    assert verdict["checks"]["references"]["status"] == "not_applicable"
    assert verdict["checks"]["prompt"]["status"] == "not_applicable"
    # The verifier check still runs and fails closed on the missing record.
    assert codes(verdict) == [("verifier", "field_missing")]
    # An edit check not declared not applicable runs and fails closed.
    strict = run(job_dir, cfg=config(edit_not_applicable_checks=["prompt"]))
    assert ("references", "field_missing") in codes(strict)


def test_a_generation_record_is_never_taken_for_an_edit(tmp_path: Path) -> None:
    # F1 regression: the discriminators `record.generator_route` and `terminal.deliverable_kind`
    # missing or renamed used to default the kind to `edit`, switching off two checks.
    job, terminal = real_job(), real_terminal()
    del job["record"]["generator_route"]
    del terminal["deliverable_kind"]
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A, ASSET_B))
    assert verdict["kind"] == "generation"
    assert verdict["verdict"] == "FAIL"
    assert ("references", "references_missing") in codes(verdict)
    assert ("prompt", "field_missing") in codes(verdict)


@pytest.mark.parametrize("asserted", ["edit", "generation"])
def test_a_forced_kind_the_record_contradicts_fails(tmp_path: Path, asserted: str) -> None:
    job = good_job()
    verdict = run(make_tree(tmp_path, job, good_terminal(job)), kind=asserted)
    if asserted == "generation":
        assert verdict["verdict"] == "PASS"
    else:
        assert verdict["verdict"] == "FAIL"
        assert ("record", "job_kind_unknown") in codes(verdict)
        # An unknown kind switches no check off.
        assert verdict["checks"]["references"]["status"] != "not_applicable"
        assert verdict["checks"]["prompt"]["status"] != "not_applicable"


def test_a_record_with_neither_or_both_kinds_is_unknown(tmp_path: Path) -> None:
    neither = {"job_id": "j", "state": "x"}
    terminal = {"job_id": "j", "claude_job_escalation": {"status": "ok"}}
    verdict = run(make_tree(tmp_path / "neither", neither, terminal))
    assert ("record", "job_kind_unknown") in codes(verdict)
    assert verdict["kind"] == "unknown"
    both = good_job()
    both["candidate_review_mode"] = "automatic"
    verdict = run(make_tree(tmp_path / "both", both, good_terminal(both)))
    assert ("record", "job_kind_unknown") in codes(verdict)
    assert verdict["checks"]["references"]["status"] == "pass"


def test_terminal_marker_alone_cannot_turn_a_generation_into_an_edit(tmp_path: Path) -> None:
    job = good_job()
    terminal = good_terminal(job)
    terminal["deliverable_kind"] = "edit"
    verdict = run(make_tree(tmp_path, job, terminal))
    assert ("record", "job_kind_unknown") in codes(verdict)


def test_job_and_terminal_must_belong_to_one_job(tmp_path: Path) -> None:
    job = good_job()
    terminal = good_terminal(job)
    terminal["job_id"] = "another-job"
    assert ("record", "terminal_job_mismatch") in codes(run(make_tree(tmp_path, job, terminal)))
    del terminal["job_id"]
    write_json(tmp_path / "arms" / "haiku-gen" / "req-gen-07" / "terminal.json", terminal)
    assert ("record", "field_missing") in codes(run(tmp_path / "arms" / "haiku-gen" / "req-gen-07"))


def test_terminal_without_a_reference_trim_is_refused(tmp_path: Path) -> None:
    job = good_job()
    terminal = good_terminal(job)
    del terminal["reference_trim"]
    assert ("references", "field_missing") in codes(run(make_tree(tmp_path, job, terminal)))


@pytest.mark.parametrize("status", ["off", "unavailable", "surprise"])
def test_retrieval_that_did_not_deliver_a_bundle_is_named(tmp_path: Path, status: str) -> None:
    job = good_job()
    job["record"]["retrieval"] = {"status": status, "cause": "stage_timeout"}
    verdict = run(make_tree(tmp_path, job, good_terminal(good_job())))
    expected = "retrieval_status_unknown" if status == "surprise" else "retrieval_not_run"
    assert ("references", expected) in codes(verdict)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("record", "original_prompt_sha256"), ""),
        (("record", "request", "prompt_sha256"), ""),
        (("record", "prompt", "generator_prompt_sha256"), ""),
        (("record", "prompt", "enhanced_prompt_sha256"), "E" * 64),
        (("record", "prompt", "lineage", "original_prompt_sha256"), "xyz"),
    ],
)
def test_malformed_prompt_digests_are_refused(
    tmp_path: Path, path: tuple[str, ...], value: str
) -> None:
    job = good_job()
    parent: Any = job
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    assert (
        run(make_tree(tmp_path, job, good_terminal(good_job())))["checks"]["prompt"]["status"]
        == "fail"
    )


def test_empty_string_digests_no_longer_pass_the_binding(tmp_path: Path) -> None:
    job = good_job()
    record = job["record"]
    record["original_prompt_sha256"] = ""
    record["request"]["prompt_sha256"] = ""
    record["prompt"].update(generator_prompt_sha256="", enhanced_prompt_sha256="")
    record["prompt"]["lineage"].update(original_prompt_sha256="", reason="preservation_proven")
    record["prompt"]["lineage"]["enhancement_status"] = "accepted"
    assert ("prompt", "field_invalid") in codes(run(make_tree(tmp_path, job, good_terminal(job))))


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
        # A fallback is judged by the fallback rules (this job carries no caps), not here.
        assert failure.code == (
            "prompt_fallback_reason_not_allowed"
            if status == "fallback" and reason != "candidate_ledger_structured_incomplete"
            else "field_missing"
            if status == "fallback"
            else "prompt_unenhanced"
        )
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
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "job_verifier_path": []})
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "store_copy_retries": -1})
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**base, "store_copy_retries": True})
    for bad in (["G1", "G1"], [""], ["  "], "G1", [1]):
        with pytest.raises(ValueError):
            pf.PreflightConfig.model_validate({**base, "expected_concepts": bad})
    assert pf.PreflightConfig.model_validate({**base, "expected_concepts": ["G1", "G2"]})


def test_a_repeated_config_key_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "dup.yaml"
    path.write_text(CONFIG_TEXT + "store_copy_retries: 9\n", encoding="utf-8")
    with pytest.raises(ToolError, match="preflight_config_unreadable"):
        pf.load_config(path)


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
    monkeypatch.setattr(
        pf, "store_lookup", lambda resolved, scratch, retries: usable(ASSET_A, ASSET_B)
    )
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
    with pf.scratch_store(source, scratch, store_limits(), copy_retries=2) as copy:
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
        pf.scratch_store(live / "knowledge.sqlite3", scratch, store_limits(), copy_retries=0),
    ):
        raise RuntimeError("boom")
    assert list(scratch.iterdir()) == []


def test_scratch_store_refuses_a_missing_source_and_leaves_no_copy(project_tmp: Path) -> None:
    scratch = project_tmp / "scratch"
    with (
        pytest.raises(OSError),
        pf.scratch_store(project_tmp / "absent.sqlite3", scratch, store_limits(), copy_retries=0),
    ):
        pass
    assert list(scratch.iterdir()) == []


def test_store_summary_counts_records_and_approved_assets(
    project_root: Path, project_tmp: Path
) -> None:
    store = new_store(project_root, project_tmp)
    assert pf.store_summary(store, 100) == pf.StoreSummary(0, 0, True)
    seed_asset(store, "asset-ok")
    summary = pf.store_summary(store, 100)
    assert summary.approved_assets == 1
    assert summary.records == 8
    assert summary.complete
    # A scan that stops at its limit is not complete and says so.
    assert not pf.store_summary(store, 8).complete


def write_store_files(database: Path, wal: bytes | None, shm: bytes | None) -> None:
    database.write_bytes(b"db" * 50)
    for suffix, content in (("-wal", wal), ("-shm", shm)):
        side = database.with_name(database.name + suffix)
        if content is None:
            side.unlink(missing_ok=True)
        else:
            side.write_bytes(content)


def disturb_copy(
    monkeypatch: pytest.MonkeyPatch, source: Path, *, times: int, action: str
) -> list[int]:
    """Change `source` (touch or grow) right after each of the first `times` copies of it."""

    real = shutil.copyfile
    calls: list[int] = []

    def copyfile(src: Any, dst: Any, **kwargs: Any) -> Any:
        result = real(src, dst, **kwargs)
        if Path(src) == source:
            calls.append(1)
            if len(calls) <= times:
                if action == "touch":
                    stat = source.stat()
                    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
                else:
                    with source.open("ab") as handle:
                        handle.write(b"more")
        return result

    monkeypatch.setattr(shutil, "copyfile", copyfile)
    return calls


STORE_RACES = [("", "touch"), ("-wal", "grow"), ("-shm", "grow")]


@pytest.mark.parametrize(("suffix", "action"), STORE_RACES)
def test_store_copy_made_across_a_source_change_is_refused_without_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suffix: str, action: str
) -> None:
    # F3: a copy of the database and its WAL made across a checkpoint can mix two states.
    source = tmp_path / "knowledge.sqlite3"
    write_store_files(source, b"wal-bytes", b"shm-bytes")
    disturb_copy(monkeypatch, source.with_name(source.name + suffix), times=1, action=action)
    with pytest.raises(pf.StoreCopyUnstableError):
        pf._copy_store_files(source, tmp_path / "copy.sqlite3", 0)


@pytest.mark.parametrize(("suffix", "action"), STORE_RACES)
def test_store_copy_is_retried_until_the_sources_hold_still(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suffix: str, action: str
) -> None:
    source = tmp_path / "knowledge.sqlite3"
    write_store_files(source, b"wal-bytes", b"shm-bytes")
    watched = source.with_name(source.name + suffix)
    calls = disturb_copy(monkeypatch, watched, times=1, action=action)
    target = tmp_path / "copy.sqlite3"
    pf._copy_store_files(source, target, 1)
    assert len(calls) == 2
    for name in ("", "-wal", "-shm"):
        copied = target.with_name(target.name + name)
        assert copied.read_bytes() == source.with_name(source.name + name).read_bytes()


def test_store_copy_that_never_settles_is_refused_after_the_configured_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "knowledge.sqlite3"
    write_store_files(source, None, None)
    calls = disturb_copy(monkeypatch, source, times=99, action="touch")
    target = tmp_path / "copy.sqlite3"
    with pytest.raises(pf.StoreCopyUnstableError):
        pf._copy_store_files(source, target, 2)
    assert len(calls) == 3


def test_store_copy_takes_the_wal_and_shm_files_and_drops_absent_ones(tmp_path: Path) -> None:
    source = tmp_path / "knowledge.sqlite3"
    write_store_files(source, b"w" * 7, b"s" * 5)
    target = tmp_path / "copy.sqlite3"
    pf._copy_store_files(source, target, 0)
    assert target.with_name("copy.sqlite3-wal").read_bytes() == b"w" * 7
    assert target.with_name("copy.sqlite3-shm").read_bytes() == b"s" * 5
    write_store_files(source, None, None)
    pf._copy_store_files(source, target, 0)
    assert not target.with_name("copy.sqlite3-wal").exists()
    assert not target.with_name("copy.sqlite3-shm").exists()


@dataclass
class Baseline:
    """Records of a job on which exactly one check FAILs (the invariant's starting points)."""

    failing: str
    docs: dict[str, dict[str, Any]]
    lookup: Any = None


def baselines() -> list[Baseline]:
    refs_job, refs_terminal = trimmed([], [(ASSET_A, "dropped_rights_expiring")])
    prompt_job = good_job()
    prompt_job["record"]["prompt"].update(generator_prompt_sha256=ORIGINAL)
    prompt_job["record"]["prompt"]["lineage"].update(enhancement_status="fallback", reason="x")
    verifier_job = good_job()
    verifier_job["record"]["timeline"][-1:] = [
        {"stage": "verification", "started_at": 5.0, "finished_at": 5.0}
    ]
    arm = {"roles": [{"role": "verification", "provider": "qwen", "model": "qwen35-2b"}]}
    env = {"config_file_sha256": PROFILE_SHA}
    return [
        Baseline(
            "references",
            {"job": refs_job, "terminal": refs_terminal, "arm": arm, "env": env},
            usable(ASSET_A),
        ),
        Baseline(
            "prompt",
            {"job": prompt_job, "terminal": good_terminal(prompt_job), "arm": arm, "env": env},
        ),
        Baseline(
            "verifier",
            {"job": verifier_job, "terminal": good_terminal(verifier_job), "arm": arm, "env": env},
        ),
    ]


def field_paths(value: Any, prefix: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    paths: list[tuple[Any, ...]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            paths.append((*prefix, key))
            paths.extend(field_paths(item, (*prefix, key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            paths.append((*prefix, index))
            paths.extend(field_paths(item, (*prefix, index)))
    return paths


def mutate(document: Any, path: tuple[Any, ...], operation: str) -> None:
    parent = document
    for key in path[:-1]:
        parent = parent[key]
    last = path[-1]
    if operation == "rename" and isinstance(parent, dict):
        parent[f"{last}_renamed"] = parent.pop(last)
    else:
        del parent[last]


def mutation_cases() -> list[tuple[int, str, tuple[Any, ...], str]]:
    cases = []
    for index, baseline in enumerate(baselines()):
        for name, document in baseline.docs.items():
            for path in field_paths(document):
                cases.append((index, name, path, "delete"))
                cases.append((index, name, path, "rename"))
    return cases


MUTATIONS = mutation_cases()
_EXAMPLE = [0]


def test_every_baseline_fails_exactly_its_own_check(tmp_path: Path) -> None:
    for index, baseline in enumerate(baselines()):
        docs = baseline.docs
        job_dir = make_tree(tmp_path / str(index), docs["job"], docs["terminal"])
        write_json(job_dir.parent / "vlm-arm.json", docs["arm"])
        write_json(job_dir.parent / "environment.json", docs["env"])
        verdict = run(job_dir, lookup=baseline.lookup)
        assert {c for c, _ in codes(verdict)} == {baseline.failing}, codes(verdict)


@given(case=st.sampled_from(MUTATIONS))
@settings(
    max_examples=300,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_removing_or_renaming_any_field_never_turns_a_fail_into_a_pass(
    tmp_path: Path, case: tuple[int, str, tuple[Any, ...], str]
) -> None:
    index, doc_name, path, operation = case
    baseline = baselines()[index]
    mutate(baseline.docs[doc_name], path, operation)
    _EXAMPLE[0] += 1
    docs = baseline.docs
    job_dir = make_tree(tmp_path / f"e{_EXAMPLE[0]}", docs["job"], docs["terminal"])
    write_json(job_dir.parent / "vlm-arm.json", docs["arm"])
    write_json(job_dir.parent / "environment.json", docs["env"])
    verdict = run(job_dir, lookup=baseline.lookup)
    assert verdict["verdict"] == "FAIL"
    assert verdict["checks"][baseline.failing]["status"] == "fail", (case, codes(verdict))


def test_repo_shipped_example_config_loads() -> None:
    path = (
        Path(__file__).resolve().parents[2] / "configs" / "evaluation" / "r3-preflight.example.yaml"
    )
    loaded = pf.load_config(path)
    assert loaded.allowed_prompt_reasons == ("preservation_proven",)
    assert loaded.allowed_fallback_reasons == ("candidate_ledger_structured_incomplete",)
    assert loaded.plan_file_name == "plan.json"
    assert Path(loaded.scratch_dir).parts[0] == ".tmp"
    assert loaded.edit_not_applicable_checks == ("references", "prompt", "arm_window")


# R3-PREFLIGHT-WIRE phase 1: the T3 block, the 439 window, the manifest and the bundle TTL.


def cloud_dir(tmp_path: Path, **block_changes: Any) -> Path:
    job = good_job()
    job["record"]["verifier"] = {
        **verifier_block("claude-api", "claude-haiku-5-5", route="primary_cloud"),
        **block_changes,
    }
    return make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)


def verifier_of(verdict: dict[str, Any]) -> dict[str, Any]:
    return dict(verdict["checks"]["verifier"])


def test_the_local_block_t3_really_writes_passes_with_a_null_window(tmp_path: Path) -> None:
    block = verifier_block("qwen", "qwen35-2b")
    assert (block["arm_id"], block["window_decision"]) == (None, None)
    job = good_job()
    job["record"]["verifier"] = block
    job_dir = make_tree(tmp_path, job, good_terminal(job), arm=False, environment=True)
    verdict = run(job_dir)
    assert verdict["verdict"] == "PASS", codes(verdict)
    assert verifier_of(verdict)["detail"]["identity_source"] == "job_record"


def test_the_cloud_block_t3_really_writes_passes_in_its_window(tmp_path: Path) -> None:
    verdict = run(cloud_dir(tmp_path), profile=CLOUD_PROFILE)
    assert verdict["verdict"] == "PASS", codes(verdict)
    detail = verifier_of(verdict)["detail"]
    assert (detail["arm_id"], detail["window_decision"], detail["ledger_calls"]) == (
        ARM_ID,
        WINDOW,
        2,
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"arm_id": "other-arm"},
        {"window_decision": "999"},
        {"arm_id": "other-arm", "window_decision": "999"},
    ],
)
def test_a_cloud_block_outside_the_profiles_window_fails(
    tmp_path: Path, changes: dict[str, str]
) -> None:
    verdict = run(cloud_dir(tmp_path, **changes), profile=CLOUD_PROFILE)
    assert ("verifier", "window_mismatch") in codes(verdict)
    expected = verifier_of(verdict)["detail"]["expected"]
    assert expected == {"arm_id": ARM_ID, "window_decision": WINDOW}


def test_a_cloud_block_under_a_profile_with_no_arm_fails(tmp_path: Path) -> None:
    no_arm = pf.ProfileView(PROFILE_SHA, "claude", "claude-haiku-5-5")
    verdict = run(cloud_dir(tmp_path), profile=no_arm)
    assert ("verifier", "window_mismatch") in codes(verdict)
    assert verifier_of(verdict)["detail"]["reason"] == "profile_declares_no_arm"


@pytest.mark.parametrize("ledger", [0, 1])
def test_a_ledger_count_below_the_reports_fails(tmp_path: Path, ledger: int) -> None:
    verdict = run(cloud_dir(tmp_path, ledger_calls=ledger), profile=CLOUD_PROFILE)
    assert ("verifier", "ledger_calls_mismatch") in codes(verdict)


def test_an_unreadable_ledger_count_fails_and_a_larger_one_passes(tmp_path: Path) -> None:
    unreadable = run(cloud_dir(tmp_path / "a", ledger_calls=None), profile=CLOUD_PROFILE)
    assert ("verifier", "ledger_unreadable") in codes(unreadable)
    # The ledger also books a repair the verifier did not report; more rows than reports pass.
    larger = run(cloud_dir(tmp_path / "b", ledger_calls=5), profile=CLOUD_PROFILE)
    assert larger["verdict"] == "PASS"


def test_a_refused_job_names_the_recorded_refusal(tmp_path: Path) -> None:
    refused = VerifierJobRecord(
        "claude-api",
        "claude-haiku-5-5",
        "primary_cloud",
        arm_id=ARM_ID,
        window_decision=WINDOW,
        ledger_calls=0,
        refusal="arm_job_not_registered",
    ).as_record()
    job = good_job()
    job["record"]["verifier"] = refused
    job_dir = make_tree(tmp_path / "a", job, good_terminal(job), arm=False, environment=True)
    verdict = run(job_dir, profile=CLOUD_PROFILE)
    assert ("verifier", "verifier_refused") in codes(verdict)
    assert verifier_of(verdict)["detail"]["refusal"] == "arm_job_not_registered"
    # A refusal fails even when the counts alone would pass.
    verdict = run(
        cloud_dir(tmp_path / "b", refusal="claude_cloud_not_allowed"), profile=CLOUD_PROFILE
    )
    assert ("verifier", "verifier_refused") in codes(verdict)


def test_the_job_record_path_binds_the_run_profile(tmp_path: Path) -> None:
    other = pf.ProfileView("f" * 64, "claude", "claude-haiku-5-5", ARM)
    verdict = run(cloud_dir(tmp_path / "a"), profile=other)
    assert ("verifier", "profile_not_the_run_profile") in codes(verdict)
    job = good_job()
    job["record"]["verifier"] = verifier_block("qwen", "qwen35-2b")
    job_dir = make_tree(tmp_path / "b", job, good_terminal(job), arm=False, environment=False)
    assert ("verifier", "verifier_identity_unrecorded") in codes(run(job_dir))


def block_cases() -> st.SearchStrategy[dict[str, Any]]:
    """Blocks with each key drawn from edge values, valid and not."""

    return st.fixed_dictionaries(
        {
            "provider_id": st.sampled_from(["qwen", "claude-api", None]),
            "model_id": st.sampled_from(["qwen35-2b", "claude-haiku-5-5", None]),
            "route": st.sampled_from(["local", "primary_cloud", "cloud"]),
            "calls_dispatched": st.sampled_from([-1, 0, 1, 2, 3, True, None]),
            "calls_ok": st.sampled_from([-1, 0, 1, 2, 3, True, None]),
            "arm_id": st.sampled_from([None, "", ARM_ID, "other-arm", 3]),
            "window_decision": st.sampled_from([None, "", WINDOW, "999", 439]),
            "ledger_calls": st.sampled_from([None, -1, 0, 1, 2, 3, False]),
            "refusal": st.sampled_from([None, "", "arm_job_not_registered", 3]),
        }
    )


def is_int(value: Any) -> bool:
    return type(value) is int


# The pre-rename provider ids a job record keeps on disk, read as the current ids (decision 456).
CURRENT_PROVIDER = {"qwen": "local", "claude-api": "claude"}


def block_is_valid(block: dict[str, Any], profile: pf.ProfileView, produced: int) -> bool:
    """Independent oracle: when a verifier block proves its calls for the given profile."""

    cloud = block["route"] == "primary_cloud"
    if block["route"] not in ("local", "primary_cloud"):
        return False
    provider = CURRENT_PROVIDER.get(block["provider_id"], block["provider_id"])
    if (provider, block["model_id"]) != (profile.verifier_provider, profile.verifier_model):
        return False
    dispatched, ok = block["calls_dispatched"], block["calls_ok"]
    if not (is_int(dispatched) and is_int(ok) and 0 <= ok <= dispatched):
        return False
    if cloud != (provider == "claude"):
        return False
    if not cloud:
        return block["arm_id"] is None and block["window_decision"] is None
    arm = profile.arm
    if arm is None or (block["arm_id"], block["window_decision"]) != (
        arm.arm_id,
        arm.authorizing_decision,
    ):
        return False
    if block["refusal"] is not None:
        return False
    ledger = block["ledger_calls"]
    return is_int(ledger) and ledger >= ok and dispatched >= produced and ok >= 1


@given(block=block_cases(), cloud_profile=st.booleans())
@example(  # the explore-profile falsifier: a pre-rename local id the oracle must read as `local`
    block={
        "provider_id": "qwen",
        "model_id": "qwen35-2b",
        "route": "local",
        "calls_dispatched": 0,
        "calls_ok": 0,
        "arm_id": None,
        "window_decision": None,
    },
    cloud_profile=False,
)
@settings(
    max_examples=400,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_a_verifier_block_passes_exactly_when_an_independent_oracle_proves_it(
    tmp_path: Path, block: dict[str, Any], cloud_profile: bool
) -> None:
    profile = CLOUD_PROFILE if cloud_profile else PROFILE
    if block["route"] == "local":
        block = {k: v for k, v in block.items() if k not in ("ledger_calls", "refusal")}
    job = good_job()
    job["record"]["verifier"] = block
    _EXAMPLE[0] += 1
    job_dir = make_tree(
        tmp_path / f"b{_EXAMPLE[0]}", job, good_terminal(job), arm=False, environment=True
    )
    verdict = run(job_dir, profile=profile)
    produced = job["record"]["generation"]["produced"]
    assert (verdict["checks"]["verifier"]["status"] == "pass") == block_is_valid(
        block, profile, produced
    ), (block, codes(verdict))


def ttl_job(retrieval_ttl: Any = "absent") -> tuple[dict[str, Any], dict[str, Any]]:
    job, terminal = trimmed([], [(ASSET_A, "dropped_bundle_ttl_insufficient")])
    if retrieval_ttl != "absent":
        job["record"]["retrieval"]["bundle_ttl"] = retrieval_ttl
    return job, terminal


TTL_GOOD = {
    "bundle_expires_at": "2026-09-19T10:00:00+00:00",
    "horizon": "2026-09-19T11:00:00+00:00",
}


def test_a_ttl_drop_cites_the_recorded_bundle_ttl_in_the_loss_detail(tmp_path: Path) -> None:
    job, terminal = ttl_job(TTL_GOOD)
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A))
    assert ("references", "references_missing") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["bundle_ttl"] == {
        "status": "recorded",
        **TTL_GOOD,
    }


def test_a_ttl_drop_without_the_block_says_unrecorded(tmp_path: Path) -> None:
    job, terminal = ttl_job()
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A))
    assert ("references", "references_missing") in codes(verdict)
    assert verdict["checks"]["references"]["detail"]["bundle_ttl"] == {"status": "unrecorded"}


@pytest.mark.parametrize(
    ("block", "code"),
    [
        ({**TTL_GOOD, "extra": 1}, "field_invalid"),
        ({"bundle_expires_at": TTL_GOOD["bundle_expires_at"]}, "field_invalid"),
        ("later", "field_invalid"),
        ({**TTL_GOOD, "horizon": "tomorrow"}, "field_invalid"),
        ({**TTL_GOOD, "horizon": "2026-09-19T11:00:00"}, "field_invalid"),
        ({**TTL_GOOD, "bundle_expires_at": 5}, "field_invalid"),
        (
            {"bundle_expires_at": TTL_GOOD["horizon"], "horizon": TTL_GOOD["bundle_expires_at"]},
            "field_inconsistent",
        ),
    ],
)
def test_a_malformed_or_contradicting_bundle_ttl_fails_closed(
    tmp_path: Path, block: Any, code: str
) -> None:
    job, terminal = ttl_job(block)
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable(ASSET_A))
    assert ("references", code) in codes(verdict)


def test_a_bundle_ttl_block_without_a_ttl_drop_is_inconsistent(tmp_path: Path) -> None:
    job, terminal = trimmed([ASSET_A], [])
    job["record"]["retrieval"]["bundle_ttl"] = TTL_GOOD
    assert ("references", "field_inconsistent") in codes(run(make_tree(tmp_path, job, terminal)))


def test_a_job_outside_the_arm_manifest_fails_and_a_registered_one_passes(tmp_path: Path) -> None:
    ok = run(make_tree(tmp_path / "a", *registered(ORIGINAL)), profile=local_with_arm())
    assert ok["checks"]["arm_window"]["status"] == "pass"
    assert ok["checks"]["arm_window"]["detail"]["mode"] == "generate"
    other = "0" * 64
    verdict = run(make_tree(tmp_path / "b", *registered(other)), profile=local_with_arm())
    assert ("arm_window", "job_not_registered") in codes(verdict)


def registered(original: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A generation job whose three prompt digests are `original` (the manifest key)."""

    job = good_job()
    record = job["record"]
    record["original_prompt_sha256"] = original
    record["request"]["prompt_sha256"] = original
    record["prompt"]["lineage"]["original_prompt_sha256"] = original
    return job, good_terminal(job)


def local_with_arm() -> pf.ProfileView:
    """A local verifier under a declared arm: the merged call still books the window."""

    return pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM)


def test_a_mode_registered_for_the_digest_only_admits_that_mode(tmp_path: Path) -> None:
    edit_only = pf.ArmView(ARM_ID, WINDOW, frozenset({("edit", ORIGINAL)}))
    profile = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", edit_only)
    verdict = run(make_tree(tmp_path, *registered(ORIGINAL)), profile=profile)
    assert ("arm_window", "job_not_registered") in codes(verdict)


def test_edit_jobs_fail_the_manifest_check_unless_configured_not_applicable(
    tmp_path: Path,
) -> None:
    job = {"job_id": "e1", "state": "completed", "candidate_review_mode": "automatic"}
    terminal = {"job_id": "e1", "claude_job_escalation": {"status": "ok"}}
    job_dir = make_tree(tmp_path, job, terminal)
    verdict = run(job_dir, profile=local_with_arm())
    assert ("arm_window", "manifest_mode_unsupported") in codes(verdict)
    skipped = run(
        job_dir,
        cfg=config(edit_not_applicable_checks=["references", "prompt", "arm_window"]),
        profile=local_with_arm(),
    )
    assert skipped["checks"]["arm_window"]["status"] == "not_applicable"


def test_without_a_declared_arm_the_manifest_check_applies_nothing(tmp_path: Path) -> None:
    job = good_job()
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert verdict["checks"]["arm_window"]["status"] == "pass"
    assert "no primary VLM arm" in verdict["checks"]["arm_window"]["detail"]["note"]


MANIFEST_439 = (
    Path(__file__).resolve().parents[2] / "configs/evaluation/haiku-arm-jobs-439-20261021.json"
)


def resolved_with(arm: ClaudePrimaryVlmArm | None) -> Any:
    claude = (
        None
        if arm is None
        else SimpleNamespace(
            escalation=SimpleNamespace(primary_vlm_arm=arm, budget=escalation_budget()),
            ledger=SimpleNamespace(path="./runs/claude-provider/call-ledger.sqlite3"),
        )
    )
    return SimpleNamespace(
        settings=SimpleNamespace(claude=claude),
        project_paths=ProjectPaths(Path(__file__).resolve().parents[2]),
    )


def arm_439(**updates: Any) -> ClaudePrimaryVlmArm:
    values: dict[str, Any] = {
        "authorizing_decision": "439",
        "arm_id": ARM_ID,
        "max_window_calls": 300,
        "repair_attempts": 0,
        "job_manifest_path": "configs/evaluation/haiku-arm-jobs-439-20261021.json",
        "job_manifest_sha256": hashlib.sha256(MANIFEST_439.read_bytes()).hexdigest(),
    }
    values.update(updates)
    return ClaudePrimaryVlmArm.model_validate(values)


def test_arm_view_reads_the_pinned_439_manifest() -> None:
    view = pf.arm_view(resolved_with(arm_439()))
    assert view is not None
    assert (view.arm_id, view.authorizing_decision) == (ARM_ID, "439")
    assert {mode for mode, _ in view.jobs} == {"generate", "edit"}
    assert len(view.jobs) == 27


def test_arm_view_is_none_without_an_arm() -> None:
    nothing = ClaudePrimaryVlmArm.model_validate(
        dict.fromkeys(
            (
                "authorizing_decision",
                "arm_id",
                "max_window_calls",
                "repair_attempts",
                "job_manifest_path",
                "job_manifest_sha256",
                "granted_roles",
            )
        )
    )
    assert pf.arm_view(resolved_with(nothing)) is None
    assert pf.arm_view(resolved_with(None)) is None


def test_arm_view_refuses_a_manifest_that_does_not_match_its_pin() -> None:
    with pytest.raises(ToolError, match="arm_manifest_unreadable"):
        pf.arm_view(resolved_with(arm_439(job_manifest_sha256="0" * 64)))
    with pytest.raises(ToolError, match="arm_manifest_unreadable"):
        pf.arm_view(resolved_with(arm_439(job_manifest_path="configs/evaluation/none.json")))


# --- R3-GEN-REF-DOWNSCALE: the sent (downscaled) bytes are bound in the job record ---------------


def with_send(
    job: dict[str, Any], *, width: int = 1600, height: int = 1200, family: str = "flux2"
) -> dict[str, Any]:
    """Give the good job the ``reference_send`` its one sent asset (ASSET_A) would record."""

    from image_correction.generation_reference_send import plan_reference_send
    from tests.unit.test_generation_reference_send import SEND, encode, gradient, record

    data = encode(gradient(width, height))
    made = record(1, data, width, height).model_copy(update={"reference_asset_id": ASSET_A})
    plan = plan_reference_send([made], {made.blob_id: data}, SEND, family=family)
    job["record"]["reference_send"] = {**plan.document, "transmitted": True}
    return job["record"]["reference_send"]


def test_a_recorded_send_plan_is_reported_and_an_older_job_without_one_still_passes(
    tmp_path: Path,
) -> None:
    job = good_job()
    verdict = run(make_tree(tmp_path / "old", job, good_terminal(job)))
    assert verdict["checks"]["references"]["detail"]["reference_send"] == "absent"
    job = good_job()
    with_send(job)
    verdict = run(make_tree(tmp_path / "new", job, good_terminal(job)))
    assert verdict["verdict"] == "PASS"
    detail = verdict["checks"]["references"]["detail"]["reference_send"]
    assert detail["downscaled"] == 1 and detail["judged_against"] == "original"


def test_a_missing_send_plan_fails_when_references_went_to_a_self_hosted_generator(
    tmp_path: Path,
) -> None:
    from tests.unit.test_generation_reference_send import SEND

    declared = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", reference_send=SEND)
    job = good_job()
    assert job["record"]["generator_route"] == "self_hosted"
    verdict = run(make_tree(tmp_path / "bypassed", job, good_terminal(job)), profile=declared)
    assert ("references", "reference_send_absent") in codes(verdict)
    # A profile without the block cannot expect a record (an older profile, a hosted route).
    assert run(make_tree(tmp_path / "undeclared", job, good_terminal(job)))["verdict"] == "PASS"
    # A cloud generator has no plan, and nothing sent means nothing to plan.
    cloud = good_job()
    cloud["record"]["generator_route"] = "cloud"
    verdict = run(make_tree(tmp_path / "cloud", cloud, good_terminal(cloud)), profile=declared)
    assert ("references", "reference_send_absent") not in codes(verdict)
    nothing_sent, terminal = trimmed([], [])
    verdict = run(make_tree(tmp_path / "none", nothing_sent, terminal), profile=declared)
    assert ("references", "reference_send_absent") not in codes(verdict)
    # The record present and valid passes under the same profile.
    sent = good_job()
    with_send(sent)
    assert (
        run(make_tree(tmp_path / "planned", sent, good_terminal(sent)), profile=declared)["verdict"]
        == "PASS"
    )


@pytest.mark.parametrize(
    ("tamper", "problem"),
    [
        (lambda s: s["sent"][0].update(sent_sha256="f" * 64), "reference_send_digest_mismatch"),
        (lambda s: s.update(judged_against="sent"), "reference_send_digest_mismatch"),
        (lambda s: s.pop("transmitted"), "reference_send_malformed"),
        (lambda s: s["sent"].append(dict(s["sent"][0])), "reference_send_digest_mismatch"),
    ],
)
def test_a_tampered_send_record_is_refused(tmp_path: Path, tamper: Any, problem: str) -> None:
    job = good_job()
    tamper(with_send(job))
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert ("references", "reference_send_invalid") in codes(verdict)
    failure = next(item for item in verdict["failures"] if item["code"] == "reference_send_invalid")
    assert failure["detail"]["problem"] == problem


def test_a_send_record_that_does_not_account_for_the_bundles_assets_is_refused(
    tmp_path: Path,
) -> None:
    from image_correction.generation_reference_send import reference_send_problem

    job = good_job()
    send = with_send(job)
    assert reference_send_problem(send, [ASSET_A]) is None
    assert reference_send_problem(send, [ASSET_A, ASSET_B]) == "reference_send_assets_mismatch"
    assert reference_send_problem(send, [ASSET_B]) == "reference_send_assets_mismatch"
    job["record"]["retrieval"]["reference_trim"] = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=4, sent=[ASSET_B], allocations=[]
    )
    verdict = run(make_tree(tmp_path, job, good_terminal(job)))
    assert ("references", "reference_send_invalid") in codes(verdict)


def test_a_send_record_with_a_size_above_its_cap_or_two_sizes_is_refused() -> None:
    from image_correction.generation_reference_send import _digest, reference_send_problem

    job = good_job()
    send = with_send(job)

    def resealed(**changes: Any) -> dict[str, Any]:
        copied = copy.deepcopy(send)
        copied.update(changes)
        body = {k: v for k, v in copied.items() if k not in {"sha256", "transmitted"}}
        copied["sha256"] = _digest(body)
        return copied

    assert (
        reference_send_problem(resealed(max_pixels=1_000), [ASSET_A]) == "reference_send_over_cap"
    )
    two = copy.deepcopy(send["sent"][0])
    two["roster_index"] = 2
    two["sent_width"] = 16
    two["sent_height"] = 16
    assert (
        reference_send_problem(resealed(sent=[send["sent"][0], two]), [ASSET_A, ASSET_A])
        == "reference_send_sizes_differ"
    )
    # Two sizes are the point of ``per_reference``; a size-mismatch drop is not (decision 447).
    assert (
        reference_send_problem(
            resealed(sent=[send["sent"][0], two], size_policy="per_reference"), [ASSET_A, ASSET_A]
        )
        is None
    )
    mismatch = {
        "source_roster_index": 2,
        "reference_asset_id": ASSET_B,
        "original_sha256": "a" * 64,
        "reason": "reference_size_mismatch",
    }
    assert (
        reference_send_problem(
            resealed(dropped=[mismatch], size_policy="per_reference"), [ASSET_A, ASSET_B]
        )
        == "reference_send_reason_unknown"
    )
    assert reference_send_problem(resealed(dropped=[mismatch]), [ASSET_A, ASSET_B]) is None
    assert reference_send_problem(resealed(size_policy="send_none"), [ASSET_A]) == (
        "reference_send_malformed"
    )
    odd = copy.deepcopy(send["sent"][0])
    odd["sent_width"] = odd["sent_width"] - 1
    assert reference_send_problem(resealed(sent=[odd]), [ASSET_A]) == "reference_send_over_cap"
    unknown = {
        "source_roster_index": 1,
        "reference_asset_id": ASSET_B,
        "original_sha256": "a" * 64,
        "reason": "because",
    }
    assert (
        reference_send_problem(resealed(dropped=[unknown]), [ASSET_A, ASSET_B])
        == "reference_send_reason_unknown"
    )


def resealed_send(send: dict[str, Any], **changes: Any) -> dict[str, Any]:
    from image_correction.generation_reference_send import _digest

    copied = copy.deepcopy(send)
    copied.update(changes)
    body = {k: v for k, v in copied.items() if k not in {"sha256", "transmitted"}}
    copied["sha256"] = _digest(body)
    return copied


def test_a_qwen_record_with_a_size_that_is_no_multiple_passes_and_the_same_flux_record_fails(
    tmp_path: Path,
) -> None:
    # Qwen-Image references are never resized, so 1000x700 is sent as it is (no multiple rule);
    # the FLUX planner always rounds, so the same record under the FLUX family is not genuine.
    job = good_job()
    send = with_send(job, width=1000, height=700, family="qwen_image")
    assert (send["sent"][0]["sent_width"], send["sent"][0]["sent_height"]) == (1000, 700)
    verdict = run(make_tree(tmp_path / "qwen", job, good_terminal(job)))
    assert verdict["verdict"] == "PASS", verdict["failures"]
    job["record"]["reference_send"] = {**resealed_send(send, family="flux2"), "transmitted": True}
    verdict = run(make_tree(tmp_path / "flux", job, good_terminal(job)))
    failure = next(item for item in verdict["failures"] if item["code"] == "reference_send_invalid")
    assert failure["detail"]["problem"] == "reference_send_over_cap"


@pytest.mark.parametrize(
    "changes",
    [
        {"max_pixels": True},
        {"max_pixels": "1048576"},
        {"max_pixels": 0},
        {"size_multiple": 0},
        {"size_multiple": 16.0},
        {"size_multiple": False},
        {"max_decode_pixels": 0},
        {"max_aspect_error": 1},
        {"size_policy": ["per_reference"]},
        {"size_policy": {"a": 1}},
        {"size_policy": 7},
        {"family": ["flux2"]},
        {"family": "gemini"},
    ],
)
def test_a_send_record_with_a_bad_type_is_refused_with_a_closed_code(
    changes: dict[str, Any],
) -> None:
    from image_correction.generation_reference_send import reference_send_problem

    send = with_send(good_job())
    problem = reference_send_problem(resealed_send(send, **changes), [ASSET_A])
    assert problem == "reference_send_malformed"


def test_the_send_record_must_carry_the_loaded_profiles_settings(tmp_path: Path) -> None:
    from image_correction.generation_reference_send import reference_send_problem
    from tests.unit.test_generation_reference_send import SEND

    send = with_send(good_job())
    assert reference_send_problem(send, [ASSET_A], SEND) is None
    for changed in (
        SEND.model_copy(update={"max_pixels": SEND.max_pixels // 2}),
        SEND.model_copy(update={"size_multiple": 32}),
        SEND.model_copy(update={"max_decode_pixels": 4_194_304}),
        SEND.model_copy(update={"max_aspect_error": 0.05}),
        SEND.model_copy(update={"size_policy": "per_reference"}),
    ):
        assert reference_send_problem(send, [ASSET_A], changed) == "reference_send_profile_mismatch"
    job = good_job()
    with_send(job)
    profile = pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", reference_send=SEND)
    assert run(make_tree(tmp_path / "ok", job, good_terminal(job)), profile=profile)["verdict"] == (
        "PASS"
    )
    stale = pf.ProfileView(
        PROFILE_SHA,
        "local",
        "qwen35-2b",
        reference_send=SEND.model_copy(update={"max_pixels": 262_144}),
    )
    verdict = run(make_tree(tmp_path / "bad", job, good_terminal(job)), profile=stale)
    failure = next(item for item in verdict["failures"] if item["code"] == "reference_send_invalid")
    assert failure["detail"]["problem"] == "reference_send_profile_mismatch"


# --- R3-GEN-SIZE-REF: the output size record is bound on every route ---------------------------


def with_size(
    job: dict[str, Any], *, hosted: bool = False, asset: str = ASSET_A, **updates: Any
) -> dict[str, Any]:
    """Give the good job the ``output_size`` its pipeline would write for ``asset`` as the first
    sent reference (the send record's own identity when the job has one)."""

    from image_correction.generation_output_size import ReferenceDims, plan_output_size
    from tests.unit.test_gemini_generator import gemini_settings
    from tests.unit.test_generation_output_size import block, local

    record = job["record"]
    sent = record.get("reference_send", {}).get("sent")
    lead = (
        (sent[0]["original_sha256"], sent[0]["original_width"], sent[0]["original_height"], 1)
        if sent
        else ("a" * 64, 4096, 2430, 1)
    )
    first = ReferenceDims("auto_reference", 1, asset, lead[0], lead[1], lead[2], lead[3])
    planned = plan_output_size(
        settings=block(**updates),
        generator=gemini_settings() if hosted else local(),
        explicit=False,
        first=first,
    )
    record["output_size"] = planned.document
    return planned.document


def sized_profile(**updates: Any) -> pf.ProfileView:
    from tests.unit.test_generation_output_size import block

    return pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", output_size=block(**updates))


def size_failure(verdict: dict[str, Any], code: str) -> dict[str, Any]:
    return next(item for item in verdict["failures"] if item["code"] == code)["detail"]


def test_a_hosted_job_that_sent_a_reference_passes_and_a_wrong_first_asset_fails(
    tmp_path: Path,
) -> None:
    job, terminal = trimmed([ASSET_A, ASSET_B], [])
    job["record"]["generator_route"] = "cloud"
    document = with_size(job, hosted=True)
    assert document["aspect_ratio"] is not None and document["size"] is None
    verdict = run(make_tree(tmp_path / "ok", job, terminal), profile=sized_profile())
    assert verdict["verdict"] == "PASS", verdict["failures"]
    assert verdict["checks"]["references"]["detail"]["output_size"]["sha256"] == document["sha256"]
    other, terminal = trimmed([ASSET_A, ASSET_B], [])
    other["record"]["generator_route"] = "cloud"
    with_size(other, hosted=True, asset=ASSET_B)
    verdict = run(make_tree(tmp_path / "wrong", other, terminal), profile=sized_profile())
    assert size_failure(verdict, "output_size_invalid")["problem"] == (
        "source_is_not_the_first_sent_reference"
    )


def test_a_hosted_job_follows_the_trim_head_whatever_the_verdicts_say(tmp_path: Path) -> None:
    """`reference_trim.sent` is the verified list (the pipeline writes it after the drops), so
    its head leads and the roster-keyed verdicts are never walked against it. The record
    taken from a real verified job is in `test_generation_output_size_pipeline.py`."""

    verdicts = {"R1": "drop_off_concept", "R2": "keep", "R3": "keep"}
    job, terminal = trimmed([ASSET_A, ASSET_B], [])
    job["record"]["generator_route"] = "cloud"
    job["record"]["reference_verification"] = {"status": "verified", "verdicts": verdicts}
    with_size(job, hosted=True, asset=ASSET_A)
    verdict = run(make_tree(tmp_path / "head", job, terminal), profile=sized_profile())
    assert verdict["verdict"] == "PASS", verdict["failures"]
    other, terminal = trimmed([ASSET_A, ASSET_B], [])
    other["record"]["generator_route"] = "cloud"
    other["record"]["reference_verification"] = {"status": "verified", "verdicts": verdicts}
    with_size(other, hosted=True, asset=ASSET_B)  # the second kept asset cannot lead
    verdict = run(make_tree(tmp_path / "second", other, terminal), profile=sized_profile())
    assert size_failure(verdict, "output_size_invalid")["problem"] == (
        "source_is_not_the_first_sent_reference"
    )


def test_a_self_hosted_size_is_bound_to_its_send_record_and_needs_one(tmp_path: Path) -> None:
    job = good_job()
    with_send(job)
    with_size(job)
    verdict = run(make_tree(tmp_path / "ok", job, good_terminal(job)), profile=sized_profile())
    assert verdict["verdict"] == "PASS", verdict["failures"]
    lonely = good_job()  # a self-hosted job whose send record is missing proves nothing
    with_size(lonely)
    verdict = run(make_tree(tmp_path / "lonely", lonely, good_terminal(lonely)))
    assert size_failure(verdict, "output_size_invalid")["problem"] == "source_without_send_record"


def test_a_missing_size_record_fails_when_the_profile_follows_the_first_reference(
    tmp_path: Path,
) -> None:
    job = good_job()
    verdict = run(
        make_tree(tmp_path / "bypassed", job, good_terminal(job)), profile=sized_profile()
    )
    assert ("references", "output_size_absent") in codes(verdict)
    cloud = good_job()
    cloud["record"]["generator_route"] = "cloud"
    verdict = run(
        make_tree(tmp_path / "cloud", cloud, good_terminal(cloud)), profile=sized_profile()
    )
    assert ("references", "output_size_absent") in codes(verdict)
    # A fixed policy, a profile without the block and a job that sent nothing expect none.
    fixed = sized_profile(policy="fixed")
    assert run(make_tree(tmp_path / "fixed", job, good_terminal(job)), profile=fixed)[
        "verdict"
    ] == ("PASS")
    assert run(make_tree(tmp_path / "older", job, good_terminal(job)))["verdict"] == "PASS"
    nothing_sent, terminal = trimmed([], [])
    verdict = run(make_tree(tmp_path / "none", nothing_sent, terminal), profile=sized_profile())
    assert ("references", "output_size_absent") not in codes(verdict)


@pytest.mark.parametrize(
    ("update", "problem"),
    [
        ({"policy": "fixed"}, "profile_mismatch_policy"),
        ({"pixel_budget": 262_144}, "profile_mismatch_pixel_budget"),
        ({"max_aspect_error": 0.02}, "profile_mismatch_max_aspect_error"),
        (
            {"aspect_clamp": {"enabled": True, "min": "1:2", "max": "2:1"}},
            "profile_mismatch_aspect_clamp",
        ),
    ],
)
def test_the_size_record_must_carry_the_loaded_profiles_block(
    tmp_path: Path, update: dict[str, Any], problem: str
) -> None:
    job = good_job()
    with_send(job)
    with_size(job)
    verdict = run(make_tree(tmp_path, job, good_terminal(job)), profile=sized_profile(**update))
    assert size_failure(verdict, "output_size_invalid")["problem"] == problem


def test_a_size_record_whose_fit_does_not_reproduce_is_refused(tmp_path: Path) -> None:
    from image_correction.generation_output_size import _digest

    job = good_job()
    with_send(job)
    document = with_size(job)
    fit = {**document["fit"], "width": 1344, "height": 768}
    body = {**document, "fit": fit, "size": "1344x768"}
    body["sha256"] = _digest({key: value for key, value in body.items() if key != "sha256"})
    job["record"]["output_size"] = body
    verdict = run(make_tree(tmp_path, job, good_terminal(job)), profile=sized_profile())
    assert size_failure(verdict, "output_size_invalid")["problem"] == "fit_differs"
