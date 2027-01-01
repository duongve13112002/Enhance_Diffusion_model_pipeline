"""The jobs routes answer every reference-slot input exactly as revision 0193afe4 did.

R3-T93 4E E1-E4 fix round 1, finding F1: the E3 grammar change (no width, no leading zero)
and the ``max_parts`` index check moved into the multipart reader shared by the jobs routes,
so a valid mask posted as ``reference-68`` or ``reference-00`` changed from
``422 mask_in_reference_slot`` to ``422 correction_submission_invalid``. The jobs routes keep
the base slot grammar (protocol-bound: it only classifies the refusal code, since a job
accepts no reference part; no count is capped by it) and the reviewed execution route keeps the
canonical names and the index bound.

``BASE_CODES`` was recorded from the base source tree (``git show 0193afe4``: 36 requests,
both routes) and the table test passes unchanged against that tree.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from starlette.requests import Request
from test_correction_jobs_api import authorize
from test_correction_runtime import (
    composed_runtime,
    gate_invocation,
    png_bytes,
)
from test_user_mask_api import OWNER, mask_png, parts

from image_correction.correction_api import _read_multipart
from image_correction.correction_jobs_api import (
    CorrectionJobsApiLimits,
    create_correction_jobs_app,
)
from tests.config_factories import make_correction_api_limits, queue_settings

MAX_PARTS = 68
ROUTES = ("/v1/correction/jobs", "/v1/correction/edit-jobs")

MASK_IN_SLOT = "mask_in_reference_slot"
NOT_ACCEPTED = "reference_part_not_accepted"
INVALID = "correction_submission_invalid"
# Slot name -> 422 error code for (a valid mask, other bytes) at base 0193afe4, max_parts=68
# (36 observed rows; both routes answer alike). Names of three or more digits, and any name
# with 40 digits, were never slot names: the strict reader refused them as an invalid part.
BASE_CODES = {
    "reference-0": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-00": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-07": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-67": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-68": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-99": (MASK_IN_SLOT, NOT_ACCEPTED),
    "reference-100": (INVALID, INVALID),
    "reference-101": (INVALID, INVALID),
    "reference-" + "9" * 40: (INVALID, INVALID),
}


def _limits(max_parts: int) -> CorrectionJobsApiLimits:
    return CorrectionJobsApiLimits(
        multipart=make_correction_api_limits(
            max_metadata_bytes=100_000,
            max_image_bytes=100_000,
            max_total_body_bytes=300_000,
            max_image_pixels=1_000,
            max_parts=max_parts,
            max_deadline_seconds=10.0,
            cleanup_timeout_seconds=0.5,
        ),
        max_response_bytes=10_000,
        max_concurrent_jobs=2,
        queue=queue_settings(),
        request_timeout_seconds=2.0,
        shutdown_timeout_seconds=1.0,
        allowed_origins=("http://127.0.0.1:5173",),
        trusted_gateway_required=False,
        development_actor_id="actor-1",
    )


def _app(project_tmp: Path, max_parts: int):  # type: ignore[no-untyped-def]
    runtime = composed_runtime(project_tmp)
    return create_correction_jobs_app(
        runtime=runtime,
        limits=_limits(max_parts),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("unused", False),
        authorize_request=authorize,
    )


def _client(app):  # type: ignore[no-untyped-def]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _observe(project_tmp: Path) -> dict[str, list[object]]:
    app = _app(project_tmp, MAX_PARTS)
    source, mask = png_bytes(), mask_png()
    observed: dict[str, list[object]] = {}
    async with _client(app) as client:
        for route in ROUTES:
            for name in BASE_CODES:
                for kind, payload in (("mask", mask), ("junk", b"junk")):
                    files = parts(source, f"slot-{len(observed)}", payload, declared=None)
                    files[-1] = (name, files[-1][1])
                    response = await client.post(route, files=files, headers=OWNER)
                    observed[f"{route} {name} {kind}"] = [response.status_code, response.json()]
    return observed


@pytest.mark.asyncio
async def test_jobs_routes_answer_every_reference_slot_input_as_the_base_revision(
    project_tmp: Path,
) -> None:
    observed = await _observe(project_tmp)

    expected = {
        f"{route} {name} {kind}": [422, {"error": codes[index]}]
        for route in ROUTES
        for name, codes in BASE_CODES.items()
        for index, kind in enumerate(("mask", "junk"))
    }
    assert observed == expected
    # The Codex F1 reproduction: max_parts 68, a valid mask as reference-68 / reference-00.
    for route in ROUTES:
        for name in ("reference-68", "reference-00"):
            assert observed[f"{route} {name} mask"] == [422, {"error": MASK_IN_SLOT}]


async def _read(names: list[str], max_parts: int) -> object:
    boundary = "x-boundary"
    body = bytearray()
    for name in names:
        content_type = "application/json" if name == "metadata" else "image/png"
        body += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="f.png"\r\nContent-Type: {content_type}\r\n\r\n'
        ).encode()
        body += b"{}" if name == "metadata" else b"png"
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    scope = {
        "type": "http",
        "method": "POST",
        "headers": [(b"content-type", f"multipart/form-data; boundary={boundary}".encode())],
    }
    sent = False

    async def receive() -> dict[str, object]:
        nonlocal sent
        sent = True
        return {"type": "http.request", "body": bytes(body), "more_body": False}

    return await _read_multipart(
        Request(scope, receive), make_correction_api_limits(max_parts=max_parts)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["reference-00", "reference-07", "reference-68", "reference-100"])
async def test_reviewed_reader_keeps_canonical_names_and_the_index_bound(name: str) -> None:
    # Default policy (reviewed execution): not canonical or not below max_parts -> refused.
    with pytest.raises(ValueError, match="part is invalid"):
        await _read(["metadata", "source", name], MAX_PARTS)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["reference-0", "reference-1", "reference-67"])
async def test_reviewed_reader_admits_a_canonical_index_below_max_parts(name: str) -> None:
    await _read(["metadata", "source", name], MAX_PARTS)
