"""The settings that turn the shared-picture edit stage on in production (T22b S9 part 2, item 1).

R-206, R-261. CPU only: the real profile loader and the real stage factory. The capabilities a
route reports are labelled doubles; no key is read, no client opened and no model named.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.correction_production as production
import image_correction.user_supplied_references as supplied
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.editor_contracts import ReferenceSupport
from image_correction.generation_reference_verification import TEMPLATE_V03_ID
from image_correction.requirement_runtime import (
    _receiving_editor,
    auto_reference_stage_from_settings,
)
from image_correction.user_supplied_references import UserReferenceError
from tests.unit.test_correction_references_refon import ROOT, _composed
from tests.unit.test_storebind import PART
from tests.unit.test_support_assembly import _capabilities


def _resolved(delivery: str | None, *, catalogue: bool = True) -> Any:
    document = _composed()
    generation = document["generation_pipeline"]
    if delivery is not None:
        generation["part_instruction"] = {**PART, "delivery": delivery}
        generation["retrieval"]["reference_verification"]["template_id"] = TEMPLATE_V03_ID
    if not catalogue:
        document["correction"]["references"]["catalogue"] = None
    return replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(document),
    )


def _stage(resolved: Any) -> AutoReferenceStage:
    def no_client(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("construction must not open a client")

    planner = resolved.settings.requirement_planner
    assert planner is not None
    stage = auto_reference_stage_from_settings(
        resolved,
        planner_settings=planner,
        client_context=no_client,
        client_factory=no_client,
        gemini_vlm_client_factory=no_client,
        # The composed profile reads negation with its second reader; it is never called here.
        second_reader=no_client,
        second_reader_identity={"reader": "labelled-double"},
    )
    assert isinstance(stage, AutoReferenceStage)
    return stage


@pytest.mark.parametrize(
    "delivery", ["picture_and_description", "description_only", "prefer_item_alone"]
)
def test_the_configured_delivery_reaches_the_production_stage(delivery: str) -> None:
    stage = _stage(_resolved(delivery))
    assert stage._part_delivery == delivery
    assert stage._receiving_editor is not None


def test_null_composes_the_stage_of_today() -> None:
    stage = _stage(_resolved(None))
    assert stage._part_delivery is None and stage._receiving_editor is None


def test_without_a_catalogue_there_is_no_shared_picture_to_deliver() -> None:
    stage = _stage(_resolved("picture_and_description", catalogue=False))
    assert stage._part_delivery is None and stage._receiving_editor is None


def _reporting(monkeypatch: pytest.MonkeyPatch, limits: dict[str, int]) -> Any:
    """Three configured routes; each reports only the number of pictures it takes."""

    reported = {
        service: _capabilities().model_copy(
            update={
                "reference_support": (
                    ReferenceSupport.NONE
                    if limit == 0
                    else ReferenceSupport.SINGLE
                    if limit == 1
                    else ReferenceSupport.MULTIPLE
                ),
                "max_reference_images": limit,
            }
        )
        for service, limit in limits.items()
    }
    monkeypatch.setattr(
        production, "_load_route_capabilities", lambda _resolved, name: reported[name]
    )
    policy = SimpleNamespace(route_chain=tuple(limits))
    correction = SimpleNamespace(candidate_policy=policy)
    return SimpleNamespace(settings=SimpleNamespace(correction=correction))


@pytest.mark.parametrize(
    ("limits", "expected"),
    [
        ({"route-a": 1, "route-b": 4}, 1),
        ({"route-a": 4, "route-b": 1}, 4),
        ({"route-a": 0, "route-b": 4}, 4),
        ({"route-a": 0, "route-b": 0}, 0),
    ],
)
def test_the_first_route_that_takes_pictures_receives_the_freeze(
    monkeypatch: pytest.MonkeyPatch, limits: dict[str, int], expected: int
) -> None:
    editor = _receiving_editor(_reporting(monkeypatch, limits))(
        SimpleNamespace(upstream_metadata={})  # type: ignore[arg-type]
    )
    assert editor.capabilities.max_reference_images == expected
    assert editor.reserved_slots == 0


def test_the_pictures_a_user_attached_keep_their_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    receiving = _receiving_editor(_reporting(monkeypatch, {"route-a": 4}))
    declared = {
        supplied.USER_REFERENCE_DIGESTS_KEY: ",".join(("a" * 64, "b" * 64)),
        supplied.USER_REFERENCE_SUBJECTS_KEY: '["mug","lamp"]',
    }
    request: Any = SimpleNamespace(upstream_metadata=declared)
    assert receiving(request).reserved_slots == 2
    # A declaration that cannot be read is refused, never counted as "no picture attached".
    broken: Any = SimpleNamespace(upstream_metadata={supplied.USER_REFERENCE_DIGESTS_KEY: "a" * 64})
    with pytest.raises(UserReferenceError):
        receiving(broken)
