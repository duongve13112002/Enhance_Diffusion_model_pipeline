"""Offline OpenAI edit COUNT using real codecs, ledger and both SDK wire adapters."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event, local
from typing import Any, BinaryIO
from weakref import ref

import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import config, count_qualification, gpu_preflight
from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import CandidateCoordinator, CandidateExecutionContext
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.correction_production import _count_route_reader
from image_correction.count_qualification import (
    CountQualificationError,
    CountQualificationReport,
    _trial_request,
    openai_edit_count_trial,
    route_identity,
    run_qualification,
    set_digest,
    trial_request,
    verified_route,
)
from image_correction.count_route_reading import (
    COUNT_ROUTE_CALL_FAILED,
    COUNT_ROUTE_OPENAI_BUDGET_REFUSED,
    COUNT_ROUTE_ROW_UNMEASURED,
    CountRouteRow,
)
from image_correction.editor_contracts import EditorResult, ImageRole
from image_correction.generation_pipeline_runtime import generation_count_gate
from image_correction.language_fields import CountReading
from image_correction.openai_count_route import (
    OpenAICountRouteReader,
    OpenAICountVerifier,
    count_media_receipts,
)
from image_correction.openai_vlm_ledger import CallsExhaustedError, OpenAILedger, maximum_cost
from image_correction.openai_vlm_settings import (
    COUNT_STAGE,
    CountTrialGrant,
    JobGrant,
    OpenAIVlmSettings,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from image_correction.profile_overlay import merge_overlay
from image_correction.visual_verifier import (
    VisualVerificationRequest,
    VisualVerifierError,
    generation_prompt_sha256,
)
from scripts import count_verifier_qualification as cli
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_claude_count_attestation as claude_attestation
from tests.unit.count_qualification_doubles import cups_case, with_english_request
from tests.unit.test_automatic_coordinator import automatic_settings
from tests.unit.test_automatic_mode import disposition
from tests.unit.test_candidate_coordinator import _with_job, job_store, queue_candidate, route
from tests.unit.test_claude_count_attestation import (
    JOB_PROMPT,
    SOURCE_PNG,
    assert_passed,
    decodable,
    png,
)
from tests.unit.test_correction_pipeline import image_payload
from tests.unit.test_count_attestation import SERVICE, assert_g17, count_plan, counted_result
from tests.unit.test_count_qualification import LENIENT, bind, registered
from tests.unit.test_openai_visual_verifier import (  # noqa: F401  (credential_double is a fixture)
    ROOT,
    _sample,
    credential_double,
    raw_profile,
    requests,
)
from tests.unit.test_openai_vlm import mock_sdk

pytestmark = pytest.mark.usefixtures("no_network", "credential_double")
ORIGINAL = generation_prompt_sha256("Keep the background and edit the set of cups.")
JOB = "offline-edit-count-job"
stored_source = claude_attestation.stored_source


def count_profile(*, chat: bool = False, cap: int = 4, retries: int = 1) -> dict[str, Any]:
    raw = raw_profile(edit=False, generate=False, chat=chat)
    raw["count_verification"].update(
        route="openai", use="qualify_only", qualification=LENIENT | {"set_sha256": "a" * 64}
    )
    raw["vlm_role_backends"]["count"] = "picture"
    block = raw["openai_vlm"]
    block["max_retries"] = retries
    window = block["window"]
    window["role_limits"]["count"] = cap
    window["max_calls_per_job"] = sum(window["role_limits"].values()) * (1 + retries)
    return raw


def resolved(
    root: Path,
    raw: dict[str, Any],
    jobs: dict[str, list[dict[str, Any]]],
    *,
    linked: bool = False,
) -> ResolvedRuntimeSettings:
    block = OpenAIVlmSettings.model_validate(raw["openai_vlm"])
    keys = [{"mode": "edit", "original_sha256": digest} for digest in jobs]
    generation = {"mode": "generate", "original_sha256": "b" * 64}
    grants = [
        dict(
            key,
            parent=generation if linked else None,
            roles=[entry["role"] for entry in transfers],
            transfers=transfers,
        )
        for key, transfers in zip(keys, jobs.values(), strict=True)
    ]
    if "concept_select" in block.window.role_limits:
        keys.append(generation)
        grants.append(dict(generation, parent=None, roles=["concept_select"], transfers=[]))
    manifest = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {"variants": [block.grant_sha256], "grants": grants},
        "jobs": keys,
    }
    data = json.dumps(manifest).encode()
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    shutil.copytree(ROOT / "prompts" / "vlm", root / "prompts" / "vlm", dirs_exist_ok=True)
    raw["openai_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )


def count_row(*, total: int = 3) -> CountRouteRow:
    return CountRouteRow(
        "approved-count",
        "total",
        f"{total} cups",
        "cups",
        languages=("en",),
        reading=CountReading("total", total, None, "single", True, "cups"),
    )


def count_request() -> VisualVerificationRequest:
    edit, _ = requests()
    row = count_row()
    return trial_request(
        request_id="single-count",
        trial_kind=row.kind,
        claim=row.text,
        entity=row.entity,
        source_total=0,
        source=edit.source,
        candidate=edit.candidate,
        provider_id="local",
        model_id=edit.planner_model_id,
        reading=row.reading,
        allow_cloud=True,
    )


def grant(
    request: VisualVerificationRequest,
    *,
    runtime_candidate: bool = False,
    trial: CountTrialGrant | None = None,
) -> list[dict[str, Any]]:
    source, candidate = count_media_receipts(request)
    return [
        {
            "role": COUNT_STAGE,
            "receipts": [source, {"runtime": "candidate"} if runtime_candidate else candidate],
            **({"count_trial": trial.model_dump(mode="json")} if trial is not None else {}),
        }
    ]


def answer(chat: bool, *, total: int = 3) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def reply(body: dict[str, Any]) -> dict[str, Any]:
        schema = (
            body["response_format"]["json_schema"]["schema"]
            if chat
            else body["text"]["format"]["schema"]
        )
        payload = {}
        for key, item in schema["properties"].items():
            fields = item["properties"]
            if "counted" in fields:
                requirement = fields["requirement"]
                row = {
                    "requirement": (
                        requirement["const"] if "const" in requirement else requirement["enum"][0]
                    ),
                    "evidence": "The candidate shows the cups.",
                    "counted": total,
                    "count_status": "counted one by one",
                }
                if "source_counted" in fields:
                    row.update(source_counted=2, source_count_status="counted one by one")
                payload[key] = row
            else:
                payload[key] = {
                    "evidence": "The background is stable.",
                    "answer": fields["answer"]["enum"][0],
                }
        return _sample(chat, json.dumps(payload))

    return reply


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("runtime_candidate", [False, True])
def test_edit_count_binds_parent_prompt_and_actual_media_on_both_wires(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool, runtime_candidate: bool
) -> None:
    request = count_request()
    profile = resolved(
        tmp_path,
        count_profile(chat=chat),
        {
            ORIGINAL: grant(request, runtime_candidate=runtime_candidate),
        },
    )
    calls = mock_sdk(monkeypatch, [answer(chat)], chat=chat)
    report = asyncio.run(
        OpenAICountVerifier(profile).verify_for_job(
            request,
            job_id=JOB,
            original_sha256=ORIGINAL,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
        )
    )
    proof = report.openai_count
    assert proof is not None
    assert proof.original_sha256 == ORIGINAL
    assert (proof.source_receipt, proof.candidate_receipt) == count_media_receipts(request)
    assert report.payload.checks[0].status is RequirementStatus.SATISFIED
    assert len(calls) == 1
    parts = (calls[0]["messages"] if chat else calls[0]["input"])[-1]["content"]
    assert request.original_prompt not in parts[0]["text"]
    assert "count: cups" in parts[0]["text"]
    assert len([part for part in parts if part["type"] in {"image_url", "input_image"}]) == 2


@pytest.mark.parametrize("kind", ["wrong-original", "ordinary-grant", "swapped-media", "cancelled"])
def test_edit_count_refuses_foreign_grants_or_inactive_owner_before_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    request = count_request()
    raw = count_profile()
    transfers = grant(request)
    jobs = {ORIGINAL: transfers}
    if kind == "swapped-media":
        transfers[0]["receipts"].reverse()
    if kind == "ordinary-grant":
        raw["verification"].update(provider_id="openai", model_id="gpt-6-luna")
        raw["vlm_role_backends"]["edit_verifier"] = "picture"
        raw["openai_vlm"]["edit_verifier"] = {"reference_media": "source_candidate_only"}
        raw["openai_vlm"]["window"]["role_limits"]["edit_verifier"] = raw["execution"][
            "max_edit_rounds"
        ]
        raw["openai_vlm"]["window"]["max_calls_per_job"] += 2 * raw["execution"]["max_edit_rounds"]
        transfers[0]["role"] = "edit_verifier"
        jobs["a" * 64] = grant(request)
    profile = resolved(tmp_path, raw, jobs)
    calls = mock_sdk(monkeypatch, [])
    result = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256="f" * 64 if kind == "wrong-original" else ORIGINAL,
            is_active=lambda: kind != "cancelled",
        )
    )
    assert result.refusal == COUNT_ROUTE_CALL_FAILED
    assert not result.readings and not calls


@pytest.mark.parametrize("chat", [False, True])
def test_count_transport_compares_runtime_candidate_with_independent_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    request = count_request()
    profile = resolved(
        tmp_path, count_profile(chat=chat), {ORIGINAL: grant(request, runtime_candidate=True)}
    )
    other = image_payload("replaced-candidate", ImageRole.CANDIDATE, png(90, (4, 3)))
    assert other.descriptor.sha256 not in (
        request.source.descriptor.sha256,
        request.candidate.descriptor.sha256,
    )
    swapped = request.model_copy(update={"candidate": other})
    calls = mock_sdk(monkeypatch, [answer(chat)], chat=chat)
    with pytest.raises(VisualVerifierError):
        asyncio.run(
            OpenAICountVerifier(profile).verify_for_job(
                swapped,
                job_id=JOB,
                original_sha256=ORIGINAL,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
            )
        )
    assert not calls

    result = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=other,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
        )
    )
    assert result.refusal == COUNT_ROUTE_ROW_UNMEASURED
    assert not calls


@pytest.mark.parametrize("chat", [False, True])
@pytest.mark.parametrize("runtime_candidate", [False, True])
@pytest.mark.parametrize("cancel_on_ordinal", [0, 1])
def test_count_cancellation_inside_admission_leaves_no_new_debit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat: bool,
    runtime_candidate: bool,
    cancel_on_ordinal: int,
) -> None:
    request = count_request()
    profile = resolved(
        tmp_path,
        count_profile(chat=chat, retries=1),
        {ORIGINAL: grant(request, runtime_candidate=runtime_candidate)},
    )
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(COUNT_STAGE, "edit")
    )
    before = ledger.capacity()
    calls = mock_sdk(monkeypatch, [429, answer(chat)], chat=chat)
    cancelled = Event()
    scope = local()
    real_dispatch = OpenAILedger.dispatch
    real_transaction = OpenAILedger._transaction

    def dispatch(self: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        scope.attempt = args[7]
        try:
            return real_dispatch(self, *args, **kwargs)
        finally:
            scope.attempt = None

    @contextmanager
    def transaction(self: OpenAILedger, **kwargs: Any):
        with real_transaction(self, **kwargs) as db:
            attempt = getattr(scope, "attempt", None)
            if attempt is not None and attempt.ordinal == cancel_on_ordinal:
                cancelled.set()
            yield db

    def active() -> bool:
        assert getattr(scope, "attempt", None) is None
        return not cancelled.is_set()

    monkeypatch.setattr(OpenAILedger, "dispatch", dispatch)
    monkeypatch.setattr(OpenAILedger, "_transaction", transaction)
    readings = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
            is_active=active,
            dispatch_is_active=lambda: not cancelled.is_set(),
        )
    )
    assert (
        cancelled.is_set() and not readings.readings and readings.refusal == COUNT_ROUTE_CALL_FAILED
    )
    assert len(calls) == ledger.reservations(JOB) == cancel_on_ordinal
    after = ledger.capacity()
    assert before.remaining_calls - after.remaining_calls == cancel_on_ordinal
    quote = maximum_cost(settings, settings.max_output_tokens)
    assert before.remaining_usd - after.remaining_usd == quote * cancel_on_ordinal


def test_count_dollar_preflight_preserves_budget_refusal_and_balance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request()
    raw = count_profile(retries=0)
    raw["openai_vlm"]["window"]["max_window_usd"] = 0.00001
    profile = resolved(tmp_path, raw, {ORIGINAL: grant(request)})
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(COUNT_STAGE, "edit")
    )
    before = ledger.capacity()
    assert before.remaining_calls > 0
    assert before.remaining_usd < maximum_cost(settings, settings.max_output_tokens)
    calls = mock_sdk(monkeypatch, [])
    readings = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
        )
    )
    assert not readings.readings and not calls
    assert readings.refusal == COUNT_ROUTE_OPENAI_BUDGET_REFUSED
    assert ledger.capacity() == before and ledger.reservations(JOB) == 0


def test_whole_batch_parent_capacity_refuses_before_first_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request()
    profile = resolved(tmp_path, count_profile(cap=1), {ORIGINAL: grant(request)})
    calls = mock_sdk(monkeypatch, [answer(False)])
    result = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(), replace(count_row(total=4), requirement_id="another-count")),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
        )
    )
    assert not result.readings and not calls
    assert result.refusal == COUNT_ROUTE_OPENAI_BUDGET_REFUSED


@pytest.mark.parametrize("cap,underfunded", [(1, False), (2, True), (2, False)])
def test_linked_count_role_and_parent_attempt_capacity_at_load(
    tmp_path: Path, cap: int, underfunded: bool
) -> None:
    raw = count_profile(cap=cap)
    jobs = {original: grant(count_request()) for original in (ORIGINAL, "e" * 64)}
    if underfunded:
        raw["openai_vlm"]["window"]["max_calls_per_job"] -= 1
        with pytest.raises(ValidationError, match="cover combined role allowances and retries"):
            resolved(tmp_path, raw, jobs, linked=True)
        return
    profile = resolved(tmp_path, raw, jobs, linked=True)
    block = profile.settings.openai_vlm
    assert block is not None
    if cap < len(jobs):
        with pytest.raises(ValueError, match="cannot cover its linked job grants"):
            block.registered(profile.project_paths)
    else:
        registered_jobs = block.registered(profile.project_paths)
        assert all(registered_jobs["edit", original].parent is not None for original in jobs)


def qualified_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    additional_grants: dict[str, list[dict[str, Any]]] | None = None,
    extra_replies: list[Any] | None = None,
    pictures: int = 1,
    swap_trial_media: bool = False,
    broken_first_reply: bool = False,
    short_window: bool = False,
) -> tuple[ResolvedRuntimeSettings, CountQualificationReport | None, list[dict[str, Any]]]:
    count_set, _ = registered(tmp_path, [cups_case(index) for index in range(pictures)])
    raw = count_profile()
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    window = raw["openai_vlm"]["window"]
    if short_window:
        window["max_window_calls"] = window["max_calls_per_job"]
    paths = ProjectPaths(tmp_path)
    cases = {case.case_id: case for case in count_set.cases}
    trials = count_set.trials()
    requests_by_trial = [
        _trial_request(
            trial,
            case=cases[trial.case_id],
            project_paths=paths,
            reader=("openai", "gpt-6-luna"),
            allow_cloud=True,
            max_pixels=4096,
            max_bytes=4096,
        )
        for trial in trials
    ]
    grants = {}
    for req in requests_by_trial:
        trial_grant = openai_edit_count_trial(
            set_digest(count_set), req.request_id, req.original_prompt
        )
        grants[trial_grant.registration_sha256] = grant(req, trial=trial_grant)
    if swap_trial_media:
        selected = list(grants.values())
        same_claim = selected[len(selected) // 2]
        selected[0][0]["receipts"], same_claim[0]["receipts"] = (
            same_claim[0]["receipts"],
            selected[0][0]["receipts"],
        )
    grants.update(additional_grants or {})
    profile = resolved(tmp_path, raw, grants)
    replies = [answer(False) for _ in trials] + (extra_replies or [])
    if broken_first_reply:
        replies[0] = 400
    calls = mock_sdk(monkeypatch, replies)
    reader = OpenAICountVerifier(profile)
    assert _count_route_reader(profile) is None
    measure = run_qualification(
        profile.settings,
        paths,
        count_set,
        reader,
        concurrency=1,
        preflight=reader.preflight_qualification,
    )
    if swap_trial_media or short_window:
        with pytest.raises(CountQualificationError, match="preflight refused") as refused:
            asyncio.run(measure)
        if short_window:
            assert isinstance(refused.value.__cause__, CallsExhaustedError)
        assert not calls
        return profile, None, calls
    if broken_first_reply:
        with pytest.raises(CountQualificationError, match="did not produce a bound reply"):
            asyncio.run(measure)
        assert len(calls) == 1
        return profile, None, calls
    report = asyncio.run(measure)
    assert report.passed and len(calls) == len(trials), [
        (row.outcome, row.error_code, row.status) for row in report.rows
    ]
    assert all(row.openai_count is not None for row in report.rows)
    return profile, report, calls


def test_repeated_claims_have_independent_exact_trial_grants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, report, calls = qualified_report(tmp_path, monkeypatch, pictures=2)
    assert report is not None
    proofs = [row.openai_count for row in report.rows if row.claim == "3 cups"]
    first, second = proofs
    assert first is not None and second is not None
    assert first.claim_sha256 == second.claim_sha256 == generation_prompt_sha256("3 cups")
    assert first.trial_registration_sha256 != second.trial_registration_sha256
    assert first.original_sha256 is None and second.original_sha256 is None
    assert first.source_receipt != second.source_receipt
    assert first.candidate_receipt != second.candidate_receipt
    assert len(calls) == 10
    attesting = bind(profile.settings, tmp_path, report)
    assert verified_route(attesting, profile.project_paths).route_kind == "openai"


def test_repeated_claims_cannot_exchange_trial_grant_media(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, report, _ = qualified_report(tmp_path, monkeypatch, pictures=2, swap_trial_media=True)
    assert report is None


def test_qualification_invalid_reply_stops_the_remaining_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, report, _ = qualified_report(tmp_path, monkeypatch, broken_first_reply=True)
    assert report is None


def test_openai_qualification_refuses_the_entire_batch_when_shared_window_is_short(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, report, calls = qualified_report(tmp_path, monkeypatch, pictures=2, short_window=True)
    settings = profile.settings.openai_vlm
    assert settings is not None
    ledger = OpenAILedger(
        profile.project_paths, settings, stage=registered_stage(COUNT_STAGE, "edit")
    )
    assert report is None and not calls
    assert ledger.capacity().remaining_calls == settings.window.max_window_calls


@pytest.mark.parametrize("concurrency", [1, 3])
def test_openai_qualification_preflight_holds_one_request_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, concurrency: int
) -> None:
    count_set, _ = registered(tmp_path, [cups_case(0), cups_case(1)])
    raw = count_profile()
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    profile = resolved(tmp_path, raw, {ORIGINAL: grant(count_request())})
    build = count_qualification._trial_request
    collected = []

    def track(*args: Any, **kwargs: Any) -> VisualVerificationRequest:
        request = build(*args, **kwargs)
        collected.append(ref(request))
        return request

    def preflight(requests: Any) -> None:
        for request in requests:
            assert sum(handle() is not None for handle in collected) <= 2
            assert collected[-1]() is request
        assert len(collected) == len(count_set.trials())
        raise CountQualificationError("stop the offline memory probe")

    monkeypatch.setattr(count_qualification, "_trial_request", track)
    calls = mock_sdk(monkeypatch, [])
    with pytest.raises(CountQualificationError, match="stop the offline memory probe"):
        asyncio.run(
            run_qualification(
                profile.settings,
                profile.project_paths,
                count_set,
                OpenAICountVerifier(profile),
                concurrency=concurrency,
                preflight=preflight,
            )
        )
    assert not calls


@pytest.mark.parametrize("limit_kind", ["image", "pair"])
def test_openai_qualification_applies_provider_file_limits_before_later_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit_kind: str
) -> None:
    count_set, _ = registered(tmp_path, [cups_case(0), cups_case(1)])
    first = count_set.cases[0]
    source = tmp_path / first.source_image
    candidate = tmp_path / first.candidate_image
    source_size, candidate_size = source.stat().st_size, candidate.stat().st_size
    raw = count_profile()
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    vision = raw["openai_vlm"]["capability"]["vision"]
    expected = [(source.name, source_size)]
    if limit_kind == "image":
        vision["max_image_bytes"] = source_size - 1
    else:
        vision["max_image_bytes"] = max(source_size, candidate_size)
        vision["max_total_bytes"] = source_size + candidate_size - 1
        expected = [(source.name, vision["max_image_bytes"] + 1), (candidate.name, candidate_size)]
    vision["image_transfer"]["max_transfer_bytes"] = vision["max_image_bytes"]
    profile = resolved(tmp_path, raw, {ORIGINAL: grant(count_request())})
    checked: list[tuple[str, int]] = []
    read = count_qualification.read_at_most

    def track(handle: BinaryIO, limit: int) -> bytes:
        checked.append((Path(handle.name).name, limit))
        return read(handle, limit)

    monkeypatch.setattr(count_qualification, "read_at_most", track)
    verifier = OpenAICountVerifier(profile)
    calls = mock_sdk(monkeypatch, [])
    with pytest.raises(CountQualificationError, match="exceeds the byte bound"):
        asyncio.run(
            run_qualification(
                profile.settings,
                profile.project_paths,
                count_set,
                verifier,
                concurrency=2,
                preflight=verifier.preflight_qualification,
            )
        )
    assert checked == expected
    assert not calls


def test_production_edit_cannot_borrow_a_trial_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request().model_copy(update={"request_id": "one.0"})
    trial = openai_edit_count_trial("a" * 64, request.request_id, request.original_prompt)
    profile = resolved(
        tmp_path,
        count_profile(),
        {trial.registration_sha256: grant(request, trial=trial)},
    )
    calls = mock_sdk(monkeypatch, [])
    with pytest.raises(VisualVerifierError):
        asyncio.run(
            OpenAICountVerifier(profile).verify_for_job(
                request,
                job_id=JOB,
                original_sha256=trial.registration_sha256,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
            )
        )
    assert not calls


def test_edit_count_does_not_send_after_the_job_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request()
    profile = resolved(tmp_path, count_profile(), {ORIGINAL: grant(request)})
    calls = mock_sdk(monkeypatch, [])
    with pytest.raises(VisualVerifierError):
        asyncio.run(
            OpenAICountVerifier(profile).verify_for_job(
                request,
                job_id=JOB,
                original_sha256=ORIGINAL,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
                deadline_monotonic=0.0,
            )
        )
    assert not calls


def test_selected_openai_edit_count_does_not_bind_generation(
    tmp_path: Path,
) -> None:
    request = count_request()
    profile = resolved(tmp_path, count_profile(), {ORIGINAL: grant(request)})
    gate = generation_count_gate(profile)
    assert gate.route == "none"
    assert gate.qualification is None


def test_openai_edit_count_verifies_qualification_and_refuses_an_invalid_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile, report, _ = qualified_report(tmp_path, monkeypatch)
    assert report is not None
    paths = profile.project_paths
    attesting = bind(profile.settings, tmp_path, report)
    qualified = verified_route(attesting, paths)
    assert qualified.route_kind == "openai" and qualified.flow == "edit"
    assert isinstance(
        _count_route_reader(replace(profile, settings=attesting)), OpenAICountRouteReader
    )
    tampered = report.model_dump(mode="json")
    tampered["rows"][0]["openai_count"]["source_receipt"] = "0" * 64
    rebound = bind(attesting, tmp_path, CountQualificationReport.model_validate(tampered))
    with pytest.raises(CountQualificationError, match="foreign trial receipt"):
        verified_route(rebound, paths)


@pytest.mark.parametrize(
    "alter", [None, "original_sha256", "variant_sha256", "candidate_receipt", "retained_payload"]
)
def test_coordinator_accepts_only_its_qualified_reading_and_records_the_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stored_source: dict[str, Any],
    alter: str | None,
) -> None:
    reading = CountReading("total", 2, None, "single", False, "apples")
    result = decodable(counted_result("j", model_reading=reading))
    candidate = result.final_candidate
    assert candidate is not None
    production_request = trial_request(
        request_id="source-binding",
        trial_kind="total",
        claim="2 apples",
        entity="apples",
        source_total=0,
        source=image_payload("source-image", ImageRole.SOURCE, SOURCE_PNG),
        candidate=candidate,
        provider_id="local",
        model_id="qwen-model",
        reading=reading,
        allow_cloud=True,
    )
    profile, report, calls = qualified_report(
        tmp_path,
        monkeypatch,
        additional_grants={
            generation_prompt_sha256(JOB_PROMPT): grant(production_request, runtime_candidate=True)
        },
        extra_replies=[answer(False, total=2)],
    )
    assert report is not None
    profile = replace(profile, settings=bind(profile.settings, tmp_path, report))
    qualification = verified_route(profile.settings, profile.project_paths)
    reader = _count_route_reader(profile)
    assert isinstance(reader, OpenAICountRouteReader)
    if alter == "retained_payload":
        editor, technical = result.editor_result, result.technical_report
        assert editor is not None and editor.provenance is not None and technical is not None
        foreign = image_payload("foreign-count-candidate", ImageRole.CANDIDATE, png(90, (4, 3)))
        assert foreign.descriptor.sha256 not in (
            production_request.source.descriptor.sha256,
            candidate.descriptor.sha256,
        )
        swapped_editor = EditorResult.model_validate(
            {name: getattr(editor, name) for name in EditorResult.model_fields}
            | {
                "candidate": foreign,
                "provenance": editor.provenance.model_copy(
                    update={
                        "raw_candidate_image_id": foreign.descriptor.image_id,
                        "raw_candidate_sha256": foreign.descriptor.sha256,
                        "raw_candidate_byte_count": foreign.descriptor.byte_count,
                    }
                ),
            }
        )
        result = CorrectionPipelineResult.model_validate(
            {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
            | {
                "editor_result": swapped_editor,
                "technical_report": technical.model_copy(
                    update={"candidate_sha256": foreign.descriptor.sha256}
                ),
            }
        )

        async def fail_if_read_called(**_kwargs: Any) -> None:
            pytest.fail("the shared coordinator dispatched an unowned COUNT candidate")

        monkeypatch.setattr(reader, "read", fail_if_read_called)
    elif alter is not None:
        read = reader.read

        async def altered_read(**kwargs: Any) -> Any:
            outcome = await read(**kwargs)
            (item,) = outcome.readings
            proof = item.report.openai_count
            assert proof is not None
            changed = item.report.model_copy(
                update={"openai_count": proof.model_copy(update={alter: "0" * 64})}
            )
            return replace(outcome, readings=(replace(item, report=changed),))

        monkeypatch.setattr(reader, "read", altered_read)

    request = with_english_request(
        {"reviewed_plan": {"plan": count_plan()}}, ("en",), readings={"q1": reading}
    )
    store = job_store(tmp_path)
    job = queue_candidate(
        store,
        JOB,
        SERVICE,
        authorization_payload=lambda service: json.dumps(
            {"service": service, "support_request": request}
        ).encode(),
        candidate_review_mode="automatic",
    )

    def execute(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        return _with_job(result, context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, execute, lambda: None),),
        settings=replace(
            automatic_settings(SERVICE),
            automatic_count_pass="count_verified",
            count_qualification=qualification,
            count_route="openai",
        ),
        count_reader=reader,
    )
    final = asyncio.run(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))
    assert len(calls) == len(report.rows) + (alter != "retained_payload")
    assert bool(stored_source["jobs"]) == (alter != "retained_payload")
    if alter is None:
        assert_passed(store, final)
        proof = disposition(store, final.job_id)["count_verification"]
        assert proof["report_sha256"] == qualification.report_sha256
        assert proof["rows"][0]["original_sha256"] == generation_prompt_sha256(JOB_PROMPT)
    else:
        assert_g17(store, final)
        assert "count_verification" not in disposition(store, final.job_id)


def test_approved_retry_is_charged_but_cancellation_prevents_a_second_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request()
    profile = resolved(tmp_path, count_profile(), {ORIGINAL: grant(request)})
    active = True

    def cancel_at_first_send(_body: dict[str, Any]) -> int:
        nonlocal active
        active = False
        return 429

    calls = mock_sdk(monkeypatch, [cancel_at_first_send, answer(False)])
    result = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
            is_active=lambda: active,
        )
    )
    assert result.refusal == COUNT_ROUTE_CALL_FAILED and len(calls) == 1
    block = profile.settings.openai_vlm
    assert block is not None
    ledger = OpenAILedger(profile.project_paths, block, stage=registered_stage(COUNT_STAGE, "edit"))
    assert ledger.reservations(JOB) == 1


@pytest.mark.parametrize("retries, expected", [(0, 1), (1, 2)])
def test_configured_attempt_allowance_controls_rate_limit_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retries: int, expected: int
) -> None:
    request = count_request()
    profile = resolved(tmp_path, count_profile(retries=retries), {ORIGINAL: grant(request)})
    calls = mock_sdk(monkeypatch, [429, answer(False)])
    result = asyncio.run(
        OpenAICountRouteReader(profile).read(
            job_id=JOB,
            service_id="editor",
            rows=(count_row(),),
            source=request.source,
            candidate=request.candidate,
            expected_candidate_sha256=request.candidate.descriptor.sha256,
            planner_provider_id="local",
            planner_model_id=request.planner_model_id,
            allow_cloud=True,
            original_prompt_sha256=ORIGINAL,
        )
    )
    assert len(calls) == expected
    assert (result.refusal is None) == (retries == 1)
    block = profile.settings.openai_vlm
    assert block is not None
    ledger = OpenAILedger(profile.project_paths, block, stage=registered_stage(COUNT_STAGE, "edit"))
    assert ledger.reservations(JOB) == expected


def test_independent_edit_count_transports_overlap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = count_request()
    other = generation_prompt_sha256("Another approved edit.")
    profile = resolved(tmp_path, count_profile(), {ORIGINAL: grant(request), other: grant(request)})
    calls = mock_sdk(monkeypatch, [answer(False), answer(False)])
    send = httpx2.AsyncHTTPTransport.handle_async_request
    active = 0
    both_entered = asyncio.Event()

    async def overlapping(
        transport: httpx2.AsyncHTTPTransport, outgoing: httpx2.Request
    ) -> httpx2.Response:
        nonlocal active
        active += 1
        if active == 2:
            both_entered.set()
        await asyncio.wait_for(both_entered.wait(), timeout=5.0)
        try:
            return await send(transport, outgoing)
        finally:
            active -= 1

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", overlapping)
    verifier = OpenAICountVerifier(profile)

    async def both() -> None:
        reports = await asyncio.gather(
            verifier.verify_for_job(
                request,
                job_id=JOB,
                original_sha256=ORIGINAL,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
            ),
            verifier.verify_for_job(
                request,
                job_id="offline-other-job",
                original_sha256=other,
                expected_candidate_sha256=request.candidate.descriptor.sha256,
            ),
        )
        assert reports[0].openai_count is not None and reports[1].openai_count is not None
        assert reports[0].openai_count.original_sha256 == ORIGINAL
        assert reports[1].openai_count.original_sha256 == other

    asyncio.run(both())
    assert both_entered.is_set() and len(calls) == 2


def test_cli_confirms_qualifies_and_refuses_previously_reserved_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    count_set, _ = registered(tmp_path, [cups_case(1)])
    raw = count_profile()
    raw["count_verification"]["qualification"]["set_sha256"] = set_digest(count_set)
    paths = ProjectPaths(tmp_path)
    jobs = {}
    for trial in count_set.trials():
        request = _trial_request(
            trial,
            case=count_set.cases[0],
            project_paths=paths,
            reader=("openai", "gpt-6-luna"),
            allow_cloud=True,
            max_pixels=4096,
            max_bytes=4096,
        )
        trial_grant = openai_edit_count_trial(
            set_digest(count_set), request.request_id, request.original_prompt
        )
        jobs[trial_grant.registration_sha256] = grant(request, trial=trial_grant)
    profile = resolved(tmp_path, raw, jobs)
    set_path = "configs/offline-openai-edit-count-set.json"
    (tmp_path / set_path).write_text(count_set.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(config, "load_runtime_settings", lambda *_: profile)
    monkeypatch.setattr(gpu_preflight, "enforce_preflight", lambda *_: None)
    monkeypatch.setattr(gpu_preflight, "runtime_gpu_ids", lambda *_: ())
    calls = mock_sdk(monkeypatch, [answer(False) for _ in jobs])
    arguments = [
        "--project-root",
        str(tmp_path),
        "run",
        "--config",
        "configs/offline.yaml",
        "--preflight-profile",
        "configs/offline-preflight.yaml",
        "--route",
        "openai",
        "--set",
        set_path,
        "--concurrency",
        "1",
    ]
    assert cli.main([*arguments, "--output", "runs/refused.json"]) == 2
    assert not calls
    assert cli.main([*arguments, "--output", "runs/pass.json", "--confirm-live"]) == 0
    assert len(calls) == len(jobs)
    assert cli.main([*arguments, "--output", "runs/refused.json", "--confirm-live"]) == 2
    assert len(calls) == len(jobs)
    assert not (tmp_path / "runs/refused.json").exists()


@pytest.mark.parametrize("invalid", ["backend", "listing", "metadata", "grant", "source", "gen"])
def test_openai_count_profile_overrides_and_refusals(invalid: str) -> None:
    raw = count_profile()
    raw["openai_vlm"]["timeout_seconds"] = 5.0
    settings = RuntimeSettings.model_validate(raw)
    visual = route_identity(settings)["openai"]["visual"]
    assert visual["timeout_seconds"] == 5.0
    assert visual["max_images"] == 2
    if invalid == "backend":
        raw["vlm_role_backends"].pop("count")
    elif invalid == "listing":
        raw["verification"]["attesting_providers"] = ["local"]
    elif invalid == "metadata":
        raw["openai_vlm"]["require_metadata"] = False
    elif invalid == "grant":
        raw["openai_vlm"]["window"]["role_limits"].pop("count")
    elif invalid == "source":
        raw["count_verification"]["relative_count"] = {
            "method": "cross_check",
            "source_counter": "openai",
        }
    else:
        raw["count_verification"]["generation"] = {
            "route": "openai",
            "use": "qualify_only",
            "qualification": raw["count_verification"]["qualification"],
            "projection": None,
            "inline_qualification": None,
        }
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_documented_inactive_openai_count_overlay_has_combined_retry_capacity() -> None:
    base = load_profile_yaml((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    directory = ROOT / "configs/overlays"
    merge_overlay(
        base, load_profile_yaml((directory / "openai-vlm.example.yaml").read_text(encoding="utf-8"))
    )
    vision = (directory / "openai-vlm-vision.example.yaml").read_text(encoding="utf-8")
    merge_overlay(base, load_profile_yaml(vision))
    addition = vision.split("# count_verification:\n", 1)[1].split("\nrequirement_planner:", 1)[0]
    merge_overlay(
        base,
        load_profile_yaml(
            "count_verification:\n" + "\n".join(line[2:] for line in addition.splitlines())
        ),
    )
    settings = RuntimeSettings.model_validate(base)
    block = settings.openai_vlm
    assert block is not None
    total = sum(block.window.role_limits.values()) * (1 + block.max_retries)
    assert block.window.max_calls_per_job == total
    base["openai_vlm"]["window"]["max_calls_per_job"] = total - 1
    with pytest.raises(ValidationError, match="cover combined role allowances and retries"):
        RuntimeSettings.model_validate(base)


@given(st.sampled_from(("source", "candidate", "reference")), st.integers(min_value=0, max_value=1))
def test_edit_count_allows_only_a_runtime_candidate_in_position_two(
    slot: str, position: int
) -> None:
    receipts: list[Any] = ["a" * 64, "b" * 64]
    receipts[position] = {"runtime": slot}
    grant_data = {
        "mode": "edit",
        "original_sha256": ORIGINAL,
        "parent": {"mode": "generate", "original_sha256": "c" * 64},
        "roles": [COUNT_STAGE],
        "transfers": [{"role": COUNT_STAGE, "receipts": receipts}],
    }
    if slot == "candidate" and position == 1:
        address = JobGrant.model_validate(grant_data).receipts(COUNT_STAGE)[1]
        assert getattr(address, "runtime", None) == slot
    else:
        with pytest.raises(ValidationError):
            JobGrant.model_validate(grant_data)
    with pytest.raises(ValueError):
        registered_stage(COUNT_STAGE, "generate")
