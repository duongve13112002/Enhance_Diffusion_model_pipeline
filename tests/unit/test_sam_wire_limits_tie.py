"""Tie test: every SAM 128 / 127 / 64 limit follows the SamQuery wire bound (R3-RESIDUAL-P3 #5).

The config-cleanup A4 record classifies these rows as ``protocol-bound`` (R20: SAM wire bound of
128 candidates per query, a count query asks for one more as the sentinel). Each copy of the bound
is a separate literal in source; this module reads the one wire value from
``SamQuery.max_candidates`` (and ``SAM_REQUEST_MAX_QUERIES``) and fails when a copy drifts, so
changing the wire without the profile limits, or the reverse, cannot pass silently.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from pydantic.fields import FieldInfo

from image_correction import (
    count_source,
    masking,
    sam_count_route,
    sam_count_sweep_profile,
    support_assembly,
)
from image_correction.config import SAM_COUNT_MAX, SupportPreviewSettings
from image_correction.sam3_contracts import (
    SAM_REQUEST_MAX_QUERIES,
    SamQuery,
    SamQueryResult,
    SamRequest,
)
from image_correction.support_preview import CountSelectionApproval


def _bound(field: FieldInfo, name: str) -> int:
    """The single ``le`` / ``max_length`` constraint a field carries."""

    found = [getattr(item, name) for item in field.metadata if hasattr(item, name)]
    assert len(found) == 1, (name, field.metadata)
    return int(found[0])


WIRE = _bound(SamQuery.model_fields["max_candidates"], "le")


def test_the_wire_bound_is_the_reviewed_value() -> None:
    # A change of the SAM wire is a protocol change: it is made here on purpose, with its copies.
    assert WIRE == 128


@pytest.mark.parametrize(
    ("owner", "field", "name"),
    [
        (SamQueryResult, "candidates", "max_length"),
        (SupportPreviewSettings, "max_plural_candidates", "le"),
        (sam_count_sweep_profile.DumpSettings, "max_candidates", "le"),
        (CountSelectionApproval, "selection_count", "le"),
        (CountSelectionApproval, "selected_candidate_ids", "max_length"),
        (CountSelectionApproval, "selected_mask_sha256s", "max_length"),
    ],
)
def test_model_fields_carry_the_wire_bound(owner: Any, field: str, name: str) -> None:
    assert _bound(owner.model_fields[field], name) == WIRE


def test_module_constants_carry_the_wire_bound() -> None:
    assert count_source._SAM_QUERY_CANDIDATE_MAX == WIRE
    assert support_assembly._SAM_CANDIDATE_PROTOCOL_MAX == WIRE
    assert masking.MAX_MASK_CANDIDATES == WIRE


def test_the_count_sentinel_leaves_one_candidate_of_the_wire() -> None:
    # A count query asks for max_count + 1 candidates, so max_count is at most WIRE - 1.
    assert SAM_COUNT_MAX == WIRE - 1
    assert sam_count_route.SAM_COUNT_QUERY_MAX == WIRE - 1


def test_the_query_count_limits_follow_the_request_schema() -> None:
    assert _bound(SamRequest.model_fields["queries"], "max_length") == SAM_REQUEST_MAX_QUERIES
    assert count_source._SAM_REQUEST_QUERY_MAX == SAM_REQUEST_MAX_QUERIES
    assert sam_count_route._SAM_REQUEST_QUERY_MAX == SAM_REQUEST_MAX_QUERIES


def test_the_wire_value_is_accepted_and_one_more_is_refused() -> None:
    assert SamQuery(query_id="q", text="a cup", max_candidates=WIRE).max_candidates == WIRE
    with pytest.raises(ValidationError):
        SamQuery(query_id="q", text="a cup", max_candidates=WIRE + 1)
