"""Labelled CPU doubles of the untrusted-ledger rewrite path (decision 1071); no live evidence."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from image_correction.config import runtime_settings_identity_payload
from image_correction.generation_pipeline import PlanOutcome
from image_correction.prompt_enhancement import REWRITE_STAGE, SAME_INTENT_STAGE
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus
from tests.support.model_text import reading_job
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import ScriptedStages, make_service, pipeline_settings
from tests.unit.test_generation_enhancement import IDS
from tests.unit.test_generation_pipeline_failures import finished
from tests.unit.test_generation_pipeline_runtime import (
    PROMPT_TAGS,
    context,
    references_and_images,
    stages,
    tags_plan,
)
from tests.unit.test_generation_untrusted_keywords import (
    PHO,
    judge_replying,
    real_ledger_for,
    untrusted_pipeline,
)
from tests.unit.test_prompt_enhancement_modes import Harness, rewrite

REWRITE = "A studio photo of one cat wearing one hat, soft light"
# The 4x4 image of the default ``pho-1`` reference as fixed bytes: the job digest covers it, and an
# encoder's deflate output differs between Pillow builds.
REFERENCE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000004000000040802000000269309290000001349444154"
    "789c632ce6f566800126380b2f070028d200d36159a6bf0000000049454e44ae426082"
)
CHECK = {
    "enabled": True,
    "max_calls_per_job": 1,
    "timeout_seconds": 5.0,
    "max_output_tokens": 256,
    "max_reason_characters": 240,
    "max_rejected_candidate_characters": 1200,
}


def digest(value: object) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def judge_reply(
    verdict: Any = "same", **changes: Any
) -> Callable[[dict[str, Any]], SimpleNamespace]:
    """A scripted same-intent judge; ``changes`` break one part of its reply."""

    def answer(kwargs: dict[str, Any]) -> SimpleNamespace:
        request = json.loads(kwargs["user_text"])
        content = changes.get(
            "content",
            json.dumps(
                {
                    "request_sha256": changes.get("binding", request["request_sha256"]),
                    "verdict": verdict,
                    "reason": "scripted judge",
                }
            ),
        )
        return SimpleNamespace(
            content=content,
            sha256=changes.get("sha256", hashlib.sha256(content.encode()).hexdigest()),
            model_identity=changes.get("model", "qwen35-2b"),
        )

    return answer


def untrusted_ledger(verdict: CoverageVerdict = CoverageVerdict.NEEDS_REVIEW) -> Any:
    """A well-formed ledger of ``PROMPT_TAGS`` whose only defect is its coverage verdict."""

    return tags_plan().ledger.model_copy(update={"coverage_verdict": verdict})


def incomplete_ledger() -> Any:
    return tags_plan().ledger.model_copy(
        update={
            "status": LedgerStatus.NEEDS_REVIEW,
            "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
        }
    )


def plan_for(ledger: Any) -> PlanOutcome:
    return PlanOutcome(ledger, None, "qwen", "qwen-planner")


def harness(
    judge: Any = None,
    *,
    candidate: str = REWRITE,
    enhancement: dict[str, Any] | None = None,
    same_intent: dict[str, Any] | None = CHECK,
    attesting: tuple[str, ...] = ("local",),
    **settings: Any,
) -> Harness:
    """The real enhancer over a scripted client; ``enhancement`` updates the generation block."""

    profile = pipeline_settings()
    script = {
        REWRITE_STAGE: [rewrite(candidate)],
        SAME_INTENT_STAGE: [judge_reply() if judge is None else judge],
    }
    if same_intent is not None:
        settings["same_intent"] = same_intent
    return Harness(
        script,
        generation=profile.enhancement.model_copy(update={"mode": "vlm", **(enhancement or {})}),
        attesting_providers=attesting,
        **settings,
    )


async def prepared(built_harness: Harness, ledger: Any, *, references: int = 0) -> Any:
    """The real runtime prompt stage over the real enhancer."""

    built, _, _ = stages(enhancer=built_harness.enhancer)
    records, images = references_and_images(references) if references else ((), {})
    with reading_job(PROMPT_TAGS):
        return await built.prepare_prompt(context(), plan_for(ledger), records, images)


def outcome_document(outcome: Any) -> dict[str, Any]:
    lineage = {key: value for key, value in outcome.lineage.items() if key != "timing"}
    return {
        "generator_prompt": outcome.generator_prompt,
        "enhanced_prompt": outcome.enhanced_prompt,
        "send_references": outcome.send_references,
        "cap_reasons": list(outcome.cap_reasons),
        "enhancer_saw": list(outcome.enhancer_saw),
        "lineage": lineage,
    }


def job_document(job: Any, scripted: ScriptedStages) -> dict[str, Any]:
    call, prompt, sent = scripted.calls["generate_args"][0]
    return {
        "state": job.state.value,
        "reason": job.reason_code,
        "caps": job.record["caps"],
        "prompt": job.record["prompt"],
        "names": scripted.names(),
        "generator_prompt": prompt,
        "sent": [hashlib.sha256(item).hexdigest() for item in sent],
        "call": [call.seed is not None, call.n],
        "accepted_references": len(scripted.calls["accept_args"][0]["references"]),
    }


async def today_witnesses(
    tmp_path: Path, enhancement: dict[str, Any] | None = None
) -> dict[str, dict[str, Any]]:
    """Today's enhancer results and job records; ``enhancement`` adds settings."""

    out: dict[str, dict[str, Any]] = {}
    changes = enhancement or {}
    # Decision 1090: the recorded digests predate the V04 templates, so these witnesses select V02.
    enhancer_changes = {"prompt_ids": dict(IDS), **changes}
    for name, ledger, judged in (
        ("enhancer_trusted_same_intent", tags_plan().ledger, True),
        ("enhancer_trusted_ledger_check", tags_plan().ledger, False),
        ("enhancer_untrusted", untrusted_ledger(), True),
        ("enhancer_incomplete", incomplete_ledger(), True),
        ("enhancer_foreign", real_ledger_for(PHO, PHO), True),
    ):
        script = harness(enhancement=enhancer_changes, same_intent=CHECK if judged else None)
        if not judged:
            script.script["prompt_enhancement_ledger"] = ['{"not": "a ledger"}']
        outcome = await prepared(script, ledger, references=2)
        document = outcome_document(outcome)
        document["calls"] = [
            {key: value for key, value in call.items() if key not in {"timeout_seconds", "images"}}
            for call in script.calls
        ]
        out[name] = document

    settings = pipeline_settings()
    if changes:
        settings = settings.model_copy(
            update={"enhancement": settings.enhancement.model_copy(update=changes)}
        )
    for name, ledger in (
        ("job_untrusted_plain", untrusted_ledger()),
        ("job_trusted_plain", tags_plan().ledger),
    ):
        scripted = ScriptedStages(settings)
        scripted.plan_override = plan_for(ledger)
        service = make_service(tmp_path / name, scripted, settings=settings)[0]
        job = await finished(service, prompt=PROMPT_TAGS, n=1, seed=7)
        out[name] = job_document(job, scripted)
        await service.aclose()
    service, scripted, _, _ = untrusted_pipeline(
        tmp_path / "references",
        PHO,
        judge=judge_replying("affirmed"),
        refs={"segment-1": [Ref("pho-1", raw=0.9, data=REFERENCE_PNG)]},
    )
    job = await finished(service, prompt=PHO, n=1, seed=7)
    out["job_untrusted_references"] = job_document(job, scripted)
    await service.aclose()
    return out


def identity_digest_of(settings: Any) -> str:
    return digest(copy.deepcopy(runtime_settings_identity_payload(settings)))
