"""CPU planner properties and explicit configuration gates; no inference or provider calls."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    CorrectionReferenceMultipassSettings,
    CorrectionSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.reference_multipass import (
    ReferenceObject,
    ReferencePassRefusalError,
    SharedVlmCallBudget,
    plan_reference_passes,
)

ROOT = Path(__file__).resolve().parents[2]


def settings(**updates: Any) -> Any:
    return CorrectionReferenceMultipassSettings.model_validate(
        {
            "enabled": True,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 60.0,
            **updates,
        }
    )


def obj(index: Any, count: Any, mandatory: Any = 0) -> Any:
    refs = tuple(f"ref-{index}-{value}" for value in range(count))
    return ReferenceObject(f"object-{index}", (f"edit-{index}",), refs, frozenset(refs[:mandatory]))


def test_two_objects_receive_exactly_one_pass_each() -> None:
    objects = (obj(1, 2, 2), obj(2, 2, 1))
    passes = plan_reference_passes(objects, reference_cap=2, settings=settings())
    assert len(passes) == 2
    assert [item.reference_ids for item in passes] == [item.reference_ids for item in objects]
    assert all(not item.omitted_reference_ids for item in passes)


def test_overflow_refuses_by_default_with_precise_reason() -> None:
    with pytest.raises(
        ReferencePassRefusalError, match="multipass_object_reference_limit_exceeded"
    ):
        plan_reference_passes((obj(1, 3),), reference_cap=2, settings=settings())


def test_subset_keeps_mandatory_even_when_it_is_last_in_order() -> None:
    objects = (
        ReferenceObject(
            "entity", ("edit",), ("optional1", "optional2", "mandatory"), frozenset({"mandatory"})
        ),
    )
    result = plan_reference_passes(
        objects, reference_cap=2, settings=settings(object_overflow_policy="subset_non_mandatory")
    )
    assert result[0].reference_ids == ("optional1", "mandatory")
    assert result[0].omitted_reference_ids == ("optional2",)


def test_mandatory_overflow_refuses_even_with_subset_policy() -> None:
    with pytest.raises(
        ReferencePassRefusalError, match="multipass_mandatory_reference_limit_exceeded"
    ):
        plan_reference_passes(
            (obj(1, 3, 3),),
            reference_cap=2,
            settings=settings(object_overflow_policy="subset_non_mandatory"),
        )


@pytest.mark.parametrize(
    "objects,cap,policy,reason",
    [
        ((obj(1, 1),), 1, {"enabled": False}, "disabled"),
        ((obj(1, 1), obj(2, 1)), 1, {"max_passes": 1}, "pass_limit_exceeded"),
        ((obj(1, 1),), 0, {}, "no_reference_capacity"),
        ((obj(1, 1), obj(1, 1)), 1, {}, "object_binding_ambiguous"),
        (
            (
                ReferenceObject("a", ("e1",), ("shared",), frozenset()),
                ReferenceObject("b", ("e2",), ("shared",), frozenset()),
            ),
            1,
            {},
            "shared_binding_ambiguous",
        ),
    ],
)
def test_planner_refuses_unsafe_partition_classes(
    objects: Any, cap: Any, policy: Any, reason: Any
) -> None:
    with pytest.raises(ReferencePassRefusalError, match=reason):
        plan_reference_passes(objects, reference_cap=cap, settings=settings(**policy))


@given(st.integers(1, 8), st.lists(st.integers(1, 8), min_size=1, max_size=8), st.booleans())
def test_pass_planner_reference_closure_property(cap: Any, counts: Any, subset: Any) -> None:
    objects = tuple(obj(index, count, min(count, cap)) for index, count in enumerate(counts))
    policy = settings(
        max_passes=len(objects),
        object_overflow_policy="subset_non_mandatory" if subset else "refuse",
    )
    if not subset and any(count > cap for count in counts):
        with pytest.raises(ReferencePassRefusalError, match="object_reference_limit_exceeded"):
            plan_reference_passes(objects, reference_cap=cap, settings=policy)
        return
    passes = plan_reference_passes(objects, reference_cap=cap, settings=policy)
    assert len(passes) == len(objects) <= policy.max_passes
    all_sent = [value for item in passes for value in item.reference_ids]
    assert len(all_sent) == len(set(all_sent))
    for original, planned in zip(objects, passes, strict=True):
        assert planned.object_id == original.object_id and planned.edit_ids == original.edit_ids
        assert original.mandatory_reference_ids.issubset(planned.reference_ids)
        assert len(planned.reference_ids) <= cap
        assert set(planned.reference_ids).isdisjoint(planned.omitted_reference_ids)
        assert set(planned.reference_ids) | set(planned.omitted_reference_ids) == set(
            original.reference_ids
        )


@pytest.mark.parametrize(
    "key", ["enabled", "max_passes", "object_overflow_policy", "pass_timeout_seconds"]
)
def test_every_multipass_key_is_required(key: Any) -> None:
    block = settings().model_dump()
    del block[key]
    with pytest.raises(ValidationError):
        CorrectionReferenceMultipassSettings.model_validate(block)


@pytest.mark.parametrize(
    "update",
    [
        {"enabled": "true"},
        {"max_passes": True},
        {"max_passes": 0},
        {"max_passes": 65},
        {"object_overflow_policy": "drop_mandatory"},
        {"pass_timeout_seconds": 0.0},
        {"pass_timeout_seconds": float("inf")},
        {"pass_timeout_seconds": float("nan")},
    ],
)
def test_invalid_multipass_configuration_refuses(update: Any) -> None:
    with pytest.raises(ValidationError):
        settings(**update)


def test_timeout_cannot_fit_candidate_is_refused() -> None:
    profile = runtime_settings_profile_payload(
        load_runtime_settings("configs/dev.yaml", ROOT).settings
    )
    correction: Any = profile["correction"]
    correction["references"]["multipass"]["pass_timeout_seconds"] = 400.0
    with pytest.raises(ValidationError, match="cannot fit candidate deadline"):
        CorrectionSettings.model_validate(correction)


def test_explicit_enable_subset_and_timeout_overrides_are_retained() -> None:
    value = settings(
        enabled=True,
        max_passes=4,
        object_overflow_policy="subset_non_mandatory",
        pass_timeout_seconds=17.0,
    )
    assert value.enabled and value.max_passes == 4
    assert (
        value.object_overflow_policy == "subset_non_mandatory"
        and value.pass_timeout_seconds == 17.0
    )


def test_one_shared_extra_call_budget_spans_passes_failures_and_final_checks() -> None:
    budget = SharedVlmCallBudget(2)
    for _stage in ("pass-1", "failed-call", "pass-2"):
        budget.spend()
    assert budget.remaining_calls == 0
    with pytest.raises(TimeoutError, match="shared VLM budget exhausted"):
        budget.spend()


def test_budget_is_created_once_outside_the_pass_loop() -> None:
    import ast

    from image_correction import reference_pass_execution

    tree = ast.parse(Path(reference_pass_execution.__file__).read_text())
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SharedVlmCallBudget"
    ]
    assert len(calls) == 1
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.While)):
            assert calls[0] not in list(ast.walk(node))


def test_multipass_block_itself_is_required() -> None:
    from image_correction.config import CorrectionReferenceSettings
    from tests.unit.test_auto_reference_config import _references

    values = _references()
    del values["multipass"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        CorrectionReferenceSettings.model_validate(values)


def test_all_committed_profiles_explicitly_disable_every_multipass_setting() -> None:
    import yaml

    from tests.unit.test_auto_reference_config import _correction_profiles

    for path in _correction_profiles():
        block = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["references"][
            "multipass"
        ]
        assert block == {
            "enabled": False,
            "max_passes": 2,
            "object_overflow_policy": "refuse",
            "pass_timeout_seconds": 60.0,
        }, path
