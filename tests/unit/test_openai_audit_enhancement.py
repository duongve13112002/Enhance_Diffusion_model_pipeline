"""Offline contract tests for lane 1C through the real SQLite ledger and SDK hooks."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import Recommendation, RequirementKind
from image_correction.audit_receipt import (
    AUDIT_UNSUPPORTED,
    AuditExecutionReceiptV2,
    AuditReceiptError,
    HistoricalAuditReceiptError,
    audit_receipt_view,
    configured_audit_identity,
    parse_audit_receipt,
    planner_evidence_source,
    verify_audit_receipt,
)
from image_correction.audit_service import AuditExecutionError
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.generation_media_authority import GenerationMediaAuthority
from image_correction.model_text_reader import bound_model_text_job
from image_correction.openai_audit_enhancement import (
    EnhancementClient,
    EnhancementCodec,
    EnhancementRequest,
    audit_projection,
    reference_images,
    role_provider,
)
from image_correction.openai_planner_schema import project_openai_planner_schema
from image_correction.openai_vlm_provider import (
    OpenAIVlmProvider,
    transfer_receipt,
    wire_input,
)
from image_correction.openai_vlm_settings import (
    CallAdmission,
    JobGrant,
    OpenAIVlmSettings,
    Vision,
    strict_format,
)
from image_correction.paths import ProjectPaths
from image_correction.prompt_enhancement import (
    REWRITE_OUTPUT_TRUNCATED,
    REWRITE_STAGE,
    SAME_INTENT_STAGE,
    EnhancementOutput,
    PromptEnhancer,
    SameIntentOutput,
    same_intent_request,
    same_intent_user_text,
    untrusted_ledger_rewrite_accepted,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reader_judges import _validate_reader_payload
from image_correction.requirement_ledger import CoverageVerdict, PlannerAttemptKind
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vast_flow_profile import merge_overlay
from image_correction.verification_contracts import verification_relation
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_prompts import VlmPromptRenderer
from image_correction.vlm_providers import ProviderImage, ProviderRequest, ProviderSetupError
from image_correction.vlm_selection import identity_digest
from tests.support.model_text import clear_reader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import audit_provider_rig
from tests.unit.audit_provider_rig import cloud_invocation, prompt_digest
from tests.unit.claude_fixtures import image
from tests.unit.gemini_edit_rig import make_edit_rig
from tests.unit.test_audit_receipt_binding import altered_sent_hash, made
from tests.unit.test_cloud_audit_service import EDIT_REPLY, ONE_WRONG, in_long_directory
from tests.unit.test_generation_enhancement import attachment
from tests.unit.test_observation_audit import ledger, observations
from tests.unit.test_openai_requirement_provider import (
    _output,
    _pad_openai,
    _raw,
    _runtime,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_prompt_enhancement_modes import (
    EQUIVALENT,
    FOX_ITEMS,
    GENERATOR_LIMIT,
    ORIGINAL,
    GeneratorTokenizerDouble,
    reply,
    trusted_ledger,
)
from tests.unit.test_user_reference_audit import _with_samples

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).resolve().parents[2]
OFFLINE_CALL_TIMEOUT = 120.0
# The source PNG behind tests/fixtures/audit-receipt-v2-claude.jsonl. Encoding it again binds
# other bytes wherever Pillow runs on another zlib, so the recorded bytes are kept here.
HISTORICAL_SOURCE_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000040000000400802000000250be6890000007c49444154789cd5"
    "ce4111003008c0b0aefe3d33113cb84641ded026711227711227711227711227711227711227711227711227"
    "7112277112277112277112277112277112277112277112277112277112277112277112277112277112277112"
    "277112277112277112277112277112277112277112277112e77560eb035285017f7d148b7e0000000049454e"
    "44ae426082"
)


def profile() -> dict[str, Any]:
    result = _raw()
    overlay = ROOT / "configs/overlays/openai-vlm-vision.example.yaml"
    merge_overlay(result, load_profile_yaml(overlay.read_text(encoding="utf-8")))
    return result


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def resolved(
    tmp_path: Path,
    *,
    audit: Any,
    chat: bool,
    references: tuple[Any, ...] = (),
    window: dict[str, Any] | None = None,
    max_images: int | None = None,
    image_transfer: dict[str, Any] | None = None,
    runtime_source: bool = False,
    changes: Callable[[dict[str, Any]], None] | None = None,
) -> ResolvedRuntimeSettings:
    """``runtime_source``: the edit grant waits for its linked generation's picture as SOURCE.

    ``changes`` edits the raw profile last, before its manifest is pinned.
    """
    raw = profile()
    merge_overlay(raw["openai_vlm"]["window"], window or {})
    raw["openai_vlm"]["capability"]["vision"]["image_transfer"].update(image_transfer or {})
    if max_images is not None:
        raw["openai_vlm"]["capability"]["vision"]["max_images"] = max_images
        backend = raw["vlm_backends"][raw["vlm_role_backends"]["audit"]]
        backend["capabilities"]["max_images"] = max_images
    raw["openai_vlm"].update(
        max_output_tokens=2048,
        wire_api="chat_completions" if chat else "responses",
        timeout_seconds=OFFLINE_CALL_TIMEOUT,
    )
    raw["vlm"]["enhancement"].update(
        max_output_tokens=2048,
        rewrite_max_output_tokens=2048,
        call_timeout_seconds=OFFLINE_CALL_TIMEOUT,
    )
    if changes is not None:
        changes(raw)
    pictures = []
    for item in audit.comparison_images:
        data = Path(item.path).read_bytes()
        media_type = "image/jpeg" if data.startswith(b"\xff\xd8") else "image/png"
        pictures.append(ProviderImage(item.manifest.label, media_type, data))
    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    original = {"mode": "generate", "original_sha256": digest(ORIGINAL)}
    edit = {"mode": "edit", "original_sha256": prompt_digest(audit)}
    audited = [transfer_receipt(i, picture) for i, picture in enumerate(pictures)]
    shown = [{"runtime": "source"}, *audited[1:]] if runtime_source else audited
    refs = [transfer_receipt(i, image) for i, image in enumerate(reference_images(references))]
    grant = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {
            "variants": [block.reviewed_transport(ProjectPaths(tmp_path))[1]],
            "grants": [
                original
                | {
                    "parent": None,
                    "roles": ["prompt_enhancement", "edit_planner", "concept_select"],
                    "transfers": [{"role": "prompt_enhancement", "receipts": refs}] if refs else [],
                },
                edit
                | {
                    "parent": original,
                    "roles": ["audit"],
                    "transfers": [{"role": "audit", "receipts": shown}],
                },
            ],
        },
        "jobs": [original, edit],
    }
    path = tmp_path / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(grant)
    path.write_bytes(body.encode())
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = digest(body)
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(tmp_path), {}, {}, {}
    )


def response(payload: dict[str, Any], *, chat: bool) -> dict[str, Any]:
    wire = json.dumps(payload, ensure_ascii=False)
    return {"answer": {"content": wire}} if chat else _output(wire)


def user_parts(body: dict[str, Any], *, chat: bool) -> str | list[dict[str, Any]]:
    if chat:
        return cast("str | list[dict[str, Any]]", body["messages"][1]["content"])
    user_input = body["input"]
    if isinstance(user_input, str):
        return user_input
    assert isinstance(user_input, list)
    (message,) = user_input
    assert set(message) == {"role", "content"} and message["role"] == "user"
    assert isinstance(message["content"], list)
    return message["content"]


def candidate_payload(
    text: str, *, include_negation: bool = True
) -> tuple[Any, Any, dict[str, Any]]:
    envelope = build_prompt_envelope(
        prompt_id="enhancement-candidate",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    rendered = render_requirement_planner_prompt_for_envelopes(
        envelope,
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        language_fields=True,
    )
    items = (
        FOX_ITEMS
        if include_negation
        else tuple(item for item in FOX_ITEMS if item[0] != "negative" and item[1] != "hat")
    )
    payload = json.loads(reply(items))
    payload.update(contract_version="5", source_selectors=[], language=["en"])
    for row in payload["requirements"]:
        row["change_kind"] = "attribute"
        row["polarity"] = "negative" if row["kind"] == "negative" else "affirmative"
        if "depends_on" in row:
            row["requested_edit"] = False
    _validate_reader_payload(payload, rendered.response_schema)
    return envelope, rendered, payload


def test_import_origin_and_example_pins() -> None:
    import image_correction

    assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
    settings = RuntimeSettings.model_validate(profile())
    assert settings.openai_vlm is not None
    grants, _, _ = settings.openai_vlm.resolve_grant(ProjectPaths(ROOT))
    assert {role for grant in grants.values() for role in grant.roles} == {
        "concept_select",
        "edit_planner",
        "audit",
        "prompt_enhancement",
    }


def test_openai_attests_only_when_listed_and_never_authors_a_reviewed_plan() -> None:
    assert verification_relation("openai", "gpt-6-luna", "local", "fixture") == "different_provider"
    assert verification_relation("local", "fixture", "openai", "gpt-6-luna") == "different_provider"
    assert verifier_may_attest("openai", ["local", "openai"])
    assert not verifier_may_attest("openai", ["local", "claude", "gemini"])
    with pytest.raises(AuditReceiptError, match="no reviewed-plan authority"):
        planner_evidence_source("openai_live")


@pytest.mark.parametrize("chat", [False, True])
def test_source_audit_and_proposal_bind_the_actual_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    invocation = replace(cloud_invocation(tmp_path), trusted_requirement_ledger=ledger(tagged=True))
    configured = resolved(tmp_path, audit=invocation, chat=chat)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(
        monkeypatch,
        [429, response(observations(*ONE_WRONG), chat=chat), response(EDIT_REPLY, chat=chat)],
        chat=chat,
    )
    with _runtime(configured, monkeypatch) as runtime:
        execution = runtime.auditor.audit(invocation)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    expected = configured_audit_identity(configured)
    assert (
        verify_audit_receipt(
            configured.project_paths, receipt, invocation.request.output_dir, expected=expected
        ).provider_id
        == "openai"
    )
    assert len(calls) == 3
    for body in calls:
        parts = user_parts(body, chat=chat)
        assert isinstance(parts, list)
        assert len(parts) == 3 and parts[1]["text"] == "SOURCE"
    provider = role_provider(configured, "prompt_enhancement", "generate")
    assert provider._ledger.capacity().remaining_calls == 497
    with provider._ledger._transaction() as db:
        evidence = db.execute(
            "SELECT call_id, request_sha256 FROM openai_attempts "
            "WHERE role = 'audit' AND state = 'settled'"
        ).fetchall()
    assert {(digest(call_id), request_hash) for call_id, request_hash in evidence} == {
        (call.call_id_sha256, call.request_sha256) for call in receipt.calls
    }
    forged = receipt.model_copy(update={"source_sha256": "f" * 64})
    with pytest.raises(AuditReceiptError, match="source binding"):
        verify_audit_receipt(
            configured.project_paths, forged, invocation.request.output_dir, expected=expected
        )
    for moved in ("nothing", "reply", "record"):
        altered = altered_sent_hash(tmp_path, receipt.model_dump(mode="json"), 1, moved)
        assert audit_receipt_view(altered).picture_evidence == "bound"
        with pytest.raises(AuditReceiptError):
            verify_audit_receipt(
                configured.project_paths, altered, invocation.request.output_dir, expected=expected
            )


def test_an_openai_audit_whose_replies_cannot_be_stored_makes_no_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation = replace(cloud_invocation(tmp_path), trusted_requirement_ledger=ledger(tagged=True))
    configured = resolved(tmp_path, audit=invocation, chat=False)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("credential read"))
    calls = mock_sdk(monkeypatch, [])
    with (
        _runtime(configured, monkeypatch) as runtime,
        pytest.raises(AuditExecutionError) as refused,
    ):
        runtime.auditor.audit(in_long_directory(invocation))
    assert refused.value.code == "raw-response-path-unavailable" and not calls
    provider = role_provider(configured, "prompt_enhancement", "generate")
    assert provider._ledger.capacity().remaining_calls == 500


@pytest.mark.parametrize("provider", ["local", "gemini"])
def test_historical_receipt_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    if provider == "gemini":
        monkeypatch.setattr(
            audit_provider_rig,
            "make_edit_rig",
            partial(make_edit_rig, timeout_seconds=OFFLINE_CALL_TIMEOUT),
        )
    existing = made(provider, tmp_path)
    assert existing.verify().provider_id == provider


def test_historical_receipt_stored_form_is_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The existing synthetic audit rig supplies the original reply artifacts for the stored record.
    fixture = ROOT / "tests/fixtures/audit-receipt-v2-claude.jsonl"
    (stored,) = fixture.read_bytes().splitlines()
    receipt = parse_audit_receipt(json.loads(stored))
    source = replace(
        image(size=(64, 64)),
        sha256=hashlib.sha256(HISTORICAL_SOURCE_PNG).hexdigest(),
        data=HISTORICAL_SOURCE_PNG,
    )
    monkeypatch.setattr(audit_provider_rig, "image", lambda **_: source)
    existing = made("claude", tmp_path)
    assert receipt.model_dump_json().encode() == stored
    assert isinstance(receipt, AuditExecutionReceiptV2)
    assert isinstance(existing.receipt, AuditExecutionReceiptV2)
    for historical, generated in zip(receipt.calls, existing.receipt.calls, strict=True):
        reply = tmp_path / generated.response_artifact_relative_path
        (tmp_path / historical.response_artifact_relative_path).write_bytes(reply.read_bytes())
    # It still reads, and its replies are intact, but its pictures have no proof.
    assert existing.verify().picture_evidence == "bound"
    with pytest.raises(HistoricalAuditReceiptError):
        existing.verify(receipt)
    for historical, generated in zip(receipt.calls, existing.receipt.calls, strict=True):
        # The rig creates fresh call IDs for each execution.
        assert generated.request_sha256 == historical.request_sha256


def test_openai_audit_refuses_image_scope_and_consent_before_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation = cloud_invocation(tmp_path)
    configured = resolved(tmp_path, audit=invocation, chat=False)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("credential read"))
    calls = mock_sdk(monkeypatch, [])
    no_consent = invocation.request.model_copy(
        update={"policy": invocation.request.policy.model_copy(update={"allow_cloud": False})}
    )
    reference = replace(
        invocation.source_image,
        manifest=replace(
            invocation.source_image.manifest, label="REFERENCE:sample", image_id="sample"
        ),
    )
    with_reference = replace(
        invocation,
        request=invocation.request.model_copy(update={"explicit_reference_ids": ["sample"]}),
        reference_images=(reference,),
        reference_requirement_allowlist={"sample": frozenset()},
    )
    with _runtime(configured, monkeypatch) as runtime:
        base = invocation.trusted_requirement_ledger
        assert base is not None
        count = base.requirements[0].model_copy(update={"kind": RequirementKind.COUNT})
        unsupported_invocations = (
            (with_reference, AUDIT_UNSUPPORTED),
            # The job grant lists SOURCE alone, so a compared picture has no permission to travel.
            (_with_samples(tmp_path, invocation, count=1), "audit_image_manifest_mismatch"),
            (
                replace(
                    invocation,
                    trusted_requirement_ledger=base.model_copy(
                        update={"requirements": (count, *base.requirements[1:])}
                    ),
                ),
                AUDIT_UNSUPPORTED,
            ),
        )
        for unsupported_invocation, code in unsupported_invocations:
            with pytest.raises(AuditExecutionError) as unsupported:
                runtime.auditor.audit(unsupported_invocation)
            assert unsupported.value.code == code
        with pytest.raises(AuditExecutionError) as refused:
            runtime.auditor.audit(replace(invocation, request=no_consent))
        assert refused.value.code == "audit-cloud-not-allowed"
    assert calls == []


def test_observation_only_audit_reports_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation = replace(cloud_invocation(tmp_path), trusted_requirement_ledger=ledger(tagged=True))
    configured = resolved(tmp_path, audit=invocation, chat=False)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    answers = observations(*ONE_WRONG[:-1], "yes - clearly shown")
    calls = mock_sdk(monkeypatch, [response(answers, chat=False)])
    with _runtime(configured, monkeypatch) as runtime:
        execution = runtime.auditor.audit(invocation)
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True])
async def test_ordered_rewrite_then_text_only_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    images = (attachment(1), attachment(2))
    configured = resolved(tmp_path, audit=cloud_invocation(tmp_path), chat=chat, references=images)
    envelope, rendered, payload = candidate_payload(ORIGINAL)
    padded = _pad_openai(payload, rendered.response_schema)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(
        monkeypatch,
        [
            response({"prompt": ORIGINAL, "image_references": []}, chat=chat),
            response(padded, chat=chat),
        ],
        chat=chat,
    )
    provider = role_provider(configured, "prompt_enhancement", "generate")
    deadline = asyncio.get_running_loop().time() + 2 * OFFLINE_CALL_TIMEOUT
    assert provider.admission_refusal(allow_cloud=False, original_prompt_sha256=digest(ORIGINAL))

    def client() -> EnhancementClient:
        return EnhancementClient(
            provider,
            job_id="job",
            original=ORIGINAL,
            allow_cloud=True,
            timeout_seconds=OFFLINE_CALL_TIMEOUT,
            deadline=deadline,
            check_output_tokens=2048,
        )

    async def rewrite(adapter: EnhancementClient, ordered: tuple[Any, ...]) -> None:
        await adapter.request_inline_completion(
            system_text="Rewrite the prompt.",
            user_text=ORIGINAL,
            images=ordered,
            owner_run_id="owner",
            stage=REWRITE_STAGE,
            response_schema=EnhancementOutput.model_json_schema(),
            timeout_seconds=OFFLINE_CALL_TIMEOUT,
            max_output_tokens=2048,
        )

    with pytest.raises(ProviderSetupError):
        await rewrite(client(), tuple(reversed(images)))
    assert calls == []
    adapter = client()
    with pytest.raises(ProviderSetupError):
        await adapter.request_candidate_ledger(
            envelope, rendered, owner_run_id="owner", timeout_seconds=OFFLINE_CALL_TIMEOUT
        )
    with pytest.raises(ProviderSetupError, match="requires its admitted rewrite"):
        await provider.complete(
            EnhancementRequest(
                "forged-check",
                rendered.prompt_revision,
                rendered.system_text,
                rendered.user_text,
                project_openai_planner_schema(rendered.response_schema),
                identity=provider.bind_transfers(job_id="job", produced={}),
                original=ORIGINAL,
                check=rendered,
                candidate=envelope,
            ),
            lambda _: None,
            job_id="job",
            deadline=deadline,
            role_cap=None,
            seen=ReplyCapture(),
        )
    assert calls == []
    await rewrite(adapter, images)
    candidate = await adapter.request_candidate_ledger(
        envelope, rendered, owner_run_id="owner", timeout_seconds=OFFLINE_CALL_TIMEOUT
    )
    assert json.loads(candidate.content) == payload
    assert candidate.sha256 == digest(json.dumps(padded, ensure_ascii=False))
    assert len(adapter.image_transfers) == 2
    parts = user_parts(calls[0], chat=chat)
    assert isinstance(parts, list)
    assert [parts[index]["text"] for index in (1, 3)] == ["REFERENCE:1", "REFERENCE:2"]
    assert isinstance(user_parts(calls[1], chat=chat), str)
    assert provider._ledger.capacity().remaining_calls == 498


@pytest.mark.asyncio
async def test_enhancer_composition_uses_selected_backend_and_refuses_without_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = resolved(tmp_path, audit=cloud_invocation(tmp_path), chat=False)
    monkeypatch.setattr(
        "image_correction.prompt_enhancement.VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT)
    )
    monkeypatch.setattr(SecretLoader, "load", lambda *_: pytest.fail("credential read"))
    calls = mock_sdk(monkeypatch, [])
    enhancer = PromptEnhancer.from_resolved(configured)
    budget = GeneratorTokenizerDouble()
    result = await enhancer.enhance(
        ORIGINAL,
        ledger=trusted_ledger(ORIGINAL),
        budget=budget,
        generator_identity=budget.identity,
        generator_limit=GENERATOR_LIMIT,
        request_id="job",
        allow_cloud=False,
    )
    assert enhancer.settings.provider_id == "openai"
    assert result.enhanced_prompt is None and result.lineage["reason"] == "openai_cloud_not_allowed"
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("include_negation", [True, False])
async def test_enhancer_entrypoint_checks_a_changed_rewrite_against_the_trusted_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, include_negation: bool
) -> None:
    configured = resolved(tmp_path, audit=cloud_invocation(tmp_path), chat=False)
    monkeypatch.setattr(
        "image_correction.prompt_enhancement.VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT)
    )
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    candidate = "At twilight, a red fox, no hat." if include_negation else "At twilight, a red fox."
    _, rendered, payload = candidate_payload(candidate, include_negation=include_negation)
    calls = mock_sdk(
        monkeypatch,
        [
            response({"prompt": candidate, "image_references": []}, chat=False),
            response(_pad_openai(payload, rendered.response_schema), chat=False),
        ],
    )
    reader = clear_reader()
    reader = replace(
        reader,
        settings=reader.settings.model_copy(update={"timeout_seconds": OFFLINE_CALL_TIMEOUT}),
    )
    enhancer = PromptEnhancer.from_resolved(configured, model_text_reader=reader)
    budget = GeneratorTokenizerDouble()
    with bound_model_text_job(
        request_id="fixture-job",
        request_sha256=digest(ORIGINAL),
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
        replay=False,
    ):
        result = await enhancer.enhance(
            ORIGINAL,
            ledger=trusted_ledger(ORIGINAL),
            budget=budget,
            generator_identity=budget.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="job",
            allow_cloud=True,
        )
    if include_negation:
        assert result.enhanced_prompt == candidate, result.lineage["reason"]
        assert result.lineage["reason"] == "ledger_equivalence_verified"
    else:
        assert result.enhanced_prompt is None
        assert result.lineage["reason"] == "candidate_count_or_negation_differs"
    assert result.lineage["enhancer_provider_id"] == "openai"
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("cut_call", ["rewrite", "check"])
@pytest.mark.parametrize("chat", [False, True])
async def test_a_cut_enhancement_reply_is_named_and_records_its_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, cut_call: str
) -> None:
    """A cut rewrite reads as on the other lanes. A cut check is not a cut rewrite."""
    configured = resolved(tmp_path, audit=cloud_invocation(tmp_path), chat=chat)
    monkeypatch.setattr(
        "image_correction.prompt_enhancement.VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT)
    )
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    finish = "length" if chat else "max_output_tokens"
    cut = (
        {"finish": finish}
        if chat
        else {"status": "incomplete", "incomplete_details": {"reason": finish}}
    )
    rewrite = response(
        {"prompt": "At twilight, a red fox, no hat.", "image_references": []}, chat=chat
    )
    calls = mock_sdk(monkeypatch, [cut] if cut_call == "rewrite" else [rewrite, cut], chat=chat)
    reader = clear_reader()
    reader = replace(
        reader,
        settings=reader.settings.model_copy(update={"timeout_seconds": OFFLINE_CALL_TIMEOUT}),
    )
    budget = GeneratorTokenizerDouble()
    with bound_model_text_job(
        request_id="fixture-job",
        request_sha256=digest(ORIGINAL),
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
        replay=False,
    ):
        result = await PromptEnhancer.from_resolved(configured, model_text_reader=reader).enhance(
            ORIGINAL,
            ledger=trusted_ledger(ORIGINAL),
            budget=budget,
            generator_identity=budget.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id="job",
            allow_cloud=True,
        )
    assert result.enhanced_prompt is None
    if cut_call == "check":
        assert len(calls) == 2 and "rewrite_output_bound" not in result.lineage
        assert result.lineage["reason"] == "openai_enhancement_output_truncated"
        return
    assert len(calls) == 1
    assert result.lineage["reason"] == REWRITE_OUTPUT_TRUNCATED
    assert result.lineage["rewrite_output_bound"] == {
        "provider_id": "openai",
        "finish_reason": finish,
        "max_output_tokens": 2048,
        "completion_tokens": None,
        "prompt_tokens": None,
    }


@pytest.mark.parametrize("field", list(Vision.model_fields))
def test_each_vision_key_is_required(field: str) -> None:
    raw = profile()["openai_vlm"]["capability"]["vision"]
    assert Vision.model_validate(raw).max_images == 2
    del raw[field]
    with pytest.raises(ValidationError):
        Vision.model_validate(raw)


def test_role_budget_covers_all_retries() -> None:
    raw = profile()
    raw["openai_vlm"]["window"]["max_calls_per_job"] -= 1
    with pytest.raises(ValidationError, match="combined role allowances"):
        RuntimeSettings.model_validate(raw)


def test_openai_bindings_follow_the_profile() -> None:
    raw = profile()
    raw["vlm_backends"]["reviewed_vision"] = raw["vlm_backends"].pop("luna_vision")
    raw["vlm_role_backends"].update(audit="reviewed_vision", prompt_enhancement="reviewed_vision")
    settings = RuntimeSettings.model_validate(raw)
    assert settings.vlm_role_backends is not None
    assert settings.vlm_role_backends.audit == "reviewed_vision"
    assert settings.vlm_role_backends.prompt_enhancement == "reviewed_vision"
    for role in ("audit", "prompt_enhancement"):
        raw["vlm_role_backends"].pop(role)
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(raw)
        raw["vlm_role_backends"][role] = "reviewed_vision"


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("requirement_planner", "audit_protocol"), "full_audit_plan_v06"),
        (("generation_pipeline", "enhancement", "untrusted_ledger"), "same_intent_check"),
        (("generation_pipeline", "enhancement", "max_reference_images"), 3),
        (("policy", "allow_cloud"), False),
        (("openai_vlm", "window", "role_limits", "audit"), 1),
        (("openai_vlm", "window", "role_limits", "prompt_enhancement"), 1),
    ],
)
def test_openai_profile_rejects_unsupported_flow_or_insufficient_allowance(
    path: tuple[str, ...], value: object
) -> None:
    raw = profile()
    parent = raw
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "update",
    [
        {"max_images": 1},
        {"max_image_bytes": 1},
        {"max_image_bytes": 100, "max_total_bytes": 120},
        {"mime_types": ["image/jpeg"]},
        {"patch_edge_pixels": 1, "max_patches": 1},
        {"max_text_bytes": 1},
    ],
)
def test_vision_overrides_refuse_the_same_reviewed_roster(update: dict[str, Any]) -> None:
    settings = profile()["openai_vlm"]
    images = reference_images((attachment(1), attachment(2)))
    receipts = tuple(transfer_receipt(i, image) for i, image in enumerate(images))
    scope = {"mode": "generate", "original_sha256": digest(ORIGINAL)}
    admission = CallAdmission.model_validate(
        scope | {"role": "prompt_enhancement", "source_receipts": receipts}
    )
    grant = JobGrant.model_validate(
        scope
        | {
            "roles": ["prompt_enhancement"],
            "parent": None,
            "transfers": [{"role": "prompt_enhancement", "receipts": receipts}],
        }
    )
    request = ProviderRequest("id", "rewrite", "System", ORIGINAL, {}, images)
    baseline = user_parts(
        {
            "input": wire_input(
                request, OpenAIVlmSettings.model_validate(settings), admission, grant
            )
        },
        chat=False,
    )
    assert isinstance(baseline, list) and baseline[2]["detail"] == "high"
    settings["capability"]["vision"].update(detail="low")
    changed = user_parts(
        {
            "input": wire_input(
                request, OpenAIVlmSettings.model_validate(settings), admission, grant
            )
        },
        chat=False,
    )
    assert isinstance(changed, list) and changed[2]["detail"] == "low"
    settings["capability"]["vision"].update(update)
    with pytest.raises(ValueError):
        wire_input(request, OpenAIVlmSettings.model_validate(settings), admission, grant)


@pytest.mark.parametrize("anchor", [False, True])
@given(value=st.text(max_size=20))
def test_audit_projection_preserves_local_string_acceptance(anchor: bool, value: str) -> None:
    from image_correction.observation_audit import ANCHOR_PATTERN, EVIDENCE_PATTERN

    pattern = ANCHOR_PATTERN if anchor else EVIDENCE_PATTERN
    original = {
        "type": "object",
        "properties": {"evidence": {"type": "string", "pattern": pattern}},
        "required": ["evidence"],
        "additionalProperties": False,
    }
    wire = strict_format(audit_projection(original), "audit")["schema"]
    payload = {"evidence": value}
    # The wire may accept more than the application grammar. Every wire answer still
    # runs the original-local validator, including Unicode, control and empty strings.
    _validate_reader_payload(payload, wire)
    if value and not re.search(r"[\x00-\x1f]" if anchor else r'["\\\x00-\x1f]', value):
        _validate_reader_payload(payload, original)
    else:
        with pytest.raises(ValueError):
            _validate_reader_payload(payload, original)


SAME_INTENT_REWRITE = "At twilight, a red fox, no hat. Hoàng hôn."
JUDGE_REASON = "Both ask for one red fox without a hat at twilight."


def same_intent_profile(raw: dict[str, Any], **check: Any) -> dict[str, Any]:
    """Apply the commented same-intent block of the committed example, as an operator would."""
    text = (ROOT / "configs/overlays/openai-vlm.example.yaml").read_text(encoding="utf-8")
    block = text.split("# same-intent-block-begin\n")[1].split("# same-intent-block-end\n")[0]
    uncommented = "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))
    merge_overlay(raw, load_profile_yaml(uncommented))
    raw["vlm"]["enhancement"]["same_intent"].update(check)
    return raw


def user_request(body: dict[str, Any], *, chat: bool = False) -> dict[str, Any]:
    text = user_parts(body, chat=chat)
    assert isinstance(text, str)
    return cast("dict[str, Any]", json.loads(text))


def judge(verdict: Any = "same", *, chat: bool = False, **changes: Any) -> Any:
    """A judge reply double. ``changes`` break one part of the reply or of its envelope."""

    def answer(body: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "request_sha256": user_request(body, chat=chat)["request_sha256"],
            "verdict": verdict,
            "reason": JUDGE_REASON,
        }
        payload.update(changes.get("payload", {}))
        wire = json.dumps(payload, ensure_ascii=False)[:-1] + changes.get("extra", "") + "}"
        reply = {"answer": {"content": wire}} if chat else _output(wire)
        reply.update(changes.get("envelope", {}))
        return reply

    return answer


def judge_settings(root: Path, **options: Any) -> ResolvedRuntimeSettings:
    """A loaded profile with the check on. A check timeout of a loaded machine is not measured."""
    check = {"timeout_seconds": OFFLINE_CALL_TIMEOUT, "max_output_tokens": 2048}
    check.update(options.pop("check", {}))
    more = options.pop("more", lambda raw: None)

    def changes(raw: dict[str, Any]) -> None:
        raw["vlm"]["enhancement"]["timeout_seconds"] = 4 * OFFLINE_CALL_TIMEOUT
        same_intent_profile(raw, **check)
        more(raw)

    chat = options.pop("chat", False)
    return resolved(root, audit=cloud_invocation(root), chat=chat, changes=changes, **options)


def attempts(configured: ResolvedRuntimeSettings) -> list[tuple[str, int]]:
    """Every paid row of the real ledger: its role, and the number of distinct logical calls."""
    block = configured.settings.openai_vlm
    assert block is not None
    path = configured.project_paths.root / block.ledger.path
    if not path.exists():
        return []
    with closing(sqlite3.connect(path)) as connection:
        found = connection.execute(
            "SELECT role, COUNT(*), COUNT(DISTINCT logical_id) FROM openai_attempts GROUP BY role"
        ).fetchall()
    assert all(rows == logical for _, rows, logical in found)
    return [(str(role), int(rows)) for role, rows, _ in found]


async def enhanced(
    configured: ResolvedRuntimeSettings,
    monkeypatch: pytest.MonkeyPatch,
    replies: list[Any],
    *,
    chat: bool = False,
    references: tuple[Any, ...] = (),
    trusted: bool = True,
    request_id: str = "job",
    advice: str | None = "0",
) -> tuple[Any, list[dict[str, Any]], PromptEnhancer]:
    """The real enhancer, provider, SDK and ledger over an HTTP double and a reader double."""
    monkeypatch.setattr(
        "image_correction.prompt_enhancement.VlmPromptRenderer", lambda _: VlmPromptRenderer(ROOT)
    )
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, replies, chat=chat, advice=advice)
    reader = clear_reader()
    reader = replace(
        reader,
        settings=reader.settings.model_copy(update={"timeout_seconds": OFFLINE_CALL_TIMEOUT}),
    )
    pipeline = configured.settings.generation_pipeline
    assert pipeline is not None
    enhancer = PromptEnhancer.from_resolved(
        configured, model_text_reader=reader, generation=pipeline.enhancement
    )
    budget = GeneratorTokenizerDouble()
    plan = trusted_ledger(ORIGINAL)
    if not trusted:
        plan = plan.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    with bound_model_text_job(
        request_id=request_id,
        request_sha256=digest(ORIGINAL),
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
        replay=False,
        generation=True,
    ):
        result = await enhancer.enhance(
            ORIGINAL,
            ledger=plan,
            budget=budget,
            generator_identity=budget.identity,
            generator_limit=GENERATOR_LIMIT,
            request_id=request_id,
            allow_cloud=True,
            references=references,
            generator_family="flux2",
            compose=lambda text: text,
            media_authority=allowed_media(request_id, references),
        )
    return result, calls, enhancer


def allowed_media(job: str, references: tuple[Any, ...]) -> Any:
    if not references:
        return None
    granted = frozenset(item.sha256 for item in references)
    return GenerationMediaAuthority(
        job_id=job,
        prompt_sha256=digest(ORIGINAL),
        deadline_monotonic=time.monotonic() + OFFLINE_CALL_TIMEOUT,
        cancelled=lambda: False,
        reference_digests=granted,
        input_digests=granted,
    )


def rewritten(text: str = SAME_INTENT_REWRITE, *, chat: bool = False) -> dict[str, Any]:
    return response({"prompt": text, "image_references": []}, chat=chat)


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("order", ["reader_first", "same_intent_first"])
@pytest.mark.parametrize("verdict", ["same", "different", "uncertain"])
async def test_only_the_same_verdict_releases_a_rewrite_after_exactly_two_counted_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, order: str, verdict: str
) -> None:
    images = (attachment(1), attachment(2))
    configured = judge_settings(
        tmp_path,
        chat=chat,
        references=images,
        more=lambda raw: raw["vlm"]["enhancement"].update(rewrite_check_order=order),
    )
    result, calls, enhancer = await enhanced(
        configured,
        monkeypatch,
        [rewritten(chat=chat), judge(verdict, chat=chat)],
        chat=chat,
        references=images,
    )
    lineage = result.lineage
    passed = verdict == "same"
    assert result.enhanced_prompt == (SAME_INTENT_REWRITE if passed else None), lineage["reason"]
    assert lineage["reason"] == ("same_intent_verified" if passed else f"same_intent_{verdict}")
    assert lineage["verified"] is passed
    assert (lineage["calls"], lineage["verification_calls"]) == (1, 1)
    assert lineage["verification_call_budget"] == 1
    assert len(calls) == 2 and attempts(configured) == [("prompt_enhancement", 2)]

    # The rewrite saw both pictures. The check carries only the pair, its binding and its bound.
    assert isinstance(user_parts(calls[0], chat=chat), list)
    template = (ROOT / "prompts/vlm/rewrite-same-intent.md").read_bytes()
    pair = {"original_prompt": ORIGINAL, "rewritten_prompt": SAME_INTENT_REWRITE}
    binding = identity_digest(pair | {"template_sha256": hashlib.sha256(template).hexdigest()})
    assert user_request(calls[1], chat=chat) == pair | {
        "max_reason_characters": 240,
        "request_sha256": binding,
    }
    record = lineage["same_intent"]
    assert record["provider_id"] == "openai" and record["verdict"] == verdict
    assert (record["request_sha256"], record["reason"]) == (binding, JUDGE_REASON)
    model = lineage["enhancer_model_id"]
    check = enhancer._verify_same_intent
    assert check(ORIGINAL, SAME_INTENT_REWRITE, model, lineage) is passed
    assert not check(ORIGINAL, SAME_INTENT_REWRITE + " ", model, lineage)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("broken", "reason"),
    [
        (judge(payload={"request_sha256": "0" * 64}), "same_intent_binding_mismatch"),
        (judge(envelope={"model": "gpt-other"}), "openai_enhancement_response_failure"),
        (
            judge(envelope={"metadata": {"binding": "0" * 64}}),
            "openai_enhancement_response_failure",
        ),
        (judge(envelope={"metadata": None}), "openai_enhancement_response_failure"),
        (judge(extra=', "note": "x"'), "openai_enhancement_response_failure"),
        (judge(extra=', "verdict": "same"'), "openai_enhancement_response_failure"),
        (judge("SAME"), "openai_enhancement_response_failure"),
        (judge(True), "openai_enhancement_response_failure"),
        (judge(payload={"reason": None}), "openai_enhancement_response_failure"),
        (
            judge(
                envelope={
                    "status": "incomplete",
                    "incomplete_details": {"reason": "max_output_tokens"},
                }
            ),
            "openai_enhancement_output_truncated",
        ),
        (500, "openai_enhancement_provider_failure"),
    ],
    ids=[
        "other_binding",
        "other_model",
        "other_echo",
        "no_echo",
        "extra_key",
        "doubled_key",
        "other_spelling",
        "boolean",
        "no_reason",
        "cut",
        "http_error",
    ],
)
async def test_an_unproved_judge_reply_keeps_the_plain_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: Any, reason: str
) -> None:
    configured = judge_settings(tmp_path)
    result, calls, _ = await enhanced(configured, monkeypatch, [rewritten(), broken])
    assert result.enhanced_prompt is None and result.lineage["verified"] is False
    assert result.lineage["reason"] == reason
    assert "same_intent" not in result.lineage
    # A failed check is counted and never asked again.
    assert len(calls) == 2 and attempts(configured) == [("prompt_enhancement", 2)]


@pytest.mark.asyncio
async def test_an_unchanged_rewrite_of_a_trusted_plan_needs_no_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = judge_settings(tmp_path)
    result, calls, _ = await enhanced(configured, monkeypatch, [rewritten(ORIGINAL)])
    assert result.lineage["reason"] == "preservation_proven"
    assert len(calls) == 1 and attempts(configured) == [("prompt_enhancement", 1)]


def with_check(configured: ResolvedRuntimeSettings, enabled: bool) -> ResolvedRuntimeSettings:
    """Switch the check past the loader, as no profile can."""
    vlm = configured.settings.vlm
    assert vlm is not None
    check = vlm.enhancement.same_intent.model_copy(update={"enabled": enabled})
    enhancement = vlm.enhancement.model_copy(update={"same_intent": check})
    update = {"vlm": vlm.model_copy(update={"enhancement": enhancement})}
    return replace(configured, settings=configured.settings.model_copy(update=update))


def _untrusted_on(raw: dict[str, Any]) -> None:
    raw["generation_pipeline"]["enhancement"]["untrusted_ledger"] = "same_intent_check"


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["same", "different", "uncertain"])
async def test_an_untrusted_plan_gets_a_rewrite_only_on_the_same_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    configured = judge_settings(tmp_path, more=_untrusted_on)
    result, calls, _ = await enhanced(
        configured, monkeypatch, [rewritten(), judge(verdict)], trusted=False
    )
    passed = verdict == "same"
    assert result.enhanced_prompt == (SAME_INTENT_REWRITE if passed else None)
    assert untrusted_ledger_rewrite_accepted(result.lineage) is passed
    # No ledger check can run on such a plan, so it is never called verified.
    assert result.lineage["verified"] is False
    assert len(calls) == 2 and attempts(configured) == [("prompt_enhancement", 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("untrusted", "check", "reason"),
    [
        ("skip", True, "original_ledger_untrusted"),
        ("skip", False, "original_ledger_untrusted"),
        ("same_intent_check", False, "same_intent_unavailable"),
    ],
)
async def test_an_untrusted_plan_without_its_switch_or_its_check_makes_no_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, untrusted: str, check: bool, reason: str
) -> None:
    configured = with_check(judge_settings(tmp_path), check)
    pipeline = configured.settings.generation_pipeline
    assert pipeline is not None
    # The loader refuses the last combination, so it is built by hand.
    enhancement = pipeline.enhancement.model_copy(update={"untrusted_ledger": untrusted})
    update = {"generation_pipeline": pipeline.model_copy(update={"enhancement": enhancement})}
    configured = replace(configured, settings=configured.settings.model_copy(update=update))
    result, calls, _ = await enhanced(configured, monkeypatch, [], trusted=False)
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert calls == [] and attempts(configured) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["listing", "metadata"])
async def test_an_unauthorized_check_is_refused_before_the_rewrite_is_paid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    """The loader refuses both profiles. A settings object built past it still spends nothing."""

    def unauthorized(raw: dict[str, Any]) -> None:
        raw["vlm"]["enhancement"]["same_intent"]["enabled"] = False
        if missing == "listing":
            raw["verification"]["attesting_providers"] = ["local"]
        else:
            raw["openai_vlm"]["require_metadata"] = False

    # Valid and pinned without the check, so only the check's own authority is missing.
    configured = with_check(judge_settings(tmp_path, more=unauthorized), True)
    with pytest.raises(ValueError, match="same-intent check is not authorized"):
        EnhancementCodec(configured.settings)
    result, calls, _ = await enhanced(configured, monkeypatch, [])
    assert result.enhanced_prompt is None
    assert result.lineage["reason"] == "openai_enhancement_setup_refused"
    assert calls == [] and attempts(configured) == []


@pytest.mark.asyncio
async def test_a_spent_role_allowance_stops_the_next_rewrite_without_a_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def two_calls(raw: dict[str, Any]) -> None:
        raw["openai_vlm"]["window"]["role_limits"]["prompt_enhancement"] = 2

    configured = judge_settings(tmp_path, more=two_calls)
    first, _, _ = await enhanced(configured, monkeypatch, [rewritten(), judge()])
    assert first.enhanced_prompt == SAME_INTENT_REWRITE
    second, calls, _ = await enhanced(configured, monkeypatch, [], request_id="job-again")
    assert second.lineage["reason"] == "openai_enhancement_budget_exhausted"
    assert calls == [] and attempts(configured) == [("prompt_enhancement", 2)]


@pytest.mark.asyncio
async def test_the_check_uses_its_own_profile_timeout_and_output_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def short_rewrite(raw: dict[str, Any]) -> None:
        raw["vlm"]["enhancement"]["call_timeout_seconds"] = 60.0

    configured = judge_settings(
        tmp_path,
        check={"timeout_seconds": 90.0, "max_output_tokens": 173, "max_reason_characters": 24},
        more=short_rewrite,
    )
    left: list[float] = []
    holds: list[Any] = []
    complete = OpenAIVlmProvider.complete

    async def timed(self: OpenAIVlmProvider, *args: Any, **kwargs: Any) -> Any:
        holds.append(kwargs.get("check_hold"))
        left.append(kwargs["deadline"] - asyncio.get_running_loop().time())
        return await complete(self, *args, **kwargs)

    monkeypatch.setattr(OpenAIVlmProvider, "complete", timed)
    result, calls, _ = await enhanced(configured, monkeypatch, [rewritten(), judge()])
    assert result.enhanced_prompt == SAME_INTENT_REWRITE
    assert configured.settings.vlm is not None
    role = configured.settings.vlm.enhancement
    assert left[0] <= role.call_timeout_seconds < left[1] <= role.same_intent.timeout_seconds
    assert [call["max_output_tokens"] for call in calls] == [2048, 173]
    # The rewrite is admitted with the price of this check, not of the ledger extraction.
    assert holds[0].output == 173 and holds[1] is None
    assert user_request(calls[1])["max_reason_characters"] == 24
    assert result.lineage["same_intent"]["reason"] == JUDGE_REASON[:24]


def judge_request(codec: EnhancementCodec, **changes: Any) -> EnhancementRequest:
    """The exact check of ``SAME_INTENT_REWRITE``; ``changes`` state another value of one part."""
    told: dict[str, Any] = {
        "original": ORIGINAL,
        "rewrite": SAME_INTENT_REWRITE,
        "template": "a" * 64,
        "limit": 240,
    } | changes
    text = same_intent_user_text(
        same_intent_request(told["original"], told["rewrite"], told["template"], told["limit"])
    )
    return EnhancementRequest(
        "check",
        f"{SAME_INTENT_STAGE}:{'a' * 64}",
        "Judge.",
        changes.get("user_text", text),
        SameIntentOutput.model_json_schema(),
        changes.get("images", ()),
        max_output_tokens=changes.get("max_output_tokens", 1024),
        original=ORIGINAL,
        judged_rewrite=SAME_INTENT_REWRITE,
        judge_template_sha256="a" * 64,
    )


def judge_admission(original: str = ORIGINAL) -> CallAdmission:
    return CallAdmission(
        role="prompt_enhancement",
        mode="generate",
        original_sha256=digest(original),
        source_receipts=(),
    )


def test_the_codec_accepts_only_the_exact_judge_request() -> None:
    codec = EnhancementCodec(RuntimeSettings.model_validate(same_intent_profile(profile())))
    exact = judge_request(codec)
    contract = codec(exact, judge_admission())
    assert contract.images == () and contract.followup_prompt_sha256 == digest(SAME_INTENT_REWRITE)
    assert contract.revision == exact.prompt_revision
    for schema in codec.schemas:
        strict_format(schema, "prompt_enhancement")
    picture = reference_images((attachment(1),))
    envelope, rendered, _ = candidate_payload(SAME_INTENT_REWRITE)
    refused = [
        judge_request(codec, original=EQUIVALENT),
        judge_request(codec, rewrite=EQUIVALENT),
        judge_request(codec, template="b" * 64),
        judge_request(codec, limit=241),
        judge_request(codec, user_text=exact.user_text + " "),
        judge_request(codec, max_output_tokens=1023),
        judge_request(codec, max_output_tokens=None),
        judge_request(codec, images=picture),
        replace(exact, original=EQUIVALENT),
        replace(exact, judged_rewrite=EQUIVALENT),
        replace(exact, judge_template_sha256="b" * 64),
        replace(exact, check=rendered),
        replace(exact, candidate=envelope),
    ]
    for request in refused:
        with pytest.raises(ValueError):
            codec(request, judge_admission())
    with pytest.raises(ValueError):
        codec(exact, judge_admission(EQUIVALENT))
    with pytest.raises(ValueError, match="same-intent request mismatch"):
        EnhancementCodec(RuntimeSettings.model_validate(profile()))(exact, judge_admission())


_CODEC_SETTINGS = RuntimeSettings.model_validate(same_intent_profile(profile()))


@given(
    original=st.text(max_size=12),
    rewrite=st.text(max_size=12),
    shown_original=st.text(max_size=12),
    shown_rewrite=st.text(max_size=12),
    exact=st.booleans(),
)
def test_the_codec_binds_any_pair_of_texts(
    original: str, rewrite: str, shown_original: str, shown_rewrite: str, exact: bool
) -> None:
    """Invariant: the judge reads exactly the admitted original and the recorded rewrite."""
    if exact:
        shown_original, shown_rewrite = original, rewrite
    shown = same_intent_request(shown_original, shown_rewrite, "a" * 64, 240)
    request = replace(
        judge_request(EnhancementCodec(_CODEC_SETTINGS)),
        original=original,
        judged_rewrite=rewrite,
        user_text=same_intent_user_text(shown),
    )
    codec = EnhancementCodec(_CODEC_SETTINGS)
    if (shown_original, shown_rewrite) == (original, rewrite):
        contract = codec(request, judge_admission(original))
        assert contract.followup_prompt_sha256 == digest(rewrite)
    else:
        with pytest.raises(ValueError, match="same-intent request mismatch"):
            codec(request, judge_admission(original))


@pytest.mark.asyncio
async def test_the_client_makes_one_check_of_its_own_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def five_calls(raw: dict[str, Any]) -> None:
        # Two whole pairs and the one rewrite below that has no check.
        raw["openai_vlm"]["window"]["role_limits"]["prompt_enhancement"] = 5
        raw["openai_vlm"]["window"]["max_calls_per_job"] = 40

    configured = judge_settings(tmp_path, more=five_calls)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, [rewritten(), judge(), rewritten(), rewritten()])
    prompt = VlmPromptRenderer(ROOT).rewrite_same_intent_system()
    deadline = asyncio.get_running_loop().time() + 2 * OFFLINE_CALL_TIMEOUT

    def client(job: str = "job", *, judged: bool = True) -> EnhancementClient:
        return EnhancementClient(
            role_provider(configured, "prompt_enhancement", "generate"),
            job_id=job,
            original=ORIGINAL,
            allow_cloud=True,
            timeout_seconds=OFFLINE_CALL_TIMEOUT,
            deadline=deadline,
            check_output_tokens=2048,
            same_intent_prompt=prompt if judged else None,
        )

    async def rewrite(target: EnhancementClient) -> None:
        await target.request_inline_completion(
            system_text="Rewrite the prompt.",
            user_text=ORIGINAL,
            images=(),
            owner_run_id="owner",
            stage=REWRITE_STAGE,
            response_schema=EnhancementOutput.model_json_schema(),
            timeout_seconds=OFFLINE_CALL_TIMEOUT,
            max_output_tokens=2048,
        )

    async def check(target: EnhancementClient, **changes: Any) -> Any:
        request = same_intent_request(
            ORIGINAL, changes.pop("text", SAME_INTENT_REWRITE), prompt[1].sha256, 240
        )
        fields: dict[str, Any] = {
            "system_text": prompt[0],
            "user_text": same_intent_user_text(request),
            "images": (),
            "owner_run_id": "owner",
            "stage": SAME_INTENT_STAGE,
            "response_schema": SameIntentOutput.model_json_schema(),
            "timeout_seconds": OFFLINE_CALL_TIMEOUT,
            "max_output_tokens": 2048,
        }
        return await target.request_inline_completion(**(fields | changes))

    adapter = client()
    with pytest.raises(ProviderSetupError, match="outside its rewrite"):
        await check(adapter)
    assert calls == []
    await rewrite(adapter)
    for changes in (
        {"owner_run_id": "other"},
        {"images": (attachment(1),)},
        {"system_text": prompt[0] + " "},
    ):
        with pytest.raises(ProviderSetupError, match="outside its rewrite"):
            await check(adapter, **changes)
    envelope, rendered, _ = candidate_payload(SAME_INTENT_REWRITE)
    with pytest.raises(ProviderSetupError, match="candidate is outside its rewrite"):
        await adapter.request_candidate_ledger(
            envelope, rendered, owner_run_id="owner", timeout_seconds=OFFLINE_CALL_TIMEOUT
        )
    assert len(calls) == 1 and not adapter.attempted_check
    answer = await check(adapter)
    assert json.loads(answer.content)["verdict"] == "same" and adapter.attempted_check
    with pytest.raises(ProviderSetupError, match="outside its rewrite"):
        await check(adapter)
    assert len(calls) == 2 and attempts(configured) == [("prompt_enhancement", 2)]

    other = client("job-2", judged=False)
    await rewrite(other)
    with pytest.raises(ProviderSetupError, match="outside its rewrite"):
        await check(other)
    # A text that is not this client's rewrite is refused, and the one check is then gone.
    adapter = client("job-3")
    await rewrite(adapter)
    with pytest.raises(ProviderSetupError, match="stage request refused"):
        await check(adapter, text=EQUIVALENT)
    with pytest.raises(ProviderSetupError, match="outside its rewrite"):
        await check(adapter)
    assert len(calls) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("forged", ["no_rewrite", "other_job", "other_text", "reused"])
async def test_a_judge_call_requires_the_same_unused_rewrite_at_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forged: str
) -> None:
    """The provider's own proof, asked past the client: job, rewrite digest and single use."""
    configured = judge_settings(tmp_path)
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    calls = mock_sdk(monkeypatch, [rewritten(), judge()])
    provider = role_provider(configured, "prompt_enhancement", "generate")
    deadline = asyncio.get_running_loop().time() + 2 * OFFLINE_CALL_TIMEOUT
    client = EnhancementClient(
        provider,
        job_id="job",
        original=ORIGINAL,
        allow_cloud=True,
        timeout_seconds=OFFLINE_CALL_TIMEOUT,
        deadline=deadline,
        check_output_tokens=2048,
    )
    if forged != "no_rewrite":
        await client.request_inline_completion(
            system_text="Rewrite the prompt.",
            user_text=ORIGINAL,
            images=(),
            owner_run_id="owner",
            stage=REWRITE_STAGE,
            response_schema=EnhancementOutput.model_json_schema(),
            timeout_seconds=OFFLINE_CALL_TIMEOUT,
            max_output_tokens=2048,
        )
    job = "other-job" if forged == "other_job" else "job"
    text = EQUIVALENT if forged == "other_text" else SAME_INTENT_REWRITE

    async def judge_call() -> None:
        request = same_intent_request(ORIGINAL, text, "a" * 64, 240)
        await provider.complete(
            EnhancementRequest(
                await provider.call_id(job, "check"),
                f"{SAME_INTENT_STAGE}:{'a' * 64}",
                "Judge.",
                same_intent_user_text(request),
                SameIntentOutput.model_json_schema(),
                max_output_tokens=2048,
                identity=provider.bind_transfers(job_id=job, produced={}),
                original=ORIGINAL,
                judged_rewrite=text,
                judge_template_sha256="a" * 64,
            ),
            lambda _: None,
            job_id=job,
            deadline=deadline,
            role_cap=None,
            seen=ReplyCapture(),
        )

    if forged == "reused":
        await judge_call()
    sent = len(calls)
    assert sent == {"no_rewrite": 0, "reused": 2}.get(forged, 1)
    with pytest.raises(ProviderSetupError, match="requires its admitted rewrite"):
        await judge_call()
    assert len(calls) == sent
