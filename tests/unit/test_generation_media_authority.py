"""R-242 optional generation media authority through CPU-only contracts and doubles."""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import GenerationDeadlineSettings
from image_correction.generation_acceptance import check_image_candidate_leak
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_media_authority import (
    CLOUD_MEDIA_NOT_AUTHORIZED,
    CorrectionMediaInputs,
    GenerationMediaAuthority,
    external_media_permitted,
    frozen_media_authority,
)
from image_correction.generation_pipeline import (
    OPTIONAL_REQUEST_FIELDS,
    GenerationPipelineService,
    GenerationSubmission,
    PlanOutcome,
    RequestImage,
    StageContext,
)
from image_correction.generation_reference_second_look import SecondLookStage, ask_rows
from image_correction.generation_reference_verification import verify_generation_references
from image_correction.generation_retrieval import GenerationRetrievalOutcome
from image_correction.generation_verifier_route import VerifierJobRecord
from image_correction.ocr_contracts import OcrResponse
from image_correction.reference_downscale import downscale_reference_png
from image_correction.reference_image_text import (
    ReferenceImageTextReader,
    ReferenceTextUnreadableError,
)
from image_correction.references import RightsDecision
from image_correction.rights_classes import RightsClassUse
from tests.support.generation_media import fixture_media_authority
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.auto_reference_doubles import NOW, Ref
from tests.unit.generation_acceptance_doubles import (
    MISSING,
    PROMPT_TAGS,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    png_bytes,
    real_verifier,
    reference_item,
)
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    ScriptedStages,
    build_store,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.test_candidate_leak_check import (
    ACTOR,
    LEDGER,
    PROMPT,
    ScriptedOcrReader,
    _acceptance_settings,
    _after_gen_settings,
    _ForwardingLeakStages,
    _leak_settings,
    _ocr_response,
    _ScriptedCorrector,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_enhancement import CLEAN, COLLAR_BINDINGS, attachment, collar_script
from tests.unit.test_generation_identity_judge import (
    JOB_ID as IDENTITY_JOB,
)
from tests.unit.test_generation_identity_judge import (
    Provider,
    judge,
    route_for,
)
from tests.unit.test_generation_pipeline_runtime import acceptance_inputs
from tests.unit.test_generation_pipeline_runtime import stages as runtime_stages
from tests.unit.test_generation_reference_second_look import (
    JOB_ID as SECOND_JOB,
)
from tests.unit.test_generation_reference_second_look import (
    SETTINGS as SECOND_SETTINGS,
)
from tests.unit.test_generation_reference_second_look import (
    ScriptedLook,
    _row,
)
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    verdicts,
    with_settings,
)
from tests.unit.test_generation_resume_pipeline import DATED, crash, job_of, restart, tamper
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    Service,
    _client,
    _keyword_set,
    _retrieve,
    _tags,
    retrieval_settings,
)
from tests.unit.test_reference_text_check_760 import WATERMARK, OcrDouble, harness

pytestmark = pytest.mark.usefixtures("no_network")

PAIR = "entity:cat, entity:hat"


def _ref(name: str, *, permitted: bool = True, **changes: Any) -> Ref:
    fields: dict[str, Any] = {
        "cloud": RightsDecision.GRANTED if permitted else RightsDecision.DENIED,
        "cloud_retention": True,
    }
    return Ref(name, **(fields | changes))


def _freeze(
    cats: list[Ref],
    hats: list[Ref],
    *,
    per_keyword: int = 2,
    class_uses: dict[str, frozenset[RightsClassUse]] | None = None,
) -> GenerationRetrievalOutcome:
    keywords = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keywords.keywords)
    service = Service({cat: cats, hat: hats}, rights_class_uses=class_uses)
    outcome = _retrieve(
        keywords,
        lambda: _client(service),
        config=retrieval_settings(
            per_keyword_max_references=per_keyword,
            reference_verification={**REFERENCE_VERIFICATION, "max_refills_per_concept": 2},
        ),
    )
    assert outcome.service_bundle_bytes and outcome.bundle.references
    return outcome


def _proof(outcome: GenerationRetrievalOutcome, **changes: Any) -> GenerationMediaAuthority:
    bundle = outcome.bundle
    fields: dict[str, Any] = {
        "job_id": bundle.job_id,
        "prompt_sha256": bundle.original_prompt_sha256,
        "deadline_monotonic": time.monotonic() + 60.0,
        "cancelled": lambda: False,
        "horizon": NOW + timedelta(seconds=60),
        "bundle": bundle,
        "service_bundle_bytes": outcome.service_bundle_bytes,
        "records": (*bundle.references, *(item.reference for item in outcome.reserve)),
        "user_reference_digests": (),
    }
    return frozen_media_authority(**(fields | changes))


def _permits(authority: GenerationMediaAuthority, *refs: str, **changes: Any) -> bool:
    fields: dict[str, Any] = {
        "job_id": authority.job_id,
        "prompt_sha256": authority.prompt_sha256,
        "references": refs,
    }
    return external_media_permitted(authority, **(fields | changes))


def _short_deadlines() -> GenerationDeadlineSettings:
    return GenerationDeadlineSettings(
        job_seconds=900,
        planning_seconds=60,
        retrieval_seconds=60,
        enhancement_seconds=60,
        generation_seconds=60,
        verification_seconds=60,
    )


def test_exact_frozen_rights_grant_only_the_governing_record() -> None:
    outcome = _freeze([_ref("cat")], [_ref("hat", permitted=False)])
    proof = _proof(outcome)
    records = {item.record_id: item for item in outcome.bundle.references}
    cat, hat = records["cat"], records["hat"]
    assert _permits(proof, cat.blob_id)
    assert not _permits(proof, hat.blob_id)
    assert not _permits(proof, cat.blob_id, hat.blob_id)
    assert not _permits(proof, cat.blob_id, job_id="other-job")
    assert not _permits(proof, cat.blob_id, prompt_sha256="e" * 64)
    assert not _permits(proof, "f" * 64)
    assert _permits(proof, candidate="f" * 64)
    assert not _permits(proof, candidate=hat.blob_id)


@pytest.mark.parametrize("retention", [None, False])
def test_frozen_transfer_grant_without_cloud_retention_is_refused(retention: bool | None) -> None:
    outcome = _freeze([_ref("cat", cloud_retention=retention)], [])
    (reference,) = outcome.bundle.references
    assert not _permits(_proof(outcome), reference.blob_id)


@pytest.mark.parametrize("cloud_vlm", [False, True])
def test_frozen_rights_class_distinguishes_local_and_cloud_vlm(cloud_vlm: bool) -> None:
    uses = {RightsClassUse.LOCAL_VLM, RightsClassUse.EDITOR_REFERENCE}
    if cloud_vlm:
        uses.add(RightsClassUse.CLOUD_VLM)
    outcome = _freeze(
        [_ref("cat", license_id="rights-class:fixture")],
        [],
        class_uses={"fixture": frozenset(uses)},
    )
    (reference,) = outcome.bundle.references
    assert _permits(_proof(outcome), reference.blob_id) is cloud_vlm


def test_missing_expired_and_tampered_service_bundle_never_grants_a_reference() -> None:
    outcome = _freeze([_ref("cat")], [])
    (record,) = outcome.bundle.references
    assert _permits(_proof(outcome), record.blob_id)
    assert not _permits(_proof(outcome, service_bundle_bytes=None), record.blob_id)
    assert outcome.service_bundle_bytes is not None
    wire = json.loads(outcome.service_bundle_bytes)
    wire["job_id"] = "foreign-job"
    assert not _permits(
        _proof(outcome, service_bundle_bytes=json.dumps(wire).encode()), record.blob_id
    )
    assert outcome.bundle.expires_at is not None
    assert not _permits(_proof(outcome, horizon=outcome.bundle.expires_at), record.blob_id)
    assert not _permits(_proof(outcome, cancelled=lambda: True), record.blob_id)
    assert not _permits(_proof(outcome, deadline_monotonic=time.monotonic() - 1.0), record.blob_id)


@pytest.mark.parametrize(
    "field",
    [
        "reference_version_id",
        "rights_version_id",
        "rights_payload_sha256",
        "record_id",
        "reference_role",
    ],
)
def test_mismatching_original_record_cannot_borrow_the_frozen_grant(field: str) -> None:
    outcome = _freeze([_ref("cat")], [])
    (record,) = outcome.bundle.references
    forged = record.model_copy(update={field: "a" * 64})
    assert not _permits(_proof(outcome, records=(forged,)), record.blob_id)


@pytest.mark.parametrize("reverse", [False, True])
def test_deduplicated_bytes_keep_every_origins_cloud_restriction(reverse: bool) -> None:
    outcome = _freeze([_ref("cat", seed=1)], [_ref("hat", permitted=False, seed=1)])
    records = outcome.bundle.references
    assert len(records) == 2 and records[0].blob_id == records[1].blob_id
    selected = tuple(reversed(records)) if reverse else records
    proof = _proof(outcome, records=selected)
    assert not _permits(proof, records[0].blob_id)
    surviving = tuple(record for record in records if record.record_id == "cat")
    assert not _permits(_proof(outcome, records=surviving), records[0].blob_id)
    single = _freeze([_ref("cat")], [])
    (record,) = single.bundle.references
    user_overlap = _proof(single, user_reference_digests=(record.blob_id,))
    assert not _permits(user_overlap, record.blob_id)
    assert not _permits(user_overlap, candidate=record.blob_id)


@given(st.permutations((("a" * 64, "c" * 64), ("b" * 64, "c" * 64))))
def test_derivative_collision_is_denied_in_any_order(pairs: list[tuple[str, str]]) -> None:
    proof = fixture_media_authority("job", "d" * 64, ("a" * 64,), unavailable=("b" * 64,))
    transformed = proof.with_reference_derivatives(pairs)
    assert not _permits(transformed, "c" * 64)
    assert not _permits(transformed, candidate="c" * 64)
    assert _permits(transformed, "a" * 64)
    assert not _permits(transformed, "b" * 64)


@given(st.booleans(), st.booleans())
def test_transitive_derivative_collision_restricts_every_later_alias(
    reverse: bool, separate_calls: bool
) -> None:
    denied, permitted, derivative = "a" * 64, "b" * 64, "c" * 64
    proof = fixture_media_authority("job", "d" * 64, (permitted,), unavailable=(denied,))
    pairs = [(denied, permitted), (permitted, derivative)]
    if reverse:
        pairs.reverse()
    if separate_calls:
        for pair in pairs:
            proof = proof.with_reference_derivatives((pair,))
    else:
        proof = proof.with_reference_derivatives(pairs)
    assert not _permits(proof, permitted) and not _permits(proof, candidate=permitted)
    assert not _permits(proof, derivative) and not _permits(proof, candidate=derivative)


@given(st.booleans(), st.booleans())
def test_source_and_sample_derivatives_cannot_borrow_each_others_grant(
    user_source: bool, reverse: bool
) -> None:
    original, sample, sent = "a" * 64, "b" * 64, "c" * 64
    proof = fixture_media_authority("job", "d" * 64, (original,), unavailable=(sample,))
    if reverse:
        transformed = proof.with_candidate_input(original, sent, user_source=user_source)
        transformed = transformed.with_reference_derivatives(((sample, sent),))
    else:
        transformed = proof.with_reference_derivatives(((sample, sent),))
        transformed = transformed.with_candidate_input(original, sent, user_source=user_source)
    assert not _permits(transformed, sent)
    assert not _permits(transformed, candidate=sent)
    assert _permits(transformed, candidate=original)
    assert _permits(transformed, original) is not user_source
    assert not _permits(transformed, candidate=sample)
    copied = proof.with_candidate_input(sample, original, user_source=True)
    assert not _permits(copied, candidate=original)


def test_verified_derivatives_keep_their_own_role_grants_without_authorizing_unknown_samples() -> (
    None
):
    origin, sent, canvas, prepared = "a" * 64, "b" * 64, "c" * 64, "e" * 64
    proof = fixture_media_authority("job", "d" * 64, (origin,))
    assert not _permits(proof, sent)
    proof = proof.with_reference_derivatives(((origin, sent),))
    assert _permits(proof, origin, sent)
    proof = proof.with_candidate_input(canvas, prepared, user_source=True)
    assert _permits(proof, candidate=canvas) and _permits(proof, candidate=prepared)
    assert not _permits(proof, canvas) and not _permits(proof, prepared)


def test_reference_verifier_prefers_the_selected_role_and_checks_the_refill_before_dispatch() -> (
    None
):
    outcome = _freeze(
        [_ref("cat", raw=0.91), _ref("cat-reserve", permitted=False, raw=0.8)],
        [_ref("hat")],
        per_keyword=1,
    )
    assert outcome.reserve
    _, ledger = _tags(PAIR)

    def run(provider_id: str, verifier: ScriptedVerifier, **changes: Any):
        fields: dict[str, Any] = {
            "bundle": outcome.bundle,
            "images": outcome.images,
            "request_text": PAIR,
            "ledger": ledger,
            "ledger_trusted": True,
            "bound_ledger_sha256": ledger.sha256,
            "settings": with_settings(provider_id=provider_id, max_refills_per_concept=1),
            "owner_run_id": outcome.bundle.job_id,
            "remaining_seconds": lambda: 60.0,
            "reserve": outcome.reserve,
            "allow_cloud": True,
            "role_approved": provider_id != "local",
            "media_authority": _proof(outcome),
        }
        return verify_generation_references(verifier, **(fields | changes))

    cloud = ScriptedVerifier(verdicts(R1="drop_conflict"))
    result = run("claude", cloud)
    assert len(cloud.calls) == 1
    record = result.bundle.reference_verification
    assert record is not None and record.calls == 1
    assert record.refills and record.refills[0].failure == CLOUD_MEDIA_NOT_AUTHORIZED
    assert "cat-reserve" not in {item.record_id for item in result.bundle.references}
    local = ScriptedVerifier(verdicts(R1="drop_conflict"))
    run("local", local, allow_cloud=False)
    assert len(local.calls) == 2
    denied = ScriptedVerifier()
    result = run("claude", denied, media_authority=None)
    assert result.failure == CLOUD_MEDIA_NOT_AUTHORIZED and denied.calls == []
    no_role = ScriptedVerifier()
    result = run("claude", no_role, role_approved=False)
    assert result.failure == CLOUD_MEDIA_NOT_AUTHORIZED and no_role.calls == []


def _cloud_ocr(data: bytes) -> OcrResponse:
    document = _ocr_response("claude", ()).model_dump(mode="json", by_alias=True)
    document["schema"] = "ocr-v2"
    document["results"][0]["observation"] = {
        "status": "matched",
        "model": "fixture-reader-model",
        "source_sha256": hashlib.sha256(data).hexdigest(),
    }
    return OcrResponse.model_validate_json(json.dumps(document))


class BoundCloudReaderDouble(OcrDouble):
    def read(self, image_bytes: bytes) -> OcrResponse:
        self.reads += 1
        return _cloud_ocr(image_bytes)


@pytest.mark.asyncio
async def test_cloud_ocr_checks_permission_before_cache_and_keeps_local_readers() -> None:
    image = attachment(1)
    cloud = BoundCloudReaderDouble("claude", WATERMARK)
    reader = ReferenceImageTextReader((cloud,), cloud_authorized=True)
    proof = fixture_media_authority("job", "d" * 64, (image.sha256,))
    cache = {image.sha256: ("fixture cached",)}
    with pytest.raises(ReferenceTextUnreadableError, match=CLOUD_MEDIA_NOT_AUTHORIZED):
        await reader.texts(image.sha256, image.data, cache, allow_cloud=True)
    denied = {
        "allow_cloud": False,
        "media_authority": proof,
        "job_id": "job",
        "prompt_sha256": "d" * 64,
    }
    with pytest.raises(ReferenceTextUnreadableError, match=CLOUD_MEDIA_NOT_AUTHORIZED):
        await reader.texts(image.sha256, image.data, cache, **denied)
    allowed = denied | {"allow_cloud": True}
    assert await reader.texts(image.sha256, image.data, {}, **allowed) == ("",)
    assert cloud.reads == 1
    local = OcrDouble("surya", WATERMARK)
    assert await ReferenceImageTextReader((local,)).texts(image.sha256, image.data, {}) == (
        WATERMARK,
    )
    assert local.reads == 1


@pytest.mark.asyncio
async def test_local_rewrite_cannot_leak_reference_to_cloud_ocr_when_job_denies() -> None:
    cloud = BoundCloudReaderDouble("claude", WATERMARK)
    run = harness(collar_script(bindings=COLLAR_BINDINGS))
    run.enhancer._reference_text_reader = ReferenceImageTextReader((cloud,), cloud_authorized=True)
    result = await run.run(CLEAN, references=(attachment(1),))
    assert result.enhanced_prompt is None and result.lineage["reason"] == CLOUD_MEDIA_NOT_AUTHORIZED
    assert cloud.reads == 0 and len(run.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "granted,candidate_protected", [(False, False), (True, False), (True, True)]
)
async def test_candidate_cloud_ocr_requires_actual_reference_grant_before_any_read(
    granted: bool,
    candidate_protected: bool,
) -> None:
    candidate = generation_candidate()
    reference = reference_item("fixture", "blue", ("fixture-req",))
    digest = reference.image.descriptor.sha256
    cloud = ScriptedOcrReader("claude", _cloud_ocr)
    denied = [] if granted else [digest]
    if candidate_protected:
        denied.append(candidate.expected_sha256)
    proof = fixture_media_authority(
        "job",
        LEDGER.original_prompt_sha256,
        (digest,) if granted else (),
        unavailable=denied,
    )
    result = await check_image_candidate_leak(
        candidate=candidate,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(reference,),
        settings=_leak_settings(),
        readers=(cloud,),
        allow_cloud=True,
        cloud_authorized=True,
        job_id="job",
        media_authority=proof,
    )
    if granted and not candidate_protected:
        assert result.status == "passed"
        assert cloud.calls == [candidate.expected_sha256, digest]
    else:
        assert (result.status, result.reason) == ("unavailable", CLOUD_MEDIA_NOT_AUTHORIZED)
        assert cloud.calls == []


@pytest.mark.asyncio
async def test_candidate_cloud_ocr_stops_before_the_next_reference_after_cancellation() -> None:
    cancelled = False
    candidate = generation_candidate()
    reference = reference_item("fixture", "blue", ("fixture-req",))
    digest = reference.image.descriptor.sha256

    def cancel_on_read(data: bytes) -> OcrResponse:
        nonlocal cancelled
        cancelled = True
        return _cloud_ocr(data)

    cloud = ScriptedOcrReader("claude", cancel_on_read)
    proof = replace(
        fixture_media_authority("job", LEDGER.original_prompt_sha256, (digest,)),
        cancelled=lambda: cancelled,
    )
    result = await check_image_candidate_leak(
        candidate=candidate,
        original_prompt=PROMPT,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        references=(reference,),
        settings=_leak_settings(),
        readers=(cloud,),
        allow_cloud=True,
        cloud_authorized=True,
        job_id="job",
        media_authority=proof,
    )
    assert (result.status, result.reason) == ("unavailable", CLOUD_MEDIA_NOT_AUTHORIZED)
    assert cloud.calls == [candidate.expected_sha256]


def test_identity_judge_refuses_the_actual_cloud_reference_without_a_grant() -> None:
    provider = Provider()
    route = route_for(provider)
    bound = route.bind(
        job_id=IDENTITY_JOB,
        allow_cloud=True,
        original_prompt_sha256="d" * 64,
        remaining_seconds=lambda: 60.0,
        media_authority=fixture_media_authority(IDENTITY_JOB, "d" * 64),
    )
    evidence = judge(bound)
    assert evidence.judge is not None and evidence.judge.calls == 0
    assert evidence.judge.failures == (CLOUD_MEDIA_NOT_AUTHORIZED,)
    assert all(item.verdict == "unknown" for item in evidence.items) and provider.calls == []


@pytest.mark.parametrize("provider_id", [None, "unregistered", "local", "claude", "gemini"])
@pytest.mark.parametrize("granted", [False, True])
def test_second_look_checks_its_own_provider_and_real_row_media(
    provider_id: str | None, granted: bool
) -> None:
    verifier = ScriptedLook()
    admission = (lambda **_: None) if provider_id in {"claude", "gemini"} else None
    stage = SecondLookStage(SECOND_SETTINGS, verifier, admission, provider_id=provider_id)
    row = _row()
    proof = fixture_media_authority(
        SECOND_JOB,
        "d" * 64,
        (reference.image.descriptor.sha256 for reference in row.references) if granted else (),
    )
    budget = stage.budget_for(SECOND_JOB)
    (reading,) = ask_rows(
        stage,
        budget,
        candidate=generation_candidate().image,
        rows=(row,),
        request_text=PAIR,
        job_id=SECOND_JOB,
        allow_cloud=True,
        original_prompt_sha256="d" * 64,
        remaining_seconds=lambda: 60.0,
        media_authority=proof,
    )
    allowed = provider_id == "local" or (provider_id in {"claude", "gemini"} and granted)
    assert len(verifier.calls) == budget.calls == int(allowed)
    if allowed:
        assert reading.outcome == "met"
    else:
        assert (reading.outcome, reading.failure) == ("unavailable", CLOUD_MEDIA_NOT_AUTHORIZED)


class VerifierSourceDouble:
    """Label the configured effective role independently of the CPU transport double."""

    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        self.transport = ScriptedTransport()
        self.opens = 0

    def new_record(self) -> VerifierJobRecord:
        route = "local" if self.provider_id == "local" else "primary_cloud"
        return VerifierJobRecord(self.provider_id, "fixture-model", route)

    @asynccontextmanager
    async def session(self, **_kwargs: Any):
        self.opens += 1
        yield real_verifier(self.transport)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "job_grant", "reference_granted", "candidate_protected", "expected_calls"),
    [
        ("local", False, False, False, 1),
        ("local", True, False, True, 1),
        ("claude", False, True, False, 0),
        ("claude", True, False, False, 0),
        ("claude", True, True, False, 1),
        ("claude", True, True, True, 0),
        ("unknown", True, True, False, 0),
    ],
)
async def test_candidate_visual_verifier_uses_its_selected_provider_before_opening_session(
    provider: str,
    job_grant: bool,
    reference_granted: bool,
    candidate_protected: bool,
    expected_calls: int,
) -> None:
    candidates, references, ledger = acceptance_inputs()
    source = VerifierSourceDouble(provider)
    built, _, _ = runtime_stages(
        verifier_source=source, judge=ScriptedJudge(), cloud_authorized=True
    )
    job_id = "gen-job-1"
    context = StageContext(
        job_id=job_id,
        submission=resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, job_grant),
        deadline_monotonic=time.monotonic() + 60.0,
        cancelled=lambda: False,
        media_authority=fixture_media_authority(
            job_id,
            ledger.original_prompt_sha256,
            (item.image.descriptor.sha256 for item in references) if reference_granted else (),
            unavailable=(candidates[0].expected_sha256,) if candidate_protected else (),
        ),
    )
    result = await built.accept(
        context,
        PlanOutcome(ledger, None, "local", "fixture-planner"),
        candidates=candidates,
        references=references,
        cap_reasons=(),
    )
    assert source.opens == expected_calls
    assert bool(source.transport.calls) == bool(expected_calls)
    if not expected_calls:
        assert result.best.status.value != "passed_automated_checks"
    await built.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("transformed", [False, True])
async def test_input_source_collision_is_refused_before_initial_cloud_reference_verification(
    tmp_path: Path, transformed: bool
) -> None:
    from image_correction.generation_request_images import prepare_edit_source
    from image_correction.image_headers import read_encoded_image_header
    from tests.unit.test_generation_batch_e1_pipeline import edit_settings, request_settings

    settings = edit_settings(
        deadlines=_short_deadlines(),
        request_images=request_settings(edit_source_long_side=24),
        retrieval=retrieval_settings(
            reference_verification={**REFERENCE_VERIFICATION, "provider_id": "claude"}
        ),
    )
    source = png_bytes("cyan", size=(64, 48))
    declared = RequestImage(hashlib.sha256(source).hexdigest(), "image/png")
    prepared = prepare_edit_source(
        source,
        declared,
        settings.request_images,
        max_decode_pixels=settings.reference_send.max_decode_pixels,
        max_pixels=ScriptedStages(settings).limits(GENERATOR).candidate_max_pixels,
    )
    assert prepared.sha256 != declared.sha256
    kb_bytes = prepared.data if transformed else source
    header = read_encoded_image_header(kb_bytes, max_image_pixels=4096)
    keywords = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keywords.keywords)
    retriever = Service(
        {
            cat: [_ref("cat", data=kb_bytes, width=header.width, height=header.height)],
            hat: [_ref("hat")],
        }
    )
    driver = ScriptedStages(settings, retrieval_client_factory=lambda: _client(retriever))
    driver.plan_text = PAIR
    runtime, _, _ = runtime_stages(settings=settings, cloud_authorized=True)
    cloud = ScriptedVerifier()
    runtime._reference_verifier = cloud
    runtime._reference_admission = lambda **_: None
    seen: list[bool] = []

    def verify(context: StageContext, plan: PlanOutcome, bundle: Any, images: Any, reserve: Any):
        assert context.media_authority is not None
        seen.append(_permits(context.media_authority, hashlib.sha256(kb_bytes).hexdigest()))
        return runtime.verify_references(context, plan, bundle, images, reserve)

    driver.verify_references = verify  # type: ignore[method-assign]
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=driver,
        config_sha256="c" * 64,
        corrector=StubCorrector(),
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
        cloud_authorized=True,
        **DATED,
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="source-collision-before-reference-verification",
        submission=GenerationSubmission(prompt=PAIR, n=1, input_image=declared, allow_cloud=True),
        images=(source,),
    )
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert seen == [False]
    assert cloud.calls == []
    assert ended.record["reference_verification"]["status"] == "unavailable"
    await service.aclose()
    await runtime.aclose()


@pytest.mark.asyncio
async def test_primary_leak_refusal_preserves_local_generator_and_user_reference_delivery(
    tmp_path: Path,
) -> None:
    user_bytes = png_bytes("cyan", size=(64, 48))
    user_sha = hashlib.sha256(user_bytes).hexdigest()
    cloud = ScriptedOcrReader("claude", _cloud_ocr)
    settings = pipeline_settings(
        acceptance=_acceptance_settings(
            mode="ocr",
            min_span_bytes=12,
            check_reference_image_text=True,
            timeout_seconds=10.0,
        )
    )
    stages = _ForwardingLeakStages(settings, leak_readers=(cloud,), cloud_authorized=True)
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="local-generation-with-blocked-cloud-ocr",
        submission=GenerationSubmission(
            prompt=PROMPT,
            n=1,
            seed=0,
            allow_cloud=True,
            user_references=(RequestImage(user_sha, "image/png"),),
        ),
        images=(user_bytes,),
    )
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert ended.state is not GenerationJobState.COMPLETED
    assert ended.record["reference_payload"]["user_sent"] == 1
    assert ended.record["deliverable"]["kind"] == "generation"
    assert ended.record["ranking"][0]["candidate_leak"]["reason"] == CLOUD_MEDIA_NOT_AUTHORIZED
    assert cloud.calls == []
    await service.aclose()


@pytest.mark.asyncio
async def test_corrected_leak_refuses_cloud_read_despite_cached_local_reference_text(
    tmp_path: Path,
) -> None:
    user_bytes = png_bytes("cyan", size=(64, 48))
    user_sha = hashlib.sha256(user_bytes).hexdigest()
    cloud = ScriptedOcrReader("claude", _cloud_ocr)
    local = ScriptedOcrReader("surya", {})
    settings = _after_gen_settings(correct_when="always")
    stages = _ForwardingLeakStages(settings, leak_readers=(local,), cloud_authorized=True)
    corrector = _ScriptedCorrector(
        corrected_bytes=png_bytes("magenta", size=(64, 48)),
        passed=True,
        delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
    )
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=corrector,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
        leak_readers=(cloud,),
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="corrected-cloud-ocr-reference-refusal",
        submission=GenerationSubmission(
            prompt=PROMPT,
            n=1,
            seed=0,
            allow_cloud=True,
            user_references=(RequestImage(user_sha, "image/png"),),
        ),
        images=(user_bytes,),
    )
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert user_sha in local.calls and cloud.calls == []
    assert ended.record["corrected_candidate_leak"]["reason"] == CLOUD_MEDIA_NOT_AUTHORIZED
    assert ended.state is not GenerationJobState.COMPLETED
    assert ended.record["deliverable"]["kind"] == "generation"
    await service.aclose()


@pytest.mark.asyncio
async def test_corrected_cloud_ocr_uses_frozen_reference_grant_for_the_delivered_candidate(
    tmp_path: Path,
) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    keywords = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keywords.keywords)
    initial, retrieved, _ = retrieval_setup(
        {cat: [_ref("cat", width=64, height=64)], hat: [_ref("hat", width=64, height=64)]},
        text=PAIR,
    )
    settings = _after_gen_settings(correct_when="always").model_copy(
        update={"deadlines": _short_deadlines(), "retrieval": initial.retrieval}
    )
    cloud = ScriptedOcrReader("claude", _cloud_ocr)
    stages = _ForwardingLeakStages(
        settings,
        leak_readers=(cloud,),
        cloud_authorized=True,
        retrieval_client_factory=retrieved.retrieval_client_factory,
        transport=ScriptedTransport({"r0": MISSING}),
    )
    stages.plan_text = PAIR
    corrected = png_bytes("magenta", size=(64, 48))
    corrected_sha = hashlib.sha256(corrected).hexdigest()

    class FrozenCorrectorDouble(_ScriptedCorrector):
        async def correct(self, handoff: Any) -> Any:
            result = await super().correct(handoff)
            bundle_id, bundle_sha256 = handoff.frozen_service_ids
            inputs = CorrectionMediaInputs(
                result.correction_job_id,
                handoff.candidate_sha256,
                frozenset({corrected_sha}),
                tuple(
                    (digest, digest)
                    for digest in (
                        hashlib.sha256(blob).hexdigest()
                        for blob in handoff.reference_blobs.values()
                    )
                ),
                ((handoff.candidate_sha256, handoff.candidate_sha256),),
            )
            return replace(
                result, bundle_id=bundle_id, bundle_sha256=bundle_sha256, media_inputs=inputs
            )

    corrector = FrozenCorrectorDouble(
        corrected_bytes=corrected,
        passed=True,
        delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
    )
    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=corrector,
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
        **DATED,
    )
    job, _ = await service.submit(
        actor_id=ACTOR,
        idempotency_key="corrected-cloud-ocr-with-frozen-grant",
        submission=GenerationSubmission(prompt=PAIR, n=1, seed=0, allow_cloud=True),
    )
    await service.wait_idle()
    ended = await service.get(ACTOR, job.job_id)
    assert "corrected_candidate_leak" in ended.record, (
        ended.state,
        ended.reason_code,
        ended.record.get("correction"),
    )
    assert ended.record["corrected_candidate_leak"]["status"] == "passed"
    assert cloud.calls[-1] == corrected_sha
    assert ended.record["deliverable"]["kind"] == "correction"
    await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("alias", "proof", "provider", "external_allowed"),
    [
        (True, "complete", "claude", False),
        (False, "complete", "claude", True),
        (False, "missing", "claude", False),
        (False, "wrong_job", "claude", False),
        (False, "wrong_result", "claude", False),
        (True, "missing", "surya", True),
    ],
)
async def test_correction_only_reference_derivative_at_cloud_ocr_sink(
    tmp_path: Path, alias: bool, proof: str, provider: str, external_allowed: bool
) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    keywords = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keywords.keywords)
    initial, retrieved, _ = retrieval_setup({cat: [_ref("cat")], hat: [_ref("hat")]}, text=PAIR)
    settings = _after_gen_settings(correct_when="always").model_copy(
        update={
            "deadlines": _short_deadlines(),
            "retrieval": initial.retrieval,
            "acceptance": _acceptance_settings(
                mode="ocr",
                min_span_bytes=12,
                check_reference_image_text=False,
                check_reference_descriptions=True,
                timeout_seconds=10.0,
            ),
        }
    )
    reader = ScriptedOcrReader(
        provider, _cloud_ocr if provider == "claude" else lambda _: _ocr_response(provider, ())
    )
    stages = _ForwardingLeakStages(
        settings,
        leak_readers=(reader,),
        cloud_authorized=True,
        retrieval_client_factory=retrieved.retrieval_client_factory,
        transport=ScriptedTransport({"r0": MISSING}),
    )
    stages.reference_family = "qwen_image"
    stages.plan_text = PAIR
    reference = png_bytes("cyan", size=(64, 48))
    original_sha = hashlib.sha256(reference).hexdigest()
    derivative = downscale_reference_png(reference, (32, 24), max_decode_pixels=4096)
    derivative_sha = hashlib.sha256(derivative).hexdigest()
    corrected = derivative if alias else png_bytes("magenta", size=(64, 48))
    corrected_sha = hashlib.sha256(corrected).hexdigest()

    class CorrectionOnlyDerivativeDouble(_ScriptedCorrector):
        async def correct(self, handoff: Any) -> Any:
            assert handoff.user_references[0].sha256 == original_sha
            assert handoff.edit_reference_plan is None
            result = await super().correct(handoff)
            bundle_id, bundle_sha256 = handoff.frozen_service_ids
            inputs = CorrectionMediaInputs(
                "wrong" if proof == "wrong_job" else result.correction_job_id,
                handoff.candidate_sha256,
                frozenset({"0" * 64 if proof == "wrong_result" else corrected_sha}),
                ((original_sha, derivative_sha),),
                ((handoff.candidate_sha256, handoff.candidate_sha256),),
                frozenset({original_sha}),
            )
            return replace(
                result,
                bundle_id=bundle_id,
                bundle_sha256=bundle_sha256,
                media_inputs=None if proof == "missing" else inputs,
            )

    service = GenerationPipelineService(
        settings=settings,
        store=build_store(tmp_path),
        stages=stages,
        config_sha256="c" * 64,
        corrector=CorrectionOnlyDerivativeDouble(
            corrected_bytes=corrected,
            passed=True,
            delivered_label={"label": "passed", "reason_codes": [], "unmet_requirement_ids": []},
        ),
        request_capabilities=frozenset(OPTIONAL_REQUEST_FIELDS),
        **DATED,
    )
    try:
        job, _ = await service.submit(
            actor_id=ACTOR,
            idempotency_key="correction-only-derivative",
            submission=GenerationSubmission(
                prompt=PAIR,
                n=1,
                seed=0,
                allow_cloud=True,
                user_references=(RequestImage(original_sha, "image/png"),),
            ),
            images=(reference,),
        )
        await service.wait_idle()
        ended = await service.get(ACTOR, job.job_id)
        leak = ended.record["corrected_candidate_leak"]
        if provider == "claude":
            assert original_sha not in reader.calls
        assert (corrected_sha in reader.calls) == external_allowed
        if external_allowed:
            assert leak["status"] == "passed"
            assert ended.record["deliverable"]["kind"] == "correction"
        else:
            assert leak["reason"] == CLOUD_MEDIA_NOT_AUTHORIZED
            assert ended.record["deliverable"]["kind"] == "generation"
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("tampered,granted", [(False, True), (False, False), (True, True)])
async def test_resume_rebinds_the_frozen_service_grant_without_losing_local_dispatch(
    tmp_path: Path, tampered: bool, granted: bool
) -> None:
    from tests.unit.test_generation_pipeline_failures import retrieval_setup

    keywords = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keywords.keywords)
    settings, first, _ = retrieval_setup(
        {cat: [_ref("cat", permitted=granted)], hat: [_ref("hat", permitted=granted)]}, text=PAIR
    )
    settings = settings.model_copy(update={"deadlines": _short_deadlines()})
    first.settings = settings
    crashed = await crash(
        tmp_path,
        at="prepare",
        stages=first,
        settings=settings,
        service_kwargs=DATED | {"cloud_authorized": True},
        submission=GenerationSubmission(prompt=PAIR, n=1, seed=0, allow_cloud=True),
    )
    if tampered:
        tamper(crashed.store, crashed.job_id, "service_bundle")
    second = ScriptedStages(settings, retrieval_client_factory=first.retrieval_client_factory)
    second.plan_text = PAIR
    allowed: list[bool] = []

    def capture(context: StageContext) -> None:
        authority = context.media_authority
        assert authority is not None
        allowed.append(bool(authority.reference_digests))

    second.on_prepare = capture
    service, _, recovered = await restart(
        crashed, tmp_path, stages=second, cloud_authorized=True, **DATED
    )
    ended = job_of(crashed)
    if tampered:
        assert recovered == (
            (crashed.job_id, GenerationJobState.FAILED, "resume_retrieval_unavailable"),
        )
        assert allowed == [] and not second.calls.get("generate_args")
    else:
        assert recovered == () and allowed == [granted]
        assert ended.record["reference_payload"]["sent"] > 0
        assert ended.record["deliverable"]["kind"] == "generation"
    await service.aclose()
