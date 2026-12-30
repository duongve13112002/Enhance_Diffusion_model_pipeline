"""R3-ROUTEA-CONTEXT: the stage spends its cap in score order and sends the keyword's sentence.

Decisions 445 A and 446 A. Every pool is fetched first (retrieval only), the keywords with a usable
pool are ranked by the profile's ``order_policy`` and the cap is spent from the top; with
``context_mode: keyword_sentence`` each call carries the planner segment of the keyword, and a
keyword whose sentence cannot be proven is called with the keyword alone (``keyword_only``) or
skipped without a call (``skip``). Doubles are labelled (scripted Claude client, scripted pool
client); nothing here is live evidence.

Invariant under test: the called set is the cap's worth of the best-ranked usable pools, no call
is ever spent on a keyword the profile skipped, a sent sentence is ``raw[start:end]`` of a prompt
whose digest is the recorded one, and the recorded payload digest is the digest of the bytes the
client received. CPU only, no network.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_selection_prompts import CONTEXT_REGISTRY, JUDGED_USE_PROMPT_ID
from image_correction.concept_selection_schema import (
    CONTEXT_UNAVAILABLE,
    CONTEXT_UNAVAILABLE_KEYWORD_ONLY,
    CURRENT_RECORD_VERSION,
    JOB_CAP,
    PICKED,
    PICKED_NONE,
    POOL_EMPTY,
    PROVIDER_CLAUDE,
    PROVIDER_LOCAL,
    PROVIDERS,
    ConceptSelectionRecord,
    parse_record,
)
from image_correction.generation_concept_selection import (
    ConceptSelectionStage,
    KeywordSelectionRecord,
    PromptSources,
)
from image_correction.generation_retrieval import (
    build_generation_keyword_set,
    freeze_reference_request,
    original_prompt_envelope,
)
from image_correction.language_fields import attach_language_record
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    analyse_planner_reply,
    decode_planner_reply,
    ledger_from_planner_payload,
)
from image_correction.route_a_context import ContextFailure, recompute_context, segments_of
from tests.support.generation_polarity import FIELDS_QUOTE_LIMIT, planner_attempt, required_planner
from tests.support.generation_prose import prose_ledger
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, same, stage_for
from tests.unit.test_generation_concept_selection import run
from tests.unit.test_generation_retrieval import planner_settings, retrieval_settings

# What a version-1 or version-2 writer stored for each current provider id (decision 456).
RETIRED_SPELLING = {PROVIDER_CLAUDE: "claude-api", PROVIDER_LOCAL: "vlm-role"}

pytestmark = pytest.mark.usefixtures("no_network")

R2 = "concept_select_guard_pc_r2"
R2_SHA = "8a687c30a86298eae4222545b3a79547c42937217aa992862b4f86d5d1ed0fc2"
CONTEXT = {
    "prompt_id": R2,
    "prompt_sha256": R2_SHA,
    "order_policy": "score_desc",
    "context_mode": "keyword_sentence",
}
USE_PROMPT = CONTEXT_REGISTRY[JUDGED_USE_PROMPT_ID]
USE_CONTEXT = {**CONTEXT, "prompt_id": USE_PROMPT.prompt_id, "prompt_sha256": USE_PROMPT.sha256}
VI = (
    "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng. "
    "Cạnh ông là cô gái cầm nón lá."
)
ENHANCED = "Đình làng cổ kính. Cô gái cầm nón lá bên cầu."


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


SOURCES = PromptSources(
    texts={"original": VI, "caller_enhanced": ENHANCED},
    sha256={"original": sha(VI), "caller_enhanced": sha(ENHANCED)},
)


def located(index: int, query: str, needle: str, *, source: str = "original") -> Any:
    """A keyword whose planner span is ``needle`` inside the prompt of ``source``."""

    raw = SOURCES.texts[source]
    start = raw.index(needle)
    return replace(keyword(index, query), source=source, source_span=(start, start + len(needle)))


def sent_text(call: dict[str, Any]) -> str:
    content = call["messages"][0]["content"]
    return content if isinstance(content, str) else content[0]["text"]


def payloads(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [json.loads(sent_text(call)) for call in calls]


QUERIES = ("áo dài", "khăn đóng", "đình làng", "nón lá")
NEEDLES = dict(zip(QUERIES, QUERIES, strict=True))


def four() -> list[Any]:
    return [located(i, query, NEEDLES[query]) for i, query in enumerate(QUERIES, start=1)]


# --- ranking: every pool first, then the cap from the top ----------------------------------------


@pytest.mark.asyncio
async def test_score_order_spends_the_cap_on_the_best_pools_and_records_the_ranked_out_one(
    project_tmp: Path,
) -> None:
    pool = PoolDouble(
        default=[concept(1)],
        top_scores={"áo dài": 0.74, "khăn đóng": 0.82, "đình làng": 0.61, "nón lá": 0.79},
    )
    stage, _store, fake, _ = stage_for(
        project_tmp, *[same("C1", of=1)] * 4, pool=pool, selection=CONTEXT
    )

    selection, record = await run(stage, four(), sources=SOURCES)

    assert [item["query"] for item in payloads(fake.calls)] == ["khăn đóng", "nón lá", "áo dài"]
    by_query = {row.query: row for row in record.keywords}
    assert [by_query[q].pool_rank for q in QUERIES] == [3, 1, 4, 2]
    assert by_query["đình làng"].outcome == JOB_CAP
    # The ranked-out keyword still shows the pool it was ranked by (every pool is fetched first).
    assert by_query["đình làng"].pool_sha256 and by_query["đình làng"].rank_score == 0.61
    assert len(pool.requests) == 4 and record.calls_dispatched == 3
    assert sorted(selection.picks) == ["R1", "R2", "R4"]
    assert (record.ledger_calls, len(fake.calls)) == (3, 3)


@pytest.mark.asyncio
async def test_planner_order_reproduces_run_439s_spend_order(project_tmp: Path) -> None:
    pool = PoolDouble(
        default=[concept(1)],
        top_scores={"áo dài": 0.74, "khăn đóng": 0.82, "đình làng": 0.61, "nón lá": 0.79},
    )
    stage, _, fake, _ = stage_for(project_tmp, *[same("C1", of=1)] * 4, pool=pool)

    _, record = await run(stage, four())

    assert [item["query"] for item in payloads(fake.calls)] == ["áo dài", "khăn đóng", "đình làng"]
    assert [row.outcome for row in record.keywords] == [PICKED] * 3 + [JOB_CAP]
    assert [row.pool_rank for row in record.keywords] == [1, 2, 3, 4]


@pytest.mark.asyncio
async def test_equal_scores_keep_the_planner_order(project_tmp: Path) -> None:
    stage, _, fake, _ = stage_for(
        project_tmp, *[same("C1", of=1)] * 4, selection={**CONTEXT, "context_mode": "none"}
    )

    await run(stage, 4)

    assert [item["query"] for item in payloads(fake.calls)] == [
        "lantern 1",
        "lantern 2",
        "lantern 3",
    ]


@pytest.mark.asyncio
async def test_a_keyword_without_a_usable_pool_takes_no_rank_and_no_call(
    project_tmp: Path,
) -> None:
    pool = PoolDouble(
        pools={"áo dài": []},
        default=[concept(1)],
        top_scores={"khăn đóng": 0.5, "đình làng": 0.9, "nón lá": 0.7},
    )
    stage, _, fake, _ = stage_for(
        project_tmp, *[same("C1", of=1)] * 3, pool=pool, selection=CONTEXT
    )

    _, record = await run(stage, four(), sources=SOURCES)

    by_query = {row.query: row for row in record.keywords}
    assert by_query["áo dài"].outcome == POOL_EMPTY and by_query["áo dài"].pool_rank is None
    assert [by_query[q].pool_rank for q in QUERIES[1:]] == [3, 1, 2]
    # The empty pool never held a slot of the cap: all three other keywords were called.
    assert len(fake.calls) == 3 and record.calls_dispatched == 3


@given(
    scores=st.lists(st.one_of(st.none(), st.floats(0.35, 1.0)), min_size=1, max_size=8),
    policy=st.sampled_from(["planner_order", "score_desc"]),
)
def test_property_the_spend_order_is_total_stable_and_covers_exactly_the_usable_pools(
    scores: list[float | None], policy: str
) -> None:
    rows = []
    for index, score in enumerate(scores):
        row = KeywordSelectionRecord(f"G{index}", f"R{index}", f"q{index}")
        row.rank_score = score
        rows.append((None, row))
    pools = [None if score is None else object() for score in scores]
    me = SimpleNamespace(_settings=SimpleNamespace(order_policy=policy))

    order = ConceptSelectionStage._spend_order(me, rows, pools)  # type: ignore[arg-type]

    indexes = [index for index, _ in order]
    assert sorted(indexes) == [i for i, score in enumerate(scores) if score is not None]
    if policy == "planner_order":
        assert indexes == sorted(indexes)
    else:
        keys = [(-(scores[i] or 0.0), i) for i in indexes]
        assert keys == sorted(keys)
    assert [rows[i][1].pool_rank for i in indexes] == list(range(1, len(indexes) + 1))
    assert all(rows[i][1].pool_rank is None for i, s in enumerate(scores) if s is None)


class CountingPool(PoolDouble):
    """A pool double that measures how many requests are in flight at once."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.in_flight = 0
        self.peak = 0

    async def pool(self, request: Any) -> Any:
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        try:
            await asyncio.sleep(0.02)
            return await super().pool(request)
        finally:
            self.in_flight -= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [1, 3])
async def test_pool_requests_overlap_up_to_the_profile_concurrency_and_no_further(
    project_tmp: Path, concurrency: int
) -> None:
    pool = CountingPool(default=[concept(1)])
    stage, _, _, _ = stage_for(
        project_tmp,
        *[same("C1", of=1)] * 3,
        pool=pool,
        selection={"pool_concurrency": concurrency},
    )

    _, record = await run(stage, 6)

    assert pool.peak == concurrency and len(pool.requests) == 6
    assert [row.keyword_id for row in record.keywords] == [f"k{i}" for i in range(1, 7)]


# --- the sentence -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_call_carries_the_keywords_sentence_and_the_record_binds_the_exact_bytes(
    project_tmp: Path,
) -> None:
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1), selection=CONTEXT)
    item = located(1, "khăn đóng", "khăn đóng")

    _, record = await run(stage, [item], sources=SOURCES)

    payload = payloads(fake.calls)[0]
    assert payload["context"] == "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng."
    assert payload["query"] == "khăn đóng"
    row = record.as_record()["keywords"][0]
    block = row["context"]
    assert block["status"] == "sent" and block["source"] == "original"
    assert block["user_text_sha256"] == sha(sent_text(fake.calls[0]))
    # The sentence is not stored: a verifier recomputes it from the prompt and the offsets.
    again = recompute_context(
        {"original": VI},
        block["source"],
        block["span_start"],
        block["span_end"],
        400,
        block["source_sha256"],
    )
    assert not isinstance(again, ContextFailure) and again.sha256 == block["sha256"]
    assert (again.start, again.end) == (block["start"], block["end"])
    assert VI[block["span_start"] : block["span_end"]] == "khăn đóng"
    assert VI[block["start"] : block["end"]] == payload["context"]
    parsed = parse_record(record.as_record())
    assert isinstance(parsed, ConceptSelectionRecord) and parsed.record_version == "3"
    assert parsed.record_version == CURRENT_RECORD_VERSION


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "surface", "query"),
    [
        ("Une fille nommée rose tient une rose rouge.", "rose", "rose"),
        ("Une boutique appelée thé vend du thé.", "thé", "thé"),
        ("Una tienda llamada cafe vende cafe.", "cafe", "cafe"),
        ("Une boutique appelée the\u0301 vend du the\u0301.", "the\u0301", "thé"),
        ("店铺叫松\uff0c店外有一棵松。", "松", "松"),
    ],
)
async def test_same_query_has_two_requests_and_only_its_own_pick_travels(
    project_tmp: Path, raw: str, surface: str, query: str
) -> None:
    offsets = [raw.index(surface), raw.rindex(surface)]
    keywords = [
        replace(
            keyword(i, query), source_span=(offset, offset + len(surface)), source_span_text=surface
        )
        for i, offset in enumerate(offsets, start=1)
    ]
    sources = PromptSources({"original": raw}, {"original": sha(raw)})
    stage, _, double, pool = stage_for(
        project_tmp, same(of=1), same("C1", of=1), selection=USE_CONTEXT
    )

    selection, record = await run(stage, keywords, sources=sources)

    first, second = payloads(double.calls)
    assert first["query"] == second["query"] == query
    assert first["candidates"] == second["candidates"]
    for payload, row, offset in zip((first, second), record.keywords, offsets, strict=True):
        assert payload["judged_use"] == {
            "before": raw[row.context["start"] : offset],
            "text": surface,
            "after": raw[offset + len(surface) : row.context["end"]],
            "source_start": offset,
        }
        assert "context" not in payload
    assert len(pool.requests) == record.calls_dispatched == 2
    assert first != second
    assert [row.outcome for row in record.keywords] == [PICKED_NONE, PICKED]
    assert [row.context["user_text_sha256"] for row in record.keywords] == [
        sha(sent_text(call)) for call in double.calls
    ]
    (pick,) = selection.route_a_picks()
    assert (pick.requirement_id, pick.asset_ids) == ("R2", ("asset-1a",))
    request = freeze_reference_request(
        keywords,
        job_id="sensefix",
        ledger_sha256=sha(raw),
        destination="local",
        max_bundle_bytes=1024,
        per_keyword_max_references=1,
        picks={pick.requirement_id: pick},
        catalogue_only=True,
    )
    assert [(row.requirement_id, row.concept_id) for row in request.keywords] == [
        ("R2", pick.concept_id)
    ]


@pytest.mark.asyncio
async def test_equal_composed_queries_mark_their_own_ledger_occurrences(project_tmp: Path) -> None:
    raw = "Une boutique nommée rose blanche vend une rose blanche"
    original = original_prompt_envelope("original-prompt", raw)
    rows: list[dict[str, Any]] = []
    for context in ("nommée ", "vend une "):
        parent = len(rows)
        rows.extend(
            (
                {
                    "kind": "entity",
                    "excerpt": "rose",
                    "left_context": context,
                    "right_context": " blanche",
                    "change_kind": "object_add",
                    "plain_noun_phrase": True,
                },
                {
                    "kind": "attribute",
                    "excerpt": "blanche",
                    "left_context": context + "rose ",
                    "right_context": "",
                    "change_kind": "attribute",
                    "depends_on": [parent],
                    "negative_target": "none",
                },
            )
        )
    payload = decode_planner_reply(
        {
            "contract_version": "6",
            "stage": "requirement_planning",
            "coverage_complete": True,
            "source_selectors": [],
            "non_visual": [
                {"segment": 0, "excerpt": text, "left_context": "", "right_context": ""}
                for text in ("Une boutique nommée", "vend une")
            ],
            "requirements": [
                dict(row, segment=0, atomic=True, polarity="affirmative", role="final")
                for row in rows
            ],
        },
        "v16",
    )
    analysis = analyse_planner_reply(original, payload, edit_instruction=False)
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(planner_attempt(),),
        order_verdicts=None,
        edit_instruction=False,
        analysis=analysis,
    )
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED, ledger.diagnostics
    ledger = attach_language_record(
        ledger,
        payload,
        original,
        max_quote_characters=FIELDS_QUOTE_LIMIT,
        source_spans=analysis.source_spans,
    )
    keywords = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=required_planner(planner_settings()),
        settings=retrieval_settings(),
    ).requested
    sources = PromptSources({"original": raw}, {"original": original.sha256})
    stage, _, double, _ = stage_for(
        project_tmp,
        same(of=1),
        same("C1", of=1),
        selection={**USE_CONTEXT, "missing_context": "skip"},
    )

    selection, record = await run(stage, list(keywords), sources=sources)

    assert record.calls_dispatched == 2
    assert sent_text(double.calls[0]) != sent_text(double.calls[1])
    offsets = (raw.index("rose"), raw.rindex("rose"))
    for sent, start in zip(payloads(double.calls), offsets, strict=True):
        assert sent["query"] == "rose blanche"
        assert sent["judged_use"] == {
            "before": raw[:start],
            "text": "rose",
            "after": raw[start + len("rose") :],
            "source_start": start,
        }
    (pick,) = selection.route_a_picks()
    assert pick.requirement_id == keywords[1].requirement_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw", "kind", "entity", "modifier", "stale"),
    [
        ("A lantern green", "attribute", "lantern", "green", False),
        ("A shop Meridian", "identity", "shop", "Meridian", False),
        ("A lantern green", "attribute", "lantern", "green", True),
    ],
    ids=("one-use-attribute", "one-use-identity", "stale-span"),
)
async def test_composed_query_marks_only_bound_source_text(
    project_tmp: Path, raw: str, kind: str, entity: str, modifier: str, stale: bool
) -> None:
    original, ledger = prose_ledger(raw, [("entity", entity, None), (kind, modifier, [0])])
    (item,) = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=required_planner(planner_settings()),
        settings=retrieval_settings(),
    ).requested
    # Keep the old offsets and use a self-consistent source digest so the marker must check the cut.
    source = f"A large {raw[2:]}" if stale else raw
    sources = PromptSources({"original": source}, {"original": sha(source)})
    stage, _, double, _ = stage_for(project_tmp, same(of=1), selection=USE_CONTEXT)

    await run(stage, [item], sources=sources)

    (sent,) = payloads(double.calls)
    assert sent["query"] == f"{entity} {modifier}"
    if stale:
        assert sent["judged_use"] is None
        assert sent["context"] == source
    else:
        start = raw.index(entity)
        assert sent["judged_use"] == {
            "before": raw[:start],
            "text": entity,
            "after": raw[start + len(entity) :],
            "source_start": start,
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "moved", "changed_source", "context_off", "skip"])
async def test_unknown_occurrence_is_explicit_when_the_profile_allows_a_call(
    project_tmp: Path, case: str
) -> None:
    original = "A girl called rose holds a rose."
    raw = (
        "A young girl called rose holds a rose."
        if case in {"moved", "changed_source"}
        else original
    )
    offset = original.rindex("rose")
    bound_digest = sha(original) if case == "changed_source" else sha(raw)
    sources = PromptSources({"original": raw}, {"original": bound_digest})
    span = None if case in {"missing", "skip"} else (offset, offset + len("rose"))
    selection = {
        **USE_CONTEXT,
        "missing_context": "skip" if case == "skip" else "keyword_only",
        "context_mode": "none" if case == "context_off" else "keyword_sentence",
    }
    stage, _, double, _ = stage_for(project_tmp, same(of=1), selection=selection)

    item = replace(keyword(1, "rose"), source_span=span, source_span_text="rose")
    _, record = await run(stage, [item], sources=sources)

    if case == "skip":
        assert not double.calls and record.keywords[0].outcome == CONTEXT_UNAVAILABLE
        return
    (payload,) = payloads(double.calls)
    assert payload["judged_use"] is None
    assert payload.get("context") == (raw if case == "moved" else None)


@pytest.mark.asyncio
async def test_restoration_does_not_move_the_original_span(project_tmp: Path) -> None:
    raw = "A cafe named cafee now sells cafee."
    corrected = "A café named café now sells café."
    query, restored = "cafee", "café"
    offset = raw.rindex(query)
    moved_offset = corrected.rindex(restored)
    assert moved_offset != offset
    sources = PromptSources({"original": raw}, {"original": sha(raw)})
    keywords = [
        replace(keyword(i, query), source_span=(start, start + len(query)), source_span_text=query)
        for i, start in enumerate((offset, moved_offset), start=1)
    ]
    pool = PoolDouble(default=[concept(1)], restored=restored)
    stage, _, double, _ = stage_for(
        project_tmp, same("C1", of=1), same(of=1), pool=pool, selection=USE_CONTEXT
    )

    await run(stage, keywords, sources=sources)

    valid, stale = payloads(double.calls)
    assert valid["restored_query"] == stale["restored_query"] == restored
    assert valid["judged_use"]["source_start"] == offset
    assert valid["judged_use"]["text"] == query
    assert stale["judged_use"] is None


@pytest.mark.asyncio
async def test_a_narrowed_window_is_recomputed_from_the_recorded_keyword_span(
    project_tmp: Path,
) -> None:
    long = "đèn lồng đỏ " * 12 + "nón lá " + "thuyền xanh " * 12 + "."
    sources = PromptSources({"original": long}, {"original": sha(long)})
    start = long.index("nón lá")
    item = replace(keyword(1, "nón lá"), source_span=(start, start + len("nón lá")))
    stage, _, fake, _ = stage_for(
        project_tmp, same("C1", of=1), selection={**CONTEXT, "context_max_characters": 60}
    )

    _, record = await run(stage, [item], sources=sources)

    block = record.as_record()["keywords"][0]["context"]
    sentence = payloads(fake.calls)[0]["context"]
    assert 6 <= len(sentence) <= 60 and "nón lá" in sentence
    assert long[block["start"] : block["end"]] == sentence
    again = recompute_context(
        {"original": long}, "original", block["span_start"], block["span_end"], 60, sha(long)
    )
    assert not isinstance(again, ContextFailure)
    assert (again.start, again.end, again.sha256) == (block["start"], block["end"], block["sha256"])
    # Recomputing from the window itself would widen it: the keyword span is what is recorded.
    assert (block["span_start"], block["span_end"]) == (start, start + len("nón lá"))


@pytest.mark.asyncio
async def test_with_context_off_the_payload_is_the_measured_one_and_says_not_requested(
    project_tmp: Path,
) -> None:
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1))
    item = located(1, "khăn đóng", "khăn đóng")

    _, record = await run(stage, [item], sources=SOURCES)

    assert "context" not in payloads(fake.calls)[0]
    block = record.as_record()["keywords"][0]["context"]
    assert block["status"] == "not_requested" and block["user_text_sha256"] == sha(
        sent_text(fake.calls[0])
    )


@pytest.mark.asyncio
async def test_an_enhanced_keyword_takes_its_sentence_from_the_enhanced_prompt(
    project_tmp: Path,
) -> None:
    stage, _, fake, _ = stage_for(project_tmp, same("C1", of=1), selection=CONTEXT)
    item = located(1, "nón lá", "nón lá", source="caller_enhanced")

    _, record = await run(stage, [item], sources=SOURCES)

    assert payloads(fake.calls)[0]["context"] == "Cô gái cầm nón lá bên cầu."
    block = record.as_record()["keywords"][0]["context"]
    assert (block["source"], block["source_sha256"]) == ("caller_enhanced", sha(ENHANCED))


def missing_cases() -> list[Any]:
    return [
        pytest.param("no_offsets", id="no-offsets"),
        pytest.param("source_hash_mismatch", id="hash-mismatch"),
        pytest.param("no_source_text", id="no-source-text"),
        pytest.param("span_exceeds_limit", id="span-too-long"),
    ]


def broken(reason: str) -> tuple[Any, PromptSources | None, dict[str, Any]]:
    """A keyword and the sources that make the sentence unavailable for ``reason``."""

    item = located(1, "khăn đóng", "khăn đóng")
    if reason == "no_offsets":
        return replace(item, source_span=None), SOURCES, {}
    if reason == "source_hash_mismatch":
        wrong = PromptSources(SOURCES.texts, {**SOURCES.sha256, "original": sha("another")})
        return item, wrong, {}
    if reason == "no_source_text":
        return item, None, {}
    return item, SOURCES, {"context_max_characters": 3}


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", missing_cases())
async def test_keyword_only_still_calls_without_the_sentence_and_says_why(
    project_tmp: Path, reason: str
) -> None:
    item, sources, overrides = broken(reason)
    stage, _, fake, _ = stage_for(
        project_tmp,
        same("C1", of=1),
        selection={**CONTEXT, **overrides, "missing_context": "keyword_only"},
    )

    _, record = await run(stage, [item], sources=sources)

    assert len(fake.calls) == 1 and "context" not in payloads(fake.calls)[0]
    row = record.as_record()["keywords"][0]
    assert row["outcome"] == PICKED
    assert row["context"]["status"] == CONTEXT_UNAVAILABLE_KEYWORD_ONLY
    assert row["context"]["reason"] == reason
    assert row["context"]["user_text_sha256"] == sha(sent_text(fake.calls[0]))
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", missing_cases())
async def test_skip_makes_no_call_spends_no_cap_and_lets_a_later_keyword_use_it(
    project_tmp: Path, reason: str
) -> None:
    item, sources, overrides = broken(reason)
    good = located(2, "nón lá", "nón lá")
    stage, _store, fake, _ = stage_for(
        project_tmp,
        same("C1", of=1),
        selection={**CONTEXT, **overrides, "missing_context": "skip", "max_calls_per_job": 1},
    )

    _, record = await run(stage, [item, good], sources=sources)

    first = record.keywords[0].as_record()
    assert first["outcome"] == CONTEXT_UNAVAILABLE and first["detail"] == reason
    assert first["calls"] == 0 and first["context"] == {
        "status": "context_unavailable",
        "reason": reason,
    }
    if reason == "no_offsets":
        # Only the first keyword lacks offsets: the unspent cap serves the second one.
        assert len(fake.calls) == 1 and record.keywords[1].outcome == PICKED
        assert record.calls_dispatched == 1 and record.ledger_calls == 1
    else:
        # The limit, the digest or the missing text hits the second keyword too: nothing is spent.
        assert len(fake.calls) == 0 and record.calls_dispatched == 0
    assert isinstance(parse_record(record.as_record()), ConceptSelectionRecord)


@pytest.mark.asyncio
async def test_the_cap_is_never_exceeded_whatever_the_context_policy(project_tmp: Path) -> None:
    for policy in ("skip", "keyword_only"):
        stage, _, fake, _ = stage_for(
            project_tmp / policy,
            *[same("C1", of=1)] * 4,
            selection={**CONTEXT, "missing_context": policy, "max_calls_per_job": 2},
        )
        items = [
            replace(item, source_span=None if i % 2 else item.source_span)
            for i, item in enumerate(four())
        ]

        _, record = await run(stage, items, sources=SOURCES)

        assert record.calls_dispatched == len(fake.calls) <= 2


# --- the schema versions ------------------------------------------------------------------------


def v2_document(record: Any) -> dict[str, Any]:
    """The record as a version-2 writer left it: retired provider spelling, version 2."""

    return stored_document(record, "2")


def stored_document(record: Any, version: str) -> dict[str, Any]:
    """The record as an older writer stored it (decision 456: the spelling follows the version)."""

    document = json.loads(json.dumps(record.as_record()))
    document["record_version"] = version
    document["provider_id"] = RETIRED_SPELLING[document["provider_id"]]
    return document


@pytest.mark.asyncio
async def test_a_stored_version_two_record_parses_and_the_writer_never_emits_a_retired_id(
    project_tmp: Path,
) -> None:
    stage, _, _, _ = stage_for(project_tmp, same("C1", of=1))
    _, record = await run(stage, [located(1, "khăn đóng", "khăn đóng")], sources=SOURCES)
    written = record.as_record()

    assert written["record_version"] == CURRENT_RECORD_VERSION == "3"
    assert (
        written["provider_id"] in PROVIDERS
        and written["provider_id"] not in RETIRED_SPELLING.values()
    )
    stored = parse_record(stored_document(record, "2"))
    assert isinstance(stored, ConceptSelectionRecord)
    assert (stored.record_version, stored.provider_id) == (
        "2",
        RETIRED_SPELLING[written["provider_id"]],
    )
    # A spelling never parses under the other version's rule.
    with pytest.raises(ValidationError):
        parse_record({**stored_document(record, "3")})
    with pytest.raises(ValidationError):
        parse_record({**written, "provider_id": RETIRED_SPELLING[written["provider_id"]]})
    with pytest.raises(ValidationError):
        parse_record({**stored_document(record, "2"), "provider_id": written["provider_id"]})


@pytest.mark.asyncio
async def test_a_version_one_record_still_parses_and_carries_none_of_the_new_fields(
    project_tmp: Path,
) -> None:
    stage, _, _, _ = stage_for(project_tmp, same("C1", of=1))
    _, record = await run(stage, [located(1, "khăn đóng", "khăn đóng")], sources=SOURCES)
    document = v2_document(record)
    for key in (
        "record_version",
        "order_policy",
        "context_mode",
        "context_max_characters",
        "missing_context",
        "pool_concurrency",
        "reply_excerpt_bytes",
    ):
        del document[key]
    for row in document["keywords"]:
        for key in ("pool_rank", "rank_score", "context"):
            del row[key]

    parsed = parse_record(document)

    assert isinstance(parsed, ConceptSelectionRecord) and parsed.record_version == "1"


@pytest.mark.asyncio
async def test_a_malformed_version_two_record_is_refused(project_tmp: Path) -> None:
    stage, _, _, _ = stage_for(project_tmp, same("C1", of=1), selection=CONTEXT)
    _, record = await run(stage, [located(1, "khăn đóng", "khăn đóng")], sources=SOURCES)
    good = v2_document(record)
    assert isinstance(parse_record(good), ConceptSelectionRecord)

    def mutated(path: list[str | int], value: Any) -> dict[str, Any]:
        document = json.loads(json.dumps(good))
        node: Any = document
        for part in path[:-1]:
            node = node[part]
        if value is KeyError:
            del node[path[-1]]
        else:
            node[path[-1]] = value
        return document

    bad = [
        mutated(["order_policy"], KeyError),
        mutated(["order_policy"], "random"),
        mutated(["context_mode"], "sentence"),
        mutated(["missing_context"], "drop"),
        mutated(["pool_concurrency"], 0),
        mutated(["keywords", 0, "context"], None),
        mutated(["keywords", 0, "context", "sha256"], "z" * 64),
        mutated(["keywords", 0, "context", "start"], KeyError),
        mutated(["keywords", 0, "context", "end"], 0),
        mutated(["keywords", 0, "context", "status"], "unknown"),
        mutated(["keywords", 0, "context", "reason"], "no_offsets"),
        mutated(["record_version"], "1"),
        mutated(["record_version"], "4"),
        mutated(["provider_id"], "unknown"),
    ]
    for document in bad:
        with pytest.raises(ValidationError):
            parse_record(document)


def test_the_segments_the_stage_cuts_from_are_the_planners_own() -> None:
    held = segments_of(VI, sha(VI))
    assert not isinstance(held, ContextFailure)
    assert [item.text for item in held] == [
        "Một người đàn ông mặc áo dài đội khăn đóng đứng trước đình làng.",
        "Cạnh ông là cô gái cầm nón lá.",
    ]
