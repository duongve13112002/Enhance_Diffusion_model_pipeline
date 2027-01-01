"""The receipt of a cloud auto-reference judge and the one verifier every consumer shares.

A local judge (the OpenAI-compatible VLM) leaves no receipt: its evidence bytes are what they were.
A Claude or Gemini judge writes ``judge-execution-v1``, which binds EVERY planning judge call of one
request (the optional negation call, then the reference audit calls): its kind, prompt revision,
hashed ledger call id, request digest, reply digest, answering model and whether the model was
verified. The acceptance-time identity judgement is NOT covered: it runs on the route's own visual
verifier (``visual.complete_inline``), which has its own provider selection and receipts. This
module is a leaf (pydantic and the contract types only) so the evidence record can carry the
receipt without importing a runtime module.

Fail-closed allowlist invariant: a judgement counts as made by provider P only if the receipt names
exactly the configured ``(provider, evidence source, model)``, binds this request, ledger and
original prompt, spends calls in a sequence the planning stage can produce, and its reply digests
equal the evidence's digest lists per kind, in order. The PROFILE decides whether a receipt is
required: a cloud judge without one, and a local judge with one, are both refused. Nothing
downgrades.

The receipt carries digests only: no prompt, keyword, image, key or error text.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, field_validator
from pydantic import model_validator as pydantic_model_validator

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI

# Protocol-bound schema identifier. A change is an evidence contract change.
JUDGE_RECEIPT_VERSION: Final = "judge-execution-v1"
JudgeEvidenceSource = Literal["claude_live", "gemini_live", "openai_live"]
# Protocol-bound: the evidence source each cloud judge provider carries (exact match, no aliasing).
JUDGE_EVIDENCE_SOURCES: Final[Mapping[str, JudgeEvidenceSource]] = MappingProxyType(
    {PROVIDER_CLAUDE: "claude_live", PROVIDER_GEMINI: "gemini_live", PROVIDER_OPENAI: "openai_live"}
)
# Protocol-bound: the call kinds a planning judge makes; they are also the stored reply stage names.
KIND_AUDIT: Final = "reference_audit"
KIND_NEGATION: Final = "negation_judgement"
JudgeCallKind = Literal["reference_audit", "negation_judgement"]
JUDGE_CALL_KINDS: Final[tuple[str, ...]] = (KIND_AUDIT, KIND_NEGATION)
# Protocol-bound: how a call ended. ``answered`` reached the strict parser with a verified model;
# ``rejected`` kept a received reply as evidence but supports no verdict; ``failed`` has no reply.
JudgeOutcome = Literal["answered", "rejected", "failed"]
_CONTROL_CHARACTERS = "\r\n\x00"
_REVISION = re.compile(r"[A-Za-z0-9._:-]{1,128}")


class JudgeReceiptError(ValueError):
    """The receipt does not bind this request, ledger, scope or configured judge identity."""


class JudgeMediaBinding(BaseModel):
    """One ordered original and fitted image identity."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    original_sha256: Sha256Digest
    transfer_sha256: Sha256Digest


class JudgeCallRecord(BaseModel):
    """One provider call of a judge scope."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    kind: JudgeCallKind
    prompt_revision: StrictStr = Field(min_length=1, max_length=128)
    # The provider ledger call id, hashed: the receipt proves which ledger row the call was
    # without carrying a value that names a job.
    call_id_sha256: Sha256Digest
    request_sha256: Sha256Digest
    wire_sha256: Sha256Digest | None = Field(default=None, exclude_if=lambda value: value is None)
    media: tuple[JudgeMediaBinding, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    outcome: JudgeOutcome
    response_sha256: Sha256Digest | None
    answering_model_id: StrictStr | None = Field(min_length=1, max_length=256)
    identity_verified: StrictBool

    @field_validator("prompt_revision")
    @classmethod
    def validate_revision(cls, value: str) -> str:
        if _REVISION.fullmatch(value) is None:
            raise ValueError("judge call revision is not a closed label")
        return value

    @field_validator("answering_model_id")
    @classmethod
    def validate_model(cls, value: str | None) -> str | None:
        if value is not None and any(character in value for character in _CONTROL_CHARACTERS):
            raise ValueError("judge model identity contains a control character")
        return value

    @pydantic_model_validator(mode="after")
    def validate_outcome(self) -> JudgeCallRecord:
        has_reply = self.response_sha256 is not None
        if (self.outcome == "failed") == has_reply:
            raise ValueError("a failed judge call has no reply and any other call has one")
        if (self.answering_model_id is None) != (not has_reply):
            raise ValueError("a judge call names its answering model exactly when it has a reply")
        if self.outcome == "answered" and not self.identity_verified:
            raise ValueError("an answered judge call needs a verified model identity")
        if self.outcome == "failed" and self.identity_verified:
            raise ValueError("a failed judge call has no verified identity")
        return self


class JudgeExecutionReceipt(BaseModel):
    """A Claude or Gemini planning judge: every call bound to one request and ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["judge-execution-v1"] = JUDGE_RECEIPT_VERSION
    provider_id: Literal["claude", "gemini", "openai"]
    evidence_source: JudgeEvidenceSource
    request_id: RegistryId
    ledger_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    model_id: StrictStr = Field(min_length=1, max_length=256)
    # No source ceiling (decisions 315, 889): the audit calls follow the profile's references per
    # call and extra-call limit, and ``finish`` binds every entry to a booked ledger row.
    calls: tuple[JudgeCallRecord, ...]

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, value: str) -> str:
        if any(character in value for character in _CONTROL_CHARACTERS):
            raise ValueError("judge model identity contains a control character")
        return value

    @pydantic_model_validator(mode="after")
    def validate_binding(self) -> JudgeExecutionReceipt:
        if JUDGE_EVIDENCE_SOURCES[self.provider_id] != self.evidence_source:
            raise ValueError("judge evidence source does not belong to the provider")
        hashes = [item.call_id_sha256 for item in self.calls]
        if len(set(hashes)) != len(hashes):
            raise ValueError("judge receipt repeats a ledger call")
        if any(item.answering_model_id not in {None, self.model_id} for item in self.calls):
            raise ValueError("every judge reply must come from the receipt model")
        if self.provider_id in (PROVIDER_CLAUDE, PROVIDER_OPENAI) and any(
            call.wire_sha256 is None
            or (call.kind == KIND_NEGATION and call.media)
            or (call.kind == KIND_AUDIT and call.outcome == "answered" and not call.media)
            for call in self.calls
        ):
            raise ValueError("every judge call must name its independent wire digest and media")
        if not _sequence_valid(tuple(item.kind for item in self.calls)):
            raise ValueError("judge call sequence is not one the planning stage produces")
        return self

    def replies(self, kind: str) -> tuple[str, ...]:
        """The reply digests of ``kind`` in call order (rejected replies included)."""

        return tuple(
            item.response_sha256
            for item in self.calls
            if item.kind == kind and item.response_sha256 is not None
        )

    def answered(self, kind: str) -> int:
        """How many calls of ``kind`` reached the strict parser with a verified model."""

        return sum(1 for item in self.calls if item.kind == kind and item.outcome == "answered")


def _sequence_valid(kinds: Sequence[str]) -> bool:
    """Whether ``kinds`` is a call sequence the planning stage can have produced (allowlist).

    Planning extracts keywords first (at most one negation call, then at most one C11 e3 split
    re-judge, which is a negation call too), then audits every matched keyword. Whether a second
    negation call is the re-judge the evidence records is bound by the evidence validator
    (``AutoReferenceEvidence._validate_judge_receipt``), which has the repair record.
    """

    leading = 0
    while leading < len(kinds) and leading < 2 and kinds[leading] == KIND_NEGATION:
        leading += 1
    return all(item == KIND_AUDIT for item in kinds[leading:])


@dataclass(frozen=True, slots=True)
class ConfiguredJudgeIdentity:
    """What the verifying profile says the cloud judge is."""

    provider_id: str
    evidence_source: JudgeEvidenceSource
    model_id: str


def configured_judge_identity(resolved: object) -> ConfiguredJudgeIdentity | None:
    """The judge identity a resolved profile names; ``None`` for a local judge.

    A cloud judge whose block or stage is not enabled is an error, never a fallback.
    """

    settings = getattr(resolved, "settings", None)
    correction = None if settings is None else settings.correction
    references = None if correction is None else correction.references
    if settings is None or references is None:
        raise JudgeReceiptError("the profile has no automatic references, so no judge")
    provider = references.judge_provider_id
    if provider == "local":
        return None
    if provider == PROVIDER_GEMINI:
        block = settings.gemini_vlm
        if block is None or not block.enabled or "reference_judge" not in block.stages:
            raise JudgeReceiptError("the profile does not enable the Gemini reference_judge stage")
        return ConfiguredJudgeIdentity(provider, "gemini_live", block.model)
    if provider == PROVIDER_CLAUDE:
        claude = settings.claude
        if claude is None or not claude.enabled or not claude.escalation.allows("reference_judge"):
            raise JudgeReceiptError("the profile does not enable the Claude reference judge")
        return ConfiguredJudgeIdentity(provider, "claude_live", claude.model_id)
    if provider == PROVIDER_OPENAI:
        block = settings.openai_vlm
        if block is None or "reference_judge" not in block.window.role_limits:
            raise JudgeReceiptError("the profile does not enable the OpenAI reference judge")
        return ConfiguredJudgeIdentity(provider, "openai_live", block.model)
    raise JudgeReceiptError("the profile names an unknown judge provider")


def verify_judge_receipt(
    receipt: object,
    *,
    expected: ConfiguredJudgeIdentity,
    request_id: str,
    ledger_sha256: str,
    original_prompt_sha256: str,
    reply_digests: Mapping[str, Sequence[str]],
    ledger_call_hashes: Collection[str] | None = None,
) -> JudgeExecutionReceipt:
    """Verify the receipt against the configured judge, the request and the evidence digests.

    ``reply_digests`` maps each call kind to the evidence's own digest list; the receipt's replies
    of that kind must equal it exactly, in order, and a kind outside the vocabulary is refused.
    ``ledger_call_hashes`` is the set of hashed call ids of the provider's
    own ledger rows for this job and stage: when supplied, every call must name one of them (a
    hash of another job's, stage's or provider's row is refused); when ``None`` the receipt is NOT
    checked against the ledger and the caller must say so.
    """

    if type(receipt) is not JudgeExecutionReceipt:
        raise JudgeReceiptError("a validated cloud judge receipt is unavailable")
    if (
        receipt.provider_id != expected.provider_id
        or receipt.evidence_source != expected.evidence_source
        or JUDGE_EVIDENCE_SOURCES.get(receipt.provider_id) != receipt.evidence_source
        or receipt.model_id != expected.model_id
    ):
        raise JudgeReceiptError("a validated cloud judge receipt is unavailable")
    if (
        receipt.request_id != request_id
        or receipt.ledger_sha256 != ledger_sha256
        or receipt.original_prompt_sha256 != original_prompt_sha256
    ):
        raise JudgeReceiptError("judge receipt does not bind this request")
    for kind in JUDGE_CALL_KINDS:
        if receipt.replies(kind) != tuple(reply_digests.get(kind, ())):
            raise JudgeReceiptError("judge receipt replies differ from the evidence digests")
    if any(kind not in JUDGE_CALL_KINDS for kind in reply_digests):
        raise JudgeReceiptError("judge receipt is checked against an unknown call kind")
    if ledger_call_hashes is not None:
        known = set(ledger_call_hashes)
        if any(item.call_id_sha256 not in known for item in receipt.calls):
            raise JudgeReceiptError("a judge call does not name a row of this provider's ledger")
    return receipt


__all__ = [
    "JUDGE_CALL_KINDS",
    "JUDGE_EVIDENCE_SOURCES",
    "JUDGE_RECEIPT_VERSION",
    "KIND_AUDIT",
    "KIND_NEGATION",
    "ConfiguredJudgeIdentity",
    "JudgeCallRecord",
    "JudgeExecutionReceipt",
    "JudgeReceiptError",
    "configured_judge_identity",
    "verify_judge_receipt",
]
