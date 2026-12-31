"""Shared store pictures wired into the production edit path (T22b S9 part 2).

R-206, R-261, R-267. Labelled doubles only: synthetic pictures and bundles and an editor double
that records its request. The store, the registry, the allocation, the support assembly and the
prompt compilers are the real ones. Nothing here is live model evidence.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.correction_pipeline import CorrectionPipeline
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.unit import test_auto_reference_execution as execution
from tests.unit.test_storeedit import (
    BOTH,
    HAT,
    HAT_NAME,
    ROBE,
    ROBE_NAME,
    outcomes,
    two_item_store,
    two_item_support,
)
from tests.unit.test_support_assembly import SamExecutor, _mask

GENERATION = "gen-0123456789abcdef01234567"


def sent_request(stored: Any, support: Any, executor: SamExecutor) -> tuple[Any, Any]:
    """The one request the editor double receives, and the allocation that produced it."""

    routed, prepared = execution._prepare(stored, support, execution._resolved())
    work = assemble_correction_pipeline_input(
        routed,
        sam_executor=executor,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert work.support_status.value == "ready", work.support_reason_code
    seen: list[Any] = []

    def editor(request: Any, *_args: object) -> object:
        seen.append(request)
        raise RuntimeError("labelled double: the call is the observation")

    def unused(*_args: object) -> object:
        raise AssertionError("no verifier runs after a failed edit")

    CorrectionPipeline(
        editor=editor,  # type: ignore[arg-type]
        technical_verifier=unused,  # type: ignore[arg-type]
        visual_verifier=unused,  # type: ignore[arg-type]
        preservation=NATIVE_ONLY_PRESERVATION,
        auto_reference_store=stored.store,
    ).run(work)
    (request,) = seen
    return request, prepared


@pytest.mark.parametrize("route_max", [1, 4])
@pytest.mark.parametrize("masked", [False, True])
def test_the_freeze_of_a_generation_reaches_the_editor_of_its_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route_max: int, masked: bool
) -> None:
    executor = SamExecutor((_mask((1, 1, 5, 6)),))
    support = replace(
        two_item_support(executor, route_max=route_max), job_id=f"{GENERATION}-correction"
    )
    stored = two_item_store(tmp_path, support, monkeypatch, correction_of=GENERATION)
    if masked:
        support = replace(support, user_mask=_mask((2, 2, 5, 5)))
    request, prepared = sent_request(stored, support, executor)
    assert outcomes(prepared) == {(ROBE, BOTH): "sent", (HAT, BOTH): "sent"}
    (reference,) = request.references
    assert reference.subject == f"{ROBE_NAME}, {HAT_NAME}"
