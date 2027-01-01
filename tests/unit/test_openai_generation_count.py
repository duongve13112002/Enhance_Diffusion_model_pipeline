"""Offline generation COUNT tests with the SDK, real ledger and a labelled HTTP double."""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import generation_count_reader as gen
from image_correction import openai_generation_count as oai
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.count_qualification import write_report
from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    build_generation_verification_request,
    judge_candidate,
)
from image_correction.generation_count_projection import project_generation_count
from image_correction.generation_pipeline_runtime import generation_count_gate
from image_correction.generation_verifier_route import OpenAIGenerationVerifierSource
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import transfer_receipt
from image_correction.openai_vlm_settings import GENERATION_COUNT_STAGE, OpenAIVlmSettings
from image_correction.paths import ProjectPaths
from image_correction.result_gate import FinalResultStatus
from image_correction.secrets import SecretLoader
from image_correction.visual_composition import visual_verifier_settings_from_runtime
from image_correction.visual_verifier import VisualVerifierError, generation_prompt_sha256
from image_correction.vlm_providers import ProviderImage
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.generation_acceptance_doubles import generation_candidate, observation_reply
from tests.unit.test_generation_count_qualification import _cups_reply, _plan_cups, picture
from tests.unit.test_generation_count_qualification import qualification as qualification_settings
from tests.unit.test_openai_visual_verifier import (
    GENERATE,
    ROOT,
    _sample,
    raw_profile,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk

pytestmark = pytest.mark.usefixtures("no_network")
JOB = "offline-scoped-generation"


def scoped_profile() -> dict[str, Any]:
    raw = raw_profile(edit=False)
    raw["merged_vlm"]["mode"] = "off"
    raw["requirement_planner"]["enabled"] = True
    raw["requirement_planner"]["language_fields"]["mode"] = "required"
    raw["generation_pipeline"]["retrieval"].update(
        mode="off", knowledge=None, catalogue_required=False, concept_selection=None
    )
    raw["openai_vlm"]["window"]["role_limits"].pop("concept_select")
    raw["vlm_role_backends"].pop("concept_select")
    raw["count_verification"]["generation"] = {
        "route": "openai",
        "use": "qualify_only",
        "qualification": qualification_settings() | {"min_cases": 1},
        "projection": None,
        "inline_qualification": None,
    }
    return bind_used_roles(raw)


def fixture(
    root: Path, chat: bool, *, bad_grant: str | None = None, projection: bool = False
) -> tuple[
    ResolvedRuntimeSettings,
    gen.PictureSet,
    dict[str, Any],
]:
    raw = scoped_profile()
    qualification_role = GENERATE
    if projection:
        qualification_role = GENERATION_COUNT_STAGE
        raw["count_verification"]["generation"]["projection"] = {
            "enabled": True,
            "provider_id": "openai",
            "max_calls_per_job": 1,
        }
        raw["openai_vlm"]["window"]["role_limits"][qualification_role] = 1
        raw["vlm_role_backends"][qualification_role] = raw["vlm_role_backends"][GENERATE]
        raw["generation_pipeline"]["deadlines"]["verification_seconds"] = 2 * int(
            raw["verification"]["timeout_seconds"]
        )
        raw = bind_used_roles(raw)
    raw["openai_vlm"]["wire_api"] = "chat_completions" if chat else "responses"
    candidate = generation_candidate(color="red").image
    original = "two cups"
    (root / "runs").mkdir(exist_ok=True)
    case = picture().model_copy(update={"sha256": candidate.descriptor.sha256})
    (root / case.image).write_bytes(candidate.data)
    pictures = gen.PictureSet(
        schema_version="generation-count-set/1", flow="generation", set_id="offline", cases=(case,)
    )
    raw["count_verification"]["generation"]["qualification"]["set_sha256"] = pictures.digest()
    shutil.copytree(ROOT / "prompts" / "vlm", root / "prompts" / "vlm", dirs_exist_ok=True)
    parsed = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    window = raw["openai_vlm"]["window"]
    path = root / window["job_manifest_path"]
    path.parent.mkdir(exist_ok=True)
    ordinary = {"mode": "generate", "original_sha256": generation_prompt_sha256(original)}
    manifest: dict[str, Any] = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": parsed.window.authorizing_decision,
        "jobs": [ordinary],
        "limits": {
            "variants": [parsed.grant_sha256],
            "grants": [
                ordinary
                | {
                    "roles": [GENERATE],
                    "parent": None,
                    "transfers": [{"role": GENERATE, "receipts": [{"runtime": "candidate"}]}],
                },
            ],
        },
    }
    receipt = transfer_receipt(0, ProviderImage("CANDIDATE", "image/png", candidate.data))
    if projection and bad_grant != "no-projection":
        production = manifest["limits"]["grants"][0]
        production["roles"].append(qualification_role)
        production["transfers"].append(
            {
                "role": qualification_role,
                "receipts": [{"runtime": "candidate"}],
            }
        )
    for index, (job, _, label) in enumerate(gen._trials(pictures)):
        if bad_grant == "absent" and index == 1:
            continue
        key = {
            "mode": "generate",
            "original_sha256": generation_prompt_sha256(oai.trial_original_prompt(job, label)),
        }
        slot = (
            {"runtime": "candidate"}
            if bad_grant == "runtime" and index == 1
            else "1" * 64
            if bad_grant == "swapped" and index == 1
            else receipt
        )
        manifest["jobs"].append(key)
        manifest["limits"]["grants"].append(
            key
            | {
                "roles": [qualification_role],
                "parent": None,
                "transfers": [{"role": qualification_role, "receipts": [slot]}],
            }
        )
    data = json.dumps(manifest).encode()
    path.write_bytes(data)
    window["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    resolved = ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )
    return resolved, pictures, raw


def pin(
    settings: ResolvedRuntimeSettings, raw: dict[str, Any], digest: str
) -> ResolvedRuntimeSettings:
    data = raw["count_verification"]["generation"]
    data["use"] = "attest"
    data["qualification"].update(report_path="runs/report.json", report_sha256=digest)
    return replace(settings, settings=RuntimeSettings.model_validate(raw))


@pytest.mark.parametrize("projection", [False, True], ids=["ordinary", "projection"])
def test_openai_generation_profile_refuses_inline_qualification(
    tmp_path: Path, projection: bool
) -> None:
    resolved, _, raw = fixture(tmp_path, False, projection=projection)
    assert gen.selection(pin(resolved, raw, "a" * 64).settings).inline_qualification is None
    generation = raw["count_verification"]["generation"]
    generation["inline_qualification"] = generation["qualification"] | {
        "report_path": "runs/ordinary.json",
        "report_sha256": "b" * 64,
    }
    with pytest.raises(ValidationError, match="inline_qualification is unsupported for OpenAI"):
        RuntimeSettings.model_validate(raw)


def offline_sdk(
    monkeypatch: pytest.MonkeyPatch,
    resolved: ResolvedRuntimeSettings,
    chat: bool,
    count: int,
    *,
    seen: int = 2,
    final_seen: int | str | None = None,
    failures: tuple[int, ...] = (),
    failures_after: int = 0,
) -> list[dict[str, Any]]:
    monkeypatch.setattr(SecretLoader, "load", lambda *args: SimpleNamespace(value=DUMMY))
    case = picture()
    candidate = generation_candidate().image
    probe = gen._request(case, case.claims[1], candidate, gen._planner(resolved.settings), "probe")
    call = gen._renderer(resolved.settings, resolved.project_paths).build_generation_call(probe)
    reply = observation_reply(call, counts={"r1": {"counted": seen}})
    replies: list[Any] = [_sample(chat, reply) for _ in range(count)]
    if final_seen is not None:
        last_reply = observation_reply(call, counts={"r1": {"counted": final_seen}})
        replies[-1] = _sample(chat, last_reply)
    replies[failures_after:failures_after] = failures
    return mock_sdk(monkeypatch, replies, chat=chat)


async def ordinary_request(
    resolved: ResolvedRuntimeSettings,
    *,
    scope: str = "main_subject",
    consent: bool = True,
    projection: bool = False,
) -> tuple[Any, Any, Any, OpenAIGenerationVerifierSource]:
    ledger = (await _plan_cups(_cups_reply(scope))).ledger
    candidate = generation_candidate()
    request = build_generation_verification_request(
        job_id=JOB,
        candidate=candidate,
        ledger=ledger,
        original_prompt="two cups",
        references=(),
        allow_cloud=consent,
        scoped_counts=True,
        planner_provider_id=gen._planner(resolved.settings)[0],
        planner_model_id=gen._planner(resolved.settings)[1],
    )
    source = OpenAIGenerationVerifierSource(
        resolved,
        visual_verifier_settings_from_runtime(
            resolved.settings,
            selection=resolved.settings.generation_verification,
            verifier_role=GENERATE,
        ),
        projection=projection,
    )
    return ledger, candidate, request, source


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat-completions"])
async def test_projection_uses_the_qualified_role_and_exact_candidate_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    resolved, pictures, raw = fixture(tmp_path, chat, projection=True)
    calls = offline_sdk(monkeypatch, resolved, chat, 4)
    qualification = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert isinstance(qualification, oai.OpenAIGenerationReport)
    assert qualification.route.stage == GENERATION_COUNT_STAGE and qualification.summary.passed
    active = pin(resolved, raw, write_report(qualification, tmp_path / "runs/report.json"))
    ledger, _, rich, source = await ordinary_request(active, projection=True)
    projection = project_generation_count(ledger, rich, job_id=JOB)
    assert projection is not None
    answer = await verify(source, projection.request)
    proof = answer.provenance.openai_count
    assert proof is not None and proof.projection and projection.binds(answer.provenance)
    assert len(calls) == 4
    parts = calls[-1]["messages"][1]["content"] if chat else calls[-1]["input"][0]["content"]
    assert sum(part["type"] in {"input_image", "image_url"} for part in parts) == 1
    assert "two cups" not in json.dumps(calls[-1])
    gate = generation_count_gate(active)
    assert gate.projection_qualification is not None and gate.projection_qualification.projection
    with pytest.raises(VisualVerifierError, match="No approved attempt remains"):
        await verify(source, projection.request)
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_ordinary_grant_cannot_send_a_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, _, _ = fixture(tmp_path, False, projection=True, bad_grant="no-projection")
    calls = offline_sdk(monkeypatch, resolved, False, 0)
    ledger, _, rich, source = await ordinary_request(resolved, projection=True)
    projection = project_generation_count(ledger, rich, job_id=JOB)
    assert projection is not None
    with pytest.raises(VisualVerifierError):
        await verify(source, projection.request)
    assert not calls


async def verify(
    source: OpenAIGenerationVerifierSource,
    request: Any,
    *,
    original: str = "two cups",
    owner: str | None = None,
    is_active: Callable[[], bool] = lambda: True,
) -> Any:
    record = source.new_record()
    try:
        async with source.session(
            job_id=JOB,
            allow_cloud=request.allow_cloud,
            original_prompt_sha256=generation_prompt_sha256(original),
            record=record,
            candidate_sha256s={request.request_id: owner or request.candidate.descriptor.sha256},
            is_active=is_active,
        ) as verifier:
            return await verifier.verify_generation_live(request)
    finally:
        record.release()


def verdict(resolved: ResolvedRuntimeSettings, ledger: Any, candidate: Any, report: Any) -> Any:
    return judge_candidate(
        job_id=JOB,
        candidate=candidate,
        ledger=ledger,
        report=report,
        cap_reasons=(),
        dino=None,
        count_gate=generation_count_gate(resolved),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("chat", [False, True], ids=["responses", "chat-completions"])
async def test_qualified_generation_uses_existing_blind_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
) -> None:
    resolved, pictures, raw = fixture(tmp_path, chat)
    calls = offline_sdk(monkeypatch, resolved, chat, 4)
    report = await gen.run_generation(resolved, pictures, concurrency=2, confirm_live=True)
    assert isinstance(report, oai.OpenAIGenerationReport) and report.summary.passed
    assert len(calls) == 3
    for body in calls:
        assert "qualification" not in json.dumps(body)
        assert all(f"{total} cups" not in json.dumps(body) for total in (1, 2, 3))
        parts = body["messages"][1]["content"] if chat else body["input"][0]["content"]
        assert sum(part["type"] in {"input_image", "image_url"} for part in parts) == 1

    active = pin(resolved, raw, write_report(report, tmp_path / "runs/report.json"))
    ledger, candidate, request, source = await ordinary_request(active)
    answer = await verify(source, request)
    assert len(calls) == 4
    assert (
        verdict(active, ledger, candidate, answer).status
        is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    )
    assert verdict(resolved, ledger, candidate, answer).status.value == "completed_unverified"

    proof = answer.provenance.openai_count
    assert proof is not None
    with pytest.raises(GenerationAcceptanceError, match="binding"):
        verdict(active, ledger, generation_candidate(color="blue"), answer)
    assert (
        verdict(
            active,
            ledger,
            candidate,
            answer.model_copy(
                update={
                    "provenance": answer.provenance.model_copy(update={"openai_count": None}),
                }
            ),
        ).status.value
        == "completed_unverified"
    )
    qualified = generation_count_gate(active).qualification
    assert qualified is not None
    reading = gen.MeasuredReading("main_subject", 2, 2, "two cups", ("cups",), ("en",))
    assert qualified.admits(answer.provenance, (reading,))
    for change in (
        {"scope": "whole_scene"},
        {"languages": ("fr",)},
        {"required": 3},
        {"observed": 3},
    ):
        assert not qualified.admits(answer.provenance, (replace(reading, **change),))
    for digest in ("variant_sha256", "manifest_sha256"):
        assert not qualified.admits(
            answer.provenance.model_copy(
                update={"openai_count": proof.model_copy(update={digest: "f" * 64})},
            ),
            (reading,),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["absent", "runtime", "swapped"])
async def test_qualification_refuses_foreign_trial_before_any_send(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    resolved, pictures, _ = fixture(tmp_path, False, bad_grant=problem)
    calls = offline_sdk(monkeypatch, resolved, False, 0)
    with pytest.raises(ValueError, match="exact standalone candidate grant"):
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["max_image_pixels", "max_image_bytes"])
async def test_openai_qualification_applies_the_candidate_limit_before_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    resolved, pictures, raw = fixture(tmp_path, False)
    raw["count_verification"]["generation"]["qualification"][limit] = 1
    limited = replace(resolved, settings=RuntimeSettings.model_validate(raw))
    calls = offline_sdk(monkeypatch, resolved, False, 0)
    with pytest.raises(ValueError, match="image"):
        await gen.run_generation(limited, pictures, concurrency=1, confirm_live=True)
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["consent", "grant", "owner", "revoked"])
async def test_ordinary_generation_refuses_unowned_or_ungranted_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    resolved, _, _ = fixture(tmp_path, False)
    calls = offline_sdk(monkeypatch, resolved, False, 0)
    _, _, request, source = await ordinary_request(resolved, consent=problem != "consent")
    with pytest.raises(VisualVerifierError):
        await verify(
            source,
            request,
            original="another job" if problem == "grant" else "two cups",
            owner="f" * 64 if problem == "owner" else None,
            is_active=lambda: problem != "revoked",
        )
    assert calls == []


@pytest.mark.asyncio
async def test_ordinary_count_revoked_after_debit_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, _, _ = fixture(tmp_path, False)
    calls = offline_sdk(monkeypatch, resolved, False, 0)
    _, _, request, source = await ordinary_request(resolved)
    active = True
    debits: list[str] = []
    dispatch = OpenAILedger.dispatch

    def revoke_after_debit(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        nonlocal active
        debit = dispatch(ledger, *args, **kwargs)
        debits.append(debit)
        active = False
        return debit

    monkeypatch.setattr(OpenAILedger, "dispatch", revoke_after_debit)
    with pytest.raises(VisualVerifierError):
        await verify(source, request, is_active=lambda: active)
    assert len(debits) == 1
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("seen", "expected"),
    [(1, "not_completed"), (3, "not_completed"), ("unknown", "needs_review")],
)
async def test_passing_report_cannot_attest_wrong_or_unknown_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: int | str, expected: str
) -> None:
    resolved, pictures, raw = fixture(tmp_path, False)
    calls = offline_sdk(monkeypatch, resolved, False, 4, final_seen=seen)
    report = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert report.summary.passed
    active = pin(resolved, raw, write_report(report, tmp_path / "runs/report.json"))
    ledger, candidate, request, source = await ordinary_request(active)
    answer = await verify(source, request)
    assert verdict(active, ledger, candidate, answer).status.value == expected
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_openai_report_refuses_foreign_and_stale_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, pictures, raw = fixture(tmp_path, False)
    offline_sdk(monkeypatch, resolved, False, 3)
    report = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert isinstance(report, oai.OpenAIGenerationReport)
    for path, value in (
        (("schema_version",), "generation-count-qualification/1"),
        (("flow",), "edit"),
        (("provider",), "claude"),
        (("route", "mode"), "edit"),
        (("route", "wire_api"), "chat_completions"),
        (("route", "revision"), "GEN_OBSERVATION_VERIFY_V05"),
        (("route", "model"), "changed-model"),
        (("route", "sdk"), "0.0.0"),
        (("route", "contract_sha256"), "b" * 64),
        (("rows", 0, "provenance", "openai_count", "wire_binding_sha256"), "d" * 64),
        (("rows", 0, "provenance", "openai_count", "candidate_receipt"), "d" * 64),
        (("rows", 0, "reply"), report.rows[0].reply + " "),
    ):
        data = report.model_dump(mode="json")
        target = data
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        if path[0] == "route":
            data["route_sha256"] = gen.identity_digest(data["route"])
        (tmp_path / "runs/report.json").write_text(json.dumps(data), encoding="utf-8")
        active = pin(resolved, raw, gen.identity_digest(data))
        with pytest.raises(ValueError):
            gen.verified_generation_route(active.settings, active.project_paths)
    data = report.model_dump(mode="json")
    (tmp_path / "runs/report.json").write_text(json.dumps(data), encoding="utf-8")
    active = pin(resolved, raw, gen.identity_digest(data))
    assert generation_count_gate(active).qualification is not None
    (tmp_path / pictures.cases[0].image).write_bytes(generation_candidate(color="blue").image.data)
    with pytest.raises(ValueError):
        gen.verified_generation_route(active.settings, active.project_paths)


@pytest.mark.asyncio
async def test_retried_generation_trial_cannot_qualify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, pictures, _ = fixture(tmp_path, True)
    calls = offline_sdk(monkeypatch, resolved, True, 1, failures=(429,))
    with pytest.raises(ExceptionGroup) as failure:
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert any("one settled attempt" in str(error) for error in failure.value.exceptions)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_generation_qualification_stops_on_replay_before_any_new_send(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, pictures, _ = fixture(tmp_path, False)
    calls = offline_sdk(monkeypatch, resolved, False, 3)
    with pytest.raises(ValueError, match="needs confirmation"):
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=False)
    assert not calls
    await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    with pytest.raises(ValueError, match="no reviewed capacity"):
        await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert len(calls) == 3


@pytest.mark.asyncio
async def test_retried_ordinary_reading_cannot_use_a_passing_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, pictures, raw = fixture(tmp_path, False)
    calls = offline_sdk(monkeypatch, resolved, False, 4, failures=(429,), failures_after=3)
    report = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert report.summary.passed
    active = pin(resolved, raw, write_report(report, tmp_path / "runs/report.json"))
    ledger, candidate, request, source = await ordinary_request(active)
    answer = await verify(source, request)
    assert answer.provenance.openai_count is None
    outcome = verdict(active, ledger, candidate, answer)
    assert outcome.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_failed_openai_measurement_cannot_attest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved, pictures, raw = fixture(tmp_path, False)
    offline_sdk(monkeypatch, resolved, False, 3, seen=3)
    report = await gen.run_generation(resolved, pictures, concurrency=1, confirm_live=True)
    assert not report.summary.passed and report.summary.false_attestations == 1
    active = pin(resolved, raw, write_report(report, tmp_path / "runs/report.json"))
    with pytest.raises(ValueError, match="failed, stale or misbound"):
        gen.verified_generation_route(active.settings, active.project_paths)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("max_image_bytes", 0),
        ("max_image_pixels", 0),
        ("min_cases", 0),
        ("max_false_attestations", -1),
        ("min_attested_positive_rate", 0.0),
        ("confidence", 1.0),
        ("set_sha256", "garbage"),
        ("report_sha256", "garbage"),
    ],
)
def test_openai_qualification_refuses_missing_or_invalid_limits(key: str, bad: object) -> None:
    raw = scoped_profile()
    settings = RuntimeSettings.model_validate(raw)
    assert gen.selection(settings).qualification.min_cases == 1
    profile = raw["count_verification"]["generation"]["qualification"]
    del profile[key]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)
    profile[key] = bad
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(raw)


@given(st.text(max_size=64).filter(lambda value: value != "offline"))
def test_openai_count_proof_refuses_another_owner(value: str) -> None:
    from image_correction.visual_verifier import OpenAIGenerationCountEvidence

    digest = "a" * 64
    names = OpenAIGenerationCountEvidence.model_fields.keys() - {"request_id", "projection"}
    proof = OpenAIGenerationCountEvidence.model_validate(
        dict.fromkeys(names, digest) | {"request_id": "offline"}
    )
    provenance = {
        "verifier_provider_id": "openai",
        "prompt_revision": "GEN_OBSERVATION_VERIFY_V06",
        "request_id": "offline",
        "candidate_sha256": digest,
        "original_prompt_sha256": digest,
        "prompt_sha256": digest,
    }
    assert proof.binds(SimpleNamespace(**provenance))  # type: ignore[arg-type]
    foreign = SimpleNamespace(**(provenance | {"request_id": value}))
    assert not proof.binds(foreign)  # type: ignore[arg-type]
