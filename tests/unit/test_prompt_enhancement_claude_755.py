"""Decision 755 generation rewrite through production composition and a synthetic ledger."""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from image_correction import claude_arm_manifest, claude_escalation
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_client import (
    ClaudeStageClient,
    ClaudeStageCompletion,
    ClaudeStageRequest,
)
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.config import ResolvedRuntimeSettings
from image_correction.immutables import deep_thaw
from image_correction.model_text_reader import ModelTextReader
from image_correction.paths import ProjectPaths
from image_correction.prompt_enhancement import (
    SAME_INTENT_STAGE,
    EnhancementResult,
    PromptEnhancer,
)
from image_correction.qwen_client import InlineImageAttachment
from tests.support.generation_media import fixture_media_authority
from tests.support.model_text import clear_reader, reading_job
from tests.unit.claude_fixtures import FakeClient, client, image, message, unrestricted_usd
from tests.unit.test_claude_primary_rewrite_755 import FakeManifest
from tests.unit.test_named_primary_window_755 import (
    NEW,
    REWRITE,
    book,
    closed_old_window,
    rows,
    settle,
)
from tests.unit.test_named_reference_verify_755 import ROOT, load, r6e_document
from tests.unit.test_prompt_enhancement_modes import (
    GeneratorTokenizerDouble,
    rewrite,
    trusted_ledger,
)

ORIGINAL = "a red kite over a rice field"
CANDIDATE = "Above the rice field, a red kite flies."


class RewriteAndVerdictDouble(FakeClient):
    def __init__(self, verdict: str) -> None:
        super().__init__()
        self.verdict = verdict

    async def create(self, **kwargs: Any) -> Any:
        request = json.loads(kwargs["messages"][0]["content"][-1]["text"])
        if "rewritten_prompt" not in request:
            # Decision 1090: the committed V04 template sends the reference's name with the prompt.
            assert request == {"original_prompt": ORIGINAL, "referenced_names": ["reference"]}
            if self.verdict == "invalid":
                content = json.dumps({"prompt": CANDIDATE})
            else:
                content = rewrite(ORIGINAL if self.verdict == "unchanged" else CANDIDATE)
        else:
            assert request["original_prompt"] == ORIGINAL
            assert request["rewritten_prompt"] == CANDIDATE
            content = json.dumps(
                {
                    "request_sha256": request["request_sha256"],
                    "verdict": self.verdict,
                    "reason": f"the judge says {self.verdict}",
                }
            )
        self.reply = message(content, model=kwargs["model"])
        return await super().create(**kwargs)


class RecordingController(ClaudeEscalationController):
    """Labelled recording double that delegates admission and booking to the real controller."""

    def __init__(self, transport: ClaudeStageClient, ledger: ClaudeCallLedger) -> None:
        super().__init__(transport, ledger, allow_cloud=True)
        self.requests: list[ClaudeStageRequest] = []

    async def complete[T](
        self,
        request: ClaudeStageRequest,
        validator: Callable[[Mapping[str, Any]], T],
        **kwargs: Any,
    ) -> ClaudeStageCompletion[T]:
        self.requests.append(request)
        return await super().complete(request, validator, **kwargs)


@pytest.fixture
def resolved(tmp_path: Path, request: pytest.FixtureRequest) -> ResolvedRuntimeSettings:
    old, digest = closed_old_window(tmp_path)
    document = r6e_document()
    document["generation_pipeline"]["enhancement"]["mode"] = "vlm"
    if hasattr(request, "param"):
        document["claude"]["response_format_mode"] = request.param
        # Decision 1011: a backend may not declare stricter structured output than its Claude roles.
        for backend in document["vlm_backends"].values():
            if backend["provider"] == "claude" and request.param == "prompt_only":
                backend["capabilities"]["structured_output"] = "prompt_only"
    ledger = document["claude"]["ledger"]
    ledger["path"] = f"runs/{NEW}.sqlite3"
    # The temp window is fresh and never rebinds an existing operator ledger.
    ledger.pop("budget_binding_migration_from_sha256", None)
    ledger["predecessor_window"].update(ledger_path=old.ledger.path, budget_sha256=digest)
    budget = document["claude"]["escalation"]["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    # The worktree supplies the approved prompts. The injected controller owns the tmp ledger.
    return ResolvedRuntimeSettings(load(document), ProjectPaths(ROOT), {}, {}, {})


def compose(resolved: ResolvedRuntimeSettings) -> PromptEnhancer:
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None
    reader = cast(Callable[[], ModelTextReader], clear_reader)()
    return PromptEnhancer.from_resolved(
        resolved, generation=pipeline.enhancement, model_text_reader=reader
    )


async def enhance(
    enhancer: PromptEnhancer,
    *,
    merged_candidate: str | None = None,
    allow_cloud: bool = True,
    reference_granted: bool = True,
    cancelled: Callable[[], bool] = lambda: False,
) -> EnhancementResult:
    reference = image()
    attachment = InlineImageAttachment(
        "reference",
        "reference-1",
        reference.sha256,
        reference.media_type,
        reference.width,
        reference.height,
        reference.data,
    )
    tokenizer = GeneratorTokenizerDouble()
    ledger = trusted_ledger(ORIGINAL, (("entity", "a red kite"), ("global", "over a rice field")))
    return await enhancer.enhance(
        ORIGINAL,
        supplied=None,
        ledger=ledger,
        budget=tokenizer,
        generator_identity=tokenizer.identity,
        generator_limit=tokenizer.limit,
        request_id="rewrite-job-enh",
        escalation_job_id="rewrite-job",
        generator_family="flux2",
        references=(attachment,),
        merged_candidate=merged_candidate,
        merged_image_references=None if merged_candidate is None else (),
        merged_structured_only=False,
        allow_cloud=allow_cloud,
        media_authority=replace(
            fixture_media_authority(
                "rewrite-job",
                hashlib.sha256(ORIGINAL.encode()).hexdigest(),
                (attachment.sha256,) if reference_granted else (),
            ),
            cancelled=cancelled,
        ),
    )


@pytest.mark.parametrize("resolved", ["json_schema", "prompt_only"], indirect=True)
@pytest.mark.parametrize("verdict", ["unchanged", "same", "different", "invalid"])
async def test_from_resolved_claude_rewrites_and_books_named_role(
    resolved: ResolvedRuntimeSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    settings = resolved.settings.claude
    assert settings is not None and settings.escalation.named_primary_roles is not None
    manifest = FakeManifest(settings.escalation.named_primary_roles.job_manifest_sha256)
    fake = RewriteAndVerdictDouble(verdict)
    transport, ledger, _ = client(tmp_path, configured=settings, fake=fake)
    controller = RecordingController(transport, ledger)

    def controller_for_role(runtime: ResolvedRuntimeSettings, role: str) -> RecordingController:
        assert runtime is resolved and role == REWRITE
        return controller

    monkeypatch.setattr(
        claude_escalation, "escalation_controller_from_settings", controller_for_role
    )
    monkeypatch.setattr(claude_arm_manifest, "load_named_primary_manifest", lambda *_: manifest)
    enhancer = compose(resolved)
    assert enhancer.mode == "vlm"
    assert not enhancer.can_check_with_vlm

    with reading_job(ORIGINAL, allow_cloud=True):
        result = await enhance(enhancer)
    reasons = {
        "unchanged": "preservation_proven",
        "same": "same_intent_verified",
        "different": "same_intent_different",
        "invalid": "invalid_output",
    }
    assert result.lineage["reason"] == reasons[verdict]
    prompts = {"unchanged": ORIGINAL, "same": CANDIDATE, "different": None, "invalid": None}
    assert result.enhanced_prompt == prompts[verdict]
    assert result.lineage["enhancer_provider_id"] == "claude"
    checked = verdict in {"same", "different"}
    assert result.lineage["verification_calls"] == int(checked)
    request = controller.requests[0]
    assert request.role == REWRITE
    (attachment,) = request.images
    assert (attachment.label, attachment.data) == ("REFERENCE:1", image().data)
    if checked:
        check = controller.requests[1]
        assert resolved.settings.vlm is not None
        assert check.role == REWRITE and check.prompt_revision == SAME_INTENT_STAGE
        assert not check.images
        assert (
            check.max_output_tokens
            == resolved.settings.vlm.enhancement.same_intent.max_output_tokens
        )
    if verdict == "different":
        # Decision 567: the committed composition carries ``prompt_text_record.enabled: false``,
        # so the refused rewrite's text stays out of the record; its digest stays.
        pipeline = resolved.settings.generation_pipeline
        assert pipeline is not None and pipeline.prompt_text_record.enabled is False
        record = result.lineage["same_intent"]
        assert record["verdict"] == "different" and record["reason"]
        assert not {key for key in record if key.startswith("rejected_candidate")}
        assert CANDIDATE not in json.dumps(result.lineage, ensure_ascii=False)
    count = 1 + int(checked)
    assert len(fake.calls) == count
    assert rows(tmp_path) == [(REWRITE, "succeeded")] * count
    if settings.response_format_mode == "prompt_only":
        for sent, stage in zip(fake.calls, controller.requests, strict=True):
            assert "one bare JSON object" in sent["system"]
            blocks = sent["messages"][0]["content"]
            assert json.loads(blocks[-2]["text"].split("\n", 1)[1]) == deep_thaw(stage.schema)

    # A merged candidate requesting a VLM check needs its own session.
    merged = await enhance(enhancer, merged_candidate=ORIGINAL)
    assert merged.enhanced_prompt is None
    assert merged.lineage["reason"] == "enhancer_instance_unavailable"
    assert len(controller.requests) == count


@pytest.mark.parametrize(("order", "sent"), [("reader_first", 1), ("same_intent_first", 2)])
async def test_a_reader_refusal_refuses_the_claude_rewrite_in_both_orders(
    resolved: ResolvedRuntimeSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    order: str,
    sent: int,
) -> None:
    """This route keeps no timing record, so the reader's refusal has no second guard."""

    settings = resolved.settings.claude
    assert settings is not None and settings.escalation.named_primary_roles is not None
    manifest = FakeManifest(settings.escalation.named_primary_roles.job_manifest_sha256)
    fake = RewriteAndVerdictDouble("same")
    transport, ledger, _ = client(tmp_path, configured=settings, fake=fake)
    controller = RecordingController(transport, ledger)
    monkeypatch.setattr(
        claude_escalation, "escalation_controller_from_settings", lambda *_: controller
    )
    monkeypatch.setattr(claude_arm_manifest, "load_named_primary_manifest", lambda *_: manifest)
    enhancer = compose(resolved)
    enhancer.settings = enhancer.settings.model_copy(update={"rewrite_check_order": order})
    refusing = cast(Callable[..., ModelTextReader], clear_reader)(unsafe_field_ids=("F1",))
    enhancer._model_text_reader = refusing
    with reading_job(ORIGINAL, allow_cloud=True):
        result = await enhance(enhancer)
    assert len(controller.requests) == len(fake.calls) == sent
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "model_text_reader_unbound"
    assert result.lineage["verified"] is False
    assert "model_text_reading" not in result.lineage


async def test_named_rewrite_refuses_to_spend_last_role_slot_without_verdict_room(
    resolved: ResolvedRuntimeSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = resolved.settings.claude
    assert settings is not None and settings.escalation.named_primary_roles is not None
    manifest = FakeManifest(settings.escalation.named_primary_roles.job_manifest_sha256)
    fake = RewriteAndVerdictDouble("same")
    transport, ledger, _ = client(tmp_path, configured=settings, fake=fake)
    controller = RecordingController(transport, ledger)
    ceiling = settings.ledger.named_escalation_role_limits
    assert ceiling is not None and ceiling.prompt_enhancement_primary is not None
    for index in range(ceiling.prompt_enhancement_primary - 1):
        slot = book(settings, ledger, f"spent-{index}", REWRITE, job=f"job-{index}")
        settle(ledger, slot, REWRITE)
    previous = rows(tmp_path)
    monkeypatch.setattr(
        claude_escalation, "escalation_controller_from_settings", lambda *_: controller
    )
    monkeypatch.setattr(claude_arm_manifest, "load_named_primary_manifest", lambda *_: manifest)
    with reading_job(ORIGINAL, allow_cloud=True):
        result = await enhance(compose(resolved))
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "claude_rewrite_check_capacity_short"
    assert controller.requests == fake.calls == []
    assert rows(tmp_path) == previous


@pytest.mark.parametrize(
    "allow_cloud,reference_granted,expires_during_setup",
    [(False, True, False), (True, False, False), (True, True, True)],
)
async def test_named_rewrite_requires_job_and_reference_grants_before_reservation(
    resolved: ResolvedRuntimeSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    allow_cloud: bool,
    reference_granted: bool,
    expires_during_setup: bool,
) -> None:
    settings = resolved.settings.claude
    assert settings is not None and settings.escalation.named_primary_roles is not None
    manifest = FakeManifest(settings.escalation.named_primary_roles.job_manifest_sha256)
    fake = RewriteAndVerdictDouble("same")
    transport, ledger, _ = client(tmp_path, configured=settings, fake=fake)
    controller = RecordingController(transport, ledger)
    monkeypatch.setattr(
        claude_escalation, "escalation_controller_from_settings", lambda *_: controller
    )
    monkeypatch.setattr(claude_arm_manifest, "load_named_primary_manifest", lambda *_: manifest)
    checks = 0

    def cancelled() -> bool:
        nonlocal checks
        checks += 1
        return expires_during_setup and checks > 1

    with reading_job(ORIGINAL, allow_cloud=allow_cloud):
        result = await enhance(
            compose(resolved),
            allow_cloud=allow_cloud,
            reference_granted=reference_granted,
            cancelled=cancelled,
        )
    assert result.enhanced_prompt is None
    expected = "cloud_media_not_authorized" if allow_cloud else "claude_cloud_not_allowed"
    assert result.lineage["reason"] == expected
    assert controller.requests == fake.calls == rows(tmp_path) == []
    if expires_during_setup:
        assert result.lineage["reference_image_transfers"] == []
    else:
        assert "reference_image_transfers" not in result.lineage


async def test_from_resolved_reports_unavailable_claude_route(
    resolved: ResolvedRuntimeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claude_escalation, "escalation_controller_from_settings", lambda *_: None)
    enhancer = compose(resolved)
    result = await enhance(enhancer)
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "enhancer_claude_primary_unavailable"
    assert result.lineage["enhancer_provider_id"] == "claude"
    assert result.lineage["calls"] == 0
