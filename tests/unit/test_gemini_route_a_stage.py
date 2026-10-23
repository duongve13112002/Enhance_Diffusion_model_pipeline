"""R3-VLMN-R3 A3: the route-A stage with the Gemini provider (decisions 450, 454, 456, 457, 475).

CPU only, labelled doubles: the real ``GeminiVlmProvider`` and ledger under the test's project
directory, a fake SDK client, the ``PoolDouble`` knowledge client and ``no_network``. Nothing here
is live evidence of what Gemini does.

Allowlist invariant under test: the stage calls the Gemini provider only for a registered job whose
request allows cloud, the admission and the call run in ONE task (the binding is per task), a
failure never wears a ``claude_*`` code, an unverified ``model_version`` never gives a pick, and the
record names the Gemini evidence class, route and window (record version 4) and is never Qwen 2B
evidence.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from image_correction.concept_selection_schema import (
    EVIDENCE_CLASS_GEMINI,
    MODEL_UNVERIFIED,
    PICKED,
    PROVIDER_ERROR,
    PROVIDER_TIMEOUT,
    RECORD_VERSION_4,
    ROUTE_GEMINI_CLOUD,
    ConceptSelectionRecord,
)
from image_correction.gemini_vlm_provider import (
    JOB_NOT_ADMITTED,
    GeminiVlmProvider,
)
from image_correction.generation_concept_selection import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    ConceptSelectionStage,
)
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.vlm_providers import ProviderRequest, ProviderSetupError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.gemini_vlm_fixtures import MODEL, job_digest
from tests.unit.route_a_doubles import PoolDouble, concept, keyword, selection_settings
from tests.unit.test_gemini_vlm_provider import Rig, make_rig, response

pytestmark = pytest.mark.usefixtures("no_network")

JOB = "gen-job-1"
SELECT_TEXT = json.dumps(
    {"reading": "The query names the concept.", "relations": {"C1": "unrelated", "C2": "same"}}
)


def gemini_selection(**updates: Any) -> Any:
    return selection_settings(
        **{
            "label": "experimental_gemini_route_a",
            "provider_id": "gemini",
            "model_id": MODEL,
            "arm_role": "concept_select",
            "window_key": "475",
            "vlm_stage": None,
            **updates,
        }
    )


def stage_on(rig: Rig, **updates: Any) -> ConceptSelectionStage:
    pool = PoolDouble(default=[concept(1), concept(2, ["asset-2a", "asset-2b"])])
    return ConceptSelectionStage(
        settings=gemini_selection(**updates),
        provider=rig.provider,
        pool_client=pool,  # type: ignore[arg-type]
    )


async def run(
    stage: ConceptSelectionStage,
    *,
    job_id: str = JOB,
    job: int = 0,
    allow_cloud: bool = True,
    sha: str | None = None,
) -> tuple[Any, Any]:
    record = stage.new_record()
    selection = await stage.select(
        job_id=job_id,
        allow_cloud=allow_cloud,
        original_prompt_sha256=job_digest(job) if sha is None else sha,
        keywords=[keyword(1)],
        record=record,
    )
    return selection, record


def test_a_pick_is_booked_in_the_gemini_window_and_recorded_as_version_4(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, response(SELECT_TEXT))
    stage = stage_on(rig)

    selection, record = asyncio.run(run(stage))

    pick = selection.picks["R1"]
    assert (pick.concept_id, pick.asset_ids) == ("concept-2", ("asset-2a", "asset-2b"))
    assert rig.states() == ["succeeded"]
    document = record.as_record()
    assert document["record_version"] == RECORD_VERSION_4 == "4"
    assert document["evidence_class"] == EVIDENCE_CLASS_GEMINI
    assert document["route"] == ROUTE_GEMINI_CLOUD and document["qwen_2b_evidence"] is False
    assert (document["provider_id"], document["model_id"]) == ("gemini", MODEL)
    assert (document["arm_id"], document["window_decision"]) == ("gemini-vlm-475", "475")
    assert document["arm_role"] == "concept_select" and "vlm_stage" not in document
    assert (document["calls_dispatched"], document["calls_ok"], document["ledger_calls"]) == (
        1,
        1,
        1,
    )
    assert document["keywords"][0]["outcome"] == PICKED
    # The block the pipeline writes into job.json is a valid version-4 Gemini record.
    ConceptSelectionRecord.model_validate(document)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"allow_cloud": False}, CLOUD_NOT_ALLOWED),
        ({"sha": "f" * 64}, JOB_NOT_REGISTERED),
    ],
)
def test_a_refused_admission_reaches_no_key_client_pool_or_row(
    project_tmp: Path, kwargs: dict[str, Any], code: str
) -> None:
    rig = make_rig(project_tmp, response(SELECT_TEXT))
    stage = stage_on(rig)

    selection, record = asyncio.run(run(stage, **kwargs))

    assert selection.picks == {} and record.refusal == code
    assert rig.builds == [] and rig.calls == [] and rig.states() == []


def test_admission_and_the_call_run_in_one_task(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response(SELECT_TEXT))
    stage = stage_on(rig)
    seen: list[tuple[str, asyncio.Task[Any] | None]] = []
    admit, complete = rig.provider.admission_refusal, rig.provider.complete

    def admit_spy(**kwargs: Any) -> Any:
        seen.append(("admission_refusal", asyncio.current_task()))
        return admit(**kwargs)

    async def complete_spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(("complete", asyncio.current_task()))
        return await complete(*args, **kwargs)

    rig.provider.admission_refusal = admit_spy  # type: ignore[method-assign]
    rig.provider.complete = complete_spy  # type: ignore[method-assign]

    asyncio.run(run(stage))

    assert [name for name, _ in seen] == ["admission_refusal", "complete"]
    assert seen[0][1] is not None and seen[0][1] is seen[1][1]


def request() -> ProviderRequest:
    return ProviderRequest(
        call_id="gemini-vlm:0",
        prompt_revision="rev-1",
        system_text="system",
        user_text="pick one",
        schema={
            "type": "object",
            "properties": {"pick": {"type": "string"}},
            "required": ["pick"],
            "additionalProperties": False,
        },
        images=(),
    )


async def complete_in(provider: GeminiVlmProvider) -> Any:
    return await provider.complete(
        request(),
        lambda payload: payload,
        job_id="job-0",
        deadline=asyncio.get_running_loop().time() + 20.0,
        role_cap=None,
        seen=ReplyCapture(),
    )


def test_complete_without_an_admission_in_its_task_is_refused(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response('{"pick": "a"}'))

    async def scenario() -> None:
        # A child created BEFORE the admission copies a context that holds no binding; one in a
        # fresh context never saw it either. Neither may ride on the parent's admission.
        before = asyncio.create_task(complete_in(rig.provider))
        isolated = asyncio.create_task(complete_in(rig.provider), context=contextvars.Context())
        assert (
            rig.provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(0))
            is None
        )
        for task in (before, isolated):
            with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
                await task

    asyncio.run(scenario())

    assert rig.builds == [] and rig.calls == [] and rig.states() == []


def test_a_failed_admission_drops_the_binding_of_the_task(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response('{"pick": "a"}'))

    async def scenario() -> None:
        assert (
            rig.provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(0))
            is None
        )
        assert (
            rig.provider.admission_refusal(allow_cloud=False, original_prompt_sha256=job_digest(0))
            == CLOUD_NOT_ALLOWED
        )
        with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
            await complete_in(rig.provider)

    asyncio.run(scenario())

    assert rig.calls == []


@pytest.mark.parametrize(
    ("behaviour", "outcome"),
    [
        (httpx.ReadTimeout("slow"), PROVIDER_TIMEOUT),
        (RuntimeError("boom"), PROVIDER_ERROR),
    ],
)
def test_a_provider_failure_wears_a_neutral_code_never_a_claude_one(
    project_tmp: Path, behaviour: BaseException, outcome: str
) -> None:
    rig = make_rig(project_tmp, behaviour)
    stage = stage_on(rig)

    selection, record = asyncio.run(run(stage))

    row = record.as_record()["keywords"][0]
    assert selection.picks == {}
    assert row["outcome"] == outcome and not row["outcome"].startswith("claude_")
    assert record.as_record()["calls_ok"] == 0


def test_an_unverified_model_version_gives_no_pick(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response(SELECT_TEXT, model_version=MODEL + "-other"))
    stage = stage_on(rig)

    selection, record = asyncio.run(run(stage))

    assert selection.picks == {}
    assert record.as_record()["keywords"][0]["outcome"] == MODEL_UNVERIFIED


def test_a_job_id_reused_under_another_registered_job_is_not_admitted(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response(SELECT_TEXT))
    stage = stage_on(rig)

    async def scenario() -> tuple[Any, Any]:
        await run(stage, job=0)
        return await run(stage, job=1)

    selection, record = asyncio.run(scenario())

    # The stage sees the first job's rows under the reused id and treats it as resumed or refuses
    # it; either way no second call is made and no pick is produced.
    assert selection.picks == {}
    assert rig.states() == ["succeeded"]
    assert record.as_record()["keywords"][0]["outcome"] != PICKED
