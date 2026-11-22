"""The A2 CPU model double cannot recover readings from prose or stale source text."""

from types import SimpleNamespace

import pytest

from tests.support.count_model_context import (  # noqa: F401
    explicit_count_models,
    model_readings,
    remember_model_ledger,
)
from tests.unit.test_count_removal import T1_PROMPT, count_plan, t1_ledger


def test_unscoped_model_evidence_is_absent():
    assert model_readings(SimpleNamespace(requirements=())) == {}


@pytest.mark.usefixtures("explicit_count_models")
def test_a_missing_model_record_stays_absent():
    plan = SimpleNamespace(requirements=(SimpleNamespace(id="unknown", text="two cups"),))
    assert model_readings(plan) == {}


@pytest.mark.usefixtures("explicit_count_models")
def test_a_changed_source_text_cannot_reuse_an_explicit_fixture_reading():
    ledger = t1_ledger()
    remember_model_ledger(ledger)
    plan = count_plan(ledger, T1_PROMPT)
    assert model_readings(plan)[plan.requirements[0].id].value == 2
    changed = plan.model_copy(
        update={
            "requirements": (
                plan.requirements[0].model_copy(update={"text": "東京15"}),
                *plan.requirements[1:],
            )
        }
    )
    assert plan.requirements[0].id not in model_readings(changed)
