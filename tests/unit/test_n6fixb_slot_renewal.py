"""n6fixb cause C: one rerun grant renews every per-case role slot (fail closed)."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_call_ledger import ClaudeNamedEditSlotReservedError
from image_correction.claude_capabilities import ClaudePreDispatchError
from image_correction.claude_runtime import NamedEditStageClient
from image_correction.config import ResolvedRuntimeSettings
from image_correction.named_edit_manifest import NamedEditJob, load_edit_manifest, sha256
from image_correction.named_edit_verification import (
    EditCandidateBinding,
    EditSourceBinding,
    admit_edit_call,
    bind_edit_audit_slot,
    bind_edit_candidate,
    bind_edit_source,
    named_edit_call_id,
    named_edit_planner_normal_index,
    named_edit_renewed_index,
)
from image_correction.secrets import SecretLoader
from tests.unit import test_named_edit_verification
from tests.unit.claude_fixtures import DummySecretLoader, FakeClient, FakeFactory, request
from tests.unit.test_named_edit_verification import (
    _with_claude_audit_runtime,
    admit,
    checked_image,
    register,
)

owned_edit = test_named_edit_verification.owned_edit
Edit = tuple[ResolvedRuntimeSettings, bytes, bytes]


def with_planner_reruns(
    resolved: ResolvedRuntimeSettings, grants: tuple[str, ...], *, path: str | None = None
) -> ResolvedRuntimeSettings:
    """The flux jobs carry ``grants`` in a freshly registered manifest (one path per call)."""

    block = resolved.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(resolved.project_paths, block)
    jobs = [
        NamedEditJob.model_validate(job.model_dump() | {"planner_rerun_grants": grants})
        if job.arm == "flux"
        else job
        for job in manifest.jobs
    ]
    updated = register(
        resolved.project_paths.root,
        block,
        jobs,
        path=path or f"configs/edit-rerun-{'-'.join(grants)}.json",
    )
    return replace(
        resolved, settings=resolved.settings.model_copy(update={"named_edit_verification": updated})
    )


# The fixture grants flux: audit 3 (set below), reader 1 (reviewed_second_reader), verification 2.
AUDIT_CAP, READER_CAP, VERIFICATION_CAP = 3, 1, 2


def _roles(resolved: ResolvedRuntimeSettings, bound: EditSourceBinding) -> dict[str, str]:
    """The call id of every renewable slot of the bound job, keyed by role and slot."""

    deadline = time.monotonic() + 30
    ids: dict[str, str] = {}
    with bind_edit_source(bound):
        for slot in range(AUDIT_CAP):
            with bind_edit_audit_slot(slot):
                ids[f"audit-{slot}"] = admit_edit_call(
                    resolved, request(role="audit"), phase="audit", deadline=deadline
                )[0]
        ids["reader"] = admit_edit_call(
            resolved,
            request(role="reader"),
            phase="reader",
            deadline=deadline,
            reader="reviewed_second_reader",
        )[0]
        ids["planner"] = admit_edit_call(resolved, request(), phase="planner", deadline=deadline)[0]
        ids["repair"] = admit_edit_call(
            resolved, request(attempt="repair"), phase="planner", deadline=deadline
        )[0]
    return ids


def _verification_ids(
    resolved: ResolvedRuntimeSettings, source: bytes, candidate: bytes
) -> list[str]:
    bound = admit(resolved, source)
    ids = []
    for index in range(VERIFICATION_CAP):
        binding = EditCandidateBinding(bound, sha256(candidate), sha256(b"plan"), index)
        stage_request = request(
            role="verification",
            images=(checked_image("SOURCE", source), checked_image("CANDIDATE", candidate)),
        )
        with bind_edit_candidate(binding):
            ids.append(
                admit_edit_call(
                    resolved,
                    stage_request,
                    phase="verification",
                    deadline=time.monotonic() + 30,
                )[0]
            )
    return ids


def test_a_grant_gives_every_role_a_fresh_disjoint_block_of_slots(owned_edit: Edit) -> None:
    resolved, source, _ = owned_edit
    base = _with_claude_audit_runtime(resolved, audit_slots=AUDIT_CAP, audit_limit=12)
    first = _roles(base, admit(base, source))
    granted = with_planner_reruns(base, ("854",))
    second = _roles(granted, admit(granted, source))
    twice = with_planner_reruns(base, ("854", "900"), path="configs/edit-rerun-twice.json")
    third = _roles(twice, admit(twice, source))
    every = [*first.values(), *second.values(), *third.values()]
    assert len(every) == len(set(every)), "a slot id repeats across generations or roles"
    bound = admit(granted, source)
    for slot in range(AUDIT_CAP):
        assert second[f"audit-{slot}"] == named_edit_call_id(bound, "audit", AUDIT_CAP + slot, None)
    assert second["reader"] == named_edit_call_id(
        bound, "reader", READER_CAP, "reviewed_second_reader"
    )


async def test_a_rerun_grant_makes_the_spent_audit_slot_usable_once(owned_edit: Edit) -> None:
    resolved, source, _ = owned_edit
    base = _with_claude_audit_runtime(resolved, audit_slots=AUDIT_CAP, audit_limit=12)
    fake = FakeClient()
    loader = DummySecretLoader()
    audit_request = request(role="audit", images=(checked_image("SOURCE", source),))

    async def send(settings: ResolvedRuntimeSettings, slot: int) -> None:
        stage = NamedEditStageClient(
            settings,
            phase="audit",
            client_factory=FakeFactory(fake),
            secret_loader=cast(SecretLoader, loader),
        )
        with bind_edit_source(admit(settings, source)), bind_edit_audit_slot(slot):
            await stage.complete(audit_request, dict, deadline=time.monotonic() + 30)

    await send(base, 0)
    with pytest.raises(ClaudeNamedEditSlotReservedError):
        await send(base, 0)  # no grant: the spent slot stays spent
    granted = with_planner_reruns(base, ("854",))
    await send(granted, 0)  # the grant renews it
    with pytest.raises(ClaudeNamedEditSlotReservedError):
        await send(granted, 0)  # once per grant
    await send(granted, 2)
    assert len(fake.calls) == 3


def test_a_tampered_or_unregistered_grant_is_refused(owned_edit: Edit) -> None:
    resolved, source, _ = owned_edit
    base = _with_claude_audit_runtime(resolved, audit_slots=AUDIT_CAP, audit_limit=12)
    once = with_planner_reruns(base, ("854",))
    registered = admit(once, source)
    deadline = time.monotonic() + 30
    forged_jobs = (
        # An extra grant the registered manifest does not carry.
        NamedEditJob.model_validate(
            registered.job.model_dump() | {"planner_rerun_grants": ("854", "900")}
        ),
        # A grant on a manifest that registered none.
        NamedEditJob.model_validate(registered.job.model_dump() | {"planner_rerun_grants": ("1",)}),
    )
    for forged in forged_jobs:
        binding = replace(registered, job=forged)
        for phase, role in (("audit", "audit"), ("planner", "planner"), ("reader", "reader")):
            with bind_edit_source(binding), pytest.raises(ClaudePreDispatchError) as refused:
                admit_edit_call(
                    once,
                    request(role=role),
                    phase=cast(Any, phase),
                    deadline=deadline,
                    reader="reviewed_second_reader" if phase == "reader" else None,
                )
            assert refused.value.code == "named_edit_job_not_registered"
    # The manifest without any grant refuses the granted job as well (its pin differs).
    with bind_edit_source(registered), pytest.raises(ClaudePreDispatchError) as refused:
        admit_edit_call(base, request(role="audit"), phase="audit", deadline=deadline)
    assert refused.value.code in {"named_edit_call_refused", "named_edit_job_not_registered"}


def test_a_slot_outside_its_cap_has_no_index_in_any_generation(owned_edit: Edit) -> None:
    resolved, source, _ = owned_edit
    base = _with_claude_audit_runtime(resolved, audit_slots=AUDIT_CAP, audit_limit=12)
    granted = with_planner_reruns(base, ("854", "858"))
    bound = admit(granted, source)
    deadline = time.monotonic() + 30
    for bad in (AUDIT_CAP, -1, True, 2 * AUDIT_CAP):
        with (
            bind_edit_source(bound),
            bind_edit_audit_slot(cast(Any, bad)),
            pytest.raises(ClaudePreDispatchError, match="slot_refused"),
        ):
            admit_edit_call(granted, request(role="audit"), phase="audit", deadline=deadline)


def test_a_reader_surface_without_a_grant_and_the_codex_arm_stay_refused(owned_edit: Edit) -> None:
    resolved, source, _ = owned_edit
    granted = with_planner_reruns(resolved, ("854",))
    bound = admit(granted, source)
    with bind_edit_source(bound), pytest.raises(ClaudePreDispatchError, match="slot_refused"):
        admit_edit_call(
            granted,
            request(role="reader"),
            phase="reader",
            deadline=time.monotonic() + 30,
            reader="model_text_reader",
        )
    # The Codex arm keeps one verification slot and cannot carry a rerun grant.
    block = granted.settings.named_edit_verification
    assert block is not None
    manifest, _ = load_edit_manifest(granted.project_paths, block)
    codex = next(job for job in manifest.jobs if job.arm == "codex")
    assert codex.planner_rerun_grants == ()
    with pytest.raises(ValueError, match="FLUX edit arm"):
        NamedEditJob.model_validate(codex.model_dump() | {"planner_rerun_grants": ["854"]})


def test_verification_slots_renew_per_grant(owned_edit: Edit) -> None:
    resolved, source, candidate = owned_edit
    first = _verification_ids(resolved, source, candidate)
    granted = with_planner_reruns(resolved, ("854",))
    second = _verification_ids(granted, source, candidate)
    assert len({*first, *second}) == 2 * VERIFICATION_CAP
    bound = admit(granted, source)
    assert second == [
        named_edit_call_id(bound, "verification", VERIFICATION_CAP + index, None)
        for index in range(VERIFICATION_CAP)
    ]


_CASES = st.lists(st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True), min_size=1, max_size=3)
_GRANTS = st.lists(st.integers(min_value=1, max_value=900), max_size=4, unique=True)


def _role_caps() -> list[tuple[str, int]]:
    return [("audit", AUDIT_CAP), ("verification", VERIFICATION_CAP), ("reader", READER_CAP)]


def _binding(case: str, grants: list[int]) -> EditSourceBinding:
    job = NamedEditJob(
        mode="edit",
        arm="flux",
        case_id=case,
        source_sha256="1" * 64,
        prompt_sha256="2" * 64,
        approval_sha256="3" * 64,
        planner_rerun_grants=tuple(str(item) for item in sorted(grants)),
    )
    return EditSourceBinding(job, "4" * 64, "window", "owner")


@given(cases=_CASES, grants=_GRANTS)
def test_property_slot_ids_are_unique_across_case_role_index_and_grant(
    cases: list[str], grants: list[int]
) -> None:
    seen: dict[str, tuple[Any, ...]] = {}
    for case in dict.fromkeys(cases):
        for generation in range(len(grants) + 1):
            binding = _binding(case, grants[:generation])
            job = binding.job
            slots: list[tuple[Any, ...]] = [
                (role, slot, named_edit_renewed_index(job, cap, slot))
                for role, cap in _role_caps()
                for slot in range(cap)
            ]
            for role, slot, index in slots:
                reader = "reviewed_second_reader" if role == "reader" else None
                key = (case, role, slot, generation)
                call_id = named_edit_call_id(binding, cast(Any, role), index, cast(Any, reader))
                assert seen.setdefault(call_id, key) == key, (call_id, seen[call_id], key)
            for repair in (0, 1):
                index = named_edit_planner_normal_index(generation) + repair
                key = (case, "planner", repair, generation)
                call_id = named_edit_call_id(binding, "planner", index, None)
                assert seen.setdefault(call_id, key) == key


@given(
    grants=_GRANTS,
    cap=st.integers(min_value=0, max_value=5),
    slot=st.one_of(st.integers(min_value=-3, max_value=9), st.just(True), st.just(False)),
)
def test_property_a_slot_without_its_cap_is_refused(
    grants: list[int], cap: int, slot: object
) -> None:
    job = _binding("case-a", grants).job
    if type(slot) is int and 0 <= slot < cap:
        assert named_edit_renewed_index(job, cap, slot) == len(grants) * cap + slot
    else:
        with pytest.raises(ClaudePreDispatchError):
            named_edit_renewed_index(job, cap, cast(Any, slot))
