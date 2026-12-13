"""Composition of the Claude audit client (decision 555).

The audit itself is ``QwenAuditService`` with ``provider_id="claude"``; this module only builds the
client it calls. The Claude stage client is made with a reply-capturing SDK factory so a reply the
audit contract refuses can be kept as evidence (the Claude client itself keeps a failing reply only
for the planner), and it shares the runtime's Claude ledger, so every audit call is a row of role
``audit`` counted against the profile's ``claude.ledger.role_limits.audit``.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Literal

from image_correction.audit_provider_clients import ClaudeAuditClient, claude_audit_client_context
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_client import (
    ClaudeClientFactory,
    ClaudeStageClient,
    official_claude_client,
)
from image_correction.claude_runtime import NamedEditStageClient, claude_stage_client_from_settings
from image_correction.config import ResolvedRuntimeSettings
from image_correction.named_edit_manifest import ReaderSurface
from image_correction.route_a_reply_capture import capturing_client_factory
from image_correction.secrets import SecretLoader


def claude_audit_context_factory(
    resolved: ResolvedRuntimeSettings,
    *,
    ledger: ClaudeCallLedger | None,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    role: Literal["audit", "reader"] = "audit",
    named_reader: ReaderSurface | None = None,
) -> Callable[[], AbstractContextManager[ClaudeAuditClient]]:
    """A factory of one fresh client per audit (or per reader call), on a Claude stage client.

    ``role`` is the ledger role every call books under: ``audit`` for the audit stage, ``reader``
    for the independent reader (decision 589; its own window, never the audit's). Nothing is read
    or sent here; the profile must enable ``claude``, the cloud policy and that role (the stage
    client refuses the role otherwise, before any reservation).
    """

    claude = resolved.settings.claude
    if claude is None or not claude.enabled or not claude.roles.allows(role):
        raise ValueError(f"the profile does not enable the Claude {role} role")
    factory = capturing_client_factory(client_factory or official_claude_client, claude.model_id)
    stage_client: ClaudeStageClient
    if named_reader is not None:
        if role != "reader" or ledger is not None:
            raise ValueError("named edit reader has ambiguous booking")
        stage_client = NamedEditStageClient(
            resolved,
            phase="reader",
            reader=named_reader,
            client_factory=factory,
            secret_loader=secret_loader,
        )
    elif resolved.settings.named_edit_verification is not None:
        if role != "audit" or ledger is not None:
            raise ValueError("named edit audit has ambiguous booking")
        stage_client = NamedEditStageClient(
            resolved,
            phase="audit",
            client_factory=factory,
            secret_loader=secret_loader,
        )
    else:
        stage_client = claude_stage_client_from_settings(
            resolved, ledger=ledger, client_factory=factory, secret_loader=secret_loader
        )
    paths = resolved.project_paths
    return lambda: claude_audit_client_context(paths, stage_client, role)


__all__ = ["claude_audit_context_factory"]
