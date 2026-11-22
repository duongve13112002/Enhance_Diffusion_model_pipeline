"""Shared fixtures for reviewed-fork tests under ``language_fields.mode: required``.

T-LANG-MODEL-FIRST (decision 588): a reviewed child earns non-removal authority only from the
model's checked fields plus a recorded second reader. The committed profiles keep ``off`` (every
segment removal-only), so a test that needs a non-removal edit builds the harness with
``language_fields=required_language_fields()`` and passes a labelled judge double. Nothing here is
live evidence; the doubles never speak for a model.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# The reviewer is the first reader, so no identity needs listing (a person typed the proposal).
HUMAN_REVIEWED_PACKET: dict[str, Any] = {
    "ledger_source": "reviewer_corrected",
    "plan_source": "reviewer_corrected",
    "planner_provider_id": "human-review",
    "planner_model_id": "reviewer-1",
}


def required_language_fields(
    *,
    authority: Sequence[tuple[str, str]] = (),
    reader: bool = True,
    timeout_seconds: float = 7.5,
    max_quote_characters: int = 64,
) -> dict[str, Any]:
    """A ``language_fields`` profile with the structure check on and the judge as second reader."""

    return {
        "mode": "required",
        "max_quote_characters": max_quote_characters,
        "authority": [
            {
                "provider_id": provider,
                "model": model,
                "report_path": "runs/r.json",
                "report_sha256": "0" * 64,
            }
            for provider, model in authority
        ],
        "reviewed_second_reader": {
            "mode": "judge" if reader else "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": timeout_seconds,
        },
        "model_text_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
        },
        "image_reader": {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
        },
    }


# The three leaves the labelled judge-reader fork variant may change, and their values. The
# profile validators tie them together: ``language_fields.mode off`` takes no judge reader, and
# a judge consumer reader requires ``knowledge.index.transfer_reader`` to match it.
JUDGE_READER_FORK_LEAVES: dict[tuple[str, ...], str] = {
    ("requirement_planner", "language_fields", "mode"): "required",
    ("requirement_planner", "language_fields", "model_text_reader", "mode"): "judge",
    ("knowledge", "index", "transfer_reader", "mode"): "judge",
}


def _leaves(value: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], Any]:
    if isinstance(value, dict):
        out: dict[tuple[str, ...], Any] = {}
        for key, item in value.items():
            out.update(_leaves(item, (*path, str(key))))
        return out
    return {path: value}


def judge_reader_fork_variant_test_only(resolved: Any, project_root: Any) -> Any:
    """Labelled test-only fork profile whose store reader matches ``fixture_store_policy()``.

    Fork fixtures carry stamps from the labelled store reader, while the committed profiles
    keep every reader ``off`` and so refuse them (``store_transfer_reader_policy_stale``). This
    variant re-validates a deep copy of the harness profile with exactly the
    ``JUDGE_READER_FORK_LEAVES`` changed and nothing else, and fails loudly unless the real
    resolution then yields ``fixture_store_policy()`` for both the consumer and the index reader.
    It never edits a committed profile, and the input settings stay unchanged.
    """
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy
    from tests.support.store_transfer import fixture_store_policy

    before = resolved.settings.model_dump(mode="python")
    payload = resolved.settings.model_dump(mode="python")
    for path, value in JUDGE_READER_FORK_LEAVES.items():
        node = payload
        for key in path[:-1]:
            node = node[key]
        if path[-1] not in node:
            raise KeyError("test-only fork variant: missing leaf " + ".".join(path))
        node[path[-1]] = value
    varied = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    old, new = _leaves(before), _leaves(varied.settings.model_dump(mode="python"))
    changed = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
    if not changed or not changed <= set(JUDGE_READER_FORK_LEAVES):
        raise ValueError(f"test-only fork variant changed other leaves: {sorted(changed)}")
    expected = fixture_store_policy()
    for index in (False, True):
        if configured_store_transfer_policy(varied, index=index) != expected:
            raise ValueError("test-only fork variant: store policy differs from the fixture")
    if resolved.settings.model_dump(mode="python") != before:
        raise AssertionError("test-only fork variant mutated its input settings")
    return varied


def affirmative_items(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add the checked polarity field to proposal items that carry none (negatives keep theirs)."""

    return [item if "polarity" in item else {**item, "polarity": "affirmative"} for item in items]
