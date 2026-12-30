"""The licence entries of the image a correction job delivers (R-238, decision 512).

A job's top-level ``licence`` list is read back from the stored report of the candidate that
is its current deliverable: the duty-carrying references that candidate's chain sent to the
editor (every pass of a multi-pass or batched chain), once per rights version. A job that
delivers its unedited source, or whose candidate sent no duty-carrying reference, has none.
Anything unreadable raises :class:`LicenceProvenanceError`; the caller says so, it never
reports an empty list for a record it could not read.

A job submitted with a caller ``reference_bundle`` (explicit or reviewed references) cannot be
read this way: the frozen entries carry rights policy ids only, and the correction service has
no rights registry to resolve them (the knowledge service owns the terms and is reached only
over its own protocol). Such a job that delivers an edited image therefore raises as well, so
the result says its licence terms could not be read instead of omitting them.
"""

from __future__ import annotations

import hashlib
from typing import Any

from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobStore,
    CorrectionJobStoreError,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.licence_provenance import LicenceProvenanceError, licence_from_summary
from image_correction.reference_bundles import FrozenReferenceBundle

# Protocol-bound: the deliverable roles that carry an edited image (the source role is unedited).
_EDITED_KINDS = frozenset({"raw_candidate", "composite_candidate", "restored_candidate"})


def delivered_licence(
    store: CorrectionJobStore, job_id: str, *, must_deliver: bool = False
) -> list[dict[str, Any]]:
    """The licence entries of the job's current deliverable; empty when it used none.

    ``must_deliver`` is set by a caller that already holds a verified pass: the job then has an
    edited deliverable record, and its absence is unreadable evidence, not "nothing delivered"."""

    try:
        deliverable = store.current_deliverable(job_id)
        if deliverable is None or deliverable.kind not in _EDITED_KINDS:
            if must_deliver:
                raise LicenceProvenanceError("a delivered pass has no stored edited deliverable")
            return []
        _refuse_caller_bundle(store, job_id)
        records = [
            item
            for item in store.candidates_for_job(job_id)
            if item.ordinal == deliverable.candidate_index
        ]
        if len(records) != 1:
            raise LicenceProvenanceError("the delivered candidate has no stored report")
        report = store.read_artifact(records[0].result_artifact_id)
        if hashlib.sha256(report).hexdigest() != records[0].result_sha256:
            raise LicenceProvenanceError("the delivered candidate report hash differs")
        summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
    except (
        CorrectionJobStoreError,
        OSError,
        JsonDepthError,
        TypeError,
        KeyError,
        ValueError,
    ) as error:
        if isinstance(error, LicenceProvenanceError):
            raise
        raise LicenceProvenanceError("the delivered candidate report is unreadable") from error
    if not isinstance(summary, dict):
        raise LicenceProvenanceError("the delivered candidate report is not an object")
    return licence_from_summary(summary)


def _refuse_caller_bundle(store: CorrectionJobStore, job_id: str) -> None:
    """A caller bundle that offered the editor a reference has terms nobody here can read."""

    bundles = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.REFERENCE_BUNDLE
    ]
    if not bundles:
        return
    if len(bundles) != 1:
        raise LicenceProvenanceError("the stored reference bundle is ambiguous")
    document = loads_bounded(
        store.read_artifact(bundles[0].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
    )
    bundle = FrozenReferenceBundle.model_validate(document)
    if bundle.editor_projection:
        raise LicenceProvenanceError("a caller reference bundle carries rights ids, not terms")


__all__ = ["delivered_licence"]
