"""Record the job scope a correction route states for a cloud source-mark inventory."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from image_correction.cloud_mark_judge import MarkJobScope


def stated_scopes(monkeypatch: pytest.MonkeyPatch, route_module: Any) -> list[MarkJobScope]:
    """Every scope ``route_module`` states from here on; its source marks stay off."""

    stated: list[MarkJobScope] = []

    def record(_resolved: Any, *, mark_scope: Callable[[], MarkJobScope]) -> None:
        scope = mark_scope()
        assert not scope.cancelled() and not scope.dispatch_cancelled()
        stated.append(scope)

    monkeypatch.setattr(route_module, "text_shadow_from_settings", record)
    return stated
