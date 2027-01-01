"""The provider-neutral audit receipt and the one verifier every consumer shares (decision 555).

A local (OpenAI-compatible) audit uses ``qwen-audit-execution-v1``. User comparisons bind
ordered image-call evidence. A placement using SOURCE anchor observations also binds the
original observation and ordered placement replies.
A Claude or Gemini audit writes ``audit-execution-v2``, which binds EVERY call of the audit (the
observation call, the edit call, each placement, count-selection or re-plan call), not only the
last reply. Both are read through ``verify_audit_receipt``: it checks the receipt against the
audit stage's configured identity and re-reads every stored reply of the run.

Fail-closed allowlist invariant: a plan counts as audited by provider P only if the receipt names
exactly the configured ``(provider, evidence source, model)``, every call artifact lies in the
run's own ``vlm`` directory (or the namespace the caller names), re-hashes to its recorded digest
within the configured size bound, and the request, source, prompt and plan digests bind the
bundle. Anything else (unknown provider or version, a missing, extra or duplicate call, a
mismatch) raises ``AuditReceiptError``; nothing downgrades. A user-reference comparison also
requires actual per-call original/fitted image attribution in the receipt.

The pictures of a cloud call (original and sent hashes, in order) are bound outside the receipt:
the audit stores an ``audit_picture_record`` beside each reply and verification compares its bytes
with what the receipt says, so no file name proves anything. A v2 receipt whose calls name no
``picture_proof`` is ``historical``: it parses, but binding and verification refuse it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator
from pydantic import model_validator as pydantic_model_validator

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.evaluation_replay import PlannerEvidenceSource
from image_correction.image_transfer import TONE_UPRIGHT_CMYK_TO_SRGB
from image_correction.paths import ProjectPaths
from image_correction.safe_artifact_io import read_at_most
from image_correction.user_supplied_references import user_reference_id
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)

if TYPE_CHECKING:
    from image_correction.audit_service import QwenAuditExecutionReceipt
    from image_correction.vlm_prompts import ImageManifestEntry

AUDIT_RECEIPT_V2: Final = "audit-execution-v2"
# Protocol-bound refusal shared by audit admission and the OpenAI codec.
AUDIT_UNSUPPORTED: Final = "openai-audit-operation-unsupported"
AuditProtocolName = Literal["observation_first_v1", "full_audit_plan_v06"]
CloudAuditProvider = Literal["claude", "gemini", "openai"]
CloudAuditEvidenceSource = Literal["claude_live", "gemini_live", "openai_live"]
AuditEvidenceSource = Literal["local_live", "claude_live", "gemini_live", "openai_live"]
# Protocol-bound audit evidence labels.
AUDIT_EVIDENCE_SOURCES: Final[Mapping[str, AuditEvidenceSource]] = MappingProxyType(
    {
        PROVIDER_LOCAL: "local_live",
        PROVIDER_CLAUDE: "claude_live",
        PROVIDER_GEMINI: "gemini_live",
        PROVIDER_OPENAI: "openai_live",
    }
)
_PLANNER_SOURCES: Final[Mapping[str, PlannerEvidenceSource]] = MappingProxyType(
    {
        "local_live": PlannerEvidenceSource.QWEN_LIVE,
        "claude_live": PlannerEvidenceSource.CLAUDE_LIVE,
        "gemini_live": PlannerEvidenceSource.GEMINI_LIVE,
        "openai_live": PlannerEvidenceSource.OPENAI_LIVE,
    }
)
# Protocol-bound: the call kinds of a cloud audit, and the order each protocol may spend them in.
STAGE_FULL_AUDIT: Final = "full_audit"
STAGE_OBSERVATIONS: Final = "observations"
STAGE_EDIT_PROPOSALS: Final = "edit_proposals"
STAGE_PLACEMENT: Final = "placement"
STAGE_COUNT_SELECTION: Final = "count_selection"
_STAGE_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_CONTROL_CHARACTERS = "\r\n\x00"


PictureEvidence = Literal["bound", "historical", "mismatched"]
# Protocol-bound: the locator prefix of a reply kept in the job store, and how much of the picture
# proof such a locator carries. The locator finds the stored reply; its content is the proof.
STORED_REPLY_PREFIX: Final = "auto-reference-reply/"
_PROOF_NAME_CHARS: Final = 32
# Protocol-bound: the width reserved for a call's position when the longest reply name is checked
# before the first call. No audit reaches a million calls, so no later name is longer.
_LONGEST_CALL_INDEX: Final = 999_999


class AuditReceiptError(ValueError):
    """The receipt does not bind this run, request, plan or configured audit identity."""


class HistoricalAuditReceiptError(AuditReceiptError):
    """An intact cloud receipt of the older form: a record of the past, never current evidence."""


# Protocol-bound: a lowercase SHA-256 digest.
_DIGEST: Final = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class GeneratedSourceProof:
    """The generation service's word, from its own store, that it generated this SOURCE.

    Handed over in memory with a correction job of its own and kept in that job's planning
    evidence. No request field carries it, so a caller cannot declare a picture generated.
    """

    correction_job_id: str
    source_sha256: str
    # The job that generated the picture, and the digest of its original prompt.
    generation_job_id: str
    generation_prompt_sha256: str

    def __post_init__(self) -> None:
        if any(type(item) is not str or not item for item in self._ids()) or any(
            type(item) is not str or _DIGEST.fullmatch(item) is None
            for item in (self.source_sha256, self.generation_prompt_sha256)
        ):
            raise ValueError("generated source proof is invalid")

    def _ids(self) -> tuple[str, str]:
        return self.correction_job_id, self.generation_job_id

    def binds(self, *, job_id: str, source_sha256: str) -> bool:
        """Whether this is the proof of exactly this correction job and picture."""

        return (self.correction_job_id, self.source_sha256) == (job_id, source_sha256)


# The generation service's answer whether its store still proves the picture. It may block.
GeneratedSourceCheck = Callable[[GeneratedSourceProof], bool]


@dataclass(frozen=True, slots=True)
class GeneratedSourceDispatch:
    """The local limits for one already bound SOURCE transfer attempt."""

    ledger_path: Path
    deadline: float
    byte_size: int
    cancelled: Callable[[], bool]

    def inactive(self) -> bool:
        return self.cancelled() or time.monotonic() >= self.deadline

    def require_active(self) -> None:
        if self.inactive():
            raise TimeoutError()


GeneratedSourceGuard = Callable[
    [GeneratedSourceProof, GeneratedSourceDispatch], AbstractContextManager[bool]
]


@dataclass(frozen=True, slots=True)
class LiveGeneratedSource:
    """A proof a sender may act on, with the way to ask the generation service again.

    Memory only. The proof was true when it was made; the picture can be purged or altered since.
    """

    proof: GeneratedSourceProof
    # None where no generation service is wired: such a proof is never current.
    check: GeneratedSourceCheck | None
    guard: GeneratedSourceGuard | None = None

    def __post_init__(self) -> None:
        if type(self.proof) is not GeneratedSourceProof:
            raise ValueError("generated source proof is invalid")

    def current(self) -> bool:
        """The answer now. A store that cannot be read proves nothing."""

        try:
            return self.check is not None and self.check(self.proof) is True
        except Exception:
            return False


class AuditImageTransfer(BaseModel):
    """One actual model-facing image, with its original and fitted identities."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    label: StrictStr
    image_id: RegistryId
    original_sha256: Sha256Digest
    original_bytes: StrictInt = Field(gt=0)
    original_width: StrictInt = Field(gt=0)
    original_height: StrictInt = Field(gt=0)
    transfer_sha256: Sha256Digest
    transfer_bytes: StrictInt = Field(gt=0)
    transfer_width: StrictInt = Field(gt=0)
    transfer_height: StrictInt = Field(gt=0)
    # Decision 1237: named only when the sent picture is the converted form of a turned CMYK JPEG.
    colour_conversion: Literal["upright_cmyk_to_srgb_v1"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @pydantic_model_validator(mode="after")
    def identical_bytes_bind_identical_metadata(self) -> AuditImageTransfer:
        if self.colour_conversion is not None and self.original_sha256 == self.transfer_sha256:
            raise ValueError("a converted audit image cannot have its original's bytes")
        if self.original_sha256 == self.transfer_sha256 and (
            self.original_bytes,
            self.original_width,
            self.original_height,
        ) != (self.transfer_bytes, self.transfer_width, self.transfer_height):
            raise ValueError("identical audit image bytes have conflicting metadata")
        return self

    @property
    def original_identity(self) -> tuple[str, str, str, int, int, int]:
        """The picture that was meant to be shown, whatever copy of it was sent."""
        return (
            self.label,
            self.image_id,
            self.original_sha256,
            self.original_bytes,
            self.original_width,
            self.original_height,
        )


class AuditImageCall(BaseModel):
    """A local audit's stage and artifact, including every actual image in order."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    stage: StrictStr = Field(min_length=1, max_length=64)
    response_sha256: Sha256Digest
    response_artifact_relative_path: StrictStr = Field(min_length=1, max_length=2_048)
    image_transfers: tuple[AuditImageTransfer, ...]

    @field_validator("stage")
    @classmethod
    def validate_stage(cls, value: str) -> str:
        if value not in {
            STAGE_OBSERVATIONS,
            STAGE_EDIT_PROPOSALS,
            STAGE_FULL_AUDIT,
            STAGE_PLACEMENT,
            STAGE_COUNT_SELECTION,
            "schema_repair",
        }:
            raise ValueError("audit image-call stage is invalid")
        return value


def bind_image_transfers(
    expected: Sequence[ImageManifestEntry],
    transfers: Sequence[Mapping[str, Any]],
) -> tuple[AuditImageTransfer, ...]:
    """Check the provider transport's observed records against the exact rendered roster."""
    if len(expected) != len(transfers):
        raise AuditReceiptError("audit image transfer count differs from its manifest")
    result: list[AuditImageTransfer] = []
    for manifest, transfer in zip(expected, transfers, strict=True):
        if (
            transfer.get("image_id") != manifest.image_id
            or transfer.get("label", manifest.label) != manifest.label
            or transfer.get("original_sha256") != manifest.sha256
            or transfer.get("original_width") != manifest.width
            or transfer.get("original_height") != manifest.height
        ):
            raise AuditReceiptError("audit image transfer identity differs from its manifest")
        try:
            result.append(
                AuditImageTransfer(
                    label=manifest.label,
                    image_id=manifest.image_id,
                    original_sha256=transfer["original_sha256"],
                    original_bytes=transfer["original_bytes"],
                    original_width=transfer["original_width"],
                    original_height=transfer["original_height"],
                    transfer_sha256=transfer["transfer_sha256"],
                    transfer_bytes=transfer["transfer_bytes"],
                    transfer_width=transfer["transfer_width"],
                    transfer_height=transfer["transfer_height"],
                    colour_conversion=(
                        TONE_UPRIGHT_CMYK_TO_SRGB
                        if transfer.get("tone_transform") == TONE_UPRIGHT_CMYK_TO_SRGB
                        else None
                    ),
                )
            )
        except (KeyError, ValueError) as error:
            raise AuditReceiptError("audit image transfer evidence is invalid") from error
    return tuple(result)


def audit_artifact_name(stage: str, index: int, sha256: str) -> str:
    """The file name the audit service writes for call ``index`` (1-based) of a namespace.

    One function for writer and verifier: a record cannot claim another stage or position.
    """

    return f"{stage}-{index:02d}-{sha256[:16]}.txt"


def longest_audit_artifact_name() -> str:
    """A reply name no cloud audit call can exceed, to check paths before the first call."""

    stage = max(
        STAGE_FULL_AUDIT,
        STAGE_OBSERVATIONS,
        STAGE_EDIT_PROPOSALS,
        STAGE_PLACEMENT,
        STAGE_COUNT_SELECTION,
        "schema_repair",
        key=len,
    )
    return audit_artifact_name(stage, _LONGEST_CALL_INDEX, "0" * 64)


def audit_picture_record_name(picture_proof: str) -> str:
    """The file name of a picture record. It is shorter than every cloud reply name.

    The name only finds the record. ``verify_audit_receipt`` compares the record's bytes.
    """

    return f"pictures-{picture_proof[:16]}.json"


def stored_reply_locator(index: int, sha256: str, picture_proof: str | None = None) -> str:
    """The locator of a cloud placement reply that lives in the job store, not in a run."""

    pictures = "" if picture_proof is None else f"-{picture_proof[:_PROOF_NAME_CHARS]}"
    return f"{STORED_REPLY_PREFIX}{index:02d}-{sha256}{pictures}"


def audit_picture_record(
    *,
    provider_id: str,
    stage: str,
    index: int,
    call_id_sha256: str,
    request_sha256: str,
    response_sha256: str,
    image_transfers: Sequence[AuditImageTransfer],
) -> bytes:
    """The canonical record of one cloud call and its pictures in order, originals and sent."""

    record = {
        "schema_version": "audit-picture-proof-v1",
        "provider_id": provider_id,
        "stage": stage,
        "index": index,
        "call_id_sha256": call_id_sha256,
        "request_sha256": request_sha256,
        "response_sha256": response_sha256,
        "image_transfers": [item.model_dump(mode="json") for item in image_transfers],
    }
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def audit_picture_proof(
    *,
    provider_id: str,
    stage: str,
    index: int,
    call_id_sha256: str,
    request_sha256: str,
    response_sha256: str,
    image_transfers: Sequence[AuditImageTransfer],
) -> str:
    """The SHA-256 of the call's ``audit_picture_record``."""

    return hashlib.sha256(
        audit_picture_record(
            provider_id=provider_id,
            stage=stage,
            index=index,
            call_id_sha256=call_id_sha256,
            request_sha256=request_sha256,
            response_sha256=response_sha256,
            image_transfers=image_transfers,
        )
    ).hexdigest()


def stage_sequence_valid(
    protocol: str,
    stages: tuple[str, ...],
    *,
    replan_route: int = 0,
    region_attempt: int | None = None,
) -> bool:
    """Whether ``stages`` is a call sequence this protocol can have produced in this namespace.

    Fail-closed allowlist: observation-first spends ``observations``, then (only when something
    is violated) ``edit_proposals``, then any placement calls; a placement re-plan spends only
    placement calls; a region re-plan only the edit call; the full-plan protocol one call.
    """

    if protocol == "full_audit_plan_v06":
        return stages == (STAGE_FULL_AUDIT,) and replan_route == 0 and region_attempt is None
    if protocol != "observation_first_v1":
        return False
    if region_attempt is not None:
        return replan_route == 0 and stages == (STAGE_EDIT_PROPOSALS,)
    if replan_route > 0:
        return bool(stages) and all(item == STAGE_PLACEMENT for item in stages)
    if not stages or stages[0] != STAGE_OBSERVATIONS:
        return False
    rest = stages[1:]
    if not rest:
        return True
    return rest[0] == STAGE_EDIT_PROPOSALS and all(item == STAGE_PLACEMENT for item in rest[1:])


def _clean_text(value: str, what: str) -> str:
    if any(character in value for character in _CONTROL_CHARACTERS):
        raise ValueError(f"{what} contains a control character")
    return value


class AuditCallRecord(BaseModel):
    """One provider call of an audit and the stored reply it produced."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    stage: StrictStr = Field(min_length=1, max_length=64)
    prompt_revision: StrictStr = Field(min_length=1, max_length=128)
    # The ledger call id is hashed: the receipt proves which ledger row it came from without
    # carrying a value that names a job.
    call_id_sha256: Sha256Digest
    request_sha256: Sha256Digest
    response_sha256: Sha256Digest
    response_artifact_relative_path: StrictStr = Field(min_length=1, max_length=2_048)
    answering_model_id: StrictStr = Field(min_length=1, max_length=256)
    identity_verified: StrictBool
    # Present for every new cloud audit; the bytes of historical receipts without it persist.
    image_transfers: tuple[AuditImageTransfer, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The digest of the picture record stored beside the reply. An older receipt names none; a
    # job-store reply carries the proof in its own record and names it in its locator.
    picture_proof: Sha256Digest | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("stage")
    @classmethod
    def validate_stage(cls, value: str) -> str:
        if _STAGE_NAME.fullmatch(value) is None:
            raise ValueError("audit call stage is not a closed lower-case name")
        return value

    @field_validator("prompt_revision", "answering_model_id")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return _clean_text(value, "audit call text")


class AuditAnchorPlacementCall(BaseModel):
    """The accepted wire reply of a scheduled placement call."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    prompt_revision: Literal["PLACEMENT_REFINE_V12", "PLACEMENT_REFINE_V13"]
    # The observation and draft each occupy a call before any placement.
    response_call_index: StrictInt = Field(ge=3)
    response_sha256: Sha256Digest
    response_artifact_relative_path: StrictStr = Field(min_length=1, max_length=2_048)


class AuditAnchorObservationCall(BaseModel):
    """Application binding to the original SOURCE observation call."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    prompt_revision: Literal["OBSERVATION_AUDIT_OBSERVE_V10"]
    ledger_sha256: Sha256Digest
    response_sha256: Sha256Digest
    response_artifact_relative_path: StrictStr = Field(min_length=1, max_length=2_048)
    placement_calls: tuple[AuditAnchorPlacementCall, ...] = Field(min_length=1)

    @pydantic_model_validator(mode="after")
    def check_placement_calls(self) -> AuditAnchorObservationCall:
        paths = [item.response_artifact_relative_path for item in self.placement_calls]
        indices = [item.response_call_index for item in self.placement_calls]
        if (
            self.response_artifact_relative_path in paths
            or len(set(paths)) != len(paths)
            or indices != sorted(set(indices))
        ):
            raise ValueError("anchor placement calls have ambiguous artifact order")
        return self


class AuditExecutionReceiptV2(BaseModel):
    """A cloud audit with every call bound to one completed plan."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["audit-execution-v2"] = AUDIT_RECEIPT_V2
    provider_id: CloudAuditProvider
    evidence_source: CloudAuditEvidenceSource
    request_id: RegistryId
    source_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    model_id: StrictStr = Field(min_length=1, max_length=256)
    protocol: AuditProtocolName
    # No source ceiling (decisions 315, 889): one record per received reply, repairs included,
    # so the length follows the profile's audit call and repair budgets that the ledger enforces.
    calls: tuple[AuditCallRecord, ...] = Field(min_length=1)
    anchor_observation: AuditAnchorObservationCall | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, value: str) -> str:
        return _clean_text(value, "audit model identity")

    @pydantic_model_validator(mode="after")
    def validate_binding(self) -> AuditExecutionReceiptV2:
        if AUDIT_EVIDENCE_SOURCES[self.provider_id] != self.evidence_source:
            raise ValueError("audit evidence source does not belong to the provider")
        paths = [item.response_artifact_relative_path for item in self.calls]
        calls = [item.call_id_sha256 for item in self.calls]
        if len(set(paths)) != len(paths) or len(set(calls)) != len(calls):
            raise ValueError("audit receipt repeats a call or a reply artifact")
        if any(item.answering_model_id != self.model_id for item in self.calls):
            raise ValueError("every audit call must be answered by the receipt model")
        if any(item.image_transfers is not None for item in self.calls) and any(
            item.image_transfers is None for item in self.calls
        ):
            raise ValueError("audit transfer attribution is incomplete")
        anchor = self.anchor_observation
        shown = self.calls[0].image_transfers or ()
        if (
            self.provider_id == PROVIDER_OPENAI
            and (
                self.protocol != "observation_first_v1"
                or not stage_sequence_valid(self.protocol, tuple(call.stage for call in self.calls))
                or not shown
                or shown[0].label != "SOURCE"
                or shown[0].original_sha256 != self.source_sha256
                or any(
                    not call.identity_verified
                    or not call.prompt_revision.startswith(f"{call.stage}:")
                    # The proposal sees what the observation saw. A placement sees SOURCE alone.
                    # The job grant names originals. A lone picture may be scaled less than the
                    # same picture inside a set, so only the originals must agree.
                    or [item.original_identity for item in call.image_transfers or ()]
                    != [
                        item.original_identity
                        for item in (shown[:1] if call.stage == STAGE_PLACEMENT else shown)
                    ]
                    for call in self.calls
                )
            )
        ):
            raise ValueError("OpenAI audit must bind the pictures of every call")
        if any(
            item.label == "SOURCE" and item.original_sha256 != self.source_sha256
            for call in self.calls
            for item in call.image_transfers or ()
        ):
            raise ValueError("audit SOURCE picture is not the source of the receipt")
        if anchor is not None:
            first = self.calls[0]
            placement = tuple(
                (index, item)
                for index, item in enumerate(self.calls, start=1)
                if item.stage == STAGE_PLACEMENT
            )
            if (
                first.stage != STAGE_OBSERVATIONS
                or first.prompt_revision.split(":")[:2]
                != [STAGE_OBSERVATIONS, anchor.prompt_revision]
                or not first.identity_verified
                or first.response_sha256 != anchor.response_sha256
                or first.response_artifact_relative_path != anchor.response_artifact_relative_path
                or len(placement) != len(anchor.placement_calls)
                or any(
                    index != bound.response_call_index
                    or actual.prompt_revision.split(":")[:2]
                    != [STAGE_PLACEMENT, bound.prompt_revision]
                    or actual.response_sha256 != bound.response_sha256
                    or actual.response_artifact_relative_path
                    != bound.response_artifact_relative_path
                    for (index, actual), bound in zip(
                        placement, anchor.placement_calls, strict=True
                    )
                )
            ):
                raise ValueError("anchor observation does not bind the first audit call")
        return self


@dataclass(frozen=True, slots=True)
class ConfiguredAuditIdentity:
    """What the verifying profile says the audit stage is."""

    provider_id: str
    evidence_source: AuditEvidenceSource
    model_id: str
    max_response_bytes: int


@dataclass(frozen=True, slots=True)
class AuditReceiptView:
    """The same facts of either receipt version, for the shared binding and verification."""

    provider_id: str
    evidence_source: AuditEvidenceSource
    request_id: str
    source_sha256: str
    original_prompt_sha256: str
    plan_sha256: str
    model_id: str
    artifacts: tuple[tuple[str, str], ...]  # (relative path, sha256), in call order
    # Cloud (v2) receipts only: the protocol and each call's stage and answering model. A v1
    # receipt binds the last reply alone, so these stay empty and its file names are not derived.
    protocol: str | None = None
    stages: tuple[str, ...] = ()
    answering_models: tuple[str, ...] = ()
    anchor_observation: AuditAnchorObservationCall | None = None
    # Cloud receipts only: whether the receipt agrees with the picture proofs it names, and each
    # call's recomputed proof (``None`` where the call holds no picture record). ``bound`` is the
    # receipt's own claim: the stored records decide (``verify_audit_receipt`` for run files,
    # ``verify_placement_pictures`` for the job store).
    picture_evidence: PictureEvidence | None = None
    picture_proofs: tuple[str | None, ...] = ()


def _call_picture_record(receipt: AuditExecutionReceiptV2, index: int) -> bytes | None:
    call = receipt.calls[index - 1]
    if call.image_transfers is None:
        return None
    return audit_picture_record(
        provider_id=receipt.provider_id,
        stage=call.stage,
        index=index,
        call_id_sha256=call.call_id_sha256,
        request_sha256=call.request_sha256,
        response_sha256=call.response_sha256,
        image_transfers=call.image_transfers,
    )


def _picture_evidence(
    receipt: AuditExecutionReceiptV2, proofs: Sequence[str | None]
) -> PictureEvidence:
    """Compare what every call names with the two forms this project has written."""

    def named(index: int, proof: str | None) -> bool:
        call = receipt.calls[index - 1]
        path = call.response_artifact_relative_path
        if path.startswith(STORED_REPLY_PREFIX):
            return call.picture_proof is None and path == stored_reply_locator(
                index, call.response_sha256, proof
            )
        name = audit_artifact_name(call.stage, index, call.response_sha256)
        return call.picture_proof == proof and PurePosixPath(path).name == name

    numbered = tuple(enumerate(proofs, start=1))
    if all(proof is not None and named(index, proof) for index, proof in numbered):
        return "bound"
    if all(named(index, None) for index, _ in numbered):
        return "historical"
    return "mismatched"


def require_picture_evidence(view: AuditReceiptView) -> None:
    """Refuse a cloud receipt that disagrees with the picture proofs it names.

    A receipt of the older form stays readable, but it is a record of the past: it never grants
    what a new receipt grants. A local receipt has no cloud pictures to prove.
    """

    if view.picture_evidence == "historical":
        raise HistoricalAuditReceiptError("audit receipt is historical: its pictures are unproven")
    if view.protocol is not None and view.picture_evidence != "bound":
        raise AuditReceiptError("audit receipt pictures do not bind its replies")


def audit_receipt_view(receipt: object) -> AuditReceiptView:
    """The view of a v1 or v2 receipt; any other object (or a subclass) is refused."""

    # Imported here: ``audit_service`` imports this module to write v2 receipts.
    from image_correction.audit_service import QwenAuditExecutionReceipt

    if type(receipt) is QwenAuditExecutionReceipt:
        anchor = receipt.anchor_observation
        return AuditReceiptView(
            provider_id=PROVIDER_LOCAL,
            evidence_source="local_live",
            request_id=receipt.request_id,
            source_sha256=receipt.source_sha256,
            original_prompt_sha256=receipt.original_prompt_sha256,
            plan_sha256=receipt.plan_sha256,
            model_id=receipt.model_id,
            artifacts=(
                _local_anchor_artifacts(receipt)
                if receipt.image_calls is None
                else tuple(
                    (item.response_artifact_relative_path, item.response_sha256)
                    for item in receipt.image_calls
                )
            ),
            anchor_observation=anchor,
        )
    if type(receipt) is AuditExecutionReceiptV2:
        records = (
            _call_picture_record(receipt, index) for index in range(1, len(receipt.calls) + 1)
        )
        proofs = tuple(
            None if record is None else hashlib.sha256(record).hexdigest() for record in records
        )
        return AuditReceiptView(
            provider_id=receipt.provider_id,
            evidence_source=receipt.evidence_source,
            request_id=receipt.request_id,
            source_sha256=receipt.source_sha256,
            original_prompt_sha256=receipt.original_prompt_sha256,
            plan_sha256=receipt.plan_sha256,
            model_id=receipt.model_id,
            artifacts=tuple(
                (item.response_artifact_relative_path, item.response_sha256)
                for item in receipt.calls
            ),
            protocol=receipt.protocol,
            stages=tuple(item.stage for item in receipt.calls),
            answering_models=tuple(item.answering_model_id for item in receipt.calls),
            anchor_observation=receipt.anchor_observation,
            picture_evidence=_picture_evidence(receipt, proofs),
            picture_proofs=proofs,
        )
    raise AuditReceiptError("audit receipt has an unknown type")


def _local_anchor_artifacts(
    receipt: QwenAuditExecutionReceipt,
) -> tuple[tuple[str, str], ...]:
    anchor = receipt.anchor_observation
    if anchor is None:
        return ((receipt.response_artifact_relative_path, receipt.response_sha256),)
    return (
        (anchor.response_artifact_relative_path, anchor.response_sha256),
        *(
            (item.response_artifact_relative_path, item.response_sha256)
            for item in anchor.placement_calls
        ),
    )


def receipt_planner_source(audit_source: str) -> PlannerEvidenceSource:
    """The provenance label of a live audit of this evidence source (exact). It grants nothing."""

    try:
        return _PLANNER_SOURCES[audit_source]
    except KeyError:
        raise AuditReceiptError("audit evidence source is unknown") from None


def require_reviewed_plan_authority(
    source: PlannerEvidenceSource, attesting_providers: object
) -> None:
    """Refuse an OpenAI plan unless ``verification.attesting_providers`` lists ``openai``.

    Decisions 537, 1151. The other sources keep their own profile switches.
    """

    if source is PlannerEvidenceSource.OPENAI_LIVE and not verifier_may_attest(
        PROVIDER_OPENAI, attesting_providers
    ):
        raise AuditReceiptError("OpenAI observations have no reviewed-plan authority")


def planner_evidence_source(
    audit_source: str, *, attesting_providers: object = ()
) -> PlannerEvidenceSource:
    """The reviewed-plan provenance source a live audit of this evidence source gives (exact).

    ``attesting_providers`` is the profile's list. Without it an OpenAI audit is refused.
    """

    source = receipt_planner_source(audit_source)
    require_reviewed_plan_authority(source, attesting_providers)
    return source


def parse_audit_receipt(raw: object) -> QwenAuditExecutionReceipt | AuditExecutionReceiptV2:
    """Parse a stored receipt by its exact ``schema_version``; unknown versions are refused."""

    from image_correction.audit_service import QwenAuditExecutionReceipt

    version = raw.get("schema_version") if isinstance(raw, dict) else None
    try:
        if version == "qwen-audit-execution-v1":
            return QwenAuditExecutionReceipt.model_validate(raw)
        if version == AUDIT_RECEIPT_V2:
            return AuditExecutionReceiptV2.model_validate(raw)
    except ValueError as error:
        raise AuditReceiptError("audit receipt is invalid") from error
    raise AuditReceiptError("audit receipt has an unknown version")


def configured_audit_identity(resolved: Any) -> ConfiguredAuditIdentity:
    """The audit stage's identity in a resolved profile (no fallback to another provider)."""

    from image_correction.vlm_backends import local_backend_override
    from image_correction.vlm_selection import backend_descriptor, role_settings

    settings = resolved.settings
    planner = settings.requirement_planner
    if planner is None:
        raise AuditReceiptError("the profile has no requirement planner, so no audit stage")
    provider = planner.audit_provider_id
    if provider == PROVIDER_LOCAL:
        override = local_backend_override(settings, "audit", "audit")
        selected = role_settings(resolved, "audit", backend_role=override)
        descriptor = (
            selected.settings.vlm.descriptor("audit")
            if override is None
            else backend_descriptor(selected.settings, "audit", override)
        )
        return ConfiguredAuditIdentity(
            provider,
            "local_live",
            descriptor.model_id,
            selected.settings.require_vision().max_response_bytes,
        )
    if provider == PROVIDER_CLAUDE:
        claude = settings.claude
        if claude is None or not claude.enabled or not claude.roles.audit.enabled:
            raise AuditReceiptError("the profile does not enable the Claude audit role")
        return ConfiguredAuditIdentity(
            provider, "claude_live", claude.model_id, claude.max_response_bytes
        )
    if provider == PROVIDER_GEMINI:
        block = settings.gemini_vlm
        if block is None or not block.enabled or "audit" not in block.stages:
            raise AuditReceiptError("the profile does not enable the Gemini audit stage")
        return ConfiguredAuditIdentity(
            provider, "gemini_live", block.model, block.max_response_bytes
        )
    if provider == PROVIDER_OPENAI:
        from image_correction.vlm_backends import bound_backend

        backend = bound_backend(settings, "audit")
        block = settings.openai_vlm
        if (
            block is None
            or backend is None
            or backend.provider != provider
            or backend.model_id != block.model
            or "audit" not in block.window.role_limits
        ):
            raise AuditReceiptError("the profile does not enable the OpenAI audit role")
        return ConfiguredAuditIdentity(
            provider, "openai_live", block.model, block.max_response_bytes
        )
    raise AuditReceiptError("the profile names an unknown audit provider")


def bind_audit_receipt(
    view: AuditReceiptView,
    *,
    request_id: str,
    source_sha256: str,
    original_prompt_sha256: str,
    plan_sha256: str | None,
) -> None:
    """Refuse a receipt of another request, source, prompt or plan, or without picture proof."""

    if (
        view.request_id != request_id
        or view.source_sha256 != source_sha256
        or view.original_prompt_sha256 != original_prompt_sha256
        or (plan_sha256 is not None and view.plan_sha256 != plan_sha256)
    ):
        raise AuditReceiptError("audit receipt does not bind this request")
    require_picture_evidence(view)


def bind_user_reference_audit(
    receipt: object,
    *,
    source_sha256: str,
    user_reference_sha256s: Sequence[str],
    placement_only: bool = False,
    region_replan: bool = False,
) -> None:
    """Bind required user comparison images to the reviewed receipt and original edit plan."""
    if not user_reference_sha256s:
        return
    from image_correction.audit_service import QwenAuditExecutionReceipt

    calls: tuple[tuple[str, tuple[AuditImageTransfer, ...] | None], ...]
    if type(receipt) is QwenAuditExecutionReceipt and receipt.image_calls is not None:
        try:
            validated_local = QwenAuditExecutionReceipt.model_validate(
                receipt.model_dump(mode="python")
            )
        except ValueError as error:
            raise AuditReceiptError("local audit image attribution is invalid") from error
        if validated_local.image_calls is None:
            raise AuditReceiptError("required audit reference attribution is unavailable")
        calls = tuple((item.stage, item.image_transfers) for item in validated_local.image_calls)
    elif type(receipt) is AuditExecutionReceiptV2:
        try:
            validated_cloud = AuditExecutionReceiptV2.model_validate(
                receipt.model_dump(mode="python")
            )
        except ValueError as error:
            raise AuditReceiptError("cloud audit image attribution is invalid") from error
        calls = tuple((item.stage, item.image_transfers) for item in validated_cloud.calls)
    else:
        raise AuditReceiptError("required audit reference attribution is unavailable")
    stages = tuple(stage for stage, _ in calls if stage != "schema_repair")
    protocol = (
        "full_audit_plan_v06"
        if stages and stages[0] == STAGE_FULL_AUDIT
        else "observation_first_v1"
    )
    if not stage_sequence_valid(
        protocol,
        stages,
        replan_route=1 if placement_only else 0,
        region_attempt=1 if region_replan else None,
    ):
        raise AuditReceiptError("required audit comparison call sequence is unavailable")
    expected = tuple(user_reference_sha256s)
    previous_stage: str | None = None
    for stage, transfers in calls:
        if transfers is None:
            raise AuditReceiptError("required audit reference attribution is unavailable")
        if stage == "schema_repair":
            if transfers or previous_stage not in {STAGE_FULL_AUDIT, STAGE_PLACEMENT}:
                raise AuditReceiptError("audit schema repair attribution is invalid")
            previous_stage = stage
            continue
        if (
            not transfers
            or transfers[0].label != "SOURCE"
            or transfers[0].original_sha256 != source_sha256
        ):
            raise AuditReceiptError("audit image attribution does not bind SOURCE")
        references = transfers[1:]
        if stage in {STAGE_OBSERVATIONS, STAGE_EDIT_PROPOSALS, STAGE_FULL_AUDIT}:
            if placement_only or tuple(item.original_sha256 for item in references) != expected:
                raise AuditReceiptError("audit image attribution differs from the user roster")
            if any(
                item.image_id != f"{user_reference_id(digest)}-image"
                or item.label != f"REFERENCE:{user_reference_id(digest)}"
                for item, digest in zip(references, expected, strict=True)
            ):
                raise AuditReceiptError("audit image attribution differs from user sample roles")
        elif stage in {STAGE_PLACEMENT, STAGE_COUNT_SELECTION}:
            if references:
                raise AuditReceiptError("source-only audit stage carried a reference")
        else:
            raise AuditReceiptError("audit image attribution stage is invalid")
        previous_stage = stage


def refuse_undeclared_audit_pictures(receipt: object) -> None:
    """Refuse a receipt that shows any picture besides SOURCE when the job declares no reference.

    A receipt without image records proves no picture either way and keeps its other checks.
    """
    from image_correction.audit_service import QwenAuditExecutionReceipt

    calls: Sequence[AuditImageCall | AuditCallRecord]
    if type(receipt) is QwenAuditExecutionReceipt:
        calls = receipt.image_calls or ()
    elif type(receipt) is AuditExecutionReceiptV2:
        calls = receipt.calls
    else:
        raise AuditReceiptError("audit receipt has an unknown type")
    if any(
        [item.label for item in call.image_transfers] not in ([], ["SOURCE"])
        for call in calls
        if call.image_transfers is not None
    ):
        raise AuditReceiptError("audit receipt shows a picture the job never declared")


def _verify_picture_records(
    paths: ProjectPaths, receipt: AuditExecutionReceiptV2, directory: Path
) -> None:
    """Require the stored picture record of every call to hold exactly what the receipt says.

    The receipt dictates the name of the file that is read, never its content: the record of other
    hashes or another call stays a mismatch under any name.
    """

    for index in range(1, len(receipt.calls) + 1):
        expected = _call_picture_record(receipt, index)
        if expected is None:
            raise AuditReceiptError("audit call names no pictures")
        stored = directory / audit_picture_record_name(hashlib.sha256(expected).hexdigest())
        if (
            stored.is_symlink()
            or paths.resolve(stored, approved_directories={"runs"}, require_exists=True) != stored
        ):
            raise AuditReceiptError("audit picture record is outside the reviewed run")
        with stored.open("rb") as stream:
            if read_at_most(stream, len(expected) + 1) != expected:
                raise AuditReceiptError("audit picture record does not prove the receipt")


def verify_audit_receipt(
    paths: ProjectPaths,
    receipt: object,
    output_dir: str,
    *,
    expected: ConfiguredAuditIdentity,
    replan_route: int = 0,
    region_attempt: int | None = None,
) -> AuditReceiptView:
    """Verify the receipt against the configured audit identity and re-read every stored reply
    and, for a cloud audit, the picture record of every call.

    ``replan_route`` and ``region_attempt`` select the namespace directory under ``vlm`` that
    the caller's evidence lives in (decision 287a and B4b); with neither, the first audit's.
    An intact cloud receipt of the older form is a ``HistoricalAuditReceiptError``.
    """

    if receipt is None:
        raise AuditReceiptError("a validated live audit receipt is unavailable")
    if type(receipt) is AuditExecutionReceiptV2 and receipt.provider_id == PROVIDER_OPENAI:
        try:
            receipt = AuditExecutionReceiptV2.model_validate(receipt.model_dump(mode="python"))
        except ValueError as error:
            raise AuditReceiptError("OpenAI audit source binding is invalid") from error
    view = audit_receipt_view(receipt)
    if (
        view.provider_id != expected.provider_id
        or view.evidence_source != expected.evidence_source
        or AUDIT_EVIDENCE_SOURCES.get(view.provider_id) != view.evidence_source
        or view.model_id != expected.model_id
    ):
        raise AuditReceiptError("a validated live audit receipt is unavailable")
    if (
        type(replan_route) is not int
        or replan_route < 0
        or (region_attempt is not None and (replan_route != 0 or type(region_attempt) is not int))
        or (region_attempt is not None and region_attempt < 1)
    ):
        raise AuditReceiptError("audit artifact is outside the reviewed run")
    if view.provider_id == PROVIDER_OPENAI and (replan_route != 0 or region_attempt is not None):
        raise AuditReceiptError("OpenAI audit cannot bind replan evidence")
    try:
        run_path = paths.resolve(output_dir, approved_directories={"runs"}, require_exists=True)
        directory = run_path / "vlm"
        if replan_route > 0:
            directory = directory / f"replan-{replan_route:02d}"
        elif region_attempt is not None:
            # Fail closed: only the accepted attempt's own directory, never the first audit's.
            directory = directory / f"replan-region-{region_attempt:02d}"
        if view.protocol is not None and (
            not stage_sequence_valid(
                view.protocol,
                view.stages,
                replan_route=replan_route,
                region_attempt=region_attempt,
            )
            or any(item != expected.model_id for item in view.answering_models)
        ):
            raise AuditReceiptError("audit call sequence is not one this protocol produces")
        for index, (relative, digest) in enumerate(view.artifacts, start=1):
            artifact = paths.resolve(relative, approved_directories={"runs"}, require_exists=True)
            if artifact.parent != directory or artifact.is_symlink():
                raise AuditReceiptError("audit artifact is outside the reviewed run")
            if view.protocol is not None and artifact.name != audit_artifact_name(
                view.stages[index - 1], index, digest
            ):
                raise AuditReceiptError("audit artifact does not bind its call")
            with artifact.open("rb") as stream:
                raw = read_at_most(stream, expected.max_response_bytes + 1)
            if (
                not raw
                or len(raw) > expected.max_response_bytes
                or hashlib.sha256(raw).hexdigest() != digest
            ):
                raise AuditReceiptError("audit artifact hash or size changed")
        # After the replies, so "historical" always means: intact, but of the older form.
        require_picture_evidence(view)
        if type(receipt) is AuditExecutionReceiptV2:
            _verify_picture_records(paths, receipt, directory)
    except AuditReceiptError:
        raise
    except (OSError, ValueError) as error:
        raise AuditReceiptError("audit artifact is unavailable") from error
    return view
