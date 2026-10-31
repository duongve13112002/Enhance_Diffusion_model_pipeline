"""Independent post-edit verification of an automatic ADD placement (decision 502, R-261).

An automatic ADD is placed by the planner-role VLM, so its own report cannot certify the result.
An automatic placement may settle ``completed`` only when the final edited image was verified by
a model that is not the placer, that the profile lists as an attester, and whose report is bound
to the retained candidate and to the placer's stored identity.

Fail-closed allowlist: the gate answers "verified" only when every condition of
``judge_placement_verification`` holds. A missing, unreadable, malformed, unknown or unequal input
yields one closed reason code and the job stays ``completed_unverified``; nothing here grants a
pass by itself (the result gate, the count attestation and the preservation checks still apply),
it only adds conditions. The count is never attested here (decisions 309, 316).
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.vlm_provider_ids import stored_provider_id

if TYPE_CHECKING:
    from image_correction.correction_jobs import CorrectionJobStore
    from image_correction.verification_contracts import VerificationProvenance

# Protocol-bound closed reason codes (R-190 grammar ``^[a-z][a-z0-9_.:-]{0,127}$``).
PLACEMENT_INDEPENDENTLY_VERIFIED: Final = "placement_independently_verified"
REASON_POLICY_UNVERIFIED: Final = "placement_verification_policy_unverified"
REASON_VERIFIER_NOT_LISTED: Final = "placement_verifier_not_listed"
REASON_NOT_INDEPENDENT: Final = "placement_verifier_not_independent"
REASON_IDENTITY_UNBOUND: Final = "placement_identity_unbound"
REASON_VERIFICATION_MISSING: Final = "placement_verification_missing"
REASON_VERIFICATION_INCOMPLETE: Final = "placement_verification_incomplete"
REASON_UNCONFIRMED_NOT_APPLICABLE: Final = "placement_verification_unconfirmed_not_applicable"
PLACEMENT_VERIFICATION_REASONS: Final = frozenset(
    {
        REASON_POLICY_UNVERIFIED,
        REASON_VERIFIER_NOT_LISTED,
        REASON_NOT_INDEPENDENT,
        REASON_IDENTITY_UNBOUND,
        REASON_VERIFICATION_MISSING,
        REASON_VERIFICATION_INCOMPLETE,
        REASON_UNCONFIRMED_NOT_APPLICABLE,
    }
)

# Protocol-bound: the schema literal of the evidence record kept in the disposition.
PLACEMENT_VERIFICATION_SCHEMA: Final = "placement-verification-v1"
# Protocol-bound: the full-pass reason of the result gate (``result_gate.FULL_PASS_REASONS``);
# an advisory pass lacks it and never counts here.
_FULL_PASS_REASON: Final = "all_automated_checks_passed"

# Safety-bound: the kinds no profile may exempt (negative: F1; count: decisions 309, 316).
_NEVER_EXEMPT_KINDS: Final = frozenset({"negative", "count"})
# Protocol-bound: the only relation under which a verifier's own ``not_applicable`` verdict counts.
_NA_RELATION: Final = "different_provider"

PassPolicy = Literal["unverified", "independent"]
Identity = tuple[str, str]


@dataclass(frozen=True, slots=True)
class ListedVerifier:
    """One profile entry: a verifier (provider and model) that may attest a placement."""

    provider_id: str
    model_id: str


@dataclass(frozen=True, slots=True)
class PlacementVerificationPolicy:
    """The validated profile value ``automatic_add.post_edit_verification``."""

    pass_policy: PassPolicy
    verifiers: tuple[ListedVerifier, ...]
    # Ledger kinds whose placer-marked ``not_applicable`` row the verifier may judge itself;
    # empty (nobody) keeps every such row required ``satisfied``.
    not_applicable_kinds: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.pass_policy not in ("unverified", "independent"):
            raise ValueError("placement verification pass policy is invalid")
        if (
            type(self.not_applicable_kinds) is not frozenset
            or not all(type(item) is str for item in self.not_applicable_kinds)
            or self.not_applicable_kinds & _NEVER_EXEMPT_KINDS
        ):
            # Safety-bound (F1; decisions 309, 316): a negative or count clause is never exempt.
            raise ValueError("placement verification not_applicable kinds are invalid")
        if type(self.verifiers) is not tuple or not all(
            type(item) is ListedVerifier
            and type(item.provider_id) is str
            and type(item.model_id) is str
            for item in self.verifiers
        ):
            raise TypeError("placement verification verifiers are invalid")
        if self.pass_policy == "independent" and not self.verifiers:
            raise ValueError("an independent placement policy needs a listed verifier")


@dataclass(frozen=True, slots=True)
class VerifierFacts:
    """What a verification report states about who judged which candidate."""

    planner: Identity
    verifier: Identity
    # Every verifier whose verdicts the report holds (a merged escalation names its local one).
    members: tuple[Identity, ...]
    relation: str
    independent: bool
    live: bool
    candidate_sha256: str


@dataclass(frozen=True, slots=True)
class CheckFacts:
    """The result gate's decision and the per-check statuses of the final report."""

    full_pass: bool
    trusted: bool
    decision_candidate_sha256: str | None
    # (requirement id, status value) for every check of the report, in report order.
    requirements: tuple[tuple[str, str], ...]
    preservation: tuple[str, ...]
    # Every id of the stored plan: the independent report must give each one ``satisfied``.
    required_ids: tuple[str, ...]
    # The stored plan covers exactly the ledger's requirements with allowlisted statuses, and
    # every ADD edit names plan requirements only.
    plan_bound: bool = False
    # Ids the placer wrote as ``not_applicable``: still required (``satisfied``, or the
    # verifier's own accepted ``not_applicable``); a refusal on them names
    # ``REASON_UNCONFIRMED_NOT_APPLICABLE`` so an operator can tell it from a failed check.
    placer_not_applicable: tuple[str, ...] = ()
    # (plan requirement id, ledger kind): the kind comes from the stored, hash-bound ledger.
    kinds: tuple[tuple[str, str], ...] = ()
    # (requirement id, evidence text) of every check of the report, in report order.
    evidence: tuple[tuple[str, str], ...] = ()
    # Ids the frozen job kept applicable only because the placer wrote ``not_applicable``
    # (``FrozenRequirement.placer_not_applicable``): the one state in which a verifier's own
    # ``not_applicable`` verdict can be read at all.
    frozen_open: tuple[str, ...] = ()
    # The job is an automatic boxes placement (an AUTOMATIC_PLACEMENT record, no F4 child).
    automatic_boxes: bool = False


@dataclass(frozen=True, slots=True)
class PlacementVerificationEvidence:
    """The binding written into the disposition of a verified placement."""

    placers: tuple[Identity, ...]
    verifier: Identity
    members: tuple[Identity, ...]
    relation: str
    listed_as: ListedVerifier
    candidate_sha256: str
    checked_requirement_ids: tuple[str, ...]
    preservation_checks: int
    # Placer-``not_applicable`` ids the verifier itself judged ``not_applicable`` (sorted).
    accepted_not_applicable: tuple[str, ...] = ()

    def record(self) -> dict[str, object]:
        record: dict[str, object] = {
            "schema": PLACEMENT_VERIFICATION_SCHEMA,
            "placers": [list(item) for item in self.placers],
            "verifier": list(self.verifier),
            "members": [list(item) for item in self.members],
            "relation": self.relation,
            "listed_as": [self.listed_as.provider_id, self.listed_as.model_id],
            "candidate_sha256": self.candidate_sha256,
            "checked_requirement_ids": list(self.checked_requirement_ids),
            "preservation_checks": self.preservation_checks,
        }
        if self.accepted_not_applicable:
            record["accepted_not_applicable"] = list(self.accepted_not_applicable)
        return record


@dataclass(frozen=True, slots=True)
class PlacementJudgement:
    """Closed reasons (empty exactly when verified) and the evidence of a verified placement."""

    reasons: tuple[str, ...]
    evidence: PlacementVerificationEvidence | None = None

    def __post_init__(self) -> None:
        if (self.evidence is None) == (not self.reasons):
            raise ValueError("a judgement is either verified with evidence or refused by reason")
        if any(item not in PLACEMENT_VERIFICATION_REASONS for item in self.reasons):
            raise ValueError("placement verification reason is invalid")

    @property
    def verified(self) -> bool:
        return self.evidence is not None


def _refused(reason: str) -> PlacementJudgement:
    return PlacementJudgement((reason,))


def normalized_model_id(value: str) -> str:
    """The comparison form of a model id: NFKC, case-folded, whitespace and zero-width stripped.

    Two ids with the same form are the same model for independence (a case, width or spacing
    variant never makes a model look different from the placer). A real alias such as another
    quantisation of the same weights stays an administrator residual (decision 457).
    """

    folded = unicodedata.normalize("NFKC", value).casefold()
    return "".join(
        char for char in folded if not char.isspace() and unicodedata.category(char) != "Cf"
    )


def _identity(provider: object, model: object) -> Identity | None:
    """A stored (provider, model) pair as the current spelling, else ``None``."""

    current = stored_provider_id(provider)
    if current is None or type(model) is not str or not model:
        return None
    return (current, model)


def verifier_facts(provenance: VerificationProvenance) -> VerifierFacts | None:
    """Read the identities, relation and independence off a report's provenance.

    ``independent`` is derived from the identities by the provenance itself (never a flag a
    model wrote), and a merged escalation counts both of its verifiers. ``None`` when an
    identity is not a known provider.
    """

    from image_correction.verification_contracts import VerificationEvidenceSource

    planner = _identity(provenance.planner_provider_id, provenance.planner_model_id)
    verifier = _identity(provenance.verifier_provider_id, provenance.verifier_model_id)
    if planner is None or verifier is None:
        return None
    members = [verifier]
    escalation = provenance.escalation
    local = None if escalation is None else escalation.local_provenance
    if local is not None:
        member = _identity(local.verifier_provider_id, local.verifier_model_id)
        if member is None:
            return None
        members.append(member)
    return VerifierFacts(
        planner=planner,
        verifier=verifier,
        members=tuple(members),
        relation=provenance.relation,
        independent=provenance.is_independent_from_planner,
        live=provenance.evidence_source is VerificationEvidenceSource.LIVE_SERVICE
        and not provenance.replay_reviewed,
        candidate_sha256=provenance.candidate_sha256,
    )


def judge_placement_verification(
    *,
    policy: PlacementVerificationPolicy | None,
    placers: frozenset[Identity] | None,
    verifier: VerifierFacts | None,
    checks: CheckFacts | None,
) -> PlacementJudgement:
    """Whether the final image of an automatic placement was verified independently (P3-P6).

    P6 the profile allows it (``independent``); P3 the frozen set of models that answered the
    placement calls is known and holds the planner the report names; P4 every verifier of the
    report is listed exactly, differs from every placing model (normalised model id) and by
    relation, and the evidence is live and independent; P5 every
    applicable requirement of the stored plan is satisfied once, every preservation check passed,
    the result gate gave the full (non-advisory) pass and the report is bound to the retained
    candidate. A requirement the placer wrote ``not_applicable`` stays required: ``satisfied``,
    or the verifier's own ``not_applicable`` under ``_accepted_not_applicable``. The first
    failing group names its one closed reason.
    """

    if policy is None or policy.pass_policy != "independent":
        return _refused(REASON_POLICY_UNVERIFIED)
    if not placers:
        return _refused(REASON_IDENTITY_UNBOUND)
    if verifier is None or checks is None:
        return _refused(REASON_VERIFICATION_MISSING)
    if verifier.planner not in placers:
        return _refused(REASON_IDENTITY_UNBOUND)
    members = verifier.members
    placing = {normalized_model_id(item[1]) for item in placers}
    if (
        not members
        or members[0] != verifier.verifier
        or verifier.relation == "same_model"
        or not verifier.independent
        or not verifier.live
        or any(normalized_model_id(member[1]) in placing for member in members)
    ):
        return _refused(REASON_NOT_INDEPENDENT)
    listed: dict[Identity, ListedVerifier] = {}
    for entry in policy.verifiers:
        pair = _identity(entry.provider_id, entry.model_id)
        if pair is not None and pair == (entry.provider_id, entry.model_id):
            listed[pair] = entry
    if any(member not in listed for member in members):
        return _refused(REASON_VERIFIER_NOT_LISTED)
    ids = [item[0] for item in checks.requirements]
    by_id = dict(checks.requirements)
    if (
        not checks.full_pass
        or not checks.trusted
        or checks.decision_candidate_sha256 is None
        or checks.decision_candidate_sha256 != verifier.candidate_sha256
        or len(ids) != len(by_id)
        or not checks.plan_bound
        or not checks.required_ids
        or len(set(checks.required_ids)) != len(checks.required_ids)
        or any(key not in by_id for key in checks.required_ids)
        or any(
            by_id[key] != "satisfied"
            for key in checks.required_ids
            if key not in checks.placer_not_applicable
        )
        or not checks.preservation
        or any(status != "passed" for status in checks.preservation)
    ):
        return _refused(REASON_VERIFICATION_INCOMPLETE)
    accepted = _accepted_not_applicable(policy, placers, verifier, checks, by_id)
    if any(by_id[key] != "satisfied" and key not in accepted for key in checks.required_ids):
        return _refused(REASON_UNCONFIRMED_NOT_APPLICABLE)
    return PlacementJudgement(
        (),
        PlacementVerificationEvidence(
            placers=tuple(sorted(placers)),
            verifier=verifier.verifier,
            members=members,
            relation=verifier.relation,
            listed_as=listed[verifier.verifier],
            candidate_sha256=verifier.candidate_sha256,
            checked_requirement_ids=tuple(sorted(checks.required_ids)),
            preservation_checks=len(checks.preservation),
            accepted_not_applicable=tuple(sorted(accepted)),
        ),
    )


# Default_Ignorable_Code_Point letters (Unicode DerivedCoreProperties.txt): categories Lo that
# render as nothing. ``unicodedata`` has no such property and the rest of the set is Cf/Mn/Zs,
# which the category test already drops. Protocol-bound (Unicode data), not a language rule.
_IGNORABLE_LETTERS: Final = frozenset("ᅟᅠㅤﾠ")


def _has_text(value: str) -> bool:
    """Whether ``value`` holds at least one visible letter or digit (``L*``/``N*``)."""

    return any(
        unicodedata.category(char)[0] in "LN" and char not in _IGNORABLE_LETTERS for char in value
    )


def _accepted_not_applicable(
    policy: PlacementVerificationPolicy,
    placers: frozenset[Identity],
    verifier: VerifierFacts,
    checks: CheckFacts,
    by_id: Mapping[str, str],
) -> frozenset[str]:
    """The placer-``not_applicable`` ids whose verdict the independent verifier gave itself.

    The placer's status exempts nothing: an id counts only when every condition holds, and
    each one is read from stored or frozen evidence, never from the placer. The verifier must
    be a different provider than the planner (whatever the trust scope), no member of the
    report is a placing model, the frozen job kept the id open for this purpose on an
    automatic boxes placement, the ledger kind is on the profile list, and the reply gave
    visible evidence. Anything else leaves the id required ``satisfied``.
    """

    if (
        verifier.relation != _NA_RELATION
        or not checks.automatic_boxes
        or verifier.verifier in placers
        or any(member in placers or member[0] == verifier.planner[0] for member in verifier.members)
    ):
        return frozenset()
    kinds = dict(checks.kinds)
    evidence = dict(checks.evidence)
    return frozenset(
        key
        for key in checks.placer_not_applicable
        if by_id.get(key) == "not_applicable"
        and key in checks.frozen_open
        and kinds.get(key) in policy.not_applicable_kinds
        and _has_text(evidence.get(key, ""))
    )


# The statuses a stored plan requirement may carry (``audit_plan.RequirementStatus``).
# The status is the placing model's own answer, so it can never remove a requirement from the
# independent check (``not_applicable`` stays required and must be confirmed ``satisfied`` or
# judged ``not_applicable`` by the independent verifier itself);
# anything else makes the plan unbound.
_PLAN_STATUSES: Final = frozenset({"satisfied", "violated", "unverifiable", "not_applicable"})


def check_facts(
    *,
    decision: Any,
    visual: Any,
    stored_requirements: Sequence[Mapping[str, Any]],
    stored_edits: Sequence[Mapping[str, Any]],
    ledger_kinds: Mapping[str, str],
    frozen_open: Sequence[str] = (),
    automatic_boxes: bool = False,
) -> CheckFacts | None:
    """The gate decision and report statuses as plain facts, or ``None`` on any malformed input.

    ``stored_requirements`` and ``stored_edits`` are the dicts of the stored, hash-bound plan;
    a requirement the placer marked ``not_applicable`` is not exempt (no source other than the
    placer can show a requirement inapplicable): it stays required and the independent report
    must give it ``satisfied``, or, for a ledger kind the profile lists, ``not_applicable``
    itself (``judge_placement_verification``). The required set is every id of the plan, which
    must equal the ids of ``ledger_kinds`` (ledger id -> kind): it comes from stored evidence,
    every object kind, and never from the prompt or from a status the placer wrote.
    ``frozen_open`` is the ids of the job's frozen registry that stayed applicable because
    the placer wrote ``not_applicable`` (the trusted pipeline state, not a reply).
    """

    from image_correction.result_gate import FULL_PASS_REASONS, FinalResultStatus

    try:
        plan_ids = tuple(item["id"] for item in stored_requirements)
        statuses = tuple(item["status"] for item in stored_requirements)
        if not all(type(key) is str for key in plan_ids):
            return None
        add_ids = {
            key
            for edit in stored_edits
            if edit["operation"] == "add"
            for key in edit["requirement_ids"]
        }
        plan_bound = (
            len(set(plan_ids)) == len(plan_ids)
            and set(plan_ids) == set(ledger_kinds)
            and all(type(status) is str and status in _PLAN_STATUSES for status in statuses)
            and bool(add_ids)
            and add_ids <= set(plan_ids)
        )
        return CheckFacts(
            full_pass=decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
            and tuple(decision.reason_codes) == FULL_PASS_REASONS
            and not decision.advisory_check_ids,
            trusted=decision.trusted_visual_evidence is True,
            decision_candidate_sha256=decision.candidate_retained_sha256,
            requirements=tuple(
                (check.requirement_id, check.status.value) for check in visual.payload.checks
            ),
            preservation=tuple(check.status.value for check in visual.payload.preservation_checks),
            required_ids=plan_ids,
            placer_not_applicable=tuple(
                key
                for key, status in zip(plan_ids, statuses, strict=True)
                if status == "not_applicable"
            ),
            plan_bound=plan_bound,
            kinds=tuple((key, ledger_kinds[key]) for key in plan_ids if key in ledger_kinds),
            evidence=tuple(
                (check.requirement_id, check.evidence) for check in visual.payload.checks
            ),
            frozen_open=tuple(frozen_open),
            automatic_boxes=automatic_boxes is True,
        )
    except (AttributeError, KeyError, TypeError):
        return None


@dataclass(frozen=True, slots=True)
class StoredPlacement:
    """What the hash-bound planning evidence of an automatic placement freezes."""

    # Every (provider, model) that answered a call of the placement audit.
    placers: frozenset[Identity]
    # Ledger requirement id -> kind.
    ledger_kinds: Mapping[str, str]


def stored_placer_identities(
    store: CorrectionJobStore, job_id: str, *, route_index: int, service_id: str
) -> StoredPlacement | None:
    """Every model that answered a call of the job's placement audit, from stored evidence.

    Route 0 reads the one AUTOMATIC_PLACEMENT record and the one PLANNING_EVIDENCE whose digest
    it binds; a re-planned route k >= 1 reads its own pair (decision 287a). The set is the
    ``placement_answerers`` frozen in that evidence (it must hold the ``placement_receipt``
    model) under the local planner provider. Evidence written before the set existed, or any
    missing, duplicated, unbound or unreadable piece, answers ``None``; nothing is read from
    a report or from the live configuration.
    """

    from pydantic import ValidationError

    from image_correction.audit_receipt import audit_receipt_view, parse_audit_receipt
    from image_correction.automatic_placement import (
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        AutomaticPlacementError,
        decode_record,
        replan_artifacts,
    )
    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobStoreError
    from image_correction.requirement_ledger import RequirementLedger

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate planning key")
            result[key] = value
        return result

    try:
        if type(route_index) is not int or route_index < 0:
            return None
        if route_index == 0:
            artifacts = store.artifacts_for_job(job_id)
            records = [
                item
                for item in artifacts
                if item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
            ]
            planning = [
                item for item in artifacts if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
            ]
            if len(records) != 1 or len(planning) != 1:
                return None
            record_item = records[0]
            record_bytes = store.read_artifact(record_item.artifact_id)
            planning_bytes = store.read_artifact(planning[0].artifact_id)
            if (
                record_item.media_type != AUTOMATIC_PLACEMENT_MEDIA_TYPE
                or record_item.job_id != job_id
                or planning[0].job_id != job_id
                or record_item.sha256 != hashlib.sha256(record_bytes).hexdigest()
                or planning[0].sha256 != hashlib.sha256(planning_bytes).hexdigest()
            ):
                return None
        else:
            planning_bytes, record_bytes = replan_artifacts(
                store, job_id, route_index=route_index, service_id=service_id
            )
        record = decode_record(record_bytes)
        if (
            record.job_id != job_id
            or record.planning_evidence_sha256 != hashlib.sha256(planning_bytes).hexdigest()
        ):
            return None
        raw = loads_bounded(
            planning_bytes, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=unique
        )
        if not isinstance(raw, dict) or raw.get("status") != "needs_review":
            return None
        receipt = audit_receipt_view(parse_audit_receipt(raw["placement_receipt"]))
        if (
            receipt.plan_sha256 != raw.get("audit_plan_sha256")
            or receipt.plan_sha256 != record.stopped_plan_sha256
        ):
            return None
        answerers = raw.get("placement_answerers")
        if (
            type(answerers) is not list
            or not answerers
            or len(set(answerers)) != len(answerers)
            or receipt.model_id not in answerers
        ):
            return None
        # Decision 555: the placers answered under the provider the receipt names (local, Claude
        # or Gemini), so a verifier of the same provider and model is not independent of them.
        identities = [_identity(receipt.provider_id, item) for item in answerers]
        if any(item is None for item in identities):
            return None
        ledger = RequirementLedger.model_validate(raw["ledger"])
        if raw.get("ledger_sha256") != ledger.sha256 or ledger.sha256 != record.ledger_sha256:
            return None
        return StoredPlacement(
            placers=frozenset(item for item in identities if item is not None),
            ledger_kinds={item.id: item.kind.value for item in ledger.requirements},
        )
    except (
        AutomaticPlacementError,
        CorrectionJobStoreError,
        ValidationError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        RecursionError,
    ):
        return None


__all__ = [
    "PLACEMENT_INDEPENDENTLY_VERIFIED",
    "PLACEMENT_VERIFICATION_REASONS",
    "PLACEMENT_VERIFICATION_SCHEMA",
    "REASON_IDENTITY_UNBOUND",
    "REASON_NOT_INDEPENDENT",
    "REASON_POLICY_UNVERIFIED",
    "REASON_UNCONFIRMED_NOT_APPLICABLE",
    "REASON_VERIFICATION_INCOMPLETE",
    "REASON_VERIFICATION_MISSING",
    "REASON_VERIFIER_NOT_LISTED",
    "CheckFacts",
    "ListedVerifier",
    "PlacementJudgement",
    "PlacementVerificationEvidence",
    "PlacementVerificationPolicy",
    "StoredPlacement",
    "VerifierFacts",
    "check_facts",
    "judge_placement_verification",
    "normalized_model_id",
    "stored_placer_identities",
    "verifier_facts",
]
