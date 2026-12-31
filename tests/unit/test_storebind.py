"""R-206, R-258, R-261. Synthetic pictures and scripted verifier, through the v5 freeze."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_client import parse_stored_bundle
from image_correction.config import (
    GenerationPipelineSettings,
    ReferencePartInstructionSettings,
    load_profile_yaml,
)
from image_correction.generation_correction import InProcessGenerationCorrector
from image_correction.generation_jobs import new_job_id, read_verified_bundle
from image_correction.generation_prompt_composition import recompute_roster, roster_basis
from image_correction.generation_reference_verification import (
    TEMPLATE_V03_ID,
    apply_reference_verdicts,
    is_verification_of,
)
from image_correction.generation_references import (
    PART_TEMPLATE_ID,
    PART_TEMPLATE_SHA256,
    GenerationReferenceBundle,
    GenerationReferencePart,
    PartDelivery,
    RosterStyle,
    build_generation_bundle,
    compile_generation_roster,
    compile_reference_descriptions,
    frozen_bundle_withheld,
    frozen_kept_bindings,
    frozen_member_bindings,
    frozen_picture_evidence_matches,
)
from image_correction.generation_registry import GenerationCall
from image_correction.generation_retrieval import (
    bind_catalogue_allocations,
    build_retrieval_request,
)
from image_correction.knowledge_api import KnowledgeApiError
from image_correction.knowledge_auto_bundles import (
    GENERATION_PRINCIPAL_ID,
    AutoBundleRequest,
    PictureConceptMatch,
    ShownConcept,
    blob_ids_of,
    canonical_bundle_response_bytes,
    normalize_ingress_text,
)
from image_correction.knowledge_contracts import AssertionPayload
from image_correction.merged_vlm_references import ConceptBinding, apply_concepts_to_bundle
from image_correction.route_a_evidence import RouteAPick
from tests.unit import test_auto_bundle_v3_service as route
from tests.unit import test_generation_correction_binding as binding_fixture
from tests.unit import test_generation_pipeline_runtime as runtime_fixture
from tests.unit import test_generation_reference_verification as verifier_fixture
from tests.unit import test_generation_retrieval as retrieval
from tests.unit import test_merged_vlm_references as merged_fixture
from tests.unit import test_storepick as store
from tests.unit.generation_pipeline_doubles import build_store

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/evaluation/r3-gen-8gb.example.yaml"
SHARED, HAT, ROBE = store.SHARED, store.HAT, store.ROBE
NAMES = {HAT: store.HAT_NAME, ROBE: store.ROBE_NAME}
DESCRIPTIONS = {HAT: "Round woven headpiece", ROBE: "Crossed collar with long panels"}
PART = {"template_id": PART_TEMPLATE_ID, "template_sha256": PART_TEMPLATE_SHA256}


def _profile() -> dict[str, Any]:
    return load_profile_yaml(PROFILE.read_text(encoding="utf-8"))["generation_pipeline"]


@pytest.mark.parametrize("delivery", get_args(PartDelivery))
def test_part_profile_accepts_each_delivery(delivery: PartDelivery) -> None:
    body = _profile()
    body["part_instruction"] = {**PART, "delivery": delivery}
    body["retrieval"]["mode"] = "auto"
    body["retrieval"]["knowledge"] = retrieval.KNOWLEDGE
    body["retrieval"]["reference_verification"]["template_id"] = TEMPLATE_V03_ID
    assert GenerationPipelineSettings.model_validate(body).part_instruction.delivery == delivery


@pytest.mark.parametrize(
    "overrides",
    [
        {"template_id": "foreign"},
        {"template_sha256": "0" * 64},
        {"delivery": True},
        {"delivery": "unknown"},
        {"unconfigured": True},
    ],
)
def test_part_profile_refuses_wrong_template_and_modes(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ReferencePartInstructionSettings.model_validate(
            {
                **PART,
                "delivery": "picture_and_description",
                **overrides,
            }
        )
    with pytest.raises(ValidationError):
        ReferencePartInstructionSettings.model_validate(PART)


def test_v03_requires_picture_evidence_at_profile_and_call() -> None:
    body = _profile()
    body["retrieval"]["reference_verification"]["template_id"] = TEMPLATE_V03_ID
    with pytest.raises(ValidationError, match="requires part_instruction"):
        GenerationPipelineSettings.model_validate(body)
    bundle, images, ledger = verifier_fixture.retrieved()
    reader = verifier_fixture.ScriptedVerifier()
    result = verifier_fixture.verify(
        reader,
        bundle,
        images,
        ledger,
        settings=verifier_fixture.with_settings(template_id=TEMPLATE_V03_ID),
    )
    assert result.failure == "picture_binding_evidence_mismatch"
    assert not reader.calls and not result.bundle.references


def test_zero_receiver_slots_name_each_allocation_loss_without_a_request() -> None:
    settings = retrieval.retrieval_settings(
        concept_selection=_profile()["retrieval"]["concept_selection"]
    )
    words = retrieval._keyword_set(verifier_fixture.PAIR, source_settings=settings)
    first, second = words.requested
    result = retrieval._retrieve(
        words,
        lambda: pytest.fail("the capacity-less route must not freeze pictures"),
        config=settings,
        generator_max_reference_images=0,
        picks=(RouteAPick(first.requirement_id, HAT, "c" * 64, (SHARED,)),),
        part_delivery="picture_and_description",
    )
    assert not result.bundle.references
    assert {word.requirement_id: word.picture_drop_reason for word in result.bundle.keywords} == {
        first.requirement_id: "picture_limit",
        second.requirement_id: "concept_not_selected",
    }


async def _freeze_and_retrieve(
    env: Any,
    candidates: dict[str, tuple[str, ...]],
    *,
    limit: int,
    delivery: PartDelivery = "picture_and_description",
    per_keyword: int = 1,
    job_id: str = retrieval.JOB_ID,
) -> tuple[Any, Any, Any, str, Counter[str]]:
    text = ", ".join(f"entity:{NAMES[concept]}" for concept in candidates)
    config = retrieval.retrieval_settings(
        concept_selection=_profile()["retrieval"]["concept_selection"],
        per_keyword_max_references=per_keyword,
        reference_verification={**retrieval.REFERENCE_VERIFICATION, "template_id": TEMPLATE_V03_ID},
    )
    keywords = retrieval._keyword_set(text, source_settings=config)
    _, ledger = retrieval._tags(text)
    picks = {}
    for concept, keyword in zip(candidates, keywords.requested, strict=True):
        query = normalize_ingress_text(keyword.query, field="keyword")
        pool = hashlib.sha256(("pool-" + query).encode()).hexdigest()
        assets = candidates[concept]
        env.service._pool_bindings.record(
            GENERATION_PRINCIPAL_ID,
            pool,
            route.binding(
                env.revision,
                job_id=job_id,
                query_sha256=route.sha(query),
                concepts={concept: assets},
            ),
        )
        picks[keyword.requirement_id] = RouteAPick(keyword.requirement_id, concept, pool, assets)
    request = build_retrieval_request(
        keywords,
        job_id=job_id,
        max_bundle_bytes=config.knowledge.max_bundle_bytes,
        per_keyword_max_references=per_keyword,
        picks=picks,
        catalogue_only=True,
        total_reference_limit=limit,
        prefer_item_alone=delivery == "prefer_item_alone",
    )
    service = await env.service.freeze_auto_bundle(request, principal_id=GENERATION_PRINCIPAL_ID)
    reads: Counter[str] = Counter()
    blobs = {
        blob: await env.service.read_auto_bundle_blob(
            service.bundle_id, blob, principal_id=GENERATION_PRINCIPAL_ID
        )
        for blob in blob_ids_of(service)
    }

    def transport(incoming: httpx.Request) -> httpx.Response:
        if incoming.method == "POST":
            assert AutoBundleRequest.model_validate_json(incoming.content) == request
            return httpx.Response(
                200,
                content=canonical_bundle_response_bytes(service),
                headers={"content-type": "application/json"},
            )
        blob = incoming.url.path.rsplit("/", 1)[1]
        reads[blob] += 1
        data, metadata = blobs[blob]
        return httpx.Response(
            200,
            content=data,
            headers={"content-type": metadata.media_type, "x-content-sha256": blob},
        )

    outcome = retrieval._retrieve(
        keywords,
        lambda: retrieval._client(transport),
        config=config,
        now=service.frozen_at,
        horizon=service.frozen_at,
        generator_max_reference_images=limit,
        job_id=job_id,
        picks=tuple(picks.values()),
        part_delivery=delivery,
        transfer_reader_policy=service.transfer_reader_policy,
    )
    assert outcome.bundle.retrieval_failure is None
    return outcome, service, ledger, text, reads


@pytest.mark.parametrize("style", get_args(RosterStyle))
async def test_shared_picture_serves_both_keywords_in_each_roster(
    project_root: Path,
    project_tmp: Path,
    style: RosterStyle,
) -> None:
    async with store._environment(
        project_root, project_tmp, settings=store._settings(), descriptions=DESCRIPTIONS
    ) as env:
        outcome, service, ledger, text, reads = await _freeze_and_retrieve(
            env,
            {HAT: (SHARED,), ROBE: (SHARED,)},
            limit=1,
        )
    assert parse_stored_bundle(outcome.service_bundle_bytes) == service
    assert list(reads.values()) == [1]
    bundle = bind_catalogue_allocations(outcome.bundle, outcome.route_a_picks)
    assert len(bundle.route_a) == 2
    (reference,) = bundle.references
    assert {part.match.matched.concept_id: part.match.assertion_id for part in reference.parts} == {
        HAT: "assertion-2",
        ROBE: "assertion-1",
    }
    roster = compile_generation_roster(bundle.references, style=style)
    assert roster.indexes == (1,) and all(name in roster.text for name in NAMES.values())
    assert recompute_roster(roster_basis(bundle.references, style)) == ((SHARED,), roster.text)
    hat_position = next(
        index
        for index, part in enumerate(reference.parts, 1)
        if part.match.matched.concept_id == HAT
    )
    hat_keyword = reference.parts[hat_position - 1].keyword_id
    judge = verifier_fixture.ScriptedVerifier(
        verifier_fixture.verdicts(**{f"R1K{hat_position}": "drop_off_concept"})
    )
    result = verifier_fixture.verify(
        judge,
        bundle,
        dict(outcome.images),
        ledger,
        text=text,
        settings=verifier_fixture.with_settings(template_id=TEMPLATE_V03_ID),
    )
    (call,) = judge.calls
    (image,) = call["payload"]["images"]
    assert len(call["images"]) == 1
    assert {
        item["requested_name"]: item["declared_other_names"] for item in image["requested"]
    } == {
        NAMES[HAT]: [NAMES[ROBE]],
        NAMES[ROBE]: [NAMES[HAT]],
    }
    (kept,) = result.bundle.references
    assert kept.keyword_ids == tuple(key for key in reference.keyword_ids if key != hat_keyword)
    assert {row.keyword_id: row.outcome for row in result.bundle.allocations} == {
        key: "dropped_reference_off_concept" if key == hat_keyword else "sent"
        for key in reference.keyword_ids
    }
    trimmed = compile_generation_roster(result.bundle.references, style=style).text
    assert NAMES[HAT] not in trimmed and DESCRIPTIONS[ROBE] in trimmed
    assert is_verification_of(bundle, result.bundle, template_id=TEMPLATE_V03_ID)
    assert frozen_picture_evidence_matches(result.bundle, service)
    first = result.bundle.allocations[0]
    assert first.part is not None
    foreign = first.part.match.model_copy(update={"assertion_id": "foreign-assertion"})
    forged = first.model_copy(update={"part": first.part.model_copy(update={"match": foreign})})
    assert not frozen_picture_evidence_matches(
        result.bundle.model_copy(update={"allocations": (forged, *result.bundle.allocations[1:])}),
        service,
    )
    assert (
        GenerationReferenceBundle.model_validate_json(result.bundle.model_dump_json())
        == result.bundle
    )
    # The correction gets the kept item of the picture and never the refused one.
    members = frozen_member_bindings(service)
    assert frozen_bundle_withheld(result.bundle, members, verification_on=True) is None
    handed_over = frozen_kept_bindings(result.bundle, members)
    assert handed_over is not None and handed_over < members
    assert {row[0] for row in handed_over} == set(kept.requirement_ids)
    handoff = replace(
        binding_fixture._handoff(
            ledger, result.bundle, outcome.service_bundle_bytes, dict(outcome.images)
        ),
        job_id=service.job_id,
    )
    frozen = InProcessGenerationCorrector._frozen(handoff)
    assert frozen.kept_bindings == handed_over and frozen.catalogue_bound
    assert frozen.retrieved is not None and list(frozen.retrieved.blobs) == [reference.blob_id]


@pytest.mark.parametrize(
    "case", ["shared-only", "separate", "solo-and-shared", "known-clean", "description-only"]
)
async def test_other_picture_cases(project_root: Path, project_tmp: Path, case: str) -> None:
    delivery: PartDelivery = {
        "known-clean": "prefer_item_alone",
        "description-only": "description_only",
    }.get(case, "picture_and_description")
    candidates = {
        "shared-only": {HAT: (SHARED,)},
        "separate": {HAT: ("solo-2",), ROBE: ("solo-1",)},
        "solo-and-shared": {HAT: ("solo-2", SHARED)},
        "known-clean": {HAT: (SHARED, "solo-2"), ROBE: (SHARED,)},
        "description-only": {HAT: (SHARED,)},
    }[case]
    async with store._environment(
        project_root,
        project_tmp,
        settings=store._settings(),
        descriptions=DESCRIPTIONS,
        item_alone=(HAT,) if case == "known-clean" else (),
    ) as env:
        outcome, service, _, _, reads = await _freeze_and_retrieve(
            env,
            candidates,
            limit=2,
            delivery=delivery,
            per_keyword=2 if case == "solo-and-shared" else 1,
        )
    records = outcome.bundle.references
    assert (
        tuple(item.reference_asset_id for item in records)
        == service.picture_selection.picture_order
    )
    assert all(count == 1 for count in reads.values())
    if case == "description-only":
        assert records[0].description_only
        text = compile_reference_descriptions(records)
        assert DESCRIPTIONS[HAT] in text and NAMES[ROBE] not in text
        assert recompute_roster(roster_basis((), "image_n", records)) == ((), text)
    elif case == "shared-only":
        assert "take only" in compile_generation_roster(records, style="image_n").text
        assert DESCRIPTIONS[HAT] in compile_generation_roster(records, style="image_n").text
    elif case in {"solo-and-shared", "known-clean"}:
        assert [item.reference_asset_id for item in records] == ["solo-2", SHARED]
        assert records[0].parts[0].match.item_alone is (case == "known-clean")
    else:
        assert len(records) == 2 and all(len(item.parts) == 1 for item in records)


@pytest.mark.parametrize("withdraw", [False, True])
async def test_reopened_picture_refuses_a_stale_assertion(
    project_root: Path,
    project_tmp: Path,
    withdraw: bool,
) -> None:
    async with store._environment(project_root, project_tmp, settings=store._settings()) as env:
        _, service, _, _, _ = await _freeze_and_retrieve(env, {HAT: (SHARED,)}, limit=1)
        head = env.store.get_current("assertion-2")
        revised = head.payload.assertion.model_copy(
            update={
                "version_id": "different-assertion-version",
                "withdrawn": withdraw,
            }
        )
        store.vectors._write(env, store.vectors._revise(head, AssertionPayload(assertion=revised)))
        (blob_id,) = blob_ids_of(service)
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.read_auto_bundle_blob(
                service.bundle_id, blob_id, principal_id=GENERATION_PRINCIPAL_ID
            )
        assert caught.value.code == "evidence_not_current"


async def test_resume_reader_rebinds_the_committed_service_reply(
    project_root: Path,
    project_tmp: Path,
) -> None:
    from datetime import timedelta

    job_id = new_job_id()
    async with store._environment(project_root, project_tmp, settings=store._settings()) as env:
        outcome, service, ledger, text, _ = await _freeze_and_retrieve(
            env,
            {HAT: (SHARED,), ROBE: (SHARED,)},
            limit=1,
            job_id=job_id,
        )
    bundle = bind_catalogue_allocations(outcome.bundle, outcome.route_a_picks)
    verified = verifier_fixture.verify(
        verifier_fixture.ScriptedVerifier(),
        bundle,
        dict(outcome.images),
        ledger,
        text=text,
        owner=job_id,
        settings=verifier_fixture.with_settings(template_id=TEMPLATE_V03_ID),
    ).bundle
    jobs = build_store(project_tmp / "resume-store", interruption_policy="resume")
    jobs.create_job(
        actor_id="fixture",
        idempotency_key="fixture",
        request_sha256=bundle.original_prompt_sha256,
        config_sha256="c" * 64,
        deadline_at=service.frozen_at + timedelta(minutes=1),
        now=service.frozen_at,
        job_id=job_id,
    )
    jobs.add_artifact(
        job_id, "bundle", 0, verified.model_dump_json().encode(), media_type="application/json"
    )
    jobs.add_artifact(
        job_id, "service_bundle", 0, outcome.service_bundle_bytes, media_type="application/json"
    )
    for reference in verified.references:
        jobs.add_artifact(
            job_id,
            "reference",
            reference.roster_index - 1,
            outcome.images[reference.blob_id],
            media_type=reference.media_type,
        )
    jobs.merge_record(
        job_id, expected_resumes=0, record_update={"retrieval": {"bundle_sha256": verified.sha256}}
    )
    assert read_verified_bundle(jobs, job_id) == verified


@given(
    st.lists(
        st.sampled_from(("keep", "drop_conflict", "drop_off_concept", "unknown")),
        min_size=2,
        max_size=2,
    )
)
def test_v03_verdict_coverage_property(answers: list[str]) -> None:
    from image_correction.generation_reference_verification import parse_verdicts

    ids = ["R1K1", "R1K2"]
    rows = [(key, verdict, "fixture evidence") for key, verdict in zip(ids, answers, strict=True)]
    parsed = parse_verdicts(verifier_fixture.reply(rows).content, ids)
    assert parsed is not None and set(parsed) == set(ids)
    assert parse_verdicts(verifier_fixture.reply(rows[:1]).content, ids) is None
    assert parse_verdicts(verifier_fixture.reply([rows[0], rows[0]]).content, ids) is None
    assert (
        parse_verdicts(verifier_fixture.reply([rows[0], ("R2K1", *rows[1][1:])]).content, ids)
        is None
    )


def _two_binding_fixture() -> GenerationReferenceBundle:
    bundle, _, _ = verifier_fixture.retrieved(
        refs={
            word.requirement_id: [retrieval.Ref(name)]
            for word, name in zip(
                retrieval._keyword_set(verifier_fixture.PAIR).requested, ("cat", "hat"), strict=True
            )
        }
    )
    first = bundle.references[0]
    names = tuple(
        ShownConcept(concept_id=word.keyword_id, name=word.query) for word in bundle.keywords
    )
    parts = tuple(
        GenerationReferencePart(
            keyword_id=word.keyword_id,
            record_id=first.record_id,
            subject=word.query,
            match=PictureConceptMatch(
                matched=name,
                other_shown=(other,),
                assertion_id=word.requirement_id,
                assertion_sha256="a" * 64,
                description=f"Stored appearance of {word.query}",
            ),
            allowed_transfers=(),
            prohibited_transfers=(),
        )
        for word, name, other in zip(bundle.keywords, names, names[::-1], strict=True)
    )
    allocations = tuple(
        row.model_copy(
            update={
                "record_id": first.record_id,
                "reference_asset_id": first.reference_asset_id,
                "blob_id": first.blob_id,
                "part": part,
            }
        )
        for row, part in zip(bundle.allocations, parts, strict=True)
    )
    reference = first.model_copy(
        update={
            "parts": parts,
            "part_delivery": "picture_and_description",
            "allowed_transfers": (),
            "keyword_ids": tuple(word.keyword_id for word in bundle.keywords),
            "requirement_ids": tuple(word.requirement_id for word in bundle.keywords),
            "subject": parts[0].subject,
        }
    )
    return build_generation_bundle(
        {
            **bundle.model_dump(exclude={"sha256"}),
            "allocations": allocations,
            "references": (reference,),
        }
    )


@given(st.tuples(st.booleans(), st.booleans()))
def test_each_requested_binding_is_served_or_has_a_named_drop(keep: tuple[bool, bool]) -> None:
    bundle = _two_binding_fixture()
    result = apply_reference_verdicts(
        bundle,
        verdicts={
            f"R1K{i}": ("keep" if keep_it else "drop_off_concept", "fixture reason")
            for i, keep_it in enumerate(keep, 1)
        },
        template_id=TEMPLATE_V03_ID,
        failure=None,
        vlm_stage="verification",
        vlm_model="fixture",
        calls=1,
        reply_sha256s=("a" * 64,),
    )
    assert {row.keyword_id for row in result.allocations} == {
        row.keyword_id for row in bundle.keywords
    }
    assert len(result.references) == int(any(keep))
    carried = {key for record in result.references for key in record.keyword_ids}
    for row, keep_it in zip(result.allocations, keep, strict=True):
        assert (row.keyword_id in carried) is keep_it
        assert row.outcome == ("sent" if keep_it else "dropped_reference_off_concept")
    assert is_verification_of(bundle, result, template_id=TEMPLATE_V03_ID)


@pytest.mark.parametrize("foreign", [False, True])
def test_merged_governance_keeps_only_the_approved_keyword(foreign: bool) -> None:
    bundle = _two_binding_fixture()
    (picture,) = bundle.references
    ids = {part.match.matched.concept_id: (picture.record_id,) for part in picture.parts}
    rows = tuple(
        RouteAPick(
            word.requirement_id,
            part.match.matched.concept_id,
            "c" * 64,
            ("foreign" if foreign and index == 0 else picture.reference_asset_id,),
        )
        for index, (word, part) in enumerate(zip(bundle.keywords, picture.parts, strict=True))
    )
    result = apply_concepts_to_bundle(
        bundle,
        merged_fixture._gen_result(bundle, dict(zip(ids, ("excluded", "wanted"), strict=True))),
        rule_net={},
        binding=ConceptBinding(ids),
        route_a=rows,
    )
    if foreign:
        assert not result.references and "concept_binding_ambiguous" in result.cap_reasons
    else:
        (kept,) = result.references
        assert kept.keyword_ids == (bundle.keywords[1].keyword_id,)
        assert [row.outcome for row in result.allocations] == ["dropped_concept_excluded", "sent"]


@pytest.mark.parametrize("description_only", [False, True])
async def test_runtime_dispatch_part_delivery(description_only: bool) -> None:
    built, text, reference = runtime_fixture.stages()
    context = runtime_fixture.context()
    (record,) = _two_binding_fixture().references
    raster = b"labelled image-client input"
    if description_only:
        record = record.model_copy(update={"part_delivery": "description_only"})
        context = replace(context, reference_descriptions=(record,))
        roster = ()
    else:
        roster = (record,)
    prompt = await built.prepare_prompt(context, runtime_fixture.tags_plan(), roster, {})
    await built.generate_call(
        context,
        GenerationCall(seed=1, n=1),
        prompt.generator_prompt,
        (raster,) if prompt.send_references else (),
    )
    if description_only:
        assert not reference.calls and len(text.calls) == 1
        assert "Stored appearance of cat" in text.calls[0][0]
        assert "Stored appearance of hat" in text.calls[0][0]
    else:
        assert not text.calls and len(reference.calls) == 1
        assert reference.calls[0][1]["references"] == (raster,)
        assert "cat" in reference.calls[0][0] and "hat" in reference.calls[0][0]
    await built.aclose()
