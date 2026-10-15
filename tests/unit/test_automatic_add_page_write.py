"""R-163: the written review page is hash-bound to the stored selection and stays in the run dir."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.automatic_add_review_page import (
    ReviewPageError,
    build_review_view,
    observe_terminal_job,
    write_review_page,
)
from image_correction.automatic_placement import decode_record, record_sha256
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.paths import ProjectPaths
from tests.unit.test_automatic_add_record import AutomaticJob, automatic_job


def written_job(tmp_path: Path, **automatic: Any) -> tuple[AutomaticJob, Any, Any, Any]:
    """An accepted job viewed as completed_unverified, with a run root inside ``tmp_path``."""

    value = automatic_job(tmp_path / "job", **automatic)
    value.accept()
    job = replace(value.job, state=CorrectionJobState.COMPLETED_UNVERIFIED)
    request = value.fx.proposal.parent_request.model_copy(update={"output_dir": "runs/add-page"})
    root = tmp_path / "root"
    (root / "runs").mkdir(parents=True)
    resolved = replace(value.resolved, project_paths=ProjectPaths(root))
    return value, job, request, resolved


def test_the_page_is_written_atomically_under_the_run_directory(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path)
    path = write_review_page(
        store=value.store, resolved=resolved, job=job, request=request, page_name="add-review.html"
    )
    run_dir = (tmp_path / "root" / "runs" / "add-page").resolve()
    assert path == run_dir / "add-review.html"
    assert sorted(item.name for item in run_dir.iterdir()) == ["add-review.html"]
    page = path.read_text(encoding="utf-8")
    assert "completed_unverified" in page and "NOT verified" in page


def test_the_page_digests_are_the_stored_artifact_digests(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path)
    path = write_review_page(
        store=value.store, resolved=resolved, job=job, request=request, page_name="add-review.html"
    )
    page = path.read_text(encoding="utf-8")
    record_item = next(
        x
        for x in value.store.artifacts_for_job(job.job_id)
        if x.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
    )
    record_bytes = value.store.read_artifact(record_item.artifact_id)
    assert record_sha256(record_bytes) in page
    assert value.fx.proposal.parent_request.source_sha256 in page
    assert decode_record(record_bytes).plan_sha256 in page
    for uri in re.findall(r'src="(data:[^"]*)"', page):
        assert uri.startswith("data:image/")


def test_a_non_unverified_job_gets_no_page(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path)
    with pytest.raises(ReviewPageError):
        write_review_page(
            store=value.store,
            resolved=resolved,
            job=replace(job, state=CorrectionJobState.COMPLETED),
            request=request,
            page_name="add-review.html",
        )
    assert not (tmp_path / "root" / "runs" / "add-page").exists()


def test_a_run_directory_outside_the_project_is_refused(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path)
    escaping = request.model_copy(update={"output_dir": "../outside"})
    with pytest.raises(Exception):  # noqa: B017 - the path guard's own error type
        write_review_page(
            store=value.store,
            resolved=resolved,
            job=job,
            request=escaping,
            page_name="add-review.html",
        )
    assert not (tmp_path / "outside").exists()


def test_a_page_name_that_leaves_the_run_directory_is_refused(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path)
    with pytest.raises(ReviewPageError):
        write_review_page(
            store=value.store,
            resolved=resolved,
            job=job,
            request=request,
            page_name="../escape.html",
        )
    assert not (tmp_path / "root" / "runs" / "escape.html").exists()


def test_a_record_that_does_not_bind_the_job_is_refused(tmp_path: Path) -> None:
    value, job, request, _ = written_job(tmp_path)
    with pytest.raises(ReviewPageError):
        build_review_view(value.store, replace(job, request_sha256="0" * 64), request)


def test_observer_writes_the_configured_name_and_reports_the_path(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path, review_page_name="custom-page.html")
    path = observe_terminal_job(
        store=value.store, resolved=resolved, job=job, load_request=lambda _job_id: request
    )
    assert path is not None and path.name == "custom-page.html" and path.is_file()


def test_observer_writes_nothing_when_the_page_is_disabled(tmp_path: Path) -> None:
    value, job, request, resolved = written_job(tmp_path, review_page_enabled=False)
    assert (
        observe_terminal_job(
            store=value.store, resolved=resolved, job=job, load_request=lambda _job_id: request
        )
        is None
    )
    assert not (tmp_path / "root" / "runs" / "add-page").exists()
