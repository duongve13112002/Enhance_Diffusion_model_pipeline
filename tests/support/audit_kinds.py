"""Test-only: the committed ``requirement_planner.audit_not_applicable_kinds`` (decision 930).

Every committed profile lists these kinds; tests that render or parse the observation-first
verdict call pass them explicitly, because the audit never assumes a default. The value is read
from the tracked dev profile, so the tests follow the committed choice instead of copying it.
"""

from __future__ import annotations

from pathlib import Path

import yaml


def _committed_kinds() -> tuple[str, ...]:
    profile = Path(__file__).resolve().parents[2].joinpath("configs", "dev.yaml")
    document = yaml.safe_load(profile.read_text(encoding="utf-8"))
    kinds = document["requirement_planner"]["audit_not_applicable_kinds"]
    if not isinstance(kinds, list) or not all(isinstance(kind, str) for kind in kinds):
        raise TypeError("dev.yaml audit_not_applicable_kinds must be a list of kind names")
    return tuple(kinds)


COMMITTED_AUDIT_NA_KINDS: tuple[str, ...] = _committed_kinds()


def audit_kinds_for(protocol: str) -> tuple[str, ...] | None:
    """The ``QwenAuditService`` argument: kinds for observation-first, ``None`` otherwise."""

    return COMMITTED_AUDIT_NA_KINDS if protocol == "observation_first_v1" else None
