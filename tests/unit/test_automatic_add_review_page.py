"""R-163 static review page of an automatic ADD: escaping, offline content, failure isolation."""

from __future__ import annotations

import hashlib
import re
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.automatic_add_review_page import (
    PageImage,
    ReviewPageError,
    ReviewPageView,
    observe_terminal_job,
    render_review_page,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
HOSTILE = "<script>alert(1)</script>\"'&<img src=x onerror=alert(2)>"


def image(data: bytes = PNG, *, label: str = "Source") -> PageImage:
    return PageImage(label, "image/png", data, hashlib.sha256(data).hexdigest())


def view(**override: Any) -> ReviewPageView:
    values: dict[str, Any] = {
        "job_id": "job-1",
        "state": "completed_unverified",
        "reason_code": None,
        "prompt": "add 3 apples",
        "record_sha256": "a" * 64,
        "plan_sha256": "b" * 64,
        "request_sha256": "c" * 64,
        "config_sha256": "d" * 64,
        "requested_boxes": ((100, 100, 200, 200),),
        "candidate_reason_codes": ("final_count_unverified",),
        "source": image(),
        "candidate": image(b"candidate-bytes", label="Raw candidate (unverified)"),
    }
    values.update(override)
    return ReviewPageView(**values)


def test_page_escapes_every_text_value() -> None:
    page = render_review_page(
        view(
            job_id=HOSTILE,
            reason_code=HOSTILE,
            prompt=HOSTILE,
            candidate_reason_codes=(HOSTILE,),
            candidate=image(b"x", label=HOSTILE),
        )
    )
    assert "<script" not in page
    assert "onerror=alert" not in page.replace("&lt;img src=x onerror=alert(2)&gt;", "")
    assert "<img src=x" not in page
    assert page.count("&lt;script&gt;") >= 4


def test_page_has_no_script_form_or_external_reference() -> None:
    page = render_review_page(view())
    lowered = page.lower()
    for forbidden in ("<script", "<form", "<iframe", "<link", "<object", "<embed", "javascript:"):
        assert forbidden not in lowered
    assert not re.search(r"https?://", lowered)
    for source in re.findall(r'src="([^"]*)"', page):
        assert source.startswith("data:image/png;base64,")
    # The policy sits in an HTML attribute, so its quotes are entity-escaped.
    assert "default-src &#x27;none&#x27;" in page


def test_page_shows_a_prominent_unverified_banner_and_the_status_request() -> None:
    page = render_review_page(view())
    assert 'class="banner"' in page
    assert "completed_unverified" in page.split("</p>", 1)[0]
    assert "NOT verified" in page
    assert "GET /v1/correction/jobs/job-1" in page


def test_page_shows_the_digests_that_the_images_hash_to() -> None:
    page = render_review_page(view())
    assert hashlib.sha256(PNG).hexdigest() in page
    assert hashlib.sha256(b"candidate-bytes").hexdigest() in page


def test_page_refuses_an_image_whose_digest_differs_from_the_bound_hash() -> None:
    tampered = PageImage("Source", "image/png", PNG, "0" * 64)
    with pytest.raises(ReviewPageError):
        render_review_page(view(source=tampered))
    with pytest.raises(ReviewPageError):
        render_review_page(view(candidate=PageImage("c", "image/png", b"x", "0" * 64)))


@pytest.mark.parametrize("media_type", ["image/svg+xml", "text/html", "application/pdf", ""])
def test_page_refuses_a_non_raster_media_type(media_type: str) -> None:
    data = b"<svg onload=alert(1)>"
    bad = PageImage("Source", media_type, data, hashlib.sha256(data).hexdigest())
    with pytest.raises(ReviewPageError):
        render_review_page(view(source=bad))


def test_page_without_a_candidate_says_so() -> None:
    page = render_review_page(view(candidate=None))
    assert "No candidate image was delivered." in page


def test_page_is_deterministic() -> None:
    assert render_review_page(view()) == render_review_page(view())


@given(st.text(max_size=200))
def test_html_escaping_property(text: str) -> None:
    page = render_review_page(
        view(job_id=text, prompt=text, reason_code=text, candidate_reason_codes=(text,))
    )
    assert page.count("<script") == 0
    assert page.count("<form") == 0
    assert page.count("<iframe") == 0


def fake_store(*, with_record: bool) -> Any:
    kinds = [CorrectionArtifactKind.AUTOMATIC_PLACEMENT] if with_record else []
    return SimpleNamespace(
        artifacts_for_job=lambda _job_id: [SimpleNamespace(kind=k) for k in kinds]
    )


def fake_resolved(*, enabled: bool = True, page: bool = True) -> Any:
    automatic_add = SimpleNamespace(
        enabled=enabled, review_page_enabled=page, review_page_name="add-review.html"
    )
    review = SimpleNamespace(automatic_add=automatic_add)
    return SimpleNamespace(settings=SimpleNamespace(correction=SimpleNamespace(review=review)))


def terminal_job(state: CorrectionJobState = CorrectionJobState.COMPLETED_UNVERIFIED) -> Any:
    return SimpleNamespace(job_id="job-1", state=state)


def test_no_page_without_an_automatic_record() -> None:
    def load(_job_id: str) -> Any:
        raise AssertionError("must not load a request")

    assert (
        observe_terminal_job(
            store=fake_store(with_record=False),
            resolved=fake_resolved(),
            job=terminal_job(),
            load_request=load,
        )
        is None
    )


@pytest.mark.parametrize(
    ("state", "enabled", "page"),
    [
        (CorrectionJobState.COMPLETED, True, True),
        (CorrectionJobState.FAILED, True, True),
        (CorrectionJobState.COMPLETED_UNVERIFIED, False, True),
        (CorrectionJobState.COMPLETED_UNVERIFIED, True, False),
    ],
)
def test_no_page_outside_completed_unverified_or_when_disabled(
    state: CorrectionJobState, enabled: bool, page: bool
) -> None:
    def load(_job_id: str) -> Any:
        raise AssertionError("must not load a request")

    assert (
        observe_terminal_job(
            store=fake_store(with_record=True),
            resolved=fake_resolved(enabled=enabled, page=page),
            job=terminal_job(state),
            load_request=load,
        )
        is None
    )


def test_page_failure_keeps_the_job_unchanged_and_is_only_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    job = terminal_job()

    def load(_job_id: str) -> Any:
        raise OSError("disk gone: " + HOSTILE)

    with caplog.at_level("ERROR"):
        result = observe_terminal_job(
            store=fake_store(with_record=True),
            resolved=fake_resolved(),
            job=job,
            load_request=load,
        )
    assert result is None
    assert job.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert any(r.getMessage() == "automatic_add_review_page_failed" for r in caplog.records)
    assert HOSTILE not in caplog.text
