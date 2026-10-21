"""Tests of the Haiku selection arm of the concept-route spike (user decision 439).

Labelled doubles: the Anthropic transport is a scripted fake that never opens a connection and
no credential is read; the project's own client and a real ClaudeCallLedger on a temporary
SQLite file are used, so the caps asserted here are the ledger's. No double is live evidence.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_settings import ClaudeSettings
from image_correction.claude_usd_budget import price_for
from scripts.retrieval_eval import concept_route as route
from scripts.retrieval_eval import concept_route_claude as arm
from scripts.retrieval_eval import concept_route_cli as cli
from scripts.retrieval_eval import concept_route_prompts as prompts
from scripts.retrieval_eval.store import sha256_bytes, store_root, write_bound
from tests.unit.claude_fixtures import (
    ROOT,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    client,
    message,
    paths,
    profile,
)
from tests.unit.test_retrieval_eval_concept_route import (
    _first_pick,
    _preregister,
    _Project,
    _select_arguments,
    _sha,
)

VALID = '{"picks": ["C1"], "reason": "r"}'
INVALID = '{"picks": ["C9"], "reason": "r"}'
JOB = "d439-test"


class ScriptedClient(FakeClient):
    """Transport double: replies in order, then a valid reply; an exception is raised."""

    def __init__(self, replies: list[Any]) -> None:
        super().__init__()
        self.replies = list(replies)

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        reply = self.replies.pop(0) if self.replies else VALID
        if isinstance(reply, Exception):
            raise reply
        return message(reply)


def _configured(**caps: Any) -> ClaudeSettings:
    raw = profile()
    escalation = raw["escalation"]
    escalation["enabled"] = True
    escalation["roles"]["concept_card"]["enabled"] = True
    escalation["triggers"]["per_request"].update(enabled=True, repair_attempts=1)
    big = {"max_calls_per_job": 100, "max_calls_per_day": 100, "max_calls_per_key_per_day": 100}
    escalation["budget"].update(big | caps)
    return ClaudeSettings.model_validate(raw)


def _with_budget(configured: ClaudeSettings, **caps: Any) -> ClaudeSettings:
    budget = configured.escalation.budget.model_copy(update=caps)
    escalation = configured.escalation.model_copy(update={"budget": budget})
    return configured.model_copy(update={"escalation": escalation})


def _run(
    root: Path,
    replies: list[Any],
    count: int,
    *,
    max_calls: int,
    configured: ClaudeSettings | None = None,
    max_consecutive: int = 3,
    repairs: int = 1,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], ScriptedClient, Any]:
    configured = configured or _configured()
    fake = ScriptedClient(replies)
    transport, ledger, _ = client(root, configured=configured, fake=fake)
    calls = [(f"q{index}", f"query {index}", ["C1", "C2"]) for index in range(count)]
    rows, run = asyncio.run(
        arm.run_arm(
            transport,
            calls,
            job_id=JOB,
            prompt=prompts.V01,
            pick_relations=(),
            max_reason=160,
            max_calls=max_calls,
            repair_attempts=repairs,
            max_consecutive_failures=max_consecutive,
            timeout=5.0,
            price=price_for(configured.escalation.budget.usd, configured.model_id),
            us_inference=False,
        )
    )
    return rows, run, fake, ledger


def test_every_first_call_is_priced_parsed_and_counted_by_the_ledger(tmp_path: Path) -> None:
    rows, run, fake, ledger = _run(tmp_path, [], 3, max_calls=10)
    assert [r["status"] for r in rows.values()] == ["parsed"] * 3
    assert all(r["picks"] == ["C1"] for r in rows.values())
    assert run == {"calls_made": 3, "stop": None, "aborted": None}
    assert len(fake.calls) == 3
    assert ledger.escalation_counts(JOB)["job_consumed_or_held"] == 3
    attempt = rows["q0"]["attempts"][0]
    assert attempt["call_id"] == f"{JOB}.q0.1" and float(attempt["settled_usd"]) > 0
    assert "temperature" not in fake.calls[0]


def test_repairs_follow_every_first_call_in_item_order(tmp_path: Path) -> None:
    replies = [VALID, INVALID, VALID, INVALID, VALID, VALID]
    rows, run, fake, _ = _run(tmp_path, replies, 4, max_calls=10)
    # q1 and q3 fail first; the replies are consumed in call order, so the repairs of q1 and q3
    # (the two valid replies at the end) can only come after the four first calls, in item order.
    assert [r["status"] for r in rows.values()] == ["parsed"] * 4
    assert [len(r["attempts"]) for r in rows.values()] == [1, 2, 1, 2]
    assert [a["call_id"] for a in rows["q1"]["attempts"]] == [f"{JOB}.q1.1", f"{JOB}.q1.2"]
    assert run["calls_made"] == 6 and len(fake.calls) == 6


def test_a_repair_is_made_once_and_a_second_failure_fails_the_row(tmp_path: Path) -> None:
    rows, _, fake, _ = _run(tmp_path, [INVALID, INVALID, INVALID], 1, max_calls=10)
    assert rows["q0"]["status"] == "failed" and rows["q0"]["picks"] == []
    assert len(rows["q0"]["attempts"]) == 2 and len(fake.calls) == 2
    assert rows["q0"]["failure_reason"] == "claude:response_failure"


def test_no_repair_without_the_profile_allowing_one(tmp_path: Path) -> None:
    rows, run, _, _ = _run(tmp_path, [INVALID], 1, max_calls=10, repairs=0)
    assert rows["q0"]["status"] == "failed" and run["calls_made"] == 1


def test_the_harness_cap_refuses_the_repair_and_the_row_fails(tmp_path: Path) -> None:
    rows, run, fake, _ = _run(tmp_path, [VALID, INVALID], 2, max_calls=2)
    assert rows["q0"]["status"] == "parsed" and rows["q1"]["status"] == "failed"
    assert rows["q1"]["failure_reason"] == "cap_reached" and len(rows["q1"]["attempts"]) == 1
    assert run["calls_made"] == 2 and len(fake.calls) == 2 and run["stop"] == "cap_reached"


def test_the_ledger_job_cap_stops_the_run_with_the_call_counted_once(tmp_path: Path) -> None:
    configured = _configured(max_calls_per_job=3, max_calls_per_day=3, max_calls_per_key_per_day=3)
    rows, run, fake, ledger = _run(
        tmp_path, [VALID, INVALID, VALID], 3, max_calls=100, configured=configured
    )
    # Three first calls use the whole job cap; the repair of q1 is refused by the ledger.
    assert run["stop"] == "budget_exhausted" and len(fake.calls) == 3
    assert rows["q1"]["status"] == "failed"
    assert rows["q1"]["attempts"][-1].get("escalation_failure") == "budget_exhausted"
    assert ledger.escalation_counts(JOB)["job_consumed_or_held"] == 3


def test_a_missing_reply_is_not_repaired_and_systemic_failures_stop_the_run(
    tmp_path: Path,
) -> None:
    boom = [RuntimeError("down")] * 6
    rows, run, fake, _ = _run(tmp_path, boom, 5, max_calls=100, max_consecutive=2)
    assert len(fake.calls) == 2 and run["stop"] == "systemic_failures"
    assert all(r["status"] == "failed" for r in rows.values())
    assert rows["q0"]["failure_reason"].startswith("no_repair:")
    assert rows["q4"]["failure_reason"] == "systemic_failures" and not rows["q4"]["attempts"]


@pytest.mark.parametrize("count", [0, 1, 3])
@pytest.mark.parametrize("max_calls", [0, 1, 2, 5])
@pytest.mark.parametrize("pattern", ["valid", "invalid", "mixed"])
def test_no_run_exceeds_its_cap_and_a_failed_row_never_holds_picks(
    tmp_path: Path, count: int, max_calls: int, pattern: str
) -> None:
    replies = {"valid": [], "invalid": [INVALID] * 8, "mixed": [INVALID, VALID, INVALID]}[pattern]
    root = tmp_path / f"{count}-{max_calls}-{pattern}"
    root.mkdir()
    rows, run, fake, ledger = _run(root, list(replies), count, max_calls=max_calls)
    assert len(fake.calls) == run["calls_made"] <= max_calls
    assert ledger.escalation_counts(JOB)["job_consumed_or_held"] == len(fake.calls)
    for row in rows.values():
        assert row["status"] in {"parsed", "failed"}
        assert (row["status"] == "parsed") == bool(row["picks"])
        assert len(row["attempts"]) <= 2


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


# --- commands ---------------------------------------------------------------------------------


class _Arm:
    """A scratch project with the Qwen pre-registration and run, and the Haiku inputs."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, replies: list[Any]) -> None:
        self.project = _Project(root, negative_score=0.2)
        self.root = root
        self.configured = _configured(
            max_calls_per_job=400, max_calls_per_day=400, max_calls_per_key_per_day=400
        )
        self.fake = ScriptedClient(replies)
        self.haiku = root / "configs" / "evaluation" / "haiku.local.yaml"
        self.haiku.write_text("claude: profile\n", encoding="utf-8")
        cards = root / "configs" / "evaluation" / "cards.yaml"
        shutil.copy(ROOT / "configs/evaluation/r3-concept-cards.example.yaml", cards)
        self.cards = str(cards)
        policy = SimpleNamespace(allow_cloud=True)
        resolved = SimpleNamespace(
            project_paths=paths(root), settings=SimpleNamespace(policy=policy)
        )
        monkeypatch.setattr(
            arm, "_claude_settings", lambda _arguments, _root: (resolved, self.configured)
        )

        def make_client(resolved_settings: Any, *, ledger: Any) -> ClaudeStageClient:
            return ClaudeStageClient(
                resolved_settings.project_paths,
                self.configured,
                ledger,
                DummySecretLoader(),  # type: ignore[arg-type]
                allow_cloud=True,
                client_factory=FakeFactory(self.fake),
            )

        monkeypatch.setattr(
            "image_correction.claude_runtime.claude_stage_client_from_settings", make_client
        )
        self.qwen_prereg, _ = _preregister(self.project)
        self.qwen_sha = _sha(self.qwen_prereg)
        monkeypatch.setattr(cli, "_run_calls", _first_pick)
        cli.command_select(_select_arguments(self.project, self.qwen_prereg, self.qwen_sha, "qwen"))
        self.reports = store_root(root) / "reports"

    def register(
        self, name: str = "haiku-prereg.json", job_id: str = JOB, **extra: Any
    ) -> tuple[Path, dict[str, Any]]:
        output = self.root / name
        result = arm.command_claude_preregister(
            self.project.arguments(
                vlm_profile=str(self.haiku),
                card_profile=self.cards,
                base_preregistration=str(self.qwen_prereg),
                base_preregistration_sha256=self.qwen_sha,
                job_id=job_id,
                max_consecutive_failures=3,
                output=str(output),
                **extra,
            )
        )
        return output, result

    def select_arguments(self, prereg: Path, sha: str, name: str, **extra: Any) -> Any:
        return self.project.arguments(
            vlm_profile=str(self.haiku),
            card_profile=self.cards,
            preregistration=str(prereg),
            preregistration_sha256=sha,
            call_timeout_seconds=5.0,
            output_dir=str(self.reports / name),
            **extra,
        )


def test_the_haiku_preregistration_binds_the_qwen_pool_bar_and_the_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    output, result = scratch.register()
    data = output.read_bytes()
    assert b"\r\n" not in data and result["sha256"] == _sha(output)
    prereg = json.loads(data)
    parent = json.loads(scratch.qwen_prereg.read_bytes())
    assert set(prereg) == set(route.PREREG_KEYS)
    assert prereg["pool"] == parent["pool"] and prereg["pass_bar"] == parent["pass_bar"]
    selection = prereg["selection"]
    assert (selection["route"], selection["role"], selection["job_id"]) == (
        "claude",
        "concept_card",
        JOB,
    )
    assert selection["prompt_sha256"] == route.SELECTION_PROMPT_SHA256
    assert selection["planned_calls"] == result["planned_calls"] > 0
    assert selection["attempts_per_row"] == 2 and "local_attempts" not in selection
    assert (
        selection["max_calls_per_job"] == 400
        and selection["base_preregistration_sha256"] == scratch.qwen_sha
    )
    assert prereg["inputs"]["vlm_stage"] == "concept_card"
    assert prereg["inputs"]["vlm_profile_sha256"] != parent["inputs"]["vlm_profile_sha256"]
    with pytest.raises(route.RouteError, match="written once"):
        scratch.register()


def test_the_haiku_preregistration_refuses_a_changed_input_or_a_wrong_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    rankings = scratch.project.pool_dir / cli.RANKINGS_NAME
    rankings.write_bytes(rankings.read_bytes() + b"\n")
    with pytest.raises(route.RouteError, match="rankings changed"):
        scratch.register("a.json")
    with pytest.raises(route.RouteError, match="sha256"):
        arm.command_claude_preregister(
            scratch.project.arguments(
                vlm_profile=str(scratch.haiku),
                card_profile=scratch.cards,
                base_preregistration=str(scratch.qwen_prereg),
                base_preregistration_sha256="0" * 64,
                job_id=JOB,
                max_consecutive_failures=3,
                output=str(tmp_path / "b.json"),
            )
        )


def test_select_runs_the_double_reports_against_qwen_and_prints_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    prereg, result = scratch.register()
    summary = arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "haiku"))
    planned = result["planned_calls"]
    assert summary["parsed"] == planned and summary["failed"] == 0
    assert summary["ledger"]["dispatched"] == planned and summary["ledger"]["failed"] == 0
    assert summary["ledger"]["remaining_of_ceiling"] == 400 - planned
    assert len(scratch.fake.calls) == planned
    manifest = (scratch.reports / "haiku" / "manifest.json").read_bytes()
    assert b"\r\n" not in manifest
    final = arm.command_claude_report(
        scratch.project.arguments(
            preregistration=str(prereg),
            preregistration_sha256=result["sha256"],
            selections_dir=str(scratch.reports / "haiku"),
            base_selections_dir=str(scratch.reports / "qwen"),
            output_dir=str(scratch.reports / "haiku-final"),
        )
    )
    assert final["verdict"] == "PASS" and final["gate"]["core_correct"] == 63
    report = json.loads((scratch.reports / "haiku-final" / "report.json").read_bytes())
    assert (
        report["per_class"]["pos_exact"]["haiku"]["n"]
        == report["per_class"]["pos_exact"]["qwen"]["n"]
    )
    assert report["false_matches"] == [] and report["cost"]["settled_usd_total"] != "0.000000"
    assert b"\r\n" not in (scratch.reports / "haiku-final" / "report.json").read_bytes()


def test_a_failed_row_fails_the_gate_even_with_no_false_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    prereg, result = scratch.register()
    # The first row fails its first call and its repair (the last call); every other call is valid.
    scratch.fake.replies = [INVALID] + [VALID] * (result["planned_calls"] - 1) + [INVALID]
    summary = arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "haiku"))
    assert summary["failed"] == 1 and summary["ledger"]["dispatched"] == result["planned_calls"] + 1
    final = arm.command_claude_report(
        scratch.project.arguments(
            preregistration=str(prereg),
            preregistration_sha256=result["sha256"],
            selections_dir=str(scratch.reports / "haiku"),
            base_selections_dir=str(scratch.reports / "qwen"),
            output_dir=str(scratch.reports / "haiku-final"),
        )
    )
    assert final["verdict"] == "FAIL" and "calls_failed" in final["gate"]["failing_reasons"]


def test_select_refuses_before_any_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    prereg, result = scratch.register()
    sha = result["sha256"]
    with pytest.raises(route.RouteError, match="missing"):
        arm.command_claude_select(scratch.select_arguments(tmp_path / "none.json", sha, "a"))
    with pytest.raises(route.RouteError, match="sha256"):
        arm.command_claude_select(scratch.select_arguments(prereg, "0" * 64, "b"))
    # The Qwen pre-registration is not the Claude arm's.
    with pytest.raises(route.RouteError, match="input changed"):
        arm.command_claude_select(
            scratch.select_arguments(scratch.qwen_prereg, scratch.qwen_sha, "c")
        )
    # A profile with another byte stream than the pre-registered one.
    scratch.haiku.write_text("claude: other\n", encoding="utf-8")
    with pytest.raises(route.RouteError, match="input changed"):
        arm.command_claude_select(scratch.select_arguments(prereg, sha, "d"))
    scratch.haiku.write_text("claude: profile\n", encoding="utf-8")
    # A profile value that differs from the pre-registered one.
    declared = scratch.configured
    scratch.configured = declared.model_copy(
        update={"max_output_tokens": declared.max_output_tokens + 1}
    )
    with pytest.raises(route.RouteError, match="differs"):
        arm.command_claude_select(scratch.select_arguments(prereg, sha, "e"))
    scratch.configured = _with_budget(declared, max_calls_per_job=99)
    with pytest.raises(route.RouteError, match="differs"):
        arm.command_claude_select(scratch.select_arguments(prereg, sha, "f"))
    assert scratch.fake.calls == []


def test_select_refuses_a_rights_class_without_cloud_vlm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    prereg, result = scratch.register()
    card = Path(scratch.cards)
    card.write_text(
        card.read_text(encoding="utf-8").replace("[local_vlm, cloud_vlm]", "[local_vlm]"),
        encoding="utf-8",
    )
    with pytest.raises(route.RouteError, match="cloud_vlm"):
        arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "x"))
    with pytest.raises(route.RouteError, match="cloud_vlm"):
        scratch.register("again.json")
    assert scratch.fake.calls == []


def test_select_refuses_a_second_run_of_the_same_job_and_an_existing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    prereg, result = scratch.register()
    arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "haiku"))
    made = len(scratch.fake.calls)
    with pytest.raises(route.RouteError, match="written once"):
        arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "haiku"))
    with pytest.raises(route.RouteError, match="clean window"):
        arm.command_claude_select(scratch.select_arguments(prereg, result["sha256"], "again"))
    assert len(scratch.fake.calls) == made


def test_select_refuses_a_job_that_does_not_fit_the_rolling_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = _Arm(tmp_path, monkeypatch, [])
    planned = scratch.register()[1]["planned_calls"]
    # Room for one job and a few calls more: the second job of the same day does not fit.
    tight = planned + 5
    scratch.configured = _configured(
        max_calls_per_job=tight, max_calls_per_day=tight, max_calls_per_key_per_day=tight
    )
    first, first_result = scratch.register("one.json", "d439-one")
    second, second_result = scratch.register("two.json", "d439-two")
    arm.command_claude_select(scratch.select_arguments(first, first_result["sha256"], "one"))
    made = len(scratch.fake.calls)
    with pytest.raises(route.RouteError, match="clean window"):
        arm.command_claude_select(scratch.select_arguments(second, second_result["sha256"], "two"))
    assert len(scratch.fake.calls) == made


# --- LF hashing and writes ----------------------------------------------------------------------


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
