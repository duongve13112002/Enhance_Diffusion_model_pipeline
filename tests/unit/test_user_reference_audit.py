"""Decision 1038 visual comparison through real audit adapters with labelled transport doubles."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

from image_correction.audit_plan import Recommendation, RequirementKind
from image_correction.audit_receipt import (
    AuditReceiptError,
    bind_user_reference_audit,
)
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditService,
    execution_audit_receipt,
)
from image_correction.change_kinds import ChangeKind, ChangeScope, grants_from_pairs
from image_correction.correction_gate import PreEditorStatus, PriorGenerationMaterial
from image_correction.correction_jobs import CorrectionArtifactKind
from image_correction.correction_production import _planning_invocation
from image_correction.correction_runtime import CorrectionRuntimeError
from image_correction.image_transfer import ImageTransferSettings
from image_correction.observation_audit import (
    REFERENCE_AMBIGUOUS_ANSWER,
    REFERENCE_AMBIGUOUS_REASON,
    REFERENCE_REGION_EDIT_REVISION,
    REFERENCE_REGION_OBSERVE_REVISION,
    AttestedViolation,
    ObservationAuditError,
    assemble_audit_plan,
    edit_schema,
    observation_schema,
    parse_observations,
    render_observation_prompt,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import LocalImageAttachment, QwenClient, QwenClientError
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_SHA256,
    EditReferencePlan,
    PlannedEditReference,
)
from image_correction.region_replan import RegionHint
from image_correction.requirement_ledger import LedgerStatus
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.user_supplied_references import (
    USER_REFERENCE_CLOUD_DIGESTS_KEY,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    UserSuppliedReference,
    declare_user_references,
    user_reference_cloud_allowed,
)
from image_correction.vlm_backends import CODE_CAPABILITY, VlmBackendDefinition
from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
from tests.config_factories import TestQwenClientConfig as QwenClientConfig
from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.planner_payload import model_item, model_ledger
from tests.unit.audit_provider_rig import cloud_audit, cloud_invocation
from tests.unit.test_cloud_audit_features import (
    PLACEMENT_LIMITS,
    _scripted_cat_calls,
    cat_invocation,
    cat_reply,
    reviewed,
)
from tests.unit.test_cloud_audit_lifecycle import before_call
from tests.unit.test_correction_gate_prior import NO_BUNDLE, coordinator
from tests.unit.test_correction_runtime import composed_runtime, png_bytes, request
from tests.unit.test_observation_audit import ScriptedTransport, _service

pytestmark = pytest.mark.usefixtures("no_network")


def _sample(index: int, *, required: bool = True) -> UserSuppliedReference:
    # Same aspect and distinct image content. Transport doubles do not establish visual quality.
    with Image.new("RGB", (16, 12), (index * 50, 180, 90)) as image, io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    return UserSuppliedReference(
        hashlib.sha256(data).hexdigest(), "image/png", f"sample {index}", data, required
    )


def _with_samples(
    root: Path,
    invoked: AuditInvocation,
    count: int = 2,
    *,
    grant: str = "exact",
    required: bool = True,
    sample_offset: int = 0,
) -> AuditInvocation:
    samples = tuple(
        replace(_sample(i + 1 + sample_offset, required=required), subject=f"sample {i + 1}")
        for i in range(count)
    )
    metadata = {**invoked.request.upstream_metadata, **declare_user_references(samples)}
    digests = tuple(sample.sha256 for sample in samples)
    if grant == "exact":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(digests)
    elif grant == "subset":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = digests[0]
    elif grant == "reversed":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(reversed(digests))
    elif grant == "foreign":
        metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join((*digests[:-1], "0" * 64))
    attachments = []
    for sample in samples:
        path = root / invoked.request.output_dir / f"{sample.reference_id}.png"
        path.write_bytes(sample.data)
        attachments.append(
            LocalImageAttachment(
                ImageManifestEntry(
                    label=f"REFERENCE:{sample.reference_id}",
                    image_id=sample.image_id,
                    sha256=sample.sha256,
                    width=16,
                    height=12,
                ),
                path,
            )
        )
    return replace(
        invoked,
        request=invoked.request.model_copy(update={"upstream_metadata": metadata}),
        user_reference_images=tuple(attachments),
        user_reference_subjects={sample.reference_id: sample.subject for sample in samples},
    )


def _comparison_invocation(
    root: Path, *, allow_cloud: bool = True, two_roles: bool = False, edit_job: bool = True
) -> AuditInvocation:
    prompt = "Keep the fox and make its coat match the first sample"
    if two_roles:
        prompt += " and make its eyes match the second sample"
    items = [
        model_item(prompt, "fox", "entity", change_kind="attribute"),
        model_item(
            prompt,
            "make its coat match the first sample",
            "attribute",
            change_kind="attribute",
            depends_on=[0],
        ),
    ]
    if two_roles:
        items.append(
            model_item(
                prompt,
                "make its eyes match the second sample",
                "attribute",
                change_kind="attribute",
                depends_on=[0],
            )
        )
    ledger = model_ledger(
        prompt,
        items,
        edit_instruction=edit_job,
    )
    assert ledger.status is LedgerStatus.COMPLETE
    invoked = cloud_invocation(root, allow_cloud=allow_cloud)
    return replace(
        invoked,
        trusted_requirement_ledger=ledger,
        request=invoked.request.model_copy(
            update={"original_prompt": prompt, "edit_job": "edit-v1" if edit_job else None}
        ),
    )


def _replies(invoked: AuditInvocation, *, ambiguous: bool = False) -> list[str]:
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    schema = observation_schema(
        ledger,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        reference_comparison=bool(invoked.comparison_references),
    )
    attr_index = next(
        i for i, item in enumerate(ledger.requirements) if item.kind is RequirementKind.ATTRIBUTE
    )
    observations = {}
    for i, item in enumerate(ledger.requirements):
        if i == attr_index:
            evidence = (
                "The SOURCE coat is visible; the intended sample role is unclear."
                if ambiguous
                else "The SOURCE coat differs from the first sample."
            )
        elif item.kind is RequirementKind.ATTRIBUTE:
            evidence = "The SOURCE eyes match the second sample."
        else:
            evidence = "Visible in SOURCE."
        observations[f"r{i}"] = {
            "requirement": schema["properties"][f"r{i}"]["properties"]["requirement"]["const"],
            "evidence": evidence,
            "answer": (
                (REFERENCE_AMBIGUOUS_ANSWER if ambiguous else "no - shown but different")
                if i == attr_index
                else "yes - clearly shown"
            ),
        }
        if "source_selection" in schema["properties"][f"r{i}"]["properties"]:
            observations[f"r{i}"].update(
                source_selection="one",
                source_concept="fox coat",
                source_selector_box_xyxy_norm=[0.1, 0.2, 0.6, 0.7],
            )
    if ambiguous:
        return [json.dumps(observations)]
    offer = edit_schema(
        ledger,
        (attr_index,),
        invoked.request.policy,
        reference_comparison=bool(invoked.comparison_references),
    )["properties"][f"r{attr_index}"]
    fields = offer["properties"]
    proposal = {
        "requirement": fields["requirement"]["const"],
        "instruction": "Change the fox coat to the green color of the first sample.",
        "action": "existing_object:attribute",
        "target": "fox",
    }
    if "selection" in fields:
        proposal["selection"] = "one"
    if "source_concept" in fields:
        proposal["source_concept"] = "fox coat"
        proposal["source_selector_box_xyxy_norm"] = [0.1, 0.2, 0.6, 0.7]
    if "target_requirement_id" in fields:
        proposal["target_requirement_id"] = fields["target_requirement_id"]["const"]
    return [json.dumps(observations), json.dumps({f"r{attr_index}": proposal})]


def _wire_images(provider: str, call: dict[str, Any]) -> tuple[bytes, ...]:
    if provider == "gemini":
        labelled = call["contents"].parts[1:]
        assert all(part.text.startswith("IMAGE_LABEL: ") for part in labelled[::2])
        return tuple(part.inline_data.data for part in labelled[1::2])
    blocks = call["messages"][-1]["content"]
    if provider == "claude":
        return tuple(
            base64.b64decode(block["source"]["data"])
            for block in blocks
            if block["type"] == "image"
        )
    return tuple(
        base64.b64decode(block["image_url"]["url"].split(",", 1)[1])
        for block in blocks
        if block["type"] == "image_url"
    )


def _receipt_transfers(execution: AuditExecution) -> tuple[Any, ...]:
    if execution.qwen_live_receipt is not None:
        calls = execution.qwen_live_receipt.image_calls
    else:
        assert execution.audit_receipt is not None
        calls = execution.audit_receipt.calls
    assert calls is not None
    return tuple(call.image_transfers for call in calls)


@pytest.mark.parametrize(
    "provider,count", [("local", 1), ("local", 2), ("claude", 1), ("claude", 2), ("gemini", 1)]
)
def test_real_audit_adapters_send_ordered_user_samples_and_bind_actual_transfer(
    project_tmp: Path, provider: str, count: int
) -> None:
    invoked = _with_samples(
        project_tmp, _comparison_invocation(project_tmp, two_roles=count == 2), count
    )
    replies = _replies(invoked)
    if provider == "local":
        transport = ScriptedTransport(replies)
        service = _service(project_tmp, transport, "observation_first_v1")
        execution = service.audit(invoked)
        calls = transport.calls
    else:
        cloud = cloud_audit(provider, project_tmp, replies, "observation_first_v1", invoked)
        execution = cloud.service.audit(invoked)
        calls = cloud.sdk_calls()
        assert len(cloud.ledger_rows()) == 2
    assert execution.plan.recommendation is Recommendation.EDIT
    assert len(execution.plan.edits) == 1
    assert "green color" in execution.plan.edits[0].change_instruction
    if count == 2:
        assert any("eyes" in item for item in execution.plan.edits[0].preserve_content)
    assert not execution.plan.edits[0].reference_ids  # User samples are not legacy knowledge refs.
    assert len(calls) == 2
    expected = tuple(item.manifest.sha256 for item in invoked.images)
    receipt = execution_audit_receipt(execution)
    bind_user_reference_audit(
        receipt, source_sha256=expected[0], user_reference_sha256s=expected[1:]
    )
    for call, attribution in zip(calls, _receipt_transfers(execution), strict=True):
        sent = _wire_images(provider, call)
        assert len(sent) == count + 1
        assert tuple(row.original_sha256 for row in attribution) == expected
        assert tuple(row.label for row in attribution) == tuple(
            item.manifest.label for item in invoked.images
        )
        assert tuple(row.transfer_sha256 for row in attribution) == tuple(
            hashlib.sha256(data).hexdigest() for data in sent
        )
    assert REFERENCE_REGION_EDIT_REVISION in execution.prompt.user_text
    (region,) = execution.plan.regions
    assert region.sam_text == "fox coat"
    assert region.source_selector_box_xyxy_norm == (0.1, 0.2, 0.6, 0.7)
    assert "exclusively in SOURCE" in execution.prompt.system_text
    wire = json.dumps(calls[0], default=str)
    assert REFERENCE_REGION_OBSERVE_REVISION in wire


def test_changing_only_an_authorized_sample_changes_the_actual_comparison_identity(
    project_tmp: Path,
) -> None:
    left_root, right_root = project_tmp / "left", project_tmp / "right"
    left = _with_samples(left_root, _comparison_invocation(left_root), 1)
    right = _with_samples(right_root, _comparison_invocation(right_root), 1, sample_offset=1)
    left_cloud = cloud_audit("claude", left_root, _replies(left), "observation_first_v1", left)
    right_cloud = cloud_audit("claude", right_root, _replies(right), "observation_first_v1", right)
    first = left_cloud.service.audit(left).audit_receipt
    second = right_cloud.service.audit(right).audit_receipt
    assert first is not None and second is not None
    assert first.source_sha256 == second.source_sha256
    assert first.original_prompt_sha256 == second.original_prompt_sha256
    assert tuple(left.user_reference_subjects.values()) == tuple(
        right.user_reference_subjects.values()
    )
    assert first.calls[0].request_sha256 != second.calls[0].request_sha256
    assert (
        _wire_images("claude", left_cloud.sdk_calls()[0])[0]
        == _wire_images("claude", right_cloud.sdk_calls()[0])[0]
    )
    assert (
        _wire_images("claude", left_cloud.sdk_calls()[0])[1]
        != _wire_images("claude", right_cloud.sdk_calls()[0])[1]
    )


@pytest.mark.parametrize("grant", ["absent", "subset", "reversed", "foreign"])
def test_haiku_refuses_missing_partial_or_wrong_picture_consent_before_debit(
    project_tmp: Path, grant: str
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp), grant=grant)
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == USER_REFERENCES_CLOUD_NOT_ALLOWED
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_cloud_policy_veto_wins_even_when_every_sample_has_explicit_consent(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp, allow_cloud=False))
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit-cloud-not-allowed"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_cloud_adapter_cannot_reuse_source_only_permission_for_a_user_sample(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    prompt, schema = render_observation_prompt(
        ledger=ledger,
        original_prompt=invoked.request.original_prompt,
        source=invoked.source_image.manifest,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        comparisons=invoked.comparison_references,
    )
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with cloud.client_context() as client, pytest.raises(QwenClientError) as error:
        client.request_validated(
            prompt=prompt,
            images=invoked.comparison_images,
            owner_run_id=invoked.request.request_id,
            validator=lambda payload: payload,
            expected_schema=schema,
            allow_cloud=True,
            call_kind="observations",
        )
    assert error.value.code == USER_REFERENCES_CLOUD_NOT_ALLOWED
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_cloud_adapter_refuses_a_reserved_user_image_id_relabelled_as_source(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    sample = invoked.user_reference_images[0]
    relabelled = replace(sample, manifest=replace(sample.manifest, label="SOURCE"))
    prompt, schema = render_observation_prompt(
        ledger=ledger,
        original_prompt=invoked.request.original_prompt,
        source=relabelled.manifest,
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with cloud.client_context() as client, pytest.raises(QwenClientError) as error:
        client.request_validated(
            prompt=prompt,
            images=(relabelled,),
            owner_run_id=invoked.request.request_id,
            validator=lambda payload: payload,
            expected_schema=schema,
            allow_cloud=True,
            call_kind="observations",
        )
    assert error.value.code == "audit_image_manifest_mismatch"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_optional_generation_samples_do_not_expand_cloud_audit_transport(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp), required=False)
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    execution = cloud.service.audit(invoked)
    assert invoked.has_reference_images and len(invoked.images) == 3
    assert all(len(_wire_images("claude", call)) == 1 for call in cloud.sdk_calls())
    assert execution.audit_receipt is not None
    for shown in _receipt_transfers(execution):
        assert [item.label for item in shown] == ["SOURCE"]


def test_ambiguous_reference_role_does_not_create_an_edit_or_noop(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    cloud = cloud_audit(
        "claude", project_tmp, _replies(invoked, ambiguous=True), "observation_first_v1", invoked
    )
    execution = cloud.service.audit(invoked)
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits
    assert len(cloud.sdk_calls()) == 1
    assert REFERENCE_AMBIGUOUS_REASON in execution.review_reason_codes
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    # Isolate the sample-only answer from the sample-only source geometry.
    rows = json.loads(_replies(invoked, ambiguous=True)[0])
    for item in rows.values():
        for field in ("source_concept", "source_selection", "source_selector_box_xyxy_norm"):
            item.pop(field, None)
    with pytest.raises(ObservationAuditError, match="verdict is not allowed"):
        parse_observations(
            ledger,
            rows,
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        )


@pytest.mark.parametrize("attested_override", [False, True])
def test_required_sample_ambiguity_stops_other_proposals_even_after_an_attested_violation(
    project_tmp: Path,
    attested_override: bool,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp, two_roles=True))
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    coat, eyes = [
        i for i, item in enumerate(ledger.requirements) if item.kind is RequirementKind.ATTRIBUTE
    ]
    rows = json.loads(_replies(invoked, ambiguous=True)[0])
    rows[f"r{eyes}"]["answer"] = "no - shown but different"
    rows[f"r{eyes}"]["evidence"] = "The SOURCE eyes differ from the second sample."
    if attested_override:
        invoked = replace(
            invoked,
            attested_violations=(
                AttestedViolation(
                    ledger.requirements[coat].id,
                    "qualified-test-provider",
                    "direct",
                ),
            ),
        )
    cloud = cloud_audit("claude", project_tmp, [json.dumps(rows)], "observation_first_v1", invoked)
    execution = cloud.service.audit(invoked)
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert not execution.plan.edits
    assert REFERENCE_AMBIGUOUS_REASON in execution.review_reason_codes
    assert len(cloud.sdk_calls()) == 1
    if attested_override:
        assert execution.observation is not None
        assert execution.observation[coat].reference_ambiguous
        assert execution.observation[coat].status.value == "violated"


@pytest.mark.parametrize("fault", ["missing", "reordered", "role", "wrong_digest"])
def test_user_manifest_cannot_override_declared_digest_role_or_order(
    project_tmp: Path, fault: str
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    first, second = invoked.user_reference_images
    if fault == "missing":
        images = (first,)
    elif fault == "reordered":
        images = (second, first)
    elif fault == "role":
        images = (replace(first, manifest=replace(first.manifest, label="SOURCE")), second)
    else:
        images = (replace(first, manifest=replace(first.manifest, sha256="0" * 64)), second)
    with pytest.raises(ValueError, match="audit user reference"):
        replace(invoked, user_reference_images=images)


def test_cloud_reads_the_actual_bound_file_before_any_provider_call(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    first, second = invoked.user_reference_images
    invoked = replace(invoked, user_reference_images=(replace(first, path=second.path), second))
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit_image_unreadable"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_unattributed_adapter_response_cannot_authorize_a_reference_proposal(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    transport = ScriptedTransport(_replies(invoked))
    service = _service(project_tmp, transport, "observation_first_v1")
    original_client_context = service._client_context

    @contextmanager
    def corrupt_transfer():
        with original_client_context() as client:
            original = client.request_validated

            def request_with_bad_attribution(**kwargs: Any) -> Any:
                result = original(**kwargs)
                raw = result.raw_responses[0]
                transfers = list(raw.image_transfers)
                transfers[1] = dict(transfers[1]) | {"original_sha256": "0" * 64}
                return replace(
                    result, raw_responses=(replace(raw, image_transfers=tuple(transfers)),)
                )

            monkeypatch.setattr(client, "request_validated", request_with_bad_attribution)
            yield client

    service._client_context = corrupt_transfer
    with pytest.raises(AuditExecutionError) as error:
        service.audit(invoked)
    assert error.value.code == "audit-image-attribution-mismatch"
    assert len(transport.calls) == 1


def test_a_legacy_reference_scope_cannot_be_silently_mixed_into_new_observation_call(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    legacy = _sample(3)
    path = project_tmp / invoked.request.output_dir / "legacy-reference.png"
    path.write_bytes(legacy.data)
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="REFERENCE:legacy",
            image_id="legacy",
            sha256=legacy.sha256,
            width=16,
            height=12,
        ),
        path,
    )
    invoked = replace(
        invoked,
        request=invoked.request.model_copy(update={"explicit_reference_ids": ("legacy",)}),
        reference_images=(attachment,),
        reference_requirement_allowlist={"legacy": frozenset({ledger.requirements[0].id})},
    )
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit-mixed-reference-protocol-unsupported"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_backend_count_admission_counts_source_and_every_required_sample(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    backend = VlmBackendDefinition.model_validate(
        {
            "provider": "claude",
            "model_id": "claude-haiku-5-5",
            "connection": None,
            "capabilities": {
                "image_input": True,
                "structured_output": "json_schema",
                "max_images": 2,
            },
        }
    )
    cloud = cloud_audit(
        "claude", project_tmp, _replies(invoked), "observation_first_v1", invoked, backend=backend
    )
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == CODE_CAPABILITY
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []
    cloud.service._backend = backend.model_copy(
        update={"capabilities": backend.capabilities.model_copy(update={"max_images": 3})}
    )
    assert cloud.service.audit(invoked).plan.recommendation is Recommendation.EDIT


def test_gemini_respects_existing_provider_cap_even_without_a_service_backend_override(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp, two_roles=True))
    cloud = cloud_audit("gemini", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    # The test rig's configured limit is two total images. A third cannot be trimmed.
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit_setup_refused"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_job_reference_limit_is_enforced_before_a_cloud_call(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    restricted = replace(
        invoked,
        request=invoked.request.model_copy(
            update={
                "policy": invoked.request.policy.model_copy(update={"max_reference_images": 1}),
            }
        ),
    )
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(restricted)
    assert error.value.code == "audit-user-reference-limit-exceeded"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []
    permitted = replace(
        invoked,
        request=invoked.request.model_copy(
            update={
                "policy": invoked.request.policy.model_copy(update={"max_reference_images": 2}),
            }
        ),
    )
    assert cloud.service.audit(permitted).plan.recommendation is Recommendation.EDIT


def test_local_transport_fit_is_attributed_without_replacing_the_original(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    transport = ScriptedTransport(_replies(invoked))

    @contextmanager
    def client_context():
        with QwenClient(
            project_root=project_tmp,
            config=QwenClientConfig(
                base_url="http://127.0.0.1:8080/v1",
                expected_model="qwen35-2b",
                image_transfer=ImageTransferSettings(
                    max_transfer_bytes=16_777_216,
                    max_edge_px=32,
                    min_edge_px=8,
                    max_aspect_error=0.05,
                ),
            ),
            transport=transport,
        ) as client:
            yield client

    service = QwenAuditService(
        paths=ProjectPaths(project_tmp),
        renderer=VlmPromptRenderer(Path(__file__).resolve().parents[2]),
        client_context=client_context,
        protocol="observation_first_v1",
        not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
    )
    execution = service.audit(invoked)
    source_record = _receipt_transfers(execution)[0][0]
    assert source_record.original_sha256 == invoked.request.source_sha256
    assert max(source_record.transfer_width, source_record.transfer_height) == 32
    assert source_record.transfer_sha256 != source_record.original_sha256
    assert (
        source_record.transfer_sha256
        == hashlib.sha256(_wire_images("local", transport.calls[0])[0]).hexdigest()
    )
    assert (
        hashlib.sha256(Path(invoked.source_image.path).read_bytes()).hexdigest()
        == source_record.original_sha256
    )


def test_full_plan_protocol_also_carries_the_user_roster_without_legacy_assignments(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp, edit_job=False))
    ledger = invoked.trusted_requirement_ledger
    assert ledger is not None
    # The prerecorded double has a complete comparison and requests no edits.
    replies = json.loads(_replies(invoked)[0])
    for row in replies.values():
        row["answer"] = "yes - clearly shown"
        row["evidence"] = "Observed in SOURCE."
    plan = assemble_audit_plan(
        ledger=ledger,
        verdicts=parse_observations(
            ledger,
            replies,
            not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS,
        ),
        original_prompt=invoked.request.original_prompt,
    )
    cloud = cloud_audit("claude", project_tmp, [json.dumps(plan)], "full_audit_plan_v06", invoked)
    execution = cloud.service.audit(invoked)
    assert execution.plan.recommendation is Recommendation.UNCHANGED
    assert len(_wire_images("claude", cloud.sdk_calls()[0])) == 3
    assert "USER_REFERENCE_COMPARISONS_JSON" in execution.prompt.user_text
    assert execution.audit_receipt is not None
    assert execution.audit_receipt.calls[0].stage == "full_audit"
    bind_user_reference_audit(
        execution.audit_receipt,
        source_sha256=invoked.request.source_sha256,
        user_reference_sha256s=tuple(x.manifest.sha256 for x in invoked.user_reference_images),
    )


def test_full_legacy_protocol_refuses_a_typed_edit_comparison_before_provider_call(
    project_tmp: Path,
) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "full_audit_plan_v06", invoked)
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit-user-reference-full-edit-unsupported"
    assert not cloud.sdk_calls() and cloud.ledger_rows() == []


def test_cancellation_between_comparison_calls_spends_no_second_call(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    before_call(cloud, 2, lambda: cloud.service.cancel(invoked.request.request_id))
    with pytest.raises(AuditExecutionError) as error:
        cloud.service.audit(invoked)
    assert error.value.code == "audit_cancelled"
    assert len(cloud.sdk_calls()) == len(cloud.ledger_rows()) == 1


@pytest.mark.parametrize("field", ["source_concept", "source_selector_box_xyxy_norm", "selection"])
def test_region_replan_cannot_redirect_the_observed_target(project_tmp: Path, field: str) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    replies = _replies(invoked)
    changed = json.loads(replies[-1])
    (row,) = changed.values()
    if field == "selection":
        row.update(selection="all", source_concept="", source_selector_box_xyxy_norm=[])
    elif field == "source_concept":
        row[field] = "lamp"
    else:
        row[field] = [0.6, 0.7, 0.9, 1]
    transport = ScriptedTransport([*replies, json.dumps(changed)])
    service = _service(project_tmp, transport, "observation_first_v1")
    first = service.audit(invoked)
    assert first.observation is not None and first.plan.edits
    result = service.replan_region(
        invoked,
        verdicts=first.observation,
        hint=RegionHint(box_percent_xyxy=(10, 20, 60, 70), avoid_targets=("tree",)),
        attempt=1,
        timeout_seconds=30.0,
    )
    assert not result.plan.edits and result.plan.recommendation is Recommendation.REVIEW
    assert "attribute_grounding_mismatch" in result.review_reason_codes


def test_region_replan_comparison_reuses_exact_sample_roster(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    replies = _replies(invoked)
    transport = ScriptedTransport([*replies, replies[-1]])
    service = _service(project_tmp, transport, "observation_first_v1")
    first = service.audit(invoked)
    assert first.observation is not None
    result = service.replan_region(
        invoked,
        verdicts=first.observation,
        hint=RegionHint(box_percent_xyxy=(10, 20, 60, 70), avoid_targets=("tree",)),
        attempt=1,
        timeout_seconds=30.0,
    )
    assert len(transport.calls) == 3
    bind_user_reference_audit(
        execution_audit_receipt(result),
        source_sha256=invoked.request.source_sha256,
        user_reference_sha256s=tuple(x.manifest.sha256 for x in invoked.user_reference_images),
        region_replan=True,
    )
    assert result.qwen_live_receipt is not None
    assert "replan-region-01" in result.qwen_live_receipt.response_artifact_relative_path
    with pytest.raises(AuditReceiptError, match="call sequence"):
        bind_user_reference_audit(
            execution_audit_receipt(result),
            source_sha256=invoked.request.source_sha256,
            user_reference_sha256s=tuple(x.manifest.sha256 for x in invoked.user_reference_images),
        )
    assert first.qwen_live_receipt is not None and first.qwen_live_receipt.image_calls is not None
    omitted = first.qwen_live_receipt.model_copy(
        update={
            "image_calls": first.qwen_live_receipt.image_calls[1:],
        }
    )
    with pytest.raises(AuditReceiptError):
        bind_user_reference_audit(
            omitted,
            source_sha256=invoked.request.source_sha256,
            user_reference_sha256s=tuple(x.manifest.sha256 for x in invoked.user_reference_images),
        )


def test_placement_spatial_query_is_still_source_only_when_samples_exist(project_tmp: Path) -> None:
    invoked = _with_samples(
        project_tmp, cat_invocation(project_tmp, reviewed(max_extra_vlm_calls=1))
    )
    cloud = cloud_audit(
        "claude",
        project_tmp,
        [*_scripted_cat_calls(), json.dumps(cat_reply())],
        "observation_first_v1",
        invoked,
        placement=PLACEMENT_LIMITS,
    )
    execution = cloud.service.audit(invoked)
    assert execution.placement_proposal is not None
    assert [len(_wire_images("claude", call)) for call in cloud.sdk_calls()] == [3, 3, 1]
    assert execution.audit_receipt is not None
    assert [len(part) for part in _receipt_transfers(execution)] == [3, 3, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", [None, "wrong_job", "missing"])
async def test_production_factory_reloads_only_durable_ordered_user_assets(
    project_tmp: Path, fault: str | None
) -> None:
    # Put the test correction artifact store in the same project-local runs area used by audit.
    root = project_tmp / "runs"
    root.mkdir()
    runtime = composed_runtime(root)
    source = png_bytes()
    samples = (_sample(1), _sample(2))
    durable = request(source).model_copy(
        update={"upstream_metadata": declare_user_references(samples)}
    )
    try:
        submission = runtime.submit(
            durable,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="visual-user-references",
            evaluated_at=datetime.now(UTC),
        )
        if fault == "wrong_job":
            other = durable.model_copy(
                update={"request_id": "another-job", "output_dir": "runs/other"}
            )
            runtime.submit(
                other,
                actor_id="actor-1",
                source_bytes=source,
                source_media_type="image/png",
                reference_bundle=None,
                idempotency_key="other-visual-user-references",
                evaluated_at=datetime.now(UTC),
            )
            runtime.store_user_references(other.request_id, samples)
        else:
            runtime.store_user_references(durable.request_id, samples[:1] if fault else samples)
        if fault:
            with pytest.raises(CorrectionRuntimeError):
                _planning_invocation(runtime, submission, source)
            return
        invocation = _planning_invocation(runtime, submission, source)
        replayed = _planning_invocation(runtime, submission, source)
        assert invocation.audit.user_reference_images == replayed.audit.user_reference_images
        assert tuple(item.manifest.sha256 for item in invocation.audit.images) == (
            durable.source_sha256,
            *(sample.sha256 for sample in samples),
        )
        assert tuple(
            Path(item.path).read_bytes() for item in invocation.audit.user_reference_images
        ) == tuple(sample.data for sample in samples)
        assert not invocation.audit.reference_images
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_user_sample_uses_the_same_validated_durable_pixel_limit_as_source(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    with Image.new("RGB", (40, 40), "red") as image, io.BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    sample = UserSuppliedReference(hashlib.sha256(data).hexdigest(), "image/png", "sample", data)
    durable = request(source).model_copy(
        update={"upstream_metadata": declare_user_references((sample,))}
    )
    try:
        runtime.submit(
            durable,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="oversize-visual-sample",
            evaluated_at=datetime.now(UTC),
        )
        # The source/header bound is the test profile's non-default value (1,000 pixels).
        assert runtime.max_source_image_pixels == 1_000
        with pytest.raises(ValueError, match="pixel"):
            runtime.store_user_references(durable.request_id, (sample,))
        assert all(
            item.kind is not CorrectionArtifactKind.USER_REFERENCE_IMAGE
            for item in runtime.store.artifacts_for_job(durable.request_id)
        )
    finally:
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong_prefix", [False, True])
async def test_production_prior_reference_plan_and_gate_bind_the_same_audit_images(
    project_tmp: Path, wrong_prefix: bool
) -> None:
    staged = _comparison_invocation(project_tmp)
    ledger = staged.trusted_requirement_ledger
    assert ledger is not None
    samples = (_sample(1), _sample(2))
    root = project_tmp / "runs"
    grants = grants_from_pairs({(ChangeKind.ATTRIBUTE, ChangeScope.TARGET)})
    runtime = composed_runtime(root, change_kind_ceiling=grants)
    source = png_bytes()
    base = request(source)
    references = tuple(
        PlannedEditReference(
            reference_id=item.reference_id,
            automatic=False,
            original_sha256=item.sha256,
            requirement_ids=(),
            sent_sha256=item.sha256,
            sent_width=16,
            sent_height=12,
            sent_byte_count=len(item.data),
        )
        for item in samples
    )
    plan = EditReferencePlan(
        source_sha256=base.source_sha256,
        ledger_sha256=ledger.sha256,
        bundle_sha256=None,
        canvas_sha256=None,
        route_id=base.provider_profile_id,
        references=tuple(reversed(references)) if wrong_prefix else references,
    )
    prior = PriorGenerationMaterial(
        ledger=ledger,
        ledger_sha256=ledger.sha256,
        frozen_bundle=NO_BUNDLE,
        edit_reference_plan=plan,
    )
    durable = base.model_copy(
        update={
            "original_prompt": staged.request.original_prompt,
            "edit_job": "edit-v1",
            "policy": base.policy.model_copy(update={"change_kinds": grants}),
            "upstream_metadata": {
                **declare_user_references(samples),
                EDIT_REFERENCE_PLAN_SHA256: plan.sha256,
            },
        }
    )
    try:
        submission = runtime.submit(
            durable,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="visual-prior-plan",
            evaluated_at=datetime.now(UTC),
        )
        runtime.store_user_references(durable.request_id, samples)
        if wrong_prefix:
            with pytest.raises(RuntimeError, match="edit_reference_plan_mismatch"):
                _planning_invocation(runtime, submission, source, prior=prior)
            return
        invocation = _planning_invocation(runtime, submission, source, prior=prior)
        assert invocation.planning.edit_instruction is True
        auditor_inputs = replace(invocation.audit, trusted_requirement_ledger=ledger)
        transport = ScriptedTransport(_replies(auditor_inputs))
        service = _service(project_tmp, transport, "observation_first_v1")
        outcome = await coordinator(service).run(invocation)  # type: ignore[arg-type]
        assert outcome.status is PreEditorStatus.AWAITING_REVIEW, outcome.reason_codes
        assert outcome.review_bundle is not None
        assert outcome.review_bundle.edit_reference_plan == plan
        grounded = outcome.review_bundle.audit_plan
        assert grounded.regions[0].sam_text == "fox coat"
        assert grounded.entities[0].description == "fox"
        assert not reconcile_audit_plan(ledger, grounded).edit_authorized
        assert reconcile_audit_plan(ledger, grounded, reference_comparison=True).edit_authorized
        region = grounded.regions[0]
        for invalid in (
            region.model_copy(update={"source_selector_box_xyxy_norm": None}),
            region.model_copy(update={"selector_box_xyxy_norm": (0.0, 0.0, 1.0, 1.0)}),
        ):
            changed = grounded.model_copy(update={"regions": (invalid,)})
            assert not reconcile_audit_plan(
                ledger, changed, reference_comparison=True
            ).edit_authorized
        assert "green color" in outcome.review_bundle.audit_plan.edits[0].change_instruction
        bind_user_reference_audit(
            outcome.review_bundle.qwen_live_receipt,
            source_sha256=durable.source_sha256,
            user_reference_sha256s=tuple(item.sha256 for item in samples),
        )
    finally:
        await runtime.close()


@given(st.lists(st.binary(min_size=3, max_size=16), min_size=2, max_size=5, unique=True))
def test_consent_is_bound_to_full_ordered_unique_digest_roster(values: list[bytes]) -> None:
    references = tuple(
        UserSuppliedReference(hashlib.sha256(value).hexdigest(), "image/png", "sample", value)
        for value in values
    )
    metadata = declare_user_references(references)
    digests = tuple(item.sha256 for item in references)
    metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY] = ",".join(digests)
    assert user_reference_cloud_allowed(metadata, digests)
    assert not user_reference_cloud_allowed(metadata, tuple(reversed(digests)))
    assert not user_reference_cloud_allowed(metadata, digests[:-1])
    assert not user_reference_cloud_allowed(metadata, (*digests, digests[0]))
    assert not user_reference_cloud_allowed(metadata, ("0" * 64, *digests[1:]))


def test_review_receipt_rejects_omitted_or_swapped_user_attribution(project_tmp: Path) -> None:
    invoked = _with_samples(project_tmp, _comparison_invocation(project_tmp))
    cloud = cloud_audit("claude", project_tmp, _replies(invoked), "observation_first_v1", invoked)
    receipt = cloud.service.audit(invoked).audit_receipt
    assert receipt is not None
    call = receipt.calls[0]
    assert call.image_transfers is not None
    source, first, second = call.image_transfers
    for transfers in (None, (source, first), (source, second, first)):
        forged = receipt.model_copy(
            update={
                "calls": (call.model_copy(update={"image_transfers": transfers}), receipt.calls[1])
            }
        )
        with pytest.raises(AuditReceiptError):
            bind_user_reference_audit(
                forged,
                source_sha256=invoked.request.source_sha256,
                user_reference_sha256s=(first.original_sha256, second.original_sha256),
            )
