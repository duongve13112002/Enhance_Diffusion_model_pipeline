"""The client binding of a cut ``X-Image-Unmet-Requirements`` header (R3-ALWAYS-IMAGE B6, F7).

The header carries the whole-id prefix of the record list that fits ``MAX_HEADER_VALUE_BYTES``
and ``X-Image-Unmet-Truncated`` states the full count; the client accepts exactly the cut the
server rule makes from the record and refuses everything else.
"""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.deliverable_label import (
    HEADER_REASON_CODES,
    HEADER_SHA256,
    HEADER_STATUS,
    HEADER_UNMET_REQUIREMENTS,
    HEADER_UNMET_TRUNCATED,
    LABEL_NOT_MET,
    MAX_HEADER_VALUE_BYTES,
    MAX_UNMET_REQUIREMENTS,
    REASON_UNMET_LIST_TRUNCATED,
    DeliverableLabel,
)
from image_correction.generation_http_client import _label_from_headers, _require_declared
from image_correction.generation_pipeline import GenerationPipelineError

DIGEST = "cd" * 32
ID_BYTES = 128
WHOLE = (MAX_HEADER_VALUE_BYTES + 1) // (ID_BYTES + 1)


def long_id(index: int) -> str:
    return f"{index:03d}".ljust(ID_BYTES, "x")


FULL = tuple(long_id(index) for index in range(WHOLE + 3))
CUT_LABEL = DeliverableLabel(LABEL_NOT_MET, ("why", REASON_UNMET_LIST_TRUNCATED), FULL)
DECLARED: dict[str, Any] = {"sha256": DIGEST, **CUT_LABEL.record()}


def server_headers(label: DeliverableLabel) -> dict[str, str]:
    """What a client sees: header names are lower-case on the wire."""

    return {name.lower(): value for name, value in label.headers(DIGEST).items()}


def refused(headers: dict[str, str], code: str = "deliverable_label_invalid") -> None:
    with pytest.raises(GenerationPipelineError) as caught:
        _label_from_headers(headers)
    assert (caught.value.code, caught.value.status) == (code, 502)


def test_a_cut_list_round_trips_through_the_server_headers_and_the_client() -> None:
    headers = server_headers(CUT_LABEL)
    assert headers[HEADER_UNMET_TRUNCATED.lower()] == str(len(FULL))
    assert len(headers[HEADER_UNMET_REQUIREMENTS.lower()].encode("utf-8")) <= MAX_HEADER_VALUE_BYTES
    label, truncated = _label_from_headers(headers)
    assert truncated == len(FULL) and label.unmet_requirement_ids == FULL[:WHOLE]
    _require_declared(DECLARED, DIGEST, label, truncated)


def test_a_whole_list_has_no_truncated_header_and_needs_none() -> None:
    whole = DeliverableLabel(LABEL_NOT_MET, ("why",), FULL[:WHOLE])
    headers = server_headers(whole)
    assert HEADER_UNMET_TRUNCATED.lower() not in headers
    label, truncated = _label_from_headers(headers)
    assert truncated is None
    _require_declared({"sha256": DIGEST, **whole.record()}, DIGEST, label, truncated)


@pytest.mark.parametrize(
    ("kept", "count"),
    [
        (WHOLE - 1, len(FULL)),
        (WHOLE + 1, len(FULL)),
        (WHOLE, len(FULL) - 1),
        (WHOLE, len(FULL) + 1),
        (WHOLE, None),
    ],
    ids=["hides_an_id", "adds_an_id", "count_low", "count_high", "no_count"],
)
def test_the_client_refuses_a_cut_that_is_not_the_servers_cut_of_the_record(
    kept: int, count: int | None
) -> None:
    label = DeliverableLabel(LABEL_NOT_MET, ("why", REASON_UNMET_LIST_TRUNCATED), FULL[:kept])
    with pytest.raises(GenerationPipelineError) as caught:
        _require_declared(DECLARED, DIGEST, label, count)
    assert (caught.value.code, caught.value.status) == ("deliverable_label_mismatch", 502)


def test_the_client_refuses_a_truncated_count_on_a_list_the_record_holds_whole() -> None:
    whole = DeliverableLabel(LABEL_NOT_MET, ("why",), FULL[:WHOLE])
    with pytest.raises(GenerationPipelineError) as caught:
        _require_declared({"sha256": DIGEST, **whole.record()}, DIGEST, whole, WHOLE + 1)
    assert caught.value.code == "deliverable_label_mismatch"


def test_the_client_refuses_a_non_prefix_of_the_record_list() -> None:
    swapped = (FULL[1], FULL[0], *FULL[2:WHOLE])
    label = DeliverableLabel(LABEL_NOT_MET, ("why", REASON_UNMET_LIST_TRUNCATED), swapped)
    with pytest.raises(GenerationPipelineError):
        _require_declared(DECLARED, DIGEST, label, len(FULL))


@pytest.mark.parametrize(
    "value", ["0", "01", "-1", "+5", " 5", "5 ", "5.0", "abc", "", "1000000", str(WHOLE)]
)
def test_a_malformed_or_implausible_truncated_count_is_refused(value: str) -> None:
    headers = server_headers(CUT_LABEL)
    headers[HEADER_UNMET_TRUNCATED.lower()] = value
    refused(headers)


def test_a_truncated_count_above_the_record_bound_is_refused() -> None:
    headers = server_headers(CUT_LABEL)
    headers[HEADER_UNMET_TRUNCATED.lower()] = str(MAX_UNMET_REQUIREMENTS + 1)
    refused(headers)


def test_a_truncated_header_needs_the_reason_token_and_an_unmet_header() -> None:
    headers = server_headers(CUT_LABEL)
    without_token = {**headers, HEADER_REASON_CODES.lower(): "why"}
    refused(without_token)
    refused({**headers, HEADER_STATUS.lower(): "unverified"})
    no_unmet = {k: v for k, v in headers.items() if k != HEADER_UNMET_REQUIREMENTS.lower()}
    refused(no_unmet)


def test_an_unmet_header_above_the_byte_limit_is_refused() -> None:
    headers = server_headers(CUT_LABEL)
    headers[HEADER_UNMET_REQUIREMENTS.lower()] = ",".join(FULL[: WHOLE + 1])
    assert len(headers[HEADER_UNMET_REQUIREMENTS.lower()].encode("utf-8")) > MAX_HEADER_VALUE_BYTES
    refused(headers)
    del headers[HEADER_SHA256.lower()]
    refused(headers)
