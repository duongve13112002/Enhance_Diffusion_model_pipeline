"""Decision 945 live refusal (``vlm_claude_setup_refused``): the second look passes Claude setup.

The second look labelled its references ``REFERENCE 1``; the Claude verifier sends them as
``REFERENCE:<label>`` and ``ClaudeImage`` accepts no space in a label, so every Claude second look
was refused at setup before dispatch while the first reference check (labels ``R1``) ran. The real
``ClaudeReferenceVerifier`` and the real ``ClaudeImage`` run here; only the controller (the
transport, which sends nothing) is a labelled test double. Nothing here is live inference.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.claude_reference_verifier import ClaudeReferenceVerifier
from image_correction.claude_settings import CLAUDE_REFERENCE_VERIFY_ROLE, ClaudeSettings
from image_correction.generation_reference_second_look import SecondLookStage
from tests.unit.test_claude_primary_rewrite_755 import ORIGINAL_SHA, FakeController, FakeManifest
from tests.unit.test_generation_reference_second_look import SETTINGS, _ask, _row
from tests.unit.test_named_primary_window_755 import r6e_raw


class ClaudeControllerDouble(FakeController):
    """Labelled double of the Claude controller: answers ``met`` for every wire row of the
    request schema and records the request it was given."""

    def __init__(self, settings: ClaudeSettings) -> None:
        super().__init__(settings, receipt={"response_identity_verified": True, "images": []})
        self.ledger = SimpleNamespace(
            named_role_remaining=lambda role: 40 if role == CLAUDE_REFERENCE_VERIFY_ROLE else 0
        )

    def allows(self, role: str) -> bool:
        return self.client.settings.escalation.allows(role)

    async def complete(self, request: Any, validator: Any, **kwargs: Any) -> Any:
        self.calls.append({"request": request, **kwargs})
        ids = request.schema["properties"]["rows"]["items"]["properties"]["row_id"]["enum"]
        content = json.dumps(
            {"rows": [{"row_id": wire, "verdict": "met", "reason": "shown"} for wire in ids]}
        )
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        return SimpleNamespace(content=content, sha256=digest, receipt=self._receipt)


def _route(controller: ClaudeControllerDouble) -> ClaudeReferenceVerifier:
    grant = controller.client.settings.escalation.named_primary_roles
    assert grant is not None
    return ClaudeReferenceVerifier(
        controller=controller,  # type: ignore[arg-type]
        manifest=FakeManifest(grant.job_manifest_sha256),  # type: ignore[arg-type]
        named_primary_role_cap=2,
    )


@pytest.mark.parametrize("colors", [("#112233",), ("#112233", "#223344")])
def test_the_second_look_passes_the_claude_client_setup_with_a_granted_reference_role(
    colors: Sequence[str],
) -> None:
    controller = ClaudeControllerDouble(ClaudeSettings.model_validate(r6e_raw()))
    route = _route(controller)
    stage = SecondLookStage(SETTINGS, route, route.admission_refusal, provider_id="claude")
    (reading,) = _ask(stage, [_row(colors=colors)], original_prompt_sha256=ORIGINAL_SHA)
    assert (reading.outcome, reading.failure) == ("met", None)
    (call,) = controller.calls
    request = call["request"]
    assert request.role == CLAUDE_REFERENCE_VERIFY_ROLE
    assert [item.label for item in request.images] == [
        "CANDIDATE",
        *(f"REFERENCE:REF{index}" for index in range(1, len(colors) + 1)),
    ]
    assert len({item.image_id for item in request.images}) == len(request.images)


def test_a_reference_label_with_a_space_is_refused_at_setup_as_the_live_job_showed() -> None:
    # The failure class itself: a label outside the Claude alphabet becomes the closed setup
    # refusal (fail-closed ``unavailable``), never a ``met``.
    controller = ClaudeControllerDouble(ClaudeSettings.model_validate(r6e_raw()))
    route = _route(controller)
    spaced = ClaudeReferenceVerifier.__call__

    def with_spaced_label(self: Any, *, images: Sequence[Any], **kwargs: Any) -> Any:
        relabelled = tuple(
            SimpleNamespace(
                label="REFERENCE 1" if item.label != "CANDIDATE" else item.label,
                image_id=item.image_id,
                media_type=item.media_type,
                width=item.width,
                height=item.height,
                sha256=item.sha256,
                data=item.data,
            )
            for item in images
        )
        return spaced(self, images=relabelled, **kwargs)

    stage = SecondLookStage(
        SETTINGS,
        lambda **kwargs: with_spaced_label(route, **kwargs),
        route.admission_refusal,
        provider_id="claude",
    )
    (reading,) = _ask(stage, [_row()], original_prompt_sha256=ORIGINAL_SHA)
    assert (reading.outcome, reading.failure) == ("unavailable", "vlm_claude_setup_refused")
    assert controller.calls == []
