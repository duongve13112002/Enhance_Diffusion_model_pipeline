"""The neutral audit receipt and its one verifier (decision 555; R-261, R-236).

Pre-mortem classes C-1..C-11, P-1..P-4: identity and provider binding, one receipt slot, the call
sequence each protocol can produce, artifact names, path forms and links, tamper of the stored
replies, and the byte-for-byte local (v1) receipt. Receipts come from the real service over the
labelled Claude/Gemini doubles of ``audit_provider_rig`` and from the local scripted transport.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_receipt import (
    AUDIT_EVIDENCE_SOURCES,
    AuditExecutionReceiptV2,
    AuditReceiptError,
    ConfiguredAuditIdentity,
    HistoricalAuditReceiptError,
    audit_artifact_name,
    audit_picture_record_name,
    audit_receipt_view,
    bind_audit_receipt,
    parse_audit_receipt,
    planner_evidence_source,
    require_picture_evidence,
    stage_sequence_valid,
    verify_audit_receipt,
)
from image_correction.audit_service import (
    AuditExecution,
    QwenAuditExecutionReceipt,
    execution_audit_receipt,
)
from image_correction.paths import ProjectPaths
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.audit_provider_rig import picture_records
from tests.unit.test_cloud_audit_service import EDIT_REPLY, ONE_WRONG, run
from tests.unit.test_observation_audit import (
    ScriptedTransport,
    _invocation,
    _service,
    ledger,
    observations,
)

pytestmark = pytest.mark.usefixtures("no_network")

PROVIDERS = ("local", "claude", "gemini")
MAX_BYTES = 1_048_576


@dataclass
class Made:
    provider: str
    root: Path
    output_dir: str
    execution: AuditExecution
    identity: ConfiguredAuditIdentity

    @property
    def receipt(self) -> Any:
        found = execution_audit_receipt(self.execution)
        assert found is not None
        return found

    def verify(self, receipt: object | None = None, **changes: Any) -> Any:
        identity = replace(self.identity, **changes.pop("identity", {}))
        return verify_audit_receipt(
            ProjectPaths(self.root),
            self.receipt if receipt is None else receipt,
            changes.pop("output_dir", self.output_dir),
            expected=identity,
            **changes,
        )

    def artifact(self, index: int) -> Path:
        return self.root / self.receipt.calls[index].response_artifact_relative_path


def made(provider: str, root: Path) -> Made:
    if provider == "local":
        transport = ScriptedTransport(
            [json.dumps(observations(*ONE_WRONG)), json.dumps(EDIT_REPLY)]
        )
        invoked = _invocation(root, ledger(tagged=True))
        execution = _service(root, transport, "observation_first_v1").audit(invoked)
        identity = ConfiguredAuditIdentity("local", "local_live", "qwen35-2b", MAX_BYTES)
        return Made(provider, root, invoked.request.output_dir, execution, identity)
    audit, invoked, execution = run(provider, root, [observations(*ONE_WRONG), EDIT_REPLY])
    identity = ConfiguredAuditIdentity(
        provider, AUDIT_EVIDENCE_SOURCES[provider], audit.model_id, MAX_BYTES
    )
    return Made(provider, root, invoked.request.output_dir, execution, identity)


@pytest.fixture(params=("claude", "gemini"))
def cloud(request: pytest.FixtureRequest, tmp_path: Path) -> Made:
    return made(request.param, tmp_path)


def other_identity(provider: str, model: str = "qwen35-2b") -> ConfiguredAuditIdentity:
    return ConfiguredAuditIdentity(provider, AUDIT_EVIDENCE_SOURCES[provider], model, MAX_BYTES)


@pytest.mark.parametrize("configured", PROVIDERS)
@pytest.mark.parametrize("receipt_provider", PROVIDERS)
def test_a_receipt_verifies_only_in_the_profile_whose_audit_provider_it_names(
    receipt_provider: str, configured: str, tmp_path: Path
) -> None:
    item = made(receipt_provider, tmp_path)
    # Same model id everywhere: the provider alone must decide (C-1, C-2).
    identity = other_identity(configured, item.identity.model_id)
    if configured == receipt_provider:
        assert item.verify(identity=vars_of(identity)).provider_id == receipt_provider
        return
    with pytest.raises(AuditReceiptError, match="unavailable"):
        item.verify(identity=vars_of(identity))


def vars_of(identity: ConfiguredAuditIdentity) -> dict[str, Any]:
    return {
        "provider_id": identity.provider_id,
        "evidence_source": identity.evidence_source,
        "model_id": identity.model_id,
    }


@pytest.mark.parametrize("model", ["Claude-Haiku-5-5", "claude-haiku-5-5 ", "other", ""])
def test_the_model_identity_is_compared_exactly(cloud: Made, model: str) -> None:
    cloud.verify()
    with pytest.raises(AuditReceiptError):
        cloud.verify(identity={"model_id": model})


def test_every_call_names_its_answerer_and_all_must_equal_the_receipt_model(cloud: Made) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][1]["answering_model_id"] = "a-model-that-took-over-mid-run"
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt(raw)
    raw = cloud.receipt.model_dump(mode="json")
    raw["model_id"] = "another-model"
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt(raw)
    assert all(item.answering_model_id == cloud.identity.model_id for item in cloud.receipt.calls)


def test_the_verifier_rechecks_the_answerer_of_a_receipt_that_skipped_its_validators(
    cloud: Made,
) -> None:
    # ``model_copy`` does not validate: the verifier itself must refuse a call answered by
    # another model, whatever built the object (mutant m1).
    calls = list(cloud.receipt.calls)
    calls[1] = calls[1].model_copy(update={"answering_model_id": "a-model-that-took-over"})
    forged = cloud.receipt.model_copy(update={"calls": tuple(calls)})
    with pytest.raises(AuditReceiptError, match="call sequence"):
        cloud.verify(forged)


@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_the_verifier_rechecks_the_provider_source_pairing_of_an_unvalidated_receipt(
    cloud: Made, provider: str
) -> None:
    # The profile and the receipt agree on a wrong pairing; only the single mapping refuses it
    # (mutant m4).
    wrong = AUDIT_EVIDENCE_SOURCES["gemini" if provider == "claude" else "claude"]
    forged = cloud.receipt.model_copy(update={"provider_id": provider, "evidence_source": wrong})
    identity = {"provider_id": provider, "evidence_source": wrong}
    with pytest.raises(AuditReceiptError, match="unavailable"):
        cloud.verify(forged, identity=identity)


def test_exactly_one_receipt_slot_is_proof(cloud: Made) -> None:
    execution = cloud.execution
    assert execution.qwen_live_receipt is None and execution.audit_receipt is not None
    v1 = QwenAuditExecutionReceipt(
        request_id="job-1",
        source_sha256="a" * 64,
        original_prompt_sha256="b" * 64,
        plan_sha256="c" * 64,
        model_id="qwen35-2b",
        response_stage="audit_plan",
        response_sha256="d" * 64,
        response_artifact_relative_path="runs/job-1/vlm/audit_plan-01-dddddddddddddddd.txt",
    )
    assert execution_audit_receipt(replace(execution, qwen_live_receipt=v1)) is None
    assert execution_audit_receipt(replace(execution, audit_receipt=None)) is None
    assert execution_audit_receipt(execution) is execution.audit_receipt


def test_a_missing_receipt_is_never_verified(cloud: Made) -> None:
    with pytest.raises(AuditReceiptError, match="unavailable"):
        verify_audit_receipt(
            ProjectPaths(cloud.root), None, cloud.output_dir, expected=cloud.identity
        )


def test_the_local_receipt_is_the_unchanged_v1_form(tmp_path: Path) -> None:
    item = made("local", tmp_path)
    receipt = item.receipt
    assert type(receipt) is QwenAuditExecutionReceipt and item.execution.audit_receipt is None
    legacy_fields = (
        "schema_version",
        "request_id",
        "source_sha256",
        "original_prompt_sha256",
        "plan_sha256",
        "model_id",
        "response_stage",
        "response_sha256",
        "response_artifact_relative_path",
    )
    # Both optional fields are left out of the stored form when unset, so v1 bytes do not change.
    assert set(QwenAuditExecutionReceipt.model_fields) == {
        *legacy_fields,
        "image_calls",
        "anchor_observation",
    }
    assert receipt.image_calls is None and receipt.anchor_observation is None
    legacy = {field: getattr(receipt, field) for field in legacy_fields}
    assert receipt.model_dump(mode="json") == legacy
    assert receipt.model_dump_json() == json.dumps(
        legacy, ensure_ascii=False, separators=(",", ":")
    )
    assert receipt.schema_version == "qwen-audit-execution-v1"
    assert parse_audit_receipt(receipt.model_dump(mode="json")) == receipt
    view = audit_receipt_view(receipt)
    assert (view.provider_id, view.evidence_source, view.protocol) == (
        "local",
        "local_live",
        None,
    )
    assert item.verify().provider_id == "local"
    raw = receipt.model_dump(mode="json")
    raw["provider_id"] = "claude"
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt(raw)


def test_a_v2_receipt_cannot_name_the_local_provider(cloud: Made) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    raw.update(provider_id="local", evidence_source="local_live")
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt(raw)


@pytest.mark.parametrize("source", ["local_live", "claude_live", "gemini_live", "qwen_live", ""])
@pytest.mark.parametrize("provider", ["claude", "gemini"])
def test_the_provider_source_pairing_is_exact(cloud: Made, provider: str, source: str) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    raw.update(provider_id=provider, evidence_source=source)
    if source == AUDIT_EVIDENCE_SOURCES[provider]:
        assert parse_audit_receipt(raw).provider_id == provider
    else:
        with pytest.raises(AuditReceiptError):
            parse_audit_receipt(raw)


def test_an_unknown_version_or_extra_key_is_refused(cloud: Made) -> None:
    for update in ({"schema_version": "audit-execution-v3"}, {"smuggled": 1}):
        raw = {**cloud.receipt.model_dump(mode="json"), **update}
        with pytest.raises(AuditReceiptError):
            parse_audit_receipt(raw)
    for bad in (None, [], "audit-execution-v2", {}):
        with pytest.raises(AuditReceiptError):
            parse_audit_receipt(bad)
    with pytest.raises(AuditReceiptError, match="unknown type"):
        audit_receipt_view(object())


@pytest.mark.parametrize(
    ("protocol", "stages", "valid"),
    [
        ("observation_first_v1", ("observations",), True),
        ("observation_first_v1", ("observations", "edit_proposals"), True),
        ("observation_first_v1", ("observations", "edit_proposals", "placement"), True),
        (
            "observation_first_v1",
            ("observations", "edit_proposals", "placement", "placement"),
            True,
        ),
        ("observation_first_v1", ("edit_proposals",), False),
        ("observation_first_v1", ("edit_proposals", "observations"), False),
        ("observation_first_v1", ("observations", "observations"), False),
        ("observation_first_v1", ("observations", "placement"), False),
        ("observation_first_v1", ("observations", "edit_proposals", "edit_proposals"), False),
        ("observation_first_v1", ("observations", "count_selection"), False),
        ("observation_first_v1", (), False),
        ("full_audit_plan_v06", ("full_audit",), True),
        ("full_audit_plan_v06", ("full_audit", "full_audit"), False),
        ("full_audit_plan_v06", ("observations",), False),
        ("unknown", ("observations",), False),
    ],
)
def test_the_call_sequence_is_one_the_protocol_produces(
    protocol: str, stages: tuple[str, ...], valid: bool
) -> None:
    assert stage_sequence_valid(protocol, stages) is valid


def test_the_namespaces_allow_only_their_own_calls() -> None:
    assert stage_sequence_valid("observation_first_v1", ("placement",), replan_route=1)
    assert stage_sequence_valid("observation_first_v1", ("placement", "placement"), replan_route=2)
    assert not stage_sequence_valid("observation_first_v1", ("observations",), replan_route=1)
    assert not stage_sequence_valid("observation_first_v1", (), replan_route=1)
    assert stage_sequence_valid("observation_first_v1", ("edit_proposals",), region_attempt=1)
    assert not stage_sequence_valid(
        "observation_first_v1", ("edit_proposals", "placement"), region_attempt=1
    )
    assert not stage_sequence_valid(
        "observation_first_v1", ("edit_proposals",), replan_route=1, region_attempt=1
    )
    assert not stage_sequence_valid("full_audit_plan_v06", ("full_audit",), replan_route=1)


def rebuilt(receipt: AuditExecutionReceiptV2, calls: list[Any]) -> AuditExecutionReceiptV2:
    return AuditExecutionReceiptV2.model_validate(
        {
            **receipt.model_dump(mode="json"),
            "calls": [item.model_dump(mode="json") for item in calls],
        }
    )


def test_a_dropped_swapped_duplicated_or_extra_call_is_refused(cloud: Made) -> None:
    first, second = cloud.receipt.calls
    # A receipt that loses its first call or reorders the calls is no sequence the protocol
    # produces. One that loses only a trailing call still names real replies of this run and
    # the same plan digest; it proves less, never a different plan (the plan is not derived
    # from the replies, which is the documented limit of the receipt, not of this check).
    for calls in ([second], [second, first]):
        with pytest.raises(AuditReceiptError):
            cloud.verify(rebuilt(cloud.receipt, calls))
    with pytest.raises((AuditReceiptError, ValueError)):
        cloud.verify(rebuilt(cloud.receipt, [first, first]))
    with pytest.raises(AuditReceiptError):
        cloud.verify(rebuilt(cloud.receipt, [first, second, replace_call(second, "placement")]))


def test_the_call_list_follows_the_profile_budget_not_a_source_ceiling(cloud: Made) -> None:
    # Decision 889: one record per received reply, repairs included, so the former 64-call
    # ceiling could refuse an audit that the profile's call and repair budgets admitted.
    first, second = cloud.receipt.calls
    placements = []
    for index in range(63):
        raw = second.model_dump(mode="json")
        raw.update(
            stage="placement",
            call_id_sha256=f"{index:064x}",
            response_artifact_relative_path=f"{raw['response_artifact_relative_path']}.{index}",
        )
        placements.append(type(second).model_validate(raw))
    receipt = rebuilt(cloud.receipt, [first, second, *placements])
    assert len(receipt.calls) == 65
    assert stage_sequence_valid(receipt.protocol, tuple(item.stage for item in receipt.calls))
    with pytest.raises(ValueError):
        rebuilt(cloud.receipt, [first, second, *placements, placements[-1]])


def replace_call(call: Any, stage: str) -> Any:
    raw = call.model_dump(mode="json")
    raw.update(
        stage=stage,
        call_id_sha256="1" * 64,
        response_artifact_relative_path=raw["response_artifact_relative_path"] + ".x",
    )
    return type(call).model_validate(raw)


def test_the_artifact_name_binds_its_stage_position_and_hash(cloud: Made) -> None:
    first, _ = cloud.receipt.calls
    assert Path(first.response_artifact_relative_path).name == audit_artifact_name(
        "observations", 1, first.response_sha256
    )
    # The records claim the right bytes but the wrong stage.
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][1]["stage"] = "placement"
    with pytest.raises(AuditReceiptError):
        cloud.verify(parse_audit_receipt(raw))
    # The same bytes under a name that does not derive from (stage, position, hash).
    target = cloud.artifact(1)
    renamed = target.with_name("edit_proposals-02-0000000000000000.txt")
    renamed.write_bytes(target.read_bytes())
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][1]["response_artifact_relative_path"] = renamed.relative_to(cloud.root).as_posix()
    with pytest.raises(AuditReceiptError, match="does not bind its call"):
        cloud.verify(parse_audit_receipt(raw))


def refused_everywhere(
    made_receipt: Made, receipt: Any, kind: type[AuditReceiptError], evidence: str
) -> None:
    """The one verifier and the bundle binding refuse ``receipt`` with exactly ``kind``."""

    view = audit_receipt_view(receipt)
    assert view.picture_evidence == evidence
    with pytest.raises(AuditReceiptError) as verified:
        made_receipt.verify(receipt)
    with pytest.raises(AuditReceiptError) as bound:
        bind_audit_receipt(
            view,
            request_id=view.request_id,
            source_sha256=view.source_sha256,
            original_prompt_sha256=view.original_prompt_sha256,
            plan_sha256=view.plan_sha256,
        )
    assert type(verified.value) is type(bound.value) is kind


@pytest.mark.parametrize("call", [0, 1])
@pytest.mark.parametrize(
    "change",
    [
        {"transfer_sha256": "0" * 64},
        {"image_id": "another-picture"},
        {"transfer_sha256": "0" * 64, "transfer_bytes": 1},
        {"label": "CONTEXT", "original_sha256": "0" * 64},
    ],
    ids=["sent", "image", "size", "original"],
)
def test_a_replaced_picture_record_is_refused(
    cloud: Made, call: int, change: dict[str, Any]
) -> None:
    assert cloud.verify().picture_evidence == "bound"
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][call]["image_transfers"][0] |= change
    refused_everywhere(cloud, parse_audit_receipt(raw), AuditReceiptError, "mismatched")


def test_a_source_picture_must_be_the_receipts_source(cloud: Made) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][0]["image_transfers"][0]["original_sha256"] = "0" * 64
    with pytest.raises(AuditReceiptError):
        parse_audit_receipt(raw)


@pytest.mark.parametrize("stripped", [[], None])
def test_a_stripped_picture_record_is_refused(cloud: Made, stripped: list[Any] | None) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    for call in raw["calls"]:
        call["image_transfers"] = stripped
    refused_everywhere(cloud, parse_audit_receipt(raw), AuditReceiptError, "mismatched")


@pytest.mark.parametrize("moved", ["nothing", "reply", "record"])
@pytest.mark.parametrize("call", [0, 1])
def test_no_file_name_proves_an_altered_sent_hash(cloud: Made, call: int, moved: str) -> None:
    receipt = altered_sent_hash(cloud.root, cloud.receipt.model_dump(mode="json"), call, moved)
    # The receipt agrees with itself, so only the stored record can refuse it.
    assert audit_receipt_view(receipt).picture_evidence == "bound"
    with pytest.raises(AuditReceiptError):
        cloud.verify(receipt)
    cloud.verify()


def altered_sent_hash(root: Path, raw: dict[str, Any], call: int, moved: str) -> Any:
    """The reviewer's probe: another sent hash, every derived value recomputed, and the unchanged
    stored bytes of the reply or of the picture record put under the implied name."""

    entry = raw["calls"][call]
    path = root / entry["response_artifact_relative_path"]
    stored = path.with_name(audit_picture_record_name(entry["picture_proof"]))
    entry["image_transfers"][0]["transfer_sha256"] = "0" * 64
    proof = hashlib.sha256(picture_records(raw)[call]).hexdigest()
    entry["picture_proof"] = proof
    if moved == "reply":
        # Both the name of the repaired form and the record name the altered receipt asks for.
        for name in (
            f"{path.stem}-{proof[:32]}.txt",
            audit_picture_record_name(proof),
        ):
            path.with_name(name).write_bytes(path.read_bytes())
    elif moved == "record":
        path.with_name(audit_picture_record_name(proof)).write_bytes(stored.read_bytes())
    return parse_audit_receipt(raw)


@pytest.mark.parametrize("change", ["missing", "append", "empty", "other-call", "linked"])
def test_a_changed_stored_picture_record_is_refused(cloud: Made, change: str) -> None:
    first, second = (
        cloud.artifact(index).with_name(audit_picture_record_name(call.picture_proof))
        for index, call in enumerate(cloud.receipt.calls)
    )
    cloud.verify()
    if change == "append":
        second.write_bytes(second.read_bytes() + b" ")
    elif change == "empty":
        second.write_bytes(b"")
    elif change == "other-call":
        second.write_bytes(first.read_bytes())
    else:
        second.unlink()
        if change == "linked":
            # An unprivileged writer on Windows can plant a junction, elsewhere a symlink.
            elsewhere = second.with_name("elsewhere")
            elsewhere.mkdir()
            link_directory(second, elsewhere)
    with pytest.raises(AuditReceiptError):
        cloud.verify()


def test_a_reply_that_never_named_its_record_is_not_current_evidence(cloud: Made) -> None:
    raw = cloud.receipt.model_dump(mode="json")
    del raw["calls"][1]["picture_proof"]
    refused_everywhere(cloud, parse_audit_receipt(raw), AuditReceiptError, "mismatched")


@pytest.mark.parametrize("pictured", [True, False])
def test_a_receipt_of_the_older_form_is_historical_and_never_stands_in(
    cloud: Made, pictured: bool
) -> None:
    # The older form in full: intact replies, with or without a list of the pictures, and no
    # stored record that the receipt names.
    raw = cloud.receipt.model_dump(mode="json")
    for call in raw["calls"]:
        del call["picture_proof"]
        if not pictured:
            del call["image_transfers"]
    receipt = parse_audit_receipt(raw)
    assert receipt.model_dump(mode="json") == raw
    refused_everywhere(cloud, receipt, HistoricalAuditReceiptError, "historical")


def test_the_stored_older_receipt_fixture_is_historical() -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / "audit-receipt-v2-claude.jsonl"
    for line in fixture.read_text(encoding="utf-8").splitlines():
        view = audit_receipt_view(parse_audit_receipt(json.loads(line)))
        assert view.picture_evidence == "historical"
        with pytest.raises(HistoricalAuditReceiptError):
            require_picture_evidence(view)


@pytest.mark.parametrize(
    "form",
    [
        "../x/vlm/{name}",
        "runs/../runs/{job}/vlm/{name}",
        "/etc/{name}",
        "C:/Windows/{name}",
        "C:\\Windows\\{name}",
        "\\\\?\\C:\\{name}",
        "\\\\server\\share\\{name}",
        "runs\\{job}\\vlm\\..\\vlm\\{name}",
        "runs/{job}/{name}",
        "runs/{job}/vlm/sub/{name}",
        "vlm/{name}",
        "{name}",
        "",
    ],
)
def test_artifact_path_forms_outside_the_run_are_refused(cloud: Made, form: str) -> None:
    name = cloud.artifact(0).name
    job = cloud.output_dir.split("/")[-1]
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][0]["response_artifact_relative_path"] = form.format(name=name, job=job)
    try:
        receipt = parse_audit_receipt(raw)
    except AuditReceiptError:
        return
    with pytest.raises(AuditReceiptError):
        cloud.verify(receipt)


@pytest.mark.parametrize(
    "form", ["runs/{job}/vlm/{name}.", "runs/{job}/vlm/{name} ", "RUNS/{job}/VLM/{name}"]
)
def test_spellings_the_platform_folds_onto_the_same_file_follow_the_file_system(
    cloud: Made, form: str
) -> None:
    # Windows ignores trailing dots and spaces and letter case, so these name the very file the
    # receipt binds (same directory, same bytes, same derived name after resolution); POSIX
    # treats each as a different, absent path and refuses.
    name = cloud.artifact(0).name
    job = cloud.output_dir.split("/")[-1]
    raw = cloud.receipt.model_dump(mode="json")
    raw["calls"][0]["response_artifact_relative_path"] = form.format(name=name, job=job)
    receipt = parse_audit_receipt(raw)
    if os.name == "nt":
        try:
            cloud.verify(receipt)
        except AuditReceiptError:
            return  # a stricter refusal is also fine
    else:
        with pytest.raises(AuditReceiptError):
            cloud.verify(receipt)


def test_another_jobs_artifacts_do_not_verify_for_this_job(cloud: Made, tmp_path: Path) -> None:
    other = tmp_path / "runs" / "other-job" / "vlm"
    other.mkdir(parents=True)
    for call in cloud.receipt.calls:
        source = cloud.root / call.response_artifact_relative_path
        (other / source.name).write_bytes(source.read_bytes())
    with pytest.raises(AuditReceiptError, match="outside the reviewed run"):
        cloud.verify(output_dir="runs/other-job")


@pytest.mark.parametrize("change", ["append", "empty", "flip", "missing"])
def test_a_changed_stored_reply_is_refused(cloud: Made, change: str) -> None:
    target = cloud.artifact(1)
    data = target.read_bytes()
    if change == "append":
        target.write_bytes(data + b" ")
    elif change == "empty":
        target.write_bytes(b"")
    elif change == "flip":
        target.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    else:
        target.unlink()
    with pytest.raises(AuditReceiptError):
        cloud.verify()


def test_a_reply_over_the_configured_size_is_refused(cloud: Made) -> None:
    size = cloud.artifact(0).stat().st_size
    with pytest.raises(AuditReceiptError, match="hash or size"):
        cloud.verify(identity={"max_response_bytes": size - 1})
    assert cloud.verify(identity={"max_response_bytes": size + cloud.artifact(1).stat().st_size})


def link_directory(link: Path, target: Path) -> None:
    """A directory link without any privilege: a junction on Windows, a symlink elsewhere."""

    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def test_a_linked_reply_leaf_is_refused(cloud: Made) -> None:
    target = cloud.artifact(0)
    copy = target.with_name("copy.bin")
    copy.write_bytes(target.read_bytes())
    target.unlink()
    if os.name == "nt":
        # A file symlink needs a privilege on Windows; a junction in the leaf's place is the link
        # an unprivileged writer can plant there.
        copy.unlink()
        copy_directory = target.with_name("copy-directory")
        copy_directory.mkdir()
        link_directory(target, copy_directory)
    else:
        os.symlink(copy, target)
    with pytest.raises(AuditReceiptError):
        cloud.verify()


def test_a_linked_vlm_directory_is_refused(cloud: Made, tmp_path: Path) -> None:
    vlm = cloud.artifact(0).parent
    moved = vlm.with_name("vlm-real")
    vlm.rename(moved)
    link_directory(vlm, moved)
    with pytest.raises(AuditReceiptError):
        cloud.verify()


@pytest.mark.parametrize(
    "field", ["request_id", "source_sha256", "original_prompt_sha256", "plan_sha256"]
)
def test_the_receipt_binds_request_source_prompt_and_plan(cloud: Made, field: str) -> None:
    view = audit_receipt_view(cloud.receipt)
    good = {
        "request_id": view.request_id,
        "source_sha256": view.source_sha256,
        "original_prompt_sha256": view.original_prompt_sha256,
        "plan_sha256": view.plan_sha256,
    }
    bind_audit_receipt(view, **good)
    bind_audit_receipt(view, **{**good, "plan_sha256": None})
    bad = {**good, field: "z" if field == "request_id" else "e" * 64}
    with pytest.raises(AuditReceiptError, match="does not bind"):
        bind_audit_receipt(view, **bad)


def test_the_provenance_source_follows_the_audit_source_exactly() -> None:
    assert [planner_evidence_source(AUDIT_EVIDENCE_SOURCES[item]).value for item in PROVIDERS] == [
        "qwen_live",
        "claude_live",
        "gemini_live",
    ]
    with pytest.raises(AuditReceiptError, match="no reviewed-plan authority"):
        planner_evidence_source(AUDIT_EVIDENCE_SOURCES["openai"])
    for unknown in ("qwen_live", "Claude_live", "claude_live ", ""):
        with pytest.raises(AuditReceiptError):
            planner_evidence_source(unknown)


STAGES = ("observations", "edit_proposals", "placement", "full_audit", "count_selection", "x")


@settings(max_examples=200)
@given(st.lists(st.sampled_from(STAGES), max_size=6).map(tuple))
def test_property_only_the_producible_call_tuples_verify(stages: tuple[str, ...]) -> None:
    # Invariant: observation-first is observations, then at most one edit call, then placements.
    producible = (
        bool(stages)
        and stages[0] == "observations"
        and (
            len(stages) == 1
            or (stages[1] == "edit_proposals" and all(s == "placement" for s in stages[2:]))
        )
    )
    assert stage_sequence_valid("observation_first_v1", stages) is producible
    assert stage_sequence_valid("full_audit_plan_v06", stages) is (stages == ("full_audit",))
    assert not stage_sequence_valid("observation_first_v1", stages, region_attempt=1) or stages == (
        "edit_proposals",
    )
    if stage_sequence_valid("observation_first_v1", stages, replan_route=1):
        assert stages and set(stages) == {"placement"}


@settings(max_examples=100)
@given(
    st.sampled_from(["local", "claude", "gemini", "Claude", "anthropic", ""]),
    st.sampled_from(["local_live", "claude_live", "gemini_live", "qwen_live", ""]),
)
def test_property_the_provider_source_pairing_is_the_single_mapping(
    provider: str, source: str
) -> None:
    paired = AUDIT_EVIDENCE_SOURCES.get(provider) == source
    raw = {
        "schema_version": "audit-execution-v2",
        "provider_id": provider,
        "evidence_source": source,
        "request_id": "job-1",
        "source_sha256": "a" * 64,
        "original_prompt_sha256": "b" * 64,
        "plan_sha256": "c" * 64,
        "model_id": "m",
        "protocol": "observation_first_v1",
        "calls": [
            {
                "stage": "observations",
                "prompt_revision": "r",
                "call_id_sha256": "1" * 64,
                "request_sha256": "2" * 64,
                "response_sha256": "3" * 64,
                "response_artifact_relative_path": "runs/job-1/vlm/x.txt",
                "answering_model_id": "m",
                "identity_verified": True,
            }
        ],
    }
    if paired and provider != "local":
        assert parse_audit_receipt(raw).provider_id == provider
    else:
        with pytest.raises(AuditReceiptError):
            parse_audit_receipt(raw)
