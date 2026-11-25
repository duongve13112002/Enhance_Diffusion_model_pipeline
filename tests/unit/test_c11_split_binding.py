"""C11 round 2 fix round 2 (Codex delta review A, B): stored call binding and split widths.

A: a re-judge verdict, a split reply and a split call belong to the parent whose stored call
record names them; nothing the evidence states (outcome order, call numbers, called flags,
request digests) is a replay input. Every forgery here relabels genuine evidence the way the
pre-fix replay read it (verdicts by position, calls by the evidence) and must be refused.
B: model and user text widths and counts in the split path (no crash, no silent drop).

Labelled doubles only (no model, no network); nothing here is live evidence.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_evidence import AutoReferenceEvidence, split_key
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import negation_request_text
from tests.unit.test_c11_round2_sub_span_references import C11, C11_SPLIT
from tests.unit.test_c11_split_replay import (
    C11_QUERIES,
    CAT_DOG,
    CAT_DOG_SPLIT,
    _admitted_bindings,
    _refused,
    _replay,
    _sent,
    records,
    split_run,
)

HAT_BOX = "hat box"
HAT_BOX_SPLIT = [("hat", "entity", "affirmative", -1), ("box", "entity", "affirmative", -1)]
# One sub-span: ``cat`` with the attribute ``dog`` (a different reply to the same request).
CAT_WITH_DOG = [("cat", "entity", "affirmative", -1), ("dog", "attribute", "affirmative", 0)]
CAT_DOG_ANSWERED = ((1, "cat"), (2, "dog"))


def _first_affirmed(index: int, number: int, text: str) -> str:
    """Re-judge double: the first parent's sub-spans are affirmed, every other one negated."""

    return "affirmed" if index == 0 else "negated"


def _all_affirmed(index: int, number: int, text: str) -> str:
    return "affirmed"


def _query(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


def forge(
    document: dict[str, Any], prompt: str, ledger: Any, plan: list[tuple[str, str]]
) -> dict[str, Any]:
    """Relabel genuine evidence the way the pre-fix replay read it.

    ``plan`` lists ``(target, source)`` in the forged outcome order: ``target`` receives the
    genuine outcome contents (call, reply, code, sub-spans moved into its span) of ``source``.
    Re-judge verdicts are then reassigned by position (the stored reply's ``N1..Nk``), keywords
    and exclusions are rebuilt for the new verdicts, and the evidence's own re-judge request
    digest is recomputed, so only a binding outside the evidence can refuse it.
    """

    repair = document["mixed_span_repair"]
    by_parent = {item["requirement_id"]: item for item in repair["outcomes"]}
    spans = {item.id: (item.source.start, item.source.end) for item in ledger.requirements}
    order = [item.id for item in ledger.requirements]
    verdicts = [span["verdict"] for item in repair["outcomes"] for span in item["sub_spans"]]
    split_keywords = [item for item in document["keywords"] if item.get("ledger_requirement_id")]
    others = [item for item in document["keywords"] if not item.get("ledger_requirement_id")]
    edits = {item["ledger_requirement_id"]: item["edit_ids"] for item in split_keywords}
    for index, parent in enumerate(order):
        edits.setdefault(parent, [f"edit-{index + 1}"])

    def template(source: str, number: int, slice_text: str) -> dict[str, Any]:
        for item in split_keywords:
            if item["requirement_id"] == split_key(source, number):
                return item
        for item in split_keywords:
            if item["requirement_id"].endswith(f".split{number}") and item["subject"] == slice_text:
                return item
        return {
            **split_keywords[0],
            "subject": slice_text,
            "query": _query(slice_text),
            "stated_attributes": [],
        }

    outcomes: list[dict[str, Any]] = []
    for target, source in plan:
        genuine = by_parent[source]
        delta = spans[target][0] - spans[source][0]
        outcomes.append(
            {
                **genuine,
                "requirement_id": target,
                "parent_start": spans[target][0],
                "parent_end": spans[target][1],
                "sub_spans": [
                    {**span, "start": span["start"] + delta, "end": span["end"] + delta}
                    for span in genuine["sub_spans"]
                ],
                "_source": source,
            }
        )
    flat = iter(verdicts)
    questions: list[NegationQuestion] = []
    keywords: list[dict[str, Any]] = []
    for outcome in outcomes:
        source = outcome.pop("_source")
        target = outcome["requirement_id"]
        outcome["sub_spans"] = [{**span, "verdict": next(flat)} for span in outcome["sub_spans"]]
        affirmed = False
        for number, span in enumerate(outcome["sub_spans"], 1):
            text = prompt[span["start"] : span["end"]]
            base = template(source, number, text)
            questions.append(
                NegationQuestion(
                    requirement_id=split_key(target, number), text=base["query"], excerpts=(text,)
                )
            )
            if span["verdict"] != "affirmed":
                continue
            affirmed = True
            moved = json.loads(json.dumps(base).replace(base["ledger_requirement_id"], target))
            keywords.append(
                {
                    **moved,
                    "requirement_id": split_key(target, number),
                    "ledger_requirement_id": target,
                    "subject": text,
                    "edit_ids": edits[target] if base["edit_ids"] else [],
                }
            )
        if outcome["sub_spans"] and outcome["code"] in {None, "split_not_affirmed"}:
            outcome["code"] = None if affirmed else "split_not_affirmed"
    ids = [item["keyword_id"] for item in split_keywords]
    for index, item in enumerate(keywords):
        item["keyword_id"] = ids[index] if index < len(ids) else f"K{len(others) + index + 1}"
    coded = {item["requirement_id"] for item in outcomes if item["code"] is not None}
    reason = next(
        (item for item in document["excluded"] if item["requirement_id"] in by_parent),
        {"requirement_id": order[0], "reason": "negated"},
    )
    excluded = [item for item in document["excluded"] if item["requirement_id"] not in by_parent]
    excluded += [{**reason, "requirement_id": parent} for parent in order if parent in coded]
    rejudge = (
        hashlib.sha256(
            negation_request_text(questions, request_text=prompt, ledger=ledger).encode()
        ).hexdigest()
        if questions
        else None
    )
    return {
        **document,
        "keywords": [*others, *keywords],
        "excluded": excluded,
        "mixed_span_repair": {
            **repair,
            "outcomes": outcomes,
            "rejudge_request_sha256": rejudge,
        },
    }


def _parents(ledger: Any) -> list[str]:
    return [item.id for item in ledger.requirements]


def _run(root: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> tuple[Any, Any, str, Any]:
    if case == "cat_dog_twice":
        return split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, CAT_DOG),
            items=CAT_DOG_SPLIT,
            rejudge={},
            rejudge_key=_first_affirmed,
            answered=CAT_DOG_ANSWERED,
        )
    if case == "c11_twice":
        return split_run(
            root,
            monkeypatch,
            lines=(C11, C11),
            items=C11_SPLIT,
            rejudge={},
            rejudge_key=_first_affirmed,
            answered=C11_QUERIES,
        )
    if case == "distinct":
        return split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, HAT_BOX),
            items=CAT_DOG_SPLIT,
            splits=[CAT_DOG_SPLIT, HAT_BOX_SPLIT],
            rejudge={},
            rejudge_key=_first_affirmed,
            answered=CAT_DOG_ANSWERED,
        )
    if case == "not_called":
        # Budget 1: the first parent is split, the second ends ``split_budget_exhausted``.
        return split_run(
            root,
            monkeypatch,
            lines=(CAT_DOG, CAT_DOG),
            items=CAT_DOG_SPLIT,
            rejudge={},
            rejudge_key=_all_affirmed,
            answered=CAT_DOG_ANSWERED,
            repair_max_calls=1,
        )
    assert case == "different_replies"
    return split_run(
        root,
        monkeypatch,
        lines=(CAT_DOG, CAT_DOG),
        items=CAT_DOG_SPLIT,
        splits=[CAT_DOG_SPLIT, CAT_WITH_DOG],
        rejudge={},
        rejudge_key=_all_affirmed,
        answered=CAT_DOG_ANSWERED,
    )


def _forgery_case(
    root: Path, monkeypatch: pytest.MonkeyPatch, case: str, plan_name: str
) -> tuple[Any, Any, str, Any, dict[str, Any], dict[str, Any]]:
    result, ledger, prompt, service = _run(root, monkeypatch, case)
    first, second = _parents(ledger)
    plans = {
        "reversed": [(second, second), (first, first)],
        "swapped": [(first, second), (second, first)],
    }
    document = result.evidence.model_dump(mode="json")
    forged = forge(document, prompt, ledger, plans[plan_name])
    # A real forgery: the admitted split keywords differ from the genuine ones.
    assert [k["requirement_id"] for k in forged["keywords"]] != [
        k["requirement_id"] for k in document["keywords"]
    ]
    return result, ledger, prompt, service, document, forged


@pytest.mark.parametrize(
    ("case", "plan_name"),
    [
        # Codex A (reproduced): equal phrases, outcomes reversed, digest recomputed.
        ("cat_dog_twice", "reversed"),
        ("c11_twice", "reversed"),
        # Sibling: distinct phrases reversed.
        ("distinct", "reversed"),
        # The new forgery: the first parent marked not called, its reply given to the second.
        ("not_called", "swapped"),
        # Sibling: two calls with different replies swapped between equal-phrase parents.
        ("different_replies", "swapped"),
    ],
)
def test_a_relabelled_parents_or_calls_never_replay(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str, plan_name: str
) -> None:
    result, ledger, prompt, service, _, forged = _forgery_case(
        project_tmp, monkeypatch, case, plan_name
    )
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))
    assert _refused(forged, prompt, ledger, records(result))
    # Refused forgeries admit no editor binding (0 on a shape or replay refusal).
    assert _bindings(result, ledger, prompt, service, forged) == 0


def _bindings(result: Any, ledger: Any, prompt: str, service: Any, document: Any) -> int:
    try:
        AutoReferenceEvidence.model_validate(document)
    except ValidationError:
        return 0
    return _admitted_bindings(result, ledger, prompt, service, document)


def test_a_the_stage_orders_parents_by_the_ledger(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, _, _ = _run(project_tmp, monkeypatch, "distinct")
    repair = result.evidence.mixed_span_repair
    assert [item.requirement_id for item in repair.outcomes] == _parents(ledger)
    assert [item.split_call for item in repair.outcomes] == [0, 1]
    # The stored call records name their owner and the digest of the request actually sent.
    records = [item for item in result.replies if item.stage == "requirement_split_span"]
    assert [item.owner for item in records] == _parents(ledger)
    assert [item.request_sha256 for item in records] == list(repair.split_request_sha256s)
    [rejudge] = [
        item
        for item in result.replies
        if item.stage == "negation_judgement" and item.request_sha256 is not None
    ]
    assert rejudge.request_sha256 == repair.rejudge_request_sha256


def test_a_evidence_call_fields_are_compared_never_trusted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Distinct phrases: the two split requests differ, so reordering their digests is effective.
    result, ledger, prompt, _ = _run(project_tmp, monkeypatch, "distinct")
    document = result.evidence.model_dump(mode="json")
    repair = document["mixed_span_repair"]
    rows = {
        "outcome_order": {**repair, "outcomes": repair["outcomes"][::-1]},
        "request_digests_reordered": {
            **repair,
            "split_request_sha256s": repair["split_request_sha256s"][::-1],
        },
        "rejudge_request_recomputed_other": {**repair, "rejudge_request_sha256": "2" * 64},
    }
    for name, row in rows.items():
        assert _refused({**document, "mixed_span_repair": row}, prompt, ledger, records(result)), (
            name
        )
    # Call numbers are the sent order: swapping two equal-byte calls passes the shape check
    # (each outcome's reply equals its call's reply) and only the replay refuses it.
    twice, twice_ledger, twice_prompt, _ = _run(project_tmp / "twice", monkeypatch, "cat_dog_twice")
    data = twice.evidence.model_dump(mode="json")
    swapped = [
        {**item, "split_call": 1 - item["split_call"]}
        for item in data["mixed_span_repair"]["outcomes"]
    ]
    row = {**data, "mixed_span_repair": {**data["mixed_span_repair"], "outcomes": swapped}}
    AutoReferenceEvidence.model_validate(row)
    assert _refused(row, twice_prompt, twice_ledger, records(twice))
    # Outcome order with no re-judge question: only the ledger-order compare refuses it.
    quiet, quiet_ledger, quiet_prompt, _ = split_run(
        project_tmp / "quiet",
        monkeypatch,
        lines=(CAT_DOG, CAT_DOG),
        items=[("cat", "entity", "negative", -1), ("dog", "entity", "negative", -1)],
        rejudge={},
        answered=(),
        repair_max_calls=1,
    )
    data = quiet.evidence.model_dump(mode="json")
    assert data["mixed_span_repair"]["rejudge_calls"] == 0
    reversed_row = {
        **data,
        "mixed_span_repair": {
            **data["mixed_span_repair"],
            "outcomes": data["mixed_span_repair"]["outcomes"][::-1],
        },
    }
    AutoReferenceEvidence.model_validate(reversed_row)
    assert _refused(reversed_row, quiet_prompt, quiet_ledger, records(quiet))
    # A stored record without its call binding (the pre-fix record shape) binds nothing.
    from image_correction.auto_reference_artifacts import StoredReply

    unbound = tuple(
        StoredReply(stage=item.stage, sha256=item.sha256, content=item.content)
        for item in result.replies
    )
    assert _refused(document, prompt, ledger, (*unbound, *result.calls))


def test_a_a_stored_record_binds_only_its_own_parent_and_its_own_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each record field is a binding: a record naming another parent or request binds nothing."""

    import dataclasses

    result, ledger, prompt, _ = _run(project_tmp, monkeypatch, "distinct")
    document = result.evidence.model_dump(mode="json")
    assert not _refused(document, prompt, ledger, records(result))
    first, second = _parents(ledger)
    owners = {first: second, second: first}
    # The two split records keep their reply and request digests but swap the parent they name.
    swapped_owner = tuple(
        dataclasses.replace(item, owner=owners[item.owner])
        if item.stage == "requirement_split_span"
        else item
        for item in result.replies
    )
    assert _refused(document, prompt, ledger, (*swapped_owner, *result.calls))
    # The re-judge record keeps its reply digest but names the digest of another request.
    other_request = tuple(
        dataclasses.replace(item, request_sha256="2" * 64)
        if item.stage == "negation_judgement" and item.request_sha256 is not None
        else item
        for item in result.replies
    )
    assert _refused(document, prompt, ledger, (*other_request, *result.calls))


def test_a_v1_repair_that_admitted_a_keyword_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q2: no v1 record binds a re-judge to its questions, so a v1 repaired keyword is refused."""

    from tests.unit.test_c11_split_replay import _v1

    result, ledger, prompt, _ = split_run(
        project_tmp,
        monkeypatch,
        lines=(C11,),
        items=C11_SPLIT,
        rejudge={"Cô gái": "negated", "áo dài đỏ": "affirmed"},
        answered=C11_QUERIES,
    )
    document = result.evidence.model_dump(mode="json")
    parent = ledger.requirements[0].id
    [keyword] = document["keywords"]
    base = {k: v for k, v in keyword.items() if k not in {"ledger_requirement_id", "subject"}}
    single = _v1({**document, "keywords": [{**base, "requirement_id": parent}]})
    assert _refused(single, prompt, ledger, records(result))


def test_a_stored_reply_record_round_trips_and_keeps_its_v1_bytes() -> None:
    from image_correction.auto_reference_artifacts import (
        StoredReply,
        StoredReplyError,
        decode_reply,
    )

    content = '{"a":1}'
    digest = hashlib.sha256(content.encode()).hexdigest()
    plain = StoredReply(stage="merged_vlm", sha256=digest, content=content)
    assert json.loads(plain.encode())["schema_version"] == "auto-reference-reply-v1"
    assert set(json.loads(plain.encode())) == {"schema_version", "stage", "sha256", "content"}
    bound = StoredReply(
        stage="requirement_split_span",
        sha256=digest,
        content=content,
        request_sha256="3" * 64,
        owner="req_a",
    )
    assert decode_reply(bound.encode()) == bound and decode_reply(plain.encode()) == plain
    for bad in (
        {"stage": "requirement_split_span", "request_sha256": "3" * 64},  # split needs an owner
        {"stage": "negation_judgement", "request_sha256": "3" * 64, "owner": "req_a"},
        {"stage": "negation_judgement", "request_sha256": "X" * 64},
        {"stage": "negation_judgement", "owner": "req_a"},
    ):
        with pytest.raises(StoredReplyError):
            StoredReply(sha256=digest, content=content, **bad)


@pytest.mark.xfail(
    strict=True,
    reason="next task: the first-judgement verdicts are not replayed against their stored reply "
    "(they come from extract_reference_keywords, another path than the split replay)",
)
def test_first_judgement_verdict_is_replayed_against_its_stored_reply(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, ledger, prompt, _ = _run(project_tmp, monkeypatch, "cat_dog_twice")
    document = result.evidence.model_dump(mode="json")
    judgement = document["negation_judgement"]
    first = judgement["verdicts"][0]
    assert first["verdict"] == "negated"
    forged = {
        **document,
        "negation_judgement": {
            **judgement,
            "verdicts": [{**first, "verdict": "unknown"}, *judgement["verdicts"][1:]],
        },
    }
    assert _refused(forged, prompt, ledger, records(result))


def _forgery_plans(parents: list[str]) -> list[list[tuple[str, str]]]:
    first, second = parents
    return [
        [(second, second), (first, first)],
        [(first, second), (second, first)],
        [(second, first), (first, second)],
    ]


def test_property_relabelled_outcomes_calls_and_called_flags_never_change_keywords(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hypothesis property (``ci`` derandomized): permuting outcomes, calls or called flags.

    For every genuine run and every relabelling (outcome order, call ownership, called flags),
    with or without the forged evidence's own digests recomputed, the replay either refuses the
    evidence or it admits exactly the genuine split keywords.
    """

    cases = ("cat_dog_twice", "c11_twice", "distinct", "not_called", "different_replies")
    runs = {case: _run(project_tmp / case, monkeypatch, case) for case in cases}

    @settings(max_examples=60)
    @given(
        case=st.sampled_from(cases),
        plan=st.integers(0, 2),
        raw=st.booleans(),
        calls=st.permutations([0, 1]),
    )
    def check(case: str, plan: int, raw: bool, calls: list[int]) -> None:
        result, ledger, prompt, _ = runs[case]
        document = result.evidence.model_dump(mode="json")
        chosen = _forgery_plans(_parents(ledger))[plan]
        if raw:
            # Only the evidence's call fields are permuted (no relabelling of verdicts).
            repair = document["mixed_span_repair"]
            outcomes = [dict(item) for item in repair["outcomes"]]
            called = [item for item in outcomes if item.get("split_call") is not None]
            for item, call in zip(called, calls, strict=False):
                item["split_call"] = call if len(called) == 2 else item["split_call"]
            forged = {**document, "mixed_span_repair": {**repair, "outcomes": outcomes}}
        else:
            forged = forge(document, prompt, ledger, chosen)
        if _refused(forged, prompt, ledger, records(result)):
            return
        genuine = sorted(k["requirement_id"] for k in document["keywords"])
        assert sorted(k["requirement_id"] for k in forged["keywords"]) == genuine
        assert _sent(AutoReferenceEvidence.model_validate(forged)) == _sent(result.evidence)

    check()


def _attribute_run(
    root: Path, monkeypatch: pytest.MonkeyPatch, attributes: list[str]
) -> tuple[Any, Any, str, Any]:
    line = " ".join(["cat", *attributes])
    items = [("cat", "entity", "affirmative", -1)] + [
        (text, "attribute", "affirmative", 0) for text in attributes
    ]
    return split_run(
        root,
        monkeypatch,
        lines=(line,),
        items=items,
        rejudge={},
        rejudge_key=_all_affirmed,
        answered=(),
    )


def test_b_a_long_stated_attribute_builds_its_evidence_in_full(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex B (reproduced): a 1,025-character attribute of an admitted 1,029-character query."""

    attribute = "x" * 1_025
    result, ledger, prompt, _ = _attribute_run(project_tmp, monkeypatch, [attribute])
    [keyword] = [item for item in result.evidence.keywords if item.ledger_requirement_id]
    assert keyword.stated_attributes == (attribute,) and len(keyword.query) == 1_029
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))


@pytest.mark.parametrize(
    ("attributes", "admitted"),
    [
        (["x" * 4_092], True),  # query 4,096: the admitted query bound
        # A 2,051-character span whose NFC query is 4,098 characters (U+0958 composes to two
        # code points): over the query bound, refused and recorded (a raw 4,097-character
        # span is already refused by the planner's excerpt bound).
        (["क़" * 2_047], False),
        # 63 attributes: the most a split reply can bind (the profile's 64 split items).
        ([f"w{index:03d}" for index in range(63)], True),
    ],
    ids=["query_4096", "query_nfc_4098", "attributes_63"],
)
def test_b_split_query_bounds_refuse_explicitly_never_crash_or_drop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, attributes: list[str], admitted: bool
) -> None:
    result, ledger, prompt, _ = _attribute_run(project_tmp, monkeypatch, attributes)
    [outcome] = result.evidence.mixed_span_repair.outcomes
    keywords = [item for item in result.evidence.keywords if item.ledger_requirement_id]
    if admitted:
        assert len(keywords) == 1 and not outcome.unsupported_sub_spans
    else:
        assert keywords == [] and outcome.code == "split_no_keyword"
        # Recorded at the ENTITY sub-span's own offsets (``cat``).
        assert [(item.start, item.end) for item in outcome.unsupported_sub_spans] == [(0, 3)]
        assert len(_query(prompt)) == 4_098 and len(prompt) == 2_051
    _replay()(result.evidence, prompt=prompt, ledger=ledger, replies=records(result))
    # The record is replayed too: dropping it is refused.
    document = result.evidence.model_dump(mode="json")
    if not admitted:
        repair = document["mixed_span_repair"]
        rows = [{**repair["outcomes"][0], "unsupported_sub_spans": []}]
        assert _refused(
            {**document, "mixed_span_repair": {**repair, "outcomes": rows}},
            prompt,
            ledger,
            records(result),
        )


def test_b_more_stated_attributes_than_the_evidence_holds_are_unsupported() -> None:
    # Defensive bound (unreachable through a reply today: the profile's split items cap a split at
    # 63 attributes): ``split_queries`` itself never yields a query the evidence cannot record.
    from image_correction.mixed_span_repair import BoundSplitItem, SplitLimits, split_queries

    words = [f"w{index:03d}" for index in range(65)]
    prompt = " ".join(["cat", *words])
    items = [BoundSplitItem(0, 3, "entity", "affirmative", -1)]
    for index, _ in enumerate(words):
        start = 4 + 5 * index
        items.append(BoundSplitItem(start, start + 4, "attribute", "affirmative", 0))
    [query] = split_queries(items, prompt, SplitLimits(64, 64))
    assert len(query.stated_attributes) == 65 and not query.supported
    [query] = split_queries(items[:-1], prompt, SplitLimits(64, 64))
    assert len(query.stated_attributes) == 64 and query.supported


def test_b_duplicate_attributes_are_stated_once() -> None:
    # Two bound attribute items with equal text at different offsets (as the ledger path dedupes).
    from image_correction.mixed_span_repair import BoundSplitItem, SplitLimits, split_queries

    items = (
        BoundSplitItem(0, 3, "entity", "affirmative", -1),
        BoundSplitItem(4, 7, "attribute", "affirmative", 0),
        BoundSplitItem(8, 11, "attribute", "affirmative", 0),
    )
    [query] = split_queries(items, "cat red red", SplitLimits(64, 64))
    assert query.stated_attributes == ("red",) and query.query == "cat red red"


def test_b_split_keys_over_the_registry_id_bound_are_refused_explicitly() -> None:
    from image_correction.auto_reference_split_replay import admitted_sub_spans
    from image_correction.mixed_span_repair import BoundSplitItem, SplitLimits

    limits = SplitLimits(64, 64)
    prompt = "cat dog"
    items = (
        BoundSplitItem(0, 3, "entity", "affirmative", -1),
        BoundSplitItem(4, 7, "entity", "affirmative", -1),
    )
    short, none = admitted_sub_spans(items, prompt, "req_a", limits)
    assert [q.query for q in short] == ["cat", "dog"] and none == ()
    # ``<parent>.split1`` is 128 characters (admitted); a parent one longer is refused.
    edge = "r" * (128 - len(".split1"))
    queries, refused = admitted_sub_spans(items, prompt, edge, limits)
    assert [q.query for q in queries] == ["cat", "dog"] and refused == ()
    queries, refused = admitted_sub_spans(items, prompt, edge + "r", limits)
    assert queries == () and refused == ((0, 3), (4, 7))


def test_b_the_ledger_path_states_attributes_under_the_same_bound() -> None:
    from image_correction import auto_reference_evidence as evidence
    from image_correction.config import KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS

    # One bound for both paths: an attribute is part of its admitted query.
    assert evidence.MAX_STATED_ATTRIBUTE_CHARACTERS == KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
    field = evidence.AutoKeywordOutcome.model_fields["query"]
    assert field.metadata[-1].max_length == KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
