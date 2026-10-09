"""Optional generation-only enhancement with proof-before-use and recorded fallback.

The current ledger validates source spans and entity bindings, not semantic
equivalence of arbitrary rewrites. Only identical text has a complete preservation
proof today; all rewrites remain unproven. No additional model call validates them.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .requirement_ledger import CoverageVerdict, LedgerStatus, RequirementLedger
from .vlm_selection import PromptEnhancementSettings, identity_digest


class EnhancementOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    prompt: StrictStr


class GeneratorPromptBudget(Protocol):
    """The selected generator's own tokenizer and configured ceiling."""

    @property
    def identity(self) -> dict[str, str]: ...

    @property
    def limit(self) -> int: ...

    def count(self, prompt: str) -> int: ...


@dataclass(frozen=True, slots=True)
class EnhancementResult:
    enhanced_prompt: str | None
    lineage: dict[str, Any]


def preserved_prompt(original: str, candidate: str, ledger: RequirementLedger) -> str | None:
    """Return a precise refusal, using the existing ledger validation contract."""
    try:
        checked = validate_json_bounded(
            RequirementLedger, ledger.model_dump_json(), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (ValueError, TypeError, AttributeError):
        return "original_ledger_invalid"
    if checked.original_prompt_sha256 != hashlib.sha256(original.encode()).hexdigest():
        return "ledger_prompt_mismatch"
    if (
        checked.status != LedgerStatus.COMPLETE
        or checked.coverage_verdict != CoverageVerdict.TRUSTED
    ):
        return "original_ledger_untrusted"
    # Existing validators provide no equivalence proof for altered natural language.
    # Exact equality preserves script, raw spans, counts, negation and entity binding.
    if candidate != original:
        return "semantic_preservation_unproven"
    return None


class PromptEnhancer:
    """One separately budgeted call, with no repair and no implicit model ownership."""

    def __init__(
        self,
        settings: PromptEnhancementSettings,
        *,
        client_context: Callable[[], AbstractAsyncContextManager[Any]] | None,
        call_identity: dict[str, Any],
    ) -> None:
        self.settings = PromptEnhancementSettings.model_validate(settings.model_dump())
        self._managed_clients: Any = None
        self._context = client_context
        self._setup_reason = "enhancer_instance_unavailable"
        # Snapshot evidence inputs before awaiting or accepting concurrent calls.
        import json

        self._identity_json = json.dumps(call_identity, allow_nan=False)

    @classmethod
    def from_resolved(cls, resolved: Any, *, managed_clients: Any = None) -> PromptEnhancer:
        from contextlib import asynccontextmanager

        from .qwen_client import (
            async_managed_qwen_client_pool_from_settings,
            async_qwen_client_from_settings,
        )
        from .vlm_selection import connection_payload, role_call_identity, role_settings

        selection = resolved.settings.vlm
        if selection is None:
            raise ValueError("VLM enhancement selection is not configured")
        if not selection.enhancement.enabled:
            return cls(
                selection.enhancement,
                client_context=None,
                call_identity={
                    "configured_descriptor": selection.descriptor("prompt_enhancer").model_dump(
                        mode="json"
                    )
                },
            )
        try:
            selected = role_settings(resolved, "prompt_enhancer")
        except ValueError:
            instance = cls(
                selection.enhancement,
                client_context=None,
                call_identity={
                    "configured_descriptor": selection.descriptor("prompt_enhancer").model_dump(
                        mode="json"
                    )
                },
            )
            instance._setup_reason = "enhancer_setup_unsupported"
            return instance
        clients: Any = None
        context: Callable[[], AbstractAsyncContextManager[Any]] | None = None
        if selected.settings.require_vision().deployment_mode == "managed_local":
            if managed_clients is not None and selected.settings.requirement_planner is not None:
                if managed_clients.connection_digest != identity_digest(
                    connection_payload(selected.settings.require_vision())
                ):
                    instance = cls(
                        selection.enhancement,
                        client_context=None,
                        call_identity=role_call_identity(resolved, "prompt_enhancer"),
                    )
                    instance._setup_reason = "planner_instance_identity_mismatch"
                    return instance
                clients = async_managed_qwen_client_pool_from_settings(
                    selected, pool=managed_clients.pool, stage="prompt_enhancer"
                )

                @asynccontextmanager
                async def shared_context() -> AsyncIterator[Any]:
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + selection.enhancement.timeout_seconds
                    async with clients.lease(
                        deadline,
                        deadline - selected.settings.requirement_planner.cleanup_timeout_seconds,
                    ) as client:
                        yield client

                context = shared_context
        else:

            @asynccontextmanager
            async def external_context() -> AsyncIterator[Any]:
                async with async_qwen_client_from_settings(
                    selected, stage="prompt_enhancer"
                ) as client:
                    yield client

            context = external_context
        instance = cls(
            selection.enhancement,
            client_context=context,
            call_identity=role_call_identity(resolved, "prompt_enhancer"),
        )
        instance._managed_clients = clients
        return instance

    async def close(self) -> None:
        if self._managed_clients is not None:
            await self._managed_clients.drain_cleanup()

    async def enhance(
        self,
        original: str,
        *,
        ledger: RequirementLedger | None,
        budget: GeneratorPromptBudget | None,
        generator_identity: dict[str, str],
        generator_limit: int,
        request_id: str,
    ) -> EnhancementResult:
        identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
        lineage: dict[str, Any] = {
            "original_prompt_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "enhanced_prompt_sha256": None,
            "calls": 0,
            "role_identity": identity,
            "enhancer_provider_id": descriptor.get("provider_id"),
            "enhancer_model_id": descriptor.get("model_id"),
            "runtime_revision": descriptor.get("runtime_revision"),
            "call_budget": self.settings.calls_per_request,
            "generator_identity_sha256": identity_digest(generator_identity),
            "generator_token_limit": generator_limit,
            "enhancement_status": "fallback",
        }

        def result(reason: str, prompt: str | None = None) -> EnhancementResult:
            lineage["reason"] = reason
            if prompt is not None:
                lineage["enhancement_status"] = "accepted"
                lineage["enhanced_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
            return EnhancementResult(prompt, dict(lineage))

        if not self.settings.enabled:
            return result("disabled")
        if ledger is None:
            return result("original_ledger_unavailable")
        refusal = preserved_prompt(original, original, ledger)
        if refusal is not None:
            return result(refusal)
        if budget is None:
            return result("generator_token_budget_unavailable")
        if budget.identity != generator_identity or budget.limit != generator_limit:
            return result("generator_token_budget_identity_mismatch")
        if self._context is None:
            return result(self._setup_reason)
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                async with self._context() as client:
                    lineage["calls"] = 1
                    raw = await client.request_inline_completion(
                        system_text=(
                            "Return JSON with exactly one prompt string. Preserve the original "
                            "language, every count, negation and entity binding. "
                            "Do not add requirements."
                        ),
                        user_text=original,
                        images=(),
                        owner_run_id=request_id,
                        stage="prompt_enhancement",
                        response_schema=EnhancementOutput.model_json_schema(),
                        timeout_seconds=self.settings.timeout_seconds,
                    )
            output = validate_json_bounded(
                EnhancementOutput, raw.content, max_depth=MAX_STORED_JSON_DEPTH
            )
            lineage["candidate_prompt_sha256"] = hashlib.sha256(output.prompt.encode()).hexdigest()
            refusal = preserved_prompt(original, output.prompt, ledger)
            if refusal is not None:
                return result(refusal)
            try:
                count = budget.count(output.prompt)
            except Exception:
                return result("generator_token_budget_unavailable")
            if type(count) is not int or count <= 0:
                return result("generator_token_budget_invalid")
            if count > generator_limit:
                return result("generator_token_budget_overflow")
            return result("preservation_proven", output.prompt)
        except TimeoutError:
            return result("timeout")
        except (ValueError, TypeError, AttributeError):
            return result("invalid_output")
        except Exception as error:
            from .qwen_client import QwenClientError

            if isinstance(error, QwenClientError):
                code = (
                    error.code
                    if error.code
                    in {
                        "deadline_exceeded",
                        "model_mismatch",
                        "invalid_completion",
                        "truncated_response",
                        "evidence_write_failed",
                        "transport_error",
                        "response_too_large",
                        "invalid_json",
                        "overloaded",
                        "setup_required",
                        "runtime_response_mismatch",
                        "unexpected_reasoning_output",
                    }
                    else "unknown"
                )
                return result("refused_" + code)
            return result("enhancer_failed")
