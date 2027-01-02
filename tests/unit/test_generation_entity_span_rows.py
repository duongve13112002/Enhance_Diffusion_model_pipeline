"""Generation retrieval replay through the real ledger and reader with labelled provider doubles."""

from __future__ import annotations

import json
import unicodedata
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import generation_keywords
from image_correction.config import GenerationRetrievalSettings
from image_correction.generation_retrieval import (
    GenerationKeywordSet,
    build_generation_keyword_set,
    build_retrieval_request,
    keyword_decisions,
)
from image_correction.generation_untrusted_keywords import JUDGE_TEMPLATE_ID
from image_correction.language_fields import CountReading
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.reader_judges import reader_judge
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    LanguageImageRecord,
    RequirementLedger,
)
from tests.support.generation_prose import Item, prose_ledger
from tests.unit.test_generation_polarity_admission import _judge, _runtime
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings
from tests.unit.test_generation_retrieval_attacks import _set
from tests.unit.test_generation_untrusted_keywords import PHO, judge_replying

VN_01 = (
    "Một người phụ nữ lớn tuổi mặc áo tứ thân, đội nón quai thao, ngồi bên chum nước cạnh sân gạch."
)
VN_04 = "mot co gai dung tren cau vang o ba na, troi nang dep"
PHO_ITEMS: list[Item] = [
    ("entity", "phở bò", []),
    ("attribute", "Một bát", [0]),
    ("attribute", "nóng", [0]),
    ("relation", "có", [0, 4, 5, 7]),
    ("entity", "hành lá", []),
    ("entity", "thịt tái", []),
    ("relation", "và", [5, 7]),
    ("entity", "chanh", []),
    ("relation", "đặt trên", [0, 9]),
    ("entity", "bàn gỗ", []),
    ("global", "ở quán vỉa hè", []),
]


def _read(
    prompt: str,
    keywords: GenerationKeywordSet,
    verdicts: Any,
    *,
    enabled: bool = True,
    enhanced: str | None = None,
    mutate: Any = None,
) -> tuple[GenerationKeywordSet, dict[str, Any], list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []
    reader = _runtime(judge_replying(verdicts, calls=calls, mutate=mutate))
    reader._settings.retrieval = retrieval_settings(entity_span_rows=enabled)
    result, record = _judge(reader, prompt, keywords, enhanced)
    return result, record, calls


def test_recorded_vn01_named_garment_and_headwear_reach_queries() -> None:
    original, ledger = prose_ledger(
        VN_01,
        [
            ("entity", "Một người phụ nữ", []),
            ("attribute", "lớn tuổi", [0]),
            ("relation", "mặc", [0, 3]),
            ("entity", "áo tứ thân", []),
            ("relation", "đội", [0, 5]),
            ("entity", "nón quai thao", []),
            ("event", "ngồi", [0]),
            ("relation", "bên", [0, 8]),
            ("entity", "chum nước", []),
            ("relation", "cạnh", [0, 10]),
            ("entity", "sân gạch", []),
        ],
    )
    after, _, calls = _read(VN_01, _set(original, ledger), "affirmed")
    queries = {item.query for item in after.requested}
    assert {"áo tứ thân", "nón quai thao"} <= queries
    assert len(calls) == 1


def test_recorded_vn02_composed_not_plain_and_exact_entity_affirmed() -> None:
    original, ledger = prose_ledger(PHO, PHO_ITEMS)
    after, record, calls = _read(
        PHO,
        _set(original, ledger),
        lambda text: "not_plain" if text == "Một bát phở bò nóng" else "affirmed",
    )
    assert record["entity_span_rows"] == ["G1"]
    assert len(calls) == 1
    assert [item.query for item in after.requested] == ["phở bò", "hành lá", "thịt tái", "chanh"]
    assert after.requested[0].stated_attributes == ()
    assert keyword_decisions(after)[0].code == "entity_span_affirmed"
    request = build_retrieval_request(
        after, job_id="gen-vn-02", max_bundle_bytes=100_000, per_keyword_max_references=1
    )
    assert [item.query for item in request.keywords] == ["phở bò", "hành lá", "thịt tái", "chanh"]


@pytest.mark.parametrize("provider", ["claude", "gemini"])
@pytest.mark.parametrize(
    ("entity_rows", "replay_prompt_sha", "expected"),
    [(True, False, "lamp"), (True, True, None), (False, False, "lamp bright")],
)
def test_cloud_manifest_admission_and_reply_pin_bind_different_inputs(
    provider: str, entity_rows: bool, replay_prompt_sha: bool, expected: str | None
) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    calls: list[str] = []

    def request_validated(**kwargs: Any) -> SimpleNamespace:
        """Cloud client double with a manifest containing only this job's original prompt."""
        admission_sha = kwargs["original_prompt_sha256"]
        calls.append(admission_sha)
        if admission_sha != original.sha256:
            raise QwenClientError("job_not_registered", "Test manifest refused the digest")
        payload = json.loads(kwargs["prompt"].user_text)
        reply_pin = payload["request_sha256"]
        assert (reply_pin != original.sha256) is entity_rows
        assert kwargs["expected_schema"]["properties"]["request_sha256"]["enum"] == [reply_pin]
        answer = judge_replying(
            lambda text: "not_plain" if entity_rows and text == prompt else "affirmed",
            mutate=lambda body: (
                {**body, "request_sha256": original.sha256} if replay_prompt_sha else body
            ),
        )(user_text=kwargs["prompt"].user_text)
        raw = OwnedRawResponse(
            owner_run_id=kwargs["owner_run_id"],
            stage=kwargs["call_kind"],
            content=answer.content,
            sha256=answer.sha256,
            utf8_bytes=len(answer.content.encode("utf-8")),
            response_id=None,
            model=answer.model,
            finish_reason="stop",
        )
        return SimpleNamespace(raw_responses=(raw,))

    client = SimpleNamespace(request_validated=request_validated)
    runtime = _runtime(None)
    runtime._second_reader = reader_judge(
        provider, lambda: nullcontext(client), profile_allow_cloud=True
    )
    runtime._settings.retrieval = retrieval_settings(entity_span_rows=entity_rows)
    after, record = _judge(runtime, prompt, _set(original, ledger, entity_span_rows=entity_rows))
    assert calls == [original.sha256]
    assert record["judge"]["calls"] == 1
    assert [item.query for item in after.requested] == ([expected] if expected else [])
    assert record["judge"]["failure"] == ("judge_reply_invalid" if replay_prompt_sha else None)


def test_recorded_vn04_keeps_accentless_names_and_no_numeral_fragment() -> None:
    original, ledger = prose_ledger(
        VN_04,
        [
            ("entity", "mot co gai", []),
            ("relation", "dung tren", [0, 2]),
            ("entity", "cau vang", []),
            ("relation", "o ba na", [2, 4]),
            ("entity", "ba na", []),
            ("global", "troi nang dep", []),
        ],
    )
    after, _, _ = _read(
        VN_04,
        _set(original, ledger),
        lambda text: "not_plain" if text == "mot co gai" else "affirmed",
    )
    assert [item.query for item in after.requested] == ["cau vang", "ba na"]


@pytest.mark.parametrize(
    ("parent", "entity", "asked"),
    [
        ("affirmed", "affirmed", "lamp bright"),
        ("not_plain", "affirmed", "lamp"),
        ("negated", "affirmed", None),
        ("unknown", "affirmed", None),
        ("not_plain", "unknown", None),
        ("not_plain", "negated", None),
        ("not_plain", "not_plain", None),
    ],
)
def test_exact_verdict_pair_and_closed_refusals(
    parent: str, entity: str, asked: str | None
) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    after, _, calls = _read(
        prompt, _set(original, ledger), lambda text: parent if text == prompt else entity
    )
    assert len(calls) == 1
    assert [item.query for item in after.requested] == ([asked] if asked is not None else [])
    if asked is None:
        assert keyword_decisions(after)[0].record()["stage"] in {"judge", "entity_span"}


@pytest.mark.parametrize(
    ("entity_verdict", "code"),
    [
        ("negated", "entity_span_negated"),
        ("unknown", "entity_span_unknown"),
        ("not_plain", "entity_span_not_plain"),
    ],
)
def test_affirmed_parent_refuses_its_unconfirmed_entity(entity_verdict: str, code: str) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    after, _, calls = _read(
        prompt,
        _set(original, ledger),
        lambda text: "affirmed" if text == prompt else entity_verdict,
    )
    assert len(calls) == 1
    assert after.requested == ()
    (decision,) = keyword_decisions(after)
    assert decision.code == code
    assert after.cap_reasons == (() if entity_verdict == "not_plain" else ("query_unsupported",))


@given(st.sampled_from(["éclair", "phở bò", "蓝灯", "лампа"]), st.booleans())
def test_request_equals_nfc_of_checked_raw_span(entity: str, decomposed: bool) -> None:
    form = "NFD" if decomposed else "NFC"
    raw_entity = unicodedata.normalize(form, entity)
    attribute = unicodedata.normalize(form, "très lumineux")
    prompt = attribute + " " + raw_entity
    original, ledger = prose_ledger(
        prompt, [("entity", raw_entity, []), ("attribute", attribute, [0])]
    )
    after, _, _ = _read(
        prompt, _set(original, ledger), lambda text: "affirmed" if text == entity else "not_plain"
    )
    (item,) = after.requested
    assert item.source_span is not None
    start, end = item.source_span
    assert item.query == unicodedata.normalize("NFC", prompt[start:end]) == entity


@given(st.sampled_from(["id", "offset", "digest", "verdict", "version"]))
def test_binding_mutations_never_add_an_entity_request(change: str) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    keywords = _set(original, ledger)
    if change == "offset":
        keywords = replace(keywords, keywords=(replace(keywords.keywords[0], source_span=(1, 4)),))

    def tamper(reply: dict[str, Any]) -> dict[str, Any]:
        if change == "id":
            reply["verdicts"][-1]["id"] = "N100"
        if change == "digest":
            reply["request_sha256"] = original.sha256
        if change == "verdict":
            reply["verdicts"][-1]["verdict"] = "unknown"
        if change == "version":
            reply["version"] = "2"
        return reply

    after, _, _ = _read(
        prompt, keywords, lambda text: "not_plain" if text == prompt else "affirmed", mutate=tamper
    )
    assert not after.requested


@pytest.mark.parametrize("whole_query", ["lamp", "lamp tall"])
@pytest.mark.parametrize("original_supported", [True, False])
def test_entity_row_deduplication_keeps_the_existing_affirmed_composed_keyword(
    whole_query: str, original_supported: bool
) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    keywords = _set(original, ledger)
    broad = keywords.keywords[0]
    whole = replace(broad, keyword_id="G2", query=whole_query, entity_span_query=None)
    if not original_supported:
        broad = replace(broad, status="query_unsupported")
    keywords = replace(keywords, keywords=(broad, whole))
    after, _, _ = _read(
        prompt, keywords, lambda text: "not_plain" if text == prompt else "affirmed"
    )
    assert [item.keyword_id for item in after.requested] == ["G2"]
    assert keyword_decisions(after)[0].code == (
        "judge_not_plain" if original_supported else "entity_span_duplicate"
    )
    assert after.cap_reasons == (() if original_supported else ("query_unsupported",))


@pytest.mark.parametrize("refusal_code", ["text_too_long", "query_binding_unsupported"])
@pytest.mark.parametrize("verdict", ["not_plain", "negated", "unknown", "affirmed"])
@pytest.mark.parametrize("form", ["direct", "alternate", "duplicate"])
def test_independently_refused_query_retains_its_cap_when_the_entity_is_not_plain(
    refusal_code: str, verdict: str, form: str
) -> None:
    entity = "Một bát phở bò"
    prompt = f"{entity} rất rất dài"
    original, ledger = prose_ledger(
        prompt, [("entity", entity, []), ("attribute", "rất rất", [0]), ("attribute", "dài", [0])]
    )
    binding = refusal_code == "query_binding_unsupported"
    keywords = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER.model_copy(update={"max_stated_items": 1}) if binding else PLANNER,
        settings=retrieval_settings(max_keyword_characters=128 if binding else 16),
    )
    (item,) = keywords.keywords
    assert item.status == "query_unsupported" and item.refusal_code == refusal_code
    assert item.entity_span_query == entity
    if form == "direct":
        direct = replace(item, entity_span_query=None, entity_span=None)
        keywords = replace(keywords, keywords=(direct,))
        after, _, calls = _read(prompt, keywords, verdict)
        assert calls == [] and after.requested == ()
        assert after.cap_reasons == ("query_unsupported",)
        assert keyword_decisions(after)[0].code == refusal_code
        return
    if form == "duplicate":
        sibling = replace(
            item,
            keyword_id="G2",
            status="request",
            query=entity,
            refusal_code=None,
            entity_span_query=None,
            entity_span=None,
        )
        keywords = replace(keywords, keywords=(item, sibling))

    def verdicts(reply: dict[str, Any]) -> dict[str, Any]:
        reply["verdicts"][0]["verdict"] = verdict
        return reply

    after, record, _ = _read(prompt, keywords, "affirmed", mutate=verdicts)
    assert record["judge"]["verdicts"][f"entity:{item.keyword_id}"] == verdict
    salvaged = verdict == "affirmed" and form == "alternate"
    expected_requests = [item.keyword_id] if salvaged else []
    if form == "duplicate":
        expected_requests = ["G2"]
    assert [row.keyword_id for row in after.requested] == expected_requests
    assert after.cap_reasons == (() if salvaged else ("query_unsupported",))
    if not salvaged:
        codes = {
            "not_plain": refusal_code,
            "negated": "entity_span_negated",
            "unknown": "entity_span_duplicate" if form == "duplicate" else "entity_span_unknown",
            "affirmed": "entity_span_duplicate",
        }
        assert keyword_decisions(after)[0].code == codes[verdict]


def test_refused_composed_keyword_does_not_reserve_a_duplicate_slot() -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    keywords = _set(original, ledger)
    (first,) = keywords.requested
    second = replace(first, keyword_id="G2", query="lamp tall")
    keywords = replace(keywords, keywords=(first, second))

    def give_first_entity_unknown(reply: dict[str, Any]) -> dict[str, Any]:
        rows = reply["verdicts"]
        assert len(rows) == 4
        rows[0]["verdict"] = "affirmed"
        rows[1]["verdict"] = "not_plain"
        rows[2]["verdict"] = "unknown"
        rows[3]["verdict"] = "affirmed"
        return reply

    after, _, _ = _read(prompt, keywords, "affirmed", mutate=give_first_entity_unknown)
    assert [(item.keyword_id, item.query) for item in after.requested] == [("G2", "lamp")]
    assert keyword_decisions(after)[0].code == "entity_span_unknown"


def test_profile_override_keeps_the_exact_baseline_reader_payload() -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    settings = retrieval_settings().model_dump()
    del settings["entity_span_rows"]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationRetrievalSettings.model_validate(settings)
    with pytest.raises(ValidationError, match="valid boolean"):
        retrieval_settings(entity_span_rows="true")
    off = _set(original, ledger, entity_span_rows=False)
    on = _set(original, ledger, entity_span_rows=True)
    disabled, record, actual = _read(prompt, off, "not_plain", enabled=False)
    assert not disabled.requested and record["judge"]["template_id"] == JUDGE_TEMPLATE_ID
    assert actual[0]["user_text"] == (
        '{"request_text": "lamp bright", "request_sha256": "'
        + original.sha256
        + '", "segments": [{"id": "N1", "source": "request", "text": "lamp bright", '
        '"negation_exposed": false}]}'
    )
    _, _, suppressed = _read(prompt, on, "not_plain", enabled=False)
    _, _, expanded = _read(prompt, on, "not_plain")
    assert {k: v for k, v in actual[0].items() if k != "timeout_seconds"} == {
        k: v for k, v in suppressed[0].items() if k != "timeout_seconds"
    }
    assert expanded[0]["user_text"] != actual[0]["user_text"]


@pytest.mark.parametrize(
    ("name", "adjective", "denial"),
    [
        ("lamp", "bright", "without lamp"),
        ("灯", "明亮", "没有灯"),
        ("лампа", "яркая", "без лампа"),
    ],
)
def test_negative_overlap_cannot_fall_back_to_an_entity(
    name: str, adjective: str, denial: str
) -> None:
    prompt = f"{denial} {adjective}"
    original, ledger = prose_ledger(
        prompt,
        [("entity", name, []), ("negative", denial, [0]), ("attribute", adjective, [0])],
        negation_quotes={1: denial},
        negative_targets={1: "predicate"},
    )
    after, _, calls = _read(prompt, _set(original, ledger), "not_plain")
    assert not after.requested
    assert all(
        "raw_span" not in row for call in calls for row in json.loads(call["user_text"])["segments"]
    )


def _tag_span(ledger: RequirementLedger, index: int, **fields: Any) -> RequirementLedger:
    record = ledger.language_fields
    assert record is not None
    items = tuple(
        item.model_copy(update=fields) if item.item == index else item for item in record.items
    )
    return ledger.model_copy(update={"language_fields": record.model_copy(update={"items": items})})


@pytest.mark.parametrize(
    "fields",
    [
        {"polarity": "negative"},
        {"polarity": "mixed"},
        {"polarity": None},
        {"image_index": LanguageImageRecord(index=1, start=5, end=11)},
    ],
)
def test_unsafe_dependant_blocks_the_entity_row(fields: dict[str, Any]) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    keywords = _set(original, _tag_span(ledger, 1, **fields))
    after, _, calls = _read(prompt, keywords, "not_plain")
    assert not after.requested
    assert all(
        "raw_span" not in row for call in calls for row in json.loads(call["user_text"])["segments"]
    )


@pytest.mark.parametrize("text", ["sign “Áo tứ thân”", "告示“食堂”", "плакат «Лампа»"])
def test_words_rendered_as_writing_cannot_earn_a_query(text: str) -> None:
    original, ledger = prose_ledger(text, [("entity", text, [])])
    # Labelled planner verdict. No runtime rule examines the wording or the writing system.
    after, _, calls = _read(
        text, _set(original, _tag_span(ledger, 0, plain_noun_phrase=False)), "affirmed"
    )
    assert not calls and not after.requested
    assert keyword_decisions(after)[0].code == "not_plain_noun_phrase"


def test_caller_entity_offsets_are_checked_in_the_caller_frame() -> None:
    prompt = "lamp dim"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "dim", [0])])
    enhanced = "bright lamp"
    caller = prose_ledger(enhanced, [("entity", "lamp", []), ("attribute", "bright", [0])])
    after, _, calls = _read(
        prompt,
        _set(original, ledger, caller=caller),
        lambda text: "affirmed" if text == "lamp" else "not_plain",
        enhanced=enhanced,
    )
    assert [item.source for item in after.requested] == ["original"]
    rows = [row for row in json.loads(calls[0]["user_text"])["segments"] if "raw_span" in row]
    assert [(row["source"], row["raw_span"]) for row in rows] == [
        ("request", [0, 4]),
        ("caller_prompt", [7, 11]),
    ]


@pytest.mark.parametrize("negative_first", [False, True])
def test_a_second_occurrence_with_a_negated_verdict_blocks_a_repeated_entity(
    negative_first: bool,
) -> None:
    prompt = "lamp bright"
    original, ledger = prose_ledger(prompt, [("entity", "lamp", []), ("attribute", "bright", [0])])
    keywords = _set(original, ledger)
    composed = keywords.keywords[0]
    negative = replace(composed, keyword_id="G2", query="lamp", entity_span_query=None)
    candidates = (negative, composed) if negative_first else (composed, negative)
    keywords = replace(keywords, keywords=candidates)

    def opposite_occurrences(reply: dict[str, Any]) -> dict[str, Any]:
        reply["verdicts"][0 if negative_first else 1]["verdict"] = "negated"
        return reply

    after, _, _ = _read(
        prompt,
        keywords,
        lambda text: "not_plain" if text == prompt else "affirmed",
        mutate=opposite_occurrences,
    )
    assert not after.requested
    assert {row.code for row in keyword_decisions(after)} == {
        "entity_span_negated",
        "negated_by_judge",
    }


def test_known_zero_count_cannot_be_stripped_from_the_entity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompt = "0 lamp bright"
    original, ledger = prose_ledger(
        prompt, [("entity", "lamp", []), ("count", "0", [0]), ("attribute", "bright", [0])]
    )
    (count,) = (item for item in ledger.requirements if item.kind.value == "count")
    monkeypatch.setattr(
        generation_keywords,
        "ledger_count_readings",
        lambda _: {count.id: CountReading("total", 0, None, "single", False)},
    )
    after, _, calls = _read(prompt, _set(original, ledger), "affirmed")
    assert after.requested == () and calls == []
    assert keyword_decisions(after)[0].code == "count_zero"


def test_coordinated_negation_withholds_both_candidates() -> None:
    prompt = "bright lamp. Neither chairs nor tables."
    original, ledger = prose_ledger(
        prompt,
        [
            ("entity", "lamp", []),
            ("attribute", "bright", [0]),
            ("negative", "Neither chairs", [3]),
            ("entity", "chairs", []),
            ("negative", "nor tables", [5]),
            ("entity", "tables", []),
        ],
        negation_quotes={2: "Neither", 4: "nor"},
        negative_items={3: "chairs", 5: "tables"},
        negative_targets={2: 3, 4: 5},
    )
    after, _, _ = _read(
        prompt, _set(original, ledger), lambda text: "affirmed" if text == "lamp" else "not_plain"
    )
    assert [item.query for item in after.requested] == ["lamp"]
    assert sum(row.code == "negated" for row in keyword_decisions(after)) == 2


def test_a_conditional_composed_request_stays_unproven_beside_an_affirmative_entity_verdict() -> (
    None
):
    prompt = "bright lamp only if it rains"
    original, ledger = prose_ledger(
        prompt,
        [
            ("entity", "lamp", []),
            ("attribute", "bright", [0]),
            ("relation", "only if it rains", [0]),
        ],
    )
    after, _, _ = _read(
        prompt, _set(original, ledger), lambda text: "affirmed" if text == "lamp" else "unknown"
    )
    assert after.requested == ()
    assert keyword_decisions(after)[0].code == "judge_unknown"


def test_a_non_affirmative_relation_dependant_blocks_a_disjoint_entity_row() -> None:
    prompt = "bright lamp near the window"
    original, ledger = prose_ledger(
        prompt,
        [
            ("entity", "lamp", []),
            ("attribute", "bright", [0]),
            ("relation", "near the window", [0]),
        ],
    )
    keywords = _set(original, _tag_span(ledger, 2, polarity="negative"))
    assert keywords.requested[0].query == "bright lamp"
    assert keywords.requested[0].entity_span_query is None


@pytest.mark.parametrize("with_attribute", [True, False], ids=["with-attribute", "entity-only"])
def test_recorded_gen_vn_02_direct_entity_count_noun_quote_recovers_subspan(
    with_attribute: bool,
) -> None:
    prompt = PHO if with_attribute else "Một bát phở bò"
    items: list[Item] = [("entity", "Một bát phở bò", [])]
    if with_attribute:
        items.append(("attribute", "nóng", [0]))
    original, ledger = prose_ledger(prompt, items)
    ledger = _tag_span(
        ledger,
        0,
        count=LanguageCountRecord(
            noun_quote="bát phở bò",
            basis="total",
            value=1,
            unit="single",
            digit_bound=False,
            start=0,
            end=14,
        ),
    )
    keyword_set = _set(original, ledger)
    assert keyword_set.requested[0].entity_span_query == "bát phở bò"
    assert keyword_set.requested[0].entity_span == (4, 14)
    assert keyword_set.requested[0].source_span == (0, 14)

    after, record, calls = _read(
        prompt,
        keyword_set,
        lambda text: "not_plain" if "Một" in text else "affirmed",
    )
    assert record["entity_span_rows"] == ["G1"]
    assert len(calls) == 1
    sent_rows = json.loads(calls[0]["user_text"])["segments"]
    entity_row = next(row for row in sent_rows if "raw_span" in row)
    assert entity_row["text"] == "bát phở bò"
    assert entity_row["raw_span"] == [4, 14]
    (kept,) = after.requested
    assert kept.query == "bát phở bò"
    assert kept.source_span == (4, 14)
    assert keyword_decisions(after)[0].code == "entity_span_affirmed"


@pytest.mark.parametrize("decomposed", [False, True], ids=["nfc", "nfd"])
def test_count_dependent_noun_quote_recovers_subspan_on_entity_and_nfd(decomposed: bool) -> None:
    form = "NFD" if decomposed else "NFC"
    quantity_entity = unicodedata.normalize(form, "Một bát phở bò")
    noun = unicodedata.normalize(form, "bát phở bò")
    prompt = f"{quantity_entity} {unicodedata.normalize(form, 'nóng')}"
    original, ledger = prose_ledger(
        prompt,
        [
            ("entity", quantity_entity, []),
            ("count", quantity_entity, [0]),
            ("attribute", unicodedata.normalize(form, "nóng"), [0]),
        ],
    )
    ledger = _tag_span(
        ledger,
        1,
        count=LanguageCountRecord(
            noun_quote=noun,
            basis="total",
            value=1,
            unit="single",
            digit_bound=False,
            start=0,
            end=len(quantity_entity),
        ),
    )
    keyword_set = _set(original, ledger)
    expected_start = len(unicodedata.normalize(form, "Một "))
    expected_end = len(quantity_entity)
    (candidate,) = keyword_set.requested
    assert candidate.entity_span_query == "bát phở bò"
    assert candidate.entity_span == (expected_start, expected_end)

    after, _, calls = _read(
        prompt,
        keyword_set,
        lambda text: "affirmed" if text == "bát phở bò" else "not_plain",
    )
    assert len(calls) == 1
    (kept,) = after.requested
    assert kept.source_span == (expected_start, expected_end)
    assert unicodedata.normalize("NFC", prompt[kept.source_span[0] : kept.source_span[1]]) == (
        "bát phở bò"
    )


def test_count_noun_quote_subspan_fails_closed_when_ambiguous_or_conflicting() -> None:
    prompt = "two cup or cup bright"
    original, ledger = prose_ledger(
        prompt,
        [
            ("entity", "two cup or cup", []),
            ("count", "two cup or cup", [0]),
            ("attribute", "bright", [0]),
        ],
    )
    # Ambiguous noun_quote ("cup" occurs twice inside entity): falls back to full entity span.
    ambiguous = _tag_span(
        ledger,
        1,
        count=LanguageCountRecord(
            noun_quote="cup",
            basis="total",
            value=2,
            unit="single",
            digit_bound=False,
            start=0,
            end=14,
        ),
    )
    assert _set(original, ambiguous).requested[0].entity_span_query == "two cup or cup"
    assert _set(original, ambiguous).requested[0].entity_span == (0, 14)

    # Conflicting noun_quotes across entity and dependent count items: falls back to full span.
    conflicting = _tag_span(
        ambiguous,
        0,
        count=LanguageCountRecord(
            noun_quote="cup or cup",
            basis="total",
            value=2,
            unit="single",
            digit_bound=False,
            start=0,
            end=14,
        ),
    )
    assert _set(original, conflicting).requested[0].entity_span_query == "two cup or cup"

    # Refused count item record is ignored for subspan extraction (status != "ok" or reasons).
    refused = _tag_span(ambiguous, 1, status="refused", reasons=("count_incomplete",))
    entity_req = next(item for item in refused.requirements if item.kind.value == "entity")
    assert (
        generation_keywords._count_noun_subspan(refused, entity_req, prompt, frozenset(), {})
        is None
    )

    # Non-affirmative count dependent blocks entity_span_query (and leaves entity without subspan).
    disjoint_prompt = "exactly two cup or cup bright"
    disjoint_orig, disjoint_ledger = prose_ledger(
        disjoint_prompt,
        [
            ("entity", "two cup or cup", []),
            ("count", "exactly two cup or cup", [0]),
            ("attribute", "bright", [0]),
        ],
    )
    negated = _tag_span(
        _tag_span(
            disjoint_ledger,
            1,
            count=LanguageCountRecord(
                noun_quote="cup or cup",
                basis="total",
                value=2,
                unit="single",
                digit_bound=False,
                start=0,
                end=22,
            ),
        ),
        1,
        polarity="negative",
    )
    assert _set(disjoint_orig, negated).requested[0].entity_span_query is None


def test_tampered_entity_span_outside_source_span_is_refused() -> None:
    prompt = "Một bát phở bò nóng"
    original, ledger = prose_ledger(
        prompt, [("entity", "Một bát phở bò", []), ("attribute", "nóng", [0])]
    )
    ledger = _tag_span(
        ledger,
        0,
        count=LanguageCountRecord(
            noun_quote="bát phở bò",
            basis="total",
            value=1,
            unit="single",
            digit_bound=False,
            start=0,
            end=14,
        ),
    )
    keyword_set = _set(original, ledger)
    tampered = replace(
        keyword_set,
        keywords=(
            replace(keyword_set.keywords[0], entity_span=(15, 19), entity_span_query="nóng"),
        ),
    )
    after, record, calls = _read(prompt, tampered, "affirmed")
    assert calls == []
    assert after.requested == ()
    assert record["judge"]["failure"] == "judge_failed"


def test_query_unsupported_long_composed_keyword_adopts_count_noun_subspan() -> None:
    prompt = "Một bát phở bò rất rất dài"
    original, ledger = prose_ledger(
        prompt,
        [("entity", "Một bát phở bò", []), ("attribute", "rất rất dài", [0])],
    )
    ledger = _tag_span(
        ledger,
        0,
        count=LanguageCountRecord(
            noun_quote="bát phở bò",
            basis="total",
            value=1,
            unit="single",
            digit_bound=False,
            start=0,
            end=14,
        ),
    )
    keyword_set = _set(original, ledger, max_keyword_characters=16)
    (candidate,) = keyword_set.keywords
    assert candidate.status == "query_unsupported"
    assert candidate.entity_span_query == "bát phở bò"
    assert candidate.entity_span == (4, 14)

    after, _, calls = _read(prompt, keyword_set, "affirmed")
    assert len(calls) == 1
    sent = json.loads(calls[0]["user_text"])["segments"][0]
    assert sent["text"] == "bát phở bò"
    assert sent["raw_span"] == [4, 14]
    (kept,) = after.requested
    assert kept.query == "bát phở bò"
    assert kept.source_span == (4, 14)
