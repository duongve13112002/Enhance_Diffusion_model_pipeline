"""Inert composition of configured Claude roles and the shared durable budget."""

from __future__ import annotations

from typing import TYPE_CHECKING

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_client import ClaudeClientFactory, ClaudeStageClient
from image_correction.secrets import SecretLoader

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings


def claude_stage_client_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    client_factory: ClaudeClientFactory | None = None,
    secret_loader: SecretLoader | None = None,
    ledger: ClaudeCallLedger | None = None,
) -> ClaudeStageClient:
    settings = resolved.settings.claude
    if settings is None or not settings.enabled or not resolved.settings.policy.allow_cloud:
        raise ValueError("Claude provider is not enabled by the runtime profile")
    return ClaudeStageClient(
        resolved.project_paths,
        settings,
        ledger or ClaudeCallLedger(resolved.project_paths, settings.ledger),
        secret_loader or SecretLoader(resolved.project_paths),
        allow_cloud=resolved.settings.policy.allow_cloud,
        client_factory=client_factory,
    )
