"""The Gemini edit verifier inside the ``gemini_vlm`` window (decisions 526, 528, 502, 309, 316).

Pre-mortem rows P0-1 (a window or registration refusal must be a closed `unverified`, never a
crash or a pass), P0-2 (a verifier call is booked in the same window as the planner call, before
dispatch), P1-3 (concurrent jobs racing for the last call), P1-5 (the per-task job binding never
rides over to another job) and the no-fallback rule (a refused or failed Gemini call never turns
into a local or Claude verification). CPU only: a real ledger file below the test's project
directory, a fake SDK client, an owned dummy key and the ``no_network`` guard. Nothing here is live
evidence.

Fail-closed invariant under test: an edit verification call exists only as a ``edit_verifier``
reservation in the window, admitted in the transaction that counted the window, for a job on the
pinned ``(edit, original prompt sha256)`` list, on a profile and a call that both allow the cloud,
answered by the profile's own model; anything else sends nothing (or sends and is not evidence)
and leaves the result unverified or failed with a closed code.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.claude_capabilities import ARM_WINDOW_REFUSAL_CODES
from image_correction.contracts import ImageSize
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.gemini_visual_transport import (
    EDIT_VERIFIER_CALL_PREFIX,
    EDIT_VERIFIER_STAGE,
    GeminiVisualVerifierTransport,
)
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.observation_verify import OTHER_KEY
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.visual_composition import PipelineVisualVerifier, VisualEvidenceStore
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerificationUnverifiedError,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from image_correction.vlm_providers import ProviderRequest
from image_correction.window_refusal import (
    WINDOW_REFUSED_VERIFIER_CODES,
    WindowRefusedError,
    is_window_refusal,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.gemini_edit_rig import (
    EditRig,
    edit_digest,
    make_edit_rig,
)
from tests.unit.gemini_vlm_fixtures import MODEL
from tests.unit.test_gemini_vlm_provider import SpyLoader, response
from tests.unit.test_visual_verifier import verification_request

pytestmark = pytest.mark.usefixtures("no_network")


def gemini_settings(**changes: Any) -> VisualVerifierSettings:
    values: dict[str, Any] = {
        "independence_scope": "trust_all",
        "verifier_provider_id": "gemini",
        "verifier_model_id": MODEL,
        "protocol": "observation_first_v1",
        "timeout_seconds": 60.0,
        "max_images": 2,
        "max_response_bytes": 262_144,
        "max_prompt_bytes": 262_144,
    }
    return VisualVerifierSettings(**{**values, **changes})


def big_image(image_id: str, role: ImageRole, color: str) -> ImagePayload:
    """A PNG that fits the provider's transfer rule (the shared 5x3 fixture is below its floor)."""

    buffer = io.BytesIO()
    Image.new("RGB", (256, 256), color).save(buffer, format="PNG")
    data = buffer.getvalue()
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType.PNG,
            size=ImageSize(width=256, height=256),
            byte_count=len(data),
        ),
        data=data,
    )


def edit_request(job: int, *, planner: tuple[str, str] = ("qwen", "qwen-model")) -> Any:
    base = verification_request()
    values = base.model_dump()
    values.update(
        request_id=f"verify-{job}",
        source=big_image("source-image", ImageRole.SOURCE, "black"),
        candidate=big_image("candidate-image", ImageRole.CANDIDATE, "red"),
        references=(),
        planner_provider_id=planner[0],
        planner_model_id=planner[1],
    )
    return VisualVerificationRequest(**values)


def reply_text(job: int = 0) -> str:
    """The JSON an honest observation-first verifier answers for exactly ``edit_request``."""

    request = edit_request(job)
    return json.dumps(
        {
            "r0": {
                "requirement": request.requirements[0].text,
                "evidence": "The emblem is visible on the cap.",
                "answer": "yes - clearly shown",
            },
            "p0": {
                "requirement": f"keep as in SOURCE: {request.preservation_goals[0].text}",
                "evidence": "Identity and background are unchanged.",
                "answer": "yes - still the same",
            },
            OTHER_KEY: {"evidence": "Nothing else changed.", "answer": "no other damage"},
        }
    )


def verifier_for(
    rig: EditRig,
    job: int,
    *,
    allow_cloud: bool = True,
    provider: GeminiVlmProvider | None = None,
    sha: str | None = None,
) -> tuple[VisualVerifier, GeminiVisualVerifierTransport]:
    transport = GeminiVisualVerifierTransport(
        provider or rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX),
        VisualEvidenceStore(),
        allow_cloud=allow_cloud,
        job_id=f"job-{job}",
        original_prompt_sha256=edit_digest(job) if sha is None else sha,
    )
    return VisualVerifier(ROOT, gemini_settings(), transport), transport


async def verify_once(rig: EditRig, job: int, *, request_cloud: bool = True, **kwargs: Any) -> Any:
    verifier, transport = verifier_for(rig, job, **kwargs)
    request = edit_request(job).model_copy(update={"allow_cloud": request_cloud})
    try:
        return await verifier.verify_live(request)
    except (VisualVerifierError, ValueError) as error:
        return error
    finally:
        transport.close()


async def spend_planner_call(rig: EditRig, job: int, name: str = "plan") -> None:
    """One edit_planner call of ``job`` in the shared window (a slot the verifier cannot use)."""

    planner = rig.provider("edit_planner", "gemini-edit-merged")
    refusal = planner.admission_refusal(allow_cloud=True, original_prompt_sha256=edit_digest(job))
    assert refusal is None, refusal
    request = ProviderRequest(
        call_id=await planner.call_id(f"job-{job}", name),
        prompt_revision="rev-1",
        system_text="system",
        user_text="plan",
        schema={"type": "object", "properties": {"a": {"type": "string"}}},
        images=(),
    )
    await planner.complete(
        request,
        lambda payload: None,
        job_id=f"job-{job}",
        deadline=asyncio.get_running_loop().time() + 20,
        role_cap=None,
        seen=ReplyCapture(),
    )


def honest(rig_root: Path, **changes: Any) -> EditRig:
    return make_edit_rig(rig_root, response(reply_text()), **changes)


# --- the booking: one window, before dispatch ---


@pytest.mark.asyncio
async def test_the_edit_verifier_books_edit_verifier_in_the_window_before_dispatch(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp)

    outcome = await verify_once(rig, 0)

    assert not isinstance(outcome, Exception), outcome
    assert len(rig.calls) == 1
    assert rig.stages() == ["edit_verifier"]
    assert [state for _, state, _ in rig.rows()] == ["succeeded"]
    # The key reached the SDK factory only, once, and the SDK made no hidden retry.
    assert len(rig.builds) == 1
    assert rig.builds[0]["http_options"].retry_options.attempts == 1


@pytest.mark.asyncio
async def test_planner_and_verifier_share_one_window_and_each_call_counts(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp, jobs=2, **{"window.max_window_calls": 2})
    await spend_planner_call(rig, 0)

    outcome = await verify_once(rig, 0)
    assert not isinstance(outcome, Exception), outcome
    assert rig.stages() == ["edit_planner", "edit_verifier"]
    # The window held two calls: a third (another job's verification) is refused, nothing sent.
    third = await verify_once(rig, 1)
    assert isinstance(third, VisualVerifierError)
    assert (third.code, third.reason) == ("gemini_request_refused", "window_exhausted")
    assert len(rig.calls) == 2 and rig.stages() == ["edit_planner", "edit_verifier"]


# --- refusals: nothing is sent ---


@pytest.mark.asyncio
async def test_a_spent_window_is_window_exhausted_and_sends_nothing(project_tmp: Path) -> None:
    rig = honest(project_tmp, jobs=1, **{"window.max_window_calls": 1})
    await spend_planner_call(rig, 0)

    outcome = await verify_once(rig, 0)

    assert isinstance(outcome, VisualVerifierError)
    assert (outcome.code, outcome.reason) == ("gemini_request_refused", "window_exhausted")
    assert len(rig.calls) == 1 and rig.stages() == ["edit_planner"]


@pytest.mark.asyncio
async def test_an_unregistered_job_is_refused_before_any_key_client_or_row(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp)

    outcome = await verify_once(rig, 0, sha="f" * 64)

    assert isinstance(outcome, VisualVerifierError)
    assert (outcome.code, outcome.reason) == ("gemini_request_refused", "arm_job_not_registered")
    assert SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_generation_registered_job_is_not_an_edit_job(project_tmp: Path) -> None:
    # The manifest lists (edit, sha) pairs; the same digest registered for another mode is no job.
    rig = honest(project_tmp)
    provider = rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX)
    assert provider.job_mode == "edit"
    assert (
        provider.admission_refusal(allow_cloud=True, original_prompt_sha256=edit_digest(0)) is None
    )
    assert provider.admission_refusal(allow_cloud=True, original_prompt_sha256="e" * 64) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_cloud", [False, None, 0, "true"])
async def test_a_profile_that_does_not_allow_the_cloud_sends_nothing(
    project_tmp: Path, allow_cloud: Any
) -> None:
    rig = honest(project_tmp)

    outcome = await verify_once(rig, 0, allow_cloud=allow_cloud)

    assert isinstance(outcome, Exception)
    assert SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_request_that_does_not_allow_the_cloud_sends_nothing(project_tmp: Path) -> None:
    rig = honest(project_tmp)

    outcome = await verify_once(rig, 0, request_cloud=False)

    assert isinstance(outcome, Exception)
    assert SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_job_over_its_call_cap_is_refused_as_an_unverified_window_refusal(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp, jobs=1, **{"max_calls_per_job": 2})
    await spend_planner_call(rig, 0, "first")
    await spend_planner_call(rig, 0, "second")

    outcome = await verify_once(rig, 0)

    assert isinstance(outcome, VisualVerifierError)
    assert (outcome.code, outcome.reason) == ("gemini_request_refused", "window_exhausted")
    assert len(rig.calls) == 2


@pytest.mark.asyncio
async def test_a_spent_usd_credit_is_refused_before_anything_is_sent(project_tmp: Path) -> None:
    rig = honest(
        project_tmp,
        **{"usd.monthly_credit_usd": {"2033-05": 0.000001, "2033-06": 0.000001}},
    )

    outcome = await verify_once(rig, 0)

    assert isinstance(outcome, VisualVerifierError)
    assert (outcome.code, outcome.reason) == ("gemini_request_refused", "window_exhausted")
    assert rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        gemini_settings(verifier_model_id="gemini-3.1-flash-lite-other"),
        VisualVerifierSettings(
            independence_scope="trust_all",
            verifier_provider_id="local",
            verifier_model_id=MODEL,
            protocol="observation_first_v1",
            timeout_seconds=60.0,
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        ),
    ],
    ids=["other-model", "other-evidence-source"],
)
async def test_a_call_naming_another_model_or_evidence_source_is_refused_untouched(
    project_tmp: Path, settings: VisualVerifierSettings
) -> None:
    rig = honest(project_tmp)
    _, transport = verifier_for(rig, 0)
    verifier = VisualVerifier(ROOT, settings, transport)
    request = edit_request(0).model_copy(update={"allow_cloud": True})
    try:
        with pytest.raises((VisualVerifierError, ValueError)):
            await verifier.verify_live(request)
    finally:
        transport.close()
    assert SpyLoader.reads == [] and rig.builds == [] and rig.calls == [] and rig.rows() == []


@pytest.mark.asyncio
async def test_a_reply_that_does_not_prove_the_profiles_model_is_not_evidence(
    project_tmp: Path,
) -> None:
    rig = make_edit_rig(
        project_tmp, response(reply_text(), model_version="gemini-3.1-flash-lite-other")
    )

    outcome = await verify_once(rig, 0)

    assert isinstance(outcome, Exception)
    assert len(rig.calls) == 1  # it was billed (a reservation exists), but never accepted
    assert len(rig.rows()) == 1


@pytest.mark.asyncio
async def test_a_failed_gemini_call_never_falls_back_to_another_verifier(
    project_tmp: Path,
) -> None:
    rig = make_edit_rig(project_tmp, RuntimeError("boom"))

    outcome = await verify_once(rig, 0)

    assert isinstance(outcome, VisualVerifierError)
    assert outcome.code not in WINDOW_REFUSED_VERIFIER_CODES or outcome.reason is None
    assert len(rig.calls) == 1 and len(rig.clients) == 1


# --- concurrency and per-task binding ---


@pytest.mark.asyncio
async def test_two_jobs_racing_for_the_last_slot_get_exactly_one_call(project_tmp: Path) -> None:
    rig = honest(project_tmp, jobs=2, **{"window.max_window_calls": 2})
    await spend_planner_call(rig, 0)

    outcomes = await asyncio.gather(verify_once(rig, 0), verify_once(rig, 1))

    refused = [item for item in outcomes if isinstance(item, VisualVerifierError)]
    assert len(refused) == 1 and refused[0].reason == "window_exhausted"
    assert len(rig.calls) == 2 and rig.stages() == ["edit_planner", "edit_verifier"]


@pytest.mark.asyncio
async def test_two_ledger_objects_on_one_file_still_admit_exactly_one_call(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp, jobs=2, **{"window.max_window_calls": 2})
    await spend_planner_call(rig, 0)
    other = rig.second_ledger()
    first = rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX)
    second = rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX, ledger=other)

    outcomes = await asyncio.gather(
        verify_once(rig, 0, provider=first), verify_once(rig, 1, provider=second)
    )

    refused = [item for item in outcomes if isinstance(item, VisualVerifierError)]
    assert len(refused) == 1 and refused[0].reason == "window_exhausted"
    assert len(rig.calls) == 2 and len(rig.rows()) == 2


@pytest.mark.asyncio
async def test_concurrent_jobs_each_book_their_own_row_under_their_own_binding(
    project_tmp: Path,
) -> None:
    rig = honest(project_tmp, jobs=4)
    provider = rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX)

    outcomes = await asyncio.gather(*(verify_once(rig, job, provider=provider) for job in range(3)))

    # One provider object shared by three concurrent jobs: the admitted digest is per task, so
    # every job succeeds under its own digest and none rides over to another.
    assert not [item for item in outcomes if isinstance(item, Exception)], outcomes
    assert len(rig.rows()) == 3 and len(rig.calls) == 3


# --- the refusal vocabulary ---


def test_the_window_refusal_vocabulary_is_closed() -> None:
    assert (
        WindowRefusedError("gemini", "window_exhausted").verifier_code == "gemini_request_refused"
    )
    assert WindowRefusedError("claude", "arm_job_not_registered").code == "arm_job_not_registered"
    for provider, code in (
        ("openai", "window_exhausted"),
        ("gemini", "whatever"),
        ("Gemini", "window_exhausted"),
        ("gemini_vlm", "window_exhausted"),
    ):
        with pytest.raises(ValueError, match="unknown"):
            WindowRefusedError(provider, code)


@pytest.mark.parametrize(
    ("code", "reason", "expected"),
    [
        ("gemini_request_refused", "window_exhausted", True),
        ("gemini_request_refused", "arm_job_not_registered", True),
        ("claude_request_refused", "window_exhausted", True),
        ("gemini_request_refused", "transport_error", False),
        ("gemini_request_refused", None, False),
        ("visual_verifier_unavailable", "window_exhausted", False),
        ("Gemini_request_refused", "window_exhausted", False),
        ("gemini_request_refused ", "window_exhausted", False),
        ("gemini_request_refused", "window_exhausted\x00", False),
        (None, "window_exhausted", False),
    ],
)
def test_only_the_exact_closed_pair_is_a_window_refusal(
    code: Any, reason: Any, expected: bool
) -> None:
    assert is_window_refusal(code, reason) is expected


@given(
    code=st.one_of(st.text(max_size=30), st.sampled_from(sorted(WINDOW_REFUSED_VERIFIER_CODES))),
    reason=st.one_of(
        st.text(max_size=30), st.sampled_from(sorted(ARM_WINDOW_REFUSAL_CODES)), st.none()
    ),
)
def test_property_a_window_refusal_is_exactly_a_closed_code_with_a_closed_reason(
    code: str, reason: str | None
) -> None:
    expected = code in WINDOW_REFUSED_VERIFIER_CODES and reason in ARM_WINDOW_REFUSAL_CODES
    assert is_window_refusal(code, reason) is expected


@given(provider=st.text(max_size=20), code=st.text(max_size=30))
def test_property_a_window_refused_error_exists_only_for_the_closed_vocabulary(
    provider: str, code: str
) -> None:
    known = (
        f"{provider}_request_refused" in WINDOW_REFUSED_VERIFIER_CODES
        and code in ARM_WINDOW_REFUSAL_CODES
    )
    if known:
        assert WindowRefusedError(provider, code).verifier_code == f"{provider}_request_refused"
    else:
        with pytest.raises(ValueError, match="unknown"):
            WindowRefusedError(provider, code)


class _CodeStr(str):
    __slots__ = ()


def test_a_str_subclass_is_never_a_window_refusal() -> None:
    assert is_window_refusal(_CodeStr("gemini_request_refused"), "window_exhausted") is False
    assert is_window_refusal("gemini_request_refused", _CodeStr("window_exhausted")) is False


def pipeline_verifier(raising: Exception) -> PipelineVisualVerifier:
    class Stub:
        async def verify_live(self, request: Any, **_kwargs: Any) -> Any:
            raise raising

    verifier = PipelineVisualVerifier.__new__(PipelineVisualVerifier)
    verifier._named_edit_runtime = None
    verifier._provider_attests = True
    verifier._escalation = None
    verifier._escalation_job_id = None
    verifier._verifier = Stub()  # type: ignore[assignment]
    return verifier


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["window_exhausted", "arm_job_not_registered"])
async def test_a_refused_gemini_window_becomes_the_unverified_signal(reason: str) -> None:
    from types import SimpleNamespace

    verifier = pipeline_verifier(VisualVerifierError("gemini_request_refused", "x", reason=reason))
    with pytest.raises(VisualVerificationUnverifiedError) as caught:
        await verifier._verify(SimpleNamespace(), None)  # type: ignore[arg-type]
    assert caught.value.reason == reason


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("visual_verifier_unavailable", "window_exhausted"),
        ("gemini_request_refused", "transport_error"),
        ("gemini_request_refused", None),
        ("visual_verifier_timeout", None),
    ],
)
async def test_any_other_gemini_failure_stays_a_failure_not_an_unverified_result(
    code: str, reason: str | None
) -> None:
    from types import SimpleNamespace

    error = VisualVerifierError(code, "x", reason=reason)
    verifier = pipeline_verifier(error)
    with pytest.raises(VisualVerifierError) as caught:
        await verifier._verify(SimpleNamespace(), None)  # type: ignore[arg-type]
    assert caught.value is error


# --- construction and the closed transport ---


def test_the_transport_needs_a_gemini_provider_and_a_job_identity(project_tmp: Path) -> None:
    rig = honest(project_tmp)
    with pytest.raises(ValueError, match="Gemini provider"):
        GeminiVisualVerifierTransport(
            object(),  # type: ignore[arg-type]
            None,
            allow_cloud=True,
            job_id="job-0",
            original_prompt_sha256=edit_digest(0),
        )
    provider = rig.provider(EDIT_VERIFIER_STAGE, EDIT_VERIFIER_CALL_PREFIX)
    for job_id, sha in (("", edit_digest(0)), ("job-0", None)):
        with pytest.raises(ValueError, match="identity"):
            GeminiVisualVerifierTransport(
                provider,
                None,
                allow_cloud=True,
                job_id=job_id,
                original_prompt_sha256=sha,  # type: ignore[arg-type]
            )


def test_a_closed_transport_and_inline_judgments_are_refused(project_tmp: Path) -> None:
    rig = honest(project_tmp)
    _, transport = verifier_for(rig, 0)
    with pytest.raises(ValueError, match="inline"):
        transport.complete_inline(
            system_text="", user_text="", images=(), owner_run_id="x", response_schema={}
        )
    transport.close()
    transport.close()  # closing twice is harmless
