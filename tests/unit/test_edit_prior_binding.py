"""Replayed generation material must keep one interpretation through correction."""

from dataclasses import replace
from pathlib import Path

import pytest

from tests.unit.test_correction_gate import _gate_invocation
from tests.unit.test_correction_gate_prior import generation_ledger, with_prior


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("changed", ["ledger", "invocation"])
def test_internal_replay_cannot_reinterpret_the_request(
    tmp_path: Path, edit: bool, changed: str
) -> None:
    base = _gate_invocation(tmp_path)
    request = base.request.model_copy(update={"edit_job": "edit-v1" if edit else None})
    planning = base.planning.model_copy(update={"edit_instruction": edit})
    audit = replace(base.audit, request=request)
    gate = replace(base, request=request, planning=planning, audit=audit)
    ledger = generation_ledger().model_copy(update={"edit_job": request.edit_job})
    bound = with_prior(gate, ledger=ledger)
    with pytest.raises(ValueError, match="gate prior edit intent does not match"):
        if changed == "ledger":
            opposite = ledger.model_copy(update={"edit_job": None if edit else "edit-v1"})
            with_prior(gate, ledger=opposite)
        else:
            replace(bound, planning=planning.model_copy(update={"edit_instruction": not edit}))
