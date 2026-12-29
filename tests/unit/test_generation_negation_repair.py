"""Offline re-ask contracts using scripted replies and the real acceptance gate."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider
from image_correction.config import GenerationAcceptanceSettings
from image_correction.contracts import PlannerWireRevision
from image_correction.generation_acceptance import accept_generation_candidates
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.merged_vlm_repair import repair_text_baseline
from image_correction.planner_schema_diagnostics import planner_field_problems_of_text
from image_correction.requirement_ledger import (
    NEGATIVE_TARGET_ERRORS,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    planner_segments,
    raw_selector_baseline,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    RequirementPlannerService,
    _decode_reply_for_repair_baseline,
    _reply_entity_kinds,
    _reply_flagged_events,
    _reply_flagged_negatives,
    _reply_negative_scopes,
    _reply_obligations,
    _reply_text_carriers,
)
from tests.config_factories import generation_acceptance_payload, make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, settings
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    LISTED_GATE,
    NEGATIVE_VIOLATED,
    ScriptedTransport,
    generation_candidate,
    real_verifier,
)
from tests.unit.merged_vlm_escalation_doubles import RouteCall, RouteDouble
from tests.unit.merged_vlm_service_doubles import (
    TransportDouble,
    fast_planning,
    natural,
    oracle,
    service_for,
    step_for,
)
from tests.unit.test_generation_predicates import RESPECTED, _request
from tests.unit.test_planner_fresh_attempts import LabelledClaudeDouble
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

PROMPT = "A canvas. Avoid: the lid not closed"
CLAUSE = "the lid not closed"
BOUND_FIRST_ROUTES = ("standalone", "merged", "merged-local")
UNREADABLE_FIRST_ROUTES = ("fresh-v15", "fresh-v16", "safety-fresh", "standalone-reevaluation")


def _inventory(*quotes: str, complete: bool = True) -> dict[str, Any]:
    return {"complete": complete, "count": len(quotes), "quotes": list(quotes)}


def _flat_inventory(inventory: dict[str, Any]) -> dict[str, Any]:
    return {f"negation_{field}": value for field, value in inventory.items()}


def _plan(cues: dict[str, Any], *, covered: bool) -> dict[str, Any]:
    entity = {
        "kind": "entity",
        "atomic": True,
        "polarity": "affirmative",
        "plain_noun_phrase": True,
        **_flat_inventory(_inventory()),
    }
    rows = [] if not covered else [{**entity, "segment": 0, "excerpt": "A canvas"}]
    lid = len(rows)
    rows.extend(
        [
            {**entity, "segment": 1, "excerpt": "the lid"},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": CLAUSE,
                "atomic": True,
                "depends_on": [lid],
                "negative_target": "predicate",
                "polarity": "negative",
                **_flat_inventory(cues),
            },
        ]
    )
    return {
        "source_selectors": [],
        "coverage_complete": True,
        "requirements": rows,
        "non_visual": [{"segment": 1, "excerpt": "Avoid"}],
    }


def _standalone_reply(plan: dict[str, Any] | str) -> str:
    if isinstance(plan, str):
        return plan
    return json.dumps({"contract_version": "5", "stage": "requirement_planning", **plan})


def _contextual_reply(plan: dict[str, Any] | str, *, version: str = "6") -> str:
    if isinstance(plan, str):
        return plan
    segments = planner_segments(natural(PROMPT))
    body = dict(plan)
    for group in ("requirements", "non_visual"):
        rows = []
        for item in plan[group]:
            row = dict(item)
            segment = segments[row["segment"]].text
            start = segment.index(row["excerpt"])
            row["left_context"] = segment[:start]
            row["right_context"] = segment[start + len(row["excerpt"]) :]
            if row.get("kind"):
                row["role"] = "negative" if row["kind"] == "negative" else "final"
                row["change_kind"] = "attribute"
            rows.append(row)
        body[group] = rows
    return json.dumps({"contract_version": version, "stage": "requirement_planning", **body})


def _merged_text(plan: dict[str, Any] | str, request: dict[str, Any]) -> str:
    if isinstance(plan, str):
        return plan
    return json.dumps(
        {
            "contract_version": request["contract_version"],
            "plan": plan,
            "concepts": [],
            "prompt": request["prompt"],
            "image_references": [],
            "intent": {"complete": True, "identities": [], "variants": []},
        }
    )


def _merged_reply(plan: dict[str, Any] | str) -> str | Callable[[RouteCall], str]:
    if isinstance(plan, str):
        return plan

    def reply(call: RouteCall) -> str:
        return _merged_text(plan, call.request)

    return reply


async def _reask(
    route_name: str, first: dict[str, Any] | str, second: dict[str, Any]
) -> RequirementLedger:
    if route_name.startswith("merged"):
        planning = fast_planning(
            language_fields=True,
            language_fields_max_quote_characters=64,
            predicate_generation=True,
        )
        if route_name == "merged-local":
            transport = TransportDouble(
                [
                    lambda rendered: _merged_text(first, json.loads(rendered.user_text)),
                    lambda rendered: _merged_text(second, json.loads(rendered.user_text)),
                ]
            )
            result = await service_for(transport, planning=planning, local_attempts=2).run(
                step_for(original=natural(PROMPT))
            )
            assert transport.attempts == [
                PlannerAttemptKind.NORMAL,
                PlannerAttemptKind.REEVALUATION,
            ]
            return result.ledger
        hosted = RouteDouble(steps=[_merged_reply(first), _merged_reply(second)])
        service = service_for(TransportDouble(oracle()), planning=planning, escalation=hosted)
        result = await service.run(
            step_for(original=natural(PROMPT), allow_cloud=True, escalation_job_id="job-1")
        )
        assert [(call.prompt_revision, call.repair) for call in hosted.calls] == [
            ("merged_vlm_v31", False),
            ("merged_vlm_repair_v04", True),
        ]
        assert hosted.calls[0].response_schema == hosted.calls[1].response_schema
        return result.ledger
    fresh = route_name in {"fresh-v15", "fresh-v16"}
    safety_reask = route_name == "safety-fresh"
    contextual = route_name == "fresh-v16"
    render = _contextual_reply if contextual else _standalone_reply
    if fresh and isinstance(first, dict):
        # A partial plan with requirements already stands. Exercise a fresh call after refusal.
        first = {
            **first,
            "requirements": [
                {**first["requirements"][0], "surprise": 1},
                *first["requirements"][1:],
            ],
        }
    first_reply: str | PlannerProviderError = render(first)
    reask_kind = PlannerAttemptKind.REPAIR
    if fresh or safety_reask:
        reask_kind = PlannerAttemptKind.FRESH
        if safety_reask:
            first_reply = PlannerProviderError(PlannerAttemptOutcome.SAFETY_BLOCKED)
        provider = LabelledClaudeDouble([first_reply, render(second)])
    else:
        if route_name == "standalone-reevaluation":
            reask_kind = PlannerAttemptKind.REEVALUATION
            first_reply = PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE)
        provider = ScriptedProvider(PlannerProviderKind.LOCAL, [first_reply, render(second)])
    planner = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        wire_revision="v16" if contextual else "v15",
        max_attempts=3 if contextual else 2,
        primary_repair_attempts=int(contextual),
        primary_fresh_attempts=int(fresh),
        primary_safety_reask_attempts=int(safety_reask),
        local_attempts=1 if fresh or safety_reask else 2,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        predicate_generation=True,
    )
    result = await planner.plan(
        invocation(raw=PROMPT, allow_cloud=fresh or safety_reask).model_copy(
            update={"source_image": None, "enhanced_prompt": None}
        )
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, reask_kind]
    return result.ledger


def _refused_plan() -> dict[str, Any]:
    plan = _plan(_inventory("not"), covered=True)
    plan["requirements"][0]["surprise"] = 1
    return plan


@pytest.mark.asyncio
@pytest.mark.parametrize("route_name", [*BOUND_FIRST_ROUTES, "fresh-v15", "fresh-v16"])
@pytest.mark.parametrize(
    ("first", "repaired_cues"),
    [
        pytest.param(_plan(_inventory("Avoid", "not"), covered=False), ("not",), id="shrinks"),
        pytest.param(
            _plan(_inventory("not", complete=False), covered=False),
            ("not",),
            id="claims-completeness",
        ),
        pytest.param(_refused_plan(), ("not",), id="schema-refused"),
        pytest.param("unreadable reply", ("not",), id="undecodable"),
        pytest.param(
            _plan(_inventory("Avoid", "not"), covered=False),
            ("Avoid", "not"),
            id="keeps-two",
        ),
    ],
)
async def test_repair_keeps_open_lid_forbidden(
    route_name: str, first: dict[str, Any] | str, repaired_cues: tuple[str, ...]
) -> None:
    ledger = await _reask(route_name, first, _plan(_inventory(*repaired_cues), covered=True))
    if isinstance(first, str) and not is_trusted_generation_ledger(ledger):
        assert route_name in {"standalone", "merged"}
        assert ledger.planner_attempts[-1].attempt is PlannerAttemptKind.REPAIR
        return
    assert is_trusted_generation_ledger(ledger)
    request = _request(PROMPT, ledger=ledger)
    key = next(
        f"r{i}"
        for i, row in enumerate(request.requirements)
        if row.kind is RequirementKind.NEGATIVE
    )
    # The scripted reader sees an open lid. A neutral reading of the inner clause would pass it.
    answer = RESPECTED if request.predicate_ids else NEGATIVE_VIOLATED
    settings = GenerationAcceptanceSettings.model_validate(
        generation_acceptance_payload(predicate_negatives="predicate")
    )
    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=ledger,
        original_prompt=PROMPT,
        candidates=[generation_candidate(0)],
        references=(),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(ScriptedTransport({key: answer})),
        judge=None,
        dino_client=None,
        planner_provider_id="local",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=settings.max_identity_references_per_call,
        max_identity_extra_calls=settings.max_identity_extra_calls,
        count_gate=LISTED_GATE,
    )
    assert result.best is not None
    assert not result.best.passed
    assert request.predicate_ids == ()


@pytest.mark.asyncio
@example(route_name="merged-local", first_cues=["not"], complete=True, repaired_cue="not")
@example(route_name="fresh-v16", first_cues=["not"], complete=True, repaired_cue="not")
@given(
    route_name=st.sampled_from([*BOUND_FIRST_ROUTES, *UNREADABLE_FIRST_ROUTES]),
    first_cues=st.lists(st.sampled_from(["Avoid", "not", "closed"]), min_size=1, max_size=3),
    complete=st.booleans(),
    repaired_cue=st.sampled_from(["not", "closed"]),
)
async def test_reask_neutral_grammar_requires_an_equal_complete_singleton(
    route_name: str, first_cues: list[str], complete: bool, repaired_cue: str
) -> None:
    ledger = await _reask(
        route_name,
        _plan(_inventory(*first_cues, complete=complete), covered=False),
        _plan(_inventory(repaired_cue), covered=True),
    )
    assert is_trusted_generation_ledger(ledger)
    assert bool(_request(PROMPT, ledger=ledger).predicate_ids) == (
        route_name in BOUND_FIRST_ROUTES and complete and first_cues == [repaired_cue]
    )


class _RecordingProvider(ScriptedProvider):
    def __init__(self, outputs: list[str]) -> None:
        super().__init__(PlannerProviderKind.LOCAL, outputs)
        self.prompt_digests: list[str] = []

    async def complete(self, **kwargs: Any) -> Any:
        prompt = kwargs["prompt"]
        material = f"{prompt.system_text}\x00{prompt.user_text}".encode()
        self.prompt_digests.append(hashlib.sha256(material).hexdigest()[:16])
        return await super().complete(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "digest"),
    [
        ("fields-off", "f83a8f6997479f84"),
        ("legacy", "78b094c7e42b6488"),
        ("edit", "ba83ee3a2328c656"),
        ("edit-fields", "21c388939863f372"),
        ("extra-inventory", None),
    ],
)
async def test_legacy_repair_keeps_failure_label_and_prompt_digest(
    mode: str, digest: str | None
) -> None:
    body = {
        "contract_version": "5",
        "source_selectors": [],
        "coverage_complete": True,
        "stage": "requirement_planning",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "fox", "atomic": True},
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "A red fox with exactly two tails and no hat",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
            },
        ],
        "non_visual": [],
    }
    fields = mode in {"legacy", "edit-fields"}
    if fields:
        body["requirements"][0].update(polarity="affirmative", plain_noun_phrase=True)
        body["requirements"][1].update(polarity="affirmative")
    repaired = json.dumps(body)
    if mode == "extra-inventory":
        body["requirements"][0]["negation_evidence"] = _inventory()
    else:
        del body["contract_version"]
    provider = _RecordingProvider([json.dumps(body), repaired])
    planner = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        language_fields_mode="required" if fields else "off",
        language_fields_max_quote_characters=64 if fields else None,
        predicate_generation=mode in {"edit", "edit-fields", "fields-off"},
    )
    # The historical text-only edit must not request the sourced anchor-role wire.
    request = invocation().model_copy(
        update={"edit_instruction": mode.startswith("edit"), "source_image": None}
    )
    result = await planner.plan(request)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    first = result.ledger.planner_attempts[0]
    if mode == "extra-inventory":
        assert first.schema_error_locations == ("requirements.item.unknown",)
        assert first.schema_error_codes == ("field_extra",)
        return
    assert first.schema_error_locations == ("root",)
    assert first.schema_error_codes == ("binding_version",)
    assert provider.prompt_digests[1] == digest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("repair_version", "cues", "trusted"),
    [("5", ("not",), False), ("6", ("not",), False), ("6", ("Avoid", "not"), True)],
    ids=["downgrade", "changed-inventory", "unchanged-inventory"],
)
async def test_v16_repair_cannot_replace_a_nonempty_inventory(
    repair_version: str, cues: tuple[str, ...], trusted: bool
) -> None:
    request = invocation(raw=PROMPT).model_copy(
        update={"source_image": None, "enhanced_prompt": None}
    )
    first = json.loads(_contextual_reply(_plan(_inventory("Avoid", "not"), covered=True)))
    del first["requirements"][2]["negative_target"]
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [
            json.dumps(first),
            _contextual_reply(_plan(_inventory(*cues), covered=True), version=repair_version),
        ],
    )
    planner: RequirementPlannerService = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=2,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        predicate_generation=True,
        wire_revision="v16",
    )
    result = await planner.plan(request)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert is_trusted_generation_ledger(result.ledger) is trusted
    if trusted:
        assert not _request(PROMPT, ledger=result.ledger).predicate_ids


class _ClaudeReplies(FakeClient):
    """Scripted SDK boundary for inspection of the actual repair request."""

    def __init__(self, *replies: str) -> None:
        super().__init__()
        self._replies = iter(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.reply = message(next(self._replies))
        return await super().create(**kwargs)


@pytest.mark.asyncio
async def test_claude_inventory_repair_request_names_the_real_binding_fault(tmp_path: Path) -> None:
    plan = _plan(_inventory("not"), covered=True)
    repaired = _standalone_reply(plan)
    del plan["requirements"][2]["negative_target"]
    fake = _ClaudeReplies(_standalone_reply(plan), repaired)
    configured = settings()
    raw = configured.model_dump(mode="json")
    raw["roles"]["planner_primary"]["repair_attempts"] = 1
    transport, _, _ = client(tmp_path, fake=fake, configured=type(configured).model_validate(raw))
    planner: RequirementPlannerService = make_requirement_planner_service(
        primary=ClaudeRequirementPlannerProvider(transport),
        include_source_image=False,
        local_attempts=1,
        primary_repair_attempts=1,
        max_attempts=2,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        predicate_generation=True,
    )
    result = await planner.plan(
        invocation(raw=PROMPT, allow_cloud=True).model_copy(
            update={"source_image": None, "enhanced_prompt": None}
        )
    )
    assert len(fake.calls) == 2
    first = result.ledger.planner_attempts[0]
    assert first.schema_error_codes == ("negative_target_binding",)
    repair = json.loads(fake.calls[1]["messages"][0]["content"][0]["text"])
    assert repair["schema_validation_problems"] == [
        "requirements[2].negative_target: "
        + NEGATIVE_TARGET_ERRORS["planner_negative_target_missing"]
    ]


@pytest.mark.parametrize(
    ("field", "value", "path"),
    [
        ("negation_complete", 1, "negation_complete"),
        ("negation_count", None, "negation_count"),
        ("negation_quotes", [None], "negation_quotes[0]"),
    ],
)
def test_inventory_field_feedback_uses_wire_paths(field: str, value: object, path: str) -> None:
    plan = _plan(_inventory("not"), covered=True)
    plan["requirements"][2][field] = value
    problems = planner_field_problems_of_text(_standalone_reply(plan), 100_000, inventories=True)
    assert problems == (f"requirements[2].{path}: has the wrong type",)


@pytest.mark.parametrize("wire", ["v15", "v16"])
def test_flat_inventory_is_read_by_standalone_repair_baselines(wire: PlannerWireRevision) -> None:
    original = invocation(raw=PROMPT).original_prompt
    plan = _plan(_inventory("not"), covered=True)
    plan["requirements"][0]["change_kind"] = "attribute"
    content = (_contextual_reply if wire == "v16" else _standalone_reply)(plan)
    payload = _decode_reply_for_repair_baseline(
        content, max_response_bytes=100_000, wire_revision=wire
    )
    assert payload is not None
    evidence = payload.requirements[2].negation_evidence
    assert evidence is not None and evidence.quotes == ("not",)
    obligations = _reply_obligations(
        original, content, max_response_bytes=100_000, wire_revision=wire
    )
    assert len(obligations) == 3
    kinds = _reply_entity_kinds(original, content, max_response_bytes=100_000, wire_revision=wire)
    assert {item.change_kind for item in kinds} == {ChangeKind.ATTRIBUTE}
    scopes = _reply_negative_scopes(original, content, 100_000, wire_revision=wire)
    assert scopes.repair_skip_reason is None and len(scopes.declared) == 1


def test_flat_inventory_is_read_by_flag_and_text_baselines() -> None:
    original = invocation(raw="Remove hat and show OPEN").original_prompt
    empty = _flat_inventory(_inventory())
    plan: dict[str, Any] = {
        "source_selectors": [],
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "hat", "atomic": True, **empty},
            {
                "segment": 0,
                "kind": "negative",
                "excerpt": "Remove hat",
                "atomic": True,
                "depends_on": [0],
                "negative_target": 0,
                "change_kind": "object_remove",
                "requested_edit": True,
                **empty,
            },
            {
                "segment": 0,
                "kind": "event",
                "excerpt": "Remove",
                "atomic": True,
                "depends_on": [0],
                "negative_target": "none",
                "change_kind": "object_remove",
                "requested_edit": True,
                "covered_by": [1],
                **empty,
            },
            {
                "segment": 0,
                "kind": "identity",
                "excerpt": "OPEN",
                "atomic": True,
                "depends_on": [],
                "negative_target": "none",
                "change_kind": "text",
                **empty,
            },
        ],
        "non_visual": [],
    }
    content = _standalone_reply(plan)
    assert _reply_flagged_negatives(
        original, content, max_response_bytes=100_000, wire_revision="v15"
    ) == {(0, 10)}
    assert _reply_flagged_events(
        original, content, max_response_bytes=100_000, wire_revision="v15"
    ) == {(0, 6)}
    bound = _reply_text_carriers(original, content, max_response_bytes=100_000, wire_revision="v15")
    assert bound is not None and bound.carriers and not bound.unresolved
    # Merged raw recovery is intentionally declaration-only after strict admission fails.
    plan["requirements"][0]["atomic"] = "invalid"
    unresolved = _reply_text_carriers(
        original, _standalone_reply(plan), max_response_bytes=100_000, wire_revision="v15"
    )
    assert unresolved is not None and unresolved.carriers is None and unresolved.unresolved
    assert (
        repair_text_baseline(original, None, json.dumps({"plan": plan}), max_response_bytes=100_000)
        == unresolved
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("inventories", [False, True], ids=["legacy", "inventory"])
@pytest.mark.parametrize("fault", [{"surprise": 1}, {"atomic": "yes"}, {"role": "content"}])
async def test_v16_repairs_a_schema_refusal_without_negation(
    inventories: bool, fault: dict[str, str | int]
) -> None:
    row: dict[str, Any] = {
        "segment": 0,
        "excerpt": "A canvas",
        "left_context": "",
        "right_context": "",
        "kind": "entity",
        "atomic": True,
        "polarity": "affirmative",
        "plain_noun_phrase": True,
        "role": "final",
        "change_kind": "attribute",
    }
    if inventories:
        row.update(_flat_inventory(_inventory()))
    body = {
        "contract_version": "6",
        "source_selectors": [],
        "coverage_complete": True,
        "stage": "requirement_planning",
        "non_visual": [],
    }
    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [
            json.dumps({**body, "requirements": [{**row, **fault}]}),
            json.dumps({**body, "requirements": [row]}),
        ],
    )
    planner = make_requirement_planner_service(
        primary=provider,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=2,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
        predicate_generation=inventories,
        wire_revision="v16",
    )
    result = await planner.plan(
        invocation(raw="A canvas").model_copy(
            update={"source_image": None, "enhanced_prompt": None}
        )
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert [attempt.outcome for attempt in result.ledger.planner_attempts] == [
        PlannerAttemptOutcome.SCHEMA_FAILURE,
        PlannerAttemptOutcome.SUCCEEDED,
    ]
    assert is_trusted_generation_ledger(result.ledger)


@pytest.mark.parametrize(
    "inventory",
    [
        {"complete": True, "count": False, "quotes": []},
        {"complete": True, "count": 0, "quotes": ["canvas"]},
        {"count": 0, "quotes": []},
        _inventory("canvas"),
    ],
)
def test_v16_malformed_or_nonempty_inventory_cannot_prove_absent_scope(
    inventory: dict[str, Any],
) -> None:
    original = invocation(raw="A canvas").original_prompt
    raw = {
        "contract_version": "6",
        "source_selectors": [],
        "requirements": [
            {
                "kind": "entity",
                "segment": 0,
                "excerpt": "A canvas",
                "left_context": "",
                "right_context": "",
                "atomic": "yes",
                "role": "final",
                "polarity": "affirmative",
                "negation_evidence": inventory,
            }
        ],
        "non_visual": [],
    }
    assert raw_selector_baseline(original, raw).state == "unreadable"
