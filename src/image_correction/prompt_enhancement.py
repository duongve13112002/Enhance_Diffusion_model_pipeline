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

Generation pipeline (R-226, R-231). With ``GenerationEnhancementSettings`` the mode may
also be ``caller_or_vlm`` (a caller prompt wins; otherwise the role writes it), the role
sees the allocated reference images and a template of the generator's family, and the
ledger check may be ``additive`` (R-187 and R-200 amended for generation only). Additive
fail-closed invariant, an allowlist: a candidate is accepted only if it contains no image
index token, its ledger is complete and trusted, every original COUNT and NEGATIVE
requirement is present and no other one is added, every other original requirement and
binding is preserved, the script set is equal, and each added requirement is of an
addable kind (it is then recorded as a non-mandatory detail). Anything else falls back to
the plain prompt. Without these settings every behaviour above is unchanged.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded

from .audit_plan import RequirementKind
from .prompts import PromptFormat, PromptRole, build_prompt_envelope
from .reference_prompt_compiler import prompt_image_indexes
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
from .vlm_prompts import PromptTemplateProvenance, VlmPromptRenderer
from .vlm_selection import PromptEnhancementSettings, identity_digest

if TYPE_CHECKING:
    from .config import GenerationEnhancementSettings
    from .qwen_client import InlineImageAttachment

# Protocol-bound mode vocabulary of the generation pipeline: modes that admit a caller
# prompt, and modes that may let the enhancer role write one.
_GENERATION_CALLER_MODES: Final = frozenset({"caller_supplied", "caller_or_vlm"})
# Requirement kinds a rewrite may add as non-mandatory details (an allowlist). COUNT and
# NEGATIVE are never added, and IDENTITY is not a detail: a name read off a reference
# image would become an identity claim the prompt never made.
_ADDABLE_KINDS: Final = frozenset(
    {
        RequirementKind.ENTITY,
        RequirementKind.ATTRIBUTE,
        RequirementKind.RELATION,
        RequirementKind.EVENT,
        RequirementKind.GLOBAL,
    }
)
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


def _provenance_record(provenance: PromptTemplateProvenance) -> dict[str, str]:
    return {
        "prompt_id": provenance.prompt_id,
        "revision": provenance.revision,
        "sha256": provenance.sha256,
    }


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
    untrusted = _untrusted_ledger(original, candidate)
    if untrusted is not None:
        return untrusted
    inverting = frozenset({RequirementKind.COUNT, RequirementKind.NEGATIVE})
    if _values(original, inverting) != _values(candidate, inverting):
        return "candidate_count_or_negation_differs"
    if _values(original) != _values(candidate):
        return "candidate_requirements_differ"
    if _bindings(original) != _bindings(candidate):
        return "candidate_binding_structure_differs"
    if _scripts(original) != _scripts(candidate):
        return "candidate_script_differs"
    return None


def _untrusted_ledger(original: RequirementLedger, candidate: RequirementLedger) -> str | None:
    for ledger in (original, candidate):
        if (
            ledger.status != LedgerStatus.COMPLETE
            or ledger.coverage_verdict != CoverageVerdict.TRUSTED
        ):
            return (
                "candidate_ledger_untrusted" if ledger is candidate else "original_ledger_untrusted"
            )
    return None


def _values(
    ledger: RequirementLedger, only: frozenset[RequirementKind] | None = None
) -> Counter[tuple[str, str]]:
    return Counter(
        (item.kind.value, _value(item.text))
        for item in ledger.requirements
        if only is None or item.kind in only
    )


def _bindings(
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


def ledger_additive_mismatch(
    original: RequirementLedger, candidate: RequirementLedger
) -> str | None:
    """Compare a generation rewrite's ledger with the original's, allowing added details.

    None means the candidate keeps every original requirement and adds at most
    non-mandatory details of an addable kind. The first failing rule names the cause:
    ``count_changed`` (the COUNT multiset differs: a count was dropped, changed or added),
    ``negation_added`` (a NEGATIVE requirement not in the original), ``requirement_dropped``
    (an original NEGATIVE or other requirement is missing), ``requirement_changed`` (one
    is missing while the same kind has a new value), ``identity_added`` or
    ``requirement_kind_not_addable`` (a new requirement of a kind outside the allowlist),
    ``binding_changed`` (an original requirement lost or changed its dependency
    structure) and ``script_changed``. Values are normalized as in ``ledger_mismatch``.
    """
    untrusted = _untrusted_ledger(original, candidate)
    if untrusted is not None:
        return untrusted
    inverting = frozenset({RequirementKind.COUNT, RequirementKind.NEGATIVE})
    if _values(original, frozenset({RequirementKind.COUNT})) != _values(
        candidate, frozenset({RequirementKind.COUNT})
    ):
        return "count_changed"
    negatives = frozenset({RequirementKind.NEGATIVE})
    if _values(candidate, negatives) - _values(original, negatives):
        return "negation_added"
    if _values(original, negatives) - _values(candidate, negatives):
        return "requirement_dropped"
    others = frozenset(RequirementKind) - inverting
    missing = _values(original, others) - _values(candidate, others)
    added = _values(candidate, others) - _values(original, others)
    if missing:
        added_kinds = {kind for kind, _text in added}
        if any(kind in added_kinds for kind, _text in missing):
            return "requirement_changed"
        return "requirement_dropped"
    for kind, _text in added:
        if RequirementKind(kind) not in _ADDABLE_KINDS:
            if kind == RequirementKind.IDENTITY:
                return "identity_added"
            return "requirement_kind_not_addable"
    if _bindings(original) - _bindings(candidate):
        return "binding_changed"
    if _scripts(original) != _scripts(candidate):
        return "script_changed"
    return None


def ledger_added_details(
    original: RequirementLedger, candidate: RequirementLedger
) -> tuple[tuple[str, str], ...]:
    """Return the ``(kind, normalized value)`` requirements a candidate adds, sorted.

    Call it only after ``ledger_additive_mismatch`` returned None. These are non-mandatory
    details: they are recorded as such and never reach a verifier as requirements.
    """
    return tuple(sorted((_values(candidate) - _values(original)).elements()))


def image_index_refusal(text: str, reference_count: int, *, subject: str) -> str | None:
    """Refuse an image index token in a prompt that the code will tag with its own roster.

    The reference roster compiler is the only source of index tokens, so a prompt that
    already names an index would duplicate or contradict it. ``image_index_unbound`` marks
    a token that names no supplied reference at all (``reference_count`` is how many
    exist); ``contains_image_index`` a token that would collide with the roster.
    """
    indexes = prompt_image_indexes(text)
    if not indexes:
        return None
    if any(index < 1 or index > reference_count for index in indexes):
        return f"{subject}_image_index_unbound"
    return f"{subject}_contains_image_index"


def _supplied_references(
    references: Sequence[InlineImageAttachment],
) -> tuple[InlineImageAttachment, ...]:
    from .qwen_client import InlineImageAttachment

    items = tuple(references)
    if not all(isinstance(item, InlineImageAttachment) for item in items):
        raise ValueError("references must be InlineImageAttachment values")
    return items


def _reference_refusal(
    supplied: Sequence[InlineImageAttachment], sent: Sequence[InlineImageAttachment]
) -> str | None:
    """Refuse references the enhancer role cannot be shown without ambiguity."""
    if len({item.image_id for item in supplied}) != len(supplied):
        return "reference_images_duplicate"
    # The role reads each label, so a label naming an index would teach it a token.
    if any(prompt_image_indexes(item.label) for item in sent):
        return "reference_label_contains_image_index"
    return None


def prompt_budget_refusal(
    budget: GeneratorPromptBudget,
    prompt: str,
    generator_identity: dict[str, str],
    generator_limit: int,
) -> str | None:
    """Return why ``prompt`` cannot be measured against the generator's own budget."""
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
        generation: GenerationEnhancementSettings | None = None,
    ) -> None:
        self.settings = PromptEnhancementSettings.model_validate(settings.model_dump())
        self._generation: GenerationEnhancementSettings | None = None
        if generation is not None:
            from .config import GenerationEnhancementSettings

            self._generation = GenerationEnhancementSettings.model_validate(generation.model_dump())
        self._managed_clients: Any = None
        self._context = client_context
        self._setup_reason = "enhancer_instance_unavailable"
        self._limits = limits
        self._cleanup_seconds = float(cleanup_timeout_seconds)
        # Snapshot evidence inputs before awaiting or accepting concurrent calls.
        self._identity_json = json.dumps(call_identity, allow_nan=False)
        renderer = VlmPromptRenderer(project_root)
        system_text, provenance = renderer.prompt_enhancer_system()
        self._system_text = system_text
        self._system_prompt = _provenance_record(provenance)
        # One approved template per generator family, resolved once from configuration.
        self._family_prompts: dict[str, tuple[str, dict[str, str]]] = {}
        if self._generation is not None:
            for family, prompt_id in self._generation.prompt_ids.items():
                text, family_provenance = renderer.generation_enhancer_system(prompt_id)
                self._family_prompts[family] = (text, _provenance_record(family_provenance))

    @property
    def mode(self) -> str:
        """The configured mode: the generation setting when present, else the role setting."""
        return self.settings.mode if self._generation is None else self._generation.mode

    @property
    def _verify_caller(self) -> bool:
        if self._generation is not None:
            return self._generation.verify_caller_supplied
        return self.settings.verify_caller_supplied

    @classmethod
    def from_resolved(
        cls,
        resolved: Any,
        *,
        managed_clients: Any = None,
        generation: GenerationEnhancementSettings | None = None,
    ) -> PromptEnhancer:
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
                generation=generation,
            )
            instance._setup_reason = reason
            return instance

        # The generation settings, when given, replace the role's mode and verify option.
        mode = enhancement.mode if generation is None else generation.mode
        verify = (
            enhancement.verify_caller_supplied
            if generation is None
            else generation.verify_caller_supplied
        )
        if mode == "off" or (mode == "caller_supplied" and not verify):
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
            generation=generation,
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
        references: Sequence[InlineImageAttachment] = (),
        generator_family: str | None = None,
        compose: Callable[[str], str] | None = None,
    ) -> EnhancementResult:
        """Resolve the prompt to generate from; a failure is a recorded plain-prompt fallback.

        ``references``, ``generator_family`` and ``compose`` belong to the generation
        pipeline and need ``GenerationEnhancementSettings``. ``references`` are the allocated
        images in roster order; the enhancer role sees the first ``max_reference_images``.
        ``generator_family`` selects the template. ``compose`` maps a candidate to the
        final prompt the generator receives (the candidate plus the code-owned reference
        roster); its token count is measured against the generator budget.
        """
        mode = self.mode
        generation = self._generation
        if generation is None and (references or generator_family is not None or compose):
            raise ValueError("references, generator_family and compose need generation settings")
        supplied_references: tuple[InlineImageAttachment, ...] = ()
        system_text, system_prompt = self._system_text, self._system_prompt
        if generation is not None:
            if generator_family is None or generator_family not in self._family_prompts:
                raise ValueError("generator_family is not a configured generator family")
            system_text, system_prompt = self._family_prompts[generator_family]
            supplied_references = _supplied_references(references)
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
            "enhancer_prompt": system_prompt,
            "verification_prompt": None,
            "generator_identity_sha256": identity_digest(generator_identity),
            "generator_token_limit": generator_limit,
            "enhancement_status": "fallback",
        }
        if generation is not None:
            lineage |= {
                "ledger_check": generation.ledger_check,
                "generator_family": generator_family,
                "references_available": len(supplied_references),
                "reference_images": [],
                "references_omitted": 0,
                "added_details": [],
                "composed_prompt_sha256": None,
                "composed_prompt_fits": None,
            }

        def result(reason: str, prompt: str | None = None) -> EnhancementResult:
            lineage["reason"] = reason
            if prompt is not None:
                lineage["enhancement_status"] = "accepted"
                lineage["enhanced_prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
            return EnhancementResult(prompt, dict(lineage))

        caller_modes = _GENERATION_CALLER_MODES if generation is not None else {"caller_supplied"}
        if supplied is not None:
            if mode not in caller_modes:
                raise ValueError(
                    "an enhanced prompt is accepted only in "
                    + (" or ".join(sorted(caller_modes)) + " mode")
                )
            lineage["origin"] = "caller"
            lineage["candidate_prompt_sha256"] = hashlib.sha256(supplied.encode()).hexdigest()
        elif mode == "off":
            return result("disabled")
        elif mode == "caller_supplied":
            return result("no_enhanced_prompt_supplied")
        else:
            lineage["origin"] = "vlm"
        needs_check = lineage["origin"] == "vlm" or self._verify_caller
        if not needs_check:
            # R-188: a caller-supplied prompt is trusted unless the check is required.
            assert supplied is not None
            if generation is not None:
                refusal = image_index_refusal(
                    supplied, len(supplied_references), subject="candidate"
                )
                if refusal is not None:
                    lineage["image_index_tokens"] = list(prompt_image_indexes(supplied))
                    return result(refusal)
            if budget is not None:
                reason = self._budget_refusal(budget, supplied, generator_identity, generator_limit)
                if reason is not None:
                    return result(reason)
                self._record_composition(
                    lineage, compose, supplied, budget, generator_identity, generator_limit
                )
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
        sent_references: tuple[InlineImageAttachment, ...] = ()
        if generation is not None and lineage["origin"] == "vlm":
            # A token already in the original names no reference of this roster (the code
            # owns the tags), and no rewrite could keep it, so the role is not called.
            refusal = image_index_refusal(
                original, len(supplied_references), subject="original_prompt"
            )
            if refusal is not None:
                lineage["image_index_tokens"] = list(prompt_image_indexes(original))
                return result(refusal)
            sent_references = supplied_references[: generation.max_reference_images]
            refusal = _reference_refusal(supplied_references, sent_references)
            if refusal is not None:
                return result(refusal)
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
                                system_text=system_text,
                                references=sent_references,
                                reference_count=len(supplied_references),
                                compose=compose,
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
        return prompt_budget_refusal(budget, prompt, generator_identity, generator_limit)

    @staticmethod
    def _record_composition(
        lineage: dict[str, Any],
        compose: Callable[[str], str] | None,
        candidate: str,
        budget: GeneratorPromptBudget,
        generator_identity: dict[str, str],
        generator_limit: int,
    ) -> None:
        """Measure the composed prompt (candidate plus roster) against the generator budget.

        An overflow does not reject the candidate: the caller drops the roster and the
        references and generates from the candidate alone (``roster_over_budget``).
        """
        if compose is None:
            return
        composed = compose(candidate)
        refusal = prompt_budget_refusal(budget, composed, generator_identity, generator_limit)
        lineage["composed_prompt_sha256"] = hashlib.sha256(composed.encode()).hexdigest()
        lineage["composed_prompt_fits"] = refusal is None
        if refusal is not None:
            lineage["composed_prompt_refusal"] = refusal
            lineage["roster_over_budget"] = refusal == "generator_token_budget_overflow"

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
        system_text: str,
        references: Sequence[InlineImageAttachment],
        reference_count: int,
        compose: Callable[[str], str] | None,
    ) -> tuple[str | None, str]:
        generation = self._generation
        candidate = supplied
        if candidate is None:
            lineage["calls"] = 1
            if generation is not None:
                lineage["reference_images"] = [
                    {
                        "order": order,
                        "label": item.label,
                        "image_id": item.image_id,
                        "sha256": item.sha256,
                        "media_type": item.media_type,
                        "width": item.width,
                        "height": item.height,
                    }
                    for order, item in enumerate(references, start=1)
                ]
                lineage["references_omitted"] = reference_count - len(references)
            raw = await client.request_inline_completion(
                system_text=system_text,
                user_text=original,
                images=tuple(references),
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
        if generation is not None:
            # Before any ledger call: the code roster is the only source of index tokens.
            refusal = image_index_refusal(candidate, reference_count, subject="candidate")
            if refusal is not None:
                lineage["image_index_tokens"] = list(prompt_image_indexes(candidate))
                return None, refusal
        refusal = self._budget_refusal(budget, candidate, generator_identity, generator_limit)
        if refusal is not None:
            return None, refusal
        if candidate == original:
            lineage["verified"] = True
            self._record_composition(
                lineage, compose, candidate, budget, generator_identity, generator_limit
            )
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
        if generation is not None and generation.ledger_check == "additive":
            mismatch = ledger_additive_mismatch(ledger, extracted)
            if mismatch is not None:
                lineage["rejection_class"] = "ledger_additive_mismatch"
                return None, mismatch
            lineage["added_details"] = [
                {"kind": kind, "value": value, "mandatory": False}
                for kind, value in ledger_added_details(ledger, extracted)
            ]
            accepted = "ledger_additive_verified"
        else:
            mismatch = ledger_mismatch(ledger, extracted)
            if mismatch is not None:
                return None, mismatch
            accepted = "ledger_equivalence_verified"
        lineage["verified"] = True
        self._record_composition(
            lineage, compose, candidate, budget, generator_identity, generator_limit
        )
        return candidate, accepted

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
