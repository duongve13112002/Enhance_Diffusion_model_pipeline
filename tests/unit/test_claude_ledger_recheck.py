"""Decision 547 (2A): the Claude recheck of an untrusted candidate ledger.

CPU only. The local enhancer lease and the Claude Messages client are labelled in-process
doubles; no network, credential file or provider call happens, and nothing here is live
evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, UniqueKeySafeLoader
from image_correction.prompt_enhancement import (
    _ATTEMPT_KEYS as ATTEMPT_KEYS,
)
from image_correction.prompt_enhancement import (
    LEDGER_RECHECK_STAGE,
    LEDGER_STAGE,
    REWRITE_STAGE,
    EnhancementResult,
    PromptEnhancer,
)
from image_correction.qwen_client import QwenClientError
from tests.support.model_text import clear_reader, reading_job
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import (
    BUDGET,
    LocalEnhancerDouble,
    controller_for,
    escalation_settings,
    merged,
    outcomes,
    reserve,
    settle,
)
from tests.unit.test_generation_enhancement import (
    ROOT,
    attachment,
    dev_payload,
    generation_settings,
)
from tests.unit.test_prompt_enhancement_modes import (
    EQUIVALENT,
    FOX_ITEMS,
    GENERATOR_LIMIT,
    LIMITS,
    ORIGINAL,
    GeneratorTokenizerDouble,
    enhancement_settings,
    reply,
    rewrite,
    trusted_ledger,
)

# The local model leaves "twilight" out and says so: since A2 (cbebd5be) coverage is the model's own
# ``coverage_complete`` claim, never inferred from uncovered words, so the incomplete reply is the
# one that makes the candidate ledger untrusted. The same quotes under a complete claim would bind.
UNCOVERED_ITEMS = (("entity", "fox"), ("attribute", "a red fox"), ("negative", "no hat"))
JOB = "job-recheck"


def incomplete_reply(items: tuple[tuple[str, str], ...]) -> str:
    """A model reply that states ``coverage_complete: false`` (atomic items, bound quotes)."""

    body = json.loads(reply(items))
    body["coverage_complete"] = False
    return json.dumps(body)


def build_enhancer(
    controller: Any,
    local: LocalEnhancerDouble,
    role: dict[str, Any] | None = None,
    **updates: Any,
) -> PromptEnhancer:
    return PromptEnhancer(
        enhancement_settings(**({"mode": "off"} | (role or {}))),
        client_context=local.context(),
        call_identity={
            "descriptor": {
                "provider_id": "qwen-requirement-planner",
                "model_id": "qwen35-2b",
                "runtime_revision": "r" * 40,
            }
        },
        project_root=ROOT,
        limits=LIMITS,
        cleanup_timeout_seconds=1.0,
        escalation=controller,
        generation=generation_settings(**({"claude_ledger_recheck": True} | updates)),
        model_text_reader=clear_reader(),
    )


async def run(
    enhancer: PromptEnhancer, *, references: tuple[Any, ...] = (), **kwargs: Any
) -> EnhancementResult:
    with reading_job(ORIGINAL):
        return await enhancer.enhance(
            ORIGINAL,
            ledger=trusted_ledger(ORIGINAL),
            budget=GeneratorTokenizerDouble(),
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="enh-1",
            escalation_job_id=JOB,
            generator_family="flux2",
            references=references,
            **kwargs,
        )


def untrusted_local() -> LocalEnhancerDouble:
    return LocalEnhancerDouble(
        {REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [incomplete_reply(UNCOVERED_ITEMS)]}
    )


@pytest.mark.asyncio
async def test_an_untrusted_local_ledger_is_rechecked_once_by_claude_and_accepted(
    tmp_path: Path,
) -> None:
    controller, store, factory = controller_for(tmp_path, message(reply(FOX_ITEMS)))
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt == EQUIVALENT
    assert local.calls == [REWRITE_STAGE, LEDGER_STAGE]  # the rewrite stays the local role's
    assert len(factory.calls) == 1 and len(factory.client.calls) == 1
    lineage = result.lineage
    recheck = lineage["claude_ledger_recheck"]
    assert (recheck["kind"], recheck["trigger"], recheck["status"]) == (
        "candidate_ledger",
        "per_request",
        "accepted",
    )
    assert recheck["local_reason"] == "candidate_ledger_untrusted"
    assert recheck["provider_id"] == "claude" and recheck["model_id"] == "claude-haiku-5-5"
    assert recheck["candidate_ledger_sha256"] == lineage["candidate_ledger_sha256"]
    assert recheck["local_candidate_ledger_sha256"] != recheck["candidate_ledger_sha256"]
    assert lineage["verified"] is True and lineage["enhancement_status"] == "accepted"
    # The local refusal's class does not outlive the Claude ledger that settled the question.
    assert "rejection_class" not in lineage
    # A recheck is not a rewrite escalation: no escalation label, no local outcome record.
    assert "escalation" not in lineage and outcomes(store) == []
    # The run's own Claude budget and ledger count the one call.
    assert store.escalation_counts(JOB)["successful_24h"] == 1


@pytest.mark.asyncio
async def test_the_claude_ledger_call_uses_its_own_stage_and_carries_no_image(
    tmp_path: Path,
) -> None:
    controller, _, factory = controller_for(tmp_path, message(reply(FOX_ITEMS)))
    local = untrusted_local()
    refs = (attachment(1), attachment(2))
    result = await run(build_enhancer(controller, local), references=refs)
    assert result.enhanced_prompt == EQUIVALENT
    sent = factory.client.calls[0]
    assert LEDGER_RECHECK_STAGE != LEDGER_STAGE
    assert "image" not in str(sent["messages"]).lower().replace("images", "")
    assert result.lineage["reference_images"] and len(factory.client.calls) == 1


@pytest.mark.asyncio
async def test_the_claude_rewrite_never_runs_under_the_recheck_switch(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path)
    local = LocalEnhancerDouble({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "refused_service_unavailable"
    assert factory.calls == [] and outcomes(store) == []
    assert "escalation" not in result.lineage and "claude_ledger_recheck" not in result.lineage


@pytest.mark.asyncio
async def test_a_window_routed_job_does_not_send_the_rewrite_to_claude_either(
    tmp_path: Path,
) -> None:
    controller, store, factory = controller_for(tmp_path)
    for index in range(10):
        store.record_local_outcome(f"w{index}", "prompt_enhancement", index < 6)
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert local.calls == [REWRITE_STAGE, LEDGER_STAGE]
    assert "escalation" not in result.lineage
    # The one Claude call that may happen is the ledger recheck, and its script is empty here.
    assert result.lineage["claude_ledger_recheck"]["kind"] == "candidate_ledger"
    assert len(factory.client.calls) <= 1


@pytest.mark.asyncio
async def test_with_the_switch_off_an_untrusted_ledger_escalates_as_before(
    tmp_path: Path,
) -> None:
    controller, _, _ = controller_for(
        tmp_path, message(rewrite(EQUIVALENT)), message(reply(FOX_ITEMS))
    )
    local = untrusted_local()
    enhancer = build_enhancer(controller, local, claude_ledger_recheck=False)
    result = await run(enhancer)
    assert result.enhanced_prompt == EQUIVALENT
    assert "claude_ledger_recheck" not in result.lineage
    assert result.lineage["escalation"]["trigger"] == "per_request"


@pytest.mark.asyncio
async def test_a_claude_ledger_that_is_also_untrusted_keeps_the_local_refusal(
    tmp_path: Path,
) -> None:
    controller, store, factory = controller_for(
        tmp_path, message(incomplete_reply(UNCOVERED_ITEMS))
    )
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    assert result.lineage["verified"] is False
    recheck = result.lineage["claude_ledger_recheck"]
    assert (recheck["status"], recheck["reason"]) == ("rejected", "candidate_ledger_untrusted")
    assert len(factory.client.calls) == 1 and outcomes(store) == []


@pytest.mark.asyncio
async def test_a_claude_ledger_with_a_non_atomic_item_keeps_the_local_refusal(
    tmp_path: Path,
) -> None:
    # A2 refusal: an item the model does not declare atomic never yields a trusted ledger, so the
    # Claude answer cannot lift the local refusal even when every quote binds.
    body = json.loads(reply(FOX_ITEMS))
    body["requirements"][1]["atomic"] = False
    controller, store, factory = controller_for(tmp_path, message(json.dumps(body)))
    result = await run(build_enhancer(controller, untrusted_local()))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    recheck = result.lineage["claude_ledger_recheck"]
    assert (recheck["status"], recheck["reason"]) == ("rejected", "candidate_ledger_untrusted")
    assert len(factory.client.calls) == 1 and outcomes(store) == []


@pytest.mark.asyncio
async def test_a_local_refusal_other_than_untrusted_makes_no_claude_call(tmp_path: Path) -> None:
    controller, store, factory = controller_for(tmp_path, message(reply(FOX_ITEMS)))
    # The local ledger covers everything but retypes the negation: a real rejection, not an
    # untrusted one, so Claude must not be asked and cannot override it.
    dropped = (
        ("entity", "fox"),
        ("attribute", "a red fox"),
        ("attribute", "no hat"),
        ("global", "twilight"),
    )
    local = LocalEnhancerDouble(
        {REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(dropped)]}
    )
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] != "candidate_ledger_untrusted"
    assert result.lineage["reason"] != "ledger_additive_verified"
    assert result.lineage["verified"] is False
    assert factory.calls == [] and factory.client.calls == []
    assert "claude_ledger_recheck" not in result.lineage
    assert store.escalation_counts(JOB)["successful_24h"] == 0


@pytest.mark.asyncio
async def test_a_claude_ledger_that_shows_a_real_difference_rejects_with_its_own_reason(
    tmp_path: Path,
) -> None:
    # "no hat" is covered but no longer a negation: the equivalence check finds the change.
    dropped_negation = (
        ("entity", "fox"),
        ("attribute", "a red fox"),
        ("attribute", "no hat"),
        ("global", "twilight"),
    )
    controller, _, _ = controller_for(tmp_path, message(reply(dropped_negation)))
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    recheck = result.lineage["claude_ledger_recheck"]
    assert recheck["status"] == "rejected"
    assert result.lineage["reason"] == recheck["reason"] != "candidate_ledger_untrusted"


@pytest.mark.asyncio
async def test_an_unusable_claude_reply_falls_back_exactly_as_the_local_refusal(
    tmp_path: Path,
) -> None:
    controller, _, factory = controller_for(tmp_path, message("not json"))
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    assert result.lineage["verified"] is False
    recheck = result.lineage["claude_ledger_recheck"]
    assert recheck["status"] == "failed" and recheck["reason"]
    assert len(factory.client.calls) >= 1


@pytest.mark.asyncio
async def test_a_failed_recheck_restores_the_local_attempts_lineage_fields(tmp_path: Path) -> None:
    # The Claude attempt's per-attempt fields must not replace the local refusal's: here the
    # Claude ledger is equivalent, so its digest is recorded before the composer raises, and the
    # final lineage must still equal the one of a run whose switch could not reach Claude.
    def broken_compose(_: str) -> str:
        raise ValueError("composer failed")

    baseline = await run(build_enhancer(None, untrusted_local()))
    controller, _, _ = controller_for(tmp_path, message(reply(FOX_ITEMS)))
    result = await run(build_enhancer(controller, untrusted_local()), compose=broken_compose)
    recheck = result.lineage["claude_ledger_recheck"]
    assert recheck["status"] == "failed" and recheck["reason"] == "invalid_output"
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    kept = {key: result.lineage.get(key) for key in ATTEMPT_KEYS}
    assert kept == {key: baseline.lineage.get(key) for key in ATTEMPT_KEYS}
    assert kept["candidate_ledger_sha256"] == recheck["local_candidate_ledger_sha256"]


@pytest.mark.asyncio
async def test_an_exhausted_claude_budget_makes_no_call_and_keeps_the_refusal(
    tmp_path: Path,
) -> None:
    controller, store, factory = controller_for(
        tmp_path, configured=escalation_settings(roles=("prompt_enhancement",))
    )
    # Spend the per-job cap first so the recheck is refused by the run's own budget.
    assert BUDGET.max_calls_per_job is not None
    for index in range(BUDGET.max_calls_per_job):
        settle(store, reserve(store, f"spent-{index}", JOB, "prompt_enhancement"), "succeeded")
    local = untrusted_local()
    result = await run(build_enhancer(controller, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    assert result.lineage["claude_ledger_recheck"]["status"] == "failed"
    assert factory.client.calls == []


@pytest.mark.asyncio
async def test_a_claude_call_past_the_enhancer_window_keeps_the_refusal(tmp_path: Path) -> None:
    # The window is the profile's own vlm.enhancement.timeout_seconds, not a source constant.
    controller, _, _ = controller_for(tmp_path, 30.0)  # a scripted Claude call that never returns
    local = untrusted_local()
    role = {"timeout_seconds": 0.4, "call_timeout_seconds": 0.1}
    result = await run(build_enhancer(controller, local, role))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    recheck = result.lineage["claude_ledger_recheck"]
    assert recheck["status"] == "failed"
    assert recheck["reason"] in {"timeout", "claude_deadline_exceeded"}


@pytest.mark.asyncio
async def test_a_merged_candidate_is_not_rechecked(tmp_path: Path) -> None:
    controller, _, factory = controller_for(tmp_path)
    local = untrusted_local()
    result = await run(
        build_enhancer(controller, local),
        merged_candidate=EQUIVALENT,
        merged_image_references=(),
    )
    assert result.lineage["claude_ledger_recheck"] == {
        "status": "not_applicable",
        "reason": "merged_candidate",
    }
    assert factory.calls == [] and local.calls == []


@pytest.mark.asyncio
async def test_a_hand_built_enhancer_without_claude_records_the_switch_as_unavailable() -> None:
    local = untrusted_local()
    result = await run(build_enhancer(None, local))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "candidate_ledger_untrusted"
    assert result.lineage["claude_ledger_recheck"] == {
        "status": "unavailable",
        "reason": "claude_escalation_not_composed",
    }


# Configuration rows: override, refusals and the committed profiles.


def enabled(**updates: Any) -> dict[str, Any]:
    raw = dev_payload()
    raw["generation_pipeline"]["enhancement"].update(
        {"mode": "vlm", "claude_ledger_recheck": True} | updates
    )
    return raw


def with_claude(
    raw: dict[str, Any],
    *,
    allow_cloud: bool = True,
    role_enabled: bool = True,
) -> dict[str, Any]:
    """The profile merged with the Claude escalation overlay, with one prerequisite switchable."""

    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/claude-escalation.example.yaml").read_text(encoding="utf-8")
    )
    merged_raw = merged(raw, overlay)
    # The Claude window adds to the enhancement stage's own time budget (625 s for the overlay).
    merged_raw["generation_pipeline"]["deadlines"]["enhancement_seconds"] = 700
    merged_raw["policy"]["allow_cloud"] = allow_cloud
    merged_raw["claude"]["escalation"]["roles"]["prompt_enhancement"]["enabled"] = role_enabled
    return merged_raw


def test_the_switch_is_a_boolean_and_needs_claude_cloud_and_the_role() -> None:
    with pytest.raises(ValidationError, match="Input should be a valid boolean"):
        generation_settings(claude_ledger_recheck="yes")
    with pytest.raises(ValidationError, match="Input should be a valid boolean"):
        generation_settings(claude_ledger_recheck=1)
    accepted = RuntimeSettings.model_validate(with_claude(enabled()))
    assert accepted.generation_pipeline is not None
    assert accepted.generation_pipeline.enhancement.claude_ledger_recheck is True
    needs = "needs an enabled claude block, policy.allow_cloud and the claude.escalation"
    # An enabled Claude block without cloud policy is refused earlier, by its own rule.
    with pytest.raises(ValueError, match="Claude requires policy"):
        RuntimeSettings.model_validate(with_claude(enabled(), allow_cloud=False))
    with pytest.raises(ValueError, match=needs):
        RuntimeSettings.model_validate(with_claude(enabled(), role_enabled=False))
    with pytest.raises(ValueError, match=needs):
        RuntimeSettings.model_validate(enabled())  # no claude block at all
    with pytest.raises(ValueError, match="needs a mode that runs the ledger check"):
        RuntimeSettings.model_validate(with_claude(enabled(mode="caller_supplied")))


@pytest.mark.parametrize(
    "name",
    [
        "dev",
        "linux-h200",
        "qwen-image-2-1.example",
        "external-sglang-qwen-image-2-1.example",
        "evaluation/r3-gen-8gb.example",
        "evaluation/r3-gen-8gb-correction.example",
    ],
)
def test_every_committed_profile_keeps_the_recheck_switch_off(name: str) -> None:
    raw = yaml.load(
        (ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )
    assert raw["generation_pipeline"]["enhancement"]["claude_ledger_recheck"] is False
