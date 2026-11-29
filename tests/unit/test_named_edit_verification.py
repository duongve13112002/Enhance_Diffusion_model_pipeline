"""Named edit authority tests with synthetic images and an owned, offline ledger."""

from __future__ import annotations

import asyncio
import copy
import io
import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import claude_runtime
from image_correction.claude_arm_manifest import named_primary_manifest_document
from image_correction.claude_call_ledger import ClaudeLedgerError, read_named_edit_counts
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeImage
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.named_edit_manifest import (
    ArtifactPin,
    NamedEditJob,
    NamedEditManifest,
    NamedEditSettings,
    create_edit_document,
    edit_document,
    load_edit_manifest,
    sha256,
    validate_edit_capacity,
    window_identity,
)
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    EditSourceBinding,
    admit_edit_call,
    admit_edit_source,
    bind_edit_candidate,
    bind_edit_source,
    named_edit_call_id,
)
from image_correction.secrets import SecretLoader
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, FakeFactory, paths, request
from tests.unit.test_named_generation_verifier import MANIFEST, raw_profile

CASE = "case-a"
PROMPT = "Đổi thành màu đỏ."
SOURCE_PATH = "data/source.png"
EDIT_MANIFEST = "configs/edit-jobs.json"


def png(color: str) -> bytes:
    buffer = io.BytesIO()
    with Image.new("RGB", (32, 32), color) as image:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def checked_image(label: str, data: bytes) -> ClaudeImage:
    return ClaudeImage(label, label.lower(), "image/png", 32, 32, sha256(data), data)


def write(root: Path, relative: str, data: bytes) -> ArtifactPin:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return ArtifactPin(path=relative, sha256=sha256(data))


def register(
    root: Path,
    block: NamedEditSettings,
    jobs: list[NamedEditJob],
    *,
    path: str = EDIT_MANIFEST,
) -> NamedEditSettings:
    manifest = NamedEditManifest.model_validate(
        {
            "schema": "claude-named-edit-manifest-v1",
            "authorizing_decision": block.authorizing_decision,
            "window": block.window,
            "slots": block.slots,
            "jobs": jobs,
        }
    )
    from image_correction.paths import ProjectPaths

    digest = create_edit_document(ProjectPaths(root), path, {"configs"}, manifest)
    return block.model_copy(update={"manifest": ArtifactPin(path=path, sha256=digest)})


@pytest.fixture
def owned_edit(tmp_path: Path) -> tuple[ResolvedRuntimeSettings, bytes, bytes]:
    source, candidate = png("black"), png("red")
    write(tmp_path, SOURCE_PATH, source)
    approval = write(
        tmp_path,
        "data/approval.json",
        json.dumps(
            {
                "schema": "r3-e2e-edit-source-approval/1",
                "approved_by": "fixture-owner",
                "approved_at": "2026-11-29T09:43:36+07:00",
                "entries": [
                    {
                        "case_id": CASE,
                        "source_image": SOURCE_PATH,
                        "source_sha256": sha256(source),
                        "origin": "codex-image-tool",
                        "approved": True,
                    }
                ],
            }
        ).encode(),
    )
    raw = raw_profile(limit=5)
    generated = RuntimeSettings.model_validate(raw)
    assert generated.claude is not None
    grant = generated.claude.escalation.named_primary_roles
    assert grant is not None
    window = window_identity(generated)
    generation_manifest = write(
        tmp_path,
        MANIFEST,
        named_primary_manifest_document(
            grant.authorizing_decision,
            [("generate", sha256(b"generation fixture"))],
            generated.claude,
        ),
    )
    raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = (
        generation_manifest.sha256
    )
    generation = write(tmp_path, "configs/generation.json", json.dumps(raw).encode())
    block = NamedEditSettings.model_validate(
        {
            "authorizing_decision": "fixture-decision",
            "window": window,
            "editor_route": "fixture-editor",
            "diagnostic_directory": "runs/diagnostics",
            "manifest": {"path": EDIT_MANIFEST, "sha256": "0" * 64},
            "approvals": [approval],
            "generation_profile": generation,
            "slots": [
                {
                    "arm": "flux",
                    "planner": 2,
                    "readers": {"reviewed_second_reader": 1},
                    "verification": 2,
                },
                {"arm": "codex", "planner": 0, "readers": {}, "verification": 1},
            ],
        }
    )
    jobs = [
        NamedEditJob(
            mode="edit",
            arm=grant.arm,
            case_id=CASE,
            source_sha256=sha256(source),
            prompt_sha256=sha256(PROMPT.encode()),
            approval_sha256=approval.sha256,
        )
        for grant in block.slots
    ]
    block = register(tmp_path, block, jobs)
    # This fixture tests the booking handoff below the profile validator. Generation's
    # configuration and authorization files are real, with project-owned doubles only.
    correction = SimpleNamespace(
        service=SimpleNamespace(max_image_bytes=65_536, max_image_pixels=4096),
        store=SimpleNamespace(
            artifact_root="runs/correction-store", database_path="data/correction-store.sqlite3"
        ),
    )
    edit = generated.model_copy(
        update={
            "verification": generated.generation_verification,
            "generation_pipeline": None,
            "named_edit_verification": block,
            "correction": correction,
        }
    )
    resolved = ResolvedRuntimeSettings(edit, paths(tmp_path), {}, {}, {})
    return resolved, source, candidate


def admit(resolved: ResolvedRuntimeSettings, source: bytes, **options: Any) -> EditSourceBinding:
    values: dict[str, Any] = {
        "arm": "flux",
        "owner": "run-a",
        "allow_cloud": True,
        "source": source,
        "original_prompt": PROMPT,
    }
    return admit_edit_source(resolved, **(values | options))


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    cloud=st.sampled_from([True, False, 1, "true", None]),
    source_matches=st.booleans(),
    prompt_matches=st.booleans(),
    case_matches=st.booleans(),
)
def test_source_admission_is_conjunctive(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    cloud: object,
    source_matches: bool,
    prompt_matches: bool,
    case_matches: bool,
) -> None:
    resolved, source, candidate = owned_edit
    kwargs = {
        "allow_cloud": cloud,
        "original_prompt": PROMPT if prompt_matches else PROMPT + "\n",
        "case_id": CASE if case_matches else "case-b",
    }
    if cloud is True and source_matches and prompt_matches and case_matches:
        assert admit(resolved, source, **kwargs).job.case_id == CASE
    else:
        with pytest.raises(ClaudeSetupError):
            admit(resolved, source if source_matches else candidate, **kwargs)


@pytest.mark.parametrize(
    "invalid",
    [
        "cloud",
        "attester",
        "model",
        "window",
        "deadline",
        "round",
        "candidate",
        "missing_binding",
        "wrong_arm",
        "role",
    ],
)
@pytest.mark.asyncio
async def test_refusal_never_constructs_ledger_or_client(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
    invalid: str,
) -> None:
    resolved, source, candidate = owned_edit
    bound_source = admit(resolved, source, arm="codex" if invalid == "wrong_arm" else "flux")
    proof = EditCandidateBinding(
        bound_source, sha256(candidate), sha256(b"plan"), 2 if invalid == "round" else 0
    )
    stage_request = request(
        role="verification",
        images=(
            checked_image("SOURCE", source),
            checked_image("CANDIDATE", source if invalid == "candidate" else candidate),
        ),
    )
    old = resolved.settings
    if invalid == "cloud":
        resolved = replace(
            resolved,
            settings=old.model_copy(
                update={
                    "policy": old.policy.model_copy(update={"allow_cloud": False}),
                }
            ),
        )
    if invalid in {"attester", "model"}:
        field = (
            {"attesting_providers": ("local",)} if invalid == "attester" else {"model_id": "other"}
        )
        resolved = replace(
            resolved,
            settings=old.model_copy(
                update={
                    "verification": old.verification.model_copy(update=field),
                }
            ),
        )
    if invalid == "window":
        proof = replace(proof, source=replace(bound_source, window="wrong-window"))
    if invalid == "role":
        stage_request = replace(stage_request, role="reader")

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("unregistered call constructed a real stage client")

    monkeypatch.setattr(claude_runtime, "_stage_client", forbidden)
    adapter = NamedEditStageClient(resolved, phase="verification")
    deadline = time.monotonic() + (-1 if invalid == "deadline" else 30)
    with (
        bind_edit_source(bound_source),
        bind_edit_candidate(None if invalid == "missing_binding" else proof),
        pytest.raises(ClaudeSetupError),
    ):
        await adapter.complete(stage_request, dict, deadline=deadline)


@pytest.mark.asyncio
async def test_named_slots_reserve_before_credentials_and_send_the_original_bytes(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    import base64

    resolved, source, candidate = owned_edit
    stage: Final = "verification"
    fake = FakeClient()
    loader = DummySecretLoader()
    adapter = NamedEditStageClient(
        resolved,
        phase=stage,
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    request_a = request(
        role=stage,
        images=(
            checked_image("SOURCE", source),
            checked_image("CANDIDATE", candidate),
        ),
    )
    request_b = replace(
        request_a,
        images=(
            checked_image("SOURCE", source),
            checked_image("CANDIDATE", png("blue")),
        ),
    )

    async def send(stage_request: Any, owner: str) -> Any:
        source_binding = admit(resolved, source, owner=owner)
        candidate_binding = EditCandidateBinding(
            source_binding,
            stage_request.images[1].sha256,
            sha256(b"plan"),
            0,
        )
        with bind_edit_candidate(candidate_binding):
            return await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    outcomes = await asyncio.gather(
        send(request_a, "run-a"), send(request_b, "run-b"), return_exceptions=True
    )
    if all(isinstance(value, BaseException) for value in outcomes):
        raise outcomes[0]
    assert sum(isinstance(value, ClaudeLedgerError) for value in outcomes) == 1, outcomes
    assert loader.calls == len(fake.calls) == 1
    assert fake.closed
    images = [
        item["source"]
        for item in fake.calls[0]["messages"][0]["content"]
        if item["type"] == "image"
    ]
    assert base64.b64decode(images[0]["data"]) == source
    assert base64.b64decode(images[1]["data"]) in {candidate, request_b.images[1].data}
    assert resolved.settings.claude is not None
    ledger = resolved.settings.claude.ledger
    assert read_named_edit_counts(resolved.project_paths.root / ledger.path, ledger) == {
        "verification_succeeded": 1,
    }


def test_planner_repair_reader_and_round_slots_use_disjoint_ids(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, source, candidate = owned_edit
    bound = admit(resolved, source)
    deadline = time.monotonic() + 30
    with bind_edit_source(bound):
        slots = {
            admit_edit_call(resolved, request(), phase="planner", deadline=deadline)[0],
            admit_edit_call(
                resolved, request(attempt="repair"), phase="planner", deadline=deadline
            )[0],
            admit_edit_call(
                resolved,
                request(role="reader"),
                phase="reader",
                deadline=deadline,
                reader="reviewed_second_reader",
            )[0],
        }
        with pytest.raises(ClaudeSetupError, match="slot"):
            admit_edit_call(
                resolved,
                request(role="reader"),
                phase="reader",
                deadline=deadline,
                reader="model_text_reader",
            )
    assert len(slots) == 3
    assert bound == admit(resolved, source)
    assert named_edit_call_id(bound, "verification", 0, None) == named_edit_call_id(
        admit(resolved, source, owner="another-run"), "verification", 0, None
    )
    assert named_edit_call_id(bound, "verification", 0, None) != named_edit_call_id(
        bound, "verification", 1, None
    )
    assert candidate != source


def test_generation_headroom_is_checked_before_edit_registration(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    current = resolved.settings
    block = current.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    grants = [item.model_copy(update={"readers": {}}) for item in block.slots]
    adjusted = register(
        resolved.project_paths.root,
        block.model_copy(update={"slots": tuple(grants)}),
        list(manifest.jobs),
        path="configs/edit-fits.json",
    )
    validate_edit_capacity(
        resolved.project_paths, current.model_copy(update={"named_edit_verification": adjusted})
    )
    assert current.claude is not None
    reader_ceiling = current.claude.ledger.role_limits.reader
    assert reader_ceiling is not None
    readers = grants.copy()
    readers[0] = readers[0].model_copy(
        update={"readers": {"reviewed_second_reader": reader_ceiling + 1}}
    )
    over_readers = register(
        resolved.project_paths.root,
        block.model_copy(update={"slots": tuple(readers)}),
        list(manifest.jobs),
        path="configs/edit-reader-over.json",
    )
    with pytest.raises(ValueError, match="reader ceiling"):
        validate_edit_capacity(
            resolved.project_paths,
            current.model_copy(update={"named_edit_verification": over_readers}),
        )


@pytest.mark.parametrize("excess", [0, 1], ids=["at-ceiling", "one-over-ceiling"])
def test_shared_verification_slot_boundary(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes], excess: int
) -> None:
    resolved, _, _ = owned_edit
    current = resolved.settings
    block = current.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    flux, codex = block.slots
    # One generation slot plus one Codex slot leaves three slots for FLUX at the ceiling.
    adjusted = register(
        resolved.project_paths.root,
        block.model_copy(
            update={"slots": (flux.model_copy(update={"verification": 3 + excess}), codex)}
        ),
        list(manifest.jobs),
        path="configs/edit-boundary.json",
    )
    settings = current.model_copy(update={"named_edit_verification": adjusted})
    if excess:
        with pytest.raises(ValueError, match="verification ceiling"):
            validate_edit_capacity(resolved.project_paths, settings)
    else:
        validate_edit_capacity(resolved.project_paths, settings)


@pytest.mark.parametrize(
    "payload",
    [
        b"\xef\xbb\xbf{}",
        b'{"key":1,"key":2}',
        b'{"key":NaN}',
        b"[" * 100 + b"]" * 100,
        b" " * 262_145,
    ],
    ids=["bom", "duplicate", "constant", "depth", "byte_limit"],
)
def test_registration_json_refuses_unbounded_or_ambiguous_documents(payload: bytes) -> None:
    with pytest.raises(ValueError):
        edit_document(payload)


def test_registration_refuses_duplicate_cases_and_other_schemas(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    block = resolved.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    raw = manifest.model_dump(mode="json", by_alias=True)
    for variation in [
        raw | {"jobs": [*raw["jobs"], raw["jobs"][0]]},
        raw | {"schema": "claude-named-primary-manifest-v1"},
        raw | {"extra": True},
        raw | {"jobs": [*raw["jobs"], copy.copy(raw["jobs"][0]) | {"case_id": "case-b"}]},
    ]:
        with pytest.raises(ValueError):
            NamedEditManifest.model_validate(variation)


def test_approvals_are_independent_and_case_bound(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    block = resolved.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    wrong = [
        job.model_copy(update={"approval_sha256": sha256(b"another approval")})
        for job in manifest.jobs
    ]
    root = resolved.project_paths.root
    altered = register(root, block, wrong, path="configs/wrong-source-approval.json")
    with pytest.raises(ValueError, match="no matching source approval"):
        load_edit_manifest(resolved.project_paths, altered)
    raw = (root / block.approvals[0].path).read_bytes()
    duplicate = write(root, "data/duplicate-approval.json", raw + b" ")
    with pytest.raises(ValueError, match="approvals overlap"):
        load_edit_manifest(
            resolved.project_paths,
            block.model_copy(update={"approvals": (*block.approvals, duplicate)}),
        )


@pytest.fixture
def codex_index(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]]:
    from image_correction.codex_edit_verification import CodexIntakeIndex

    resolved, source, candidate = owned_edit
    block = resolved.settings.named_edit_verification
    assert block is not None
    root = resolved.project_paths.root
    candidate_pin = write(root, "runs/codex/edit.png", candidate)
    receipt = write(
        root,
        "runs/codex/edit.json",
        json.dumps(
            {
                "schema": "codex-edit-receipt-v1",
                "case_id": CASE,
                "arm": "codex",
                "mode": "edit",
                "status": "ok",
                "source_sha256": sha256(source),
                "original_prompt": PROMPT,
                "candidate_sha256": candidate_pin.sha256,
                "width": 32,
                "height": 32,
            }
        ).encode(),
    )
    plan = write(
        root,
        "runs/diagnostics/plans/flux.case-a.json",
        json.dumps(
            {
                "schema": "named-edit-frozen-plan-v1",
                "case_id": CASE,
                "source_sha256": sha256(source),
                "prompt_sha256": sha256(PROMPT.encode()),
                "manifest_sha256": block.manifest.sha256,
                "plan_sha256": sha256(b"frozen plan"),
                "planner_provider_id": "claude",
                "planner_model_id": "claude-haiku-5-5",
                "requirements": [
                    {
                        "requirement_id": "color",
                        "kind": "attribute",
                        "text": "Make it red.",
                        "mandatory": True,
                    }
                ],
                "mandatory_ids": ["color"],
                "preservation_goals": [],
                "count_source_references": [],
            }
        ).encode(),
    )
    pins = {"candidate": candidate_pin, "receipt": receipt, "plan": plan}
    index = CodexIntakeIndex.model_validate(
        {
            "schema": "codex-edit-intake-v1",
            "manifest_sha256": block.manifest.sha256,
            "rows": [
                {
                    "case_id": CASE,
                    "source_sha256": sha256(source),
                    "prompt_sha256": sha256(PROMPT.encode()),
                    **pins,
                }
            ],
        }
    )
    path = "runs/codex/intake.json"
    digest = create_edit_document(resolved.project_paths, path, {"runs"}, index)
    with pytest.raises(FileExistsError):
        create_edit_document(resolved.project_paths, path, {"runs"}, index)
    return resolved, ArtifactPin(path=path, sha256=digest), pins


@pytest.mark.parametrize("field", ["candidate", "receipt", "index", "plan"])
def test_codex_intake_rehashes_each_pinned_artifact(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    field: str,
) -> None:
    from image_correction.codex_edit_verification import bind_codex_intake

    resolved, index, pins = codex_index
    bound = bind_codex_intake(resolved, index, CASE)
    assert bound is not None
    assert bound.binding.source.job.arm == "codex"
    assert bound.binding.candidate_sha256 == sha256(bound.request.candidate.data)
    assert bind_codex_intake(resolved, index, "unregistered") is None
    path = resolved.project_paths.root / (index if field == "index" else pins[field]).path
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="digest mismatch"):
        bind_codex_intake(resolved, index, CASE)


@pytest.mark.parametrize(
    ("target", "field", "value"),
    [
        ("receipt", "arm", "flux"),
        ("receipt", "case_id", "case-b"),
        ("receipt", "status", "no-op"),
        ("receipt", "mode", "generate"),
        ("receipt", "width", 33),
        ("receipt", "original_prompt", PROMPT + "\r\n"),
        ("plan", "case_id", "case-b"),
        ("plan", "requirements", []),
        ("plan", "mandatory_ids", ["another"]),
    ],
)
def test_codex_intake_rejects_foreign_or_incomplete_evidence_even_when_repinned(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    target: str,
    field: str,
    value: object,
) -> None:
    from image_correction.codex_edit_verification import bind_codex_intake

    resolved, index, pins = codex_index
    root = resolved.project_paths.root
    artifact = pins[target]
    altered = json.loads((root / artifact.path).read_bytes()) | {field: value}
    pinned = write(root, artifact.path, json.dumps(altered).encode())
    index_data = json.loads((root / index.path).read_bytes())
    index_data["rows"][0][target] = pinned.model_dump()
    index = write(root, index.path, json.dumps(index_data).encode())
    with pytest.raises(ValueError):
        bind_codex_intake(resolved, index, CASE)


@pytest.mark.asyncio
async def test_codex_diagnostic_is_create_only_and_never_attests(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.codex_edit_verification import DIAGNOSTIC_LABEL, run_codex_diagnostic

    resolved, index, _ = codex_index

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("a deferred diagnostic constructed a stage client")

    monkeypatch.setattr(claude_runtime, "_stage_client", forbidden)
    result = await run_codex_diagnostic(resolved, index, "missing-case")
    assert result["attests"] is False and result["label"] == DIAGNOSTIC_LABEL
    assert result["status"] == "deferred"
    assert {"accepted", "passed", "pipeline_passed"}.isdisjoint(result)
    with pytest.raises(FileExistsError):
        await run_codex_diagnostic(resolved, index, "missing-case")


def test_named_edit_inline_and_ordinary_constructors_are_refused(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport

    resolved, _, _ = owned_edit

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("the unguarded path attempted to compose its client")

    monkeypatch.setattr(claude_runtime, "_stage_client", forbidden)
    with pytest.raises(ClaudeSetupError, match="guarded_client"):
        claude_runtime.claude_stage_client_from_settings(resolved)
    transport = ClaudeVisualVerifierTransport(
        NamedEditStageClient(resolved, phase="verification"),
        allow_cloud=True,
    )
    try:
        with pytest.raises(ValueError, match="inline identity"):
            transport.complete_inline(
                system_text="system",
                user_text="request",
                images=(),
                owner_run_id="job",
                response_schema={},
            )
    finally:
        transport.close()


def test_edit_only_ui_receives_no_named_generation_grant() -> None:
    from tests.unit.test_ui_named_window_755 import entry, serve_module

    entry_for_edit = entry("798", ("edit",))
    assert serve_module()._named_window_reading(entry_for_edit, object(), "798") is None


def test_round_checks_have_one_slot_per_paid_phase() -> None:
    from image_correction.named_edit_verification import named_edit_visual_slot

    assert [
        named_edit_visual_slot(suffix)
        for suffix in (
            "",
            "pass-2",
            "whole-2",
            "pass-3",
            "whole-3",
        )
    ] == list(range(5))
    with pytest.raises(ClaudeSetupError):
        named_edit_visual_slot("pass-1")


@pytest.mark.asyncio
async def test_named_planner_and_reader_use_evaluation_roles(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    from image_correction.claude_call_ledger import ClaudeCallLedger

    resolved, source, _ = owned_edit
    planner_output = FakeClient()
    reader_output = FakeClient()
    loader = DummySecretLoader()
    planner = NamedEditStageClient(
        resolved,
        phase="planner",
        client_factory=FakeFactory(planner_output),
        secret_loader=cast(SecretLoader, loader),
    )
    reader = NamedEditStageClient(
        resolved,
        phase="reader",
        reader="reviewed_second_reader",
        client_factory=FakeFactory(reader_output),
        secret_loader=cast(SecretLoader, loader),
    )
    with bind_edit_source(admit(resolved, source)):
        await planner.complete(request(), dict, deadline=time.monotonic() + 30)
        await reader.complete(request(role="reader"), dict, deadline=time.monotonic() + 30)
    assert loader.calls == 2
    assert resolved.settings.claude is not None
    ledger = resolved.settings.claude.ledger
    assert read_named_edit_counts(resolved.project_paths.root / ledger.path, ledger) == {
        "planner_succeeded": 1,
        "reader_succeeded": 1,
    }
    observed = ClaudeCallLedger(resolved.project_paths, ledger)
    assert observed.escalation_counts()["successful_24h"] == 0


@pytest.mark.asyncio
async def test_cancelled_named_slot_is_not_available_to_a_resumed_job(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    from threading import Event

    started = Event()
    released = Event()

    class WaitingKey(DummySecretLoader):
        def load(self, configured_path: str) -> Any:
            started.set()
            assert released.wait(30)
            return super().load(configured_path)

    resolved, source, _ = owned_edit
    loader = WaitingKey()
    fake = FakeClient()
    stage = NamedEditStageClient(
        resolved,
        phase="planner",
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    with bind_edit_source(admit(resolved, source)):
        task = asyncio.create_task(stage.complete(request(), dict, deadline=time.monotonic() + 30))
        try:
            assert await asyncio.to_thread(started.wait, 30)
            task.cancel()
        finally:
            released.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not fake.calls
    assert resolved.settings.claude is not None
    ledger = resolved.settings.claude.ledger
    assert read_named_edit_counts(resolved.project_paths.root / ledger.path, ledger) == {
        "planner_cancelled": 1,
    }
    with (
        bind_edit_source(admit(resolved, source, owner="resumed")),
        pytest.raises(ClaudeLedgerError),
    ):
        await stage.complete(request(), dict, deadline=time.monotonic() + 30)
    assert loader.calls == 1


@pytest.mark.asyncio
async def test_shared_error_stop_refuses_named_slot_before_credentials(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.requirement_planner import PlannerProviderError
    from tests.unit.claude_fixtures import USD_CALL

    resolved, source, _ = owned_edit
    claude = resolved.settings.claude
    assert claude is not None
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    for index in range(claude.ledger.max_api_errors):
        row = ledger.reserve(
            f"prior-arm-{index}",
            sha256(b"prior transport"),
            "verification",
            claude.escalation.budget.usd,
            USD_CALL,
        )
        ledger.settle(row, "api_error")
    loader = DummySecretLoader()
    fake = FakeClient()
    binding = admit(resolved, source)
    planner = NamedEditStageClient(
        resolved,
        phase="planner",
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    with bind_edit_source(binding), pytest.raises(PlannerProviderError):
        await planner.complete(request(), dict, deadline=time.monotonic() + 30)
    assert loader.calls == 0 and not fake.calls
