"""The OpenAI member of the audit rig: a labelled HTTP double, never live evidence.

The pinned SDK, the provider, the role codec, the job grant and the SQLite ledger are real. Only
the HTTP transport answers from a script, so a test sees every request body that would be sent.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.audit_provider_clients import openai_audit_client_context
from image_correction.audit_service import AuditInvocation, QwenAuditService
from image_correction.qwen_client import LocalImageAttachment
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vlm_prompts import VlmPromptRenderer
from tests.support.audit_kinds import audit_kinds_for
from tests.unit.audit_provider_rig import CloudAudit
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_openai_audit_enhancement import resolved
from tests.unit.test_openai_requirement_provider import _output
from tests.unit.test_openai_vlm import DUMMY, mock_sdk

# One observation, one proposal and room for placements and refused attempts.
AUDIT_CALLS = 6


def _wire(text: str, chat: bool) -> dict[str, Any]:
    """The reply text exactly as given, so a doubled key reaches the parser."""
    return {"answer": {"content": text}} if chat else _output(text)


def openai_audit(
    root: Path,
    replies: list[Any],
    invoked: AuditInvocation,
    monkeypatch: pytest.MonkeyPatch,
    *,
    audit_calls: int = AUDIT_CALLS,
    chat: bool = False,
    max_images: int | None = None,
    image_transfer: dict[str, Any] | None = None,
    granted: Sequence[LocalImageAttachment] | None = None,
    runtime_source: bool = False,
    **service_kwargs: Any,
) -> CloudAudit:
    """``replies`` holds JSON texts, or an HTTP status or callable of the transport double.

    ``granted`` are the pictures the job manifest lists (default: those of ``invoked``).
    ``runtime_source`` leaves SOURCE to the generation the edit grant links.
    """
    configured = resolved(
        root,
        audit=SimpleNamespace(
            request=invoked.request,
            comparison_images=invoked.comparison_images if granted is None else granted,
        ),
        chat=chat,
        window={"role_limits": {"audit": audit_calls}, "max_calls_per_job": 60},
        max_images=max_images,
        image_transfer=image_transfer,
        runtime_source=runtime_source,
    )
    block = configured.settings.openai_vlm
    assert block is not None
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(
        monkeypatch,
        [_wire(item, chat) if isinstance(item, str) else item for item in replies],
        chat=chat,
    )

    def context() -> Any:
        return openai_audit_client_context(configured)

    def rows() -> list[tuple[str, str]]:
        with closing(sqlite3.connect(root / block.ledger.path)) as connection:
            found = connection.execute(
                "SELECT role, state FROM openai_attempts ORDER BY rowid"
            ).fetchall()
        return [(str(role), str(state)) for role, state in found]

    service = QwenAuditService(
        paths=configured.project_paths,
        renderer=VlmPromptRenderer(ROOT),
        client_context=context,
        protocol="observation_first_v1",
        provider_id="openai",
        configured_model_id=block.model,
        not_applicable_kinds=audit_kinds_for("observation_first_v1"),
        **service_kwargs,
    )
    return CloudAudit(
        service,
        "openai",
        block.model,
        root,
        lambda: calls,
        rows,
        context,
        extra={"resolved": configured},
    )
