"""Dispatch-time re-validation cost: bounded work per check, never a weaker check.

Every automatic-reference check re-derives the stored review chain. One check shares
those derivations inside the call; nothing is carried to a later call, and the purge
state, rights expiry and registry reads stay live. These tests pin the work bound (store
opens and derivations, not wall clock), decision equivalence with the unshared path, and
revocation or expiry landing between two reads of one check.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

import image_correction
from image_correction.audit_plan import EditOperationKind
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionJobStore
from image_correction.reviewed_authorizations import (
    _EVALUATION_SCOPE,
    ReviewedExecutionRegistry,
)
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_auto_reference_use_guard import Attempt, attempt_for

OPERATIONS = (EditOperationKind.ADD, EditOperationKind.REPLACE)
# Store opens for one check on the shared path (measured: ADD 60, REPLACE 30) with
# headroom for unrelated additions. The unshared path measured 223 and 60, so a
# regression to per-read derivation fails.
OPEN_BOUND = {EditOperationKind.ADD: 80, EditOperationKind.REPLACE: 40}


@pytest.fixture(autouse=True)
def assert_source_origin() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(os.environ["PYTHONPATH"]).resolve())
    )


def _attempt(root: Path, operation: EditOperationKind) -> Attempt:
    return attempt_for(root, operation, composite=False)


def _check(attempt: Attempt) -> Any:
    assert attempt.prepared.use is not None
    return attempt.stored.registry._check_auto_reference_grant(attempt.prepared.use)


@contextmanager
def _count(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, int]]:
    """Count store opens and the three shared derivations; the wrapped calls still run."""

    counts = {"opens": 0, "placement": 0, "binding": 0, "load": 0}

    def wrap(owner: Any, name: str, key: str) -> None:
        original = getattr(owner, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            counts[key] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, counted)

    wrap(CorrectionJobStore, "_connection", "opens")
    wrap(ReviewedExecutionRegistry, "_resolve_placement", "placement")
    wrap(ReviewedExecutionRegistry, "_stored_review_binding_uncached", "binding")
    wrap(ReviewedExecutionRegistry, "_load_uncached", "load")
    yield counts


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_one_check_derives_each_chain_once_and_opens_boundedly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: EditOperationKind
) -> None:
    attempt = _attempt(tmp_path, operation)
    with _count(monkeypatch) as counts:
        _check(attempt)
    assert counts["load"] == 1
    assert counts["binding"] == 1
    # A job without a placement child resolves to None, which costs one query and is not shared.
    assert counts["placement"] <= (1 if operation is EditOperationKind.ADD else 3)
    assert counts["opens"] <= OPEN_BOUND[operation], counts
    assert _EVALUATION_SCOPE.get() is None


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_nothing_is_carried_from_one_check_to_the_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: EditOperationKind
) -> None:
    attempt = _attempt(tmp_path, operation)
    with _count(monkeypatch) as counts:
        _check(attempt)
        first = dict(counts)
        _check(attempt)
    # The second call re-reads and re-derives exactly as much as the first.
    assert {key: counts[key] - first[key] for key in counts} == first


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
@pytest.mark.parametrize("selector", ["owner", "blob_ids"])
def test_revocation_between_two_checks_is_seen(
    tmp_path: Path, operation: EditOperationKind, selector: str
) -> None:
    attempt = _attempt(tmp_path, operation)
    _check(attempt)
    revoke(attempt.stored, selector)
    with pytest.raises(AutoReferenceRevokedError):
        _check(attempt)


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
@pytest.mark.parametrize("selector", ["owner", "blob_ids"])
def test_revocation_between_reads_of_one_check_is_seen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: EditOperationKind,
    selector: str,
) -> None:
    """Revoke right after the first purge-state read; the shared derivations must not hide it."""

    attempt = _attempt(tmp_path, operation)
    store = attempt.stored.store
    original = store.auto_reference_purge_state
    fired: list[str] = []

    def revoke_after_first_read(job_id: str) -> str:
        state = original(job_id)
        if not fired:
            fired.append(state)
            revoke(attempt.stored, selector)
        return state

    monkeypatch.setattr(store, "auto_reference_purge_state", revoke_after_first_read)
    with pytest.raises(AutoReferenceRevokedError):
        _check(attempt)
    assert fired == ["none"]


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
def test_expiry_is_read_live_inside_one_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: EditOperationKind
) -> None:
    """Advance the clock after the derivations ran; the closing expiry reads still refuse."""

    attempt = _attempt(tmp_path, operation)
    registry = attempt.stored.registry
    base = registry._now
    after_binding = {"late": False}
    original = ReviewedExecutionRegistry._stored_review_binding_uncached

    def binding_then_late(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = original(self, *args, **kwargs)
        after_binding["late"] = True
        return result

    monkeypatch.setattr(
        ReviewedExecutionRegistry, "_stored_review_binding_uncached", binding_then_late
    )
    monkeypatch.setattr(
        registry,
        "_now",
        lambda: base() + (timedelta(days=3650) if after_binding["late"] else timedelta(0)),
    )
    with pytest.raises(AutoReferenceRevokedError):
        _check(attempt)


GRID = (
    "valid",
    "revoked_owner",
    "revoked_blob",
    "expired",
    "authorization_gone",
)


def _arrange(attempt: Attempt, state: str) -> None:
    registry = attempt.stored.registry
    if state == "revoked_owner":
        revoke(attempt.stored, "owner")
    elif state == "revoked_blob":
        revoke(attempt.stored, "blob_ids")
    elif state == "expired":
        base = registry._now
        registry._now = lambda: base() + timedelta(days=3650)
    elif state == "authorization_gone":
        # A claim the registry no longer recognises: the stored record is unrelated.
        grant = registry._auto_reference_grant(attempt.prepared.use)
        object.__setattr__(grant.authorization, "authorization_id", "authorization-missing")


def _outcome(call: Callable[[], Any]) -> tuple[str, str]:
    try:
        call()
    except Exception as error:
        return type(error).__name__, str(error)
    return "ok", ""


@pytest.mark.parametrize("operation", OPERATIONS, ids=lambda item: item.value)
@pytest.mark.parametrize("state", GRID)
def test_shared_and_unshared_checks_decide_alike(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: EditOperationKind,
    state: str,
) -> None:
    """The unshared path (no scope) is the pre-change behaviour; both must agree."""

    shared_attempt = _attempt(tmp_path / "shared", operation)
    plain_attempt = _attempt(tmp_path / "plain", operation)
    for attempt in (shared_attempt, plain_attempt):
        _arrange(attempt, state)
    shared = _outcome(lambda: _check(shared_attempt))
    with monkeypatch.context() as patch:
        patch.setattr(ReviewedExecutionRegistry, "_active_scope", lambda self: None)
        plain = _outcome(lambda: _check(plain_attempt))
    assert shared == plain
    assert (shared[0] == "ok") is (state == "valid")


def test_the_scope_is_per_call_context_and_thread(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path, EditOperationKind.REPLACE)
    registry = attempt.stored.registry
    seen: list[object] = []
    with registry._evaluation_scope():
        inner = _EVALUATION_SCOPE.get()
        assert inner is not None and inner.owner is registry
        with registry._evaluation_scope():
            assert _EVALUATION_SCOPE.get() is inner
        # Another registry (another store) never reads this registry's scope.
        foreign = _attempt(tmp_path / "foreign", EditOperationKind.REPLACE).stored.registry
        assert foreign._active_scope() is None
        thread = threading.Thread(target=lambda: seen.append(registry._active_scope()))
        thread.start()
        thread.join()
    assert seen == [None]
    assert _EVALUATION_SCOPE.get() is None
    with pytest.raises(AutoReferenceRevokedError), registry._evaluation_scope():
        revoke(attempt.stored, "owner")
        registry._check_auto_reference_grant(attempt.prepared.use)
    assert _EVALUATION_SCOPE.get() is None


def test_shared_derivations_are_keyed_by_every_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A different record, audit context or actor inside one scope is derived afresh."""

    attempt = _attempt(tmp_path, EditOperationKind.ADD)
    registry = attempt.stored.registry
    authorization = attempt.stored.authorization
    record = registry._store.get_authorization(authorization.authorization_id)
    assert record is not None
    with _count(monkeypatch) as counts, registry._evaluation_scope():
        first = registry._stored_review_binding(authorization.job_id, authorization.audit_context)
        again = registry._stored_review_binding(authorization.job_id, authorization.audit_context)
        assert again == first and again is not first
        again["sha256"] = "tampered"
        assert (
            registry._stored_review_binding(authorization.job_id, authorization.audit_context)
            == first
        )
        assert counts["binding"] == 1
        other = authorization.audit_context.model_copy(update={"original_prompt": "another prompt"})
        with pytest.raises(Exception, match="audit context binding changed"):
            registry._stored_review_binding(authorization.job_id, other)
        assert counts["binding"] == 2

        assert registry._load(record) is registry._load(record)
        assert counts["load"] == 1
        with pytest.raises(Exception, match="index"):
            registry._load(replace(record, request_sha256="0" * 64))
        assert counts["load"] == 2

        owned = registry.resolve_placement(authorization.job_id, actor_id=authorization.actor_id)
        assert owned is registry.resolve_placement(
            authorization.job_id, actor_id=authorization.actor_id
        )
        with pytest.raises(Exception, match="placement acceptance/claim binding changed"):
            registry.resolve_placement(authorization.job_id, actor_id="another-actor")
