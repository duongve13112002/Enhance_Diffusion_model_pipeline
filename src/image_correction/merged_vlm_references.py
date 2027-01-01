"""R3-MERGED-VLM M2: apply the merged concept judgement to the references of a job.

Pure functions, no I/O and no model call. The caller (M3) renders and sends the merged request,
parses the reply with ``parse_merged_reply`` and hands the result here together with two
caller-built inputs: a ``ConceptBinding`` (which requirement ids on the edit side, or which
records of the frozen service bundle on the generation side, each concept governs) and the
per-concept rule-net verdict. Nothing is guessed from names or keywords.

Fail-closed invariant: a reference survives only if exactly one concept is bound to it, the
rule net does not exclude that concept and the VLM verdict is exactly ``wanted``. Every drop is
recorded with its reason: ``excluded`` and ``unclear`` drop without a cap, a missing verdict
(``unavailable``), an unbound reference and a reference claimed by several concepts drop and cap
the job. A schema-valid reply alone keeps nothing, and the rule net has no off switch.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from image_correction.auto_reference_artifacts import StoredReply
from image_correction.generation_references import (
    CONCEPT_BINDING_AMBIGUOUS,
    CONCEPT_UNBOUND,
    MERGED_DROP_OUTCOMES,
    MERGED_VLM_UNAVAILABLE,
    GenerationAllocationRecord,
    GenerationReferenceBundle,
    GenerationReferenceError,
    build_generation_bundle,
    reference_record_ids,
    retained_picture_parts,
)
from image_correction.merged_concept_evidence import (
    CLOUD_MERGED_ROUTES,
    MERGED_CONCEPT_CONTRACT_VERSION,
    RULE_REASONS,
    MergedConceptEvidence,
    MergedConceptRow,
    MergedEscalation,
    check_escalation_label,
    sorted_targets,
    target_outcome,
)
from image_correction.merged_vlm_contract import (
    MergedReply,
    MergedReplyError,
    MergedRequest,
    RenderedMergedRequest,
    apply_merged_verdicts,
    parse_merged_reply,
    template_identity,
)
from image_correction.route_a_evidence import (
    RouteAPick,
    build_route_a_rows,
    picture_binding_outcome,
    route_a_reference_outcome,
)
from image_correction.vlm_provider_ids import PROVIDER_OPENAI

if TYPE_CHECKING:
    from image_correction.auto_reference_evidence import AutoExcludedRequirement
    from image_correction.concept_decision import VetoedMention

_CONCEPT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_FAILURE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_ROUTES: Final = frozenset({"local", *CLOUD_MERGED_ROUTES})
# Safety-bound precedence when several rule sources name one concept (the first wins; the
# verdict is "excluded" whichever source speaks).
_RULE_PRECEDENCE: Final = (
    "ledger_negative",
    "excluded_span",
    "vetoed_mention",
    "structural_failed",
)


@dataclass(frozen=True, slots=True)
class ConceptBinding:
    """Which governed targets each concept owns; built by the caller, never guessed.

    A target is a requirement id (edit) or a record id of the frozen service bundle
    (generation). A target that no concept owns is unbound and one that several concepts own is
    ambiguous: both drop their reference.
    """

    targets: Mapping[str, tuple[str, ...]]

    def __post_init__(self) -> None:
        if not isinstance(self.targets, Mapping):
            raise TypeError("a concept binding is a mapping of concept ids to targets")
        built: dict[str, tuple[str, ...]] = {}
        for concept_id, owned in self.targets.items():
            if not isinstance(concept_id, str) or not _CONCEPT_ID.fullmatch(concept_id):
                raise ValueError("a binding names a concept that is not a valid concept id")
            if isinstance(owned, str) or not isinstance(owned, Iterable):
                raise TypeError("a concept owns a sequence of target ids")
            members = tuple(owned)
            if any(not isinstance(item, str) or not 1 <= len(item) <= 256 for item in members):
                raise ValueError("a bound target is a non-empty id of at most 256 characters")
            built[concept_id] = sorted_targets(members)
        object.__setattr__(self, "targets", MappingProxyType(built))

    def targets_of(self, concept_id: str) -> tuple[str, ...]:
        return self.targets.get(concept_id, ())


@dataclass(frozen=True, slots=True)
class MergedCallResult:
    """What one merged call produced, as the M3 caller reports it.

    ``reply`` is None exactly when no verdict exists (call failed, refused, malformed or the
    budget was spent); ``failure`` is then its closed code. ``replies`` holds every received reply
    text of the call, accepted or not, as ``merged_vlm`` stored replies.
    """

    rendered: RenderedMergedRequest
    reply: MergedReply | None
    failure: str | None
    model: str | None
    route: str | None
    calls: int
    replies: tuple[StoredReply, ...]
    # R3-MERGED-VLM M4: the decision-236 label of a call that went to Claude; None when it did not.
    escalation: MergedEscalation | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.rendered, RenderedMergedRequest):
            raise TypeError("rendered must be the rendered merged request")
        if (self.reply is None) == (self.failure is None):
            raise ValueError("a call has a reply or a failure, never both or neither")
        if self.failure is not None and not _FAILURE.fullmatch(self.failure):
            raise ValueError("a failure is a closed lowercase code")
        if type(self.calls) is not int or self.calls < 0:
            raise ValueError("calls must be a non-negative integer")
        if self.route is not None and self.route not in _ROUTES:
            raise ValueError("route must be local, claude, gemini or openai")
        if self.model is not None and not 1 <= len(self.model) <= 256:
            raise ValueError("model must be a non-empty id")
        if any(
            not isinstance(item, StoredReply) or item.stage != "merged_vlm" for item in self.replies
        ):
            raise ValueError("replies are merged_vlm stored replies")
        if len(self.replies) > self.calls:
            raise ValueError("more replies than calls")
        if self.reply is not None and (
            not self.replies
            or self.replies[-1].sha256 != self.reply.sha256
            or self.model is None
            or self.route is None
        ):
            raise ValueError("an accepted reply is the last received reply and names model, route")
        if self.escalation is not None and not isinstance(self.escalation, MergedEscalation):
            raise TypeError("escalation must be a MergedEscalation label")
        check_escalation_label(
            self.escalation, route=self.route, applied=self.reply is not None, calls=self.calls
        )
        if self.reply is not None:
            self._require_reply_matches_stored_text(self.reply)

    def _require_reply_matches_stored_text(self, reply: MergedReply) -> None:
        """The judgements are the parse of the stored text, not a caller's claim (M2 F2)."""

        content = self.replies[-1].content
        try:
            parsed = parse_merged_reply(
                content,
                self.rendered.request,
                max_response_bytes=len(content.encode("utf-8")),
                null_optionals=self.route == PROVIDER_OPENAI,
            )
        except MergedReplyError:
            raise ValueError("the accepted reply does not parse from its stored text") from None
        if (
            parsed.plan != reply.plan
            or parsed.judgements != reply.judgements
            or parsed.prompt != reply.prompt
            or parsed.image_references != reply.image_references
            or parsed.sha256 != reply.sha256
        ):
            raise ValueError("the accepted reply differs from its stored text")


@dataclass(frozen=True, slots=True)
class MergedConceptInput:
    """The edit stage input: the evidence record and the stored replies it names."""

    evidence: MergedConceptEvidence
    replies: tuple[StoredReply, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.evidence, MergedConceptEvidence):
            raise TypeError("evidence must be a merged concept record")
        if self.evidence.retrieved_bundle_sha256 is not None:
            raise ValueError("an edit record has no retrieved generation bundle")
        if tuple(item.sha256 for item in self.replies) != self.evidence.reply_sha256s or any(
            item.stage != "merged_vlm" for item in self.replies
        ):
            raise ValueError("the stored replies are exactly the replies the record names")


def checked_rule_net(rule_net: object, request: MergedRequest) -> dict[str, str]:
    """The per-concept rule input as a validated copy; unknown ids or codes are refused."""

    if not isinstance(rule_net, Mapping):
        raise TypeError("the rule net is a mapping of concept ids to rule reasons")
    checked: dict[str, str] = {}
    known = set(request.concept_ids)
    for concept_id, reason in rule_net.items():
        if not isinstance(concept_id, str) or concept_id not in known:
            raise ValueError("the rule net names a concept this request does not hold")
        if not isinstance(reason, str) or reason not in RULE_REASONS:
            raise ValueError("the rule net reason is outside the closed vocabulary")
        checked[concept_id] = reason
    return checked


def rule_net_from_vetoed(vetoed: Iterable[VetoedMention]) -> dict[str, str]:
    """Thin adapter: a concept whose mention retrieval vetoed is rule-excluded."""

    return {item.concept_id: "vetoed_mention" for item in vetoed}


def rule_net_from_excluded_requirements(
    excluded: Iterable[AutoExcludedRequirement], binding: ConceptBinding
) -> dict[str, str]:
    """Thin adapter: a concept bound to a requirement the keyword rules excluded is excluded."""

    refused = {item.requirement_id for item in excluded}
    return {
        concept_id: "ledger_negative"
        for concept_id, owned in binding.targets.items()
        if refused & set(owned)
    }


def combine_rule_nets(*nets: Mapping[str, str]) -> dict[str, str]:
    """Union of rule inputs; a concept any source excludes stays excluded."""

    combined: dict[str, str] = {}
    for net in nets:
        for concept_id, reason in net.items():
            current = combined.get(concept_id)
            if current is None or _RULE_PRECEDENCE.index(reason) < _RULE_PRECEDENCE.index(current):
                combined[concept_id] = reason
    return combined


def build_merged_evidence(
    result: MergedCallResult,
    *,
    rule_net: Mapping[str, str],
    binding: ConceptBinding,
    ledger_sha256: str,
    retrieved_bundle_sha256: str | None = None,
) -> MergedConceptEvidence:
    """Combine the verdicts with the rule net and bind the outcome to its request and replies."""

    if not isinstance(ledger_sha256, str) or not _SHA256.fullmatch(ledger_sha256):
        raise ValueError("ledger_sha256 must be a SHA-256 hex digest")
    request = result.rendered.request
    rules = checked_rule_net(rule_net, request)
    known = set(request.concept_ids)
    if not isinstance(binding, ConceptBinding) or not set(binding.targets) <= known:
        raise ValueError("the binding names a concept this request does not hold")
    rows: list[MergedConceptRow] = []
    if result.reply is not None:
        for decision in apply_merged_verdicts(request, result.reply, rule_excluded=set(rules)):
            rows.append(
                MergedConceptRow(
                    concept_id=decision.concept_id,
                    rule_verdict=decision.rule_verdict,
                    rule_reason=rules.get(decision.concept_id),  # type: ignore[arg-type]
                    vlm_verdict=decision.vlm_verdict,
                    reason=decision.reason,
                    keep=decision.keep,
                    drop_code=decision.drop_code,
                    rule_disagrees=decision.rule_disagrees,
                    bound=binding.targets_of(decision.concept_id),
                )
            )
    else:
        for concept_id in request.concept_ids:
            rows.append(
                MergedConceptRow(
                    concept_id=concept_id,
                    rule_verdict="excluded" if concept_id in rules else "passed",
                    rule_reason=rules.get(concept_id),  # type: ignore[arg-type]
                    vlm_verdict="unavailable",
                    reason=None,
                    keep=False,
                    drop_code="merged_vlm_unavailable",
                    rule_disagrees=False,
                    bound=binding.targets_of(concept_id),
                )
            )
    route: Any = result.route
    # The template the request actually rendered (v01, or v02 under language fields), never a
    # constant: a v02 call must not be recorded as v01 (Gemini review F1).
    template_id, template_sha256 = template_identity(result.rendered.prompt_revision)
    record = MergedConceptEvidence(
        contract_version=MERGED_CONCEPT_CONTRACT_VERSION,
        template_id=template_id,
        template_sha256=template_sha256,
        request_sha256=request.original.sha256,
        ledger_sha256=ledger_sha256,
        render_sha256=result.rendered.sha256,
        response_schema_sha256=result.rendered.response_schema_sha256,
        status="applied" if result.reply is not None else "unavailable",
        failure=result.failure,
        model=result.model,
        route=route,
        calls=result.calls,
        reply_sha256s=tuple(item.sha256 for item in result.replies),
        max_reason_characters=request.limits.max_reason_characters,
        max_concepts_per_call=request.limits.max_concepts_per_call,
        retrieved_bundle_sha256=retrieved_bundle_sha256,
        rows=tuple(rows),
        escalation=result.escalation,
    )
    return record


def build_merged_input(
    result: MergedCallResult,
    *,
    rule_net: Mapping[str, str],
    binding: ConceptBinding,
    ledger_sha256: str,
) -> MergedConceptInput:
    """The edit stage input; the binding's targets are requirement ids."""

    evidence = build_merged_evidence(
        result, rule_net=rule_net, binding=binding, ledger_sha256=ledger_sha256
    )
    return MergedConceptInput(evidence=evidence, replies=result.replies)


def apply_concepts_to_bundle(
    bundle: GenerationReferenceBundle,
    result: MergedCallResult,
    *,
    rule_net: Mapping[str, str],
    binding: ConceptBinding,
    route_a: Sequence[RouteAPick] | None = None,
) -> GenerationReferenceBundle:
    """Rebuild ``bundle`` without the references whose concept is not kept (generation).

    The binding's targets are record ids of the frozen service bundle. A dropped reference
    leaves ``references`` (the kept ones are renumbered 1..N), its ``sent`` allocation records
    the drop and its keyword stays ``matched``. A bundle without a reference is returned as it
    is (nothing to judge). The merged step runs once and before the image verification.

    ``route_a`` (R3-ROUTE-A-W2) are the experimental route-A picks of the job: each governs the
    sent records of its own keyword whose asset is one of its pool's assets, recorded in the
    bundle as explicit ``route_a`` rows. The merged verdict of the same concept decides over the
    pick (``route_a_evidence``); without picks the rule and the result are exactly the merged
    survival rule.
    """

    if bundle.merged_concepts is not None:
        raise GenerationReferenceError("a generation bundle is judged by the merged step once")
    if bundle.reference_verification is not None:
        raise GenerationReferenceError("the merged step runs before the image verification")
    if bundle.route_a:
        raise GenerationReferenceError("a generation bundle is bound to route A once")
    if not bundle.references:
        return bundle
    record = build_merged_evidence(
        result,
        rule_net=rule_net,
        binding=binding,
        ledger_sha256=bundle.ledger_sha256,
        retrieved_bundle_sha256=bundle.sha256,
    )
    if record.request_sha256 != bundle.original_prompt_sha256:
        raise GenerationReferenceError("the merged call answers another request")
    # A reference shared by several keywords is governed by every record of its sent allocations;
    # it survives only if all of them are kept (M2 F1).
    rows = build_route_a_rows(
        ((item.keyword_id, item.requirement_id) for item in bundle.keywords),
        (
            (item.keyword_id, item.record_id, item.reference_asset_id, item.outcome)
            for item in bundle.allocations
        ),
        route_a or (),
        per_keyword=any(item.parts for item in bundle.references),
    )
    outcome_of = {
        (item.reference_asset_id, item.blob_id): route_a_reference_outcome(
            reference_record_ids(bundle.allocations, item), record, rows
        )
        for item in bundle.references
        if not item.parts
    }
    dropped = {key: outcome for key, outcome in outcome_of.items() if outcome != "keep"}
    part_outcome = {
        (item.keyword_id, item.record_id): outcome
        for item in bundle.allocations
        if item.outcome == "sent" and item.part is not None
        if (outcome := picture_binding_outcome(item.keyword_id, item.record_id, record, rows))
        != "keep"
    }
    body = bundle.model_dump(mode="python", exclude={"sha256"})
    allocations: list[GenerationAllocationRecord] = []
    for item in bundle.allocations:
        dropped_outcome = (
            part_outcome.get((item.keyword_id, item.record_id))
            if item.part is not None
            else dropped.get((item.reference_asset_id, item.blob_id))
        )
        if item.outcome == "sent" and dropped_outcome is not None:
            item = item.model_copy(update={"outcome": MERGED_DROP_OUTCOMES[dropped_outcome]})
        allocations.append(item)
    kept = [
        updated
        for item in bundle.references
        if (item.reference_asset_id, item.blob_id) not in dropped
        if (updated := retained_picture_parts(item, allocations) if item.parts else item)
        is not None
    ]
    body["allocations"] = allocations
    body["references"] = [
        item.model_copy(update={"roster_index": index}) for index, item in enumerate(kept, start=1)
    ]
    body["status"] = "references" if kept else "text_only"
    caps = set(body["cap_reasons"])
    if record.status == "unavailable":
        caps.add(MERGED_VLM_UNAVAILABLE)
    drops = {*dropped.values(), *part_outcome.values()}
    if "unbound" in drops:
        caps.add(CONCEPT_UNBOUND)
    if "ambiguous" in drops:
        caps.add(CONCEPT_BINDING_AMBIGUOUS)
    body["cap_reasons"] = tuple(sorted(caps))
    body["merged_concepts"] = record.model_dump(mode="python")
    if rows:
        body["route_a"] = [row.model_dump(mode="python") for row in rows]
    return build_generation_bundle(body)


def kept_targets(record: MergedConceptEvidence, targets: Sequence[str]) -> tuple[str, ...]:
    """The targets whose reference survives under the record (the survival rule)."""

    return tuple(item for item in targets if target_outcome(item, record) == "keep")


__all__ = [
    "ConceptBinding",
    "MergedCallResult",
    "MergedConceptInput",
    "apply_concepts_to_bundle",
    "build_merged_evidence",
    "build_merged_input",
    "checked_rule_net",
    "combine_rule_nets",
    "kept_targets",
    "rule_net_from_excluded_requirements",
    "rule_net_from_vetoed",
]
