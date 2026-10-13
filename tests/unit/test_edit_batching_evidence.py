"""R3-EDIT-BATCHING (decision 301d, R-252): a composite chain's acceptance and stored binding.

A real three-pass composite chain from the batched pipeline goes through the real candidate
coordinator and job store. The editor, VLM and pipeline artifact store are the labelled
doubles of ``test_reference_pass_execution``; the coordinator store is the real SQLite store
under the project test directory. CPU only.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest
from test_candidate_coordinator import composite_route, job_store, queue_candidate, settings
from test_edit_batching_execution import BoxEditor, BoxVisual, batching, independent_request

from image_correction.candidate_coordinator import (
    COMPOSITE_EVIDENCE_UNBOUND,
    CandidateCoordinator,
    CandidateReviewMode,
    StoredCompositeError,
    _stored_chain_origin,
    verify_stored_composite,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.deterministic_composite import CompositeProvenance
from tests.unit.test_reference_pass_execution import execute
from tests.unit.test_support_assembly import SOURCE, SOURCE_SHA, _mask

# Test-only digest that names no stored artifact.
FOREIGN = "d" * 64


def chain(monkeypatch: Any) -> CorrectionPipelineResult:
    """A verified three-pass composite chain: one plan edit per editor request."""

    result, *_ = execute(
        monkeypatch,
        support_override=independent_request(objects=3),
        edit_batching=batching(maximum=1),
        editor=BoxEditor(),
        visual=BoxVisual(),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert result.chained_support == "whole" and len(result.multipass) == 3
    assert all(item.composite is not None for item in result.multipass)
    return result


async def accept(
    project_tmp: Any, result: CorrectionPipelineResult, *, store_source: bool = True
) -> tuple[Any, CandidateCoordinator, Any]:
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    if store_source:
        store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    return store, coordinator, await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)


def stored(store: Any, record: Any) -> tuple[dict[str, Any], CompositeProvenance]:
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    return summary, CompositeProvenance.model_validate(summary["composite"]["provenance"])


@pytest.mark.asyncio
async def test_a_verified_composite_chain_is_accepted_and_its_stored_chain_re_verifies(
    project_tmp: Any, monkeypatch: Any
) -> None:
    result = chain(monkeypatch)
    store, coordinator, outcome = await accept(project_tmp, result)
    assert outcome.state is CorrectionJobState.COMPLETED, outcome.reason_code
    assert outcome.reason_code == "candidate_accepted_automatically"
    (record,) = store.candidates_for_job(result.job_id)
    summary, provenance = stored(store, record)
    # The final composite is the last pass's, onto the previous pass's final.
    assert provenance.source_sha256 == result.multipass[1].final_candidate.descriptor.sha256
    assert _stored_chain_origin(summary, provenance) == SOURCE_SHA
    assert coordinator._has_durable_composite_integrity(record)
    assert coordinator._has_durable_composite_integrity(record, expected_result=result)
    # The stored report must be the accepted result's own summary, byte for byte.
    other = result.model_copy(update={"multipass": result.multipass[:-1]})
    assert not coordinator._has_durable_composite_integrity(record, expected_result=other)
    # The hash-bound report keeps its canonical encoding: sorted keys, compact separators.
    report = store.read_artifact(record.result_artifact_id)
    canonical = json.dumps(summary, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert report == canonical.encode("utf-8")
    assert verify_stored_composite(store, record, max_image_pixels=64).outside_mismatch_pixels == 0


@pytest.mark.parametrize(
    ("index", "field", "value"),
    [
        (0, "outside_mismatch_pixels", 1),
        (1, "core_mismatch_pixels", 1),
        (2, "band_out_of_range_pixels", 1),
        (1, "editor_outside_preservation_claimed", True),
        (0, "outcome", "no_op"),
        (1, "verification_schema", "other-schema"),
        (0, "composite", None),
        (2, "support_mask_png", _mask((0, 0, 8, 8))),
    ],
)
@pytest.mark.asyncio
async def test_a_chain_with_an_inexact_pass_composite_is_never_accepted(
    project_tmp: Any, monkeypatch: Any, index: int, field: str, value: Any
) -> None:
    result = chain(monkeypatch)
    passes = list(result.multipass)
    composite = passes[index].composite
    if field == "composite":
        composite = None
    elif field == "support_mask_png":
        # A pass support the whole check never measured: the union no longer matches.
        composite = composite.model_copy(update={field: value})
    else:
        composite = composite.model_copy(
            update={"provenance": composite.provenance.model_copy(update={field: value})}
        )
    passes[index] = passes[index].model_copy(update={"composite": composite})
    _, _, outcome = await accept(
        project_tmp, result.model_copy(update={"multipass": tuple(passes)})
    )
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND


@pytest.mark.parametrize("defect", ["pass_label", "original_not_stored"])
@pytest.mark.asyncio
async def test_a_chain_without_a_whole_check_or_stored_original_is_never_accepted(
    project_tmp: Any, monkeypatch: Any, defect: str
) -> None:
    result = chain(monkeypatch)
    if defect == "pass_label":
        # A pass result compares with its pass source; only the whole check binds a chain.
        result = result.model_copy(update={"chained_support": "pass"})
    _, _, outcome = await accept(project_tmp, result, store_source=defect != "original_not_stored")
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND


@pytest.mark.parametrize(
    "tamper",
    [
        "first_link",
        "middle_link",
        "last_link",
        "pass_label",
        "pass_final",
        "dropped_pass",
        "no_passes",
        "foreign_origin",
        "composite_source",
        "composite_final",
    ],
)
@pytest.mark.asyncio
async def test_a_stored_chain_not_linked_to_the_original_source_is_not_bound(
    project_tmp: Any, monkeypatch: Any, tamper: str
) -> None:
    result = chain(monkeypatch)
    store, coordinator, outcome = await accept(project_tmp, result)
    assert outcome.state is CorrectionJobState.COMPLETED
    (record,) = store.candidates_for_job(result.job_id)
    summary, provenance = stored(store, record)
    entries = summary["multipass"]
    links = {"first_link": 0, "middle_link": 1, "last_link": 2}
    if tamper in links:
        # A stored pass that edited another image than the previous pass's final.
        entries[links[tamper]]["multipass_inputs"][0]["descriptor"]["sha256"] = FOREIGN
    elif tamper == "pass_label":
        entries[1]["chained_support"] = "whole"
    elif tamper == "pass_final":
        entries[1]["composite"]["provenance"]["final_sha256"] = FOREIGN
    elif tamper == "dropped_pass":
        del entries[1]
    elif tamper == "no_passes":
        entries.clear()
    elif tamper == "composite_source":
        # The delivered composite names an earlier pass's final, not the last pass's source.
        first_final = entries[0]["composite"]["provenance"]["final_sha256"]
        summary["composite"]["provenance"]["source_sha256"] = first_final
    elif tamper == "composite_final":
        # The delivered composite is not the last pass's final.
        summary["composite"]["provenance"]["final_sha256"] = FOREIGN
    else:
        # A consistent chain from an image the job never stored as its source.
        summary["replay_key"]["source_sha256"] = FOREIGN
        entries[0]["multipass_inputs"][0]["descriptor"]["sha256"] = FOREIGN
    artifact, _ = store.add_artifact(
        result.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        json.dumps(summary).encode(),
    )
    forged = replace(record, result_artifact_id=artifact.artifact_id, result_sha256=artifact.sha256)
    provenance = CompositeProvenance.model_validate(summary["composite"]["provenance"])
    origin = _stored_chain_origin(summary, provenance)
    assert origin == (FOREIGN if tamper == "foreign_origin" else None)
    assert not coordinator._has_durable_composite_integrity(forged)
    with pytest.raises(StoredCompositeError, match="stored composite chain is not linked"):
        verify_stored_composite(store, forged, max_image_pixels=64)


@pytest.mark.parametrize("source", ["previous_candidate", "missing"])
def test_a_whole_check_must_compare_with_the_original_source(monkeypatch: Any, source: str) -> None:
    result = chain(monkeypatch)
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    previous = result.multipass[-1].technical_report.source_sha256
    assert previous != SOURCE_SHA
    technical = (
        None
        if source == "missing"
        else result.technical_report.model_copy(update={"source_sha256": previous})
    )
    with pytest.raises(
        ValueError, match="whole chain verification must compare with the original source"
    ):
        CorrectionPipelineResult(**(fields | {"technical_report": technical}))


@pytest.mark.parametrize("label", ["result", "final_check"])
def test_a_passed_chain_is_labelled_whole_at_every_final_check(
    monkeypatch: Any, label: str
) -> None:
    # Constructed, not copied: the validator itself refuses a passed chain labelled as a pass.
    result = chain(monkeypatch)
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    if label == "result":
        update: dict[str, Any] = {"chained_support": "pass"}
    else:
        finals = list(result.multipass_final_verifications)
        finals[1] = finals[1].model_copy(update={"chained_support": "pass"})
        update = {"multipass_final_verifications": tuple(finals)}
    with pytest.raises(
        ValueError, match="multipass cannot pass without every pass and whole verification"
    ):
        CorrectionPipelineResult(**(fields | update))
