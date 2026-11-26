"""Drift tests: every exported qwen_client failure code is decided in each sibling table.

Each table keyed on ``qwen_client`` codes either maps a code or lists it in a frozenset next to
the table ("unmapped by design"). A new exported code fails these tests until someone decides
which. The tests change no mapped value; they pin the split as measured on 2026-11-24.
"""

from __future__ import annotations

import pytest

from image_correction import (
    planner_attribution,
    qwen_requirement_provider,
    requirement_ledger,
    vlm_providers,
)
from image_correction.qwen_client import QWEN_CLIENT_FAILURE_CODES
from image_correction.requirement_ledger import PlannerQwenFailureCode

_OTHER = PlannerQwenFailureCode.OTHER_QWEN_FAILURE.value
_RESPONSE_FAILURE = qwen_requirement_provider._RESPONSE_FAILURE_CLIENT_CODES

# (table name, mapped keys, unmapped-by-design set, expected mapped count, expected unmapped count)
TABLES = {
    "vlm_providers._REPLY_CODE_OF_CLIENT_CODE": (
        set(vlm_providers._REPLY_CODE_OF_CLIENT_CODE),
        vlm_providers._CLIENT_CODES_WITHOUT_REPLY_CODE,
        7,
        23,
    ),
    "planner_attribution._QWEN_DETAILS": (
        set(planner_attribution._QWEN_DETAILS) - {_OTHER},
        planner_attribution._CLIENT_CODES_WITHOUT_QWEN_DETAIL,
        6,
        24,
    ),
    "requirement_ledger.PlannerQwenFailureCode": (
        {member.value for member in PlannerQwenFailureCode} - {_OTHER},
        requirement_ledger.QWEN_CODES_WITHOUT_PLANNER_LABEL,
        6,
        24,
    ),
    "qwen_requirement_provider._map_qwen_failure": (
        set(_RESPONSE_FAILURE) | {"deadline_exceeded"},
        qwen_requirement_provider._CLIENT_CODES_AS_PROVIDER_FAILURE,
        7,
        23,
    ),
}


@pytest.mark.parametrize("name", sorted(TABLES))
def test_every_exported_code_is_mapped_or_unmapped_by_design(name: str) -> None:
    mapped, unmapped, _, _ = TABLES[name]
    assert mapped | unmapped == set(QWEN_CLIENT_FAILURE_CODES), (
        f"{name}: undecided {sorted(set(QWEN_CLIENT_FAILURE_CODES) - mapped - unmapped)}, "
        f"unknown {sorted((mapped | unmapped) - set(QWEN_CLIENT_FAILURE_CODES))}"
    )


@pytest.mark.parametrize("name", sorted(TABLES))
def test_mapped_and_unmapped_sets_are_disjoint(name: str) -> None:
    mapped, unmapped, _, _ = TABLES[name]
    assert not mapped & unmapped


@pytest.mark.parametrize("name", sorted(TABLES))
def test_split_matches_the_measured_counts(name: str) -> None:
    mapped, unmapped, mapped_count, unmapped_count = TABLES[name]
    assert (len(mapped), len(unmapped)) == (mapped_count, unmapped_count)


def test_the_failing_provider_codes_follow_the_function() -> None:
    # The set beside the function agrees with what the function returns for every export.
    outcome = qwen_requirement_provider._map_qwen_failure
    for code in qwen_requirement_provider._CLIENT_CODES_AS_PROVIDER_FAILURE:
        assert outcome(code).value == "provider_failure", code
    for code in _RESPONSE_FAILURE:
        assert outcome(code).value == "response_failure", code
    assert outcome("deadline_exceeded").value == "deadline_exceeded"


def test_a_new_exported_code_is_undecided_in_every_table() -> None:
    grown = set(QWEN_CLIENT_FAILURE_CODES) | {"brand_new_code"}
    for name, (mapped, unmapped, _, _) in TABLES.items():
        assert mapped | unmapped != grown, name
