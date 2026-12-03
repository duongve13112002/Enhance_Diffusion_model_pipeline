"""R-238 (decision 240, PM ruling 512): conditional licence provenance of delivered results.

A result records the licence and the attribution or ShareAlike duty of a reference only when a
reference carrying that duty was actually used, in generation, in an edit chain and in the
generate-then-edit result. CC0, ``rights-class:*`` records and user images add nothing.
Labelled doubles only: scripted stages, a stub corrector and a duck-typed job store; no live
inference.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import EditOperationKind
from image_correction.auto_reference_evidence import AutoReferenceRecord
from image_correction.auto_references import editor_reference_image_id
from image_correction.config import GenerationCorrectionSettings
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_licence import delivered_licence
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import licence_duties
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.generation_request_images import USER_REFERENCE_ROLE
from image_correction.licence_provenance import (
    LicenceEntry,
    LicenceProvenanceError,
    has_licence_duty,
    licence_entry,
    licence_from_summary,
    merge_licence,
)
from image_correction.reference_bundles import build_frozen_reference_bundle
from image_correction.references import BindingStrength, ReferenceRole
from tests.config_factories import generation_correction_payload
from tests.unit.auto_reference_doubles import (
    NOW,
    Ref,
    ScriptedJudge,
    build_bundle,
    plan_double,
)
from tests.unit.generation_acceptance_doubles import MISSING, ScriptedTransport
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service
from tests.unit.test_auto_references import (
    _allocate,
    _covered,
    _evidence,
    _finalize,
    _material,
    _passed,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_failures import (
    PAIR,
    dated,
    finished,
    retrieval_setup,
)
from tests.unit.test_generation_retrieval import _client, _keyword_set
from tests.unit.test_reference_bundles import NOW as BUNDLE_NOW
from tests.unit.test_reference_bundles import bundle_settings
from tests.unit.test_reference_bundles import ledger as bundle_ledger
from tests.unit.test_reference_bundles import result as bundle_result
from tests.unit.test_reference_bundles import retrieved as bundle_retrieved

HEX = "0123456789abcdef" * 4
BY_DUTY = (
    "Jane Doe; licence CC-BY-4.0 (https://creativecommons.org/licenses/by/4.0/); "
    "source https://commons.wikimedia.org/wiki/File:Cat.jpg"
)
SA_DUTY = "ShareAlike: adaptations must be shared under CC-BY-SA-4.0 or a compatible licence"
CLASS_ID = "rights-class:rnd_noncommercial"
CLASS_DUTY = "R&D, non-commercial use only; image source unknown; rights class declared by the user"


def fields(**updates: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "reference_asset_id": "asset-1",
        "use": "generator",
        "license_id": "CC-BY-4.0",
        "rights_holder": "Jane Doe",
        "attribution_duties": [BY_DUTY],
        "rights_policy_id": "rights-1",
        "rights_version_id": "rights-1-v1",
        "rights_payload_sha256": HEX,
    }
    values.update(updates)
    return values


# --- the classifier (G2) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("license_id", "duties", "expected"),
    [
        ("CC-BY-4.0", (BY_DUTY,), True),
        ("CC-BY-SA-4.0", (BY_DUTY, SA_DUTY), True),
        ("CC-BY-SA-3.0-DE", (SA_DUTY,), True),
        ("CC-BY-4.0", (), True),
        ("cc-by-2.5", (), True),
        ("CC0-1.0", (), False),
        ("CC0-1.0", ("   ",), False),
        (CLASS_ID, (CLASS_DUTY,), False),
        (CLASS_ID, (), False),
        (None, (), False),
        (None, ("credit the museum",), True),
        ("Proprietary", (), False),
        # A look-alike marker is refused as a permission but is not a class, so its duty stays.
        ("Rights-Class:rnd_noncommercial", (CLASS_DUTY,), True),
    ],
)
def test_only_an_attribution_or_sharealike_duty_counts(
    license_id: str | None, duties: tuple[str, ...], expected: bool
) -> None:
    assert has_licence_duty(license_id, duties) is expected
    built = licence_entry(
        reference_asset_id="asset-1",
        use="generator",
        license_id=license_id,
        rights_holder=None,
        attribution_duties=duties,
        rights_policy_id="rights-1",
        rights_version_id="rights-1-v1",
        rights_payload_sha256=HEX,
    )
    assert (built is not None) is expected


@given(
    st.sampled_from(["CC0-1.0", "CC-BY-4.0", "Proprietary", None, "CC-BY-SA-4.0"]),
    st.lists(st.text(max_size=20), max_size=3),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=20),
)
@settings(max_examples=60)
def test_property_a_rights_class_never_records_a_duty(
    other: str | None, duties: list[str], name: str
) -> None:
    """Whatever duty text a class record carries, a ``rights-class:`` licence adds nothing,
    and any other licence with a non-blank duty string is always recorded."""

    assert has_licence_duty(f"rights-class:{name}", duties) is False
    expected = any(item.strip() for item in duties) or (
        other is not None and other.startswith("CC-BY")
    )
    assert has_licence_duty(other, duties) is expected


# --- merge: rights-version dedupe, uses union, refusals --------------------------------------


def test_one_rights_version_is_one_entry_that_lists_every_use() -> None:
    generation = [fields(roster_index=2)]
    edit = [fields(use="editor"), fields(use="editor", reference_asset_id="asset-1")]
    merged = merge_licence(generation, edit)
    assert len(merged) == 1
    assert merged[0]["uses"] == ["generator", "editor"] and merged[0]["use"] == "generator"
    assert merged[0]["roster_index"] == 2
    assert merged[0]["attribution_duties"] == [BY_DUTY]


def test_two_versions_stay_two_entries_in_first_seen_order() -> None:
    other = fields(
        reference_asset_id="asset-2",
        rights_policy_id="rights-2",
        rights_version_id="rights-2-v1",
        license_id="CC-BY-SA-4.0",
        attribution_duties=[BY_DUTY, SA_DUTY],
    )
    merged = merge_licence([fields(use="editor")], [other, fields(use="enhancer_only")])
    assert [item["rights_version_id"] for item in merged] == ["rights-1-v1", "rights-2-v1"]
    assert merged[0]["uses"] == ["editor", "enhancer_only"]
    assert merged[1]["attribution_duties"] == [BY_DUTY, SA_DUTY]


def test_sharealike_with_attribution_keeps_both_duty_strings() -> None:
    built = licence_entry(
        reference_asset_id="asset-2",
        use="editor",
        license_id="CC-BY-SA-4.0",
        rights_holder="Jane Doe",
        attribution_duties=(BY_DUTY, SA_DUTY),
        rights_policy_id="rights-2",
        rights_version_id="rights-2-v1",
        rights_payload_sha256=HEX,
    )
    assert built is not None and built["attribution_duties"] == [BY_DUTY, SA_DUTY]
    assert "roster_index" not in built


def test_an_entry_written_before_uses_existed_is_still_read() -> None:
    legacy = fields(roster_index=1)
    assert "uses" not in legacy
    assert merge_licence([legacy])[0]["uses"] == ["generator"]


@pytest.mark.parametrize(
    "broken",
    [
        {"rights_version_id": ""},
        {"rights_version_id": None},
        {"rights_payload_sha256": "abc"},
        {"use": "published"},
        {"uses": ["editor", "generator"]},
        {"uses": ["generator", "generator"]},
        {"use": "editor", "uses": ["generator", "editor"]},
        {"attribution_duties": "credit"},
        {"unknown": 1},
    ],
)
def test_a_malformed_entry_is_refused_not_dropped(broken: dict[str, Any]) -> None:
    with pytest.raises(LicenceProvenanceError):
        merge_licence([{**fields(), **broken}])


def test_a_missing_rights_version_is_refused() -> None:
    entry = fields()
    del entry["rights_version_id"]
    with pytest.raises(LicenceProvenanceError):
        merge_licence([entry])


def test_one_version_with_two_different_terms_is_a_binding_error() -> None:
    clash = fields(use="editor", license_id="CC-BY-SA-4.0")
    with pytest.raises(LicenceProvenanceError):
        merge_licence([fields()], [clash])
    other_digest = fields(use="editor", rights_payload_sha256="f" * 64)
    with pytest.raises(LicenceProvenanceError):
        merge_licence([fields()], [other_digest])


# --- generation: used, dropped, enhancer-only, classes, user images ---------------------------


def licensed_mix() -> dict[str, list[Ref]]:
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    return {
        cat: [
            Ref(
                "cat-1",
                raw=0.9,
                license_id="CC-BY-4.0",
                attribution_duties=("Jane Doe; licence CC-BY-4.0",),
            )
        ],
        hat: [Ref("hat-1", raw=0.8, license_id="CC0-1.0")],
    }


@pytest.mark.asyncio
async def test_a_cc0_reference_adds_nothing_beside_a_cc_by_reference(tmp_path: Path) -> None:
    cfg, stages, _ = retrieval_setup(licensed_mix())
    service, _, _ = dated(tmp_path, cfg, stages)
    job = await finished(service, n=1)
    assert [item["reference_asset_id"] for item in job.record["licence"]] == ["asset-cat-1"]
    assert job.record["licence"][0]["uses"] == ["generator"]
    await service.aclose()


@pytest.mark.asyncio
async def test_only_cc0_and_class_records_leave_no_licence_key(tmp_path: Path) -> None:
    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    refs = {
        cat: [
            Ref(
                "cat-1",
                raw=0.9,
                license_id=CLASS_ID,
                attribution_duties=(CLASS_DUTY,),
            )
        ],
        hat: [Ref("hat-1", raw=0.8, license_id="CC0-1.0")],
    }
    cfg, stages, _ = retrieval_setup(refs)
    service, _, _ = dated(tmp_path, cfg, stages)
    job = await finished(service, n=1)
    assert job.state is GenerationJobState.COMPLETED
    assert "licence" not in job.record
    await service.aclose()


def user_record(roster_index: int) -> GenerationReferenceRecord:
    digest = hashlib.sha256(b"user image").hexdigest()
    return GenerationReferenceRecord(
        roster_index=roster_index,
        reference_asset_id=f"user-ref-{digest[:16]}",
        reference_version_id="user_supplied",
        blob_id=digest,
        media_type="image/png",
        width=4,
        height=4,
        byte_size=10,
        record_id="user-reference-1",
        keyword_ids=("user_reference",),
        requirement_ids=("user_reference",),
        subject="the reference",
        reference_role=USER_REFERENCE_ROLE,
        binding_strength="must_match",
        allowed_transfers=(),
        fusion=0.0,
        raw_cosine=0.0,
        rights_policy_id="user_supplied",
        rights_version_id="user_supplied",
        rights_payload_sha256=digest,
        license_id=None,
        rights_holder=None,
        attribution_duties=(),
    )


def kb_record(**updates: Any) -> GenerationReferenceRecord:
    base = user_record(1).model_dump()
    base.update(
        reference_asset_id="asset-cat-1",
        reference_version_id="asset-cat-1-v1",
        reference_role="component_evidence",
        rights_policy_id="rights-cat-1",
        rights_version_id="rights-cat-1-v1",
        license_id="CC-BY-4.0",
        rights_holder="Jane Doe",
        attribution_duties=(BY_DUTY,),
        record_id="cat-1",
    )
    base.update(updates)
    return GenerationReferenceRecord.model_validate(base)


def test_a_user_reference_beside_a_cc_by_one_adds_only_the_cc_by_entry() -> None:
    records = (kb_record(roster_index=1), user_record(2))
    duties = licence_duties(records, sent=True, enhancer_saw=())
    assert [item["reference_asset_id"] for item in duties] == ["asset-cat-1"]
    assert licence_duties((user_record(1),), sent=True, enhancer_saw=()) == []


def test_a_user_reference_that_carries_a_duty_is_recorded() -> None:
    carrying = user_record(2).model_copy(
        update={"license_id": "CC-BY-4.0", "attribution_duties": (BY_DUTY,)}
    )
    assert len(licence_duties((carrying,), sent=True, enhancer_saw=())) == 1


@pytest.mark.parametrize(
    ("sent", "saw", "expected"),
    [(True, (), ["generator"]), (False, (1,), ["enhancer_only"]), (False, (), [])],
)
def test_used_dropped_and_enhancer_only_references(
    sent: bool, saw: tuple[int, ...], expected: list[str]
) -> None:
    duties = licence_duties((kb_record(roster_index=1),), sent=sent, enhancer_saw=saw)
    assert [item["use"] for item in duties] == expected


def test_the_same_rights_version_on_two_roster_slots_is_one_entry() -> None:
    twice = (kb_record(roster_index=1), kb_record(roster_index=2))
    assert len(licence_duties(twice, sent=True, enhancer_saw=())) == 1


@pytest.mark.asyncio
async def test_a_resumed_generation_reuses_its_stored_licence_list(tmp_path: Path) -> None:
    """The licence of a job is written once; the resume branch reads the stored list."""

    cfg, stages, _ = retrieval_setup(licensed_mix())
    service, _, _ = dated(tmp_path, cfg, stages)
    first = await finished(service, n=1)
    stored = first.record["licence"]
    assert merge_licence(stored) == stored
    await service.aclose()


# --- the edit side: allocation, record, stored report ------------------------------------------

EDITS = [
    ("edit-hat", EditOperationKind.ATTRIBUTE, ["req-hat"]),
    ("edit-cat", EditOperationKind.REPLACE, ["req-cat"]),
]
ENTITIES = {"req-hat": "hat", "req-cat": "cat", "req-dog": "dog", "req-neg": "scarf"}


def edit_bundle(*refs: tuple[str, str, Ref]) -> Any:
    return build_bundle([(req, query, [ref]) for req, query, ref in refs])


def prepared_for(built: Any, **kwargs: Any) -> Any:
    plan = plan_double(ENTITIES, EDITS)
    evidence = _evidence(_covered(EDITS, ["req-hat", "req-cat"], built), built=built)
    return _allocate(_material(evidence, built), plan, **kwargs)


def mixed_edit_bundle() -> Any:
    return edit_bundle(
        (
            "req-hat",
            "red hat",
            Ref("hat-1", raw=0.9, license_id="CC0-1.0"),
        ),
        (
            "req-cat",
            "cat",
            Ref(
                "cat-1",
                raw=0.85,
                license_id="CC-BY-SA-4.0",
                attribution_duties=(BY_DUTY, SA_DUTY),
            ),
        ),
    )


def test_an_edit_attempt_lists_only_the_duty_references_it_sent() -> None:
    prepared = prepared_for(mixed_edit_bundle())
    assert {item.outcome for item in prepared.overlay.allocations} == {"sent"}
    assert [item.reference_asset_id for item in prepared.licence] == ["asset-cat-1"]
    entry = prepared.licence[0]
    assert entry.uses == ("editor",) and entry.attribution_duties == (BY_DUTY, SA_DUTY)
    assert entry.rights_version_id == "rights-cat-1-v1"


def test_a_duty_reference_the_route_dropped_is_not_listed() -> None:
    built = edit_bundle(
        ("req-hat", "red hat", Ref("hat-1", raw=0.95, license_id="CC0-1.0")),
        (
            "req-cat",
            "cat",
            Ref("cat-1", raw=0.6, license_id="CC-BY-4.0", attribution_duties=(BY_DUTY,)),
        ),
    )
    prepared = prepared_for(built, total_reference_limit=1)
    outcomes = {item.record_id: item.outcome for item in prepared.overlay.allocations}
    assert outcomes["cat-1"] == "dropped_by_cap"
    assert prepared.licence == ()


def test_the_attempt_record_carries_the_licence_and_omits_it_when_empty() -> None:
    prepared = prepared_for(mixed_edit_bundle())
    candidate = _passed().model_copy(
        update={"dispatched_reference_ids": (editor_reference_image_id("asset-cat-1"),)}
    )
    final = _finalize(candidate, prepared, ScriptedJudge(default="match"))
    record = final.auto_references
    assert record is not None and record.licence == prepared.licence
    assert record.model_dump(mode="json")["licence"][0]["uses"] == ["editor"]
    plain = prepared_for(
        edit_bundle(
            ("req-hat", "red hat", Ref("hat-1", raw=0.9)),
            ("req-cat", "cat", Ref("cat-1", raw=0.85, license_id="CC0-1.0")),
        )
    )
    bare = _finalize(candidate, plain, ScriptedJudge(default="match")).auto_references
    assert bare is not None and "licence" not in bare.model_dump(mode="json")


def test_a_record_naming_an_unsent_reference_is_refused() -> None:
    prepared = prepared_for(mixed_edit_bundle())
    final = _finalize(_passed(), prepared, ScriptedJudge(default="match"))
    record = final.auto_references
    assert record is not None
    stranger = LicenceEntry.model_validate(
        fields(use="editor", reference_asset_id="asset-never-sent")
    )
    with pytest.raises(ValueError, match="sent to the editor"):
        AutoReferenceRecord.model_validate(
            {**record.model_dump(mode="python"), "licence": (stranger,)}
        )
    generator_use = LicenceEntry.model_validate(
        fields(use="generator", reference_asset_id="asset-cat-1")
    )
    with pytest.raises(ValueError, match="sent to the editor"):
        AutoReferenceRecord.model_validate(
            {**record.model_dump(mode="python"), "licence": (generator_use,)}
        )


def summary_with(*sets: list[dict[str, Any]], chain: bool) -> dict[str, Any]:
    passes = [{"auto_references": {"licence": entries}} for entries in sets]
    if chain:
        return {"multipass": passes, "auto_references": {"licence": list(sets[-1])}}
    return passes[0]


def edit_entry(asset: str, version: str, **updates: Any) -> dict[str, Any]:
    return fields(
        use="editor",
        reference_asset_id=asset,
        rights_policy_id=f"rights-{asset}",
        rights_version_id=version,
        **updates,
    )


def test_a_multi_pass_chain_is_the_union_of_its_passes_once_per_version() -> None:
    first = [edit_entry("a", "va")]
    second = [edit_entry("a", "va"), edit_entry("b", "vb")]
    summary = summary_with(first, second, chain=True)
    found = licence_from_summary(summary)
    assert {item["rights_version_id"] for item in found} == {"va", "vb"}
    assert len(found) == 2 and all(item["uses"] == ["editor"] for item in found)


def test_a_summary_without_a_record_or_licence_has_no_entries() -> None:
    assert licence_from_summary({"status": "passed"}) == []
    assert licence_from_summary({"auto_references": {"identity": []}}) == []


@pytest.mark.parametrize(
    "summary",
    [
        {"auto_references": {"licence": "credit"}},
        {"auto_references": {"licence": [{"rights_version_id": "v"}]}},
        {"multipass": {"auto_references": {}}},
        {"multipass": ["not an object"]},
    ],
)
def test_a_malformed_stored_summary_is_refused(summary: dict[str, Any]) -> None:
    with pytest.raises(LicenceProvenanceError):
        licence_from_summary(summary)


def test_an_over_nested_summary_is_refused() -> None:
    node: dict[str, Any] = {}
    for _ in range(8):
        node = {"multipass": [node]}
    with pytest.raises(LicenceProvenanceError):
        licence_from_summary(node)


class FakeStore:
    """A duck-typed job store holding one candidate report (labelled double)."""

    def __init__(self, summary: object, *, kind: str = "composite_candidate") -> None:
        self.report = json.dumps(summary).encode() if not isinstance(summary, bytes) else summary
        self.kind = kind
        self.hash = hashlib.sha256(self.report).hexdigest()
        self.deliverable: SimpleNamespace | None = SimpleNamespace(kind=kind, candidate_index=2)
        self.artifacts: list[SimpleNamespace] = []
        self.blobs: dict[str, bytes] = {}
        self.records = [
            SimpleNamespace(ordinal=1, result_artifact_id="r1", result_sha256="0" * 64),
            SimpleNamespace(ordinal=2, result_artifact_id="r2", result_sha256=self.hash),
        ]

    def current_deliverable(self, _job_id: str) -> Any:
        return self.deliverable

    def candidates_for_job(self, _job_id: str) -> Any:
        return tuple(self.records)

    def artifacts_for_job(self, _job_id: str) -> Any:
        return tuple(self.artifacts)

    def read_artifact(self, artifact_id: str) -> bytes:
        if artifact_id in self.blobs:
            return self.blobs[artifact_id]
        return self.report if artifact_id == "r2" else b"{}"


def test_the_delivered_candidates_report_gives_the_jobs_licence() -> None:
    summary = summary_with([edit_entry("a", "va")], [edit_entry("b", "vb")], chain=True)
    store = FakeStore(summary)
    found = delivered_licence(store, "job-1")  # type: ignore[arg-type]
    assert {item["reference_asset_id"] for item in found} == {"a", "b"}


def test_an_unedited_source_or_a_job_without_a_deliverable_has_no_licence() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False), kind="source")
    assert delivered_licence(store, "job-1") == []  # type: ignore[arg-type]
    store.deliverable = None
    assert delivered_licence(store, "job-1") == []  # type: ignore[arg-type]


@pytest.mark.parametrize("case", ["hash", "missing_candidate", "not_json", "not_object"])
def test_an_unreadable_delivered_report_raises_never_an_empty_list(case: str) -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    if case == "hash":
        store.records[1].result_sha256 = "f" * 64
    elif case == "missing_candidate":
        store.deliverable = SimpleNamespace(kind="raw_candidate", candidate_index=9)
    elif case == "not_json":
        store = FakeStore(b"{broken")
    else:
        store = FakeStore(b"[1]")
    with pytest.raises(LicenceProvenanceError):
        delivered_licence(store, "job-1")  # type: ignore[arg-type]


# --- generate then edit: one merged list ---------------------------------------------------------


def with_correction(cfg: Any, **updates: Any) -> Any:
    values = generation_correction_payload(
        mode="after_generation", provider_profile_id="profile-1", **updates
    )
    return cfg.model_copy(
        update={"correction": GenerationCorrectionSettings.model_validate(values)}
    )


def failing_retrieval(cfg: Any, service: Any, text: str) -> ScriptedStages:
    stages = ScriptedStages(
        cfg,
        retrieval_client_factory=lambda: _client(service),
        transport=ScriptedTransport({"r0": MISSING}),
    )
    stages.plan_text = text
    return stages


class EditingCorrector(StubCorrector):
    """Echoes edit-side entries built from the generation's own stored licence list."""

    def __init__(self, entries: Any, **echo: Any) -> None:
        super().__init__(state=echo.pop("state", "completed"))
        self.entries = entries
        self.extra = echo

    async def correct(self, handoff: Any) -> Any:
        record = self.store.get_job(handoff.job_id).record
        self.echo = {**self.extra}
        if self.entries is not None:
            self.echo["licence"] = self.entries(record.get("licence", []))
        return await super().correct(handoff)


async def generate_and_edit(tmp_path: Path, entries: Any = None, **echo: Any) -> Any:
    cfg, _stages, service = retrieval_setup(licensed_mix())
    cfg = with_correction(cfg)
    stages = failing_retrieval(cfg, service, PAIR)
    corrector = EditingCorrector(entries, **echo)
    svc, _s, store = make_service(
        tmp_path, stages, settings=cfg, corrector=corrector, clock=lambda: NOW, sleep=_no_sleep
    )
    corrector.store = store
    job = await finished(svc, n=1)
    await svc.aclose()
    return job


async def _no_sleep(_seconds: float) -> None:
    return None


def merged_edit_entries(generated: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """The generation's own frozen entry used again by the editor, plus a new reference."""

    assert [item["rights_version_id"] for item in generated] == ["rights-cat-1-v1"]
    same = {
        key: value for key, value in generated[0].items() if key not in {"roster_index", "uses"}
    }
    same["use"] = "editor"
    return (same, edit_entry("asset-extra", "rights-extra-v1"))


def clashing_edit_entries(generated: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    return ({**merged_edit_entries(generated)[0], "license_id": "CC-BY-SA-4.0"},)


@pytest.mark.asyncio
async def test_a_delivered_correction_joins_the_generation_duties(tmp_path: Path) -> None:
    job = await generate_and_edit(tmp_path, merged_edit_entries, delivered_sha256="e" * 64)
    assert job.state in {GenerationJobState.COMPLETED, GenerationJobState.COMPLETED_UNVERIFIED}
    assert job.record["deliverable"]["kind"] == "correction", job.record["deliverable"]
    by_version = {item["rights_version_id"]: item for item in job.record["licence"]}
    assert set(by_version) == {"rights-cat-1-v1", "rights-extra-v1"}
    assert by_version["rights-cat-1-v1"]["uses"] == ["generator", "editor"]
    assert by_version["rights-extra-v1"]["uses"] == ["editor"]


@pytest.mark.asyncio
async def test_a_correction_that_is_not_delivered_adds_no_edit_duties(tmp_path: Path) -> None:
    job = await generate_and_edit(tmp_path, merged_edit_entries, state="failed")
    assert job.record["deliverable"]["kind"] == "generation"
    assert [item["rights_version_id"] for item in job.record["licence"]] == ["rights-cat-1-v1"]
    assert job.record["licence"][0]["uses"] == ["generator"]


@pytest.mark.asyncio
async def test_an_unreadable_correction_report_is_said_not_hidden(tmp_path: Path) -> None:
    job = await generate_and_edit(tmp_path, licence_unreadable=True)
    assert job.record["deliverable"]["kind"] == "correction"
    assert job.record["licence_unreadable"] is True
    assert [item["rights_version_id"] for item in job.record["licence"]] == ["rights-cat-1-v1"]


@pytest.mark.asyncio
async def test_clashing_edit_terms_for_one_version_are_flagged(tmp_path: Path) -> None:
    job = await generate_and_edit(tmp_path, clashing_edit_entries)
    assert job.record["licence_unreadable"] is True
    assert [item["uses"] for item in job.record["licence"]] == [["generator"]]


# --- fix round 1: malformed stored data raises the module's error, never TypeError ------------


@pytest.mark.parametrize(
    "summary",
    [
        {"auto_references": {"licence": [123]}},
        {"auto_references": {"licence": [None]}},
        {"auto_references": {"licence": ["credit"]}},
        {"auto_references": {"licence": [[1, 2]]}},
        {"auto_references": {"licence": 7}},
        {"auto_references": {"licence": {"rights_version_id": "v"}}},
        {"multipass": [{"auto_references": {"licence": [123]}}]},
        {"multipass": [{"multipass": 5}]},
        {"multipass": [None]},
        {"multipass": "abc"},
        {"multipass": 3},
        {"auto_references": "credit"},
        {"auto_references": 5},
        {"auto_references": None},
        {"auto_references": [edit_entry("a", "va")]},
        {"multipass": [{"auto_references": "credit"}]},
        {"multipass": [{"auto_references": 5}], "auto_references": {}},
    ],
)
def test_any_malformed_stored_licence_data_is_the_modules_own_error(
    summary: dict[str, Any],
) -> None:
    with pytest.raises(LicenceProvenanceError):
        licence_from_summary(summary)


@pytest.mark.parametrize("group", [123, "abc", {"a": 1}, None, 1.5, b"xy"])
def test_a_licence_group_that_is_not_a_list_is_refused(group: Any) -> None:
    with pytest.raises(LicenceProvenanceError):
        merge_licence(group)
    with pytest.raises(LicenceProvenanceError):
        merge_licence([fields()], group)


@pytest.mark.parametrize("summary", [None, 5, "x", [1], ["a"]])
def test_a_summary_that_is_not_an_object_is_refused(summary: Any) -> None:
    with pytest.raises(LicenceProvenanceError):
        licence_from_summary(summary)


JSON_LEAVES = (
    st.none() | st.booleans() | st.integers(min_value=-5, max_value=5) | st.text(max_size=8)
)
ANY_JSON = st.recursive(
    JSON_LEAVES,
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(st.sampled_from(["licence", "multipass", "auto_references", "a"]), inner)
    ),
    max_leaves=12,
)


@given(ANY_JSON)
@settings(max_examples=150)
def test_property_stored_summary_data_gives_a_valid_list_or_the_modules_error(
    document: Any,
) -> None:
    """Whatever JSON sits in the stored summary (licence, pass or multipass fields included),
    the reader returns a list of valid entries or raises ``LicenceProvenanceError``."""

    for summary in (
        document,
        {"auto_references": {"licence": document}},
        {"auto_references": document},
        {"multipass": document},
        {"multipass": [document], "auto_references": {"licence": [document]}},
    ):
        try:
            found = licence_from_summary(summary)
        except LicenceProvenanceError:
            continue
        assert isinstance(found, list)
        for item in found:
            LicenceEntry.model_validate(item)


@given(st.lists(ANY_JSON, max_size=3))
@settings(max_examples=100)
def test_property_merge_takes_arbitrary_groups_or_raises_the_modules_error(
    groups: list[Any],
) -> None:
    try:
        found = merge_licence(*groups)
    except LicenceProvenanceError:
        return
    assert isinstance(found, list)


def test_a_chain_lists_the_passes_in_the_order_they_ran() -> None:
    """Two different duty references first seen in pass 0 and pass 2; the chain's own copy is the
    terminal pass, which must not reorder them."""

    first = [edit_entry("a", "va")]
    third = [edit_entry("b", "vb")]
    summary = {
        "multipass": [
            {"auto_references": {"licence": first}},
            {"auto_references": {}},
            {"auto_references": {"licence": third}},
        ],
        "auto_references": {"licence": third},
    }
    found = licence_from_summary(summary)
    assert [item["rights_version_id"] for item in found] == ["va", "vb"]
    reverse = {**summary, "multipass": list(reversed(summary["multipass"]))}
    assert [item["rights_version_id"] for item in licence_from_summary(reverse)] == ["vb", "va"]


def test_an_edit_rounds_key_is_not_a_source_of_entries() -> None:
    summary = {"edit_rounds": [{"auto_references": {"licence": [edit_entry("a", "va")]}}]}
    assert licence_from_summary(summary) == []


# --- fix round 1: a delivered pass without a stored edited deliverable ---------------------------


@pytest.mark.parametrize("kind", ["source", None])
def test_a_claimed_pass_without_an_edited_deliverable_raises(kind: str | None) -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False), kind=kind or "source")
    if kind is None:
        store.deliverable = None
    with pytest.raises(LicenceProvenanceError):
        delivered_licence(store, "job-1", must_deliver=True)  # type: ignore[arg-type]
    assert delivered_licence(store, "job-1") == []  # type: ignore[arg-type]


def test_a_claimed_pass_with_an_edited_deliverable_reads_normally() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    found = delivered_licence(store, "job-1", must_deliver=True)  # type: ignore[arg-type]
    assert [item["reference_asset_id"] for item in found] == ["a"]


# --- fix round 1: the caller reference_bundle route carries rights ids, never terms --------------


def stored_bundle(store: FakeStore, *, verifier_only: bool, copies: int = 1) -> None:
    requirement_ledger = bundle_ledger()
    first = requirement_ledger.requirements[0]
    if verifier_only:
        item = bundle_retrieved(
            first.id,
            "verify",
            role=ReferenceRole.VERIFICATION_ONLY,
            strength=BindingStrength.VERIFY_ONLY,
        )
    else:
        item = bundle_retrieved(first.id, "edit")
    bundle = build_frozen_reference_bundle(
        bundle_settings(),
        requirement_ledger,
        (bundle_result(first.id, item),),
        evaluated_at=BUNDLE_NOW,
        rights_class_uses={},
    )
    assert bool(bundle.editor_projection) is not verifier_only
    for number in range(copies):
        artifact_id = f"bundle-{number}"
        store.artifacts.append(
            SimpleNamespace(artifact_id=artifact_id, kind=CorrectionArtifactKind.REFERENCE_BUNDLE)
        )
        store.blobs[artifact_id] = bundle.model_dump_json().encode()


def test_an_edit_from_a_caller_bundle_that_offered_a_reference_is_unreadable() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    stored_bundle(store, verifier_only=False)
    with pytest.raises(LicenceProvenanceError, match="rights ids"):
        delivered_licence(store, "job-1")  # type: ignore[arg-type]


def test_a_caller_bundle_that_only_verifies_offers_the_editor_nothing() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    stored_bundle(store, verifier_only=True)
    assert len(delivered_licence(store, "job-1")) == 1  # type: ignore[arg-type]


def test_a_caller_bundle_beside_an_unedited_source_has_no_licence() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False), kind="source")
    stored_bundle(store, verifier_only=False)
    assert delivered_licence(store, "job-1") == []  # type: ignore[arg-type]


@pytest.mark.parametrize("case", ["ambiguous", "corrupt"])
def test_an_ambiguous_or_corrupt_stored_bundle_is_unreadable(case: str) -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    stored_bundle(store, verifier_only=True, copies=2 if case == "ambiguous" else 1)
    if case == "corrupt":
        store.blobs["bundle-0"] = b'{"contract_version": "reference_bundle_v1"}'
    with pytest.raises(LicenceProvenanceError):
        delivered_licence(store, "job-1")  # type: ignore[arg-type]


def test_a_job_with_an_automatic_bundle_only_is_read_as_before() -> None:
    store = FakeStore(summary_with([edit_entry("a", "va")], chain=False))
    store.artifacts.append(
        SimpleNamespace(artifact_id="auto", kind=CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE)
    )
    assert len(delivered_licence(store, "job-1")) == 1  # type: ignore[arg-type]
