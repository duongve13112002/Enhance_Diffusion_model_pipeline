"""The global FLUX edit profile refuses a reference limit above the FLUX.2 Klein model card.

R3-T93 4E E1-E4 fix round 1, finding F2: ``FluxGlobalEditSettings.reference_hard_limit`` was
only ``ge=0``, so a managed listener loaded with a global limit of 5 or 65 while the native
edit route of the same listener refuses anything above the card limit (4). The refusal now
sits at profile load; the committed value (0) and any value up to the card load unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.config import (
    FLUX2_KLEIN_MAX_REFERENCE_IMAGES,
    LocalEditorSettings,
    load_runtime_settings,
)

_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"
_CEILING = r"flux_global_edit\.reference_hard_limit exceeds the FLUX\.2 Klein input ceiling"


def _local(project_root: Path) -> dict[str, object]:
    local = load_runtime_settings(_PRIVATE, project_root).settings.editor.local_for_route(
        "flux2-klein"
    )
    assert local is not None
    return local.model_dump(mode="python")


def _with_global(payload: dict[str, object], mode: str, hard: int, soft: int) -> dict[str, object]:
    block = dict(payload["flux_global_edit"])  # type: ignore[call-overload]
    block.update(mode=mode, reference_hard_limit=hard, reference_soft_limit=soft)
    return {**payload, "flux_global_edit": block}


def test_the_committed_profile_keeps_its_global_reference_limit(project_root: Path) -> None:
    block = _local(project_root)["flux_global_edit"]

    assert block["reference_hard_limit"] == 0  # type: ignore[index]


@pytest.mark.parametrize("hard", [FLUX2_KLEIN_MAX_REFERENCE_IMAGES + 1, 65, 101])
@pytest.mark.parametrize("mode", ["qualification"])
def test_a_global_limit_above_the_model_card_is_refused_at_load(
    project_root: Path, mode: str, hard: int
) -> None:
    payload = _with_global(_local(project_root), mode, hard, 1)

    with pytest.raises(ValidationError, match=_CEILING):
        LocalEditorSettings.model_validate(payload)


@pytest.mark.parametrize("hard", [0, 1, FLUX2_KLEIN_MAX_REFERENCE_IMAGES])
def test_a_global_limit_up_to_the_model_card_loads(project_root: Path, hard: int) -> None:
    # Non-default override: the profile's own value is 0.
    local = LocalEditorSettings.model_validate(
        _with_global(_local(project_root), "qualification", hard, min(hard, 1))
    )

    assert local.flux_global_edit is not None
    assert local.flux_global_edit.reference_hard_limit == hard


def test_the_global_ceiling_is_independent_of_the_native_reference_limit(
    project_root: Path,
) -> None:
    # No global <= native rule exists: a global limit above the native one (but within the
    # card) is as admissible as before this round.
    payload = _local(project_root)
    native = payload["reference_hard_limit"]
    assert isinstance(native, int) and native < FLUX2_KLEIN_MAX_REFERENCE_IMAGES

    local = LocalEditorSettings.model_validate(
        _with_global(payload, "qualification", FLUX2_KLEIN_MAX_REFERENCE_IMAGES, 1)
    )

    assert local.flux_global_edit is not None
    assert local.flux_global_edit.reference_hard_limit > native
