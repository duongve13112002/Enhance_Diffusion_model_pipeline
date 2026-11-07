"""CPU-only follow-up identity regressions over labelled Claude client doubles."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifier,
    VisualVerifierSettings,
)
from tests.unit.claude_fixtures import ROOT, client
from tests.unit.test_visual_verifier import verification_request


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider",
    ["unknown-planner", "configured_vision", "openai_compatible", "qwen-local", "qwen-primary"],
)
async def test_unknown_planner_refuses_before_claude_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    stage, ledger, factory = client(tmp_path)

    def forbidden_reservation(*args: object, **kwargs: object) -> None:
        pytest.fail("unknown planner reached Claude ledger reservation")

    monkeypatch.setattr(ledger, "reserve", forbidden_reservation)
    verifier = VisualVerifier(
        ROOT,
        VisualVerifierSettings(
            timeout_seconds=90.0,
            independence_scope="trust_all",
            verifier_provider_id="claude",
            verifier_model_id="claude-haiku-5-5",
            verifier_runtime_revision="anthropic-1.12.1",
            protocol="full_payload_v06",
            max_response_bytes=1048576,
            max_prompt_bytes=294912,
            max_images=66,
        ),
        ClaudeVisualVerifierTransport(stage, allow_cloud=True),
    )
    values = verification_request().model_dump()
    values.update(planner_provider_id=provider, allow_cloud=True)
    with pytest.raises(ValidationError, match="provider identity is not allowlisted"):
        request = VisualVerificationRequest.model_validate(values)
        await verifier.verify_live(request)
    assert not factory.calls
    assert ledger.counts()["consumed_or_held"] == 0
