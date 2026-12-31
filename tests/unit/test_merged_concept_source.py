"""R3-CONCEPT-WIRING C2: the product concept source, its evidence and its fail-closed rules.

The knowledge route is a labelled ``httpx.MockTransport`` double; nothing here is live retrieval.
"""

from __future__ import annotations

import asyncio
import gc
import json
import time
import unicodedata
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.concept_authority import LEDGER_NEGATIVE, STRUCTURAL_FAILED
from image_correction.concept_mentions import normalize_query
from image_correction.concept_retrieval_client import KnowledgeConceptClient
from image_correction.concept_retrieval_contracts import (
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    canonical_response_bytes,
)
from image_correction.config import ConceptRetrievalClientSettings
from image_correction.merged_concept_source import (
    CLIENT_UNAVAILABLE,
    DEADLINE_EXCEEDED,
    REQUEST_REFUSED,
    RESPONSE_REFUSED,
    UNEXPECTED_FAILURE,
    KnowledgeConceptSource,
    RetrievedConceptEvidence,
    RetrievedConcepts,
    rehydrate,
)
from image_correction.merged_vlm_contract import MergedVlmLimits, RetrievedConcept
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

SHA = "c" * 64
# A profile value in production (merged_vlm.concepts.retrieval_seconds); the tests state theirs.
DEADLINE = 5.0
LIMITS = MergedVlmLimits(
    max_concepts_per_call=3, description_max_characters=80, max_reason_characters=60
)
IDENTITY = {
    "snapshot_id": "rev-7",
    "catalogue_sha256": SHA,
    "embedder_identity_sha256": SHA,
    "reranker_identity_sha256": SHA,
    "restorer_identity_sha256": SHA,
    "profile_sha256": SHA,
}


def entry(concept_id: str, **changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "concept_id": concept_id,
        "name": concept_id.replace("-", " "),
        "description": "a concept",
        "origin": "plain",
        "rank": 1,
        "rerank_probability": 0.8,
        "raw_cosine": 0.4,
        "mention_spans": [],
        "asset_ids": [f"asset-{concept_id}"],
    }
    return {**base, **changes}


def answer(
    request: ConceptRetrievalRequest, concepts: list[dict[str, Any]]
) -> ConceptRetrievalResponse:
    ranked = [{**item, "rank": index + 1} for index, item in enumerate(concepts)]
    return ConceptRetrievalResponse.model_validate(
        {
            "contract_version": "concept-retrieval-v3",
            "job_id": request.job_id,
            "request_sha256": request.sha256(),
            "status": "ok",
            "failure": None,
            "identity": IDENTITY,
            "concepts": ranked,
            "seconds": 0.25,
        }
    )


def envelope(text: str) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def client_with(handler: Callable[[httpx.Request], httpx.Response]) -> KnowledgeConceptClient:
    configured = ConceptRetrievalClientSettings.model_validate(
        {
            "base_url": "http://127.0.0.1:8090",
            "allow_remote_endpoint": False,
            "api_key_file": ".secrets/knowledge-concepts.key",
            "tls_ca_bundle_file": None,
            "connect_timeout_seconds": 1.0,
            "retrieval_seconds": 2.0,
            "max_response_bytes": 65_536,
        }
    )
    return KnowledgeConceptClient(
        configured,
        authorization=b"Bearer test-key-0123456789",
        ca_bundle=None,
        transport=httpx.MockTransport(handler),
    )


def serving(
    build: Callable[[ConceptRetrievalRequest], ConceptRetrievalResponse],
) -> KnowledgeConceptSource:
    def handler(received: httpx.Request) -> httpx.Response:
        request = ConceptRetrievalRequest.model_validate(json.loads(received.content))
        return httpx.Response(
            200,
            content=canonical_response_bytes(build(request)),
            headers={"content-type": "application/json"},
        )

    return KnowledgeConceptSource(client_with(handler), LIMITS, deadline_seconds=DEADLINE)


def fetch(source: KnowledgeConceptSource, text: str, job: str = "job-1") -> RetrievedConcepts:
    # Labelled wire fixture: an explicit full-span reading, except this registered multi-quote case.
    quotes = ("pho bo", "bun cha") if text == "pho bo and bun cha" else (text,)
    return asyncio.run(source.concepts(original=envelope(text), job_id=job, model_quotes=quotes))


def request_for(text: str) -> ConceptRetrievalRequest:
    return ConceptRetrievalRequest(
        contract_version="concept-retrieval-v3",
        job_id="job-1",
        text=text,
        model_quotes=("pho bo", "bun cha") if text == "pho bo and bun cha" else (text,),
    )


def item(start: int | None, end: int | None, polarity: str = "affirmative", **changes: Any) -> Any:
    """One planner item of the checked language-fields record (a labelled double)."""

    return SimpleNamespace(
        start=start,
        end=end,
        polarity=polarity,
        status=changes.get("status", "ok"),
        reasons=changes.get("reasons", ()),
    )


def ledger_for(*excerpts: str, items: list[Any] | None = None) -> Any:
    """A ledger double; ``items`` None is a ledger without the language-fields record."""

    return SimpleNamespace(
        requirements=tuple(
            SimpleNamespace(id=f"req-{index}", source=SimpleNamespace(excerpt=excerpt))
            for index, excerpt in enumerate(excerpts)
        ),
        language_fields=None if items is None else SimpleNamespace(items=tuple(items)),
    )


@pytest.mark.parametrize("polarity", ["affirmative", "negative", "unknown"])
def test_nfc_quote_binding_keeps_the_model_polarity_in_its_raw_offset_frame(polarity: str) -> None:
    raw = "x e\u0301"
    request = request_for(raw).model_copy(update={"model_quotes": ("é",)})
    response = answer(request, [entry("accent", mention_spans=[{"start": 2, "end": 3}])])
    concepts = rehydrate(response, request, LIMITS)
    ledger = ledger_for("é", items=[item(2, 4, polarity)])
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert inputs.binding.targets_of("accent") == ("req-0",)
    expected = {} if polarity == "affirmative" else {"accent": LEDGER_NEGATIVE}
    assert dict(inputs.rule_net) == expected


def test_model_quote_count_is_not_clamped_by_the_per_concept_wire_span_limit() -> None:
    quotes = tuple(f"({index})" for index in range(20))
    text = " ".join(quotes)
    request = request_for(text).model_copy(update={"model_quotes": quotes})
    request = ConceptRetrievalRequest.model_validate(request.model_dump(mode="python"))
    response = answer(request, [entry("first", mention_spans=[{"start": 0, "end": 3}])])
    concepts = rehydrate(response, request, LIMITS)
    assert len(concepts) == 1 and concepts[0].mention_texts == ("(0)",)


def test_a_response_becomes_evidence_objects_with_their_summary() -> None:
    text = "pho bo and bun cha"
    request = request_for(text)
    source = serving(
        lambda received: answer(
            received,
            [
                entry("pho-bo", mention_spans=[{"start": 0, "end": 6}]),
                entry("bun-cha", mention_spans=[{"start": 11, "end": 18}]),
            ],
        )
    )
    found = fetch(source, text)
    assert [item.concept_id for item in found] == ["pho-bo", "bun-cha"]
    first = found[0]
    assert isinstance(first, RetrievedConceptEvidence)
    assert (first.mention_spans, first.mention_texts) == (((0, 6),), ("pho bo",))
    assert found[1].mention_texts == ("bun cha",)  # type: ignore[attr-defined]
    assert found.retrieval is not None
    assert (found.retrieval.status, found.retrieval.sent) == ("ok", 2)
    assert found.retrieval.identity == IDENTITY
    # The request side sees only the plain concept fields.
    assert (first.name, first.description) == ("pho bo", "a concept")
    assert request.text == text


def test_a_failed_answer_returns_no_concepts_and_keeps_the_code() -> None:
    def refuse(received: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        return ConceptRetrievalResponse.model_validate(
            {
                "contract_version": "concept-retrieval-v3",
                "job_id": received.job_id,
                "request_sha256": received.sha256(),
                "status": "failed",
                "failure": "catalogue_unusable",
                "identity": None,
                "concepts": [],
                "seconds": 0.0,
            }
        )

    found = fetch(serving(refuse), "pho bo")
    assert found == ()
    assert found.retrieval is not None
    assert (found.retrieval.status, found.retrieval.failure) == ("failed", "catalogue_unusable")


def test_a_transport_failure_returns_no_concepts_and_never_raises() -> None:
    def broken(received: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=received)

    found = fetch(
        KnowledgeConceptSource(client_with(broken), LIMITS, deadline_seconds=DEADLINE), "pho bo"
    )
    assert found == ()
    assert found.retrieval is not None
    assert found.retrieval.failure == "knowledge_transport_failed"


def test_a_prompt_the_wire_refuses_and_a_bad_job_id_return_no_concepts() -> None:
    source = serving(lambda received: answer(received, []))
    bad_job = fetch(source, "pho bo", job="bad job")
    assert bad_job.retrieval is not None and bad_job.retrieval.failure == REQUEST_REFUSED
    oversized = SimpleNamespace(raw_content="x" * 65_537)
    found = asyncio.run(
        source.concepts(original=oversized, job_id="job-1")  # type: ignore[arg-type]
    )
    assert found.retrieval is not None
    assert found.retrieval.failure == REQUEST_REFUSED


def test_more_concepts_than_the_profile_allows_is_refused() -> None:
    many = [entry(f"c-{index}") for index in range(4)]
    found = fetch(serving(lambda received: answer(received, many)), "pho bo")
    assert found == ()
    assert found.retrieval is not None
    assert found.retrieval.failure == RESPONSE_REFUSED


@pytest.mark.parametrize(
    "bad",
    [
        entry("c-1", mention_spans=[{"start": 0, "end": 99}]),
        entry("c-1", mention_spans=[{"start": 3, "end": 4}]),
        entry("c-1", name="two\nlines"),
        entry("c-1", description="bad\x07description"),
    ],
)
def test_an_entry_this_side_cannot_hold_refuses_the_whole_response(bad: dict[str, Any]) -> None:
    found = fetch(serving(lambda received: answer(received, [bad])), "pho bo, no")
    assert found == ()
    assert found.retrieval is not None
    assert found.retrieval.failure == RESPONSE_REFUSED


def test_an_unexpected_error_in_retrieval_is_closed_and_cancellation_is_not() -> None:
    source = serving(lambda received: answer(received, []))

    async def explode(request: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        raise RuntimeError("secret detail")

    source._client.retrieve = explode  # type: ignore[method-assign]
    found = fetch(source, "pho bo")
    assert found.retrieval is not None
    assert found.retrieval.failure == UNEXPECTED_FAILURE
    assert "secret" not in repr(found.retrieval)

    async def cancel(request: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        raise asyncio.CancelledError

    source._client.retrieve = cancel  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        fetch(source, "pho bo")


def evidence(concept_id: str, text: str, spans: list[tuple[int, int]], **changes: Any) -> Any:
    normalized = normalize_query(text).text
    return RetrievedConceptEvidence(
        concept_id=concept_id,
        name=concept_id,
        description="",
        origin=changes.get("origin", "plain"),
        rank=1,
        rerank_probability=0.5,
        raw_cosine=0.1,
        mention_spans=tuple(spans),
        mention_texts=tuple(normalized[start:end] for start, end in spans),
        asset_ids=changes.get("asset_ids", ()),
        frame_exact=changes.get("frame_exact", True),
    )


def edit_source() -> KnowledgeConceptSource:
    return serving(lambda received: answer(received, []))


def test_an_edit_binds_a_concept_to_the_requirement_that_quotes_its_mention() -> None:
    ledger = ledger_for("hat", "keep the red shirt", items=[item(6, 9)])
    concepts = [evidence("hat", "add a hat to the child", [(6, 9)])]
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert inputs.binding.targets_of("hat") == ("req-0",)
    assert dict(inputs.rule_net) == {}


def test_a_mention_inside_a_non_affirmative_ledger_item_is_ledger_negative() -> None:
    text = "no onion in the soup"
    ledger = ledger_for("onion", items=[item(3, 8, "negative"), item(9, 20)])
    concepts = [evidence("onion", text, [(3, 8)])]
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert inputs.binding.targets_of("onion") == ("req-0",)
    assert dict(inputs.rule_net) == {"onion": LEDGER_NEGATIVE}


def test_a_mention_inside_an_affirmative_ledger_item_is_left_to_the_merged_call() -> None:
    text = "a hat, no scarf"
    ledger = ledger_for(text, items=[item(2, 5), item(10, 15, "negative")])
    concepts = [evidence("hat", text, [(2, 5)]), evidence("scarf", text, [(10, 15)])]
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert dict(inputs.rule_net) == {"scarf": LEDGER_NEGATIVE}


def test_a_concept_with_spans_and_no_record_is_unverified() -> None:
    text = "a hat"
    inputs = edit_source().edit_inputs(
        ledger=ledger_for(text), concepts=[evidence("hat", text, [(2, 5)])]
    )
    assert dict(inputs.rule_net) == {"hat": STRUCTURAL_FAILED}


def test_an_unlocated_item_does_not_override_another_exact_model_binding() -> None:
    text = "a hat and a cap"
    ledger = ledger_for(text, items=[item(2, 5), item(None, None, "unknown")])
    concepts = [evidence("hat", text, [(2, 5)])]
    assert dict(edit_source().edit_inputs(ledger=ledger, concepts=concepts).rule_net) == {}


@pytest.mark.parametrize("polarity", ["negative", "mixed", "unknown"])
def test_every_non_affirmative_polarity_and_a_refused_item_deny_the_overlap(polarity: str) -> None:
    text = "hat"
    concepts = [evidence("hat", text, [(0, 3)])]
    for ledger_item in (
        item(0, 3, polarity),
        item(0, 3, status="refused"),
        item(0, 3, reasons=("span_unproven",)),
    ):
        ledger = ledger_for(text, items=[ledger_item])
        net = edit_source().edit_inputs(ledger=ledger, concepts=concepts).rule_net
        expected = (
            LEDGER_NEGATIVE
            if ledger_item.status == "ok" and not ledger_item.reasons
            else STRUCTURAL_FAILED
        )
        assert dict(net) == {"hat": expected}


def test_a_span_that_is_not_in_the_raw_frame_is_read_as_spanless() -> None:
    text = "a hat"
    ledger = ledger_for(text, items=[item(0, 5, "negative")])
    concepts = [evidence("hat", text, [(2, 5)], frame_exact=False)]
    net = edit_source().edit_inputs(ledger=ledger, concepts=concepts).rule_net
    assert dict(net) == {"hat": STRUCTURAL_FAILED}


@pytest.mark.parametrize("origin", ["whole_only", "restored_only"])
def test_a_spanless_concept_acts_only_when_every_item_is_a_located_affirmative_one(
    origin: str,
) -> None:
    text = "a hat"
    concepts = [evidence("hat", text, [], origin=origin)]
    clean = ledger_for(text, items=[item(0, 5)])
    assert dict(edit_source().edit_inputs(ledger=clean, concepts=concepts).rule_net) == {
        "hat": STRUCTURAL_FAILED
    }
    for items in (
        None,
        [],
        [item(0, 5), item(None, None)],
        [item(0, 5), item(6, 9, "negative")],
    ):
        ledger = ledger_for(text, items=items)
        net = edit_source().edit_inputs(ledger=ledger, concepts=concepts).rule_net
        assert dict(net) == {"hat": STRUCTURAL_FAILED}


@pytest.mark.parametrize("origin", ["whole_only", "restored_only"])
def test_a_concept_without_a_source_span_stays_unbound(origin: str) -> None:
    ledger = ledger_for("add a hat to the child")
    concepts = [evidence("hat", "add a hat to the child", [], origin=origin)]
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert inputs.binding.targets_of("hat") == ()


def test_a_plain_concept_object_without_evidence_is_unbound_never_guessed() -> None:
    ledger = ledger_for("add a hat to the child")
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=[RetrievedConcept("hat", "hat")])
    assert inputs.binding.targets_of("hat") == ()


@pytest.mark.parametrize(
    ("latin", "lookalike"),
    [
        ("hat", "h\N{CYRILLIC SMALL LETTER A}t"),
        ("hat", "h\N{GREEK SMALL LETTER ALPHA}t"),
        ("pho", "\N{CYRILLIC SMALL LETTER ER}ho"),
        ("pho", "\N{FULLWIDTH LATIN SMALL LETTER P}\N{FULLWIDTH LATIN SMALL LETTER H}o"),
        ("cap", "c\N{CYRILLIC SMALL LETTER A}p"),
    ],
)
def test_a_lookalike_spelling_never_binds_the_requirement_of_the_latin_one(
    latin: str, lookalike: str
) -> None:
    """Binding is by exact normalised text: a lookalike is a different string, never a match."""

    text_latin, text_lookalike = f"add a {latin} now", f"add a {lookalike} now"
    ledger = ledger_for(latin, lookalike)
    span = (6, 6 + len(latin))
    for mention_text, owner in ((text_latin, "req-0"), (text_lookalike, "req-1")):
        inputs = edit_source().edit_inputs(
            ledger=ledger, concepts=[evidence("item", mention_text, [span])]
        )
        assert inputs.binding.targets_of("item") == (owner,), mention_text


def test_an_ok_answer_without_a_complete_identity_is_no_concepts_and_marked_unbound() -> None:
    def build(item: Any) -> bytes:
        payload = json.loads(canonical_response_bytes(answer(item, [entry("pho-bo")])))
        del payload["identity"]["restorer_identity_sha256"]
        return json.dumps(payload).encode()

    def handler(received: httpx.Request) -> httpx.Response:
        request = ConceptRetrievalRequest.model_validate(json.loads(received.content))
        return httpx.Response(
            200, content=build(request), headers={"content-type": "application/json"}
        )

    source = KnowledgeConceptSource(client_with(handler), LIMITS, deadline_seconds=DEADLINE)
    found = fetch(source, "pho bo")
    assert found == () and found.identity_unbound
    assert found.retrieval is not None and found.retrieval.failure == "identity_unbound"
    assert found.retrieval.status == "failed" and found.retrieval.identity is None
    # Every other failure leaves the plan trusted: only an unbound identity is marked.
    other = fetch(serving(lambda received: answer(received, [entry("c", name="two\nlines")])), "x")
    assert other == () and not other.identity_unbound
    plain = fetch(serving(lambda received: answer(received, [entry("pho-bo")])), "pho bo")
    assert len(plain) == 1 and not plain.identity_unbound


@pytest.mark.parametrize(
    "name",
    ["Phô", " Pho", "Pho ", "éclair"],  # NFD forms and untrimmed names
)
def test_a_name_in_another_form_than_the_catalogue_emits_refuses_the_response(name: str) -> None:
    # The parameters are written decomposed (NFD) or untrimmed; this pins that they stay so.
    assert name != unicodedata.normalize("NFC", name).strip()
    found = fetch(serving(lambda received: answer(received, [entry("c-1", name=name)])), "pho bo")
    assert found == ()
    assert found.retrieval is not None and found.retrieval.failure == RESPONSE_REFUSED


def test_a_name_in_the_catalogue_form_is_kept_for_any_script() -> None:
    names = ["Phở bò", "斗笠", "หมวกกรวย", "Béret", "шляпа"]
    entries = [entry(f"c-{index}", name=name) for index, name in enumerate(names[:3])]
    found = fetch(serving(lambda received: answer(received, entries)), "pho bo")
    assert [item.name for item in found] == names[:3]


def test_a_substring_does_not_assign_two_concepts_to_a_broader_requirement() -> None:
    ledger = ledger_for("hat")
    concepts = [
        evidence("hat", "a hat and a scarf", [(2, 5)]),
        evidence("scarf", "a hat and a scarf", [(12, 17)]),
    ]
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=concepts)
    assert inputs.binding.targets_of("hat") == ("req-0",)
    assert inputs.binding.targets_of("scarf") == ()


@pytest.mark.parametrize(
    "text",
    [
        "thêm nón lá cho em bé",
        "給嬰兒加上斗笠",
        "ให้เด็กสวมหมวกกรวย",
        "ajouter un béret au bébé",
        "добавь шляпу ребёнку",
    ],
)
def test_the_binding_works_in_many_languages_without_per_language_rules(text: str) -> None:
    normalized = normalize_query(text).text
    start, end = 0, len(normalized)
    ledger = ledger_for(text, "keep the background")
    inputs = edit_source().edit_inputs(
        ledger=ledger, concepts=[evidence("item", text, [(start, end)])]
    )
    assert inputs.binding.targets_of("item") == ("req-0",)


def test_a_mention_does_not_guess_ownership_from_two_larger_excerpts() -> None:
    ledger = ledger_for("add a hat", "make the hat red")
    inputs = edit_source().edit_inputs(
        ledger=ledger, concepts=[evidence("hat", "add a hat", [(6, 9)])]
    )
    assert inputs.binding.targets_of("hat") == ()


def bundle_with(*references: tuple[str, str, str], allocations: tuple[Any, ...] = ()) -> Any:
    """Legacy generation reference doubles have no per-item parts."""
    return SimpleNamespace(
        references=tuple(
            SimpleNamespace(record_id=record, reference_asset_id=asset, blob_id=blob, parts=())
            for record, asset, blob in references
        ),
        allocations=allocations,
    )


def allocation(record: str, asset: str, blob: str, outcome: str = "sent") -> Any:
    return SimpleNamespace(
        record_id=record, reference_asset_id=asset, blob_id=blob, outcome=outcome
    )


def test_a_generation_binds_a_concept_to_the_records_of_its_assets() -> None:
    bundle = bundle_with(
        ("rec-a", "asset-hat", "blob-1"),
        ("rec-b", "asset-other", "blob-2"),
        allocations=(allocation("rec-a2", "asset-hat", "blob-1"),),
    )
    concepts = [evidence("hat", "x", [], asset_ids=("asset-hat",), origin="plain")]
    inputs = edit_source().generation_inputs(
        bundle=bundle, concepts=concepts, ledger=ledger_for("x", items=[item(0, 1)])
    )
    assert inputs.binding.targets_of("hat") == ("rec-a", "rec-a2")


def test_a_concept_with_no_asset_in_the_bundle_is_unbound_and_a_spanless_one_needs_the_record() -> (
    None
):
    bundle = bundle_with(("rec-a", "asset-hat", "blob-1"))
    concepts = [evidence("scarf", "x", [], asset_ids=("asset-scarf",), origin="whole_only")]
    inputs = edit_source().generation_inputs(
        bundle=bundle, concepts=concepts, ledger=ledger_for("x")
    )
    assert inputs.binding.targets_of("scarf") == ()
    assert dict(inputs.rule_net) == {"scarf": STRUCTURAL_FAILED}


def test_a_generation_concept_whose_span_a_negative_item_covers_is_ledger_negative() -> None:
    bundle = bundle_with(("rec-a", "asset-hat", "blob-1"))
    text = "no hat please"
    ledger = ledger_for(text, items=[item(3, 6, "negative"), item(7, 13)])
    concepts = [evidence("hat", text, [(3, 6)], asset_ids=("asset-hat",))]
    inputs = edit_source().generation_inputs(bundle=bundle, concepts=concepts, ledger=ledger)
    assert dict(inputs.rule_net) == {"hat": LEDGER_NEGATIVE}


def test_an_asset_shared_by_two_concepts_gives_both_the_same_record() -> None:
    bundle = bundle_with(("rec-a", "asset-shared", "blob-1"))
    concepts = [
        evidence("one", "x", [], asset_ids=("asset-shared",), origin="plain"),
        evidence("two", "x", [], asset_ids=("asset-shared",), origin="plain"),
    ]
    inputs = edit_source().generation_inputs(
        bundle=bundle, concepts=concepts, ledger=ledger_for("x", items=[item(0, 1)])
    )
    assert inputs.binding.targets_of("one") == inputs.binding.targets_of("two") == ("rec-a",)


def test_overlapping_jobs_share_nothing() -> None:
    def per_text(received: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        return answer(received, [entry(f"c-{received.job_id}")])

    source = serving(per_text)

    async def both() -> tuple[RetrievedConcepts, RetrievedConcepts]:
        return await asyncio.gather(
            source.concepts(
                original=envelope("first prompt"), job_id="job-a", model_quotes=("first prompt",)
            ),
            source.concepts(
                original=envelope("second prompt"), job_id="job-b", model_quotes=("second prompt",)
            ),
        )

    first, second = asyncio.run(both())
    assert [item.concept_id for item in first] == ["c-job-a"]
    assert [item.concept_id for item in second] == ["c-job-b"]


def test_the_constructor_refuses_a_wrong_client_or_limits() -> None:
    client = client_with(lambda received: httpx.Response(500))
    wrong: Any = object()
    with pytest.raises(TypeError):
        KnowledgeConceptSource(wrong, LIMITS, deadline_seconds=DEADLINE)
    with pytest.raises(TypeError):
        KnowledgeConceptSource(client, wrong, deadline_seconds=DEADLINE)


def _ok_handler(received: httpx.Request) -> httpx.Response:
    request = ConceptRetrievalRequest.model_validate(json.loads(received.content))
    return httpx.Response(
        200,
        content=canonical_response_bytes(answer(request, [entry("c-1")])),
        headers={"content-type": "application/json"},
    )


def test_a_client_factory_is_called_once_per_retrieval() -> None:
    built: list[KnowledgeConceptClient] = []

    def factory() -> KnowledgeConceptClient:
        built.append(client_with(_ok_handler))
        return built[-1]

    source = KnowledgeConceptSource(factory, LIMITS, deadline_seconds=DEADLINE)

    assert built == []  # construction is inert: no key is read before a retrieval
    assert [item.concept_id for item in fetch(source, "pho bo")] == ["c-1"]
    assert [item.concept_id for item in fetch(source, "pho bo", job="job-2")] == ["c-1"]
    assert len(built) == 2 and built[0] is not built[1]


@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(lambda: (_ for _ in ()).throw(OSError("no key file")), id="raises"),
        pytest.param(lambda: object(), id="wrong-type"),
    ],
)
def test_a_client_factory_that_fails_yields_no_concepts_and_the_closed_code(
    factory: Callable[[], Any],
) -> None:
    found = fetch(KnowledgeConceptSource(factory, LIMITS, deadline_seconds=DEADLINE), "pho bo")

    assert found == ()
    assert found.retrieval is not None
    assert (found.retrieval.status, found.retrieval.failure) == ("failed", CLIENT_UNAVAILABLE)
    assert found.retrieval.identity is None


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (None, TypeError),
        (True, TypeError),
        (False, TypeError),
        ("20.0", TypeError),
        (0, ValueError),
        (0.0, ValueError),
        (-1.0, ValueError),
        (float("nan"), ValueError),
        (float("inf"), ValueError),
        (float("-inf"), ValueError),
    ],
)
def test_the_source_refuses_a_missing_or_invalid_deadline(value: Any, error: type) -> None:
    client = client_with(_ok_handler)
    with pytest.raises(error):
        KnowledgeConceptSource(client, LIMITS, deadline_seconds=value)
    with pytest.raises(TypeError):
        KnowledgeConceptSource(client, LIMITS)  # type: ignore[call-arg]


@settings(max_examples=60, deadline=None)
@given(
    value=st.one_of(
        st.floats(max_value=0.0),
        st.just(float("nan")),
        st.just(float("inf")),
    )
)
def test_any_non_positive_or_non_finite_deadline_is_refused(value: float) -> None:
    with pytest.raises(ValueError):
        KnowledgeConceptSource(client_with(_ok_handler), LIMITS, deadline_seconds=value)


@settings(max_examples=60, deadline=None)
@given(value=st.floats(min_value=1e-6, max_value=1e6, allow_nan=False, allow_infinity=False))
def test_any_positive_finite_deadline_is_accepted(value: float) -> None:
    KnowledgeConceptSource(client_with(_ok_handler), LIMITS, deadline_seconds=value)


def _sleeping_client(seconds: float) -> KnowledgeConceptClient:
    async def handler(received: httpx.Request) -> httpx.Response:
        await asyncio.sleep(seconds)
        return _ok_handler(received)

    return client_with(handler)  # type: ignore[arg-type]


def test_a_non_default_deadline_cuts_a_slow_exchange_at_that_value() -> None:
    # The client's own cap is 2.0 s, so only the source deadline can end this at 0.25 s.
    source = KnowledgeConceptSource(_sleeping_client(1.5), LIMITS, deadline_seconds=0.25)

    started = time.monotonic()
    found = fetch(source, "pho bo")
    elapsed = time.monotonic() - started

    assert found == ()
    assert found.retrieval is not None
    assert (found.retrieval.status, found.retrieval.failure) == ("failed", DEADLINE_EXCEEDED)
    assert 0.2 <= elapsed < 1.0


def test_a_reply_inside_the_deadline_is_kept() -> None:
    source = KnowledgeConceptSource(_sleeping_client(0.02), LIMITS, deadline_seconds=1.0)
    assert [item.concept_id for item in fetch(source, "pho bo")] == ["c-1"]


def test_a_slow_reply_check_after_the_exchange_is_late_not_concepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C5: the synchronous reply checks cannot be interrupted, so a late finish is dropped."""

    import image_correction.merged_concept_source as module

    real = module.rehydrate

    def slow(*args: Any, **kwargs: Any) -> RetrievedConcepts:
        time.sleep(0.15)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "rehydrate", slow)
    source = KnowledgeConceptSource(client_with(_ok_handler), LIMITS, deadline_seconds=0.1)

    found = fetch(source, "pho bo")

    assert found == ()
    assert found.retrieval is not None and found.retrieval.failure == DEADLINE_EXCEEDED


def test_a_slow_client_factory_is_inside_the_deadline() -> None:
    def factory() -> KnowledgeConceptClient:
        time.sleep(0.15)
        return client_with(_ok_handler)

    found = fetch(KnowledgeConceptSource(factory, LIMITS, deadline_seconds=0.1), "pho bo")

    assert found == ()
    assert found.retrieval is not None and found.retrieval.failure == DEADLINE_EXCEEDED


def test_the_deadline_code_is_the_clients_own_timeout_code() -> None:
    short = ConceptRetrievalClientSettings.model_validate(
        {
            "base_url": "http://127.0.0.1:8090",
            "allow_remote_endpoint": False,
            "api_key_file": ".secrets/knowledge-concepts.key",
            "tls_ca_bundle_file": None,
            "connect_timeout_seconds": 0.05,
            "retrieval_seconds": 0.1,
            "max_response_bytes": 65_536,
        }
    )

    async def handler(received: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1.0)
        return _ok_handler(received)

    client = KnowledgeConceptClient(
        short,
        authorization=b"Bearer test-key-0123456789",
        ca_bundle=None,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )
    from_client = fetch(KnowledgeConceptSource(client, LIMITS, deadline_seconds=5.0), "pho bo")
    assert from_client.retrieval is not None
    assert from_client.retrieval.failure == DEADLINE_EXCEEDED


def test_cancelling_the_caller_is_a_cancellation_not_a_deadline() -> None:
    """B1: only the source's own deadline becomes ``knowledge_timeout``."""

    async def scenario() -> tuple[str, int]:
        source = KnowledgeConceptSource(_sleeping_client(5.0), LIMITS, deadline_seconds=30.0)
        task = asyncio.create_task(
            source.concepts(original=envelope("pho bo"), job_id="job-1", model_quotes=("pho bo",))
        )
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            outcome = "cancelled"
        else:
            outcome = "returned"
        await asyncio.sleep(0)
        return outcome, len(asyncio.all_tasks()) - 1

    assert asyncio.run(scenario()) == ("cancelled", 0)


def test_a_timed_out_retrieval_leaves_no_task_and_no_unretrieved_exception() -> None:
    errors: list[str] = []

    async def scenario() -> int:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: errors.append(context["message"])
        )
        source = KnowledgeConceptSource(_sleeping_client(1.5), LIMITS, deadline_seconds=0.1)
        await source.concepts(original=envelope("pho bo"), job_id="job-1", model_quotes=("pho bo",))
        await asyncio.sleep(0.05)
        gc.collect()
        return len(asyncio.all_tasks()) - 1

    assert asyncio.run(scenario()) == 0
    assert errors == []


def test_the_retrieval_summary_record_is_payload_free() -> None:
    found = fetch(serving(lambda received: answer(received, [entry("c-1")])), "pho bo")

    assert found.retrieval is not None
    record = found.retrieval.record()
    assert record["status"] == "ok" and record["failure"] is None
    assert (record["sent"], record["seconds"]) == (1, 0.25)
    assert "withheld" not in record
    assert record["identity"] == IDENTITY
    assert "pho" not in json.dumps(record)


def test_a_retrieved_evidence_refuses_spans_without_texts() -> None:
    with pytest.raises(ValueError, match="mention span"):
        RetrievedConceptEvidence(
            concept_id="hat",
            name="hat",
            description="",
            origin="plain",
            rank=1,
            rerank_probability=0.5,
            raw_cosine=0.1,
            mention_spans=((0, 3),),
            mention_texts=(),
            asset_ids=(),
        )


ALPHABETS = st.sampled_from(
    [
        "abcdefghijklmnopqrstuvwxyz ",
        "áàảãạăắằẳẵặâấầẩẫậéèẻẽẹêếềểễệ ",
        "斗笠嬰兒加上帽子 ",
        "ให้เด็กสวมหมวกกรวย ",
        "шляпаребёнок ",
    ]
)


@settings(max_examples=60, deadline=None)
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=40))
def test_property_a_model_quote_binds_only_the_exact_nfc_requirement(text: str) -> None:
    normalized = normalize_query(text).text
    start, end = 0, len(normalized)
    request = request_for(text)
    response = answer(
        request,
        [
            entry("hit", mention_spans=[{"start": start, "end": end}]),
        ],
    )
    built = rehydrate(response, request, LIMITS)
    assert built[0].mention_texts == (normalized[start:end],)  # type: ignore[attr-defined]
    ledger = ledger_for(text, "an unrelated requirement zzqx")
    inputs = edit_source().edit_inputs(ledger=ledger, concepts=list(built))
    assert inputs.binding.targets_of("hit") == ("req-0",)
    wider = edit_source().edit_inputs(
        ledger=ledger_for("prefix" + text + "suffix"), concepts=list(built)
    )
    assert wider.binding.targets_of("hit") == ()
