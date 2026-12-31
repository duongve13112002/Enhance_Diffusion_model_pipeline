"""R3-GEN-PLANNER: text-only planning for generation (R-206, decision 130 pre-mortem).

Fail-closed invariant under test (decision 1069): ``include_source_image`` applies to a call
that carries a source image. An edit without its image under ``include_source_image=true`` is
refused with ``planner_source_image_missing`` before admission, rendering or any provider
call; a text-to-image call plans from the text-only prompt. A provider never dereferences an
image the rendered prompt does not include, and the generation facade makes one service call
and returns a ledger bound to the exact original prompt.

Pre-mortem attack to test map (``gen-w1-premortem-gemini-20261009.md``, GEN-PLANNER; the
dispositions and the rejected items are in
``tasks/archive/closed-20261231/R3_GEN_PLANNER_TASK.md``). Every provider below is a labelled CPU
double; none of these tests is live inference.

- UNI-01: test_exact_slice_replies_complete_for_nfc_and_nfd
- UNI-02: test_inexact_excerpts_never_become_trusted and the two excerpt properties
- NEG-01/02: test_text_only_ledger_keeps_negative_and_count_kinds
- ID-01: test_plan_generation_prompt_makes_one_service_call
- ID-02: test_text_only_invocation_keeps_prompt_role_rules
- ID-03: test_rendered_prompt_binds_source_image_presence
- CON-01: test_provider_exception_releases_slot_and_queue
- CON-02: test_qwen_text_only_request_has_no_image_and_context_closes
- PROT-01: the qwen, gemini, claude and diagnostic text-only tests
- PROT-02: test_service_refuses_only_an_edit_without_its_image
- PROT-03: test_crlf_prompt_bytes_are_bound_unchanged (envelope bytes stay unchanged)
- FAIL-01: test_gemini_planner_requires_allow_cloud
- FAIL-02: test_review_ledger_is_returned_unchanged
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unicodedata
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.generation_planning import (
    MAX_EVIDENCE_ATTEMPTS,
    MAX_EVIDENCE_DIAGNOSTICS,
    GenerationPlanningError,
    generation_prompt_envelope,
    is_trusted_generation_ledger,
    plan_generation_prompt,
    planner_evidence,
)
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import AsyncQwenClient, OwnedRawResponse
from image_correction.qwen_requirement_provider import QwenRequirementPlannerProvider
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementPlannerPayload,
    analyse_planner_reply,
)
from image_correction.requirement_planner import (
    PLANNER_SOURCE_IMAGE_MISSING_CODE,
    PlannerBusyError,
    PlannerImage,
    PlannerProvider,
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    PlannerSourceImageMissingError,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient as ClaudeFakeClient
from tests.unit.claude_fixtures import client as claude_client
from tests.unit.claude_fixtures import message as claude_message
from tests.unit.test_gemini_flash_lite_planner import FakeModels
from tests.unit.test_gemini_flash_lite_planner import provider as gemini_provider
from tests.unit.test_gemini_flash_lite_planner import response as gemini_response
from tests.unit.test_requirement_planner import ScriptedProvider, descriptor, valid_payload

PROSE = "A red fox with exactly two tails and no hat."
PNG = b"\x89PNG\r\n\x1a\ntext-only-planner-image"


def source_image() -> PlannerImage:
    return PlannerImage(
        image_id="source-1",
        sha256=hashlib.sha256(PNG).hexdigest(),
        media_type="image/png",
        width=64,
        height=64,
        data=PNG,
    )


def envelope(
    raw: str, *, role: PromptRole = PromptRole.ORIGINAL, prompt_id: str = "original-1"
) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id=prompt_id,
        role=role,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def text_only_invocation(
    raw: str = PROSE, *, allow_cloud: bool = False
) -> RequirementPlanningInvocation:
    # The production format router, so structured prompts take the structured shortcut.
    return RequirementPlanningInvocation(
        edit_instruction=False,
        request_id="gen-planner-1",
        allow_cloud=allow_cloud,
        original_prompt=build_verified_prompt_envelope(
            request_id="gen-planner-1", role=PromptRole.ORIGINAL, raw_content=raw, evidence=None
        ),
        enhanced_prompt=None,
        source_image=None,
    )


def make_service(
    qwen: PlannerProvider,
    *,
    fallback: PlannerProvider | None = None,
    include_source_image: bool = False,
    max_concurrency: int = 2,
    max_queue_size: int = 8,
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=qwen,
        fallback=fallback,
        fallback_enabled=fallback is not None,
        max_concurrency=max_concurrency,
        max_queue_size=max_queue_size,
        include_source_image=include_source_image,
        primary_repair_attempts=0,
        max_attempts=4,
    )


def entity_reply(excerpts: tuple[tuple[int, str], ...], corrupt: Any = None) -> str:
    """Serialize explicitly authored synthetic entities; never interpret the request."""

    requirements = [
        {"segment": segment, "kind": "entity", "excerpt": excerpt, "atomic": True}
        for segment, excerpt in excerpts
    ]
    if corrupt is not None:
        requirements = corrupt(requirements)
    return json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": True,
            "requirements": requirements,
        }
    )


class EchoProvider:
    """Labelled wire double with caller-authored obligations; records the request."""

    def __init__(self, excerpts: tuple[tuple[int, str], ...], *, corrupt: Any = None) -> None:
        self.descriptor = descriptor(PlannerProviderKind.LOCAL)
        self.corrupt = corrupt
        self.excerpts = excerpts
        self.calls: list[tuple[PlannerAttemptKind, bool, bool]] = []
        self.original_texts: list[str] = []

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        prompt = kwargs["prompt"]
        invocation: RequirementPlanningInvocation = kwargs["invocation"]
        self.calls.append(
            (kwargs["attempt"], prompt.include_source_image, invocation.source_image is not None)
        )
        self.original_texts.append(invocation.original_prompt.raw_content)
        content = entity_reply(self.excerpts, self.corrupt)
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=content,
            sha256=hashlib.sha256(content.encode()).hexdigest(),
        )


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


@pytest.mark.parametrize(
    ("mode", "polarity", "job", "expected"),
    [
        ("required", "predicate", "generate", True),
        ("required", "predicate", "edit", False),
        ("required", "predicate", "correct", False),
        ("off", "predicate", "generate", False),
        ("required", "legacy", "generate", False),
    ],
)
@pytest.mark.asyncio
async def test_generation_profile_selects_the_inventory_only_for_checked_generation(
    mode: str, polarity: str, job: str, expected: bool, project_tmp: Path
) -> None:
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from tests.support.reviewed_fork_profile import required_language_fields
    from tests.unit.test_requirement_runtime import (
        _resolved,
        _unused_async_qwen_context,
        _unused_qwen_context,
    )

    class RecordingProvider(ScriptedProvider):
        async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
            prompt = kwargs["prompt"]
            assert prompt.inventories is expected
            assert ("negation_complete" in prompt.system_text) is expected
            return await super().complete(**kwargs)

    raw = _resolved(project_tmp).settings.model_dump(mode="python")
    raw["generation_pipeline"]["acceptance"]["predicate_negatives"] = polarity
    if mode == "required":
        raw["requirement_planner"]["language_fields"] = required_language_fields(reader=False)
    settings = RuntimeSettings.model_validate(raw)
    runtime = requirement_audit_runtime_from_settings(
        resolve_runtime_settings(settings, Path(__file__).resolve().parents[2]),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )
    provider = RecordingProvider(PlannerProviderKind.LOCAL, [valid_payload()] * 4)
    try:
        runtime.planner._primary = provider
        request = text_only_invocation().model_copy(
            update={
                "source_image": None if job == "generate" else source_image(),
                "edit_instruction": job == "edit",
            }
        )
        await runtime.planner.plan(request)
        assert provider.calls
    finally:
        runtime.close()


def test_source_image_field_is_required_but_nullable() -> None:
    with pytest.raises(ValidationError):
        RequirementPlanningInvocation(  # type: ignore[call-arg]
            edit_instruction=False,
            request_id="gen-planner-1",
            allow_cloud=False,
            original_prompt=envelope(PROSE),
        )
    assert text_only_invocation().source_image is None


@pytest.mark.parametrize("case", ["authoritative_role", "same_prompt_id"])
def test_text_only_invocation_keeps_prompt_role_rules(case: str) -> None:
    enhanced = envelope(
        "Add a blue collar.",
        role=PromptRole.ORIGINAL if case == "authoritative_role" else PromptRole.ENHANCED,
        prompt_id="enhanced-1" if case == "authoritative_role" else "original-1",
    )
    with pytest.raises(ValueError, match="enhanced prompt"):
        RequirementPlanningInvocation(
            edit_instruction=False,
            request_id="gen-planner-1",
            allow_cloud=False,
            original_prompt=envelope(PROSE),
            enhanced_prompt=enhanced,
            source_image=None,
        )


def test_rendered_prompt_binds_source_image_presence() -> None:
    work = text_only_invocation().model_copy(update={"source_image": source_image()})
    kwargs: dict[str, Any] = {
        "attempt": PlannerAttemptKind.NORMAL,
        "previous_content": None,
    }
    plain = render_requirement_planner_prompt(work, include_source_image=False, **kwargs)
    shown = render_requirement_planner_prompt(work, include_source_image=True, **kwargs)
    assert plain.include_source_image is False and shown.include_source_image is True
    assert "source_image" not in json.loads(plain.user_text)
    assert "source_image" in json.loads(shown.user_text)
    assert plain.sha256 != shown.sha256


@given(
    raw=st.text(alphabet=st.characters(categories=("L", "N", "Zs")), min_size=1, max_size=120),
)
def test_text_only_render_property(raw: str) -> None:
    assume(any(character.isalnum() for character in raw))
    work = text_only_invocation(raw)
    kwargs: dict[str, Any] = {
        "attempt": PlannerAttemptKind.NORMAL,
        "previous_content": None,
    }
    lost_edit = work.model_copy(update={"edit_instruction": True})
    with pytest.raises(PlannerSourceImageMissingError) as refused:
        render_requirement_planner_prompt(lost_edit, include_source_image=True, **kwargs)
    assert refused.value.code == PLANNER_SOURCE_IMAGE_MISSING_CODE
    try:
        plain = render_requirement_planner_prompt(work, include_source_image=False, **kwargs)
    except ValueError as error:
        assume("untyped prompt segment" not in str(error))
        raise
    assert render_requirement_planner_prompt(work, include_source_image=True, **kwargs) == plain
    assert plain.include_source_image is False
    assert "source_image" not in json.loads(plain.user_text)
    with_image = render_requirement_planner_prompt(
        work.model_copy(update={"source_image": source_image()}),
        include_source_image=True,
        **kwargs,
    )
    assert with_image.sha256 != plain.sha256


@pytest.mark.parametrize(
    ("include", "has_image"), [(False, False), (False, True), (True, True), (True, False)]
)
@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("raw", [PROSE, "entity:fox, attribute:red"])
def test_service_refuses_only_an_edit_without_its_image(
    include: bool, has_image: bool, edit: bool, raw: str
) -> None:
    provider = EchoProvider(((0, raw),))
    service = make_service(provider, include_source_image=include)
    work = text_only_invocation(raw).model_copy(update={"edit_instruction": edit})
    if has_image:
        work = work.model_copy(update={"source_image": source_image()})
    if include and edit and not has_image:
        # Refused even when the structured shortcut could answer without a provider.
        with pytest.raises(PlannerSourceImageMissingError, match=PLANNER_SOURCE_IMAGE_MISSING_CODE):
            run(service.plan(work))
        assert provider.calls == []
        assert service.snapshot().admitted == 0 and service.snapshot().rejected == 0
        return
    result = run(service.plan(work))
    assert result.decision in set(PlannerServiceDecision)
    # The rendered prompt shows SOURCE exactly when the service says so and the call has it.
    assert {shown for _attempt, shown, _present in provider.calls} <= {include and has_image}


def test_missing_image_error_survives_copy_and_pickle() -> None:
    import copy
    import pickle

    error = PlannerSourceImageMissingError()
    for clone in (copy.copy(error), pickle.loads(pickle.dumps(error))):
        assert isinstance(clone, PlannerSourceImageMissingError)
        assert clone.code == PLANNER_SOURCE_IMAGE_MISSING_CODE
        assert str(clone) == str(error)


def test_facade_plans_from_text_on_a_service_that_shows_source() -> None:
    provider = EchoProvider(((0, PROSE),))
    service = make_service(provider, include_source_image=True)
    ledger = run(
        plan_generation_prompt(
            service, request_id="gen-1", original_prompt=PROSE, allow_cloud=False
        )
    )
    assert is_trusted_generation_ledger(ledger) and ledger.edit_job is None
    assert provider.calls == [(PlannerAttemptKind.NORMAL, False, False)]


def test_plan_generation_prompt_makes_one_service_call(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = EchoProvider(((0, PROSE),))
    service = make_service(provider)
    real_plan = service.plan
    seen: list[RequirementPlanningInvocation] = []

    async def spy(invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        seen.append(invocation)
        return await real_plan(invocation)

    monkeypatch.setattr(service, "plan", spy)
    ledger = run(
        plan_generation_prompt(
            service, request_id="gen-1", original_prompt=PROSE, allow_cloud=False
        )
    )
    assert len(seen) == 1
    only = seen[0]
    assert only.source_image is None and only.enhanced_prompt is None
    assert only.original_prompt.raw_content == PROSE and only.allow_cloud is False
    assert [attempt for attempt, _shown, _present in provider.calls] == [PlannerAttemptKind.NORMAL]
    assert provider.calls[0][1:] == (False, False)
    assert is_trusted_generation_ledger(ledger) and ledger.enhanced_prompt_id is None
    assert ledger.original_prompt_sha256 == hashlib.sha256(PROSE.encode()).hexdigest()
    # The ledger is frozen; reuse by later stages is a GEN-PIPELINE acceptance test.
    with pytest.raises(ValidationError):
        ledger.status = LedgerStatus.NEEDS_REVIEW  # type: ignore[misc]


TAGS = "entity:fox, attribute:red"


@pytest.mark.parametrize("raw", [TAGS, "fox, red, snow", '{"subject": "a red fox"}'])
def test_a_structured_style_prompt_goes_through_the_planner_for_generation(raw: str) -> None:
    """Decision 247 (R-244): no planner-less shortcut, so the ledger names a planner identity
    and the job can pass. Correction also requires the configured model reading."""

    provider = EchoProvider(((0, raw),))
    ledger = run(
        plan_generation_prompt(
            make_service(provider), request_id="gen-1", original_prompt=raw, allow_cloud=False
        )
    )
    assert len(provider.calls) >= 1 and provider.original_texts[0] == raw
    assert ledger.planner_attempts, "a structured shortcut ledger records no model attempt"
    assert ledger.planner_attempts[0].provider_id == provider.descriptor.provider_id
    assert ledger.original_prompt_sha256 == hashlib.sha256(raw.encode()).hexdigest()
    shortcut = EchoProvider(((0, raw),))
    result = run(make_service(shortcut).plan(text_only_invocation(raw)))
    assert shortcut.calls and result.ledger.planner_attempts


def test_the_generation_envelope_has_the_identity_of_the_routed_one_but_no_declared_format() -> (
    None
):
    routed = build_verified_prompt_envelope(
        request_id="gen-1", role=PromptRole.ORIGINAL, raw_content=TAGS, evidence=None
    )
    declared = generation_prompt_envelope("gen-1", PromptRole.ORIGINAL, TAGS)
    assert routed.declared_format is PromptFormat.TAGS
    assert declared.declared_format is PromptFormat.NATURAL_LANGUAGE
    assert (declared.prompt_id, declared.sha256) == (routed.prompt_id, routed.sha256)


def test_plan_generation_prompt_argument_contracts() -> None:
    service = make_service(EchoProvider(((0, PROSE),)))
    good: dict[str, Any] = {"request_id": "gen-1", "original_prompt": PROSE, "allow_cloud": False}
    with pytest.raises(TypeError):
        run(plan_generation_prompt(cast(Any, object()), **good))
    for field, value in (("allow_cloud", 1), ("original_prompt", b"fox"), ("request_id", 7)):
        with pytest.raises(TypeError):
            run(plan_generation_prompt(service, **{**good, field: value}))
    for field, value in (("original_prompt", "   "), ("request_id", "bad id!")):
        with pytest.raises(ValueError):
            run(plan_generation_prompt(service, **{**good, field: value}))


def test_plan_generation_prompt_rejects_unbound_ledger() -> None:
    class Substituting(RequirementPlannerService):
        """Labelled double: plans another prompt, another prompt id or an enhanced identity."""

        mode = "other_id"

        async def plan(
            self, invocation: RequirementPlanningInvocation
        ) -> RequirementPlanningResult:
            raw = invocation.original_prompt.raw_content
            if self.mode == "other_id":
                # Same text, but the prompt id derives from a different request id.
                return await super().plan(text_only_invocation(raw))
            other = invocation.model_copy(
                update={
                    "original_prompt": build_verified_prompt_envelope(
                        request_id=invocation.request_id,
                        role=PromptRole.ORIGINAL,
                        raw_content="A blue cup." if self.mode == "other_text" else raw,
                        evidence=None,
                    )
                }
            )
            if self.mode == "enhanced_identity":
                other = other.model_copy(
                    update={
                        "enhanced_prompt": envelope(
                            "Add dusk.", role=PromptRole.ENHANCED, prompt_id="enh-1"
                        )
                    }
                )
            return await super().plan(other)

    for mode in ("other_id", "other_text", "enhanced_identity"):
        service = make_requirement_planner_service(
            Substituting,
            qwen=EchoProvider(((0, PROSE),)),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        )
        service.mode = mode
        with pytest.raises(GenerationPlanningError):
            run(
                plan_generation_prompt(
                    service, request_id="gen-1", original_prompt=PROSE, allow_cloud=False
                )
            )


def test_planner_evidence_records_outcomes_and_codes_but_no_text() -> None:
    """R3-PLANNER-DIAG: an untrusted ledger must say why, without retaining prompt or reply text."""

    secret = "private prompt words"
    ledger = run(
        plan_generation_prompt(
            make_service(EchoProvider(((0, PROSE),))),
            request_id="gen-1",
            original_prompt=PROSE,
            allow_cloud=False,
        )
    )
    digest = "a" * 64
    # One unbound excerpt plus model-declared complete/atomic coverage: one binding refusal.
    analysis = analyse_planner_reply(
        envelope(PROSE),
        RequirementPlannerPayload.model_validate(
            {
                "contract_version": "5",
                "source_selectors": [],
                "coverage_complete": True,
                "stage": "requirement_planning",
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "blue collar", "atomic": True},
                    {"segment": 0, "kind": "global", "excerpt": PROSE, "atomic": True},
                ],
            }
        ),
    )
    attempts = (
        PlannerAttemptEvidence(
            provider_id="qwen",
            model_id="planner",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
            response_sha256=digest,
            **analysis.evidence_fields(),
        ),
        PlannerAttemptEvidence(
            provider_id="qwen",
            model_id="planner",
            attempt=PlannerAttemptKind.REPAIR,
            outcome=PlannerAttemptOutcome.RESPONSE_FAILURE,
            qwen_failure_code=PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        ),
    )
    diagnostics = (
        LedgerDiagnostic(code="planner_segment_not_atomic", message=secret),
        LedgerDiagnostic(code="trusted_ledger_incomplete", message=secret),
    )
    untrusted = ledger.model_copy(
        update={
            "status": LedgerStatus.NEEDS_REVIEW,
            "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
            "planner_attempts": attempts,
            "diagnostics": diagnostics,
        }
    )
    evidence = planner_evidence(untrusted)
    assert evidence["trusted"] is False
    assert evidence["ledger_status"] == "needs_review"
    assert evidence["coverage_verdict"] == "needs_review"
    assert evidence["diagnostic_codes"] == [
        "planner_segment_not_atomic",
        "trusted_ledger_incomplete",
    ]
    first, second = evidence["attempts"]
    assert (first["attempt"], first["outcome"]) == ("normal", "incomplete_coverage")
    assert first["response_sha256"] == digest
    assert (first["unmatched_excerpt_count"], first["uncovered_word_segment_count"]) == (1, 0)
    assert first["detail"]["blocking_issue_count"] == 1
    assert "qwen_failure_code" not in first
    assert (second["attempt"], second["outcome"]) == ("repair", "response_failure")
    assert second["qwen_failure_code"] == "truncated_response"
    assert evidence["requirement_count"] == len(untrusted.requirements)
    dumped = json.dumps(evidence)
    assert secret not in dumped and PROSE not in dumped


def test_planner_evidence_is_bounded() -> None:
    ledger = run(
        plan_generation_prompt(
            make_service(EchoProvider(((0, PROSE),))),
            request_id="gen-1",
            original_prompt=PROSE,
            allow_cloud=False,
        )
    )
    attempt = PlannerAttemptEvidence(
        provider_id="qwen",
        model_id="planner",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.PROVIDER_FAILURE,
    )
    diagnostic = LedgerDiagnostic(code="trusted_ledger_incomplete", message="x")
    many = ledger.model_copy(
        update={
            "planner_attempts": (attempt,) * (MAX_EVIDENCE_ATTEMPTS + 5),
            "diagnostics": (diagnostic,) * (MAX_EVIDENCE_DIAGNOSTICS + 5),
        }
    )
    evidence = planner_evidence(many)
    assert len(evidence["attempts"]) == MAX_EVIDENCE_ATTEMPTS
    assert len(evidence["diagnostic_codes"]) == MAX_EVIDENCE_DIAGNOSTICS


def test_crlf_prompt_bytes_are_bound_unchanged() -> None:
    raw = "A red fox.\r\nWith two tails."
    provider = EchoProvider(((0, "A red fox."), (1, "With two tails.")))
    ledger = run(
        plan_generation_prompt(
            make_service(provider), request_id="gen-1", original_prompt=raw, allow_cloud=False
        )
    )
    assert provider.original_texts[0] == raw
    assert ledger.original_prompt_sha256 == hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_review_ledger_is_returned_unchanged() -> None:
    qwen = ScriptedProvider(
        PlannerProviderKind.LOCAL, [PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED)]
    )
    ledger = run(
        plan_generation_prompt(
            make_service(qwen), request_id="gen-1", original_prompt=PROSE, allow_cloud=False
        )
    )
    assert ledger.status is LedgerStatus.NEEDS_REVIEW and not is_trusted_generation_ledger(ledger)
    assert [item.outcome for item in ledger.planner_attempts] == [
        PlannerAttemptOutcome.DEADLINE_EXCEEDED
    ]


def test_text_only_ledger_keeps_negative_and_count_kinds() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload()])
    ledger = run(
        plan_generation_prompt(
            make_service(qwen), request_id="gen-1", original_prompt=PROSE, allow_cloud=False
        )
    )
    kinds = {item.text: item.kind.value for item in ledger.requirements}
    assert kinds["no hat"] == "negative" and kinds["exactly two tails"] == "count"


def test_provider_exception_releases_slot_and_queue() -> None:
    class Exploding(EchoProvider):
        explode = True

        async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
            if self.explode:
                self.explode = False
                raise RuntimeError("unexpected provider bug")
            return await super().complete(**kwargs)

    service = make_service(Exploding(((0, PROSE),)), max_concurrency=1, max_queue_size=0)

    async def scenario() -> None:
        with pytest.raises(RuntimeError, match="unexpected provider bug"):
            await service.plan(text_only_invocation())
        assert service.snapshot().active == 0
        # A leaked admission counter would make this second call a PlannerBusyError.
        try:
            await service.plan(text_only_invocation())
        except PlannerBusyError:  # pragma: no cover - the failure being guarded
            pytest.fail("planner queue capacity leaked after a provider exception")

    run(scenario())


def test_qwen_text_only_request_has_no_image_and_context_closes() -> None:
    events: list[str] = []
    calls: list[dict[str, Any]] = []

    class Client:
        async def request_inline_completion(self, **kwargs: Any) -> OwnedRawResponse:
            calls.append(kwargs)
            content = entity_reply(((0, PROSE),))
            return OwnedRawResponse(
                owner_run_id=kwargs["owner_run_id"],
                stage=kwargs["stage"],
                content=content,
                sha256=hashlib.sha256(content.encode()).hexdigest(),
                utf8_bytes=len(content.encode()),
                response_id="double-response",
                model=descriptor(PlannerProviderKind.LOCAL).model_id,
                finish_reason="stop",
            )

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        events.append("enter")
        try:
            yield cast(AsyncQwenClient, Client())
        finally:
            events.append("exit")

    provider = QwenRequirementPlannerProvider(
        descriptor=descriptor(PlannerProviderKind.LOCAL),
        client_context=context,
        request_timeout_seconds=30.0,
    )
    ledger = run(
        plan_generation_prompt(
            make_service(provider), request_id="gen-1", original_prompt=PROSE, allow_cloud=False
        )
    )
    assert ledger.status is LedgerStatus.COMPLETE
    assert len(calls) == 1 and tuple(calls[0]["images"]) == ()
    # The VLM client context is fully exited before planning returns (8 GB residency order).
    assert events == ["enter", "exit"]


def gemini_planner_scenario(allow_cloud: bool) -> tuple[Any, Any]:
    # Decision 1011: Gemini is the one planner backend; no local attempt precedes it.
    models = FakeModels(gemini_response(valid_payload()))
    raw, factory, loader = gemini_provider(models)
    ledger = run(
        plan_generation_prompt(
            make_service(raw),
            request_id="gen-1",
            original_prompt=PROSE,
            allow_cloud=allow_cloud,
        )
    )
    assert factory.models is models and loader is not None
    return ledger, models


def test_gemini_text_only_request_has_single_text_part() -> None:
    ledger, models = gemini_planner_scenario(True)
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.planner_attempts[-1].attempt is PlannerAttemptKind.NORMAL
    parts = models.calls[0]["contents"].parts
    assert len(parts) == 1 and "source_image" not in json.loads(parts[0].text)


def test_gemini_planner_requires_allow_cloud() -> None:
    ledger, models = gemini_planner_scenario(False)
    assert models.calls == []
    assert ledger.status is LedgerStatus.NEEDS_REVIEW
    assert PlannerAttemptKind.FALLBACK not in {item.attempt for item in ledger.planner_attempts}


def test_claude_text_only_request_has_single_text_block(tmp_path: Path) -> None:
    from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider

    fake = ClaudeFakeClient(claude_message(valid_payload()))
    transport, _ledger, factory = claude_client(tmp_path, fake=fake)
    service = make_service(ClaudeRequirementPlannerProvider(transport))
    ledger = run(
        plan_generation_prompt(service, request_id="gen-1", original_prompt=PROSE, allow_cloud=True)
    )
    assert ledger.status is LedgerStatus.COMPLETE and len(factory.client.calls) == 1
    (block,) = factory.client.calls[0]["messages"][0]["content"]
    assert block["type"] == "text" and "source_image" not in json.loads(block["text"])


def test_providers_refuse_include_without_image(tmp_path: Path) -> None:
    from image_correction.claude_requirement_provider import ClaudeRequirementPlannerProvider

    shown = text_only_invocation(allow_cloud=True).model_copy(
        update={"source_image": source_image()}
    )
    prompt = render_requirement_planner_prompt(
        shown,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=True,
    )
    fallback_prompt = render_requirement_planner_prompt(
        shown,
        attempt=PlannerAttemptKind.FALLBACK,
        previous_content=None,
        include_source_image=True,
    )
    bare = text_only_invocation(allow_cloud=True)
    entered: list[str] = []

    @asynccontextmanager
    async def context(_deadline: float, _work_deadline: float) -> AsyncIterator[AsyncQwenClient]:
        entered.append("enter")
        yield cast(AsyncQwenClient, object())

    qwen = QwenRequirementPlannerProvider(
        descriptor=descriptor(PlannerProviderKind.LOCAL),
        client_context=context,
        request_timeout_seconds=30.0,
    )
    with pytest.raises(PlannerSourceImageMissingError):
        run(qwen.complete(invocation=bare, prompt=prompt, attempt=PlannerAttemptKind.NORMAL))
    assert entered == []

    models = FakeModels(gemini_response())
    raw, factory, loader = gemini_provider(models)
    with pytest.raises(PlannerSourceImageMissingError):
        run(
            raw.complete(invocation=bare, prompt=fallback_prompt, attempt=PlannerAttemptKind.NORMAL)
        )
    assert loader.calls == 0 and models.calls == [] and factory.clients == []

    transport, _ledger, claude_factory = claude_client(tmp_path)
    with pytest.raises(PlannerSourceImageMissingError):
        run(
            ClaudeRequirementPlannerProvider(transport).complete(
                invocation=bare, prompt=prompt, attempt=PlannerAttemptKind.NORMAL
            )
        )
    assert claude_factory.calls == []


def test_diagnostic_planner_stage_accepts_text_only_invocation() -> None:
    from image_correction.vlm_diagnostic import planner_stage

    stage_kwargs: dict[str, Any] = {}
    request, _validator = planner_stage(
        text_only_invocation(), include_source_image=False, **stage_kwargs
    )
    assert request.images == ()
    same, _validator = planner_stage(
        text_only_invocation(), include_source_image=True, **stage_kwargs
    )
    assert same == request
    with pytest.raises(PlannerSourceImageMissingError):
        planner_stage(
            text_only_invocation().model_copy(update={"edit_instruction": True}),
            include_source_image=True,
            **stage_kwargs,
        )


def test_correction_gate_refuses_text_only_planning_invocation(tmp_path: Path) -> None:
    from image_correction.correction_gate import CorrectionGateInvocation
    from tests.unit.test_correction_gate import _gate_invocation

    invocation = _gate_invocation(tmp_path)
    with pytest.raises(ValueError, match="planning image is missing"):
        CorrectionGateInvocation(
            request=invocation.request,
            planning=invocation.planning.model_copy(update={"source_image": None}),
            audit=invocation.audit,
        )


VIETNAMESE = "một phòng khách hiện đại với chiếc ghế gỗ sồi"


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_exact_slice_replies_complete_for_nfc_and_nfd(form: str) -> None:
    raw = unicodedata.normalize(form, VIETNAMESE)
    provider = EchoProvider(((0, raw),))
    ledger = run(
        plan_generation_prompt(
            make_service(provider), request_id="gen-1", original_prompt=raw, allow_cloud=False
        )
    )
    assert is_trusted_generation_ledger(ledger) and len(provider.calls) == 1
    assert [item.text for item in ledger.requirements] == [raw]


@pytest.mark.parametrize("case", ["auto_corrected", "renormalized"])
def test_excerpt_binding_allows_only_exact_nfc_equivalence(case: str) -> None:
    if case == "auto_corrected":
        raw, original, replacement = (
            "a futuristic hovvercraft over water",
            "hovvercraft",
            "hovercraft",
        )
    else:
        raw = unicodedata.normalize("NFD", VIETNAMESE)
        original = raw
        replacement = unicodedata.normalize("NFC", original)
    assert original != replacement

    def corrupt(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {**item, "excerpt": replacement} if item["excerpt"] == original else item
            for item in requirements
        ]

    ledger = run(
        plan_generation_prompt(
            make_service(EchoProvider(((0, original),), corrupt=corrupt)),
            request_id="gen-1",
            original_prompt=raw,
            allow_cloud=False,
        )
    )
    if case == "auto_corrected":
        assert not is_trusted_generation_ledger(ledger)
        assert ledger.status is LedgerStatus.NEEDS_REVIEW
        assert ledger.coverage_verdict is CoverageVerdict.NEEDS_REVIEW
        assert ledger.requirements == ()
    else:
        assert is_trusted_generation_ledger(ledger)
        assert [item.text for item in ledger.requirements] == [raw]


_LETTERS = st.sampled_from("abcdefgéèêàạảđơưốộ")
# No word may be a substring of another: an excerpt binds to its first occurrence, so
# "a" beside "aa" is ambiguous in every planner (an existing rule, not this task's).
_WORDS = st.lists(
    st.text(alphabet=_LETTERS, min_size=1, max_size=8), min_size=1, max_size=6, unique=True
).filter(lambda words: not any(a != b and a in b for a in words for b in words))


@given(words=_WORDS)
def test_exact_slices_always_complete_property(words: list[str]) -> None:
    raw = " ".join(words)
    provider = EchoProvider(tuple((0, word) for word in words))
    ledger = run(
        plan_generation_prompt(
            make_service(provider), request_id="gen-1", original_prompt=raw, allow_cloud=False
        )
    )
    assert is_trusted_generation_ledger(ledger) and len(provider.calls) == 1
    assert {item.text for item in ledger.requirements} == set(words)


@given(words=_WORDS, victim=st.integers(min_value=0, max_value=5))
def test_inexact_excerpt_never_completes_property(words: list[str], victim: int) -> None:
    raw = " ".join(words)
    target = words[victim % len(words)]

    def corrupt(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # "Z" is outside the prompt alphabet, so the changed excerpt is never a slice.
        return [
            {**item, "excerpt": item["excerpt"] + "Z"} if item["excerpt"] == target else item
            for item in requirements
        ]

    ledger = run(
        plan_generation_prompt(
            make_service(EchoProvider(tuple((0, word) for word in words), corrupt=corrupt)),
            request_id="gen-1",
            original_prompt=raw,
            allow_cloud=False,
        )
    )
    assert not is_trusted_generation_ledger(ledger)
    assert all(item.text in raw for item in ledger.requirements)
