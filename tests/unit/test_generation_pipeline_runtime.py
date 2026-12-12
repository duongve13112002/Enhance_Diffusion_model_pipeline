"""Production stages of the generation pipeline over labelled doubles.

Every collaborator (planner call, enhancer, generator clients, DINO factory) is a recording
double; nothing here is live inference. The orchestrator-level rules are in
``test_generation_pipeline.py``; this file pins the stage wiring: one escalation job id for
every role, a code-owned roster measured before any reference is sent, the DINO failure
being recorded and not hidden, and the plain generator client carrying no embedded enhancer.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.claude_call_ledger import StoreTransferWindowError
from image_correction.dino_identity_client import DinoIdentityClientError
from image_correction.generation_acceptance import candidate_request_id
from image_correction.generation_pipeline import (
    GenerationSubmission,
    PlanOutcome,
    StageContext,
    StageFailureError,
)
from image_correction.generation_pipeline_runtime import (
    FailedDinoClient,
    GeneratorClients,
    ProductionGenerationStages,
)
from image_correction.generation_planning import GenerationPlanningError
from image_correction.generation_prompt_budget import PromptBudgetError
from image_correction.generation_prompt_composition import compose_prompt, recompute_roster
from image_correction.generation_registry import GeminiGeneratorSettings, GenerationCall
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.prompt_enhancement import EnhancementResult
from image_correction.requirement_ledger import (
    ExtractionMethod,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerSourceImageMissingError,
)
from tests.config_factories import gemini_generator_payload
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedJudge,
    ScriptedTransport,
    generation_candidate,
    png_bytes,
    real_verifier,
    reference_item,
    tags_ledger,
)
from tests.unit.generation_budget_doubles import word_budget, word_budget_factory
from tests.unit.generation_pipeline_doubles import (
    GENERATOR,
    make_service,
    pipeline_settings,
    resolved_submission,
)
from tests.unit.generation_retrieval_doubles import reference_record
from tests.unit.test_generation_planner import make_service as planner_service
from tests.unit.test_generation_retrieval import PLANNER
from tests.unit.test_planner_attempt_detail import PROMPT as DETAIL_PROMPT
from tests.unit.test_planner_attempt_detail import analyse as detail_analyse
from tests.unit.test_planner_attempt_detail import reply as detail_reply
from tests.unit.test_prompt_enhancement_modes import reply as planner_reply
from tests.unit.test_requirement_planner import ScriptedProvider

JOB = "gen-0123456789abcdef01234567"
NOW = datetime(2026, 10, 10, tzinfo=UTC)


def enabled_references(settings: Any, generator_id: str = GENERATOR) -> Any:
    client = settings.generators[generator_id].client
    block = client.reference_generation.model_copy(update={"enabled": True})
    patched = client.model_copy(update={"reference_generation": block})
    generator = settings.generators[generator_id].model_copy(update={"client": patched})
    return settings.model_copy(
        update={"generators": {**settings.generators, generator_id: generator}}
    )


class FakeEnhancer:
    def __init__(
        self, mode: str = "caller_or_vlm", result: EnhancementResult | None = None
    ) -> None:
        self.mode = mode
        self.result = result or EnhancementResult(None, {"reason": "fallback"})
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    async def enhance(self, original: str, **kwargs: Any) -> EnhancementResult:
        self.calls.append({"original": original, **kwargs})
        return self.result

    async def close(self) -> None:
        self.closed += 1


class FakeText:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    async def generate(self, prompt: str, **fields: Any) -> dict[str, Any]:
        self.calls.append((prompt, fields))
        return delivery(fields)

    async def close(self) -> None:
        self.closed = True


class FakeReference(FakeText):
    async def generate(self, prompt: str, references: Any = (), **fields: Any) -> dict[str, Any]:
        self.calls.append((prompt, {"references": tuple(references), **fields}))
        return delivery(fields)


def delivery(fields: Mapping[str, Any]) -> dict[str, Any]:
    import hashlib

    images = tuple(png_bytes("red", (8, 6 + index)) for index in range(fields["n"]))
    return {
        "request": {"seed": fields["seed"]},
        "identity": {"model": "m"},
        "images": images,
        "image_sha256s": tuple(hashlib.sha256(item).hexdigest() for item in images),
    }


def stages(
    *,
    settings: Any = None,
    enhancer: Any = None,
    text: FakeText | None = None,
    reference: FakeReference | None = None,
    dino: Any = lambda: None,
    judge: Any = None,
    transport: Any = None,
    planner: Any = None,
    verifier_source: Any = None,
    transfer_window_check: Any = None,
) -> tuple[ProductionGenerationStages, FakeText, FakeReference]:
    text = text or FakeText()
    reference = reference or FakeReference()
    chosen = settings or enabled_references(pipeline_settings())
    built = ProductionGenerationStages(
        settings=chosen,
        planner_settings=PLANNER,
        planner=object() if planner is None else planner,
        enhancer=enhancer,
        clients=lambda _generator: GeneratorClients(text, reference),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(transport or ScriptedTransport()),
        verifier_source=verifier_source,
        judge=judge,
        dino_factory=dino,
        prompt_budgets=word_budget_factory(chosen),
        transfer_window_check=transfer_window_check,
    )
    return built, text, reference


def context(
    prompt: str = PROMPT_TAGS, enhanced: str | None = None, generator: str = GENERATOR
) -> StageContext:
    return StageContext(
        job_id=JOB,
        submission=resolved_submission(prompt, enhanced, 1, generator, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )


@pytest.mark.asyncio
async def test_spent_transfer_window_refuses_generation_before_planning(monkeypatch) -> None:
    def spent_window_double() -> None:
        raise StoreTransferWindowError("store_transfer_window_spent")

    async def unexpected_planner(*args, **kwargs):
        pytest.fail("planning ran after the store transfer window was refused")

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", unexpected_planner)
    built, _, _ = stages(transfer_window_check=spent_window_double)
    with pytest.raises(StageFailureError, match="store_transfer_window_spent"):
        await built.plan(context())


def parsed_evidence(outcome: PlannerAttemptOutcome) -> dict[str, Any]:
    """The detail a parsed attempt must carry (T-PLANNER-OBS): a real analysis, or its reason."""

    if outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE:
        return detail_analyse(
            DETAIL_PROMPT, detail_reply(("global", DETAIL_PROMPT))
        ).evidence_fields()
    if outcome in {PlannerAttemptOutcome.SUCCEEDED, PlannerAttemptOutcome.DOMAIN_FAILURE}:
        return {"no_detail_reason": "no_plan_requested"}
    return {}


def ledger_with_planner() -> Any:
    _, ledger = tags_ledger()
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="qwen-planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        **parsed_evidence(PlannerAttemptOutcome.SUCCEEDED),
    )
    requirements = tuple(
        item.model_copy(update={"source": item.source.model_copy(update={"provider_id": "qwen"})})
        for item in ledger.requirements
    )
    return ledger.model_copy(update={"requirements": requirements, "planner_attempts": (attempt,)})


# --- facts -------------------------------------------------------------------------------


def test_a_gemini_registry_entry_is_a_cloud_generator_of_the_pipeline_stages() -> None:
    # R3 GEN-GEMINI wiring: the registry entry is supported; it is never built as a local client.
    gemini = GeminiGeneratorSettings.model_validate(gemini_generator_payload())
    base = enabled_references(pipeline_settings())
    generators = {**base.generators, "gemini": gemini}
    built, _, _ = stages(settings=base.model_copy(update={"generators": generators}))
    limits = built.limits("gemini")
    assert limits.cloud is True and limits.reference_limit == 0
    assert dict(limits.identity)["model"] == gemini.model


def test_limits_come_from_the_generator_settings_not_from_a_default() -> None:
    settings = enabled_references(pipeline_settings())
    built, _, _ = stages(settings=settings)
    limits = built.limits(GENERATOR)
    client = settings.generators[GENERATOR].client
    assert limits.reference_limit == client.reference_generation.max_reference_images == 4
    assert limits.candidate_max_pixels == client.request.max_pixels
    assert limits.reference_max_pixels == client.reference_generation.max_reference_pixels
    assert dict(limits.identity) == client.identity
    # Without the capability the limit is zero (the retrieval then caps the references).
    plain, _, _ = stages(settings=pipeline_settings())
    assert plain.limits(GENERATOR).reference_limit == 0


def test_production_limits_name_the_reference_family_of_each_generator() -> None:
    # R3-GEN-REF-DOWNSCALE: the send plan runs only for a family the limits name; ``None``
    # (hosted) leaves the references as they are, so a wrong family here is a live failure.
    gemini = GeminiGeneratorSettings.model_validate(gemini_generator_payload())
    base = pipeline_settings()
    generators = {**base.generators, "gemini": gemini}
    built, _, _ = stages(settings=base.model_copy(update={"generators": generators}))
    assert GENERATOR == "flux2-klein"
    assert built.limits(GENERATOR).reference_family == "flux2" == runtime_module.FAMILY_FLUX2
    assert (
        built.limits("qwen-image-2.1").reference_family
        == "qwen_image"
        == runtime_module.FAMILY_QWEN_IMAGE
    )
    assert built.limits("gemini").reference_family is None


def test_no_byte_or_character_estimate_budget_remains_in_the_runtime() -> None:
    """R-245: the UTF-8 byte proxy is gone; the only budget is the generator's tokenizer."""

    assert not hasattr(runtime_module, "Utf8UpperBoundBudget")
    assert "Utf8UpperBoundBudget" not in runtime_module.__all__
    # UTF-8 encoding inside SHA bindings is legitimate; token budgeting is still delegated.
    for name in ("prepare_prompt", "_budget"):
        method = getattr(runtime_module.ProductionGenerationStages, name, None)
        if method is not None:
            method_source = inspect.getsource(method)
            assert ".encode(" not in method_source and "len(prompt)" not in method_source


# --- planning (ES-01, FT-26, FT-27) ----------------------------------------------------------


@pytest.mark.asyncio
async def test_es01_every_planner_call_carries_the_job_id_as_the_escalation_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    async def plan_generation_prompt(_service: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return ledger_with_planner()

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", plan_generation_prompt)
    built, _, _ = stages()
    outcome = await built.plan(context())
    assert seen == [
        {
            "request_id": JOB,
            "original_prompt": PROMPT_TAGS,
            "allow_cloud": False,
            "escalation_job_id": JOB,
        }
    ]
    assert (outcome.planner_provider_id, outcome.planner_model_id) == ("qwen", "qwen-planner")
    assert outcome.keyword_set is None  # retrieval mode is off in the committed profile


@pytest.mark.asyncio
async def test_a_tag_style_prompt_is_planned_by_the_model_and_names_its_planner() -> None:
    """Decision 247 (R-244): the planner-less shortcut would leave no identity and fail the job."""

    provider = ScriptedProvider(
        PlannerProviderKind.LOCAL,
        [
            json.dumps(
                {
                    **json.loads(
                        planner_reply(
                            (
                                ("entity", "horse"),
                                ("attribute", "brown mane"),
                                ("entity", "spoon"),
                                ("negative", "spoon", 2),
                                ("attribute", "black fur"),
                            )
                        )
                    ),
                    "contract_version": "5",
                    "source_selectors": [],
                }
            )
        ],
    )
    built, _, _ = stages(planner=planner_service(provider))
    outcome = await built.plan(context(PROMPT_TAGS))
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert outcome.ledger.original_prompt_sha256 == hashlib.sha256(PROMPT_TAGS.encode()).hexdigest()
    assert (outcome.planner_provider_id, outcome.planner_model_id) == (
        provider.descriptor.provider_id,
        provider.descriptor.model_id,
    )


@pytest.mark.asyncio
async def test_a_ledger_without_a_successful_planner_attempt_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def structured(_service: Any, **_kwargs: Any) -> Any:
        return tags_ledger()[1]  # the structured shortcut records no model attempt

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", structured)
    built, _, _ = stages()
    with pytest.raises(StageFailureError) as raised:
        await built.plan(context())
    assert raised.value.code == "planner_identity_missing"
    assert raised.value.evidence is not None and raised.value.evidence["attempts"] == []


Outcome = PlannerAttemptOutcome
LOCAL = ("qwen", "qwen-planner")
CLAUDE = ("claude-api", "claude-haiku-5-5")


@pytest.mark.parametrize("field", ["provider_id", "model_id"])
@pytest.mark.parametrize("value", [None, ""])
def test_corrupted_planner_identity_cannot_become_a_string(field, value):
    ledger = ledger_with_planner()
    attempt = ledger.planner_attempts[0].model_copy(update={field: value})
    malformed = ledger.model_copy(update={"planner_attempts": (attempt,)})
    with pytest.raises(StageFailureError) as raised:
        runtime_module._planner_identity(malformed)
    assert raised.value.code == "planner_identity_missing"


def produced_ledger(
    producers: Sequence[str],
    *attempts: tuple[tuple[str, str], PlannerAttemptOutcome],
) -> Any:
    """A structured-base ledger with labelled synthetic planner attempts, not a real plan.

    Each requirement is stamped as authored by ``producers`` (cycled over the requirements; no
    producer leaves them structured), the field the planner sets to the id of the attempt
    whose reply built the ledger. ``attempts`` are ``((provider, model), outcome)`` in order.
    """

    _, base = tags_ledger()
    requirements = tuple(
        item.model_copy(update={"source": item.source.model_copy(update={"provider_id": None})})
        for item in base.requirements
    )
    if producers:
        requirements = tuple(
            item.model_copy(
                update={
                    "source": item.source.model_copy(
                        update={
                            "extraction_method": ExtractionMethod.LOCAL,
                            "provider_id": producers[index % len(producers)],
                        }
                    )
                }
            )
            for index, item in enumerate(requirements)
        )
    evidence = tuple(
        PlannerAttemptEvidence(
            provider_id=provider,
            model_id=model,
            attempt=PlannerAttemptKind.NORMAL if index == 0 else PlannerAttemptKind.REPAIR,
            outcome=outcome,
            **parsed_evidence(outcome),
        )
        for index, ((provider, model), outcome) in enumerate(attempts)
    )
    return base.model_copy(update={"requirements": requirements, "planner_attempts": evidence})


@pytest.mark.asyncio
async def test_an_untrusted_ledger_from_incomplete_coverage_still_names_its_planner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3-PLANNER-DIAG: the 2B returned a whole-segment excerpt twice; the job must reach the
    designed ``ledger_untrusted`` cap path, not fail ``planner_identity_missing``."""

    ledger = produced_ledger(
        ["qwen"], (LOCAL, Outcome.INCOMPLETE_COVERAGE), (LOCAL, Outcome.INCOMPLETE_COVERAGE)
    )

    async def planned(_service: Any, **_kwargs: Any) -> Any:
        return ledger

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", planned)
    built, _, _ = stages()
    outcome = await built.plan(context())
    assert (outcome.planner_provider_id, outcome.planner_model_id) == LOCAL
    assert outcome.evidence is not None
    assert [item["outcome"] for item in outcome.evidence["attempts"]] == [
        "incomplete_coverage",
        "incomplete_coverage",
    ]
    assert outcome.evidence["requirement_provider_ids"] == ["qwen"]


@pytest.mark.parametrize(
    "outcome",
    [
        Outcome.RESPONSE_FAILURE,
        Outcome.SCHEMA_FAILURE,
        Outcome.DOMAIN_FAILURE,
        Outcome.DEADLINE_EXCEEDED,
        Outcome.RATE_LIMITED,
        Outcome.SAFETY_BLOCKED,
        Outcome.PROVIDER_FAILURE,
    ],
)
def test_an_attempt_that_produced_no_ledger_names_no_planner_and_carries_evidence(
    outcome: PlannerAttemptOutcome,
) -> None:
    with pytest.raises(StageFailureError) as raised:
        runtime_module._planner_identity(produced_ledger([], (LOCAL, outcome), (LOCAL, outcome)))
    assert raised.value.code == "planner_identity_missing"
    evidence = raised.value.evidence
    assert evidence is not None
    assert [item["outcome"] for item in evidence["attempts"]] == [outcome.value] * 2


@pytest.mark.parametrize(
    ("producers", "attempts", "expected"),
    [
        pytest.param(
            ["qwen"],
            [(LOCAL, Outcome.INCOMPLETE_COVERAGE), (CLAUDE, Outcome.INCOMPLETE_COVERAGE)],
            LOCAL,
            id="claude-escalation-incomplete-local-ledger-kept",
        ),
        pytest.param(
            ["qwen"],
            [
                (LOCAL, Outcome.INCOMPLETE_COVERAGE),
                (LOCAL, Outcome.INCOMPLETE_COVERAGE),
                (CLAUDE, Outcome.INCOMPLETE_COVERAGE),
            ],
            LOCAL,
            id="claude-escalation-incomplete-after-two-local",
        ),
        pytest.param(
            ["qwen"],
            [(LOCAL, Outcome.SCHEMA_FAILURE), (CLAUDE, Outcome.SUCCEEDED)],
            None,
            id="no-attempt-matches-the-producer",
        ),
        pytest.param(
            ["claude-api"],
            [(LOCAL, Outcome.SCHEMA_FAILURE), (CLAUDE, Outcome.INCOMPLETE_COVERAGE)],
            CLAUDE,
            id="claude-incomplete-ledger-after-local-failure",
        ),
        pytest.param(
            ["qwen"],
            [(CLAUDE, Outcome.SUCCEEDED), (LOCAL, Outcome.INCOMPLETE_COVERAGE)],
            LOCAL,
            id="window-claude-succeeded-untrusted-then-local",
        ),
        pytest.param(
            ["claude-api"],
            [(CLAUDE, Outcome.SUCCEEDED), (LOCAL, Outcome.SUCCEEDED)],
            CLAUDE,
            id="claude-produced-though-a-local-attempt-succeeded-last",
        ),
        pytest.param(
            ["qwen"],
            [(LOCAL, Outcome.INCOMPLETE_COVERAGE), (LOCAL, Outcome.SUCCEEDED)],
            LOCAL,
            id="plain-local-two-attempts",
        ),
        pytest.param(
            ["qwen", "claude-api"],
            [(LOCAL, Outcome.SUCCEEDED), (CLAUDE, Outcome.SUCCEEDED)],
            None,
            id="spliced-producers-are-ambiguous",
        ),
        pytest.param(
            ["qwen"],
            [(LOCAL, Outcome.SUCCEEDED), (("qwen", "other-model"), Outcome.SUCCEEDED)],
            None,
            id="one-provider-two-models-is-ambiguous",
        ),
        pytest.param(
            [],
            [(LOCAL, Outcome.INCOMPLETE_COVERAGE), (CLAUDE, Outcome.INCOMPLETE_COVERAGE)],
            None,
            id="no-authored-requirement-and-two-candidates-is-ambiguous",
        ),
        pytest.param(
            [],
            [(LOCAL, Outcome.SCHEMA_FAILURE), (LOCAL, Outcome.SUCCEEDED)],
            LOCAL,
            id="no-authored-requirement-single-candidate",
        ),
        pytest.param([], [], None, id="structured-shortcut-without-attempts"),
    ],
)
def test_the_planner_identity_is_the_attempt_that_produced_the_ledger(
    producers: list[str],
    attempts: list[tuple[tuple[str, str], PlannerAttemptOutcome]],
    expected: tuple[str, str] | None,
) -> None:
    ledger = produced_ledger(producers, *attempts)
    if expected is None:
        with pytest.raises(StageFailureError) as raised:
            runtime_module._planner_identity(ledger)
        assert raised.value.code == "planner_identity_missing"
        evidence = raised.value.evidence
        assert evidence is not None and len(evidence["attempts"]) == len(attempts)
        assert evidence["requirement_provider_ids"] == sorted(set(producers))
    else:
        assert runtime_module._planner_identity(ledger) == expected


PROVIDER_MODELS = (LOCAL, CLAUDE, ("qwen", "qwen-planner-b"))


@given(
    producers=st.lists(st.sampled_from(["qwen", "claude-api"]), max_size=2),
    attempts=st.lists(
        st.tuples(st.sampled_from(PROVIDER_MODELS), st.sampled_from(list(PlannerAttemptOutcome))),
        max_size=4,
    ),
)
def test_the_planner_identity_is_never_an_attempt_that_did_not_produce_the_ledger(
    producers: list[str],
    attempts: list[tuple[tuple[str, str], PlannerAttemptOutcome]],
) -> None:
    ledger = produced_ledger(producers, *attempts)
    bearing = [
        pair
        for pair, outcome in attempts
        if outcome in (Outcome.SUCCEEDED, Outcome.INCOMPLETE_COVERAGE)
    ]
    matching = [pair for pair in bearing if not producers or pair[0] in producers]
    unambiguous = len(set(producers)) <= 1 and len(set(matching)) == 1
    if not unambiguous:
        with pytest.raises(StageFailureError) as raised:
            runtime_module._planner_identity(ledger)
        assert raised.value.code == "planner_identity_missing"
        assert raised.value.evidence is not None
        return
    identity = runtime_module._planner_identity(ledger)
    # Invariant: a ledger-bearing attempt of the provider that authored the requirements.
    assert identity in bearing
    assert not producers or identity[0] == producers[0]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (GenerationPlanningError("x"), "ledger_binding_mismatch"),
        (PlannerSourceImageMissingError("x"), "planner_source_image_misconfigured"),
        (PlannerBusyError("x"), "planner_busy"),
        (PlannerProviderError("x"), "planner_unavailable"),
        (ValueError("x"), "planner_request_invalid"),
    ],
)
@pytest.mark.asyncio
async def test_planner_errors_map_to_fixed_failure_codes(
    monkeypatch: pytest.MonkeyPatch, error: Exception, code: str
) -> None:
    async def failing(_service: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(runtime_module, "plan_generation_prompt", failing)
    built, _, _ = stages()
    with pytest.raises(StageFailureError) as raised:
        await built.plan(context())
    assert raised.value.code == code


# --- prompt and roster (FT-10, FT-12, ES-01, Q-2) -------------------------------------------


def references_and_images(count: int = 2) -> tuple[tuple[Any, ...], dict[str, bytes]]:
    import hashlib

    records = []
    images: dict[str, bytes] = {}
    for index in range(1, count + 1):
        data = png_bytes(("red", "green", "blue")[index - 1], (8, 6))
        blob = hashlib.sha256(data).hexdigest()
        records.append(reference_record(index, f"hat{index}").model_copy(update={"blob_id": blob}))
        images[blob] = data
    return tuple(records), images


@pytest.mark.asyncio
async def test_no_references_and_no_enhancer_keep_the_plain_prompt() -> None:
    built, _, _ = stages()
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert outcome.generator_prompt == PROMPT_TAGS and not outcome.send_references
    assert outcome.cap_reasons == () and outcome.enhanced_prompt is None


def tags_plan() -> PlanOutcome:
    return PlanOutcome(ledger_with_planner(), None, "qwen", "qwen-planner")


@pytest.mark.asyncio
async def test_the_roster_is_appended_by_code_and_measured_before_references_are_sent() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.send_references and outcome.cap_reasons == ()
    lines = outcome.generator_prompt.splitlines()
    assert lines[0] == PROMPT_TAGS and lines[1:] == [
        "Image 1 shows the hat1.",
        "Image 2 shows the hat2.",
    ]


@pytest.mark.asyncio
async def test_ft10_a_prompt_that_names_an_image_index_drops_the_references_and_caps() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(
        context("entity:hat, put it in image 2"), tags_plan(), records, images
    )
    assert (
        not outcome.send_references and outcome.generator_prompt == "entity:hat, put it in image 2"
    )
    assert outcome.cap_reasons == ("prompt_image_index_conflict",)


@pytest.mark.asyncio
async def test_ft12_a_roster_over_the_generator_budget_drops_the_references_and_caps() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    long_prompt = "entity:hat, " + "word " * 505  # 507 test-double tokens; the FLUX limit is 512
    outcome = await built.prepare_prompt(context(long_prompt), tags_plan(), records, images)
    assert not outcome.send_references and outcome.generator_prompt == long_prompt
    assert outcome.cap_reasons == ("roster_over_budget",)


@pytest.mark.asyncio
async def test_the_lineage_records_the_roster_basis_that_reproduces_the_generator_prompt() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.lineage["roster"] == {
        "style": "image_n",
        "sent": [
            {"reference_asset_id": "asset-1", "subject": "hat1"},
            {"reference_asset_id": "asset-2", "subject": "hat2"},
        ],
    }
    ids, text = recompute_roster(outcome.lineage["roster"])
    assert ids == ("asset-1", "asset-2")
    assert compose_prompt(PROMPT_TAGS, text) == outcome.generator_prompt


@pytest.mark.asyncio
async def test_a_fallback_with_a_reference_is_the_plain_prompt_plus_the_roster() -> None:
    # The smoke req-gen-08 shape: the rewrite fell back, the plain prompt was used, and the
    # roster was still appended because a reference was sent.
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": "candidate_x"}))
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images(1)
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    assert outcome.enhanced_prompt is None and outcome.send_references
    assert "enhancement_unavailable" in outcome.cap_reasons
    _, text = recompute_roster(outcome.lineage["roster"])
    assert compose_prompt(PROMPT_TAGS, text) == outcome.generator_prompt != PROMPT_TAGS


@pytest.mark.parametrize(
    "prompt", ["entity:hat, put it in image 2", "entity:hat, " + "word " * 505]
)
@pytest.mark.asyncio
async def test_references_that_are_not_sent_leave_an_empty_roster_record(prompt: str) -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(prompt), tags_plan(), records, images)
    assert not outcome.send_references and outcome.generator_prompt == prompt
    assert outcome.lineage["roster"] == {"style": "image_n", "sent": []}


@pytest.mark.asyncio
async def test_a_qwen_generator_records_its_own_roster_style() -> None:
    settings = enabled_references(pipeline_settings(), "qwen-image-2.1")
    settings = settings.model_copy(update={"default_generator": "qwen-image-2.1"})
    built, _, _ = stages(settings=settings)
    records, images = references_and_images(1)
    outcome = await built.prepare_prompt(
        context(generator="qwen-image-2.1"), tags_plan(), records, images
    )
    assert outcome.lineage["roster"]["style"] == "qwen_angle"
    _, text = recompute_roster(outcome.lineage["roster"])
    assert compose_prompt(PROMPT_TAGS, text) == outcome.generator_prompt


# ``None``: an enhancer that did not measure the composed prompt is never trusted to fit.
@pytest.mark.parametrize("fits", [True, False, None])
@pytest.mark.asyncio
async def test_the_enhancer_gets_the_job_id_the_family_and_the_reference_images(
    fits: bool | None,
) -> None:
    lineage = {
        "reason": "accepted",
        "composed_prompt_fits": fits,
        "reference_images": [{"order": 1}, {"order": 2}],
    }
    enhancer = FakeEnhancer(result=EnhancementResult("a better horse", lineage))
    built, _, _ = stages(enhancer=enhancer)
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    call = enhancer.calls[0]
    assert call["escalation_job_id"] == JOB and call["generator_family"] == "flux2"
    assert call["request_id"] == f"{JOB}-enh" and call["original"] == PROMPT_TAGS
    assert [item.label for item in call["references"]] == ["hat1", "hat2"]
    assert outcome.enhancer_saw == (1, 2) and outcome.enhanced_prompt == "a better horse"
    assert outcome.send_references is (fits is True)
    assert outcome.cap_reasons == (() if fits is True else ("roster_over_budget",))
    assert outcome.generator_prompt.startswith("a better horse")
    assert ("Image 1 shows" in outcome.generator_prompt) is (fits is True)


@pytest.mark.asyncio
async def test_an_enhancer_in_off_mode_is_never_called() -> None:
    enhancer = FakeEnhancer(mode="off")
    built, _, _ = stages(enhancer=enhancer)
    await built.prepare_prompt(context(), tags_plan(), (), {})
    assert enhancer.calls == []


@pytest.mark.asyncio
async def test_a_qwen_generator_uses_its_own_family_and_roster_style() -> None:
    settings = enabled_references(pipeline_settings(), "qwen-image-2.1")
    settings = settings.model_copy(update={"default_generator": "qwen-image-2.1"})
    enhancer = FakeEnhancer(result=EnhancementResult(None, {"reason": "x"}))
    built, _, _ = stages(settings=settings, enhancer=enhancer)
    records, images = references_and_images(1)
    outcome = await built.prepare_prompt(
        context(generator="qwen-image-2.1"), tags_plan(), records, images
    )
    assert enhancer.calls[0]["generator_family"] == "qwen_image"
    assert outcome.generator_prompt.splitlines()[1] == "<image1> shows the hat1."


# --- the generator tokenizer budget in the stages (R-245) -----------------------------------


def budget_stages(factory: Any) -> ProductionGenerationStages:
    built, _, _ = stages()
    return ProductionGenerationStages(
        settings=built._settings,
        planner_settings=PLANNER,
        planner=object(),
        enhancer=None,
        clients=lambda _generator: GeneratorClients(
            FakeText(),  # type: ignore[arg-type]
            FakeReference(),  # type: ignore[arg-type]
        ),
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=factory,
    )


@pytest.mark.asyncio
async def test_the_prompt_lineage_records_which_tokenizer_measured_the_final_prompt() -> None:
    built, _, _ = stages()
    records, images = references_and_images()
    outcome = await built.prepare_prompt(context(), tags_plan(), records, images)
    measured = outcome.lineage["prompt_budget"]
    final_words = len(outcome.generator_prompt.split())
    assert measured["generator_prompt_tokens"] == final_words
    assert measured["limit"] == 512 and measured["tokenizer_manifest_sha256"] == "0" * 64
    assert measured["rule"] == "qwen_image21_raw"


@pytest.mark.parametrize(
    "code", ["prompt_tokenizer_setup_required", "generator_prompt_budget_unsupported"]
)
@pytest.mark.asyncio
async def test_a_tokenizer_setup_failure_is_a_fixed_code_not_a_cached_or_estimated_budget(
    code: str,
) -> None:
    attempts: list[str] = []
    healthy = word_budget_factory(pipeline_settings())

    def factory(generator_id: str) -> Any:
        attempts.append(generator_id)
        if len(attempts) == 1:
            raise PromptBudgetError(code, "detail with /private/path must not leak")
        return healthy(generator_id)

    built = budget_stages(factory)
    with pytest.raises(StageFailureError) as refused:
        await built.prepare_prompt(context(), tags_plan(), (), {})
    assert refused.value.code == code and "private" not in str(refused.value)
    # The failure is not cached: the next job builds again and (once installed) succeeds.
    outcome = await built.prepare_prompt(context(), tags_plan(), (), {})
    assert outcome.generator_prompt == PROMPT_TAGS and len(attempts) == 2
    await built.prepare_prompt(context(), tags_plan(), (), {})
    assert len(attempts) == 2  # A built budget is kept for the process.


@pytest.mark.asyncio
async def test_a_budget_that_differs_from_the_generators_identity_or_limit_is_refused() -> None:
    settings = pipeline_settings()
    client = settings.generators[GENERATOR].client
    wrong_identity = word_budget({**client.identity, "model": "other"}, 512)
    wrong_limit = word_budget(dict(client.identity), 511)
    for budget in (wrong_identity, wrong_limit):
        built = budget_stages(lambda _generator, budget=budget: budget)
        with pytest.raises(StageFailureError) as refused:
            await built.prepare_prompt(context(), tags_plan(), (), {})
        assert refused.value.code == "generator_token_budget_identity_mismatch"


@pytest.mark.asyncio
async def test_an_over_limit_plain_prompt_is_refused_with_the_tokenizer_code() -> None:
    built, _, _ = stages()
    with pytest.raises(StageFailureError) as refused:
        await built.prepare_prompt(context("word " * 513), tags_plan(), (), {})
    assert refused.value.code == "prompt_too_long"
    exact = await built.prepare_prompt(context("word " * 512), tags_plan(), (), {})
    assert exact.lineage["prompt_budget"]["generator_prompt_tokens"] == 512


@pytest.mark.asyncio
async def test_generate_call_measures_a_prompt_no_stage_measured() -> None:
    # The orchestrator's enhancement-timeout fallback sends ``submission.prompt`` unmeasured.
    built, text, reference = stages()
    with pytest.raises(StageFailureError) as refused:
        await built.generate_call(context(), GenerationCall(seed=1, n=1), "word " * 513, ())
    assert refused.value.code == "prompt_too_long"
    assert text.calls == [] and reference.calls == []
    await built.generate_call(context(), GenerationCall(seed=1, n=1), "word " * 512, ())
    assert len(text.calls) == 1


# --- generation (CL-13, CL-15) -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_with_references_uses_the_reference_client_in_send_order() -> None:
    built, text, reference = stages()
    chunk = await built.generate_call(
        context(), GenerationCall(seed=7, n=2), "prompt", (b"one", b"two")
    )
    assert text.calls == []
    prompt, fields = reference.calls[0]
    assert prompt == "prompt" and fields["references"] == (b"one", b"two")
    assert (fields["n"], fields["seed"], fields["size"]) == (2, 7, "1024x1024")
    assert chunk.seeds == (7, 8) and len(chunk.images) == 2 and len(chunk.sha256s) == 2


@pytest.mark.asyncio
async def test_a_text_call_uses_the_plain_client_and_never_the_reference_client() -> None:
    built, text, reference = stages()
    await built.generate_call(context(), GenerationCall(seed=3, n=1), "prompt", ())
    assert reference.calls == [] and text.calls[0][1] == {
        "size": "1024x1024",
        "n": 1,
        "seed": 3,
    }


@pytest.mark.asyncio
async def test_the_size_admission_resolved_reaches_the_generator_fields(tmp_path: Path) -> None:
    """R3-REQUEST-V2 B2: a non-default aspect ratio is sent as its ``output_geometry`` size,
    never as the profile ``request.size`` (labelled fake clients, no model)."""

    settings = pipeline_settings()
    service = make_service(tmp_path, settings=settings)[0]
    submission = service._resolve(GenerationSubmission(PROMPT_TAGS, aspect_ratio="16:9"))
    geometry = settings.generators[GENERATOR].output_geometry  # type: ignore[union-attr]
    assert geometry is not None and submission.size == geometry.aspect_sizes["16:9"]
    client = settings.generators[GENERATOR].client
    assert submission.size != client.request.size  # type: ignore[union-attr]
    ctx = StageContext(
        job_id=JOB, submission=submission, deadline_monotonic=1e12, cancelled=lambda: False
    )
    built, text, reference = stages(settings=settings)
    await built.generate_call(ctx, GenerationCall(seed=3, n=1), "prompt", ())
    await built.generate_call(ctx, GenerationCall(seed=4, n=1), "prompt", (b"one",))
    assert text.calls[0][1]["size"] == reference.calls[0][1]["size"] == submission.size
    await service.aclose()


@pytest.mark.asyncio
async def test_references_without_the_capability_fail_closed() -> None:
    text = FakeText()
    built = ProductionGenerationStages(
        settings=pipeline_settings(),
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=None,
        clients=lambda _g: GeneratorClients(text, None),  # type: ignore[arg-type]
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(pipeline_settings()),
    )
    with pytest.raises(StageFailureError) as raised:
        await built.generate_call(context(), GenerationCall(seed=1, n=1), "p", (b"x",))
    assert raised.value.code == "reference_generation_unavailable"
    assert text.calls == []


@pytest.mark.asyncio
async def test_clients_are_built_once_per_generator_and_closed_with_the_stages() -> None:
    built_for: list[str] = []
    text, reference = FakeText(), FakeReference()

    def factory(generator_id: str) -> GeneratorClients:
        built_for.append(generator_id)
        return GeneratorClients(text, reference)  # type: ignore[arg-type]

    enhancer = FakeEnhancer()
    built = ProductionGenerationStages(
        settings=enabled_references(pipeline_settings()),
        planner_settings=PLANNER,
        planner=object(),  # type: ignore[arg-type]
        enhancer=enhancer,  # type: ignore[arg-type]
        clients=factory,
        retrieval_client_factory=lambda: None,
        verifier=real_verifier(ScriptedTransport()),
        judge=None,
        dino_factory=lambda: None,
        prompt_budgets=word_budget_factory(pipeline_settings()),
    )
    for _ in range(2):
        await built.generate_call(context(), GenerationCall(seed=1, n=1), "p", ())
    assert built_for == [GENERATOR]
    await built.release(JOB)
    assert enhancer.closed == 1
    await built.aclose()
    assert text.closed and reference.closed and enhancer.closed == 2


def test_cl15_the_plain_generator_client_is_built_without_an_embedded_enhancer() -> None:
    source = inspect.getsource(runtime_module.build_production_stages)
    assert "with_enhancer=False" in source
    assert "with_enhancer" in inspect.signature(AsyncImageGenerationClient.from_resolved).parameters


# --- acceptance (CL-07 .. CL-09, DL-02) ---------------------------------------------------------


def acceptance_inputs() -> tuple[Any, ...]:
    candidates = (generation_candidate(0, "red"),)
    _, ledger = tags_ledger()
    references = (reference_item("R1", "blue", [ledger.requirements[0].id]),)
    return candidates, references, ledger


async def run_accept(built: ProductionGenerationStages, *, with_references: bool = True) -> Any:
    candidates, references, ledger = acceptance_inputs()
    plan = PlanOutcome(ledger, None, "qwen", "qwen-planner")
    ctx = StageContext(
        job_id=candidate_request_id("gen-job-1", 0).rsplit("-c", 1)[0],
        submission=resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, False),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
    )
    return await built.accept(
        ctx,
        plan,
        candidates=candidates,
        references=references if with_references else (),
        cap_reasons=(),
    )


@pytest.mark.asyncio
async def test_cl08_a_dino_factory_failure_is_unavailable_never_not_configured() -> None:
    def broken() -> Any:
        raise DinoIdentityClientError("service_key_unavailable")

    built, _, _ = stages(dino=broken, judge=ScriptedJudge())
    result = await run_accept(built)
    assert result.best.dino.status == "unavailable"
    assert result.best.dino.cause == "service_key_unavailable"

    def exploding() -> Any:
        raise RuntimeError("secret file path")

    other, _, _ = stages(dino=exploding, judge=ScriptedJudge())
    metric = (await run_accept(other)).best.dino
    assert (metric.status, metric.cause) == ("unavailable", "client_setup_failed")
    assert "secret" not in repr(metric)


@pytest.mark.asyncio
async def test_cl09_an_absent_dino_client_is_not_configured() -> None:
    built, _, _ = stages(dino=lambda: None, judge=ScriptedJudge())
    assert (await run_accept(built)).best.dino.status == "not_configured"


@pytest.mark.asyncio
async def test_cl07_the_dino_client_is_requested_for_each_acceptance() -> None:
    built_clients: list[int] = []

    def factory() -> Any:
        built_clients.append(1)
        return FailedDinoClient("dino_down")

    built, _, _ = stages(dino=factory, judge=ScriptedJudge())
    await run_accept(built)
    await run_accept(built)
    assert len(built_clients) == 2


def test_a_failed_dino_client_has_no_settings_and_reports_its_code() -> None:
    client = FailedDinoClient("dino_down")
    assert "dino_down" in repr(client)
    with pytest.raises(DinoIdentityClientError) as raised:
        asyncio.run(client.embed([]))
    assert raised.value.code == "dino_down"


@pytest.mark.asyncio
async def test_dl02_acceptance_gets_the_job_deadline_and_the_configured_judge_bounds() -> None:
    judge = ScriptedJudge()
    built, _, _ = stages(judge=judge)
    await run_accept(built)
    assert judge.calls and len(judge.calls[0]["images"]) >= 2
    settings = built._settings.acceptance
    assert settings.max_identity_references_per_call == 4


class RecordingEscalation:
    """Labelled double of the generation escalation: records the driver's calls only."""

    per_request = True

    def __init__(self) -> None:
        self.calls: list[str] = []

    def local_failed(self, report: Any, error: Any) -> bool | None:
        return False

    async def window_route(self, job_id: str) -> None:
        self.calls.append("window_route")

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        self.calls.append(f"record_local:{failed}")

    async def verify(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a usable local verdict must not be escalated")


async def accept_with_escalation(
    allow_cloud: bool, factory: Any, *, escalation: bool = True
) -> Any:
    built, _, _ = stages()
    built._escalation_factory = factory
    candidates, _, ledger = acceptance_inputs()
    ctx = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, allow_cloud),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
        escalation=escalation,
    )
    return await built.accept(
        ctx,
        PlanOutcome(ledger, None, "qwen", "qwen-planner"),
        candidates=candidates,
        references=(),
        cap_reasons=(),
    )


@pytest.mark.asyncio
async def test_the_escalation_is_composed_only_for_a_job_that_allows_the_cloud() -> None:
    composed: list[RecordingEscalation] = []

    def factory() -> RecordingEscalation:
        composed.append(RecordingEscalation())
        return composed[-1]

    await accept_with_escalation(False, factory)
    assert composed == []  # Decision 248.4 / 7.1: no cloud permission, no composition.
    result = await accept_with_escalation(True, factory)
    assert len(composed) == 1 and result.best is not None
    # A usable local verdict records one local success for the job; it is never window-routed.
    assert composed[0].calls == ["record_local:False"]


@pytest.mark.asyncio
async def test_a_count_reseed_round_composes_no_escalation() -> None:
    composed: list[RecordingEscalation] = []

    def factory() -> RecordingEscalation:
        composed.append(RecordingEscalation())
        return composed[-1]

    # Decision 295 F3 under 248.1: a reseed round's context withholds the job's one call.
    result = await accept_with_escalation(True, factory, escalation=False)
    assert composed == [] and result.best is not None


@pytest.mark.asyncio
async def test_a_profile_without_the_role_composes_no_escalation() -> None:
    result = await accept_with_escalation(True, lambda: None)
    assert result.best is not None


# --- retrieval passthrough ------------------------------------------------------------------------


def test_retrieval_carries_the_keyword_admission_causes_to_the_outcome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # C11 e4: the diagnostic causes travel beside the bundle (never inside its frozen body).
    from image_correction.generation_retrieval import GenerationRetrievalOutcome

    outcome = GenerationRetrievalOutcome(
        bundle=SimpleNamespace(references=()),  # type: ignore[arg-type]
        images={},
        service_bundle_bytes=None,
    )
    monkeypatch.setattr(runtime_module, "retrieve_generation_references", lambda *_, **__: outcome)
    built, _, _ = stages()
    causes = (("identity_unlisted", 2),)
    keywords = SimpleNamespace(
        requested=(), keywords=(), excluded=(), admission=causes, judge_candidates=()
    )
    plan = PlanOutcome(ledger_with_planner(), keywords, "qwen", "m")  # type: ignore[arg-type]
    result = built.retrieve(context(), plan, now=NOW, horizon=NOW, generator_max_reference_images=4)
    assert result.admission == causes and result.bundle is outcome.bundle


def test_retrieval_passes_the_job_id_the_cancel_flag_and_never_a_cloud_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    # Every non-cloud retrieval reads the frozen rights of its records (a canvas asset's cloud
    # grant, E1), so the outcome needs the two fields that read uses: no records, no service bundle.
    outcome = SimpleNamespace(service_bundle_bytes=None, bundle=SimpleNamespace(references=()))

    def retrieve(keyword_set: Any, **kwargs: Any) -> Any:
        seen.update(kwargs, keyword_set=keyword_set)
        return outcome

    monkeypatch.setattr(runtime_module, "retrieve_generation_references", retrieve)
    built, _, _ = stages()
    # Labelled empty keyword-set shape (C11 e4: with no admission causes).
    keywords = SimpleNamespace(
        requested=(), keywords=(), excluded=(), admission=(), judge_candidates=()
    )
    plan = PlanOutcome(ledger_with_planner(), keywords, "qwen", "m")  # type: ignore[arg-type]
    result = built.retrieve(context(), plan, now=NOW, horizon=NOW, generator_max_reference_images=4)
    assert result is outcome and seen["job_id"] == JOB
    assert seen["cloud_route"] is False and seen["generator_max_reference_images"] == 4
    assert seen["cancelled"]() is False and seen["keyword_set"] is keywords
    with pytest.raises(StageFailureError):
        built.retrieve(
            context(),
            PlanOutcome(ledger_with_planner(), None, "q", "m"),
            now=NOW,
            horizon=NOW,
            generator_max_reference_images=4,
        )


@pytest.mark.asyncio
async def test_the_second_look_budget_is_per_job_across_accept_passes_and_dropped_on_release() -> (
    None
):
    """Refrv F2: every accept pass of a job (a count_reseed round included) composes its stage
    over the job's one budget mapping, so the call cap and the timer outlive a pass; release
    drops the job's budget."""

    base = enabled_references(pipeline_settings())
    verification = base.retrieval.reference_verification
    second = verification.second_look.model_copy(update={"mode": "on", "max_calls_per_job": 1})
    chosen = base.model_copy(
        update={
            "retrieval": base.retrieval.model_copy(
                update={
                    "reference_verification": verification.model_copy(
                        update={"second_look": second}
                    )
                }
            )
        }
    )
    built, _, _ = stages(settings=chosen)
    first = built._second_look_stage()
    again = built._second_look_stage()
    assert first is not None and again is not None and first is not again
    assert first.budgets is again.budgets
    # Each pass carries the end of its own verification stage wall (it bounds the second look).
    wall = chosen.verification_stage_seconds
    assert first.wall_end is not None and again.wall_end is not None
    assert 0 < first.wall_end - time.monotonic() <= wall
    budget = first.budget_for(JOB)
    budget.calls = 1
    assert again.budget_for(JOB) is budget and again.budget_for(JOB).calls == 1
    assert again.budget_for("another-job") is not budget
    await built.release(JOB)
    assert JOB not in first.budgets and "another-job" in first.budgets
    off, _, _ = stages()
    assert off._second_look_stage() is None
    await built.aclose()
    await off.aclose()
