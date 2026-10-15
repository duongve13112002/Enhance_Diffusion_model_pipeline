"""The durable resume documents and the seed reduction (R-241, decision 246 a).

Pure values only: the documents are built and parsed without a store, a clock or a service. The
oracle for ``remaining_ranges`` is written independently of the implementation (a per-seed set
difference), and the parsers are fail-closed: any shape that is not exactly the written one is a
refusal with a precise code.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_jobs import MAX_CANDIDATES_PER_JOB
from image_correction.generation_resume import (
    PLAN_UNAVAILABLE,
    PROGRESS_UNREADABLE,
    PROMPT_UNAVAILABLE,
    REQUEST_SCHEMA_RETIRED,
    REQUEST_UNAVAILABLE,
    ProgressCandidate,
    ResumeRefusedError,
    decode_document,
    decode_request,
    encode_document,
    parse_plan,
    parse_progress,
    parse_prompt,
    parse_request,
    plan_document,
    progress_document,
    prompt_document,
    remaining_ranges,
    request_document,
)

JOB = "gen-0123456789abcdef01234567"
DIGEST = "a" * 64
REQUESTED: dict[str, Any] = {
    "n": 4,
    "generator_id": "qwen-image",
    "allow_cloud": False,
    "aspect_ratio": None,
    "size": None,
    "text_check": None,
}
SUBMISSION: dict[str, Any] = {
    "contract": "generation-jobs/2",
    "prompt": "a red kettle",
    "enhanced_prompt": None,
    "seed": 7,
    "input_image": {"sha256": DIGEST, "media_type": "image/png", "label": None},
    "user_references": [{"sha256": "b" * 64, "media_type": "image/webp", "label": "kettle"}],
    "requested": REQUESTED,
    "resolved": {**REQUESTED, "size": "1024x1024"},
}


def refused(call: Any, code: str) -> None:
    with pytest.raises(ResumeRefusedError) as caught:
        call()
    assert caught.value.reason == code


# request, plan, prompt


def test_a_request_round_trips_with_exact_types() -> None:
    raw = encode_document(request_document(JOB, SUBMISSION))
    assert parse_request(decode_request(raw, job_id=JOB)) == SUBMISSION
    absent = {**SUBMISSION, "input_image": None, "user_references": None}
    assert parse_request(request_document(JOB, absent)) == absent


def with_change(path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    document = json.loads(json.dumps(SUBMISSION))
    target = document
    for key in path[:-1]:
        target = target[key]
    if value is KeyError:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("requested", "n"), True),
        (("requested", "n"), "4"),
        (("resolved", "n"), None),
        (("resolved", "generator_id"), None),
        (("resolved", "allow_cloud"), None),
        (("requested", "allow_cloud"), 1),
        (("requested", "size"), 1024),
        (("resolved", "text_check"), False),
        (("seed",), "7"),
        (("seed",), True),
        (("prompt",), None),
        (("contract",), None),
        (("enhanced_prompt",), 3),
        (("input_image",), "runs/input.png"),
        (("input_image", "sha256"), None),
        (("input_image", "label"), 1),
        # Only a user reference carries a label: refused here, before any re-resolution.
        (("input_image", "label"), "kettle"),
        (("user_references",), {}),
        (("user_references", 0, "media_type"), None),
        (("user_references", 0, "extra"), 1),
        (("requested", "extra"), 1),
        (("extra",), 1),
        (("requested", "generator_id"), KeyError),
        (("resolved", "size"), KeyError),
        (("input_image", "label"), KeyError),
        (("user_references",), KeyError),
    ],
)
def test_a_request_with_a_wrong_type_or_an_extra_or_missing_field_is_refused(
    path: tuple[str | int, ...], value: Any
) -> None:
    document = request_document(JOB, with_change(path, value))
    refused(lambda: parse_request(document), REQUEST_UNAVAILABLE)


def test_a_document_of_another_job_or_schema_or_shape_is_refused() -> None:
    raw = encode_document(request_document(JOB, SUBMISSION))
    other = "gen-" + "1" * 24
    refused(lambda: decode_request(raw, job_id=other), REQUEST_UNAVAILABLE)
    refused(lambda: decode_document(raw, schema="generation_plan_v1", job_id=JOB, reason="r"), "r")
    for bad in (b"[]", b"not json", b"\xff\xfe", b'{"a":' * 200 + b"1" + b"}" * 200):
        refused(lambda bad=bad: decode_request(bad, job_id=JOB), REQUEST_UNAVAILABLE)


def test_a_request_of_the_retired_contract_is_refused_by_name() -> None:
    v1 = {"schema": "generation_request_v1", "job_id": JOB, "submission": {"prompt": "p"}}
    refused(lambda: decode_request(encode_document(v1), job_id=JOB), REQUEST_SCHEMA_RETIRED)
    # Another job's retired document is not this job's request at all.
    foreign = encode_document({**v1, "job_id": "gen-" + "1" * 24})
    refused(lambda: decode_request(foreign, job_id=JOB), REQUEST_UNAVAILABLE)
    unknown = encode_document({**v1, "schema": "generation_request_v9"})
    refused(lambda: decode_request(unknown, job_id=JOB), REQUEST_UNAVAILABLE)


def test_a_plan_round_trips_and_refuses_extra_or_mistyped_fields() -> None:
    document = plan_document(JOB, ledger_json="{}", provider_id="p", model_id="m")
    assert parse_plan(document) == ("{}", "p", "m")
    refused(lambda: parse_plan({**document, "extra": 1}), PLAN_UNAVAILABLE)
    refused(lambda: parse_plan({**document, "ledger_json": 1}), PLAN_UNAVAILABLE)
    refused(lambda: parse_plan({**document, "planner_model_id": None}), PLAN_UNAVAILABLE)


def prompt(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "generator_prompt": "g",
        "enhanced_prompt": None,
        "send_references": False,
        "cap_reasons": ["deadline_exceeded"],
        "enhancer_saw": [0, 1],
        "lineage": {"a": 1},
    }
    fields.update(changes)
    return prompt_document(JOB, **fields)


def test_a_prompt_round_trips() -> None:
    parsed = parse_prompt(prompt(enhanced_prompt="e", send_references=True))
    assert parsed["generator_prompt"] == "g" and parsed["enhanced_prompt"] == "e"
    assert parsed["send_references"] is True
    assert parsed["cap_reasons"] == ("deadline_exceeded",) and parsed["enhancer_saw"] == (0, 1)


@pytest.mark.parametrize(
    "change",
    [
        {"send_references": 1},
        {"cap_reasons": [1]},
        {"enhancer_saw": [True]},
        {"enhancer_saw": ["0"]},
        {"lineage": []},
        {"generator_prompt": 3},
        {"enhanced_prompt": 3},
    ],
)
def test_a_prompt_with_a_wrong_type_is_refused(change: dict[str, Any]) -> None:
    document = {**prompt(), **change}
    refused(lambda: parse_prompt(document), PROMPT_UNAVAILABLE)


def test_a_prompt_with_an_extra_field_is_refused() -> None:
    refused(lambda: parse_prompt({**prompt(), "extra": 1}), PROMPT_UNAVAILABLE)


# progress


def progress(**changes: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "candidates": [ProgressCandidate(0, 5, DIGEST), ProgressCandidate(1, 6, "b" * 64)],
        "failed_seeds": [8],
        "last_failure": "generator_failed",
        "cloud_calls": [{"seed": 5, "n": 2, "status": "finished"}],
    }
    fields.update(changes)
    return progress_document(
        fields["candidates"], fields["failed_seeds"], fields["last_failure"], fields["cloud_calls"]
    )


def test_a_progress_document_round_trips_through_json() -> None:
    stored = json.loads(json.dumps(progress()))
    parsed = parse_progress(stored)
    assert [(item.index, item.seed, item.sha256) for item in parsed.candidates] == [
        (0, 5, DIGEST),
        (1, 6, "b" * 64),
    ]
    assert parsed.failed_seeds == (8,) and parsed.last_failure == "generator_failed"
    assert parsed.cloud_calls == ({"seed": 5, "n": 2, "status": "finished"},)


def test_a_progress_document_holds_as_many_seeds_as_a_job_holds_candidates() -> None:
    # Decision 278: the progress bound follows the job's candidate bound, not a smaller one.
    failed = list(range(100, 100 + MAX_CANDIDATES_PER_JOB))
    stored = json.loads(json.dumps(progress(failed_seeds=failed)))
    assert parse_progress(stored).failed_seeds == tuple(failed)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(extra=1),
        lambda d: d.pop("cloud_calls"),
        lambda d: d.update(candidates="x"),
        lambda d: d.update(failed_seeds=[-1]),
        lambda d: d.update(failed_seeds=[True]),
        lambda d: d.update(failed_seeds=[5]),
        lambda d: d.update(last_failure="Bad Cause"),
        lambda d: d.update(last_failure=3),
        lambda d: d["candidates"][1].update(index=0),
        lambda d: d["candidates"][1].update(index=True),
        lambda d: d["candidates"][0].update(seed=6),
        lambda d: d["candidates"][0].update(sha256="A" * 64),
        lambda d: d["candidates"][0].update(sha256="a" * 63),
        lambda d: d["candidates"][0].pop("sha256"),
        lambda d: d["cloud_calls"][0].update(status="done"),
        lambda d: d["cloud_calls"][0].update(n=0),
        lambda d: d["cloud_calls"][0].update(n=True),
        lambda d: d["cloud_calls"][0].update(seed=-2),
        lambda d: d["cloud_calls"].append("x"),
        lambda d: d.update(failed_seeds=list(range(100, 100 + MAX_CANDIDATES_PER_JOB + 1))),
    ],
)
def test_a_malformed_progress_document_is_refused(mutation: Any) -> None:
    stored = json.loads(json.dumps(progress()))
    mutation(stored)
    refused(lambda: parse_progress(stored), PROGRESS_UNREADABLE)


@pytest.mark.parametrize("value", [None, [], "x", 3])
def test_a_progress_value_that_is_not_an_object_is_refused(value: object) -> None:
    refused(lambda: parse_progress(value), PROGRESS_UNREADABLE)


# seed reduction (decision 246 a)


def oracle(calls: list[tuple[int, int]], covered: set[int]) -> list[int]:
    return [seed + k for seed, count in calls for k in range(count) if seed + k not in covered]


def expand(runs: tuple[tuple[int, int], ...]) -> list[int]:
    return [seed + k for seed, count in runs for k in range(count)]


def test_only_the_missing_seeds_of_the_plan_remain() -> None:
    runs = remaining_ranges([(10, 4)], {10, 11})
    assert runs == ((12, 2),)
    assert remaining_ranges([(10, 4)], {11}) == ((10, 1), (12, 2))
    assert remaining_ranges([(10, 4)], set(range(10, 14))) == ()
    assert remaining_ranges([(10, 4)], set()) == ((10, 4),)


def test_a_run_never_crosses_a_planned_call() -> None:
    # Two planned calls with adjacent seeds stay two runs: the per-call max_n holds.
    assert remaining_ranges([(0, 2), (2, 2)], set()) == ((0, 2), (2, 2))


@st.composite
def plans(draw: st.DrawFn) -> tuple[list[tuple[int, int]], set[int]]:
    calls: list[tuple[int, int]] = []
    cursor = draw(st.integers(0, 50))
    for _ in range(draw(st.integers(0, 5))):
        count = draw(st.integers(1, 6))
        calls.append((cursor, count))
        cursor += count + draw(st.integers(0, 3))
    pool = [seed + k for seed, count in calls for k in range(count)] + [999, 1_000]
    covered = set(draw(st.lists(st.sampled_from(pool), unique=True))) if pool else set()
    return calls, covered


@given(plans())
def test_remaining_ranges_equal_the_per_seed_set_difference(case: Any) -> None:
    calls, covered = case
    runs = remaining_ranges(calls, covered)
    assert expand(runs) == oracle(calls, covered)
    assert all(count >= 1 for _, count in runs)
    for seed, count in runs:
        owners = [c for c in calls if c[0] <= seed and seed + count <= c[0] + c[1]]
        assert len(owners) == 1


@given(plans())
def test_a_covered_seed_is_never_requested_again(case: Any) -> None:
    calls, covered = case
    assert not set(expand(remaining_ranges(calls, covered))) & covered
