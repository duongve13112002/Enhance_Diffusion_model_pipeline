"""Reconstruct historical payloads by removing only approved queue configuration leaves."""

from tests.support.hardcode_profile_history import without_worker_memory_poll
from tests.support.qualification import TEST_FIXTURE_PLAN


def without_store_transfer_reader(payload):
    """Undo only the approved stamp-policy leaves, with an exact shipped-value witness."""
    knowledge = payload.get("knowledge")
    if knowledge is not None:
        store_reader = knowledge["index"].pop("transfer_reader")
        assert store_reader == {
            "mode": "off",
            "provider_id": "local",
            "role": "audit",
            "require_different_model": False,
            "timeout_seconds": 30.0,
            "max_calls": 1,
            "max_envelope_bytes": payload.get("requirement_planner", {}).get(
                "max_response_bytes", payload["verification"]["max_response_bytes"]
            ),
        }
    return payload


def without_fixture_plan(payload):
    """Undo approved fixture/reader/poll leaves only for historical identity assertions."""
    without_store_transfer_reader(payload)
    # HARNESS-1 states today's rule (no missed resource sample allowed) in every profile.
    assert payload["qualification"].pop("max_consecutive_missed_samples", 0) == 0
    assert payload["qualification"].pop("fixture_plan") == TEST_FIXTURE_PLAN.model_dump(mode="json")
    fields = payload.get("requirement_planner", {}).get("language_fields")
    if fields is not None:
        reader = fields.pop("model_text_reader")
        assert reader["mode"] == "off"
        assert set(reader) == {
            "mode",
            "provider_id",
            "role",
            "require_different_model",
            "timeout_seconds",
            "max_calls",
            "max_unbound_rereads",
        }
    return without_worker_memory_poll(payload)


def without_fixture_plan_bytes(data):
    """Remove the exact added YAML block; every other historical byte stays checked."""
    lines = data.splitlines(keepends=True)
    missed = [line for line in lines if line.startswith(b"  max_consecutive_missed_samples:")]
    assert [line.rstrip(b"\r\n") for line in missed] in (
        [],
        [b"  max_consecutive_missed_samples: 0"],
    )
    lines = [line for line in lines if line not in missed]
    starts = [
        index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == b"    transfer_reader:"
    ]
    if starts:
        assert len(starts) == 1
        start = starts[0]
        end = start + 1
        while end < len(lines) and lines[end].startswith(b"      "):
            end += 1
        assert end - start == 8
        assert lines[start + 1].strip() == b'mode: "off"'
        lines = lines[:start] + lines[end:]
    starts = [
        index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == b"  fixture_plan:"
    ]
    if starts:
        assert len(starts) == 1
        start = starts[0]
        end = start + 1
        while end < len(lines) and lines[end].startswith(b"    "):
            end += 1
        lines = lines[:start] + lines[end:]
    starts = [
        index
        for index, line in enumerate(lines)
        if line.rstrip(b"\r\n") == b"    model_text_reader:"
    ]
    if starts:
        assert len(starts) == 1
        start = starts[0]
        end = start + 1
        while end < len(lines) and lines[end].startswith(b"      "):
            end += 1
        assert end - start == 8
        assert lines[start + 1].strip() == b'mode: "off"'
        lines = lines[:start] + lines[end:]
    return b"".join(lines)
