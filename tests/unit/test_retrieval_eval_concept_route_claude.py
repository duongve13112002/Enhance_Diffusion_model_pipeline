"""Tests of the Haiku selection arm of the concept-route spike (user decision 439).

Decision 1011 retired the ``concept_card`` escalation role that arm booked its calls under, so the
paid arm refuses to start on every profile; the pure parts (summary, LF hashing) stay tested.
No credential is read and no transport is opened.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.claude_settings import ClaudeSettings
from scripts.retrieval_eval import concept_route as route
from scripts.retrieval_eval import concept_route_claude as arm
from scripts.retrieval_eval import concept_route_cli as cli
from scripts.retrieval_eval.store import sha256_bytes, write_bound
from tests.unit.claude_fixtures import profile


def _configured(**caps: Any) -> ClaudeSettings:
    raw = profile()
    big = {"max_calls_per_job": 100, "max_calls_per_day": 100, "max_calls_per_key_per_day": 100}
    raw["escalation"]["budget"].update(big | caps)
    return ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("command_name", ["command_claude_preregister", "command_claude_select"])
def test_the_retired_arm_refuses_before_reading_inputs_or_opening_a_ledger(
    command_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a retired command must not read inputs or open a ledger")

    monkeypatch.setattr(cli, "_load_inputs", unexpected)
    monkeypatch.setattr("image_correction.config.load_runtime_settings", unexpected)
    monkeypatch.setattr("image_correction.claude_call_ledger.ClaudeCallLedger", unexpected)
    with pytest.raises(route.RouteError, match="concept_card escalation"):
        getattr(arm, command_name)(SimpleNamespace(vlm_profile="haiku.yaml"))
    assert not _configured().escalation.allows("concept_card")


def test_the_ledger_summary_counts_this_arm_and_what_is_left_of_the_ceiling() -> None:
    claude = _configured(max_calls_per_job=5, max_calls_per_day=5, max_calls_per_key_per_day=25)
    before = {
        "counts": {
            "job_consumed_or_held": 0,
            "successful_24h": 2,
            "no_response_24h": 0,
            "api_errors_24h": 1,
        }
    }
    after = {
        "counts": {
            "job_consumed_or_held": 7,
            "successful_24h": 9,
            "no_response_24h": 2,
            "api_errors_24h": 2,
        }
    }
    summary = arm.ledger_summary(before, after, claude)
    assert summary == {
        "dispatched": 10,
        "succeeded": 7,
        "failed": 3,
        "api_errors": 1,
        "no_response": 2,
        "per_key_ceiling": 25,
        "remaining_of_ceiling": 15,
    }


def test_the_preregistration_hash_is_taken_over_lf_normalised_bytes(tmp_path: Path) -> None:
    lf = b'{\n "a": 1\n}\n'
    crlf = lf.replace(b"\n", b"\r\n")
    path = tmp_path / "p.json"
    path.write_bytes(crlf)
    assert route.load_preregistration(path, sha256_bytes(lf)) == {"a": 1}
    with pytest.raises(route.RouteError, match="sha256"):
        route.load_preregistration(path, sha256_bytes(crlf))
    path.write_bytes(lf)
    assert route.load_preregistration(path, sha256_bytes(lf)) == {"a": 1}


def test_bound_manifests_and_json_files_are_written_with_lf(tmp_path: Path) -> None:
    write_bound(tmp_path / "run", "rows.jsonl", [{"a": 1}], {"kind": "x"})
    assert b"\r\n" not in (tmp_path / "run" / "manifest.json").read_bytes()
    cli._write_json(tmp_path / "x.json", {"a": [1, 2]})
    assert b"\r\n" not in (tmp_path / "x.json").read_bytes()
