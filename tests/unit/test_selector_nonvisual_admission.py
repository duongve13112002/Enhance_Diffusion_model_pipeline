"""n7fx3: a non_visual row fully inside a bound source selector is dropped at admission.

The selector already covers those letters, so the row is a redundant second declaration. A row
that only partly overlaps the selector stays refused (``binding_selector_scope``); the repair
path then handles it. The rule is structural (span containment): no word, case or language rule.
"""

from __future__ import annotations

import copy
import functools
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.requirement_ledger import (
    PlannerAttemptDetail,
    PlannerDetailSpan,
    _drop_selector_covered_non_visual,
    _span_within,
    analyse_planner_reply,
    decode_planner_reply,
    resolve_planner_payload_traced,
)
from tests.unit.test_planner_v16_selector_repair_regressions import (
    _env,
    _neg_prompt_and_reply,
)

OVERLAP_DETAIL = "Source selector overlaps non_visual."


@functools.cache
def _recorded_replies() -> dict[str, Any]:
    path = Path(__file__).parent.parent / "fixtures" / "n7fx3_selector_nonvisual_replies.json"
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _row(prompt: str, start: int, end: int) -> dict[str, Any]:
    return {
        "segment": 0,
        "excerpt": prompt[start:end],
        "left_context": prompt[max(0, start - 8) : start],
        "right_context": prompt[end : end + 8],
    }


def _with_rows(spans: list[tuple[int, int]]) -> tuple[str, dict[str, Any], tuple[int, int]]:
    """The remove-people reply with its non_visual rows replaced by the given spans."""

    prompt, reply = _neg_prompt_and_reply()
    reply = copy.deepcopy(reply)
    start = prompt.index("from the beach")
    end = start + len("from the beach")
    # "keep the rest unchanged" and the joining word are both outside the selector.
    base = [*reply["non_visual"], _row(prompt, end + 1, end + 4)]
    reply["non_visual"] = [*base, *(_row(prompt, first, last) for first, last in spans)]
    return prompt, reply, (start, end)


def _admit(prompt: str, reply: dict[str, Any]) -> Any:
    return analyse_planner_reply(
        _env(prompt), decode_planner_reply(reply, "v16"), edit_instruction=True
    )


def _overlap_issues(analysis: Any) -> list[Any]:
    return [
        issue
        for issue in analysis.issues
        if issue.code == "binding_selector_scope" and issue.detail == OVERLAP_DETAIL
    ]


def _dropped(analysis: Any) -> list[tuple[int, int]]:
    return [(item.start, item.end) for item in analysis.detail.dropped_non_visual]


@pytest.mark.parametrize(
    "form, offsets",
    [
        ("start_aligned", (0, 4)),  # "from"
        ("end_aligned", (9, 14)),  # "beach"
        ("interior", (5, 8)),  # "the"
        ("two_words_start", (0, 8)),  # "from the"
        ("two_words_end", (5, 14)),  # "the beach"
        ("whole_span_equality", (0, 14)),  # "from the beach"
    ],
)
def test_a_row_fully_inside_the_selector_is_dropped_not_refused(
    form: str, offsets: tuple[int, int]
) -> None:
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    span = (base + offsets[0], base + offsets[1])
    prompt, reply, selector = _with_rows([span])
    analysis = _admit(prompt, reply)
    assert not _overlap_issues(analysis), form
    assert not any(issue.blocking for issue in analysis.issues), form
    assert _dropped(analysis) == [span]
    _, _, trace = resolve_planner_payload_traced(
        _env(prompt), decode_planner_reply(reply, "v16"), edit_instruction=True
    )
    assert [(item.start, item.end) for item in trace.source_selectors] == [selector]
    assert span not in trace.non_visual_spans
    assert trace.dropped_non_visual_spans == (span,)
    # The two rows outside the selector are untouched.
    assert len(trace.non_visual_spans) == 2


def test_several_contained_rows_are_all_dropped_and_recorded_sorted() -> None:
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    spans = [(base + 9, base + 14), (base, base + 4), (base + 5, base + 8)]
    prompt, reply, _ = _with_rows(spans)
    analysis = _admit(prompt, reply)
    assert not any(issue.blocking for issue in analysis.issues)
    assert _dropped(analysis) == sorted(spans)
    # The evidence round-trips through its closed model (sorted, unique, offsets only).
    assert PlannerAttemptDetail.model_validate(analysis.detail.model_dump(mode="json"))


@pytest.mark.parametrize("straddle", ["start", "end", "superset"])
def test_a_partial_overlap_stays_refused(straddle: str) -> None:
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    end = base + len("from the beach")
    span = {
        "start": (base - 7, base + 4),  # "people from"
        "end": (base + 9, end + 4),  # "beach and"
        "superset": (base - 7, end + 4),  # "people from the beach and"
    }[straddle]
    prompt, reply, _ = _with_rows([span])
    analysis = _admit(prompt, reply)
    issues = _overlap_issues(analysis)
    assert len(issues) == 1 and issues[0].spans == (span,)
    assert _dropped(analysis) == []
    _, _, trace = resolve_planner_payload_traced(
        _env(prompt), decode_planner_reply(reply, "v16"), edit_instruction=True
    )
    assert trace.source_selectors == () and trace.dropped_non_visual_spans == ()


def test_a_contained_row_next_to_a_partial_one_is_still_refused_as_a_whole() -> None:
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    contained = (base, base + 4)
    partial = (base + 9, base + len("from the beach") + 4)
    prompt, reply, _ = _with_rows([contained, partial])
    analysis = _admit(prompt, reply)
    issues = _overlap_issues(analysis)
    # Only the straddling row is named; nothing is dropped from a refused reply.
    assert len(issues) == 1 and issues[0].spans == (partial,)
    assert _dropped(analysis) == []


def test_a_row_outside_the_selector_is_kept() -> None:
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    outside = (base + len("from the beach") + 1, base + len("from the beach") + 4)  # "and"
    prompt, reply, _ = _with_rows([])
    analysis = _admit(prompt, reply)
    assert not any(issue.blocking for issue in analysis.issues)
    assert _dropped(analysis) == []
    _, _, trace = resolve_planner_payload_traced(
        _env(prompt), decode_planner_reply(reply, "v16"), edit_instruction=True
    )
    assert outside in trace.non_visual_spans


def test_dropping_never_leaves_the_covered_letters_uncovered() -> None:
    # The selector, not the dropped row, carries the coverage: no undeclared text appears.
    prompt = _neg_prompt_and_reply()[0]
    base = prompt.index("from the beach")
    prompt, reply, _ = _with_rows([(base, base + 4)])
    analysis = _admit(prompt, reply)
    assert analysis.detail.uncovered_count == 0
    assert not any(issue.code == "segment_uncovered" for issue in analysis.issues)


def test_a_reply_without_a_dropped_row_keeps_its_evidence_bytes() -> None:
    prompt, reply = _neg_prompt_and_reply()
    detail = _admit(prompt, reply).detail
    assert detail.dropped_non_visual == ()
    assert "dropped_non_visual" not in detail.model_dump(mode="json")


@pytest.mark.parametrize(
    "fields",
    [
        {"start": 3, "end": 3},
        {"start": 4, "end": 3},
        {"start": -1, "end": 2},
    ],
)
def test_dropped_span_evidence_refuses_an_empty_or_negative_span(fields: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        PlannerDetailSpan(**fields)


def test_dropped_span_evidence_must_be_sorted_and_unique() -> None:
    prompt, reply = _neg_prompt_and_reply()
    document = _admit(prompt, reply).detail.model_dump(mode="json")
    for bad in ([{"start": 5, "end": 6}, {"start": 1, "end": 2}], [{"start": 1, "end": 2}] * 2):
        with pytest.raises(ValueError):
            PlannerAttemptDetail.model_validate({**document, "dropped_non_visual": bad})


def test_drop_helper_two_selectors_and_boundaries() -> None:
    selectors = [SimpleNamespace(start=10, end=20), SimpleNamespace(start=30, end=40)]
    kept, dropped = _drop_selector_covered_non_visual(
        [(10, 12), (18, 20), (30, 40), (11, 31), (20, 25), (9, 12), (35, 41), (25, 28)],
        selectors,  # type: ignore[arg-type]
    )
    assert dropped == ((10, 12), (18, 20), (30, 40))
    # A row spanning two selectors, touching one, or straddling an edge is kept (and so refused).
    assert kept == ((11, 31), (20, 25), (9, 12), (35, 41), (25, 28))
    assert _drop_selector_covered_non_visual([(1, 2)], []) == (((1, 2),), ())


def test_span_within_is_containment_with_equality() -> None:
    assert _span_within((5, 8), (5, 8))
    assert _span_within((5, 6), (5, 8)) and _span_within((7, 8), (5, 8))
    assert not _span_within((4, 6), (5, 8)) and not _span_within((7, 9), (5, 8))
    assert not _span_within((5, 8), (5, 7))


def _word_tokens() -> list[tuple[int, int]]:
    """Word spans from the selector's left neighbour to the word after it, so a drawn range can
    lie inside the selector, straddle either edge, or fall outside it."""

    prompt, _reply, selector = _with_rows([])
    return [
        match.span()
        for match in re.finditer(r"\w+", prompt)
        if selector[0] - 7 <= match.start() and match.end() <= selector[1] + 4
    ]


@settings(max_examples=60, deadline=None)
@given(st.data())
def test_property_containment_drops_and_partial_overlap_refuses(data: st.DataObject) -> None:
    tokens = _word_tokens()
    first = data.draw(st.integers(0, len(tokens) - 1))
    last = data.draw(st.integers(first, len(tokens) - 1))
    span = (tokens[first][0], tokens[last][1])
    prompt, reply, selector = _with_rows([span])
    inside = selector[0] <= span[0] and span[1] <= selector[1]
    overlaps = span[0] < selector[1] and selector[0] < span[1]
    analysis = _admit(prompt, reply)
    if inside:
        assert not _overlap_issues(analysis)
        assert not any(issue.blocking for issue in analysis.issues)
        assert _dropped(analysis) == [span]
    elif overlaps:
        issues = _overlap_issues(analysis)
        assert len(issues) == 1 and issues[0].spans == (span,)
        assert _dropped(analysis) == []
    else:
        assert not _overlap_issues(analysis)
        assert _dropped(analysis) == []


def _recorded(key: str) -> tuple[Any, Any]:
    item = _recorded_replies()[key]
    return _env(item["prompt"]), decode_planner_reply(item["reply"], "v16")


@pytest.mark.parametrize(
    "key, selector, dropped",
    [
        ("db9a94e6", (24, 37), (24, 28)),  # cnt-02-r12 repair: "from" inside "from the wire"
        ("2565fc10", (11, 19), (11, 15)),  # vn-02: "trên" inside "trên bàn"
        ("3de27c27", (11, 19), (11, 15)),
    ],
)
def test_recorded_replies_with_a_covered_non_visual_row_now_bind(
    key: str, selector: tuple[int, int], dropped: tuple[int, int]
) -> None:
    env, payload = _recorded(key)
    _, issues, trace = resolve_planner_payload_traced(env, payload, edit_instruction=True)
    assert not [issue for issue in issues if issue.blocking], key
    assert [(item.start, item.end) for item in trace.source_selectors] == [selector]
    assert trace.dropped_non_visual_spans == (dropped,)
    assert trace.non_visual_spans == ()


def test_recorded_final_dependent_reply_stays_refused() -> None:
    # A different cause (a selector span that covers a final requirement), not a non_visual
    # overlap: this change must not admit it.
    env, payload = _recorded("4e3dc0ab")
    _, issues, trace = resolve_planner_payload_traced(env, payload, edit_instruction=True)
    blocking = [(issue.code, issue.role) for issue in issues if issue.blocking]
    assert ("binding_selector_scope", "final_dependent") in blocking
    assert trace.source_selectors == () and trace.dropped_non_visual_spans == ()
