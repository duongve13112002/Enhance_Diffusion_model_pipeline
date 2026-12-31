"""R-206, R-261, R-267: an item generation dropped keeps its picture out and no one else's.

One store picture shows several items. Generation can drop one of them before its verifier, and
the correction must refuse exactly that item by name. All services and models are labelled doubles.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Any

import pytest

import image_correction.generation_correction as generation_correction
import image_correction.generation_retrieval as generation_retrieval
from image_correction.generation_concept_selection import record_binding
from image_correction.generation_correction import InProcessGenerationCorrector
from image_correction.generation_pipeline import GenerationPipelineService
from image_correction.generation_reference_verification import TEMPLATE_V03_ID
from image_correction.generation_references import (
    FROZEN_MEMBER_UNVERIFIED,
    GenerationBundleMaterial,
    GenerationReferenceBundle,
    PartDelivery,
)
from image_correction.knowledge_auto_bundles import AutoBundleEntry
from image_correction.route_a_evidence import RouteAPick
from tests.support.model_text import clear_reader
from tests.support.store_transfer import fixture_store_policy
from tests.unit import test_generation_correction_binding as binding_fixture
from tests.unit import test_generation_reference_verification as verifier_fixture
from tests.unit import test_generation_retrieval as retrieval
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.route_a_doubles import selection_settings
from tests.unit.test_auto_reference_stage import PLANNER, _ledger
from tests.unit.test_concept_selection_schema import _bound_record
from tests.unit.test_route_a_retrieval import V3Service
from tests.unit.test_storeedit import (
    BOTH,
    BOTH_ASSET,
    HAT,
    ROBE,
    SHARED,
    StageRig,
    allocate,
    receiving,
    representative,
)
from tests.unit.test_storeedit import outcomes as edit_outcomes

PAIR = ("hat", "cat")
TRIO = ("hat", "cat", "fan")
Pictures = Mapping[str, Sequence[str]]


class PictureStore(V3Service):
    """Labelled knowledge double: each name gets the listed pictures, in one v5 freeze."""

    def __init__(self, pictures: Pictures, descriptions: Mapping[str, str | None]) -> None:
        super().__init__({})
        self.pictures, self.descriptions = pictures, descriptions

    def __call__(self, request: Any) -> Any:
        if request.method != "POST":
            return super().__call__(request)
        body = json.loads(request.content)
        self.refs = {item["requirement_id"]: [Ref(BOTH)] for item in body["keywords"]}
        reply = super().__call__(request)
        first = self.built.bundle
        names = {item.requirement_id: item.query_text for item in first.keywords}
        self.built = representative(
            {key: self.pictures[name] for key, name in names.items()},
            limit=body["total_reference_limit"],
            job_id=first.job_id,
            ledger_sha256=first.ledger_sha256,
            principal_id=first.owner_principal,
            request_digest=first.request_sha256,
            pools={item["requirement_id"]: item["pool_sha256"] for item in body["keywords"]},
            concepts={item["requirement_id"]: item["concept_id"] for item in body["keywords"]},
            queries=names,
            descriptions={key: self.descriptions.get(name) for key, name in names.items()},
        )
        return type(reply)(
            200, content=self.built.bundle_bytes, headers={"content-type": "application/json"}
        )


Entry = Callable[[AutoBundleEntry], AutoBundleEntry]


def _changed(part: str, **update: Any) -> Entry:
    return lambda entry: entry.model_copy(
        update={part: getattr(entry, part).model_copy(update=update)}
    )


# How generation comes to drop one item before its verifier. The first two need only a stored
# description; the others are defects the freeze refuses today, so they are put in after it.
STORED: dict[str, tuple[str, str | None]] = {
    "unsafe_description": ("dropped_unsafe_transfer_text", "Same as image 2"),
    "no_description": ("dropped_description_unavailable", None),
}
DEFECTS: dict[str, tuple[str, Entry | None]] = {
    "rights": ("dropped_rights_expiring", _changed("rights", expires_at=NOW)),
    "binding": ("dropped_binding_conflict", _changed("binding", requirement_id="q-foreign")),
    "assertion": ("dropped_binding_conflict", _changed("concept_match", assertion_sha256=None)),
    "subject": ("dropped_subject_unresolved", None),
}
REASONS = {key: value[0] for key, value in (STORED | DEFECTS).items()}


def _spoil(
    material: GenerationBundleMaterial, dropped: Mapping[str, str]
) -> GenerationBundleMaterial:
    defects = {
        word.requirement_id: DEFECTS[dropped[word.query]]
        for word in material.keywords
        if dropped.get(word.query) in DEFECTS
    }
    changes = {key: change for key, (_, change) in defects.items() if change is not None}
    keywords = tuple(
        word
        if (change := changes.get(word.requirement_id)) is None
        else word.model_copy(update={"entries": tuple(map(change, word.entries))})
        for word in material.bundle.keywords
    )
    return replace(
        material,
        bundle=material.bundle.model_copy(update={"keywords": keywords}),
        keywords=tuple(
            replace(word, subject=None)
            if word.requirement_id in defects and word.requirement_id not in changes
            else word
            for word in material.keywords
        ),
    )


class Generated:
    """One generation over the shared picture, with ``dropped`` items lost as named."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        names: Sequence[str],
        dropped: Mapping[str, str],
        *,
        pictures: Pictures | None = None,
    ) -> None:
        text = ", ".join(f"entity:{name}" for name in names)
        original, self.ledger = _ledger(text)
        config = retrieval.retrieval_settings(
            concept_selection=selection_settings(),
            total_reference_limit=4,
            reference_verification={
                **retrieval.REFERENCE_VERIFICATION,
                "template_id": TEMPLATE_V03_ID,
            },
        )
        words = generation_retrieval.build_generation_keyword_set(
            self.ledger, original=original, planner_settings=PLANNER, settings=config
        )
        self.ids = {word.query: word.requirement_id for word in words.requested}
        shown = pictures or dict.fromkeys(names, (BOTH,))
        self.delivery: PartDelivery = (
            "description_only"
            if "no_description" in dropped.values()
            else "picture_and_description"
        )
        real = generation_retrieval.allocate_generation_references
        with monkeypatch.context() as patch:
            patch.setattr(
                generation_retrieval,
                "allocate_generation_references",
                lambda material, **kwargs: real(_spoil(material, dropped), **kwargs),
            )
            outcome = generation_retrieval.retrieve_generation_references(
                words,
                settings=config,
                client_factory=lambda: retrieval._client(
                    PictureStore(
                        shown,
                        {
                            name: STORED[dropped[name]][1]
                            if dropped.get(name) in STORED
                            else f"Stored look of {name}"
                            for name in names
                        },
                    )
                ),
                job_id=retrieval.JOB_ID,
                now=NOW,
                horizon=NOW,
                generator_max_reference_images=8,
                cloud_route=False,
                picks=tuple(
                    RouteAPick(
                        key,
                        f"concept-{name}",
                        str(index) * 64,
                        tuple(f"asset-{record}" for record in shown[name]),
                    )
                    for index, (name, key) in enumerate(self.ids.items(), 1)
                ),
                transfer_reader_policy=fixture_store_policy(),
                part_delivery=self.delivery,
            )
        assert outcome.bundle.retrieval_failure is None
        self.retrieved = generation_retrieval.bind_catalogue_allocations(
            outcome.bundle, outcome.route_a_picks
        )
        self.images = dict(outcome.images)
        self.service_bytes = outcome.service_bundle_bytes
        self.text = text
        self.bundle = self.retrieved
        if self.retrieved.references:
            self.bundle = self.verified()

    def verified(self, **verdicts: str) -> GenerationReferenceBundle:
        return verifier_fixture.verify(
            verifier_fixture.ScriptedVerifier(verifier_fixture.verdicts(**verdicts)),
            self.retrieved,
            self.images,
            self.ledger,
            text=self.text,
            settings=verifier_fixture.with_settings(template_id=TEMPLATE_V03_ID),
        ).bundle

    def outcomes(self) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {name: set() for name in self.ids}
        names = {key: name for name, key in self.ids.items()}
        for row in self.bundle.allocations:
            found[names[row.requirement_id]].add(row.outcome)
        return found

    def withheld(self) -> str | None:
        assert self.service_bytes is not None
        return GenerationPipelineService._frozen_withheld(
            binding_fixture._pipeline_stub("on"), self.bundle, self.service_bytes
        )

    def frozen(self, bundle: GenerationReferenceBundle | None = None) -> Any:
        assert self.service_bytes is not None
        return InProcessGenerationCorrector._frozen(
            binding_fixture._handoff(
                self.ledger, bundle or self.bundle, self.service_bytes, self.images
            )
        )


@pytest.mark.parametrize("dropped", PAIR)
@pytest.mark.parametrize("reason", REASONS)
def test_an_early_drop_refuses_that_item_and_leaves_the_other_its_picture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str, dropped: str
) -> None:
    (kept,) = set(PAIR) - {dropped}
    # The dropped item also has a picture of its own, which must not get through either.
    made = Generated(
        monkeypatch,
        PAIR,
        {dropped: reason},
        pictures={dropped: (BOTH, "own"), kept: (BOTH,)},
    )
    assert made.outcomes()[kept] == {"sent"}
    # A picture that shows only this item needs no description, but an extra follows its top.
    assert made.outcomes()[dropped] == {REASONS[reason]}
    assert [row.requirement_id for row in made.bundle.route_a] == [made.ids[kept]]
    assert made.withheld() is None
    frozen = made.frozen()
    assert frozen.catalogue_bound
    assert {item[0] for item in frozen.kept_bindings} == {made.ids[kept]}
    assert set(frozen.retrieved.blobs) == {
        row.blob_id for row in made.bundle.references
    }  # never the dropped item's own picture

    rig = StageRig(tmp_path, delivery=made.delivery, editor=receiving(4))
    rig.harness.stage._model_text_reader = clear_reader()
    evidence = rig.run(frozen=frozen).evidence
    assert evidence.retrieval_failure is None and rig.bodies() == []
    rows = {
        (item.requirement_id, item.record_id): item.disposition
        for item in evidence.catalogue_references or ()
    }
    assert rows[(made.ids[kept], BOTH)] == "verified_primary"
    assert {value for key, value in rows.items() if key[0] == made.ids[dropped]} == {
        "generation_refused"
    }
    assert evidence.catalogue_kept(made.ids[dropped]) == frozenset()
    decisions = {
        item.requirement_id: (item.decision, item.decision_reason) for item in evidence.keywords
    }
    assert decisions[made.ids[dropped]][0] != "reference_edit"
    if kept == "hat":  # the plan double edits only the hat
        assert decisions[made.ids[kept]] == ("reference_edit", "covered_edit")


def test_each_item_of_three_answers_only_for_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    states = (None, "unsafe_description", "binding", "subject")
    for combination in product(states, repeat=len(TRIO)):
        dropped = {
            name: state for name, state in zip(TRIO, combination, strict=True) if state is not None
        }
        made = Generated(monkeypatch, TRIO, dropped)
        assert made.outcomes() == {
            name: {REASONS[dropped[name]] if name in dropped else "sent"} for name in TRIO
        }
        kept = {made.ids[name] for name in TRIO if name not in dropped}
        if not kept:
            continue
        assert made.withheld() is None, dropped
        frozen = made.frozen()
        assert frozen.catalogue_bound, dropped
        got = {item[0] for item in frozen.kept_bindings or ()}
        assert got == (kept if dropped else set()), dropped


@pytest.mark.parametrize("reason", REASONS)
def test_when_every_item_is_dropped_nothing_is_handed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    made = Generated(monkeypatch, PAIR, dict.fromkeys(PAIR, reason))
    assert not made.bundle.references and not made.bundle.route_a
    assert made.withheld() == FROZEN_MEMBER_UNVERIFIED
    # Even a handoff that lost the withheld label gives the catalogue stage no authority.
    frozen = made.frozen()
    assert not frozen.catalogue_bound
    evidence = StageRig(tmp_path, editor=receiving(4)).run(frozen=frozen).evidence
    assert evidence.retrieval_failure == "frozen_catalogue_authority_unavailable"
    assert not evidence.catalogue_references


@pytest.mark.parametrize("forged", ["row", "concept_id", "pool_sha256", "asset_ids", "bound"])
def test_a_kept_item_still_needs_its_own_catalogue_proof(
    monkeypatch: pytest.MonkeyPatch, forged: str
) -> None:
    made = Generated(monkeypatch, PAIR, {"cat": "binding"})
    (row,) = made.bundle.route_a
    changed = {
        "concept_id": "concept-cat",
        "pool_sha256": "f" * 64,
        "asset_ids": ("asset-other",),
        "bound": ("other",),
    }
    rows = () if forged == "row" else (row.model_copy(update={forged: changed[forged]}),)
    assert made.frozen().catalogue_bound
    assert not made.frozen(made.bundle.model_copy(update={"route_a": rows})).catalogue_bound


def test_an_item_with_only_unjudged_reserves_stays_unbound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Such an item is no member, so the per-item refusal would not name it: fail closed."""

    made = Generated(monkeypatch, TRIO, {"cat": "binding", "fan": "subject"})
    parse = generation_correction.parse_stored_bundle

    def reserve_only(data: bytes) -> Any:
        service = parse(data)
        return service.model_copy(
            update={
                "keywords": tuple(
                    word
                    if word.requirement_id != made.ids["fan"]
                    else word.model_copy(
                        update={
                            "entries": tuple(
                                entry.model_copy(update={"reserve": True}) for entry in word.entries
                            )
                        }
                    )
                    for word in service.keywords
                )
            }
        )

    assert made.frozen().catalogue_bound
    monkeypatch.setattr(generation_correction, "parse_stored_bundle", reserve_only)
    assert not made.frozen().catalogue_bound


@pytest.mark.parametrize("position", [1, 2])
def test_the_selection_record_gives_each_item_its_own_outcome(
    monkeypatch: pytest.MonkeyPatch, position: int
) -> None:
    made = Generated(monkeypatch, PAIR, {})
    bundle = made.verified(**{f"R1K{position}": "drop_off_concept"})
    expected = {
        row.requirement_id: {row.record_id: row.outcome}
        for row in bundle.allocations
        if row.reference_asset_id == BOTH_ASSET
    }
    assert sorted(value[BOTH] for value in expected.values()) == [
        "dropped_reference_off_concept",
        "sent",
    ]
    record = _bound_record(tuple(made.ids.values()))
    record_binding(record, bundle, None)
    assert {row.requirement_id: row.reference_outcomes for row in record.keywords} == expected


def test_a_dropped_item_does_not_report_the_phrases_of_the_other() -> None:
    # The robe is first and loses a phrase; the hat is refused before its phrases are read.
    built = representative(SHARED)
    changes = {
        ROBE: _changed("binding", allowed_transfers=frozenset({"geometry", "unstamped phrase"})),
        HAT: _changed("binding", requirement_id="q9"),
    }
    keywords = tuple(
        word.model_copy(update={"entries": tuple(map(changes[word.requirement_id], word.entries))})
        for word in built.bundle.keywords
    )
    prepared = allocate(
        replace(built, bundle=built.bundle.model_copy(update={"keywords": keywords}))
    )
    assert edit_outcomes(prepared) == {
        (ROBE, BOTH): "sent",
        (HAT, BOTH): "dropped_binding_conflict",
    }
    dropped = {
        row.requirement_id: len(row.transfer_phrase_drops) for row in prepared.overlay.allocations
    }
    assert dropped == {ROBE: 1, HAT: 0}


def test_a_missing_proof_is_no_drop_when_every_item_was_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = Generated(monkeypatch, PAIR, {})
    assert made.frozen().catalogue_bound and made.frozen().kept_bindings is None
    for rows in (made.bundle.route_a[:1], made.bundle.route_a[1:]):
        forged = made.bundle.model_copy(update={"route_a": rows})
        assert not made.frozen(forged).catalogue_bound
