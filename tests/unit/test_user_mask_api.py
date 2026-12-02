"""User mask over the durable correction API: parts, refusals, digest, replay (decision 384)."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import io
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from test_correction_jobs_api import api_limits, authorize
from test_correction_runtime import (
    composed_runtime,
    gate_invocation,
    png_bytes,
    request,
)

from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    correction_request_digest,
)
from image_correction.correction_jobs_api import (
    CorrectionJobSubmissionEnvelope,
    CorrectionUserMaskPart,
    _mask_equals_reference,
    _validate_submission_parts,
    create_correction_jobs_app,
)
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.reference_pipeline import InputRefusalCode
from image_correction.user_mask import (
    MASK_EMPTY,
    MASK_GEOMETRY_MISMATCH,
    MASK_IN_REFERENCE_SLOT,
    MASK_MEDIA_TYPE_INVALID,
    MASK_METADATA_MISMATCH,
    MASK_MULTI_FRAME,
    MASK_NOT_AN_IMAGE,
    MASK_NOT_BINARY,
    REFERENCE_PART_NOT_ACCEPTED,
    REFERENCE_SENT_AS_MASK,
    USER_MASK_FORK_UNSUPPORTED,
    USER_MASK_INTEGRITY,
    UserMaskError,
)

SIZE = (8, 8)
OWNER = {"x-actor": "actor-1"}


def mask_png(
    pixels: list[int] | None = None, *, size: tuple[int, int] = SIZE, mode: str = "L"
) -> bytes:
    image = Image.new(mode, size)
    if mode == "L":
        values = (
            pixels
            if pixels is not None
            else [255 if i < 8 else 0 for i in range(size[0] * size[1])]
        )
        image.putdata(values)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def declaration(data: bytes, **overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "role": "mask",
        "media_type": "image/png",
        "byte_count": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    values.update(overrides)
    return values


def metadata_for(
    source: bytes, job_id: str, key: str | None, declared: dict[str, object] | None
) -> bytes:
    correction_request = request(source).model_copy(
        update={"request_id": job_id, "output_dir": f"runs/{job_id}"}
    )
    envelope = CorrectionJobSubmissionEnvelope(
        idempotency_key=key or f"submit-{job_id}",
        request=correction_request,
        source_media_type="image/png",
        source_byte_count=len(source),
    )
    document = json.loads(envelope.model_dump_json())
    document["user_mask"] = declared
    return json.dumps(document).encode()


def parts(
    source: bytes,
    job_id: str,
    mask: bytes | None = None,
    *,
    key: str | None = None,
    declared: dict[str, object] | str | None = "auto",
    mask_media: str = "image/png",
    mask_name: str = "mask",
) -> list[tuple[str, tuple[str, bytes, str]]]:
    if declared == "auto":
        declared = None if mask is None else declaration(mask)
    files = [
        (
            "metadata",
            ("metadata.json", metadata_for(source, job_id, key, declared), "application/json"),
        ),  # type: ignore[arg-type]
        ("source", ("source.png", source, "image/png")),
    ]
    if mask is not None:
        files.append((mask_name, ("mask.png", mask, mask_media)))
    return files


async def wait_for_state(client: httpx.AsyncClient, job_id: str, states: set[str]) -> None:
    """Poll until the job reaches a state; the window is wide enough for a loaded CI host."""

    last: object = None
    for _ in range(1000):
        response = await client.get(f"/v1/correction/jobs/{job_id}", headers=OWNER)
        last = response.json()
        if last.get("state") in states:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"correction job {job_id} did not reach {states}: {last}")


@pytest.fixture
def mask_app(project_tmp: Path):  # type: ignore[no-untyped-def]
    runtime = composed_runtime(project_tmp)
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )
    return runtime, app


def client_for(app):  # type: ignore[no-untyped-def]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def mask_artifacts(runtime, job_id: str):  # type: ignore[no-untyped-def]
    return [
        item
        for item in runtime.store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.USER_MASK
    ]


@pytest.mark.asyncio
async def test_masked_submission_stores_its_own_artifact_and_binds_the_digest(mask_app) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    async with app.router.lifespan_context(app), client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs", files=parts(source, "mask-ok", mask), headers=OWNER
        )
        assert response.status_code == 202, response.text
        await wait_for_state(client, "mask-ok", {"awaiting_plan_review"})
    stored = mask_artifacts(runtime, "mask-ok")
    assert len(stored) == 1 and stored[0].sha256 == hashlib.sha256(mask).hexdigest()
    assert runtime.store.read_artifact(stored[0].artifact_id) == mask
    job = runtime.store.get_job("mask-ok")
    request_bytes = next(
        runtime.store.read_artifact(item.artifact_id)
        for item in runtime.store.artifacts_for_job("mask-ok")
        if item.kind is CorrectionArtifactKind.REQUEST
    )
    assert job.request_sha256 == correction_request_digest(request_bytes, source, b"", mask)
    assert job.request_sha256 != correction_request_digest(request_bytes, source, b"")
    # The mask is never a reference: it is not one of the stored reference artifacts.
    assert not [
        item
        for item in runtime.store.artifacts_for_job("mask-ok")
        if item.kind is CorrectionArtifactKind.REFERENCE_BUNDLE
    ]


@pytest.mark.asyncio
async def test_unmasked_submission_keeps_the_pre_mask_digest_and_stores_no_mask(mask_app) -> None:
    runtime, app = mask_app
    source = png_bytes()
    async with app.router.lifespan_context(app), client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs", files=parts(source, "plain"), headers=OWNER
        )
        assert response.status_code == 202
        await wait_for_state(client, "plain", {"awaiting_plan_review"})
    assert mask_artifacts(runtime, "plain") == []
    request_bytes = next(
        runtime.store.read_artifact(item.artifact_id)
        for item in runtime.store.artifacts_for_job("plain")
        if item.kind is CorrectionArtifactKind.REQUEST
    )
    assert runtime.store.get_job("plain").request_sha256 == correction_request_digest(
        request_bytes, source, b""
    )


def png_of(mode: str, size: tuple[int, int] = SIZE, fmt: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new(mode, size, 255).save(output, format=fmt)
    return output.getvalue()


def apng() -> bytes:
    frames = [Image.new("L", SIZE, value) for value in (0, 255)]
    output = io.BytesIO()
    frames[0].save(output, format="PNG", save_all=True, append_images=frames[1:])
    return output.getvalue()


REFUSALS = {
    "off_by_one_width": (mask_png(size=(9, 8)), MASK_GEOMETRY_MISMATCH),
    "off_by_one_height": (mask_png(size=(8, 7)), MASK_GEOMETRY_MISMATCH),
    "non_square_neighbour": (
        mask_png(size=(7, 9)),
        MASK_GEOMETRY_MISMATCH,
    ),
    "one_by_one": (mask_png(size=(1, 1)), MASK_GEOMETRY_MISMATCH),
    "apng": (apng(), MASK_MULTI_FRAME),
    "rgb": (png_of("RGB"), MASK_NOT_BINARY),
    "rgba": (png_of("RGBA"), MASK_NOT_BINARY),
    "grey": (mask_png([128] * 64), MASK_NOT_BINARY),
    "empty": (mask_png([0] * 64), MASK_EMPTY),
    "jpeg": (png_of("L", fmt="JPEG"), MASK_MEDIA_TYPE_INVALID),
    "garbage": (b"definitely not an image", MASK_NOT_AN_IMAGE),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(REFUSALS))
async def test_invalid_masks_are_refused_by_name_before_any_store_write(
    mask_app, name: str
) -> None:
    runtime, app = mask_app
    mask, code = REFUSALS[name]
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs", files=parts(png_bytes(), f"bad-{name[:8]}", mask), headers=OWNER
        )
    assert (response.status_code, response.json()) == (422, {"error": code})
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_mask_in_a_reference_slot_is_refused_by_name(mask_app) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        valid = await client.post(
            "/v1/correction/jobs",
            files=parts(source, "slot-a", mask, declared=None, mask_name="reference-0"),
            headers=OWNER,
        )
        junk = await client.post(
            "/v1/correction/jobs",
            files=parts(source, "slot-b", b"junk", declared=None, mask_name="reference-0"),
            headers=OWNER,
        )
    assert (valid.status_code, valid.json()) == (422, {"error": MASK_IN_REFERENCE_SLOT})
    assert (junk.status_code, junk.json()) == (422, {"error": REFERENCE_PART_NOT_ACCEPTED})
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_declaration_and_part_must_agree_in_role_media_size_and_hash(mask_app) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    cases = {
        "role_reference": (
            parts(source, "d1", mask, declared=declaration(mask, role="reference")),
            REFERENCE_SENT_AS_MASK,
        ),
        "role_other": (
            parts(source, "d2", mask, declared=declaration(mask, role="guide")),
            MASK_METADATA_MISMATCH,
        ),
        "bad_sha": (
            parts(source, "d3", mask, declared=declaration(mask, sha256="0" * 64)),
            MASK_METADATA_MISMATCH,
        ),
        "bad_count": (
            parts(source, "d4", mask, declared=declaration(mask, byte_count=len(mask) + 1)),
            MASK_METADATA_MISMATCH,
        ),
        "declared_media": (
            parts(source, "d5", mask, declared=declaration(mask, media_type="image/jpeg")),
            MASK_MEDIA_TYPE_INVALID,
        ),
        "part_media": (parts(source, "d6", mask, mask_media="image/jpeg"), MASK_MEDIA_TYPE_INVALID),
        "part_without_declaration": (
            parts(source, "d7", mask, declared=None),
            MASK_METADATA_MISMATCH,
        ),
        "declaration_without_part": (
            parts(source, "d8", None, declared=declaration(mask)),
            MASK_METADATA_MISMATCH,
        ),
    }
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        for name, (files, code) in cases.items():
            response = await client.post("/v1/correction/jobs", files=files, headers=OWNER)
            assert (response.status_code, response.json()) == (422, {"error": code}), name
    assert runtime.store._max_seen_generation == before


FULLWIDTH_MASK = "".join(chr(code) for code in (0xFF4D, 0xFF41, 0xFF53, 0xFF4B))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name", ["Mask", "MASK", "masks", "mask-0", "mask ", FULLWIDTH_MASK, "guide"]
)
async def test_part_name_variants_are_refused_not_silently_dropped(mask_app, name: str) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs",
            files=parts(source, "name-x", mask, mask_name=name),
            headers=OWNER,
        )
    assert response.status_code == 422
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_duplicate_mask_parts_and_part_count_are_refused(mask_app) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    before = runtime.store._max_seen_generation
    files = [*parts(source, "dup-x", mask), ("mask", ("mask2.png", mask, "image/png"))]
    async with client_for(app) as client:
        response = await client.post("/v1/correction/jobs", files=files, headers=OWNER)
    assert response.status_code == 422
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_mask_over_the_image_byte_bound_is_refused_before_any_store_write(mask_app) -> None:
    runtime, app = mask_app
    source = png_bytes()
    big = mask_png() + b"\0" * 150_000
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs", files=parts(source, "big-x", big), headers=OWNER
        )
    assert response.status_code == 422
    assert runtime.store._max_seen_generation == before


@pytest.mark.asyncio
async def test_source_plus_mask_over_the_total_body_bound_is_refused(mask_app) -> None:
    runtime, app = mask_app
    source = png_bytes() + b"\0" * 99_000
    mask = mask_png() + b"\0" * 99_000
    metadata_padding = b" " * 99_000
    before = runtime.store._max_seen_generation
    files = parts(source, "body-x", mask)
    files[0] = (
        "metadata",
        ("metadata.json", files[0][1][1] + metadata_padding, "application/json"),
    )
    files.append(("mask-pad", ("pad.png", b"\0" * 10, "image/png")))
    async with client_for(app) as client:
        response = await client.post("/v1/correction/jobs", files=files, headers=OWNER)
    assert response.status_code == 422
    assert runtime.store._max_seen_generation == before


def test_a_mask_equal_to_a_frozen_reference_is_a_reference_sent_as_mask() -> None:
    mask = mask_png()
    digest = hashlib.sha256(mask).hexdigest()
    bundle = SimpleNamespace(selected_entries=(SimpleNamespace(reference_sha256=digest),))
    assert _mask_equals_reference(SimpleNamespace(reference_bundle=bundle), mask)
    assert not _mask_equals_reference(
        SimpleNamespace(reference_bundle=bundle), mask_png([255] * 64)
    )
    assert not _mask_equals_reference(SimpleNamespace(reference_bundle=None), mask)


def test_declaration_model_is_strict() -> None:
    mask = mask_png()
    CorrectionUserMaskPart(**declaration(mask))  # type: ignore[arg-type]
    for bad in ({"byte_count": True}, {"byte_count": 0}, {"sha256": "A" * 64}, {"extra": 1}):
        with pytest.raises(ValueError):
            CorrectionUserMaskPart(**declaration(mask, **bad))  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_same_key_with_another_mask_conflicts_and_the_same_mask_replays(mask_app) -> None:
    runtime, app = mask_app
    source, first, second = png_bytes(), mask_png(), mask_png([255] * 64)
    async with app.router.lifespan_context(app), client_for(app) as client:
        created = await client.post(
            "/v1/correction/jobs", files=parts(source, "idem-x", first, key="k1"), headers=OWNER
        )
        # Pre-existing dispatcher rule: a failed resubmission marks a job still planning as
        # ambiguous, so the conflicting posts wait until the job rests at plan review.
        await wait_for_state(client, "idem-x", {"awaiting_plan_review"})
        replay = await client.post(
            "/v1/correction/jobs", files=parts(source, "idem-x", first, key="k1"), headers=OWNER
        )
        other = await client.post(
            "/v1/correction/jobs", files=parts(source, "idem-x", second, key="k1"), headers=OWNER
        )
        dropped = await client.post(
            "/v1/correction/jobs", files=parts(source, "idem-x", None, key="k1"), headers=OWNER
        )
        await wait_for_state(client, "idem-x", {"awaiting_plan_review"})
    assert created.status_code == 202
    assert replay.status_code == 200
    assert other.status_code == 409 and other.json() == {"error": "correction_conflict"}
    assert dropped.status_code == 409
    assert [item.sha256 for item in mask_artifacts(runtime, "idem-x")] == [
        hashlib.sha256(first).hexdigest()
    ]


def submit_masked(  # type: ignore[no-untyped-def]
    runtime, mask: bytes | None, *, job_id: str, key: str, actor_id: str = "actor-1", **extra
):
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": job_id, "output_dir": f"runs/{job_id}"}
    )
    return runtime.submit(
        correction_request,
        actor_id=actor_id,
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=key,
        evaluated_at=datetime.now(UTC),
        user_mask=mask,
        **extra,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry", ["direct-before", "direct-after", "http", "in-process", "restart", "started"]
)
async def test_creator_returns_created_when_replay_or_recovery_queues_first(
    mask_app, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    from test_correction_in_process_submit import JOB_ID, prior

    runtime, app = mask_app
    job_id = JOB_ID if entry == "in-process" else "ordered-mask-race"
    key = "ordered-key"
    mask = None if entry == "in-process" else mask_png()
    source = png_bytes()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
        metadata_for(source, job_id, key, None if mask is None else declaration(mask))
    )
    stopped = threading.Event()
    resume = threading.Event()
    add_artifact = runtime.store.add_artifact
    last_kind = (
        CorrectionArtifactKind.SOURCE_IMAGE if mask is None else CorrectionArtifactKind.USER_MASK
    )

    def pause_creator(job_id, kind, media_type, data):
        if (
            entry == "direct-before"
            and kind is CorrectionArtifactKind.REQUEST
            and not stopped.is_set()
        ):
            stopped.set()
            assert resume.wait(15), "creator was not released"
        added = add_artifact(job_id, kind, media_type, data)
        if entry != "direct-before" and kind is last_kind and not stopped.is_set():
            stopped.set()
            assert resume.wait(15), "creator was not released"
        return added

    async def hold_planning(submission, _source):
        assert submission.created is False

    def submit_exact():
        return runtime.submit(
            envelope.request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type=envelope.source_media_type,
            reference_bundle=envelope.reference_bundle,
            idempotency_key=key,
            evaluated_at=datetime.now(UTC),
            user_mask=mask,
        )

    dispatcher = app.state.correction_dispatcher
    monkeypatch.setattr(runtime.store, "add_artifact", pause_creator)
    monkeypatch.setattr(dispatcher, "_start_planning_locked", hold_planning)
    async with app.router.lifespan_context(app), client_for(app) as client:
        creator = asyncio.create_task(asyncio.to_thread(submit_exact))
        try:
            assert await asyncio.to_thread(stopped.wait, 10)
            submitted = runtime.store.get_job(job_id)
            assert submitted is not None and submitted.state is CorrectionJobState.SUBMITTED
            if entry == "http":
                response = await client.post(
                    "/v1/correction/jobs", files=parts(source, job_id, mask, key=key), headers=OWNER
                )
                assert response.status_code == 200
            elif entry == "in-process":
                replay = await dispatcher.submit_in_process(
                    envelope, source, "actor-1", prior=prior()
                )
                assert replay.created is False
            elif entry == "restart":
                (recovered,) = runtime.store.recover_interrupted()
                assert recovered.reason_code == "submission_recovered"
            else:
                replay = await asyncio.to_thread(submit_exact)
                assert replay.created is False
            queued = runtime.store.get_job(job_id)
            assert queued is not None and queued.state is CorrectionJobState.QUEUED
            assert queued.version == submitted.version + 1
            current = queued
            if entry == "started":
                current = runtime.store.transition(
                    job_id, CorrectionJobState.PLANNING, expected_etag=queued.etag
                )
        finally:
            resume.set()
            await asyncio.gather(creator, return_exceptions=True)

        created = creator.result()
        assert created.created is True
        assert created.job == current
        assert runtime.store.runnable_jobs() == (() if entry == "started" else (queued,))
        assert [
            runtime.store.read_artifact(item.artifact_id)
            for item in mask_artifacts(runtime, job_id)
        ] == ([] if mask is None else [mask])
        with pytest.raises(CorrectionJobConflictError, match="ETag is stale"):
            runtime.store.transition(
                job_id, CorrectionJobState.PLANNING, expected_etag=submitted.etag
            )


def test_interrupted_mask_submission_can_retry_but_restart_cannot_queue_missing_mask(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = composed_runtime(project_tmp)
    mask = mask_png()
    add_artifact = runtime.store.add_artifact

    def interrupt(job_id, kind, media_type, data):
        if kind is CorrectionArtifactKind.USER_MASK:
            raise OSError("interrupted before mask was stored")
        return add_artifact(job_id, kind, media_type, data)

    with monkeypatch.context() as patch:
        patch.setattr(runtime.store, "add_artifact", interrupt)
        for job_id in ("retry-mask", "restart-mask"):
            with pytest.raises(OSError, match="interrupted"):
                submit_masked(runtime, mask, job_id=job_id, key=job_id)

    for replacement, actor in ((mask_png([255] * 64), "actor-1"), (mask, "actor-2")):
        with pytest.raises(CorrectionJobConflictError, match="idempotency key"):
            submit_masked(
                runtime, replacement, job_id="retry-mask", key="retry-mask", actor_id=actor
            )
    replay = submit_masked(runtime, mask, job_id="retry-mask", key="retry-mask")
    assert replay.created is False and replay.job.state is CorrectionJobState.QUEUED
    (recovered,) = runtime.store.recover_interrupted()
    assert recovered.job_id == "restart-mask"
    assert recovered.state is CorrectionJobState.FAILED
    assert recovered.reason_code == "incomplete_submission_recovered"
    assert runtime.store.runnable_jobs() == (replay.job,)


def test_parallel_submissions_with_one_key_create_exactly_one_masked_job(project_tmp) -> None:
    runtime = composed_runtime(project_tmp)
    masks = [mask_png([255 if (i + n) % 5 == 0 else 0 for i in range(64)]) for n in range(1, 7)]
    barrier = threading.Barrier(len(masks))
    outcomes: list[object] = []
    lock = threading.Lock()

    def worker(mask: bytes) -> None:
        barrier.wait(timeout=60)
        try:
            result = submit_masked(runtime, mask, job_id="race-x", key="race-key")
            outcome: object = (result.created, mask)
        except Exception as error:
            outcome = error
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker, args=(mask,)) for mask in masks]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    winners = [item for item in outcomes if isinstance(item, tuple) and item[0]]
    assert len(winners) == 1 and len(outcomes) == len(masks)
    assert all(
        isinstance(item, (CorrectionJobConflictError, CorrectionRuntimeError, tuple))
        for item in outcomes
    )
    stored = mask_artifacts(runtime, "race-x")
    assert len(stored) == 1
    assert runtime.store.read_artifact(stored[0].artifact_id) == winners[0][1]


def test_two_jobs_never_share_mask_bytes(project_tmp) -> None:
    runtime = composed_runtime(project_tmp)
    first, second = mask_png(), mask_png([255] * 64)
    submit_masked(runtime, first, job_id="iso-a", key="iso-a")
    submit_masked(runtime, second, job_id="iso-b", key="iso-b")
    for job_id, expected in (("iso-a", first), ("iso-b", second)):
        assets = runtime.load_request_assets(
            job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        assert assets.user_mask == expected
    plain = submit_masked(runtime, None, job_id="iso-c", key="iso-c")
    assert (
        runtime.load_request_assets(
            plain.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        ).user_mask
        is None
    )


def test_stored_mask_is_reverified_against_the_digest_at_every_load(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = composed_runtime(project_tmp)
    mask = mask_png()
    submit_masked(runtime, mask, job_id="verify-x", key="verify-x")
    now = datetime.now(UTC)
    assert (
        runtime.load_request_assets("verify-x", cloud_editor=False, evaluated_at=now).user_mask
        == mask
    )
    store = runtime.store
    original_read = store.read_artifact
    original_list = store.artifacts_for_job
    mask_ids = {item.artifact_id for item in mask_artifacts(runtime, "verify-x")}

    flipped = bytearray(mask)
    flipped[-20] ^= 0x01
    other = mask_png([255] * 64)
    for label, replacement in (("altered", other), ("bitflip", bytes(flipped))):
        monkeypatch.setattr(
            store,
            "read_artifact",
            lambda artifact_id, _r=replacement: (
                _r if artifact_id in mask_ids else original_read(artifact_id)
            ),
        )
        with pytest.raises(CorrectionRuntimeError) as caught:
            runtime.load_request_assets("verify-x", cloud_editor=False, evaluated_at=now)
        assert caught.value.reason_code == InputRefusalCode.RECOVERY_INVALID, label
        assert str(caught.value.__cause__) == USER_MASK_INTEGRITY, label
    monkeypatch.setattr(store, "read_artifact", original_read)

    # A dropped artifact leaves a digest that names a mask the record no longer has.
    monkeypatch.setattr(
        store,
        "artifacts_for_job",
        lambda job_id: tuple(
            item
            for item in original_list(job_id)
            if item.kind is not CorrectionArtifactKind.USER_MASK
        ),
    )
    with pytest.raises(CorrectionRuntimeError) as dropped:
        runtime.load_request_assets("verify-x", cloud_editor=False, evaluated_at=now)
    assert str(dropped.value.__cause__) == USER_MASK_INTEGRITY
    monkeypatch.setattr(store, "artifacts_for_job", original_list)
    assert (
        runtime.load_request_assets("verify-x", cloud_editor=False, evaluated_at=now).user_mask
        == mask
    )


def test_a_masked_job_is_never_forked_or_given_a_reviewed_parent(project_tmp) -> None:
    runtime = composed_runtime(project_tmp)
    with pytest.raises(CorrectionRuntimeError) as caught:
        submit_masked(
            runtime,
            mask_png(),
            job_id="fork-x",
            key="fork-x",
            reviewed_parent=("parent", "a" * 64, CorrectionArtifactKind.REQUEST, "b" * 64),
        )
    assert (
        USER_MASK_FORK_UNSUPPORTED in str(caught.value)
        or caught.value.reason_code == USER_MASK_FORK_UNSUPPORTED
    )
    assert runtime.store.get_job("fork-x") is None


def test_submitting_an_invalid_mask_through_the_runtime_is_refused_before_a_job_exists(
    project_tmp,
) -> None:
    runtime = composed_runtime(project_tmp)
    from image_correction.user_mask import UserMaskError

    with pytest.raises(UserMaskError) as caught:
        submit_masked(runtime, mask_png([0] * 64), job_id="rt-empty", key="rt-empty")
    assert caught.value.code == MASK_EMPTY
    assert runtime.store.get_job("rt-empty") is None


def test_mask_modules_hold_no_module_level_mutable_buffer() -> None:
    """A module-level buffer could leak one job's mask into another job's request."""

    root = Path(__file__).resolve().parents[2] / "src" / "image_correction"
    mutable = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
    for name in ("user_mask.py", "correction_jobs_api.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in tree.body:
            value = getattr(node, "value", None)
            exported = isinstance(node, ast.Assign) and any(
                getattr(target, "id", "") == "__all__" for target in node.targets
            )
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and value is not None and not exported:
                assert not isinstance(value, mutable), (name, node.lineno)
                assert not (
                    isinstance(value, ast.Call) and getattr(value.func, "id", "") == "bytearray"
                ), (name, node.lineno)


@pytest.mark.asyncio
async def test_a_mask_that_is_a_frozen_reference_is_refused_at_the_submit_call_site(
    mask_app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import correction_jobs_api as api_module

    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    monkeypatch.setattr(api_module, "_mask_equals_reference", lambda _envelope, _mask: True)
    before = runtime.store._max_seen_generation
    async with client_for(app) as client:
        response = await client.post(
            "/v1/correction/jobs", files=parts(source, "ref-as-mask", mask), headers=OWNER
        )
    assert (response.status_code, response.json()) == (422, {"error": REFERENCE_SENT_AS_MASK})
    assert runtime.store._max_seen_generation == before


def test_a_masked_parent_is_never_forked_by_the_reviewed_fork_path(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Labelled doubles stand in for the lineage and bundle; only the parent record is real."""

    from unittest.mock import MagicMock

    from image_correction.correction_gate import CorrectionReviewBundle

    runtime = composed_runtime(project_tmp)
    submit_masked(runtime, mask_png(), job_id="parent-masked", key="parent-masked")
    monkeypatch.setattr(runtime, "_require_persistable_json", lambda *_args: None)
    monkeypatch.setattr(
        runtime,
        "_decode_fork_lineage",
        lambda _payload: SimpleNamespace(
            child=SimpleNamespace(), parent=SimpleNamespace(job_id="parent-masked")
        ),
    )
    source = png_bytes()
    child_request = request(source).model_copy(
        update={"request_id": "child-x", "output_dir": "runs/child-x"}
    )
    with pytest.raises(CorrectionRuntimeError) as caught:
        runtime.submit_reviewed_fork(
            child_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="child-x",
            evaluated_at=datetime.now(UTC),
            lineage_payload=b"{}",
            review_bundle=MagicMock(spec=CorrectionReviewBundle),
        )
    assert USER_MASK_FORK_UNSUPPORTED in str(caught.value)
    assert runtime.store.get_job("child-x") is None


@pytest.mark.parametrize(
    ("slots", "expected"),
    [
        ((("reference-0", b"junk"), ("reference-1", "mask")), MASK_IN_REFERENCE_SLOT),
        ((("reference-0", "mask"), ("reference-1", b"junk")), MASK_IN_REFERENCE_SLOT),
        ((("reference-0", b"junk"), ("reference-1", b"more")), REFERENCE_PART_NOT_ACCEPTED),
        ((("reference-1", b"junk"), ("guide", "mask")), REFERENCE_PART_NOT_ACCEPTED),
    ],
)
def test_every_reference_slot_part_is_classified_before_a_refusal_is_chosen(
    slots: tuple[tuple[str, bytes | str], ...], expected: str
) -> None:
    """Precedence: a valid mask in any reference slot wins, wherever it sits (decision 384).

    Called directly: the part-count bound of a deployment would hide the order otherwise.
    """

    source, mask = png_bytes(), mask_png()
    binary = {"source": source}
    media = {"metadata": "application/json", "source": "image/png"}
    for name, body in slots:
        binary[name] = mask if body == "mask" else body  # type: ignore[assignment]
        media[name] = "image/png"
    metadata = metadata_for(source, "slot-order", None, None)
    with pytest.raises(UserMaskError) as caught:
        _validate_submission_parts(metadata, binary, media, 1_000)
    assert caught.value.code == expected


@pytest.mark.parametrize("name", ["reference-100", "reference-250", "reference-" + "9" * 40])
@pytest.mark.parametrize("body", ["mask", b"junk"])
def test_a_slot_name_of_three_or_more_digits_stays_an_invalid_part_on_the_jobs_routes(
    name: str, body: bytes | str
) -> None:
    """The jobs routes keep the base slot grammar (revision 0193afe4, R3-T93 4E fix round 1).

    ``reference-100`` was never a slot name there: it is an unknown part, not a role mix-up.
    ``test_reference_slot_refusal_codes`` pins the same answers over HTTP.
    """

    source, mask = png_bytes(), mask_png()
    binary = {"source": source, name: mask if body == "mask" else body}
    media = {"metadata": "application/json", "source": "image/png", name: "image/png"}
    metadata = metadata_for(source, "slot-wide", None, None)
    with pytest.raises(ValueError, match="submission parts are invalid") as caught:
        _validate_submission_parts(metadata, binary, media, 1_000)  # type: ignore[arg-type]
    assert not isinstance(caught.value, UserMaskError)


@pytest.mark.asyncio
async def test_an_unknown_part_alone_is_a_generic_invalid_submission(mask_app) -> None:
    _, app = mask_app
    files = [
        *parts(png_bytes(), "unknown-part", None),
        ("guide", ("g.png", mask_png(), "image/png")),
    ]
    async with client_for(app) as client:
        response = await client.post("/v1/correction/jobs", files=files, headers=OWNER)
    assert (response.status_code, response.json()) == (
        422,
        {"error": "correction_submission_invalid"},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("declared_without_bytes", [True, False])
async def test_the_dispatcher_refuses_a_mask_declaration_that_disagrees_with_the_bytes(
    mask_app, declared_without_bytes: bool
) -> None:
    runtime, app = mask_app
    source, mask = png_bytes(), mask_png()
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(
        metadata_for(
            source, "dispatch-x", None, declaration(mask) if declared_without_bytes else None
        )
    )
    before = runtime.store._max_seen_generation
    with pytest.raises(UserMaskError) as caught:
        await app.state.correction_dispatcher.submit(
            envelope, source, "actor-1", None if declared_without_bytes else mask
        )
    assert caught.value.code == MASK_METADATA_MISMATCH
    assert runtime.store._max_seen_generation == before
    assert runtime.store.get_job("dispatch-x") is None


def test_every_bundle_projection_is_contained_in_the_entries_the_mask_check_reads() -> None:
    """``_mask_equals_reference`` reads ``selected_entries`` only; that is the full set."""

    from test_reference_bundles import NOW, bundle_settings, ledger, result, retrieved

    from image_correction.reference_bundles import build_frozen_reference_bundle

    requirement_ledger = ledger("identity:blue insignia")
    first = requirement_ledger.requirements[0]
    bundle = build_frozen_reference_bundle(
        bundle_settings(max_entries_per_requirement=3),
        requirement_ledger,
        (result(first.id, retrieved(first.id, "one"), retrieved(first.id, "two")),),
        evaluated_at=NOW,
        rights_class_uses={},
    )
    selected = {item.reference_sha256 for item in bundle.selected_entries}
    assert selected
    for projection in (
        bundle.editor_projection,
        bundle.cloud_editor_projection,
        bundle.verifier_projection,
        bundle.cloud_verifier_projection,
    ):
        assert {item.reference_sha256 for item in projection} <= selected
