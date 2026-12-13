"""Scoped model-count evidence for CPU doubles, keyed only by IDs and source hashes.

Builders register complete, explicitly authored ledger readings. Missing records stay absent;
no prompt prose, entity label, numeral or quote supplies a reading.
"""

import hashlib
from contextvars import ContextVar

import pytest

from image_correction import count_removal
from image_correction.language_fields import ledger_count_readings

_STATE = ContextVar("a2_count_model_fixture", default=None)
_REMOVAL_TASK = count_removal.removal_task


@pytest.fixture
def explicit_count_models(monkeypatch):
    import image_correction.correction_review_operator as operator

    token = _STATE.set({})
    monkeypatch.setattr(count_removal, "removal_task", removal_task)
    monkeypatch.setattr(operator, "removal_task", removal_task)
    try:
        yield
    finally:
        _STATE.reset(token)


def remember_model_ledger(ledger):
    state = _STATE.get()
    if state is None:
        # An unscoped caller creates no evidence; a later count check stays unverified.
        return
    readings = ledger_count_readings(ledger)
    for item in ledger.requirements:
        state.pop(item.id, None)
        if item.id in readings:
            state[item.id] = (hashlib.sha256(item.text.encode()).hexdigest(), readings[item.id])


def model_readings(plan):
    state = _STATE.get()
    if state is None or not hasattr(plan, "requirements"):
        return {}
    result = {}
    for item in plan.requirements:
        found = state.get(item.id)
        if found is not None and found[0] == hashlib.sha256(item.text.encode()).hexdigest():
            result[item.id] = found[1]
    return result


def removal_task(plan, region_id, candidates, *, width, height, readings=None, tie_break_policy):
    return _REMOVAL_TASK(
        plan,
        region_id,
        candidates,
        width=width,
        height=height,
        readings=model_readings(plan) if readings is None else readings,
        tie_break_policy=tie_break_policy,
    )


def count_bindings(plan):
    return count_removal.count_bindings(plan, model_readings(plan))


def stored_count_bindings(plan):
    return count_removal.stored_count_bindings(plan, model_readings(plan))
