"""R3-ADD-EDITOR-PLACED (decision 289a): route eligibility of an editor-placed ADD plan.

Requirements: R-193, R-218 (route-bound evidence). Pre-mortem rows 3.1 and 3.3: only a route
whose qualified capability sends no mask may run an editor-placed plan; the operator mint
and the coordinator read the same predicate. Capability readers are labelled doubles except
where the committed dev profile's qualified capability is read.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import image_correction.correction_review_operator as operator_module
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_production import CorrectionProductionError
from image_correction.support_assembly import EDITOR_PLACED_ROUTE_MASK_BOUND
from tests.unit.test_editor_placed_plan import editor_placed

ROOT = Path(__file__).resolve().parents[2]
FLUX = "flux2-klein-images-edit"
QWEN = "qwen-image-images-edit"


def resolved(chain: list[str]) -> ResolvedRuntimeSettings:
    base = load_runtime_settings("configs/dev.yaml", ROOT)
    payload: dict[str, Any] = editor_placed(base.settings.model_dump(mode="python"))
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = chain
    # Two routes fit the dev job budget with one round and one placement kind
    # (decisions 282b/282c; same adjustment as test_native_only_routes._payload).
    payload["execution"]["max_edit_rounds"] = 1
    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    return replace(base, settings=RuntimeSettings.model_validate(payload))


def first(
    settings: ResolvedRuntimeSettings, *, editor_placed: bool, mask_free: Any, index: int = 0
) -> str | None:
    # An editor-placed job holds no AUTOMATIC_PLACEMENT artifact, so the automatic mint
    # reads it as a non-placement job over the whole route chain.
    return operator_module._first_eligible_service_id(
        settings,
        candidate_index=index,
        placement=False,
        preservation_mode="semantic",
        global_edit=False,
        editor_placed=editor_placed,
        mask_free=mask_free,
    )


@pytest.mark.parametrize(
    ("free", "expected"),
    [
        ({FLUX: True, QWEN: True}, FLUX),
        ({FLUX: False, QWEN: True}, QWEN),
        ({FLUX: False, QWEN: False}, None),
    ],
)
def test_only_a_mask_free_route_serves_an_editor_placed_plan(
    free: dict[str, bool], expected: str | None
) -> None:
    settings = resolved([FLUX, QWEN])
    read: list[str] = []

    def mask_free(service_id: str) -> bool:
        read.append(service_id)
        return free[service_id]

    assert first(settings, editor_placed=True, mask_free=mask_free) == expected
    # A box plan never reads the mask transport: an unrelated route cannot block it.
    read.clear()
    assert first(settings, editor_placed=False, mask_free=mask_free) == FLUX
    assert read == []


def test_routes_before_the_cursor_are_never_read() -> None:
    settings = resolved([FLUX, QWEN])
    read: list[str] = []

    def mask_free(service_id: str) -> bool:
        read.append(service_id)
        return True

    assert first(settings, editor_placed=True, mask_free=mask_free, index=1) == QWEN
    assert read == [QWEN]


def test_the_dev_flux2_route_does_not_qualify() -> None:
    # Reported limitation: the dev FLUX.2 route declares `openai_alpha`, and its capability
    # sends a mask exactly when the encoding is not `none` (openai_images_editor binding),
    # so an editor-placed plan has no route there and ends G34.
    settings = resolved([FLUX])
    binding = settings.settings.editor.openai_images_for_route(FLUX)
    assert binding is not None and binding.mask_encoding == "openai_alpha"
    assert first(settings, editor_placed=True, mask_free=lambda sid: False) is None
    assert EDITOR_PLACED_ROUTE_MASK_BOUND == "editor_placed_route_mask_bound"


def test_the_default_reader_fails_closed_without_route_evidence() -> None:
    # The worktree holds no qualified capability evidence: the default reader raises
    # instead of treating the route as mask-free.
    settings = resolved([FLUX])
    with pytest.raises(CorrectionProductionError):
        first(settings, editor_placed=True, mask_free=None)
