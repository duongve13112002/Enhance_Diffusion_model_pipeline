"""GEN-PIPELINE orchestrator: state machine, caps, deadlines, cancel, concurrency.

Pre-mortem map (``tasks/archive/closed-20261231/R3_GEN_PIPELINE_PREMORTEM.md`` and the Gemini
supplement; the catalogue ID is in each test name or docstring). Everything here runs on labelled
doubles (``generation_pipeline_doubles``); nothing is live inference.

Fail-closed invariant under test: ``completed`` is written by exactly one function and only
for a verified pass with an empty cap set; every other path ends in an allowlisted non-pass.
"""

from __future__ import annotations

import ast
import inspect
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.generation_pipeline as pipeline_module
from image_correction.generation_jobs import TERMINAL_STATES, GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
)
from tests.unit.generation_acceptance_doubles import (
    MISSING,
    PROMPT_TAGS,
    ScriptedTransport,
)
from tests.unit.generation_pipeline_doubles import (
    ScriptedStages,
    make_service,
    pipeline_settings,
)

ACTOR = "actor-1"


@pytest.mark.parametrize("images", [{}, {"bound-blob": b"malformed bytes"}])
def test_reference_items_malformed_or_missing_bytes_typed_refusal(images: dict[str, bytes]) -> None:
    from tests.unit.edit_model_check_support import ledger_for

    ledger = ledger_for("cat", [("cat", "entity")])
    # Labelled boundary double for an assigned reference whose stored bytes disappeared.
    bundle: Any = SimpleNamespace(
        keywords=(
            SimpleNamespace(
                keyword_id="keyword",
                source="original",
                ledger_requirement_id=ledger.requirements[0].id,
            ),
        ),
        references=(SimpleNamespace(blob_id="bound-blob", keyword_ids=("keyword",)),),
    )
    with pytest.raises(pipeline_module.StageFailureError, match="reference_evidence_invalid"):
        pipeline_module.reference_items(bundle, images, ledger, max_image_pixels=1024)


async def run_job(
    service: Any, *, prompt: str = PROMPT_TAGS, key: str = "key-1", **fields: Any
) -> Any:
    job, created = await service.submit(
        actor_id=ACTOR,
        idempotency_key=key,
        submission=GenerationSubmission(prompt=prompt, **fields),
    )
    assert created
    await service.wait_idle()
    return await service.get(ACTOR, job.job_id)


@pytest.mark.asyncio
async def test_clean_candidates_complete_with_a_pass_proof(tmp_path: Path) -> None:
    service, stages, _store = make_service(tmp_path)
    job = await run_job(service, n=2)
    assert job.state is GenerationJobState.COMPLETED
    assert job.reason_code == "all_automated_checks_passed"
    record = job.record
    assert record["result"]["passed"] is True and record["pass_proof"]
    assert record["caps"] == [] and record["generation"]["produced"] == 2
    assert record["escalation_job_id"] == job.job_id
    assert stages.names()[0] == "plan" and stages.released == [job.job_id]
    await service.aclose()


def _completed_writers(source: str) -> list[str]:
    """Names of the functions in ``source`` that mention ``GenerationJobState.COMPLETED``."""

    tree = ast.parse(source)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for child in ast.walk(node):
                if (
                    isinstance(child, ast.Attribute)
                    and child.attr == "COMPLETED"
                    and isinstance(child.value, ast.Name)
                    and child.value.id == "GenerationJobState"
                ):
                    found.append(node.name)
    return sorted(set(found))


def test_exactly_one_function_names_the_pass_state() -> None:
    """The pre-mortem invariant: a single writer of ``completed`` (pinned by the AST)."""

    assert _completed_writers(inspect.getsource(pipeline_module)) == ["_terminal_for_verdict"]


def _states(values: Iterable[GenerationJobState]) -> set[str]:
    return {item.value for item in values}


def test_terminal_set_is_the_closed_allowlist() -> None:
    assert _states(TERMINAL_STATES) == {
        "completed",
        "completed_unverified",
        "needs_review",
        "not_completed",
        "failed",
        "cancelled",
        "timed_out",
    }


@pytest.mark.asyncio
async def test_a_mandatory_miss_is_not_completed_never_a_pass(tmp_path: Path) -> None:
    stages = ScriptedStages(pipeline_settings(), transport=ScriptedTransport({"r0": MISSING}))
    service, _, _ = make_service(tmp_path, stages)
    job = await run_job(service)
    assert job.state is GenerationJobState.NOT_COMPLETED
    assert job.record["result"]["passed"] is False
    await service.aclose()


@pytest.mark.asyncio
async def test_pipeline_disabled_refuses_before_any_stage(tmp_path: Path) -> None:
    settings = pipeline_settings().model_copy(update={"enabled": False})
    service, stages, store = make_service(tmp_path, settings=settings)
    with pytest.raises(GenerationPipelineError) as raised:
        await service.submit(
            actor_id=ACTOR, idempotency_key="k", submission=GenerationSubmission(PROMPT_TAGS)
        )
    assert (raised.value.code, raised.value.status) == ("generation_pipeline_disabled", 503)
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    ("fields", "code", "status"),
    [
        ({"n": 10_001}, "n_exceeds_request_parser_bound", 400),
        ({"n": 0}, "inference_setting_out_of_bounds", 400),
        ({"generator_id": "nope"}, "generator_unknown", 400),
        ({"generator_id": "qwen-image-2.1"}, "generator_disabled", 503),
        ({"seed": -1}, "seed_invalid", 400),
        ({"enhanced_prompt": "a horse"}, "enhanced_prompt_refused_mode_off", 400),
    ],
)
@pytest.mark.asyncio
async def test_ft21_admission_refusals_create_no_job_and_call_no_stage(
    tmp_path: Path, fields: dict[str, Any], code: str, status: int
) -> None:
    service, stages, store = make_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as raised:
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="k",
            submission=GenerationSubmission(PROMPT_TAGS, **fields),
        )
    assert (raised.value.code, raised.value.status) == (code, status)
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.parametrize(
    "prompt", ["entity:cat" + chr(0), "entity:" + chr(0xD800) + "cat", "   ", "\n\t", ""]
)
@pytest.mark.asyncio
async def test_un02_a_nul_lone_surrogate_or_blank_prompt_is_refused(
    tmp_path: Path, prompt: str
) -> None:
    service, stages, store = make_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as raised:
        await service.submit(
            actor_id=ACTOR, idempotency_key="k", submission=GenerationSubmission(prompt)
        )
    assert (raised.value.code, raised.value.status) == ("prompt_invalid", 400)
    assert stages.events == [] and store.count_open() == 0
    await service.aclose()


@pytest.mark.asyncio
async def test_un01_the_request_hash_is_over_the_exact_bytes_nfc_and_nfd_are_two_requests(
    tmp_path: Path,
) -> None:
    nfc = unicodedata.normalize("NFC", "entity:con mèo")
    nfd = unicodedata.normalize("NFD", "entity:con mèo")
    assert nfc != nfd
    service, _, _ = make_service(tmp_path)
    first, created_first = await service.submit(
        actor_id=ACTOR, idempotency_key="same", submission=GenerationSubmission(nfc)
    )
    with pytest.raises(GenerationPipelineError) as reused:
        await service.submit(
            actor_id=ACTOR, idempotency_key="same", submission=GenerationSubmission(nfd)
        )
    assert created_first and (reused.value.code, reused.value.status) == (
        "idempotency_key_reused",
        409,
    )
    second, created_second = await service.submit(
        actor_id=ACTOR, idempotency_key="other", submission=GenerationSubmission(nfd)
    )
    assert created_second and second.job_id != first.job_id
    assert second.request_sha256 != first.request_sha256
    await service.wait_idle()
    await service.aclose()
