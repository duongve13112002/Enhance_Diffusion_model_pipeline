"""Decision 551: the opt-in saved failing planner reply, its switch and its offline replay.

Every reply comes from a labelled test double (a scripted provider, a fake Claude SDK client, the
merged transport double); nothing here is evidence of any live model.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_settings import CLAUDE_PROVIDER_ID
from image_correction.config import PlannerSchemaFailureCaptureSettings, RequirementPlannerSettings
from image_correction.merged_vlm_service import MergedVlmService
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.planner_failure_capture import (
    CAPTURE_SCHEMA_VERSION,
    FailedReply,
    PlannerFailureCapture,
    _record,
    planner_failure_capture_from_settings,
)
from image_correction.planner_failure_replay import (
    load_saved_reply,
    replay_saved_reply,
)
from image_correction.planner_schema_diagnostics import PlannerSchemaClassification
from image_correction.requirement_ledger import PlannerAttemptOutcome, RequirementPlannerPayload
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.support.tracked_configs import tracked_configs
from tests.unit.claude_fixtures import FakeClient, client, message, request
from tests.unit.merged_vlm_service_doubles import (
    FAST,
    GEN_PROMPT,
    TransportDouble,
    fast_planning,
    step_for,
)
from tests.unit.merged_vlm_service_doubles import (
    settings as merged_settings,
)
from tests.unit.test_merged_vlm_service import CAT, GOLD, HAT
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = "./runs/planner-schema-failures"
SECRET_EXCERPT = "PRIVATE_EXCERPT_SENTINEL"
# A reply the payload model refuses: a requested-edit flag on a non-negative item (the live
# 2026-10-31 demo-2 shape, inferred from source, not read from the lost reply).
FLAGGED = json.dumps(
    {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": SECRET_EXCERPT, "requested_edit": True}
        ],
    }
)
BLANK = json.dumps(
    {
        "contract_version": "3",
        "requirements": [{"segment": 0, "kind": "entity", "excerpt": "   "}],
    }
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _capture(root: Path, directory: str = DIRECTORY) -> PlannerFailureCapture:
    return PlannerFailureCapture(ProjectPaths(root), directory)


def _saved(root: Path) -> list[Path]:
    folder = root / "runs/planner-schema-failures"
    return sorted(folder.glob("*")) if folder.exists() else []


def _failed(text: str = FLAGGED, **changes: Any) -> FailedReply:
    values: dict[str, Any] = {
        "content": text,
        "sha256": _sha(text),
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "call_id": "call-1",
        "attempt": "first",
        "path": "claude",
        "classification": PlannerSchemaClassification(
            "payload_validation", ("requirements.item",), ("requested_edit_not_negative",)
        ),
    }
    values.update(changes)
    return FailedReply(**values)


# ------------------------------------------------------------------ the profile switch


def _planner_raw() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    planner = copy.deepcopy(raw["requirement_planner"])
    # Decision 1011: a standalone planner block names its backend (a profile compiles it from the
    # ``edit_planner`` binding).
    planner["planner_provider_id"] = "local"
    return planner


def test_every_committed_profile_declares_the_switch_off() -> None:
    seen = 0
    # Tracked profiles only: an ignored machine-local profile may switch capture on.
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("requirement_planner") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "sqlite_driver" not in block:
            continue  # An overlay or a profile without a planner block.
        seen += 1
        assert block["schema_failure_capture"] == {"enabled": False, "directory": DIRECTORY}, path
    assert seen >= 21


def test_the_switch_can_be_turned_on_with_another_directory() -> None:
    raw = _planner_raw()
    raw["schema_failure_capture"] = {"enabled": True, "directory": "runs/elsewhere/failures"}
    settings = RequirementPlannerSettings.model_validate(raw)
    assert settings.schema_failure_capture.enabled is True
    assert settings.schema_failure_capture.directory == "runs/elsewhere/failures"


def test_a_missing_or_invalid_switch_is_refused() -> None:
    raw = _planner_raw()
    del raw["schema_failure_capture"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        RequirementPlannerSettings.model_validate(raw)
    for value in ({"enabled": False}, {"directory": DIRECTORY}):
        with pytest.raises(ValidationError, match="every setting explicitly"):
            PlannerSchemaFailureCaptureSettings.model_validate(value)
    for enabled in ("yes", 1, None, "false"):
        with pytest.raises(ValidationError):
            PlannerSchemaFailureCaptureSettings.model_validate(
                {"enabled": enabled, "directory": DIRECTORY}
            )
    with pytest.raises(ValidationError):  # An unknown key is refused too.
        PlannerSchemaFailureCaptureSettings.model_validate(
            {"enabled": True, "directory": DIRECTORY, "max_bytes": 5}
        )


@pytest.mark.parametrize(
    "directory",
    [
        "../outside",
        "runs/../outside",
        "/abs/runs/x",
        "C:/runs/x",
        "configs/x",
        "runs",
        "./runs",
        "runs/a:b",
        "",
        ".tmp/failures",
    ],
)
def test_a_directory_outside_runs_is_refused(directory: str) -> None:
    with pytest.raises(ValidationError):
        PlannerSchemaFailureCaptureSettings.model_validate(
            {"enabled": True, "directory": directory}
        )


def test_the_factory_builds_a_writer_only_when_the_switch_is_on(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)

    def planner(enabled: bool) -> Any:
        return SimpleNamespace(
            schema_failure_capture=PlannerSchemaFailureCaptureSettings(
                enabled=enabled, directory=DIRECTORY
            )
        )

    assert planner_failure_capture_from_settings(paths, None) is None
    assert planner_failure_capture_from_settings(paths, planner(False)) is None
    assert isinstance(
        planner_failure_capture_from_settings(paths, planner(True)), PlannerFailureCapture
    )
    assert not (tmp_path / "runs").exists()  # Composition creates nothing.


# ------------------------------------------------------------------ the writer


def test_one_record_per_digest_with_identity_and_classification(tmp_path: Path) -> None:
    capture = _capture(tmp_path)
    assert capture.save(_failed(), max_bytes=10_000) == "written"
    (path,) = _saved(tmp_path)
    assert path.name == f"{_sha(FLAGGED)}.json"
    record = json.loads(path.read_bytes())
    assert record == {
        "schema_version": CAPTURE_SCHEMA_VERSION,
        "response_sha256": _sha(FLAGGED),
        "provider_id": "claude",
        "model_id": "claude-haiku-5-5",
        "call_id": "call-1",
        "attempt": "first",
        "path": "claude",
        "planner_payload_version": "5",
        "failure_code": None,
        "classification": {
            "category": "payload_validation",
            "locations": ["requirements.item"],
            "codes": ["requested_edit_not_negative"],
        },
        "response_text": FLAGGED,
    }


def test_an_existing_record_is_never_overwritten(tmp_path: Path) -> None:
    capture = _capture(tmp_path)
    assert capture.save(_failed(), max_bytes=10_000) == "written"
    (path,) = _saved(tmp_path)
    before = path.read_bytes()
    assert capture.save(_failed(attempt="repair", call_id="call-2"), max_bytes=10_000) == "exists"
    assert path.read_bytes() == before


def test_an_oversized_or_mislabelled_reply_writes_nothing(tmp_path: Path) -> None:
    capture = _capture(tmp_path)
    record_size = len(_record(_failed()))
    assert capture.save(_failed(), max_bytes=record_size - 1) == "too_large"
    assert capture.save(_failed(sha256="0" * 64), max_bytes=10_000) == "failed"
    assert capture.save(_failed(sha256="../../escape"), max_bytes=10_000) == "failed"
    assert _saved(tmp_path) == []
    assert capture.save(_failed(), max_bytes=record_size) == "written"  # The bound is inclusive.


def test_the_bound_is_on_the_saved_record_not_the_reply_text(tmp_path: Path) -> None:
    # ASCII escapes make the record about 3x a non-ASCII reply (10,000 bytes gave 30,273).
    text = "é" * 100
    reply = _failed(text)
    record_size = len(_record(reply))
    assert len(text.encode()) < 300 < record_size  # Reply under the bound, record over it.
    capture = _capture(tmp_path)
    assert capture.save(reply, max_bytes=300) == "too_large"
    assert _saved(tmp_path) == []
    assert capture.save(reply, max_bytes=record_size) == "written"
    (path,) = _saved(tmp_path)
    assert path.stat().st_size == record_size


def test_a_write_error_is_a_label_and_never_an_exception(tmp_path: Path) -> None:
    (tmp_path / "runs").write_text("a file where the directory should be", encoding="utf-8")
    assert _capture(tmp_path).save(_failed(), max_bytes=10_000) == "failed"


def _link(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this account cannot create a symlink")


def test_a_directory_that_resolves_outside_the_project_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    (root / "runs").mkdir(parents=True)
    outside.mkdir()
    _link(root / "runs/planner-schema-failures", outside)
    with pytest.raises(ProjectPathError):
        _capture(root)  # Refused at composition.
    # A link planted after composition is caught at the write.
    # A junction is removed with rmdir; a POSIX directory symlink only with unlink.
    if sys.platform == "win32":
        (root / "runs/planner-schema-failures").rmdir()
    else:
        (root / "runs/planner-schema-failures").unlink()
    capture = _capture(root)
    _link(root / "runs/planner-schema-failures", outside)
    assert capture.save(_failed(), max_bytes=10_000) == "failed"
    assert list(outside.iterdir()) == []


def test_the_record_holds_no_credential_header_or_request(tmp_path: Path) -> None:
    _capture(tmp_path).save(_failed(), max_bytes=10_000)
    (path,) = _saved(tmp_path)
    keys = set(json.loads(path.read_bytes()))
    assert keys == {
        "schema_version",
        "response_sha256",
        "provider_id",
        "model_id",
        "call_id",
        "attempt",
        "path",
        "planner_payload_version",
        "failure_code",
        "classification",
        "response_text",
    }
    assert SECRET_EXCERPT not in repr(_failed())


# ------------------------------------------------------------------ the Claude client path


@pytest.mark.asyncio
async def test_a_refused_claude_planner_reply_is_saved_through_the_client(tmp_path: Path) -> None:
    transport, ledger, _ = client(
        tmp_path,
        fake=FakeClient(message(FLAGGED)),
        failure_capture=_capture(tmp_path),
    )
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(
            request(role="planner", call_id="claude-planner:abc:repair", attempt="repair"),
            RequirementPlannerPayload.model_validate,
        )
    error = raised.value
    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert error.schema_capture == "written"
    assert error.schema_classification is not None
    assert error.schema_classification.codes == ("requested_edit_not_negative",)
    (path,) = _saved(tmp_path)
    record = json.loads(path.read_bytes())
    assert path.name == f"{_sha(FLAGGED)}.json" == f"{error.response_sha256}.json"
    assert record["response_text"] == FLAGGED
    assert record["call_id"] == "claude-planner:abc:repair" and record["attempt"] == "repair"
    assert record["path"] == "claude" and record["provider_id"] == CLAUDE_PROVIDER_ID
    assert record["model_id"] == transport.settings.model_id
    assert record["classification"]["codes"] == ["requested_edit_not_negative"]
    from tests.unit.claude_fixtures import DUMMY_KEY

    assert DUMMY_KEY.encode() not in path.read_bytes()
    assert ledger.counts()["successful"] == 1  # Saving never changes the call accounting.


@pytest.mark.asyncio
async def test_the_claude_client_writes_nothing_when_the_switch_is_off(tmp_path: Path) -> None:
    transport, _, _ = client(tmp_path, fake=FakeClient(message(FLAGGED)))
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    assert raised.value.schema_capture is None and raised.value.schema_classification is not None
    assert not (tmp_path / "runs/planner-schema-failures").exists()


@pytest.mark.asyncio
async def test_another_role_or_a_valid_reply_is_never_saved(tmp_path: Path) -> None:
    transport, _, _ = client(
        tmp_path, fake=FakeClient(message(FLAGGED)), failure_capture=_capture(tmp_path)
    )
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(
            request(role="verification"), RequirementPlannerPayload.model_validate
        )
    assert raised.value.schema_capture is None
    assert _saved(tmp_path) == []


@pytest.mark.asyncio
async def test_a_failed_claude_save_does_not_change_the_failure(tmp_path: Path) -> None:
    (tmp_path / "runs").write_text("not a directory", encoding="utf-8")
    # ``client`` needs the ledger directory under runs/, so the broken folder is the capture's own.
    broken = _capture(tmp_path, "./runs/planner-schema-failures")
    root = tmp_path / "project"
    root.mkdir()
    transport, _, _ = client(root, fake=FakeClient(message(FLAGGED)), failure_capture=broken)
    with pytest.raises(PlannerProviderError) as raised:
        await transport.complete(request(role="planner"), RequirementPlannerPayload.model_validate)
    assert raised.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert raised.value.schema_capture == "failed"
    assert raised.value.response_sha256 == _sha(FLAGGED)


def test_a_capture_label_needs_a_classification() -> None:
    with pytest.raises(ValueError, match="needs its schema classification"):
        PlannerProviderError(
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            response_sha256="a" * 64,
            schema_capture="written",
        )


# ------------------------------------------------------------------ the local planner path


def _plan(provider: ScriptedProvider, capture: PlannerFailureCapture | None) -> Any:
    return make_requirement_planner_service(
        qwen=provider,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
        failure_capture=capture,
    ).plan(invocation(raw="red cup table"))


@pytest.mark.asyncio
async def test_both_failing_local_attempts_are_saved_and_outcome_is_unchanged(
    tmp_path: Path,
) -> None:
    saved = await _plan(
        ScriptedProvider(PlannerProviderKind.LOCAL, [FLAGGED, BLANK]), _capture(tmp_path)
    )
    plain = await _plan(ScriptedProvider(PlannerProviderKind.LOCAL, [FLAGGED, BLANK]), None)
    assert saved.decision is plain.decision is PlannerServiceDecision.NEEDS_REVIEW
    attempts = saved.ledger.planner_attempts
    assert [a.schema_failure_capture for a in attempts] == ["written", "written"]
    assert [a.schema_error_codes for a in attempts] == [
        ("requested_edit_not_negative",),
        ("excerpt_blank",),
    ]
    assert [a.schema_failure_capture for a in plain.ledger.planner_attempts] == [None, None]
    names = {p.name for p in _saved(tmp_path)}
    assert names == {f"{_sha(FLAGGED)}.json", f"{_sha(BLANK)}.json"}
    by_attempt = {
        json.loads(p.read_bytes())["attempt"]: json.loads(p.read_bytes()) for p in _saved(tmp_path)
    }
    assert set(by_attempt) == {"first", "repair"}
    assert by_attempt["first"]["path"] == "local" and by_attempt["first"]["call_id"] is None


@pytest.mark.asyncio
async def test_an_identical_repair_reply_is_an_existing_record(tmp_path: Path) -> None:
    result = await _plan(
        ScriptedProvider(PlannerProviderKind.LOCAL, [FLAGGED, FLAGGED]), _capture(tmp_path)
    )
    assert [a.schema_failure_capture for a in result.ledger.planner_attempts] == [
        "written",
        "exists",
    ]
    assert len(_saved(tmp_path)) == 1


@pytest.mark.asyncio
async def test_a_failed_local_save_leaves_the_planning_result_alone(tmp_path: Path) -> None:
    (tmp_path / "runs").write_text("not a directory", encoding="utf-8")
    broken = _capture(tmp_path)
    result = await _plan(ScriptedProvider(PlannerProviderKind.LOCAL, [FLAGGED, BLANK]), broken)
    plain = await _plan(ScriptedProvider(PlannerProviderKind.LOCAL, [FLAGGED, BLANK]), None)
    assert result.decision is plain.decision
    assert [a.schema_failure_capture for a in result.ledger.planner_attempts] == ["failed"] * 2
    assert [a.schema_error_codes for a in result.ledger.planner_attempts] == [
        a.schema_error_codes for a in plain.ledger.planner_attempts
    ]


# ------------------------------------------------------------------ the merged path


def _bad_plan_double() -> MergedVlmDouble:
    plan = {
        "coverage_complete": True,
        "requirements": [
            {
                "segment": 0,
                "kind": "entity",
                "excerpt": "red cat",
                "atomic": True,
                "change_kind": "object_add",
                "requested_edit": True,
            }
        ],
        "non_visual": [],
        "source_selectors": [],
    }
    return MergedVlmDouble.oracle(GOLD, prompt="a red cat", plan=plan)


@pytest.mark.asyncio
async def test_a_refused_merged_plan_is_saved_with_its_closed_code(tmp_path: Path) -> None:
    service = MergedVlmService(
        transport=TransportDouble(default=_bad_plan_double()),
        settings=merged_settings(**FAST),
        planning=fast_planning(),
        failure_capture=_capture(tmp_path),
        order_check=None,
    )
    outcome = await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
    assert not outcome.ledger_trusted
    labels = [a.schema_failure_capture for a in outcome.ledger.planner_attempts]
    assert labels[0] == "written" and set(labels) <= {"written", "exists"}
    records = [json.loads(p.read_bytes()) for p in _saved(tmp_path)]
    assert len(records) == 1
    record = records[0]
    assert record["path"] == "merged" and record["failure_code"] == "plan_invalid"
    assert record["attempt"] == "first"
    assert record["classification"]["codes"] == ["requested_edit_not_negative"]
    assert json.loads(record["response_text"])["plan"]["requirements"][0]["excerpt"] == "red cat"


@pytest.mark.asyncio
async def test_the_merged_service_writes_nothing_when_the_switch_is_off(tmp_path: Path) -> None:
    service = MergedVlmService(
        transport=TransportDouble(default=_bad_plan_double()),
        settings=merged_settings(**FAST),
        planning=fast_planning(),
        order_check=None,
    )
    outcome = await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
    assert all(a.schema_failure_capture is None for a in outcome.ledger.planner_attempts)
    assert not (tmp_path / "runs").exists()


@pytest.mark.asyncio
async def test_a_merged_reply_over_the_bound_is_not_saved_or_labelled(tmp_path: Path) -> None:
    service = MergedVlmService(
        transport=TransportDouble(default=_bad_plan_double()),
        settings=merged_settings(**FAST),
        planning=fast_planning(max_response_bytes=64),
        failure_capture=_capture(tmp_path),
        order_check=None,
    )
    outcome = await service.run(step_for(GEN_PROMPT, concepts=[CAT, HAT]))
    assert outcome.failure == "response_too_large"
    assert all(a.schema_failure_capture is None for a in outcome.ledger.planner_attempts)
    assert _saved(tmp_path) == []


# ------------------------------------------------------------------ the offline replay


def _script() -> Any:
    spec = importlib.util.spec_from_file_location(
        "replay_planner_schema_failure", ROOT / "scripts/replay_planner_schema_failure.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_record(tmp_path: Path, text: str, **changes: Any) -> Path:
    assert _capture(tmp_path).save(_failed(text, **changes), max_bytes=100_000) == "written"
    return next(p for p in _saved(tmp_path) if p.name == f"{_sha(text)}.json")


def test_the_replay_prints_codes_types_and_locations_but_no_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_record(tmp_path, FLAGGED)
    code = _script().main(
        [str(path.relative_to(tmp_path)), "--max-response-bytes", "10000"], root=tmp_path
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "replay_category: payload_validation" in out
    assert "codes: requested_edit_not_negative" in out
    assert (
        "error: type=planner_item_flag location=requirements.0 code=requested_edit_not_negative"
        in out
    )
    assert f"response_sha256: {_sha(FLAGGED)}" in out and "call_id: call-1" in out
    assert SECRET_EXCERPT not in out


def test_the_replay_reads_a_merged_record_through_the_plan_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = json.dumps(
        {
            "plan": {
                "requirements": [
                    {"segment": 0, "kind": "entity", "excerpt": "cat", "requested_edit": True}
                ],
                "non_visual": [],
            }
        }
    )
    path = _write_record(tmp_path, text, path="merged", failure_code="plan_invalid")
    assert (
        _script().main(
            [str(path.relative_to(tmp_path)), "--max-response-bytes", "10000"], root=tmp_path
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "codes: requested_edit_not_negative" in out and "type=planner_item_flag" in out


def test_the_replay_round_trips_a_lone_surrogate(tmp_path: Path) -> None:
    text = '{"requirements":[{"segment":0,"kind":"entity","excerpt":"\\ud800"}]}'
    path = _write_record(tmp_path, text)
    saved = load_saved_reply(path.read_bytes())
    assert saved.response_text == text
    report = replay_saved_reply(saved, max_response_bytes=10_000)
    assert report.category in {"payload_validation", "unparseable", "json_structure"}


@pytest.mark.parametrize("text", ["not json {", '{"a":1,"a":2}', "[1]"])
def test_the_replay_names_a_structure_failure_without_values(text: str) -> None:
    saved = load_saved_reply(_write_record_bytes(text))
    report = replay_saved_reply(saved, max_response_bytes=10_000)
    assert report.category in {"json_structure", "unparseable", "payload_validation"}
    assert report.note is None or "not json" not in report.note


def _write_record_bytes(text: str) -> bytes:
    return _record(_failed(text))


def test_the_replay_refuses_a_bad_path_record_or_missing_bound(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script()
    path = _write_record(tmp_path, FLAGGED)
    outside = tmp_path / "elsewhere.json"
    outside.write_bytes(path.read_bytes())
    tampered = path.with_name("t.json")
    record = json.loads(path.read_bytes())
    record["response_text"] = BLANK
    tampered.write_text(json.dumps(record), encoding="utf-8")
    wrong_version = path.with_name("v.json")
    wrong_version.write_text(
        json.dumps({**json.loads(path.read_bytes()), "schema_version": "x"}), encoding="utf-8"
    )
    junk = path.with_name("j.json")
    junk.write_text("{not json", encoding="utf-8")
    for target in (outside, tampered, wrong_version, junk, path.with_name("missing.json")):
        argv = [str(target.relative_to(tmp_path)), "--max-response-bytes", "10000"]
        assert script.main(argv, root=tmp_path) == 2
        assert "replay refused" in capsys.readouterr().err
    big = [str(path.relative_to(tmp_path)), "--max-response-bytes", "1"]
    assert script.main(big, root=tmp_path) == 0  # A reply over the bound replays as unparseable.
    assert "replay_category: unparseable" in capsys.readouterr().out
    with pytest.raises(SystemExit):  # The bound has no default.
        script.main([str(path.relative_to(tmp_path))], root=tmp_path)
    with pytest.raises(SystemExit):
        script.main([str(path.relative_to(tmp_path)), "--max-response-bytes", "0"], root=tmp_path)
