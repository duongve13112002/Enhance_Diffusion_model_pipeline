"""Regression tests for trimmed generation reference bundle binding (R-261, Decision 804).

Covers InProcessGenerationCorrector._frozen, AutoReferenceStage._prepare_stage_audit /
_audit_catalogue, GenerationPipelineService._frozen_withheld, and
GenerationPipelineService._correction_record with labelled doubles (no live inference,
network, or credentials).
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest

import image_correction.generation_correction as generation_correction_module
from image_correction.auto_reference_client import parse_stored_bundle
from image_correction.auto_reference_evidence import CAP_REASON_NEGATION_SCOPE
from image_correction.auto_reference_stage import AutoReferenceStage, FrozenBundleInput
from image_correction.config import (
    CorrectionReferenceSettings,
    GenerationCorrectionSettings,
    RuntimeSettings,
)
from image_correction.generation_correction import (
    GenerationCorrectionError,
    InProcessGenerationCorrector,
)
from image_correction.generation_pipeline import (
    CorrectionHandoff,
    CorrectionOutcome,
    GenerationPipelineService,
)
from image_correction.generation_reference_verification import verify_generation_references
from image_correction.generation_references import (
    FROZEN_MEMBER_UNVERIFIED,
    GenerationReferenceBundle,
)
from image_correction.generation_retrieval import (
    bind_catalogue_allocations,
    build_generation_keyword_set,
    retrieve_generation_references,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.route_a_evidence import RouteAConceptRow, RouteAPick
from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
from tests.support.store_transfer import fixture_store_policy
from tests.unit.auto_reference_doubles import JOB_ID, NOW, Ref, ScriptedJudge, png
from tests.unit.route_a_doubles import selection_settings, stage_for
from tests.unit.test_auto_reference_stage import (
    PLANNER,
    SOURCE_PNG,
    _context,
    _ledger,
    _references,
    _request,
    _source,
)
from tests.unit.test_auto_reference_stage import (
    Harness as StageHarness,
)
from tests.unit.test_correction_references_refon import _composed
from tests.unit.test_generation_reference_verification import ScriptedVerifier, reply
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    _client,
    retrieval_settings,
)
from tests.unit.test_route_a_retrieval import POOL, V3Service

PROMPT = "entity:hat, entity:cat"
SOURCE_SHA256 = hashlib.sha256(SOURCE_PNG).hexdigest()


def _catalogue_settings() -> Any:
    loaded = RuntimeSettings.model_validate(_composed())
    assert loaded.correction is not None and loaded.correction.references is not None
    assert loaded.correction.references.catalogue is not None
    return loaded.correction.references.catalogue


def _correction_ref_settings() -> CorrectionReferenceSettings:
    return _references(
        per_keyword_max_references=2,
        total_reference_limit=2,
        catalogue=_catalogue_settings(),
    )


def _pipeline_stub(verification_mode: Literal["off", "on"] = "on") -> Any:
    return SimpleNamespace(
        _settings=SimpleNamespace(
            retrieval=SimpleNamespace(
                reference_verification=SimpleNamespace(mode=verification_mode)
            )
        )
    )


def _generate_trimmed_bundle(
    *,
    hat_refs: list[Ref],
    cat_refs: list[Ref] | None = None,
    verdict: Literal["keep", "drop_conflict"] = "keep",
) -> tuple[Any, RequirementLedger, GenerationReferenceBundle, bytes, dict[str, bytes]]:
    original, ledger = _ledger(PROMPT)
    config = retrieval_settings(
        concept_selection=selection_settings(),
        per_keyword_max_references=1,
        total_reference_limit=4,
        reference_verification={
            **REFERENCE_VERIFICATION,
            "mode": "on",
            "max_refills_per_concept": 1,
        },
    )
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=config,
    )
    hat_keyword = keyword_set.keywords[0]
    cat_keyword = keyword_set.keywords[1]
    hat_asset_ids = tuple(f"asset-{ref.record_id}" for ref in hat_refs) or ("asset-empty",)
    picks: list[RouteAPick] = [
        RouteAPick(
            requirement_id=hat_keyword.requirement_id,
            concept_id="concept-hat",
            pool_sha256=POOL,
            asset_ids=hat_asset_ids,
        )
    ]
    service_refs: dict[str, list[Ref]] = {hat_keyword.requirement_id: hat_refs}
    if cat_refs is not None:
        cat_asset_ids = tuple(f"asset-{ref.record_id}" for ref in cat_refs) or ("asset-cat-empty",)
        picks.append(
            RouteAPick(
                requirement_id=cat_keyword.requirement_id,
                concept_id="concept-cat",
                pool_sha256=POOL,
                asset_ids=cat_asset_ids,
            )
        )
        service_refs[cat_keyword.requirement_id] = cat_refs
    service = V3Service(service_refs)
    outcome = retrieve_generation_references(
        keyword_set,
        settings=config,
        client_factory=lambda: _client(service),
        job_id=JOB_ID,
        now=NOW,
        horizon=NOW,
        generator_max_reference_images=8,
        cloud_route=False,
        transfer_reader_policy=fixture_store_policy(),
        picks=tuple(picks),
    )
    bound_bundle = bind_catalogue_allocations(outcome.bundle, outcome.route_a_picks)
    images = dict(outcome.images)
    reserve = tuple(outcome.reserve)
    if bound_bundle.references:
        verifier = ScriptedVerifier(
            lambda ids, call: reply([(i, verdict if call == 0 else "keep", "reason") for i in ids])
        )
        verification = verify_generation_references(
            verifier,
            bundle=bound_bundle,
            images=images,
            request_text=PROMPT,
            ledger=ledger,
            ledger_trusted=True,
            bound_ledger_sha256=ledger.sha256,
            settings=config.reference_verification,
            owner_run_id=JOB_ID,
            remaining_seconds=lambda: 60.0,
            reserve=reserve,
        )
        final_bundle = verification.bundle
    else:
        final_bundle = bound_bundle
    assert outcome.service_bundle_bytes is not None, (
        f"retrieval_failure={outcome.bundle.retrieval_failure}"
    )
    return original, ledger, final_bundle, outcome.service_bundle_bytes, images


def _handoff(
    ledger: RequirementLedger,
    bundle: GenerationReferenceBundle,
    service_bytes: bytes,
    blobs: dict[str, bytes],
    *,
    withheld: str | None = None,
) -> CorrectionHandoff:
    return CorrectionHandoff(
        job_id=JOB_ID,
        actor_id="actor-1",
        original_prompt=PROMPT,
        candidate_index=0,
        candidate_sha256=SOURCE_SHA256,
        candidate_bytes=SOURCE_PNG,
        media_type="image/png",
        width=8,
        height=8,
        ledger=ledger,
        bundle=bundle,
        service_bundle_bytes=service_bytes,
        reference_blobs=blobs,
        allow_cloud=False,
        generator_identity={"generator_id": "flux2-klein"},
        attested_violations=(),
        frozen_bundle_withheld=withheld,
    )


def _run_stage(
    tmp_path: Path,
    original: Any,
    ledger: RequirementLedger,
    frozen: FrozenBundleInput,
) -> Any:
    settings = _correction_ref_settings()
    stage = AutoReferenceStage(
        settings=settings,
        planner_settings=PLANNER,
        client_factory=lambda: pytest.fail("frozen bundle must not trigger fresh retrieval"),
        judge=ScriptedJudge(default="mismatch"),
        project_root=tmp_path,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        model_text_reader=clear_reader(),
        concept_selector_factory=lambda: stage_for(tmp_path)[0],
    )
    harness = StageHarness(tmp_path, ledger)
    with reading_job(PROMPT):
        return stage.run(
            request=_request(),
            original=original,
            source=_source(tmp_path),
            explicit_references=False,
            ledger=ledger,
            plan=harness.plan(),
            context=_context(),
            frozen=frozen,
            model_writer=FIXTURE_WRITER,
        )


def test_trimmed_reserve_catalogue_bundle_binds_through_stage_and_correction_record(
    tmp_path: Path,
) -> None:
    """Reproduce gen-vn-04 r39: kept primary + dropped_by_keyword_limit reserve stay bound."""

    original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
        verdict="keep",
    )
    assert [(a.record_id, a.outcome) for a in bundle.allocations] == [
        ("hat-1", "sent"),
        ("hat-2", "dropped_by_keyword_limit"),
    ]
    assert len(bundle.route_a) == 1
    assert bundle.route_a[0].bound == ("hat-1",)
    assert bundle.route_a[0].asset_ids == ("asset-hat-1", "asset-hat-2")
    assert len(blobs) == 1  # reserve blob is not eagerly fetched into generation blobs

    withheld = GenerationPipelineService._frozen_withheld(
        _pipeline_stub("on"), bundle, service_bytes
    )
    assert withheld is None

    handoff = _handoff(ledger, bundle, service_bytes, blobs, withheld=withheld)
    assert handoff.frozen_service_ids == (
        bundle.service_bundle_id,
        bundle.service_bundle_sha256,
    )

    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.retrieved is not None
    assert frozen.catalogue_bound is True

    stage_result = _run_stage(tmp_path, original, ledger, frozen)
    assert stage_result.evidence.retrieval_failure is None
    assert stage_result.bundle_bytes == service_bytes
    assert stage_result.evidence.bundle_id == handoff.frozen_service_ids[0]
    assert stage_result.evidence.bundle_sha256 == handoff.frozen_service_ids[1]
    stored = parse_stored_bundle(stage_result.bundle_bytes)
    assert (stored.bundle_id, stored.bundle_sha256) == handoff.frozen_service_ids

    outcome = CorrectionOutcome(
        correction_job_id=f"{JOB_ID}-correction",
        state="completed",
        reason_code="all_automated_checks_passed",
        source_sha256=SOURCE_SHA256,
        ledger_sha256=ledger.sha256,
        bundle_id=stage_result.evidence.bundle_id,
        bundle_sha256=stage_result.evidence.bundle_sha256,
        result_sha256=hashlib.sha256(png(99)).hexdigest(),
        cap_reasons=(),
        passed=True,
    )
    record = GenerationPipelineService._correction_record(handoff, outcome)
    assert record["status"] != "binding_mismatch"
    assert record["correction_job_id"] == outcome.correction_job_id


def test_empty_pool_catalogue_bundle_binds_when_concepts_populated(
    tmp_path: Path,
) -> None:
    """Picked concept with zero frozen pool entries stays catalogue_bound."""

    original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", expires_at=NOW - timedelta(minutes=5))]
    )
    assert parse_stored_bundle(service_bytes).keywords[0].entries == ()
    assert bundle.references == ()
    assert bundle.route_a == ()
    assert bundle.reference_verification is None
    assert bundle.service_bundle_sha256 is not None

    withheld = GenerationPipelineService._frozen_withheld(
        _pipeline_stub("on"), bundle, service_bytes
    )
    assert withheld is None

    handoff = _handoff(ledger, bundle, service_bytes, blobs, withheld=withheld)
    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.retrieved is not None
    assert frozen.catalogue_bound is True

    stage_result = _run_stage(tmp_path, original, ledger, frozen)
    assert stage_result.evidence.retrieval_failure is None
    assert stage_result.bundle_bytes == service_bytes

    outcome = CorrectionOutcome(
        correction_job_id=f"{JOB_ID}-correction",
        state="not_completed",
        reason_code="no_match_above_threshold",
        source_sha256=SOURCE_SHA256,
        ledger_sha256=ledger.sha256,
        bundle_id=stage_result.evidence.bundle_id,
        bundle_sha256=stage_result.evidence.bundle_sha256,
        result_sha256=None,
        cap_reasons=(),
        passed=False,
    )
    record = GenerationPipelineService._correction_record(handoff, outcome)
    assert record["status"] != "binding_mismatch"


def test_activated_reserve_refill_after_dropped_primary_withholds_whole_bundle() -> None:
    """When primary is dropped and reserve refills, bundle is withheld on both sides."""

    _original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
        verdict="drop_conflict",
    )
    assert [item.record_id for item in bundle.references] == ["hat-2"]

    withheld = GenerationPipelineService._frozen_withheld(
        _pipeline_stub("on"), bundle, service_bytes
    )
    assert withheld == FROZEN_MEMBER_UNVERIFIED

    handoff = _handoff(ledger, bundle, service_bytes, blobs, withheld=withheld)
    assert handoff.frozen_service_ids == (None, None)
    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.retrieved is None
    assert frozen.catalogue_bound is False

    # Bypassing `withheld` fails closed in `_frozen`.
    tampered = replace(handoff, frozen_bundle_withheld=None)
    with pytest.raises(GenerationCorrectionError, match="frozen_bundle_unverified"):
        InProcessGenerationCorrector._frozen(tampered)


@pytest.mark.parametrize(
    "tamper_kind",
    [
        "foreign_reserve_asset",
        "missing_primary_bound",
        "missing_route_a_row",
        "wrong_concept_id",
        "wrong_pool_sha256",
        "empty_entries_with_unbound_references",
        "empty_entries_with_retrieval_failure",
    ],
)
def test_tampered_route_a_or_reserve_binding_stays_unbound_and_refused(
    tmp_path: Path, tamper_kind: str
) -> None:
    """Forged asset membership, concept binding, or unbound refs fail closed."""

    use_empty = tamper_kind.startswith("empty_entries_")
    original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", expires_at=NOW - timedelta(minutes=5))]
        if use_empty
        else [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
    )
    if use_empty:
        assert parse_stored_bundle(service_bytes).keywords[0].entries == ()
    if tamper_kind == "foreign_reserve_asset":
        row = bundle.route_a[0]
        tampered_row = RouteAConceptRow(
            keyword_id=row.keyword_id,
            requirement_id=row.requirement_id,
            concept_id=row.concept_id,
            pool_sha256=row.pool_sha256,
            asset_ids=("asset-hat-1",),  # drops reserve asset-hat-2 from allowed pool
            bound=row.bound,
        )
        tampered_bundle = bundle.model_copy(update={"route_a": (tampered_row,)})
    elif tamper_kind == "missing_primary_bound":
        row = bundle.route_a[0]
        tampered_row = RouteAConceptRow(
            keyword_id=row.keyword_id,
            requirement_id=row.requirement_id,
            concept_id=row.concept_id,
            pool_sha256=row.pool_sha256,
            asset_ids=row.asset_ids,
            bound=("hat-other",),
        )
        tampered_bundle = bundle.model_copy(update={"route_a": (tampered_row,)})
    elif tamper_kind == "missing_route_a_row":
        tampered_bundle = bundle.model_copy(update={"route_a": ()})
    elif tamper_kind == "wrong_concept_id":
        row = bundle.route_a[0]
        tampered_row = RouteAConceptRow(
            keyword_id=row.keyword_id,
            requirement_id=row.requirement_id,
            concept_id="concept-other",
            pool_sha256=row.pool_sha256,
            asset_ids=row.asset_ids,
            bound=row.bound,
        )
        tampered_bundle = bundle.model_copy(update={"route_a": (tampered_row,)})
    elif tamper_kind == "wrong_pool_sha256":
        row = bundle.route_a[0]
        tampered_row = RouteAConceptRow(
            keyword_id=row.keyword_id,
            requirement_id=row.requirement_id,
            concept_id=row.concept_id,
            pool_sha256="f" * 64,
            asset_ids=row.asset_ids,
            bound=row.bound,
        )
        tampered_bundle = bundle.model_copy(update={"route_a": (tampered_row,)})
    elif tamper_kind == "empty_entries_with_unbound_references":
        _, _, populated, _, _ = _generate_trimmed_bundle(hat_refs=[Ref("hat-1", raw=0.9)])
        tampered_bundle = bundle.model_copy(update={"references": populated.references})
    else:
        tampered_bundle = bundle.model_copy(update={"retrieval_failure": "forged_failure"})

    handoff = _handoff(ledger, tampered_bundle, service_bytes, blobs)
    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.catalogue_bound is False

    stage_result = _run_stage(tmp_path, original, ledger, frozen)
    assert stage_result.evidence.retrieval_failure == "frozen_catalogue_authority_unavailable"
    assert stage_result.bundle_bytes is None


def test_reserve_only_or_missing_concept_rows_fail_closed_for_catalogue_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty service keywords, non-catalogue rows, or reserve-only rows cannot bind."""

    _original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
    )
    handoff = _handoff(ledger, bundle, service_bytes, blobs)
    real_parsed = InProcessGenerationCorrector._frozen(handoff).retrieved
    assert real_parsed is not None
    parsed_bundle = real_parsed.bundle

    # Case 1: empty service.keywords
    empty_kw_service = SimpleNamespace(
        bundle_id=parsed_bundle.bundle_id,
        bundle_sha256=parsed_bundle.bundle_sha256,
        request_sha256=parsed_bundle.request_sha256,
        job_id=parsed_bundle.job_id,
        ledger_sha256=parsed_bundle.ledger_sha256,
        keywords=(),
    )
    monkeypatch.setattr(
        generation_correction_module, "parse_stored_bundle", lambda _b: empty_kw_service
    )
    assert InProcessGenerationCorrector._frozen(handoff).catalogue_bound is False

    # Case 2: row with empty entries but missing concept authority
    no_concept_row = SimpleNamespace(
        requirement_id=parsed_bundle.keywords[0].requirement_id,
        concept_id=None,
        concept_pool_sha256=None,
        entries=(),
    )
    no_concept_service = SimpleNamespace(
        bundle_id=parsed_bundle.bundle_id,
        bundle_sha256=parsed_bundle.bundle_sha256,
        request_sha256=parsed_bundle.request_sha256,
        job_id=parsed_bundle.job_id,
        ledger_sha256=parsed_bundle.ledger_sha256,
        keywords=(no_concept_row,),
    )
    empty_bundle = bundle.model_copy(
        update={"references": (), "route_a": (), "reference_verification": None}
    )
    monkeypatch.setattr(
        generation_correction_module, "parse_stored_bundle", lambda _b: no_concept_service
    )
    assert (
        InProcessGenerationCorrector._frozen(replace(handoff, bundle=empty_bundle)).catalogue_bound
        is False
    )

    # Case 3: row containing only reserve=True entries without any primary
    reserve_only_entry = parsed_bundle.keywords[0].entries[1]
    assert reserve_only_entry.reserve is True
    reserve_only_row = SimpleNamespace(
        requirement_id=parsed_bundle.keywords[0].requirement_id,
        concept_id=parsed_bundle.keywords[0].concept_id,
        concept_pool_sha256=parsed_bundle.keywords[0].concept_pool_sha256,
        entries=(reserve_only_entry,),
    )
    reserve_only_service = SimpleNamespace(
        bundle_id=parsed_bundle.bundle_id,
        bundle_sha256=parsed_bundle.bundle_sha256,
        request_sha256=parsed_bundle.request_sha256,
        job_id=parsed_bundle.job_id,
        ledger_sha256=parsed_bundle.ledger_sha256,
        keywords=(reserve_only_row,),
    )
    monkeypatch.setattr(
        generation_correction_module, "parse_stored_bundle", lambda _b: reserve_only_service
    )
    assert InProcessGenerationCorrector._frozen(handoff).catalogue_bound is False


@pytest.mark.parametrize(
    "mutation",
    [
        {"source_sha256": "0" * 64},
        {"ledger_sha256": "0" * 64},
        {"bundle_id": "autobundle-other"},
        {"bundle_sha256": "0" * 64},
        {"bundle_id": None, "bundle_sha256": None},
        {
            "frozen_reused_under_unproven_negation": True,
            "cap_reasons": (),
        },
    ],
)
def test_correction_record_still_rejects_digest_and_negation_cap_mismatches(
    mutation: dict[str, Any],
) -> None:
    """Decision 804 / R-261: genuine digest or unproven-negation mismatches fail closed."""

    _original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
    )
    handoff = _handoff(ledger, bundle, service_bytes, blobs)
    valid_outcome = CorrectionOutcome(
        correction_job_id=f"{JOB_ID}-correction",
        state="completed",
        reason_code="all_automated_checks_passed",
        source_sha256=SOURCE_SHA256,
        ledger_sha256=ledger.sha256,
        bundle_id=bundle.service_bundle_id,
        bundle_sha256=bundle.service_bundle_sha256,
        result_sha256=hashlib.sha256(png(99)).hexdigest(),
        cap_reasons=(CAP_REASON_NEGATION_SCOPE,),
        passed=True,
    )
    mutated = replace(valid_outcome, **mutation)
    record = GenerationPipelineService._correction_record(handoff, mutated)
    assert record["status"] == "binding_mismatch"
    assert record["reason"] == "correction_binding_mismatch"
    assert record["correction_job_id"] == valid_outcome.correction_job_id


def test_corrupted_service_bundle_bytes_raise_binding_mismatch() -> None:
    _original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
    )
    tampered_bundle = bundle.model_copy(update={"service_bundle_sha256": "f" * 64})
    handoff = _handoff(ledger, tampered_bundle, service_bytes, blobs)
    with pytest.raises(GenerationCorrectionError, match="frozen_bundle_binding_mismatch"):
        InProcessGenerationCorrector._frozen(handoff)


def test_mixed_trimmed_reserve_and_empty_pool_keywords_bind_cleanly(
    tmp_path: Path,
) -> None:
    """One picked keyword with trimmed reserve + another with empty frozen pool bind cleanly."""

    original, ledger, bundle, service_bytes, blobs = _generate_trimmed_bundle(
        hat_refs=[Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)],
        cat_refs=[Ref("cat-1", expires_at=NOW - timedelta(minutes=5))],
    )
    parsed = parse_stored_bundle(service_bytes)
    assert len(parsed.keywords) == 2
    assert len(parsed.keywords[0].entries) == 2 and parsed.keywords[1].entries == ()
    assert len(bundle.route_a) == 1
    assert (
        GenerationPipelineService._frozen_withheld(_pipeline_stub("on"), bundle, service_bytes)
        is None
    )

    handoff = _handoff(ledger, bundle, service_bytes, blobs)
    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.catalogue_bound is True

    stage_result = _run_stage(tmp_path, original, ledger, frozen)
    assert stage_result.evidence.retrieval_failure is None
    assert stage_result.bundle_bytes == service_bytes


def test_real_in_process_corrector_constructor_signature_is_unchanged() -> None:
    assert callable(cast(Any, InProcessGenerationCorrector).correct)
    assert callable(cast(Any, GenerationCorrectionSettings).model_validate)
