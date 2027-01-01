"""Gemini as the merged-VLM edit planner (decisions 526, 412, 456): the ``edit_planner`` stage.

Pre-mortem rows: no local call before or after the Gemini call (the Haiku-arm discipline), the
merged call is reserved in the shared window before dispatch and a repair is its own reservation
(P1-4), the job must be an edit job on the pinned list, the route label is the additive value
``gemini`` while stored ``local`` / ``claude`` records keep their bytes (Q3), and a reply that does
not prove the profile's model is never trusted. At the service seam, over a real ledger file, a
fake SDK client and the labelled local ``TransportDouble`` (which must stay untouched). Nothing
here is live evidence and no socket is opened (``no_network``).

Fail-closed invariant under test: on the Gemini primary route no local call exists; a refused
admission, a spent window, an unregistered job, a missing cloud permission or an unproven model
ends the job as a failed Gemini job with its closed ``gemini_*`` code, never as a pass and never
as a local or Claude answer.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from image_correction.gemini_flash_lite_planner import _project_provider_json_schema
from image_correction.gemini_merged_primary import (
    EDIT_PLANNER_CALL_PREFIX,
    EDIT_PLANNER_STAGE,
    GEMINI_ARM_WINDOW_EXHAUSTED,
    GEMINI_SETUP_REFUSED,
    GeminiMergedPrimary,
    gemini_merged_descriptor,
)
from image_correction.merged_concept_evidence import CLOUD_MERGED_ROUTES, EscalationTrigger
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_service import MergedEscalationError, MergedStepOutcome
from image_correction.requirement_planner import PlannerImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.gemini_edit_rig import (
    EditRig,
    Responder,
    edit_digest,
    make_edit_rig,
    request_text,
)
from tests.unit.gemini_vlm_fixtures import MODEL
from tests.unit.merged_vlm_escalation_doubles import reply_for_payload
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    GEN_PROMPT,
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
    step_for,
)
from tests.unit.test_concept_cards import names_payload, settings
from tests.unit.test_gemini_edit_verifier import spend_planner_call
from tests.unit.test_gemini_vlm_provider import SpyLoader, response
from tests.unit.test_merged_vlm_contract import request

pytestmark = pytest.mark.usefixtures("no_network")

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD = {"cat_c": "wanted", "hat_c": "excluded"}
JOB = "edit-job-1"
# The local attempt keys are null exactly under a primary cloud route (nothing local runs).
ARM = {"local_attempts": None, "local_timeout_seconds": None, "escalation_timeout_seconds": 5.0}
ORIGINAL_SHA = natural(GEN_PROMPT).sha256


def png_image() -> PlannerImage:
    buffer = io.BytesIO()
    Image.new("RGB", (256, 256), (10, 120, 200)).save(buffer, format="PNG")
    data = buffer.getvalue()
    return PlannerImage(
        image_id="source-image",
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=256,
        height=256,
        data=data,
    )


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def untouched() -> TransportDouble:
    """A local VLM that would answer perfectly: any use of it is a fallback or a local call."""

    return TransportDouble(default=oracle(GOLD))


def gold_reply(kwargs: dict[str, Any]) -> Any:
    try:
        payload = json.loads(request_text(kwargs))
    except ValueError:
        # A window-filling call that is not a merged request (see ``spend_planner_call``).
        return response('{"a": "x"}')
    request = payload.get("request", payload)
    return response(reply_for_payload(request, GOLD))


def planner_rig(root: Path, behaviour: Any = None, **changes: Any) -> EditRig:
    return make_edit_rig(
        root,
        behaviour if behaviour is not None else Responder(gold_reply),
        digests=(ORIGINAL_SHA,),
        **changes,
    )


def route_of(rig: EditRig, *, repair_attempts: int = 0) -> GeminiMergedPrimary:
    return GeminiMergedPrimary(
        rig.provider(EDIT_PLANNER_STAGE, EDIT_PLANNER_CALL_PREFIX), repair_attempts=repair_attempts
    )


async def execute(
    local: TransportDouble,
    route: GeminiMergedPrimary,
    *,
    mode: Any = "edit",
    allow_cloud: bool = True,
    **updates: Any,
) -> MergedStepOutcome:
    service = service_for(
        local, planning=fast_planning(), escalation=route, **{**FAST, **ARM, **updates}
    )
    return await service.run(
        step_for(
            GEN_PROMPT,
            mode=mode,
            concepts=(CAT, HAT),
            allow_cloud=allow_cloud,
            escalation_job_id=JOB,
            source_image=png_image() if mode == "edit" else None,
        )
    )


def assert_nothing_happened(rig: EditRig, local: TransportDouble) -> None:
    assert SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []
    assert local.attempts == [] and local.open_calls == 0


# --- the route ---


def test_gemini_answers_the_edit_call_alone_and_the_reply_is_labelled(project_tmp: Path) -> None:
    rig, local = planner_rig(project_tmp), untouched()

    outcome = run(execute(local, route_of(rig)))

    assert outcome.failure is None and outcome.ledger_trusted
    call = outcome.call
    assert (call.route, call.model) == ("gemini", MODEL)
    label = call.escalation
    assert label is not None and label.trigger == "primary_vlm_route"
    # The stored field names are shared by every cloud route (decision 526, Q3).
    assert (label.claude_calls, label.repaired, label.claude_failure) == (1, False, None)
    assert label.local_failure is None
    assert local.attempts == [] and local.open_calls == 0
    assert rig.stages() == ["edit_planner"] and len(rig.calls) == 1
    assert [state for _, state, _ in rig.rows()] == ["succeeded"]
    assert not outcome.planning.fallback_used


def test_the_plan_is_authored_by_the_gemini_identity_never_the_local_one(
    project_tmp: Path,
) -> None:
    rig, local = planner_rig(project_tmp), untouched()
    route = route_of(rig)

    outcome = run(execute(local, route))

    assert outcome.failure is None
    service = service_for(local, planning=fast_planning(), escalation=route, **{**FAST, **ARM})
    descriptor = service.authoring_descriptor(outcome.call)
    assert descriptor == gemini_merged_descriptor(MODEL)
    assert (descriptor.provider_id, descriptor.model_id) == ("gemini", MODEL)


def test_the_route_label_vocabulary_names_each_cloud_lane_and_keeps_the_stored_values() -> None:
    assert frozenset({"claude", "gemini", "openai"}) == CLOUD_MERGED_ROUTES
    assert "local" not in CLOUD_MERGED_ROUTES


# --- refusals: nothing is sent, nothing local runs ---


def test_a_generation_job_is_not_an_edit_job_and_sends_nothing(project_tmp: Path) -> None:
    rig, local = planner_rig(project_tmp), untouched()

    outcome = run(execute(local, route_of(rig), mode="generate"))

    assert outcome.failure is not None and not outcome.ledger_trusted
    assert outcome.failure == "gemini_job_not_registered"
    assert_nothing_happened(rig, local)


def test_an_unregistered_edit_job_is_refused_before_any_key_client_or_row(
    project_tmp: Path,
) -> None:
    rig = make_edit_rig(project_tmp, Responder(gold_reply), digests=("f" * 64,))
    local = untouched()

    outcome = run(execute(local, route_of(rig)))

    assert outcome.failure == "gemini_job_not_registered"
    assert_nothing_happened(rig, local)


def test_a_job_that_does_not_allow_the_cloud_sends_nothing(project_tmp: Path) -> None:
    rig, local = planner_rig(project_tmp), untouched()

    outcome = run(execute(local, route_of(rig), allow_cloud=False))

    assert outcome.failure == GEMINI_SETUP_REFUSED
    assert_nothing_happened(rig, local)


def test_a_spent_window_ends_the_job_with_its_closed_code_and_sends_nothing(
    project_tmp: Path,
) -> None:
    local = untouched()
    spent = make_edit_rig(
        project_tmp,
        Responder(gold_reply),
        digests=(ORIGINAL_SHA, edit_digest(0)),
        **{"window.max_window_calls": 2},
    )
    run(spend_planner_call(spent, 0))
    run(spend_planner_call(spent, 0, "second"))
    second = run(execute(local, route_of(spent)))

    assert second.failure == GEMINI_ARM_WINDOW_EXHAUSTED
    assert len(spent.calls) == 2 and len(spent.rows()) == 2
    assert local.attempts == []


def test_a_reply_that_does_not_prove_the_model_is_never_trusted(project_tmp: Path) -> None:
    def other_model(kwargs: dict[str, Any]) -> Any:
        payload = json.loads(request_text(kwargs))
        request = payload.get("request", payload)
        return response(reply_for_payload(request, GOLD), model_version="gemini-other")

    rig, local = planner_rig(project_tmp, Responder(other_model)), untouched()

    outcome = run(execute(local, route_of(rig)))

    assert outcome.failure is not None and not outcome.ledger_trusted
    assert local.attempts == []
    assert len(rig.calls) == 1


def test_a_failed_gemini_call_never_falls_back_to_the_local_vlm(project_tmp: Path) -> None:
    rig, local = planner_rig(project_tmp, RuntimeError("boom")), untouched()

    outcome = run(execute(local, route_of(rig)))

    assert outcome.failure is not None and not outcome.ledger_trusted
    assert local.attempts == [] and local.open_calls == 0
    assert len(rig.calls) == 1


# --- the repair is its own reservation ---


def first_bad_then_good() -> Responder:
    seen: list[int] = []

    def reply(kwargs: dict[str, Any]) -> Any:
        seen.append(1)
        if len(seen) == 1:
            return response('{"contract_version": "wrong"}')
        return gold_reply(kwargs)

    return Responder(reply)


def test_a_repair_reserves_its_own_call_in_the_window(project_tmp: Path) -> None:
    rig, local = planner_rig(project_tmp, first_bad_then_good()), untouched()

    outcome = run(execute(local, route_of(rig, repair_attempts=1)))

    assert outcome.failure is None
    label = outcome.call.escalation
    assert label is not None and (label.claude_calls, label.repaired) == (2, True)
    assert rig.stages() == ["edit_planner", "edit_planner"] and len(rig.calls) == 2
    assert local.attempts == []


def test_without_repair_attempts_the_repair_is_refused_before_the_ledger(
    project_tmp: Path,
) -> None:
    rig, local = planner_rig(project_tmp, first_bad_then_good()), untouched()

    outcome = run(execute(local, route_of(rig, repair_attempts=0)))

    assert outcome.failure is not None and not outcome.ledger_trusted
    assert len(rig.calls) == 1 and len(rig.rows()) == 1
    assert local.attempts == []


def test_the_route_itself_refuses_a_repair_it_has_no_attempts_for(project_tmp: Path) -> None:
    rig = planner_rig(project_tmp)
    route = route_of(rig, repair_attempts=0)

    with pytest.raises(MergedEscalationError) as refused:
        asyncio.run(
            route.complete(
                system_text="s",
                user_text="{}",
                response_schema={"type": "object"},
                image=None,
                prompt_revision="r",
                job_id="job-1",
                owner_run_id="run-1",
                trigger=next(iter(EscalationTrigger)),
                repair=True,
                deadline=30.0,
            )
        )

    assert refused.value.code == GEMINI_SETUP_REFUSED and refused.value.sent is False
    assert rig.calls == [] and rig.rows() == []


def test_a_repair_that_finds_the_window_spent_sends_nothing_more(project_tmp: Path) -> None:
    rig = planner_rig(project_tmp, first_bad_then_good(), **{"window.max_window_calls": 1})
    local = untouched()

    outcome = run(execute(local, route_of(rig, repair_attempts=1)))

    assert outcome.failure is not None and not outcome.ledger_trusted
    assert len(rig.calls) == 1 and len(rig.rows()) == 1


# --- construction ---


def test_the_route_needs_a_gemini_provider_and_a_binary_repair_count(project_tmp: Path) -> None:
    rig = planner_rig(project_tmp)
    provider = rig.provider(EDIT_PLANNER_STAGE, EDIT_PLANNER_CALL_PREFIX)
    with pytest.raises(ValueError, match="Gemini provider"):
        GeminiMergedPrimary(object(), repair_attempts=0)  # type: ignore[arg-type]
    for bad in (-1, 2, True, 1.0, None):
        with pytest.raises(ValueError, match="0 or 1"):
            GeminiMergedPrimary(provider, repair_attempts=bad)  # type: ignore[arg-type]
    assert GeminiMergedPrimary(provider, repair_attempts=1).repair_attempts == 1


def test_a_stage_the_provider_was_not_built_for_is_refused(project_tmp: Path) -> None:
    rig = make_edit_rig(project_tmp, stages=["edit_verifier"], stage_limits={"edit_verifier": 20})
    with pytest.raises(Exception, match="stage"):
        rig.provider(EDIT_PLANNER_STAGE, EDIT_PLANNER_CALL_PREFIX)


# --- the real contract schemas fit the provider's subset ---


def test_the_merged_reply_schemas_project_without_their_local_only_bounds() -> None:
    from image_correction.merged_vlm_contract import project_merged_reply_schema

    for plan_required in (True, False):
        schema = project_merged_reply_schema(request(plan_required=plan_required))
        projected = _project_provider_json_schema(dict(schema), dict(schema.get("$defs", {})))
        wire = json.dumps(projected)
        assert "minItems" not in wire and "minLength" not in wire and "pattern" not in wire
        assert ("maxItems" in json.dumps(schema)) == ("maxItems" in wire)


def test_the_edit_verifier_schema_projects_and_keeps_its_array_ceiling() -> None:
    from image_correction.audit_plan import RequirementKind
    from image_correction.observation_verify import verification_schema

    rows = (
        ("a red hat", True, RequirementKind.ATTRIBUTE),
        ("two dogs", True, RequirementKind.COUNT),
        ("no scarf", True, RequirementKind.NEGATIVE),
    )
    schema = verification_schema(rows, ("keep the face",), require_global_structure=True)
    projected = _project_provider_json_schema(dict(schema), dict(schema.get("$defs", {})))
    assert isinstance(projected, dict) and projected["type"] == "object"
    assert "minItems" not in json.dumps(projected)


# --- F3: ``minItems`` is local-only for every user of the shared projection ---


def test_no_route_a_selection_schema_uses_min_items_so_the_projection_changes_nothing() -> None:
    from image_correction.concept_selection_prompts import (
        _relations_schema,
        _selection_schema,
        wire_ids,
    )

    ids = wire_ids(4)
    for schema in (_selection_schema(ids, 80), _relations_schema(ids)):
        assert "minItems" not in json.dumps(schema)
        projected = _project_provider_json_schema(dict(schema), {})
        # What the projection keeps is what the route sent before this change.
        assert json.dumps(projected, sort_keys=True) == json.dumps(
            _without_local_only(schema), sort_keys=True
        )


def _without_local_only(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            key: _without_local_only(value)
            for key, value in node.items()
            if key not in {"default", "minLength", "maxLength", "pattern", "minItems"}
        }
    if isinstance(node, list):
        return [_without_local_only(value) for value in node]
    return node


def test_the_concept_card_schema_is_no_input_of_the_gemini_provider() -> None:
    import re

    source_root = Path(__file__).resolve().parents[2] / "src" / "image_correction"
    users = sorted(
        path.name
        for path in source_root.glob("*.py")
        if re.search(r"\bcard_response_schema\b", path.read_text(encoding="utf-8"))
    )
    # Defined and documented in concept_cards.py only: no VLM route builds a request from it.
    assert users == ["concept_cards.py"]


@pytest.mark.parametrize(
    ("captions", "image_count"),
    [([], 1), (["only one"], 2), (["a", "b"], 1), (["a", "b", "c"], 2)],
)
def test_the_card_parser_re_enforces_the_caption_count_minitems_stated(
    captions: list[str], image_count: int
) -> None:
    from image_correction.concept_cards import ConceptCardError, parse_card_response

    card = settings()
    payload = {"names": names_payload(card), "captions": captions}
    with pytest.raises(ConceptCardError):
        parse_card_response(payload, settings=card, image_count=image_count)


def test_trigger_label_is_the_stored_primary_route_value() -> None:
    from image_correction.vlm_provider_ids import PRIMARY_VLM_ROUTE_TRIGGER

    assert PRIMARY_VLM_ROUTE_TRIGGER == "primary_vlm_route"
    trigger: EscalationTrigger = PRIMARY_VLM_ROUTE_TRIGGER
    assert trigger == "primary_vlm_route"
