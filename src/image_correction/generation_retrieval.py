"""Generation keyword set and retrieval under the generation principal (GEN-RETRIEVAL).

User flow (R-219, R-225): take the prompt's keywords, ask the knowledge database for the
top m images of each of the top k keywords, give the images to the generator with the
prompt, and when nothing is found still generate.

Keywords come from the ledger of the ORIGINAL prompt by default. The option
``original_plus_caller_enhanced`` adds keywords of a CALLER-supplied enhanced prompt after
every original keyword, within ``enhanced_keyword_budget_calls`` planner invocations; a
prompt written by a VLM never creates a keyword (circular), and without a caller prompt
the lineage records ``enhanced_keywords_source: none`` (PM answer Q1).

Failure semantics (R-229, N078 section 5): no keyword or no match above the threshold is
text-only and NOT capped; an unavailable retrieval (setup, transport, authentication,
binding, expiry) is text-only and capped with ``retrieval_unavailable``. Over the cap the
lowest keywords are dropped by score (not capped). Nothing is sent to a cloud generator.

Fail-closed invariant (an allowlist): references enter the frozen bundle only from a
bundle that (a) the generation-principal client retrieved, (b) names that principal as
owner and (c) passes every test of ``generation_references``; any other path yields
text-only evidence with its reason, never a partial or guessed reference.
"""

from __future__ import annotations

import bisect
import hashlib
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final, Literal, Protocol

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_client import (
    AutoReferenceClientError,
    AutoReferenceKnowledgeClient,
    RetrievedBundle,
)
from image_correction.auto_reference_keywords import KeywordCandidate, KeywordExtraction
from image_correction.config import (
    GenerationAcceptanceSettings,
    GenerationRetrievalSettings,
    RequirementPlannerSettings,
)
from image_correction.generation_keyword_evidence import KeywordDecision
from image_correction.generation_keyword_gate import KeywordGate
from image_correction.generation_keywords import (
    NegationScopeUnprovenError,
    extract_generation_keywords,
    ledger_negative_scope,
    original_denied_texts,
)
from image_correction.generation_planning import (
    GenerationPlanningError,
    generation_prompt_envelope,
    is_trusted_generation_ledger,
    plan_generation_prompt,
)
from image_correction.generation_references import (
    LEDGER_UNTRUSTED,
    EnhancedKeywordsSource,
    GenerationBundleMaterial,
    GenerationExcludedRecord,
    GenerationKeyword,
    GenerationKeywordRecord,
    GenerationKeywordSource,
    GenerationReferenceBundle,
    GenerationReferenceError,
    GenerationRefillCandidate,
    KeywordStatus,
    PartDelivery,
    Resolution,
    RetrievalFailureDetail,
    VariantRequest,
    allocate_generation_references,
    build_generation_bundle,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_REQUEST_VERSION,
    AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
    GENERATION_PRINCIPAL_ID,
    AutoBundleFacet,
    AutoBundleKeyword,
    AutoBundleRequest,
    AutoReferenceBundle,
    ConceptPictureDrop,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole
from image_correction.references import StoreReaderPolicy
from image_correction.requirement_ledger import LedgerRequirement, RequirementLedger
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerImage,
    PlannerProviderError,
    PlannerSourceImageMissingError,
    RequirementPlannerService,
)
from image_correction.route_a_evidence import RouteAPick, build_route_a_rows
from image_correction.variant_selection import VariantDecision

# Protocol-bound: namespace of an enhanced-prompt requirement id inside one bundle request,
# so the two ledgers' ids (both start at R1) can never collide in one request.
ENHANCED_REQUIREMENT_PREFIX = "enhanced:"
_REGISTRY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
# Protocol-bound: RegistryId length bound of the bundle request and the planner request id.
_MAX_ID_CHARACTERS = 128
# Protocol-bound: suffix of the planner request id of the enhanced prompt (distinct call).
_ENHANCED_REQUEST_SUFFIX = "-enhanced"
_LEDGERS_BINDING = "generation-keyword-ledgers-v1"
# Protocol-bound: exclusion reason of a caller-enhanced keyword that names an object the
# original prompt negates.
NEGATED_IN_ORIGINAL = "negated_in_original"
# Protocol-bound: the knowledge service's closed freeze refusals of a route-A concept binding
# (``knowledge_production`` v3 keyword checks). Only these re-freeze the job without the picks.
ROUTE_A_BINDING_REFUSALS: Final = frozenset(
    {
        "concept_binding_unknown",
        "concept_binding_mismatch",
        "concept_binding_stale",
        "concept_not_in_pool",
        "concept_pool_disabled",
        "concept_assets_not_indexed",
    }
)
# Protocol-bound code of a client whose principal is not the generation principal.
CLIENT_PRINCIPAL_INVALID = "client_principal_invalid"
CLIENT_SETUP_FAILED = "client_setup_failed"
RETRIEVAL_FAILED = "retrieval_failed"
BUNDLE_INVALID = "bundle_invalid"
# Protocol-bound job cap reason of P4 (decision 355): an in-scope IDENTITY with no sent
# reference (``identity_unreferenced``).
IDENTITY_UNREFERENCED = "identity_unreferenced"
# Protocol-bound quote pairs of the ``quoted_identity_exempt`` check (straight, curly,
# guillemets, CJK corner brackets); a mismatched pair is not a quote.
_QUOTE_PAIRS: Mapping[str, str] = MappingProxyType({'"': '"', "“": "”", "«": "»", "「": "」"})
_QUOTE_CHARACTERS = frozenset(_QUOTE_PAIRS) | frozenset(_QUOTE_PAIRS.values())
# Safety-bound: stands for a syntax quote (a JSON string delimiter, a quote inside an XML tag)
# in the quote view; it is neither a quote character nor whitespace.
_SYNTAX_MARK = "\x00"
# Protocol-bound: the JSON string escapes (RFC 8259) the quote view decodes; ``\uXXXX`` is
# decoded separately. A control escape reads as a space.
_JSON_ESCAPES: Mapping[str, str] = MappingProxyType(
    {'"': '"', "\\": "\\", "/": "/", "b": " ", "f": " ", "n": " ", "r": " ", "t": " "}
)
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


class GenerationRetrievalDisabledError(RuntimeError):
    """Retrieval was requested while ``generation_pipeline.retrieval.mode`` is ``off``."""


@dataclass(frozen=True, slots=True)
class EnhancedKeywordPlan:
    """The planner result for a caller-enhanced prompt (never a VLM-written prompt)."""

    source: EnhancedKeywordsSource
    calls: int
    ledger: RequirementLedger | None = None
    envelope: PromptEnvelope | None = None


@dataclass(frozen=True, slots=True)
class GenerationKeywordSet:
    """Ranked keywords of one generation job: original first, enhanced after."""

    keywords: tuple[GenerationKeyword, ...]
    excluded: tuple[GenerationExcludedRecord, ...]
    failure: str | None
    ledger_sha256: str
    keyword_source: str
    enhanced_keywords_source: EnhancedKeywordsSource
    enhanced_planner_calls: int
    original_prompt_sha256: str
    enhanced_prompt_sha256: str | None
    # C11 e4: closed causes of the original ``negation_scope_unproven`` exclusions with counts
    # (``KeywordExtraction.admission``); diagnostic only, outside the frozen bundle body.
    admission: tuple[tuple[str, int], ...] = ()
    judge_refusals: tuple[tuple[GenerationKeywordSource, str, str], ...] = ()

    @property
    def requested(self) -> tuple[GenerationKeyword, ...]:
        return tuple(item for item in self.keywords if item.status == "request")

    @property
    def judge_candidates(self) -> tuple[GenerationKeyword, ...]:
        return tuple(item for item in self.keywords if item.can_judge)

    @property
    def cap_reasons(self) -> tuple[str, ...]:
        reasons: set[str] = set()
        if self.failure == LEDGER_UNTRUSTED:
            reasons.add(LEDGER_UNTRUSTED)
        if self.failure == "negation_scope_unproven" or any(
            item.source == "original" and item.reason == "negation_scope_unproven"
            for item in self.excluded
        ):
            reasons.add("negation_scope_unproven")
        if any(
            item.source == "original" and item.status == "query_unsupported"
            for item in self.keywords
        ):
            reasons.add("query_unsupported")
        return tuple(sorted(reasons))


@dataclass(frozen=True, slots=True)
class GenerationRetrievalOutcome:
    """The frozen bundle, the bytes of the images it sends and the exact service reply.

    ``route_a_picks`` are the route-A picks the frozen request actually carried (empty when
    there were none or the service refused their binding); ``route_a_refusal`` is the service's
    closed code when it refused the binding and the job was frozen again without the picks.
    """

    bundle: GenerationReferenceBundle
    images: Mapping[str, bytes]
    service_bundle_bytes: bytes | None
    route_a_picks: tuple[RouteAPick, ...] = ()
    route_a_refusal: str | None = None
    # Decision 477: the approved extras a verifier drop may be refilled with, in memory only.
    reserve: tuple[GenerationRefillCandidate, ...] = ()
    # Decision 357: the variant choice per keyword id (empty while variant selection is off).
    variants: Mapping[str, VariantDecision] = MappingProxyType({})
    # Decision 531: the payload-free evidence of an untrusted-ledger job (segments and the
    # negation judge); ``None`` for every trusted job, so its record keeps its keys.
    untrusted_record: Mapping[str, Any] | None = None
    # T-LANG-MODEL-FIRST G5: the payload-free evidence of the second-reader call over a trusted
    # job's keywords; ``None`` for an untrusted job (it has ``untrusted_record``).
    keyword_judge_record: Mapping[str, Any] | None = None
    # C11 e4: the keyword set's closed admission causes (``job.json`` ``retrieval.admission``);
    # empty when nothing was withheld as ``negation_scope_unproven``.
    admission: tuple[tuple[str, int], ...] = ()
    # C11 e3: the mixed-span split repair evidence of the plan (``None`` when nothing was split).
    mixed_span_record: Mapping[str, Any] | None = None
    # Counts from the accepted service reply, in reply order. None means no validated reply.
    above_threshold_counts: tuple[int, ...] | None = None
    catalogue_unselected: tuple[str, ...] = ()
    service_keyword_counts: tuple[tuple[str, int, int], ...] = ()
    keyword_decisions: tuple[KeywordDecision, ...] = ()


def keyword_decisions(keyword_set: GenerationKeywordSet) -> tuple[KeywordDecision, ...]:
    """Keep the exact final reason for each candidate without carrying its query text."""
    refused = {
        (source, identifier): code for source, identifier, code in keyword_set.judge_refusals
    }
    rows: list[KeywordDecision] = []
    for item in keyword_set.keywords:
        if item.status == "request":
            code = (
                "entity_span_affirmed"
                if item.query == item.entity_span_query
                else "query_requested"
            )
        elif item.status == "query_unsupported":
            code = item.refusal_code or "query_binding_unsupported"
        else:
            code = item.status
        rows.append(KeywordDecision(item.source, item.ledger_requirement_id, item.keyword_id, code))
    for excluded in keyword_set.excluded:
        code = excluded.reason
        if code == "negation_scope_unproven":
            code = refused.get((excluded.source, excluded.ledger_requirement_id), code)
        rows.append(KeywordDecision(excluded.source, excluded.ledger_requirement_id, None, code))
    return tuple(dict.fromkeys(rows))


def original_prompt_envelope(request_id: str, prompt: str) -> PromptEnvelope:
    """The ORIGINAL-role envelope ``plan_generation_prompt`` binds its ledger to."""

    return generation_prompt_envelope(request_id, PromptRole.ORIGINAL, prompt)


async def plan_caller_enhanced_keywords(
    service: RequirementPlannerService,
    *,
    request_id: str,
    caller_enhanced_prompt: str,
    allow_cloud: bool,
    budget_calls: int,
    source_image: PlannerImage | None,
    edit_job: bool,
    escalation_job_id: str | None = None,
) -> EnhancedKeywordPlan:
    """Plan a caller-supplied enhanced prompt within ``budget_calls`` planner invocations.

    A busy or failing provider is retried while the budget lasts; a ledger that is not
    bound to the prompt or is not trusted yields no keyword (optional extras never cap).
    ``escalation_job_id`` is the generation job's id, not the suffixed planner request
    id, so Claude escalation counts this call within the same job (decision 236).

    ``source_image`` and ``edit_job`` are the job's facts, so every caller states them. On a
    planner that shows SOURCE, every call for an edit carries the job's image, like its first
    plan (decision 1069). On one that does not, this call stays the text-only plan it always
    was.

    Raises:
        PlannerSourceImageMissingError: the planner shows SOURCE and the edit has no image.
    """

    if type(budget_calls) is not int or budget_calls < 0:
        raise ValueError("budget_calls must be a non-negative integer")
    if not isinstance(caller_enhanced_prompt, str):
        raise TypeError("caller_enhanced_prompt must be a string")
    enhanced_id = request_id + _ENHANCED_REQUEST_SUFFIX
    if len(enhanced_id) > _MAX_ID_CHARACTERS:
        raise ValueError("request_id is too long for the enhanced planner request id")
    shown: PlannerImage | None = None
    if (edit_job or source_image is not None) and service.include_source_image:
        if source_image is None:
            raise PlannerSourceImageMissingError()
        shown = source_image
    calls = 0
    while calls < budget_calls:
        calls += 1
        try:
            ledger = await plan_generation_prompt(
                service,
                request_id=enhanced_id,
                original_prompt=caller_enhanced_prompt,
                allow_cloud=allow_cloud,
                escalation_job_id=escalation_job_id,
                source_image=shown,
            )
        except (PlannerBusyError, PlannerProviderError):
            continue
        except GenerationPlanningError:
            return EnhancedKeywordPlan("caller_enhanced_unavailable", calls)
        if not is_trusted_generation_ledger(ledger):
            return EnhancedKeywordPlan("caller_enhanced_untrusted", calls)
        envelope = original_prompt_envelope(enhanced_id, caller_enhanced_prompt)
        return EnhancedKeywordPlan("caller_enhanced", calls, ledger, envelope)
    return EnhancedKeywordPlan("caller_enhanced_unavailable", calls)


def _source_span(ledger: RequirementLedger, requirement_id: str) -> tuple[int, int] | None:
    """The requirement's planner offsets (``None`` when the ledger holds none for it)."""

    for item in ledger.requirements:
        if item.id == requirement_id:
            start, end = item.source.start, item.source.end
            return None if start is None or end is None else (start, end)
    return None


def _candidate_keyword(
    candidate: KeywordCandidate,
    ledger: RequirementLedger,
    *,
    keyword_id: str,
    source: GenerationKeywordSource,
) -> GenerationKeyword:
    if source == "original":
        requirement_id = candidate.requirement_id
    else:
        requirement_id = ENHANCED_REQUIREMENT_PREFIX + candidate.requirement_id
        if (
            len(requirement_id) > _MAX_ID_CHARACTERS
            or _REGISTRY_ID.fullmatch(requirement_id) is None
        ):
            raise GenerationReferenceError("enhanced requirement id is not a registry id")
    return GenerationKeyword(
        keyword_id=keyword_id,
        requirement_id=requirement_id,
        ledger_requirement_id=candidate.requirement_id,
        source=source,
        query=candidate.query,
        status=candidate.status,
        subject=candidate.subject,
        stated_attributes=candidate.stated_attributes,
        facets=candidate.facets,
        source_span=_source_span(ledger, candidate.requirement_id),
        refusal_code=candidate.refusal_code,
        entity_span_query=candidate.entity_span_query,
        entity_span=candidate.entity_span,
    )


def build_generation_keyword_set(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    settings: GenerationRetrievalSettings,
    enhanced: EnhancedKeywordPlan | None = None,
) -> GenerationKeywordSet:
    """Return the ranked keywords of a TRUSTED original ledger (and optional extras).

    ``settings.keyword_source`` decides whether ``enhanced`` may be used; passing a plan
    when the source is ``original`` is a caller error, never silently ignored. At most
    ``settings.max_keywords`` keywords are requested, original ones first. A ledger that
    is not COMPLETE and TRUSTED yields no keyword and the cap reason ``ledger_untrusted``.
    """

    if ledger.original_prompt_sha256 != original.sha256:
        raise GenerationReferenceError("ledger is not bound to the original prompt")
    if settings.keyword_source == "original" and enhanced is not None:
        raise ValueError("keyword_source original does not accept an enhanced keyword plan")
    if (
        enhanced is not None
        and enhanced.ledger is not None
        and (
            enhanced.envelope is None
            or enhanced.ledger.original_prompt_sha256 != enhanced.envelope.sha256
            or enhanced.source != "caller_enhanced"
        )
    ):
        raise GenerationReferenceError("enhanced ledger is not bound to the caller prompt")
    if not is_trusted_generation_ledger(ledger):
        # N078 section 5: an incomplete or review-needing ledger retrieves nothing and caps.
        return GenerationKeywordSet(
            keywords=(),
            excluded=(),
            failure=LEDGER_UNTRUSTED,
            ledger_sha256=ledger.sha256,
            keyword_source=settings.keyword_source,
            enhanced_keywords_source="none",
            enhanced_planner_calls=0 if enhanced is None else enhanced.calls,
            original_prompt_sha256=original.sha256,
            enhanced_prompt_sha256=None,
        )
    k = settings.max_keywords
    gate = keyword_gate(settings)
    base = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=planner_settings,
        gate=gate,
        max_keywords=k,
        entity_span_rows=settings.entity_span_rows,
    )
    keywords: list[GenerationKeyword] = []
    excluded: list[GenerationExcludedRecord] = [
        GenerationExcludedRecord(
            source="original", ledger_requirement_id=item.requirement_id, reason=item.reason
        )
        for item in base.excluded
    ]
    for candidate in base.candidates:
        keywords.append(
            _candidate_keyword(
                candidate,
                ledger,
                keyword_id=f"G{len(keywords) + 1}",
                source="original",
            )
        )
    used_source: EnhancedKeywordsSource = "none"
    # A sent call counts even when an unproven negation scope keeps its keywords out.
    calls = 0 if enhanced is None else enhanced.calls
    enhanced_sha: str | None = None
    ledger_sha = ledger.sha256
    if base.failure is None and settings.keyword_source == "original_plus_caller_enhanced":
        plan = enhanced if enhanced is not None else EnhancedKeywordPlan("none", 0)
        used_source = plan.source
        denied = original_denied_texts(ledger, original=original, planner_settings=planner_settings)
        if denied is None:
            # The negative scope was proven by the extraction above; losing it here is
            # fail-closed: no keyword of the caller prompt is admitted.
            used_source = "caller_enhanced_untrusted"
        elif plan.ledger is not None and plan.envelope is not None:
            enhanced_sha = plan.envelope.sha256
            # A hand-built plan is checked like a planned one (F4 sibling): an untrusted
            # caller ledger yields no extra (failure ``ledger_untrusted``), as does an
            # unproven caller negative scope.
            extra = extract_generation_keywords(
                plan.ledger,
                original=plan.envelope,
                planner_settings=planner_settings,
                gate=gate,
                max_keywords=k,
                entity_span_rows=settings.entity_span_rows,
            )
            if extra.failure is not None:
                used_source = "caller_enhanced_untrusted"
            else:
                _admit_caller_keywords(plan.ledger, extra, denied, keywords, excluded, k)
                if any(item.source == "caller_enhanced" and item.can_judge for item in keywords):
                    ledger_sha = combined_ledger_sha256(ledger.sha256, plan.ledger.sha256)
    ids = [item.requirement_id for item in keywords]
    if len(set(ids)) != len(ids):
        raise GenerationReferenceError("keyword requirement ids collide")
    return GenerationKeywordSet(
        keywords=tuple(keywords),
        excluded=tuple(excluded),
        failure=base.failure,
        ledger_sha256=ledger_sha,
        keyword_source=settings.keyword_source,
        enhanced_keywords_source=used_source,
        enhanced_planner_calls=calls,
        original_prompt_sha256=original.sha256,
        enhanced_prompt_sha256=enhanced_sha,
        admission=base.admission,
    )


def _admit_caller_keywords(
    plan_ledger: RequirementLedger,
    extra: KeywordExtraction,
    denied: tuple[str, ...],
    keywords: list[GenerationKeyword],
    excluded: list[GenerationExcludedRecord],
    k: int,
) -> None:
    """Append the caller prompt's keywords after the original ones (in place)."""

    taken = {item.query for item in keywords}
    used = sum(item.can_judge for item in keywords)
    for item in extra.excluded:
        excluded.append(
            GenerationExcludedRecord(
                source="caller_enhanced",
                ledger_requirement_id=item.requirement_id,
                reason=item.reason,
            )
        )
    for candidate in extra.candidates:
        if denied:
            # ATK-RET-NEG-01 (decisions 576, 577): no word overlap decides which extra may
            # return, so when the ORIGINAL prompt denies anything at all no extra of the
            # caller's prompt is admitted (the rule of ``prompt_enhancement``: nothing is
            # added beside a negation).
            excluded.append(
                GenerationExcludedRecord(
                    source="caller_enhanced",
                    ledger_requirement_id=candidate.requirement_id,
                    reason=NEGATED_IN_ORIGINAL,
                )
            )
            continue
        if candidate.query in taken:
            excluded.append(
                GenerationExcludedRecord(
                    source="caller_enhanced",
                    ledger_requirement_id=candidate.requirement_id,
                    reason="duplicate_of_original",
                )
            )
            continue
        taken.add(candidate.query)
        keyword = _candidate_keyword(
            candidate,
            plan_ledger,
            keyword_id=f"G{len(keywords) + 1}",
            source="caller_enhanced",
        )
        if keyword.can_judge:
            if used >= k:
                keyword = _with_status(keyword, "keyword_limit_exceeded")
            else:
                used += 1
        keywords.append(keyword)


def keyword_gate(settings: GenerationRetrievalSettings) -> KeywordGate:
    """The surface-gate limits configured under ``generation_pipeline.retrieval``."""

    return KeywordGate(
        max_characters=settings.max_keyword_characters,
    )


def _with_status(keyword: GenerationKeyword, status: KeywordStatus) -> GenerationKeyword:
    return replace(keyword, status=status)


def combined_ledger_sha256(original_sha256: str, enhanced_sha256: str) -> str:
    """The ledger digest a request binds when it carries keywords of both ledgers."""

    return hashlib.sha256(
        canonical_json_bytes(
            {
                "schema": _LEDGERS_BINDING,
                "original": original_sha256,
                "caller_enhanced": enhanced_sha256,
            }
        )
    ).hexdigest()


def build_retrieval_request(
    keyword_set: GenerationKeywordSet,
    *,
    job_id: str,
    max_bundle_bytes: int,
    per_keyword_max_references: int,
    picks: Mapping[str, RouteAPick] | None = None,
    catalogue_only: bool = False,
    reserve_per_keyword: int = 0,
    total_reference_limit: int | None = None,
    prefer_item_alone: bool = False,
) -> AutoBundleRequest:
    """The knowledge request for the request-status keywords (local destination only).

    ``auto-bundle-request-v4`` (no keyword carries a name key any more: the generation client
    never sends one, decisions 576, 577). ``auto-bundle-request-v5`` only when a route-A pick
    (``picks``, by requirement id) rides the request: the pick's keyword carries its
    ``concept_id`` and the digest of the pool it came from. A pick for a keyword that is not
    requested is a defect and is refused. Both versions state the profile's client byte budget
    and per-keyword reference count (decision 740), which the service measures against.
    """

    return freeze_reference_request(
        keyword_set.requested,
        job_id=job_id,
        ledger_sha256=keyword_set.ledger_sha256,
        destination="local",
        max_bundle_bytes=max_bundle_bytes,
        per_keyword_max_references=per_keyword_max_references,
        picks=picks,
        catalogue_only=catalogue_only,
        reserve_per_keyword=reserve_per_keyword,
        total_reference_limit=total_reference_limit,
        prefer_item_alone=prefer_item_alone,
    )


class _ReferenceQuery(Protocol):
    @property
    def requirement_id(self) -> str: ...
    @property
    def query(self) -> str: ...
    @property
    def facets(self) -> tuple[tuple[str, str], ...]: ...


def freeze_reference_request(
    requested: Sequence[_ReferenceQuery],
    *,
    job_id: str,
    ledger_sha256: str,
    destination: Literal["local", "cloud"],
    max_bundle_bytes: int,
    per_keyword_max_references: int,
    picks: Mapping[str, RouteAPick] | None,
    catalogue_only: bool,
    reserve_per_keyword: int = 0,
    total_reference_limit: int | None = None,
    prefer_item_alone: bool = False,
) -> AutoBundleRequest:
    if not requested:
        raise GenerationReferenceError("no keyword to retrieve")
    chosen = dict(picks or {})
    if any(key != pick.requirement_id or not pick.asset_ids for key, pick in chosen.items()) or (
        not set(chosen) <= {item.requirement_id for item in requested}
    ):
        raise GenerationReferenceError("a route-A pick names a keyword that is not requested")
    if catalogue_only and not chosen:
        raise GenerationReferenceError("no catalogue-bound keyword to retrieve")
    version = AUTO_BUNDLE_REQUEST_VERSION_CONCEPT if chosen else AUTO_BUNDLE_REQUEST_VERSION
    return AutoBundleRequest(
        request_version=version,
        job_id=job_id,
        ledger_sha256=ledger_sha256,
        destination=destination,
        max_bundle_bytes=max_bundle_bytes,
        per_keyword_max_references=per_keyword_max_references,
        reserve_per_keyword=reserve_per_keyword,
        total_reference_limit=total_reference_limit,
        prefer_item_alone=prefer_item_alone,
        keywords=tuple(
            AutoBundleKeyword(
                requirement_id=item.requirement_id,
                requirement_kind="entity",
                polarity="positive",
                query=item.query,
                facets=tuple(
                    AutoBundleFacet(name=name, value=value) for name, value in item.facets
                ),
                concept_id=pick.concept_id if (pick := chosen.get(item.requirement_id)) else None,
                pool_sha256=pick.pool_sha256 if pick else None,
            )
            for item in requested
            if not catalogue_only or item.requirement_id in chosen
        ),
    )


def check_catalogue_members(bundle: AutoReferenceBundle, picks: Mapping[str, RouteAPick]) -> None:
    if {row.requirement_id for row in bundle.keywords} != picks.keys() or any(
        row.concept_id != (pick := picks[row.requirement_id]).concept_id
        or row.concept_pool_sha256 != pick.pool_sha256
        or any(entry.binding.reference_asset_id not in pick.asset_ids for entry in row.entries)
        for row in bundle.keywords
    ):
        raise GenerationReferenceError("bundle contains a keyword or asset outside the chosen pool")


def bind_catalogue_allocations(
    bundle: GenerationReferenceBundle,
    picks: Sequence[RouteAPick],
) -> GenerationReferenceBundle:
    """Record the catalogue binding before the independent image verifier runs."""

    rows = build_route_a_rows(
        ((row.keyword_id, row.requirement_id) for row in bundle.keywords),
        (
            (row.keyword_id, row.record_id, row.reference_asset_id, row.outcome)
            for row in bundle.allocations
        ),
        picks,
        per_keyword=any(item.part is not None for item in bundle.allocations),
    )
    if not rows:
        return bundle
    return build_generation_bundle(
        {**bundle.model_dump(exclude={"sha256"}), "route_a": rows, "catalogue_binding": True}
    )


def retrieve_generation_references(
    keyword_set: GenerationKeywordSet,
    *,
    settings: GenerationRetrievalSettings,
    client_factory: Callable[[], AutoReferenceKnowledgeClient],
    job_id: str,
    now: datetime,
    horizon: datetime,
    generator_max_reference_images: int,
    cloud_route: bool,
    receiver: Literal["generator", "editor"] = "generator",
    cancelled: Callable[[], bool] = lambda: False,
    picks: Sequence[RouteAPick] = (),
    variants: VariantRequest | None = None,
    transfer_reader_policy: StoreReaderPolicy | None = None,
    part_delivery: PartDelivery | None = None,
) -> GenerationRetrievalOutcome:
    """Retrieve, allocate and freeze the references of one generation job.

    ``variants`` (decision 357) makes the allocator send one variant per keyword.

    A configured concept selection stage freezes only its approved catalogue picks.
    A binding refusal ends that freeze. Historical replay callers that supply picks
    without a configured stage retain the earlier retry contract.
    """

    if settings.mode != "auto":
        raise GenerationRetrievalDisabledError("generation retrieval mode is off")
    if keyword_set.keyword_source != settings.keyword_source:
        raise ValueError("keyword set was built with another keyword source")
    requested = keyword_set.requested
    if len(requested) > settings.max_keywords:
        raise ValueError("keyword set exceeds the configured keyword limit")
    if not requested:
        return _text_only(keyword_set, settings, job_id, failure=None, resolution="not_retrieved")
    by_keyword = _picks_by_keyword(picks, requested)
    catalogue_only = settings.concept_selection is not None
    unselected: tuple[str, ...] = ()
    if catalogue_only:
        unselected = tuple(
            item.requirement_id for item in requested if item.requirement_id not in by_keyword
        )
        requested = tuple(item for item in requested if item.requirement_id in by_keyword)
    if not requested:
        return replace(
            _text_only(
                keyword_set,
                settings,
                job_id,
                failure=None,
                resolution="not_retrieved",
                picture_drops=dict.fromkeys(unselected, "concept_not_selected")
                if part_delivery is not None
                else None,
            ),
            catalogue_unselected=unselected,
        )
    if settings.knowledge is None:
        return _text_only(keyword_set, settings, job_id, failure=CLIENT_SETUP_FAILED)
    # Both limits come from this profile: the byte budget is the one the client enforces on
    # the read, the per-keyword count the one the allocator applies (decision 740).
    max_bundle_bytes = settings.knowledge.max_bundle_bytes
    per_keyword = settings.per_keyword_max_references + settings.refill_reserve_per_keyword
    picture_limit = min(settings.total_reference_limit, generator_max_reference_images)
    if part_delivery is not None and picture_limit == 0:
        return _text_only(
            keyword_set,
            settings,
            job_id,
            failure=None,
            resolution="not_retrieved",
            picture_drops={
                item.requirement_id: "concept_not_selected"
                if item.requirement_id in unselected
                else "picture_limit"
                for item in keyword_set.requested
            },
            cap_reasons=(
                "editor_reference_limit" if receiver == "editor" else "generator_reference_limit",
            ),
        )
    request = build_retrieval_request(
        keyword_set,
        job_id=job_id,
        max_bundle_bytes=max_bundle_bytes,
        per_keyword_max_references=per_keyword,
        picks=by_keyword,
        catalogue_only=catalogue_only,
        reserve_per_keyword=settings.refill_reserve_per_keyword,
        total_reference_limit=picture_limit if part_delivery is not None else None,
        prefer_item_alone=part_delivery == "prefer_item_alone",
    )
    try:
        client = client_factory()
    except Exception:
        return _text_only(keyword_set, settings, job_id, failure=CLIENT_SETUP_FAILED)
    if getattr(client, "principal_id", None) != GENERATION_PRINCIPAL_ID:
        return _text_only(keyword_set, settings, job_id, failure=CLIENT_PRINCIPAL_INVALID)
    route_a_refusal: str | None = None
    try:
        retrieved: RetrievedBundle = client.retrieve(
            request,
            now=now,
            cancelled=cancelled,
            **(
                {"defer_blobs": True}
                if catalogue_only or settings.refill_reserve_per_keyword
                else {}
            ),
        )
    except AutoReferenceClientError as error:
        if catalogue_only or not by_keyword or error.code not in ROUTE_A_BINDING_REFUSALS:
            return _text_only(
                keyword_set, settings, job_id, failure=error.code, detail=_failure_detail(error)
            )
        route_a_refusal = error.code
        by_keyword = {}
    except Exception:
        return _text_only(keyword_set, settings, job_id, failure=RETRIEVAL_FAILED)
    if route_a_refusal is not None:
        # Fail closed to the unchanged pre-route-A request: no pick survives a refused binding.
        request = build_retrieval_request(
            keyword_set,
            job_id=job_id,
            max_bundle_bytes=max_bundle_bytes,
            per_keyword_max_references=per_keyword,
            reserve_per_keyword=settings.refill_reserve_per_keyword,
        )
        try:
            retrieved = client.retrieve(
                request,
                now=now,
                cancelled=cancelled,
                **({"defer_blobs": True} if settings.refill_reserve_per_keyword else {}),
            )
        except AutoReferenceClientError as error:
            return _text_only(
                keyword_set, settings, job_id, failure=error.code, detail=_failure_detail(error)
            )
        except Exception:
            return _text_only(keyword_set, settings, job_id, failure=RETRIEVAL_FAILED)
    try:
        if catalogue_only:
            check_catalogue_members(retrieved.bundle, by_keyword)
        if part_delivery is not None and (
            retrieved.bundle.picture_selection is None
            or retrieved.bundle.picture_selection.total_reference_limit != picture_limit
        ):
            raise GenerationReferenceError("a representative freeze must bind the receiving limit")
        material = GenerationBundleMaterial(
            bundle=retrieved.bundle, blobs=retrieved.blobs, keywords=requested
        )
        allocation = allocate_generation_references(
            material,
            total_reference_limit=settings.total_reference_limit,
            generator_max_reference_images=generator_max_reference_images,
            per_keyword_max_references=settings.per_keyword_max_references,
            refill_reserve_per_keyword=settings.refill_reserve_per_keyword,
            cloud_route=cloud_route,
            receiver=receiver,
            horizon=horizon,
            variants=variants,
            transfer_reader_policy=transfer_reader_policy,
            part_delivery=part_delivery,
        )
    except GenerationReferenceError:
        return _text_only(keyword_set, settings, job_id, failure=BUNDLE_INVALID)
    service = retrieved.bundle
    resolutions: dict[str, Resolution] = dict(allocation.resolutions)
    unselected_reason: ConceptPictureDrop = "concept_not_selected"
    bundle = build_generation_bundle(
        _body(
            keyword_set,
            settings,
            job_id,
            resolutions=resolutions,
            service_bundle_id=service.bundle_id,
            service_bundle_sha256=service.bundle_sha256,
            request_sha256=service.request_sha256,
            threshold_set_digest=service.threshold_set_digest,
            expires_at=service.expires_at,
            failure=None,
            cap=allocation.cap,
            references=allocation.references,
            allocations=allocation.allocations,
            cap_reasons=allocation.cap_reasons,
            picture_drops=(
                dict.fromkeys(unselected, unselected_reason)
                | {
                    row.requirement_id: row.concept_drop_reason
                    for row in service.keywords
                    if row.concept_drop_reason is not None
                }
                if part_delivery is not None
                else None
            ),
        )
    )
    try:
        images = MappingProxyType(
            {item.blob_id: retrieved.blobs[item.blob_id] for item in bundle.references}
        )
    except AutoReferenceClientError as error:
        return _text_only(
            keyword_set, settings, job_id, failure=error.code, detail=_failure_detail(error)
        )
    return GenerationRetrievalOutcome(
        bundle,
        images,
        retrieved.bundle_bytes,
        route_a_picks=tuple(by_keyword[key] for key in sorted(by_keyword)),
        route_a_refusal=route_a_refusal,
        reserve=allocation.reserve,
        variants=allocation.variants,
        above_threshold_counts=tuple(keyword.above_threshold_count for keyword in service.keywords),
        catalogue_unselected=unselected,
        service_keyword_counts=tuple(
            (keyword.requirement_id, keyword.above_threshold_count, len(keyword.entries))
            for keyword in service.keywords
        ),
    )


def _failure_detail(error: AutoReferenceClientError) -> RetrievalFailureDetail | None:
    """The strict byte integers of a size failure, or None (no number is invented)."""

    bound, measured = error.bound_bytes, error.measured_bytes
    if bound is None:
        return None
    if error.code == "bundle_exceeds_client_bound" and measured is not None and measured > bound:
        return RetrievalFailureDetail(bound_bytes=bound, measured_bytes=measured)
    if error.code == "response_too_large":
        # A peer that ignored the budget: only the client's own bound is certain.
        return RetrievalFailureDetail(bound_bytes=bound)
    return None


def _picks_by_keyword(
    picks: Sequence[RouteAPick], requested: Sequence[GenerationKeyword]
) -> dict[str, RouteAPick]:
    """The picks by requirement id; one pick per requested keyword, anything else is a defect."""

    found: dict[str, RouteAPick] = {}
    known = {item.requirement_id for item in requested}
    for pick in picks:
        if pick.requirement_id not in known or pick.requirement_id in found:
            raise GenerationReferenceError("a route-A pick does not match one requested keyword")
        found[pick.requirement_id] = pick
    return found


def _text_only(
    keyword_set: GenerationKeywordSet,
    settings: GenerationRetrievalSettings,
    job_id: str,
    *,
    failure: str | None,
    resolution: Resolution = "retrieval_unavailable",
    detail: RetrievalFailureDetail | None = None,
    picture_drops: Mapping[str, ConceptPictureDrop] | None = None,
    cap_reasons: tuple[str, ...] = (),
) -> GenerationRetrievalOutcome:
    """Text-only evidence: unavailable (``failure`` set, capped) or no keyword (not capped)."""

    resolutions: dict[str, Resolution] = {
        item.keyword_id: (resolution if item.status == "request" else "not_retrieved")
        for item in keyword_set.keywords
    }
    bundle = build_generation_bundle(
        _body(
            keyword_set,
            settings,
            job_id,
            resolutions=resolutions,
            service_bundle_id=None,
            service_bundle_sha256=None,
            request_sha256=None,
            threshold_set_digest=None,
            expires_at=None,
            failure=failure,
            failure_detail=detail,
            cap=None,
            references=(),
            allocations=(),
            cap_reasons=cap_reasons,
            picture_drops=picture_drops,
        )
    )
    return GenerationRetrievalOutcome(bundle, MappingProxyType({}), None)


def _body(
    keyword_set: GenerationKeywordSet,
    settings: GenerationRetrievalSettings,
    job_id: str,
    *,
    resolutions: Mapping[str, Resolution],
    service_bundle_id: str | None,
    service_bundle_sha256: str | None,
    request_sha256: str | None,
    threshold_set_digest: str | None,
    expires_at: datetime | None,
    failure: str | None,
    cap: int | None,
    references: object,
    allocations: object,
    cap_reasons: tuple[str, ...],
    failure_detail: RetrievalFailureDetail | None = None,
    picture_drops: Mapping[str, ConceptPictureDrop] | None = None,
) -> dict[str, object]:
    reasons = set(keyword_set.cap_reasons) | set(cap_reasons)
    if failure is not None:
        reasons.add("retrieval_unavailable")
    return {
        "schema_version": "generation-reference-bundle-v1",
        "status": "references" if references else "text_only",
        "job_id": job_id,
        "principal_id": GENERATION_PRINCIPAL_ID,
        "destination": "local",
        "keyword_source": keyword_set.keyword_source,
        "enhanced_keywords_source": keyword_set.enhanced_keywords_source,
        "enhanced_planner_calls": keyword_set.enhanced_planner_calls,
        "pre_check": settings.pre_check,
        "original_prompt_sha256": keyword_set.original_prompt_sha256,
        "enhanced_prompt_sha256": keyword_set.enhanced_prompt_sha256,
        "ledger_sha256": keyword_set.ledger_sha256,
        "service_bundle_id": service_bundle_id,
        "service_bundle_sha256": service_bundle_sha256,
        "request_sha256": request_sha256,
        "threshold_set_digest": threshold_set_digest,
        "expires_at": expires_at,
        "retrieval_failure": failure,
        "retrieval_failure_detail": failure_detail,
        "cap": cap,
        "keywords": tuple(
            GenerationKeywordRecord(
                keyword_id=item.keyword_id,
                requirement_id=item.requirement_id,
                ledger_requirement_id=item.ledger_requirement_id,
                source=item.source,
                mandatory=item.mandatory,
                query=item.query,
                status=item.status,
                resolution=resolutions.get(item.keyword_id, "not_retrieved"),
                subject=item.subject,
                stated_attributes=item.stated_attributes,
                facets=item.facets,
                picture_drop_reason=(picture_drops or {}).get(item.requirement_id),
            )
            for item in keyword_set.keywords
        ),
        "excluded": keyword_set.excluded,
        "references": references,
        "allocations": allocations,
        "cap_reasons": tuple(sorted(reasons)),
    }


def check_identity_unreferenced(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    sent_requirement_ids: Collection[str],
    settings: GenerationAcceptanceSettings,
) -> bool:
    """P4 (decision 355): whether the job gets cap ``identity_unreferenced``.

    Allowlist: under ``identity_without_reference: cap`` a trusted ledger's IDENTITY
    requirement leaves the job pass-eligible only when it is in the negative scope, is
    exempt as wholly quoted text (``quoted_identity_exempt``), or binds through
    ``depends_on`` an ENTITY whose approved reference was SENT to the generator. A matched
    keyword whose reference was dropped, retrieval off, an IDENTITY with no ENTITY
    dependency and an unprovable negative scope all cap. An untrusted ledger is already
    capped ``ledger_untrusted``. The negative scope is the planner-typed one; a structured
    prompt's ancestor-key negation is not read here, so such an IDENTITY caps (fail-closed).
    """

    return check_unreferenced_identity_finding(
        ledger,
        original=original,
        sent_requirement_ids=sent_requirement_ids,
        settings=settings,
    ).capped


@dataclass(frozen=True, slots=True)
class IdentityCapFinding:
    """Whether the job gets cap ``identity_unreferenced`` and the IDENTITY requirements behind it.

    ``items`` is empty when the cap has no listable cause (a ledger of another prompt or an
    unprovable negative scope): nothing can then be asked about it, so the model-memory pass
    (decisions 347, 514) never waives such a cap."""

    capped: bool
    items: tuple[LedgerRequirement, ...] = ()


def check_unreferenced_identity_finding(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    sent_requirement_ids: Collection[str],
    settings: GenerationAcceptanceSettings,
) -> IdentityCapFinding:
    """The allowlist of :func:`check_identity_unreferenced`, with the requirements it capped on."""

    if settings.identity_without_reference == "uncapped" or not is_trusted_generation_ledger(
        ledger
    ):
        return IdentityCapFinding(False)
    identities = [item for item in ledger.requirements if item.kind is RequirementKind.IDENTITY]
    if not identities:
        return IdentityCapFinding(False)
    if ledger.original_prompt_sha256 != original.sha256:
        # The spans below index ``original``; a ledger of another prompt proves nothing.
        return IdentityCapFinding(True)
    try:
        negative = ledger_negative_scope(ledger, original=original)
    except NegationScopeUnprovenError:
        return IdentityCapFinding(True)
    kinds = {item.id: item.kind for item in ledger.requirements}
    sent = frozenset(sent_requirement_ids)
    unreferenced: list[LedgerRequirement] = []
    for item in identities:
        if item.id in negative:
            continue
        if settings.quoted_identity_exempt and _wholly_quoted(
            original.raw_content, original.declared_format, item
        ):
            continue
        entities = {
            target for target in item.depends_on if kinds.get(target) is RequirementKind.ENTITY
        }
        if not entities & sent:
            unreferenced.append(item)
    return IdentityCapFinding(bool(unreferenced), tuple(unreferenced))


def _json_quote_view(raw: str) -> tuple[str, list[int], list[int]]:
    """The user's text of a JSON prompt: escapes decoded, every bare ``"`` (a string
    delimiter) replaced by ``_SYNTAX_MARK``; an escaped ``\\"`` stays a user quote."""

    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    index = 0
    while index < len(raw):
        char, width = raw[index], 1
        if char == '"':
            char = _SYNTAX_MARK
        elif char == "\\" and index + 1 < len(raw):
            code = raw[index + 1]
            digits = raw[index + 2 : index + 6]
            if code == "u" and len(digits) == 4 and _HEX_DIGITS.issuperset(digits):
                char, width = chr(int(digits, 16)), 6
            elif code in _JSON_ESCAPES:
                char, width = _JSON_ESCAPES[code], 2
        chars.append(char)
        starts.append(index)
        ends.append(index + width)
        index += width
    return "".join(chars), starts, ends


def _xml_markup_end(raw: str, index: int) -> int:
    """The last index of the tag, comment or instruction that opens at ``index``."""

    for opener, terminator in (("<!--", "-->"), ("<?", "?>")):
        if raw.startswith(opener, index):
            close = raw.find(terminator, index)
            return len(raw) - 1 if close < 0 else close + len(terminator) - 1
    delimiter = ""
    for position in range(index + 1, len(raw)):
        char = raw[position]
        if delimiter:
            delimiter = "" if char == delimiter else delimiter
        elif char in "\"'":
            delimiter = char
        elif char == ">":
            return position
    return len(raw) - 1


def _xml_quote_view(raw: str) -> str:
    """An XML prompt with every quote inside a tag, comment or instruction (attribute
    delimiters and values) replaced by ``_SYNTAX_MARK``; text and CDATA quotes stay."""

    chars = list(raw)
    index = 0
    while index < len(raw):
        if raw[index] != "<":
            index += 1
        elif raw.startswith("<![CDATA[", index):
            close = raw.find("]]>", index)
            index = len(raw) if close < 0 else close + 3
        else:
            stop = _xml_markup_end(raw, index)
            for position in range(index, stop + 1):
                if raw[position] in _QUOTE_CHARACTERS:
                    chars[position] = _SYNTAX_MARK
            index = stop + 1
    return "".join(chars)


def _quote_view(raw: str, declared_format: PromptFormat) -> tuple[str, list[int], list[int]] | None:
    """The text a user could have quoted, with the source span of every character, or None
    for a format this check does not know (fail-closed: nothing is quoted).

    Only user quotation counts: a JSON string delimiter or a quote inside an XML tag is
    syntax, not a quote of the text between (R3-NAME-IDENTITY fix round 1, F1). Natural
    language, tags and opaque text carry no syntax quote. An XML entity (``&quot;``) is
    not decoded, so such text caps.
    """

    if declared_format is PromptFormat.JSON:
        return _json_quote_view(raw)
    if declared_format is PromptFormat.XML:
        text = _xml_quote_view(raw)
    elif declared_format in {PromptFormat.NATURAL_LANGUAGE, PromptFormat.TAGS, PromptFormat.OPAQUE}:
        text = raw
    else:
        return None
    return text, list(range(len(raw))), list(range(1, len(raw) + 1))


def _wholly_quoted(raw: str, declared_format: PromptFormat, item: LedgerRequirement) -> bool:
    """Whether the requirement's exact span is the inside of one matched quote pair of the
    user's text, with or without the quotes in the span; a straight ``"`` opens only at an
    even count. Syntax quotes of the declared format never count (``_quote_view``)."""

    start, end = item.source.start, item.source.end
    view = _quote_view(raw, declared_format)
    if start is None or end is None or view is None:
        return False
    text, starts, ends = view
    low = bisect.bisect_left(starts, start)
    high = bisect.bisect_left(ends, end) + 1
    if low >= len(starts) or starts[low] != start or high > len(ends) or ends[high - 1] != end:
        return False
    for opener, closer in ((low, high - 1), (low - 1, high)):
        if opener < 0 or closer >= len(text) or closer - opener < 2:
            continue
        mark = text[opener]
        inner = text[opener + 1 : closer]
        if (
            _QUOTE_PAIRS.get(mark) == text[closer]
            and inner.strip()
            and not _QUOTE_CHARACTERS.intersection(inner)
            and (mark != '"' or text.count('"', 0, opener) % 2 == 0)
        ):
            return True
    return False


__all__ = [
    "BUNDLE_INVALID",
    "CLIENT_PRINCIPAL_INVALID",
    "CLIENT_SETUP_FAILED",
    "ENHANCED_REQUIREMENT_PREFIX",
    "IDENTITY_UNREFERENCED",
    "LEDGER_UNTRUSTED",
    "NEGATED_IN_ORIGINAL",
    "RETRIEVAL_FAILED",
    "EnhancedKeywordPlan",
    "GenerationKeywordSet",
    "GenerationRetrievalDisabledError",
    "GenerationRetrievalOutcome",
    "IdentityCapFinding",
    "build_generation_keyword_set",
    "build_retrieval_request",
    "check_identity_unreferenced",
    "check_unreferenced_identity_finding",
    "combined_ledger_sha256",
    "keyword_gate",
    "original_prompt_envelope",
    "plan_caller_enhanced_keywords",
    "retrieve_generation_references",
]
