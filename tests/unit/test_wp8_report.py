"""WP8 scores, PM sample, three-column gallery and private artifact packet (unit, CPU).

Everything runs in a project-local copy of ``configs/`` and ``prompts/``. Candidate
images are tiny synthetic PNGs written through the run store; plan records, receipts,
debits, scores and reviewer files are test-owned typed inputs. No model, provider, GPU,
network or service runs here, and nothing here is live or quality evidence.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import random
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_wp8_evaluation import (  # noqa: F401  (wp8_root fixture import)
    CAPABILITY,
    DIGEST,
    FLUX,
    NOW,
    PLANNER,
    QWEN_ROUTE,
    SDXL,
    decision_payload,
    freeze_test_comparison,
    include_qwen,
    main_unit,
    plan_unit,
    prepare,
    slug,
    wp8_root,
    write_qwen_profile,
    write_settings,
)

from image_correction import wp8_report
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    NO_VERIFICATION_REPLAY_SEAM,
    PHASE_NOT_REACHED,
    QWEN_REQUALIFICATION_FAILED,
    STALE_QWEN_REASON,
    Outcome,
    ReferenceVariant,
    Stratum,
    ThinkingArm,
)
from image_correction.wp8_evaluation import (
    FrozenRun,
    UnitPlanRecord,
    WP8EvaluationError,
    admit_qwen,
    append_receipt,
    candidate_artifacts,
    load_frozen_run,
    load_receipts,
    load_unit_plan,
    make_row,
    persist_debit,
    plan_receipt,
    row_job_id,
    row_profile_id,
    score_path,
    seal_editor_families,
    seal_run,
    select_dilation,
    unit_id_for,
    validate_run,
    write_unit_plan,
)
from image_correction.wp8_live import (
    CANDIDATE_REJECTED_BY_REVIEW,
    EDITOR_INPUT_REFUSAL_CODES,
    EDITOR_INPUT_REFUSED,
    REVIEW_REFUSED_REASON,
    load_live_inputs,
    run_ground_phase,
)

ACCEPTED = wp8_report.EVALUATION_ACCEPTED_REASON
LABELS = ("SDXL", "FLUX.2 Klein", "Qwen-Image-2.1 (1536x1024)")


@dataclasses.dataclass(frozen=True)
class _FinalReportArtifactDouble:
    relative_path: str
    byte_count: int
    sha256: str


@pytest.mark.parametrize("reason", ["candidate_outcome_not_retry_safe", "unknown_stop_reason"])
def test_candidate_review_stop_accounting(
    wp8_root: Path,  # noqa: F811
    reason: str,
) -> None:
    run = prepare(wp8_root)
    slot = run.slot(slug("C04", SDXL))
    record = make_row(run, slot, stage="execute", outcome="review", reason_code=reason)
    processed = reason == "candidate_outcome_not_retry_safe"
    assert record.outcome is Outcome.REVIEW
    assert wp8_report._row_processed(slot, record, ground=None, admission=None) is processed
    accounting = wp8_report._accounting_verdict(
        [(slot, record)], ground={}, selection={}, admission=None
    )
    assert accounting.complete is processed
    assert accounting.pending == (() if processed else (slot.key.slug,))


def test_cancelled_not_retry_safe_stop_stays_unprocessed(wp8_root: Path) -> None:  # noqa: F811
    """The coordinator also stores this reason under CANCELLED; that pair is not allowlisted.

    Admitting it needs an explicit accounting decision, so a later allowlist edit must
    fail here instead of closing the row silently.
    """

    run = prepare(wp8_root)
    slot = run.slot(slug("C04", SDXL))
    record = make_row(
        run,
        slot,
        stage="execute",
        outcome="cancelled",
        reason_code="candidate_outcome_not_retry_safe",
    )
    assert record.outcome is Outcome.CANCELLED
    assert not wp8_report._row_processed(slot, record, ground=None, admission=None)
    accounting = wp8_report._accounting_verdict(
        [(slot, record)], ground={}, selection={}, admission=None
    )
    assert not accounting.complete and accounting.pending == (slot.key.slug,)


# Independent copy of the accounting decision: reason by the only outcome that may close it.
_EXPECTED_TERMINAL_STOPS = {
    Outcome.REVIEW: {
        "placement_review_required",
        "planning_requires_review",
        "plan_ready_not_authorized_for_frozen_disposition",
        "candidate_routes_exhausted",
        "candidate_outcome_not_retry_safe",
    },
    Outcome.UNSUPPORTED: {"candidate_route_unsupported"},
    Outcome.FAILED: {
        "watchdog_triggered",
        "watchdog_escalated",
        "candidate_artifact_invalid",
        "plan_review_dispatch_refused",
        "candidate_support_probe_failed",
        # R3-W editor-input and candidate-review refusals close a row as FAILED.
        "editor_input_refused:openai_images_server_code_prompt_too_long",
        "editor_input_refused:openai_images_server_code_reference_too_large",
        "editor_input_refused:openai_images_server_code_reference_size_not_multiple",
        "editor_input_refused:openai_images_server_code_reference_geometry_mismatch",
        "review_refused:candidate_review_invalid",
    },
    Outcome.TIMED_OUT: {"job_deadline_exceeded", "candidate_deadline_exceeded"},
    Outcome.CANCELLED: {"cancellation_acknowledged"},
}


def test_terminal_stop_allowlist_is_pinned_and_outcome_keyed(wp8_root: Path) -> None:  # noqa: F811
    assert {
        outcome: set(reasons) for outcome, reasons in wp8_report._TERMINAL_STOPS.items()
    } == _EXPECTED_TERMINAL_STOPS
    run = prepare(wp8_root)
    slot = run.slot(slug("C04", SDXL))
    base = make_row(run, slot, stage="execute", outcome="review", reason_code="unknown")
    for owner, reasons in _EXPECTED_TERMINAL_STOPS.items():
        for reason in sorted(reasons):
            for outcome in Outcome:
                row = base.model_copy(update={"reason_code": reason, "outcome": outcome})
                closed = wp8_report._row_processed(slot, row, ground=None, admission=None)
                assert closed is (outcome is owner), (outcome, reason)


def test_unknown_stop_reasons_remain_unprocessed(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    slot = run.slot(slug("C04", SDXL))
    record = make_row(run, slot, stage="execute", outcome="review", reason_code="unknown")

    @given(
        reason=st.from_regex(r"r3_unknown_[a-z]{1,20}", fullmatch=True),
        outcome=st.sampled_from(list(Outcome)),
    )
    def check(reason: str, outcome: Outcome) -> None:
        unknown = record.model_copy(update={"reason_code": reason, "outcome": outcome})
        assert not wp8_report._row_processed(slot, unknown, ground=None, admission=None)

    check()


@pytest.mark.parametrize("code", sorted(EDITOR_INPUT_REFUSAL_CODES))
def test_editor_input_refusal_renders_exact_code_and_counts_as_processed(
    wp8_root: Path,  # noqa: F811
    code: str,
) -> None:
    run = prepare(wp8_root)
    slot = run.slot(slug("C03", SDXL))
    row_slug = slot.key.slug
    record = plan_unit(run, unit_id_for(slot))
    append_receipt(run, plan_receipt(run, slot, record, case=None))
    job = row_job_id(run.run_id, row_slug)
    persist_debit(
        run,
        slot=slot,
        job_id=job,
        authorization_id=f"{job}-a",
        profile_id=row_profile_id(slot, run.settings),
        now=NOW,
    )
    freeze_test_comparison(run, slot)
    reason = f"{EDITOR_INPUT_REFUSED}:{code}"
    failed = make_row(
        run,
        slot,
        stage="execute",
        outcome="failed",
        reason_code=reason,
        generation_calls=1,
        job_id=job,
        parent_job_id=record.job_id,
        authorization_id=f"{job}-a",
        actual_lane="reviewed_plan",
        operator_assisted=True,
        seed=slot.seed,
    )
    append_receipt(run, failed)
    seal_run(run, now=NOW)
    reloaded = load_frozen_run(wp8_root, run.run_root_relative)
    model = wp8_report._build_model(reloaded, validate_run(wp8_root, run.run_root_relative), NOW)
    assert model.rows[row_slug].outcome is Outcome.FAILED
    assert wp8_report._row_processed(run.slot(row_slug), failed, ground=None, admission=None)
    stats = wp8_report._family_stats(model, SDXL, ReferenceVariant.WITHOUT)
    assert stats["editor_input_refused"] == 1
    assert stats["pipeline_accept"] == stats["visual_accept"] == 0
    text = gallery(wp8_root, wp8_report.render_report(reloaded, now=NOW))
    assert reason in text and "editor input refused" in text


def test_unknown_refusal_reason_never_closes_report_accounting(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row_slug = candidate(run, "C03", SDXL)
    last = load_receipts(run.store, row_slug)[-1][2]
    failed = last.model_copy(
        update={
            "outcome": Outcome.FAILED,
            "reason_code": "editor_input_refused:openai_images_server_code_unknown",
        }
    )
    assert not wp8_report._row_processed(run.slot(row_slug), failed, ground=None, admission=None)


def test_review_refusal_renders_counts_and_reloads(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    row_slug = candidate(run, "C03", SDXL)
    last = load_receipts(run.store, row_slug)[-1][2]
    failed = last.model_copy(
        update={
            "stage": "review",
            "outcome": Outcome.FAILED,
            "reason_code": REVIEW_REFUSED_REASON,
        }
    )
    append_receipt(run, failed)
    seal_run(run, now=NOW)
    reloaded = load_frozen_run(wp8_root, run.run_root_relative)
    model = wp8_report._build_model(reloaded, validate_run(wp8_root, run.run_root_relative), NOW)
    assert wp8_report._row_processed(run.slot(row_slug), failed, ground=None, admission=None)
    stats = wp8_report._family_stats(model, SDXL, ReferenceVariant.WITHOUT)
    assert stats["review_refused"] == 1 and stats["editor_input_refused"] == 0
    assert stats["pipeline_accept"] == stats["visual_accept"] == 0
    text = gallery(wp8_root, wp8_report.render_report(reloaded, now=NOW))
    assert REVIEW_REFUSED_REASON in text and "candidate review refused" in text


def png(name: str, size: tuple[int, int] = (8, 6)) -> bytes:
    """A tiny synthetic PNG whose colour derives from ``name`` (distinct digests)."""

    digest = hashlib.sha256(name.encode()).digest()
    buffer = io.BytesIO()
    Image.new("RGB", size, (digest[0], digest[1], digest[2])).save(buffer, format="PNG")
    return buffer.getvalue()


def candidate(
    run: FrozenRun,
    case_id: str,
    route: str,
    *,
    review: str | None = None,
    decision: bool = False,
    mask: bool = True,
) -> str:
    """One debited row with a stored raw, composite and support mask (typed inputs)."""

    slot = run.slot(slug(case_id, route))
    unit_id = unit_id_for(slot)
    record = load_unit_plan(run, unit_id) or plan_unit(run, unit_id)
    append_receipt(run, plan_receipt(run, slot, record, case=None))
    profile_id = row_profile_id(slot, run.settings)
    job = row_job_id(run.run_id, slot.key.slug)
    persist_debit(
        run, slot=slot, job_id=job, authorization_id=f"{job}-a", profile_id=profile_id, now=NOW
    )
    if decision:
        profile = run.profile(profile_id)
        expected = {
            "job_id": job,
            "actor_id": profile.development_actor_id,
            "expected_job_etag": DIGEST,
            "expected_bundle_sha256": DIGEST,
            "approved_plan_sha256": DIGEST,
            "authorization_id": f"{job}-a",
            "idempotency_key": f"{job}-register",
            "service_id": route,
            "capability_id": CAPABILITY,
            "editor_seed": slot.seed,
            "config_sha256": profile.config_sha256,
        }
        run.store.create_bytes(
            f"review/{slot.key.slug}.decision.json",
            json.dumps(decision_payload(expected)).encode(),
        )
    kinds = [("raw_candidate", "raw"), ("composite_candidate", "final")]
    freeze_test_comparison(run, slot)
    if mask:
        kinds.append(("support_mask", "mask"))
    artifacts = []
    for kind, name in kinds:
        stored = run.store.create_bytes(
            f"jobs/{slot.key.slug}/{name}.png", png(f"{run.run_id}-{slot.key.slug}-{name}")
        )
        artifacts.append(
            {
                "kind": kind,
                "relative_path": stored.relative_path,
                "sha256": stored.sha256,
                "byte_count": stored.byte_count,
                "media_type": "image/png",
            }
        )
    fields: dict[str, Any] = {
        "generation_calls": 1,
        "job_id": job,
        "parent_job_id": record.job_id,
        "authorization_id": f"{job}-a",
        "actual_lane": "reviewed_plan",
        "operator_assisted": True,
        "seed": slot.seed,
        "artifacts": artifacts,
        "timings": {"planning_seconds": 12.5, "candidate_seconds": 40.0, "total_seconds": 60.0},
    }
    append_receipt(
        run, make_row(run, slot, stage="execute", outcome="candidate_pending_review", **fields)
    )
    if review == "accept":
        append_receipt(
            run,
            make_row(run, slot, stage="review", outcome="review", reason_code=ACCEPTED, **fields),
        )
    elif review == "reject":
        append_receipt(
            run,
            make_row(
                run,
                slot,
                stage="review",
                outcome="rejected",
                reason_code=CANDIDATE_REJECTED_BY_REVIEW,
                **fields,
            ),
        )
    return slot.key.slug


def _build_model_with_summary(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    *,
    digest: str | None = None,
    decoder: Callable[[bytes], object] | None = None,
) -> wp8_report._Model:
    run = prepare(root)
    candidate(run, "C04", SDXL)
    seal_run(run, now=NOW)
    summary_ref = _FinalReportArtifactDouble(
        relative_path="jobs/test-owned-final-report.json",
        byte_count=len(payload),
        sha256=hashlib.sha256(payload).hexdigest() if digest is None else digest,
    )
    original_artifacts = wp8_report.candidate_artifacts
    monkeypatch.setattr(
        wp8_report,
        "candidate_artifacts",
        lambda chain: original_artifacts(chain) | {"final_report": summary_ref},
    )
    original_read_bytes = run.store.read_bytes

    def read_bytes(path: str, *, max_bytes: int) -> bytes:
        if path == summary_ref.relative_path:
            assert max_bytes == len(payload)
            return payload
        return original_read_bytes(path, max_bytes=max_bytes)

    monkeypatch.setattr(run.store, "read_bytes", read_bytes)
    if decoder is not None:
        monkeypatch.setattr(wp8_report, "json", SimpleNamespace(loads=decoder))
    return wp8_report._build_model(run, validate_run(root, run.run_root_relative), NOW)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"[" * 10_000 + b"]" * 10_000, "invalid"),
        (b"{broken", "invalid"),
        (b"\xff", "invalid"),
    ],
    ids=("deep-nesting", "invalid-json", "invalid-utf8"),
)
def test_build_model_refuses_invalid_final_report_summaries(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    message: str,
) -> None:
    with pytest.raises(WP8EvaluationError, match=message):
        _build_model_with_summary(wp8_root, monkeypatch, payload)


def test_build_model_checks_final_report_digest_before_decoding(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b'{"support_envelopes":[] }'
    decoder_calls: list[bytes] = []

    def decode(value: bytes) -> object:
        decoder_calls.append(value)
        raise AssertionError("decoder ran before digest verification")

    with pytest.raises(WP8EvaluationError, match="artifact changed"):
        _build_model_with_summary(wp8_root, monkeypatch, payload, digest="0" * 64, decoder=decode)
    assert decoder_calls == []


def test_build_model_accepts_valid_final_report_object(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _build_model_with_summary(wp8_root, monkeypatch, b'{"support_envelopes":[]}')
    assert any(row.support_envelopes == () for row in model.rows.values())


def mandatory(run: FrozenRun, case_id: str) -> list[str]:
    suite = load_live_inputs(run, require_verified_fixtures=False).suite
    return sorted(
        item.requirement_id for item in suite.case(case_id).requirements if item.mandatory
    )


def candidate_sha(run: FrozenRun, row: str, role: str) -> str:
    kind = "raw_candidate" if role == "raw" else "composite_candidate"
    return candidate_artifacts(load_receipts(run.store, row))[kind].sha256


def score_doc(
    run: FrozenRun,
    row: str,
    role: str,
    *,
    pm: bool = False,
    met: bool = True,
    naturalness: int = 3,
    severity: int | None = 0,
    rationale: str = "test-owned score",
) -> dict[str, Any]:
    scoring = run.settings.scoring
    scorer = scoring.pm_scorer if pm else scoring.primary_scorer
    return {
        "schema_version": "r2-wp8-score-v1",
        "run_id": run.run_id,
        "row_slug": row,
        "image_role": role,
        "candidate_sha256": candidate_sha(run, row, role),
        "rubric_sha256": scoring.rubric_sha256,
        "scorer": scorer.model_dump(mode="json"),
        "review_label": "agent review under user delegation",
        "scored_at": "2026-10-03T13:00:00+00:00",
        "inspection_scale": "canonical_and_final_display",
        "viewed": True,
        "semantic": 4 if met else 1,
        "preservation": 3,
        "naturalness": naturalness,
        "defect_severity": severity,
        "requirement_verdicts": [
            {"requirement_id": item, "verdict": "met" if met else "failed", "rationale": "t"}
            for item in mandatory(run, run.slot(row).key.case_id)
        ],
        "preservation_verdicts": [
            {
                "goal_id": "preserve-" + hashlib.sha256(b"Keep scene.").hexdigest()[:24],
                "verdict": "preserved",
                "rationale": "t",
            }
        ],
        "rationale": rationale,
    }


def import_doc(
    run: FrozenRun,
    scores: Sequence[dict[str, Any]],
    adjudications: Sequence[dict[str, Any]] = (),
) -> bytes:
    return json.dumps(
        {
            "schema_version": wp8_report.SCORE_IMPORT_SCHEMA,
            "run_id": run.run_id,
            "scores": list(scores),
            "adjudications": list(adjudications),
        }
    ).encode()


def primary_scores(run: FrozenRun, rows: dict[str, dict[str, Any]]) -> None:
    documents = [
        score_doc(run, row, role, **options)
        for row, options in rows.items()
        for role in ("raw", "final")
    ]
    assert wp8_report.import_scores(run, import_doc(run, documents)) == {
        "scores": len(documents),
        "adjudications": 0,
    }


def files_under(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def gallery(root: Path, result: dict[str, object]) -> str:
    return (root / str(result["gallery"])).read_text(encoding="utf-8")


def packet_html(root: Path, result: dict[str, object]) -> str:
    return (Path(root / str(result["packet"])).parent / "index.html").read_text(encoding="utf-8")


def test_defer_mode_gallery_has_three_columns_scores_sample_and_versions(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    c03_sdxl = candidate(run, "C03", SDXL, review="accept")
    c03_flux = candidate(run, "C03", FLUX, review="reject")
    c04 = candidate(run, "C04", SDXL)
    c06 = candidate(run, "C06", SDXL)
    c07 = candidate(run, "C07", FLUX)
    # Primary scores arrive before the seal (the dilation subset is selected from them).
    primary_scores(
        run,
        {
            c03_sdxl: {},
            c03_flux: {"met": False, "naturalness": 2},
            c04: {"naturalness": 4},
            c06: {},
            c07: {},
        },
    )
    with pytest.raises(WP8EvaluationError, match="seal the run"):
        wp8_report.render_report(run, now=NOW)
    seal_run(run, now=NOW)

    first: Any = wp8_report.render_report(run, now=NOW)
    assert first["report_version"] == "v001" and first["gallery_complete"] is False
    assert "the PM sample is not frozen" in first["blocking"]
    assert first["delivery_label"] == "two_editor"
    v001 = run.store.path("reports/v001")
    frozen_v001 = files_under(v001)

    sample_file = wp8_report.select_pm_sample(run, now=NOW)
    sample, _ = run.store.read_json(sample_file.relative_path)
    assert (sample["best_case"], sample["worst_case"]) == ("C04", "C03")
    remaining = sorted((row, role) for row in (c06, c07) for role in ("final", "raw"))
    assert sample["remaining_count"] == 4 and sample["sample_count"] == math.ceil(0.2 * 4)
    drawn = random.Random(run.settings.scoring.pm_sample_seed).sample(remaining, 1)
    listed = {(item["slug"], item["role"]): item["reason"] for item in sample["images"]}
    expected = {(row, role): "best_case" for row in (c04,) for role in ("raw", "final")}
    expected |= {
        (row, role): "worst_case" for row in (c03_sdxl, c03_flux) for role in ("raw", "final")
    }
    expected |= dict.fromkeys(drawn, "random_sample")
    assert listed == expected
    with pytest.raises(WP8EvaluationError, match="already frozen"):
        wp8_report.select_pm_sample(run, now=NOW)

    pm_scores = []
    for row, role in sorted(listed):
        disputed = (row, role) == (c03_flux, "final")
        options: dict[str, Any] = {"pm": True}
        if row == c03_flux and not disputed:
            options |= {"met": False, "naturalness": 2}
        if row == c04:
            options["naturalness"] = 4
        pm_scores.append(score_doc(run, row, role, **options))
    wp8_report.import_scores(run, import_doc(run, pm_scores))
    second: Any = wp8_report.render_report(run, now=NOW)
    assert second["report_version"] == "v002"
    assert "1 primary/PM disagreements await adjudication" in second["blocking"]
    assert "visual final: disputed" in gallery(wp8_root, second)

    primary_path = score_path(run, "wp8-primary-sol", c03_flux, "final")
    pm_path = score_path(run, "wp8-pm-opus", c03_flux, "final")
    adjudication = {
        "schema_version": wp8_report.ADJUDICATION_SCHEMA,
        "run_id": run.run_id,
        "row_slug": c03_flux,
        "image_role": "final",
        "candidate_sha256": candidate_sha(run, c03_flux, "final"),
        "primary_score_sha256": run.store.digest(primary_path)[0],
        "pm_score_sha256": run.store.digest(pm_path)[0],
        "adjudicator": run.settings.scoring.pm_scorer.model_dump(mode="json"),
        "review_label": "agent review under user delegation",
        "adjudicated_at": "2026-10-03T14:00:00+00:00",
        "visually_acceptable": False,
        "rationale": "the placed object misses c03-q2",
    }
    assert wp8_report.import_scores(run, import_doc(run, [], [adjudication])) == {
        "scores": 0,
        "adjudications": 1,
    }
    third: Any = wp8_report.render_report(run, now=NOW)
    assert third["report_version"] == "v003"
    assert third["gallery_complete"] is False
    assert third["completeness"]["scoring"] is True
    # Regeneration is create-only: earlier versions keep their exact bytes.
    assert files_under(v001) == frozen_v001

    html_text = gallery(wp8_root, third)
    assert "<title>WP8 Editor Comparison</title>" in html_text
    for label in LABELS:
        assert f"<th>{label}</th>" in html_text
    assert "Two-editor scope: SDXL, FLUX.2 Klein" in html_text
    assert "excluded (decision 125, defer_stale)" in html_text
    assert STALE_QWEN_REASON in html_text
    assert "no editor dispatch" in html_text
    assert "adjudication by wp8-pm-opus: not accepted" in html_text
    assert ACCEPTED in html_text and CANDIDATE_REJECTED_BY_REVIEW in html_text
    assert "Gallery INCOMPLETE" in html_text
    # The local gallery links the run-store images relatively; nothing is remote.
    raw_link = f"../../jobs/{c04}/raw.png"
    assert f'src="{raw_link}"' in html_text
    target = (v001.parent / "v003" / raw_link).resolve()
    assert target == run.store.path(f"jobs/{c04}/raw.png").resolve()
    assert "://" not in html_text

    receipt, _ = run.store.read_json("reports/v003/report.json")
    assert receipt["delivery_label"] == "two_editor"
    assert receipt["qwen_phase_status"] == "excluded"
    assert (
        receipt["manifest_sha256"]
        == validate_run(wp8_root, run.run_root_relative)["manifest_sha256"]
    )
    assert len(receipt["scores"]) == 10 + 7
    packet, packet_sha = run.store.read_json("reports/v003/artifact-packet/packet.json")
    assert receipt["packet"]["sha256"] == packet_sha
    assert packet["delivery_status"] == "not_published"
    packet_dir = run.store.path("reports/v003/artifact-packet")
    assert len(packet["assets"]) == 15  # five rows: raw, composite and support mask each
    for item in packet["assets"]:
        data = (packet_dir / item["path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item["sha256"] == Path(item["path"]).stem
    index = packet_html(wp8_root, third)
    assert index.count('src="assets/') == 15 and "://" not in index
    assert "jobs/" not in index

    with pytest.raises(WP8EvaluationError, match=r"private claude\.ai artifact"):
        wp8_report.record_delivery(run, "v003", "http://claude.ai/artifact/abc", now=NOW)
    delivered = wp8_report.record_delivery(
        run, "v003", "https://claude.ai/code/artifact/0f6e-11aa", now=NOW
    )
    delivery, _ = run.store.read_json(delivered.relative_path)
    assert delivery["packet_sha256"] == packet_sha and delivery["visibility"] == "private"
    with pytest.raises(WP8EvaluationError, match="already exists"):
        wp8_report.record_delivery(run, "v003", "https://claude.ai/artifact/abc", now=NOW)


@pytest.mark.parametrize(
    "url",
    [
        "http://claude.ai/artifact/abc",
        "https://claude.ai.example/artifact/abc",
        "https://example.com/artifact/abc",
        "https://claude.ai/artifact/abc?share=1",
        "https://claude.ai/artifact/abc#frag",
        "https://user@claude.ai/artifact/abc",
        "https://claude.ai:8443/artifact/abc",
        "https://claude.ai/chat/abc",
        "https://claude.ai/artifact/",
        "https://claude.ai/artifact/abc/extra",
        "https://claude.ai/artifact/" + "a" * 600,
    ],
)
def test_delivery_receipt_accepts_only_a_private_claude_artifact_link(
    wp8_root: Path,  # noqa: F811
    url: str,
) -> None:
    run = prepare(wp8_root)
    seal_run(run, now=NOW)
    wp8_report.render_report(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match=r"private claude\.ai artifact"):
        wp8_report.record_delivery(run, "v001", url, now=NOW)
    assert not run.store.exists("reports/v001/delivery-receipt.json")


def test_delivery_receipt_reverifies_every_packet_file(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C03", SDXL)
    seal_run(run, now=NOW)
    wp8_report.render_report(run, now=NOW)
    for version in ("v1", "v000x", "../v001"):
        with pytest.raises(WP8EvaluationError, match="look like v001"):
            wp8_report.record_delivery(run, version, "https://claude.ai/artifact/a", now=NOW)
    with pytest.raises(WP8EvaluationError, match="does not exist"):
        wp8_report.record_delivery(run, "v002", "https://claude.ai/artifact/a", now=NOW)
    asset = run.store.path(
        f"reports/v001/artifact-packet/assets/{candidate_sha(run, row, 'raw')}.png"
    )
    asset.write_bytes(png("tampered"))
    with pytest.raises(WP8EvaluationError, match="packet file changed"):
        wp8_report.record_delivery(run, "v001", "https://claude.ai/artifact/a", now=NOW)


def _include_run(root: Path, checker: Callable[[str], dict[str, object]]) -> FrozenRun:
    write_settings(root, include_qwen)
    write_qwen_profile(root)
    run = prepare(root)
    candidate(run, "C03", SDXL, review="accept")
    seal_editor_families(run, now=NOW)
    admit_qwen(run, evidence_checker=checker, now=NOW)
    return load_frozen_run(root, run.run_root_relative)


def test_include_mode_three_editor_gallery_shows_only_this_runs_qwen_results(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = _include_run(wp8_root, lambda path: {"bindings": "OK", "composition": "OK"})
    qwen = candidate(run, "C03", QWEN_ROUTE)
    seal_run(run, now=NOW)
    result: Any = wp8_report.render_report(run, now=NOW)
    assert result["delivery_label"] == "three_editor"
    html_text = gallery(wp8_root, result)
    assert "Three-editor scope: " + ", ".join(LABELS) in html_text
    assert "ran in its separate decision-131 phase" in html_text
    assert "did not run in this delivery" not in html_text
    assert candidate_sha(run, qwen, "raw")[:12] in html_text
    assert f"../../jobs/{qwen}/final.png" in html_text
    # Unscored images block completeness; they are never shown as accepted.
    assert result["blocking"][:2] == [
        "4 emitted images have no primary score",
        "the PM sample is not frozen",
    ]
    assert "visual raw: unscored" in html_text
    receipt, _ = run.store.read_json("reports/v001/report.json")
    assert (receipt["delivery_label"], receipt["qwen_phase_status"]) == ("three_editor", "ran")


def test_refused_qwen_admission_renders_not_run_and_the_two_editor_label(
    wp8_root: Path,  # noqa: F811
) -> None:
    def stale(path: str) -> dict[str, object]:
        raise WP8EvaluationError("MISMATCH qwen <b>evidence</b>")

    run = _include_run(wp8_root, stale)
    seal_run(run, now=NOW)
    result = wp8_report.render_report(run, now=NOW)
    assert result["delivery_label"] == "two_editor"
    html_text = gallery(wp8_root, result)
    assert "Two-editor scope: SDXL, FLUX.2 Klein" in html_text
    assert f"refused at admission: {QWEN_REQUALIFICATION_FAILED}" in html_text
    assert "MISMATCH qwen &lt;b&gt;evidence&lt;/b&gt;" in html_text
    assert "<b>evidence" not in html_text
    assert html_text.count(QWEN_REQUALIFICATION_FAILED) >= 14
    receipt, _ = run.store.read_json("reports/v001/report.json")
    assert receipt["qwen_phase_status"] == "refused"


def test_unreached_qwen_phase_is_reported_not_run(
    wp8_root: Path,  # noqa: F811
) -> None:
    write_settings(wp8_root, include_qwen)
    run = prepare(wp8_root)
    seal_editor_families(run, now=NOW)
    seal_run(run, now=NOW)
    html_text = gallery(wp8_root, wp8_report.render_report(run, now=NOW))
    assert "admission not reached: rows not_run" in html_text


def test_c2_blocked_rows_render_their_real_outcome_and_never_enable_approved_scope(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = prepare(wp8_root)
    plan_unit(run, main_unit("C02"), state="needs_review", reason="missing_object_host_absent")
    plan_unit(run, main_unit("C05"), state="needs_review", reason="placement_review_required")
    for case_id in ("C02", "C05"):
        for route in (SDXL, FLUX):
            slot = run.slot(slug(case_id, route))
            record = load_unit_plan(run, main_unit(case_id))
            assert record is not None
            append_receipt(run, plan_receipt(run, slot, record, case=None))
    gate = run_ground_phase(run, load_live_inputs(run, require_verified_fixtures=False))
    assert gate["status"] == "not_passed"
    seal_run(run, now=NOW)
    html_text = gallery(wp8_root, wp8_report.render_report(run, now=NOW))
    assert "C2 disposition: blocked" in html_text
    assert "approved_scope: not enabled in this run (C2 BLOCKED: never enabled)" in html_text
    assert "live grounding gate: not_passed" in html_text
    assert "missing_object_host_absent" in html_text
    assert "placement_review_required" in html_text
    assert html_text.count(C2_BLOCKED_REASON) >= 4
    c02 = html_text[html_text.index('id="case-C02"') : html_text.index('id="case-C03"')]
    assert c02.count('<span class="badge warn">review</span>') == 2
    assert "approved_scope: enabled" not in html_text

    # A grounding record that claims approved_scope is never rendered as such.
    monkeypatch.setattr(
        wp8_report, "load_ground_record", lambda run: {"approved_scope_enabled": True}
    )
    with pytest.raises(WP8EvaluationError, match="enables approved_scope"):
        wp8_report.render_report(run, now=NOW)
    assert not run.store.exists("reports/v002")


def test_reviewer_text_is_escaped_and_custom_labels_and_formats_apply(
    wp8_root: Path,  # noqa: F811
) -> None:
    def custom(raw: dict[str, Any]) -> None:
        raw["delivery"]["column_labels"] = {
            "sdxl": "Editor A",
            "flux2_klein": "Editor B",
            "qwen_image_2_1": "Editor C",
        }
        raw["delivery"]["allowed_asset_formats"] = ["jpeg"]

    write_settings(wp8_root, custom)
    run = prepare(wp8_root)
    row = candidate(run, "C04", SDXL)
    hostile = '<script>alert(1)</script><img src="https://x.test/a.png" onerror="x">'
    wp8_report.import_scores(
        run,
        import_doc(
            run,
            [score_doc(run, row, role, rationale=hostile) for role in ("raw", "final")],
        ),
    )
    seal_run(run, now=NOW)
    result = wp8_report.render_report(run, now=NOW)
    for text in (gallery(wp8_root, result), packet_html(wp8_root, result)):
        assert "<script" not in text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
        assert '<img src="https://' not in text
        for label in ("Editor A", "Editor B", "Editor C"):
            assert f"<th>{label}</th>" in text
        assert "<th>SDXL</th>" not in text
    # PNG is not an approved delivery format here: the packet carries no asset.
    packet, _ = run.store.read_json("reports/v001/artifact-packet/packet.json")
    assert packet["assets"] == []
    assert "format not approved for delivery" in packet_html(wp8_root, result)
    assert 'src="../../jobs/' in gallery(wp8_root, result)


def _sealed_with_scores(root: Path) -> tuple[FrozenRun, str]:
    run = prepare(root)
    row = candidate(run, "C04", SDXL)
    seal_run(run, now=NOW)
    return run, row


def _drop(document: dict[str, Any], key: str) -> dict[str, Any]:
    return {name: value for name, value in document.items() if name != key}


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda run, doc: doc | {"run_id": "other"}, "no emitted image"),
        (lambda run, doc: doc | {"row_slug": slug("C05", SDXL)}, "no emitted image"),
        (lambda run, doc: doc | {"candidate_sha256": "9" * 64}, "binds another candidate"),
        (lambda run, doc: doc | {"rubric_sha256": "8" * 64}, "another rubric"),
        (
            lambda run, doc: doc | {"scorer": doc["scorer"] | {"model_id": "gpt-6-luna"}},
            "unconfigured scorer",
        ),
        (
            lambda run, doc: (
                doc
                | {
                    "scorer": run.settings.scoring.pm_scorer.model_dump(mode="json"),
                    "review_label": "agent review under user delegation",
                }
            ),
            "outside the sample",
        ),
        (
            lambda run, doc: doc | {"requirement_verdicts": doc["requirement_verdicts"][:1]},
            "exactly the mandatory requirements",
        ),
        (
            lambda run, doc: (
                doc
                | {
                    "requirement_verdicts": [
                        *doc["requirement_verdicts"],
                        {"requirement_id": "c03-q1", "verdict": "met", "rationale": "t"},
                    ]
                }
            ),
            "exactly the mandatory requirements",
        ),
        (lambda run, doc: doc | {"viewed": False}, "invalid record"),
        (lambda run, doc: doc | {"scored_at": "2026-10-03T13:00:00"}, "invalid record"),
        (lambda run, doc: _drop(doc, "rationale"), "invalid record"),
        (lambda run, doc: doc | {"semantic": 5}, "invalid record"),
    ],
    ids=[
        "other-run",
        "unemitted-row",
        "other-candidate",
        "other-rubric",
        "other-scorer-model",
        "pm-before-sample",
        "missing-mandatory",
        "foreign-requirement",
        "not-viewed",
        "naive-time",
        "missing-field",
        "out-of-scale",
    ],
)
def test_score_import_refuses_an_unbound_record_and_writes_nothing(
    wp8_root: Path,  # noqa: F811
    mutate: Callable[[FrozenRun, dict[str, Any]], dict[str, Any]],
    message: str,
) -> None:
    run, row = _sealed_with_scores(wp8_root)
    good = score_doc(run, row, "raw")
    bad = mutate(run, score_doc(run, row, "final"))
    with pytest.raises(WP8EvaluationError, match=message):
        wp8_report.import_scores(run, import_doc(run, [good, bad]))
    assert run.store.list("scores") == ()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"{", "strict bounded JSON"),
        (b'{"schema_version": 1, "schema_version": 2}', "strict bounded JSON"),
        (json.dumps({"schema_version": "x"}).encode(), "fields differ"),
        (
            json.dumps(
                {"schema_version": "x", "run_id": "t1", "scores": [], "adjudications": []}
            ).encode(),
            "another schema or run",
        ),
        (
            json.dumps(
                {
                    "schema_version": wp8_report.SCORE_IMPORT_SCHEMA,
                    "run_id": "t1",
                    "scores": {},
                    "adjudications": [],
                }
            ).encode(),
            "lists are invalid",
        ),
        (
            json.dumps(
                {
                    "schema_version": wp8_report.SCORE_IMPORT_SCHEMA,
                    "run_id": "t1",
                    "scores": [],
                    "adjudications": [],
                }
            ).encode(),
            "is empty",
        ),
    ],
    ids=["truncated", "duplicate-key", "fields", "schema", "not-a-list", "empty"],
)
def test_score_import_envelope_is_strict(
    wp8_root: Path,  # noqa: F811
    payload: bytes,
    message: str,
) -> None:
    run, _ = _sealed_with_scores(wp8_root)
    with pytest.raises(WP8EvaluationError, match=message):
        wp8_report.import_scores(run, payload)


def test_non_default_scorer_identity_binds_the_imported_scores(
    wp8_root: Path,  # noqa: F811
) -> None:
    def astra(raw: dict[str, Any]) -> None:
        raw["scoring"]["primary_scorer"].update(
            scorer_id="wp8-primary-astra", model_id="gpt-6-astra"
        )

    write_settings(wp8_root, astra)
    run, row = _sealed_with_scores(wp8_root)
    example = {
        "scorer_id": "wp8-primary-sol",
        "host": "codex",
        "model_id": "gpt-6.1-sol",
        "role": "primary",
    }
    with pytest.raises(WP8EvaluationError, match="unconfigured scorer"):
        wp8_report.import_scores(
            run, import_doc(run, [score_doc(run, row, "raw") | {"scorer": example}])
        )
    wp8_report.import_scores(run, import_doc(run, [score_doc(run, row, "raw")]))
    assert run.store.list("scores/wp8-primary-astra") == (f"{row}--raw.json",)


def with_limits(run: FrozenRun, **changes: int) -> FrozenRun:
    limits = run.settings.limits.model_copy(update=changes)
    return dataclasses.replace(run, settings=run.settings.model_copy(update={"limits": limits}))


def with_paths(run: FrozenRun, **changes: str) -> FrozenRun:
    paths = run.settings.paths.model_copy(update=changes)
    return dataclasses.replace(run, settings=run.settings.model_copy(update={"paths": paths}))


def test_score_import_bounds_duplicates_and_create_only(
    wp8_root: Path,  # noqa: F811
) -> None:
    run, row = _sealed_with_scores(wp8_root)
    raw = score_doc(run, row, "raw")
    with pytest.raises(WP8EvaluationError, match="already recorded"):
        wp8_report.import_scores(run, import_doc(run, [raw, raw]))
    wp8_report.import_scores(run, import_doc(run, [raw]))
    with pytest.raises(WP8EvaluationError, match="already recorded"):
        wp8_report.import_scores(run, import_doc(run, [raw]))
    final = score_doc(run, row, "final")
    bounded = with_limits(run, max_rows=1)
    with pytest.raises(WP8EvaluationError, match="record bound"):
        wp8_report.import_scores(bounded, import_doc(run, [final] * 5))
    small = with_limits(run, max_score_bytes=256)
    with pytest.raises(WP8EvaluationError, match="exceeds max_score_bytes"):
        wp8_report.import_scores(small, import_doc(run, [final]))
    assert run.store.list(f"scores/{run.settings.scoring.primary_scorer.scorer_id}") == (
        f"{row}--raw.json",
    )


def test_adjudication_needs_both_bound_scores_and_a_disagreement(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C04", SDXL)
    primary_scores(run, {row: {}})
    seal_run(run, now=NOW)
    wp8_report.select_pm_sample(run, now=NOW)
    pm_agree = score_doc(run, row, "raw", pm=True)
    pm_disagree = score_doc(run, row, "final", pm=True, met=False)
    wp8_report.import_scores(run, import_doc(run, [pm_agree, pm_disagree]))
    scorer = run.settings.scoring

    def adjudication(role: Literal["raw", "final"], **changes: Any) -> dict[str, Any]:
        document = {
            "schema_version": wp8_report.ADJUDICATION_SCHEMA,
            "run_id": run.run_id,
            "row_slug": row,
            "image_role": role,
            "candidate_sha256": candidate_sha(run, row, role),
            "primary_score_sha256": run.store.digest(
                score_path(run, scorer.primary_scorer.scorer_id, row, role)
            )[0],
            "pm_score_sha256": run.store.digest(
                score_path(run, scorer.pm_scorer.scorer_id, row, role)
            )[0],
            "adjudicator": scorer.pm_scorer.model_dump(mode="json"),
            "review_label": "agent review under user delegation",
            "adjudicated_at": "2026-10-03T14:00:00+00:00",
            "visually_acceptable": True,
            "rationale": "test-owned adjudication",
        }
        return document | changes

    for document, message in (
        (adjudication("raw"), "needs a primary/PM disagreement"),
        (adjudication("final", pm_score_sha256="7" * 64), "binds other score records"),
        (adjudication("final", candidate_sha256="7" * 64), "another candidate or adjudicator"),
        (
            adjudication("final", adjudicator=scorer.primary_scorer.model_dump(mode="json")),
            "another candidate or adjudicator",
        ),
        (adjudication("final", adjudicated_at="2026-10-03T14:00:00"), "invalid record"),
        (adjudication("final", row_slug=slug("C05", SDXL)), "no emitted image"),
    ):
        with pytest.raises(WP8EvaluationError, match=message):
            wp8_report.import_scores(run, import_doc(run, [], [document]))
    assert run.store.list("adjudications") == ()
    wp8_report.import_scores(run, import_doc(run, [], [adjudication("final")]))
    model = wp8_report._build_model(run, validate_run(wp8_root, run.run_root_relative), NOW)
    [view] = [item for item in model.rows[row].images if item.role == "final"]
    assert view.verdict == "accepted" and view.adjudication is not None
    assert model.completeness["scoring"] is True
    assert model.completeness["run_accounting"] is False


def test_pm_sample_needs_a_sealed_fully_scored_run(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    with pytest.raises(WP8EvaluationError, match="seal the run"):
        wp8_report.select_pm_sample(run, now=NOW)
    seal_run(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match="emitted no image"):
        wp8_report.select_pm_sample(run, now=NOW)

    other = prepare(wp8_root, run_id="t2")
    row = candidate(other, "C04", SDXL)
    wp8_report.import_scores(other, import_doc(other, [score_doc(other, row, "raw")]))
    seal_run(other, now=NOW)
    with pytest.raises(WP8EvaluationError, match="1 emitted images have no primary score"):
        wp8_report.select_pm_sample(other, now=NOW)
    assert not other.store.exists(wp8_report.PM_SAMPLE_NAME)


def test_non_default_sample_fraction_and_gallery_name_apply(
    wp8_root: Path,  # noqa: F811
) -> None:
    def custom(raw: dict[str, Any]) -> None:
        raw["scoring"]["pm_sample_fraction"] = 0.5
        raw["scoring"]["pm_sample_seed"] = 7
        raw["paths"]["html_name"] = "gallery.html"

    write_settings(wp8_root, custom)
    run = prepare(wp8_root)
    worst = candidate(run, "C03", SDXL)
    best = candidate(run, "C04", SDXL)
    others = (candidate(run, "C06", SDXL), candidate(run, "C07", FLUX))
    primary_scores(
        run,
        {
            worst: {"met": False, "naturalness": 2},
            best: {"naturalness": 4},
            others[0]: {},
            others[1]: {},
        },
    )
    seal_run(run, now=NOW)
    sample, _ = run.store.read_json(wp8_report.select_pm_sample(run, now=NOW).relative_path)
    # ceil(0.5 x 4) = 2 random images; the example's 0.2 draws 1.
    assert sample["fraction"] == 0.5
    assert sample["remaining_count"] == 4 and sample["sample_count"] == 2
    remaining = sorted((row, role) for row in others for role in ("final", "raw"))
    drawn = {
        (item["slug"], item["role"])
        for item in sample["images"]
        if item["reason"] == "random_sample"
    }
    assert drawn == set(random.Random(7).sample(remaining, 2)) and sample["seed"] == 7
    result = wp8_report.render_report(run, now=NOW)
    assert str(result["gallery"]).endswith("/reports/v001/gallery.html")
    assert "<table" in gallery(wp8_root, result)
    assert not run.store.exists("reports/v001/comparison.html")


def test_non_default_output_names_and_run_root_apply(
    wp8_root: Path,  # noqa: F811
) -> None:
    def moved(raw: dict[str, Any]) -> None:
        raw["paths"].update(
            run_root="runs/wp8-alternate/{run_id}",
            manifest_name="seal.json",
            score_directory="ratings",
            artifact_packet_directory="delivery-packet",
        )

    write_settings(wp8_root, moved)
    run = prepare(wp8_root)
    assert run.run_root_relative == "runs/wp8-alternate/t1"
    row = candidate(run, "C04", SDXL)
    wp8_report.import_scores(
        run, import_doc(run, [score_doc(run, row, role) for role in ("raw", "final")])
    )
    scorer = run.settings.scoring.primary_scorer.scorer_id
    assert run.store.list(f"ratings/{scorer}") == (f"{row}--final.json", f"{row}--raw.json")
    seal_run(run, now=NOW)
    assert run.store.exists("seal.json") and not run.store.exists("manifest.json")
    result = wp8_report.render_report(run, now=NOW)
    assert str(result["packet"]).startswith("runs/wp8-alternate/t1/")
    assert str(result["packet"]).endswith("/reports/v001/delivery-packet/packet.json")
    assert not run.store.exists("reports/v001/artifact-packet")


def test_dilation_section_shows_each_width_against_its_baseline(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C03", SDXL, decision=True)
    primary_scores(run, {row: {"severity": 3}})
    select_dilation(run, now=NOW)
    seal_run(run, now=NOW)
    html_text = gallery(wp8_root, wp8_report.render_report(run, now=NOW))
    assert f"{SDXL}: selected" in html_text and f"{FLUX}: not_run no_eligible_defect" in html_text
    assert "C03 N severity 3: each width compared independently with 0 px" in html_text
    for heading in ("0 px baseline", "2 px", "4 px"):
        assert f"<h4>{heading}</h4>" in html_text


def _unit(
    run: FrozenRun, unit_id: str, *, missing: tuple[str, ...] = (), seconds: float = 12.5
) -> UnitPlanRecord:
    """A settled planning job with scored expectations (typed test input)."""

    unit = run.unit(unit_id)
    evidence = run.store.create_json(f"plan/{unit_id}.evidence.json", {"reason_codes": []})
    record = UnitPlanRecord(
        schema_version="r2-wp8-unit-plan-v1",
        run_id=run.run_id,
        unit_id=unit_id,
        job_id=unit.job_id,
        profile_id=unit.profile_id,
        state="awaiting_plan_review",
        reason_code=None,
        etag="c" * 64,
        bundle_sha256=None,
        bundle_path=None,
        planning_evidence_sha256=evidence.sha256,
        planning_evidence_path=evidence.relative_path,
        audit_plan_sha256=DIGEST,
        recommendation="edit",
        expectation_status="scored",
        missing_expectations=missing,
        mismatched_expectations=(),
        route_safe=True,
        planning_seconds=seconds,
        submitted_at="2026-10-03T12:00:00+00:00",
        settled_at="2026-10-03T12:01:00+00:00",
    )
    write_unit_plan(run, record)
    return record


def _thinking_run(
    root: Path,
    run_id: str,
    *,
    off_missing: tuple[str, ...],
    on_missing: tuple[str, ...],
    on: float,
    stage_evidence: bool = True,
) -> wp8_report._Model:
    run = prepare(root, run_id=run_id)
    thinking = run.slot(slug("C03", PLANNER, stratum="thinking", arm="planner_on"))
    on_record = _unit(run, unit_id_for(thinking), missing=on_missing, seconds=on)
    on_row = plan_receipt(run, thinking, on_record, case=None)
    edit = run.slot(slug("C03", SDXL))
    off_record = _unit(run, main_unit("C03"), missing=off_missing, seconds=12.5)
    off_row = plan_receipt(run, edit, off_record, case=None)
    for row, seconds, missing in ((on_row, on, on_missing), (off_row, 12.5, off_missing)):
        payload = row.model_dump(mode="json")
        if stage_evidence:
            payload["planning"]["stage_measurements"] = [
                {
                    "stage": "planner",
                    "input_sha256": DIGEST,
                    "attempts": 1,
                    "seconds": seconds,
                    "failed": bool(missing),
                }
            ]
        append_receipt(run, type(row).model_validate(payload))
    seal_run(run, now=NOW)
    return wp8_report._build_model(run, validate_run(root, run.run_root_relative), NOW)


def _only_measured(model: wp8_report._Model) -> wp8_report._Model:
    """Drop the arm's unreached rows (as if every other case had not been planned)."""

    rows = {
        key: row
        for key, row in model.rows.items()
        if not (
            row.slot.key.experiment_stratum is Stratum.THINKING
            and row.slot.key.thinking_arm is ThinkingArm.PLANNER_ON
            and row.outcome is Outcome.NOT_RUN
        )
    }
    return dataclasses.replace(model, rows=rows)


def test_thinking_gate_enables_only_a_paired_fix_within_the_time_ratio(
    wp8_root: Path,  # noqa: F811
) -> None:
    model = _thinking_run(wp8_root, "t1", off_missing=("c03-q1",), on_missing=(), on=20.0)
    planner, audit, verification = wp8_report.thinking_summary(model)
    assert (planner.arm, planner.fixed, planner.regressions) == ("planner_on", 1, 0)
    assert planner.gate.startswith("keep off: 18 cases not run")
    assert audit.gate == f"not measured: {PHASE_NOT_REACHED}"
    assert verification.gate == f"not measured: {NO_VERIFICATION_REPLAY_SEAM}"
    [measured] = wp8_report.thinking_summary(_only_measured(model))[:1]
    assert measured.gate == "dev-enable candidate (PM decision after the sealed report)"
    [pair] = measured.pairs
    assert (pair.case_id, pair.verdict, pair.time_ratio) == ("C03", "fixed", 1.6)
    html_text = wp8_report.render_html(_only_measured(model), lambda asset: None)
    assert "planner_on (planner): dev-enable candidate" in html_text


def test_thinking_gate_keeps_a_regression_or_a_slow_stage_off(
    wp8_root: Path,  # noqa: F811
) -> None:
    model = _only_measured(
        _thinking_run(wp8_root, "t1", off_missing=(), on_missing=("c03-q1",), on=30.0)
    )
    [planner, *_] = wp8_report.thinking_summary(model)
    assert planner.regressions == 1 and planner.max_time_ratio == pytest.approx(2.4)
    assert planner.gate == (
        "keep off: 0 fixed failures, below 1; 1 regressions; time ratio 2.40 above 2"
    )
    unpaired = _only_measured(_thinking_run(wp8_root, "t2", off_missing=(), on_missing=(), on=10.0))
    edit_slug = slug("C03", SDXL)
    rows = {key: row for key, row in unpaired.rows.items() if key != edit_slug}
    [planner, *_] = wp8_report.thinking_summary(dataclasses.replace(unpaired, rows=rows))
    assert planner.unpaired == 1 and "1 cases lack paired evidence" in planner.gate


def test_non_default_fixed_failure_minimum_keeps_a_single_fix_off(
    wp8_root: Path,  # noqa: F811
) -> None:
    def stricter(raw: dict[str, Any]) -> None:
        raw["thinking"]["min_fixed_failures"] = 2
        raw["thinking"]["max_time_ratio"] = 1.5

    write_settings(wp8_root, stricter)
    model = _only_measured(
        _thinking_run(wp8_root, "t1", off_missing=("c03-q1",), on_missing=(), on=20.0)
    )
    [planner, *_] = wp8_report.thinking_summary(model)
    assert (planner.fixed, planner.regressions) == (1, 0)
    # A ratio of 1.6 passes the example's 2.0 but not the configured 1.5.
    assert planner.gate == "keep off: 1 fixed failures, below 2; time ratio 1.60 above 1.5"


def test_render_refuses_a_shadowing_layout_an_oversize_gallery_and_version_exhaustion(
    wp8_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = prepare(wp8_root)
    seal_run(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match="shadows the WP8 run layout"):
        wp8_report.import_scores(with_paths(run, score_directory="receipts"), b"{}")
    with pytest.raises(WP8EvaluationError, match="shadows a report receipt"):
        wp8_report.render_report(with_paths(run, artifact_packet_directory="report.json"), now=NOW)
    with pytest.raises(WP8EvaluationError, match="exceeds max_report_bytes"):
        wp8_report.render_report(with_limits(run, max_report_bytes=1024), now=NOW)
    assert run.store.list("reports") == ()
    monkeypatch.setattr(wp8_report, "MAX_REPORT_VERSIONS", 1)
    wp8_report.render_report(run, now=NOW)
    with pytest.raises(WP8EvaluationError, match="version bound is exhausted"):
        wp8_report.render_report(run, now=NOW)
    assert run.store.list("reports") == ("v001",)


def test_render_refuses_a_tampered_candidate_image_or_sample(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    row = candidate(run, "C04", SDXL)
    primary_scores(run, {row: {}})
    seal_run(run, now=NOW)
    wp8_report.select_pm_sample(run, now=NOW)
    image = run.store.path(f"jobs/{row}/raw.png")
    original = image.read_bytes()
    image.write_bytes(png("tampered"))
    with pytest.raises(WP8EvaluationError):
        wp8_report.render_report(run, now=NOW)
    image.write_bytes(original)
    sample = run.store.path(wp8_report.PM_SAMPLE_NAME)
    value = json.loads(sample.read_bytes())
    value["images"][0]["candidate_sha256"] = "6" * 64
    sample.write_bytes(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())
    with pytest.raises(WP8EvaluationError, match="did not emit"):
        wp8_report.render_report(run, now=NOW)
    assert run.store.list("reports") == ()


def test_html_has_theme_tokens_and_a_phone_layout(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    seal_run(run, now=NOW)
    html_text = gallery(wp8_root, wp8_report.render_report(run, now=NOW))
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html_text
    assert (
        ':root:not([data-theme="light"])' in html_text and ':root[data-theme="dark"]' in html_text
    )
    assert "@media (max-width:900px)" in html_text
    assert re.search(r"<(script|link|iframe)\b", html_text) is None


def test_load_rubric_uses_configured_byte_and_anchor_limits(
    wp8_root: Path,  # noqa: F811
) -> None:
    rubric = yaml.safe_load((wp8_root / "configs/evaluation/wp8-rubric.yaml").read_bytes())
    rubric["semantic"]["anchors"][0] = "x" * 513
    rubric_bytes = yaml.safe_dump(rubric, sort_keys=False).encode("utf-8")
    custom_path = "configs/evaluation/wp8-rubric-custom.yaml"
    (wp8_root / custom_path).write_bytes(rubric_bytes)
    digest = hashlib.sha256(rubric_bytes).hexdigest()

    def mutate(raw: dict[str, Any]) -> None:
        raw["scoring"]["rubric_path"] = custom_path
        raw["scoring"]["rubric_sha256"] = digest
        raw["limits"]["max_rubric_bytes"] = len(rubric_bytes)
        raw["limits"]["max_rubric_anchor_characters"] = 513

    write_settings(wp8_root, mutate)
    run = prepare(wp8_root)
    seal_run(run, now=NOW)
    reloaded = load_frozen_run(wp8_root, run.run_root_relative)
    loaded = wp8_report.load_rubric(reloaded)
    assert len(loaded.semantic.anchors[0]) == 513
    assert wp8_report.render_report(reloaded, now=NOW)["report_version"] == "v001"
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        wp8_report.load_rubric(with_limits(reloaded, max_rubric_bytes=len(rubric_bytes) - 1))
    with pytest.raises(WP8EvaluationError, match="rubric is invalid"):
        wp8_report.load_rubric(with_limits(reloaded, max_rubric_anchor_characters=512))


def test_report_assets_use_configured_source_image_byte_limit(
    wp8_root: Path,  # noqa: F811
) -> None:
    image_bytes = png("report-source")
    source_path = "runs/report-source.png"
    target = wp8_root / source_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(image_bytes)
    digest = hashlib.sha256(image_bytes).hexdigest()

    write_settings(
        wp8_root, lambda raw: raw["limits"].update(max_source_image_bytes=len(image_bytes))
    )
    run = prepare(wp8_root)
    assets = wp8_report._Assets(run)
    loaded = assets.project(source_path, digest)
    assert loaded.byte_count == len(image_bytes)
    assert assets.read(loaded) == image_bytes
    too_small = with_limits(run, max_source_image_bytes=len(image_bytes) - 1)
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        wp8_report._Assets(too_small).project(source_path, digest)
    with pytest.raises(WP8EvaluationError, match="exceeds its byte bound"):
        wp8_report._Assets(too_small).read(loaded)
