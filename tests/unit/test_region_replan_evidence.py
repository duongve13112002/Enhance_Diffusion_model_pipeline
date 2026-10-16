"""B4b region re-plan evidence: bound into the stored bundle, forgery and omission refused.

The evidence rides inside ``CorrectionReviewBundle`` so the stored bundle bytes (and therefore
the digest every later stage binds) change whenever an attempt record changes.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.correction_gate import CorrectionReviewBundle, PreEditorOutcome
from image_correction.region_replan import (
    RegionReplanAttempt,
    RegionReplanEvidence,
    hint_box_percent,
)
from tests.unit.region_replan_fixtures import FakeRegionCheck, ReplanAuditor, run_gate

SHA_A = "a" * 64
SHA_B = "b" * 64


def _attempt(index: int, outcome: str = "out_of_region", **extra: Any) -> RegionReplanAttempt:
    fields: dict[str, Any] = {
        "index": index,
        "plan_sha256": SHA_A,
        "outcome": outcome,
        **extra,
    }
    return RegionReplanAttempt.model_validate(fields)


def _evidence(*attempts: RegionReplanAttempt, cap: int = 3) -> RegionReplanEvidence:
    return RegionReplanEvidence(
        schema_version="region-replan-evidence-v1",
        max_attempts=cap,
        user_mask_sha256=SHA_B,
        attempts=attempts,
    )


def _digest(bundle: CorrectionReviewBundle) -> str:
    return hashlib.sha256(bundle.model_dump_json().encode("utf-8")).hexdigest()


def _rebuilt(bundle: CorrectionReviewBundle, **update: Any) -> CorrectionReviewBundle:
    """Validate a bundle again from its own field values with some of them replaced."""

    fields = {name: getattr(bundle, name) for name in CorrectionReviewBundle.model_fields}
    return CorrectionReviewBundle.model_validate({**fields, **update})


async def _bundle(tmp_path: Path, *script: Any) -> tuple[PreEditorOutcome, CorrectionReviewBundle]:
    outcome = await run_gate(tmp_path, ReplanAuditor(tuple(script)), FakeRegionCheck(), 2)
    assert outcome.review_bundle is not None
    return outcome, outcome.review_bundle


async def test_the_bundle_digest_changes_when_an_attempt_record_changes(tmp_path: Path) -> None:
    _, bundle = await _bundle(tmp_path, "bird", "dog")
    payload = bundle.region_replan.model_dump(mode="json")
    baseline = _digest(_rebuilt(bundle, region_replan=RegionReplanEvidence.model_validate(payload)))
    assert baseline == _digest(bundle)

    for path, value in (
        (("attempts", 1, "plan_ms"), 123456),
        (("attempts", 1, "support_mask_sha256"), SHA_B),
        (("attempts", 0, "sam_response_sha256"), SHA_B),
        (("user_mask_sha256",), SHA_A),
        (("max_attempts",), 9),
    ):
        changed = copy.deepcopy(payload)
        target = changed
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        evidence = RegionReplanEvidence.model_validate(changed)
        assert _digest(_rebuilt(bundle, region_replan=evidence)) != baseline, path


async def test_a_bundle_without_a_replan_keeps_its_bytes_free_of_the_field(
    tmp_path: Path,
) -> None:
    outcome = await run_gate(
        tmp_path, ReplanAuditor(), FakeRegionCheck(allowed=frozenset({"cat"})), 2
    )
    assert outcome.review_bundle is not None
    assert "region_replan" not in outcome.review_bundle.model_dump_json()
    assert "region_replan" not in outcome.model_dump_json(exclude={"ledger", "review_bundle"})


async def test_evidence_that_ends_at_another_plan_is_refused(tmp_path: Path) -> None:
    _, bundle = await _bundle(tmp_path, "bird", "dog")
    payload = bundle.region_replan.model_dump(mode="json")
    payload["attempts"][-1]["plan_sha256"] = SHA_A
    with pytest.raises(ValueError, match="region re-plan evidence does not match the plan"):
        _rebuilt(bundle, region_replan=RegionReplanEvidence.model_validate(payload))


async def test_evidence_that_names_the_original_plan_is_refused_beside_a_replan(
    tmp_path: Path,
) -> None:
    _, bundle = await _bundle(tmp_path, "dog")
    payload = bundle.region_replan.model_dump(mode="json")
    payload["attempts"][-1]["outcome"] = "out_of_region"  # the carried plan would not be final
    with pytest.raises(ValueError, match="does not match the plan"):
        _rebuilt(bundle, region_replan=RegionReplanEvidence.model_validate(payload))


async def test_an_omitted_attempt_is_refused(tmp_path: Path) -> None:
    _, bundle = await _bundle(tmp_path, "bird", "bird")
    payload = bundle.region_replan.model_dump(mode="json")
    del payload["attempts"][1]
    with pytest.raises(ValueError, match="contiguous"):
        RegionReplanEvidence.model_validate(payload)


async def test_evidence_cannot_be_attached_to_a_plan_it_does_not_end_at(tmp_path: Path) -> None:
    """A re-plan record forged onto a bundle that never re-planned is refused."""

    outcome = await run_gate(
        tmp_path, ReplanAuditor(), FakeRegionCheck(allowed=frozenset({"cat"})), 2
    )
    plain = outcome.review_bundle
    assert plain is not None
    forged = _evidence(_attempt(0), _attempt(1, "in_region"))
    with pytest.raises(ValueError, match="does not match the plan"):
        _rebuilt(plain, region_replan=forged)


async def test_the_outcome_and_its_bundle_must_carry_the_same_evidence(tmp_path: Path) -> None:
    outcome, _ = await _bundle(tmp_path, "bird", "dog")
    fields = {name: getattr(outcome, name) for name in PreEditorOutcome.model_fields}
    assert PreEditorOutcome(**fields) == outcome
    other = outcome.region_replan.model_copy(update={"user_mask_sha256": SHA_A})
    with pytest.raises(ValueError):
        PreEditorOutcome(**{**fields, "region_replan": other})
    with pytest.raises(ValueError):
        PreEditorOutcome(**{**fields, "region_replan": None})
    with pytest.raises(ValueError):
        PreEditorOutcome(**{**fields, "review_bundle": None})


@pytest.mark.parametrize(
    "build",
    [
        lambda: _evidence(_attempt(0)),  # needs at least a re-plan attempt
        lambda: _evidence(_attempt(0), _attempt(2)),  # not contiguous
        lambda: _evidence(_attempt(1), _attempt(2)),  # does not start at the first plan
        lambda: _evidence(_attempt(0), _attempt(1), _attempt(2), cap=1),  # over the cap
        lambda: _evidence(_attempt(0), _attempt(1, "in_region"), _attempt(2)),  # accepted not last
        lambda: _evidence(_attempt(0, "in_region"), _attempt(1)),  # first plan is never accepted
        lambda: _evidence(_attempt(0), _attempt(1, "crashed", plan_sha256=None)),  # no detail
        lambda: _evidence(_attempt(0), _attempt(1, "out_of_region", plan_sha256=None)),
        lambda: _evidence(_attempt(0), _attempt(1, "in_region", detail="mask_changed")),
        lambda: _evidence(_attempt(0, plan_sha256=None), _attempt(1)),
        lambda: _evidence(_attempt(0), _attempt(1), cap=0),
    ],
)
def test_malformed_evidence_is_refused(build: Any) -> None:
    with pytest.raises(ValidationError):
        build()


def test_unknown_fields_and_unknown_tokens_are_refused() -> None:
    with pytest.raises(ValidationError):
        RegionReplanAttempt.model_validate(
            {"index": 1, "plan_sha256": SHA_A, "outcome": "in_region", "extra": 1}
        )
    with pytest.raises(ValidationError):
        RegionReplanAttempt.model_validate({"index": 1, "plan_sha256": SHA_A, "outcome": "ok"})
    with pytest.raises(ValidationError):
        _attempt(1, "malformed", detail="free text with a secret")


_OUTCOMES = st.sampled_from(["in_region", "out_of_region", "crashed", "malformed"])


@settings(max_examples=120, deadline=None)
@given(tail=st.lists(_OUTCOMES, min_size=1, max_size=6), cap=st.integers(min_value=1, max_value=6))
def test_prop_evidence_validity_is_exactly_the_loop_invariants(tail: list[str], cap: int) -> None:
    """Valid iff contiguous, within the cap and the only accepted attempt is the last one."""

    attempts = [_attempt(0)]
    for index, outcome in enumerate(tail, start=1):
        failed = outcome in {"crashed", "malformed"}
        attempts.append(
            _attempt(
                index,
                outcome,
                plan_sha256=None if failed else SHA_A,
                detail="planner_unavailable" if failed else None,
            )
        )
    valid = len(tail) <= cap and all(item != "in_region" for item in tail[:-1])
    try:
        evidence = _evidence(*attempts, cap=cap)
    except ValidationError:
        assert not valid
        return
    assert valid
    assert evidence.final_plan_sha256() == SHA_A


@settings(max_examples=200, deadline=None)
@given(
    width=st.integers(min_value=1, max_value=4000),
    height=st.integers(min_value=1, max_value=4000),
    data=st.data(),
)
def test_prop_hint_box_never_shrinks_the_mask_box(width: int, height: int, data: Any) -> None:
    """Bbox de-quantization rounds outward: the hinted percent box contains the pixel box."""

    x0 = data.draw(st.integers(0, width - 1)) if width > 1 else 0
    y0 = data.draw(st.integers(0, height - 1)) if height > 1 else 0
    if x0 >= width or y0 >= height:
        return
    x1 = data.draw(st.integers(x0 + 1, width))
    y1 = data.draw(st.integers(y0 + 1, height))

    px0, py0, px1, py1 = hint_box_percent((x0, y0, x1, y1), width=width, height=height)

    assert 0 <= px0 < px1 <= 100 and 0 <= py0 < py1 <= 100
    assert px0 * width <= x0 * 100 and px1 * width >= x1 * 100
    assert py0 * height <= y0 * 100 and py1 * height >= y1 * 100


@pytest.mark.parametrize(
    "box", [(0, 0, 0, 5), (3, 3, 2, 5), (-1, 0, 4, 4), (0, 0, 9, 5), (0, 0, 4, 9)]
)
def test_a_box_outside_the_canvas_is_refused(box: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError):
        hint_box_percent(box, width=8, height=8)
