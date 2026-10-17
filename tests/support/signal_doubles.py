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


def signal_settings(**fields: Any) -> SimpleNamespace:
    """A settings double carrying the signal values plus any other fields the test needs."""
    return SimpleNamespace(
        signals=signals_block(), replication=lambda: Replication(True, ()), **fields
    )
