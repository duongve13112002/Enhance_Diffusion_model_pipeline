"""The real reader composition, SDK request build and ledger with offline transport."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx2
import pytest
from pydantic import ValidationError

import image_correction
from image_correction import auto_reference_negation_judge as edit
from image_correction import generation_untrusted_keywords as generation
from image_correction import openai_reader_provider, openai_vlm_provider
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.generation_pipeline import GenerationSubmission
from image_correction.generation_pipeline_runtime import ProductionGenerationStages
from image_correction.image_generation import normalize_generation
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.model_text_contract import UserTextField
from image_correction.model_text_reader import (
    ModelTextReader,
    ModelTextReadingError,
    bound_model_text_job,
    current_model_text_session,
    read_model_text_async,
)
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_settings import OpenAIVlmSettings, registered_stage
from image_correction.paths import ProjectPaths
from image_correction.reader_judges import (
    ReaderIdentity,
    ReaderJob,
    bound_reader_job,
    bound_reader_request_policy,
    reader_judge,
)
from image_correction.requirement_runtime import configured_model_text_reader
from image_correction.resources import run_non_abandonable_thread
from image_correction.secrets import SecretLoader
from tests.support.generation_prose import prose_ledger
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.partial_off import without_partial_results
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import make_service
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    edit_settings,
    finish,
    image,
    self_hosted,
)
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_runtime import context
from tests.unit.test_generation_retrieval import retrieval_settings
from tests.unit.test_generation_retrieval_attacks import _set
from tests.unit.test_image_generation import client_settings, generated
from tests.unit.test_model_text_reader import READER, REQUEST, reader
from tests.unit.test_model_text_reader_cloud import Client
from tests.unit.test_openai_requirement_provider import ROOT, _output, _raw, _runtime
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_reader_judges import LocalClient

pytestmark = pytest.mark.usefixtures("no_network")
REVIEWED = "reviewed_second_reader"
MODEL_TEXT = "model_text_reader"
ORIGINAL = "Paint café blue. Leave the window open."
EDIT_ORIGINAL = "Keep the window open. Exclude the red flower."
WORKER_TEST_TIMEOUT = 30.0
OFFLINE_CALL_TIMEOUT = 120.0


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def reader_profile(wire: str = "responses") -> dict[str, Any]:
    raw = _raw()
    raw.update(knowledge=None, correction=None, generation_pipeline=None)
    without_partial_results(raw)
    bindings = raw["vlm_role_backends"]
    del bindings["concept_select"]
    bindings.update({REVIEWED: "luna", MODEL_TEXT: "luna"})
    fields = raw["requirement_planner"]["language_fields"]
    fields[REVIEWED].update(
        mode="judge",
        provider_id="openai",
        role=REVIEWED,
        max_calls_per_job=1,
        timeout_seconds=OFFLINE_CALL_TIMEOUT,
    )
    fields[MODEL_TEXT].update(
        mode="judge", provider_id="openai", role=MODEL_TEXT, timeout_seconds=OFFLINE_CALL_TIMEOUT
    )
    block = raw["openai_vlm"]
    block.update(wire_api=wire, max_output_tokens=2048, timeout_seconds=OFFLINE_CALL_TIMEOUT)
    block["window"].update(
        role_limits={"edit_planner": 6, REVIEWED: 2, MODEL_TEXT: 4},
        max_calls_per_job=22,
    )
    return raw


def resolve(
    root: Path,
    raw: dict[str, Any],
    *,
    roles: tuple[str, ...] = ("edit_planner", REVIEWED, MODEL_TEXT),
    generate_roles: tuple[str, ...] | None = None,
    edit_prompt: str = EDIT_ORIGINAL,
    generate_prompt: str = ORIGINAL,
) -> ResolvedRuntimeSettings:
    original = {"mode": "generate", "original_sha256": digest(generate_prompt)}
    linked = {"mode": "edit", "original_sha256": digest(edit_prompt)}
    raw_block = raw["openai_vlm"]
    block = OpenAIVlmSettings.model_validate(raw_block)
    doc = {
        "schema": "openai-vlm-jobs-v2",
        "authorizing_decision": block.window.authorizing_decision,
        "limits": {
            "variants": [block.grant_sha256],
            "grants": [
                dict(
                    original,
                    roles=roles if generate_roles is None else generate_roles,
                    parent=None,
                    transfers=[],
                ),
                dict(linked, roles=roles, parent=original, transfers=[]),
            ],
        },
        "jobs": [original, linked],
    }
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True)
    serialized = json.dumps(doc, separators=(",", ":"))
    path.write_bytes(serialized.encode())
    raw_block["window"]["job_manifest_sha256"] = digest(serialized)
    return ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), ProjectPaths(root), {}, {}, {}
    )


def ledger_for(resolved: ResolvedRuntimeSettings, role: str = REVIEWED) -> OpenAILedger:
    block = resolved.settings.openai_vlm
    assert block is not None
    return OpenAILedger(resolved.project_paths, block, stage=registered_stage(role, "generate"))


def request(mode: str, *, entity: bool = False) -> tuple[str, str, dict[str, Any]]:
    if mode == "edit":
        body = {
            "task": "correction_negation_judgement",
            "request_text": EDIT_ORIGINAL,
            "request_sha256": digest(EDIT_ORIGINAL),
            "requirements": [],
            "keywords": [
                {
                    "keyword_id": "N1",
                    "requirement_id": "r1",
                    "object": "red flower",
                    "excerpts": ["Exclude the red flower"],
                }
            ],
        }
        return edit._SYSTEM, json.dumps(body), edit.response_schema(["N1"], body["request_sha256"])
    pin = digest("entity cohort") if entity else digest(ORIGINAL)
    body = {
        "request_text": ORIGINAL,
        "request_sha256": pin,
        "segments": [
            {"id": "N1", "source": "request", "text": "window", "negation_exposed": False}
        ],
    }
    schema = generation.judge_response_schema(["N1"])
    schema["properties"]["request_sha256"] = {"type": "string", "enum": [pin]}
    system = generation._ENTITY_JUDGE_SYSTEM if entity else generation._JUDGE_SYSTEM
    return system, json.dumps(body), schema


def offline_reader_sdk(
    monkeypatch: pytest.MonkeyPatch,
    ledger: OpenAILedger,
    *,
    chat: bool = False,
    outcomes: list[str] | None = None,
    retry_advice: str = "0",
    concurrent: bool = False,
) -> list[dict[str, Any]]:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: type("Dummy", (), {"value": DUMMY})())
    replies: list[Any] = []
    requests = mock_sdk(monkeypatch, replies, chat=chat, advice=retry_advice)
    transport = httpx2.AsyncHTTPTransport.handle_async_request

    async def handle(client: Any, wire: httpx2.Request) -> httpx2.Response:
        if not concurrent:
            assert ledger.capacity().remaining_calls == 499 - len(requests)
        body = json.loads(wire.content)
        if chat:
            user = body["messages"][-1]["content"]
            role = body["response_format"]["json_schema"]["name"]
        else:
            user = body["input"]
            role = body["text"]["format"]["name"]
        document = json.loads(user)
        answer: dict[str, Any] = {"request_sha256": document["request_sha256"]}
        outcome = outcomes.pop(0) if outcomes else "ok"
        if role == MODEL_TEXT:
            answer["binding_sha256"] = document["binding_sha256"]
            answer["fields"] = [
                {
                    "field_id": item["field_id"],
                    "presence": "absent",
                    "outside_roster": outcome == "unbound",
                    "indexes": [
                        {"index": index, "verdict": "absent"} for index in item["image_indexes"]
                    ],
                }
                for item in document["fields"]
            ]
        elif "keywords" in document:
            reason = (
                "x" * (edit.MAX_NEGATION_REASON_CHARACTERS + 1)
                if outcome == "long_reason"
                else "Excluded"
            )
            answer["verdicts"] = [{"keyword_id": "N1", "verdict": "negated", "reason": reason}]
        else:
            answer["verdicts"] = [
                {"id": row["id"], "verdict": "affirmed"} for row in document["segments"]
            ]
        if outcome == "bad_pin":
            answer["request_sha256"] = digest("foreign")
        text = json.dumps(answer, ensure_ascii=False)
        sample = {"answer": {"content": text}} if chat else _output(text)
        if outcome == "truncated":
            sample.update(status="incomplete", incomplete_details={"reason": "max_output_tokens"})
        elif outcome == "refused":
            sample["output"][0]["content"] = [{"type": "refusal", "refusal": "Declined"}]
        replies.append(429 if outcome == "429" else sample)
        return await transport(client, wire)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", handle)
    return requests


@pytest.mark.parametrize("wire", ["responses", "chat_completions"])
def test_roles_and_linked_modes_share_a_real_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: str
) -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(ROOT / "src")
    resolved = resolve(tmp_path, reader_profile(wire))
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger, chat=wire == "chat_completions")
    try:
        for mode, original in (("generate", ORIGINAL), ("edit", EDIT_ORIGINAL)):
            system, user, schema = request(mode, entity=mode == "generate")
            assert runtime.second_reader is not None and runtime.model_text_reader is not None
            with (
                bound_reader_job(ReaderJob(mode, "job", digest(original), lambda: True)),
                bound_reader_request_policy(True),
            ):
                result = runtime.second_reader(
                    system_text=system,
                    user_text=user,
                    response_schema=schema,
                    owner_run_id="job",
                    timeout_seconds=OFFLINE_CALL_TIMEOUT,
                )
            assert result.model_identity == "gpt-6-luna"
            assert result.sha256 == digest(result.content)
            with bound_model_text_job(
                request_id="job",
                request_sha256=digest(original),
                allow_cloud=True,
                cancelled=lambda: False,
                remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
                replay=False,
                mode=mode,
            ):
                receipt = runtime.model_text_reader.read(
                    (UserTextField("request", original, ()),), ()
                )
            assert receipt.reader_provider_id == "openai"
            assert receipt.response_sha256 == digest(receipt.response_json)
    finally:
        runtime.close()
    assert len(requests) == 4
    assert ledger.capacity().remaining_calls == 496
    assert ledger_for(resolved, MODEL_TEXT).capacity().remaining_calls == 496


@pytest.mark.asyncio
async def test_generation_reader_stage_binds_typed_edit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    stage = SimpleNamespace(
        _planner_settings=resolved.settings.requirement_planner,
        _settings=SimpleNamespace(retrieval=retrieval_settings(entity_span_rows=False)),
        _second_reader=runtime.second_reader,
    )
    envelope, planned = prose_ledger("window", [("entity", "window", [])])
    keyword_set = _set(envelope, planned)
    try:
        for original, source in ((ORIGINAL, None), (EDIT_ORIGINAL, object())):
            start = original.index("window")
            keywords = tuple(
                replace(item, source_span=(start, start + len("window")))
                for item in keyword_set.keywords
            )
            before = replace(
                keyword_set, keywords=keywords, original_prompt_sha256=digest(original)
            )
            step = context(original)
            step = replace(
                step, submission=replace(step.submission, input_image=source, allow_cloud=True)
            )
            outcome = await run_non_abandonable_thread(
                ProductionGenerationStages._reader_outcome, stage, step, before, frozenset()
            )
            assert outcome.failure is None and outcome.verdicts
    finally:
        runtime.close()
    assert len(requests) == 2 and ledger.capacity().remaining_calls == 498


def test_reviewed_edit_cancel_during_retry_wait_keeps_one_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompt = "window"
    _, planned = prose_ledger(prompt, [("entity", prompt, [])])
    resolved = resolve(tmp_path, reader_profile(), edit_prompt=prompt)
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger, outcomes=["429"], retry_advice="1")
    cancelled = Event()
    retry_at = openai_vlm_provider.retry_at

    def cancel_on_wait(response: httpx2.Response, ceiling: float) -> float | None:
        target = retry_at(response, ceiling)
        loop = asyncio.get_running_loop()
        assert target is not None and target > loop.time()
        loop.call_soon(cancelled.set)
        return target

    monkeypatch.setattr(openai_vlm_provider, "retry_at", cancel_on_wait)
    assert runtime.second_reader is not None
    try:
        with bound_reader_request_policy(True):
            result = edit.run_negation_judgement(
                runtime.second_reader,
                questions=edit.reviewed_second_reader_questions(planned),
                request_text=prompt,
                ledger=planned,
                timeout_seconds=OFFLINE_CALL_TIMEOUT,
                owner_run_id="edit-job",
                cancelled=cancelled.is_set,
            )
    finally:
        runtime.close()
    assert cancelled.is_set()
    assert len(requests) == 1 and ledger.capacity().remaining_calls == 499
    assert result.verdicts is None and result.failure == "vlm_deadline_exceeded"


@pytest.mark.asyncio
@pytest.mark.parametrize("generate_grant", [True, False])
async def test_standalone_enhancer_reader_requires_generate_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, generate_grant: bool
) -> None:
    non_model_roles = ("edit_planner", REVIEWED)
    all_roles = (*non_model_roles, MODEL_TEXT)
    resolved = resolve(
        tmp_path,
        reader_profile(),
        edit_prompt=ORIGINAL,
        roles=non_model_roles if generate_grant else all_roles,
        generate_roles=all_roles if generate_grant else non_model_roles,
    )
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    model_reader = configured_model_text_reader(resolved, managed_clients=None)
    assert model_reader is not None
    config = client_settings(request_timeout_seconds=OFFLINE_CALL_TIMEOUT)

    async def enhance(prompt: str, *, allow_cloud: bool, **_: Any) -> SimpleNamespace:
        assert allow_cloud
        fields = (UserTextField("request", prompt, ()),)
        if generate_grant:
            receipt = await read_model_text_async(model_reader, fields, ())
            assert receipt.reader_provider_id == "openai"
        else:
            with pytest.raises(ModelTextReadingError, match="vlm_reader_request_refused"):
                await read_model_text_async(model_reader, fields, ())
        return SimpleNamespace(enhanced_prompt=None, lineage=None)

    async def generate(**kwargs: Any) -> dict[str, Any]:
        raw = {**kwargs, **kwargs.pop("extra_body")}
        raw.pop("extra_body", None)
        normalized = normalize_generation(raw, config.request, request_id="test-generator")
        return generated(normalized, config.identity).response(
            normalized, identity=config.identity, max_bytes=config.max_candidate_bytes
        )

    transport = SimpleNamespace(generate=generate, close=AsyncMock())
    async with AsyncImageGenerationClient(
        config, tmp_path, lambda: DUMMY, transport=transport
    ) as client:
        client._enhancer = SimpleNamespace(
            mode="vlm", generation_pipeline=False, enhance=enhance, close=AsyncMock()
        )
        with bound_reader_request_policy(True):
            await client.generate(ORIGINAL, escalation_job_id="standalone-job")
    assert len(requests) == int(generate_grant)
    assert ledger.capacity().remaining_calls == 500 - int(generate_grant)


@pytest.mark.asyncio
@pytest.mark.parametrize("has_source", [False, True])
async def test_pipeline_binds_model_text_mode_from_input_canvas(
    tmp_path: Path, has_source: bool
) -> None:
    settings = edit_settings()
    stages = self_hosted(settings)
    modes: list[str] = []

    async def observe_session(_context: Any) -> None:
        modes.append(current_model_text_session().mode)

    stages.on_plan = observe_session
    service, _, _ = make_service(tmp_path, stages, settings=settings, corrector=StubCorrector())
    try:
        await finish(
            service,
            GenerationSubmission(PROMPT_TAGS, input_image=image(INPUT) if has_source else None),
            (INPUT,) if has_source else (),
        )
    finally:
        await service.aclose()
    assert modes == ["edit" if has_source else "generate"]


def test_declined_or_foreign_job_never_sends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    try:
        system, user, schema = request("generate", entity=True)
        assert runtime.second_reader is not None
        for consent, original, mode, alive in (
            (False, ORIGINAL, "generate", True),
            (True, "entity cohort", "generate", True),
            (True, ORIGINAL, "edit", True),
            (True, ORIGINAL, "generate", False),
        ):
            with (
                bound_reader_job(
                    ReaderJob(mode, "job", digest(original), lambda alive=alive: alive)
                ),
                bound_reader_request_policy(consent),
                pytest.raises(edit.NegationJudgeError),
            ):
                runtime.second_reader(
                    system_text=system,
                    user_text=user,
                    response_schema=schema,
                    owner_run_id="job",
                    timeout_seconds=OFFLINE_CALL_TIMEOUT,
                )
    finally:
        runtime.close()
    assert not requests and ledger.capacity().remaining_calls == 500


@pytest.mark.parametrize(
    ("outcomes", "succeeds", "attempts"),
    [
        (["429", "ok"], True, 2),
        (["bad_pin"], False, 1),
        (["unbound", "ok"], True, 2),
        (["unbound", "429"], False, 2),
    ],
)
def test_model_text_retry_has_one_owner_and_reread_is_single_shot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcomes: list[str],
    succeeds: bool,
    attempts: int,
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger, outcomes=list(outcomes))
    assert runtime.model_text_reader is not None
    try:
        with bound_model_text_job(
            request_id="job",
            request_sha256=digest(ORIGINAL),
            allow_cloud=True,
            cancelled=lambda: False,
            remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
            replay=False,
            mode="generate",
        ):
            fields = (UserTextField("request", ORIGINAL, ()),)
            if succeeds:
                receipt = runtime.model_text_reader.read(fields, ())
                assert receipt.fields[0].presence == "absent"
                assert len(receipt.refused) == int(outcomes[0] == "unbound")
            else:
                with pytest.raises(ModelTextReadingError):
                    runtime.model_text_reader.read(fields, ())
    finally:
        runtime.close()
    assert len(requests) == attempts
    assert ledger.capacity().remaining_calls == 500 - attempts


def test_reader_profile_keys() -> None:
    raw = reader_profile()
    fields = raw["requirement_planner"]["language_fields"]
    window = raw["openai_vlm"]["window"]
    settings = RuntimeSettings.model_validate(raw)
    for role, key in (
        (REVIEWED, "max_calls_per_job"),
        (MODEL_TEXT, "max_calls"),
        (MODEL_TEXT, "max_unbound_rereads"),
        (MODEL_TEXT, "timeout_seconds"),
        (REVIEWED, "require_different_model"),
    ):
        invalid = copy.deepcopy(raw)
        del invalid["requirement_planner"]["language_fields"][role][key]
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(invalid)
    assert settings.openai_vlm is not None
    fields[MODEL_TEXT].update(max_calls=2, max_unbound_rereads=0, timeout_seconds=0.75)
    window["max_calls_per_job"] = 24
    altered = RuntimeSettings.model_validate(raw)
    assert altered.requirement_planner is not None
    assert altered.requirement_planner.language_fields.model_text_reader.timeout_seconds == 0.75
    window["max_calls_per_job"] = 23
    with pytest.raises(ValidationError, match="linked reader attempts"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(("role", "cap"), [(REVIEWED, 2), (MODEL_TEXT, 4)])
@pytest.mark.parametrize("offset", [-1, 1])
def test_reader_role_cap_must_equal_linked_demand(role: str, cap: int, offset: int) -> None:
    raw = reader_profile()
    window = raw["openai_vlm"]["window"]
    assert window["role_limits"][role] == cap
    window["role_limits"][role] += offset
    with pytest.raises(ValidationError, match="reader role cap must match the two linked legs"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("reader_name", "role"), [("image_reader", MODEL_TEXT), (MODEL_TEXT, "image_reader")]
)
def test_an_openai_reader_names_only_its_own_role(reader_name: str, role: str) -> None:
    raw = reader_profile()
    raw["requirement_planner"]["language_fields"][reader_name].update(
        mode="judge", provider_id="openai", role=role
    )
    with pytest.raises(ValidationError, match=f"{reader_name}.role must be {reader_name}"):
        RuntimeSettings.model_validate(raw)


def test_store_transfer_reader_must_be_off_with_openai_consumer() -> None:
    raw = reader_profile()
    raw["knowledge"] = _raw()["knowledge"]
    RuntimeSettings.model_validate(raw)
    raw["knowledge"]["index"]["transfer_reader"]["mode"] = "judge"
    with pytest.raises(ValidationError, match="the active consumer reader policy"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.asyncio
async def test_reviewed_reader_on_event_loop_requires_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    try:
        with pytest.raises(edit.NegationJudgeError, match="reader_requires_worker"):
            call_generation_reader(runtime, REVIEWED, "loop-job")
    finally:
        runtime.close()
    assert not requests and ledger.capacity().remaining_calls == 500


def call_generation_reader(runtime: Any, role: str, job_id: str) -> Any:
    if role == REVIEWED:
        system, user, schema = request("generate")
        assert runtime.second_reader is not None
        with (
            bound_reader_job(ReaderJob("generate", job_id, digest(ORIGINAL), lambda: True)),
            bound_reader_request_policy(True),
        ):
            return runtime.second_reader(
                system_text=system,
                user_text=user,
                response_schema=schema,
                owner_run_id=job_id,
                timeout_seconds=OFFLINE_CALL_TIMEOUT,
            )
    assert runtime.model_text_reader is not None
    with bound_model_text_job(
        request_id=job_id,
        request_sha256=digest(ORIGINAL),
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
        replay=False,
        mode="generate",
    ):
        return runtime.model_text_reader.read((UserTextField("request", ORIGINAL, ()),), ())


@pytest.mark.parametrize("role", [REVIEWED, MODEL_TEXT])
@pytest.mark.parametrize(
    ("outcome", "failure", "attempts"),
    [
        ("missing_key", "reader_request_refused", 0),
        ("truncated", "response_failure", 1),
        ("refused", "safety_blocked", 1),
    ],
)
def test_reader_role_failures_do_not_return_a_verdict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    outcome: str,
    failure: str,
    attempts: int,
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved, role)
    requests = offline_reader_sdk(monkeypatch, ledger, outcomes=[outcome])
    if outcome == "missing_key":

        def missing_key(*_: Any) -> None:
            raise FileNotFoundError("isolated test credential is missing")

        monkeypatch.setattr(SecretLoader, "load", missing_key)
    error = edit.NegationJudgeError if role == REVIEWED else ModelTextReadingError
    try:
        with pytest.raises(error, match=failure):
            call_generation_reader(runtime, role, "role-job")
    finally:
        runtime.close()
    assert len(requests) == attempts and ledger.capacity().remaining_calls == 500 - attempts


@pytest.mark.parametrize(("role", "cap"), [(REVIEWED, 2), (MODEL_TEXT, 4)])
def test_reader_role_cap_is_atomic_across_parallel_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str, cap: int
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved, role)
    requests = offline_reader_sdk(monkeypatch, ledger, concurrent=True)
    workers = cap + 2
    start = Barrier(workers, timeout=WORKER_TEST_TIMEOUT)
    error = edit.NegationJudgeError if role == REVIEWED else ModelTextReadingError

    def attempt(index: int) -> bool:
        start.wait()
        try:
            call_generation_reader(runtime, role, f"parallel-job-{index}")
        except error as exc:
            assert exc.code.endswith("rate_limited")
            return False
        return True

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            completed = list(pool.map(attempt, range(workers)))
    finally:
        runtime.close()
    assert sum(completed) == len(requests) == cap
    assert ledger.capacity().remaining_calls == 500 - cap


@pytest.mark.parametrize(("role", "cap"), [(REVIEWED, 2), (MODEL_TEXT, 4)])
def test_exhausted_reader_role_cap_refuses_a_new_job_without_spend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: str, cap: int
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved, role)
    requests = offline_reader_sdk(monkeypatch, ledger)
    error = edit.NegationJudgeError if role == REVIEWED else ModelTextReadingError
    try:
        for index in range(cap):
            call_generation_reader(runtime, role, f"prior-job-{index}")
        with pytest.raises(error, match="rate_limited"):
            call_generation_reader(runtime, role, "new-job")
    finally:
        runtime.close()
    assert len(requests) == cap and ledger.capacity().remaining_calls == 500 - cap


def test_reader_binding_can_change_independently() -> None:
    raw = reader_profile()
    fields = raw["requirement_planner"]["language_fields"]
    raw["vlm_role_backends"][REVIEWED] = raw["vlm_role_backends"]["audit"]
    fields[REVIEWED].update(provider_id="local", role="audit")
    del raw["openai_vlm"]["window"]["role_limits"][REVIEWED]
    runtime = RuntimeSettings.model_validate(raw)
    assert runtime.requirement_planner is not None
    assert runtime.requirement_planner.language_fields.reviewed_second_reader.provider_id == "local"
    assert runtime.requirement_planner.language_fields.model_text_reader.provider_id == "openai"
    # A reader never attests, so listing its provider adds no verifier role to the profile.
    raw["verification"]["attesting_providers"] = ["local", "openai"]
    RuntimeSettings.model_validate(raw)
    raw["vlm_role_backends"]["edit_verifier"] = "luna"
    with pytest.raises(ValidationError, match="edit_verifier"):
        RuntimeSettings.model_validate(raw)


def test_independence_refuses_the_same_openai_planner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = reader_profile()
    raw["requirement_planner"]["language_fields"][REVIEWED]["require_different_model"] = True
    resolved = resolve(tmp_path, raw)
    with pytest.raises(ValueError, match="require_different_model"):
        _runtime(resolved, monkeypatch)


def test_configured_reader_timeout_refuses_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = reader_profile()
    raw["requirement_planner"]["language_fields"][MODEL_TEXT]["timeout_seconds"] = 0.75
    resolved = resolve(tmp_path, raw)
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    ticks = iter((100.0, 101.0))
    monkeypatch.setattr(
        openai_reader_provider, "time", SimpleNamespace(monotonic=lambda: next(ticks))
    )
    assert runtime.model_text_reader is not None
    try:
        with (
            bound_model_text_job(
                request_id="job",
                request_sha256=digest(ORIGINAL),
                allow_cloud=True,
                cancelled=lambda: False,
                remaining_seconds=lambda: 10.0,
                replay=False,
                mode="generate",
            ),
            pytest.raises(ModelTextReadingError, match="vlm_deadline_exceeded"),
        ):
            runtime.model_text_reader.read((UserTextField("request", ORIGINAL, ()),), ())
    finally:
        runtime.close()
    assert not requests and ledger.capacity().remaining_calls == 500


def test_store_stamp_refuses_before_spend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger)
    try:
        assert runtime.model_text_reader is not None
        with pytest.raises(ModelTextReadingError, match="store_transfer_reader_unavailable"):
            runtime.model_text_reader.stamp_store(
                (),
                allow_cloud=True,
                owner_run_id="index",
                remaining_seconds=lambda: 10.0,
                cancelled=lambda: False,
            )
    finally:
        runtime.close()
    assert not requests and ledger.capacity().remaining_calls == 500


def test_a_reader_without_a_manifest_grant_is_refused(tmp_path: Path) -> None:
    resolved = resolve(tmp_path, reader_profile(), roles=("edit_planner", REVIEWED))
    with pytest.raises(ValueError, match="requires a registered job grant"):
        ledger_for(resolved)


def test_schema_constraint_dropped_on_wire_is_enforced_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger, outcomes=["long_reason"])
    assert runtime.second_reader is not None
    try:
        system, user, schema = request("edit")
        owner = "operator-job.reviewed-second-reader"
        with (
            bound_reader_job(ReaderJob("edit", owner, digest(EDIT_ORIGINAL), lambda: True)),
            bound_reader_request_policy(True),
            pytest.raises(edit.NegationJudgeError),
        ):
            runtime.second_reader(
                system_text=system,
                user_text=user,
                response_schema=schema,
                owner_run_id=owner,
                timeout_seconds=OFFLINE_CALL_TIMEOUT,
            )
    finally:
        runtime.close()
    reason = requests[0]["text"]["format"]["schema"]["properties"]["verdicts"]
    assert "maxLength" not in reason["items"]["properties"]["reason"]
    assert ledger.capacity().remaining_calls == 499


@pytest.mark.asyncio
async def test_cancelled_model_text_call_joins_and_keeps_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = resolve(tmp_path, reader_profile())
    runtime = _runtime(resolved, monkeypatch)
    ledger = ledger_for(resolved)
    requests = offline_reader_sdk(monkeypatch, ledger, outcomes=["429"])
    transport = httpx2.AsyncHTTPTransport.handle_async_request
    started, released, finished = Event(), Event(), Event()

    async def delayed(client: Any, wire: httpx2.Request) -> httpx2.Response:
        started.set()
        assert await asyncio.to_thread(released.wait, WORKER_TEST_TIMEOUT)
        try:
            return await transport(client, wire)
        finally:
            finished.set()

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", delayed)
    assert runtime.model_text_reader is not None
    try:
        with bound_model_text_job(
            request_id="job",
            request_sha256=digest(ORIGINAL),
            allow_cloud=True,
            cancelled=lambda: False,
            remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
            replay=False,
            mode="generate",
        ) as session:
            fields = (UserTextField("request", ORIGINAL, ()),)
            task = asyncio.create_task(read_model_text_async(runtime.model_text_reader, fields, ()))
            try:
                assert await asyncio.to_thread(started.wait, WORKER_TEST_TIMEOUT)
                task.cancel()
                await asyncio.sleep(0)
                assert session.failure == "model_text_reader_cancelled"
                assert not task.done()
            finally:
                released.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
    finally:
        runtime.close()
    assert finished.is_set()
    assert len(requests) == 1 and ledger.capacity().remaining_calls == 499


def test_model_text_scope_preserves_legacy_reader_request_and_receipt_bytes() -> None:
    fields = (UserTextField("request", ORIGINAL, ()),)
    for provider in ("local", "claude", "gemini"):
        client = Client()
        cloud_judge = reader_judge("claude", client.context, profile_allow_cloud=True)
        local = LocalClient("")
        if provider == "local":
            # Keep the fixed reply bytes and exact model identity on the local client seam.
            def local_judge(
                local: LocalClient = local, answer: Any = cloud_judge, **kwargs: Any
            ) -> Any:
                reply = answer(**kwargs)
                local.text = reply.content
                result = reader_judge("local", lambda: local, profile_allow_cloud=True)(**kwargs)
                return replace(result, model_identity=READER.model_id)

            judge = local_judge
        else:
            judge = reader_judge(provider, client.context, profile_allow_cloud=True)
        configured = ModelTextReader(
            reader(judge, provider_id=provider, timeout_seconds=OFFLINE_CALL_TIMEOUT).settings,
            ReaderIdentity(provider, READER.model_id),
            judge,
            65536,
        )
        blobs = []
        for mode in (None, "edit"):
            with bound_model_text_job(
                request_id="job",
                request_sha256=REQUEST,
                allow_cloud=True,
                cancelled=lambda: False,
                remaining_seconds=lambda: OFFLINE_CALL_TIMEOUT,
                replay=False,
                mode=mode,
            ):
                receipt = configured.read(fields, ())
            if provider == "local":
                call = local.calls[-1]
                system, user, schema = (
                    call["system_text"],
                    call["user_text"],
                    call["response_schema"],
                )
            else:
                _, call = client.calls[-1]
                system, user, schema = (
                    call["prompt"].system_text,
                    call["prompt"].user_text,
                    call["expected_schema"],
                )
            blobs.append(
                (
                    system.encode(),
                    user.encode(),
                    json.dumps(schema, ensure_ascii=False).encode(),
                    receipt.model_dump_json().encode(),
                )
            )
        assert blobs[0] == blobs[1]
