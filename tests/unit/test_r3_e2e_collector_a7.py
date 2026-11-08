"""COLLECTOR a7: promotion from a Claude Code CLI agent review plus the user overlay.

Fixtures are tiny synthetic PNGs collected through the labelled replay client and verdict files
written by the tests; no provider, no network. The invariant: an image is promoted only with
a seen, hash-bound, label-exact, unflagged agent approval, or an explicit user approval.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_r3_e2e_collector import EXAMPLE, prompts, reviewed_assets

from scripts.r3_e2e import review_references as r
from scripts.r3_e2e.tool_config import AgentReviewConfig, EvaluationConfig, ToolError
from tests.support.reference_model import model_session

LABEL = "claude-haiku-5-5 via Claude Code CLI (agent review)"
DECISION_ID = "238a"
CONCEPT = {"e2e-0": ["Basenji"]}
NOW = "2026-10-10T00:00:00+00:00"


def agent_config(cfg: EvaluationConfig, directory: str, **changes: Any) -> EvaluationConfig:
    fields: dict[str, Any] = {
        "directory": directory,
        "reviewer_label": LABEL,
        "batch_count": 1,
        "user_decisions_file": directory + "/user-decisions.json",
        "user_decision_id": DECISION_ID,
        "pm_spot_check_prefixes": ["0" * 12],
        "report_file": "data/private/r3-e2e/agent-review-report.json",
    }
    fields.update(changes)
    return cfg.model_copy(update={"agent_review": AgentReviewConfig(**fields)})


def verdict(digest: str, decision: str = "approved", **fields: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "sha256": digest,
        "seen": True,
        "concepts_shown": CONCEPT,
        "identifiable_person": False,
        "logo_or_trademark": False,
        "decision": decision,
        "reason": "synthetic reason",
        "quality_note": "synthetic note",
    }
    row.update(fields)
    return row


def write_inputs(
    root: Path,
    cfg: EvaluationConfig,
    rows: list[dict[str, Any]],
    overlay: list[tuple[str, str]] = (),  # type: ignore[assignment]
    *,
    reviewer: str = LABEL,
    batch: int = 1,
) -> None:
    assert cfg.agent_review is not None
    directory = root / cfg.agent_review.directory
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "verdicts-batch-1.json").write_text(
        json.dumps({"reviewer": reviewer, "rubric": "per-concept", "batch": batch, "images": rows}),
        encoding="utf-8",
    )
    quarantine = cfg.review.quarantine_directory
    (directory / "batch-1.json").write_text(
        json.dumps(
            [
                {
                    "sha256": row["sha256"],
                    "image_path": f"{quarantine}/{row['sha256']}/image.png",
                    "title": "File:Synthetic.png",
                    "concepts": CONCEPT,
                }
                for row in rows
            ]
        ),
        encoding="utf-8",
    )
    (directory / "user-decisions.json").write_text(
        json.dumps(
            {
                "schema": "r3-e2e-user-reference-decisions-v1",
                "decided_by": "user",
                "decision_id": DECISION_ID,
                "date": "2026-10-10",
                "basis": "synthetic",
                "images": [
                    {"page_number": n, "sha256": h, "decision": d, "haiku_reason": "synthetic"}
                    for n, (h, d) in enumerate(overlay, 1)
                ],
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Any:
    root = tmp_path_factory.mktemp("agent")
    cfg, assets = reviewed_assets(root, 2)
    return root, cfg, list(assets)


def plan(root: Path, cfg: EvaluationConfig) -> tuple[list[r.ReviewRecord], list[dict[str, Any]]]:
    quarantine = root / cfg.review.quarantine_directory
    assets = r.cached_assets(root, quarantine, cfg.collector, rights_model=model_session())
    selection = r.bound_selection(
        root, cfg, assets, prompts(), persist=False, rights_model=model_session()
    )
    return r.plan_agent_review(root, cfg, assets, selection, NOW)


def fresh(base: Any, rows: Any, overlay: Any = (), **kwargs: Any) -> Any:
    root, cfg, digests = base
    acfg = agent_config(cfg, f"agent-{uuid.uuid4().hex[:8]}")
    write_inputs(
        root, acfg, rows(digests), overlay(digests) if callable(overlay) else overlay, **kwargs
    )
    return root, acfg


def test_agent_approval_user_overlay_and_rejection_outcomes(base: Any) -> None:
    root, acfg = fresh(
        base,
        lambda d: [verdict(d[0]), verdict(d[1], "needs_user", logo_or_trademark=True)],
        lambda d: [(d[1], "approved")],
    )
    records, outcomes = plan(root, acfg)
    by_hash = {o["sha256"]: o for o in outcomes}
    first, second = (by_hash[h] for h in (records[0].sha256, records[1].sha256))
    assert (first["final_decision"], first["source"]) == ("approved", "agent")
    assert (second["final_decision"], second["source"]) == ("approved", "user_overlay")
    assert records[0].review_kind == "agent_review" and records[0].reviewer == LABEL
    prov = records[0].agent_provenance
    assert prov is not None and prov.user_decision_id is None and not prov.pm_spot_checked
    user = records[1].agent_provenance
    assert records[1].reviewer == "user" and user is not None
    assert user.user_decision_id == DECISION_ID and user.agent_decision == "needs_user"
    assert (
        user.verdict_sha256
        == hashlib.sha256(
            (
                root
                / acfg.agent_review.directory  # type: ignore[union-attr]
                / "verdicts-batch-1.json"
            ).read_bytes()
        ).hexdigest()
    )


def test_pm_spot_check_is_recorded_per_image(base: Any) -> None:
    root, cfg, digests = base
    acfg = agent_config(
        cfg, f"agent-{uuid.uuid4().hex[:8]}", pm_spot_check_prefixes=[digests[0][:12]]
    )
    write_inputs(root, acfg, [verdict(digests[0]), verdict(digests[1])])
    records, _ = plan(root, acfg)
    checked = [x.agent_provenance.pm_spot_checked for x in records]  # type: ignore[union-attr]
    assert checked == [True, False]


def test_flag_or_uncertainty_is_never_approved_without_the_user(base: Any) -> None:
    for fields in (
        {"identifiable_person": True},
        {"logo_or_trademark": True},
        {"identifiable_person": None},
        {"logo_or_trademark": None},
        {"concepts_shown": {}},
    ):
        root, acfg = fresh(base, lambda d, f=fields: [verdict(d[0], **f), verdict(d[1])])
        records, outcomes = plan(root, acfg)
        assert outcomes[0]["final_decision"] == "needs_user", fields
        assert outcomes[0]["source"] == "agent_downgraded"
        assert records[0].concepts == CONCEPT  # Assigned concepts, since nothing is approved.


@pytest.mark.parametrize(
    ("rows", "match"),
    [
        (lambda d: [verdict(d[0], seen=False), verdict(d[1])], "agent_image_not_seen"),
        (lambda d: [verdict("f" * 64), verdict(d[1])], "unknown_agent_verdict_image"),
        (lambda d: [verdict(d[0]), verdict(d[0])], "duplicate_agent_batch_row"),
    ],
)
def test_input_refusals(base: Any, rows: Any, match: str) -> None:
    root, acfg = fresh(base, rows)
    with pytest.raises(ToolError, match=match):
        plan(root, acfg)


def test_reviewer_label_and_batch_number_are_exact(base: Any) -> None:
    for kwargs in ({"reviewer": LABEL + " "}, {"reviewer": "claude-haiku-5-5"}, {"batch": 2}):
        root, acfg = fresh(base, lambda d: [verdict(d[0]), verdict(d[1])], **kwargs)
        with pytest.raises(ToolError, match="agent_reviewer_or_batch_mismatch"):
            plan(root, acfg)


def test_overlay_refusals(base: Any) -> None:
    root, acfg = fresh(
        base, lambda d: [verdict(d[0]), verdict(d[1])], lambda d: [(d[0], "approved")]
    )
    with pytest.raises(ToolError, match="user_decision_for_non_pending_image"):
        plan(root, acfg)
    root, acfg = fresh(
        base, lambda d: [verdict(d[0]), verdict(d[1])], lambda d: [("a" * 64, "approved")]
    )
    with pytest.raises(ToolError, match="user_decision_for_unknown_image"):
        plan(root, acfg)
    root, acfg = fresh(
        base,
        lambda d: [verdict(d[0], "needs_user"), verdict(d[1])],
        lambda d: [(d[0], "approved"), (d[0], "rejected")],
    )
    with pytest.raises(ToolError, match="duplicate_user_decision"):
        plan(root, acfg)
    root, acfg = fresh(base, lambda d: [verdict(d[0]), verdict(d[1])])
    wrong = acfg.model_copy(
        update={
            "agent_review": acfg.agent_review.model_copy(  # type: ignore[union-attr]
                update={"user_decision_id": "999"}
            )
        }
    )
    with pytest.raises(ToolError, match="user_decision_id_mismatch"):
        plan(root, wrong)


def test_invalid_named_files_are_never_read(base: Any) -> None:
    root, cfg, digests = base
    directory = f"agent-{uuid.uuid4().hex[:8]}"
    acfg = agent_config(cfg, directory)
    write_inputs(root, acfg, [verdict(digests[0]), verdict(digests[1])])
    # A leftover file from an unseen-image review sits beside the allowlisted inputs.
    (root / directory / "verdicts-part1.INVALID-unseen-images.json").write_text(
        "{not json", encoding="utf-8"
    )
    records, _ = plan(root, acfg)
    assert len(records) == 2
    with pytest.raises(ToolError):
        plan(root, agent_config(cfg, directory, batch_count=2))


def test_verdict_hash_is_recomputed_from_the_quarantine_bytes(base: Any) -> None:
    root, cfg, digests = base
    acfg = agent_config(cfg, f"agent-{uuid.uuid4().hex[:8]}")
    write_inputs(root, acfg, [verdict(digests[0]), verdict(digests[1])])
    quarantine = root / cfg.review.quarantine_directory
    assets = r.cached_assets(root, quarantine, cfg.collector, rights_model=model_session())
    selection = r.bound_selection(
        root, cfg, assets, prompts(), persist=False, rights_model=model_session()
    )
    image = quarantine / digests[0] / "image.png"
    original = image.read_bytes()
    try:
        # Bytes changed after the assets were loaded: the verdict no longer names them.
        image.write_bytes(original + b"x")
        with pytest.raises(ToolError, match="agent_verdict_hash_mismatch"):
            r.plan_agent_review(root, acfg, assets, selection, NOW)
    finally:
        image.write_bytes(original)


def test_one_image_in_two_batches_is_refused(base: Any) -> None:
    root, cfg, digests = base
    directory = f"agent-{uuid.uuid4().hex[:8]}"
    acfg = agent_config(cfg, directory, batch_count=2)
    write_inputs(root, acfg, [verdict(digests[0]), verdict(digests[1])])
    folder = root / directory
    second = json.loads((folder / "verdicts-batch-1.json").read_text(encoding="utf-8"))
    second["batch"] = 2
    (folder / "verdicts-batch-2.json").write_text(json.dumps(second), encoding="utf-8")
    (folder / "batch-2.json").write_text(
        (folder / "batch-1.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    with pytest.raises(ToolError, match="duplicate_agent_verdict"):
        plan(root, acfg)


def test_promotion_without_the_block_is_refused(base: Any) -> None:
    root, cfg, _ = base
    bare = cfg.model_copy(update={"agent_review": None})
    with pytest.raises(ToolError, match="agent_review_not_configured"):
        r.promote_agent_review(root, bare, rights_model=model_session())


def test_full_promotion_moves_only_approved_and_writes_the_report(tmp_path: Path) -> None:
    cfg, assets = reviewed_assets(tmp_path, 2)
    digests = list(assets)
    acfg = agent_config(cfg, "agent")
    write_inputs(
        tmp_path,
        acfg,
        [verdict(digests[0]), verdict(digests[1], "needs_user")],
        [(digests[1], "rejected")],
    )
    r.bound_selection(
        tmp_path,
        acfg,
        r.cached_assets(
            tmp_path,
            tmp_path / cfg.review.quarantine_directory,
            cfg.collector,
            rights_model=model_session(),
        ),
        prompts(),
        persist=True,
        rights_model=model_session(),
    )
    report = r.promote_agent_review(tmp_path, acfg, rights_model=model_session())
    assert (report["approved"], report["rejected"], report["needs_user"]) == (1, 1, 0)
    assert report["promoted_sha256s"] == [digests[0]]
    approved = tmp_path / cfg.review.approved_directory
    assert (approved / digests[0] / "approval.json").is_file()
    assert (tmp_path / cfg.review.quarantine_directory / digests[1] / "image.png").is_file()
    assert not (tmp_path / cfg.review.quarantine_directory / digests[0]).exists()
    report_file = acfg.agent_review.report_file  # type: ignore[union-attr]
    saved = json.loads((tmp_path / report_file).read_text(encoding="utf-8"))
    assert saved["by_source"] == {"approved:agent": 1, "rejected:user_overlay": 1}
    # The promoted store reloads through the standard approved-store validation.
    assert set(r.validated_approved(tmp_path, acfg, rights_model=model_session())) == {digests[0]}
    with pytest.raises(ToolError, match="agent_review_report_exists"):
        r.promote_agent_review(tmp_path, acfg, rights_model=model_session())


def manifest_double(*ids: str) -> Any:
    return SimpleNamespace(prompt_ids_requested=list(ids))


def agent_record(concepts: dict[str, list[str]]) -> r.ReviewRecord:
    prov = r.AgentProvenance(
        agent_reviewer=LABEL,
        agent_decision="approved",
        quality_note="",
        verdict_file="v.json",
        verdict_sha256="0" * 64,
        batch_file="b.json",
        batch_sha256="1" * 64,
        pm_spot_check_prefixes=[],
        pm_spot_checked=False,
        user_decision_id=None,
        user_decisions_sha256=None,
    )
    return r.ReviewRecord(
        sha256="2" * 64,
        manifest_sha256="3" * 64,
        context_sha256=r.agent_context_hash(concepts),
        concepts=concepts,
        decision="approved",
        reviewer=LABEL,
        reason="r",
        timestamp=NOW,
        review_kind="agent_review",
        agent_provenance=prov,
    )


def test_per_concept_binding_covers_only_the_shown_concepts() -> None:
    manifest = manifest_double("e2e-1", "e2e-2")
    source = {"e2e-1": ["a", "b"], "e2e-2": ["c"], "e2e-3": ["a"]}
    assert r.concepts_bound(manifest, agent_record({"e2e-1": ["a"]}), source)
    assert r.concepts_bound(manifest, agent_record({"e2e-1": ["a", "b"], "e2e-2": ["c"]}), source)
    assert not r.concepts_bound(manifest, agent_record({"e2e-3": ["a"]}), source)
    assert not r.concepts_bound(manifest, agent_record({"e2e-1": ["z"]}), source)
    assert not r.concepts_bound(manifest, agent_record({}), source)
    assert not r.concepts_bound(manifest, agent_record({"e2e-1": []}), source)
    tampered = agent_record({"e2e-1": ["a"]}).model_copy(update={"context_sha256": "4" * 64})
    assert not r.concepts_bound(manifest, tampered, source)


def test_record_kind_and_provenance_must_agree() -> None:
    good = agent_record({"e2e-1": ["a"]})
    with pytest.raises(ValueError):
        r.ReviewRecord.model_validate({**good.model_dump(), "agent_provenance": None})
    with pytest.raises(ValueError):
        r.ReviewRecord.model_validate({**good.model_dump(), "review_kind": "provider_api"})


DECISIONS = st.sampled_from(["approved", "rejected", "needs_user"])
FLAGS = st.sampled_from([True, False, None])


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    decision=DECISIONS,
    person=FLAGS,
    logo=FLAGS,
    seen_concepts=st.booleans(),
    overlay=st.sampled_from([None, "approved", "rejected"]),
)
def test_promotion_binding_invariant(
    base: Any, decision: str, person: Any, logo: Any, seen_concepts: bool, overlay: Any
) -> None:
    root, cfg, digests = base
    acfg = agent_config(cfg, f"agent-{uuid.uuid4().hex[:8]}")
    rows = [
        verdict(
            digests[0],
            decision,
            identifiable_person=person,
            logo_or_trademark=logo,
            concepts_shown=CONCEPT if seen_concepts else {},
        ),
        verdict(digests[1]),
    ]
    write_inputs(root, acfg, rows, [(digests[0], overlay)] if overlay else [])
    clean_agent_approval = (
        decision == "approved" and person is False and logo is False and seen_concepts
    )
    pending = decision == "needs_user" or (decision == "approved" and not clean_agent_approval)
    try:
        records, outcomes = plan(root, acfg)
    except ToolError as error:
        # Refused: an overlay on an image the agent did not leave pending, or a user approval
        # of an image with no concept the reviewer saw (nothing to index it under).
        assert overlay is not None, error
        assert not pending or (overlay == "approved" and not seen_concepts), error
        return
    first = outcomes[0]["final_decision"]
    if overlay is not None:
        assert pending and first == overlay
    else:
        assert first == (
            "approved" if clean_agent_approval else "needs_user" if pending else "rejected"
        )
    if first == "approved":
        assert clean_agent_approval or overlay == "approved"
        assert records[0].concepts and records[0].agent_provenance is not None
        by_user = overlay == "approved"
        assert (records[0].agent_provenance.user_decision_id is not None) == by_user


def example_with(**changes: Any) -> dict[str, Any]:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw["agent_review"] = {**raw["agent_review"], **changes}
    return raw


def test_example_declares_the_agent_review_block() -> None:
    cfg = EvaluationConfig.model_validate(example_with())
    assert cfg.agent_review is not None
    assert cfg.agent_review.reviewer_label == LABEL


OVERRIDES = {
    "directory": ".tmp/other-review",
    "reviewer_label": "other label",
    "batch_count": 7,
    "user_decisions_file": ".tmp/other-review/user.json",
    "user_decision_id": "999",
    "pm_spot_check_prefixes": ["abcdef012345"],
    "report_file": "data/private/r3-e2e/other-report.json",
}


@pytest.mark.parametrize(("field", "value"), OVERRIDES.items())
def test_agent_review_override(tmp_path: Path, field: str, value: Any) -> None:
    cfg = EvaluationConfig.model_validate(example_with(**{field: value}))
    cfg.validate_paths(tmp_path)
    assert getattr(cfg.agent_review, field) == value


@pytest.mark.parametrize("field", OVERRIDES)
def test_agent_review_field_is_required_and_typed(field: str) -> None:
    raw = example_with()
    del raw["agent_review"][field]
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(raw)
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(example_with(**{field: None}))


@pytest.mark.parametrize(
    "changes",
    [
        {"batch_count": 0},
        {"batch_count": True},
        {"reviewer_label": ""},
        {"reviewer_label": " padded "},
        {"pm_spot_check_prefixes": []},
        {"pm_spot_check_prefixes": ["abc"]},
        {"pm_spot_check_prefixes": ["ABCDEF012345"]},
        {"pm_spot_check_prefixes": ["abcdef012345", "abcdef012345"]},
        {"user_decision_id": ""},
    ],
)
def test_agent_review_refusals(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        EvaluationConfig.model_validate(example_with(**changes))


def test_agent_review_batch_count_has_no_source_ceiling() -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): the former 60-batch ceiling is a profile choice."""

    assert EvaluationConfig.model_validate(example_with(batch_count=61)).agent_review is not None


def test_agent_review_report_must_stay_outside_the_stores(tmp_path: Path) -> None:
    raw = example_with(report_file="data/private/r3-e2e/references/quarantine/report.json")
    with pytest.raises(ToolError):
        EvaluationConfig.model_validate(raw).validate_paths(tmp_path)


def test_block_is_optional() -> None:
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    del raw["agent_review"]
    assert EvaluationConfig.model_validate(raw).agent_review is None


def test_record_binds_only_the_shown_concepts_not_the_assigned_ones(base: Any) -> None:
    root, cfg, digests = base
    wide = [{**prompts()[0], "reference_queries": ["Basenji", "Beagle"]}]
    payload = json.dumps(wide).encode()
    (root / "wide-prompts.json").write_bytes(payload)
    wide_set = cfg.prompt_set.model_copy(
        update={"file": "wide-prompts.json", "sha256": hashlib.sha256(payload).hexdigest()}
    )
    acfg = agent_config(
        cfg.model_copy(update={"prompt_set": wide_set}), f"agent-{uuid.uuid4().hex[:8]}"
    )
    write_inputs(
        root,
        acfg,
        [verdict(digests[0]), verdict(digests[1], "needs_user", logo_or_trademark=True)],
        [(digests[1], "approved")],
    )
    batch_path = root / acfg.agent_review.directory / "batch-1.json"  # type: ignore[union-attr]
    rows = json.loads(batch_path.read_text(encoding="utf-8"))
    # The batch assigned two queries per image; the reviewer saw only the first (CONCEPT).
    for row in rows:
        row["concepts"] = {"e2e-0": ["Basenji", "Beagle"]}
    batch_path.write_text(json.dumps(rows), encoding="utf-8")
    assets = r.cached_assets(
        root, root / cfg.review.quarantine_directory, cfg.collector, rights_model=model_session()
    )
    selection = r.bound_selection(
        root, acfg, assets, wide, persist=False, rights_model=model_session()
    )
    records, outcomes = r.plan_agent_review(root, acfg, assets, selection, NOW)
    assert {o["source"] for o in outcomes} == {"agent", "user_overlay"}
    for record in records:
        assert record.decision == "approved"
        assert record.concepts == CONCEPT
        assert record.context_sha256 == r.agent_context_hash(CONCEPT)
