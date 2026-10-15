"""Decision 282 bounds: overlap painting, record size refusal and explicit configuration.

The placement replies come from the labelled CPU fixtures; nothing here is live evidence.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import automatic_placement
from image_correction.automatic_placement import (
    REASON_RECORD_BOUNDS,
    _any_rectangles_intersect,
    _rectangles_intersect,
    decode_record,
)
from image_correction.automatic_review import AutomaticRefusal
from image_correction.config import (
    PLACEMENT_GROUPS_IMPLEMENTED,
    PLACEMENT_GROUPS_WIRE_BOUND,
    RuntimeSettings,
)
from image_correction.observation_audit import (
    MAX_AUTONOMOUS_PLACEMENT_GROUPS,
    MAX_PLACEMENT_GROUPS,
)
from tests.unit.test_automatic_add_config import payload
from tests.unit.test_automatic_add_record import automatic_job, stored_record

EDGE = st.integers(0, 40)


@st.composite
def rectangles(draw: st.DrawFn) -> tuple[int, int, int, int]:
    x0, x1 = sorted((draw(EDGE), draw(EDGE)))
    y0, y1 = sorted((draw(EDGE), draw(EDGE)))
    return x0, y0, x1, y1


# Property: the edge-grid painter agrees with the pairwise half-open check, including empty
# rectangles and rectangles that only touch.
@settings(max_examples=300, deadline=None)
@given(items=st.lists(rectangles(), max_size=12))
def test_the_grid_painter_matches_the_pairwise_check_property(
    items: list[tuple[int, int, int, int]],
) -> None:
    pairwise = any(
        _rectangles_intersect(left, right)
        for index, left in enumerate(items)
        for right in items[index + 1 :]
    )
    assert _any_rectangles_intersect(tuple(items)) is pairwise


def test_an_oversized_record_payload_is_refused() -> None:
    oversized = b"{" + b" " * automatic_placement.AUTOMATIC_PLACEMENT_MAX_BYTES + b"}"
    with pytest.raises(ValueError, match="empty or oversized"):
        decode_record(oversized)


def test_a_selection_the_record_cannot_hold_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value = automatic_job(tmp_path)
    monkeypatch.setattr(automatic_placement, "AUTOMATIC_PLACEMENT_MAX_BYTES", 64)
    with pytest.raises(AutomaticRefusal) as caught:
        value.accept()
    assert (caught.value.gate_id, caught.value.reason_code) == ("G02", REASON_RECORD_BOUNDS)
    monkeypatch.undo()
    # Nothing was stored for the refused selection.
    with pytest.raises(ValueError):
        stored_record(value)


@pytest.mark.parametrize("value", [2, 3, MAX_PLACEMENT_GROUPS])
def test_max_placements_per_audit_above_1_refused_with_capability_error(value: int) -> None:
    data = payload()
    data["placement_planning"]["max_placements_per_audit"] = value
    with pytest.raises(ValueError, match=r"max_placements_per_audit .* is not implemented"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("value", [0, -1, MAX_PLACEMENT_GROUPS + 1])
def test_max_placements_per_audit_outside_the_wire_bound_is_refused(value: int) -> None:
    data = payload()
    data["placement_planning"]["max_placements_per_audit"] = value
    with pytest.raises(ValueError, match="max_placements_per_audit"):
        RuntimeSettings.model_validate(data)


# Property (invariant I1): exactly the implemented value loads; every other integer is refused.
@settings(max_examples=60, deadline=None)
@given(value=st.integers(-5, MAX_PLACEMENT_GROUPS + 5))
def test_only_the_implemented_placement_group_count_loads_property(value: int) -> None:
    data = payload()
    data["placement_planning"]["max_placements_per_audit"] = value
    if value == PLACEMENT_GROUPS_IMPLEMENTED:
        loaded = RuntimeSettings.model_validate(data)
        assert loaded.placement_planning is not None
        assert loaded.placement_planning.max_placements_per_audit == value
    else:
        with pytest.raises(ValueError, match="max_placements_per_audit"):
            RuntimeSettings.model_validate(data)


def test_the_placement_constants_stay_equal_to_the_runtime_ones() -> None:
    assert PLACEMENT_GROUPS_IMPLEMENTED == MAX_AUTONOMOUS_PLACEMENT_GROUPS
    assert PLACEMENT_GROUPS_WIRE_BOUND == MAX_PLACEMENT_GROUPS


def test_a_correction_runtime_must_state_its_edit_rounds() -> None:
    data = payload()
    assert data["execution"]["max_edit_rounds"] == 2
    # 388e2acf removed the single-valued ``strategy`` key; a setting may not be omitted.
    assert "strategy" not in data["execution"]
    assert RuntimeSettings.model_validate(data).execution.max_edit_rounds == 2
    del data["execution"]["max_edit_rounds"]
    with pytest.raises(
        ValueError,
        match="execution profile must declare every setting explicitly; missing: max_edit_rounds",
    ):
        RuntimeSettings.model_validate(data)
    data["execution"]["max_edit_rounds"] = 1
    assert RuntimeSettings.model_validate(data).execution.max_edit_rounds == 1
    # The candidate stage budget is truthful: a round count it cannot cover is refused.
    data["execution"]["max_edit_rounds"] = 3
    with pytest.raises(ValueError, match="every edit round's editor"):
        RuntimeSettings.model_validate(data)


def test_the_h200_283a_chain_is_refused_while_its_routes_are_unqualified() -> None:
    # Decision 283a orders FLUX.2, Qwen-Image-2.1, SDXL on H200; the profile keeps the
    # fallback list empty because automatic review never runs a non-production route.
    data = payload("configs/linux-h200.yaml")
    correction = data["correction"]
    for route in ("flux2-klein-4b-images-edit", "qwen-image-2.1-images-edit"):
        for block in ("technical_verification", "preservation"):
            correction[block][route] = dict(correction[block]["sdxl-images-edit"])
        # Decision 301d: every verified route has its own edit-batching maximum.
        correction["edit_batching"]["max_edits_per_request_by_route"][route] = 5
    policy = correction["candidate_policy"]
    policy["ordered_service_ids"] = ("flux2-klein-4b-images-edit",)
    policy["fallback_service_ids"] = ("qwen-image-2.1-images-edit", "sdxl-images-edit")
    correction["service"]["job_timeout_seconds"] = 86_400
    # Decision 299c: the mapped FLUX.2 route leads, so the chain is editor_placed and the
    # SDXL composite route behind it is refused by name before the production check.
    with pytest.raises(ValueError, match="cannot use a deterministic_composite route"):
        RuntimeSettings.model_validate(data)
    # With box placement restored the original refusal (unqualified routes) applies.
    automatic = correction["review"]["automatic_add"]
    automatic["placement_mode_by_route"] = {}
    automatic["editor_placed"] = None
    with pytest.raises(ValueError, match="automatic review cannot use non-production"):
        RuntimeSettings.model_validate(data)
