"""Inert composition of configured Claude roles and the shared durable budget."""

from __future__ import annotations

import importlib.metadata
from typing import TYPE_CHECKING

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeClientFactory, ClaudeStageClient
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION, CLAUDE_SDK_VERSION
from image_correction.planner_failure_capture import planner_failure_capture_from_settings
from image_correction.secrets import SecretLoader

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings


def verified_claude_runtime_revision() -> str:
    """Return the pinned runtime revision only when the installed SDK is that version."""

    try:
        installed = importlib.metadata.version("anthropic")
    except importlib.metadata.PackageNotFoundError:
        raise ClaudeSetupError("Claude SDK is not installed") from None
    if installed != CLAUDE_SDK_VERSION:
        raise ClaudeSetupError("Claude SDK version does not match the pinned version")
    return CLAUDE_RUNTIME_REVISION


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
        failure_capture=planner_failure_capture_from_settings(
            resolved.project_paths,
            resolved.settings.requirement_planner,
            resolved.settings.capture_neighbours(),
        ),
    )
