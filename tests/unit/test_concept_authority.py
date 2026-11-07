"""Authority over a retrieved concept after the merged call (T-LANG-MODEL-FIRST G5g, R-261, R-236).

The concept route is negation-blind, so a concept the prompt rules out is retrieved like a wanted
one. These tests pin the client-side rule that stops it, without a word list: the only readers of
the prompt are the planner's checked per-item record (model-stated polarity and span, a labelled
double here) and the merged call's own verdict. Every case below runs through the SAME code for
every language; no test, and no source line, branches on a language.

Labelled doubles: the planner record items (``SimpleNamespace``), the knowledge route
(``httpx.MockTransport``) and the merged VLM (``MergedVlmDouble``). Nothing here is a model.
"""

from __future__ import annotations

import unicodedata
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_authority import (
    LEDGER_NEGATIVE,
    STRUCTURAL_FAILED,
    ConceptMention,
    concept_rule_net,
    item_is_positive,
    proven_positive_requirements,
)
from image_correction.concept_mentions import normalize_query
from image_correction.merged_concept_evidence import RULE_REASONS
from image_correction.merged_vlm_generation import MergedGenerationPlan, MergedGenerationStep
from image_correction.merged_vlm_references import build_merged_evidence
from image_correction.requirement_ledger import LanguageFieldsRecord, LanguageItemRecord
from image_correction.route_a_evidence import RouteAPick
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    TransportDouble,
    fast_planning,
    oracle,
    service_for,
)
from tests.unit.test_generation_reference_verification import PAIR, retrieved
from tests.unit.test_merged_concept_source import (
    bundle_with,
    edit_source,
    evidence,
    item,
    ledger_for,
)
from tests.unit.test_merged_vlm_references import SHA_A, _gen_result, make_request, result_for

# --- the pure rules ----------------------------------------------------------------------------


def record_of(*items: Any) -> Any:
    """A ledger double holding a language-fields record of ``items`` (a labelled double)."""

    return SimpleNamespace(requirements=(), language_fields=SimpleNamespace(items=tuple(items)))


def requirement(identifier: str, start: int | None, end: int | None) -> Any:
    return SimpleNamespace(id=identifier, source=SimpleNamespace(start=start, end=end))


def with_requirements(ledger: Any, *requirements: Any) -> Any:
    return SimpleNamespace(requirements=tuple(requirements), language_fields=ledger.language_fields)


def mention(*spans: tuple[int, int], exact: bool = True) -> ConceptMention:
    return ConceptMention(tuple(spans), exact)


@pytest.mark.parametrize(
    ("changes", "positive"),
    [
        ({}, True),
        ({"polarity": "negative"}, False),
        ({"polarity": "mixed"}, False),
        ({"polarity": "unknown"}, False),
        ({"polarity": None}, False),
        ({"status": "refused"}, False),
        ({"status": "unknown"}, False),
        ({"reasons": ("span_unproven",)}, False),
    ],
)
def test_an_item_is_positive_only_when_fully_checked_and_stated_affirmative(
    changes: dict[str, Any], positive: bool
) -> None:
    assert item_is_positive(item(0, 3, **changes)) is positive


def test_a_concept_the_record_does_not_deny_is_not_in_the_net() -> None:
    ledger = record_of(item(0, 5), item(7, 12, "negative"))
    net = concept_rule_net(ledger, {"kept": mention((1, 4)), "denied": mention((8, 11))})
    assert net == {"denied": LEDGER_NEGATIVE}


def test_a_span_that_only_touches_a_denied_item_is_not_an_overlap() -> None:
    ledger = record_of(item(5, 9, "negative"))
    assert concept_rule_net(ledger, {"c": mention((0, 5))}) == {}
    assert concept_rule_net(ledger, {"c": mention((9, 12))}) == {}
    assert concept_rule_net(ledger, {"c": mention((8, 12))}) == {"c": LEDGER_NEGATIVE}


def test_a_concept_with_one_denied_span_among_clean_ones_is_denied() -> None:
    ledger = record_of(item(0, 4), item(10, 14, "mixed"))
    assert concept_rule_net(ledger, {"c": mention((1, 3), (11, 13))}) == {"c": LEDGER_NEGATIVE}


def test_no_record_leaves_a_spanned_concept_to_the_merged_call_and_fails_a_spanless_one() -> None:
    bare: Any = SimpleNamespace(requirements=(), language_fields=None)
    net = concept_rule_net(bare, {"spanned": mention((0, 3)), "spanless": mention()})
    assert net == {"spanless": STRUCTURAL_FAILED}


def test_a_span_outside_the_raw_frame_is_read_as_spanless() -> None:
    ledger = record_of(item(0, 5, "negative"), item(6, 9))
    net = concept_rule_net(ledger, {"c": mention((6, 9), exact=False)})
    assert net == {"c": STRUCTURAL_FAILED}


def test_an_empty_record_proves_nothing_for_a_spanless_concept() -> None:
    assert concept_rule_net(record_of(), {"c": mention()}) == {"c": STRUCTURAL_FAILED}


def test_a_requirement_is_proven_only_by_located_affirmative_items_over_its_offsets() -> None:
    ledger = with_requirements(
        record_of(item(0, 6), item(8, 14, "negative"), item(20, 26)),
        requirement("a", 1, 5),
        requirement("b", 9, 13),
        requirement("c", 30, 34),
        requirement("d", None, None),
        requirement("e", 4, 10),
    )
    assert proven_positive_requirements(ledger) == {"a"}


def test_one_unlocated_denial_proves_nothing_because_it_could_deny_anything() -> None:
    ledger = with_requirements(
        record_of(item(0, 6), item(None, None, "unknown")), requirement("a", 1, 5)
    )
    assert proven_positive_requirements(ledger) == frozenset()


def test_a_ledger_without_the_record_proves_nothing() -> None:
    bare: Any = SimpleNamespace(requirements=(requirement("a", 0, 3),), language_fields=None)
    assert proven_positive_requirements(bare) == frozenset()


# --- properties of the rules -------------------------------------------------------------------

_POLARITY = st.sampled_from(["affirmative", "negative", "mixed", "unknown", None])
_STATUS = st.sampled_from(["ok", "ok", "ok", "refused", "unknown"])
_REASONS = st.sampled_from([(), (), ("span_unproven",)])


@st.composite
def _span(draw: st.DrawFn) -> tuple[int, int]:
    start = draw(st.integers(min_value=0, max_value=30))
    return start, draw(st.integers(min_value=start + 1, max_value=32))


@st.composite
def _planner_item(draw: st.DrawFn) -> Any:
    located = draw(st.booleans())
    start, end = draw(_span()) if located else (None, None)
    polarity: Any = draw(_POLARITY)
    return item(start, end, polarity, status=draw(_STATUS), reasons=draw(_REASONS))


@st.composite
def _mentions(draw: st.DrawFn) -> dict[str, ConceptMention]:
    count = draw(st.integers(min_value=0, max_value=4))
    return {
        f"c{index}": ConceptMention(tuple(draw(st.lists(_span(), max_size=3))), draw(st.booleans()))
        for index in range(count)
    }


@st.composite
def _requirements(draw: st.DrawFn) -> list[Any]:
    built = []
    for index in range(draw(st.integers(min_value=0, max_value=4))):
        located = draw(st.booleans())
        start, end = draw(_span()) if located else (None, None)
        built.append(requirement(f"r{index}", start, end))
    return built


_ITEMS = st.lists(_planner_item(), max_size=5)


def _overlaps(first: tuple[int, int], second: tuple[int, int]) -> bool:
    return first[0] < second[1] and second[0] < first[1]


def _not_positive(extra: Any) -> bool:
    return not item_is_positive(extra)


@given(items=_ITEMS, concepts=_mentions(), extra=_planner_item().filter(_not_positive))
def test_property_a_further_denial_never_frees_a_concept(
    items: list[Any], concepts: dict[str, ConceptMention], extra: Any
) -> None:
    before = concept_rule_net(record_of(*items), concepts)
    after = concept_rule_net(record_of(*items, extra), concepts)
    assert set(before) <= set(after)


@given(items=_ITEMS, concepts=_mentions())
def test_property_the_net_holds_only_known_concepts_and_closed_reasons(
    items: list[Any], concepts: dict[str, ConceptMention]
) -> None:
    net = concept_rule_net(record_of(*items), concepts)
    assert set(net) <= set(concepts) and set(net.values()) <= RULE_REASONS


@given(items=_ITEMS, concepts=_mentions())
def test_property_a_concept_overlapping_a_located_denial_is_always_denied(
    items: list[Any], concepts: dict[str, ConceptMention]
) -> None:
    net = concept_rule_net(record_of(*items), concepts)
    denied = [
        (entry.start, entry.end)
        for entry in items
        if not item_is_positive(entry) and entry.start is not None
    ]
    for concept_id, found in concepts.items():
        if found.spans and found.frame_exact:
            for span in found.spans:
                if any(_overlaps(span, other) for other in denied):
                    assert net[concept_id] == LEDGER_NEGATIVE


@given(items=_ITEMS, concepts=_mentions())
def test_property_a_spanless_concept_passes_only_a_fully_located_affirmative_record(
    items: list[Any], concepts: dict[str, ConceptMention]
) -> None:
    net = concept_rule_net(record_of(*items), concepts)
    clean = bool(items) and all(
        entry.start is not None and item_is_positive(entry) for entry in items
    )
    for concept_id, found in concepts.items():
        if not (found.spans and found.frame_exact) and concept_id not in net:
            assert clean


@given(items=_ITEMS, requirements=_requirements())
def test_property_a_proven_requirement_is_covered_only_by_affirmative_items(
    items: list[Any], requirements: list[Any]
) -> None:
    ledger = with_requirements(record_of(*items), *requirements)
    proven = proven_positive_requirements(ledger)
    assert proven <= {entry.id for entry in requirements}
    if proven:
        assert all(item_is_positive(entry) for entry in items if entry.start is None)
    for entry in requirements:
        if entry.id not in proven or entry.source.start is None:
            continue
        span = (entry.source.start, entry.source.end)
        covering = [
            other
            for other in items
            if other.start is not None and _overlaps(span, (other.start, other.end))
        ]
        assert covering and all(item_is_positive(other) for other in covering)


@given(
    items=_ITEMS,
    requirements=_requirements(),
    extra=_planner_item().filter(_not_positive),
)
def test_property_a_further_denial_never_proves_another_requirement(
    items: list[Any], requirements: list[Any], extra: Any
) -> None:
    before = proven_positive_requirements(with_requirements(record_of(*items), *requirements))
    after = proven_positive_requirements(with_requirements(record_of(*items, extra), *requirements))
    assert after <= before


# --- a negated concept is dropped end to end, in any language -----------------------------------

# (prompt, the negated phrases, the wanted phrase). One table, one code path: nothing below reads
# a word of any prompt, and the spans come from where the test data places each phrase.
PROMPTS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "english": ("a bowl of pho with no onion and a boiled egg", ("no onion",), "a boiled egg"),
    "vietnamese": (
        "một tô phở không hành và một quả trứng luộc",
        ("không hành",),
        "một quả trứng luộc",
    ),
    "thai": ("ก๋วยเตี๋ยวไม่ใส่หัวหอมและไข่ต้ม", ("ไม่ใส่หัวหอม",), "ไข่ต้ม"),
    # Verbatim fixture: the full-width comma is part of the user's text (RUF001 is not wanted).
    "chinese": ("一碗牛肉面，不要香菜，加一个鸡蛋", ("不要香菜",), "加一个鸡蛋"),  # noqa: RUF001
    "mixed": (
        "phở bò, không hành, no cilantro, add trứng",
        ("không hành", "no cilantro"),
        "add trứng",
    ),
}


Form = Literal["NFC", "NFD"]


class Scenario:
    """One prompt with its planner items and the concepts the negation-blind route retrieved."""

    def __init__(
        self, prompt: str, negated: tuple[str, ...], wanted: str, form: Form = "NFC"
    ) -> None:
        self.raw = unicodedata.normalize(form, prompt)
        self.normalized = normalize_query(self.raw).text
        self.frame_exact = self.normalized == self.raw
        self.phrases = (*negated, wanted)
        self.negated_ids = tuple(f"neg{index}_c" for index in range(len(negated)))
        self.ids = (*self.negated_ids, "wanted_c")
        raw_spans = [self._span(self.raw, phrase, form) for phrase in self.phrases]
        spans = [self._span(self.normalized, phrase, "NFC") for phrase in self.phrases]
        # The planner double states "negative" over each negated phrase and "affirmative" over
        # the wanted one, in the raw prompt's offsets (the frame of the ledger's item spans).
        self.items = [
            item(low, high, "negative" if index < len(negated) else "affirmative")
            for index, (low, high) in enumerate(raw_spans)
        ]
        self.concepts = [
            evidence(
                concept_id,
                self.raw,
                [span],
                asset_ids=(f"asset-{concept_id}",),
                frame_exact=self.frame_exact,
            )
            for concept_id, span in zip(self.ids, spans, strict=True)
        ]

    @staticmethod
    def _span(text: str, phrase: str, form: Form) -> tuple[int, int]:
        needle = unicodedata.normalize(form, phrase)
        start = text.index(needle)
        return start, start + len(needle)

    def ledger(self) -> Any:
        return ledger_for(*self.phrases, items=self.items)

    def evidence_rows(self, inputs: Any, mode: str) -> dict[str, Any]:
        """The merged evidence when the merged call KEPT every concept (worst case for the net)."""

        request = make_request(self.ids, text=self.normalized, mode=mode)
        result = result_for(request, dict.fromkeys(self.ids, "wanted"))
        record = build_merged_evidence(
            result, rule_net=inputs.rule_net, binding=inputs.binding, ledger_sha256=SHA_A
        )
        return {row.concept_id: row for row in record.rows}


def assert_negated_dropped_wanted_kept(scenario: Scenario, inputs: Any, mode: str) -> None:
    assert scenario.frame_exact
    assert dict(inputs.rule_net) == dict.fromkeys(scenario.negated_ids, LEDGER_NEGATIVE)
    rows = scenario.evidence_rows(inputs, mode)
    for concept_id in scenario.negated_ids:
        row = rows[concept_id]
        # The merged call said "wanted": the rule net alone drops it, and records the clash.
        assert row.vlm_verdict == "wanted" and not row.keep
        assert row.drop_code == "rule_excluded" and row.rule_reason == LEDGER_NEGATIVE
        assert row.rule_disagrees
    assert rows["wanted_c"].keep and rows["wanted_c"].rule_reason is None


@pytest.mark.parametrize("name", sorted(PROMPTS))
def test_a_negated_concept_is_dropped_end_to_end_in_an_edit(name: str) -> None:
    scenario = Scenario(*PROMPTS[name])
    inputs = edit_source().edit_inputs(ledger=scenario.ledger(), concepts=scenario.concepts)
    for index, concept_id in enumerate(scenario.negated_ids):
        assert inputs.binding.targets_of(concept_id) == (f"req-{index}",)
    assert_negated_dropped_wanted_kept(scenario, inputs, "edit")


@pytest.mark.parametrize("name", sorted(PROMPTS))
def test_a_negated_concept_is_dropped_end_to_end_in_a_generation(name: str) -> None:
    scenario = Scenario(*PROMPTS[name])
    bundle = bundle_with(
        *(
            (f"rec-{concept_id}", f"asset-{concept_id}", f"blob-{concept_id}")
            for concept_id in scenario.ids
        )
    )
    inputs = edit_source().generation_inputs(
        bundle=bundle, concepts=scenario.concepts, ledger=scenario.ledger()
    )
    for concept_id in scenario.ids:
        assert inputs.binding.targets_of(concept_id) == (f"rec-{concept_id}",)
    assert_negated_dropped_wanted_kept(scenario, inputs, "generate")


@pytest.mark.parametrize("name", ["vietnamese", "mixed"])
def test_a_prompt_the_route_cannot_offset_exactly_fails_every_concept_closed(name: str) -> None:
    # The decomposed form changes the offsets, so no span can be bound to an item: every concept
    # is read as spanless, and a record with a negative item never clears a spanless concept.
    prompt, negated, wanted = PROMPTS[name]
    scenario = Scenario(prompt, negated, wanted, form="NFD")
    assert not scenario.frame_exact
    inputs = edit_source().edit_inputs(ledger=scenario.ledger(), concepts=scenario.concepts)
    assert dict(inputs.rule_net) == dict.fromkeys(scenario.ids, STRUCTURAL_FAILED)
    assert not any(row.keep for row in scenario.evidence_rows(inputs, "edit").values())


def test_a_wanted_only_prompt_keeps_its_concept_through_the_net() -> None:
    scenario = Scenario("a bowl of pho and a boiled egg", (), "a boiled egg")
    inputs = edit_source().edit_inputs(ledger=scenario.ledger(), concepts=scenario.concepts)
    assert dict(inputs.rule_net) == {}
    assert scenario.evidence_rows(inputs, "edit")["wanted_c"].keep


# --- the real generation step: references of a negated concept, and the route-A pick -----------

CAT_ASSETS = ("asset-cat-1", "asset-cat-2")
POOL = "c" * 64


def real_ledger(*polarities: tuple[str, Any]) -> Any:
    """The real two-requirement ledger of ``PAIR``, with a language-fields record when asked.

    ``polarities`` are ``(word, polarity)`` pairs: an item over the requirement naming ``word``.
    """

    _, _, ledger = retrieved()
    if not polarities:
        # ``retrieved`` now states a polarity record (decisions 576, 589); "none asked" is a
        # ledger without one, which proves nothing.
        return ledger.model_copy(update={"language_fields": None})
    items = []
    for index, (word, polarity) in enumerate(polarities):
        found = requirement_named(ledger, word)
        items.append(
            LanguageItemRecord(
                item=index,
                segment=0,
                status="ok",
                polarity=polarity,
                start=found.source.start,
                end=found.source.end,
            )
        )
    record = LanguageFieldsRecord(
        max_quote_characters=64, language=("en",), items=tuple(items), shapes=()
    )
    return ledger.model_copy(update={"language_fields": record})


def requirement_named(ledger: Any, word: str) -> Any:
    found = next(entry for entry in ledger.requirements if word in entry.source.excerpt)
    assert found.source.start is not None and found.source.end is not None
    return found


def apply_step(ledger: Any, gold: dict[str, str], concepts: list[Any], route_a: Any = None) -> Any:
    """``MergedGenerationStep.apply`` over the PAIR bundle, with the real concept source."""

    bundle, _, _ = retrieved()
    fast: dict[str, Any] = dict(FAST)
    step = MergedGenerationStep(
        service=service_for(TransportDouble(default=oracle({})), planning=fast_planning(), **fast),
        concepts=edit_source(),
        candidate_check="structured_only",
        leak_min_span_bytes=24,
    )
    plan = MergedGenerationPlan(
        outcome=SimpleNamespace(ledger=ledger, call=_gen_result(bundle, gold)),  # type: ignore[arg-type]
        concepts=tuple(concepts),
        descriptor=None,  # type: ignore[arg-type]
        leak_min_span_bytes=24,
    )
    return step.apply(plan, bundle, route_a)


def pair_concepts(ledger: Any, *words: str) -> list[Any]:
    assets = {"cat": CAT_ASSETS, "hat": ("asset-hat-1",)}
    built = []
    for word in words:
        found = requirement_named(ledger, word)
        span = (found.source.start, found.source.end)
        built.append(evidence(f"{word}_c", PAIR, [span], asset_ids=assets[word]))
    return built


def kept_records(applied: Any) -> list[str]:
    return [entry.record_id for entry in applied.references]


def test_the_generation_step_drops_the_references_of_a_concept_a_negative_item_covers() -> None:
    ledger = real_ledger(("cat", "negative"), ("hat", "affirmative"))
    applied = apply_step(
        ledger,
        {"cat_c": "wanted", "hat_c": "wanted"},
        pair_concepts(ledger, "cat", "hat"),
    )
    assert kept_records(applied) == ["hat-1"] and applied.cap_reasons == ()
    outcomes = {entry.record_id: entry.outcome for entry in applied.allocations}
    assert outcomes["cat-1"] == outcomes["cat-2"] == "dropped_concept_excluded"


def test_without_a_record_the_merged_call_alone_decides_a_spanned_concept() -> None:
    ledger = real_ledger()
    applied = apply_step(
        ledger,
        {"cat_c": "wanted", "hat_c": "wanted"},
        pair_concepts(ledger, "cat", "hat"),
    )
    assert kept_records(applied) == ["cat-1", "hat-1", "cat-2"]


def route_a_pick(ledger: Any) -> RouteAPick:
    return RouteAPick(requirement_named(ledger, "cat").id, "route_cat", POOL, CAT_ASSETS)


def test_a_route_a_pick_is_bound_only_when_the_record_proves_its_requirement_positive() -> None:
    ledger = real_ledger(("cat", "affirmative"), ("hat", "affirmative"))
    applied = apply_step(
        ledger, {"hat_c": "wanted"}, pair_concepts(ledger, "hat"), (route_a_pick(ledger),)
    )
    assert kept_records(applied) == ["cat-1", "hat-1", "cat-2"]
    assert [row.bound for row in applied.route_a] == [("cat-1", "cat-2")]


@pytest.mark.parametrize(
    "polarities",
    [
        (("cat", "negative"), ("hat", "affirmative")),
        (("cat", "mixed"), ("hat", "affirmative")),
        (("cat", "unknown"), ("hat", "affirmative")),
        (),
    ],
)
def test_an_unproven_route_a_pick_is_not_bound_and_its_references_drop(
    polarities: tuple[tuple[str, Any], ...],
) -> None:
    # No model said this prompt asks for the picked concept: the pick falls to the merged rule,
    # which has no verdict for it, so its references drop (fail closed) and the job is capped.
    ledger = real_ledger(*polarities)
    applied = apply_step(
        ledger, {"hat_c": "wanted"}, pair_concepts(ledger, "hat"), (route_a_pick(ledger),)
    )
    assert applied.route_a == () and kept_records(applied) == ["hat-1"]
    assert applied.cap_reasons == ("concept_unbound",)
