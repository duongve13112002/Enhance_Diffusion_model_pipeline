"""T55c offline contracts. The SDK, ledger, manifest and acceptance path are real."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.auto_reference_audit import (
    AUTO_REFERENCE_IDENTITY_TEMPLATE_ID,
    STORE_REFERENCE_IDENTITY_TEMPLATE_ID,
    STORE_REFERENCE_IDENTITY_TEMPLATE_SHA256,
    identity_request,
)
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.generation_acceptance import (
    GenerationCandidate,
    GenerationReferenceItem,
    IdentityEvidence,
    _attachment,
    accept_generation_candidates,
    candidate_request_id,
    judge_candidate,
    judge_reference_identity,
)
from image_correction.generation_identity_judge import BoundIdentityJudge, IdentityJudgeRoute
from image_correction.generation_pipeline import GenerationSubmission, verdict_summary
from image_correction.generation_pipeline_runtime import (
    ProductionGenerationStages,
    identity_judge_route_from_settings,
)
from image_correction.generation_reference_second_look import ask_rows
from image_correction.generation_reference_verification import ReferenceVerifierError
from image_correction.openai_identity_judge import IdentityCodec
from image_correction.openai_reference_verifier import openai_reference_verifier_from_settings
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_settings import (
    IDENTITY_STAGE,
    AttemptIdentity,
    CallAdmission,
    JobGrant,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vast_flow_profile import merge_overlay
from image_correction.vlm_providers import ProviderImage, ProviderRequest
from tests.support.generation_media import fixture_media_authority
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.generation_acceptance_doubles import (
    JOB_ID,
    ScriptedTransport,
    generation_candidate,
    make_report,
    real_verifier,
    reference_item,
)
from tests.unit.test_generation_acceptance import IDS, LEDGER, LISTED_GATE, PROMPT
from tests.unit.test_generation_batch_e1_pipeline import INPUT, canvas_setup, finish, image
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_failures import dated
from tests.unit.test_generation_reference_second_look import _row
from tests.unit.test_openai_audit_enhancement import digest, profile, response, user_parts
from tests.unit.test_openai_reference_verifier import (
    pictures,
    readings,
    reference_profile,
    refuse_local,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk

pytestmark = pytest.mark.usefixtures("no_network")
_OVERLAY = Path(__file__).resolve().parents[2] / "configs/overlays/openai-vlm-vision.example.yaml"
MODEL = "gpt-6-luna"
SLOTS = [{"runtime": "candidate"}, {"runtime": "reference"}]
WAIT_SECONDS = 40
OTHER_PROMPT = "An independent synthetic reference job."


def identity_profile(*, chat: bool = False, screening: str = "off") -> dict[str, Any]:
    raw = reference_profile() if screening == "openai" else profile()
    merge_overlay(raw, example_block("identity"))
    raw["openai_vlm"].update(
        wire_api="chat_completions" if chat else "responses",
        max_output_tokens=2048,
        timeout_seconds=WAIT_SECONDS,
    )
    raw["vlm"]["enhancement"].update(max_output_tokens=2048, rewrite_max_output_tokens=2048)
    retrieval = raw["generation_pipeline"]["retrieval"]
    retrieval["reference_verification"].update(
        mode="off" if screening == "off" else "on",
        provider_id=screening if screening != "off" else "local",
    )
    if screening == "off":
        retrieval.update(catalogue_required=False, concept_selection=None)
        raw["vlm_role_backends"].pop("concept_select", None)
        raw["openai_vlm"]["window"]["role_limits"].pop("concept_select", None)
    if screening == "local":
        raw["vlm_role_backends"]["reference_verifier"] = "local_vlm"
    if screening == "openai":
        raw["openai_vlm"]["window"]["max_calls_per_job"] = 60
    return raw


def example_block(name: str) -> dict[str, Any]:
    text = _OVERLAY.read_text(encoding="utf-8")
    block = text.split(f"# {name}-block-begin\n")[1].split(f"# {name}-block-end\n")[0]
    return load_profile_yaml("".join(line.removeprefix("# ") for line in block.splitlines(True)))


def pin(
    root: Path,
    raw: dict[str, Any],
    *,
    first_identity: bool = True,
    prompt: str = PROMPT,
) -> ResolvedRuntimeSettings:
    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    paths = ProjectPaths(root)
    generation = {"mode": "generate", "original_sha256": digest(prompt)}
    other = {"mode": "generate", "original_sha256": digest(OTHER_PROMPT)}
    edit = {"mode": "edit", "original_sha256": digest("Linked synthetic edit.")}
    roles = [
        role
        for role in ("concept_select", "edit_planner", "prompt_enhancement")
        if role in block.window.role_limits
    ]
    transfers: list[dict[str, Any]] = []
    identity = {"role": IDENTITY_STAGE, "receipts": SLOTS}
    if first_identity:
        roles.append(IDENTITY_STAGE)
        transfers.append(identity)
    if "reference_verifier" in block.window.role_limits:
        roles.append("reference_verifier")
        transfers.append({"role": "reference_verifier", "receipts": SLOTS})
    manifest = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "jobs": [generation, other, edit],
        "limits": {
            "variants": [block.reviewed_transport(paths)[1]],
            "grants": [
                dict(generation, roles=roles, parent=None, transfers=transfers),
                dict(other, roles=[IDENTITY_STAGE], parent=None, transfers=[identity]),
                dict(
                    edit,
                    roles=["audit"],
                    parent=generation,
                    transfers=[{"role": "audit", "receipts": ["a" * 64]}],
                ),
            ],
        },
    }
    body = json.dumps(manifest)
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body.encode())
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = digest(body)
    return ResolvedRuntimeSettings(RuntimeSettings.model_validate(raw), paths, {}, {}, {})


def compose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any] | None = None,
    *,
    first_identity: bool = True,
    prompt: str = PROMPT,
) -> tuple[IdentityJudgeRoute, ResolvedRuntimeSettings]:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    resolved = pin(
        tmp_path,
        raw if raw is not None else identity_profile(),
        first_identity=first_identity,
        prompt=prompt,
    )
    route = identity_judge_route_from_settings(resolved, stage_contexts={}, ledger=None)
    assert route.owned_call is not None
    return route, resolved


def refs() -> tuple[GenerationReferenceItem, ...]:
    return (
        reference_item("k1", "#112233", [IDS[0]]),
        reference_item("k2", "#223344", [IDS[3]]),
    )


def bind(
    route: IdentityJudgeRoute,
    candidate: GenerationCandidate,
    *,
    job_id: str = JOB_ID,
    prompt: str = PROMPT,
    cloud: bool = True,
    media: Any = True,
    remaining: Any = None,
) -> BoundIdentityJudge:
    original = digest(prompt)
    context = SimpleNamespace(
        job_id=job_id,
        submission=SimpleNamespace(allow_cloud=cloud),
        deadline_monotonic=None if remaining is None else time.monotonic() + remaining,
        media_authority=(
            fixture_media_authority(
                job_id, original, [ref.image.descriptor.sha256 for ref in refs()]
            )
            if media is True
            else media
        ),
        cancelled=lambda: False,
        candidates_generated_here=True,
    )
    stages = SimpleNamespace(_identity_route=route, _cloud_authorized=True)
    plan = SimpleNamespace(ledger=SimpleNamespace(original_prompt_sha256=original))
    bound = ProductionGenerationStages._identity_judge(stages, context, plan, (candidate,))
    assert isinstance(bound, BoundIdentityJudge)
    return bound


def identity(
    bound: BoundIdentityJudge,
    candidate: GenerationCandidate,
    *,
    job_id: str = JOB_ID,
    references: tuple[GenerationReferenceItem, ...] | None = None,
    per_call: int = 1,
) -> IdentityEvidence:
    return judge_reference_identity(
        bound,
        candidate=candidate,
        references=refs() if references is None else references,
        max_references_per_call=per_call,
        max_extra_calls=1,
        owner_run_id=candidate_request_id(job_id, candidate.index),
    )


def answer(body: dict[str, Any], *, chat: bool = False, verdict: str = "match") -> dict[str, Any]:
    parts = user_parts(body, chat=chat)
    assert isinstance(parts, list)
    wire = json.loads(parts[0]["text"])
    assert wire["stage"] == "reference_identity"
    return response(
        {
            "verdicts": [
                {
                    "keyword_id": item["keyword_id"],
                    "reference_consistency": "consistent",
                    "verdict": verdict,
                }
                for item in wire["keywords"]
            ]
        },
        chat=chat,
    )


def summary(candidate: GenerationCandidate, evidence: Any) -> dict[str, Any]:
    verdict = judge_candidate(
        job_id=JOB_ID,
        candidate=candidate,
        ledger=LEDGER,
        report=make_report(LEDGER, candidate, original_prompt=PROMPT, references=refs()),
        references=refs(),
        identity=evidence,
        count_gate=LISTED_GATE,
    )
    return verdict_summary(verdict, 1)


@pytest.mark.parametrize("chat,screening", [(False, "off"), (True, "local")])
@pytest.mark.asyncio
async def test_identity_reaches_acceptance_and_records_exact_ordered_media(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
    screening: str,
) -> None:
    route, resolved = compose(
        tmp_path, monkeypatch, identity_profile(chat=chat, screening=screening)
    )
    calls = mock_sdk(monkeypatch, [lambda body: answer(body, chat=chat)] * 2, chat=chat)
    candidate = generation_candidate()
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None
    settings = pipeline.acceptance
    result = await accept_generation_candidates(
        job_id=JOB_ID,
        ledger=LEDGER,
        original_prompt=PROMPT,
        candidates=(candidate,),
        references=refs(),
        cap_reasons=(),
        settings=settings,
        verifier=real_verifier(ScriptedTransport()),
        judge=bind(route, candidate),
        dino_client=None,
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
        max_identity_references_per_call=settings.max_identity_references_per_call,
        max_identity_extra_calls=settings.max_identity_extra_calls,
        count_gate=LISTED_GATE,
    )
    verdict = result.ranked[0]
    row = verdict_summary(verdict, 1)
    assert result.automatic_passes == (0,), row
    evidence = verdict.identity
    assert evidence is not None
    assert row["passed"] and row["identity_matches"] == 2
    assert row["identity_judge"]["model_id"] == MODEL
    assert pipeline.reference_role_calls("openai") == 0
    for index, (call, proof) in enumerate(
        zip(calls, row["identity_judge"]["openai_calls"], strict=True)
    ):
        ref = refs()[index]
        assert pictures(call, chat=chat) == [
            ("CANDIDATE", candidate.image.data),
            (f"REFERENCE:REF{index + 1}", ref.image.data),
        ]
        assert PROMPT not in json.dumps(call, ensure_ascii=False)
        assert proof["response_sha256"] in evidence.response_sha256s
        assert proof["attempt_id"].endswith(f":{proof['logical_id']}-0")
        assert len(proof["request_sha256"]) == 64 and len(proof["transfer_receipts"]) == 2
    assert route.owned_call._provider._ledger.reservations(JOB_ID) == 2
    assert route.owned_call._provider._ledger.reservations(candidate_request_id(JOB_ID, 0)) == 0
    route.release(JOB_ID)
    assert JOB_ID not in route.budgets


@pytest.mark.parametrize(
    "defect", ["deny", "no_media", "foreign_job", "foreign_candidate", "deadline", "grant"]
)
def test_unowned_or_unadmitted_media_is_unknown_without_a_send(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    defect: str,
) -> None:
    raw = identity_profile(screening="openai") if defect == "grant" else identity_profile()
    route, _ = compose(tmp_path, monkeypatch, raw, first_identity=defect != "grant")
    calls = mock_sdk(monkeypatch, [])
    monkeypatch.setattr(SecretLoader, "load", refuse_local)
    candidate = generation_candidate()
    proof = fixture_media_authority(
        "another-job", digest(PROMPT), [ref.image.descriptor.sha256 for ref in refs()]
    )
    bound = bind(
        route,
        candidate,
        cloud=defect != "deny",
        media={"no_media": None, "foreign_job": proof}.get(defect, True),
        remaining=0 if defect == "deadline" else None,
    )
    actual = generation_candidate(0, "green") if defect == "foreign_candidate" else candidate
    evidence = identity(bound, actual)
    assert all(item.verdict == "unknown" for item in evidence.items)
    assert not summary(actual, evidence)["passed"] and not calls
    assert route.owned_call._provider._ledger.reservations(JOB_ID) == 0


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("defect", ["model", "metadata", "roster"])
def test_wrong_model_mismatched_reply_or_wrong_roster_cannot_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
    defect: str,
) -> None:
    route, _ = compose(tmp_path, monkeypatch, identity_profile(chat=chat))

    def bad(body: dict[str, Any]) -> dict[str, Any]:
        sample = answer(body, chat=chat)
        if defect == "roster":
            return response(
                {
                    "verdicts": [
                        {
                            "keyword_id": "foreign",
                            "reference_consistency": "consistent",
                            "verdict": "match",
                        }
                    ]
                },
                chat=chat,
            )
        if defect == "model":
            sample["model"] = "other-model"
        else:
            sample["metadata"] = {"foreign": "reply"}
        return sample

    sent = mock_sdk(monkeypatch, [bad, bad], chat=chat)
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate), candidate)
    assert len(sent) == 2 and all(item.verdict == "unknown" for item in evidence.items)
    assert not summary(candidate, evidence)["passed"]


@pytest.mark.parametrize("retry", [False, True])
def test_current_consent_is_required_after_a_send_and_before_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    retry: bool,
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    revoked = threading.Event()
    media = replace(
        fixture_media_authority(
            JOB_ID, digest(PROMPT), [ref.image.descriptor.sha256 for ref in refs()]
        ),
        cancelled=revoked.is_set,
    )

    def revoke(body: dict[str, Any]) -> int | dict[str, Any]:
        revoked.set()
        return 429 if retry else answer(body)

    calls = mock_sdk(monkeypatch, [revoke])
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate, media=media), candidate)
    assert len(calls) == 1 and all(item.verdict == "unknown" for item in evidence.items)
    assert route.owned_call._provider._ledger.reservations(JOB_ID) == 1


def test_profile_limits_are_effective_and_overlap_keeps_jobs_and_candidates_separate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = identity_profile()
    raw["generation_pipeline"]["acceptance"]["identity_judge"].update(max_calls_per_job=1)
    route, _ = compose(tmp_path, monkeypatch, raw)
    barrier = threading.Barrier(2, timeout=WAIT_SECONDS)

    def overlap(body: dict[str, Any]) -> dict[str, Any]:
        barrier.wait()
        return answer(body) | {"id": "offline-" + body["metadata"]["binding"]}

    sent = mock_sdk(monkeypatch, [overlap, overlap])
    candidates = [generation_candidate(0, "red"), generation_candidate(0, "blue")]
    jobs = (JOB_ID, "other-job")
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(identity, bind(route, cand, job_id=job, prompt=prompt), cand, job_id=job)
            for cand, job, prompt in zip(candidates, jobs, (PROMPT, OTHER_PROMPT), strict=True)
        ]
        results = [future.result(timeout=WAIT_SECONDS) for future in futures]
    assert len(sent) == 2 and all(
        [row.verdict for row in item.items] == ["match", "unknown"] for item in results
    )
    assert results[0].candidate_sha256 != results[1].candidate_sha256
    assert results[0].judge.openai_calls != results[1].judge.openai_calls
    assert all(route.owned_call._provider._ledger.reservations(job) == 1 for job in jobs)


@pytest.mark.parametrize(
    "value",
    ["role", "model", "consent", "attesting", "metadata", "batch", "cap", "attempts", "timeout"],
)
def test_invalid_identity_configuration_is_refused(value: str) -> None:
    raw = identity_profile()
    acceptance = raw["generation_pipeline"]["acceptance"]
    judge = acceptance["identity_judge"]
    match = {
        "role": "role limit",
        "model": "named vision binding and model",
        "consent": "allow_cloud",
        "attesting": "attesting_providers",
        "metadata": "require_metadata",
        "batch": "room for 3",
        "cap": "finite cap",
        "attempts": "parent job allowance",
        "timeout": "must declare",
    }[value]
    changes = {
        "role": lambda: raw["openai_vlm"]["window"]["role_limits"].pop(IDENTITY_STAGE),
        "model": lambda: judge.update(model_id="another-model"),
        "consent": lambda: raw["policy"].update(allow_cloud=False),
        "attesting": lambda: raw["verification"].update(attesting_providers=["local"]),
        "metadata": lambda: raw["openai_vlm"].update(require_metadata=False),
        "batch": lambda: acceptance.update(max_identity_references_per_call=2),
        "cap": lambda: judge.update(max_calls_per_job=None),
        "attempts": lambda: raw["openai_vlm"].update(max_retries=20),
        "timeout": lambda: judge.pop("timeout_seconds"),
    }
    changes[value]()
    with pytest.raises(ValidationError, match=match):
        RuntimeSettings.model_validate(raw)


def test_identity_and_linked_roles_each_need_shared_attempt_room() -> None:
    raw = identity_profile(screening="local")
    raw["openai_vlm"]["window"]["max_calls_per_job"] = 35
    with pytest.raises(ValidationError, match="combined role allowances and retries"):
        RuntimeSettings.model_validate(raw)


@given(st.lists(st.sampled_from([*SLOTS, {"runtime": "source"}, "a" * 64]), max_size=4))
def test_identity_grant_requires_the_exact_ordered_runtime_pair(receipts: list[Any]) -> None:
    request = {
        "mode": "generate",
        "original_sha256": digest(PROMPT),
        "roles": [IDENTITY_STAGE],
        "parent": None,
        "transfers": [{"role": IDENTITY_STAGE, "receipts": receipts}] if receipts else [],
    }
    if receipts == SLOTS:
        grant = JobGrant.model_validate(request)
        assert not grant.call_slots(IDENTITY_STAGE, 2, candidate=False)
        assert [slot.runtime for slot in grant.call_slots(IDENTITY_STAGE, 3, candidate=True)] == [
            "candidate",
            "reference",
            "reference",
        ]
        with pytest.raises(ValidationError, match="role scope"):
            JobGrant.model_validate(dict(request, mode="edit"))
    else:
        with pytest.raises(ValidationError, match="ordered candidate and reference"):
            JobGrant.model_validate(request)


@pytest.mark.parametrize(
    "task", ["generation_reference_verification", "generation_reference_second_look"]
)
def test_identity_codec_cannot_screen_or_second_look(task: str) -> None:
    codec = IdentityCodec(RuntimeSettings.model_validate(identity_profile()))
    attempt = CallAdmission(role=IDENTITY_STAGE, mode="generate", original_sha256=digest(PROMPT))
    candidate = ProviderImage("CANDIDATE", "image/png", b"fixture")
    req = ProviderRequest(
        "call", "revision", "system", json.dumps({"task": task}), {}, (candidate,)
    )
    with pytest.raises(ValueError, match="identity roster"):
        codec(req, attempt)


@given(
    description=st.text(max_size=32),
    change=st.sampled_from(["correct", "missing", "wrong-id", "duplicate", "bad-verdict", "extra"]),
)
def test_identity_parser_only_accepts_unique_rows_in_its_bound_roster(
    description: str, change: str
) -> None:
    pipeline = SimpleNamespace(acceptance=SimpleNamespace(max_identity_references_per_call=2))
    codec = IdentityCodec(SimpleNamespace(generation_pipeline=pipeline))
    admission = CallAdmission(role=IDENTITY_STAGE, mode="generate", original_sha256=digest(PROMPT))
    system, text, schema = identity_request([("k1", description, ())])
    request = ProviderRequest(
        "call",
        AUTO_REFERENCE_IDENTITY_TEMPLATE_ID,
        system,
        text,
        schema,
        (
            ProviderImage("CANDIDATE", "image/png", b"fixture"),
            ProviderImage("REFERENCE:REF1", "image/png", b"fixture"),
        ),
    )
    validator = codec(request, admission).validate
    assert validator is not None
    row = {"keyword_id": "k1", "reference_consistency": "consistent", "verdict": "match"}
    if change == "wrong-id":
        row["keyword_id"] = "K1"
    elif change == "bad-verdict":
        row["verdict"] = "matched"
    elif change == "extra":
        row["note"] = "foreign field"
    entries = [] if change == "missing" else [row]
    if change == "duplicate":
        entries.append(row.copy())
    if change in ("correct", "missing"):
        validator({"verdicts": entries})
    else:
        with pytest.raises(ValueError, match="identity verdicts"):
            validator({"verdicts": entries})


@pytest.mark.parametrize("changed", ["image", "origin"])
def test_changed_roster_is_refused_before_credential_or_send(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changed: str,
) -> None:
    import image_correction.auto_reference_audit as audit

    run = audit._run
    route, _ = compose(tmp_path, monkeypatch)
    calls = mock_sdk(monkeypatch, [answer, answer])

    def replaced(judge, **kwargs):
        def swapped(**call):
            if changed == "image":
                anchor, reference = call["images"]
                call["images"] = (anchor, _attachment(reference.label, refs()[1].image))
            else:
                payload = json.loads(call["user_text"])
                row = payload["keywords"][0]
                row["store_reference"] = not row["store_reference"]
                call["user_text"] = json.dumps(
                    payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                )
            return judge(**call)

        return run(swapped, **kwargs)

    monkeypatch.setattr(audit, "_run", replaced)
    candidate = generation_candidate()
    references = (replace(refs()[0], store_reference=True), refs()[1])
    result = identity(bind(route, candidate), candidate, references=references)
    assert [row.verdict for row in result.items] == ["unknown", "unknown"], (
        "the changed roster obtained a verdict"
    )
    assert result.judge.failures == ("roster_unbound",) and not calls


def test_consent_lost_at_reservation_spends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    revoked = threading.Event()
    media = replace(
        fixture_media_authority(
            JOB_ID, digest(PROMPT), [ref.image.descriptor.sha256 for ref in refs()]
        ),
        cancelled=revoked.is_set,
    )
    dispatch = OpenAILedger.dispatch

    def withdraw(self: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        revoked.set()
        return dispatch(self, *args, **kwargs)

    monkeypatch.setattr(OpenAILedger, "dispatch", withdraw)
    sent = mock_sdk(monkeypatch, [answer])
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate, media=media), candidate)
    assert not sent and all(item.verdict == "unknown" for item in evidence.items)
    assert route.owned_call._provider._ledger.reservations(JOB_ID) == 0, (
        "consent was withdrawn before debit"
    )


@pytest.mark.parametrize("source", ["input_image", "reference_canvas", None])
@pytest.mark.asyncio
async def test_only_a_candidate_generated_here_uses_generation_grants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str | None
) -> None:
    settings, scripted, _ = canvas_setup()
    if source == "reference_canvas":
        scripted.canvas_cloud_reason = None
    prompt = scripted.plan_text
    raw = identity_profile(screening="openai")
    raw["generation_pipeline"]["retrieval"]["reference_verification"]["second_look"]["mode"] = "on"
    route, resolved = compose(tmp_path, monkeypatch, raw, prompt=prompt)
    ledger = route.owned_call._provider._ledger
    reference_verifier = openai_reference_verifier_from_settings(resolved)
    stages = SimpleNamespace(
        _identity_route=route,
        _cloud_authorized=True,
        _settings=resolved.settings.generation_pipeline,
        _reference_verifier=reference_verifier,
        _reference_admission=reference_verifier.admission_refusal,
        _reference_backend=None,
        _second_look_budgets={},
    )
    original_accept = scripted.accept
    observed = []
    row = _row()

    async def observe_accept(context: Any, plan: Any, **kwargs: Any) -> Any:
        (candidate,) = kwargs["candidates"]
        original = plan.ledger.original_prompt_sha256
        reference_hashes = [item.image.descriptor.sha256 for item in refs()]
        reference_hashes.extend(item.image.descriptor.sha256 for item in row.references)
        media = fixture_media_authority(context.job_id, original, reference_hashes)
        bound = ProductionGenerationStages._identity_judge(
            stages, replace(context, media_authority=media), plan, (candidate,)
        )
        evidence = await asyncio.to_thread(identity, bound, candidate, job_id=context.job_id)
        second_look = ProductionGenerationStages._second_look_stage(
            stages, candidates_generated_here=context.candidates_generated_here
        )
        (reading,) = await asyncio.to_thread(
            ask_rows,
            second_look,
            second_look.budget_for(context.job_id),
            candidate=candidate.image,
            rows=(row,),
            request_text=prompt,
            job_id=context.job_id,
            allow_cloud=True,
            original_prompt_sha256=original,
            remaining_seconds=lambda: WAIT_SECONDS,
            media_authority=media,
        )
        observed.append((candidate, evidence, reading))
        return await original_accept(context, plan, **kwargs)

    monkeypatch.setattr(scripted, "accept", observe_accept)

    def reply(body: dict[str, Any]) -> dict[str, Any]:
        parts = user_parts(body, chat=False)
        assert isinstance(parts, list)
        if json.loads(parts[0]["text"]).get("task") == "generation_reference_second_look":
            return response(readings(Q1="met"), chat=False)
        return answer(body)

    sent = mock_sdk(monkeypatch, [reply] * 3)
    service, _, _ = dated(tmp_path, settings, scripted, corrector=StubCorrector())
    try:
        uploaded = source == "input_image"
        submission = GenerationSubmission(
            prompt, n=1, allow_cloud=True, input_image=image(INPUT) if uploaded else None
        )
        job = await finish(service, submission, (INPUT,) if uploaded else ())
        assert job.record["generation"].get("source") == source
        ((candidate, evidence, reading),) = observed
        if source is None:
            assert [item.verdict for item in evidence.items] == ["match", "match"]
            assert evidence.judge.failures == ()
            assert reading.outcome == "met"
            assert len(sent) == 3
            assert ledger.reservations(job.job_id) == 2
            assert reference_verifier._provider._ledger.reservations(job.job_id) == 1
            assert all(
                pictures(request, chat=False)[0] == ("CANDIDATE", candidate.image.data)
                for request in sent
            )
        else:
            assert [item.verdict for item in evidence.items] == ["unknown", "unknown"]
            assert evidence.judge.failures == ("openai_identity_job_binding",)
            assert evidence.judge.calls == 0
            assert reading.outcome == "unavailable" and reading.call is None
            assert reading.failure == "admission_openai_second_look_job_binding"
            assert not sent and ledger.reservations(job.job_id) == 0
            assert reference_verifier._provider._ledger.reservations(job.job_id) == 0
    finally:
        await service.aclose()


def test_identity_adapter_refuses_unproven_generation_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    sent = mock_sdk(monkeypatch, [answer])
    system, user, schema = identity_request([("k1", "identity", ())])
    candidate = _attachment("CANDIDATE", generation_candidate().image)
    reference = _attachment("REFERENCE:REF1", refs()[0].image)
    with pytest.raises(ReferenceVerifierError, match=r"^openai_identity_job_binding$"):
        route.owned_call(
            system_text=system,
            user_text=user,
            images=(candidate, reference),
            response_schema=schema,
            timeout_seconds=WAIT_SECONDS,
            job_id=JOB_ID,
            candidate_id=candidate_request_id(JOB_ID, 0),
            original_prompt_sha256=digest(PROMPT),
            candidate_generated_here=False,
            allow_cloud=True,
            is_active=lambda: True,
        )
    assert not sent and route.owned_call._provider._ledger.reservations(JOB_ID) == 0


def test_openai_identity_preserves_a_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    sent = mock_sdk(monkeypatch, [lambda body: answer(body, verdict="mismatch")])
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate), candidate, references=refs()[:1])
    assert [item.verdict for item in evidence.items] == ["mismatch"]
    assert len(sent) == route.owned_call._provider._ledger.reservations(JOB_ID) == 1


def test_openai_identity_retries_429_and_keeps_both_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    sent = mock_sdk(monkeypatch, [429, answer])
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate), candidate, references=refs()[:1])
    assert [item.verdict for item in evidence.items] == ["match"]
    assert evidence.judge.calls == 1
    assert evidence.judge.openai_calls[0].attempt_id.endswith("-1")
    assert len(sent) == route.owned_call._provider._ledger.reservations(JOB_ID) == 2


def test_openai_identity_waits_for_a_short_ledger_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    ledger = route.owned_call._provider._ledger
    sent = mock_sdk(monkeypatch, [answer])
    entered = threading.Event()
    dispatch = OpenAILedger.dispatch

    def observe_dispatch(self: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        entered.set()
        return dispatch(self, *args, **kwargs)

    monkeypatch.setattr(OpenAILedger, "dispatch", observe_dispatch)
    candidate = generation_candidate()
    bound = bind(route, candidate)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with ledger._transaction():
            pending = pool.submit(identity, bound, candidate, references=refs()[:1])
            assert entered.wait(WAIT_SECONDS)
            with pytest.raises(TimeoutError):
                pending.result(timeout=0.15)
            assert not sent
        evidence = pending.result(timeout=WAIT_SECONDS)
    assert [item.verdict for item in evidence.items] == ["match"]
    assert len(sent) == ledger.reservations(JOB_ID) == 1


def test_openai_identity_stops_at_the_parent_limit_shared_with_another_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, resolved = compose(tmp_path, monkeypatch)
    block = resolved.settings.openai_vlm
    assert block is not None
    role = "prompt_enhancement"
    other = OpenAILedger(resolved.project_paths, block, stage=registered_stage(role, "generate"))
    original = digest(PROMPT)
    attempt = AttemptIdentity(
        admission=CallAdmission(role=role, mode="generate", original_sha256=original),
        logical_id="prior",
        ordinal=0,
        deadline=time.monotonic() + WAIT_SECONDS,
    )
    other.dispatch("prior-0", JOB_ID, original, "1" * 64, None, 500, "prior", attempt)
    ledger = route.owned_call._provider._ledger
    # Exercise the dispatch limit with one real prior role entry and a one-attempt test cap.
    narrow = block.window.model_copy(update={"max_calls_per_job": 1})
    monkeypatch.setattr(ledger, "settings", block.model_copy(update={"window": narrow}))
    sent = mock_sdk(monkeypatch, [])
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate), candidate, references=refs()[:1])
    assert [item.verdict for item in evidence.items] == ["unknown"]
    assert evidence.judge.failures == ("vlm_budget_exhausted",)
    assert not sent and ledger.reservations(JOB_ID) == 0
    assert other.reservations(JOB_ID) == 1


@pytest.mark.parametrize("from_store", [False, True])
def test_openai_identity_sends_two_ordered_references_in_one_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, from_store: bool
) -> None:
    raw = identity_profile(screening="openai")
    raw["generation_pipeline"]["acceptance"]["max_identity_references_per_call"] = 2
    route, _ = compose(tmp_path, monkeypatch, raw)
    sent = mock_sdk(monkeypatch, [answer])
    candidate = generation_candidate()
    references = (replace(refs()[0], store_reference=from_store), refs()[1])
    evidence = identity(bind(route, candidate), candidate, per_call=2, references=references)
    assert [item.verdict for item in evidence.items] == ["match", "match"]
    assert len(sent) == route.owned_call._provider._ledger.reservations(JOB_ID) == 1
    assert pictures(sent[0], chat=False) == [
        ("CANDIDATE", candidate.image.data),
        ("REFERENCE:REF1", refs()[0].image.data),
        ("REFERENCE:REF2", refs()[1].image.data),
    ]
    parts = user_parts(sent[0], chat=False)
    assert isinstance(parts, list)
    keywords = json.loads(parts[0]["text"])["keywords"]
    if from_store:
        assert [row["store_reference"] for row in keywords] == [True, False]
        assert "same kind of item as the reference image" in sent[0]["instructions"]
        assert evidence.template_sha256 == STORE_REFERENCE_IDENTITY_TEMPLATE_SHA256
    else:
        assert all("store_reference" not in row for row in keywords)
        assert "identity, design and distinguishing details" in sent[0]["instructions"]


@pytest.mark.parametrize("value", [None, "true", 1])
def test_store_identity_codec_refuses_missing_or_invalid_provenance(value: object) -> None:
    pipeline = SimpleNamespace(acceptance=SimpleNamespace(max_identity_references_per_call=1))
    codec = IdentityCodec(SimpleNamespace(generation_pipeline=pipeline))
    admission = CallAdmission(role=IDENTITY_STAGE, mode="generate", original_sha256=digest(PROMPT))
    system, text, schema = identity_request([("k1", "item", ())], store_ids={"k1"})
    payload = json.loads(text)
    if value is None:
        del payload["keywords"][0]["store_reference"]
    else:
        payload["keywords"][0]["store_reference"] = value
    request = ProviderRequest(
        "call",
        STORE_REFERENCE_IDENTITY_TEMPLATE_ID,
        system,
        json.dumps(payload),
        schema,
        (
            ProviderImage("CANDIDATE", "image/png", b"fixture"),
            ProviderImage("REFERENCE:REF1", "image/png", b"fixture"),
        ),
    )
    with pytest.raises(ValueError, match="invalid identity reference provenance"):
        codec(request, admission)


def test_openai_identity_does_not_send_a_guarded_automatic_picture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    route, _ = compose(tmp_path, monkeypatch)
    sent = mock_sdk(monkeypatch, [])
    reference = refs()[0]
    carrier = AutomaticReferenceImage(reference.image.descriptor, SimpleNamespace())
    guarded = replace(reference, image=carrier)
    candidate = generation_candidate()
    evidence = identity(bind(route, candidate), candidate, references=(guarded,))
    assert [item.verdict for item in evidence.items] == ["unknown"]
    assert evidence.judge.failures == ("reference_not_releasable",)
    assert not sent and route.owned_call._provider._ledger.reservations(JOB_ID) == 0


def test_both_example_blocks_load_with_the_documented_shared_cap() -> None:
    raw = profile()
    merge_overlay(raw, example_block("reference"))
    merge_overlay(raw, example_block("identity"))
    with pytest.raises(ValidationError, match=r"OpenAI.*attempt"):
        RuntimeSettings.model_validate(raw)
    documented = re.search(
        r"set openai_vlm\.window\.max_calls_per_job to (\d+)\.",
        _OVERLAY.read_text(encoding="utf-8"),
    )
    assert documented is not None
    cap = int(documented[1])
    raw["openai_vlm"]["window"]["max_calls_per_job"] = cap
    settings = RuntimeSettings.model_validate(raw)
    assert settings.openai_vlm is not None and settings.generation_pipeline is not None
    assert settings.openai_vlm.window.max_calls_per_job == cap
    assert settings.generation_pipeline.retrieval.reference_verification.second_look.mode == "on"
    assert settings.generation_pipeline.acceptance.identity_judge.provider_id == "openai"
