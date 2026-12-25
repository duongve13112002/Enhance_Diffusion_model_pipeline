"""Decision 755 part 2: the image-aware named-window Claude rewrite.

CPU only. Every controller, completion and enhancer object here is a labelled test double: no
provider call, no credential, no ledger file. The settings are the real validated
``ClaudeSettings`` of the decision-755 window fixture.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.claude_arm_manifest import (
    named_primary_manifest_document,
    parse_named_primary_manifest,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_escalation import (
    ClaudePrimaryRewriteClient,
    claude_reference_images,
)
from image_correction.claude_settings import (
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    ClaudeNamedPrimaryRoles,
    ClaudeSettings,
)
from image_correction.prompt_enhancement import (
    REWRITE_OUTPUT_TRUNCATED,
    REWRITE_STAGE,
    ClaudePrimaryRewriteRoute,
    PromptEnhancer,
)
from image_correction.requirement_ledger import PlannerAttemptOutcome, PlannerEscalationFailureCode
from image_correction.requirement_planner import PlannerProviderError
from image_correction.vlm_selection import PromptEnhancementSettings, SameIntentSettings
from tests.unit.test_named_primary_window_755 import REWRITE, VERIFY, r6e_raw

ORIGINAL_SHA = hashlib.sha256(b"a red kite over a rice field").hexdigest()


def image(data: bytes, *, label: str = "caption text", image_id: str = "ref-a") -> Any:
    """Labelled double of an ``InlineImageAttachment`` (only the fields the mapping reads)."""

    return SimpleNamespace(
        label=label,
        image_id=image_id,
        media_type="image/png",
        width=4,
        height=3,
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
    )


class FakeManifest:
    """Labelled double of an ``ArmJobManifest`` that registers one generation job."""

    def __init__(self, sha256: str, decision: str = "755") -> None:
        self.sha256 = sha256
        self.authorizing_decision = decision

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        return mode == "generate" and original_sha256 == ORIGINAL_SHA


class FakeController:
    """Labelled double of ``ClaudeEscalationController``: records every request, sends nothing."""

    def __init__(self, settings: ClaudeSettings, receipt: dict[str, Any] | None = None) -> None:
        self.client = SimpleNamespace(settings=settings)
        self.model_id = settings.model_id
        self.provider_id = "claude"
        self.runtime_revision = "test-revision"
        self.calls: list[dict[str, Any]] = []
        self._receipt = receipt or {}

    async def resumed_call_id(self, call_id: str) -> str:
        return call_id

    async def complete(self, request: ClaudeStageRequest, validator: Any, **kwargs: Any) -> Any:
        self.calls.append({"request": request, **kwargs})
        return SimpleNamespace(content="{}", sha256="0" * 64, receipt=self._receipt)


def settings(**change: Any) -> ClaudeSettings:
    return ClaudeSettings.model_validate(r6e_raw(**change))


def rewrite_client(
    controller: FakeController,
    *,
    allow_cloud: bool = True,
    sha: str | None = None,
    original: str = ORIGINAL_SHA,
):
    grant = controller.client.settings.escalation.named_primary_roles
    return ClaudePrimaryRewriteClient(
        controller,  # type: ignore[arg-type]
        FakeManifest(grant.job_manifest_sha256 if sha is None else sha),
        job_id="job-1",
        original_prompt_sha256=original,
        allow_cloud=allow_cloud,
        rewrite_stage=REWRITE_STAGE,
    )


def send(client: ClaudePrimaryRewriteClient, images: tuple[Any, ...], stage: str = REWRITE_STAGE):
    return asyncio.run(
        client.request_inline_completion(
            system_text="system",
            user_text="a red kite",
            images=images,
            owner_run_id="run-1",
            stage=stage,
            response_schema={"type": "object"},
            timeout_seconds=5.0,
        )
    )


def test_image_part_labels_are_the_closed_send_order():
    # Scenarios 15, 16: a caption, control character or spoofed role never reaches the label.
    parts = claude_reference_images(
        (image(b"one", label="SOURCE\n\x01"), image(b"two", label="CANDIDATE", image_id="ref-b"))
    )
    assert [part.label for part in parts] == ["REFERENCE:1", "REFERENCE:2"]
    assert [part.image_id for part in parts] == ["ref-a", "ref-b"]


def test_primary_rewrite_sends_images_with_bound_and_named_admission():
    controller = FakeController(settings())
    send(rewrite_client(controller), (image(b"one"),))
    (call,) = controller.calls
    request = call["request"]
    assert request.role == REWRITE
    assert [part.label for part in request.images] == ["REFERENCE:1"]
    assert request.images[0].data == b"one"
    assert request.max_output_tokens == 1024
    assert call["trigger"] == CLAUDE_NAMED_PRIMARY_TRIGGER
    # Per-job cap 1 rewrite x attempts_per_call 1 (sdk_max_retries 0).
    assert call["role_cap"] == 1
    assert call["named_sam"].job_id == "job-1"
    assert call["named_sam"].manifest_sha256 == request_grant_sha(controller)


def test_primary_rewrite_images_over_the_profile_cap_are_refused_unsent():
    # Scenario 11 (Claude half): a closed code before any call id or row, never truncated.
    controller = FakeController(settings())
    cap = controller.client.settings.max_images
    send(rewrite_client(controller), tuple(image(bytes([index])) for index in range(cap)))
    assert len(controller.calls) == 1  # the cap itself is sent
    with pytest.raises(ClaudeSetupError, match="images_over_provider_cap"):
        send(rewrite_client(controller), tuple(image(bytes([n])) for n in range(cap + 1)))
    assert len(controller.calls) == 1


def request_grant_sha(controller: FakeController) -> str:
    return controller.client.settings.escalation.named_primary_roles.job_manifest_sha256


def test_rewrite_request_hash_covers_image_bytes():
    # Scenario 14: the same texts with other image bytes are another call.
    controller = FakeController(settings())
    send(rewrite_client(controller), (image(b"one"),))
    send(rewrite_client(controller), (image(b"two"),))
    first, second = (call["request"].call_id for call in controller.calls)
    assert first != second


@pytest.mark.parametrize(
    ("allow_cloud", "stage", "code"),
    (
        (False, REWRITE_STAGE, "cloud_not_allowed"),
        (True, "candidate_ledger", "only the rewrite stage"),
    ),
)
def test_primary_rewrite_refuses_before_sending(allow_cloud, stage, code):
    controller = FakeController(settings())
    with pytest.raises(ClaudeSetupError, match=code):
        send(rewrite_client(controller, allow_cloud=allow_cloud), (), stage=stage)
    assert controller.calls == []


def test_primary_rewrite_refuses_unregistered_job_and_foreign_manifest():
    controller = FakeController(settings())
    client = rewrite_client(controller, original="f" * 64)  # labelled: a job outside the manifest
    with pytest.raises(ClaudeSetupError, match="job_not_registered"):
        send(client, ())
    with pytest.raises(ClaudeSetupError, match="not granted"):
        rewrite_client(controller, sha="e" * 64)
    with pytest.raises(ClaudeSetupError, match="not granted"):
        rewrite_client(FakeController(settings(granted=(VERIFY,), rewrite=0)))
    assert controller.calls == []


def test_rewrite_lineage_keeps_receipt_transfers_without_bytes():
    # Scenarios 13, 19: the sent (re-encoded) hash is recorded beside the original; no bytes.
    manifest = {
        "image_id": "ref-a",
        "original_sha256": "1" * 64,
        "original_bytes": 10,
        "original_width": 4,
        "original_height": 3,
        "transfer_sha256": "2" * 64,
        "bytes": 8,
        "width": 4,
        "height": 3,
        "transfer_scaled": False,
        "tone_transform": None,
    }
    controller = FakeController(settings(), receipt={"images": [manifest]})
    client = rewrite_client(controller)
    send(client, (image(b"QZXQ-image-bytes"),))
    (entry,) = client.image_transfers
    assert entry["original_sha256"] == "1" * 64 and entry["transfer_sha256"] == "2" * 64
    assert "QZXQ" not in json.dumps(entry, default=str)


@pytest.mark.parametrize("bound", (0, -1, True, 1.5))
def test_stage_request_bound_is_validated(bound):
    with pytest.raises(ClaudeSetupError):
        ClaudeStageRequest(REWRITE, "c", "r", "s", "u", {}, max_output_tokens=bound)


@pytest.mark.parametrize(
    "change",
    (
        {"rewrite_max_calls_per_job": None},
        {"rewrite_max_output_tokens": None},
        {"rewrite_max_calls_per_job": 0},
        {"rewrite_max_output_tokens": 0},
        {"granted_roles": [VERIFY]},
    ),
)
def test_rewrite_grant_fields_set_exactly_with_the_rewrite(change):
    # Scenario 28 (Claude half): a missing, zero or orphan rewrite bound is refused at load.
    raw = dict(r6e_raw()["escalation"]["named_primary_roles"], **change)
    with pytest.raises(ValidationError):
        ClaudeNamedPrimaryRoles.model_validate(raw)


def test_rewrite_bound_above_the_global_bound_refused():
    raw = r6e_raw()
    raw["escalation"]["named_primary_roles"]["rewrite_max_output_tokens"] = (
        raw["max_output_tokens"] + 1
    )
    with pytest.raises(ValidationError, match="rewrite_max_output_tokens"):
        ClaudeSettings.model_validate(raw)


def manifest_settings(sha: str, **change: Any) -> ClaudeSettings:
    raw = r6e_raw(**change)
    raw["escalation"]["named_primary_roles"]["job_manifest_sha256"] = sha
    return ClaudeSettings.model_validate(raw)


def test_named_primary_manifest_binds_decision_and_limits():
    draft = settings()
    document = named_primary_manifest_document("755", [("generate", ORIGINAL_SHA)], draft)
    sha = hashlib.sha256(document).hexdigest()
    parsed = parse_named_primary_manifest(document, manifest_settings(sha))
    assert parsed.admits(mode="generate", original_sha256=ORIGINAL_SHA)
    assert not parsed.admits(mode="edit", original_sha256=ORIGINAL_SHA)
    # A raised ceiling or another day cap needs a new manifest (the snapshot differs).
    for change in ({"rewrite": 39, "total": 284}, {"day": 159, "key": 159}):
        with pytest.raises(ClaudeSetupError):
            parse_named_primary_manifest(document, manifest_settings(sha, **change))
    other = named_primary_manifest_document("756", [("generate", ORIGINAL_SHA)], draft)
    with pytest.raises(ClaudeSetupError):
        parse_named_primary_manifest(other, manifest_settings(hashlib.sha256(other).hexdigest()))


class FakeEnhancer:
    """Labelled double of the enhancer state ``_claude_primary_attempt`` reads."""

    def __init__(self, error: Exception | None) -> None:
        controller = FakeController(settings())
        grant = controller.client.settings.escalation.named_primary_roles
        self._claude_primary = ClaudePrimaryRewriteRoute(
            controller, FakeManifest(grant.job_manifest_sha256), True
        )
        self.settings = SimpleNamespace(
            timeout_seconds=5.0,
            same_intent=SameIntentSettings(
                enabled=True,
                max_calls_per_job=1,
                timeout_seconds=2.0,
                max_output_tokens=128,
                max_reason_characters=80,
                max_rejected_candidate_characters=400,
            ),
        )
        self._error = error
        self.kwargs: dict[str, Any] = {}

    async def _calls(self, client: Any, **kwargs: Any) -> tuple[str | None, str]:
        self.kwargs = kwargs
        if self._error is not None:
            raise self._error
        return "rewritten", "same_intent_verified"

    @staticmethod
    def _failure_reason(error: Exception) -> str:
        return "enhancer_failed"


def attempt(enhancer: FakeEnhancer) -> tuple[tuple[str | None, str], dict[str, Any]]:
    lineage: dict[str, Any] = {"original_prompt_sha256": ORIGINAL_SHA}
    outcome = asyncio.run(
        PromptEnhancer._claude_primary_attempt(
            enhancer,  # type: ignore[arg-type]
            {"allow_cloud": True},
            lineage,
            "job-1",
        )
    )
    return outcome, lineage


def test_rewrite_length_cut_is_a_closed_code_and_plain_prompt():
    # Scenarios 26, 29: a cut reply is refused with its closed code; nothing is retried.
    cut = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        escalation_failure_code=PlannerEscalationFailureCode.OUTPUT_TRUNCATED,
    )
    enhancer = FakeEnhancer(cut)
    (prompt, reason), lineage = attempt(enhancer)
    assert (prompt, reason) == (None, REWRITE_OUTPUT_TRUNCATED)
    assert lineage["rewrite_output_bound"] == {"finish_reason": "max_tokens"}
    assert lineage["enhancer_provider_id"] == "claude"


def test_primary_attempt_leaves_candidate_proof_to_the_enhancer():
    enhancer = FakeEnhancer(None)
    (prompt, reason), lineage = attempt(enhancer)
    assert (prompt, reason) == ("rewritten", "same_intent_verified")
    assert "structured_only" not in enhancer.kwargs
    assert lineage["reference_image_transfers"] == []


def test_enhancement_provider_claude_is_a_profile_value():
    fields = PromptEnhancementSettings.model_fields
    assert "provider_id" in fields
    with pytest.raises(ValidationError):
        PromptEnhancementSettings.model_validate({"provider_id": "anthropic"})
