"""A whole-image edit whose authorization stores an editor text plan keeps its evidence.

``correction.editor_text`` with a key on stores the plan in the authorization. The coordinator
loads that authorization again for the global-structure evidence, so it needs the profile the
plan was derived from. The registry, the profile and the gates are real; the store of the replay
cases, the editor and the judges are the labelled doubles of ``test_global_structure_replay``.
"""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import test_composite_pipeline as composite_module
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import _with_job, job_store, route
from test_editor_text_config import DIRECT_PROFILE, payload_for
from test_global_structure_replay import Harness
from test_support_assembly import PROMPT, _request

from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_jobs import CorrectionJobState
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_projection import EditorTextPlan
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = {"exclude_changed_from_keep": True}
DIRECT = {"form": "direct", "exclude_changed_from_keep": True}
# The stored plan each profile derives for the harness job, written out by hand.
KEYED = [
    pytest.param(CHECKLIST, None, id="exclusion-only"),
    pytest.param(DIRECT, PROMPT, id="direct-sentence"),
]


def profile(**changes: Any) -> tuple[Any, str]:
    """The real resolved profile with ``editor_text`` changed, and its first editor route."""

    settings = RuntimeSettings.model_validate(payload_for(DIRECT_PROFILE, **changes))
    assert settings.correction is not None
    return (
        resolve_runtime_settings(settings, ROOT),
        settings.correction.candidate_policy.route_chain[0],
    )


def global_support(sentence: str | None) -> Any:
    """The harness's whole-image edit as an edit job that stores an editor text plan."""

    base = _request("global")
    plan = base.reviewed_plan.plan.model_copy(update={"edit_job": "edit-v1"})
    digest = canonical_plan_sha256(plan)
    assert base.evidence is not None
    return replace(
        base,
        reviewed_plan=ReviewedPlanReplay(
            plan=plan,
            provenance=base.reviewed_plan.provenance.model_copy(update={"plan_sha256": digest}),
        ),
        evidence=replace(base.evidence, plan_sha256=digest),
        editor_text=EditorTextPlan(sentence=sentence, user_image_ids=()),
    )


def keyed_harness(
    monkeypatch: pytest.MonkeyPatch, sentence: str | None, *, service_id: str, resolved: Any
) -> Harness:
    # The composed editor double takes only the V06 instruction, which has no direct form, so the
    # candidate is made from the cleaned checklist of the same plan. The candidate's record names
    # that plan, never the text; the sent text is covered by ``test_editor_text_direct``.
    composed = global_support(None)
    monkeypatch.setattr(
        composite_module,
        "_request",
        lambda _kind, *, capabilities: replace(composed, capabilities=capabilities),
    )
    return Harness(
        global_support(sentence),
        service_id=service_id,
        resolved=resolved,
        strategy=NATIVE_ONLY_PRESERVATION,
    )


@pytest.mark.parametrize(("changes", "sentence"), KEYED)
def test_a_keyed_global_edit_has_bound_evidence(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], sentence: str | None
) -> None:
    resolved, service_id = profile(**changes)
    harness = keyed_harness(monkeypatch, sentence, service_id=service_id, resolved=resolved)
    assert harness.replay() is True


@pytest.mark.parametrize(
    ("changes", "sentence"),
    [
        pytest.param(None, None, id="no-profile"),
        pytest.param({}, None, id="keys-off"),
        pytest.param(CHECKLIST, PROMPT, id="sentence-the-profile-does-not-send"),
        pytest.param(DIRECT, None, id="sentence-removed"),
        pytest.param(DIRECT, PROMPT + ".", id="sentence-changed"),
    ],
)
def test_a_stored_text_the_profile_does_not_derive_has_no_evidence(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any] | None, sentence: str | None
) -> None:
    resolved, service_id = profile(**(changes or {}))
    # The result is composed from the honest text: only the stored one is under test.
    harness = keyed_harness(
        monkeypatch,
        sentence,
        service_id=service_id,
        resolved=None if changes is None else resolved,
    )
    assert harness.replay() is False


@pytest.mark.parametrize(("changes", "sentence"), KEYED)
@pytest.mark.asyncio
async def test_a_keyed_global_job_completes_unverified(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, Any],
    sentence: str | None,
) -> None:
    """The job end of the same case, over a real store: G20, not the unbound evidence of G19."""

    resolved, service_id = profile(**changes)
    harness = keyed_harness(monkeypatch, sentence, service_id=service_id, resolved=resolved)
    probe = harness.store
    store = job_store(project_tmp)
    job = store.create_job(
        "job-1",
        actor_id="actor-1",
        idempotency_key="submit-keyed-global",
        request_sha256=probe.job.request_sha256,
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(seconds=120),
    )[0]
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        job = store.transition(job.job_id, state, expected_etag=job.etag)
    stored = {
        key: store.add_artifact(
            job.job_id, probe.records[key].kind, probe.records[key].media_type, probe.payloads[key]
        )[0]
        for key in ("request", "source", "review", "authorization")
    }
    store.register_authorization(
        replace(probe.authorization, payload_artifact_id=stored["authorization"].artifact_id),
        idempotency_key="authorization-keyed-global",
    )
    result = _with_job(harness.result, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route(service_id, lambda _context: result, lambda: None),
                capability_id=harness.authorization.capability_id,
            ),
        ),
        settings=automatic_settings(
            service_id,
            allow_global_edit=True,
            automatic_global_pass="completed_unverified_only",
        ),
        resolved=resolved,
    )

    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    recorded = disposition(store, job.job_id)
    assert (final.state, final.reason_code) == (
        CorrectionJobState.COMPLETED_UNVERIFIED,
        "global_structure_check_unqualified",
    ), recorded
    assert recorded["gate_id"] == "G20"
    assert recorded["passed_automated_checks"] is False


def test_every_registry_the_product_builds_gets_the_profile() -> None:
    """The class of the defect: a registry without ``resolved`` refuses every keyed job."""

    built = []
    for folder in ("src", "scripts", "tools"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            if "ReviewedExecutionRegistry(" not in text:
                continue
            for node in ast.walk(ast.parse(text)):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in {"ReviewedExecutionRegistry", "CandidateCoordinator"}
                ):
                    built.append(path.relative_to(ROOT).as_posix())
                    assert "resolved" in {item.arg for item in node.keywords}, path
    assert sorted(built) == [
        "scripts/wp10_vlm_live_requalification.py",
        "src/image_correction/candidate_coordinator.py",
        "src/image_correction/correction_production.py",
        "src/image_correction/correction_production.py",
    ]
