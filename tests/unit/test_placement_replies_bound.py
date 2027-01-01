"""A human placement proposal binds every call of its audit receipt (decision 555; R-261).

``placement_replies_bound`` compares a receipt view with the proposal's stored placement replies:
a local (v1) receipt binds the last reply, a cloud (v2) receipt binds the whole call sequence.
"""

from __future__ import annotations

import pytest

from image_correction.audit_receipt import AuditReceiptView, PictureEvidence
from image_correction.reviewed_placement import placement_replies_bound

MODEL = "cloud-model"
STAGES = ("observations", "edit_proposals", "placement", "placement")
DIGESTS = tuple(f"{letter}" * 64 for letter in "abcd")
PLACED = DIGESTS[2:]


def view(
    *,
    stages: tuple[str, ...] = STAGES,
    digests: tuple[str, ...] = DIGESTS,
    answering: tuple[str, ...] | None = None,
    protocol: str | None = "observation_first_v1",
    model: str = MODEL,
    pictures: PictureEvidence | None = "bound",
) -> AuditReceiptView:
    return AuditReceiptView(
        provider_id="claude",
        evidence_source="claude_live",
        request_id="job-1",
        source_sha256="1" * 64,
        original_prompt_sha256="2" * 64,
        plan_sha256="3" * 64,
        model_id=model,
        artifacts=tuple((f"vlm/{number}.txt", digest) for number, digest in enumerate(digests)),
        protocol=protocol,
        stages=stages if protocol is not None else (),
        answering_models=(answering if answering is not None else (model,) * len(stages))
        if protocol is not None
        else (),
        picture_evidence=pictures if protocol is not None else None,
    )


def test_a_receipt_whose_placement_calls_are_the_stored_replies_is_bound() -> None:
    assert placement_replies_bound(view(), PLACED)


@pytest.mark.parametrize("pictures", ["historical", "mismatched", None])
def test_a_cloud_receipt_without_proven_pictures_is_refused(
    pictures: PictureEvidence | None,
) -> None:
    assert not placement_replies_bound(view(pictures=pictures), PLACED)


@pytest.mark.parametrize(
    "stored",
    [
        PLACED[:1],
        PLACED[1:],
        (PLACED[1], PLACED[0]),
        (*PLACED, "e" * 64),
        (DIGESTS[1], *PLACED),
        (),
    ],
    ids=["dropped-last", "dropped-first", "swapped", "extra", "non-placement-reply", "empty"],
)
def test_a_stored_reply_list_that_differs_from_the_placement_calls_is_refused(
    stored: tuple[str, ...],
) -> None:
    assert not placement_replies_bound(view(), stored)


def test_a_receipt_that_differs_before_its_last_call_is_refused() -> None:
    # The last reply still matches, which is all a v1 comparison would look at.
    dropped = view(stages=("observations", "placement", "placement"), digests=(DIGESTS[0], *PLACED))
    assert not placement_replies_bound(dropped, PLACED)
    swapped = view(digests=(DIGESTS[0], DIGESTS[1], "e" * 64, PLACED[1]))
    assert not placement_replies_bound(swapped, PLACED)
    assert PLACED[1] == swapped.artifacts[-1][1]


@pytest.mark.parametrize(
    "stages",
    [
        ("placement", "placement"),
        ("observations", "placement", "edit_proposals", "placement"),
        ("observations", "edit_proposals", "edit_proposals", "placement"),
        ("full_audit", "placement", "placement"),
        ("unknown", "placement", "placement"),
    ],
)
def test_a_call_sequence_the_protocol_cannot_produce_is_refused(stages: tuple[str, ...]) -> None:
    digests = tuple(f"{number}" * 64 for number in range(len(stages) - 2)) + PLACED
    assert not placement_replies_bound(view(stages=stages, digests=digests), PLACED)


def test_a_call_answered_by_another_model_is_refused() -> None:
    answering = (MODEL, "another-model", MODEL, MODEL)
    assert not placement_replies_bound(view(answering=answering), PLACED)


def test_a_protocol_the_receipt_cannot_name_is_refused() -> None:
    assert not placement_replies_bound(view(protocol="unknown_protocol"), PLACED)


def test_a_local_receipt_binds_the_last_reply_alone() -> None:
    local = view(protocol=None)
    assert placement_replies_bound(local, (DIGESTS[-1],))
    assert placement_replies_bound(local, (DIGESTS[0], DIGESTS[-1]))
    assert not placement_replies_bound(local, (DIGESTS[0],))
    assert not placement_replies_bound(local, ())
