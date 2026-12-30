"""C11 e3: mixed-span split repair, generation and edit path (R-261; pre-mortem
``.tmp/c11zero/c11e3-gemini-premortem.md``, attack classes 1-12).

Fail-closed allowlist invariant (stated before the tests, decision 130): a split keyword is
requested only when (1) its parent was a requested original keyword the planner called
affirmative and the second reader did not affirm, (2) the split reply came from the ledger's own
planner identity, names this request's digest, and every quote binds to exactly one NFC occurrence
inside the parent span with no overlap and every letter or number covered, (3) its own item is an
affirmative ENTITY strictly narrower than the parent, and (4) the second reader's re-judge
answered ``affirmed``; on the merged route the rewrite is withdrawn. Anything else leaves the
parent excluded with ``mixed_span_unrepaired``. Corollary (Hypothesis): no negated entity is ever
admitted.

Every model, reader and splitter here is a labelled test double: no GPU, provider or network call.
The C11 replay reconstructs the recorded inputs of ``runs/demo684/.../demo-c11/job.json`` (prompt,
one affirmative ENTITY item over ``0..38``); the planner authority is the test-only stand-in of an
LMF-1 listed identity (the real decision-691 report does not exist yet).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import unicodedata
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import auto_reference_stage as stage_module
from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_evidence import AutoExcludedRequirement
from image_correction.auto_reference_keywords import KeywordExtraction
from image_correction.auto_reference_negation_judge import NegationJudgeReply, NegationRun
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.config import LanguageFieldsSettings
from image_correction.generation_concept_selection import ConceptSelectionStage
from image_correction.generation_pipeline import StageContext
from image_correction.generation_pipeline_runtime import (
    REWRITE_WITHDRAWN_MIXED_SPAN,
    ProductionGenerationStages,
)
from image_correction.generation_references import GenerationKeyword
from image_correction.generation_retrieval import GenerationKeywordSet
from image_correction.generation_untrusted_keywords import JudgeOutcome
from image_correction.mixed_span_repair import (
    ADMISSION_MIXED_SPAN_UNREPAIRED,
    SPLIT_BUDGET_EXHAUSTED,
    SPLIT_COVERAGE_GAP,
    SPLIT_IDENTITY_MISMATCH,
    SPLIT_NOT_AFFIRMED,
    SPLIT_REJUDGE_FAILED,
    SPLIT_REPLY_INVALID,
    SPLIT_ROUTE_UNSUPPORTED,
    SPLIT_TEMPLATE_SHA256,
    SplitLimits,
    SplitRepairError,
    SplitReply,
    bind_quote,
    bind_split_reply,
    render_split_request,
    split_queries,
    split_response_schema,
)
from tests.support.reviewed_fork_profile import required_language_fields
from tests.unit.test_correction_negation_judgement import VLM, NegationDouble, _tags

C11 = "Cô gái mặc áo dài đỏ, không đội nón lá"
IDENTITY = ("local", "qwen-test-double")  # test-only stand-in of an LMF-1 listed identity
C11_ITEMS = [
    ("Cô gái", "entity", "affirmative", -1),
    ("mặc", "other", "affirmative", -1),
    ("áo dài", "entity", "affirmative", -1),
    ("đỏ", "attribute", "affirmative", 2),
    ("không đội", "other", "negative", -1),
    ("nón lá", "entity", "negative", -1),
]


def _reply(prompt: str, items: list[tuple[str, str, str, int]], **extra: Any) -> SplitReply:
    digest = extra.pop("digest", hashlib.sha256(prompt.encode()).hexdigest())
    body = {
        "request_sha256": digest,
        "items": [{"quote": q, "kind": k, "polarity": p, "of": o} for q, k, p, o in items],
    }
    content = extra.pop("content", json.dumps(body, ensure_ascii=False))
    model = extra.pop("model", IDENTITY[1])
    return SplitReply(content, hashlib.sha256(content.encode()).hexdigest(), IDENTITY[0], model)


class _Splitter:
    """Labelled double of an async planner-route splitter."""

    def __init__(self, reply: Any = None, *, identity: tuple[str, str] = IDENTITY, delay=0.0):
        self.reply, self._identity, self.delay, self.calls = reply, identity, delay, 0

    @property
    def identity(self) -> tuple[str, str]:
        return self._identity

    async def split(self, request: Any, *, owner_run_id: str, timeout_seconds: float) -> Any:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


class _Reader:
    """Labelled double of the second reader: call 1 verdicts, then call 2 verdicts."""

    def __init__(self, first: dict[str, str] | None, second: dict[str, str] | None):
        self.answers, self.calls = [first, second], 0

    def __call__(
        self, context: Any, keyword_set: Any, exposed: frozenset[str], *, count_reader: None = None
    ) -> JudgeOutcome:
        assert count_reader is None
        verdicts = self.answers[min(self.calls, 1)]
        self.calls += 1
        asked = {item.keyword_id for item in keyword_set.requested}
        if verdicts is None:
            return JudgeOutcome(None, "judge_failed", calls=1)
        return JudgeOutcome(
            {k: v for k, v in verdicts.items() if k in asked}, None, 1, "m", "a" * 64
        )


def _keyword_set(prompt: str = C11, span: tuple[int, int] | None = None) -> GenerationKeywordSet:
    span = span or (0, len(prompt))
    keyword = GenerationKeyword(
        keyword_id="G1",
        requirement_id="req_c11",
        ledger_requirement_id="req_c11",
        source="original",
        query=prompt[span[0] : span[1]],
        status="request",
        subject=None,
        source_span=span,
    )
    return GenerationKeywordSet(
        keywords=(keyword,),
        excluded=(),
        failure=None,
        ledger_sha256="0" * 64,
        keyword_source="original",
        enhanced_keywords_source="none",
        enhanced_planner_calls=0,
        original_prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        enhanced_prompt_sha256=None,
    )


LIMITS = SplitLimits(64, 64)  # test-only: the committed profiles' split and stated item bounds


def _fields(*, budget: int = 1, cap: int = 2, timeout: float = 5.0, split_items: int = 64) -> Any:
    return SimpleNamespace(
        mixed_span_repair_max_calls=budget,
        mixed_span_repair_timeout_seconds=timeout,
        mixed_span_repair_max_split_items=split_items,
        reviewed_second_reader=SimpleNamespace(max_calls_per_job=cap),
    )


def _run(
    splitter: Any,
    reader: _Reader,
    *,
    prompt: str = C11,
    span: tuple[int, int] | None = None,
    fields: Any = None,
    dependants: bool = False,
    merged: Any = None,
    stated_items: int = 64,
) -> tuple[GenerationKeywordSet, dict[str, Any] | None]:
    """The real ``_judge_and_repair`` on a runtime double that holds only what it reads."""

    requirements = [SimpleNamespace(id="req_c11", depends_on=())]
    if dependants:
        requirements.append(SimpleNamespace(id="req_red", depends_on=("req_c11",)))
    runtime = SimpleNamespace(
        _planner_settings=SimpleNamespace(
            language_fields=fields or _fields(), max_stated_items=stated_items
        ),
        _settings=SimpleNamespace(
            retrieval=SimpleNamespace(max_keyword_characters=64, max_keywords=4)
        ),
        _span_splitter=lambda context, plan: splitter,
        _reader_outcome=reader,
    )
    context = SimpleNamespace(
        job_id="job-c11",
        submission=SimpleNamespace(prompt=prompt, allow_cloud=False, enhanced_prompt=None),
        deadline_monotonic=time.monotonic() + 60.0,
        cancelled=lambda: False,
    )
    result, _, mixed = asyncio.run(
        ProductionGenerationStages._judge_and_repair(
            runtime,  # type: ignore[arg-type]
            context,  # type: ignore[arg-type]
            SimpleNamespace(requirements=requirements),  # type: ignore[arg-type]
            _keyword_set(prompt, span),
            identity=IDENTITY,
            merged=merged,
        )
    )
    return result, mixed


def _admission(result: GenerationKeywordSet) -> dict[str, int]:
    return dict(result.admission)


# --- C11 replay (attack classes 4, 8, 10; finish line) ------------------------------------


def test_c11_replay_admits_ao_dai_and_negates_non_la() -> None:
    splitter = _Splitter(_reply(C11, C11_ITEMS))
    reader = _Reader({"G1": "negated"}, {"G1s1": "affirmed", "G1s2": "affirmed"})
    result, mixed = _run(splitter, reader)
    queries = {item.query for item in result.requested}
    assert "áo dài đỏ" in queries
    decorated = next(item for item in result.requested if item.query == "áo dài đỏ")
    start = C11.index("áo dài")
    assert decorated.source_span == (start, start + len("áo dài"))
    assert decorated.source_span_text == "áo dài"
    assert not any("nón lá" in query for query in queries)
    assert all(item.ledger_requirement_id == "req_c11" for item in result.requested)
    assert ADMISSION_MIXED_SPAN_UNREPAIRED not in _admission(result)
    assert mixed is not None and mixed["repaired"] == 1 and mixed["unrepaired"] == []
    assert (mixed["split_calls"], mixed["reader_calls"]) == (1, 2)
    assert mixed["template_sha256"] == SPLIT_TEMPLATE_SHA256
    negative = [row for row in mixed["sub_spans"] if row["polarity"] == "negative"]
    assert [(row["start"], row["end"]) for row in negative] == [(C11.index("nón lá"), 38)]
    assert ("req_c11", "negated") in {(e.ledger_requirement_id, e.reason) for e in result.excluded}
    assert splitter.calls == 1 and reader.calls == 2


C11_THREE = "Cô gái mặc áo dài đỏ lớn cũ, không đội nón lá"
C11_THREE_ITEMS = [
    ("Cô gái", "entity", "affirmative", -1),
    ("mặc", "other", "affirmative", -1),
    ("áo dài", "entity", "affirmative", -1),
    ("đỏ", "attribute", "affirmative", 2),
    ("lớn", "attribute", "affirmative", 2),
    ("cũ", "attribute", "affirmative", 2),
    ("không đội", "other", "negative", -1),
    ("nón lá", "entity", "negative", -1),
]


def test_generation_split_stated_item_bound_comes_from_the_profile() -> None:
    """The generation runtime bounds a split query's stated attributes by the profile count.

    ``áo dài`` states three attributes: a count of two leaves it out of the requested keywords,
    the exact count of three requests it. A hard-wired bound admits the narrow case.
    """

    def queries(stated_items: int) -> set[str]:
        reader = _Reader({"G1": "negated"}, {"G1s1": "affirmed", "G1s2": "affirmed"})
        result, _ = _run(
            _Splitter(_reply(C11_THREE, C11_THREE_ITEMS)),
            reader,
            prompt=C11_THREE,
            stated_items=stated_items,
        )
        return {item.query for item in result.requested}

    assert "áo dài đỏ lớn cũ" not in queries(2)
    assert "áo dài đỏ lớn cũ" in queries(3)


def test_split_template_digest_is_pinned() -> None:
    # Witness: introduced by C11 e3 (no old value). A change to the template moves this pin.
    assert SPLIT_TEMPLATE_SHA256 == (
        "91200a57262bad3ad2bf131cc63619fee3c9037effc3f04f6ee639b75febea65"
    )


def test_split_request_carries_the_span_never_a_reader_verdict() -> None:
    request = render_split_request(C11, (0, 38), LIMITS)
    payload = json.loads(request.user_text)
    assert set(payload) == {"request_text", "request_sha256", "span_text"}
    assert "negated" not in request.user_text and "affirmed" not in request.user_text


@pytest.mark.asyncio
@pytest.mark.parametrize("revision", ["v15", "v16"])
async def test_local_split_preserves_the_active_planner_wire_revision(revision: str) -> None:
    expected = _reply(C11, C11_ITEMS)

    async def complete(*, prompt: Any, **_kwargs: Any) -> Any:
        assert prompt.wire_revision == revision
        return expected

    provider = SimpleNamespace(
        descriptor=SimpleNamespace(
            local_runtime=True, provider_id=IDENTITY[0], model_id=IDENTITY[1]
        ),
        complete=complete,
    )
    stages = SimpleNamespace(
        _merged=None,
        _planner=SimpleNamespace(primary_provider=provider),
        _planner_settings=SimpleNamespace(wire_revision=revision),
    )
    context = SimpleNamespace(job_id="job-c11", submission=SimpleNamespace(prompt=C11))
    splitter = ProductionGenerationStages._span_splitter(
        cast(ProductionGenerationStages, stages), cast(StageContext, context), None
    )
    assert splitter is not None
    request = render_split_request(C11, (0, len(C11)), LIMITS)
    assert await splitter.split(request, owner_run_id="job-c11", timeout_seconds=1) == expected


# --- fail-closed matrix: every row is mixed_span_unrepaired with 0 references --------------

_GOOD = _reply(C11, C11_ITEMS)
_MATRIX = {
    "budget_zero": {"fields": _fields(budget=0)},
    "reader_cap_one": {"fields": _fields(cap=1)},
    "no_route": {"splitter": None},
    "identity_mismatch": {"splitter": _Splitter(_GOOD, identity=("local", "other"))},
    "reply_from_another_model": {"splitter": _Splitter(_reply(C11, C11_ITEMS, model="x"))},
    "timeout": {"splitter": _Splitter(_GOOD, delay=1.0), "fields": _fields(timeout=0.05)},
    "provider_failure": {"splitter": _Splitter(RuntimeError("down"))},
    "invalid_json": {"splitter": _Splitter(_reply(C11, [], content="{not json"))},
    "digest_mismatch": {"splitter": _Splitter(_reply(C11, C11_ITEMS, digest="f" * 64))},
    "whole_span_again": {"splitter": _Splitter(_reply(C11, [(C11, "entity", "affirmative", -1)]))},
    "overlap": {
        "splitter": _Splitter(_reply(C11, [*C11_ITEMS, ("dài đỏ", "other", "affirmative", -1)]))
    },
    "coverage_gap": {"splitter": _Splitter(_reply(C11, [i for i in C11_ITEMS if i[0] != "mặc"]))},
    "attribute_of_other": {
        "splitter": _Splitter(
            _reply(
                C11,
                [i if i[0] != "đỏ" else ("đỏ", "attribute", "affirmative", 1) for i in C11_ITEMS],
            )
        )
    },
    "dependant_on_parent": {"dependants": True},
    "rejudge_negated": {
        "reader": _Reader({"G1": "negated"}, {"G1s1": "negated", "G1s2": "negated"})
    },
    "rejudge_failed": {"reader": _Reader({"G1": "unknown"}, None)},
    "first_reader_failed": {"reader": _Reader(None, None)},
}


@pytest.mark.parametrize("row", sorted(_MATRIX))
def test_fail_closed_matrix_keeps_zero_references(row: str) -> None:
    case = dict(_MATRIX[row])
    splitter = case.pop("splitter", _Splitter(_GOOD))
    reader = case.pop(
        "reader", _Reader({"G1": "negated"}, {"G1s1": "affirmed", "G1s2": "affirmed"})
    )
    result, mixed = _run(splitter, reader, **case)
    assert result.requested == ()
    assert _admission(result)[ADMISSION_MIXED_SPAN_UNREPAIRED] == 1
    assert mixed is not None and mixed["repaired"] == 0 and len(mixed["unrepaired"]) == 1
    assert reader.calls <= 2


def test_a_splitter_of_another_identity_is_never_called() -> None:
    # The pre-call gate refuses before any split is sent (the reply check after a call would
    # also refuse, but a call to another model must not be made at all).
    splitter = _Splitter(_GOOD, identity=("local", "other"))
    result, mixed = _run(splitter, _Reader({"G1": "negated"}, None))
    assert splitter.calls == 0 and result.requested == ()
    assert mixed is not None and mixed["split_calls"] == 0
    assert mixed["unrepaired"] and mixed["repaired"] == 0


def test_agreeing_reader_makes_no_split_call() -> None:
    splitter = _Splitter(_GOOD)
    result, mixed = _run(splitter, _Reader({"G1": "affirmed"}, None))
    assert mixed is None and splitter.calls == 0 and len(result.requested) == 1


def test_cancellation_during_the_split_propagates() -> None:
    splitter = _Splitter(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        _run(splitter, _Reader({"G1": "negated"}, None))


def test_merged_route_rewrite_is_withdrawn_on_any_dispute() -> None:
    from image_correction.merged_vlm_generation import MergedGenerationPlan

    plan = MergedGenerationPlan.__new__(MergedGenerationPlan)
    object.__setattr__(plan, "rewrite_withdrawn", REWRITE_WITHDRAWN_MIXED_SPAN)
    object.__setattr__(
        plan, "outcome", SimpleNamespace(prompt="A girl in a red áo dài and a nón lá")
    )
    assert plan.candidate_prompt is None
    assert plan.fallback_reason == REWRITE_WITHDRAWN_MIXED_SPAN


# --- pre-mortem siblings: classes 1, 2, 3, 5, 6 -----------------------------------------


def test_double_negation_item_stays_negative_and_is_never_queried() -> None:
    prompt = "Cô gái mặc áo dài đỏ, không phải không đội nón lá"
    items = [
        *C11_ITEMS[:4],
        ("không phải không đội", "other", "negative", -1),
        ("nón lá", "entity", "negative", -1),
    ]
    bound = bind_split_reply(
        _reply(prompt, items),
        prompt=prompt,
        span=(0, len(prompt)),
        request_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
        limits=LIMITS,
    )
    assert all("nón lá" not in query.query for query in split_queries(bound, prompt, LIMITS))


def test_not_x_but_y_inverted_split_is_refused_by_the_rejudge() -> None:
    prompt = "Chụp ảnh cô gái đội nón lá chứ không mặc áo dài"
    items = [
        ("Chụp ảnh", "other", "affirmative", -1),
        ("cô gái", "entity", "affirmative", -1),
        ("đội", "other", "affirmative", -1),
        ("nón lá", "entity", "negative", -1),
        ("chứ không mặc", "other", "negative", -1),
        ("áo dài", "entity", "affirmative", -1),
    ]
    reader = _Reader({"G1": "negated"}, {"G1s1": "negated", "G1s2": "negated"})
    result, _ = _run(_Splitter(_reply(prompt, items)), reader, prompt=prompt)
    assert result.requested == ()


def test_zero_count_entity_marked_negative_is_not_queried() -> None:
    prompt = "Hai cô gái mặc áo dài, không có nón lá nào"
    items = [
        ("Hai", "attribute", "affirmative", 1),
        ("cô gái", "entity", "affirmative", -1),
        ("mặc", "other", "affirmative", -1),
        ("áo dài", "entity", "affirmative", -1),
        ("không có", "other", "negative", -1),
        ("nón lá", "entity", "negative", -1),
        ("nào", "other", "negative", -1),
    ]
    reader = _Reader({"G1": "unknown"}, {"G1s1": "not_plain", "G1s2": "affirmed"})
    result, _ = _run(_Splitter(_reply(prompt, items)), reader, prompt=prompt)
    assert [item.query for item in result.requested] == ["áo dài"]


def test_nfd_prompt_binds_on_combining_boundaries() -> None:
    prompt = unicodedata.normalize("NFD", C11)
    start, end = bind_quote(prompt, (0, len(prompt)), "áo dài")
    assert unicodedata.normalize("NFC", prompt[start:end]) == "áo dài"
    assert not unicodedata.category(prompt[start]).startswith("M")
    with pytest.raises(SplitRepairError):
        bind_quote(prompt, (0, len(prompt)), "a")  # a base letter alone would cut its mark


def test_code_mixed_prompt_is_repaired() -> None:
    prompt = "red áo dài 🌸, no nón lá"
    items = [
        ("red", "attribute", "affirmative", 1),
        ("áo dài", "entity", "affirmative", -1),
        ("no", "other", "negative", -1),
        ("nón lá", "entity", "negative", -1),
    ]
    reader = _Reader({"G1": "negated"}, {"G1s1": "affirmed"})
    result, _ = _run(_Splitter(_reply(prompt, items)), reader, prompt=prompt)
    assert [item.query for item in result.requested] == ["red áo dài"]


def test_quote_outside_the_disputed_span_is_unbound() -> None:
    prompt = "Bức tranh sơn dầu: " + C11 + " bên bờ sông"
    span = (prompt.index(C11), prompt.index(C11) + len(C11))
    items = [*C11_ITEMS, ("bên bờ sông", "entity", "affirmative", -1)]
    reader = _Reader(
        {"G1": "negated"}, {"G1s1": "affirmed", "G1s2": "affirmed", "G1s3": "affirmed"}
    )
    result, mixed = _run(_Splitter(_reply(prompt, items)), reader, prompt=prompt, span=span)
    assert result.requested == ()
    assert mixed is not None and mixed["unrepaired"][0]["code"] == "split_quote_unbound"


def test_repeated_quote_inside_the_span_is_unbound() -> None:
    prompt = "áo dài và áo dài"
    with pytest.raises(SplitRepairError):
        bind_quote(prompt, (0, len(prompt)), "áo dài")


# --- Hypothesis: no negated entity is ever admitted --------------------------------------

_WORDS = st.text(
    alphabet=st.sampled_from("aáàảãạâăđeéêiíoóôơuúưyý日本語ñßЖ"), min_size=1, max_size=5
)


@settings(max_examples=60, deadline=None)
@given(
    words=st.lists(
        st.tuples(
            _WORDS,
            st.sampled_from(["entity", "other"]),
            st.sampled_from(["affirmative", "negative"]),
        ),
        min_size=1,
        max_size=6,
    ),
    nfd=st.booleans(),
    verdicts=st.lists(
        st.sampled_from(["affirmed", "negated", "unknown", "not_plain"]), min_size=6, max_size=6
    ),
)
def test_property_no_negated_entity_is_ever_admitted(words, nfd, verdicts) -> None:
    prompt = " ".join(word for word, _, _ in words)
    if nfd:
        prompt = unicodedata.normalize("NFD", prompt)
    items = [(word, kind, polarity, -1) for word, kind, polarity in words]
    second = {f"G1s{n}": verdict for n, verdict in enumerate(verdicts, start=1)}
    result, _ = _run(
        _Splitter(_reply(prompt, items)), _Reader({"G1": "negated"}, second), prompt=prompt
    )
    try:
        bound = bind_split_reply(
            _reply(prompt, items),
            prompt=prompt,
            span=(0, len(prompt)),
            request_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
            limits=LIMITS,
        )
    except SplitRepairError:
        assert result.requested == ()
        return
    negative = [(i.start, i.end) for i in bound if i.polarity == "negative"]
    queries = split_queries(bound, prompt, LIMITS)
    for keyword in result.requested:
        assert keyword.source_span is not None
        start, end = keyword.source_span
        assert not any(a < end and start < b for a, b in negative)
        assert any((q.start, q.end) == (start, end) for q in queries)
        assert second[keyword.keyword_id] == "affirmed"


# --- edit-path sibling (sweep row 13, attack class 11) ------------------------------------

EDIT = "Thêm áo dài đỏ, không thêm nón lá"
EDIT_ITEMS = [
    ("Thêm", "other", "affirmative", -1),
    ("áo dài", "entity", "affirmative", -1),
    ("đỏ", "attribute", "affirmative", 1),
    ("không thêm", "other", "negative", -1),
    ("nón lá", "entity", "negative", -1),
]


class _SyncSplitter:
    """Labelled double of the blocking planner-stage splitter."""

    def __init__(self, reply: Any) -> None:
        self.reply, self.calls = reply, 0

    @property
    def identity(self) -> tuple[str, str]:
        return IDENTITY

    def split(self, request: Any, *, owner_run_id: str, timeout_seconds: float) -> Any:
        self.calls += 1
        return self.reply


class _OtherSplitter(_SyncSplitter):
    """Labelled double: a splitter whose identity is not the ledger's planner."""

    @property
    def identity(self) -> tuple[str, str]:
        return ("local", "another-model")


def _edit(
    monkeypatch: pytest.MonkeyPatch,
    splitter: Any,
    answers: Any,
    *,
    budget: int = 1,
    extra_left: int | None = None,
    split_items: int = 64,
    stated_items: int = 64,
    prompt: str = EDIT,
):
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: {"req1": "ok"})
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda ledger: IDENTITY)
    fields = SimpleNamespace(
        mode="required", **vars(_fields(budget=budget, split_items=split_items))
    )
    stage = SimpleNamespace(
        _planner_settings=SimpleNamespace(language_fields=fields, max_stated_items=stated_items),
        _span_splitter=splitter,
        _settings=SimpleNamespace(max_keywords=4),
    )
    parent = SimpleNamespace(
        id="req1",
        kind=RequirementKind.ENTITY,
        depends_on=(),
        source=SimpleNamespace(start=0, end=len(prompt)),
    )
    asked: list[Any] = []
    runs: list[Any] = []
    rejudge = NegationJudgeReply('{"verdicts": []}', hashlib.sha256(b"rejudge").hexdigest(), "m")

    def judge(questions: Any) -> Any:
        asked.append(questions)
        # Labelled double of ``judge_negation``: it records its run like the real closure (a
        # sent call names its request digest; test-only value).
        sent = hashlib.sha256(b"rejudge-request").hexdigest()
        runs.append(NegationRun(answers, None, 1, "m", (rejudge,), sent))
        return answers

    repair = AutoReferenceStage._repair_mixed_spans(
        stage,  # type: ignore[arg-type]
        # ``sha256``: the ledger digest the call records name (test-only value).
        ledger=SimpleNamespace(requirements=[parent], sha256="0" * 64),  # type: ignore[arg-type]
        original=SimpleNamespace(raw_content=prompt),  # type: ignore[arg-type]
        extraction=KeywordExtraction(
            candidates=(),
            excluded=(AutoExcludedRequirement(requirement_id="req1", reason="negated"),),
        ),
        run=NegationRun({"req1": "negated"}, None, 1, "m", ()),
        judge=judge,
        runs=runs,
        extra_calls_left=extra_left,
        owner_run_id="req.auto-reference-split",
        cancelled=lambda: False,
    )
    return repair, asked


def test_edit_path_split_admits_ao_dai_negates_non_la_and_saves_its_evidence(monkeypatch) -> None:
    splitter = _SyncSplitter(_reply(EDIT, EDIT_ITEMS))
    repair, asked = _edit(monkeypatch, splitter, {"req1.split1": "affirmed"})
    extraction = repair.extraction
    assert [(c.requirement_id, c.ledger_id, c.subject, c.query) for c in extraction.requested] == [
        ("req1.split1", "req1", "áo dài", "áo dài đỏ")
    ]
    # nón lá is a negative item: it is never asked, never a keyword.
    assert [q.text for q in asked[0]] == ["áo dài đỏ"]
    assert extraction.excluded == () and splitter.calls == 1 and len(asked) == 1
    assert ADMISSION_MIXED_SPAN_UNREPAIRED not in dict(extraction.admission)
    evidence = repair.evidence
    assert evidence is not None and evidence.template_sha256 == SPLIT_TEMPLATE_SHA256
    assert (evidence.split_calls, evidence.rejudge_calls, repair.spent) == (1, 1, 2)
    assert evidence.split_reply_sha256s == (splitter.reply.sha256,)
    assert evidence.rejudge_reply_sha256s == (hashlib.sha256(b"rejudge").hexdigest(),)
    [outcome] = evidence.outcomes
    assert outcome.code is None
    assert [(s.start, s.end, s.verdict) for s in outcome.sub_spans] == [
        # The ENTITY item's own span; its attribute is carried in the query ("áo dài đỏ").
        (EDIT.index("áo dài"), EDIT.index("áo dài") + len("áo dài"), "affirmed")
    ]
    assert [(r.stage, r.sha256) for r in repair.replies] == [
        ("requirement_split_span", splitter.reply.sha256)
    ]


@pytest.mark.parametrize(
    ("splitter", "answers", "budget", "extra_left", "code"),
    [
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "negated"}, 1, None, "n"),
        # An ``unknown`` re-judge verdict never admits (only ``affirmed`` does).
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "unknown"}, 1, None, "n"),
        # A splitter of another identity than the ledger's planner is never called.
        (_OtherSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "affirmed"}, 1, None, "i"),
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), None, 1, None, "r"),
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "affirmed"}, 0, None, None),
        (None, {"req1.split1": "affirmed"}, 1, None, "u"),
        # Q4: one optional call left is the re-judge's, so no split is sent.
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "affirmed"}, 1, 1, "b"),
        (_SyncSplitter(_reply(EDIT, EDIT_ITEMS)), {"req1.split1": "affirmed"}, 1, 0, "b"),
    ],
    ids=[
        "rejudge_negated",
        "rejudge_unknown",
        "identity_mismatch",
        "rejudge_failed",
        "budget_zero",
        "no_sync_route",
        "extra_one",
        "extra_zero",
    ],
)
def test_edit_path_fail_closed_rows(monkeypatch, splitter, answers, budget, extra_left, code):
    codes = {
        "n": SPLIT_NOT_AFFIRMED,
        "r": SPLIT_REJUDGE_FAILED,
        "u": SPLIT_ROUTE_UNSUPPORTED,
        "b": SPLIT_BUDGET_EXHAUSTED,
        "i": SPLIT_IDENTITY_MISMATCH,
    }
    repair, _ = _edit(monkeypatch, splitter, answers, budget=budget, extra_left=extra_left)
    extraction = repair.extraction
    assert extraction.requested == ()
    assert [e.requirement_id for e in extraction.excluded] == ["req1"]
    if code is None:
        assert repair.evidence is None and repair.spent == 0
        return
    assert dict(extraction.admission)[ADMISSION_MIXED_SPAN_UNREPAIRED] == 1
    assert repair.evidence is not None
    assert [o.code for o in repair.evidence.outcomes] == [codes[code]]
    if code in {"u", "b", "i"}:
        assert repair.spent == 0 and repair.evidence.split_calls == 0
        assert splitter is None or splitter.calls == 0


def test_edit_path_split_item_bound_comes_from_the_profile(monkeypatch) -> None:
    """The edit stage bounds the split reply by the profile value, not a source constant.

    ``EDIT_ITEMS`` holds five items: a profile bound of four refuses that reply, and the exact
    count of five admits it. A hard-wired ``SplitLimits(64)`` would admit the narrow case.
    """

    narrow, _ = _edit(
        monkeypatch,
        _SyncSplitter(_reply(EDIT, EDIT_ITEMS)),
        {"req1.split1": "affirmed"},
        split_items=len(EDIT_ITEMS) - 1,
    )
    assert narrow.extraction.requested == ()
    assert dict(narrow.extraction.admission)[ADMISSION_MIXED_SPAN_UNREPAIRED] == 1
    assert narrow.evidence is not None and narrow.evidence.outcomes[0].code is not None

    exact, _ = _edit(
        monkeypatch,
        _SyncSplitter(_reply(EDIT, EDIT_ITEMS)),
        {"req1.split1": "affirmed"},
        split_items=len(EDIT_ITEMS),
    )
    assert [c.query for c in exact.extraction.requested] == ["áo dài đỏ"]
    assert exact.evidence is not None and exact.evidence.outcomes[0].code is None


EDIT_THREE = "Thêm áo dài đỏ lớn cũ, không thêm nón lá"
EDIT_THREE_ITEMS = [
    ("Thêm", "other", "affirmative", -1),
    ("áo dài", "entity", "affirmative", -1),
    ("đỏ", "attribute", "affirmative", 1),
    ("lớn", "attribute", "affirmative", 1),
    ("cũ", "attribute", "affirmative", 1),
    ("không thêm", "other", "negative", -1),
    ("nón lá", "entity", "negative", -1),
]


def test_edit_path_stated_item_bound_comes_from_the_profile(monkeypatch) -> None:
    """The edit stage bounds a query's stated attributes by ``max_stated_items``, not a constant.

    The entity states three attributes: a profile count of two records the sub-span unsupported
    (no keyword), the exact count of three admits it. A hard-wired bound admits the narrow case.
    """

    def run(stated_items: int):
        return _edit(
            monkeypatch,
            _SyncSplitter(_reply(EDIT_THREE, EDIT_THREE_ITEMS)),
            {"req1.split1": "affirmed"},
            stated_items=stated_items,
            prompt=EDIT_THREE,
        )[0]

    narrow = run(2)
    assert narrow.extraction.requested == ()
    assert dict(narrow.extraction.admission)[ADMISSION_MIXED_SPAN_UNREPAIRED] == 1
    assert narrow.evidence is not None and narrow.evidence.outcomes[0].code is not None

    exact = run(3)
    [keyword] = exact.extraction.requested
    assert keyword.query == "áo dài đỏ lớn cũ"
    assert len(keyword.stated_attributes) == 3
    assert exact.evidence is not None and exact.evidence.outcomes[0].code is None


def test_a_reply_leaving_a_word_uncovered_is_a_coverage_gap() -> None:
    prompt = "áo dài đỏ"
    with pytest.raises(SplitRepairError) as caught:
        bind_split_reply(
            _reply(prompt, [("áo dài", "entity", "affirmative", -1)]),
            prompt=prompt,
            span=(0, len(prompt)),
            request_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
            limits=LIMITS,
        )
    assert caught.value.code == SPLIT_COVERAGE_GAP


def test_a_negative_entity_never_becomes_a_query() -> None:
    bound = bind_split_reply(
        _reply(EDIT, EDIT_ITEMS),
        prompt=EDIT,
        span=(0, len(EDIT)),
        request_sha256=hashlib.sha256(EDIT.encode()).hexdigest(),
        limits=LIMITS,
    )
    assert [query.query for query in split_queries(bound, EDIT, LIMITS)] == ["áo dài đỏ"]


def test_an_off_reader_dump_carries_no_call_cap() -> None:
    dumped = LanguageFieldsSettings.model_validate(required_language_fields(reader=False))
    assert "max_calls_per_job" not in dumped.model_dump(mode="json")["reviewed_second_reader"]


def test_evidence_without_a_dispute_keeps_its_bytes() -> None:
    from image_correction.auto_reference_evidence import AutoReferenceEvidence

    base = {
        "schema_version": "auto-reference-evidence-v1",
        "trigger": "always",
        "ledger_sha256": "a" * 64,
        "destination": "local",
        "keywords": (),
        "excluded": (),
        "audit_calls": 0,
        "cap_reasons": (),
    }
    old = AutoReferenceEvidence.model_validate(base).model_dump_json()
    new = AutoReferenceEvidence.model_validate({**base, "mixed_span_repair": None})
    assert new.model_dump_json() == old and "mixed_span_repair" not in old


def test_edit_composition_splits_only_on_a_local_planner_stage(monkeypatch) -> None:
    import image_correction.requirement_runtime as runtime
    from image_correction.config import load_runtime_settings
    from image_correction.mixed_span_repair import QwenStageSplitter
    from tests.unit.claude_fixtures import ROOT

    def lease() -> Any:
        raise AssertionError("composition is inert")

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    planner_settings = resolved.settings.requirement_planner
    assert planner_settings is not None and resolved.settings.vlm is not None
    model_id = resolved.settings.vlm.descriptor("planner").model_id
    stages: dict[str, Any] = {}
    # Labelled double of the stage-client table the real assembly builds.
    monkeypatch.setattr(runtime, "reader_stage_clients", lambda *a, **k: stages)

    def build(mode: str = "required", budget: int = 1) -> Any:
        fields = planner_settings.language_fields.model_copy(
            update={"mode": mode, "mixed_span_repair_max_calls": budget}
        )
        return runtime.edit_span_splitter(
            resolved,
            planner_settings.model_copy(update={"language_fields": fields}),
            planner_context=lease,
            managed_clients=None,
            context_injected=False,
        )

    assert build() is None  # no planner stage: split_route_unsupported
    stages["planner"] = runtime.ReaderStageClient("local", model_id, lease)
    splitter = build()
    assert isinstance(splitter, QwenStageSplitter)
    assert splitter.identity == ("local", model_id)
    assert build(mode="off") is None and build(budget=0) is None
    stages["planner"] = runtime.ReaderStageClient("claude", "claude-haiku-5-5", lease)
    assert build() is None  # never a cloud split


def test_edit_stage_dispute_lands_its_repair_evidence_in_the_job_record(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real ``AutoReferenceStage.run`` with a disputed ENTITY: the evidence and replies land.

    Labelled doubles: the negation judge (``NegationDouble``), the knowledge service and the
    splitter. The checked planner item and the ledger's planner identity are patched like
    ``_edit`` does (the ``_tags`` ledger carries no structure record).
    """

    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.contracts import CorrectionPolicy
    from tests.unit.auto_reference_doubles import NOW
    from tests.unit.test_auto_reference_client import _client as knowledge_client
    from tests.unit.test_auto_reference_stage import (
        PLANNER,
        Harness,
        _references,
        _request,
        _source,
    )
    from tests.unit.test_auto_reference_stage import _run as stage_run

    prompt = "entity:hat, entity:red cat"
    answers: list[str] = []

    def answer(item: str) -> str:
        # Call 1 disputes the whole "red cat" span; call 2 (the split re-judge) affirms.
        verdict = "negated" if "cat" in item and len(double.calls) == 1 else "affirmed"
        answers.append(verdict)
        return verdict

    double = NegationDouble(answer=answer)
    original, ledger = _tags(prompt)
    harness = Harness(project_tmp, ledger)
    fields = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=1, reader_max_calls=2)
    )
    splitter = _SyncSplitter(
        _reply(
            prompt, [("red", "attribute", "affirmative", 1), ("cat", "entity", "affirmative", -1)]
        )
    )
    harness.stage = AutoReferenceStage(
        settings=_references(negation_judgement=VLM),
        planner_settings=PLANNER.model_copy(update={"language_fields": fields}),
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        negation_judge=double,
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter,  # type: ignore[arg-type]
    )
    cat = next(item for item in ledger.requirements if item.text == "red cat")
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: {cat.id: "ok"})
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    request = _request(original_prompt=prompt, policy=CorrectionPolicy(max_extra_vlm_calls=3))
    result = stage_run(harness, ledger, original, _source(project_tmp), request=request)
    evidence = result.evidence
    repair = evidence.mixed_span_repair
    assert splitter.calls == 1 and len(double.calls) == 2
    assert repair is not None and repair.split_calls == 1 and repair.rejudge_calls == 1
    assert repair.split_reply_sha256s == (splitter.reply.sha256,)
    assert [(o.requirement_id, o.code) for o in repair.outcomes] == [(cat.id, None)]
    assert cat.id in {item.ledger_id for item in evidence.keywords}
    assert cat.id not in {item.requirement_id for item in evidence.excluded}
    stored = [(item.stage, item.sha256) for item in result.replies]
    assert ("requirement_split_span", splitter.reply.sha256) in stored
    dumped = evidence.model_dump(mode="json")
    assert dumped["mixed_span_repair"]["split_reply_sha256s"] == [splitter.reply.sha256]
    assert AutoReferenceEvidence.model_validate(dumped) == evidence
    # Fail-closed: a record that drops the repair, or keeps the parent excluded, is refused.
    with pytest.raises(ValidationError, match="negated or unknown verdict"):
        AutoReferenceEvidence.model_validate({**dumped, "mixed_span_repair": None})
    still_excluded = {**dumped, "excluded": [{"requirement_id": cat.id, "reason": "negated"}]}
    with pytest.raises(ValidationError, match="repaired requirement becomes a keyword"):
        AutoReferenceEvidence.model_validate(still_excluded)


@pytest.mark.parametrize(("stated_items", "repaired"), [(2, False), (3, True)])
def test_edit_stage_self_check_replays_under_the_profile_stated_bound(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch, stated_items: int, repaired: bool
) -> None:
    """The real stage's F1 self-check replays its evidence under the profile's stated count.

    The disputed entity states three attributes. With a count of two the writer records the
    sub-span unsupported and the self-check must reproduce that outcome; a self-check bound to
    another count replays a supported query and refuses the stage's own evidence.
    """

    from image_correction.contracts import CorrectionPolicy
    from tests.unit.auto_reference_doubles import NOW
    from tests.unit.test_auto_reference_client import _client as knowledge_client
    from tests.unit.test_auto_reference_stage import (
        PLANNER,
        Harness,
        _references,
        _request,
        _source,
    )
    from tests.unit.test_auto_reference_stage import _run as stage_run

    prompt = "entity:hat, entity:red big old cat"
    double = NegationDouble(
        answer=lambda item: "negated" if len(double.calls) == 1 and "cat" in item else "affirmed"
    )
    original, ledger = _tags(prompt)
    harness = Harness(project_tmp, ledger)
    fields = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=1, reader_max_calls=2)
    )
    splitter = _SyncSplitter(
        _reply(
            prompt,
            [
                ("red", "attribute", "affirmative", 3),
                ("big", "attribute", "affirmative", 3),
                ("old", "attribute", "affirmative", 3),
                ("cat", "entity", "affirmative", -1),
            ],
        )
    )
    harness.stage = AutoReferenceStage(
        settings=_references(negation_judgement=VLM),
        planner_settings=PLANNER.model_copy(
            update={"language_fields": fields, "max_stated_items": stated_items}
        ),
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        negation_judge=double,
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter,  # type: ignore[arg-type]
    )
    cat = next(item for item in ledger.requirements if item.text == "red big old cat")
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: {cat.id: "ok"})
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    request = _request(original_prompt=prompt, policy=CorrectionPolicy(max_extra_vlm_calls=3))
    repair = stage_run(harness, ledger, original, _source(project_tmp), request=request).evidence
    assert repair.mixed_span_repair is not None
    [outcome] = repair.mixed_span_repair.outcomes
    assert (outcome.code is None) is repaired


# --- configuration: override and refusal tests for every new key -------------------------


def test_new_keys_load_with_non_default_values() -> None:
    loaded = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=3, reader_max_calls=5, timeout_seconds=2.5)
    )
    assert loaded.mixed_span_repair_max_calls == 3
    assert loaded.mixed_span_repair_timeout_seconds == 2.5
    assert loaded.reviewed_second_reader.max_calls_per_job == 5
    assert loaded.mixed_span_repair_max_split_items == 64
    assert (
        LanguageFieldsSettings.model_validate(
            required_language_fields(split_max_items=5)
        ).mixed_span_repair_max_split_items
        == 5
    )


MIXED_SPAN_KEYS = (
    "mixed_span_repair_max_calls",
    "mixed_span_repair_timeout_seconds",
    "mixed_span_repair_max_split_items",
)


def test_split_item_bound_is_refused_under_off_even_alone() -> None:
    document = required_language_fields(reader=False)
    document = {**document, "mode": "off"}
    for key in MIXED_SPAN_KEYS:
        document.pop(key)
    document["mixed_span_repair_max_split_items"] = 64
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(document)


def test_split_limits_refuse_a_missing_or_invalid_bound() -> None:
    assert SplitLimits.optional(None, 64) is None
    assert SplitLimits.optional(7, 64) == SplitLimits(7, 64)
    with pytest.raises(ValueError):
        SplitLimits.from_profile(None, 64)
    for bad in (0, -1, True, 2.0):
        with pytest.raises(ValueError):
            SplitLimits(bad, 64)  # type: ignore[arg-type]


def test_the_split_item_bound_drives_the_schema_and_the_parser() -> None:
    count = len(C11_ITEMS)
    for bound in (2, count):
        schema = split_response_schema(SplitLimits(bound, 64))["properties"]["items"]
        assert schema["maxItems"] == bound
        assert schema["items"]["properties"]["of"]["maximum"] == bound - 1
    request = render_split_request(C11, (0, len(C11)), SplitLimits(5, 64))
    assert request.response_schema["properties"]["items"]["maxItems"] == 5
    digest = hashlib.sha256(C11.encode()).hexdigest()

    def bind(limit: int) -> Any:
        return bind_split_reply(
            _reply(C11, C11_ITEMS),
            prompt=C11,
            span=(0, len(C11)),
            request_sha256=digest,
            limits=SplitLimits(limit, 64),
        )

    assert len(bind(count)) == count
    with pytest.raises(SplitRepairError) as caught:
        bind(count - 1)
    assert caught.value.code == SPLIT_REPLY_INVALID


def test_a_smaller_split_item_bound_changes_the_c11_outcome() -> None:
    split = {"G1s1": "affirmed", "G1s2": "affirmed"}
    wide, _ = _run(_Splitter(_GOOD), _Reader({"G1": "negated"}, split), fields=_fields())
    narrow, mixed = _run(
        _Splitter(_GOOD),
        _Reader({"G1": "negated"}, split),
        fields=_fields(split_items=len(C11_ITEMS) - 1),
    )
    assert len(wide.requested) == 2
    assert narrow.requested == () and mixed is not None and mixed["repaired"] == 0
    assert _admission(narrow)[ADMISSION_MIXED_SPAN_UNREPAIRED] == 1


def test_repair_budget_changes_the_c11_outcome() -> None:
    split = {"G1s1": "affirmed", "G1s2": "affirmed"}
    reader = lambda: _Reader({"G1": "negated"}, split)  # noqa: E731
    off, _ = _run(_Splitter(_GOOD), reader(), fields=_fields(budget=0))
    on, _ = _run(_Splitter(_GOOD), reader(), fields=_fields(budget=1))
    assert off.requested == () and len(on.requested) == 2


def _drop(document: dict[str, Any], *path: str) -> dict[str, Any]:
    target = document
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    return document


@pytest.mark.parametrize(
    "document",
    [
        _drop(required_language_fields(), "mixed_span_repair_max_calls"),
        _drop(required_language_fields(), "mixed_span_repair_timeout_seconds"),
        _drop(required_language_fields(), "mixed_span_repair_max_split_items"),
        _drop(required_language_fields(), "reviewed_second_reader", "max_calls_per_job"),
        required_language_fields(repair_max_calls=-1),
        {**required_language_fields(), "mixed_span_repair_timeout_seconds": 0.0},
        required_language_fields(split_max_items=0),
        required_language_fields(split_max_items=-3),
        {**required_language_fields(), "mixed_span_repair_max_split_items": True},
        {**required_language_fields(), "mixed_span_repair_max_split_items": 2.0},
        required_language_fields(reader_max_calls=0),
    ],
    ids=[
        "repair_missing",
        "timeout_missing",
        "split_items_missing",
        "reader_cap_missing",
        "repair_negative",
        "timeout_zero",
        "split_items_zero",
        "split_items_negative",
        "split_items_bool",
        "split_items_float",
        "reader_cap_zero",
    ],
)
def test_invalid_or_missing_keys_are_refused(document: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(document)


def test_an_edit_profile_needs_no_second_reader_for_its_repair() -> None:
    # Fix E (failing before): the edit re-judge is references.negation_judgement, so the
    # language-fields block alone no longer demands the generation second reader.
    loaded = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=1, reader=False)
    )
    assert loaded.mixed_span_repair_max_calls == 1


def _route(
    *,
    budget: int,
    generation: bool,
    edit: bool,
    reader: str = "off",
    cap: int | None = None,
    negation: str = "vlm",
) -> Any:
    """``validate_mixed_span_repair_route`` on a labelled stand-in of the settings it reads."""

    from image_correction.config import RuntimeSettings

    fields = SimpleNamespace(
        mixed_span_repair_max_calls=budget,
        reviewed_second_reader=SimpleNamespace(mode=reader, max_calls_per_job=cap),
    )
    settings = SimpleNamespace(
        requirement_planner=SimpleNamespace(language_fields=fields, max_stated_items=64),
        generation_pipeline=SimpleNamespace(
            retrieval=SimpleNamespace(mode="auto" if generation else "off")
        ),
        correction=SimpleNamespace(
            references=SimpleNamespace(
                mode="auto" if edit else "off",
                negation_judgement=SimpleNamespace(mode=negation),
            )
        ),
    )
    return cast(Any, RuntimeSettings).validate_mixed_span_repair_route(settings)


@pytest.mark.parametrize(
    ("kwargs", "refusal"),
    [
        ({"budget": 1, "generation": False, "edit": True}, None),
        ({"budget": 1, "generation": False, "edit": True, "negation": "ledger"}, "vlm"),
        ({"budget": 1, "generation": True, "edit": False}, "at least 2"),
        ({"budget": 1, "generation": True, "edit": False, "reader": "judge", "cap": 1}, "least 2"),
        ({"budget": 1, "generation": True, "edit": False, "reader": "judge", "cap": 2}, None),
        ({"budget": 1, "generation": True, "edit": True, "reader": "judge", "cap": 2}, None),
        ({"budget": 1, "generation": True, "edit": True, "negation": "ledger"}, "at least 2"),
        ({"budget": 1, "generation": False, "edit": False}, "no path reads it"),
        ({"budget": 0, "generation": False, "edit": False}, None),
    ],
    ids=[
        "edit_vlm_reader_off",
        "edit_ledger_judgement",
        "generation_reader_off",
        "generation_cap_one",
        "generation_cap_two",
        "both_paths",
        "both_paths_reader_off",
        "no_path",
        "budget_zero",
    ],
)
def test_repair_budget_is_validated_against_the_path_that_reads_it(
    kwargs: dict[str, Any], refusal: str | None
) -> None:
    if refusal is None:
        _route(**kwargs)
        return
    with pytest.raises(ValueError, match=refusal):
        _route(**kwargs)


def test_off_mode_refuses_the_keys_it_would_ignore() -> None:
    document = required_language_fields(reader=False)
    document = {**document, "mode": "off"}
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(document)
    for key in MIXED_SPAN_KEYS:
        document.pop(key)
    assert LanguageFieldsSettings.model_validate(document).mixed_span_repair_max_calls is None
    assert (
        "mixed_span_repair_max_calls"
        not in LanguageFieldsSettings.model_validate(document).model_dump()
    )


# --- C11 fix round 1: findings A (cloud re-judge receipt), B (repair invariant), C (edit ids) ---


def _dispute_run(
    project_tmp: Any,
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
    disputed_text: str,
    split_items: list[tuple[str, str, str, int]],
    *,
    selector: ConceptSelectionStage | None = None,
) -> tuple[Any, Any, Any, Any]:
    """The real ``AutoReferenceStage.run`` with one disputed ENTITY (labelled doubles as above)."""

    from image_correction.contracts import CorrectionPolicy
    from tests.unit.auto_reference_doubles import NOW
    from tests.unit.test_auto_reference_client import _client as knowledge_client
    from tests.unit.test_auto_reference_stage import (
        PLANNER,
        Harness,
        _references,
        _request,
        _source,
    )
    from tests.unit.test_auto_reference_stage import _run as stage_run

    def answer(item: str) -> str:
        # Call 1 disputes the whole span; call 2 (the split re-judge) affirms every sub-span.
        return "negated" if item == disputed_text and len(double.calls) == 1 else "affirmed"

    double = NegationDouble(answer=answer)
    original, ledger = _tags(prompt)
    harness = Harness(project_tmp, ledger)
    fields = LanguageFieldsSettings.model_validate(
        required_language_fields(repair_max_calls=1, reader_max_calls=2)
    )
    splitter = _SyncSplitter(_reply(prompt, split_items))
    catalogue = (
        {"selection": selector._settings, "reserve_per_keyword": 0}
        if selector is not None
        else None
    )
    harness.stage = AutoReferenceStage(
        settings=_references(negation_judgement=VLM, catalogue=catalogue),
        planner_settings=PLANNER.model_copy(update={"language_fields": fields}),
        client_factory=lambda: knowledge_client(harness.service),
        judge=harness.judge,
        negation_judge=double,
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter,  # type: ignore[arg-type]
        concept_selector_factory=None if selector is None else lambda: selector,
    )
    parent = next(item for item in ledger.requirements if item.text == disputed_text)
    monkeypatch.setattr(stage_module, "polarity_decisions", lambda *a: {parent.id: "ok"})
    monkeypatch.setattr(stage_module, "checked_item_ok", lambda decision: decision == "ok")
    monkeypatch.setattr(stage_module, "_ledger_identity", lambda value: IDENTITY)
    request = _request(
        original_prompt=prompt,
        policy=CorrectionPolicy(max_extra_vlm_calls=3 if selector is None else 6),
    )
    result = stage_run(harness, ledger, original, _source(project_tmp), request=request)
    return result, parent, double, request


def test_edit_several_affirmed_sub_spans_each_become_a_keyword(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # C11 round 2 (replaces fix C's ``split_several_affirmed``): each affirmed sub-span is a
    # keyword under its split key, standing for the one ledger parent.
    items = [("cat", "entity", "affirmative", -1), ("dog", "entity", "affirmative", -1)]
    result, parent, double, _ = _dispute_run(
        project_tmp, monkeypatch, "entity:hat, entity:cat dog", "cat dog", items
    )
    evidence = result.evidence
    repair = evidence.mixed_span_repair
    assert repair is not None and len(double.calls) == 2
    [outcome] = repair.outcomes
    assert outcome.code is None
    assert [span.verdict for span in outcome.sub_spans] == ["affirmed", "affirmed"]
    ids = [item.requirement_id for item in evidence.keywords]
    assert parent.id not in ids and len(ids) == len(set(ids))
    assert {f"{parent.id}.split1", f"{parent.id}.split2"} <= set(ids)
    assert parent.id not in {item.requirement_id for item in evidence.excluded}


def test_edit_catalogue_marks_each_split_child_span(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.test_route_a_ordering import USE_CONTEXT
    from tests.unit.test_route_a_provider import Lease, VlmClientDouble, good, local_stage, owned

    prompt = "entity:hat, entity:cat orange dog"
    items = [
        ("cat", "entity", "affirmative", -1),
        ("orange", "attribute", "affirmative", 0),
        ("dog", "entity", "affirmative", -1),
    ]
    provider_double = VlmClientDouble(owned(good()))
    selector, _ = local_stage(Lease(provider_double), stage_seconds=2000, **USE_CONTEXT)

    result, parent, _, _ = _dispute_run(
        project_tmp, monkeypatch, prompt, "cat orange dog", items, selector=selector
    )

    by_query = {
        payload["query"]: payload["judged_use"]
        for call in provider_double.calls
        for payload in (json.loads(call["user_text"]),)
    }
    assert set(by_query) == {"hat", "cat orange", "dog"}
    for query, entity in (("hat", "hat"), ("cat orange", "cat"), ("dog", "dog")):
        start = prompt.index(entity)
        use = by_query[query]
        assert (use["text"], use["source_start"]) == (entity, start)
    assert result.evidence.catalogue_selection is not None
    assert set(result.evidence.catalogue_selection) >= {
        f"{parent.id}.split1",
        f"{parent.id}.split2",
    }


def _cloud_payload(
    evidence: Any, negation_digests: tuple[str, ...], *, last: str = "answered"
) -> dict[str, Any]:
    """A cloud copy of ``evidence`` whose labelled receipt holds ``negation_digests`` calls."""

    from image_correction.auto_reference_judge_receipt import (
        KIND_NEGATION,
        JudgeCallRecord,
        JudgeExecutionReceipt,
    )

    model = evidence.negation_judgement.model
    calls = tuple(
        JudgeCallRecord(
            kind=KIND_NEGATION,
            prompt_revision="test-double",
            call_id_sha256=hashlib.sha256(f"call{index}".encode()).hexdigest(),
            request_sha256="b" * 64,
            outcome=last if index == len(negation_digests) - 1 else "answered",
            response_sha256=digest,
            answering_model_id=model,
            identity_verified=last == "answered" or index < len(negation_digests) - 1,
        )
        for index, digest in enumerate(negation_digests)
    )
    receipt = JudgeExecutionReceipt(
        provider_id="gemini",
        evidence_source="gemini_live",
        request_id="req-test",
        ledger_sha256=evidence.ledger_sha256,
        original_prompt_sha256="c" * 64,
        model_id=model,
        calls=calls,
    )
    return {**evidence.model_dump(mode="python"), "destination": "cloud", "judge_receipt": receipt}


def test_a_cloud_rejudge_is_bound_into_the_evidence_and_the_receipt(
    project_tmp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fix A (failing before: the second negation call broke _sequence_valid and the digest
    # equality, so a paid cloud re-judge always ended in a refused receipt).
    from image_correction.auto_reference_evidence import AutoReferenceEvidence
    from image_correction.auto_reference_judge_receipt import (
        KIND_AUDIT,
        KIND_NEGATION,
        ConfiguredJudgeIdentity,
        JudgeReceiptError,
        verify_judge_receipt,
    )

    items = [("red", "attribute", "affirmative", 1), ("cat", "entity", "affirmative", -1)]
    result, parent, _, _ = _dispute_run(
        project_tmp, monkeypatch, "entity:hat, entity:red cat", "red cat", items
    )
    evidence = result.evidence
    repair = evidence.mixed_span_repair
    first = evidence.negation_judgement.reply_sha256s
    assert repair is not None and len(first) == 1 and len(repair.rejudge_reply_sha256s) == 1
    both = (*first, *repair.rejudge_reply_sha256s)
    payload = _cloud_payload(evidence, both)
    cloud = AutoReferenceEvidence.model_validate(payload)
    assert parent.id in {item.ledger_id for item in cloud.keywords}
    # The digests the stage passes to the shared verifier (``AutoReferenceStage.run``).
    identity = ConfiguredJudgeIdentity("gemini", "gemini_live", cloud.negation_judgement.model)
    verify_judge_receipt(
        cloud.judge_receipt,
        expected=identity,
        request_id="req-test",
        ledger_sha256=evidence.ledger_sha256,
        original_prompt_sha256="c" * 64,
        reply_digests={KIND_AUDIT: cloud.audit_response_sha256s, KIND_NEGATION: both},
    )
    with pytest.raises(JudgeReceiptError):
        verify_judge_receipt(
            cloud.judge_receipt,
            expected=identity,
            request_id="req-test",
            ledger_sha256=evidence.ledger_sha256,
            original_prompt_sha256="c" * 64,
            reply_digests={KIND_AUDIT: cloud.audit_response_sha256s, KIND_NEGATION: first},
        )
    # No wider: a receipt without the re-judge, an extra or reordered call, or a dropped repair
    # record is refused.
    for digests in (first, (*both, "d" * 64), tuple(reversed(both))):
        with pytest.raises(ValidationError):
            AutoReferenceEvidence.model_validate(_cloud_payload(evidence, digests))
    with pytest.raises(ValidationError):
        AutoReferenceEvidence.model_validate({**payload, "mixed_span_repair": None})
    # A re-judge reply the strict parser rejected never stands behind a repaired requirement.
    with pytest.raises(ValidationError, match="answered re-judge"):
        AutoReferenceEvidence.model_validate(_cloud_payload(evidence, both, last="rejected"))


def test_the_receipt_sequence_allows_one_rejudge_and_no_more() -> None:
    from image_correction.auto_reference_judge_receipt import (
        KIND_AUDIT,
        KIND_NEGATION,
        _sequence_valid,
    )

    neg, audit = KIND_NEGATION, KIND_AUDIT
    assert _sequence_valid(()) and _sequence_valid((neg,)) and _sequence_valid((neg, neg, audit))
    assert _sequence_valid((audit, audit))
    assert not _sequence_valid((neg, neg, neg))
    assert not _sequence_valid((audit, neg)) and not _sequence_valid((neg, audit, neg))


def _repair_doc(**update: Any) -> dict[str, Any]:
    """A well-formed repaired-outcome document (one split call, one re-judge)."""

    split, rejudge = "1" * 64, "2" * 64
    outcome = {
        "requirement_id": "req_1",
        "code": None,
        "parent_start": 10,
        "parent_end": 20,
        "split_reply_sha256": split,
        "sub_spans": [{"start": 12, "end": 15, "verdict": "affirmed"}],
    }
    outcome.update(update.pop("outcome", {}))
    document = {
        "template_id": "requirement_split_span_v01",
        "template_sha256": "3" * 64,
        "split_calls": 1,
        "split_request_sha256s": ["4" * 64],
        "split_reply_sha256s": [split],
        "rejudge_calls": 1,
        "rejudge_reply_sha256s": [rejudge],
        "outcomes": [outcome],
    }
    document.update(update)
    return document


@pytest.mark.parametrize(
    "document",
    [
        # The reviewers' forged record: no split call, no re-judge, a sub-span outside any parent.
        _repair_doc(
            split_calls=0,
            split_request_sha256s=[],
            split_reply_sha256s=[],
            rejudge_calls=0,
            rejudge_reply_sha256s=[],
            outcome={"sub_spans": [{"start": 900, "end": 901, "verdict": "affirmed"}]},
        ),
        _repair_doc(rejudge_reply_sha256s=[]),
        _repair_doc(rejudge_calls=0, rejudge_reply_sha256s=[]),
        _repair_doc(split_reply_sha256s=[], outcome={"split_reply_sha256": "1" * 64}),
        _repair_doc(outcome={"split_reply_sha256": "9" * 64}),
        _repair_doc(outcome={"sub_spans": [{"start": 900, "end": 901, "verdict": "affirmed"}]}),
        _repair_doc(outcome={"sub_spans": [{"start": 5, "end": 12, "verdict": "affirmed"}]}),
        _repair_doc(outcome={"sub_spans": [{"start": 18, "end": 21, "verdict": "affirmed"}]}),
        _repair_doc(outcome={"sub_spans": [{"start": 13, "end": 13, "verdict": "affirmed"}]}),
        _repair_doc(
            outcome={
                "sub_spans": [
                    {"start": 12, "end": 15, "verdict": "affirmed"},
                    {"start": 14, "end": 16, "verdict": "negated"},
                ]
            }
        ),
        _repair_doc(outcome={"parent_start": None, "parent_end": None}),
        _repair_doc(outcome={"split_reply_sha256": None}),
        # C11 round 2: two affirmed sub-spans now repair; a coded one with them is refused.
        _repair_doc(
            outcome={
                "code": "split_not_affirmed",
                "sub_spans": [
                    {"start": 12, "end": 13, "verdict": "affirmed"},
                    {"start": 14, "end": 15, "verdict": "affirmed"},
                ],
            }
        ),
        _repair_doc(outcome={"code": "split_not_affirmed"}),
    ],
    ids=[
        "forged_no_calls",
        "no_rejudge_reply",
        "no_rejudge_call",
        "no_split_reply",
        "foreign_split_reply",
        "out_of_range",
        "starts_before_parent",
        "ends_after_parent",
        "empty_sub_span",
        "overlapping",
        "unbound_parent",
        "no_split_reply_named",
        "two_affirmed_coded",
        "coded_single_affirmed",
    ],
)
def test_a_repaired_outcome_without_its_calls_or_inside_spans_is_refused(
    document: dict[str, Any],
) -> None:
    # Fix B (failing before for forged_no_calls, no_rejudge_*, out_of_range, overlapping).
    from image_correction.auto_reference_evidence import AutoMixedSpanRepair

    with pytest.raises(ValidationError):
        AutoMixedSpanRepair.model_validate(document)


def test_the_well_formed_repair_document_loads() -> None:
    from image_correction.auto_reference_evidence import AutoMixedSpanRepair

    assert AutoMixedSpanRepair.model_validate(_repair_doc()).outcomes[0].code is None


_VERDICTS = st.sampled_from(["affirmed", "negated", "unknown", "not_asked"])


@settings(max_examples=200, deadline=None)
@given(
    split_calls=st.integers(0, 2),
    split_replies=st.integers(0, 2),
    rejudge_calls=st.integers(0, 2),
    rejudge_replies=st.integers(0, 2),
    parent=st.one_of(st.none(), st.tuples(st.integers(0, 30), st.integers(1, 30))),
    reply_named=st.booleans(),
    code=st.sampled_from([None, "split_not_affirmed"]),
    spans=st.lists(st.tuples(st.integers(0, 40), st.integers(0, 40), _VERDICTS), max_size=3),
)
def test_property_an_accepted_repair_is_backed_by_calls_and_contained_spans(
    split_calls, split_replies, rejudge_calls, rejudge_replies, parent, reply_named, code, spans
) -> None:
    """Fix B invariant: whatever loads, a repaired outcome has its recorded split call and reply
    and an answered re-judge reply, and every sub-span is non-empty, ordered, disjoint and inside
    its parent span."""

    from image_correction.auto_reference_evidence import AutoMixedSpanRepair

    replies = [f"{index + 1}" * 64 for index in range(split_replies)]
    document = {
        "template_id": "requirement_split_span_v01",
        "template_sha256": "3" * 64,
        "split_calls": split_calls,
        "split_request_sha256s": ["4" * 64] * split_calls,
        "split_reply_sha256s": replies,
        "rejudge_calls": rejudge_calls,
        "rejudge_reply_sha256s": ["5" * 64] * rejudge_replies,
        "outcomes": [
            {
                "requirement_id": "req_1",
                "code": code,
                "parent_start": None if parent is None else parent[0],
                "parent_end": None if parent is None else parent[1],
                "split_reply_sha256": replies[0] if reply_named and replies else None,
                "sub_spans": [{"start": s, "end": e, "verdict": v} for s, e, v in spans],
            }
        ],
    }
    try:
        repair = AutoMixedSpanRepair.model_validate(document)
    except ValidationError:
        return
    [outcome] = repair.outcomes
    if outcome.code is None:
        assert repair.split_calls >= 1 and repair.split_reply_sha256s
        assert repair.rejudge_calls >= 1 and repair.rejudge_reply_sha256s
        assert outcome.split_reply_sha256 in repair.split_reply_sha256s
        assert sum(item.verdict == "affirmed" for item in outcome.sub_spans) == 1
    if outcome.sub_spans:
        assert outcome.parent_start is not None and outcome.parent_end is not None
        cursor = outcome.parent_start
        for item in outcome.sub_spans:
            assert cursor <= item.start < item.end <= outcome.parent_end
            cursor = item.end
