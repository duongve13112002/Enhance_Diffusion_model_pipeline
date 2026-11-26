"""C11 round 2 fix round 3 (Codex delta 2, A1 and A2): call presence and outcome are replayed.

A1: which calls happened (split, unanswered split, re-judge) is rebuilt from the stored call
records, never read from the evidence; a removed or added call is refused.
A2: every outcome the stage can meet (wrong model, malformed reply, no reply, budget, route)
is recorded first and replays as that outcome, never as an exception.

Labelled doubles only (no model, no network); nothing here is live evidence.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.auto_reference_artifacts import AutoReferenceCallRecord, StoredReplyError
from image_correction.mixed_span_repair import SplitLimits, SplitReply, render_split_request
from tests.unit.test_c11_e3_split_repair import IDENTITY, _reply
from tests.unit.test_c11_round2_sub_span_references import C11, C11_SPLIT
from tests.unit.test_c11_split_binding import HAT_BOX, HAT_BOX_SPLIT
from tests.unit.test_c11_split_replay import (
    C11_QUERIES,
    CAT_DOG,
    CAT_DOG_SPLIT,
    _refused,
    _replay,
    records,
    split_run,
)

NEGATIVE = [("cat", "entity", "negative", -1), ("dog", "entity", "negative", -1)]


def _repair(document: dict[str, Any]) -> dict[str, Any]:
    return document["mixed_span_repair"]


def _with(document: dict[str, Any], **repair: Any) -> dict[str, Any]:
    return {**document, "mixed_span_repair": {**_repair(document), **repair}}


def _split_call_record(call: Any) -> AutoReferenceCallRecord:
    return AutoReferenceCallRecord(
        kind="split",
        ledger_sha256="0" * 64,
        owner="G1",
        call=call,
        request_sha256="1" * 64,
        reply_sha256=None,
        provider_id=None,
        model_id=None,
        code="split_timeout",
    )


@pytest.mark.parametrize("call", [0, 1, 10_000_000])
def test_a_call_number_has_no_source_ceiling(call: int) -> None:
    assert _split_call_record(call).call == call


@pytest.mark.parametrize("call", [-1, True, 1.0])
def test_a_call_number_is_a_nonnegative_int(call: Any) -> None:
    with pytest.raises(StoredReplyError, match="call record number is invalid"):
        _split_call_record(call)


def test_a_replay_without_a_profile_split_bound_refuses_a_recorded_repair(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, prompt = _quiet(project_tmp, monkeypatch, budget=1)
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))
    with pytest.raises(Exception, match="profile's split item bound"):
        _replay()(
            result.evidence, prompt=prompt, ledger=ledger, replies=records(result), limits=None
        )


def _quiet(root: Path, monkeypatch: pytest.MonkeyPatch, budget: int) -> tuple[Any, Any, str]:
    """Two equal parents, every split item negative (``split_no_keyword``, no re-judge)."""

    result, ledger, prompt, _ = split_run(
        root,
        monkeypatch,
        lines=(CAT_DOG, CAT_DOG),
        items=NEGATIVE,
        rejudge={},
        answered=(),
        repair_max_calls=budget,
    )
    return result, ledger, prompt


def test_a1_a_removed_split_call_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex A1 (a): the second parent's recorded split is removed from the evidence."""

    result, ledger, prompt = _quiet(project_tmp, monkeypatch, budget=2)
    document = result.evidence.model_dump(mode="json")
    repair = _repair(document)
    assert [item.get("split_call") for item in repair["outcomes"]] == [0, 1]
    first, second = repair["outcomes"]
    removed = {
        **second,
        "split_call": None,
        "split_reply_sha256": None,
        "code": "split_budget_exhausted",
    }
    forged = _with(
        document,
        outcomes=[first, removed],
        split_calls=1,
        split_request_sha256s=repair["split_request_sha256s"][:1],
        split_reply_sha256s=repair["split_reply_sha256s"][:1],
    )
    assert not _refused(document, prompt, ledger, records(result))
    assert _refused(forged, prompt, ledger, records(result))


def test_a1_an_added_unanswered_split_call_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex A1 (b): a never-sent parent is recorded as a sent call that got no reply."""

    result, ledger, prompt = _quiet(project_tmp, monkeypatch, budget=1)
    document = result.evidence.model_dump(mode="json")
    repair = _repair(document)
    first, second = repair["outcomes"]
    assert second["code"] == "split_budget_exhausted" and second.get("split_call") is None
    parent = ledger.requirements[1]
    request = render_split_request(
        prompt, (parent.source.start, parent.source.end), SplitLimits(64, 64)
    )
    digest = hashlib.sha256(request.user_text.encode()).hexdigest()
    forged = _with(
        document,
        outcomes=[first, {**second, "split_call": 1, "code": "split_timeout"}],
        split_calls=2,
        split_request_sha256s=[*repair["split_request_sha256s"], digest],
        split_reply_sha256s=[*repair["split_reply_sha256s"], None],
    )
    assert not _refused(document, prompt, ledger, records(result))
    assert _refused(forged, prompt, ledger, records(result))


def test_a1_a_removed_rejudge_reply_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex A1 (c): the recorded re-judge reply is removed and ``negated`` becomes ``unknown``."""

    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(C11,),
        items=C11_SPLIT,
        rejudge={"Cô gái": "negated", "áo dài đỏ": "negated"},
        answered=C11_QUERIES,
    )
    document = result.evidence.model_dump(mode="json")
    [outcome] = _repair(document)["outcomes"]
    assert outcome["code"] == "split_not_affirmed"
    assert {item["verdict"] for item in outcome["sub_spans"]} == {"negated"}
    unknown = {
        **outcome,
        "code": "split_rejudge_failed",
        "sub_spans": [{**item, "verdict": "unknown"} for item in outcome["sub_spans"]],
    }
    for code in ("split_rejudge_failed", "split_not_affirmed"):
        forged = _with(document, outcomes=[{**unknown, "code": code}], rejudge_reply_sha256s=[])
        assert _refused(forged, prompt, ledger, records(result)), code
    assert not _refused(document, prompt, ledger, records(result))


def test_a2_a_wrong_model_split_reply_is_recorded_and_replays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex A2: a valid reply naming another model is ``split_identity_mismatch``, no raise."""

    prompt = CAT_DOG
    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(CAT_DOG,),
        items=CAT_DOG_SPLIT,
        rejudge={"cat": "affirmed", "dog": "affirmed"},
        answered=((1, "cat"), (2, "dog")),
        raw_splits=[_reply(prompt, CAT_DOG_SPLIT, model="another-model")],
    )
    [outcome] = result.evidence.mixed_span_repair.outcomes
    assert outcome.code == "split_identity_mismatch" and outcome.sub_spans == ()
    assert [k for k in result.evidence.keywords if k.ledger_requirement_id] == []
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))


def _raw(content: str, *, digest: str | None = None, model: str = IDENTITY[1]) -> SplitReply:
    sha = digest if digest is not None else hashlib.sha256(content.encode()).hexdigest()
    return SplitReply(content, sha, IDENTITY[0], model)


AFFIRMED = {"cat": "affirmed", "dog": "affirmed"}
# (name, run arguments, expected codes per parent, split keywords admitted)
OUTCOMES: list[tuple[str, dict[str, Any], list[str | None], int]] = [
    ("bound_affirmed", {}, [None], 2),
    ("not_affirmed", {"rejudge": {"cat": "negated", "dog": "negated"}}, ["split_not_affirmed"], 0),
    ("rejudge_failed", {"rejudge_key": lambda *_: "maybe"}, ["split_rejudge_failed"], 0),
    ("no_keyword", {"items": NEGATIVE}, ["split_no_keyword"], 0),
    (
        "wrong_model",
        {"raw": [_reply(CAT_DOG, CAT_DOG_SPLIT, model="m2")]},
        ["split_identity_mismatch"],
        0,
    ),
    ("malformed", {"raw": [_raw("not json")]}, ["split_reply_invalid"], 0),
    (
        "echo_mismatch",
        {"raw": [_reply(CAT_DOG, CAT_DOG_SPLIT, digest="0" * 64)]},
        ["split_reply_invalid"],
        0,
    ),
    ("digest_unbound", {"raw": [_raw("{}", digest="0" * 64)]}, ["split_reply_unbound"], 0),
    ("surrogate_text", {"raw": [_raw("\ud800", digest="0" * 64)]}, ["split_reply_unbound"], 0),
    ("surrogate_model", {"raw": [_raw("{}", model="\ud800")]}, ["split_reply_unbound"], 0),
    ("not_a_reply", {"raw": [None]}, ["split_reply_unbound"], 0),
    ("timeout", {"raw": [TimeoutError()]}, ["split_timeout"], 0),
    ("provider_failure", {"raw": [RuntimeError("down")]}, ["split_provider_failure"], 0),
    ("route", {"no_splitter": True}, ["split_route_unsupported"], 0),
    (
        "identity_before_call",
        {"splitter_identity": ("local", "m2")},
        ["split_identity_mismatch"],
        0,
    ),
    ("budget", {"lines": 2, "repair_max_calls": 1}, [None, "split_budget_exhausted"], 2),
    ("cancelled", {"cancelled": lambda: _in_split_loop()}, ["split_cancelled"], 0),
]


def _in_split_loop() -> bool:
    """Labelled cancellation double: cancelled only when the split loop asks (its frame)."""

    return sys._getframe(2).f_code.co_name == "_repair_mixed_spans"


def _outcome_run(root: Path, monkeypatch: pytest.MonkeyPatch, arguments: dict[str, Any]) -> Any:
    arguments = dict(arguments)
    lines = (CAT_DOG,) * arguments.pop("lines", 1)
    raw = arguments.pop("raw", None)
    return split_run(
        root,
        monkeypatch,
        lines=lines,
        items=arguments.pop("items", CAT_DOG_SPLIT),
        rejudge=arguments.pop("rejudge", AFFIRMED),
        answered=((1, "cat"), (2, "dog")),
        raw_splits=raw,
        **arguments,
    )


@pytest.mark.parametrize(
    ("name", "arguments", "codes", "admitted"), OUTCOMES, ids=[row[0] for row in OUTCOMES]
)
def test_a2_every_stage_outcome_is_recorded_and_replays_as_that_outcome(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    arguments: dict[str, Any],
    codes: list[str | None],
    admitted: int,
) -> None:
    """Q3: no outcome the stage meets reaches the self-check raise; each replays as itself."""

    result, ledger, prompt, _ = _outcome_run(project_tmp, monkeypatch, arguments)
    repair = result.evidence.mixed_span_repair
    assert [item.code for item in repair.outcomes] == codes, name
    assert len([k for k in result.evidence.keywords if k.ledger_requirement_id]) == admitted
    split_records = [item for item in result.calls if item.kind == "split"]
    assert [item.owner for item in split_records] == [o.requirement_id for o in repair.outcomes]
    # The split call record holds the call's own outcome (re-judge results are the re-judge's).
    for record, outcome in zip(split_records, repair.outcomes, strict=True):
        if outcome.code not in {"split_not_affirmed", "split_rejudge_failed"}:
            assert record.code == outcome.code
    rejudge = [item for item in result.calls if item.kind == "rejudge"]
    assert len(rejudge) == repair.rejudge_calls
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))


def _case(root: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> tuple[Any, Any, str]:
    if case == "equal":
        result, ledger, prompt, _ = split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, CAT_DOG),
            items=CAT_DOG_SPLIT,
            rejudge=AFFIRMED,
            answered=((1, "cat"), (2, "dog")),
        )
    elif case == "distinct":
        result, ledger, prompt, _ = split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, HAT_BOX),
            items=CAT_DOG_SPLIT,
            splits=[CAT_DOG_SPLIT, HAT_BOX_SPLIT],
            rejudge={**AFFIRMED, "hat": "negated", "box": "negated"},
            answered=((1, "cat"), (2, "dog")),
        )
    elif case == "budget":
        result, ledger, prompt, _ = split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, HAT_BOX),
            items=CAT_DOG_SPLIT,
            rejudge=AFFIRMED,
            answered=((1, "cat"), (2, "dog")),
            repair_max_calls=1,
        )
    elif case == "rejudge_failed":
        # The re-judge kept a reply that yields no verdicts (record ``split_rejudge_failed``):
        # dropping that kept reply from the evidence is a presence edit too (kills M2b).
        result, ledger, prompt, _ = split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG,),
            items=CAT_DOG_SPLIT,
            rejudge={},
            rejudge_key=lambda *_: "maybe",
            answered=((1, "cat"), (2, "dog")),
        )
        [outcome] = result.evidence.mixed_span_repair.outcomes
        assert outcome.code == "split_rejudge_failed"
        assert result.evidence.mixed_span_repair.rejudge_reply_sha256s
    else:
        assert case == "timeout"
        result, ledger, prompt, _ = split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, CAT_DOG),
            items=CAT_DOG_SPLIT,
            rejudge=AFFIRMED,
            answered=((1, "cat"), (2, "dog")),
            raw_splits=[TimeoutError(), _reply("\n".join((CAT_DOG, CAT_DOG)), CAT_DOG_SPLIT)],
        )
    return result, ledger, prompt


CASES = ("equal", "distinct", "budget", "timeout", "rejudge_failed")


def _record_mutations(result: Any, ledger: Any) -> dict[str, tuple[Any, ...]]:
    """Record-level edits: each deletes, inserts, duplicates or renumbers one call record."""

    calls = list(result.calls)
    split = [item for item in calls if item.kind == "split"]
    rejudge = [item for item in calls if item.kind == "rejudge"]
    rows: dict[str, tuple[Any, ...]] = {}
    for index, item in enumerate(calls):
        rows[f"delete_{item.kind}_{index}"] = tuple(calls[:index] + calls[index + 1 :])
        rows[f"duplicate_{item.kind}_{index}"] = (*calls, item)
    extra_owner = dataclasses.replace(split[0], owner="req_not_disputed")
    rows["insert_split_other_owner"] = (*calls, extra_owner)
    if rejudge:
        rows["insert_second_rejudge"] = (
            *calls,
            dataclasses.replace(rejudge[0], code="split_rejudge_failed"),
        )
    else:
        rows["insert_rejudge"] = (
            *calls,
            AutoReferenceCallRecord(
                kind="rejudge",
                ledger_sha256=ledger.sha256,
                owner=None,
                call=None,
                request_sha256=None,
                reply_sha256=None,
                provider_id=None,
                model_id=None,
                code="split_rejudge_failed",
            ),
        )
    sent = [item for item in split if item.call is not None]
    if len(sent) == 2:
        first, second = sent
        rows["swap_call_numbers"] = tuple(
            dataclasses.replace(item, call=1 - item.call) if item in sent else item
            for item in calls
        )
        assert first.call == 0 and second.call == 1
    for index, item in enumerate(split):
        if item.reply_sha256 is not None:
            # The record claims no reply came back while the stored reply exists.
            rows[f"drop_reply_{index}"] = tuple(
                dataclasses.replace(
                    other, reply_sha256=None, provider_id=None, model_id=None, code="split_timeout"
                )
                if other is item
                else other
                for other in calls
            )
        if item.call is None:
            # A never-sent parent recorded as a sent call that got no reply.
            rows[f"add_unanswered_{index}"] = tuple(
                dataclasses.replace(
                    other, call=len(sent), request_sha256="1" * 64, code="split_timeout"
                )
                if other is item
                else other
                for other in calls
            )
    rows["other_ledger"] = tuple(
        dataclasses.replace(item, ledger_sha256="2" * 64) for item in calls
    )
    return rows


@pytest.mark.parametrize("case", CASES)
def test_a1_every_record_deletion_insertion_or_renumbering_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    result, ledger, prompt = _case(project_tmp, monkeypatch, case)
    document = result.evidence.model_dump(mode="json")
    assert not _refused(document, prompt, ledger, records(result))
    rows = _record_mutations(result, ledger)
    accepted = [
        name
        for name, calls in rows.items()
        if not _refused(document, prompt, ledger, (*result.replies, *calls))
    ]
    assert accepted == []
    # Storage order is not call order: any permutation of the stored records replays alike.
    assert not _refused(document, prompt, ledger, tuple(reversed(records(result))))


def _presence_flips(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Evidence-level presence edits with the records unchanged."""

    repair = _repair(document)
    rows: dict[str, dict[str, Any]] = {}
    for index, outcome in enumerate(repair["outcomes"]):
        outcomes = [dict(item) for item in repair["outcomes"]]
        if outcome.get("split_call") is not None:
            outcomes[index] = {**outcome, "split_call": None, "split_reply_sha256": None}
            rows[f"unsend_{index}"] = _with(document, outcomes=outcomes)
        else:
            outcomes[index] = {**outcome, "split_call": repair["split_calls"]}
            rows[f"send_{index}"] = _with(
                document,
                outcomes=outcomes,
                split_calls=repair["split_calls"] + 1,
                split_request_sha256s=[*repair["split_request_sha256s"], "1" * 64],
                split_reply_sha256s=[*repair["split_reply_sha256s"], None],
            )
        coded = [dict(item) for item in repair["outcomes"]]
        other = "split_provider_failure" if outcome["code"] == "split_timeout" else "split_timeout"
        coded[index] = {**outcome, "code": other if outcome["code"] else "split_not_affirmed"}
        rows[f"code_{index}"] = _with(document, outcomes=coded)
    if repair["rejudge_calls"]:
        rows["rejudge_reply_dropped"] = _with(document, rejudge_reply_sha256s=[])
    rows["outcome_dropped"] = _with(document, outcomes=repair["outcomes"][1:])
    return rows


@pytest.mark.parametrize("case", CASES)
def test_a1_every_evidence_presence_flip_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    result, ledger, prompt = _case(project_tmp, monkeypatch, case)
    document = result.evidence.model_dump(mode="json")
    rows = _presence_flips(document)
    accepted = [
        name for name, row in rows.items() if not _refused(row, prompt, ledger, records(result))
    ]
    assert accepted == []


def test_c11_measurement_table(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The C11 table (labelled doubles; real stage, replay and editor hop; never live evidence).

    Editor bindings admitted per row: the genuine runs keep theirs, every forgery binds none,
    and a wrong-model split binds none without an exception. Rows go to ``C11_MEASURE``
    (JSON lines) when that variable names a file.
    """

    from tests.unit.test_c11_split_binding import _bindings, _forgery_case
    from tests.unit.test_c11_split_replay import BOTH, _keyword, _sub_span

    rows: dict[str, int] = {}
    genuine, ledger, prompt, service = split_run(
        project_tmp / "genuine",
        monkeypatch,
        lines=(C11,),
        items=C11_SPLIT,
        rejudge=BOTH,
        answered=C11_QUERIES,
    )
    document = genuine.evidence.model_dump(mode="json")
    rows["genuine"] = _bindings(genuine, ledger, prompt, service, document)
    rows["subject_forgery"] = _bindings(
        genuine, ledger, prompt, service, _keyword(document, 0, subject="nón lá")
    )
    negated = prompt.index("nón lá")
    moved = _keyword(_sub_span(document, 1, start=negated, end=negated + 6), 1, subject="nón lá")
    rows["offset_forgery"] = _bindings(genuine, ledger, prompt, service, moved)
    twice, twice_ledger, twice_prompt, twice_service = split_run(
        project_tmp / "twice",
        monkeypatch,
        lines=(C11, C11),
        items=C11_SPLIT,
        rejudge=BOTH,
        answered=C11_QUERIES,
    )
    rows["sentence_twice"] = _bindings(
        twice, twice_ledger, twice_prompt, twice_service, twice.evidence.model_dump(mode="json")
    )
    for case, plan in (
        ("c11_twice", "reversed"),
        ("cat_dog_twice", "reversed"),
        ("not_called", "swapped"),
    ):
        result, f_ledger, f_prompt, f_service, _, forged = _forgery_case(
            project_tmp / case, monkeypatch, case, plan
        )
        rows[f"{case}_{plan}"] = _bindings(result, f_ledger, f_prompt, f_service, forged)
    wrong, w_ledger, w_prompt, w_service = split_run(
        project_tmp / "wrong",
        monkeypatch,
        lines=(C11,),
        items=C11_SPLIT,
        rejudge=BOTH,
        answered=C11_QUERIES,
        raw_splits=[_reply(C11, C11_SPLIT, model="another-model")],
    )
    assert [item.code for item in wrong.evidence.mixed_span_repair.outcomes] == [
        "split_identity_mismatch"
    ]
    # No keyword means no bundle, so there is no editor hop to count: the row counts the split
    # keywords the stage admitted, and the replay of the stored records must not raise.
    _replay()(wrong.evidence, prompt=w_prompt, ledger=w_ledger, replies=records(wrong))
    assert w_service is not None
    rows["wrong_model"] = len([k for k in wrong.evidence.keywords if k.ledger_requirement_id])
    target = os.environ.get("C11_MEASURE")
    if target:
        Path(target).write_text(json.dumps(rows, sort_keys=True) + "\n", encoding="utf-8")
    assert rows == {
        "genuine": 2,
        "subject_forgery": 0,
        "offset_forgery": 0,
        "sentence_twice": 4,
        "c11_twice_reversed": 0,
        "cat_dog_twice_reversed": 0,
        "not_called_swapped": 0,
        "wrong_model": 0,
    }


def test_property_record_and_presence_edits_are_refused_or_change_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hypothesis property (``ci`` derandomized): deletion, insertion, duplication, renumbering
    and reordering of stored call records, and evidence presence flips.

    Invariant: an edited record set or evidence is refused, or (storage reorderings only) it
    replays with exactly the genuine keywords and outcome codes.
    """

    runs = {case: _case(project_tmp / case, monkeypatch, case) for case in CASES}

    @settings(max_examples=60)
    @given(
        case=st.sampled_from(CASES),
        layer=st.sampled_from(("record", "presence", "reorder")),
        pick=st.integers(0, 63),
        order=st.randoms(use_true_random=False),
    )
    def check(case: str, layer: str, pick: int, order: Any) -> None:
        result, ledger, prompt = runs[case]
        document = result.evidence.model_dump(mode="json")
        stored = list(records(result))
        if layer == "reorder":
            order.shuffle(stored)
            assert not _refused(document, prompt, ledger, tuple(stored))
            return
        if layer == "record":
            rows = _record_mutations(result, ledger)
            name = sorted(rows)[pick % len(rows)]
            assert _refused(document, prompt, ledger, (*result.replies, *rows[name])), name
            return
        flips = _presence_flips(document)
        name = sorted(flips)[pick % len(flips)]
        assert _refused(flips[name], prompt, ledger, tuple(stored)), name

    check()
