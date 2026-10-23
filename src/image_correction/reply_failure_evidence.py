"""Provider-neutral evidence of an invalid VLM reply for the non-route-A parsers (449-452).

The generation reference verifier and the equivalence check of the edit rewrite keep the reason a
reply was refused as a closed code plus a redacted, bounded excerpt, exactly as route A does: the
redaction, the credential shapes and the record validators are route A's (``route_a_reply_failure``,
``route_a_credential_shape``, ``concept_selection_schema.ReplyFailureRecord``); this leaf adds only
the per-role code sets, the versioned record and the seam that takes a reply from any provider.

The seam is ``(code, text)``. A provider whose reply is in hand when the parser fails (the local
Qwen or an OpenAI-compatible endpoint) passes its own text. A provider whose client discards the
reply (Claude) passes the ``ReplyCapture`` of ``route_a_reply_capture``; ``vouched`` keeps the
captured text only when the wrapper read exactly that text and found no form of the configured key
in it. No parser knows which provider answered. The excerpt cap is a profile value of the role
(``reply_excerpt_bytes``); the record carries it and refuses an excerpt above it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, ClassVar, Final, Literal, Protocol

from pydantic import Field, StrictInt, model_validator

from image_correction.concept_selection_schema import (
    REPLY_PROVIDER_CODES,
    REPLY_UNCLASSIFIED,
    ReplyFailureRecord,
)
from image_correction.route_a_reply_failure import reply_failure_row

# Protocol-bound version of the role record below (a reader refuses any other).
REPLY_FAILURE_RECORD_VERSION: Final = 1

# Protocol-bound: the closed reply-failure code for a reply that held a form of the configured key
# (the same string as ``route_a_reply_capture.CREDENTIAL_IN_REPLY``, pinned equal by a test; this
# leaf does not import the Claude client).
CREDENTIAL_IN_REPLY: Final = "credential_in_reply"

# Protocol-bound: the defects of the JSON text itself, named by ``read_strict_reply`` for every
# strict parser. Route A's ``REPLY_PARSER_CODES`` starts with the same six (pinned by a test).
GENERIC_PARSER_CODES: Final = (
    "reply_too_large",
    "not_json",
    "json_too_deep",
    "duplicate_key",
    "non_finite_number",
    "not_object",
)

# Protocol-bound: the part of a verifier reply that broke its schema.
REFERENCE_SCHEMA_FIELDS: Final = (
    "verdicts",
    "entry",
    "reference_id",
    "verdict",
    "reason",
    "coverage",
)
REFERENCE_VERIFY_FAILURE_CODES: Final = (
    *GENERIC_PARSER_CODES,
    *(f"schema_violation:{name}" for name in REFERENCE_SCHEMA_FIELDS),
    *REPLY_PROVIDER_CODES,
    REPLY_UNCLASSIFIED,
)

# Protocol-bound: the part of an equivalence reply that broke its contract (the codes of
# ``merged_vlm_equivalence.EquivalenceReplyCode`` after the generic JSON defects).
EQUIVALENCE_CONTRACT_CODES: Final = (
    "reply_keys",
    "contract_version",
    "pairs_shape",
    "pair_keys",
    "pair_reason",
    "pair_verdict",
    "pair_ids",
)
EQUIVALENCE_FAILURE_CODES: Final = (
    *GENERIC_PARSER_CODES,
    *EQUIVALENCE_CONTRACT_CODES,
    *REPLY_PROVIDER_CODES,
    REPLY_UNCLASSIFIED,
)


class ObservedReply(Protocol):
    """What a capturing client wrapper saw of one call (``route_a_reply_capture.ReplyCapture``)."""

    code: str | None
    text: str | None


def vouched(
    code: str | None, text: str | None, capture: ObservedReply | None
) -> tuple[str | None, str | None]:
    """``(code, text)`` after the capture has had its say.

    No capture: the provider's reply is in hand and stays as given. With a capture, a reply that
    held the configured key leaves no text and takes the credential code; a reply the parser never
    saw (the client discarded it) is the captured one, with the wrapper's cause when the parser
    named none; a text the wrapper did not read verbatim is dropped.
    """

    if capture is None:
        return code, text
    if capture.code == CREDENTIAL_IN_REPLY:
        return CREDENTIAL_IN_REPLY, None
    if text is None:
        text = capture.text
    elif text != capture.text:
        text = None
    return (capture.code if code is None else code), text


class RoleReplyFailure(ReplyFailureRecord):
    """Why one reply of a role was refused: route A's failure record plus a schema version and the
    profile cap it was cut at. Use a role subclass, which fixes the closed code set."""

    schema_version: Literal[1] = REPLY_FAILURE_RECORD_VERSION
    cap_bytes: Annotated[StrictInt, Field(ge=0)]

    @model_validator(mode="after")
    def validate_cap(self) -> RoleReplyFailure:
        if self.excerpt_bytes > self.cap_bytes:
            raise ValueError("a reply excerpt exceeds its recorded byte cap")
        return self


class ReferenceVerifyReplyFailure(RoleReplyFailure):
    allowed_codes: ClassVar[tuple[str, ...]] = REFERENCE_VERIFY_FAILURE_CODES


class EquivalenceReplyFailure(RoleReplyFailure):
    allowed_codes: ClassVar[tuple[str, ...]] = EQUIVALENCE_FAILURE_CODES


def role_reply_failure[RoleFailureT: RoleReplyFailure](
    model: type[RoleFailureT],
    code: str | None,
    text: str | None,
    cap_bytes: int,
    forbidden: Iterable[str],
    *,
    capture: ObservedReply | None = None,
) -> RoleFailureT:
    """The failure record of one refused reply: the role's closed code (anything else is
    ``response_unclassified``) and the excerpt, redacted first and cut after, at most
    ``cap_bytes`` (0: code only). ``forbidden`` are the sent texts a reply must not echo."""

    code, text = vouched(code, text, capture)
    row = reply_failure_row(code, text, cap_bytes, forbidden, model.allowed_codes)
    return model.model_validate(
        {**row, "schema_version": REPLY_FAILURE_RECORD_VERSION, "cap_bytes": cap_bytes}
    )


__all__ = [
    "CREDENTIAL_IN_REPLY",
    "EQUIVALENCE_CONTRACT_CODES",
    "EQUIVALENCE_FAILURE_CODES",
    "GENERIC_PARSER_CODES",
    "REFERENCE_SCHEMA_FIELDS",
    "REFERENCE_VERIFY_FAILURE_CODES",
    "REPLY_FAILURE_RECORD_VERSION",
    "EquivalenceReplyFailure",
    "ObservedReply",
    "ReferenceVerifyReplyFailure",
    "RoleReplyFailure",
    "role_reply_failure",
    "vouched",
]
