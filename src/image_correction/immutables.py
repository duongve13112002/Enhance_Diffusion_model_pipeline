"""Deeply immutable collection helpers for validated public records."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any


def deep_freeze(value: Any) -> Any:
    """Return a defensive, recursively immutable copy of collection data."""

    if isinstance(value, Mapping):
        return MappingProxyType(
            {deep_freeze(key): deep_freeze(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return tuple(deep_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(deep_freeze(item) for item in value)
    return value


def deep_thaw(value: Any) -> Any:
    """Return JSON-serializable mutable containers from frozen record data."""

    if isinstance(value, Mapping):
        return {deep_thaw(key): deep_thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [deep_thaw(item) for item in value]
    if isinstance(value, frozenset):
        return [deep_thaw(item) for item in sorted(value, key=str)]
    return value
