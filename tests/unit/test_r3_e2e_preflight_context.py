"""R3-ROUTEA-CONTEXT: the ``route_a`` preflight check of record version 2 (decision 446).

A version-2 block is proven against the profile that ran (order policy, context mode, limit,
missing-context policy, concurrency), the sentence of every sent row is recomputed from the plan's
prompt text, and the ranks must follow the order policy. A version-1 block (written before this
decision) still passes against a profile that orders by the planner and sends no sentence.

Invariant under test: a sentence, a rank or a policy the record claims is accepted only when it is
what the profile and the prompt prove; blocks come from ``ConceptSelectionJobRecord.as_record()``.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.concept_selection_schema import (
    CONTEXT_UNAVAILABLE,
    JOB_CAP,
    PICKED,
    ConceptSelectionRecord,
    parse_record,
)
from image_correction.generation_concept_selection import KeywordSelectionRecord
from image_correction.route_a_context import cut_context, segments_of
from scripts.r3_e2e import preflight_check as pf
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_r3_e2e_preflight import ARM, ASSET_A, PROFILE_SHA, config
from tests.unit.test_r3_e2e_preflight_route_a import (
    ACCEPTED,
    PROFILE_ON,
    candidate_rows,
    picked_row,
    real_record,
    route_profile,
)

R2 = "concept_select_guard_pc_r2"
R2_SHA = "8a687c30a86298eae4222545b3a79547c42937217aa992862b4f86d5d1ed0fc2"
VI = (
    "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng. "
    "Cạnh ông là cô gái cầm nón lá."
)
POOL = {"concept-1": (ASSET_A,), "concept-2": ("asset-b",)}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def profile_for(**changes: Any) -> pf.ProfileView:
    base = {"prompt_id": R2, "prompt_sha256": R2_SHA, "order_policy": "score_desc"}
    selection = selection_settings(**{"context_mode": "keyword_sentence", **base, **changes})
    return pf.ProfileView(PROFILE_SHA, "local", "qwen35-2b", ARM, route_profile(selection))


PROFILE_CTX = profile_for()
SEGMENTS = segments_of(VI, sha(VI))
START = VI.index("khăn đóng")
SPAN = (START, START + len("khăn đóng"))
SENTENCE = cut_context(VI, SEGMENTS, SPAN, 400)  # type: ignore[arg-type]
SENTENCE_END = SENTENCE.end  # type: ignore[union-attr]


def sent_context(**changes: Any) -> dict[str, Any]:
    return {
        "status": "sent",
        "source": "original",
        "start": SENTENCE.start,  # type: ignore[union-attr]
        "end": SENTENCE.end,  # type: ignore[union-attr]
        "span_start": START,
        "span_end": START + len("khăn đóng"),
        "sha256": SENTENCE.sha256,  # type: ignore[union-attr]
        "source_sha256": sha(VI),
        "user_text_sha256": "f" * 64,
        **changes,
    }


def ranked(row: KeywordSelectionRecord, rank: int, score: float) -> KeywordSelectionRecord:
    row.pool_rank, row.rank_score = rank, score
    for candidate in row.candidates:
        candidate["score"] = score
    return row


def capped(rank: int, score: float, key: str = "k2") -> KeywordSelectionRecord:
    row = KeywordSelectionRecord(
        key,
        "R" + key[1:],
        "x",
        outcome=JOB_CAP,
        pool_sha256="d" * 64,
        candidates=candidate_rows(POOL),
    )
    return ranked(row, rank, score)


def first_row() -> KeywordSelectionRecord:
    row = picked_row()
    row.context = sent_context()
    return ranked(row, 1, 0.9)


def block_of(rows: list[KeywordSelectionRecord], **changes: Any) -> dict[str, Any]:
    values = {
        "prompt_id": R2,
        "prompt_sha256": R2_SHA,
        "order_policy": "score_desc",
        "context_mode": "keyword_sentence",
        **changes,
    }
    calls = sum(row.calls for row in rows)
    record = real_record(rows, calls_dispatched=calls, calls_ok=calls, ledger_calls=calls, **values)
    return record.as_record()


def plan_tree(root: Path, text: str | None = VI, enhanced: str | None = None) -> Path:
    job_dir = root / "arms" / "haiku-gen" / "req-gen-07"
    job_dir.mkdir(parents=True)
    if text is not None:
        case = {"case_id": "x", "prompt": text}
        if enhanced is not None:
            case["enhanced_prompt"] = enhanced
        document = {"plan_sha256": "0" * 64, "plan": {"cases": [case]}}
        (job_dir.parent / "plan.json").write_text(json.dumps(document), encoding="utf-8")
    return job_dir


def check(
    block: dict[str, Any],
    tmp_path: Path,
    *,
    profile: pf.ProfileView = PROFILE_CTX,
    text: str | None = VI,
    outcomes: tuple[str, ...] = (*ACCEPTED, JOB_CAP, CONTEXT_UNAVAILABLE),
    enhanced: str | None = None,
    enhanced_in_plan: bool = False,
) -> str:
    record = {
        "original_prompt_sha256": sha(VI),
        "prompt": {"enhanced_prompt_sha256": None if enhanced is None else sha(enhanced)},
        "retrieval": {"reference_trim": {"sent": [ASSET_A]}},
        "concept_selection": block,
    }
    cfg = config(route_a_accepted_outcomes=list(outcomes))
    try:
        held = enhanced if enhanced_in_plan else None
        pf.check_route_a(
            {"record": record},
            pf.KIND_GENERATION,
            profile,
            cfg,
            plan_tree(tmp_path, text, held),
        )
    except pf._CheckError as failure:
        return failure.code
    return "pass"


def test_the_good_context_block_passes_and_parses(tmp_path: Path) -> None:
    block = block_of([first_row(), capped(2, 0.7)])

    assert isinstance(parse_record(block), ConceptSelectionRecord)
    assert check(block, tmp_path) == "pass"


def test_the_block_must_equal_the_profile_that_ran(tmp_path: Path) -> None:
    for changes in (
        {"order_policy": "planner_order"},
        {"context_mode": "none"},
        {"context_max_characters": 399},
        {"missing_context": "skip"},
        {"pool_concurrency": 2},
        {"reply_excerpt_bytes": 511},
    ):
        block = block_of([first_row(), capped(2, 0.7)], **changes)
        assert check(block, tmp_path / sorted(changes)[0]) == "route_a_profile_mismatch", changes


def test_a_version_one_block_passes_only_for_a_profile_that_ran_the_old_way(
    tmp_path: Path,
) -> None:
    rows = [picked_row()]
    block = real_record(rows, order_policy="planner_order", context_mode="none").as_record()
    v1 = copy.deepcopy(block)
    for key in (
        "record_version",
        "order_policy",
        "context_mode",
        "context_max_characters",
        "missing_context",
        "pool_concurrency",
        "reply_excerpt_bytes",
    ):
        del v1[key]
    for row in v1["keywords"]:
        for key in ("pool_rank", "rank_score", "context"):
            del row[key]
    # A version-1 writer spelled the provider before the rename (decision 456).
    v1["provider_id"] = {"claude": "claude-api", "local": "vlm-role"}[v1["provider_id"]]
    assert parse_record(v1).record_version == "1"  # type: ignore[union-attr]

    assert check(v1, tmp_path / "a", profile=PROFILE_ON) == "pass"
    assert check(v1, tmp_path / "b", profile=PROFILE_CTX) == "route_a_profile_mismatch"


PAYLOAD = "f" * 64


@pytest.mark.parametrize(
    ("context", "code"),
    [
        pytest.param(
            {"status": "not_requested", "user_text_sha256": PAYLOAD},
            "context_policy_mismatch",
            id="profile-sends-a-sentence-but-the-row-says-not-requested",
        ),
        pytest.param(
            {
                "status": "context_unavailable_keyword_only",
                "reason": "no_offsets",
                "user_text_sha256": PAYLOAD,
            },
            "pass",
            id="keyword-only-is-this-profiles-policy",
        ),
        pytest.param(sent_context(user_text_sha256=None), "field_inconsistent", id="no-payload"),
        pytest.param(sent_context(sha256="a" * 64), "context_text_mismatch", id="forged-digest"),
        pytest.param(sent_context(start=1), "context_text_mismatch", id="forged-start"),
        pytest.param(sent_context(end=SENTENCE_END - 1), "context_text_mismatch", id="forged-end"),
        pytest.param(
            sent_context(source_sha256="a" * 64), "context_source_unbound", id="foreign-prompt"
        ),
        pytest.param(
            sent_context(source="caller_enhanced"), "context_source_unbound", id="enhanced-unbound"
        ),
    ],
)
def test_a_context_the_prompt_does_not_prove_is_refused(
    tmp_path: Path, context: dict[str, Any], code: str
) -> None:
    row = first_row()
    row.context = context
    block = block_of([row, capped(2, 0.7)])

    assert check(block, tmp_path) == code


ENHANCED = "Đình làng cổ kính. Cô gái cầm nón lá bên cầu."
ENHANCED_START = ENHANCED.index("nón lá")
ENHANCED_SENTENCE = cut_context(
    ENHANCED,
    segments_of(ENHANCED, sha(ENHANCED)),  # type: ignore[arg-type]
    (ENHANCED_START, ENHANCED_START + len("nón lá")),
    400,
)
ENHANCED_END = ENHANCED_SENTENCE.end  # type: ignore[union-attr]


def enhanced_context(**changes: Any) -> dict[str, Any]:
    return sent_context(
        **{
            "source": "caller_enhanced",
            "start": ENHANCED_SENTENCE.start,  # type: ignore[union-attr]
            "end": ENHANCED_SENTENCE.end,  # type: ignore[union-attr]
            "span_start": ENHANCED_START,
            "span_end": ENHANCED_START + len("nón lá"),
            "sha256": ENHANCED_SENTENCE.sha256,  # type: ignore[union-attr]
            "source_sha256": sha(ENHANCED),
            **changes,
        }
    )


def enhanced_block(**context: Any) -> dict[str, Any]:
    row = first_row()
    row.context = enhanced_context(**context)
    return block_of([row, capped(2, 0.7)])


def test_an_enhanced_sentence_is_proven_only_by_the_enhanced_prompt_text(tmp_path: Path) -> None:
    # The job record keeps the digest and length of the enhanced prompt, never its text; a plan
    # that holds the text lets the gate recompute the sentence, anything else is refused.
    block = enhanced_block()

    assert check(block, tmp_path / "held", enhanced=ENHANCED, enhanced_in_plan=True) == "pass"
    assert check(block, tmp_path / "not-held", enhanced=ENHANCED) == (
        "context_enhanced_unverifiable"
    )


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"sha256": "a" * 64}, id="forged-digest"),
        pytest.param({"start": 0}, id="forged-start"),
        pytest.param({"end": ENHANCED_END - 1}, id="forged-end"),
    ],
)
def test_a_forged_enhanced_sentence_fails_once_the_text_is_available(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    block = enhanced_block(**changes)

    assert check(block, tmp_path, enhanced=ENHANCED, enhanced_in_plan=True) == (
        "context_text_mismatch"
    )


def test_a_plan_text_that_does_not_hash_to_the_enhanced_prompt_proves_nothing(
    tmp_path: Path,
) -> None:
    block = enhanced_block()

    assert check(block, tmp_path, enhanced=ENHANCED + "x", enhanced_in_plan=True) == (
        "context_source_unbound"
    )


def test_a_sentence_exactly_at_the_limit_passes_and_one_character_less_is_over(
    tmp_path: Path,
) -> None:
    length = SENTENCE.end - SENTENCE.start  # type: ignore[union-attr]
    exact = block_of([first_row(), capped(2, 0.7)], context_max_characters=length)
    tight = profile_for(context_max_characters=length)
    assert check(exact, tmp_path / "exact", profile=tight) == "pass"

    short = block_of([first_row(), capped(2, 0.7)], context_max_characters=length - 1)
    assert check(
        short, tmp_path / "short", profile=profile_for(context_max_characters=length - 1)
    ) == ("context_over_limit")


def test_the_limit_the_plan_text_and_the_policy_are_proven(tmp_path: Path) -> None:
    block = block_of([first_row(), capped(2, 0.7)])
    assert check(block, tmp_path / "limit", profile=profile_for(context_max_characters=10)) == (
        "route_a_profile_mismatch"
    )
    long = block_of([first_row(), capped(2, 0.7)], context_max_characters=10)
    assert check(long, tmp_path / "over", profile=profile_for(context_max_characters=10)) == (
        "context_over_limit"
    )
    assert check(block, tmp_path / "noplan", text=None) == "prompt_plan_unbound"
    assert check(block, tmp_path / "other", text=VI + " x") == "prompt_plan_unbound"
    skipped = KeywordSelectionRecord("k2", "R2", "x", outcome=CONTEXT_UNAVAILABLE)
    skipped.context = {"status": "context_unavailable", "reason": "no_offsets"}
    assert check(block_of([first_row(), skipped]), tmp_path / "skip") == "context_policy_mismatch"
    skip_profile = profile_for(missing_context="skip")
    skip_block = block_of([first_row(), skipped], missing_context="skip")
    assert check(skip_block, tmp_path / "skip-ok", profile=skip_profile) == "pass"


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        pytest.param(
            lambda: [ranked(first_row(), 2, 0.9), capped(3, 0.7)], "rank_inconsistent", id="gap"
        ),
        pytest.param(
            lambda: [ranked(first_row(), 2, 0.9), capped(1, 0.95)],
            "cap_spent_out_of_order",
            id="capped-above-called",
        ),
        pytest.param(
            lambda: [ranked(first_row(), 1, 0.5), capped(2, 0.7)],
            "rank_order_mismatch",
            id="not-score-order",
        ),
        pytest.param(lambda: [first_row(), capped(2, 0.7)], "pass", id="good"),
    ],
)
def test_the_ranks_follow_the_order_policy_and_the_cap_spends_from_the_top(
    tmp_path: Path, rows: Any, code: str
) -> None:
    assert check(block_of(rows()), tmp_path) == code


def test_a_rank_score_that_is_not_the_pools_top_score_is_refused(tmp_path: Path) -> None:
    row = first_row()
    row.rank_score = 0.8
    assert check(block_of([row, capped(2, 0.7)]), tmp_path) == "rank_score_mismatch"


def test_planner_order_ranks_follow_the_keyword_order_whatever_the_scores(tmp_path: Path) -> None:
    profile = profile_for(order_policy="planner_order")
    ordered = block_of([ranked(first_row(), 1, 0.3), capped(2, 0.9)], order_policy="planner_order")
    swapped = block_of([ranked(first_row(), 2, 0.3), capped(1, 0.9)], order_policy="planner_order")

    assert check(ordered, tmp_path / "a", profile=profile) == "pass"
    assert check(swapped, tmp_path / "b", profile=profile) in {
        "rank_order_mismatch",
        "cap_spent_out_of_order",
    }


def test_the_good_block_records_the_picked_outcome() -> None:
    parsed = parse_record(block_of([first_row(), capped(2, 0.7)]))
    assert isinstance(parsed, ConceptSelectionRecord)
    assert [row.outcome for row in parsed.keywords] == [PICKED, JOB_CAP]
