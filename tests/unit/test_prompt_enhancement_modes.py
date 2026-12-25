"""R3-VLM-SELECT a2: R-187 ledger-extraction check and R-188 enhancement modes.

CPU contract tests: every VLM client, lease and generator transport is a labelled double.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unicodedata
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.contracts import ENHANCER_LEDGER_CALLS, ENHANCER_REWRITE_CALLS
from image_correction.image_generation import GenerationError, normalize_generation
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.prompt_enhancement import (
    LEDGER_STAGE,
    REWRITE_STAGE,
    EnhancementResult,
    LedgerExtractionLimits,
    PromptEnhancer,
    ledger_mismatch,
    original_ledger_refusal,
)
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_ledger import (
    _DEPENDENT_KINDS,
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
)
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_selection import PromptEnhancementSettings
from tests.support.model_text import clear_reader, fixture_reading_job
from tests.unit.test_image_generation import client_settings, generated
from tests.unit.test_image_generation import settings as generation_settings

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = "a red fox, no hat, twilight"
EQUIVALENT = "twilight, a red fox, no hat"
type FixtureItem = tuple[str, str] | tuple[str, str, int]

FOX_ITEMS = (
    ("entity", "fox"),
    ("attribute", "a red fox"),
    ("entity", "hat"),
    ("negative", "no hat", 2),
    ("global", "twilight"),
)
LEDGER_CALL_WAIT_SECONDS = 30
GENERATOR_LIMIT = 64
# Built from code points so the source stays free of ambiguous literal characters.
KELVIN_SIGN = chr(0x212A)
FULLWIDTH_CAT = "".join(chr(code) for code in (0xFF43, 0xFF41, 0xFF54))
LIMITS = LedgerExtractionLimits(
    max_response_bytes=65536,
    image_reference_max_quote_characters=64,
    wire_revision="v15",
)


class GeneratorTokenizerDouble:
    """Labelled generator tokenizer contract double; no tokenization qualification."""

    identity: ClassVar[dict[str, str]] = {"provider_id": "generator-double"}
    limit = GENERATOR_LIMIT

    def __init__(self, count: int = 4) -> None:
        self._count = count

    def count(self, prompt: str) -> int:
        return self._count


def _fixture_payload(
    items: Sequence[tuple[int, FixtureItem]],
    *,
    bindings: Mapping[int, tuple[int, ...]] | None,
    coverage_complete: bool,
    stage: str | None = None,
) -> dict[str, Any]:
    excluded_entities = {item[2] for _, item in items if len(item) == 3}
    visible_entities = tuple(
        index
        for index, (_, item) in enumerate(items)
        if item[0] == "entity" and index not in excluded_entities
    )
    requirements = []
    for index, (segment, item) in enumerate(items):
        kind, excerpt = item[:2]
        row = {"segment": segment, "kind": kind, "excerpt": excerpt, "atomic": True}
        if kind == "negative":
            assert len(item) == 3, "fixture exclusion needs an explicit entity index"
            row.update(depends_on=[item[2]], negative_target=item[2])
        elif RequirementKind(kind) in _DEPENDENT_KINDS:
            row.update(
                depends_on=visible_entities if bindings is None else bindings[index],
                negative_target="none",
            )
        requirements.append(row)
    return {
        "contract_version": "4",
        **({"stage": stage} if stage is not None else {}),
        "coverage_complete": coverage_complete,
        "non_visual": [],
        "requirements": requirements,
    }


def reply(
    items: tuple[FixtureItem, ...],
    *,
    bindings: Mapping[int, tuple[int, ...]] | None = None,
    coverage_complete: bool = True,
) -> str:
    """Labelled planner reply with optional gold bindings by requirement position."""
    return json.dumps(
        _fixture_payload(
            [(0, item) for item in items],
            bindings=bindings,
            coverage_complete=coverage_complete,
            stage="requirement_planning",
        )
    )


def trusted_ledger(
    text: str,
    items: tuple[FixtureItem, ...] = FOX_ITEMS,
    *,
    bindings: Mapping[int, tuple[int, ...]] | None = None,
) -> RequirementLedger:
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    return ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=envelope,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            json.loads(reply(items, bindings=bindings))
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
    )


def tags_ledger(
    text: str,
    *,
    kinds: Sequence[str] | None = None,
    bindings: Mapping[int, tuple[int, ...]] | None = None,
    negative_targets: Mapping[int, str] | None = None,
) -> RequirementLedger:
    """Labelled model answers by segment position, with entity-only answers by default."""
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )
    segments = segment_prompt(envelope)
    if kinds is None:
        kinds = ("entity",) * len(segments)
    items: list[tuple[int, FixtureItem]] = [
        (segment.index, (kind, segment.text)) for segment, kind in zip(segments, kinds, strict=True)
    ]
    for index, target in (negative_targets or {}).items():
        segment, (kind, excerpt) = items[index]
        items[index] = (segment, (kind, excerpt, len(items)))
        items.append((segment, ("entity", target)))
    payload = RequirementPlannerPayload.model_validate(
        _fixture_payload(
            items,
            bindings=bindings,
            coverage_complete=True,
        )
    )
    return ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="labelled-model-double",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )


def enhancement_settings(**updates: Any) -> PromptEnhancementSettings:
    raw = {
        "mode": "vlm",
        "verify_caller_supplied": False,
        "provider_id": "local",
        "gemini_max_calls_per_job": None,
        "same_intent": {
            "enabled": False,
            "max_calls_per_job": 1,
            "timeout_seconds": 30.0,
            "max_output_tokens": 256,
        },
        "rewrite_check_order": "reader_first",
        "calls_per_request": 1,
        "verification_calls_per_request": 1,
        "call_timeout_seconds": 30.0,
        "timeout_seconds": 60.0,
        "max_output_tokens": 2048,
    }
    return PromptEnhancementSettings.model_validate(raw | updates)


class Harness:
    """A scripted enhancer lease: replies per stage, with every observable recorded."""

    def __init__(
        self,
        script: dict[str, list[Any]] | None = None,
        *,
        enter_error: BaseException | None = None,
        exit_error: BaseException | None = None,
        cleanup_seconds: float = 1.0,
        attesting_providers: tuple[str, ...] = (),
        generation: Any = None,
        prompt_text_record: Any = None,
        **settings: Any,
    ) -> None:
        self.script = {key: list(value) for key, value in (script or {}).items()}
        self.calls: list[dict[str, Any]] = []
        self.entered = 0
        self.closed = 0
        self.deadlines: list[tuple[float, float]] = []
        self.hold: asyncio.Event | None = None
        self.ledger_call_started = asyncio.Event()
        harness = self

        class ClientDouble:
            async def request_inline_completion(self, **kwargs: Any) -> Any:
                harness.calls.append(kwargs)
                if kwargs["stage"] == LEDGER_STAGE:
                    harness.ledger_call_started.set()
                    if harness.hold is not None:
                        await harness.hold.wait()
                step = harness.script[kwargs["stage"]].pop(0)
                if isinstance(step, tuple):
                    await asyncio.sleep(step[0])
                    step = step[1]
                if isinstance(step, BaseException):
                    raise step
                if callable(step):
                    return step(kwargs)
                return SimpleNamespace(
                    content=step,
                    sha256=hashlib.sha256(step.encode()).hexdigest(),
                    model_identity="qwen35-2b",
                )

        @asynccontextmanager
        async def context(shutdown_deadline: float, work_deadline: float) -> AsyncIterator[Any]:
            if enter_error is not None:
                raise enter_error
            harness.entered += 1
            harness.deadlines.append((shutdown_deadline, work_deadline))
            try:
                yield ClientDouble()
            finally:
                harness.closed += 1
                if exit_error is not None:
                    raise exit_error

        self.enhancer = PromptEnhancer(
            enhancement_settings(**settings),
            client_context=context,
            call_identity={
                "descriptor": {
                    "provider_id": "qwen-requirement-planner",
                    "model_id": "qwen35-2b",
                    "runtime_revision": "r" * 40,
                }
            },
            project_root=ROOT,
            limits=LIMITS,
            cleanup_timeout_seconds=cleanup_seconds,
            model_text_reader=clear_reader(),
            attesting_providers=attesting_providers,
            generation=generation,
            prompt_text_record=prompt_text_record,
        )

    @fixture_reading_job
    async def run(
        self,
        original: str = ORIGINAL,
        *,
        supplied: str | None = None,
        ledger: RequirementLedger | str | None = "default",
        budget: Any = "default",
    ) -> EnhancementResult:
        resolved_ledger = trusted_ledger(original) if ledger == "default" else ledger
        return await self.enhancer.enhance(
            original,
            supplied=supplied,
            ledger=resolved_ledger,  # type: ignore[arg-type]
            budget=GeneratorTokenizerDouble() if budget == "default" else budget,
            generator_identity=GeneratorTokenizerDouble.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="test",
        )


def rewrite(prompt: str, image_references: Sequence[tuple[int, str]] = ()) -> str:
    """A labelled enhancer reply double: the rewrite and the image numbers the model states."""

    return json.dumps(
        {
            "prompt": prompt,
            "image_references": [
                {"index": index, "quote": quote} for index, quote in image_references
            ],
        }
    )


# R-188: the configured mode decides; nothing in a request can change it.


@pytest.mark.asyncio
async def test_off_mode_never_calls_the_model_and_records_the_mode() -> None:
    harness = Harness(mode="off")
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert harness.entered == 0 and harness.calls == []
    assert result.lineage["mode"] == "off" and result.lineage["origin"] == "none"
    assert result.lineage["reason"] == "disabled"
    assert result.lineage["original_prompt_sha256"] == hashlib.sha256(ORIGINAL.encode()).hexdigest()


@pytest.mark.asyncio
async def test_off_and_vlm_modes_refuse_a_supplied_prompt_inside_the_enhancer() -> None:
    for mode in ("off", "vlm"):
        harness = Harness(mode=mode)
        with pytest.raises(ValueError, match="only in caller_supplied mode"):
            await harness.run(supplied=EQUIVALENT)
        assert harness.calls == []


@pytest.mark.asyncio
async def test_caller_supplied_without_a_prompt_uses_the_plain_prompt() -> None:
    harness = Harness(mode="caller_supplied")
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "no_enhanced_prompt_supplied"
    assert harness.entered == 0


@pytest.mark.asyncio
async def test_caller_supplied_is_trusted_by_default_without_any_model_call() -> None:
    harness = Harness(mode="caller_supplied")
    result = await harness.run(supplied="a fox, red, no hat, at dusk")
    assert result.enhanced_prompt == "a fox, red, no hat, at dusk"
    assert harness.entered == 0 and harness.calls == []
    lineage = result.lineage
    assert (lineage["mode"], lineage["origin"], lineage["verified"]) == (
        "caller_supplied",
        "caller",
        False,
    )
    assert lineage["reason"] == "caller_supplied_trusted"
    assert lineage["candidate_prompt_sha256"] == lineage["enhanced_prompt_sha256"]
    assert lineage["original_prompt_sha256"] != lineage["enhanced_prompt_sha256"]
    assert lineage["calls"] == 0 and lineage["verification_calls"] == 0


@pytest.mark.asyncio
async def test_caller_supplied_prompt_still_respects_the_generator_token_budget() -> None:
    harness = Harness(mode="caller_supplied")
    over = await harness.run(supplied="long", budget=GeneratorTokenizerDouble(GENERATOR_LIMIT + 1))
    assert over.enhanced_prompt is None
    assert over.lineage["reason"] == "generator_token_budget_overflow"
    assert over.lineage["candidate_prompt_sha256"] is not None
    assert over.lineage["enhanced_prompt_sha256"] is None
    wrong = SimpleNamespace(identity={"provider_id": "other"}, limit=GENERATOR_LIMIT, count=len)
    mismatch = await harness.run(supplied="long", budget=wrong)
    assert mismatch.lineage["reason"] == "generator_token_budget_identity_mismatch"


@pytest.mark.asyncio
async def test_optional_verification_of_a_caller_prompt_uses_one_ledger_call() -> None:
    harness = Harness(
        {LEDGER_STAGE: [reply(FOX_ITEMS)]}, mode="caller_supplied", verify_caller_supplied=True
    )
    result = await harness.run(supplied=EQUIVALENT)
    assert result.enhanced_prompt == EQUIVALENT
    lineage = result.lineage
    assert (lineage["origin"], lineage["verified"]) == ("caller", True)
    assert lineage["reason"] == "ledger_equivalence_verified"
    assert (lineage["calls"], lineage["verification_calls"]) == (0, 1)
    assert [call["stage"] for call in harness.calls] == [LEDGER_STAGE]
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_verified_caller_prompt_that_drifts_falls_back_with_both_ledger_hashes() -> None:
    drifted = (("entity", "fox"), ("attribute", "a red fox"), ("global", "twilight"))
    harness = Harness(
        {LEDGER_STAGE: [reply(drifted)]}, mode="caller_supplied", verify_caller_supplied=True
    )
    result = await harness.run(supplied="a red fox, twilight")
    assert result.enhanced_prompt is None
    lineage = result.lineage
    assert lineage["reason"] == "candidate_count_or_negation_differs"
    assert lineage["enhancement_status"] == "fallback" and lineage["verified"] is False
    assert lineage["original_ledger_sha256"] == trusted_ledger(ORIGINAL).sha256
    assert lineage["candidate_ledger_sha256"] not in (None, lineage["original_ledger_sha256"])
    assert lineage["enhanced_prompt_sha256"] is None


# R-187: one extra ledger-extraction call inside the lease, no repair, explicit budgets.


@pytest.mark.asyncio
async def test_vlm_rewrite_is_verified_by_one_ledger_call_inside_one_lease() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]})
    result = await harness.run()
    assert result.enhanced_prompt == EQUIVALENT
    lineage = result.lineage
    assert lineage["reason"] == "ledger_equivalence_verified" and lineage["verified"] is True
    assert (lineage["calls"], lineage["verification_calls"]) == (1, 1)
    assert (lineage["call_budget"], lineage["verification_call_budget"]) == (1, 1)
    assert harness.entered == harness.closed == 1  # Both calls share one lease.
    rewrite_call, ledger_call = harness.calls
    assert rewrite_call["stage"] == REWRITE_STAGE and rewrite_call["user_text"] == ORIGINAL
    assert ledger_call["stage"] == LEDGER_STAGE and EQUIVALENT in ledger_call["user_text"]
    assert ledger_call["images"] == () and rewrite_call["images"] == ()
    assert lineage["candidate_ledger_sha256"] is not None
    assert lineage["verification_prompt"]["sha256"]


@pytest.mark.asyncio
async def test_the_declared_call_budget_is_the_pinned_number_of_calls_the_stage_issues() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]})
    result = await harness.run()
    settings = enhancement_settings()
    pinned = (ENHANCER_REWRITE_CALLS, ENHANCER_LEDGER_CALLS)
    stages = [call["stage"] for call in harness.calls]
    assert (stages.count(REWRITE_STAGE), stages.count(LEDGER_STAGE)) == pinned
    assert (result.lineage["calls"], result.lineage["verification_calls"]) == pinned
    assert (settings.calls_per_request, settings.verification_calls_per_request) == pinned
    for name, pin in zip(
        ("calls_per_request", "verification_calls_per_request"), pinned, strict=True
    ):
        bounds = {
            key: getattr(item, key)
            for item in PromptEnhancementSettings.model_fields[name].metadata
            for key in ("ge", "le")
            if hasattr(item, key)
        }
        assert bounds == {"ge": pin, "le": pin}, name


@pytest.mark.asyncio
async def test_lineage_binds_prompt_provenance_and_the_enhancer_role_identity() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]})
    lineage = (await harness.run()).lineage
    _, provenance = VlmPromptRenderer(ROOT).prompt_enhancer_system()
    assert lineage["enhancer_prompt"] == {
        "prompt_id": provenance.prompt_id,
        "revision": provenance.revision,
        "sha256": provenance.sha256,
    }
    assert lineage["enhancer_provider_id"] == "qwen-requirement-planner"
    assert lineage["enhancer_model_id"] == "qwen35-2b"
    assert lineage["runtime_revision"] == "r" * 40
    assert lineage["generator_identity_sha256"] and lineage["generator_token_limit"] == 64
    assert lineage["mode"] == "vlm" and lineage["origin"] == "vlm"
    assert lineage["candidate_prompt_sha256"] == lineage["enhanced_prompt_sha256"]


@pytest.mark.asyncio
async def test_an_identical_rewrite_needs_no_ledger_call() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(ORIGINAL)]})
    result = await harness.run()
    assert result.enhanced_prompt == ORIGINAL
    assert result.lineage["reason"] == "preservation_proven"
    assert result.lineage["verification_calls"] == 0
    assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE]


DRIFT_CASES: dict[str, tuple[str, tuple[FixtureItem, ...], str]] = {
    "dropped_negation": (
        "a red fox, twilight",
        (("entity", "fox"), ("attribute", "a red fox"), ("global", "twilight")),
        "candidate_count_or_negation_differs",
    ),
    "changed_negation": (
        "a red fox, no cap, twilight",
        (
            ("entity", "fox"),
            ("attribute", "a red fox"),
            ("entity", "cap"),
            ("negative", "no cap", 2),
            ("global", "twilight"),
        ),
        "candidate_count_or_negation_differs",
    ),
    "swapped_entity": (
        "a red dog, no hat, twilight",
        (
            ("entity", "dog"),
            ("attribute", "a red dog"),
            ("entity", "hat"),
            ("negative", "no hat", 2),
            ("global", "twilight"),
        ),
        "candidate_requirements_differ",
    ),
    "added_requirement": (
        "a red fox, no hat, twilight, snowing",
        (*FOX_ITEMS, ("global", "snowing")),
        "candidate_requirements_differ",
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(DRIFT_CASES))
async def test_semantic_drift_falls_back_to_the_plain_prompt(name: str) -> None:
    candidate, items, reason = DRIFT_CASES[name]
    harness = Harness({REWRITE_STAGE: [rewrite(candidate)], LEDGER_STAGE: [reply(items)]})
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == reason
    assert result.lineage["enhancement_status"] == "fallback"
    assert result.lineage["verification_calls"] == 1
    assert result.lineage["candidate_ledger_sha256"] is not None
    assert result.lineage["original_ledger_sha256"] == trusted_ledger(ORIGINAL).sha256
    assert harness.closed == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("not json", "candidate_verification_invalid_json"),
        ('{"contract_version":"2"}', "candidate_verification_invalid_json"),
        (json.dumps({"requirements": [], "extra": 1}), "candidate_verification_invalid_json"),
        (reply(()), None),
        (reply((("entity", "fox"),)), None),
    ],
)
async def test_unusable_or_partial_candidate_ledgers_never_pass(
    content: str, reason: str | None
) -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [content]})
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["verified"] is False
    if reason is not None:
        assert result.lineage["reason"] == reason
    else:
        assert str(result.lineage["reason"]).startswith("candidate_")
    assert len(harness.calls) == 2  # No schema repair: one rewrite and one ledger call.


@pytest.mark.asyncio
async def test_a_rejected_ledger_call_is_recorded_and_never_retried() -> None:
    harness = Harness(
        {
            REWRITE_STAGE: [rewrite(EQUIVALENT)],
            LEDGER_STAGE: [QwenClientError("deadline_exceeded", "late")],
        }
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "refused_deadline_exceeded"
    assert result.lineage["verification_calls"] == 1 and len(harness.calls) == 2
    assert harness.closed == 1


@pytest.mark.asyncio
async def test_a_failed_rewrite_makes_no_ledger_call() -> None:
    harness = Harness({REWRITE_STAGE: [QwenClientError("service_unavailable", "down")]})
    result = await harness.run()
    assert result.lineage["reason"] == "refused_service_unavailable"
    assert result.lineage["verification_calls"] == 0 and len(harness.calls) == 1


@pytest.mark.asyncio
async def test_lease_failure_falls_back_without_calls() -> None:
    # ``setup_required`` is no longer a client code (no raiser in ``src`` emits it); a refused
    # model identity stands for any recognised client failure of the pool entry.
    harness = Harness(enter_error=QwenClientError("model_mismatch", "no pool"))
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "refused_model_mismatch"
    assert harness.calls == []


@pytest.mark.asyncio
async def test_the_window_covers_both_calls_and_reserves_cleanup() -> None:
    harness = Harness(
        {REWRITE_STAGE: [(0.25, rewrite(EQUIVALENT))], LEDGER_STAGE: [reply(FOX_ITEMS)]},
        call_timeout_seconds=0.2,
        timeout_seconds=0.4,
        cleanup_seconds=0.5,
    )
    result = await harness.run()
    assert result.enhanced_prompt == EQUIVALENT
    first, second = (call["timeout_seconds"] for call in harness.calls)
    assert first == pytest.approx(0.2) and second < 0.2  # The shared window shrinks.
    ((shutdown, work),) = harness.deadlines
    assert shutdown - work == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_an_exhausted_window_falls_back_with_a_timeout() -> None:
    harness = Harness(
        {REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [(1.0, reply(FOX_ITEMS))]},
        call_timeout_seconds=0.05,
        timeout_seconds=0.1,
        cleanup_seconds=0.2,
    )
    result = await harness.run()
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "timeout"
    assert result.lineage["verification_calls"] == 1
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_cancellation_during_the_ledger_call_closes_the_lease() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)], LEDGER_STAGE: [reply(FOX_ITEMS)]})
    harness.hold = asyncio.Event()
    task = asyncio.create_task(harness.run())
    started = asyncio.create_task(harness.ledger_call_started.wait())
    try:
        done, _ = await asyncio.wait(
            (started, task), timeout=LEDGER_CALL_WAIT_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        assert started in done and task not in done, (
            "enhancement did not enter the held ledger call"
        )
        assert [call["stage"] for call in harness.calls] == [REWRITE_STAGE, LEDGER_STAGE]

        task.cancel()
        done, _ = await asyncio.wait((task,), timeout=LEDGER_CALL_WAIT_SECONDS)
        assert task in done, "enhancement did not finish after cancellation"
        with pytest.raises(asyncio.CancelledError):
            task.result()
    finally:
        for pending in (started, task):
            if not pending.done():
                pending.cancel()
        harness.hold.set()
    assert harness.entered == harness.closed == 1


@pytest.mark.asyncio
async def test_original_ledger_preconditions_fall_back_before_any_call() -> None:
    harness = Harness({REWRITE_STAGE: [rewrite(EQUIVALENT)]})
    assert (await harness.run(ledger=None)).lineage["reason"] == "original_ledger_unavailable"
    foreign = trusted_ledger(
        "a blue cat, no dog",
        (("entity", "a blue cat"), ("entity", "dog"), ("negative", "no dog", 1)),
    )
    assert (await harness.run(ledger=foreign)).lineage["reason"] == "ledger_prompt_mismatch"
    needs_review = build_structured_requirement_ledger(
        build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content=ORIGINAL,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
    )
    untrusted = await harness.run(ledger=needs_review)
    assert untrusted.lineage["reason"] == "original_ledger_untrusted"
    assert (await harness.run(budget=None)).lineage[
        "reason"
    ] == "generator_token_budget_unavailable"
    assert harness.calls == [] and harness.entered == 0


def test_original_ledger_refusal_names_each_precondition() -> None:
    good = trusted_ledger(ORIGINAL)
    assert original_ledger_refusal(ORIGINAL, good) is None
    assert original_ledger_refusal("another prompt", good) == "ledger_prompt_mismatch"
    broken = SimpleNamespace(model_dump_json=lambda: "{}")
    refusal = original_ledger_refusal(ORIGINAL, broken)  # type: ignore[arg-type]
    assert refusal == "original_ledger_invalid"


# The comparison itself: every requirement, binding, negation, count and script counts.


def test_structured_ledger_identity_ignores_order_and_ids_but_uses_exact_nfc() -> None:
    original = trusted_ledger(ORIGINAL)
    shuffled = trusted_ledger(EQUIVALENT)
    assert ledger_mismatch(original, shuffled) is None
    assert (
        ledger_mismatch(tags_ledger("entity:Red  Cat"), tags_ledger("entity:red cat"))
        == "candidate_requirements_differ"
    )
    # Different structured literals never become equal through compatibility folding.
    assert (
        ledger_mismatch(tags_ledger("entity:cat"), tags_ledger(f"entity:{FULLWIDTH_CAT}"))
        == "candidate_requirements_differ"
    )


@pytest.mark.parametrize(
    ("original", "candidate", "reason"),
    [
        ("entity:cat", "entity:dog", "candidate_requirements_differ"),
        ("entity:cat", "entity:cat,entity:dog", "candidate_requirements_differ"),
        ("entity:cat,entity:dog", "entity:cat", "candidate_requirements_differ"),
        ("entity:kite", f"entity:{KELVIN_SIGN}ite", "candidate_requirements_differ"),
    ],
)
def test_ledger_mismatch_reasons_are_precise(original: str, candidate: str, reason: str) -> None:
    assert unicodedata.normalize("NFKC", KELVIN_SIGN) == "K"
    assert ledger_mismatch(tags_ledger(original), tags_ledger(candidate)) == reason


def test_explicit_negative_model_requirement_differs_from_an_entity() -> None:
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="no logo",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    original = ledger_from_planner_payload(
        original=envelope,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(
            {
                "contract_version": "4",
                "coverage_complete": True,
                "non_visual": [],
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "logo", "atomic": True},
                    {
                        "segment": 0,
                        "kind": "negative",
                        "excerpt": "no logo",
                        "atomic": True,
                        "polarity": "negative",
                        "negation_quote": "no",
                        "depends_on": [0],
                        "negative_target": 0,
                    },
                ],
            }
        ),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="labelled-model-double",
        attempts=(),
        edit_instruction=False,
        order_verdicts=None,
    )
    assert (
        ledger_mismatch(original, tags_ledger("entity:logo"))
        == "candidate_count_or_negation_differs"
    )


def test_binding_structure_and_untrusted_ledgers_are_compared() -> None:
    original = trusted_ledger(ORIGINAL)
    rebound = original.model_copy(
        update={
            "requirements": tuple(
                item.model_copy(update={"binding_evidence": "explicit_no_inference"})
                for item in original.requirements
            )
        }
    )
    assert {item.binding_evidence for item in original.requirements} != {"explicit_no_inference"}
    assert ledger_mismatch(original, rebound) == "candidate_binding_structure_differs"
    review = build_structured_requirement_ledger(
        build_prompt_envelope(
            prompt_id="original-prompt",
            role=PromptRole.ORIGINAL,
            raw_content=ORIGINAL,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
    )
    assert ledger_mismatch(original, review) == "candidate_ledger_untrusted"
    assert ledger_mismatch(review, original) == "original_ledger_untrusted"


WORDS = st.text(alphabet="abcdefghij", min_size=1, max_size=6)


@given(st.lists(WORDS, min_size=1, max_size=4, unique=True), WORDS)
def test_property_value_changes_are_never_equivalent(names: list[str], extra: str) -> None:
    text = ",".join(f"entity:{name}" for name in names)
    original = tags_ledger(text)
    assert ledger_mismatch(original, original) is None
    reordered = tags_ledger(",".join(f"entity:{name}" for name in reversed(names)))
    assert ledger_mismatch(original, reordered) is None
    assert ledger_mismatch(reordered, original) is None
    longer = tags_ledger(text + f",entity:{extra}x{names[0]}")
    assert ledger_mismatch(original, longer) is not None
    assert ledger_mismatch(longer, original) is not None
    renamed = tags_ledger(",".join(f"entity:{name}z" for name in names))
    assert ledger_mismatch(original, renamed) is not None
    if len(names) > 1:
        shorter = tags_ledger(",".join(f"entity:{name}" for name in names[:-1]))
        assert ledger_mismatch(original, shorter) is not None


# The generation client: modes at the service boundary.


def client_pieces() -> tuple[Any, Any, Any, Any]:

    return client_settings, generated, generation_settings, normalize_generation


def make_client(tmp_path: Path, enhancer: PromptEnhancer | None, **client_updates: Any) -> Any:
    client_settings, generated, generation_settings, normalize = client_pieces()
    config = client_settings(**client_updates)
    sent: list[dict[str, Any]] = []

    class GeneratorTransportDouble:
        async def generate(self, **kwargs: Any) -> Any:
            raw = kwargs | kwargs.pop("extra_body")
            raw.pop("extra_body", None)
            sent.append(raw)
            request = normalize(raw, generation_settings(), request_id="server-owned")
            return generated(request, config.identity).response(
                request, identity=config.identity, max_bytes=10000
            )

        async def close(self) -> None:
            pass

    client = AsyncImageGenerationClient(
        config, tmp_path, lambda: "dummy", transport=GeneratorTransportDouble()
    )
    client._enhancer = enhancer
    return client, sent


def plain_enhancer(mode: str, **updates: Any) -> PromptEnhancer:
    return Harness(mode=mode, **updates).enhancer


@pytest.mark.asyncio
async def test_caller_supplied_mode_delivers_the_trusted_prompt_with_both_hashes(
    tmp_path: Path,
) -> None:
    client, sent = make_client(tmp_path, plain_enhancer("caller_supplied"))
    async with client:
        result = await client.generate("a red fox", enhanced_prompt="a fox, red, at dusk")
    assert sent[0]["prompt"] == "a red fox" and sent[0]["enhanced_prompt"] == "a fox, red, at dusk"
    lineage = result["prompt_enhancement"]
    assert (lineage["mode"], lineage["origin"], lineage["reason"]) == (
        "caller_supplied",
        "caller",
        "caller_supplied_trusted",
    )
    assert result["request"]["plain_prompt_sha256"] == hashlib.sha256(b"a red fox").hexdigest()
    assert (
        result["request"]["enhanced_prompt_sha256"]
        == hashlib.sha256(b"a fox, red, at dusk").hexdigest()
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("grant", "bound_prompt", "bound_job", "expected"),
    [
        (False, "a red fox", "fixture-job", False),
        (True, "a red fox", "fixture-job", True),
        (True, "another prompt", "fixture-job", False),
        (True, "a red fox", "other-job", False),
    ],
)
async def test_generation_client_forwards_only_the_bound_job_cloud_permission(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    grant: bool,
    bound_prompt: str,
    bound_job: str,
    expected: bool,
) -> None:
    from image_correction.model_text_reader import bound_model_text_job

    enhancer = plain_enhancer("vlm")
    original = enhancer.enhance
    seen: list[bool] = []

    async def observe(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["allow_cloud"])
        return await original(*args, **kwargs)

    monkeypatch.setattr(enhancer, "enhance", observe)
    client, sent = make_client(tmp_path, enhancer)
    async with client:
        with bound_model_text_job(
            request_id=bound_job,
            request_sha256=hashlib.sha256(bound_prompt.encode()).hexdigest(),
            allow_cloud=grant,
            cancelled=lambda: False,
            remaining_seconds=lambda: 60.0,
            replay=False,
            generation=True,
        ):
            await client.generate("a red fox", escalation_job_id="fixture-job")
    assert seen == [expected] and sent[0]["prompt"] == "a red fox"


@pytest.mark.asyncio
async def test_a_request_cannot_change_the_mode_or_smuggle_a_prompt(tmp_path: Path) -> None:
    for mode in ("off", "vlm"):
        enhancer = None if mode == "off" else plain_enhancer(mode)
        client, sent = make_client(tmp_path, enhancer)
        async with client:
            assert client.enhancement_mode == mode
            with pytest.raises(GenerationError, match=f"enhanced_prompt_refused_mode_{mode}"):
                await client.generate("plain", enhanced_prompt="enhanced")
            with pytest.raises(GenerationError):
                await client.generate("plain", enhancement_mode="caller_supplied")
            with pytest.raises(GenerationError):
                await client.generate("plain", mode="caller_supplied")
            assert sent == []
            assert client.enhancement_mode == mode


@pytest.mark.asyncio
async def test_refusals_happen_before_admission_and_never_consume_a_slot(
    tmp_path: Path,
) -> None:
    client, sent = make_client(tmp_path, None, max_concurrent_requests=1)
    async with client:
        for _ in range(3):
            with pytest.raises(GenerationError, match="enhanced_prompt_refused_mode_off"):
                await client.generate("plain", enhanced_prompt="enhanced")
            with pytest.raises(GenerationError):
                await client.generate("plain", size="1x1")
            with pytest.raises(GenerationError, match="model_mismatch"):
                await client.generate("plain", model="another-model")
            assert client._active == 0
        result = await client.generate("plain")  # No 429: nothing above held the slot.
    assert result["prompt_enhancement"] is None and len(sent) == 1
