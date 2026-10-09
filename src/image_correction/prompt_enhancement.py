"""Optional generation-only prompt enhancement: R-184 as amended by R-187 and R-188.

The configured mode (``off``, ``caller_supplied`` or ``vlm``) is the only authority; a
request can never change it. A rewrite is used only after a ledger check: the enhancer
role extracts a requirement ledger of the candidate text in the same lease (one call, no
repair) and the candidate's structure must match the trusted ledger of the original
prompt. Every failure falls back to the plain prompt and records the cause. The check
compares every requirement (kind and normalized value, so objects, counts, attributes,
identity, relations, negation and global context), binding evidence, dependency
structure and the script set; it excludes IDs, source offsets and excerpt hashes. A
reworded or added requirement therefore falls back to the plain prompt (conservative:
an unverifiable rewrite never passes). Verifiers always judge against the original
prompt's ledger.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .audit_plan import RequirementKind
from .prompts import PromptFormat, PromptRole, build_prompt_envelope
from .requirement_ledger import (
    QWEN_PLANNER_PROVIDER_ID,
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
    RequirementPlannerPayload,
    build_structured_requirement_ledger,
    ledger_from_planner_payload,
    resolve_planner_payload,
)
from .vlm_prompts import VlmPromptRenderer
from .vlm_selection import PromptEnhancementSettings, identity_digest

# Protocol-bound request-stage labels recorded by the VLM evidence sink.
REWRITE_STAGE = "prompt_enhancement"
LEDGER_STAGE = "prompt_enhancement_ledger"
# Protocol-bound allowlist of redacted client failure codes that may enter lineage.
_CLIENT_FAILURE_CODES = frozenset(
    {
        "deadline_exceeded",
        "model_mismatch",
        "invalid_completion",
        "truncated_response",
        "evidence_write_failed",
        "transport_error",
        "response_too_large",
        "invalid_json",
        "invalid_json_structure",
        "overloaded",
        "service_unavailable",
        "setup_required",
        "runtime_response_mismatch",
        "unexpected_reasoning_output",
    }
)
# (shutdown deadline, work deadline) in event-loop time, as the planner provider uses.
EnhancerClientContext = Callable[[float, float], AbstractAsyncContextManager[Any]]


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


@dataclass(frozen=True, slots=True)
class LedgerExtractionLimits:
    """The planner profile's own extraction limits, reused for the candidate ledger."""

    max_atomic_excerpt_units: int
    min_blocking_uncovered_run_units: int
    max_uncovered_unit_fraction: float
    max_response_bytes: int


def original_ledger_refusal(original: str, ledger: RequirementLedger) -> str | None:
    """Return a precise refusal when the original prompt's ledger cannot anchor a check."""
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
    return None


def _value(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _scripts(ledger: RequirementLedger) -> frozenset[str]:
    names = (
        unicodedata.name(char, "UNKNOWN SCRIPT").split(" ", 1)[0]
        for item in ledger.requirements
        for char in item.text
        if char.isalpha()
    )
    return frozenset(names)


def ledger_mismatch(original: RequirementLedger, candidate: RequirementLedger) -> str | None:
    """Compare a rewrite's ledger with the original's (R-187); None means equivalent.

    Compared: status and verdict (both trusted and complete), the multiset of
    ``(kind, normalized value)`` over all requirements (COUNT and NEGATIVE values
    first, because they invert meaning), the multiset of ``(kind, value, binding
    evidence, dependency targets)`` and the script set. Excluded: requirement IDs,
    source locators, offsets and excerpt hashes, ledger and prompt IDs, planner attempts
    and diagnostics. Values are NFKC-normalized, case-folded and whitespace-collapsed.
    """
    for ledger in (original, candidate):
        if (
            ledger.status != LedgerStatus.COMPLETE
            or ledger.coverage_verdict != CoverageVerdict.TRUSTED
        ):
            return (
                "candidate_ledger_untrusted" if ledger is candidate else "original_ledger_untrusted"
            )

    def values(
        ledger: RequirementLedger, only: frozenset[RequirementKind] | None = None
    ) -> Counter[tuple[str, str]]:
        return Counter(
            (item.kind.value, _value(item.text))
            for item in ledger.requirements
            if only is None or item.kind in only
        )

    def bindings(
        ledger: RequirementLedger,
    ) -> Counter[tuple[str, str, str | None, tuple[tuple[str, str], ...]]]:
        by_id = {item.id: item for item in ledger.requirements}
        return Counter(
            (
                item.kind.value,
                _value(item.text),
                item.binding_evidence,
                tuple(
                    sorted(
                        (by_id[target].kind.value, _value(by_id[target].text))
                        for target in item.depends_on
                    )
                ),
            )
            for item in ledger.requirements
        )

    inverting = frozenset({RequirementKind.COUNT, RequirementKind.NEGATIVE})
    if values(original, inverting) != values(candidate, inverting):
        return "candidate_count_or_negation_differs"
    if values(original) != values(candidate):
        return "candidate_requirements_differ"
    if bindings(original) != bindings(candidate):
        return "candidate_binding_structure_differs"
    if _scripts(original) != _scripts(candidate):
        return "candidate_script_differs"
    return None


class PromptEnhancer:
    """Separately budgeted calls inside one lease, with no repair and no model ownership."""

    def __init__(
        self,
        settings: PromptEnhancementSettings,
        *,
        client_context: EnhancerClientContext | None,
        call_identity: dict[str, Any],
        project_root: Path,
        limits: LedgerExtractionLimits | None,
        cleanup_timeout_seconds: float,
    ) -> None:
        self.settings = PromptEnhancementSettings.model_validate(settings.model_dump())
        self._managed_clients: Any = None
        self._context = client_context
        self._setup_reason = "enhancer_instance_unavailable"
        self._limits = limits
        self._cleanup_seconds = float(cleanup_timeout_seconds)
        # Snapshot evidence inputs before awaiting or accepting concurrent calls.
        self._identity_json = json.dumps(call_identity, allow_nan=False)
        system_text, provenance = VlmPromptRenderer(project_root).prompt_enhancer_system()
        self._system_text = system_text
        self._system_prompt = {
            "prompt_id": provenance.prompt_id,
            "revision": provenance.revision,
            "sha256": provenance.sha256,
        }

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
        enhancement = selection.enhancement
        planner = resolved.settings.requirement_planner
        limits = (
            None
            if planner is None
            else LedgerExtractionLimits(
                max_atomic_excerpt_units=planner.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=planner.min_blocking_uncovered_run_units,
                max_uncovered_unit_fraction=planner.max_uncovered_unit_fraction,
                max_response_bytes=planner.max_response_bytes,
            )
        )
        # The pool belongs to the planner profile, so its cleanup budget bounds ours.
        cleanup = 0.0 if planner is None else planner.cleanup_timeout_seconds
        root = resolved.project_paths.root
        configured = {
            "configured_descriptor": selection.descriptor("prompt_enhancer").model_dump(mode="json")
        }

        def unavailable(reason: str, identity: dict[str, Any]) -> PromptEnhancer:
            instance = cls(
                enhancement,
                client_context=None,
                call_identity=identity,
                project_root=root,
                limits=limits,
                cleanup_timeout_seconds=cleanup,
            )
            instance._setup_reason = reason
            return instance

        if enhancement.mode == "off" or (
            enhancement.mode == "caller_supplied" and not enhancement.verify_caller_supplied
        ):
            return unavailable("enhancer_instance_unavailable", configured)
        if limits is None:
            return unavailable("enhancer_planner_not_configured", configured)
        try:
            selected = role_settings(resolved, "prompt_enhancer")
        except ValueError:
            return unavailable("enhancer_setup_unsupported", configured)
        clients: Any = None
        context: EnhancerClientContext | None = None
        if selected.settings.require_vision().deployment_mode == "managed_local":
            if managed_clients is not None:
                identity = role_call_identity(resolved, "prompt_enhancer")
                if managed_clients.connection_digest != identity_digest(
                    connection_payload(selected.settings.require_vision())
                ):
                    return unavailable("planner_instance_identity_mismatch", identity)
                clients = async_managed_qwen_client_pool_from_settings(
                    selected, pool=managed_clients.pool, stage="prompt_enhancer"
                )
                if clients.cleanup_reserve_seconds >= cleanup:
                    return unavailable("enhancer_cleanup_budget_insufficient", identity)
                context = clients.lease
        else:

            @asynccontextmanager
            async def external_context(_shutdown_deadline: float, _work_deadline: float) -> Any:
                async with async_qwen_client_from_settings(
                    selected, stage="prompt_enhancer"
                ) as client:
                    yield client

            context = external_context
        instance = cls(
            enhancement,
            client_context=context,
            call_identity=role_call_identity(resolved, "prompt_enhancer"),
            project_root=root,
            limits=limits,
            cleanup_timeout_seconds=cleanup,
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
        supplied: str | None = None,
        ledger: RequirementLedger | None,
        budget: GeneratorPromptBudget | None,
        generator_identity: dict[str, str],
        generator_limit: int,
        request_id: str,
        original_format: PromptFormat = PromptFormat.NATURAL_LANGUAGE,
    ) -> EnhancementResult:
        """Resolve the prompt to generate from; a failure is a recorded plain-prompt fallback."""
        mode = self.settings.mode
        identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
        lineage: dict[str, Any] = {
            "mode": mode,
            "origin": "none",
            "verified": False,
            "original_prompt_sha256": hashlib.sha256(original.encode()).hexdigest(),
            "candidate_prompt_sha256": None,
            "enhanced_prompt_sha256": None,
            "original_ledger_sha256": None if ledger is None else ledger.sha256,
            "candidate_ledger_sha256": None,
            "calls": 0,
            "verification_calls": 0,
            "role_identity": identity,
            "enhancer_provider_id": descriptor.get("provider_id"),
            "enhancer_model_id": descriptor.get("model_id"),
            "runtime_revision": descriptor.get("runtime_revision"),
            "call_budget": self.settings.calls_per_request,
            "verification_call_budget": self.settings.verification_calls_per_request,
            "enhancer_prompt": self._system_prompt,
            "verification_prompt": None,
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

        if supplied is not None:
            if mode != "caller_supplied":
                raise ValueError("an enhanced prompt is accepted only in caller_supplied mode")
            lineage["origin"] = "caller"
            lineage["candidate_prompt_sha256"] = hashlib.sha256(supplied.encode()).hexdigest()
        elif mode == "off":
            return result("disabled")
        elif mode == "caller_supplied":
            return result("no_enhanced_prompt_supplied")
        else:
            lineage["origin"] = "vlm"
        needs_check = mode == "vlm" or self.settings.verify_caller_supplied
        if not needs_check:
            # R-188: a caller-supplied prompt is trusted unless the check is required.
            if budget is not None:
                reason = self._budget_refusal(budget, supplied, generator_identity, generator_limit)
                if reason is not None:
                    return result(reason)
            return result("caller_supplied_trusted", supplied)
        if ledger is None:
            return result("original_ledger_unavailable")
        refusal = original_ledger_refusal(original, ledger)
        if refusal is not None:
            return result(refusal)
        if budget is None:
            return result("generator_token_budget_unavailable")
        if budget.identity != generator_identity or budget.limit != generator_limit:
            return result("generator_token_budget_identity_mismatch")
        if self._context is None:
            return result(self._setup_reason)
        if self._limits is None:
            return result("enhancer_planner_not_configured")
        loop = asyncio.get_running_loop()
        work_deadline = loop.time() + self.settings.timeout_seconds
        shutdown_deadline = work_deadline + self._cleanup_seconds
        outcome: tuple[str | None, str] = (None, "enhancer_failed")
        try:
            async with asyncio.timeout_at(shutdown_deadline):
                async with self._context(shutdown_deadline, work_deadline) as client:
                    try:
                        async with asyncio.timeout_at(work_deadline):
                            outcome = await self._calls(
                                client,
                                original=original,
                                supplied=supplied,
                                ledger=ledger,
                                budget=budget,
                                generator_identity=generator_identity,
                                generator_limit=generator_limit,
                                request_id=request_id,
                                original_format=original_format,
                                work_deadline=work_deadline,
                                lineage=lineage,
                            )
                    except TimeoutError:
                        outcome = (None, "timeout")
        except TimeoutError:
            return result("timeout")
        except ValidationError:
            return result("invalid_output")
        except Exception as error:
            return result(self._failure_reason(error))
        return result(outcome[1], outcome[0])

    def _budget_refusal(
        self,
        budget: GeneratorPromptBudget,
        prompt: str | None,
        generator_identity: dict[str, str],
        generator_limit: int,
    ) -> str | None:
        assert prompt is not None
        if budget.identity != generator_identity or budget.limit != generator_limit:
            return "generator_token_budget_identity_mismatch"
        try:
            count = budget.count(prompt)
        except Exception:
            return "generator_token_budget_unavailable"
        if type(count) is not int or count <= 0:
            return "generator_token_budget_invalid"
        if count > generator_limit:
            return "generator_token_budget_overflow"
        return None

    def _remaining(self, work_deadline: float) -> float:
        remaining = work_deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError
        return min(self.settings.call_timeout_seconds, remaining)

    async def _calls(
        self,
        client: Any,
        *,
        original: str,
        supplied: str | None,
        ledger: RequirementLedger,
        budget: GeneratorPromptBudget,
        generator_identity: dict[str, str],
        generator_limit: int,
        request_id: str,
        original_format: PromptFormat,
        work_deadline: float,
        lineage: dict[str, Any],
    ) -> tuple[str | None, str]:
        candidate = supplied
        if candidate is None:
            lineage["calls"] = 1
            raw = await client.request_inline_completion(
                system_text=self._system_text,
                user_text=original,
                images=(),
                owner_run_id=request_id,
                stage=REWRITE_STAGE,
                response_schema=EnhancementOutput.model_json_schema(),
                timeout_seconds=self._remaining(work_deadline),
            )
            output = validate_json_bounded(
                EnhancementOutput, raw.content, max_depth=MAX_STORED_JSON_DEPTH
            )
            candidate = output.prompt
            lineage["candidate_prompt_sha256"] = hashlib.sha256(candidate.encode()).hexdigest()
        refusal = self._budget_refusal(budget, candidate, generator_identity, generator_limit)
        if refusal is not None:
            return None, refusal
        if candidate == original:
            lineage["verified"] = True
            return candidate, "preservation_proven"
        extracted, reason = await self._candidate_ledger(
            client,
            candidate=candidate,
            original_format=original_format,
            request_id=request_id,
            work_deadline=work_deadline,
            lineage=lineage,
        )
        if extracted is None:
            return None, reason
        lineage["candidate_ledger_sha256"] = extracted.sha256
        mismatch = ledger_mismatch(ledger, extracted)
        if mismatch is not None:
            return None, mismatch
        lineage["verified"] = True
        return candidate, "ledger_equivalence_verified"

    async def _candidate_ledger(
        self,
        client: Any,
        *,
        candidate: str,
        original_format: PromptFormat,
        request_id: str,
        work_deadline: float,
        lineage: dict[str, Any],
    ) -> tuple[RequirementLedger | None, str]:
        from .qwen_client import parse_single_json_object
        from .requirement_planner import render_requirement_planner_prompt_for_envelopes

        limits = self._limits
        assert limits is not None
        try:
            envelope = build_prompt_envelope(
                prompt_id="enhancement-candidate",
                role=PromptRole.ORIGINAL,
                raw_content=candidate,
                declared_format=original_format,
            )
        except ValueError:
            return None, "candidate_prompt_invalid"
        structured = build_structured_requirement_ledger(
            envelope, max_atomic_excerpt_units=limits.max_atomic_excerpt_units
        )
        if structured.status is LedgerStatus.COMPLETE:
            return structured, ""
        rendered = render_requirement_planner_prompt_for_envelopes(
            envelope,
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            max_atomic_excerpt_units=limits.max_atomic_excerpt_units,
        )
        lineage["verification_calls"] = 1
        lineage["verification_prompt"] = {
            "revision": rendered.prompt_revision,
            "sha256": rendered.sha256,
        }
        raw = await client.request_inline_completion(
            system_text=rendered.system_text,
            user_text=rendered.user_text,
            images=(),
            owner_run_id=request_id,
            stage=LEDGER_STAGE,
            response_schema=rendered.response_schema,
            timeout_seconds=self._remaining(work_deadline),
        )
        try:
            payload = RequirementPlannerPayload.model_validate(
                parse_single_json_object(raw.content, limits.max_response_bytes)
            )
        except (ValueError, ValidationError):
            return None, "candidate_verification_invalid_json"
        except Exception as error:
            if getattr(error, "code", None) in {"invalid_json_structure", "invalid_json"}:
                return None, "candidate_verification_invalid_json"
            raise
        identity = loads_bounded(self._identity_json, max_depth=MAX_STORED_JSON_DEPTH)
        descriptor = identity.get("descriptor", identity.get("configured_descriptor", {}))
        _bound, issues = resolve_planner_payload(
            envelope, payload, max_atomic_excerpt_units=limits.max_atomic_excerpt_units
        )
        attempt = PlannerAttemptEvidence(
            provider_id=QWEN_PLANNER_PROVIDER_ID,
            model_id=descriptor.get("model_id") or "enhancer-role",
            runtime_revision=descriptor.get("runtime_revision"),
            attempt=PlannerAttemptKind.NORMAL,
            outcome=(
                PlannerAttemptOutcome.INCOMPLETE_COVERAGE
                if any(item.blocking for item in issues)
                else PlannerAttemptOutcome.SUCCEEDED
            ),
            response_sha256=raw.sha256,
        )
        try:
            extracted = ledger_from_planner_payload(
                original=envelope,
                enhanced=None,
                payload=payload,
                extraction_method=ExtractionMethod.QWEN,
                provider_id=QWEN_PLANNER_PROVIDER_ID,
                attempts=(attempt,),
                max_atomic_excerpt_units=limits.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=limits.min_blocking_uncovered_run_units,
                max_uncovered_unit_fraction=limits.max_uncovered_unit_fraction,
            )
        except (ValueError, ValidationError):
            return None, "candidate_ledger_invalid"
        return extracted, ""

    @staticmethod
    def _failure_reason(error: Exception) -> str:
        from .qwen_client import QwenClientError

        if isinstance(error, QwenClientError):
            code = error.code if error.code in _CLIENT_FAILURE_CODES else "unknown"
            return "refused_" + code
        if isinstance(error, (ValueError, TypeError, AttributeError)):
            return "invalid_output"
        return "enhancer_failed"
