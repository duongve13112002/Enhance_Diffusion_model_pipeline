"""Test-only residency reservations for owned-service tests (decision 636).

A real ``ResidencyReservation`` from a private registry, so tests that exercise service
lifecycle never share the production process registry. Specs here hold no heavy unit (the
doubles start no model); residency accounting itself is covered in test_wp8_residency.py.
"""

from __future__ import annotations

from collections.abc import Sequence

from image_correction.wp8_live_runtime import ServiceSpec
from image_correction.wp8_residency import (
    ResidencyRegistry,
    ResidencyReservation,
    reserve_residency,
    spec_key,
)


def unit_free_reservation(
    specs: Sequence[ServiceSpec], registry: ResidencyRegistry | None = None
) -> ResidencyReservation:
    """Reserve ``specs`` with no heavy units in ``registry`` (a fresh one by default)."""

    return reserve_residency(
        {spec_key(spec.command, spec.service_id): () for spec in specs},
        1,
        registry=ResidencyRegistry() if registry is None else registry,
    )
