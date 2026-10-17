"""Test doubles for the profile values ``service-signals/1`` reads (S1).

A resolved-profile double that reaches a served composition needs the ``signals`` block and the
``replication()`` answer the real ``RuntimeSettings`` gives. These are labelled doubles, never
evidence of a loaded profile.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from image_correction.service_signals import Replication


def signals_block(
    *, retry_after_seconds: int = 5, metrics_enabled: bool = False, ready_public: bool = False
) -> SimpleNamespace:
    return SimpleNamespace(
        retry_after_seconds=retry_after_seconds,
        metrics_enabled=metrics_enabled,
        ready_public=ready_public,
    )


def signal_settings(*, drain_deadline_seconds: int | None = None, **fields: Any) -> SimpleNamespace:
    """A settings double carrying the signal values plus any other fields the test needs.

    ``drain_deadline_seconds`` is ``None`` by default: the composition then has no drain, and
    its default runner refuses to serve (S2); a test of the served drain passes a value.
    """
    return SimpleNamespace(
        signals=signals_block(),
        replication=lambda: Replication(True, ()),
        scaling=SimpleNamespace(drain_deadline_seconds=drain_deadline_seconds),
        **fields,
    )
