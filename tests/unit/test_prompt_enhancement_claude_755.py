"""Decision 755 generation rewrite through production composition and a synthetic ledger."""

from collections.abc import Callable, Mapping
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
from image_correction.model_text_reader import ModelTextReader
from image_correction.paths import ProjectPaths
from image_correction.prompt_enhancement import EnhancementResult, PromptEnhancer
from image_correction.qwen_client import InlineImageAttachment
from tests.support.model_text import clear_reader, reading_job
from tests.unit.claude_fixtures import FakeClient, client, image, message, unrestricted_usd
from tests.unit.test_claude_primary_rewrite_755 import FakeManifest
from tests.unit.test_named_primary_window_755 import NEW, REWRITE, closed_old_window, rows
from tests.unit.test_named_reference_verify_755 import ROOT, load, r6e_document
from tests.unit.test_prompt_enhancement_modes import (
    GeneratorTokenizerDouble,
    rewrite,
    trusted_ledger,
)

ORIGINAL = "a red kite over a rice field"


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
def resolved(tmp_path: Path) -> ResolvedRuntimeSettings:
    old, digest = closed_old_window(tmp_path)
    document = r6e_document()
    document["generation_pipeline"]["enhancement"]["mode"] = "vlm"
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
    enhancer: PromptEnhancer, *, merged_candidate: str | None = None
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
    )


async def test_from_resolved_claude_rewrites_and_books_named_role(
    resolved: ResolvedRuntimeSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = resolved.settings.claude
    assert settings is not None and settings.escalation.named_primary_roles is not None
    manifest = FakeManifest(settings.escalation.named_primary_roles.job_manifest_sha256)
    fake = FakeClient(message(rewrite(ORIGINAL), model=settings.model_id))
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
    assert result.lineage["reason"] == "preservation_proven"
    assert result.enhanced_prompt == ORIGINAL
    assert result.lineage["enhancer_provider_id"] == "claude"
    assert result.lineage["verification_calls"] == 0
    (request,) = controller.requests
    assert request.role == REWRITE
    (attachment,) = request.images
    assert (attachment.label, attachment.data) == ("REFERENCE:1", image().data)
    assert len(fake.calls) == 1
    assert rows(tmp_path) == [(REWRITE, "succeeded")]

    # A merged candidate requesting a VLM check needs its own session.
    merged = await enhance(enhancer, merged_candidate=ORIGINAL)
    assert merged.enhanced_prompt is None
    assert merged.lineage["reason"] == "enhancer_instance_unavailable"
    assert controller.requests == [request]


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
