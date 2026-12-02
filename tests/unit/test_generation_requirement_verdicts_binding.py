"""The ``requirement_verdicts`` field is bound to the candidate the record names (decision 575, F1).

A wait stores the rows of its top-ranked candidate. Every later write that names another selected
candidate (a restored wait, an incident, the correction stage) replaces them with the unavailable
form of that candidate; the test UI shows rows only when the block names the selected candidate.
Labelled doubles only; no network, GPU or model.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import generation_jobs
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_requirement_verdicts import _fit
from image_correction.test_ui.views import generation_details
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_pipeline_doubles import ScriptedStages, build_store, make_service
from tests.unit.test_generation_correction_stage import StubCorrector, corrected
from tests.unit.test_generation_jobs import create
from tests.unit.test_generation_pipeline_attempt2 import restarted, waiting_job
from tests.unit.test_generation_pipeline_attempt3 import (
    assert_review,
    rewrite_verdict_record,
    started,
)
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    first_candidate_misses,
    manual_settings,
    submit,
)

State = GenerationJobState


def ranked_digests(record: dict[str, Any]) -> dict[int, str]:
    return {item["candidate_index"]: item["candidate_sha256"] for item in record["ranking"]}


def unavailable(record: dict[str, Any], index: int) -> dict[str, Any]:
    return {
        "candidate_index": index,
        "candidate_sha256": ranked_digests(record)[index],
        "available": False,
    }


async def waiting_with_top_one(tmp_path: Path) -> tuple[Any, Any, dict[str, Any]]:
    """A restored wait whose top-ranked candidate is 1; its field holds candidate 1's rows."""

    waiting, store = await waiting_job(tmp_path)
    field = waiting.record["requirement_verdicts"]
    assert waiting.record["ranking"][0]["candidate_index"] == 1
    assert field["candidate_index"] == 1 and field["available"] is True and field["rows"]
    return waiting, store, field


@pytest.mark.asyncio
async def test_a_restored_choice_of_another_candidate_does_not_keep_the_top_rows(
    tmp_path: Path,
) -> None:
    waiting, store, _field = await waiting_with_top_one(tmp_path)
    service, _ = await started(tmp_path, store)
    final = await service.select(ACTOR, waiting.job_id, 0)
    assert final.record["result"]["selected_candidate"] == 0
    assert final.record["requirement_verdicts"] == unavailable(waiting.record, 0)
    assert "rows" not in final.record["requirement_verdicts"]
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_choice_of_the_top_candidate_keeps_its_rows(tmp_path: Path) -> None:
    waiting, store, field = await waiting_with_top_one(tmp_path)
    service, _ = await started(tmp_path, store)
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.record["result"]["selected_candidate"] == 1
    assert final.record["requirement_verdicts"] == field
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_review_of_another_candidate_does_not_keep_the_top_rows(
    tmp_path: Path,
) -> None:
    waiting, store, field = await waiting_with_top_one(tmp_path)
    rewrite_verdict_record(
        tmp_path, store, waiting.job_id, lambda d: d.update(request_sha256="d" * 64)
    )
    service, _ = await started(tmp_path, store)
    other = await service.select(ACTOR, waiting.job_id, 0)
    assert_review(other, "verdict_record_invalid", selected=0)
    assert other.record["requirement_verdicts"] == unavailable(waiting.record, 0)
    await service.aclose()
    # The same review for the top-ranked candidate keeps its rows.
    waiting, store, field = await waiting_with_top_one(tmp_path / "top")
    rewrite_verdict_record(
        tmp_path / "top", store, waiting.job_id, lambda d: d.update(request_sha256="d" * 64)
    )
    service, _ = await started(tmp_path / "top", store)
    top = await service.select(ACTOR, waiting.job_id, 1)
    assert_review(top, "verdict_record_invalid", selected=1)
    assert top.record["requirement_verdicts"] == field
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_failure_that_delivers_another_candidate_rebinds_the_field(
    tmp_path: Path,
) -> None:
    waiting, store, _field = await waiting_with_top_one(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    # Candidate 1 (the top) is gone: the failed job delivers the first intact one, candidate 0.
    artifact = store.artifacts(waiting.job_id, "candidate")[1]
    (store.artifact_root / artifact.relative_path).unlink()
    final = await service.select(ACTOR, waiting.job_id, 1)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    assert final.record["result"]["selected_candidate"] == 0
    assert final.record["requirement_verdicts"] == unavailable(waiting.record, 0)
    await service.aclose()


@pytest.mark.asyncio
async def test_a_restored_failure_that_delivers_the_top_candidate_keeps_its_rows(
    tmp_path: Path,
) -> None:
    waiting, store, field = await waiting_with_top_one(tmp_path)
    service, _ = restarted(tmp_path, store, clock=lambda: NOW, sleep=never)
    await service.start()
    # The chosen candidate 0 is gone, the top-ranked 1 is intact and is the delivered one.
    artifact = store.artifacts(waiting.job_id, "candidate")[0]
    (store.artifact_root / artifact.relative_path).unlink()
    final = await service.select(ACTOR, waiting.job_id, 0)
    assert final.state is State.FAILED and final.reason_code == "restored_candidate_unavailable"
    assert final.record["result"]["selected_candidate"] == 1
    assert final.record["requirement_verdicts"] == field
    await service.aclose()


async def never(_seconds: float) -> None:
    await asyncio.Event().wait()


@pytest.mark.asyncio
async def test_an_incident_that_delivers_another_candidate_rebinds_the_field(
    tmp_path: Path,
) -> None:
    settings = manual_settings()
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    service, _, _ = make_service(
        tmp_path,
        stages,
        settings=settings,
        store=build_store(tmp_path),
        sleep=never,
        clock=lambda: NOW,
    )
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    assert waiting.record["requirement_verdicts"]["candidate_index"] == 1

    async def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("selection writer down")

    service._conclude_job = broken  # type: ignore[method-assign]
    final = await service.select(ACTOR, job.job_id, 1)
    # The incident delivers the first intact candidate (0), not the top-ranked one (1).
    assert final.record["result"]["selected_candidate"] == 0
    assert final.record["requirement_verdicts"] == unavailable(waiting.record, 0)
    await service.aclose()


@pytest.mark.asyncio
async def test_an_imageless_incident_does_not_restore_the_old_top_rows(tmp_path: Path) -> None:
    config = manual_settings()
    stages = ScriptedStages(config, transport=first_candidate_misses([]))
    store = build_store(tmp_path)
    service, _, _ = make_service(
        tmp_path, stages, settings=config, store=store, sleep=never, clock=lambda: NOW
    )
    try:
        submitted = await submit(service, n=2)
        await service.wait_idle()
        waiting = await service.get(ACTOR, submitted.job_id)
        assert waiting.record["requirement_verdicts"]["candidate_index"] == 1

        async def lose_images(pending: Any, _choice: Any) -> None:
            selected = next(item for item in pending.result.ranked if item.candidate_index == 0)
            await service._advance(
                pending.run,
                State.CORRECTING,
                {
                    "deliverable": None,
                    "result": {"selected_candidate": 0, "passed": False},
                    "requirement_verdicts": service._requirement_verdicts(selected),
                },
            )
            for artifact in store.artifacts(submitted.job_id, "candidate"):
                (store.artifact_root / artifact.relative_path).unlink()
            raise RuntimeError("test-owned incident after correction selection")

        service._conclude_job = lose_images
        final = await service.select(ACTOR, submitted.job_id, 0)
        assert final.state is State.FAILED and final.record["deliverable"] is None
        assert final.record["result"]["selected_candidate"] == 0
        assert final.record["requirement_verdicts"]["candidate_index"] == 0
        assert (
            final.record["requirement_verdicts"]["candidate_sha256"]
            == ranked_digests(waiting.record)[0]
        )
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_the_correction_stage_record_carries_the_selected_candidates_rows(
    tmp_path: Path,
) -> None:
    base = corrected(correct_when="always")
    settings = base.model_copy(
        update={"acceptance": base.acceptance.model_copy(update={"selection": "manual"})}
    )
    corrector = StubCorrector(mode="block")
    stages = ScriptedStages(settings, transport=first_candidate_misses([]))
    service, _, _ = make_service(
        tmp_path, stages, settings=settings, corrector=corrector, sleep=never, clock=lambda: NOW
    )
    job = await submit(service, n=2)
    await service.wait_idle()
    waiting = await service.get(ACTOR, job.job_id)
    assert waiting.state is State.AWAITING_SELECTION
    top = waiting.record["requirement_verdicts"]
    assert top["candidate_index"] == 1 and top["available"] is True
    chosen = asyncio.create_task(service.select(ACTOR, job.job_id, 0))
    await asyncio.wait_for(corrector.entered.wait(), timeout=30)
    running = await service.get(ACTOR, job.job_id)
    assert running.state is State.CORRECTING
    assert running.record["result"]["selected_candidate"] == 0
    held = running.record["requirement_verdicts"]
    # Candidate 0's own rows (it misses r0), not the top-ranked candidate 1's.
    assert held["candidate_index"] == 0 and held["available"] is True
    assert held["candidate_sha256"] == ranked_digests(waiting.record)[0]
    assert {row["verdict"] for row in held["rows"]} != {row["verdict"] for row in top["rows"]}
    await service.cancel(ACTOR, job.job_id)
    await asyncio.wait_for(chosen, timeout=30)
    ended = await service.get(ACTOR, job.job_id)
    assert ended.record["requirement_verdicts"] == held
    await service.aclose()


# --- the reader: rows only for the selected candidate -----------------------------------------


def block(index: int) -> dict[str, Any]:
    return {
        "candidate_index": index,
        "candidate_sha256": "c" * 64,
        "available": True,
        "rows": [
            {
                "requirement_id": "r0",
                "verdict": "met",
                "verifier_status": "satisfied",
                "reason": f"candidate {index}",
                "reason_truncated": False,
                "reason_codes": [],
            }
        ],
        "new_issues": [],
    }


def details(block_index: int, selected: int, *, with_result: bool = True) -> dict[str, Any]:
    record: dict[str, Any] = {
        "ledger_sha256": "a" * 64,
        "ranking": [
            {"candidate_index": 1, "candidate_sha256": "c" * 64, "mandatory_total": 1},
            {"candidate_index": 0, "candidate_sha256": "c" * 64, "mandatory_total": 1},
        ],
        "requirement_verdicts": block(block_index),
    }
    if with_result:
        record["result"] = {"selected_candidate": selected, "passed": False}
    out = generation_details({"state": "completed", "record": record}, None, None, None)
    assert out is not None
    return out["requirements"]


def test_the_page_shows_rows_only_for_the_candidate_they_belong_to() -> None:
    shown = details(block_index=1, selected=1)
    assert shown["verdicts"]["available"] is True
    assert [row["reason"] for row in shown["list"]] == ["candidate 1"]


def test_rows_of_another_candidate_are_not_shown_under_the_selected_one() -> None:
    shown = details(block_index=1, selected=0)
    assert shown["verdicts"]["available"] is False
    assert shown["verdicts"]["candidate_index"] == 0
    assert shown["verdicts"]["new_issues"] is None
    assert shown["list"] is None  # no held texts and no rows: nothing is invented


def test_a_wait_without_a_result_compares_with_the_first_ranked_candidate() -> None:
    assert details(block_index=1, selected=0, with_result=False)["verdicts"]["available"] is True
    assert details(block_index=0, selected=0, with_result=False)["verdicts"]["available"] is False


def test_a_block_with_no_index_is_not_shown_for_a_known_selected_candidate() -> None:
    job = {
        "state": "completed",
        "record": {
            "ledger_sha256": "a" * 64,
            "result": {"selected_candidate": 0, "passed": False},
            "requirement_verdicts": {"available": True, "rows": [{"requirement_id": "r0"}]},
        },
    }
    out = generation_details(job, None, None, None)
    assert out is not None and out["requirements"]["verdicts"]["available"] is False
    assert out["requirements"]["list"] is None


# --- the fit is linear in the dropped new issues -----------------------------------------------


def maximal_document(affected: int, count: int = 512) -> dict[str, Any]:
    rows = [
        {
            "requirement_id": f"r{index}",
            "verdict": "met",
            "verifier_status": "satisfied",
            "reason": "y" * 40,
            "reason_truncated": False,
            "reason_codes": [],
        }
        for index in range(count)
    ]
    issues = [
        {
            "description": "z" * 40,
            "description_truncated": False,
            "severity": "nonblocking",
            "affected_requirement_ids": [f"r{n}" for n in range(affected)],
        }
        for _ in range(count)
    ]
    return {
        "candidate_index": 0,
        "candidate_sha256": "c" * 64,
        "available": True,
        "rows": rows,
        "new_issues": issues,
    }


def _quadratic_fit(document: dict[str, Any], rows_bytes: int) -> dict[str, Any]:
    """The previous fit (the issue-drop loop re-encodes the whole document per pop), as oracle."""

    def size_of(value: object) -> int:
        return len(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())

    rows, issues = document["rows"], document["new_issues"]
    if size_of(document) <= rows_bytes:
        return document
    for items, key in ((list(reversed(issues)), "description"), (list(reversed(rows)), "reason")):
        for item in items:
            if size_of(document) <= rows_bytes:
                return document
            if item[key] != "":
                item[key] = ""
                item[key + "_truncated"] = True
    if size_of(document) <= rows_bytes:
        return document
    omitted = 0
    while issues and size_of(document) > rows_bytes:
        issues.pop()
        omitted += 1
        document["new_issues_omitted"] = omitted
    return document


@settings(max_examples=150, deadline=None)
@given(
    texts=st.lists(st.text(max_size=30), min_size=0, max_size=14),
    affected=st.integers(min_value=0, max_value=6),
    rows=st.integers(min_value=0, max_value=5),
    bound=st.integers(min_value=1, max_value=2_500),
)
def test_the_linear_fit_equals_the_quadratic_one(
    texts: list[str], affected: int, rows: int, bound: int
) -> None:
    def build() -> dict[str, Any]:
        document = maximal_document(affected, rows)
        document["new_issues"] = [
            {**issue, "description": text}
            for issue, text in zip(
                maximal_document(affected, len(texts))["new_issues"], texts, strict=True
            )
        ]
        return document

    document = build()
    size = _fit(document, bound)
    assert document == _quadratic_fit(build(), bound)
    assert size == len(json.dumps(document, sort_keys=True, separators=(",", ":")))


@pytest.mark.parametrize(("affected", "rows", "issues"), [(0, 2, 12), (3, 1, 11), (2, 0, 3)])
def test_the_linear_fit_equals_the_quadratic_one_at_every_byte_bound(
    affected: int, rows: int, issues: int
) -> None:
    """Every bound from 1 byte to the whole document, so a one-byte drift in the running size
    (the separator, the counter's extra digit at 10 omitted) moves some boundary."""

    def build() -> dict[str, Any]:
        document = maximal_document(affected, rows)
        document["new_issues"] = maximal_document(affected, issues)["new_issues"]
        return document

    whole = len(json.dumps(build(), sort_keys=True, separators=(",", ":")).encode())
    for bound in range(1, whole + 2):
        actual = build()
        size = _fit(actual, bound)
        assert actual == _quadratic_fit(build(), bound), bound
        assert size == len(json.dumps(actual, sort_keys=True, separators=(",", ":")))


def test_the_fitter_preserves_required_rows_in_a_maximal_report() -> None:
    document = maximal_document(512)
    size = _fit(document, 131_072)
    assert size <= 131_072
    assert len(document["new_issues"]) + document["new_issues_omitted"] == 512
    assert len(document["rows"]) == 512
    assert all(row["reason"] == "" and row["reason_truncated"] for row in document["rows"])


def test_the_page_refuses_a_same_index_with_the_wrong_sha() -> None:
    record = {
        "ranking": [{"candidate_index": 1, "candidate_sha256": "a" * 64}],
        "result": {"selected_candidate": 1, "passed": True},
        "requirement_verdicts": block(1),
    }
    view = generation_details({"record": record}, None, None)
    assert view is not None
    assert view["requirements"]["list"] is None
    assert view["requirements"]["verdicts"]["available"] is False


def test_growing_verdict_details_cannot_demote_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = build_store(tmp_path)
    job, _ = create(store)
    base = {
        "ranking": [{"candidate_index": 1, "candidate_sha256": "c" * 64}],
        "result": {"selected_candidate": 1, "passed": True},
        "pass_proof": {"ok": True},
    }
    limit = len(json.dumps({**job.record, **base}, sort_keys=True, separators=(",", ":")))
    monkeypatch.setattr(generation_jobs, "MAX_RECORD_BYTES", limit)
    final, applied = store.finalize(
        job.job_id,
        expected_version=None,
        terminal_state=State.COMPLETED,
        reason_code=None,
        record_update={**base, "requirement_verdicts": block(1)},
        now=NOW,
    )
    assert applied and final.state is State.COMPLETED
    assert final.record["pass_proof"] == base["pass_proof"]
    assert "requirement_verdicts" not in final.record


def test_the_page_preserves_rows_until_the_ui_skeleton_cannot_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.test_ui import views

    rows = block(1)
    rows["rows"][0]["reason"] = "🦊" * 50
    record = {
        "ranking": [{"candidate_index": 1, "candidate_sha256": "c" * 64}],
        "result": {"selected_candidate": 1, "passed": True},
        "requirement_verdicts": rows,
    }
    prompt_text = {
        "requirements": [{"id": "r0", "text": "fox", "kind": "entity", "folded_carrier": False}]
    }
    monkeypatch.setattr(views, "_MAX_SLOT_BYTES", 256)
    detail = generation_details({"record": record}, None, None, prompt_text)
    assert detail is not None
    item = detail["requirements"]["list"][0]
    assert item["text"] == "fox" and item["verdict"] == "met"
    assert item["reason"] == "" and item["reason_truncated"] is True
    monkeypatch.setattr(views, "_MAX_SLOT_BYTES", 32)
    detail = generation_details({"record": record}, None, None, prompt_text)
    assert detail is not None
    assert detail["requirements"]["list"] is None
    assert detail["requirements"]["list_omitted"] == "ui_limit"
