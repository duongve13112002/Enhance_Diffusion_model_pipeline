"""User-supplied reference images of a reference-guided edit (E1c, user decision 497).

A generation job that edits an ``input_image`` may also carry ``user_references``. They are a
reference class of their own, ``user_supplied``: bound to the whole job (no requirement id, no
rights review, no knowledge-base record), sent to the editor before any automatic reference, and
never silently dropped. The class is not a rights or identity claim; an editor receives them as
plain ``illustration`` payloads.

The generation job declares them in the correction request's ``upstream_metadata`` (so the
durable request digest binds their order, digests and subject nouns) and hands the bytes to the
dispatcher, which stores each as a content-addressed ``user_reference_image`` artifact before
planning starts. Every route attempt rereads them through :func:`read_user_references`, which
refuses (never repairs) a missing, extra, reordered or altered artifact.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol

from image_correction.editor_contracts import (
    MAX_REFERENCE_SUBJECT,
    EditorCapabilities,
    ReferenceSupport,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.references import ReferenceRole

if TYPE_CHECKING:
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionArtifactRecord,
        _ArtifactReader,
    )


class _ArtifactWriter(Protocol):
    def add_artifact(
        self, job_id: str, kind: CorrectionArtifactKind, media_type: str, data: bytes
    ) -> tuple[CorrectionArtifactRecord, bool]: ...


class _HasStore(Protocol):
    @property
    def store(self) -> _ArtifactWriter: ...


# Protocol-bound wire names: the reference class, the two request-metadata keys that declare the
# set, and the closed refusal codes of this seam.
USER_SUPPLIED_CLASS: Final = "user_supplied"
USER_REFERENCE_DIGESTS_KEY: Final = "user_reference_sha256s"
USER_REFERENCE_SUBJECTS_KEY: Final = "user_reference_subjects"
# Protocol-bound consent: an ordered, explicit per-image grant for new cloud visual comparison.
USER_REFERENCE_CLOUD_DIGESTS_KEY: Final = "user_reference_cloud_sha256s"
USER_REFERENCES_UNAVAILABLE: Final = "user_references_unavailable"
USER_REFERENCES_CLOUD_NOT_ALLOWED: Final = "user_references_cloud_not_allowed"
# A multi-pass or batched edit sends the set in every pass (decision 506); when the job's
# reference budget cannot hold the set beside a pass, the chain is refused under this code.
USER_REFERENCES_OVER_REFERENCE_LIMIT: Final = "user_references_over_reference_limit"
# Protocol-bound: a generation-flow job's references already conditioned the generator, so its
# correction may leave them out where the editor cannot take them (labelled, never silent). The
# edit flow declares no mode and so requires them.
USER_REFERENCE_MODE_KEY: Final = "user_reference_mode"
USER_REFERENCE_MODE_OPTIONAL: Final = "optional"
USER_NOT_SENT_NO_REFERENCE_SUPPORT: Final = "editor_takes_no_references"
USER_NOT_SENT_OVER_EDITOR_LIMIT: Final = "over_editor_reference_limit"
USER_NOT_SENT_UNREADABLE: Final = "not_sent_record_unreadable"
_NOT_SENT_REASONS: Final = frozenset(
    {USER_NOT_SENT_NO_REFERENCE_SUPPORT, USER_NOT_SENT_OVER_EDITOR_LIMIT}
)
# Protocol-bound: the role an editor sees (an ``EDITOR_INPUT_ROLES`` member with the neutral
# "use it as an illustration" phrase); the class carries no identity or rights meaning.
USER_REFERENCE_ROLE: Final = ReferenceRole.ILLUSTRATION
USER_REFERENCE_ROLE_DESCRIPTION: Final = "Reference image provided by the user."
# Artifact-bound: the neutral subject noun of a reference whose label is unusable. It equals the
# generation side's roster noun so both stages name the image the same way.
USER_REFERENCE_NEUTRAL_SUBJECT: Final = "reference provided with the request"
# Safety-bound: a user reference id is derived from its digest, never from a client name.
USER_REFERENCE_ID_PREFIX: Final = "user-ref-"
_DIGEST: Final = re.compile(r"[0-9a-f]{64}")
# Safety-bound: a subject is at most MAX_REFERENCE_SUBJECT code points, which JSON escapes to at
# most 12 characters each; 4 more cover its quotes and separator, 2 the brackets. A longer
# subjects string cannot hold only valid subjects, so it is refused before any parse.
_SUBJECT_JSON_CHARACTERS: Final = MAX_REFERENCE_SUBJECT * 12 + 4
# Safety-bound: the disposition record is the two-key document ``sendable_user_references``
# writes (a closed reason code), far below this; a larger stored record reads as unreadable.
MAX_DISPOSITION_BYTES: Final = 1_024
_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})


class UserReferenceError(ValueError):
    """A user-supplied reference set that cannot be used; ``code`` is a fixed reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def user_reference_id(sha256: str) -> str:
    return USER_REFERENCE_ID_PREFIX + sha256[:16]


def is_user_supplied_binding(reference_id: str, role: ReferenceRole, image_sha256: str) -> bool:
    """Whether an editor reference is a user-supplied one: the id is derived from the payload's
    own digest and the role is the class's role, so no other plain payload qualifies."""

    return (
        role is USER_REFERENCE_ROLE
        and _DIGEST.fullmatch(image_sha256) is not None
        and reference_id == user_reference_id(image_sha256)
    )


def _safe_subject(subject: object) -> str:
    if (
        type(subject) is not str
        or not subject.strip()
        or len(subject) > MAX_REFERENCE_SUBJECT
        or any(unicodedata.category(char) == "Cc" for char in subject)
    ):
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    return subject


@dataclass(frozen=True, slots=True)
class UserSuppliedReference:
    """One user reference: its exact bytes, digest, media type and the noun an editor prompt
    names it by."""

    sha256: str
    media_type: str
    subject: str
    data: bytes
    # True: an editor that cannot take it refuses the attempt (edit flow). False: the generator
    # already used it, so the editor may be sent without it, with a recorded reason.
    required: bool = True

    def __post_init__(self) -> None:
        if (
            type(self.data) is not bytes
            or not self.data
            or type(self.sha256) is not str
            or _DIGEST.fullmatch(self.sha256) is None
            or hashlib.sha256(self.data).hexdigest() != self.sha256
            or self.media_type not in _MEDIA_TYPES
        ):
            raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
        _safe_subject(self.subject)

    @property
    def reference_id(self) -> str:
        return user_reference_id(self.sha256)

    @property
    def image_id(self) -> str:
        return self.reference_id + "-image"


def declare_user_references(references: Sequence[UserSuppliedReference]) -> dict[str, str]:
    """The request-metadata entries that bind the set (empty without references, so a request
    with none keeps its bytes and digest)."""

    if not references:
        return {}
    digests = [item.sha256 for item in references]
    if len(set(digests)) != len(digests) or len({item.required for item in references}) != 1:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    declared = {
        USER_REFERENCE_DIGESTS_KEY: ",".join(digests),
        USER_REFERENCE_SUBJECTS_KEY: json.dumps(
            [item.subject for item in references], ensure_ascii=True, separators=(",", ":")
        ),
    }
    if not references[0].required:
        declared[USER_REFERENCE_MODE_KEY] = USER_REFERENCE_MODE_OPTIONAL
    return declared


def _declared_required(metadata: Mapping[str, object]) -> bool:
    mode = metadata.get(USER_REFERENCE_MODE_KEY)
    if mode is None:
        return True
    if mode != USER_REFERENCE_MODE_OPTIONAL or USER_REFERENCE_DIGESTS_KEY not in metadata:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    return False


def declared_user_references(metadata: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    """``(sha256, subject)`` of the set a request declares, in order; empty when it declares none.

    One key without the other, a malformed value or a duplicate digest refuses."""

    digests = metadata.get(USER_REFERENCE_DIGESTS_KEY)
    subjects = metadata.get(USER_REFERENCE_SUBJECTS_KEY)
    if digests is None and subjects is None:
        return ()
    if type(digests) is not str or type(subjects) is not str:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    values = digests.split(",")
    if len(subjects) > len(values) * _SUBJECT_JSON_CHARACTERS + 2:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    try:
        nouns = loads_bounded(subjects, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE) from None
    if (
        not isinstance(nouns, list)
        or len(nouns) != len(values)
        or len(set(values)) != len(values)
        or any(_DIGEST.fullmatch(item) is None for item in values)
    ):
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    return tuple((digest, _safe_subject(noun)) for digest, noun in zip(values, nouns, strict=True))


def user_reference_cloud_allowed(metadata: Mapping[str, object], digests: Sequence[str]) -> bool:
    """Prove a required ordered user roster's explicit cloud comparison grant.

    The caller must separately require the request's cloud policy and the selected role's
    admission. A job-wide cloud opt-in, optional generation samples, or a subset grant cannot
    authorize this comparison.
    """
    declared = declared_user_references(metadata)
    roster = tuple(digests)
    return (
        bool(roster)
        and _declared_required(metadata)
        and roster == tuple(digest for digest, _ in declared)
        and metadata.get(USER_REFERENCE_CLOUD_DIGESTS_KEY) == ",".join(roster)
    )


def read_user_references(
    store: _ArtifactReader,
    job_id: str,
    metadata: Mapping[str, object],
    *,
    max_image_pixels: int,
) -> tuple[UserSuppliedReference, ...]:
    """The job's user references, in declared order, each re-hashed and header-checked.

    The stored artifact set must equal the declared one exactly: a missing, extra, reordered or
    altered member refuses (``user_references_unavailable``); nothing is skipped."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    declared = declared_user_references(metadata)
    required = _declared_required(metadata)
    stored = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.USER_REFERENCE_IMAGE
    ]
    by_digest = {item.sha256: item for item in stored}
    if len(by_digest) != len(stored) or set(by_digest) != {digest for digest, _ in declared}:
        raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
    result: list[UserSuppliedReference] = []
    for digest, subject in declared:
        record = by_digest[digest]
        try:
            data = store.read_artifact(record.artifact_id)
            header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
        except Exception:
            raise UserReferenceError(USER_REFERENCES_UNAVAILABLE) from None
        if header.media_type != record.media_type:
            raise UserReferenceError(USER_REFERENCES_UNAVAILABLE)
        result.append(
            UserSuppliedReference(
                sha256=digest,
                media_type=header.media_type,
                subject=subject,
                data=data,
                required=required,
            )
        )
    return tuple(result)


def unsent_reason(
    references: Sequence[UserSuppliedReference], capabilities: EditorCapabilities
) -> str | None:
    """Why an editor of these capabilities cannot be sent an optional (generation-flow) set, or
    ``None``: the set is empty, required (the support stage then refuses it), or the editor
    takes it. The route-wide limit only; the job's own reference budget still refuses."""

    if not references or any(item.required for item in references):
        return None
    if capabilities.reference_support is ReferenceSupport.NONE:
        return USER_NOT_SENT_NO_REFERENCE_SUPPORT
    if len(references) > capabilities.max_reference_images:
        return USER_NOT_SENT_OVER_EDITOR_LIMIT
    return None


def sendable_user_references(
    registry: _HasStore,
    job_id: str,
    references: Sequence[UserSuppliedReference],
    capabilities: EditorCapabilities,
) -> tuple[UserSuppliedReference, ...]:
    """The references this route attempt sends: all of them, or none when the set is optional and
    the editor cannot take it, in which case the reason is stored on the job (evidence only) so
    the generation record can name it. Required sets pass through unchanged, and the registry's
    store is touched only to record that reason."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    reason = unsent_reason(references, capabilities)
    if reason is None:
        return tuple(references)
    registry.store.add_artifact(
        job_id,
        CorrectionArtifactKind.USER_REFERENCE_DISPOSITION,
        "application/json",
        json.dumps({"sent": False, "reason": reason}, separators=(",", ":")).encode("ascii"),
    )
    return ()


def stored_unsent_reason(store: _ArtifactReader, job_id: str) -> str | None:
    """The reason a route recorded for leaving the job's user references out, if it did; an
    unreadable or unknown record reads as its own reason, never as sent."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    reasons: list[str] = []
    for item in store.artifacts_for_job(job_id):
        if item.kind is not CorrectionArtifactKind.USER_REFERENCE_DISPOSITION:
            continue
        try:
            stored = store.read_artifact(item.artifact_id)
            if len(stored) > MAX_DISPOSITION_BYTES:
                raise ValueError("user reference disposition record is too large")
            document = loads_bounded(stored, max_depth=MAX_STORED_JSON_DEPTH)
            reason = document["reason"]
        except Exception:
            reason = USER_NOT_SENT_UNREADABLE
        known = type(reason) is str and reason in _NOT_SENT_REASONS
        reasons.append(reason if known else USER_NOT_SENT_UNREADABLE)
    return min(reasons) if reasons else None


__all__ = [
    "USER_NOT_SENT_NO_REFERENCE_SUPPORT",
    "USER_NOT_SENT_OVER_EDITOR_LIMIT",
    "USER_NOT_SENT_UNREADABLE",
    "USER_REFERENCES_CLOUD_NOT_ALLOWED",
    "USER_REFERENCES_OVER_REFERENCE_LIMIT",
    "USER_REFERENCES_UNAVAILABLE",
    "USER_REFERENCE_CLOUD_DIGESTS_KEY",
    "USER_REFERENCE_DIGESTS_KEY",
    "USER_REFERENCE_ID_PREFIX",
    "USER_REFERENCE_NEUTRAL_SUBJECT",
    "USER_REFERENCE_ROLE",
    "USER_REFERENCE_ROLE_DESCRIPTION",
    "USER_REFERENCE_SUBJECTS_KEY",
    "USER_SUPPLIED_CLASS",
    "UserReferenceError",
    "UserSuppliedReference",
    "declare_user_references",
    "declared_user_references",
    "is_user_supplied_binding",
    "read_user_references",
    "sendable_user_references",
    "stored_unsent_reason",
    "unsent_reason",
    "user_reference_cloud_allowed",
    "user_reference_id",
]
