"""Offline G11 contracts with a labelled HTTP transport, planner and store doubles."""

from __future__ import annotations

import asyncio
import base64
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    RequestImage,
)
from image_correction.openai_image_backend import ImageCode, ImageRequest, OpenAIImageError
from image_correction.openai_image_generator import (
    OpenAIImageGenerator,
    OpenAIImageProgress,
    ReferenceGenerationRequest,
)
from image_correction.openai_image_settings import (
    REFERENCE_GENERATION,
    ImageGrant,
    OpenAIImageSettings,
    ReferenceGrantRight,
)
from image_correction.paths import ProjectPaths
from image_correction.references import RightsDecision
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_pipeline_failures import ACTOR, dated
from tests.unit.test_openai_image_backend import (  # noqa: F401
    ASK_EDIT,
    EDIT,
    Provider,
    key_double,
    make,
    picture,
    reply,
    spent,
)
from tests.unit.test_openai_image_correction_route import record
from tests.unit.test_openai_image_generator import OPENAI, PAIR, OpenAIHarness, _context
from tests.unit.test_openai_image_settings import EXAMPLE, block, sha

pytestmark = pytest.mark.usefixtures("no_network")


def reviewed(
    originals: tuple[bytes, ...], rights: tuple[ReferenceGrantRight, ...]
) -> dict[str, Any]:
    return {
        "mode": "generate",
        "operation": REFERENCE_GENERATION,
        "job_id": "reference-job",
        "parent_id": "reference-job",
        "original_sha256": sha(PAIR),
        "assets": [
            {"role": "reference", "sha256": sha(data), "rights": right}
            for data, right in zip(originals, rights, strict=True)
        ],
    }


def profile(enabled: bool = True, **changes: Any) -> dict[str, Any]:
    return {
        "reference_generation__enabled": enabled,
        "admitted_models__0__operations": [
            *EXAMPLE["admitted_models"][0]["operations"],
            REFERENCE_GENERATION,
        ],
        "max_reference_images": 2,
        "reference_transfer__max_edge_px": 48,
    } | changes


@pytest.mark.parametrize("operation", ["generation", "reference_generation"])
def test_only_the_pinned_operation_can_qualify_reference_generation(
    tmp_path: Path, operation: str
) -> None:
    pin = record(tmp_path, operations=[operation])
    configured = OpenAIImageSettings.model_validate(
        block(**profile(mode="qualified", qualification_evidence=pin))
    )
    paths = ProjectPaths(tmp_path)
    qualified = configured.reference_generation_qualified(paths)
    assert qualified is (operation == REFERENCE_GENERATION)
    assert configured.reference_generation_limit(qualified=qualified) == (2 if qualified else 0)
    (tmp_path / pin["path"]).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="differs from its pin"):
        configured.reference_generation_qualified(paths)


@pytest.mark.parametrize("invalid", ["edit", "source", "empty", "duplicate", "synthetic"])
def test_reference_generation_grant_scopes_only_distinct_references(invalid: str) -> None:
    raw = reviewed((picture(24, 24),), ("user_approved",))
    if invalid == "edit":
        raw["mode"] = "edit"
    elif invalid == "source":
        raw["assets"][0]["role"] = "source"
    elif invalid == "empty":
        raw["assets"].clear()
    elif invalid == "duplicate":
        raw["assets"] *= 2
    else:
        raw["assets"][0]["rights"] = "synthetic"
    with pytest.raises(ValidationError):
        ImageGrant.model_validate(raw)


@pytest.mark.asyncio
async def test_source_required_capability_refuses_an_upload_at_admission(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = picture(24, 24)
    provider = Provider(monkeypatch)
    options = profile(admitted_models__0__operations=EXAMPLE["admitted_models"][0]["operations"])
    harness = OpenAIHarness(
        project_tmp, grants=[reviewed((original,), ("user_approved",))], **options
    )
    with pytest.raises(GenerationPipelineError) as error:
        await submit(harness, tmp_path, (original,), allow_cloud=True)
    assert error.value.code == "openai_image_reference_source_required"
    assert (provider.requests, spent(harness.backend)) == ([], 0)


@pytest.mark.asyncio
async def test_profile_cloud_default_does_not_consent_to_send_an_upload(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = picture(24, 24)
    provider = Provider(monkeypatch)
    harness = OpenAIHarness(
        project_tmp, grants=[reviewed((original,), ("user_approved",))], **profile()
    )
    harness.settings = harness.settings.model_copy(
        update={
            "admission": harness.settings.admission.model_copy(update={"default_allow_cloud": True})
        }
    )
    with pytest.raises(GenerationPipelineError) as error:
        await submit(harness, tmp_path, (original,))
    assert (error.value.code, error.value.status) == ("cloud_not_allowed", 403)
    assert (provider.requests, spent(harness.backend)) == ([], 0)


def upload(data: bytes) -> RequestImage:
    return RequestImage(sha(data), "image/png")


def sent_bytes(provider: Provider) -> tuple[bytes, ...]:
    (body,) = provider.bodies
    return tuple(base64.b64decode(row["image_url"].split(",", 1)[1]) for row in body["images"])


async def submit(
    harness: OpenAIHarness, root: Path, inputs: tuple[bytes, ...], **fields: Any
) -> Any:
    service, _, _ = dated(root, harness.settings, harness.stages)
    try:
        job, created = await service.submit(
            actor_id=ACTOR,
            idempotency_key="references",
            submission=GenerationSubmission(
                PAIR,
                generator_id=OPENAI,
                n=1,
                user_references=tuple(map(upload, inputs)),
                **fields,
            ),
            images=inputs,
        )
        assert created
        await service.wait_idle()
        return await service.get(ACTOR, job.job_id)
    finally:
        await service.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [True, False])
async def test_opt_in_sends_ordered_originals_at_job_size(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    originals = (picture(120, 80), picture(36, 36, colour=30))
    rights: tuple[ReferenceGrantRight, ...] = ("user_approved", "user_approved")
    provider = Provider(monkeypatch, reply(picture(1536, 1024)))
    harness = OpenAIHarness(project_tmp, grants=[reviewed(originals, rights)], **profile(enabled))
    if not enabled:
        with pytest.raises(GenerationPipelineError) as error:
            await submit(harness, tmp_path, originals, allow_cloud=True, size="1536x1024")
        assert error.value.code == "user_references_unsupported_by_generator"
        assert (provider.requests, spent(harness.backend)) == ([], 0)
        return
    job = await submit(harness, tmp_path, originals, allow_cloud=True, size="1536x1024")
    assert len(provider.requests) == spent(harness.backend) == 1, job.record
    (request,) = provider.requests
    assert (request.method, request.url.path) == ("POST", "/v1/images/edits")
    (body,) = provider.bodies
    assert body["size"] == "1536x1024" and body["n"] == 1 and body["store"] is False
    assert "mask" not in body and len(body["images"]) == 2
    (entry,) = job.record["cloud_generation"]
    (candidate,) = entry["candidates"]
    assert candidate["endpoint"] == str(request.url) == "https://api.openai.com/v1/images/edits"
    assert candidate["operation"] == REFERENCE_GENERATION
    assert "source_orientation" not in candidate
    assert entry["cloud_references"] == candidate["reference_transfers"]
    first, second = candidate["reference_transfers"]
    assert [(row["role"], row["sha256"]) for row in candidate["sent_images"]] == [
        ("reference", sha(data)) for data in sent_bytes(provider)
    ]
    assert (first["original_sha256"], second["original_sha256"]) == tuple(map(sha, originals))
    assert [row["transfer_sha256"] for row in (first, second)] == list(
        map(sha, sent_bytes(provider))
    )
    assert (first["transfer_width"], first["transfer_height"]) == (48, 32)
    assert sent_bytes(provider)[1] == originals[1]


@pytest.mark.asyncio
async def test_plain_generation_candidate_endpoint_matches_the_sent_url(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    harness = OpenAIHarness(project_tmp, **profile())
    job = await harness.run(tmp_path)
    (request,) = provider.requests
    (entry,) = job.record["cloud_generation"]
    (candidate,) = entry["candidates"]
    assert (
        candidate["endpoint"] == str(request.url) == "https://api.openai.com/v1/images/generations"
    )


@pytest.mark.asyncio
async def test_edit_candidate_endpoint_matches_the_sent_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = make(tmp_path, [EDIT])
    candidate = await backend.run(ASK_EDIT)
    (request,) = provider.requests
    assert (
        candidate.evidence.endpoint == str(request.url) == "https://api.openai.com/v1/images/edits"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("granted", [True, False])
async def test_store_record_grant_is_required_for_mixed_roster(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, granted: bool
) -> None:
    own, store = picture(24, 24), picture(30, 20)
    rights: tuple[ReferenceGrantRight, ...] = ("user_approved", "store_approved")
    provider = Provider(monkeypatch, reply())

    def refs(keywords: Any) -> dict[str, list[Ref]]:
        return {
            keywords.keywords[0].requirement_id: [
                Ref(
                    "store-a",
                    cloud=RightsDecision.GRANTED if granted else RightsDecision.DENIED,
                    cloud_retention=True,
                    width=30,
                    height=20,
                    data=store,
                )
            ]
        }

    harness = OpenAIHarness(
        project_tmp, refs=refs, grants=[reviewed((own, store), rights)], **profile()
    )
    job = await submit(harness, tmp_path, (own,), allow_cloud=True)
    if granted:
        assert len(provider.requests) == spent(harness.backend) == 1, job.record
        assert sent_bytes(provider) == (own, store)
    else:
        assert (provider.requests, spent(harness.backend)) == ([], 0)
        assert "openai_image_store_reference_not_granted" in str(job.record)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("revoked", ImageCode.USER_REFERENCE_CONSENT_REQUIRED),
        ("after-debit", ImageCode.USER_REFERENCE_CONSENT_REQUIRED),
        ("missing-consent", ImageCode.USER_REFERENCE_CONSENT_REQUIRED),
        ("forged", ImageCode.REFERENCE_ORIGINAL_MISMATCH),
        ("unfit", ImageCode.REFERENCE_UNFIT),
        ("geometry", ImageCode.SIZE_UNSUPPORTED),
        ("source-required", ImageCode.REFERENCE_SOURCE_REQUIRED),
        ("deadline", ImageCode.TIMED_OUT),
        ("unregistered", ImageCode.REFERENCE_JOB_UNBOUND),
    ],
)
async def test_batch_refusals_precede_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, code: ImageCode
) -> None:
    original = picture(96, 64)
    rights: tuple[ReferenceGrantRight, ...] = ("user_approved",)
    options = profile()
    if case == "source-required":
        del options["admitted_models__0__operations"]
    if case == "unfit":
        options["reference_transfer__max_transfer_bytes"] = 1
    backend = make(tmp_path, [reviewed((original,), rights)], **options)
    provider = Provider(monkeypatch)
    allowed = case != "missing-consent"
    progress = OpenAIImageProgress()

    def authorize() -> ImageCode | None:
        return None if allowed else ImageCode.USER_REFERENCE_CONSENT_REQUIRED

    if case == "revoked":
        original_key = backend._key

        async def revoke_after_planning(prompt: str) -> str:
            nonlocal allowed
            allowed = False
            return await original_key(prompt)

        monkeypatch.setattr(backend, "_key", revoke_after_planning)
    if case == "after-debit":
        debit = backend.ledger.debit

        def revoke_after_debit(*args: Any, **kwargs: Any) -> None:
            nonlocal allowed
            debit(*args, **kwargs)
            allowed = False

        monkeypatch.setattr(backend.ledger, "debit", revoke_after_debit)
    supplied = picture(48, 32) if case == "forged" else original
    with pytest.raises(OpenAIImageError) as error:
        await OpenAIImageGenerator(backend).generate(
            PAIR,
            original_prompt=PAIR + " " if case == "unregistered" else PAIR,
            n=1,
            size="1000x1000" if case == "geometry" else "1024x1024",
            progress=progress,
            reference_request=ReferenceGenerationRequest((supplied,), rights, authorize),
            deadline=time.monotonic() - 1 if case == "deadline" else None,
        )
    assert error.value.code == code
    assert provider.requests == [] and progress.dispatches == 0
    assert progress.debits == spent(backend) == int(case == "after-debit")


@pytest.mark.asyncio
async def test_other_jobs_roster_cannot_be_used(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = picture(48, 32)
    provider = Provider(monkeypatch)
    harness = OpenAIHarness(
        project_tmp,
        grants=[reviewed((original,), ("user_approved",))],
        **profile(),
    )
    context = replace(_context(), job_id="other-job")
    from image_correction.generation_pipeline import GeneratorCallError
    from image_correction.generation_registry import GenerationCall

    with pytest.raises(GeneratorCallError) as error:
        await harness.production.generate_call(context, GenerationCall(0, 1), PAIR, (original,))
    assert error.value.code == "openai_image_reference_job_unbound"
    assert (provider.requests, spent(harness.backend)) == ([], 0)


@pytest.mark.asyncio
async def test_direct_reference_generation_requires_a_batch_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = picture(48, 32)
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [reviewed((original,), ("user_approved",))], **profile())
    with pytest.raises(OpenAIImageError) as error:
        await backend.run(
            ImageRequest(
                "reference-job",
                REFERENCE_GENERATION,
                PAIR,
                references=(original,),
                reference_rights=("user_approved",),
                reference_authorization=lambda: None,
                size=(1024, 1024),
            )
        )
    assert error.value.code is ImageCode.LEDGER_REFUSED
    assert (provider.requests, spent(backend)) == ([], 0)


@settings(max_examples=24, deadline=None)
@given(
    order=st.lists(st.integers(0, 2), min_size=1, max_size=2).map(tuple),
    consent=st.tuples(st.booleans(), st.booleans()),
    fits=st.booleans(),
)
@example(order=(0, 1), consent=(True, True), fits=True)
@example(order=(0, 1), consent=(False, True), fits=True)
@example(order=(0, 1), consent=(True, False), fits=True)
def test_only_a_consented_ordered_fitted_roster_reaches_the_wire(
    tmp_path_factory: pytest.TempPathFactory,
    order: tuple[int, ...],
    consent: tuple[bool, bool],
    fits: bool,
) -> None:
    picts = (picture(72, 48), picture(36, 36), picture(48, 48))
    originals = picts[:2]
    rights: tuple[ReferenceGrantRight, ...] = ("user_approved", "store_approved")
    root = tmp_path_factory.mktemp("ordered")
    options = profile()
    if not fits:
        options["reference_transfer__max_original_bytes"] = 1
    backend = make(root, [reviewed(originals, rights)], **options)
    progress = OpenAIImageProgress()

    def authorize() -> ImageCode | None:
        if not consent[0]:
            return ImageCode.USER_REFERENCE_CONSENT_REQUIRED
        if not consent[1]:
            return ImageCode.STORE_REFERENCE_NOT_GRANTED
        return None

    with pytest.MonkeyPatch.context() as patch:
        provider = Provider(patch, reply())
        call = OpenAIImageGenerator(backend).generate(
            PAIR,
            original_prompt=PAIR,
            n=1,
            size="1024x1024",
            progress=progress,
            reference_request=ReferenceGenerationRequest(
                tuple(picts[index] for index in order),
                rights,
                authorize,
            ),
        )
        if all(consent) and fits and order == (0, 1):
            asyncio.run(call)
            assert len(provider.requests) == spent(backend) == 1
            assert tuple(
                record.original_sha256 for record in progress.reference_transfers
            ) == tuple(map(sha, originals))
        else:
            with pytest.raises(OpenAIImageError):
                asyncio.run(call)
            assert (provider.requests, spent(backend)) == ([], 0)
