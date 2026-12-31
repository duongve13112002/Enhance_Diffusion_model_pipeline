"""Every route stamp and binding of a masked job reads the one shared chain (decision 384).

A masked job runs hard-mask routes first, soft-guide routes second and never a mask-free
route. The coordinator, the operator, the registry and the replan already shared that order,
but the two production stamping sites (the automatic ADD record and the human F4 publish)
still wrote the configured first route, so the registry refused the record ("automatic
placement route binding changed") and a masked automatic ADD job could never reach an editor.
These tests drive the registry, the replan, the publish and a whole masked job from a chain
whose configured first route is not a hard-mask route. The capability table, the VLM
auditor, the on-disk receipt re-read, SAM and the editor are labelled doubles; the store, the
registry, the acceptors, the mint and the coordinator are the real implementations.
"""

from __future__ import annotations

import functools
import io
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from test_automatic_coordinator import automatic_settings, behaviour
from test_candidate_coordinator import route
from test_support_assembly import _capabilities
from test_user_mask_routes import soft

import image_correction.correction_production as production
import image_correction.correction_review_operator as operator
import tests.unit.test_automatic_add_mint as mint_tests
from image_correction.automatic_placement import (
    PLACEMENT_ROUTE_KEY,
    PlacementRoute,
    accept_replanned_placement,
)
from image_correction.automatic_review import AutomaticRefusal
from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.editor_contracts import MaskTransport
from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
from image_correction.user_mask import USER_MASK_EDITOR_UNSUPPORTED, order_routes_for_user_mask
from tests.unit.reviewed_placement_fixtures import placement_fixture
from tests.unit.test_automatic_add_mint import SERVICE, Minted
from tests.unit.test_automatic_add_record import CONFIG_SHA, automatic_job
from tests.unit.test_placement_replan import (
    FALLBACK,
    PRIMARY,
    replan_resolved,
    rest_at_route,
)
from tests.unit.test_placement_replan_production import CAPABILITIES, replan, runtime_for, scripted
from tests.unit.test_support_preview_operator import SamDouble

SRC = Path(__file__).resolve().parents[2] / "src" / "image_correction"
# Labelled test input: the stored mask of a store-level job (the digest binds its bytes).
STORED_MASK = b"labelled-test-mask"

# The configured chain is (PRIMARY, FALLBACK). PRIMARY is a soft-guide route and FALLBACK a
# hard-mask route, so a masked job runs FALLBACK first and PRIMARY second.
SOFT_FIRST = {
    PRIMARY: _capabilities(MaskTransport.VISUAL_HINT),
    FALLBACK: _capabilities(MaskTransport.NATIVE_MASK),
}
NONE_FIRST = {
    PRIMARY: _capabilities(MaskTransport.NONE),
    FALLBACK: _capabilities(MaskTransport.NATIVE_MASK),
}
ALL_FREE = {
    PRIMARY: _capabilities(MaskTransport.NONE),
    FALLBACK: _capabilities(MaskTransport.NONE),
}


def patch_capabilities(monkeypatch: pytest.MonkeyPatch, table: dict[str, Any]) -> None:
    """Labelled double of the route capability read the production code does per service."""

    for module in (production, operator):
        monkeypatch.setattr(module, "_load_route_capabilities", lambda _r, sid: table[sid])


def masked_job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    table: dict[str, Any],
    *,
    mask: bool = True,
    policy: str = "replan",
) -> Any:
    value = automatic_job(tmp_path, user_mask=STORED_MASK if mask else None)
    value.resolved = replan_resolved(value.fx, policy)
    value.registry = ReviewedExecutionRegistry(
        value.store, config_sha256=CONFIG_SHA, resolved=value.resolved
    )
    patch_capabilities(monkeypatch, table)
    return value


def stamp(value: Any) -> Any:
    """The production automatic acceptor: it chooses the route the record binds."""

    return production._accept_automatic_placement(
        value.resolved,
        runtime_for(value),
        value.registry,
        CONFIG_SHA,
        CAPABILITIES,
        value.job,
        value.outcome,
    )


def stamped_service(value: Any) -> str:
    facts = value.registry.automatic_placement_facts(
        value.job.job_id, actor_id=value.fx.proposal.parent_actor_id
    )
    assert facts is not None
    return str(facts.record.service_id)


# Stamp and registry (route 0).


def test_a_masked_automatic_add_is_stamped_with_the_route_the_job_runs_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: the configured first route is soft, so the record must name the hard route.

    Reverting the stamp to ``ordered_service_ids[0]`` makes the registry refuse the record
    ("automatic placement route binding changed"); reverting the registry to the configured
    chain makes it refuse this correctly stamped record the same way.
    """

    value = masked_job(tmp_path, monkeypatch, SOFT_FIRST)
    chain = production.job_route_chain(value.resolved, value.store, value.job.job_id)
    assert chain == (FALLBACK, PRIMARY)
    stamp(value)
    assert stamped_service(value) == FALLBACK


def test_an_unmasked_automatic_add_keeps_the_configured_first_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = masked_job(tmp_path, monkeypatch, SOFT_FIRST, mask=False)
    stamp(value)
    assert stamped_service(value) == PRIMARY


def test_a_masked_job_whose_every_route_is_mask_free_ends_with_a_named_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = masked_job(tmp_path, monkeypatch, ALL_FREE)
    with pytest.raises(AutomaticRefusal) as raised:
        stamp(value)
    assert (raised.value.gate_id, raised.value.reason_code) == ("G02", USER_MASK_EDITOR_UNSUPPORTED)
    assert CorrectionArtifactKind.AUTOMATIC_PLACEMENT not in {
        item.kind for item in value.store.artifacts_for_job(value.job.job_id)
    }


def test_a_mask_free_first_route_is_skipped_by_the_stamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = masked_job(tmp_path, monkeypatch, NONE_FIRST)
    stamp(value)
    assert stamped_service(value) == FALLBACK


# Replan (route k) and registry (cursor k).


def test_a_masked_replan_binds_the_reordered_route_and_the_registry_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1 / mutants M1 and M2: cursor 1 names PRIMARY (the soft route) for a masked job.

    A replan that read the configured chain would bind route 1 to FALLBACK and refuse the
    stored evidence naming PRIMARY; a registry that read the configured chain would look up
    FALLBACK's artifacts for cursor 1 and refuse the record.
    """

    value = masked_job(tmp_path, monkeypatch, SOFT_FIRST)
    stamp(value)
    rest_at_route(value, 1)
    route_one = PlacementRoute(index=1, service_id=PRIMARY, capability_id=CAPABILITIES[PRIMARY])
    correction = value.resolved.settings.correction
    assert correction is not None
    raw = json.loads(value.fx.stopped_evidence_bytes)
    raw[PLACEMENT_ROUTE_KEY] = route_one.payload()
    first = accept_replanned_placement(
        store=value.store,
        registry=value.registry,
        request=value.fx.proposal.parent_request,
        job=value.job,
        route=route_one,
        planning_bytes=json.dumps(raw, separators=(",", ":")).encode("utf-8"),
        planning=value.resolved.settings.placement_planning,
        guard=value.resolved.settings.placement_semantic_guard,
        limits=correction.review.automatic_add,
        config_sha256=CONFIG_SHA,
        editor_seed=correction.review.placement_editor_seed,
    )
    assert stamped_service(value) == PRIMARY
    # The production re-planner finds the same route-1 evidence and spends no VLM call.
    auditor = scripted(AssertionError("no VLM call on resume"))
    assert replan(value, auditor) == first
    assert auditor.calls == []  # type: ignore[attr-defined]


def test_a_masked_replan_refuses_the_configured_route_for_cursor_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Evidence naming the configured second route does not bind a masked job's cursor 1."""

    value = masked_job(tmp_path, monkeypatch, SOFT_FIRST)
    stamp(value)
    rest_at_route(value, 1)
    configured_second = PlacementRoute(
        index=1, service_id=FALLBACK, capability_id=CAPABILITIES[FALLBACK]
    )
    raw = json.loads(value.fx.stopped_evidence_bytes)
    raw[PLACEMENT_ROUTE_KEY] = configured_second.payload()
    correction = value.resolved.settings.correction
    assert correction is not None
    with pytest.raises(AutomaticRefusal) as raised:
        accept_replanned_placement(
            store=value.store,
            registry=value.registry,
            request=value.fx.proposal.parent_request,
            job=value.job,
            route=configured_second,
            planning_bytes=json.dumps(raw, separators=(",", ":")).encode("utf-8"),
            planning=value.resolved.settings.placement_planning,
            guard=value.resolved.settings.placement_semantic_guard,
            limits=correction.review.automatic_add,
            config_sha256=CONFIG_SHA,
            editor_seed=correction.review.placement_editor_seed,
        )
    assert raised.value is not None


# Human F4 publish.


def test_the_human_placement_publish_stamps_the_chain_head_of_a_masked_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The publish site reads the same shared head; ``publish_pending_placement`` is a spy."""

    captured: list[tuple[str, str]] = []

    def spy(
        _resolved: Any,
        _runtime: Any,
        _job: Any,
        _outcome: Any,
        *,
        service_id: str,
        capability_id: str,
    ) -> str:
        captured.append((service_id, capability_id))
        return "published"

    monkeypatch.setattr("image_correction.reviewed_placement.publish_pending_placement", spy)
    for mask, expected in ((True, FALLBACK), (False, PRIMARY)):
        value = masked_job(tmp_path / str(mask), monkeypatch, SOFT_FIRST, mask=mask)
        outcome = production._publish_pending_placement(
            value.resolved, runtime_for(value), value.job, value.outcome, CAPABILITIES
        )
        assert outcome == "published"
        assert captured[-1] == (expected, CAPABILITIES[expected])


def test_the_proposal_configuration_check_binds_the_chain_head_it_is_given(
    project_root: Path,
) -> None:
    """The check compares the proposal's route with the job's chain head, not the profile's."""

    from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID
    from image_correction.requirement_ledger import LOCAL_PLANNER_PROVIDER_ID
    from image_correction.reviewed_authorizations import runtime_config_sha256
    from image_correction.reviewed_placement import (
        _configured_sam_provenance,
        validate_proposal_configuration,
    )
    from tests.unit.test_correction_review_operator import _resolved

    fixture = placement_fixture("C02")
    data = _resolved(project_root).settings.model_dump(mode="python")
    data["placement_planning"] = fixture.proposal.placement_settings.model_dump()
    guard = fixture.proposal.semantic_guard
    data["placement_semantic_guard"] = None if guard is None else guard.model_dump()
    data["correction"]["review"]["placement_editor_seed"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)
    correction = resolved.settings.correction
    assert correction is not None
    configured = correction.candidate_policy.route_chain
    assert configured == (HARD,)
    proposal = fixture.proposal.model_copy(
        update={
            "config_sha256": runtime_config_sha256(resolved),
            "service_id": SOFT,
            "expected_sam_provenance": _configured_sam_provenance(resolved.settings.segmentation),
            "max_image_bytes": correction.service.max_image_bytes,
            "max_metadata_bytes": correction.service.max_metadata_bytes,
            "max_image_pixels": correction.service.max_image_pixels,
            "planner_provider_id": LOCAL_PLANNER_PROVIDER_ID,
            "planner_model_id": APPROVED_QWEN_MODEL_ID,
            "editor_seed": None,
        }
    )
    # The proposal names SOFT, a route the profile does not order first: it is valid exactly
    # when SOFT heads the job's chain.
    validate_proposal_configuration(proposal, resolved, route_chain=(SOFT, HARD))
    for wrong in ((HARD, SOFT), (), configured):
        with pytest.raises(ValueError, match="placement configuration or implementation changed"):
            validate_proposal_configuration(proposal, resolved, route_chain=wrong)


# The shared head, as a property of the transports of a chain.


@functools.cache
def chain_resolved() -> Any:
    """Settings whose configured chain is (PRIMARY, FALLBACK)."""

    return replan_resolved(placement_fixture("A3"))


TRANSPORTS = st.sampled_from(
    [MaskTransport.NATIVE_MASK, MaskTransport.VISUAL_HINT, MaskTransport.NONE]
)


@given(first=TRANSPORTS, second=TRANSPORTS, masked=st.booleans())
def test_the_stamped_head_is_the_first_route_of_the_shared_order(
    first: MaskTransport, second: MaskTransport, masked: bool
) -> None:
    table = {PRIMARY: _capabilities(first), FALLBACK: _capabilities(second)}
    kinds = [CorrectionArtifactKind.USER_MASK] if masked else []
    store = SimpleNamespace(
        artifacts_for_job=lambda _job_id: [SimpleNamespace(kind=kind) for kind in kinds]
    )
    head = production.job_route_head(
        chain_resolved(),
        store,
        "job",
        {PRIMARY: "primary-capability", FALLBACK: "fallback-capability"},
        load_capabilities=lambda _r, sid: table[sid],
    )
    configured = (PRIMARY, FALLBACK)
    if masked:
        ordered = order_routes_for_user_mask(
            configured,
            mask_free=lambda sid: table[sid].mask_transport is MaskTransport.NONE,
            soft_mask=lambda sid: table[sid].mask_transport is MaskTransport.VISUAL_HINT,
        )
    else:
        ordered = configured
    if not ordered:
        assert head is None
    else:
        capability = {PRIMARY: "primary-capability", FALLBACK: "fallback-capability"}[ordered[0]]
        assert head == (ordered[0], capability)


# Sweep: which modules may read the configured chain.

# Every module that reads the configured chain, with the reason it is not route-order
# relevant. A new reader must either use ``job_route_chain`` / ``job_route_head`` or be
# classified here.
CONFIGURED_READERS = {
    # The coordinator builds its base route list; ``_eligible_routes`` reorders it per job.
    "candidate_coordinator.py",
    # Validation and the primary-route profile mode (``editor_placed_mode``): profile-level.
    "config.py",
    # Start-up wiring, the pre-review budget walk (any fitting route) and ``job_route_chain``.
    "correction_production.py",
    # Fork children carry no mask (a masked parent is refused by name), so the configured
    # chain is theirs; every masked-job site passes ``chain=_job_route_chain(...)``.
    "correction_review_operator.py",
    # AUD-036: preflight for the generation handoff, which carries no uploaded mask.
    "generation_pipeline_runtime.py",
    # Profile admission binds the configured chain to its single manifest-registered route.
    "named_edit_verification.py",
    # The picture count a knowledge freeze is chosen for. A mask can put another route first;
    # ``allocate_references`` then covers the items again within that route's own limit.
    "requirement_runtime.py",
    # The offline evaluation harness: no job, no stored mask.
    "wp8_evaluation.py",
}


def test_only_classified_modules_read_the_configured_route_chain() -> None:
    pattern = re.compile(r"candidate_policy\.(?:route_chain|ordered_service_ids)")
    readers = {
        path.name for path in SRC.glob("*.py") if pattern.search(path.read_text(encoding="utf-8"))
    }
    assert readers == CONFIGURED_READERS


# One masked automatic ADD job, end to end.

HARD = SERVICE
SOFT = "flux2-klein-images-edit"
E2E_TABLE = {
    SOFT: _capabilities(MaskTransport.VISUAL_HINT).model_copy(
        update={"capability_id": "soft-capability"}
    ),
    HARD: _capabilities(MaskTransport.NATIVE_MASK).model_copy(
        update={"capability_id": "hard-capability"}
    ),
}
_BASE_RESOLVED = mint_tests.automatic_resolved


def soft_first_resolved(project_root: Path, fx: Any) -> Any:
    payload = _BASE_RESOLVED(project_root, fx).settings.model_dump(mode="python")
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = [SOFT, HARD]
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


def whole_image_mask() -> bytes:
    size = placement_fixture("A3").proposal.parent_request.source_size
    output = io.BytesIO()
    Image.new("L", (size.width, size.height), 255).save(output, format="PNG")
    return output.getvalue()


class MaskedAdd(Minted):
    """A masked automatic ADD job under a chain whose configured first route is soft."""

    def __init__(self, *args: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(mint_tests, "automatic_resolved", soft_first_resolved)
        super().__init__(*args, monkeypatch, user_mask=whole_image_mask())
        patch_capabilities(monkeypatch, E2E_TABLE)
        ids = {sid: caps.capability_id for sid, caps in E2E_TABLE.items()}
        self.composition = replace(self.composition, route_capability_ids=ids)
        request = self.fx.proposal.parent_request
        runtime = SimpleNamespace(
            store=self.store,
            load_request_assets=lambda *_a, **_k: SimpleNamespace(request=request),
        )
        # The production acceptor, not the fixture's fixed-service lambda.
        self.runtime._automatic_placement_acceptor = lambda settled, stopped: (
            production._accept_automatic_placement(
                self.resolved, runtime, self.registry, self.config, ids, settled, stopped
            )
        )


@pytest.mark.asyncio
async def test_a_masked_automatic_add_with_a_soft_first_chain_reaches_the_hard_route_editor(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The configured first route is soft; the hard-mask route second gets the only call.

    Planning outcome -> production acceptor (stamp) -> registry -> real mint -> coordinator
    -> editor spy. The soft route's spy fails the test if it is ever called.
    """

    value = MaskedAdd(tmp_path, project_tmp, project_root, monkeypatch=monkeypatch)
    try:
        value.stub_receipt_reread()
        settled = value.settle()
        assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW, settled.reason_code
        facts = value.registry.automatic_placement_facts(
            value.job_id, actor_id=value.fx.proposal.parent_actor_id
        )
        assert facts is not None and facts.record.service_id == HARD
        result = value.mint(SamDouble(count=1))
        assert result.service_ids == (HARD,)

        calls: list[str] = []

        def soft_spy(context: Any) -> Any:
            raise AssertionError("the soft-guide route must not run before the hard route")

        soft_route = replace(soft(SOFT, soft_spy), capability_id="soft-capability")
        hard_route = replace(
            route(HARD, behaviour("passed", calls), lambda: None), capability_id="hard-capability"
        )
        coordinator = CandidateCoordinator(
            store=value.store,
            routes=(soft_route, hard_route),
            settings=automatic_settings(SOFT, HARD),
        )
        job = value.store.get_job(value.job_id)
        assert job is not None
        queued = value.store.transition(
            value.job_id, CorrectionJobState.CANDIDATE_QUEUED, expected_etag=job.etag
        )
        final = await coordinator.run_until_pause(value.job_id, expected_etag=queued.etag)
        assert calls == [HARD]
        assert final.state.is_terminal, final.state
        record = value.store.authorization_for_job_route(value.job_id, HARD)
        assert record is not None and record.capability_id == "hard-capability"
        assert value.store.authorization_for_job_route(value.job_id, SOFT) is None
        assert datetime.now(UTC) < final.deadline_at
    finally:
        await value.runtime.close()
