"""Attempt-2 CPU regression contracts; editors/VLMs are labelled doubles."""

from __future__ import annotations

import asyncio
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    CorrectionSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.editor_contracts import ReferenceSupport
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.references import BindingStrength
from tests.support.store_transfer import fixture_store_policy
from tests.unit.test_auto_reference_stage import _references
from tests.unit.test_auto_references import (
    _allocate,
    _edited,
    _evidence,
    _finalize,
    _material,
    _outcome,
    _passed,
)
from tests.unit.test_reference_pass_execution import (
    execute,
    support_request,
)


def references(**changes: Any) -> Any:
    return _references(
        mode="off",
        knowledge=None,
        multipass={
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 1.0,
        },
        **changes,
    )


def test_native_semantic_happy_chain_and_full_regions(monkeypatch: Any) -> None:
    support = support_request()
    support = replace(
        support, policy=support.policy.model_copy(update={"preservation_mode": "semantic"})
    )
    result, editor, visual, *_ = execute(monkeypatch, composite=False, support_override=support)
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 2 and len(visual.calls) == 3
    assert {region.region_id for region in visual.whole_regions} == {"r-placement", "r-second"}
    assert all(
        source == support.reviewed_plan.provenance.source_sha256 for source, _ in visual.calls
    )
    first, second = editor.requests
    assert [item.requirement_id for item in first.requirements] == ["q1"]
    assert [(item.requirement_id, item.disposition.value) for item in second.requirements] == [
        ("q1", "protect"),
        ("q2", "repair"),
    ]
    assert "A bowl." not in result.multipass[0].compiled_instruction.text
    assert "A bowl." in result.multipass[1].compiled_instruction.text


@pytest.mark.parametrize("limit", [0, 1])
def test_off_mode_ignores_dormant_auto_cap(monkeypatch: Any, limit: int) -> None:
    support = support_request()
    support = replace(
        support,
        capabilities=support.capabilities.model_copy(
            update={"max_reference_images": 2, "reference_support": ReferenceSupport.MULTIPLE}
        ),
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=support,
        references_override=references(total_reference_limit=limit),
        allow_single=True,
    )
    assert result is None and not editor.requests


def test_pass_ids_are_stable_distinct_and_real_gemini_ledger_replay_refuses(
    monkeypatch: Any, tmp_path: Path
) -> None:
    from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
    from tests.sqlite_support import TEST_SQLITE_POLICY

    _, editor, *_ = execute(monkeypatch)
    _, replay, *_ = execute(monkeypatch)
    ids = [item.request_id for item in editor.requests]
    assert ids == [item.request_id for item in replay.requests] and ids[0] != ids[1]

    async def claim() -> None:
        (tmp_path / ".tmp").mkdir()
        ledger = GeminiCallLedger(
            tmp_path,
            tmp_path / ".tmp/ledger.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
        for call_id in ids:
            reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, call_id)
            assert await ledger.claim_transport_attempt(reservation, max_attempts=1)
            await ledger.settle(reservation, "completed")
        reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, ids[0])
        assert not await ledger.claim_transport_attempt(reservation, max_attempts=1)

    asyncio.run(claim())


def test_whole_visual_original_source_tamper_refuses(monkeypatch: Any) -> None:
    result, *_ = execute(monkeypatch)
    whole = result.multipass_final_verifications[0]
    changed = whole.model_copy(
        update={
            "visual_report": whole.visual_report.model_copy(
                update={
                    "provenance": whole.visual_report.provenance.model_copy(
                        update={"source_sha256": "f" * 64}
                    )
                }
            )
        }
    )
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields["multipass_final_verifications"] = (changed, *result.multipass_final_verifications[1:])
    with pytest.raises(ValueError, match="whole verification"):
        CorrectionPipelineResult(**fields)


@pytest.mark.parametrize("enabled", [False, True])
def test_deadline_fit_only_when_enabled(enabled: bool) -> None:
    root = Path(__file__).resolve().parents[2]
    values: Any = runtime_settings_profile_payload(
        load_runtime_settings(root / "configs/dev.yaml", root).settings
    )["correction"]
    values["references"]["multipass"].update(enabled=enabled, pass_timeout_seconds=400.0)
    if enabled:
        with pytest.raises(ValidationError, match="cannot fit candidate deadline"):
            CorrectionSettings.model_validate(values)
    else:
        validated = CorrectionSettings.model_validate(values)
        assert validated.references is not None
        assert validated.references.multipass.pass_timeout_seconds == 400.0
        values["references"]["multipass"]["pass_timeout_seconds"] = -1.0
        with pytest.raises(ValidationError):
            CorrectionSettings.model_validate(values)


def test_execution_reserves_final_verification_time(monkeypatch: Any) -> None:
    result, editor, *_ = execute(monkeypatch, deadline_seconds=3.0)
    assert result.status is PipelineStatus.UNSUPPORTED and not editor.requests
    assert result.reason_codes == ("multipass_deadline_budget_unavailable",)


def test_execution_pass_bound_refuses(monkeypatch: Any) -> None:
    settings = references()
    settings = settings.model_copy(
        update={"multipass": settings.multipass.model_copy(update={"max_passes": 1})}
    )
    result, editor, *_ = execute(monkeypatch, references_override=settings)
    assert result.reason_codes == ("multipass_pass_limit_exceeded",) and not editor.requests


def test_job_owned_atomic_budget_survives_reopen_failure_and_cancellation(
    project_tmp: Path,
) -> None:
    from tests.unit.test_correction_jobs import create_job, store

    job_store = store(project_tmp)
    create_job(job_store)
    job_store.bind_multipass_vlm_budget("job-1", extra_calls=3)
    for key in (
        "visual-pass-cup",
        "identity-pass-cup",
        "visual-pass-bowl",
        "identity-pass-bowl",
        "visual-whole",
        "identity-final-cup",
        "identity-final-bowl",
    ):
        job_store.claim_multipass_vlm_call("job-1", key)
    # Failed dispatch/cancellation cannot refund; a new store/route never refills.
    with pytest.raises(RuntimeError):
        job_store.claim_multipass_vlm_call("job-1", "identity-pass-cup")
        raise RuntimeError("labelled failed dispatch")
    with pytest.raises(asyncio.CancelledError):
        job_store.claim_multipass_vlm_call("job-1", "identity-pass-cup")
        raise asyncio.CancelledError("labelled cancelled dispatch")
    reopened = store(project_tmp)
    reopened.bind_multipass_vlm_budget("job-1", extra_calls=3)
    from image_correction.correction_jobs import CorrectionJobConflictError

    with pytest.raises(CorrectionJobConflictError, match="binding differs"):
        reopened.bind_multipass_vlm_budget("job-1", extra_calls=4)

    def retry(_: int) -> bool:
        try:
            reopened.claim_multipass_vlm_call("job-1", "identity-pass-cup")
            return True
        except TimeoutError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(retry, range(4))) == 1
    with closing(sqlite3.connect(job_store.database_path)) as connection:
        assert (
            connection.execute(
                "SELECT remaining_calls FROM correction_multipass_vlm_budgets"
            ).fetchone()[0]
            == 0
        )
    create_job(job_store, "job-2")
    job_store.bind_multipass_vlm_budget("job-2", extra_calls=0)
    job_store.claim_multipass_vlm_call("job-2", "visual-whole")
    with pytest.raises(TimeoutError):
        job_store.claim_multipass_vlm_call("job-2", "visual-whole")


@pytest.mark.parametrize("reverse", [False, True])
def test_scoped_allocation_identity_keeps_original_evidence(reverse: bool) -> None:
    from image_correction.audit_plan import EditOperationKind
    from tests.unit.auto_reference_doubles import ScriptedJudge

    plan, evidence = _edited(
        [
            ("edit-hat", EditOperationKind.ADD, ["req-hat"]),
            ("edit-cat", EditOperationKind.ADD, ["req-cat"]),
        ]
    )
    material = _material(evidence)
    order = ("edit-cat", "edit-hat") if reverse else ("edit-hat", "edit-cat")
    scopes: list[str] = []
    for edit_id in order:
        prepared = _allocate(material, plan, selected_edit_ids=frozenset({edit_id}))
        result = _finalize(_passed(), prepared, ScriptedJudge(default="match"))
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
        assert prepared.evidence is evidence and len(prepared.evidence.keywords) == 2
        assert prepared.selected_edit_ids is not None
        scopes.extend(prepared.selected_edit_ids)
    assert set(scopes) == set(order)


def overflow_support(*, unknown: bool) -> Any:
    support = support_request()
    plan = support.reviewed_plan.plan
    edits = (plan.edits[0].model_copy(update={"reference_ids": ("ref3", "ref1")}), plan.edits[1])
    plan = plan.model_copy(update={"edits": edits})
    replay = support.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": support.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        }
    )
    evidence = support.evidence
    optional = evidence.reference_bindings[0].model_copy(
        update={
            "binding_id": "binding-3",
            "reference_asset_id": "ref3",
            "reference_version_id": "ref-version-3",
            "binding_strength": BindingStrength.SHOULD_GUIDE,
        }
    )
    image = replace(
        evidence.reference_images["ref1"], reference_asset_id="ref3", image_id="reference-3"
    )
    return replace(
        support,
        reviewed_plan=replay,
        evidence=replace(
            evidence,
            plan_sha256=replay.provenance.plan_sha256,
            reference_bindings=evidence.reference_bindings
            if unknown
            else (*evidence.reference_bindings, optional),
            reference_images={**evidence.reference_images, "ref3": image},
        ),
    )


@pytest.mark.parametrize(
    "unknown,subset,code",
    [
        (False, True, None),
        (True, True, "multipass_mandatory_reference_limit_exceeded"),
        (False, False, "multipass_object_reference_limit_exceeded"),
    ],
)
def test_execution_subsets_only_known_optional_references(
    monkeypatch: Any, unknown: bool, subset: bool, code: str | None
) -> None:
    settings = references()
    if subset:
        settings = settings.model_copy(
            update={
                "multipass": settings.multipass.model_copy(
                    update={"object_overflow_policy": "subset_non_mandatory"}
                )
            }
        )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=overflow_support(unknown=unknown),
        references_override=settings,
    )
    if code:
        assert result.reason_codes == (code,) and not editor.requests
    else:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
        assert result.multipass[0].reference_pass.reference_ids == ("ref1",)
        assert result.multipass[0].reference_pass.omitted_reference_ids == ("ref3",)
        assert [ref.reference_id for ref in editor.requests[0].references] == ["ref1"]


@pytest.mark.parametrize(
    "kind,text",
    [
        ("relation", "The cup is beside the bowl."),
        ("count", "Exactly two vessels."),
        ("negative", "No duplicate bowl."),
    ],
)
def test_future_dependent_obligations_are_absent_from_editor_prompts(
    monkeypatch: Any, kind: str, text: str
) -> None:
    from tests.unit.test_reference_pass_execution import VisualDouble

    support = support_request()
    original = support.reviewed_plan.plan
    requirement = original.requirements[0].model_copy(
        update={
            "id": "q-dependent",
            "kind": original.requirements[0].kind.__class__(kind),
            "text": text,
            "depends_on": ("q1", "q2"),
        }
    )
    plan = original.model_copy(update={"requirements": (*original.requirements, requirement)})
    replay = support.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": support.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        }
    )
    support = replace(
        support,
        reviewed_plan=replay,
        evidence=replace(support.evidence, plan_sha256=replay.provenance.plan_sha256),
    )

    class DependentVisualDouble(VisualDouble):
        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            result = super().__call__(*args, **kwargs)
            if kwargs.get("verification_suffix", "").startswith("whole"):
                checks = tuple(
                    check.model_copy(update={"status": check.status.__class__("satisfied")})
                    if check.requirement_id == "q-dependent"
                    else check
                    for check in result.payload.checks
                )
                return result.model_copy(
                    update={"payload": result.payload.model_copy(update={"checks": checks})}
                )
            return result

    result, editor, visual, *_ = execute(
        monkeypatch, support_override=support, visual=DependentVisualDouble()
    )
    assert len(editor.requests) == 2 and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert text not in result.multipass[0].compiled_instruction.text
    assert text in result.multipass[1].compiled_instruction.text
    assert any(item.text == text for item in visual.requests[-1].requirements)


@pytest.mark.parametrize(
    "legacy",
    [
        "current",
        "missing_counter",
        "missing_counter_unlimited_cap",
        "missing_material",
        "unlimited_evidence_finite_cap",
        "unlimited_evidence_unlimited_cap",
    ],
)
def test_explicit_auto_planning_exit_integrates_and_legacy_counter_refuses(
    monkeypatch: Any, tmp_path: Path, legacy: str
) -> None:
    import tests.unit.test_reference_pass_execution as harness
    from tests.unit.test_auto_reference_stage import Harness, _ledger, _run, _source

    original, ledger = _ledger()
    settings = _references(multipass=references().multipass.model_dump())
    stage = Harness(tmp_path, ledger, settings=settings)
    evidence = _run(stage, ledger, original, _source(tmp_path), explicit_references=True).evidence
    assert evidence.execution_extra_vlm_calls_remaining == 1
    assert not stage.judge.calls
    if legacy in {"missing_counter", "missing_counter_unlimited_cap"}:
        evidence = evidence.model_copy(update={"execution_extra_vlm_calls_remaining": None})
    # An unlimited request with neither a remainder nor the marker must refuse (the guard at
    # reference_pass_execution.py: "multipass_vlm_budget_unbound"); a finite cap hides that.
    unlimited_cap = legacy in {"unlimited_evidence_unlimited_cap", "missing_counter_unlimited_cap"}
    if legacy.startswith("unlimited_evidence"):
        # Decision 457: planning under an unlimited cap records the marker, not a remainder.
        evidence = evidence.model_copy(
            update={
                "execution_extra_vlm_calls_remaining": None,
                "execution_extra_vlm_calls_unlimited": True,
            }
        )
    real_run = cast(Any, harness).run_reference_passes

    def wrapped(**kwargs: Any) -> Any:
        registry = kwargs["registry"]
        registry.auto_reference_material = lambda auth: (
            None
            if legacy == "missing_material"
            else SimpleNamespace(bundle=None, evidence=evidence)
        )
        # Legitimate explicit-reference material has no bundle; real allocator/finalizer run.
        registry.auto_reference_now = lambda: __import__("datetime").datetime.now(
            __import__("datetime").UTC
        )
        registry.auto_reference_use = lambda auth, material: None
        kwargs["authorization"].service_id = "route"
        kwargs["authorization"].capability_id = kwargs["support"].capabilities.capability_id
        kwargs["resolved"].settings.editor = SimpleNamespace(
            route_uses_cloud_boundary=lambda service: False
        )
        kwargs["resolved"].settings.requirement_planner = None
        return real_run(**kwargs)

    monkeypatch.setattr(harness, "run_reference_passes", wrapped)
    support = support_request()
    if unlimited_cap:
        from image_correction.support_assembly import policy_sha256

        policy = support.policy.model_copy(
            update={"max_extra_vlm_calls": None, "extra_vlm_calls_unlimited": True}
        )
        support = replace(
            support,
            policy=policy,
            evidence=replace(support.evidence, policy_sha256=policy_sha256(policy)),
        )
    result, editor, *_ = execute(
        monkeypatch, references_override=settings, support_override=support
    )
    if legacy in {
        "missing_counter",
        "missing_counter_unlimited_cap",
        "missing_material",
        "unlimited_evidence_finite_cap",
    }:
        assert result.reason_codes == ("multipass_vlm_budget_unbound",) and not editor.requests
    else:
        assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
        assert len(editor.requests) == 2


def test_an_unlimited_job_budget_counts_every_call_and_never_refuses(project_tmp: Path) -> None:
    from image_correction.correction_jobs import CorrectionJobConflictError
    from tests.unit.test_correction_jobs import create_job, store

    job_store = store(project_tmp)
    create_job(job_store)
    job_store.bind_multipass_vlm_budget("job-1", extra_calls=None)
    job_store.bind_multipass_vlm_budget("job-1", extra_calls=None)
    # The first claim of a call is its normal call; every repeat is an extra call, all counted.
    for _ in range(25):
        job_store.claim_multipass_vlm_call("job-1", "identity-pass-cup")
    with closing(sqlite3.connect(job_store.database_path)) as connection:
        spent = connection.execute(
            "SELECT spent_calls FROM correction_multipass_vlm_unlimited WHERE job_id = ?",
            ("job-1",),
        ).fetchone()
        finite = connection.execute("SELECT COUNT(*) FROM correction_multipass_vlm_budgets")
        assert finite.fetchone()[0] == 0
    assert spent[0] == 24
    # A bound allowance never changes kind on a route continuation.
    with pytest.raises(CorrectionJobConflictError, match="binding differs"):
        job_store.bind_multipass_vlm_budget("job-1", extra_calls=3)
    create_job(job_store, "job-2")
    job_store.bind_multipass_vlm_budget("job-2", extra_calls=3)
    with pytest.raises(CorrectionJobConflictError, match="binding differs"):
        job_store.bind_multipass_vlm_budget("job-2", extra_calls=None)
    with pytest.raises(ValueError, match="non-negative or None"):
        job_store.bind_multipass_vlm_budget("job-2", extra_calls=-1)
    create_job(job_store, "job-3")
    with pytest.raises(CorrectionJobConflictError, match="unbound"):
        job_store.claim_multipass_vlm_call("job-3", "visual-whole")


def test_the_unlimited_marker_is_omitted_unless_set_and_excludes_a_remainder() -> None:
    from image_correction.auto_reference_evidence import AutoReferenceEvidence

    plain = _evidence((), built=None)
    assert "execution_extra_vlm_calls_unlimited" not in plain.model_dump(mode="json")
    marked = AutoReferenceEvidence.model_validate(
        {**plain.model_dump(mode="json"), "execution_extra_vlm_calls_unlimited": True}
    )
    assert marked.model_dump(mode="json")["execution_extra_vlm_calls_unlimited"] is True
    with pytest.raises(ValueError, match="no remainder"):
        AutoReferenceEvidence.model_validate(
            {
                **plain.model_dump(mode="json"),
                "execution_extra_vlm_calls_unlimited": True,
                "execution_extra_vlm_calls_remaining": 1,
            }
        )


def test_the_pass_execution_refuses_an_unresolved_policy_with_the_closed_code(
    monkeypatch: Any,
) -> None:
    from image_correction.contracts import EXTRA_VLM_CALLS_UNRESOLVED

    support = support_request()
    unresolved = support.policy.model_copy(update={"max_extra_vlm_calls": None})
    support = replace(support, policy=unresolved)
    result, editor, *_ = execute(monkeypatch, support_override=support)
    assert result.reason_codes == (EXTRA_VLM_CALLS_UNRESOLVED,) and not editor.requests


@pytest.mark.parametrize("reverse", [False, True])
def test_enabled_auto_two_object_chain_real_scoped_allocation(
    monkeypatch: Any, project_tmp: Path, reverse: bool
) -> None:
    """Real planner/allocator/finalizer/pipeline; admission and authority seams are doubles."""
    import image_correction.reference_pass_execution as execution
    from image_correction.auto_references import allocate_references, finalize_result
    from image_correction.support_assembly import ReferenceImageEvidence
    from tests.unit.auto_reference_doubles import NOW, Ref, ScriptedJudge, build_bundle
    from tests.unit.test_correction_jobs import create_job, store
    from tests.unit.test_reference_pass_execution import VisualDouble

    support = support_request()
    plan = support.reviewed_plan.plan
    edits = tuple(edit.model_copy(update={"reference_ids": ()}) for edit in plan.edits)
    if reverse:
        edits = tuple(reversed(edits))
    plan = plan.model_copy(update={"edits": edits})
    replay = support.reviewed_plan.model_copy(
        update={
            "plan": plan,
            "provenance": support.reviewed_plan.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        }
    )
    support = replace(
        support,
        reviewed_plan=replay,
        evidence=replace(
            support.evidence,
            plan_sha256=replay.provenance.plan_sha256,
            reference_bindings=(),
            reference_images={},
        ),
    )
    built = build_bundle(
        [("q1", "cup", [Ref("cup", seed=1)]), ("q2", "bowl", [Ref("bowl", seed=2)])], job_id="job-1"
    )
    evidence = _evidence(
        (
            _outcome("K1", "q1", edit_ids=("ed1",), built=built),
            _outcome("K2", "q2", edit_ids=("ed2",), built=built),
        ),
        built=built,
    )
    evidence = evidence.model_copy(update={"execution_extra_vlm_calls_remaining": 0})
    material = _material(evidence, built)
    job_store = store(project_tmp)
    create_job(job_store)
    scoped_sets: list[Any] = []
    whole_sets: list[Any] = []
    registry = SimpleNamespace(
        store=job_store,
        resolve_placement=lambda *args, **kwargs: None,
        auto_reference_material=lambda auth: material,
        bind_auto_reference_whole_verification=lambda use, sets: whole_sets.extend(sets),
    )

    def prepare(**kwargs: Any) -> Any:
        scope = kwargs["reference_pass"]
        prepared = allocate_references(
            material,
            plan,
            service_id="route",
            capabilities=support.capabilities,
            policy=support.policy,
            total_reference_limit=1,
            per_keyword_max_references=1,
            cloud_route=False,
            horizon=NOW,
            selected_edit_ids=frozenset(scope.edit_ids),
            selected_reference_ids=frozenset(scope.reference_ids),
            # The store fixtures carry the labelled-reader stamp (tests.support.store_transfer).
            transfer_reader_policy=fixture_store_policy(),
        )
        # Explicit labelled authority seam. Real-registry rights/carrier tests run separately.
        prepared = replace(prepared, use=cast(Any, object()))
        scoped_sets.append(prepared)
        images = {
            asset_id: ReferenceImageEvidence(
                asset_id, value.image_id, built.blobs[value.image.blob.sha256]
            )
            for asset_id, value in prepared.images.items()
        }
        scoped = replace(
            kwargs["support"],
            auto_references=prepared.overlay,
            evidence=replace(
                kwargs["support"].evidence,
                reference_bindings=prepared.bindings,
                reference_images=images,
            ),
        )
        return scoped, prepared

    def finalize(result: Any, prepared: Any, **kwargs: Any) -> Any:
        return finalize_result(
            result,
            prepared,
            judge=kwargs["judge"],
            max_identity_reference_images=1,
            max_extra_calls=0,
            owner_run_id=kwargs["owner_run_id"],
            remaining_seconds=lambda: 10.0,
            record_replies=lambda replies: None,
        )

    judge = ScriptedJudge(default="match")

    class IdentityVisualDouble(VisualDouble):
        def complete_inline(self, *, deadline_monotonic: float, **kwargs: Any) -> Any:
            return judge(**kwargs)

    monkeypatch.setattr(execution, "prepare_auto_reference_support", prepare)
    monkeypatch.setattr(execution, "finalize_auto_reference_result", finalize)

    # Labelled lease seam; production dispatch remains covered by unchanged A3 tests.
    def unleased_use(self: Any, work: Any, consumer: Any, *args: Any, **kwargs: Any) -> Any:
        return consumer(*args, **kwargs)

    from image_correction.correction_pipeline import CorrectionPipeline

    monkeypatch.setattr(CorrectionPipeline, "_use", unleased_use)
    settings = _references(
        total_reference_limit=1,
        per_keyword_max_references=1,
        multipass=references().multipass.model_dump(),
    )
    result, editor, *_ = execute(
        monkeypatch,
        support_override=support,
        references_override=settings,
        registry_override=registry,
        visual=IdentityVisualDouble(),
    )
    assert result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, result.reason_codes
    assert len(editor.requests) == 2 and len(judge.calls) == 4
    assert [item.selected_edit_ids for item in scoped_sets] == [
        frozenset({edit.id}) for edit in edits
    ]
    assert len(whole_sets) == 2
    assert all(item.evidence is evidence for item in scoped_sets)
    assert {
        identity.keyword_id
        for item in result.multipass_final_verifications
        for identity in item.auto_references.identity
    } == {"K1", "K2"}
    with closing(sqlite3.connect(job_store.database_path)) as connection:
        assert (
            connection.execute(
                "SELECT remaining_calls FROM correction_multipass_vlm_budgets"
            ).fetchone()[0]
            == 0
        )


@pytest.mark.parametrize("extra_calls", [0, 2])
def test_candidate_continuation_cannot_recreate_spent_extra_pool(
    monkeypatch: Any, project_tmp: Path, extra_calls: int
) -> None:
    from tests.unit.test_correction_jobs import create_job, store
    from tests.unit.test_reference_pass_execution import VisualDouble

    job_store = store(project_tmp)
    create_job(job_store)
    registry = SimpleNamespace(store=job_store, resolve_placement=lambda *args, **kwargs: None)
    support = support_request()
    support = replace(
        support, policy=support.policy.model_copy(update={"max_extra_vlm_calls": extra_calls})
    )
    for _ in range(extra_calls + 1):
        result, editor, *_ = execute(
            monkeypatch,
            registry_override=registry,
            visual=VisualDouble(unknown=True),
            support_override=support,
        )
        assert (
            len(editor.requests) == 1
            and result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
        )
    result, editor, visual, *_ = execute(
        monkeypatch, registry_override=registry, support_override=support
    )
    assert result.status is PipelineStatus.FAILED and not visual.calls
    assert "visual_error:timeouterror" in result.reason_codes
    assert len(editor.requests) == 1


def test_real_visual_adapter_receives_whole_region_union() -> None:
    from image_correction.visual_composition import PipelineVisualVerifier
    from tests.unit.test_visual_composition import _editor_inputs, _review_bundle

    context, request, result, technical, reviewed_plan = _editor_inputs()
    captured: list[Any] = []

    class CaptureVerifier:
        async def verify_live(self, value: Any, **kwargs: Any) -> Any:
            captured.append(value)
            return None

    adapter = PipelineVisualVerifier(
        context=context,
        reviewed_plan=reviewed_plan,
        authority=_review_bundle(reviewed_plan),
        verifier=cast(Any, CaptureVerifier()),
        transport=cast(Any, SimpleNamespace()),
        provider_attests=True,
    )
    region = request.regions[0]
    second = region.model_copy(
        update={"region_id": "region-second", "description": "Second object footprint."}
    )
    adapter(
        request,
        result,
        technical,
        verification_suffix="whole-2",
        verification_region_inputs=(region, second),
    )
    assert set(captured[0].region_scope_summary) == {region.region_id, "region-second"}
    assert (
        captured[0].region_scope_summary["region-second"]["description"]
        == "Second object footprint."
    )


def test_budget_claim_respects_single_record_transaction_profile(project_tmp: Path) -> None:
    from image_correction.correction_jobs import CorrectionJobStore
    from tests.unit.test_correction_jobs import create_job, store

    original = store(project_tmp)
    create_job(original)
    narrowed = CorrectionJobStore(
        original._project_root,
        original.database_path,
        original.artifact_root,
        original._limits.model_copy(update={"max_transaction_records": 1}),
    )
    narrowed.bind_multipass_vlm_budget("job-1", extra_calls=1)
    narrowed.claim_multipass_vlm_call("job-1", "visual-whole")
    narrowed.claim_multipass_vlm_call("job-1", "visual-whole")
    with pytest.raises(TimeoutError):
        narrowed.claim_multipass_vlm_call("job-1", "visual-whole")


def test_pass_call_identity_binding_property(monkeypatch: Any) -> None:
    from image_correction.editor_contracts import ImageRole
    from image_correction.reference_multipass import (
        ReferencePass,
        ReferencePassExecution,
        retarget_pass_source,
    )
    from image_correction.support_assembly import _image_payload
    from tests.unit.test_support_assembly import _png

    _, editor, *_ = execute(monkeypatch)
    request = editor.requests[0]
    scope = ReferencePass("q1", ("ed1",), ("ref1",), ())

    @given(
        ordinal=st.integers(min_value=1, max_value=63),
        color=st.integers(min_value=0, max_value=254),
    )
    def binding(ordinal: int, color: int) -> None:
        source = _image_payload("source-property", ImageRole.SOURCE, _png((color, 0, 0)), 64)
        execution = ReferencePassExecution(scope, ordinal, source, frozenset(), ())
        call = retarget_pass_source(request, source, execution)
        replay = retarget_pass_source(
            request, source, replace(execution, prior_support_masks=(b"diagnostic-only",))
        )
        assert call.request_id == replay.request_id
        assert call.source.descriptor.sha256 == source.descriptor.sha256
        next_source = _image_payload(
            "source-property", ImageRole.SOURCE, _png((color + 1, 0, 0)), 64
        )
        assert call.request_id != retarget_pass_source(request, next_source, execution).request_id
        assert (
            call.request_id
            != retarget_pass_source(
                request, source, replace(execution, ordinal=ordinal + 1)
            ).request_id
        )

    binding()
