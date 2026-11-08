"""Reconstruct historical identities without the newly explicit editor polling leaf."""

from __future__ import annotations

from typing import Any

WORKER_POLL_EXCLUDE: dict[str, Any] = {
    "editor": {
        "local": {"worker_memory_poll_seconds"},
        "local_services": {"__all__": {"worker_memory_poll_seconds"}},
    }
}


def without_worker_memory_poll(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop only this migration's leaf; retain every other historical policy value."""
    editor = payload.get("editor")
    if editor is not None:
        for local in [editor.get("local"), *editor.get("local_services", {}).values()]:
            if local is not None and "worker_memory_poll_seconds" in local:
                value = local.pop("worker_memory_poll_seconds")
                assert value == (0.2 if local["deployment_mode"] == "managed_local" else None)
    return payload
