"""k23fix (R-261, R-259, decision 1003): lmf691 K02/K03 negative-binding refusals, F1 and F2.

K02 (``binding_target_kind``) and K03 (``negative_target_binding``) are first replies whose own
negative row (or a participant of it) breaks a binding rule. The repair is skipped by design
(``planner_repair_skipped_undeclared_negative``): a repair would have to invent the negative's
scope. The sweep below pins that classification against the live validators, so a prompt change
or a loosened validator that turns a refused shape into an admitted one fails here. F1: an
unbound row no longer hides an ambiguous negative scope. F2: a failure record holds no reply
text from a non-project exception. Replies are code-built (labelled doubles); no model is called.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections import defaultdict
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import (
    PlannerRequirementItem,
    RequirementPlannerPayload,
    _resolve_planner_reply,
    negative_scope_baseline,
)
from image_correction.requirement_planner import _reply_negative_scopes
from scripts import lmf691_negation as m
from tests.support.planner_payload import current_planner_reply
from tests.unit.test_planner_contract_v3 import Item, wire

K02_TEXT = "A girl in a red kimono, not wearing a straw hat."
PLANNER_REPLY_BYTES = 60_000
GIRL, KIMONO, RELATION, HAT, NEGATIVE = range(5)


def _envelope(text: str) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="k23fix",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def _k02_items() -> list[Item]:
    return [
        ("A girl", "entity", None),
        ("a red kimono", "entity", None),
        ("in", "relation", [GIRL, KIMONO]),
        ("a straw hat", "entity", None),
        ("not wearing a straw hat", "negative", [GIRL]),
    ]


def _k02_reply(target: object, depends_on: list[int]) -> dict[str, Any]:
    body = current_planner_reply(wire(_k02_items()))
    row = body["requirements"][NEGATIVE]
    row["depends_on"] = depends_on
    row["requested_edit"] = False
    if target is None:
        row.pop("negative_target", None)
    else:
        row["negative_target"] = target
    return body


def _classify(body: dict[str, Any]) -> tuple[str, str]:
    """``(payload verdict, repair state)`` of one reply: what the planner would do with it."""
    try:
        RequirementPlannerPayload.model_validate(body)
        verdict = "valid"
    except ValidationError as error:
        verdict = ",".join(sorted({str(item["type"]) for item in error.errors()}))
    baseline = _reply_negative_scopes(
        _envelope(K02_TEXT), json.dumps(body), PLANNER_REPLY_BYTES, edit_instruction=False
    )
    return verdict, baseline.state


def _sweep() -> dict[tuple[str, str], list[str]]:
    shapes: dict[tuple[str, str], list[str]] = defaultdict(list)
    targets: list[object] = [HAT, "predicate", RELATION, KIMONO, GIRL, NEGATIVE, "none", None]
    subsets = [
        list(subset)
        for size in range(HAT + 2)
        for subset in itertools.combinations(range(HAT + 1), size)
    ]
    for target in targets:
        for depends_on in subsets:
            shapes[_classify(_k02_reply(target, depends_on))].append(
                f"target={target!r} depends_on={depends_on}"
            )
    return shapes


def test_k02_k03_shapes_are_refused_and_never_repaired_except_a_missing_target() -> None:
    """Every refused negative binding is skipped, bar the one a repair can fix without inventing."""
    shapes = _sweep()
    assert sum(len(cases) for cases in shapes.values()) == 8 * 16
    for (verdict, state), cases in shapes.items():
        if verdict == "planner_negative_target_missing" and state == "recoverable":
            # The model left negative_target out: the repair supplies the typed field only.
            assert all("target=None" in case and "depends_on=[]" not in case for case in cases)
        elif verdict != "valid":
            assert state == "unsafe", (verdict, cases[:3])
    # K02: the negative row naming a non-entity participant, the K02 code.
    assert ("planner_binding_target_kind", "unsafe") in shapes
    # K03: an integer target the negative does not list, the K03 code (negative_target_binding).
    assert ("planner_negative_target_dependency", "unsafe") in shapes


def test_the_two_shapes_the_prompt_teaches_are_admitted_with_a_recoverable_scope() -> None:
    # An integer target inside the negative's own excerpt, listed in depends_on (K02/K03 intent).
    assert _classify(_k02_reply(HAT, [HAT])) == ("valid", "recoverable")
    assert _classify(_k02_reply(HAT, [GIRL, HAT])) == ("valid", "recoverable")


@pytest.mark.parametrize(
    ("target", "depends_on", "code"),
    [
        (HAT, [HAT, RELATION], "planner_binding_target_kind"),
        (RELATION, [GIRL, RELATION], "planner_binding_target_kind"),
        (HAT, [GIRL], "planner_negative_target_dependency"),
        (RELATION, [RELATION], "planner_binding_target_kind"),
        ("predicate", [], "planner_negative_target_participants"),
    ],
)
def test_a_wrong_negative_binding_is_refused_and_skips_the_repair(
    target: object, depends_on: list[int], code: str
) -> None:
    assert _classify(_k02_reply(target, depends_on)) == (code, "unsafe")


def _scope_rows() -> list[dict[str, object]]:
    def row(kind: str, excerpt: str, **extra: object) -> dict[str, object]:
        return {"segment": 0, "kind": kind, "excerpt": excerpt, "atomic": True, **extra}

    return [
        row("entity", "cup", depends_on=[]),
        row("entity", "plate", depends_on=[]),
        row("entity", "bowl", depends_on=[]),
        row("negative", "red cup", depends_on=[1], negative_target="predicate"),
    ]


def _issues_and_baseline(rows: list[dict[str, object]]) -> tuple[Any, Any]:
    original = _envelope("A red cup beside a blue plate near a green bowl.")
    payload = RequirementPlannerPayload.model_construct(
        contract_version="4",
        requirements=tuple(PlannerRequirementItem.model_validate(r) for r in rows),
    )
    _, issues, _, _ = _resolve_planner_reply(original, payload, edit_instruction=False)
    return issues, negative_scope_baseline(original, payload, edit_instruction=False)


def test_f1_an_unbound_row_does_not_hide_the_ambiguous_negative_scope() -> None:
    rows = _scope_rows()
    plain, plain_baseline = _issues_and_baseline(rows)
    unbound_row = {
        "segment": 0,
        "kind": "relation",
        "excerpt": "beside",
        "atomic": True,
        "depends_on": [3, 0],
    }
    mixed, mixed_baseline = _issues_and_baseline([*rows, unbound_row])
    plain_codes = {issue.code for issue in plain}
    mixed_codes = {issue.code for issue in mixed}
    assert "binding_negative_scope" in plain_codes
    assert {"binding_negative_scope", "binding_unbound"} <= mixed_codes
    assert all(issue.blocking for issue in mixed if issue.code != "segment_uncovered")
    # The baseline stays unsafe, so no repair call is made for a reply it could never fix.
    assert plain_baseline is None and mixed_baseline is None


def test_f1_an_unbound_row_alone_is_still_one_blocking_refusal() -> None:
    rows = [
        {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True, "depends_on": []},
        {"segment": 0, "kind": "entity", "excerpt": "plate", "atomic": True, "depends_on": []},
        {
            "segment": 0,
            "kind": "negative",
            "excerpt": "not on plate",
            "atomic": True,
            "depends_on": [0, 1],
            "negative_target": "predicate",
        },
        {"segment": 0, "kind": "relation", "excerpt": "on", "atomic": True, "depends_on": [2, 0]},
    ]
    original = _envelope("a cup not on plate")
    payload = RequirementPlannerPayload.model_construct(
        contract_version="4",
        requirements=tuple(PlannerRequirementItem.model_validate(r) for r in rows),
    )
    _, issues, _, _ = _resolve_planner_reply(original, payload, edit_instruction=False)
    unbound = [issue for issue in issues if issue.code == "binding_unbound"]
    assert [issue.item for issue in unbound] == [3] and unbound[0].blocking


def _failure_detail(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> dict[str, Any]:
    import image_correction.generation_planning as planning_module
    from tests.unit.test_lmf691_negation import correct_n01, profile

    async def planner_double(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(planning_module, "plan_generation_prompt", planner_double)
    item, _ = correct_n01()
    execute = m.live_executor(SimpleNamespace(planner=object(), second_reader=object()), profile())

    async def once() -> m.RowRun:
        return await execute(item)

    return dict(asyncio.run(once()).detail)


REPLY_TEXT = "REPLY-TEXT-THAT-MUST-NOT-LEAK"


def _raise_enum() -> None:
    from enum import Enum

    class Kind(Enum):
        A = "a"

    Kind(REPLY_TEXT)


@pytest.mark.parametrize(
    "make",
    [
        lambda: int(REPLY_TEXT),
        _raise_enum,
        lambda: (_ for _ in ()).throw(RuntimeError(f"bad reply: {REPLY_TEXT}")),
        lambda: (_ for _ in ()).throw(OSError(REPLY_TEXT)),
        lambda: json.loads(REPLY_TEXT),
    ],
)
def test_f2_a_non_project_exception_message_is_withheld(
    monkeypatch: pytest.MonkeyPatch, make: Any
) -> None:
    try:
        make()
    except BaseException as error:  # the test needs the live exception
        failure = error
    detail = _failure_detail(monkeypatch, failure)
    assert REPLY_TEXT not in json.dumps(detail)
    assert detail["error_message"] == m.FAILURE_MESSAGE_WITHHELD
    assert detail["error"] == type(failure).__name__
    assert detail["error_site"]


def test_f2_a_project_exception_keeps_its_fixed_bounded_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    detail = _failure_detail(monkeypatch, QwenClientError("code", "lease\nlost " + "x" * 1000))
    message = str(detail["error_message"])
    assert "\n" not in message and len(message) == m.FAILURE_MESSAGE_CHARACTERS
    assert message.startswith("lease lost")
