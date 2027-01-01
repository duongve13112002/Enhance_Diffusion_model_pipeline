"""The audit service with a Claude and a Gemini client (decision 555; R-261, R-236).

Labelled doubles only: a scripted SDK per provider, real ledger files below the test's project
directory and owned dummy keys. Each test runs once per provider, because the point is that every
audit feature is the same code for every provider and differs only in what the receipt binds.
"""

from __future__ import annotations

import ast
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Barrier, Event, local
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import audit_service
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    ConfiguredAuditIdentity,
    audit_artifact_name,
    audit_picture_record_name,
    longest_audit_artifact_name,
    verify_audit_receipt,
)
from image_correction.audit_reply_failure import AuditReplyCapture
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    execution_audit_receipt,
)
from image_correction.observation_audit import assemble_audit_plan, parse_observations
from image_correction.orchestration import ArtifactRecord, ArtifactRegistry
from image_correction.paths import ProjectPaths
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.audit_provider_rig import (
    PROVIDERS,
    CloudAudit,
    audit_ledger_row_count,
    cloud_audit,
    cloud_invocation,
)
from tests.unit.claude_fixtures import image
from tests.unit.test_observation_audit import ledger as trusted_ledger
from tests.unit.test_observation_audit import observations

pytestmark = pytest.mark.usefixtures("no_network")

ALL_MET = (
    "yes - clearly shown",
    "yes - clearly shown",
    "yes - it is absent",
    "yes - clearly shown",
)
ONE_WRONG = (
    "yes - clearly shown",
    "yes - clearly shown",
    "yes - it is absent",
    "no - shown but different",
)
EDIT_REPLY = {
    "r3": {
        "requirement": "twilight",
        "instruction": "Change the lighting to twilight.",
        "action": "whole_image",
        "target": "scene",
    }
}
CAPTURE_DIRECTORY = "runs/audit-failure-capture"
OVERLAP_TIMEOUT = 30.0  # test-only hang bound


def identity(audit: CloudAudit) -> ConfiguredAuditIdentity:
    return ConfiguredAuditIdentity(
        audit.provider_id, f"{audit.provider_id}_live", audit.model_id, 1_048_576
    )


def run(
    provider: str,
    root: Path,
    replies: list[object],
    protocol: str = "observation_first_v1",
    **kwargs: object,
) -> tuple[CloudAudit, AuditInvocation, AuditExecution]:
    invoked = replace(
        cloud_invocation(root), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider, root, [json.dumps(item) for item in replies], protocol, invoked, **kwargs
    )
    return audit, invoked, audit.service.audit(invoked)


def v2(execution: AuditExecution) -> AuditExecutionReceiptV2:
    receipt = execution_audit_receipt(execution)
    assert isinstance(receipt, AuditExecutionReceiptV2) and execution.qwen_live_receipt is None
    return receipt


def verified(audit: CloudAudit, invoked: AuditInvocation, receipt: AuditExecutionReceiptV2):
    return verify_audit_receipt(
        ProjectPaths(audit.root), receipt, invoked.request.output_dir, expected=identity(audit)
    )


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_satisfied_audit_spends_one_call_and_binds_a_v2_receipt(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked, execution = run(provider, tmp_path, [observations(*ALL_MET)])

    receipt = v2(execution)
    assert receipt.provider_id == provider and receipt.model_id == audit.model_id
    assert receipt.evidence_source == f"{provider}_live"
    assert [item.stage for item in receipt.calls] == ["observations"]
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
    assert verified(audit, invoked, receipt).provider_id == provider


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_violated_audit_binds_both_calls_and_each_ledger_row(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked, execution = run(provider, tmp_path, [observations(*ONE_WRONG), EDIT_REPLY])

    receipt = v2(execution)
    assert [item.stage for item in receipt.calls] == ["observations", "edit_proposals"]
    assert len({item.call_id_sha256 for item in receipt.calls}) == 2
    assert len({item.request_sha256 for item in receipt.calls}) == 2
    # Every receipt call is one counted ledger row and every row is a receipt call.
    assert audit_ledger_row_count(audit) == len(receipt.calls) == len(audit.sdk_calls())
    assert all(state == "succeeded" for _, state in audit.ledger_rows())
    assert [item.response_sha256 for item in receipt.calls] == [
        item.sha256 for item in execution.raw_response_artifacts
    ]
    assert verified(audit, invoked, receipt).stages == ("observations", "edit_proposals")


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("forgery", ["fewer_replies", "other_answerer"])
def test_the_receipt_writer_refuses_inputs_that_do_not_match_the_paid_calls(
    provider: str, forgery: str, tmp_path: Path
) -> None:
    # The writer's own closed refusal (mutants m8, m10): without it a short reply list would end in
    # a ``ValueError`` from ``zip`` and a foreign answerer in a pydantic error, not this code.
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)],
        "observation_first_v1",
        invoked,
    )
    service: Any = audit.service
    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    original = service._cloud_receipt

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append((args, kwargs))
        return original(*args, **kwargs)

    service._cloud_receipt = spy
    service.audit(invoked)
    ((args, kwargs),) = seen
    raw = kwargs["raw_responses"]
    assert len(raw) == 2
    forged = (
        raw[:1]
        if forgery == "fewer_replies"
        else (replace(raw[0], model_identity="another-model"), raw[1])
    )

    with pytest.raises(AuditExecutionError) as refused:
        original(*args, **{**kwargs, "raw_responses": forged})
    assert refused.value.code == "audit-response-artifact-mismatch"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_full_plan_protocol_spends_one_full_audit_call(provider: str, tmp_path: Path) -> None:
    ledger = trusted_ledger()
    payload = assemble_audit_plan(
        ledger=ledger,
        verdicts=parse_observations(
            ledger, observations(*ALL_MET), not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS
        ),
        proposals=None,
    )
    audit, invoked, execution = run(provider, tmp_path, [payload], "full_audit_plan_v06")

    receipt = v2(execution)
    assert receipt.protocol == "full_audit_plan_v06"
    assert [item.stage for item in receipt.calls] == ["full_audit"]
    assert audit_ledger_row_count(audit) == 1
    verified(audit, invoked, receipt)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_job_that_denies_the_cloud_spends_nothing(provider: str, tmp_path: Path) -> None:
    invoked = cloud_invocation(tmp_path, allow_cloud=False)
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked,
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit-cloud-not-allowed"
    assert not audit.sdk_calls() and audit.ledger_rows() == []


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_answer_from_another_model_is_billed_but_is_no_evidence(
    provider: str, tmp_path: Path
) -> None:
    other = {"model": "claude-sonnet-5-5"} if provider == "claude" else {"model_version": "other"}
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider,
        tmp_path,
        [json.dumps(observations(*ALL_MET))],
        "observation_first_v1",
        invoked,
        **other,
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "model_mismatch"
    assert audit_ledger_row_count(audit) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_refused_reply_names_its_specific_code_and_is_captured_without_a_receipt(
    provider: str, tmp_path: Path
) -> None:
    capture = AuditReplyCapture(ProjectPaths(tmp_path), CAPTURE_DIRECTORY, 262_144)
    invalid = observations(*ALL_MET)
    invalid["r0"]["answer"] = "maybe - not sure"
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider, tmp_path, [json.dumps(invalid)], "observation_first_v1", invoked, capture=capture
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    assert refused.value.detail is not None and refused.value.detail.startswith("contract:")
    assert audit_ledger_row_count(audit) == 1  # the reply was billed, and there is no receipt
    written = sorted((tmp_path / CAPTURE_DIRECTORY).glob("*.json"))
    assert [path.name.split("-")[0] for path in written] == [provider]
    record = json.loads(written[0].read_text(encoding="ascii"))
    assert record["provider_id"] == provider and record["model_id"] == audit.model_id
    assert record["failure_code"] == "response_validation_failed"
    assert record["classification"]["category"] == "contract"
    assert json.loads(record["response_text"]) == invalid
    assert not any(key in json.dumps(record) for key in ("api_key", "x-api-key", "AIza"))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_reply_that_is_not_json_is_captured_as_a_json_structure_failure(
    provider: str, tmp_path: Path
) -> None:
    capture = AuditReplyCapture(ProjectPaths(tmp_path), CAPTURE_DIRECTORY, 262_144)
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked, capture=capture)

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "response_validation_failed"
    assert refused.value.detail is not None and refused.value.detail.startswith("json_structure")
    assert len(list((tmp_path / CAPTURE_DIRECTORY).glob("*.json"))) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_disabled_capture_writes_nothing(provider: str, tmp_path: Path) -> None:
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(provider, tmp_path, ["{"], "observation_first_v1", invoked)

    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)

    assert not (tmp_path / CAPTURE_DIRECTORY).exists()


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_second_audit_is_a_second_paid_call(provider: str, tmp_path: Path) -> None:
    audit, _, first = run(provider, tmp_path, [observations(*ALL_MET)])
    second = audit.service.audit(cloud_invocation(tmp_path, name="audit-2"))

    assert audit_ledger_row_count(audit) == 2
    assert v2(first).calls[0].call_id_sha256 != v2(second).calls[0].call_id_sha256


def stored_files(root: Path, invoked: AuditInvocation) -> set[str]:
    found = (root / invoked.request.output_dir).rglob("*")
    return {item.name for item in found if item.is_file()}


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_repeated_job_and_reply_keeps_one_artifact_and_proves_both_audits(
    provider: str, tmp_path: Path
) -> None:
    replies = [observations(*ONE_WRONG), EDIT_REPLY, observations(*ONE_WRONG), EDIT_REPLY]
    audit, invoked, first = run(provider, tmp_path, replies)
    before = stored_files(tmp_path, invoked)
    second = audit.service.audit(invoked)

    assert second.raw_response_artifacts == first.raw_response_artifacts
    registry: Any = audit.service._artifacts
    held = registry.for_job(invoked.request.request_id)
    assert held == first.raw_response_artifacts and len({item.artifact_id for item in held}) == 2
    # The repeat is two paid calls with their own ids, so it adds their two picture records only.
    added = stored_files(tmp_path, invoked) - before
    assert len(added) == 2 and all(name.startswith("pictures-") for name in added)
    for execution in (first, second):
        assert verified(audit, invoked, v2(execution)).picture_evidence == "bound"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_overlapping_publication_of_two_identical_replies(
    provider: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    audit = cloud_audit(
        provider, tmp_path, [json.dumps(observations(*ALL_MET))], "observation_first_v1", invoked
    )
    service = audit.service
    worker = local()
    first_paid = Event()
    both_paid = Barrier(2, timeout=OVERLAP_TIMEOUT)
    first_snapshot = Event()
    competitor_at_registry = Event()

    class InterleavingRegistry(ArtifactRegistry):
        @contextmanager
        def publication(self) -> Iterator[None]:
            if getattr(worker, "publishing", False) and not worker.first:
                competitor_at_registry.set()
            with super().publication():
                yield

        def for_job(self, job_id: str) -> tuple[ArtifactRecord, ...]:
            held = super().for_job(job_id)
            if getattr(worker, "publishing", False):
                if worker.first:
                    first_snapshot.set()
                    assert competitor_at_registry.wait(OVERLAP_TIMEOUT)
                else:
                    # With a split lookup and register, force both callers to see the empty index.
                    competitor_at_registry.set()
            return held

    registry = InterleavingRegistry()
    monkeypatch.setattr(service, "_artifacts", registry)
    persist = service._persist_raw_responses

    def overlap(*args: Any, **kwargs: Any) -> tuple[ArtifactRecord, ...]:
        if worker.first:
            first_paid.set()
        both_paid.wait()
        if not worker.first:
            assert first_snapshot.wait(OVERLAP_TIMEOUT)
        worker.publishing = True
        return persist(*args, **kwargs)

    def perform(*, first: bool) -> AuditExecution:
        worker.first = first
        return service.audit(invoked)

    monkeypatch.setattr(service, "_persist_raw_responses", overlap)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(perform, first=True)
        assert first_paid.wait(OVERLAP_TIMEOUT)
        second = pool.submit(perform, first=False)
        executions = (first.result(timeout=OVERLAP_TIMEOUT), second.result(timeout=OVERLAP_TIMEOUT))

    assert len(audit.sdk_calls()) == audit_ledger_row_count(audit) == 2
    (artifact,) = registry.for_job(invoked.request.request_id)
    receipts = [v2(execution) for execution in executions]
    assert receipts[0].calls[0].call_id_sha256 != receipts[1].calls[0].call_id_sha256
    for execution, receipt in zip(executions, receipts, strict=True):
        assert execution.raw_response_artifacts == (artifact,)
        assert verified(audit, invoked, receipt).picture_evidence == "bound"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_reply_id_held_by_another_artifact_is_refused_without_a_new_file(
    provider: str, tmp_path: Path
) -> None:
    audit, invoked, first = run(
        provider, tmp_path, [observations(*ALL_MET), observations(*ALL_MET)]
    )
    service: Any = audit.service
    (artifact,) = first.raw_response_artifacts
    other = artifact.relative_path.replace("observations-", "placement-")
    service._artifacts = ArtifactRegistry()
    service._artifacts.register(replace(artifact, relative_path=other))
    before = stored_files(tmp_path, invoked)
    with pytest.raises(AuditExecutionError) as refused:
        service.audit(invoked)
    assert refused.value.code == "raw-response-path-conflict"
    assert stored_files(tmp_path, invoked) == before


def in_long_directory(invoked: AuditInvocation, last: int = 99) -> AuditInvocation:
    """The reviewer's approved run directory: ``runs/`` and twenty segments, 2,004 characters."""

    directory = "runs/" + "/".join(["d" * 99] * 19 + ["d" * last])
    assert len(directory) == 1_905 + last
    return replace(invoked, request=invoked.request.model_copy(update={"output_dir": directory}))


@pytest.mark.parametrize("provider", PROVIDERS)
def test_an_audit_whose_replies_cannot_be_stored_makes_no_call(
    provider: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = in_long_directory(cloud_invocation(tmp_path))
    audit = cloud_audit(
        provider, tmp_path, [json.dumps(observations(*ALL_MET))], "observation_first_v1", invoked
    )
    # The client context is what reads the key.
    service: Any = audit.service
    monkeypatch.setattr(service, "_client_context", lambda: pytest.fail("client opened"))
    with pytest.raises(AuditExecutionError) as refused:
        service.audit(invoked)
    assert refused.value.code == "raw-response-path-unavailable"
    assert not audit.sdk_calls() and audit.ledger_rows() == []
    assert not (tmp_path / "runs" / ("d" * 99)).exists()


@pytest.mark.parametrize("collision", ["staging", "target"])
def test_a_probe_cleans_up_only_paths_it_created(
    collision: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit("claude", tmp_path, ["{}"], "observation_first_v1", invoked)
    service = audit.service
    directory = tmp_path / invoked.request.output_dir / "vlm"
    partial = directory / "peer.part"
    probe_names: list[Path] = []

    def staging_name(target: Path) -> Path:
        probe_names.append(target)
        return partial

    monkeypatch.setattr(audit_service, "_staging_path", staging_name)
    monkeypatch.setattr(service, "_client_context", lambda: pytest.fail("client opened"))
    service._require_storable_replies(invoked.request)
    (probe_target,) = probe_names
    assert not directory.exists()

    directory.mkdir()
    peer = partial if collision == "staging" else probe_target
    original = b"other writer's evidence"
    peer.write_bytes(original)
    with pytest.raises(AuditExecutionError) as refused:
        service.audit(invoked)

    assert refused.value.code == "raw-response-path-unavailable"
    assert audit.sdk_calls() == [] and audit.ledger_rows() == []
    assert tuple(directory.iterdir()) == (peer,)
    assert peer.read_bytes() == original


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("call", ["audit", "full_plan", "region", "route", "count"])
def test_every_cloud_audit_operation_checks_its_own_paths_before_the_client(
    provider: str, call: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each namespace has another depth, so each is checked with the names it would write.
    protocol = "full_audit_plan_v06" if call == "full_plan" else "observation_first_v1"
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(provider, tmp_path, ["{}"], protocol, invoked)
    service: Any = audit.service
    wanted = {
        "audit": {},
        "full_plan": {},
        "region": {"region_attempt": 1},
        "route": {"route_index": 1},
        "count": {"namespace": "count-removal-" + "0" * 32},
    }[call]
    directory, _ = service._response_namespace(
        invoked.request,
        **{"route_index": None, "namespace": None, "region_attempt": None, **wanted},
    )
    real_open = os.open
    probed: list[Path] = []

    def refuse_staging(path: Any, *args: Any, **kwargs: Any) -> int:
        if str(path).endswith(".part"):
            probed.append(Path(path))
            raise OSError("the file system refuses this path length")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("image_correction.audit_service.os.open", refuse_staging)
    with pytest.raises(AuditExecutionError) as refused:
        service._require_storable_replies(invoked.request, **wanted)
    assert refused.value.code == "raw-response-path-unavailable"
    (probe,) = probed
    assert probe.parent == directory and not directory.exists()


@settings(max_examples=200)
@given(
    stage=st.sampled_from(
        [
            "full_audit",
            "observations",
            "edit_proposals",
            "placement",
            "count_selection",
            "schema_repair",
        ]
    ),
    index=st.integers(min_value=1, max_value=999_999),
    digest=st.text("0123456789abcdef", min_size=64, max_size=64),
)
def test_property_no_stored_name_is_longer_than_the_checked_one(
    stage: str, index: int, digest: str
) -> None:
    checked = len(longest_audit_artifact_name())
    name = audit_artifact_name(stage, index, digest)
    assert len(audit_picture_record_name(digest)) < len(name) <= checked


@pytest.mark.parametrize("provider", PROVIDERS)
def test_the_receipt_path_limit_is_checked_to_the_character(
    provider: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = cloud_invocation(tmp_path)
    audit = cloud_audit(provider, tmp_path, ["{}"], "observation_first_v1", invoked)
    service: Any = audit.service
    # Only the receipt field is under test: whether this machine can hold such a path is not.
    monkeypatch.setattr(service, "_create_response_directory", lambda _directory, _created: None)
    probed: list[Path] = []

    def record_validated_target(target: Path, _content: bytes, *, probe: bool) -> None:
        assert probe
        probed.append(target)

    monkeypatch.setattr(service, "_write_private_file_once", record_validated_target)
    last = 2_048 - 1_905 - len("/vlm/") - len(longest_audit_artifact_name())
    service._require_storable_replies(in_long_directory(invoked, last).request)
    with pytest.raises(AuditExecutionError) as refused:
        service._require_storable_replies(in_long_directory(invoked, last + 1).request)
    assert refused.value.code == "raw-response-path-unavailable"
    assert len(probed) == 1


def test_every_client_opening_of_the_audit_service_follows_the_path_check() -> None:
    tree = ast.parse(Path(audit_service.__file__).read_text(encoding="utf-8"))

    def calls(node: ast.AST, name: str) -> list[int]:
        return [
            item.lineno
            for item in ast.walk(node)
            if isinstance(item, ast.Call)
            and isinstance(item.func, ast.Attribute)
            and item.func.attr == name
        ]

    opened = {
        item.name: (calls(item, "_require_storable_replies"), calls(item, "_client_context"))
        for item in ast.walk(tree)
        if isinstance(item, ast.FunctionDef) and calls(item, "_client_context")
    }
    assert set(opened) == {
        "audit",
        "_audit_observation_first",
        "replan_region",
        "replan_placement",
        "select_count_removal",
    }
    for checked, client in opened.values():
        assert len(checked) == len(client) == 1 and checked[0] < client[0]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("orientation", [0, 9])
def test_an_invalid_orientation_is_refused_before_spend(
    provider: str, orientation: int, tmp_path: Path
) -> None:
    invoked = cloud_invocation(tmp_path, orientation=orientation)
    audit = cloud_audit(
        provider, tmp_path, [json.dumps(observations(*ALL_MET))], "observation_first_v1", invoked
    )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit_image_unreadable"
    assert not audit.sdk_calls() and audit.ledger_rows() == []


def test_a_canonical_orientation_is_accepted(tmp_path: Path) -> None:
    for orientation in (None, 1):
        root = tmp_path / f"o{orientation}"
        root.mkdir()
        _, _, execution = run("claude", root, [observations(*ALL_MET)])
        assert v2(execution).calls and image(size=(64, 64)).sha256


@pytest.mark.parametrize("provider", PROVIDERS)
def test_a_profile_limit_below_the_calls_an_audit_needs_stops_the_audit(
    provider: str, tmp_path: Path
) -> None:
    from image_correction.claude_settings import ClaudeSettings
    from tests.unit.claude_fixtures import profile

    invoked = replace(
        cloud_invocation(tmp_path), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    replies = [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)]
    if provider == "claude":
        raw = profile()
        raw["ledger"]["role_limits"]["audit"] = 1
        audit = cloud_audit(
            provider,
            tmp_path,
            replies,
            "observation_first_v1",
            invoked,
            configured=ClaudeSettings.model_validate(raw),
        )
    else:
        audit = cloud_audit(
            provider, tmp_path, replies, "observation_first_v1", invoked, stage_limit=1
        )

    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)

    assert refused.value.code == "audit_budget_exhausted"
    # The first call was spent and the second never reached the provider.
    assert audit_ledger_row_count(audit) == 1 and len(audit.sdk_calls()) == 1
