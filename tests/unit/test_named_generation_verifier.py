"""Decision 788 tests use owned fixture ledgers and scripted provider doubles."""

from __future__ import annotations

import asyncio
import copy
import functools
import hashlib
import json
import shutil
import sqlite3
import time
from contextlib import closing, suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import claude_runtime
from image_correction.claude_arm_manifest import named_primary_manifest_document
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    close_claude_window,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.generation_pipeline import (
    GenerationJobState,
    _require_verification_window,
    _UnverifiedError,
)
from image_correction.generation_pipeline_runtime import (
    build_production_stages,
    generation_count_gate,
)
from image_correction.generation_verifier_route import (
    REFUSAL_NAMED_BUDGET,
    REFUSAL_VERIFIER_BINDING,
    REFUSAL_VERIFIER_NOT_LISTED,
    VERIFIER_ROUTE_NAMED_CLAUDE,
    NamedClaudeGenerationVerifierSource,
    named_verifier_refusal,
)
from image_correction.result_gate import FinalResultStatus
from image_correction.visual_verifier import (
    VerificationReference,
    VisualVerifier,
    VisualVerifierError,
)
from image_correction.vlm_selection import connection_payload, identity_digest, role_settings
from scripts.r3_e2e import preflight_check as preflight
from tests.support.generation_verifier_doubles import claude_reply
from tests.support.vlm_backend_profiles import bind_role_to_cloud, bind_used_roles
from tests.unit.claude_fixtures import (
    ROOT,
    USD_CALL,
    DummySecretLoader,
    client,
    message,
    unrestricted_usd,
)
from tests.unit.generation_acceptance_doubles import ScriptedTransport, reference_item
from tests.unit.test_claude_escalation import ScriptedClaude
from tests.unit.test_generation_count_reseed import RESEED
from tests.unit.test_generation_pipeline_runtime import stages
from tests.unit.test_generation_verifier_select import (
    JOB,
    LEDGER,
    MODEL,
    accept,
    request_of,
    requirement_runtime_of,
)
from tests.unit.test_named_reference_verify_755 import r6e_document

SELECTOR = "named_claude_verification"
WINDOW = "named-generation-fixture"
MANIFEST = "configs/named-generation-fixture.json"


@functools.cache
def base_profile() -> dict[str, Any]:
    return r6e_document()


def raw_profile(
    *, limit: int = 2, retries: int = 0, request_capacity: int | None = 1
) -> dict[str, Any]:
    raw = copy.deepcopy(base_profile())
    pipeline = raw["generation_pipeline"]
    pipeline["n"]["default"] = 1
    if request_capacity is not None:
        # Tiny synthetic seed range keeps these booking fixtures feasible at their own quotas.
        # It is independent of the verification partition being tested.
        for generator in pipeline["generators"].values():
            if (
                generator["kind"] != "openai_images"
                or generator["client"] is None
                or generator["client"]["request"]["mode"] == "disabled"
            ):
                continue
            request = generator["client"]["request"]
            minimum = request.get("min_seed", 0)
            bounds = {"seed": minimum, "max_seed": minimum + request_capacity - 1, "n": 1}
            request.update(bounds)
            editor = raw["editor"]
            for listener in (editor.get("local"), *editor.get("local_services", {}).values()):
                if (
                    listener is not None
                    and listener["base_url"] == generator["client"]["base_url"]
                    and listener.get("images_generations") is not None
                ):
                    listener["images_generations"].update(bounds)
    pipeline[SELECTOR] = {
        **raw["verification"],
        "provider_id": "claude",
        "model_id": MODEL,
        "attesting_providers": ["claude"],
        "timeout_seconds": max(120.0, raw["claude"]["request_timeout_seconds"]),
    }
    bind_role_to_cloud(raw, "generation_verifier")
    claude = raw["claude"]
    budget = claude["escalation"]["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    claude["sdk_max_retries"] = retries
    claude["roles"]["verification"]["enabled"] = True
    ledger = claude["ledger"]
    ledger.pop("predecessor_window")
    ledger.pop("budget_binding_migration_from_sha256", None)
    ledger["path"] = f"runs/{WINDOW}.sqlite3"
    ledger["reader_window"] = WINDOW
    ledger["role_limits"]["verification"] = limit
    ledger["max_successful_calls"] += limit
    claude["escalation"]["named_primary_roles"]["job_manifest_path"] = MANIFEST
    return raw


def set_leaf(raw: dict[str, Any], path: str, value: object) -> None:
    *parents, leaf = path.split(".")
    section = raw
    for item in parents:
        section = section[item]
    section[leaf] = value


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (f"generation_pipeline.{SELECTOR}", None),
        (f"generation_pipeline.{SELECTOR}.model_id", "claude-other-model"),
        (f"generation_pipeline.{SELECTOR}.provider_id", "local"),
        (f"generation_pipeline.{SELECTOR}.protocol", "full_payload_v06"),
        (f"generation_pipeline.{SELECTOR}.attesting_providers", ["local"]),
        (f"generation_pipeline.{SELECTOR}.timeout_seconds", 1.0),
        ("generation_pipeline.enabled", False),
        ("policy.allow_cloud", False),
        ("claude.roles.verification.enabled", False),
        ("claude.ledger.reader_window", None),
        ("claude.ledger.role_limits.verification", 0),
        ("claude.ledger.role_limits.verification", None),
        ("claude.ledger.max_successful_calls", None),
        ("claude.ledger.named_escalation_role_limits.role_ceilings_partition", False),
        ("claude.ledger.max_successful_calls", 1),
        ("count_verification.enforcement.generation", "visual_verifier"),
    ],
)
def test_profile_refuses_missing_or_disagreeing_grants(path: str, value: object) -> None:
    raw = raw_profile()
    set_leaf(raw, path, value)
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_generation_selector_keeps_edit_verifier_identity() -> None:
    from image_correction.visual_composition import visual_verifier_settings_from_runtime

    raw = raw_profile()
    settings = RuntimeSettings.model_validate(raw)
    edit = visual_verifier_settings_from_runtime(settings)
    generation = visual_verifier_settings_from_runtime(
        settings, selection=settings.generation_verification, verifier_role="generation_verifier"
    )
    assert (edit.verifier_provider_id, edit.verifier_model_id) == ("local", "qwen35-2b")
    assert (generation.verifier_provider_id, generation.verifier_model_id) == ("claude", MODEL)
    for role, built in (("edit_verifier", edit), ("generation_verifier", generation)):
        backend = raw["vlm_backends"][raw["vlm_role_backends"][role]]
        assert built.backend_max_images == backend["capabilities"]["max_images"]


def test_generation_and_edit_roles_use_their_own_listings() -> None:
    raw = raw_profile()
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    assert RuntimeSettings.model_validate(raw).generation_verification.attesting_providers == (
        "claude",
    )
    raw["vlm_role_backends"]["generation_verifier"] = "local_vlm"
    with pytest.raises(ValidationError, match="generation_verifier"):
        RuntimeSettings.model_validate(raw)


def test_feasibility_uses_candidate_count() -> None:
    raw = raw_profile(limit=1, request_capacity=2)
    raw["generation_pipeline"]["n"]["default"] = 2
    with pytest.raises(ValidationError, match="ceiling cannot hold"):
        RuntimeSettings.model_validate(raw)
    raw["claude"]["ledger"]["role_limits"]["verification"] = 2
    raw["claude"]["ledger"]["max_successful_calls"] += 1
    assert RuntimeSettings.model_validate(raw).generation_verification.provider_id == "claude"


def test_feasibility_accounts_for_configured_reseed_rounds_and_sdk_attempts() -> None:
    raw = raw_profile(limit=2)
    raw["generation_pipeline"]["count_reseed"] = RESEED
    with pytest.raises(ValidationError, match="ceiling cannot hold"):
        RuntimeSettings.model_validate(raw)
    raw = raw_profile(limit=3)
    raw["generation_pipeline"]["count_reseed"] = RESEED
    settings = RuntimeSettings.model_validate(raw)
    claude = settings.claude
    assert claude is not None
    # The r6e rewrite independently requires zero retries. Exercise the generation
    # feasibility rule with a doubled attempt weight without overriding that rule.
    weighted = settings.model_copy(
        update={"claude": claude.model_copy(update={"sdk_max_retries": 1})}
    )
    with pytest.raises(ValueError, match="ceiling cannot hold"):
        weighted._validate_named_generation_verification()


@functools.cache
def named_profile() -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw_profile())


@given(
    cloud=st.sampled_from([True, False, None, 1, "true"]),
    listed=st.sampled_from([("claude",), (), ("local",), ("CLAUDE",), ("claude-api",)]),
    registered=st.sampled_from([True, False, None, 1]),
    bound=st.sampled_from([True, False, None, 1]),
    switched=st.booleans(),
)
def test_named_admission_iff_every_clause_holds(
    cloud: object, listed: tuple[str, ...], registered: object, bound: object, switched: bool
) -> None:
    settings = named_profile()
    assert settings.claude is not None
    assert settings.named_generation_verification is not None
    assert settings.generation_pipeline is not None
    override = settings.named_generation_verification.model_copy(
        update={"attesting_providers": listed}
    )
    roles = settings.claude.roles
    overlaid = settings.model_copy(
        update={
            "claude": settings.claude.model_copy(
                update={
                    "roles": roles.model_copy(
                        update={
                            "verification": roles.verification.model_copy(
                                update={"enabled": switched}
                            )
                        }
                    )
                }
            ),
            "generation_pipeline": settings.generation_pipeline.model_copy(
                update={SELECTOR: override}
            ),
        }
    )
    assert (
        named_verifier_refusal(overlaid, allow_cloud=cloud, registered=registered, bound=bound)
        is None
    ) == (
        cloud is True
        and registered is True
        and bound is True
        and listed == ("claude",)
        and switched
    )


@given(
    invalid=st.sampled_from(
        [
            None,
            (f"generation_pipeline.{SELECTOR}.provider_id", "local"),
            (f"generation_pipeline.{SELECTOR}.model_id", "claude-other-model"),
            (f"generation_pipeline.{SELECTOR}.protocol", "full_payload_v06"),
            (f"generation_pipeline.{SELECTOR}.timeout_seconds", 1.0),
            ("policy.allow_cloud", None),
            ("claude.enabled", False),
            ("claude.roles.verification.enabled", None),
            ("claude.ledger.reader_window", None),
            ("claude.ledger.role_limits.verification", 0),
            ("claude.ledger.role_limits.verification", None),
            ("claude.ledger.max_successful_calls", None),
            ("claude.ledger.named_escalation_role_limits.role_ceilings_partition", False),
            ("claude.escalation.named_primary_roles", None),
            ("count_verification.enforcement.generation", "visual_verifier"),
        ]
    )
)
def test_one_invalid_profile_clause_refuses_at_runtime(invalid: tuple[str, object] | None) -> None:
    def change(model: Any, keys: list[str], value: object) -> Any:
        first, *tail = keys
        return model.model_copy(
            update={first: change(getattr(model, first), tail, value) if tail else value}
        )

    settings = named_profile()
    if invalid is not None:
        path, value = invalid
        settings = change(settings, path.split("."), value)
    assert (
        named_verifier_refusal(settings, allow_cloud=True, registered=True, bound=True) is None
    ) == (invalid is None)


def setup(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *steps: Any,
    limit: int = 2,
    registered: bool = True,
    overrides: dict[str, object] | None = None,
    verifier_backend_capacity: int | None = None,
) -> tuple[Any, Any, ScriptedClaude, DummySecretLoader, ResolvedRuntimeSettings]:
    raw = raw_profile(limit=limit)
    for key, value in (overrides or {}).items():
        set_leaf(raw, key, value)
    if verifier_backend_capacity is not None:
        # Test the named verifier's declaration independently of the other Claude roles.
        role = "generation_verifier"
        selected = copy.deepcopy(raw["vlm_backends"][raw["vlm_role_backends"][role]])
        selected["capabilities"]["max_images"] = verifier_backend_capacity
        raw["vlm_backends"]["named_verifier"] = selected
        raw["vlm_role_backends"][role] = "named_verifier"
    bind_used_roles(raw)
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude is not None
    grant = settings.claude.escalation.named_primary_roles
    assert grant is not None
    jobs = [("generate", LEDGER.original_prompt_sha256 if registered else "f" * 64)]
    data = named_primary_manifest_document(grant.authorizing_decision, jobs, settings.claude)
    raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = hashlib.sha256(
        data
    ).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude is not None
    shutil.copytree(ROOT / "prompts" / "vlm", root / "prompts" / "vlm")
    fake = ScriptedClaude(*steps)
    secret = DummySecretLoader()
    stage, ledger, _ = client(root, configured=settings.claude, fake=fake, secret=secret)
    (root / MANIFEST).write_bytes(data)
    resolved = ResolvedRuntimeSettings(
        settings=settings,
        project_paths=stage._paths,
        managed_paths={},
        credential_paths={},
        component_paths={"vision_reasoning_evidence": root / "vlm-reasoning-evidence"},
    )

    def stage_client(resolved_profile: Any, *, ledger: Any, **_: Any) -> Any:
        assert ledger is stage._ledger
        assert resolved_profile is resolved
        return stage

    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", stage_client)
    return (
        NamedClaudeGenerationVerifierSource(resolved, ledger=ledger),
        ledger,
        fake,
        secret,
        resolved,
    )


def rows(ledger: Any) -> list[tuple[str, str, str, str]]:
    with closing(sqlite3.connect(ledger._path)) as connection:
        return connection.execute(
            "SELECT call_id, role, state, purpose FROM claude_call_reservations ORDER BY rowid"
        ).fetchall()


def session(source: Any, record: Any, *requests: Any, cloud: Any = True, job: str = JOB) -> Any:
    return source.session(
        job_id=job,
        allow_cloud=cloud,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        record=record,
        expected_requests={request.request_id: request for request in requests},
    )


@pytest.mark.asyncio
async def test_evaluation_booking_record_and_duplicate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = request_of()
    source, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch, claude_reply(request))
    record = source.new_record()
    async with session(source, record, request) as verifier:
        result = await verifier.verify_generation_live(request)
        with pytest.raises(VisualVerifierError):
            await verifier.verify_generation_live(request)
    assert result.provenance.verifier_model_id == MODEL
    assert len(fake.calls) == secret.calls == 1
    evidence = record.as_record()
    assert evidence["route"] == VERIFIER_ROUTE_NAMED_CLAUDE
    assert evidence["reader_window"] == WINDOW and evidence["arm_id"] is None
    assert evidence["calls_dispatched"] == 2 and evidence["calls_ok"] == 1
    assert rows(ledger) == [
        (evidence["evaluation_call_ids"][0], "verification", "succeeded", "evaluation")
    ]
    assert generation_count_gate(resolved, source=source).primary_claude_arm
    assert not generation_count_gate(resolved).primary_claude_arm
    with closing(sqlite3.connect(ledger._path)) as connection:
        receipt = connection.execute("SELECT receipt_json FROM claude_call_reservations").fetchone()
    assert receipt is not None and json.loads(receipt[0])["response_identity_verified"] is True


@pytest.mark.parametrize(
    ("cloud", "registered", "has_binding"),
    [
        (False, True, True),
        (1, True, True),
        ("true", True, True),
        (None, True, True),
        (True, False, True),
        (True, True, False),
    ],
)
@pytest.mark.asyncio
async def test_refused_session_never_opens_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cloud: object,
    registered: bool,
    has_binding: bool,
) -> None:
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch, registered=registered)
    request = request_of()
    record = source.new_record()
    before = ledger._path.read_bytes()
    monkeypatch.setattr(
        claude_runtime,
        "claude_stage_client_from_settings",
        lambda *args, **kwargs: pytest.fail("refusal constructed a client"),
    )
    async with session(
        source, record, *((request,) if has_binding else ()), cloud=cloud
    ) as verifier:
        with pytest.raises(VisualVerifierError):
            await verifier.verify_generation_live(request)
    assert record.refusal is not None
    assert ledger._path.read_bytes() == before and rows(ledger) == []
    assert not fake.calls and not secret.calls


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("candidate", request_of(index=1).candidate.model_copy(update={"data": b"other"})),
        ("request_id", request_of(job_id="other-job").request_id),
        ("request_id", request_of(index=1).request_id),
        ("ledger_sha256", "f" * 64),
        ("original_prompt", "another prompt"),
    ],
)
@pytest.mark.asyncio
async def test_mismatched_candidate_cannot_reserve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, replacement: object
) -> None:
    request = request_of()
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch)
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError) as raised:
            await verifier.verify_generation_live(request.model_copy(update={field: replacement}))
    assert raised.value.code == REFUSAL_VERIFIER_BINDING
    assert rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.parametrize("closed", [False, True])
@pytest.mark.asyncio
async def test_named_window_ceiling_refuses_before_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, closed: bool
) -> None:
    first, second = request_of(), request_of(index=1)
    source, ledger, fake, secret, resolved = setup(
        tmp_path, monkeypatch, claude_reply(first), limit=1
    )
    if closed:
        assert resolved.settings.claude is not None
        close_claude_window(
            resolved.project_paths,
            resolved.settings.claude.ledger,
            authorizing_decision="788",
            apply=True,
        )
    record = source.new_record()
    async with session(source, record, first, second) as verifier:
        if not closed:
            await verifier.verify_generation_live(first)
        with pytest.raises(VisualVerifierError, match="exhausted") as raised:
            await verifier.verify_generation_live(second)
    assert raised.value.code == record.refusal == REFUSAL_NAMED_BUDGET
    assert len(rows(ledger)) == len(fake.calls) == secret.calls == int(not closed)
    with pytest.raises(_UnverifiedError, match=REFUSAL_NAMED_BUDGET):
        _require_verification_window({"verifier": record.as_record()})
    if not closed:
        from tests.unit.generation_pipeline_doubles import make_service
        from tests.unit.test_generation_pipeline import run_job

        service, scripted, _ = make_service(tmp_path / "pipeline")
        scripted.verifier_records["*"] = record.as_record()
        job = await run_job(service, n=2)
        assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
        assert job.reason_code == REFUSAL_NAMED_BUDGET


@pytest.mark.asyncio
async def test_edit_and_generation_evaluation_share_the_verification_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch, limit=1)
    claude = resolved.settings.claude
    assert claude is not None
    # Correction's direct verifier reserves this role and evaluation purpose on the same ledger.
    edit = ledger.reserve(
        "edit-verification", "a" * 64, "verification", claude.escalation.budget.usd, USD_CALL
    )
    ledger.dispatch(edit)
    ledger.settle(edit, "succeeded")
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError, match="exhausted"):
            await verifier.verify_generation_live(request)
    assert rows(ledger) == [("edit-verification", "verification", "succeeded", "evaluation")]
    assert not fake.calls and not secret.calls


@pytest.mark.parametrize("text", ["{}{}", "[" * 130 + "]" * 130, '{"checks": []}'])
@pytest.mark.asyncio
async def test_bad_reply_remains_charged_and_unverified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    request = request_of()
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch, message(text))
    record = source.new_record()
    async with session(source, record, request) as verifier:
        with pytest.raises(VisualVerifierError):
            await verifier.verify_generation_live(request)
    assert len(fake.calls) == secret.calls == 1
    assert rows(ledger)[0][1:] == ("verification", "succeeded", "evaluation")
    assert record.calls_ok == 0 and record.failures
    assert text not in str(record.as_record())


@pytest.mark.asyncio
async def test_overlapping_jobs_share_the_final_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = request_of(), request_of(job_id="other-job")
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch, claude_reply(first), limit=1)

    async def verify(job: str, request: Any) -> Any:
        record = source.new_record()
        async with session(source, record, request, job=job) as verifier:
            with suppress(VisualVerifierError):
                await verifier.verify_generation_live(request)
        return record

    results = await asyncio.gather(verify(JOB, first), verify("other-job", second))
    assert len(fake.calls) == secret.calls == len(rows(ledger)) == 1
    assert {record.refusal for record in results} == {None, REFUSAL_NAMED_BUDGET}
    assert results[0].transfers is not results[1].transfers


@pytest.mark.asyncio
async def test_named_generation_attests_without_second_cloud_or_local_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, _, resolved = setup(tmp_path, monkeypatch, claude_reply(request_of()))
    monkeypatch.setattr(
        "image_correction.generation_pipeline_runtime.merged_generation_step", lambda *args: None
    )
    monkeypatch.setattr(
        "image_correction.generation_pipeline_runtime.PromptEnhancer.from_resolved",
        lambda *args, **kwargs: None,
    )
    runtime = requirement_runtime_of(ledger)
    planner_vision = role_settings(resolved, "planner").settings.require_vision()
    runtime.managed_clients.connection_digest = identity_digest(connection_payload(planner_vision))
    runtime.managed_clients.pool = SimpleNamespace(
        maximum_stop_seconds=0.0,
        lease=lambda *args, **kwargs: pytest.fail("composition must not lease the local model"),
    )
    composed = build_production_stages(resolved, requirement_runtime=runtime)
    assert composed._concept_stage is not None
    assert isinstance(composed._verifier_source, NamedClaudeGenerationVerifierSource)
    assert composed._verifier_source._ledger is ledger
    built, _, _ = stages(cloud_authorized=True)
    built._verifier_source = source
    built._count_gate = generation_count_gate(resolved, source=source)
    result = await accept(built, allow_cloud=True)
    assert result.best is not None and result.best.primary_verifier
    assert result.best.verifier_listed
    assert len(fake.calls) == len(rows(ledger)) == 1


@pytest.mark.asyncio
async def test_named_generation_reserves_only_the_authorized_candidate_of_a_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.generation_pipeline import PlanOutcome, StageContext
    from tests.support.generation_media import fixture_media_authority
    from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, generation_candidate
    from tests.unit.generation_pipeline_doubles import GENERATOR, resolved_submission

    source, ledger, fake, secret, resolved = setup(
        tmp_path, monkeypatch, claude_reply(request_of(index=1))
    )
    denied = generation_candidate(0, "blue")
    allowed = generation_candidate(1, "red")
    built, _, _ = stages(verifier_source=source, cloud_authorized=True)
    built._count_gate = generation_count_gate(resolved, source=source)
    ctx = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT_TAGS, None, 2, GENERATOR, None, True),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
        media_authority=fixture_media_authority(
            JOB, LEDGER.original_prompt_sha256, unavailable=(denied.expected_sha256,)
        ),
    )
    result = await built.accept(
        ctx,
        PlanOutcome(LEDGER, None, "claude", MODEL),
        candidates=(denied, allowed),
        references=(),
        cap_reasons=(),
    )
    by_index = {candidate.candidate_index: candidate for candidate in result.ranked}
    assert not by_index[0].passed and by_index[0].verification is None
    assert by_index[1].primary_verifier and by_index[1].verification is not None
    assert len(fake.calls) == secret.calls == len(rows(ledger)) == 1
    record = built.verifier_record(JOB)
    assert record is not None and record["calls_dispatched"] == 1
    await built.aclose()


@pytest.mark.parametrize("failure", ["api", "missing", "extra", "unknown", "partial"])
@pytest.mark.asyncio
async def test_named_generation_failures_cannot_attest_or_fall_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    request = request_of()
    step: Any
    if failure == "api":
        response = httpx2.Response(503, request=httpx2.Request("POST", "https://example.invalid"))
        step = anthropic.APIStatusError("private error", response=response, body=None)
    else:
        reply = json.loads(claude_reply(request).content[0].text)
        if failure == "missing":
            del reply["r0"]
        elif failure == "extra":
            reply["r999"] = reply["r0"]
        elif failure == "unknown":
            reply["r999"] = reply.pop("r0")
        else:
            del reply["r0"]["answer"]
        step = message(json.dumps(reply))
    source, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch, step)
    built, _, _ = stages(cloud_authorized=True)
    built._verifier_source = source
    built._count_gate = generation_count_gate(resolved, source=source)
    result = await accept(built, allow_cloud=True)
    assert result.best is not None
    assert result.best.status is FinalResultStatus.COMPLETED_UNVERIFIED
    assert "visual_verification_missing" in result.best.reason_codes
    assert len(fake.calls) == secret.calls == 1
    assert rows(ledger)[0][2] == ("api_error" if failure == "api" else "succeeded")


@pytest.mark.asyncio
async def test_new_round_uses_fresh_call_identity_and_accumulates_job_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = request_of(), request_of(index=1)
    source, ledger, fake, _, _ = setup(
        tmp_path, monkeypatch, claude_reply(first), claude_reply(second)
    )
    record = source.new_record()
    for request in (first, second):
        async with session(source, record, request) as verifier:
            report = await verifier.verify_generation_live(request)
            assert report.provenance.request_id == request.request_id
    data = record.as_record()
    assert len(fake.calls) == len(rows(ledger)) == 2
    assert data["evaluation_call_ids"] == [row[0] for row in rows(ledger)]
    assert data["calls_ok"] == 2
    assert preflight._checked_block(data, "verifier") == data
    with pytest.raises(preflight._CheckError):
        preflight._checked_block({**data, "route": "primary_cloud"}, "verifier")
    job = {
        "job_id": JOB,
        "record": {"generation": {"produced": 2, "candidates": [{"index": 0}, {"index": 1}]}},
    }
    monkeypatch.setattr(
        preflight,
        "_recorded_identity",
        lambda *_: ({"provider": "claude", "model": MODEL}, data, "job"),
    )
    profile = preflight.ProfileView("a" * 64, "claude", MODEL, named_verifier_window=WINDOW)
    assert preflight.check_verifier(job, tmp_path, None, profile)["calls_ok"] == 2
    job["job_id"] = "another-job"
    with pytest.raises(preflight._CheckError, match="verifier_calls_unattributed"):
        preflight.check_verifier(job, tmp_path, None, profile)


@pytest.mark.parametrize("stale", ["path", "budget"])
@pytest.mark.asyncio
async def test_foreign_named_ledger_is_refused_without_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stale: str
) -> None:
    compose = claude_runtime.claude_stage_client_from_settings
    _, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch)
    assert resolved.settings.claude is not None
    configured = resolved.settings.claude.ledger
    if stale == "path":
        changed = configured.model_copy(
            update={"path": "runs/other-fixture.sqlite3", "reader_window": "other-fixture"}
        )
    else:
        changed = configured.model_copy(
            update={"max_successful_calls": configured.max_successful_calls + 1}
        )
    if stale == "budget":
        with pytest.raises(ClaudeLedgerError):
            ClaudeCallLedger(resolved.project_paths, changed)
        return
    foreign = ClaudeCallLedger(resolved.project_paths, changed)
    source = NamedClaudeGenerationVerifierSource(resolved, ledger=foreign)

    def foreign_client(profile: Any, *, ledger: Any) -> Any:
        return compose(profile, ledger=ledger, secret_loader=secret)

    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", foreign_client)
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError, match="setup was refused"):
            await verifier.verify_generation_live(request)
    assert rows(foreign) == rows(ledger) == [] and not fake.calls and not secret.calls


def test_named_manifest_must_match_pinned_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, ledger, _, secret, resolved = setup(tmp_path, monkeypatch)
    with (tmp_path / MANIFEST).open("ab") as stream:
        stream.write(b" ")
    with pytest.raises(ClaudeSetupError):
        NamedClaudeGenerationVerifierSource(resolved, ledger=ledger)
    assert rows(ledger) == [] and not secret.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("backend_limit", [False, True])
async def test_image_count_refusal_has_no_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend_limit: bool
) -> None:
    request = request_of()
    references = tuple(
        VerificationReference(
            reference_id=name,
            image=reference_item(name, "blue", (request.requirements[0].requirement_id,)).image,
            role_description="prop",
            requirement_ids=(request.requirements[0].requirement_id,),
        )
        for name in ("first", "second")
    )
    request = request.model_copy(update={"references": references})
    source, ledger, fake, secret, resolved = setup(
        tmp_path,
        monkeypatch,
        overrides=None if backend_limit else {f"generation_pipeline.{SELECTOR}.max_images": 2},
        verifier_backend_capacity=2 if backend_limit else None,
    )
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError) as raised:
            await verifier.verify_generation_live(request)
    assert raised.value.code == "visual_image_count_exceeded"
    if backend_limit:
        assert raised.value.reason == "vlm_backend_capability_missing"
        from image_correction.visual_composition import visual_verifier_settings_from_runtime

        settings = visual_verifier_settings_from_runtime(
            resolved.settings,
            selection=resolved.settings.generation_verification,
            verifier_role="generation_verifier",
        )
        at_limit = request.model_copy(update={"references": references[:1]})
        call = VisualVerifier(tmp_path, settings, ScriptedTransport()).build_generation_call(
            at_limit
        )
        assert len(call.images) == 2
    assert rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.asyncio
async def test_dispatched_cancellation_is_charged_and_closes_the_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch, limit=1)
    entered = asyncio.Event()

    async def waiting(**kwargs: Any) -> Any:
        fake.calls.append(kwargs)
        entered.set()
        await asyncio.Future()

    monkeypatch.setattr(fake, "create", waiting)
    request, next_request = request_of(), request_of(index=1)
    async with session(source, source.new_record(), request, next_request) as verifier:
        running = asyncio.create_task(verifier.verify_generation_live(request))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
        finally:
            running.cancel()
            with pytest.raises(asyncio.CancelledError):
                await running
        with pytest.raises(VisualVerifierError, match="exhausted"):
            await verifier.verify_generation_live(next_request)
    assert rows(ledger)[0][1:] == ("verification", "ambiguous", "evaluation")
    assert fake.closed and len(fake.calls) == secret.calls == 1


@pytest.mark.asyncio
async def test_expired_candidate_deadline_has_no_reservation_or_credential_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch)
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError):
            await verifier.verify_generation_live(request, deadline_monotonic=time.monotonic() - 1)
    assert rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.asyncio
async def test_candidate_deadline_interrupts_dispatched_call_before_client_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch, 30)
    assert resolved.settings.claude is not None
    assert resolved.settings.claude.request_timeout_seconds > 3
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError):
            await asyncio.wait_for(
                verifier.verify_generation_live(request, deadline_monotonic=time.monotonic() + 3),
                timeout=6,
            )
    assert rows(ledger)[0][1:] == ("verification", "ambiguous", "evaluation")
    assert fake.closed and len(fake.calls) == secret.calls == 1


@pytest.mark.asyncio
async def test_session_rechecks_attester_after_source_construction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, resolved = setup(tmp_path, monkeypatch)
    settings = resolved.settings
    pipeline = settings.generation_pipeline
    selected = settings.named_generation_verification
    assert pipeline is not None and selected is not None
    changed = pipeline.model_copy(
        update={SELECTOR: selected.model_copy(update={"attesting_providers": ("local",)})}
    )
    object.__setattr__(
        resolved, "settings", settings.model_copy(update={"generation_pipeline": changed})
    )
    request = request_of()
    before = ledger._path.read_bytes()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError) as raised:
            await verifier.verify_generation_live(request)
    assert raised.value.code == REFUSAL_VERIFIER_NOT_LISTED
    assert ledger._path.read_bytes() == before
    assert rows(ledger) == [] and not fake.calls and not secret.calls


def test_evaluation_error_stop_is_shared_with_other_roles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, ledger, _, _, resolved = setup(
        tmp_path, monkeypatch, overrides={"claude.ledger.max_api_errors": 1}
    )
    claude = resolved.settings.claude
    assert claude is not None
    usd = claude.escalation.budget.usd
    reservation = ledger.reserve("verify-error", "a" * 64, "verification", usd, USD_CALL)
    ledger.dispatch(reservation)
    ledger.settle(reservation, "api_error")
    with pytest.raises(ClaudeBudgetExhaustedError):
        ledger.reserve("planner-refused", "b" * 64, "planner", usd, USD_CALL)
    assert len(rows(ledger)) == 1


@pytest.mark.asyncio
async def test_usd_refusal_has_no_reservation_or_credential_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = raw_profile()
    credit = raw["claude"]["escalation"]["budget"]["usd"]["monthly_credit_usd"]
    source, ledger, fake, secret, _ = setup(
        tmp_path,
        monkeypatch,
        overrides={"claude.escalation.budget.usd.monthly_credit_usd": dict.fromkeys(credit, 0.0)},
    )
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError, match="exhausted"):
            await verifier.verify_generation_live(request)
    assert rows(ledger) == [] and not fake.calls and not secret.calls


@pytest.mark.asyncio
async def test_client_with_wrong_model_cannot_construct_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, ledger, fake, secret, _ = setup(tmp_path, monkeypatch)
    configured = claude_runtime.claude_stage_client_from_settings

    def wrong_model(*args: Any, **kwargs: Any) -> Any:
        stage = configured(*args, **kwargs)
        stage.settings = stage.settings.model_copy(update={"model_id": "claude-wrong"})
        return stage

    monkeypatch.setattr(claude_runtime, "claude_stage_client_from_settings", wrong_model)
    request = request_of()
    async with session(source, source.new_record(), request) as verifier:
        with pytest.raises(VisualVerifierError, match="setup was refused"):
            await verifier.verify_generation_live(request)
    assert rows(ledger) == [] and not fake.calls and not secret.calls
