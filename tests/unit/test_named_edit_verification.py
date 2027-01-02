"""Named edit authority tests with synthetic images and an owned, offline ledger."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import io
import json
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from typing import Any, Final, cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import claude_runtime
from image_correction.claude_arm_manifest import named_primary_manifest_document
from image_correction.claude_call_ledger import (
    ClaudeCallLedger,
    ClaudeLedgerError,
    ClaudeNamedEditSlotReservedError,
    read_named_edit_counts,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import (
    ClaudeImage,
    ClaudeImageTransferError,
    ClaudePreDispatchError,
    ClaudeStageClient,
)
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.claude_settings import CLAUDE_NAMED_EDIT_PROFILE_CONTEXT, ClaudeSettings
from image_correction.config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.image_generation import MAX_CANDIDATES_PER_JOB
from image_correction.named_edit_manifest import (
    ArtifactPin,
    NamedEditJob,
    NamedEditManifest,
    NamedEditSettings,
    NamedEditSlots,
    create_edit_document,
    edit_document,
    load_edit_manifest,
    read_edit_artifact,
    sha256,
    validate_edit_capacity,
    window_identity,
)
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    EditSourceBinding,
    admit_edit_call,
    admit_edit_source,
    bind_edit_audit_slot,
    bind_edit_candidate,
    bind_edit_source,
    named_edit_call_id,
    validate_named_edit_profile,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader
from image_correction.visual_verifier import VisualVerifierError
from image_correction.vlm_backends import bound_backend
from tests.support.vlm_backend_profiles import (
    bind_role_to_cloud,
    with_claude_planner,
)
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, FakeFactory, paths, request
from tests.unit.test_gemini_vlm_provider import (
    FakeClient as GeminiFakeClient,
)
from tests.unit.test_gemini_vlm_provider import (
    response as gemini_response,
)
from tests.unit.test_missing_object_placement import LIMITS
from tests.unit.test_named_generation_verifier import MANIFEST, SELECTOR, raw_profile
from tests.unit.test_reviewed_ledger_simulation import _settings as planner_settings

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


def test_named_edit_artifact_read_does_not_allocate_the_configured_limit(tmp_path: Path) -> None:
    data = png("blue")
    write(tmp_path, SOURCE_PATH, data)
    paths = ProjectPaths(tmp_path)

    assert read_edit_artifact(paths, SOURCE_PATH, {"data"}, 2**100) == data
    assert read_edit_artifact(paths, SOURCE_PATH, {"data"}, len(data)) == data
    with pytest.raises(ValueError, match="named edit artifact exceeds its byte limit"):
        read_edit_artifact(paths, SOURCE_PATH, {"data"}, len(data) - 1)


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
    digest = create_edit_document(ProjectPaths(root), path, {"configs"}, manifest)
    return block.model_copy(update={"manifest": ArtifactPin(path=path, sha256=digest)})


def _make_owned_edit(
    tmp_path: Path,
    *,
    source: bytes | None = None,
    candidate: bytes | None = None,
    max_edge_px: int | None = None,
    max_transfer_bytes: int | None = None,
    min_edge_px: int | None = None,
    max_total_image_bytes: int | None = None,
    max_image_pixels: int = 4096,
    max_image_bytes: int = 65_536,
) -> tuple[ResolvedRuntimeSettings, bytes, bytes]:
    source_data = png("black") if source is None else source
    candidate_data = png("red") if candidate is None else candidate
    write(tmp_path, SOURCE_PATH, source_data)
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
                        "source_sha256": sha256(source_data),
                        "origin": "codex-image-tool",
                        "approved": True,
                    }
                ],
            }
        ).encode(),
    )
    raw = raw_profile(limit=5)
    if max_edge_px is not None:
        raw["claude"]["image_transfer"]["max_edge_px"] = max_edge_px
    if max_transfer_bytes is not None:
        raw["claude"]["image_transfer"]["max_transfer_bytes"] = max_transfer_bytes
    if min_edge_px is not None:
        raw["claude"]["image_transfer"]["min_edge_px"] = min_edge_px
    if max_total_image_bytes is not None:
        raw["claude"]["max_total_image_bytes"] = max_total_image_bytes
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
            source_sha256=sha256(source_data),
            prompt_sha256=sha256(PROMPT.encode()),
            approval_sha256=approval.sha256,
        )
        for grant in block.slots
    ]
    block = register(tmp_path, block, jobs)
    # This fixture tests the booking handoff below the profile validator. Generation's
    # configuration and authorization files are real, with project-owned doubles only.
    correction = SimpleNamespace(
        service=SimpleNamespace(
            enabled=True, max_image_bytes=max_image_bytes, max_image_pixels=max_image_pixels
        ),
        review=SimpleNamespace(mode="automatic"),
        store=SimpleNamespace(
            artifact_root="runs/correction-store", database_path="data/correction-store.sqlite3"
        ),
    )
    edit_claude = copy.deepcopy(raw["claude"])
    edit_claude["escalation"].pop("named_primary_roles")
    edit_claude["escalation"]["enabled"] = False
    # The booking double moves the already validated named verifier to edit. Its candidate
    # counter runs inside that verdict call, so both roles use the same real backend identity.
    bindings = generated.vlm_role_backends
    assert bindings is not None and bindings.generation_verifier is not None
    edit = generated.model_copy(
        update={
            "verification": generated.generation_verification,
            "generation_pipeline": None,
            "vlm_role_backends": bindings.model_copy(
                update={
                    "edit_verifier": bindings.generation_verifier,
                    "count": bindings.generation_verifier,
                }
            ),
            "named_edit_verification": block,
            "correction": correction,
            "claude": ClaudeSettings.model_validate(
                edit_claude, context=CLAUDE_NAMED_EDIT_PROFILE_CONTEXT
            ),
        }
    )
    resolved = ResolvedRuntimeSettings(edit, paths(tmp_path), {}, {}, {})
    return resolved, source_data, candidate_data


@pytest.fixture
def owned_edit(tmp_path: Path) -> tuple[ResolvedRuntimeSettings, bytes, bytes]:
    return _make_owned_edit(tmp_path)


def with_planner_reruns(
    resolved: ResolvedRuntimeSettings, grants: tuple[str, ...], *, planner_cap: int = 2
) -> ResolvedRuntimeSettings:
    block = resolved.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    jobs = [
        NamedEditJob.model_validate(job.model_dump() | {"planner_rerun_grants": grants})
        if job.arm == "flux"
        else job
        for job in manifest.jobs
    ]
    slots = tuple(
        slot.model_copy(update={"planner": planner_cap}) if slot.arm == "flux" else slot
        for slot in block.slots
    )
    updated = register(
        resolved.project_paths.root,
        block.model_copy(update={"slots": slots}),
        jobs,
        path="configs/edit-rerun-jobs.json",
    )
    return replace(
        resolved, settings=resolved.settings.model_copy(update={"named_edit_verification": updated})
    )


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
    assert resolved.settings.claude is not None
    # Initialize the test-owned window before racing requests for the same slot.
    ClaudeCallLedger(resolved.project_paths, resolved.settings.claude.ledger)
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
    refused = [value for value in outcomes if isinstance(value, ClaudeLedgerError)]
    assert len(refused) == 1, outcomes
    assert isinstance(refused[0], ClaudeNamedEditSlotReservedError)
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


def test_laptop_manifest_grants_only_registered_flux_jobs_and_preserves_legacy_id() -> None:
    root = Path(__file__).resolve().parents[2]
    data = (root / "configs/claude-named-edit/c11-haiku-laptop-3-jobs.json").read_bytes()
    manifest = NamedEditManifest.model_validate(edit_document(data))
    assert {
        (job.arm, job.case_id): job.planner_rerun_grants
        for job in manifest.jobs
        if job.planner_rerun_grants
    } == {
        ("flux", "edit-obj-01"): ("854",),
        ("flux", "edit-attr-02"): ("858",),
        ("flux", "edit-obj-02"): ("858",),
    }
    job = next(job for job in manifest.jobs if job.planner_rerun_grants == ("854",))
    legacy = NamedEditJob.model_validate(
        {name: value for name, value in job.model_dump().items() if name != "planner_rerun_grants"}
    )
    assert legacy.planner_rerun_grants == () and "planner_rerun_grants" not in legacy.model_dump()
    binding = EditSourceBinding(legacy, sha256(data), manifest.window.reader_window, "test")
    assert named_edit_call_id(binding, "planner", 0, None) == (
        "claude-named-edit:c379a8a25dd99456e1b5d7d2ef584235ab8721c2723580e1d9784a103be169bf"
    )


@pytest.mark.parametrize(
    ("grants", "expected_indices"),
    [((), (0, 1)), (("854",), (2, 3)), (("858",), (2, 3)), (("854", "900"), (4, 5))],
)
def test_planner_reruns_allocate_collision_free_normal_and_repair_slots(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    grants: tuple[str, ...],
    expected_indices: tuple[int, int],
) -> None:
    resolved, source, _ = owned_edit
    legacy = admit(resolved, source)
    granted = with_planner_reruns(resolved, grants)
    bound = admit(granted, source)
    deadline = time.monotonic() + 30
    with bind_edit_source(bound):
        normal, _, _ = admit_edit_call(granted, request(), phase="planner", deadline=deadline)
        repair, _, _ = admit_edit_call(
            granted, request(attempt="repair"), phase="planner", deadline=deadline
        )
    assert (normal, repair) == tuple(
        named_edit_call_id(bound, "planner", index, None) for index in expected_indices
    )
    earlier = {
        named_edit_call_id(legacy, "planner", index, None) for index in range(expected_indices[0])
    }
    assert normal != repair and earlier.isdisjoint((normal, repair))
    assert named_edit_call_id(bound, "verification", 0, None) == named_edit_call_id(
        legacy, "verification", 0, None
    )
    assert named_edit_call_id(bound, "reader", 0, "reviewed_second_reader") == named_edit_call_id(
        legacy, "reader", 0, "reviewed_second_reader"
    )


def test_planner_rerun_cannot_enable_repair_outside_the_configured_cap(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, source, _ = owned_edit
    granted = with_planner_reruns(resolved, ("854",), planner_cap=1)
    bound = admit(granted, source)
    deadline = time.monotonic() + 30
    with bind_edit_source(bound):
        slot, _, _ = admit_edit_call(granted, request(), phase="planner", deadline=deadline)
        assert slot == named_edit_call_id(bound, "planner", 2, None)
        with pytest.raises(ClaudeSetupError, match="slot_refused"):
            admit_edit_call(granted, request(attempt="repair"), phase="planner", deadline=deadline)


@pytest.mark.parametrize(
    ("modifier", "error"),
    [
        ({"planner_rerun_grants": ["854", "854"]}, "unique"),
        ({"planner_rerun_grants": ["900", "854"]}, "decision order"),
        ({"planner_rerun_grants": ["854", "0854"]}, "unique"),
        ({"planner_rerun_grants": ["\uff18\uff15\uff14"]}, "decision numbers"),
        ({"planner_rerun_grants": ["854a"]}, "decision numbers"),
        ({"planner_rerun_grants": [854]}, "valid string"),
        ({"planner_rerun_grants": "854"}, "valid tuple"),
        ({"arm": "codex"}, "FLUX edit arm"),
        ({"mode": "generation"}, "Input should be 'edit'"),
    ],
)
def test_manifest_load_refuses_malformed_or_misplaced_planner_grants(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    modifier: dict[str, object],
    error: str,
) -> None:
    resolved, _, _ = owned_edit
    block = resolved.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    document = manifest.model_dump(mode="json", by_alias=True)
    job = next(job for job in document["jobs"] if job["arm"] == "flux")
    job.update({"planner_rerun_grants": ["854"], **modifier})
    pin = write(
        resolved.project_paths.root,
        "configs/edit-invalid-rerun.json",
        json.dumps(document).encode(),
    )
    with pytest.raises(ValueError, match=error):
        load_edit_manifest(resolved.project_paths, block.model_copy(update={"manifest": pin}))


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
    with pytest.raises(ValueError, match="reader supports one slot"):
        over_readers = register(
            resolved.project_paths.root,
            block.model_copy(update={"slots": tuple(readers)}),
            list(manifest.jobs),
            path="configs/edit-reader-over.json",
        )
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
    from image_correction import codex_edit_verification as codex

    resolved, index, _ = codex_index
    root = resolved.project_paths.root
    output = root / f"runs/diagnostics/{CASE}.json"
    missing = write(
        root,
        "runs/codex/incomplete.json",
        json.dumps(json.loads((root / index.path).read_bytes()) | {"rows": []}).encode(),
    )

    calls = []

    class DiagnosticVerifierDouble:
        def __init__(self, *args: Any) -> None:
            calls.append(args)

        async def verify_live(self, *_args: Any, **_kwargs: Any) -> Any:
            raise VisualVerifierError("fixture_unverified", "Fixture refusal")

    monkeypatch.setattr(codex, "VisualVerifier", DiagnosticVerifierDouble)
    result = await codex.run_codex_diagnostic(resolved, missing, CASE)
    assert result["status"] == "deferred"
    assert not output.exists() and not calls

    refused = await codex.run_codex_diagnostic(
        resolved, index.model_copy(update={"sha256": "0" * 64}), CASE
    )
    assert refused["reason"] == "codex_edit_intake_refused"
    assert not output.exists() and not calls

    result = await codex.run_codex_diagnostic(resolved, index, CASE)
    assert calls and result["reason"] == "fixture_unverified"
    assert result["attests"] is False and result["label"] == codex.DIAGNOSTIC_LABEL
    assert {"accepted", "passed", "pipeline_passed"}.isdisjoint(result)
    assert json.loads(output.read_bytes()) == result
    with pytest.raises(FileExistsError):
        await codex.run_codex_diagnostic(resolved, index, CASE)
    assert len(calls) == 1 and json.loads(output.read_bytes()) == result


@pytest.mark.asyncio
async def test_codex_partial_write_leaves_no_diagnostic_or_staging_file(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import codex_edit_verification as codex
    from image_correction import named_edit_manifest as artifacts

    resolved, index, _ = codex_index
    output_dir = resolved.project_paths.root / "runs/diagnostics"
    partial_paths: list[Path] = []

    @contextmanager
    def partial_write(*args: Any, **kwargs: Any) -> Any:
        with NamedTemporaryFile(*args, **kwargs) as handle:
            path = Path(handle.name)
            partial_paths.append(path)

            def write_prefix(data: bytes) -> int:
                handle.write(data[:1])
                assert not (output_dir / f"{CASE}.json").exists()
                raise TypeError("fixture mid-write")

            yield SimpleNamespace(name=handle.name, write=write_prefix)

    async def diagnostic_double(*_args: Any) -> dict[str, object]:
        return {"attests": False, "status": "observed"}

    monkeypatch.setattr(codex, "_verify_codex_edit", diagnostic_double)
    with monkeypatch.context() as patch:
        patch.setattr(artifacts, "NamedTemporaryFile", partial_write)
        with pytest.raises(TypeError, match="fixture mid-write"):
            await codex.run_codex_diagnostic(resolved, index, CASE)
    assert partial_paths and not partial_paths[0].exists()
    assert not (output_dir / f"{CASE}.json").exists()
    assert await codex.run_codex_diagnostic(resolved, index, CASE) == {
        "attests": False,
        "status": "observed",
    }


@pytest.mark.asyncio
async def test_codex_same_case_excludes_concurrent_verifier(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import codex_edit_verification as codex

    resolved, index, _ = codex_index
    started, finish = asyncio.Event(), asyncio.Event()

    async def diagnostic_double(*_args: Any) -> dict[str, object]:
        assert not started.is_set()
        started.set()
        await finish.wait()
        return {"attests": False, "status": "observed"}

    monkeypatch.setattr(codex, "_verify_codex_edit", diagnostic_double)
    first = asyncio.create_task(codex.run_codex_diagnostic(resolved, index, CASE))
    try:
        await asyncio.wait_for(started.wait(), timeout=30)
        with pytest.raises(FileExistsError):
            await codex.run_codex_diagnostic(resolved, index, CASE)
    finally:
        finish.set()
        await first


def test_flux_freezes_only_mandatory_ids_before_booking(
    codex_index: tuple[ResolvedRuntimeSettings, ArtifactPin, dict[str, ArtifactPin]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import codex_edit_verification as codex
    from image_correction import visual_composition as composition
    from tests.unit.test_visual_composition import _editor_inputs, _review_bundle

    resolved, index, _ = codex_index
    inputs = codex.bind_codex_intake(resolved, index, CASE)
    assert inputs is not None
    source = admit(resolved, inputs.request.source.data)
    required = inputs.request.requirements[0]
    optional = required.model_copy(update={"requirement_id": "optional", "mandatory": False})
    visual_request = inputs.request.model_copy(update={"requirements": (required, optional)})
    context, request_, result, technical, reviewed_plan = _editor_inputs()
    monkeypatch.setattr(
        composition, "build_visual_verification_request", lambda *_a, **_k: visual_request
    )
    adapter = composition.PipelineVisualVerifier(
        context=context,
        reviewed_plan=reviewed_plan,
        authority=_review_bundle(reviewed_plan),
        verifier=cast(Any, None),
        transport=cast(Any, None),
        provider_attests=True,
        named_edit_runtime=resolved,
    )
    fake = FakeClient()
    client = NamedEditStageClient(
        resolved,
        phase="verification",
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, DummySecretLoader()),
    )
    claude = resolved.settings.claude
    assert claude is not None
    root = resolved.project_paths.root
    ledger = root / claude.ledger.path
    frozen = root / f"runs/diagnostics/plans/{source.owner}.{CASE}.json"
    stage = request(
        role="verification",
        images=(
            checked_image("SOURCE", visual_request.source.data),
            checked_image("CANDIDATE", visual_request.candidate.data),
        ),
    )

    async def verify_double(*_args: Any) -> None:
        frozen_plan = codex.FrozenEditPlan.model_validate_json(frozen.read_bytes())
        assert frozen_plan.mandatory_ids == (required.requirement_id,)
        assert [row.mandatory for row in frozen_plan.requirements] == [True, False]
        await client.complete(stage, dict, deadline=time.monotonic() + 30)

    def fail_freeze(*_args: Any) -> Any:
        raise OSError("fixture freeze write failed")

    monkeypatch.setattr(adapter, "_verify", verify_double)
    with bind_edit_source(source):
        with monkeypatch.context() as patch:
            patch.setattr(codex, "create_edit_document", fail_freeze)
            with pytest.raises(OSError, match="fixture freeze write failed"):
                adapter(request_, result, technical)
        assert not ledger.exists() and not fake.calls and not frozen.exists()
        adapter(request_, result, technical)
    assert read_named_edit_counts(ledger, claude.ledger) == {"verification_succeeded": 1}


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


def test_edit_profile_refuses_generation_grant_and_preserves_shared_budget(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    block = resolved.settings.named_edit_verification
    assert block is not None
    root = resolved.project_paths.root
    raw = json.loads((root / block.generation_profile.path).read_bytes())
    raw["verification"] = raw["generation_pipeline"][SELECTOR]
    bind_role_to_cloud(raw, "edit_verifier")
    bind_role_to_cloud(raw, "count")
    raw["generation_pipeline"] = None
    enhancement = raw["vlm"]["enhancement"]
    enhancement.update(provider_id="local", mode="off")
    enhancement["same_intent"]["enabled"] = False
    raw["named_edit_verification"] = block.model_dump(mode="json")
    edit_path = write(
        root, "configs/evaluation/edit-profile.local.yaml", json.dumps(raw).encode()
    ).path
    with pytest.raises(ConfigurationError) as error:
        load_runtime_settings(edit_path, root)
    refusal = error.value.__cause__
    assert isinstance(refusal, ConfigurationError)
    assert str(refusal.__cause__) == "named edit profile cannot grant generation primary roles"

    raw["claude"]["escalation"].pop("named_primary_roles")
    raw["claude"]["escalation"]["enabled"] = False
    accepted_budget = RuntimeSettings.model_validate(raw)
    claude = accepted_budget.claude
    assert claude is not None and claude.escalation.named_primary_roles is None
    assert window_identity(accepted_budget) == block.window


@pytest.mark.asyncio
async def test_shared_ledger_ceilings_do_not_authorize_an_unguarded_call(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    claude = resolved.settings.claude
    assert claude is not None
    ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
    loader = DummySecretLoader()
    factory = FakeFactory(FakeClient())
    with pytest.raises(ClaudeSetupError, match="settings failed validation"):
        ClaudeStageClient(
            resolved.project_paths,
            claude,
            ledger,
            cast(SecretLoader, loader),
            allow_cloud=True,
            client_factory=factory,
        )

    guarded = claude_runtime._stage_client(
        resolved, client_factory=factory, secret_loader=cast(SecretLoader, loader), ledger=ledger
    )
    with pytest.raises(ClaudeSetupError, match="named edit admission differ"):
        await guarded.complete(request(), dict, deadline=time.monotonic() + 30)
    assert loader.calls == 0 and not factory.calls
    assert (
        read_named_edit_counts(resolved.project_paths.root / claude.ledger.path, claude.ledger)
        == {}
    )


def test_edit_only_ui_receives_no_named_generation_grant(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import correction_http_client, generation_http_client
    from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
    from tests.unit.test_test_ui_serve import profile
    from tests.unit.test_ui_named_window_755 import fake_paths, serve_module

    resolved, _, _ = owned_edit
    claude = resolved.settings.claude
    assert claude is not None
    escalation = claude.escalation.model_copy(update={"named_primary_roles": None})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"claude": claude.model_copy(update={"escalation": escalation})}
        ),
    )
    entry = profile(2, paid={"provider": "claude", "window_decision": "798", "calls_per_run": 1})
    loads = []

    def load_double(config: str, _root: Path) -> ResolvedRuntimeSettings:
        loads.append(config)
        return resolved

    endpoint = "http://127.0.0.1:8000"
    monkeypatch.setattr("image_correction.config.load_runtime_settings", load_double)
    monkeypatch.setattr(
        correction_http_client,
        "load_correction_http_client_settings",
        lambda *_args: SimpleNamespace(url=endpoint),
    )
    monkeypatch.setattr(
        generation_http_client,
        "load_generation_http_client_settings",
        lambda *_args: SimpleNamespace(base_url=endpoint),
    )
    module = serve_module()
    paths_ = fake_paths(resolved.project_paths.root)
    gate = PaidGate(module.make_window_reader(None, paths_), lifetime_seconds=30)
    with pytest.raises(PaidGateRefusedError, match="paid_window_not_granted"):
        gate.issue(entry)
    assert loads == [entry.edit_runtime_profile]
    assert gate.reserved_runs == 0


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


def test_aud040_setup_refuses_multiple_grants_for_one_named_reader_phase(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, source, _ = owned_edit
    current = resolved.settings
    block = current.named_edit_verification
    assert block is not None
    assert current.requirement_planner is not None
    reader = current.requirement_planner.language_fields.model_text_reader
    assert reader.mode == "judge" and reader.provider_id == "claude"
    reader = type(reader).model_validate(reader.model_dump() | {"max_calls": 2})
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    flux, codex = block.slots
    wider = flux.model_copy(update={"readers": {"model_text_reader": reader.max_calls}})
    with pytest.raises(ValueError, match=r"(?i)reader.*(one|single|slot|phase)"):
        adjusted = register(
            resolved.project_paths.root,
            block.model_copy(update={"slots": (wider, codex)}),
            list(manifest.jobs),
            path="configs/edit-repeated-reader.json",
        )
        settings = current.model_copy(update={"named_edit_verification": adjusted})
        validate_edit_capacity(resolved.project_paths, settings)
        varied = replace(resolved, settings=settings)
        with bind_edit_source(admit(varied, source)):
            ids = [
                admit_edit_call(
                    varied,
                    request(role="reader"),
                    phase="reader",
                    deadline=time.monotonic() + 30,
                    reader="model_text_reader",
                )[0]
                for _ in range(2)
            ]
        pytest.fail(f"the loader admitted two reader slots but both calls bind {ids!r}")


@pytest.mark.parametrize(
    ("role", "ceiling", "rerun_granted"),
    # The reader ceiling is the smallest one the generation profile loads at: its Claude readers
    # count their re-reads too (decision 936, ``max_unbound_rereads``), so 2 became 3.
    # A generation job may plan three times since the safety re-ask (decision 1083): two
    # jobs and two edits need 8 planner calls.
    [("planner", 7, False), ("reader", 3, False), ("planner", 8, True)],
)
def test_aud040_shared_capacity_includes_registered_generation_planner_and_reader(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    role: str,
    ceiling: int,
    rerun_granted: bool,
) -> None:
    resolved, _, _ = owned_edit
    current = resolved.settings
    block = current.named_edit_verification
    assert block is not None and current.claude is not None
    project = resolved.project_paths.root
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    raw = raw_profile(limit=2 * MAX_CANDIDATES_PER_JOB + 3)
    raw_ledger = raw["claude"]["ledger"]
    raw_ledger["role_limits"][role] = ceiling
    generation = RuntimeSettings.model_validate(raw)
    assert generation.claude is not None and generation.requirement_planner is not None
    primary = generation.claude.roles.planner_primary
    second = generation.requirement_planner.language_fields.reviewed_second_reader
    assert primary.enabled and primary.repair_attempts == 1
    assert second.mode == "judge" and second.provider_id == "claude"
    grant = generation.claude.escalation.named_primary_roles
    assert grant is not None
    gen_manifest = write(
        project,
        MANIFEST,
        named_primary_manifest_document(
            grant.authorizing_decision,
            [("generate", sha256(text)) for text in (b"generation-one", b"generation-two")],
            generation.claude,
        ),
    )
    raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = gen_manifest.sha256
    generation_pin = write(project, "configs/shared-generation.json", json.dumps(raw).encode())
    updated_block = block.model_copy(
        update={"generation_profile": generation_pin, "window": window_identity(generation)}
    )
    updated_block = register(
        project, updated_block, list(manifest.jobs), path="configs/shared.json"
    )
    settings = current.model_copy(
        update={
            "named_edit_verification": updated_block,
            "claude": current.claude.model_copy(update={"ledger": generation.claude.ledger}),
        }
    )
    if rerun_granted:
        validate_edit_capacity(resolved.project_paths, settings)
        settings = with_planner_reruns(replace(resolved, settings=settings), ("854",)).settings
    with pytest.raises(ValueError, match=f"registered slots exceed the {role} ceiling"):
        validate_edit_capacity(resolved.project_paths, settings)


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
        pytest.raises(
            ClaudeNamedEditSlotReservedError,
        ),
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


def _fit_ledger_total(ledger_dict: dict[str, Any], minimum: int = 0) -> None:
    role_sum = sum(v for v in ledger_dict["role_limits"].values() if isinstance(v, int))
    named = ledger_dict.get("named_escalation_role_limits") or {}
    esc_sum = sum(
        v for k, v in named.items() if k != "role_ceilings_partition" and isinstance(v, int)
    )
    ledger_dict["max_successful_calls"] = max(minimum, role_sum + esc_sum)


def _named_edit_audit_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    audit_slots: int = 0,
    audit_provider_id: str = "local",
    audit_role_enabled: bool = False,
    audit_limit: int = 6,
    max_successful_calls: int | None = None,
    attempts_per_call: int = 1,
    role_cap: int | None = None,
    jobs: list[NamedEditJob] | None = None,
    flux_only: bool = False,
    manifest_path: str = "configs/edit-audit-jobs.json",
    gen_path: str = "configs/edit-audit-gen.json",
) -> tuple[RuntimeSettings, dict[str, Any]]:
    """Build a real ``RuntimeSettings`` for named-edit profile and audit validation."""
    block = resolved.settings.named_edit_verification
    assert block is not None
    root = resolved.project_paths.root
    gen_raw = json.loads((root / block.generation_profile.path).read_bytes())
    gen_raw["claude"]["ledger"]["role_limits"]["audit"] = audit_limit
    if role_cap is not None:
        for role_name in ("planner", "verification", "reader"):
            gen_raw["claude"]["ledger"]["role_limits"][role_name] = role_cap
    if max_successful_calls is not None:
        gen_raw["claude"]["ledger"]["max_successful_calls"] = max_successful_calls
    else:
        _fit_ledger_total(
            gen_raw["claude"]["ledger"],
            minimum=gen_raw["claude"]["ledger"]["max_successful_calls"],
        )
    gen_pin_tmp = RuntimeSettings.model_validate(gen_raw)
    assert (
        gen_pin_tmp.claude is not None
        and gen_pin_tmp.claude.escalation.named_primary_roles is not None
    )
    grant = gen_pin_tmp.claude.escalation.named_primary_roles
    gen_manifest_path = f"{gen_path}.manifest.json"
    gen_manifest = write(
        root,
        gen_manifest_path,
        named_primary_manifest_document(
            grant.authorizing_decision,
            [("generate", sha256(b"generation fixture"))],
            gen_pin_tmp.claude,
        ),
    )
    gen_raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_path"] = gen_manifest_path
    gen_raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = (
        gen_manifest.sha256
    )
    gen_pin = write(root, gen_path, json.dumps(gen_raw).encode())
    gen_settings = RuntimeSettings.model_validate(gen_raw)

    raw = copy.deepcopy(gen_raw)
    raw["verification"] = raw["generation_pipeline"][SELECTOR]
    raw = with_claude_planner(raw)
    bind_role_to_cloud(raw, "edit_verifier")
    bind_role_to_cloud(raw, "count")
    if audit_provider_id == "claude":
        bind_role_to_cloud(raw, "audit")
        # Claude audit also makes placement decisions. Its own verification cannot independently
        # attest them; these named booking fixtures require a placement to stay unverified.
        raw["correction"]["review"]["automatic_add"]["post_edit_verification"].update(
            pass_policy="unverified", verifiers=[]
        )
    raw["generation_pipeline"] = None
    raw["merged_vlm"]["mode"] = "off"
    raw["vlm"]["enhancement"].update(provider_id="local", mode="off")
    raw["vlm"]["enhancement"]["same_intent"]["enabled"] = False
    if raw.get("editor", {}).get("gemini") is not None:
        raw["editor"]["gemini"]["enabled"] = False
    planner = raw["requirement_planner"]
    planner["audit_provider_id"] = audit_provider_id
    planner["language_fields"]["model_text_reader"]["max_calls"] = 1
    planner["language_fields"]["model_text_reader"]["max_unbound_rereads"] = 0
    claude = raw["claude"]
    claude["sdk_max_retries"] = attempts_per_call - 1
    claude["escalation"].pop("named_primary_roles")
    claude["escalation"]["enabled"] = False
    claude["roles"]["audit"]["enabled"] = audit_role_enabled
    claude["roles"]["planner_primary"]["max_fresh_attempts_after_unusable_reply"] = 0
    flux_slot = next(s for s in block.slots if s.arm == "flux").model_copy(
        update={
            "audit": audit_slots,
            "readers": {"model_text_reader": 1, "reviewed_second_reader": 1},
        }
    )
    slots = [
        flux_slot,
        *(() if flux_only else tuple(s for s in block.slots if s.arm != "flux")),
    ]
    manifest_jobs = jobs
    if manifest_jobs is None:
        loaded_manifest, _ = load_edit_manifest(resolved.project_paths, block)
        manifest_jobs = [
            job for job in loaded_manifest.jobs if not (flux_only and job.arm == "codex")
        ]
    updated_block = block.model_copy(
        update={
            "editor_route": "flux2-klein-images-edit",
            "generation_profile": gen_pin,
            "window": window_identity(gen_settings),
            "slots": tuple(slots),
        }
    )
    updated_block = register(root, updated_block, manifest_jobs, path=manifest_path)
    raw["named_edit_verification"] = updated_block.model_dump(mode="json")
    return RuntimeSettings.model_validate(raw), raw


@pytest.mark.parametrize(
    "key", ["max_fresh_attempts_after_unusable_reply", "max_fresh_attempts_after_safety_block"]
)
def test_a_named_edit_profile_refuses_either_fresh_call_count(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes], key: str
) -> None:
    resolved, _, _ = owned_edit
    loaded, _ = _named_edit_audit_settings(
        resolved,
        audit_slots=0,
        audit_provider_id="local",
        audit_role_enabled=False,
        manifest_path="configs/edit-audit-fresh.json",
    )
    validate_named_edit_profile(loaded)
    assert loaded.claude is not None
    roles = loaded.claude.roles
    primary = roles.planner_primary
    assert primary.repair_attempts == 1
    # The fresh call takes the place of the repair, so the slot's call count still matches.
    fresh = primary.model_copy(update={"repair_attempts": 0, key: 1})
    assert fresh.calls_per_job == primary.calls_per_job
    refused = loaded.model_copy(
        update={
            "claude": loaded.claude.model_copy(
                update={"roles": roles.model_copy(update={"planner_primary": fresh})}
            )
        }
    )
    with pytest.raises(ValueError, match="named edit slots"):
        validate_named_edit_profile(refused)


def test_named_edit_profile_audit_validation_and_refusals(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, _, _ = owned_edit
    local_settings, _ = _named_edit_audit_settings(
        resolved,
        audit_slots=0,
        audit_provider_id="local",
        audit_role_enabled=False,
        manifest_path="configs/edit-audit-local.json",
    )
    validate_named_edit_profile(local_settings)
    validate_edit_capacity(resolved.project_paths, local_settings)

    claude_settings, claude_raw = _named_edit_audit_settings(
        resolved,
        audit_slots=2,
        audit_provider_id="claude",
        audit_role_enabled=True,
        audit_limit=2,
        manifest_path="configs/edit-audit-claude.json",
    )
    # This profile uses only the named slots, even though it can plan placement boxes.
    assert claude_settings.audit_places_boxes
    validate_named_edit_profile(claude_settings)
    validate_edit_capacity(resolved.project_paths, claude_settings)
    audit_backend = bound_backend(claude_settings, "audit")
    assert audit_backend is not None and audit_backend.provider == "claude"
    assert audit_backend == bound_backend(claude_settings, "edit_verifier")
    assert audit_backend == bound_backend(claude_settings, "count")
    # Placing with Claude must not authorize that same model as an independent attester.
    same_model = copy.deepcopy(claude_raw)
    same_model["correction"]["review"]["automatic_add"]["post_edit_verification"].update(
        pass_policy="independent",
        verifiers=[{"provider_id": audit_backend.provider, "model_id": audit_backend.model_id}],
    )
    with pytest.raises(ValueError, match="a verifier must differ from the model that placed"):
        RuntimeSettings.model_validate(same_model)
    # An active backend contradictory to the legacy count or audit route must refuse at load.
    for role in ("count", "audit"):
        contradiction = copy.deepcopy(claude_raw)
        contradiction["vlm_role_backends"][role] = "local_vlm"
        with pytest.raises(ValueError, match=f"vlm_backend_binding_mismatch: role {role}"):
            RuntimeSettings.model_validate(contradiction)

    # Audit claude without a declared slot must be refused.
    no_slot, _ = _named_edit_audit_settings(
        resolved,
        audit_slots=0,
        audit_provider_id="claude",
        audit_role_enabled=True,
        audit_limit=6,
        manifest_path="configs/edit-audit-noslot.json",
    )
    with pytest.raises(ValueError, match="named edit slots"):
        validate_named_edit_profile(no_slot)

    # Codex-only manifest (no FLUX slot) cannot enable Claude audit.
    codex_only_block = no_slot.named_edit_verification
    assert codex_only_block is not None
    loaded_manifest, _ = load_edit_manifest(resolved.project_paths, codex_only_block)
    codex_jobs = [job for job in loaded_manifest.jobs if job.arm == "codex"]
    codex_only = register(
        resolved.project_paths.root,
        codex_only_block.model_copy(
            update={"slots": (next(s for s in codex_only_block.slots if s.arm == "codex"),)}
        ),
        codex_jobs,
        path="configs/edit-audit-codex-only.json",
    )
    with pytest.raises(ValueError, match="unsupported planner"):
        validate_named_edit_profile(
            no_slot.model_copy(update={"named_edit_verification": codex_only})
        )

    # Slot declared without an enabled audit role must be refused.
    slot_local, _ = _named_edit_audit_settings(
        resolved,
        audit_slots=2,
        audit_provider_id="local",
        audit_role_enabled=False,
        manifest_path="configs/edit-audit-slot-local.json",
    )
    with pytest.raises(ValueError, match="named edit slots"):
        validate_named_edit_profile(slot_local)

    assert no_slot.requirement_planner is not None and no_slot.claude is not None
    slot_role_off = claude_settings.model_copy(
        update={
            "claude": claude_settings.claude.model_copy(  # type: ignore[union-attr]
                update={
                    "roles": claude_settings.claude.roles.model_copy(  # type: ignore[union-attr]
                        update={
                            "audit": claude_settings.claude.roles.audit.model_copy(
                                update={"enabled": False}
                            )
                        }  # type: ignore[union-attr]
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="unsupported planning or editor route"):
        validate_named_edit_profile(slot_role_off)

    # Unknown or non-Claude/local audit providers must be refused.
    for other in ("gemini", "other"):
        bad_planner = claude_settings.requirement_planner.model_copy(  # type: ignore[union-attr]
            update={"audit_provider_id": other}
        )
        with pytest.raises(ValueError, match="unsupported planning or editor route"):
            validate_named_edit_profile(
                claude_settings.model_copy(update={"requirement_planner": bad_planner})
            )

    # Codex arm refuses any audit slot grant.
    with pytest.raises(ValueError, match="Codex intake grants one verification"):
        NamedEditSlots(arm="codex", verification=1, planner=0, audit=1, readers={})


def _with_claude_audit_runtime(
    resolved: ResolvedRuntimeSettings,
    *,
    audit_slots: int,
    audit_limit: int = 6,
) -> ResolvedRuntimeSettings:
    assert (
        resolved.settings.claude is not None and resolved.settings.requirement_planner is not None
    )
    assert resolved.settings.named_edit_verification is not None
    block = resolved.settings.named_edit_verification
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    claude_dict = resolved.settings.claude.model_dump(mode="python")
    claude_dict["roles"]["audit"]["enabled"] = True
    claude_dict["ledger"]["role_limits"]["audit"] = audit_limit
    _fit_ledger_total(claude_dict["ledger"], minimum=claude_dict["ledger"]["max_successful_calls"])
    updated_claude = ClaudeSettings.model_validate(
        claude_dict, context=CLAUDE_NAMED_EDIT_PROFILE_CONTEXT
    )
    slots = tuple(
        slot.model_copy(update={"audit": audit_slots}) if slot.arm == "flux" else slot
        for slot in block.slots
    )
    updated_block = register(
        resolved.project_paths.root,
        block.model_copy(
            update={
                "window": window_identity(
                    resolved.settings.model_copy(update={"claude": updated_claude})
                ),
                "slots": slots,
            }
        ),
        list(manifest.jobs),
        path="configs/edit-audit-runtime.json",
    )
    updated_planner = resolved.settings.requirement_planner.model_copy(
        update={"audit_provider_id": "claude"}
    )
    updated_settings = resolved.settings.model_copy(
        update={
            "claude": updated_claude,
            "requirement_planner": updated_planner,
            "named_edit_verification": updated_block,
        }
    )
    return replace(resolved, settings=updated_settings)


@pytest.mark.asyncio
async def test_named_edit_audit_slots_book_role_audit_and_enforce_cap(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, source, _ = owned_edit
    varied = _with_claude_audit_runtime(resolved, audit_slots=3, audit_limit=6)
    bound = admit(varied, source)
    deadline = time.monotonic() + 30

    with bind_edit_source(bound):
        audit_ids = [
            admit_edit_call(varied, request(role="audit"), phase="audit", deadline=deadline)[0]
        ]
        for slot in (1, 2):
            with bind_edit_audit_slot(slot):
                audit_ids.append(
                    admit_edit_call(
                        varied, request(role="audit"), phase="audit", deadline=deadline
                    )[0]
                )
        for bad_slot in (3, -1, True):
            with (
                bind_edit_audit_slot(bad_slot),
                pytest.raises(ClaudeSetupError, match="slot_refused"),
            ):
                admit_edit_call(varied, request(role="audit"), phase="audit", deadline=deadline)
        planner_id = admit_edit_call(varied, request(), phase="planner", deadline=deadline)[0]
        reader_id = admit_edit_call(
            varied,
            request(role="reader"),
            phase="reader",
            deadline=deadline,
            reader="reviewed_second_reader",
        )[0]
    assert len(set(audit_ids)) == 3
    assert set(audit_ids).isdisjoint({planner_id, reader_id})

    fake = FakeClient()
    loader = DummySecretLoader()
    stage = NamedEditStageClient(
        varied,
        phase="audit",
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    audit_req = request(role="audit", images=(checked_image("SOURCE", source),))
    with bind_edit_source(bound):
        await stage.complete(audit_req, dict, deadline=time.monotonic() + 30)
        with bind_edit_audit_slot(1):
            await stage.complete(audit_req, dict, deadline=time.monotonic() + 30)
        with pytest.raises(ClaudeNamedEditSlotReservedError):
            await stage.complete(audit_req, dict, deadline=time.monotonic() + 30)
    assert loader.calls == len(fake.calls) == 2
    assert varied.settings.claude is not None
    ledger_cfg = varied.settings.claude.ledger
    assert read_named_edit_counts(varied.project_paths.root / ledger_cfg.path, ledger_cfg) == {
        "audit_succeeded": 2
    }
    assert (
        ClaudeCallLedger(varied.project_paths, ledger_cfg).escalation_counts()["successful_24h"]
        == 0
    )


def test_named_edit_claude_audit_service_books_observation_and_edit_calls(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    import base64

    from image_correction.audit_receipt import ConfiguredAuditIdentity, verify_audit_receipt
    from image_correction.audit_service import (
        UNGATED_CHANGE_KINDS,
        AuditExecutionError,
        AuditInvocation,
        QwenAuditService,
        execution_audit_receipt,
    )
    from image_correction.claude_audit import claude_audit_context_factory
    from image_correction.contracts import CorrectionPolicy, CorrectionRequest, ImageSize
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.qwen_client import LocalImageAttachment
    from image_correction.requirement_ledger import (
        ExtractionMethod,
        RequirementPlannerPayload,
        ledger_from_planner_payload,
    )
    from image_correction.vlm_prompts import ImageManifestEntry, VlmPromptRenderer
    from tests.support.audit_kinds import audit_kinds_for
    from tests.unit.audit_provider_rig import ROOT as REPO_ROOT
    from tests.unit.audit_provider_rig import ScriptedClaude

    resolved, source, _ = owned_edit
    varied = _with_claude_audit_runtime(resolved, audit_slots=2, audit_limit=4)
    assert varied.settings.claude is not None
    root = varied.project_paths.root
    source_file = root / "runs" / "audit-named" / "source.png"
    source_file.parent.mkdir(parents=True, exist_ok=True)
    source_file.write_bytes(source)

    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "coverage_complete": True,
            "stage": "requirement_planning",
            "requirements": [
                {
                    "segment": 0,
                    "kind": "global",
                    "excerpt": PROMPT,
                    "atomic": True,
                    "change_kind": "lighting_or_time",
                },
            ],
        }
    )
    req_ledger = ledger_from_planner_payload(
        edit_instruction=False,
        order_verdicts=None,
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
    )
    obs_reply = json.dumps(
        {
            "r0": {
                "requirement": PROMPT,
                "evidence": "It is black instead of red.",
                "answer": "no - shown but different",
            }
        }
    )
    edit_reply = json.dumps(
        {
            "r0": {
                "requirement": PROMPT,
                "instruction": "Change the scene lighting to red.",
                "action": "whole_image",
                "target": "scene",
            }
        }
    )
    scripted = ScriptedClaude([obs_reply, edit_reply], model=varied.settings.claude.model_id)
    loader = DummySecretLoader()
    context_factory = claude_audit_context_factory(
        varied,
        ledger=None,
        client_factory=FakeFactory(scripted),
        secret_loader=cast(SecretLoader, loader),
        role="audit",
    )
    service = QwenAuditService(
        paths=varied.project_paths,
        renderer=VlmPromptRenderer(REPO_ROOT),
        client_context=context_factory,
        protocol="observation_first_v1",
        provider_id="claude",
        configured_model_id=varied.settings.claude.model_id,
        not_applicable_kinds=audit_kinds_for("observation_first_v1"),
    )
    req = CorrectionRequest(
        request_id="audit-named-1",
        original_prompt=PROMPT,
        enhanced_prompt=None,
        source_image_id="src-1",
        source_sha256=sha256(source),
        source_size=ImageSize(width=32, height=32),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy.model_validate(
            {"allow_cloud": True, "allow_global_edit": True, "max_extra_vlm_calls": 0}
        ),
        provider_profile_id="flux2-klein-images-edit",
        output_dir="runs/audit-named",
        upstream_metadata={"generator": "fixture"},
        edit_job="edit-v1",
    )
    invocation = AuditInvocation(
        request=req,
        source_image=LocalImageAttachment(
            ImageManifestEntry(
                label="SOURCE",
                image_id="src-1",
                sha256=sha256(source),
                width=32,
                height=32,
            ),
            source_file,
        ),
        change_kind_ceiling=UNGATED_CHANGE_KINDS,
        trusted_requirement_ledger=req_ledger,
    )
    with bind_edit_source(admit(varied, source)):
        execution = service.audit(invocation)
        receipt = execution_audit_receipt(execution)
        assert receipt is not None
        view = verify_audit_receipt(
            varied.project_paths,
            receipt,
            "runs/audit-named",
            expected=ConfiguredAuditIdentity(
                "claude",
                "claude_live",
                varied.settings.claude.model_id,
                varied.settings.claude.max_response_bytes,
            ),
        )
        assert view.stages == ("observations", "edit_proposals")
        assert loader.calls == len(scripted.calls) == 2
        assert scripted.closed
        sent_bytes = base64.b64decode(
            next(
                item["source"]["data"]
                for item in scripted.calls[0]["messages"][0]["content"]
                if item["type"] == "image"
            )
        )
        assert sent_bytes == source

        # Re-running the audit on the same registered case cannot re-spend slot 0.
        with pytest.raises(AuditExecutionError) as re_run_error:
            service.audit(invocation)
        assert re_run_error.value.code == "audit_slot_refused"
    assert loader.calls == len(scripted.calls) == 2
    ledger_cfg = varied.settings.claude.ledger
    assert read_named_edit_counts(root / ledger_cfg.path, ledger_cfg) == {"audit_succeeded": 2}


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=20)
@given(
    jobs_count=st.integers(min_value=1, max_value=4),
    audit_slots=st.sampled_from([0, 2, 3, 4, 5]),
    attempts_per_call=st.integers(min_value=1, max_value=3),
    extra_headroom=st.integers(min_value=0, max_value=4),
)
def test_named_edit_audit_slot_accounting_invariant(
    tmp_path: Path,
    jobs_count: int,
    audit_slots: int,
    attempts_per_call: int,
    extra_headroom: int,
) -> None:
    from uuid import uuid4

    example_root = tmp_path / f"ex-{uuid4().hex[:8]}"
    example_root.mkdir(parents=True, exist_ok=True)
    resolved, source, _ = _make_owned_edit(example_root)
    block = resolved.settings.named_edit_verification
    assert block is not None
    approval = block.approvals[0]
    root = resolved.project_paths.root
    jobs = []
    for index in range(jobs_count):
        case_id = f"case-prop-{index}"
        prompt_text = f"{PROMPT} ({index})"
        rel_img = f"data/prop-{index}.png"
        if not (root / rel_img).exists():
            write(root, rel_img, source)
        jobs.append(
            NamedEditJob(
                mode="edit",
                arm="flux",
                case_id=case_id,
                source_sha256=sha256(source),
                prompt_sha256=sha256(prompt_text.encode("utf-8")),
                approval_sha256=approval.sha256,
            )
        )
    approval_pin = write(
        root,
        "data/prop-approvals.json",
        json.dumps(
            {
                "schema": "r3-e2e-edit-source-approval/1",
                "approved_by": "fixture-owner",
                "approved_at": "2026-11-29T09:43:36+07:00",
                "entries": [
                    {
                        "case_id": f"case-prop-{index}",
                        "source_image": f"data/prop-{index}.png",
                        "source_sha256": sha256(source),
                        "origin": "codex-image-tool",
                        "approved": True,
                    }
                    for index in range(jobs_count)
                ],
            }
        ).encode(),
    )
    jobs = [job.model_copy(update={"approval_sha256": approval_pin.sha256}) for job in jobs]
    booked_audit = jobs_count * audit_slots * attempts_per_call
    audit_limit = booked_audit + extra_headroom

    # Keep non-audit role ceilings comfortably above generation + edit demand.
    from uuid import uuid4

    role_cap = booked_audit + 80

    def build_profile(limit: int, *, tag: str) -> RuntimeSettings:
        nonce = uuid4().hex[:8]
        settings_built, _raw = _named_edit_audit_settings(
            resolved,
            audit_slots=audit_slots,
            audit_provider_id="claude" if audit_slots > 0 else "local",
            audit_role_enabled=audit_slots > 0,
            audit_limit=limit,
            attempts_per_call=attempts_per_call,
            role_cap=role_cap,
            jobs=jobs,
            flux_only=True,
            manifest_path=f"configs/prop-audit-jobs-{tag}-{nonce}.json",
            gen_path=f"configs/prop-gen-{tag}-{nonce}.json",
        )
        assert settings_built.named_edit_verification is not None
        updated_block = settings_built.named_edit_verification.model_copy(
            update={"approvals": (approval_pin,)}
        )
        updated_block = register(
            root, updated_block, jobs, path=f"configs/prop-audit-jobs-{tag}-final-{nonce}.json"
        )
        return settings_built.model_copy(update={"named_edit_verification": updated_block})

    accepted = build_profile(audit_limit, tag="ok")
    validate_edit_capacity(resolved.project_paths, accepted)
    assert accepted.claude is not None and accepted.claude.ledger.role_limits.audit is not None
    assert booked_audit <= accepted.claude.ledger.role_limits.audit

    if booked_audit >= 2 * attempts_per_call + 1:
        under_audit = build_profile(booked_audit - 1, tag="under")
        with pytest.raises(ValueError, match="audit ceiling"):
            validate_edit_capacity(resolved.project_paths, under_audit)


def test_single_pass_correction_pipeline_admits_named_edit_with_deadline_and_refuses_without(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RC-7 regression: single-pass CorrectionPipeline forwards work.deadline_monotonic to
    PipelineVisualVerifier -> NamedEditStageClient, and refuses cleanly when None."""

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
    from image_correction.correction_pipeline import (
        CorrectionPipeline,
        PipelineStatus,
    )
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from image_correction.evaluation_replay import (
        ReplayExpectations,
        canonical_plan_sha256,
        import_reviewed_plan_replay,
    )
    from image_correction.visual_composition import (
        PipelineVisualVerifier,
        ReviewedVisualContext,
        VisualEvidenceStore,
        visual_verifier_settings_from_runtime,
    )
    from image_correction.visual_verifier import VisualVerifier
    from tests.registry_authority_fixtures import review_registry
    from tests.unit.claude_fixtures import message as fake_message
    from tests.unit.test_correction_pipeline import (
        CONFIG_SHA256 as CP_CONFIG_SHA256,
    )
    from tests.unit.test_correction_pipeline import (
        audit_context as cp_audit_context,
    )
    from tests.unit.test_correction_pipeline import (
        edit_plan_payload as cp_edit_plan_payload,
    )
    from tests.unit.test_correction_pipeline import (
        edit_request as cp_edit_request,
    )
    from tests.unit.test_correction_pipeline import (
        editor_result as cp_editor_result,
    )
    from tests.unit.test_correction_pipeline import (
        pipeline_input as cp_pipeline_input,
    )
    from tests.unit.test_correction_pipeline import (
        technical_report as cp_technical_report,
    )

    resolved, source, candidate = owned_edit
    import shutil

    repo_root = Path(__file__).resolve().parents[2]
    if not (resolved.project_paths.root / "prompts").exists():
        shutil.copytree(repo_root / "prompts", resolved.project_paths.root / "prompts")
    source_binding = admit(resolved, source)
    prompt_sha = sha256(PROMPT.encode())
    source_sha = sha256(source)
    plan_payload = cp_edit_plan_payload()
    plan_payload["requirements"][0]["source"]["span"] = "màu đỏ"  # type: ignore[index]
    named_audit_ctx = AuditPlanValidationContext.model_validate(
        cp_audit_context().model_dump(mode="python") | {"original_prompt": PROMPT}
    )
    validated_plan = AuditPlan.validate_payload(plan_payload, context=named_audit_ctx)
    replay = import_reviewed_plan_replay(
        {
            "plan": plan_payload,
            "provenance": {
                "replay_id": "replay-1",
                "plan_id": "plan-1",
                "evidence_source": "qwen_live",
                "planner_provider_id": "qwen",
                "planner_model_id": "qwen3.5-2b",
                "prompt_revision": "V06",
                "prompt_sha256": prompt_sha,
                "source_sha256": source_sha,
                "config_sha256": CP_CONFIG_SHA256,
                "plan_sha256": canonical_plan_sha256(validated_plan),
                "reviewed": True,
                "frozen": True,
                "reviewed_by": "reviewer-1",
            },
        },
        context=named_audit_ctx,
        expected=ReplayExpectations(
            evidence_source="qwen_live",
            planner_provider_id="qwen",
            planner_model_id="qwen3.5-2b",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=prompt_sha,
            source_sha256=source_sha,
            config_sha256=CP_CONFIG_SHA256,
        ),
    )
    base_req = cp_edit_request(replay)
    source_payload = base_req.source.model_copy(
        update={
            "descriptor": base_req.source.descriptor.model_copy(
                update={
                    "sha256": source_sha,
                    "byte_count": len(source),
                    "size": base_req.source.descriptor.size.model_copy(
                        update={"width": 32, "height": 32}
                    ),
                }
            ),
            "data": source,
        }
    )
    req = base_req.model_copy(
        update={
            "source": source_payload,
            "regions": tuple(
                r.model_copy(update={"source_sha256": source_sha}) for r in base_req.regions
            ),
        }
    )
    cand_payload = source_payload.model_copy(
        update={
            "descriptor": source_payload.descriptor.model_copy(
                update={
                    "image_id": "candidate-1",
                    "role": source_payload.descriptor.role.__class__.CANDIDATE,
                    "sha256": sha256(candidate),
                    "byte_count": len(candidate),
                }
            ),
            "data": candidate,
        }
    )
    base_ed = cp_editor_result()
    ed_result = base_ed.model_copy(
        update={
            "candidate": cand_payload,
            "provenance": base_ed.provenance.model_copy(
                update={
                    "raw_candidate_sha256": sha256(candidate),
                    "raw_candidate_byte_count": len(candidate),
                }
            ),
        }
    )
    tech_report = cp_technical_report().model_copy(
        update={"source_sha256": source_sha, "candidate_sha256": sha256(candidate)}
    )
    monkeypatch.setattr("tests.registry_authority_fixtures.review_context", lambda: named_audit_ctx)
    authority = review_registry(resolved.project_paths.root, replay, source_bytes=source)[1]
    context = ReviewedVisualContext.from_reviewed_plan(
        replay,
        authority=authority,
        original_prompt=PROMPT,
        applicable_knowledge={},
    )
    monkeypatch.setattr(
        "image_correction.codex_edit_verification.freeze_flux_plan",
        lambda *_a, **_k: None,
    )

    def make_pipeline(fake: FakeClient) -> CorrectionPipeline:
        stage_client = NamedEditStageClient(
            resolved,
            phase="verification",
            client_factory=FakeFactory(fake),
            secret_loader=cast(SecretLoader, DummySecretLoader()),
        )
        transport = ClaudeVisualVerifierTransport(
            stage_client,
            VisualEvidenceStore(),
            allow_cloud=True,
            reserve_before_credentials=True,
        )
        settings_v = visual_verifier_settings_from_runtime(resolved.settings)
        verifier = VisualVerifier(resolved.project_paths.root, settings_v, transport)
        pipeline_verifier = PipelineVisualVerifier(
            context=context,
            reviewed_plan=replay,
            authority=authority,
            verifier=verifier,
            transport=transport,
            provider_attests=True,
            allow_cloud=True,
            named_edit_runtime=resolved,
        )
        return CorrectionPipeline(
            editor=lambda _request, _instruction: ed_result,
            technical_verifier=lambda _request, _result: tech_report,
            visual_verifier=pipeline_verifier,
            preservation=NATIVE_ONLY_PRESERVATION,
        )

    # First: without a deadline -> fails closed cleanly before dispatch (named_edit_call_refused).
    fake_no_deadline = FakeClient()
    no_deadline_work = cp_pipeline_input(replay=replay, request=req, deadline=None)
    with bind_edit_source(source_binding):
        res_none = make_pipeline(fake_no_deadline).run(no_deadline_work)
    assert res_none.status is PipelineStatus.NEEDS_REVIEW
    assert res_none.visual_report is None
    assert "visual_verification_missing" in res_none.reason_codes
    assert "named_edit_call_refused" in res_none.reason_codes
    assert fake_no_deadline.calls == []

    # Second: with a job deadline -> admitted and completes verification call.
    class _SchemaFakeClient(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            schema = kwargs["output_config"]["format"]["schema"]
            reply = {}
            for key, item in schema["properties"].items():
                props = item["properties"]
                entry = {"evidence": "Edited and preserved.", "answer": props["answer"]["enum"][0]}
                if "requirement" in props:
                    entry = {"requirement": props["requirement"]["const"], **entry}
                reply[key] = entry
            return fake_message(json.dumps(reply))

    fake_with_deadline = _SchemaFakeClient()
    with_deadline_work = cp_pipeline_input(
        replay=replay, request=req, deadline=time.monotonic() + 30.0
    )
    with bind_edit_source(source_binding):
        res_ok = make_pipeline(fake_with_deadline).run(with_deadline_work)
    assert res_ok.status is PipelineStatus.PASSED_AUTOMATED_CHECKS, res_ok.reason_codes
    assert res_ok.visual_report is not None
    assert len(fake_with_deadline.calls) == 1
    assert resolved.settings.claude is not None
    ledger_cfg = resolved.settings.claude.ledger
    assert read_named_edit_counts(resolved.project_paths.root / ledger_cfg.path, ledger_cfg) == {
        "verification_succeeded": 1
    }


@pytest.mark.asyncio
async def test_claude_visual_transport_forwards_deadline_on_standard_and_escalated_calls(
    tmp_path: Path,
) -> None:
    from image_correction.claude_visual_transport import (
        ClaudeVisualEscalationBinding,
        ClaudeVisualVerifierTransport,
    )
    from image_correction.visual_composition import VisualEvidenceStore
    from image_correction.visual_verifier import VisualVerifierCall

    seen_standard: list[float | None] = []
    seen_escalated: list[float | None] = []

    ok_sha = sha256(b'{"ok":true}')

    class _FakeClient:
        settings = SimpleNamespace(model_id="claude-haiku-test")

        async def complete(
            self, _req: Any, _validator: Any, *, deadline: float | None = None, **_kwargs: Any
        ) -> Any:
            seen_standard.append(deadline)
            return SimpleNamespace(
                content='{"ok":true}',
                sha256=ok_sha,
                receipt={"images": []},
            )

    class _FakeController:
        client = _FakeClient()

        async def complete(
            self,
            _req: Any,
            _validator: Any,
            *,
            deadline: float | None = None,
            **_kwargs: Any,
        ) -> Any:
            seen_escalated.append(deadline)
            return SimpleNamespace(
                content='{"ok":true}',
                sha256=ok_sha,
                receipt={"images": []},
            )

    call = VisualVerifierCall(
        request_id="req-1",
        evidence_source="claude_live",
        model_id="claude-haiku-test",
        prompt_revision="V06",
        system_text="sys",
        user_text="user",
        response_schema={"type": "object"},
        prompt_sha256="c" * 64,
        image_manifest_sha256="d" * 64,
        images=(),
        allow_cloud=True,
        deadline_monotonic=999.5,
    )
    std_transport = ClaudeVisualVerifierTransport(
        cast(Any, _FakeClient()), VisualEvidenceStore(), allow_cloud=True
    )
    controller = _FakeController()
    esc_transport = ClaudeVisualVerifierTransport(
        cast(Any, controller.client),
        VisualEvidenceStore(),
        allow_cloud=True,
        escalation=ClaudeVisualEscalationBinding(
            cast(Any, controller), "job-1", "per_request", "verification"
        ),
    )
    try:
        await std_transport(call)
        await esc_transport(call)
    finally:
        std_transport.close()
        esc_transport.close()
    assert seen_standard == [999.5]
    assert seen_escalated == [999.5]


def test_claude_visual_transport_complete_inline_forwards_deadline() -> None:
    from image_correction.claude_visual_transport import ClaudeVisualVerifierTransport
    from image_correction.visual_composition import VisualEvidenceStore

    seen_deadlines: list[float | None] = []
    ok_sha = sha256(b'{"answer":"ok"}')

    class _FakeClient:
        settings = SimpleNamespace(model_id="claude-haiku-test")

        async def complete(
            self, _req: Any, _validator: Any, *, deadline: float | None = None, **_kwargs: Any
        ) -> Any:
            seen_deadlines.append(deadline)
            return SimpleNamespace(
                content='{"answer":"ok"}',
                sha256=ok_sha,
                receipt={"images": []},
            )

    transport = ClaudeVisualVerifierTransport(
        cast(Any, _FakeClient()), VisualEvidenceStore(), allow_cloud=True
    )
    try:
        deadline = time.monotonic() + 30.0
        content, digest = transport.complete_inline(
            system_text="sys",
            user_text="user",
            images=(),
            owner_run_id="inline-1",
            response_schema={"type": "object"},
            deadline_monotonic=deadline,
        )
    finally:
        transport.close()
    assert content == '{"answer":"ok"}'
    assert digest == ok_sha
    assert seen_deadlines == [deadline]


def test_attack_08_synthesize_absent_binds_audit_slot_two_without_slot_zero_collision(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes], tmp_path: Path
) -> None:
    from image_correction.audit_plan import (
        AuditPlan,
        AuditPlanValidationContext,
        EditOperationKind,
    )
    from image_correction.auto_reference_keywords import KeywordCandidate
    from image_correction.auto_reference_synthesis import (
        PlacementSupport,
        PlannedKeyword,
        SynthesisSettings,
        plan_reference_edits,
    )
    from image_correction.contracts import CorrectionPolicy
    from image_correction.named_edit_verification import _audit_slot
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.qwen_client import LocalImageAttachment
    from image_correction.vlm_prompts import ImageManifestEntry
    from tests.support.generation_polarity import required_planner, stated_ledger
    from tests.support.model_text import FIXTURE_WRITER, clear_reader, reading_job
    from tests.unit.auto_reference_doubles import Ref, build_bundle

    resolved, source, _ = owned_edit
    prompt_env = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content="entity:a hat",
        declared_format=PromptFormat.TAGS,
    )
    from tests.support.model_ledger_fixtures import annotated_model_ledger

    planner_cfg = required_planner(planner_settings())
    raw_ledger = annotated_model_ledger(prompt_env)
    ledger = stated_ledger(
        raw_ledger.model_copy(
            update={
                "requirements": tuple(
                    item.model_copy(
                        update={"source": item.source.model_copy(update={"provider_id": "local"})}
                    )
                    for item in raw_ledger.requirements
                )
            }
        )
    )
    assert planner_cfg is not None
    req_id = ledger.requirements[0].id
    policy = CorrectionPolicy(max_extra_vlm_calls=1)
    context = AuditPlanValidationContext(original_prompt=prompt_env.raw_content, policy=policy)
    no_op = AuditPlan.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "audit_plan",
            "requirements": [
                {
                    "id": req_id,
                    "kind": "entity",
                    "text": ledger.requirements[0].text,
                    "depends_on": [],
                    "source": {
                        "kind": "user_prompt",
                        "ref": "original_prompt",
                        "span": ledger.requirements[0].source.excerpt,
                    },
                    "status": "satisfied",
                    "observation_type": "visible",
                    "evidence": "Seen.",
                }
            ],
            "knowledge_decisions": [],
            "entities": [],
            "regions": [],
            "edits": [],
            "open_questions": [],
            "retrieval_requests": [],
            "recommendation": "unchanged",
            "coverage_notes": "All satisfied.",
        },
        context=context,
    )
    built = build_bundle([(req_id, "a hat", [Ref("hat-1", raw=0.9)])], ledger_sha256=ledger.sha256)
    src_path = tmp_path / "source.png"
    src_path.write_bytes(source)
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id="src-1",
            sha256=sha256(source),
            width=32,
            height=32,
        ),
        src_path,
    )
    old_settings = resolved.settings
    assert old_settings.claude is not None and old_settings.requirement_planner is not None
    old_block = old_settings.named_edit_verification
    assert old_block is not None
    audit_claude = old_settings.claude.model_copy(
        update={
            "roles": old_settings.claude.roles.model_copy(
                update={
                    "audit": old_settings.claude.roles.audit.model_copy(update={"enabled": True})
                }
            )
        }
    )
    audit_planner = old_settings.requirement_planner.model_copy(
        update={"audit_provider_id": "claude"}
    )
    audit_base = old_settings.model_copy(
        update={"claude": audit_claude, "requirement_planner": audit_planner}
    )
    audit_window = window_identity(audit_base)
    manifest, _ = load_edit_manifest(resolved.project_paths, old_block)
    audit3_slots = tuple(
        s.model_copy(update={"audit": 3}) if s.arm == "flux" else s for s in old_block.slots
    )
    audit3_block = register(
        resolved.project_paths.root,
        old_block.model_copy(update={"window": audit_window, "slots": audit3_slots}),
        manifest.jobs,
        path="configs/edit-audit3.json",
    )
    audit_resolved = replace(
        resolved, settings=audit_base.model_copy(update={"named_edit_verification": audit3_block})
    )
    bound = admit(audit_resolved, source)
    deadline = time.monotonic() + 30.0
    seen_slots: list[tuple[int | None, str]] = []

    with bind_edit_source(bound):
        slot0_id, _, _ = admit_edit_call(
            audit_resolved, request(role="audit"), phase="audit", deadline=deadline
        )
        assert slot0_id == named_edit_call_id(bound, "audit", 0, None)

        def transport(**kwargs: Any) -> Any:
            call_id, _, _ = admit_edit_call(
                audit_resolved, request(role="audit"), phase="audit", deadline=deadline
            )
            seen_slots.append((_audit_slot.get(), call_id))
            raise RuntimeError("labelled stop after verifying slot")

        assert _audit_slot.get() is None
        with reading_job(prompt_env.raw_content):
            plan_reference_edits(
                (
                    PlannedKeyword(
                        candidate=KeywordCandidate(
                            keyword_id="K1",
                            requirement_id=req_id,
                            query="a hat",
                            status="request",
                        ),
                        resolution="matched",
                        audit_verdict="absent",
                        consistency="consistent",
                    ),
                ),
                plan=no_op,
                ledger=ledger,
                bundle=built.bundle,
                settings=SynthesisSettings(
                    trigger="on_vlm_mismatch",
                    synthesize_mismatch_edits=False,
                    mismatch_edit_operation=EditOperationKind.REPLACE,
                    synthesize_absent_add=True,
                ),
                context=context,
                policy=policy,
                has_editor_entries=lambda _req_id: True,
                placement=PlacementSupport(
                    limits=LIMITS,
                    transport=transport,
                    source=attachment,
                    original_prompt=prompt_env.raw_content,
                    owner_run_id="slot2-test",
                    max_extra_calls=0,
                    writer_provider_id="local",
                ),
                model_text_reader=clear_reader(),
                model_writer=FIXTURE_WRITER,
                reference_roster=(sha256(source),),
            )
        assert _audit_slot.get() is None
        assert seen_slots == [(2, named_edit_call_id(bound, "audit", 2, None))]
        assert seen_slots[0][1] != slot0_id

        # If a manifest grants only 2 audit slots (0 and 1), slot 2 fails closed.
        narrowed_slots = tuple(
            s.model_copy(update={"audit": 2}) if s.arm == "flux" else s for s in old_block.slots
        )
        narrowed_block = register(
            resolved.project_paths.root,
            audit3_block.model_copy(update={"slots": narrowed_slots}),
            manifest.jobs,
            path="configs/edit-narrow-audit.json",
        )
        narrowed_resolved = replace(
            audit_resolved,
            settings=audit_base.model_copy(update={"named_edit_verification": narrowed_block}),
        )
        narrowed_bound = admit(narrowed_resolved, source)
        with (
            bind_edit_source(narrowed_bound),
            bind_edit_audit_slot(2),
            pytest.raises(ClaudeSetupError, match="named_edit_slot_refused"),
        ):
            admit_edit_call(
                narrowed_resolved, request(role="audit"), phase="audit", deadline=deadline
            )


def _gemini_named_edit_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    max_edge_px: int = 1024,
    max_window_calls: int = 20,
    verification_timeout: float = 120.0,
    gemini_timeout: float = 60.0,
    gemini_stages: tuple[str, ...] = ("edit_verifier",),
    attesting_providers: tuple[str, ...] = ("local", "gemini"),
    claude_verification_enabled: bool = False,
    slot_verification: int = 0,
    verification_limit: int = 1,
    include_codex_slot: bool = False,
    gemini_ledger_path: str = ".tmp/gemini-edit-976-ledger.sqlite3",
    decision: str = "976",
    tag: str = "dec976",
) -> tuple[ResolvedRuntimeSettings, dict[str, Any]]:
    """Build a Decision 976 named-edit profile resolved against ``resolved.project_paths``."""
    from datetime import UTC, datetime

    from image_correction.b3_cluster_smoke import restrict_file_permissions
    from image_correction.config import resolve_runtime_settings
    from image_correction.gemini_vlm_manifest import gemini_manifest_document
    from image_correction.gemini_vlm_settings import GeminiVlmSettings

    root = resolved.project_paths.root
    base_settings, raw = _named_edit_audit_settings(
        resolved,
        audit_slots=3,
        audit_provider_id="claude",
        audit_role_enabled=True,
        audit_limit=10,
        role_cap=verification_limit + 10,
        flux_only=not include_codex_slot,
        manifest_path=f"configs/edit-{tag}-base-jobs.json",
        gen_path=f"configs/edit-{tag}-gen.json",
    )
    assert base_settings.named_edit_verification is not None
    gen_path = base_settings.named_edit_verification.generation_profile.path
    gen_raw = json.loads((root / gen_path).read_bytes())
    gen_raw["claude"]["ledger"]["role_limits"]["verification"] = verification_limit
    _fit_ledger_total(
        gen_raw["claude"]["ledger"],
        minimum=gen_raw["claude"]["ledger"]["max_successful_calls"],
    )
    gen_tmp = RuntimeSettings.model_validate(gen_raw)
    assert gen_tmp.claude is not None and gen_tmp.claude.escalation.named_primary_roles is not None
    grant = gen_tmp.claude.escalation.named_primary_roles
    gen_manifest_path = f"configs/edit-{tag}-gen-manifest.json"
    gen_manifest_pin = write(
        root,
        gen_manifest_path,
        named_primary_manifest_document(
            grant.authorizing_decision,
            [("generate", sha256(b"generation fixture"))],
            gen_tmp.claude,
        ),
    )
    gen_raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_path"] = gen_manifest_path
    gen_raw["claude"]["escalation"]["named_primary_roles"]["job_manifest_sha256"] = (
        gen_manifest_pin.sha256
    )
    gen_pin = write(root, f"configs/edit-{tag}-gen-final.json", json.dumps(gen_raw).encode())
    gen_settings = RuntimeSettings.model_validate(gen_raw)
    raw["claude"]["ledger"] = copy.deepcopy(gen_raw["claude"]["ledger"])
    raw["claude"]["roles"]["verification"]["enabled"] = claude_verification_enabled

    slots: list[dict[str, Any]] = []
    for slot in raw["named_edit_verification"]["slots"]:
        if slot["arm"] == "flux":
            slots.append(slot | {"verification": slot_verification})
        elif include_codex_slot:
            slots.append(slot)
    base_manifest, _ = load_edit_manifest(
        resolved.project_paths, base_settings.named_edit_verification
    )
    manifest_jobs = [job for job in base_manifest.jobs if include_codex_slot or job.arm == "flux"]
    raw["named_edit_verification"]["generation_profile"] = gen_pin.model_dump()
    raw["named_edit_verification"]["window"] = window_identity(gen_settings).model_dump()
    raw["named_edit_verification"]["slots"] = slots
    updated_block = NamedEditSettings.model_validate(raw["named_edit_verification"])
    updated_block = register(
        root, updated_block, manifest_jobs, path=f"configs/edit-{tag}-jobs.json"
    )
    raw["named_edit_verification"] = updated_block.model_dump(mode="json")

    month = datetime.now(UTC).strftime("%Y-%m")
    model = "gemini-3.1-flash-lite"
    approved = sorted({*raw.get("gemini", {}).get("approved_models", []), model})
    raw["gemini"] = {"approved_models": approved}
    raw["verification"].update(
        provider_id="gemini",
        model_id=model,
        attesting_providers=list(attesting_providers),
        protocol="observation_first_v1",
        timeout_seconds=verification_timeout,
        independence_scope="provider",
    )
    raw["correction"]["review"]["automatic_add"]["post_edit_verification"] = {
        "pass_policy": "independent",
        "verifiers": [{"provider_id": "gemini", "model_id": model}],
        "not_applicable_kinds": ["global"],
    }
    stage_limits = dict.fromkeys(gemini_stages, max_window_calls)
    gemini_dict: dict[str, Any] = {
        "enabled": True,
        "model": model,
        "api_key_file": "./.secrets/gemini-vlm.api-key",
        "data_boundary": "third_party",
        "stages": list(gemini_stages),
        "send_images": True,
        "images": {
            "image_transfer": {
                "max_transfer_bytes": 4_194_304,
                "max_edge_px": max_edge_px,
                "min_edge_px": 256,
                "max_aspect_error": 0.01,
            },
            "max_images_per_call": 4,
            "image_tokens_upper": 2240,
        },
        "timeout_seconds": gemini_timeout,
        "max_response_bytes": 65_536,
        "max_output_tokens": 2048,
        "thinking_level": "minimal",
        "thinking_tokens_upper": 1024,
        "sampling_temperature": 0.0,
        "max_calls_per_job": 4,
        "max_calls_per_day": 200,
        "max_calls_per_key_per_day": 200,
        "stage_limits": stage_limits,
        "max_api_errors": 5,
        "day_window_seconds": 86_400,
        "transport": {"trust_env": False, "max_retries": 0, "max_retry_after_seconds": 20.0},
        "window": {
            "authorizing_decision": decision,
            "arm_id": f"gemini-edit-{tag}",
            "max_window_calls": max_window_calls,
            "job_manifest_path": f"configs/gemini-{tag}-jobs.json",
            "job_manifest_sha256": "0" * 64,
        },
        "usd": {
            "time_zone": "UTC",
            "pacing": "off",
            "monthly_credit_usd": {month: 10.0},
            "prices_usd_per_mtok": {
                model: {
                    "standard": {"input": 1.0, "cached_input": 0.1, "output": 1.0},
                    "long_prompt": None,
                }
            },
        },
        "ledger": {
            "sqlite_driver": "pysqlite3",
            "sqlite_minimum_version": "3.51.3",
            "sqlite_accepted_risk": None,
            "path": gemini_ledger_path,
            "busy_timeout_ms": 5_000,
        },
    }
    if "edit_planner" in gemini_stages:
        gemini_dict["edit_planner"] = {"repair_attempts": 0}
    gemini_settings = GeminiVlmSettings.model_validate(gemini_dict)
    manifest_bytes = gemini_manifest_document(
        gemini_settings.window.authorizing_decision,
        [("edit", sha256(PROMPT.encode("utf-8")))],
        gemini_settings.arm_limits(),
    )
    gemini_pin = write(root, gemini_settings.window.job_manifest_path, manifest_bytes)
    gemini_dict["window"]["job_manifest_sha256"] = gemini_pin.sha256
    raw["gemini_vlm"] = gemini_dict
    claude_key = write(root, ".secrets/claude.api-key", b"dummy-claude-key-for-tests\n")
    restrict_file_permissions(root / claude_key.path)
    gemini_key = write(
        root,
        ".secrets/gemini-vlm.api-key",
        b"AIzaDummyKeyForTestsOnly0123456789_abcdefg\n",
    )
    restrict_file_permissions(root / gemini_key.path)
    bind_role_to_cloud(raw, "edit_verifier", "gemini")
    bind_role_to_cloud(raw, "count", "gemini")
    loaded = resolve_runtime_settings(RuntimeSettings.model_validate(raw), root)
    return loaded, raw


def test_dec976_gemini_verifier_load_overrides_and_shared_claude_headroom(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    import image_correction

    worktree_src = Path(__file__).resolve().parents[2] / "src" / "image_correction"
    assert Path(image_correction.__file__).resolve().is_relative_to(worktree_src)

    resolved, _, _ = owned_edit
    loaded, _ = _gemini_named_edit_settings(
        resolved,
        max_edge_px=1024,
        max_window_calls=20,
        verification_timeout=90.0,
        gemini_timeout=60.0,
        attesting_providers=("gemini",),
        verification_limit=1,
        tag="dec976-ok",
    )
    assert loaded.settings.verification.provider_id == "gemini"
    assert loaded.settings.verification.model_id == "gemini-3.1-flash-lite"
    assert loaded.settings.verification.attesting_providers == ("gemini",)
    assert loaded.settings.verification.timeout_seconds == 90.0
    assert loaded.settings.claude is not None
    assert loaded.settings.claude.roles.verification.enabled is False
    assert loaded.settings.claude.ledger.role_limits.verification == 1
    assert loaded.settings.gemini_vlm is not None
    assert loaded.settings.gemini_vlm.stages == ("edit_verifier",)
    assert loaded.settings.gemini_vlm.images is not None
    assert loaded.settings.gemini_vlm.images.image_transfer.max_edge_px == 1024
    assert loaded.settings.named_edit_verification is not None
    assert [slot.verification for slot in loaded.settings.named_edit_verification.slots] == [0]


def test_dec976_named_edit_mutual_exclusion_and_refusals(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    from image_correction.codex_edit_verification import _verify_codex_edit

    resolved, _, _ = owned_edit
    loaded, _ = _gemini_named_edit_settings(resolved, tag="dec976-refusal")
    base = loaded.settings
    assert base.claude is not None
    assert base.gemini_vlm is not None
    assert base.named_edit_verification is not None

    with pytest.raises(ConfigurationError, match="named edit registration refused"):
        _gemini_named_edit_settings(resolved, claude_verification_enabled=True, tag="claude-on")

    with pytest.raises(ConfigurationError, match="named edit registration refused"):
        _gemini_named_edit_settings(resolved, slot_verification=1, tag="slot-nonzero")

    with pytest.raises(ConfigurationError, match="named edit registration refused"):
        _gemini_named_edit_settings(resolved, include_codex_slot=True, tag="codex-slot")

    for bad_stages in (
        ("edit_verifier", "audit"),
        ("edit_verifier", "edit_planner"),
        ("edit_verifier", "count"),
        ("edit_verifier", "sam_concept"),
    ):
        tampered = base.model_copy(
            update={"gemini_vlm": base.gemini_vlm.model_copy(update={"stages": bad_stages})}
        )
        with pytest.raises(ValueError, match="Gemini evaluation route"):
            validate_named_edit_profile(tampered)

    for bad in (
        base.model_copy(
            update={"gemini_vlm": base.gemini_vlm.model_copy(update={"enabled": False})}
        ),
        base.model_copy(
            update={
                "gemini_vlm": base.gemini_vlm.model_copy(
                    update={
                        "ledger": base.gemini_vlm.ledger.model_copy(
                            update={"path": base.claude.ledger.path}
                        )
                    }
                )
            }
        ),
        base.model_copy(
            update={
                "verification": base.verification.model_copy(update={"model_id": "gemini-other"})
            }
        ),
        base.model_copy(
            update={"verification": base.verification.model_copy(update={"timeout_seconds": 30.0})}
        ),
        base.model_copy(
            update={
                "verification": base.verification.model_copy(
                    update={"attesting_providers": ("local",)}
                )
            }
        ),
        base.model_copy(
            update={
                "verification": base.verification.model_copy(
                    update={"protocol": "full_payload_v06"}
                )
            }
        ),
        base.model_copy(update={"policy": base.policy.model_copy(update={"allow_cloud": False})}),
    ):
        with pytest.raises(ValueError, match="named edit profile does not isolate"):
            validate_named_edit_profile(bad)

    # Claude verifier mode refuses zero verification slot, disabled role, or enabled gemini_vlm.
    claude_base = resolved.settings
    assert claude_base.named_edit_verification is not None and claude_base.claude is not None
    zero_slots = tuple(
        slot.model_copy(update={"verification": 0}) if slot.arm == "flux" else slot
        for slot in claude_base.named_edit_verification.slots
        if slot.arm == "flux"
    )
    with pytest.raises(ValueError, match="Claude evaluation route"):
        validate_named_edit_profile(
            claude_base.model_copy(
                update={
                    "named_edit_verification": claude_base.named_edit_verification.model_copy(
                        update={"slots": zero_slots}
                    )
                }
            )
        )
    with pytest.raises(ValueError, match="Claude evaluation route"):
        validate_named_edit_profile(claude_base.model_copy(update={"gemini_vlm": base.gemini_vlm}))
    with pytest.raises(ValueError, match="Codex diagnostic verification requires the Claude"):
        asyncio.run(
            _verify_codex_edit(
                loaded,
                ArtifactPin(path="runs/codex/intake.json", sha256="0" * 64),
                CASE,
                None,
            )
        )


@pytest.mark.asyncio
async def test_dec976_admit_edit_call_allows_claude_eval_and_refuses_claude_verify(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
) -> None:
    resolved, source, candidate = owned_edit
    loaded, _ = _gemini_named_edit_settings(resolved, tag="dec976-admit")
    assert loaded.settings.claude is not None and loaded.settings.gemini_vlm is not None
    bound = admit(loaded, source)
    deadline = time.monotonic() + 30.0
    fake_plan = FakeClient()
    fake_audit = FakeClient()
    fake_reader = FakeClient()
    loader = DummySecretLoader()

    planner_client = NamedEditStageClient(
        loaded,
        phase="planner",
        client_factory=FakeFactory(fake_plan),
        secret_loader=cast(SecretLoader, loader),
    )
    audit_client = NamedEditStageClient(
        loaded,
        phase="audit",
        client_factory=FakeFactory(fake_audit),
        secret_loader=cast(SecretLoader, loader),
    )
    reader_client = NamedEditStageClient(
        loaded,
        phase="reader",
        reader="reviewed_second_reader",
        client_factory=FakeFactory(fake_reader),
        secret_loader=cast(SecretLoader, loader),
    )
    verify_client = NamedEditStageClient(
        loaded,
        phase="verification",
        client_factory=FakeFactory(FakeClient()),
        secret_loader=cast(SecretLoader, loader),
    )

    with bind_edit_source(bound):
        await planner_client.complete(request(), dict, deadline=deadline)
        await audit_client.complete(
            request(role="audit", images=(checked_image("SOURCE", source),)),
            dict,
            deadline=deadline,
        )
        await reader_client.complete(request(role="reader"), dict, deadline=deadline)
        proof = EditCandidateBinding(bound, sha256(candidate), sha256(b"plan"), 0)
        with (
            bind_edit_candidate(proof),
            pytest.raises(ClaudeSetupError, match="named_edit_call_refused"),
        ):
            await verify_client.complete(
                request(
                    role="verification",
                    images=(
                        checked_image("SOURCE", source),
                        checked_image("CANDIDATE", candidate),
                    ),
                ),
                dict,
                deadline=deadline,
            )

    assert len(fake_plan.calls) == 1
    assert len(fake_audit.calls) == 1
    assert len(fake_reader.calls) == 1
    ledger = loaded.settings.claude.ledger
    assert read_named_edit_counts(loaded.project_paths.root / ledger.path, ledger) == {
        "planner_succeeded": 1,
        "audit_succeeded": 1,
        "reader_succeeded": 1,
    }

    tampered = replace(
        loaded,
        settings=loaded.settings.model_copy(
            update={
                "gemini_vlm": loaded.settings.gemini_vlm.model_copy(
                    update={"stages": ("edit_verifier", "audit")}
                )
            }
        ),
    )
    with (
        bind_edit_source(bound),
        pytest.raises(ClaudeSetupError, match="named_edit_call_refused"),
    ):
        admit_edit_call(tampered, request(), phase="planner", deadline=deadline)


def _large_png(width: int, height: int, color: str) -> bytes:
    buffer = io.BytesIO()
    with Image.new("RGB", (width, height), color) as image:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_dec976_visual_composition_ownership_and_gemini_verifier_settlement(
    owned_edit: tuple[ResolvedRuntimeSettings, bytes, bytes],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sqlite3
    from contextlib import closing

    from image_correction import gemini_vlm_provider
    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.evaluation_replay import (
        ReplayExpectations,
        canonical_plan_sha256,
        import_reviewed_plan_replay,
    )
    from image_correction.placement_verification import (
        ListedVerifier,
        PlacementVerificationPolicy,
        check_facts,
        judge_placement_verification,
        verifier_facts,
    )
    from image_correction.result_gate import FULL_PASS_REASONS, FinalResultStatus
    from image_correction.verification_contracts import VerificationEvidenceSource
    from image_correction.visual_composition import (
        ReviewedVisualContext,
        VisualEvidenceStore,
        visual_pipeline_verifier_from_settings,
    )
    from image_correction.visual_verifier import VisualVerificationUnverifiedError
    from tests.registry_authority_fixtures import review_registry
    from tests.unit.test_correction_pipeline import (
        CONFIG_SHA256 as CP_CONFIG_SHA256,
    )
    from tests.unit.test_correction_pipeline import (
        audit_context as cp_audit_context,
    )
    from tests.unit.test_correction_pipeline import (
        edit_plan_payload as cp_edit_plan_payload,
    )
    from tests.unit.test_correction_pipeline import (
        edit_request as cp_edit_request,
    )
    from tests.unit.test_correction_pipeline import (
        editor_result as cp_editor_result,
    )
    from tests.unit.test_correction_pipeline import (
        technical_report as cp_technical_report,
    )

    resolved, _, _ = owned_edit
    root = resolved.project_paths.root
    loaded_base, _ = _gemini_named_edit_settings(
        resolved, max_edge_px=1024, max_window_calls=20, tag="dec976-vc"
    )
    assert loaded_base.settings.named_edit_verification is not None
    assert loaded_base.settings.claude is not None and loaded_base.settings.gemini_vlm is not None
    large_source = _large_png(1536, 1024, "black")
    large_candidate = _large_png(1536, 1024, "red")
    large_source_path = "data/source-large.png"
    write(root, large_source_path, large_source)
    approval_pin = write(
        root,
        "data/approval-large.json",
        json.dumps(
            {
                "schema": "r3-e2e-edit-source-approval/1",
                "approved_by": "fixture-owner",
                "approved_at": "2026-11-29T09:43:36+07:00",
                "entries": [
                    {
                        "case_id": CASE,
                        "source_image": large_source_path,
                        "source_sha256": sha256(large_source),
                        "origin": "codex-image-tool",
                        "approved": True,
                    }
                ],
            }
        ).encode(),
    )
    updated_block = register(
        root,
        loaded_base.settings.named_edit_verification.model_copy(
            update={"approvals": (approval_pin,)}
        ),
        [
            NamedEditJob(
                mode="edit",
                arm="flux",
                case_id=CASE,
                source_sha256=sha256(large_source),
                prompt_sha256=sha256(PROMPT.encode("utf-8")),
                approval_sha256=approval_pin.sha256,
            )
        ],
        path="configs/edit-dec976-vc-large.json",
    )
    loaded = replace(
        loaded_base,
        settings=loaded_base.settings.model_copy(update={"named_edit_verification": updated_block}),
    )

    plan_payload = cp_edit_plan_payload()
    plan_payload["requirements"][0]["source"]["span"] = "màu đỏ"  # type: ignore[index]
    audit_ctx = AuditPlanValidationContext.model_validate(
        cp_audit_context().model_dump(mode="python") | {"original_prompt": PROMPT}
    )
    validated_plan = AuditPlan.validate_payload(plan_payload, context=audit_ctx)
    prompt_sha = sha256(PROMPT.encode("utf-8"))
    source_sha = sha256(large_source)
    replay = import_reviewed_plan_replay(
        {
            "plan": plan_payload,
            "provenance": {
                "replay_id": "replay-976",
                "plan_id": "plan-976",
                "evidence_source": "claude_live",
                "planner_provider_id": "claude",
                "planner_model_id": "claude-haiku-5-5",
                "prompt_revision": "V06",
                "prompt_sha256": prompt_sha,
                "source_sha256": source_sha,
                "config_sha256": CP_CONFIG_SHA256,
                "plan_sha256": canonical_plan_sha256(validated_plan),
                "reviewed": True,
                "frozen": True,
                "reviewed_by": "reviewer-1",
            },
        },
        context=audit_ctx,
        expected=ReplayExpectations(
            evidence_source="claude_live",
            planner_provider_id="claude",
            planner_model_id="claude-haiku-5-5",
            reviewed_by="reviewer-1",
            prompt_revision="V06",
            prompt_sha256=prompt_sha,
            source_sha256=source_sha,
            config_sha256=CP_CONFIG_SHA256,
        ),
    )
    monkeypatch.setattr("tests.registry_authority_fixtures.review_context", lambda: audit_ctx)
    authority = review_registry(root, replay, source_bytes=large_source)[1]
    context = ReviewedVisualContext.from_reviewed_plan(
        replay, authority=authority, original_prompt=PROMPT, applicable_knowledge={}
    )
    base_req = cp_edit_request(replay)
    source_payload = base_req.source.model_copy(
        update={
            "descriptor": base_req.source.descriptor.model_copy(
                update={
                    "sha256": source_sha,
                    "byte_count": len(large_source),
                    "size": base_req.source.descriptor.size.model_copy(
                        update={"width": 1536, "height": 1024}
                    ),
                }
            ),
            "data": large_source,
        }
    )
    req = base_req.model_copy(
        update={
            "source": source_payload,
            "regions": tuple(
                r.model_copy(update={"source_sha256": source_sha}) for r in base_req.regions
            ),
        }
    )
    cand_payload = source_payload.model_copy(
        update={
            "descriptor": source_payload.descriptor.model_copy(
                update={
                    "image_id": "candidate-1",
                    "role": source_payload.descriptor.role.__class__.CANDIDATE,
                    "sha256": sha256(large_candidate),
                    "byte_count": len(large_candidate),
                }
            ),
            "data": large_candidate,
        }
    )
    base_ed = cp_editor_result()
    ed_result = base_ed.model_copy(
        update={
            "candidate": cand_payload,
            "provenance": base_ed.provenance.model_copy(
                update={
                    "raw_candidate_sha256": sha256(large_candidate),
                    "raw_candidate_byte_count": len(large_candidate),
                }
            ),
        }
    )
    tech_report = cp_technical_report().model_copy(
        update={"source_sha256": source_sha, "candidate_sha256": sha256(large_candidate)}
    )
    if not (root / "prompts").exists():
        import shutil

        shutil.copytree(Path(__file__).resolve().parents[2] / "prompts", root / "prompts")

    source_binding = admit(loaded, large_source, owner="job-976")
    # Ownership & route refusals never compose a Gemini verifier.
    with bind_edit_source(None), pytest.raises(ValueError, match="owned candidate route"):
        visual_pipeline_verifier_from_settings(
            loaded,
            context=context,
            reviewed_plan=replay,
            authority=authority,
            allow_cloud=True,
            escalation_job_id="job-976",
            named_edit_route_id="flux2-klein-images-edit",
        )
    with bind_edit_source(source_binding):
        with pytest.raises(ValueError, match="forbids cloud verification"):
            visual_pipeline_verifier_from_settings(
                loaded,
                context=context,
                reviewed_plan=replay,
                authority=authority,
                allow_cloud=False,
                escalation_job_id="job-976",
                named_edit_route_id="flux2-klein-images-edit",
            )
        for bad_kwargs in (
            {"escalation_job_id": None},
            {"escalation_job_id": "other-job"},
            {"named_edit_route_id": "wrong-route"},
            {"context": context.model_copy(update={"source_sha256": "0" * 64})},
            {"context": context.model_copy(update={"original_prompt_sha256": "0" * 64})},
        ):
            kwargs: dict[str, Any] = {
                "context": context,
                "reviewed_plan": replay,
                "authority": authority,
                "allow_cloud": True,
                "escalation_job_id": "job-976",
                "named_edit_route_id": "flux2-klein-images-edit",
            }
            kwargs.update(bad_kwargs)
            with pytest.raises(ValueError, match="owned candidate route"):
                visual_pipeline_verifier_from_settings(loaded, **kwargs)
    for bad_source in (
        replace(source_binding, job=source_binding.job.model_copy(update={"arm": "codex"})),
        replace(source_binding, manifest_sha256="0" * 64),
        replace(source_binding, window="other-window"),
    ):
        with (
            bind_edit_source(bad_source),
            pytest.raises(ValueError, match="owned candidate route"),
        ):
            visual_pipeline_verifier_from_settings(
                loaded,
                context=context,
                reviewed_plan=replay,
                authority=authority,
                allow_cloud=True,
                escalation_job_id="job-976",
                named_edit_route_id="flux2-klein-images-edit",
            )
    tampered_stages = replace(
        loaded,
        settings=loaded.settings.model_copy(
            update={
                "gemini_vlm": loaded.settings.gemini_vlm.model_copy(
                    update={"stages": ("edit_verifier", "audit")}
                )
            }
        ),
    )
    with (
        bind_edit_source(source_binding),
        pytest.raises(ValueError, match="isolated Gemini verifier route"),
    ):
        visual_pipeline_verifier_from_settings(
            tampered_stages,
            context=context,
            reviewed_plan=replay,
            authority=authority,
            allow_cloud=True,
            escalation_job_id="job-976",
            named_edit_route_id="flux2-klein-images-edit",
        )

    def reply_for_schema(**kwargs: Any) -> Any:
        raw_schema = kwargs["config"].response_json_schema
        reply: dict[str, Any] = {}
        for key, item in raw_schema["properties"].items():
            props = item["properties"]
            entry: dict[str, Any] = {
                "evidence": "Edited as requested; identity preserved.",
                "answer": props["answer"]["enum"][0],
            }
            if "requirement" in props:
                req_text = props["requirement"].get("const") or props["requirement"]["enum"][0]
                entry = {"requirement": req_text, **entry}
            reply[key] = entry
        return gemini_response(json.dumps(reply), model_version="gemini-3.1-flash-lite")

    clients: list[GeminiFakeClient] = []

    def fake_official_client(*, api_key: str, trust_env: bool, http_options: Any) -> Any:
        client = GeminiFakeClient(None)

        async def generate_content(**call_kwargs: Any) -> Any:
            client.models.calls.append(call_kwargs)
            return reply_for_schema(**call_kwargs)

        client.models.generate_content = generate_content  # type: ignore[method-assign]
        clients.append(client)
        return client

    monkeypatch.setattr(gemini_vlm_provider, "official_gemini_client", fake_official_client)
    evidence = VisualEvidenceStore()
    with bind_edit_source(source_binding):
        adapter = visual_pipeline_verifier_from_settings(
            loaded,
            context=context,
            reviewed_plan=replay,
            authority=authority,
            evidence_store=evidence,
            allow_cloud=True,
            escalation_job_id="job-976",
            named_edit_route_id="flux2-klein-images-edit",
        )
        try:
            report = adapter(req, ed_result, tech_report)
        finally:
            adapter.close()

    assert len(clients) == 1 and len(clients[0].models.calls) == 1
    parts = clients[0].models.calls[0]["contents"].parts
    image_parts = [part for part in parts if getattr(part, "inline_data", None) is not None]
    assert len(image_parts) == 2
    for part in image_parts:
        with Image.open(io.BytesIO(part.inline_data.data)) as transferred:
            assert max(transferred.size) == 1024

    with closing(sqlite3.connect(root / loaded.settings.gemini_vlm.ledger.path)) as conn:
        rows = conn.execute(
            "SELECT stage, state FROM gemini_vlm_reservations ORDER BY rowid"
        ).fetchall()
    assert rows == [("edit_verifier", "succeeded")]
    assert (
        read_named_edit_counts(
            root / loaded.settings.claude.ledger.path, loaded.settings.claude.ledger
        )
        == {}
    )
    assert report.provenance.verifier_provider_id == "gemini"
    assert report.provenance.verifier_model_id == "gemini-3.1-flash-lite"
    assert report.provenance.relation == "different_provider"
    assert report.provenance.is_independent_from_planner is True
    assert report.provenance.evidence_source is VerificationEvidenceSource.LIVE_SERVICE

    req_id = plan_payload["requirements"][0]["id"]
    judgement = judge_placement_verification(
        policy=PlacementVerificationPolicy(
            pass_policy="independent",
            verifiers=(ListedVerifier("gemini", "gemini-3.1-flash-lite"),),
            not_applicable_kinds=frozenset({"global"}),
        ),
        placers=frozenset({("claude", "claude-haiku-5-5")}),
        verifier=verifier_facts(report.provenance),
        checks=check_facts(
            decision=SimpleNamespace(
                status=FinalResultStatus.PASSED_AUTOMATED_CHECKS,
                reason_codes=FULL_PASS_REASONS,
                advisory_check_ids=(),
                trusted_visual_evidence=True,
                candidate_retained_sha256=sha256(large_candidate),
            ),
            visual=report,
            stored_requirements=plan_payload["requirements"],
            stored_edits=[{"operation": "add", "requirement_ids": [req_id]}],
            ledger_kinds={req_id: "entity"},
            frozen_open=(),
            automatic_boxes=True,
        ),
    )
    assert judgement.verified is True

    # Prompt missing from GeminiJobManifest raises arm_job_not_registered (never calls key/SDK).
    from image_correction.gemini_vlm_manifest import gemini_manifest_document

    assert loaded.settings.gemini_vlm is not None
    other_gemini_bytes = gemini_manifest_document(
        loaded.settings.gemini_vlm.window.authorizing_decision,
        [("edit", sha256(b"another-registered-prompt"))],
        loaded.settings.gemini_vlm.arm_limits(),
    )
    other_gemini_pin = write(root, "configs/gemini-dec976-other-jobs.json", other_gemini_bytes)
    unreg_gemini = loaded.settings.gemini_vlm.model_copy(
        update={
            "window": loaded.settings.gemini_vlm.window.model_copy(
                update={
                    "job_manifest_path": other_gemini_pin.path,
                    "job_manifest_sha256": other_gemini_pin.sha256,
                }
            )
        }
    )
    unreg_loaded = replace(
        loaded, settings=loaded.settings.model_copy(update={"gemini_vlm": unreg_gemini})
    )
    unreg_binding = admit(unreg_loaded, large_source, owner="job-976-unreg")
    clients_before = len(clients)
    with bind_edit_source(unreg_binding):
        unreg_adapter = visual_pipeline_verifier_from_settings(
            unreg_loaded,
            context=context,
            reviewed_plan=replay,
            authority=authority,
            allow_cloud=True,
            escalation_job_id="job-976-unreg",
            named_edit_route_id="flux2-klein-images-edit",
        )
        try:
            with pytest.raises(VisualVerificationUnverifiedError) as unreg_err:
                unreg_adapter(req, ed_result, tech_report)
            assert unreg_err.value.reason == "arm_job_not_registered"
        finally:
            unreg_adapter.close()
    assert len(clients) == clients_before

    # Exhausted Gemini window budget raises closed window_exhausted (no fallback to Claude).
    one_call_base, _ = _gemini_named_edit_settings(
        resolved,
        max_edge_px=1024,
        max_window_calls=1,
        gemini_ledger_path=".tmp/gemini-edit-976-exhaust-ledger.sqlite3",
        decision="9761",
        tag="dec976-exhaust",
    )
    assert one_call_base.settings.named_edit_verification is not None
    one_call_block = register(
        root,
        one_call_base.settings.named_edit_verification.model_copy(
            update={"approvals": (approval_pin,)}
        ),
        [
            NamedEditJob(
                mode="edit",
                arm="flux",
                case_id=CASE,
                source_sha256=sha256(large_source),
                prompt_sha256=prompt_sha,
                approval_sha256=approval_pin.sha256,
            )
        ],
        path="configs/edit-dec976-exhaust-large.json",
    )
    one_call_loaded = replace(
        one_call_base,
        settings=one_call_base.settings.model_copy(
            update={"named_edit_verification": one_call_block}
        ),
    )
    one_call_binding = admit(one_call_loaded, large_source, owner="job-976-cap1")
    with bind_edit_source(one_call_binding):
        cap1 = visual_pipeline_verifier_from_settings(
            one_call_loaded,
            context=context,
            reviewed_plan=replay,
            authority=authority,
            allow_cloud=True,
            escalation_job_id="job-976-cap1",
            named_edit_route_id="flux2-klein-images-edit",
        )
        try:
            assert cap1(req, ed_result, tech_report).provenance.verifier_provider_id == "gemini"
            with pytest.raises(VisualVerificationUnverifiedError) as exhaust_err:
                cap1(req, ed_result, tech_report, verification_suffix="pass-2")
            assert exhaust_err.value.reason == "window_exhausted"
        finally:
            cap1.close()


def _noisy_png(width: int, height: int, seed: bytes) -> bytes:
    raw_pixels = hashlib.shake_128(seed).digest(width * height * 3)
    buffer = io.BytesIO()
    with Image.frombytes("RGB", (width, height), raw_pixels) as image:
        image.save(buffer, format="PNG")
    return buffer.getvalue()


def _png_with_exif_orientation(width: int, height: int, orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    buffer = io.BytesIO()
    with Image.new("RGB", (width, height), "black") as image:
        image.save(buffer, format="PNG", exif=exif.tobytes())
    return buffer.getvalue()


def _named_stage_double(
    resolved: ResolvedRuntimeSettings,
    *,
    phase: str,
) -> tuple[NamedEditStageClient, FakeClient, DummySecretLoader]:
    fake = FakeClient()
    loader = DummySecretLoader()
    adapter = NamedEditStageClient(
        resolved,
        phase=phase,
        client_factory=FakeFactory(fake),
        secret_loader=cast(SecretLoader, loader),
    )
    return adapter, fake, loader


@pytest.mark.parametrize(("width", "height"), [(1536, 1024), (1774, 887)])
@pytest.mark.asyncio
async def test_named_edit_large_source_fits_configured_max_edge(
    tmp_path: Path,
    width: int,
    height: int,
) -> None:
    source = _large_png(width, height, "black")
    resolved, _, _ = _make_owned_edit(
        tmp_path,
        source=source,
        max_edge_px=1024,
        max_image_pixels=16_777_216,
        max_image_bytes=16_777_216,
    )
    varied = _with_claude_audit_runtime(resolved, audit_slots=1, audit_limit=2)
    adapter, fake, loader = _named_stage_double(varied, phase="audit")
    stage_request = request(
        role="audit",
        images=(
            ClaudeImage("SOURCE", "source", "image/png", width, height, sha256(source), source),
        ),
    )
    with bind_edit_source(admit(varied, source)):
        completion = await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    assert loader.calls == len(fake.calls) == 1
    assert fake.closed
    images_receipt = cast(list[dict[str, Any]], completion.receipt["images"])
    assert len(images_receipt) == 1
    entry = images_receipt[0]
    expected_height = round(height * (1024 / width))
    assert entry["original_sha256"] == sha256(source)
    assert entry["transfer_sha256"] != entry["original_sha256"]
    assert entry["transfer_scaled"] is True
    assert (entry["original_width"], entry["original_height"]) == (width, height)
    assert (entry["width"], entry["height"]) == (1024, expected_height)
    assert max(int(entry["width"]), int(entry["height"])) <= 1024

    sent_bytes = base64.b64decode(
        next(
            item["source"]["data"]
            for item in fake.calls[0]["messages"][0]["content"]
            if item["type"] == "image"
        )
    )
    assert sha256(sent_bytes) == entry["transfer_sha256"]
    with Image.open(io.BytesIO(sent_bytes)) as sent_image:
        assert sent_image.size == (1024, expected_height)


@pytest.mark.asyncio
async def test_named_edit_image_transfer_max_edge_override_scales_to_configured_bound(
    tmp_path: Path,
) -> None:
    source = _large_png(1536, 1024, "black")
    resolved, _, candidate = _make_owned_edit(
        tmp_path,
        source=source,
        max_edge_px=768,
        max_image_pixels=16_777_216,
        max_image_bytes=16_777_216,
    )
    adapter, fake, loader = _named_stage_double(resolved, phase="verification")
    stage_request = request(
        role="verification",
        images=(
            ClaudeImage("SOURCE", "source", "image/png", 1536, 1024, sha256(source), source),
            checked_image("CANDIDATE", candidate),
        ),
    )
    source_binding = admit(resolved, source)
    candidate_binding = EditCandidateBinding(
        source_binding,
        sha256(candidate),
        sha256(b"plan"),
        0,
    )
    with bind_edit_candidate(candidate_binding):
        completion = await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    assert loader.calls == len(fake.calls) == 1
    assert fake.closed
    images_receipt = cast(list[dict[str, Any]], completion.receipt["images"])
    assert len(images_receipt) == 2
    source_entry, candidate_entry = images_receipt
    assert (source_entry["width"], source_entry["height"]) == (768, 512)
    assert source_entry["transfer_scaled"] is True
    assert source_entry["original_sha256"] == sha256(source)
    assert source_entry["transfer_sha256"] != source_entry["original_sha256"]
    assert (candidate_entry["width"], candidate_entry["height"]) == (32, 32)
    assert candidate_entry["transfer_scaled"] is False
    assert candidate_entry["original_sha256"] == sha256(candidate)


@pytest.mark.asyncio
async def test_named_edit_sends_a_rotated_source_upright_under_its_registered_bytes(
    tmp_path: Path,
) -> None:
    source = _png_with_exif_orientation(64, 48, 6)
    resolved, _, _ = _make_owned_edit(
        tmp_path,
        source=source,
        max_edge_px=1024,
        max_image_pixels=16_777_216,
        max_image_bytes=16_777_216,
    )
    varied = _with_claude_audit_runtime(resolved, audit_slots=1, audit_limit=2)
    adapter, fake, loader = _named_stage_double(varied, phase="audit")
    stage_request = request(
        role="audit",
        images=(ClaudeImage("SOURCE", "source", "image/png", 48, 64, sha256(source), source),),
    )
    with bind_edit_source(admit(varied, source)):
        completion = await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    assert loader.calls == len(fake.calls) == 1
    (entry,) = cast(list[dict[str, Any]], completion.receipt["images"])
    assert (entry["width"], entry["height"]) == (48, 64)
    assert entry["original_sha256"] == sha256(source) != entry["transfer_sha256"]


@pytest.mark.asyncio
async def test_named_edit_refuses_corrupted_image_bytes_before_dispatch(
    tmp_path: Path,
) -> None:
    valid_png = _large_png(64, 64, "black")
    corrupted = valid_png[:40] + b"\x00\x00\x00\x00corrupt"
    resolved, _, _ = _make_owned_edit(
        tmp_path,
        source=corrupted,
        max_edge_px=1024,
        max_image_pixels=16_777_216,
        max_image_bytes=16_777_216,
    )
    varied = _with_claude_audit_runtime(resolved, audit_slots=1, audit_limit=2)
    adapter, fake, loader = _named_stage_double(varied, phase="audit")
    stage_request = request(
        role="audit",
        images=(
            ClaudeImage("SOURCE", "source", "image/png", 64, 64, sha256(corrupted), corrupted),
        ),
    )
    with (
        bind_edit_source(admit(varied, corrupted)),
        pytest.raises(ClaudePreDispatchError, match="named_edit_attachment_refused"),
    ):
        await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    assert loader.calls == len(fake.calls) == 0


@pytest.mark.asyncio
async def test_named_edit_refuses_when_images_exceed_max_total_image_bytes(
    tmp_path: Path,
) -> None:
    source = _noisy_png(256, 256, b"named-edit-total-source")
    candidate = _noisy_png(256, 256, b"named-edit-total-candidate")
    resolved, _, _ = _make_owned_edit(
        tmp_path,
        source=source,
        candidate=candidate,
        max_edge_px=1024,
        max_transfer_bytes=250_000,
        min_edge_px=256,
        max_total_image_bytes=300_000,
        max_image_pixels=16_777_216,
        max_image_bytes=16_777_216,
    )
    adapter, fake, loader = _named_stage_double(resolved, phase="verification")
    stage_request = request(
        role="verification",
        images=(
            ClaudeImage("SOURCE", "source", "image/png", 256, 256, sha256(source), source),
            ClaudeImage(
                "CANDIDATE", "candidate", "image/png", 256, 256, sha256(candidate), candidate
            ),
        ),
    )
    source_binding = admit(resolved, source)
    candidate_binding = EditCandidateBinding(
        source_binding,
        sha256(candidate),
        sha256(b"plan"),
        0,
    )
    with (
        bind_edit_candidate(candidate_binding),
        pytest.raises(ClaudeImageTransferError, match="exceed the total transfer bound"),
    ):
        await adapter.complete(stage_request, dict, deadline=time.monotonic() + 30)

    assert loader.calls == len(fake.calls) == 0
