"""Stage and authorization regressions with labelled offline provider doubles."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlanValidationContext
from image_correction.auto_reference_artifacts import (
    StoredReply,
    StoredReplyError,
    decode_reply,
    judge_reply_binding,
    store_replies,
    stored_replies,
)
from image_correction.auto_reference_client import AutoReferenceKnowledgeClient
from image_correction.auto_reference_judge_receipt import KIND_NEGATION
from image_correction.auto_reference_stage import AutoReferenceStage, AutoReferenceStageResult
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionArtifactKind
from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
from image_correction.paths import ProjectPaths
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_judge_providers import hosted_reference_judge_from_settings
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.reviewed_authorizations import (
    _REGISTRY_RESOLUTION_KEY,
    RegistryResolvedReview,
    ReviewedAuthorizationError,
    ReviewedExecutionAuthorization,
    ReviewedExecutionRegistry,
    _authorization_index,
    _encode_authorization,
    runtime_config_sha256,
)
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.support_assembly import policy_sha256
from image_correction.visual_composition import ReviewedVisualContext
from tests.registry_authority_fixtures import request_digest
from tests.support.generation_polarity import stated_ledger
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_role_to_cloud
from tests.unit import gemini_vlm_fixtures as gemini
from tests.unit.auto_reference_doubles import NOW
from tests.unit.test_auto_reference_config import _references, _with_references
from tests.unit.test_auto_reference_stage import SOURCE_PNG, Harness, _request, _source
from tests.unit.test_c11_e3_split_repair import _reply, _SyncSplitter
from tests.unit.test_correction_jobs import store
from tests.unit.test_correction_negation_judgement import NegationDouble
from tests.unit.test_gemini_vlm_provider import DUMMY_KEY, IMAGES, response
from tests.unit.test_support_assembly import _request as support_request
from tests.unit.test_t64b_edit_planning import JUDGE, configure, deploy, image, transport
from tests.unit.test_vlm_gaps_1a_judge_adapter import judge_for
from tests.unit.test_vlm_gaps_1a_ledger_modes import ModeRig

pytestmark = pytest.mark.usefixtures("no_network")
PROMPT = "hat\nred cat"
ORIGINAL_SHA256 = hashlib.sha256(PROMPT.encode()).hexdigest()


class SplitterDouble(_SyncSplitter):
    @property
    def identity(self) -> tuple[str, str]:
        return self.reply.provider_id, self.reply.model_id


def judge_profile(provider: str, *, split: bool) -> dict[str, Any]:
    if provider in {"claude", "openai"}:
        data = configure(provider, JUDGE, cap=4)
    else:
        data = _with_references(_references(judge_provider_id=provider))
        if provider == "gemini":
            data["policy"]["allow_cloud"] = True
            data["gemini_vlm"] = gemini.with_changes(
                {
                    "stages": [JUDGE],
                    "stage_limits": {JUDGE: 4},
                    "send_images": True,
                    "images": IMAGES,
                }
            )
            bind_role_to_cloud(data, JUDGE, provider)
    data["requirement_planner"]["language_fields"]["mixed_span_repair_max_calls"] = int(split)
    return data


def negation_answer(*verdicts: str) -> dict[str, Any]:
    return {
        "request_sha256": ORIGINAL_SHA256,
        "verdicts": [
            {"keyword_id": f"N{index}", "verdict": verdict, "reason": "Read from the request."}
            for index, verdict in enumerate(verdicts, start=1)
        ],
    }


def unavailable_knowledge_double() -> AutoReferenceKnowledgeClient:
    raise RuntimeError("knowledge unavailable in the offline reload fixture")


def reload_material(
    root: Path,
    resolved: ResolvedRuntimeSettings,
    request: CorrectionRequest,
    context: AuditPlanValidationContext,
    ledger: RequirementLedger,
    result: AutoReferenceStageResult,
    variant: str,
) -> None:
    """Publish the stage's exact output and exercise the public material reload."""
    job_id = request.request_id
    job_store = store(root, database_name=f"{variant}.sqlite3")
    request_bytes = request.model_dump_json().encode()
    request_sha256 = request_digest(request_bytes, SOURCE_PNG)
    config_sha256 = runtime_config_sha256(resolved)
    job_store.create_job(
        job_id,
        actor_id="reviewer",
        idempotency_key="submit",
        request_sha256=request_sha256,
        deadline_at=NOW,
    )
    add = job_store.add_artifact
    add(job_id, CorrectionArtifactKind.REQUEST, "application/json", request_bytes)
    add(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_PNG)
    store_replies(job_store, job_id, (*result.replies, *result.calls))
    assert set(stored_replies(job_store, job_id)) == set(result.replies)
    base = support_request()
    plan = result.plan
    replay = ReviewedPlanReplay(
        plan=plan,
        provenance=base.reviewed_plan.provenance.model_copy(
            update={
                "plan_sha256": canonical_plan_sha256(plan),
                "config_sha256": config_sha256,
                "prompt_sha256": ledger.original_prompt_sha256,
                "source_sha256": request.source_sha256,
            }
        ),
    )
    support = replace(
        base,
        job_id=job_id,
        reviewed_plan=replay,
        policy=request.policy,
        source_bytes=SOURCE_PNG,
        evidence=None,
    )
    review = CorrectionReviewBundle(
        request_id=job_id,
        original_prompt_id=ledger.original_prompt_id,
        original_prompt_sha256=ledger.original_prompt_sha256,
        source_image_id=request.source_image_id,
        source_sha256=request.source_sha256,
        policy_sha256=policy_sha256(request.policy),
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=replay.provenance.plan_sha256,
        audit_plan=plan,
        reconciliation=reconcile_audit_plan(ledger, plan),
        auto_references=result.evidence,
    )
    record, _ = add(
        job_id,
        CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
        "application/json",
        review.model_dump_json().encode(),
    )
    # Persist a test-owned authorization directly so invalid reply variants reach reload.
    authority = RegistryResolvedReview(
        job_id=job_id,
        actor_id="reviewer",
        config_sha256=config_sha256,
        review_bundle_sha256=record.sha256,
        audit_plan_sha256=replay.provenance.plan_sha256,
        _key=_REGISTRY_RESOLUTION_KEY,
    )
    assert support.capabilities is not None
    authorization = ReviewedExecutionAuthorization(
        authorization_id="authorization-1",
        actor_id="reviewer",
        job_id=job_id,
        request_sha256=request_sha256,
        review_bundle_sha256=record.sha256,
        config_sha256=config_sha256,
        service_id="route-local",
        capability_id=support.capabilities.capability_id,
        expires_at=None,
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            replay, authority=authority, original_prompt=request.original_prompt
        ),
        audit_context=context,
        created_at=NOW,
    )
    payload = _encode_authorization(authorization)
    artifact, _ = add(
        job_id, CorrectionArtifactKind.REVIEWED_AUTHORIZATION, "application/json", payload
    )
    job_store.register_authorization(
        _authorization_index(authorization, payload, artifact.artifact_id),
        idempotency_key="authorization-1",
    )
    registry = ReviewedExecutionRegistry(
        job_store, config_sha256=config_sha256, resolved=resolved, now=lambda: NOW
    )
    if variant == "genuine":
        material = registry.auto_reference_material(authorization)
        assert material is not None and material.evidence == result.evidence
    elif variant.startswith("receipt"):
        with pytest.raises(
            ReviewedAuthorizationError, match="automatic reference material changed"
        ) as exc:
            registry.auto_reference_material(authorization)
        assert isinstance(exc.value.__cause__, StoredReplyError)
        assert "different request binding" in str(exc.value.__cause__)
    else:
        with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
            registry.auto_reference_material(authorization)


@pytest.mark.parametrize(
    ("provider", "split"),
    [
        ("claude", False),
        ("openai", False),
        ("claude", True),
        ("openai", True),
        ("local", True),
        ("gemini", True),
    ],
)
def test_stage_judgement_reloads_only_with_its_own_bindings(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, split: bool
) -> None:
    data = judge_profile(provider, split=split)
    planner_model = data["requirement_planner"]["language_fields"]["authority"][0]["model"]
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    ledger = stated_ledger(
        ledger_from_planner_payload(
            original=original,
            enhanced=None,
            payload=RequirementPlannerPayload.model_validate(
                {
                    "contract_version": "3",
                    "coverage_complete": True,
                    "requirements": [
                        {"segment": index, "kind": "entity", "excerpt": line, "atomic": True}
                        for index, line in enumerate(PROMPT.splitlines())
                    ],
                }
            ),
            extraction_method=ExtractionMethod.LOCAL,
            provider_id="local",
            attempts=(),
            edit_instruction=False,
            order_verdicts=None,
        )
    )
    ledger = ledger.model_copy(
        update={
            "planner_attempts": (
                ledger.planner_attempts[0].model_copy(update={"model_id": planner_model}),
            )
        }
    )
    request = _request(
        original_prompt=PROMPT, policy=CorrectionPolicy(max_extra_vlm_calls=3, allow_cloud=True)
    )
    context = AuditPlanValidationContext(original_prompt=PROMPT, policy=request.policy)
    harness = Harness(project_tmp, ledger)
    first = negation_answer("affirmed", "negated" if split else "affirmed")
    second = negation_answer("affirmed")
    cloud_judge = None
    double = NegationDouble(
        answer=lambda text: (
            "negated" if text == "red cat" and len(double.calls) == 1 else "affirmed"
        )
    )
    hosted = provider in {"claude", "openai"}
    expected_calls = 2 if split else 1
    if hosted:
        calls, _ = transport(monkeypatch, provider, *((first, second) if split else (first,)))
        group = (image("SOURCE", "red"), image("REFERENCE K1", "blue"))
        resolved = deploy(project_tmp, provider, JUDGE, data, group, grant_digest=ORIGINAL_SHA256)
        cloud_judge = hosted_reference_judge_from_settings(resolved)
    elif provider == "gemini":
        settings, manifest_bytes = gemini.bound(data["gemini_vlm"], [("edit", ORIGINAL_SHA256)])
        data["gemini_vlm"]["window"]["job_manifest_sha256"] = settings.window.job_manifest_sha256
        paths = ProjectPaths(project_tmp)
        manifest = parse_gemini_job_manifest(manifest_bytes, settings)
        rig = ModeRig(
            project_tmp,
            settings,
            manifest,
            GeminiVlmCallLedger(paths, settings, manifest, clock=gemini.Clock()),
            paths,
        )
        monkeypatch.setattr(SecretLoader, "load", lambda *_args: LoadedSecret(DUMMY_KEY))
        cloud_judge, calls = judge_for(
            rig, [response(json.dumps(item)) for item in (first, second)]
        )
        resolved = ResolvedRuntimeSettings(RuntimeSettings.model_validate(data), paths, {}, {}, {})
    else:
        calls = double.calls
        resolved = ResolvedRuntimeSettings(
            RuntimeSettings.model_validate(data), ProjectPaths(project_tmp), {}, {}, {}
        )
    settings = resolved.settings
    assert settings.correction is not None and settings.correction.references is not None
    assert settings.requirement_planner is not None
    splitter = SplitterDouble(
        _reply(
            PROMPT,
            [("red", "attribute", "affirmative", 1), ("cat", "entity", "affirmative", -1)],
            model=planner_model,
        )
    )
    stage = AutoReferenceStage(
        settings=settings.correction.references,
        planner_settings=settings.requirement_planner,
        client_factory=unavailable_knowledge_double,
        judge=harness.judge if cloud_judge is None else None,
        negation_judge=double if cloud_judge is None else None,
        cloud_judge=cloud_judge,
        project_root=project_tmp,
        max_source_bytes=1_000_000,
        clock=lambda: NOW,
        span_splitter=splitter if split else None,
    )
    result = stage.run(
        request=request,
        original=original,
        source=_source(project_tmp),
        explicit_references=False,
        ledger=ledger,
        plan=harness.plan(),
        context=context,
        deadline_monotonic=time.monotonic() + 30,
    )
    assert len(calls) == expected_calls
    evidence = result.evidence
    negation = evidence.negation_judgement
    repair = evidence.mixed_span_repair
    receipt = evidence.judge_receipt
    judge_replies = tuple(reply for reply in result.replies if reply.stage == KIND_NEGATION)
    assert negation is not None and negation.failure is None and negation.verdicts
    assert len(judge_replies) == expected_calls and judge_replies[0].request_sha256 is None
    assert (receipt is None) == (provider == "local")
    if receipt is not None:
        assert receipt.answered(KIND_NEGATION) == expected_calls
    expected_binding = judge_reply_binding(receipt) if hosted and receipt is not None else None
    assert all(reply.receipt_sha256 == expected_binding for reply in judge_replies)
    if split:
        assert splitter.calls == 1
        assert repair is not None and repair.rejudge_calls == 1
        assert repair.rejudge_request_sha256 == judge_replies[-1].request_sha256 is not None
    else:
        assert repair is None

    reload_material(project_tmp, resolved, request, context, ledger, result, "genuine")
    target = judge_replies[-1]
    mutations = []
    if hosted:
        mutations.extend(
            [
                ("receipt-swapped", replace(target, receipt_sha256="f" * 64)),
                ("receipt-stripped", replace(target, receipt_sha256=None)),
            ]
        )
    else:
        mutations.append(("receipt-injected", replace(target, receipt_sha256="f" * 64)))
    if split:
        mutations.extend(
            [
                ("request-swapped", replace(target, request_sha256="f" * 64)),
                ("request-stripped", replace(target, request_sha256=None)),
            ]
        )
    for variant, changed in mutations:
        replies = tuple(changed if reply == target else reply for reply in result.replies)
        reload_material(
            project_tmp,
            resolved,
            request,
            context,
            ledger,
            replace(result, replies=replies),
            variant,
        )


@pytest.mark.parametrize(
    ("provider", "path", "refusal"),
    [
        ("claude", "correction.references.judge_max_calls_per_job", "reference_judge"),
        ("openai", "correction.references.judge_max_calls_per_job", "reference_judge"),
        ("gemini", "correction.references.judge_max_calls_per_job", "reference judgement"),
        ("claude", "claude.escalation.budget.max_calls_per_job", "Claude reference_judge"),
        ("claude", "claude.escalation.primary_vlm_arm.max_window_calls", "Claude reference_judge"),
        ("openai", "openai_vlm.window.role_limits.reference_judge", "OpenAI reference_judge"),
        ("gemini", "gemini_vlm.stage_limits.reference_judge", "reference judgement"),
        ("gemini", "gemini_vlm.max_calls_per_job", "reference judgement"),
        ("gemini", "gemini_vlm.window.max_window_calls", "reference judgement"),
    ],
)
def test_cloud_caps_reserve_the_split_rejudge(provider: str, path: str, refusal: str) -> None:
    raw = judge_profile(provider, split=True)
    raw["correction"]["references"]["judge_max_calls_per_job"] = 4
    attempts = 1
    if path.startswith("claude."):
        raw["claude"]["sdk_max_retries"] = 1
        raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 8
        attempts = 2
    caps = raw
    *parents, key = path.split(".")
    for parent in parents:
        caps = caps[parent]
    caps[key] = 3 * attempts
    RuntimeSettings.model_validate(raw)
    caps[key] = 2 * attempts
    with pytest.raises(ValidationError, match=refusal):
        RuntimeSettings.model_validate(raw)
    raw["requirement_planner"]["language_fields"]["mixed_span_repair_max_calls"] = 0
    RuntimeSettings.model_validate(raw)


def test_an_active_split_budget_cannot_be_omitted() -> None:
    raw = judge_profile("openai", split=True)
    del raw["requirement_planner"]["language_fields"]["mixed_span_repair_max_calls"]
    with pytest.raises(ValidationError, match="mixed_span_repair_max_calls"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("split", [False, True])
def test_pre_slice_reply_retains_its_canonical_bytes(split: bool) -> None:
    content = "{}"
    digest = hashlib.sha256(content.encode()).hexdigest()
    payload = {
        "schema_version": "auto-reference-reply-v2" if split else "auto-reference-reply-v1",
        "stage": KIND_NEGATION,
        "content": content,
        "sha256": digest,
        **({"request_sha256": "4" * 64, "owner": None} if split else {}),
    }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    reply = decode_reply(data)
    assert reply.receipt_sha256 is None
    assert reply.request_sha256 == payload.get("request_sha256")
    assert reply.encode() == data


def test_a_picture_proof_and_a_judge_receipt_are_different_record_versions() -> None:
    content = "{}"
    digest = hashlib.sha256(content.encode()).hexdigest()
    base = {"content": content, "sha256": digest}
    picture = {
        **base,
        "schema_version": "auto-reference-reply-v3",
        "stage": "placement",
        "picture_proof": "5" * 64,
    }
    hosted = {
        **base,
        "schema_version": "auto-reference-reply-v4",
        "stage": KIND_NEGATION,
        "request_sha256": None,
        "receipt_sha256": "6" * 64,
    }

    def encoded(payload: dict[str, Any]) -> bytes:
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()

    for payload, other in ((picture, hosted), (hosted, picture)):
        reply = decode_reply(encoded(payload))
        assert reply.encode() == encoded(payload)
        assert reply.picture_proof == payload.get("picture_proof")
        assert reply.receipt_sha256 == payload.get("receipt_sha256")
        for invalid in (
            {**payload, "schema_version": other["schema_version"]},
            {**payload, "stage": other["stage"]},
            {**other, **payload},
        ):
            with pytest.raises(StoredReplyError):
                decode_reply(encoded(invalid))
        with pytest.raises(StoredReplyError):
            replace(reply, picture_proof="5" * 64, receipt_sha256="6" * 64)


@given(
    st.binary(min_size=32, max_size=32), st.one_of(st.none(), st.binary(min_size=32, max_size=32))
)
def test_hosted_reply_codec_keeps_both_digests(receipt: bytes, request: bytes | None) -> None:
    content = "{}"
    reply = StoredReply(
        KIND_NEGATION,
        hashlib.sha256(content.encode()).hexdigest(),
        content,
        request_sha256=None if request is None else request.hex(),
        receipt_sha256=receipt.hex(),
    )
    encoded = reply.encode()
    assert decode_reply(encoded) == reply
    payload = json.loads(encoded)
    for invalid in (None, receipt.hex().upper() + "0", False):
        payload["receipt_sha256"] = invalid
        with pytest.raises(StoredReplyError):
            decode_reply(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
