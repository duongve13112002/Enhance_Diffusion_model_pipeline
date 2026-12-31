"""Static offline review page of an automatic ADD result (R-163, R-193..R-195).

An automatic ADD ends ``completed_unverified``: the system chose the placements, the
editor ran, and nothing verified the final count. This module writes one self-contained
HTML file for the user's own check. The page has no script, no external asset, no form
and no write-back; it shows one read-only status request and executes nothing. Every
text value is HTML-escaped, every image is an inline data URI whose SHA-256 is shown and
equals the hash bound in the job record. A page failure never changes the job state.
"""

from __future__ import annotations

import base64
import hashlib
import html
import logging
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from image_correction.automatic_placement import (
    AUTOMATIC_PLACEMENT_MEDIA_TYPE,
    decode_record,
    record_sha256,
)
from image_correction.config import ResolvedRuntimeSettings
from image_correction.contracts import CorrectionRequest, CorrectionRequestV06
from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStore,
    DurableCorrectionJob,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

_LOGGER = logging.getLogger(__name__)

# Protocol-bound: the only media types the page embeds as an image.
_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
# Protocol-bound: the wire grid of the stored boxes (0..1000 per axis).
_GRID: Final = 1000
# Protocol-bound: upper bound on one embedded image, so a page stays a bounded file.
_MAX_IMAGE_BYTES: Final = 64 * 1024 * 1024
# Protocol-bound: the read-only status route of the correction jobs API.
_STATUS_ROUTE: Final = "GET /v1/correction/jobs/{job_id}"

_STYLE: Final = (
    "body{font-family:sans-serif;margin:1.5rem;max-width:60rem}"
    ".banner{background:#fff3cd;border:2px solid #b8860b;padding:1rem;font-size:1.2rem;"
    "font-weight:bold}"
    ".frame{position:relative;display:inline-block;line-height:0}"
    ".frame img{max-width:100%;height:auto}"
    ".box{position:absolute;border:2px solid #d00;box-sizing:border-box}"
    "table{border-collapse:collapse}td,th{border:1px solid #888;padding:.25rem .5rem;"
    "text-align:left;vertical-align:top}code{word-break:break-all}"
)
_CSP: Final = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"


class ReviewPageError(ValueError):
    """The page cannot be built from the stored evidence."""


@dataclass(frozen=True, slots=True)
class PageImage:
    """One embedded image and the digest the page shows for it."""

    label: str
    media_type: str
    data: bytes
    sha256: str


@dataclass(frozen=True, slots=True)
class ReviewPageView:
    """Every value the page shows; nothing else reaches the HTML."""

    job_id: str
    state: str
    reason_code: str | None
    prompt: str
    record_sha256: str
    plan_sha256: str
    request_sha256: str
    config_sha256: str
    requested_boxes: tuple[tuple[int, int, int, int], ...]
    candidate_reason_codes: tuple[str, ...]
    source: PageImage
    candidate: PageImage | None


def _text(value: object) -> str:
    return html.escape(str(value), quote=True)


def _embed(image: PageImage) -> str:
    if image.media_type not in _IMAGE_MEDIA_TYPES:
        raise ReviewPageError("page image media type is not allowed")
    if not image.data or len(image.data) > _MAX_IMAGE_BYTES:
        raise ReviewPageError("page image size is outside its bound")
    if hashlib.sha256(image.data).hexdigest() != image.sha256:
        raise ReviewPageError("page image hash does not match its bound digest")
    encoded = base64.b64encode(image.data).decode("ascii")
    return f"data:{image.media_type};base64,{encoded}"


def _box_style(box: tuple[int, int, int, int]) -> str:
    # Integers only: the style attribute never carries free text.
    left, top, right, bottom = (int(item) for item in box)
    return (
        f"left:{left * 100 / _GRID:.3f}%;top:{top * 100 / _GRID:.3f}%;"
        f"width:{(right - left) * 100 / _GRID:.3f}%;height:{(bottom - top) * 100 / _GRID:.3f}%"
    )


def render_review_page(view: ReviewPageView) -> str:
    """Render the page. Pure: the same view always yields the same bytes."""

    source_uri = _embed(view.source)
    boxes = "".join(
        f'<div class="box" style="{_text(_box_style(box))}"></div>' for box in view.requested_boxes
    )
    candidate_block = "<p>No candidate image was delivered.</p>"
    if view.candidate is not None:
        candidate_block = (
            f"<h2>{_text(view.candidate.label)}</h2>"
            f'<div class="frame"><img alt="candidate" src="{_text(_embed(view.candidate))}"></div>'
            f"<p>SHA-256 <code>{_text(view.candidate.sha256)}</code></p>"
        )
    reasons = "".join(
        f"<li><code>{_text(code)}</code></li>" for code in view.candidate_reason_codes
    )
    rows = (
        ("Job", view.job_id),
        ("State", view.state),
        ("Reason", view.reason_code or ""),
        ("Request SHA-256", view.request_sha256),
        ("Plan SHA-256", view.plan_sha256),
        ("Automatic selection SHA-256", view.record_sha256),
        ("Config SHA-256", view.config_sha256),
        ("Selected placements", len(view.requested_boxes)),
        ("Request", view.prompt),
    )
    table = "".join(
        f"<tr><th>{_text(name)}</th><td>{_text(value)}</td></tr>" for name, value in rows
    )
    status = _STATUS_ROUTE.format(job_id=view.job_id)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{_text(_CSP)}">'
        "<title>Automatic ADD review</title>"
        f"<style>{_STYLE}</style></head><body>"
        '<p class="banner">completed_unverified: the placements were chosen automatically and '
        "the final count is NOT verified. This result has not passed. Check it yourself.</p>"
        f"<table>{table}</table>"
        f"<h2>Source with the selected placements</h2>"
        f'<div class="frame"><img alt="source" src="{_text(source_uri)}">{boxes}</div>'
        f"<p>SHA-256 <code>{_text(view.source.sha256)}</code></p>"
        f"{candidate_block}"
        f"<h2>Candidate reason codes</h2><ul>{reasons}</ul>"
        "<h2>Status request</h2>"
        f"<p><code>{_text(status)}</code></p>"
        "<p>This page runs nothing and records nothing. Your verdict is your own and is "
        "never written back by this file.</p>"
        "</body></html>\n"
    )


def _delivered_attempt(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> CandidateAttemptRecord | None:
    for attempt in store.candidates_for_job(job.job_id):
        if attempt.ordinal == job.candidate_index:
            return attempt
    return None


def _candidate_image(
    store: CorrectionJobStore, attempt: CandidateAttemptRecord
) -> PageImage | None:
    """Read the candidate named by its hash-bound report."""

    wanted_id = attempt.raw_candidate_artifact_id
    label = "Raw candidate (unverified)"
    report_bytes = store.read_artifact(attempt.result_artifact_id)
    if hashlib.sha256(report_bytes).hexdigest() != attempt.result_sha256:
        raise ReviewPageError("candidate result artifact changed")
    report = loads_bounded(report_bytes, max_depth=MAX_STORED_JSON_DEPTH)
    composite = report.get("composite") if isinstance(report, dict) else None
    if isinstance(composite, dict) and isinstance(composite.get("artifact_id"), str):
        wanted_id = composite["artifact_id"]
        label = "Composite candidate (unverified)"
    if wanted_id is None:
        return None
    records = {
        item.artifact_id: item
        for item in store.artifacts_for_job(attempt.job_id)
        if item.kind
        in {
            CorrectionArtifactKind.RAW_CANDIDATE,
            CorrectionArtifactKind.COMPOSITE_CANDIDATE,
            CorrectionArtifactKind.RESTORED_CANDIDATE,
            CorrectionArtifactKind.SOURCE_IMAGE,
            CorrectionArtifactKind.USER_MASK,
        }
    }
    record = records.get(wanted_id)
    if record is None or record.kind not in {
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
    }:
        raise ReviewPageError("delivered candidate artifact is missing")
    if isinstance(report, dict) and report.get("keep_unchanged") is not None and composite is None:
        bound = store._bound_delivery(report, record, records, None)
        if bound is None:
            raise ReviewPageError("restored candidate evidence is unbound")
        record = bound[0]
        if record.kind is CorrectionArtifactKind.RESTORED_CANDIDATE:
            label = "Restored candidate (unverified)"
    data = store.read_artifact(record.artifact_id)
    return PageImage(label, record.media_type, data, record.sha256)


def build_review_view(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    request: CorrectionRequest | CorrectionRequestV06,
) -> ReviewPageView:
    """Collect the page values from the stored job; refuse anything that does not bind."""

    artifacts = store.artifacts_for_job(job.job_id)
    placements = [x for x in artifacts if x.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT]
    sources = [x for x in artifacts if x.kind is CorrectionArtifactKind.SOURCE_IMAGE]
    if len(placements) != 1 or len(sources) != 1:
        raise ReviewPageError("the job holds no single automatic selection and source")
    if placements[0].media_type != AUTOMATIC_PLACEMENT_MEDIA_TYPE:
        raise ReviewPageError("automatic selection media type changed")
    record_bytes = store.read_artifact(placements[0].artifact_id)
    record = decode_record(record_bytes)
    digest = record_sha256(record_bytes)
    source_bytes = store.read_artifact(sources[0].artifact_id)
    if (
        record.job_id != job.job_id
        or record.request_sha256 != job.request_sha256
        or hashlib.sha256(source_bytes).hexdigest() != record.source_sha256
        or sources[0].sha256 != record.source_sha256
    ):
        raise ReviewPageError("automatic selection does not bind this job")
    attempt = _delivered_attempt(store, job)
    return ReviewPageView(
        job_id=job.job_id,
        state=job.state.value,
        reason_code=job.reason_code,
        prompt=request.original_prompt,
        record_sha256=digest,
        plan_sha256=record.plan_sha256,
        request_sha256=record.request_sha256,
        config_sha256=record.config_sha256,
        requested_boxes=record.boxes,
        candidate_reason_codes=() if attempt is None else attempt.reason_codes,
        source=PageImage("Source", sources[0].media_type, source_bytes, record.source_sha256),
        candidate=None if attempt is None else _candidate_image(store, attempt),
    )


def write_review_page(
    *,
    store: CorrectionJobStore,
    resolved: ResolvedRuntimeSettings,
    job: DurableCorrectionJob,
    request: CorrectionRequest | CorrectionRequestV06,
    page_name: str,
) -> Path:
    """Write the page into the job's run directory, atomically. Never raises past the caller."""

    if job.state is not CorrectionJobState.COMPLETED_UNVERIFIED:
        raise ReviewPageError("a review page exists only for a completed_unverified job")
    view = build_review_view(store, job, request)
    page = render_review_page(view).encode("utf-8")
    run_dir = resolved.project_paths.resolve(request.output_dir, approved_directories={"runs"})
    target = run_dir / page_name
    if target.parent != run_dir:
        raise ReviewPageError("review page name leaves the run directory")
    run_dir.mkdir(parents=True, exist_ok=True)
    staging = run_dir / f".{page_name}.{secrets.token_hex(8)}.tmp"
    try:
        with staging.open("xb") as stream:
            stream.write(page)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return target


def observe_terminal_job(
    *,
    store: CorrectionJobStore,
    resolved: ResolvedRuntimeSettings,
    job: DurableCorrectionJob,
    load_request: Callable[[str], CorrectionRequest | CorrectionRequestV06],
) -> Path | None:
    """Write the page for a completed_unverified automatic ADD; a failure is only logged."""

    correction = resolved.settings.correction
    settings = None if correction is None else correction.review.automatic_add
    if (
        settings is None
        or not settings.enabled
        or not settings.review_page_enabled
        or job.state is not CorrectionJobState.COMPLETED_UNVERIFIED
        or not any(
            item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
            for item in store.artifacts_for_job(job.job_id)
        )
    ):
        return None
    try:
        request = load_request(job.job_id)
        return write_review_page(
            store=store,
            resolved=resolved,
            job=job,
            request=request,
            page_name=settings.review_page_name,
        )
    except Exception as error:
        # The job stays completed_unverified; only the class is safe to log.
        _LOGGER.error(
            "automatic_add_review_page_failed",
            extra={"job_id": job.job_id, "exception_class": type(error).__name__},
        )
        return None
