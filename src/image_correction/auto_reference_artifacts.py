"""Durable automatic-reference replies and reference-image retention (R3-A3 T9, T11).

T9: every received Qwen reply of the automatic reference path (the planning audit, the
placement call of a synthesized ADD edit, and the delivered-candidate identity
judgement) is stored as one job artifact of kind ``auto_reference_reply`` before the
evidence that names its digest. The artifact is canonical JSON naming the stage, the
digest the client computed over the UTF-8 reply text, and that exact text.
``verify_stored_replies`` proves that every digest the evidence names has its reply
stored with the same job, so a digest never stands without its reply.

T11 (decision 161e): the automatic reference image bytes of a job are purged when the
job ends, or when the bundle's rights expire or are revoked, whichever comes first.
Decision 190c keeps a synthesized F4 parent's images while its bounded proposal or
claimed child is active; expiry, rejection, child termination or any rights purge
ends that lifetime. Child requests carry parent locators, never copied image bytes. The
store primitive (``CorrectionJobStore.purge_auto_reference_images``) keeps the bundle
bytes (record ids and rights metadata), every image artifact row (digest, size and
media type) and every evidence digest, and refuses a new automatic image afterwards.
This module adds the expiry and revocation sweeps over the stored bundles. Every purge
failure is logged at error level and raised, never swallowed; the job then stays a
sweep target until a purge completes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast

from image_correction.audit_receipt import STORED_REPLY_PREFIX, AuditReceiptView
from image_correction.auto_reference_client import AutoReferenceClientError, parse_stored_bundle
from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    KIND_NEGATION,
    JudgeExecutionReceipt,
)
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferencePurgeResult,
    CorrectionArtifactKind,
    CorrectionJobStore,
    CorrectionJobStoreError,
)
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
)
from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID, AutoReferenceBundle

_LOGGER = logging.getLogger(__name__)

# Protocol-bound: the stored reply record version, its media type and its stages.
AUTO_REFERENCE_REPLY_VERSION = "auto-reference-reply-v1"
AUTO_REFERENCE_REPLY_MEDIA_TYPE = "application/json"
# ``negation_judgement``: the option-4 VLM negation reply (R3-ADD-OPTIONS); ``merged_vlm``: the
# merged step reply (R3-MERGED-VLM); ``requirement_split_span``: a C11 e3 split reply (the
# ``mixed_span_repair`` evidence names its digest).
ReplyStage = Literal[
    "reference_audit",
    "reference_identity",
    "placement",
    "negation_judgement",
    "merged_vlm",
    "requirement_split_span",
]
_REPLY_STAGES: frozenset[str] = frozenset(
    {
        "reference_audit",
        "reference_identity",
        "placement",
        "negation_judgement",
        "merged_vlm",
        "requirement_split_span",
    }
)
_REPLY_KEYS = frozenset({"schema_version", "stage", "sha256", "content"})
# Protocol-bound: the call record (Codex delta A). The pipeline writes, with the reply, the
# SHA-256 of the exact request bytes it sent and (split calls) the ledger requirement the call
# split, so the replay binds a reply to its request and parent without trusting the evidence or
# the model's echo. A record without them keeps the v1 bytes exactly.
AUTO_REFERENCE_CALL_REPLY_VERSION = "auto-reference-reply-v2"
_CALL_REPLY_KEYS = _REPLY_KEYS | {"request_sha256", "owner"}
# Protocol-bound: a cloud placement reply also names the proof of the pictures its call saw
# (``audit_receipt.audit_picture_proof``), so its receipt has a witness outside itself.
AUTO_REFERENCE_PICTURE_REPLY_VERSION = "auto-reference-reply-v3"
_PICTURE_REPLY_KEYS = _REPLY_KEYS | {"picture_proof"}
# Protocol-bound: hosted judge replies carry the receipt binding independently of split replay.
AUTO_REFERENCE_HOSTED_REPLY_VERSION = "auto-reference-reply-v4"
_HOSTED_REPLY_KEYS = _REPLY_KEYS | {"request_sha256", "receipt_sha256"}
_JUDGE_REPLY_STAGES = frozenset({KIND_AUDIT, KIND_NEGATION})
_SPLIT_STAGE = "requirement_split_span"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# The ``RegistryId`` grammar (contracts): an owner is a ledger requirement id.
_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


class StoredReplyError(ValueError):
    """A stored reply record is malformed or does not prove its digest."""


@dataclass(frozen=True, slots=True)
class StoredReply:
    """One received reply: its stage, the client digest and the exact UTF-8 text.

    A call record (v2) also names ``request_sha256``, the digest of the request bytes sent, and
    for a split call its ``owner`` (the split ledger requirement); a split record has both, a
    re-judge record only its request. A cloud placement record (v3) names the ``picture_proof``
    of its call instead. A hosted judge record (v4) names the reviewed wire receipt digest in
    ``receipt_sha256``, and a hosted re-judge its request as well.
    """

    stage: ReplyStage
    sha256: str
    content: str
    request_sha256: str | None = None
    owner: str | None = None
    picture_proof: str | None = None
    receipt_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.picture_proof is not None and (
            not isinstance(self.picture_proof, str)
            or _SHA256.fullmatch(self.picture_proof) is None
            or self.stage != "placement"
            or self.request_sha256 is not None
        ):
            raise StoredReplyError("stored reply picture proof is invalid")
        if not isinstance(self.stage, str) or self.stage not in _REPLY_STAGES:
            raise StoredReplyError("stored reply stage is invalid")
        if not isinstance(self.sha256, str) or _SHA256.fullmatch(self.sha256) is None:
            raise StoredReplyError("stored reply digest is invalid")
        if self.request_sha256 is not None and (
            not isinstance(self.request_sha256, str)
            or _SHA256.fullmatch(self.request_sha256) is None
        ):
            raise StoredReplyError("stored reply request digest is invalid")
        if self.receipt_sha256 is not None and (
            self.stage not in _JUDGE_REPLY_STAGES
            or not _digest_or_none(self.receipt_sha256)
            or (self.stage == KIND_AUDIT and self.request_sha256 is not None)
        ):
            raise StoredReplyError("stored reply judge receipt digest is invalid")
        if self.owner is not None and (
            not isinstance(self.owner, str) or _OWNER.fullmatch(self.owner) is None
        ):
            raise StoredReplyError("stored reply owner is invalid")
        if self.owner is not None and (self.stage != _SPLIT_STAGE or self.request_sha256 is None):
            raise StoredReplyError("only a split call record names its owner")
        if self.stage == _SPLIT_STAGE and (self.request_sha256 is None) != (self.owner is None):
            raise StoredReplyError("a split call record names its request and its owner")
        if not isinstance(self.content, str):
            raise StoredReplyError("stored reply content must be text")
        try:
            encoded = self.content.encode("utf-8")
        except UnicodeEncodeError as error:
            raise StoredReplyError("stored reply content is not UTF-8 text") from error
        if hashlib.sha256(encoded).hexdigest() != self.sha256:
            raise StoredReplyError("stored reply digest does not match its content")

    def __repr__(self) -> str:
        return f"StoredReply(stage={self.stage!r}, sha256={self.sha256!r}, content=<redacted>)"

    def encode(self) -> bytes:
        """Canonical record bytes; equal records give equal (content-addressed) artifacts."""

        record: dict[str, Any] = {
            "schema_version": AUTO_REFERENCE_REPLY_VERSION,
            "stage": self.stage,
            "sha256": self.sha256,
            "content": self.content,
        }
        if self.receipt_sha256 is not None:
            record.update(
                schema_version=AUTO_REFERENCE_HOSTED_REPLY_VERSION,
                request_sha256=self.request_sha256,
                receipt_sha256=self.receipt_sha256,
            )
        elif self.request_sha256 is not None:
            record.update(
                schema_version=AUTO_REFERENCE_CALL_REPLY_VERSION,
                request_sha256=self.request_sha256,
                owner=self.owner,
            )
        if self.picture_proof is not None:
            record.update(
                schema_version=AUTO_REFERENCE_PICTURE_REPLY_VERSION,
                picture_proof=self.picture_proof,
            )
        return _canonical(record)


# Protocol-bound: the call record (Codex delta 2). One per disputed requirement of a split repair
# (also one never called) and one per re-judge, written by the pipeline with the replies. It
# names what happened to the call, so the replay rebuilds which calls exist, their order and
# their outcome from these records, never from the evidence.
AUTO_REFERENCE_CALL_VERSION = "auto-reference-call-v1"
CallKind = Literal["split", "rejudge"]
_CALL_KINDS = frozenset({"split", "rejudge"})
_CALL_KEYS = frozenset(
    {
        "schema_version",
        "kind",
        "ledger_sha256",
        "owner",
        "call",
        "request_sha256",
        "reply_sha256",
        "provider_id",
        "model_id",
        "code",
    }
)
# Protocol-bound grammar of a closed outcome code (the replay checks the closed set itself).
_CODE = re.compile(r"^split_[a-z_]{1,64}\Z")


def _digest_or_none(value: object) -> bool:
    return value is None or (isinstance(value, str) and _SHA256.fullmatch(value) is not None)


def _text_or_none(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or not value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class AutoReferenceCallRecord:
    """What happened to one call: sent or not, its request and reply digests, who answered.

    ``call`` is the call's number among the sent calls of its kind (``None``: nothing was
    sent); ``reply_sha256`` names the stored reply (``None``: no reply was kept);
    ``provider_id`` and ``model_id`` are the identity the reply named (split calls);
    ``code`` is the closed ``split_*`` outcome of the call (``None``: bound / answered).
    """

    kind: CallKind
    ledger_sha256: str
    owner: str | None
    call: int | None
    request_sha256: str | None
    reply_sha256: str | None
    provider_id: str | None
    model_id: str | None
    code: str | None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or self.kind not in _CALL_KINDS:
            raise StoredReplyError("call record kind is invalid")
        if not isinstance(self.ledger_sha256, str) or _SHA256.fullmatch(self.ledger_sha256) is None:
            raise StoredReplyError("call record ledger digest is invalid")
        if not _digest_or_none(self.request_sha256) or not _digest_or_none(self.reply_sha256):
            raise StoredReplyError("call record digest is invalid")
        # Shape only (an int, never a bool, not negative): the call number is issued by the stage
        # within the profile's ``mixed_span_repair_max_calls`` and replay checks that the numbers
        # run in sending order, so no source ceiling bounds it here (decision 731).
        if self.call is not None and (type(self.call) is not int or self.call < 0):
            raise StoredReplyError("call record number is invalid")
        if (self.call is None) != (self.request_sha256 is None):
            raise StoredReplyError("a call record numbers exactly a sent call")
        if self.reply_sha256 is not None and self.request_sha256 is None:
            raise StoredReplyError("a call record reply answers a sent request")
        if self.code is not None and (
            not isinstance(self.code, str) or _CODE.fullmatch(self.code) is None
        ):
            raise StoredReplyError("call record code is invalid")
        if not _text_or_none(self.provider_id) or not _text_or_none(self.model_id):
            raise StoredReplyError("call record identity is invalid")
        if self.kind == "split":
            if not isinstance(self.owner, str) or _OWNER.fullmatch(self.owner) is None:
                raise StoredReplyError("a split call record names its requirement")
            named = (self.provider_id is not None, self.model_id is not None)
            if named != (self.reply_sha256 is not None,) * 2:
                raise StoredReplyError("a split call record names the identity of its reply")
        else:
            if self.owner is not None or self.provider_id is not None:
                raise StoredReplyError("a re-judge call record names no requirement or provider")
            # Round 4 (F1): the model is named exactly when a reply was kept, and the one
            # re-judge call of a repair is call 0.
            if (self.model_id is None) != (self.reply_sha256 is None):
                raise StoredReplyError("a re-judge call record names a model exactly with a reply")
            if self.call not in (None, 0):
                raise StoredReplyError("a repair sends one re-judge call")

    def __repr__(self) -> str:
        return (
            f"AutoReferenceCallRecord(kind={self.kind!r}, owner={self.owner!r}, "
            f"call={self.call!r}, code={self.code!r})"
        )

    def encode(self) -> bytes:
        """Canonical record bytes (every key present; ``null`` where absent)."""

        return _canonical(
            {
                "schema_version": AUTO_REFERENCE_CALL_VERSION,
                "kind": self.kind,
                "ledger_sha256": self.ledger_sha256,
                "owner": self.owner,
                "call": self.call,
                "request_sha256": self.request_sha256,
                "reply_sha256": self.reply_sha256,
                "provider_id": self.provider_id,
                "model_id": self.model_id,
                "code": self.code,
            }
        )


AutoReferenceRecord = StoredReply | AutoReferenceCallRecord


def call_records_digest(records: Iterable[AutoReferenceCallRecord]) -> str:
    """The digest of a set of call records, independent of storage order (C11 round 4).

    SHA-256 over the sorted SHA-256 hex digests of each record's canonical bytes, one per line,
    so a record changed, added, removed or duplicated changes it.
    """

    lines = sorted(hashlib.sha256(item.encode()).hexdigest() for item in records)
    return hashlib.sha256("\n".join(lines).encode("ascii")).hexdigest()


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def decode_reply(data: bytes) -> StoredReply:
    """Strictly decode one stored reply; anything but its canonical form is refused."""

    record = decode_record(data)
    if not isinstance(record, StoredReply):
        raise StoredReplyError("stored reply version is unsupported")
    return record


def decode_record(data: bytes) -> AutoReferenceRecord:
    """Strictly decode one stored reply or call record; anything but its canonical form is
    refused."""

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise StoredReplyError("stored reply repeats a key")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise StoredReplyError("stored reply holds a non-finite constant")

    if type(data) is not bytes:
        raise StoredReplyError("stored reply bytes are invalid")
    try:
        payload = loads_bounded(
            data.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, JsonDepthError, JsonEncodingError) as error:
        raise StoredReplyError("stored reply is not JSON") from error
    if not isinstance(payload, dict):
        raise StoredReplyError("stored reply fields are invalid")
    version = payload.get("schema_version")
    if version == AUTO_REFERENCE_CALL_VERSION:
        if set(payload) != _CALL_KEYS:
            raise StoredReplyError("call record fields are invalid")
        call = AutoReferenceCallRecord(
            kind=payload["kind"],
            ledger_sha256=payload["ledger_sha256"],
            owner=payload["owner"],
            call=payload["call"],
            request_sha256=payload["request_sha256"],
            reply_sha256=payload["reply_sha256"],
            provider_id=payload["provider_id"],
            model_id=payload["model_id"],
            code=payload["code"],
        )
        if call.encode() != data:
            raise StoredReplyError("call record is not canonical")
        return call
    if version == AUTO_REFERENCE_REPLY_VERSION:
        keys = _REPLY_KEYS
    elif version == AUTO_REFERENCE_CALL_REPLY_VERSION:
        keys = _CALL_REPLY_KEYS
    elif version == AUTO_REFERENCE_PICTURE_REPLY_VERSION:
        keys = _PICTURE_REPLY_KEYS
    elif version == AUTO_REFERENCE_HOSTED_REPLY_VERSION:
        keys = _HOSTED_REPLY_KEYS
    else:
        raise StoredReplyError("stored reply version is unsupported")
    if set(payload) != keys:
        raise StoredReplyError("stored reply fields are invalid")
    if version == AUTO_REFERENCE_CALL_REPLY_VERSION and payload["request_sha256"] is None:
        raise StoredReplyError("a call record names its request digest")
    reply = StoredReply(
        stage=cast(ReplyStage, payload["stage"]),
        sha256=payload["sha256"],
        content=payload["content"],
        request_sha256=payload.get("request_sha256"),
        owner=payload.get("owner"),
        picture_proof=payload.get("picture_proof"),
        receipt_sha256=payload.get("receipt_sha256"),
    )
    if reply.encode() != data:
        raise StoredReplyError("stored reply is not canonical")
    return reply


def store_replies(
    store: CorrectionJobStore, job_id: str, replies: Iterable[AutoReferenceRecord]
) -> None:
    """Store each reply or call record as a content-addressed job artifact; a failure
    propagates."""

    for reply in replies:
        if not isinstance(reply, StoredReply | AutoReferenceCallRecord):
            raise TypeError("only stored reply records are persisted")
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.AUTO_REFERENCE_REPLY,
            AUTO_REFERENCE_REPLY_MEDIA_TYPE,
            reply.encode(),
        )


def stored_records(store: CorrectionJobStore, job_id: str) -> tuple[AutoReferenceRecord, ...]:
    """Read and strictly decode every stored reply and call record of one job."""

    records: list[AutoReferenceRecord] = []
    for record in store.artifacts_for_job(job_id):
        if record.kind is not CorrectionArtifactKind.AUTO_REFERENCE_REPLY:
            continue
        if record.media_type != AUTO_REFERENCE_REPLY_MEDIA_TYPE or record.job_id != job_id:
            raise StoredReplyError("stored reply metadata changed")
        records.append(decode_record(store.read_artifact(record.artifact_id)))
    return tuple(records)


def stored_replies(store: CorrectionJobStore, job_id: str) -> tuple[StoredReply, ...]:
    """Read and strictly decode every stored reply of one job (call records are skipped)."""

    return tuple(item for item in stored_records(store, job_id) if isinstance(item, StoredReply))


def verify_stored_replies(
    store: CorrectionJobStore,
    job_id: str,
    expected: Mapping[ReplyStage, Sequence[str]],
) -> None:
    """Require a stored reply of the named stage for every digest the evidence names."""

    present = {(item.stage, item.sha256) for item in stored_replies(store, job_id)}
    for stage, digests in expected.items():
        if stage not in _REPLY_STAGES:
            raise StoredReplyError("expected reply stage is invalid")
        for digest in digests:
            if (stage, digest) not in present:
                raise StoredReplyError("an evidence reply digest has no stored reply")


def verify_placement_pictures(
    store: CorrectionJobStore, job_id: str, receipt: AuditReceiptView
) -> None:
    """Require the stored reply of every cloud placement call to prove the call's pictures.

    The proof is recomputed from the receipt, so replaced or removed hashes find no stored reply.
    A local receipt has no cloud pictures. A receipt of run files is checked by
    ``verify_audit_receipt``.
    """

    if receipt.protocol is None or not all(
        path.startswith(STORED_REPLY_PREFIX) for path, _ in receipt.artifacts
    ):
        return
    present = {
        (item.sha256, item.picture_proof)
        for item in stored_replies(store, job_id)
        if item.stage == "placement"
    }
    for (_, digest), proof in zip(receipt.artifacts, receipt.picture_proofs, strict=True):
        if proof is None or (digest, proof) not in present:
            raise StoredReplyError("a stored placement reply does not prove its pictures")


def judge_reply_binding(receipt: JudgeExecutionReceipt) -> str:
    """Bind the job, prompt, ledger, model, and ordered wire and media identities."""
    return hashlib.sha256(_canonical(receipt.model_dump(mode="json"))).hexdigest()


def verify_stored_judge_replies(
    store: CorrectionJobStore, job_id: str, receipt: JudgeExecutionReceipt | None
) -> None:
    """Re-admit hosted judge replies only with their independently stored receipt bindings."""
    if receipt is not None and receipt.request_id != job_id:
        raise StoredReplyError("the judge receipt belongs to another job")
    expected = set()
    if receipt is not None:
        binding = judge_reply_binding(receipt)
        expected = {
            (call.kind, call.response_sha256, binding)
            for call in receipt.calls
            if call.wire_sha256 is not None and call.response_sha256 is not None
        }
    observed = {
        (reply.stage, reply.sha256, reply.receipt_sha256)
        for reply in stored_replies(store, job_id)
        if reply.receipt_sha256 is not None
    }
    if expected != observed:
        raise StoredReplyError("a stored judge reply has a different request binding")


def purge_and_report(
    store: CorrectionJobStore, job_id: str, *, reason: str
) -> AutoReferencePurgeResult:
    """Purge one job's automatic images; log any failure at error level and re-raise."""

    try:
        return store.purge_auto_reference_images(job_id, reason=reason)
    except CorrectionJobStoreError as error:
        _LOGGER.error(
            "auto_reference_purge_incomplete",
            extra={
                "job_id": job_id,
                "purge_reason": reason,
                "error_type": type(error).__name__,
            },
        )
        raise


def bundle_belongs_to_job(
    store: CorrectionJobStore, job_id: str, bundle: AutoReferenceBundle
) -> bool:
    """Whether a stored bundle is this job's own freeze, or its generation's.

    A generation freezes its bundle under its own job id and hands it to the correction of its
    picture, whose reserved id the HTTP entry refuses. Only the one stored request of that
    correction, naming the generation and the exact bundle, admits it. Any doubt is False.
    """

    if bundle.job_id == job_id:
        return True
    from image_correction.planning_dispatch import GENERATION_JOB_METADATA_KEY, is_generation_leg

    if bundle.owner_principal != GENERATION_PRINCIPAL_ID:
        return False
    records = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.REQUEST
    ]
    if len(records) != 1:
        return False
    try:
        request = loads_bounded(
            store.read_artifact(records[0].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (CorrectionJobStoreError, ValueError):
        return False
    metadata = request.get("upstream_metadata") if isinstance(request, dict) else None
    return (
        isinstance(metadata, dict)
        and is_generation_leg(job_id, metadata)
        and metadata[GENERATION_JOB_METADATA_KEY] == bundle.job_id
        and metadata.get("bundle_id") == bundle.bundle_id
        and metadata.get("bundle_sha256") == bundle.bundle_sha256
    )


def stored_bundle(store: CorrectionJobStore, job_id: str) -> AutoReferenceBundle:
    """The job's one stored automatic bundle, rechecked; any doubt raises ValueError."""

    records = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
    ]
    if len(records) != 1 or records[0].media_type != "application/json":
        raise ValueError("stored automatic bundle is missing or ambiguous")
    try:
        bundle = parse_stored_bundle(store.read_artifact(records[0].artifact_id))
    except (AutoReferenceClientError, CorrectionJobStoreError) as error:
        raise ValueError("stored automatic bundle is unreadable") from error
    if not bundle_belongs_to_job(store, job_id, bundle):
        raise ValueError("stored automatic bundle belongs to another job")
    return bundle


@dataclass(frozen=True, slots=True)
class RevokedReferences:
    """Knowledge records whose rights were revoked or withdrawn (T11).

    Any match by record id, rights policy id or blob digest purges the job's images.
    """

    record_ids: frozenset[str] = frozenset()
    rights_policy_ids: frozenset[str] = frozenset()
    blob_ids: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for values in (self.record_ids, self.rights_policy_ids, self.blob_ids):
            if not isinstance(values, frozenset) or not all(
                isinstance(item, str) and item for item in values
            ):
                raise ValueError("revoked reference identities must be non-empty strings")
        if not (self.record_ids or self.rights_policy_ids or self.blob_ids):
            raise ValueError("a revocation names at least one identity")

    def matches(self, bundle: AutoReferenceBundle) -> bool:
        return any(
            entry.record_id in self.record_ids
            or entry.rights.policy_id in self.rights_policy_ids
            or entry.blob.blob_id in self.blob_ids
            for keyword in bundle.keywords
            for entry in keyword.entries
        )


def sweep_auto_reference_retention(
    store: CorrectionJobStore, *, now: datetime
) -> tuple[AutoReferencePurgeResult, ...]:
    """Purge every unpurged job that ended, whose rights expired, or that cannot prove them.

    Runs at service recovery and on operator request; a job whose stored bundle cannot be
    read is purged as ``rights_unverifiable`` (fail closed). Every target is attempted;
    if any purge failed, the first failure is raised after the rest ran.
    """

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("retention sweep time must be timezone-aware")
    results: list[AutoReferencePurgeResult] = []
    failure: CorrectionJobStoreError | None = None
    for job_id in _purge_targets(store):
        job = store.get_job(job_id)
        if job is None:
            continue
        reason = store.pending_auto_reference_purge_reason(job_id)
        if reason is not None:
            # D is already known: even a later inspection failure cannot undo it.
            try:
                with store._revoked_auto_reference_drain():
                    results.append(purge_and_report(store, job_id, reason=reason))
            except CorrectionJobStoreError as error:
                failure = failure or error
            continue
        if job.state.is_terminal and not store.retain_placement_parent_references(job_id, now=now):
            reason = "job_ended"
        else:
            try:
                bundle = stored_bundle(store, job_id)
            except ValueError:
                reason = "rights_unverifiable"
            else:
                reason = "rights_expired" if bundle.expires_at <= now else None
        if reason is None:
            continue
        try:
            results.append(purge_and_report(store, job_id, reason=reason))
        except CorrectionJobStoreError as error:
            failure = failure or error
    if failure is not None:
        raise failure
    return tuple(results)


def purge_revoked_references(
    store: CorrectionJobStore, revoked: RevokedReferences
) -> tuple[AutoReferencePurgeResult, ...]:
    """Purge every unpurged job whose stored bundle names a revoked record (T11).

    The entry point a knowledge revocation notice or an operator calls; the correction
    service has no revocation feed of its own (limit L8). A bundle that cannot be read
    cannot prove it is unaffected and is purged as ``rights_unverifiable``.
    """

    if not isinstance(revoked, RevokedReferences):
        raise TypeError("revocation identities are invalid")
    results: list[AutoReferencePurgeResult] = []
    failure: CorrectionJobStoreError | None = None
    for job_id in _purge_targets(store, include_retained_outputs=True):
        try:
            bundle = stored_bundle(store, job_id)
        except ValueError:
            reason: str | None = "rights_unverifiable"
        else:
            reason = "rights_revoked" if revoked.matches(bundle) else None
        if reason is None:
            continue
        try:
            results.append(purge_and_report(store, job_id, reason=reason))
        except CorrectionJobStoreError as error:
            failure = failure or error
    if failure is not None:
        raise failure
    return tuple(results)


def _purge_targets(
    store: CorrectionJobStore, *, include_retained_outputs: bool = False
) -> Iterator[str]:
    cursor = ""
    while page := store.auto_reference_purge_targets(
        after_job_id=cursor, include_retained_outputs=include_retained_outputs
    ):
        yield from page
        cursor = page[-1]


__all__ = [
    "AUTO_REFERENCE_CALL_REPLY_VERSION",
    "AUTO_REFERENCE_CALL_VERSION",
    "AUTO_REFERENCE_PICTURE_REPLY_VERSION",
    "AUTO_REFERENCE_REPLY_MEDIA_TYPE",
    "AUTO_REFERENCE_REPLY_VERSION",
    "AutoReferenceCallRecord",
    "AutoReferencePurgeError",
    "AutoReferenceRecord",
    "CallKind",
    "ReplyStage",
    "RevokedReferences",
    "StoredReply",
    "StoredReplyError",
    "bundle_belongs_to_job",
    "decode_record",
    "decode_reply",
    "purge_and_report",
    "purge_revoked_references",
    "store_replies",
    "stored_bundle",
    "stored_records",
    "stored_replies",
    "sweep_auto_reference_retention",
    "verify_placement_pictures",
    "verify_stored_replies",
]
