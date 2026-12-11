"""R3-REF-VERIFY (R-250) in the orchestrator: one heavy stage between retrieval and enhancement.

Labelled doubles only (``ScriptedStages`` with a scripted VLM); nothing here is live inference.
Pre-mortem rows 4.2 (heavy slot), 4.3 (cancel), 4.4 (timing and overrun), 6.1 (a drop is not a
cap) and 6.4 (the stored bundle is the verified one) are covered here.
"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import image_correction.generation_pipeline as pipeline_module
from image_correction.auto_references import editor_entries
from image_correction.config import (
    GenerationCorrectionSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.generation_correction import InProcessGenerationCorrector
from image_correction.generation_jobs import GenerationJobState, read_verified_bundle
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifierError,
)
from image_correction.generation_references import (
    FROZEN_MEMBER_UNVERIFIED,
    REFERENCE_VERIFICATION_UNAVAILABLE,
    frozen_member_bindings,
)
from image_correction.generation_resume import REFERENCE_VERIFICATION_MISSING
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.config_factories import generation_correction_payload
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_pipeline_doubles import ScriptedStages, pipeline_settings
from tests.unit.test_generation_correction_stage import StubCorrector
from tests.unit.test_generation_pipeline_failures import (
    ACTOR,
    PAIR,
    dated,
    finished,
    submit,
    until,
)
from tests.unit.test_generation_reference_verification import (
    ScriptedVerifier,
    retrieved,
    verdicts,
    verify,
)
from tests.unit.test_generation_resume_pipeline import (
    CONFIG,
    DATED,
    Crashed,
    _clone,
    crash,
    restart,
)
from tests.unit.test_generation_retrieval import (
    REFERENCE_VERIFICATION,
    Service,
    _client,
    _keyword_set,
    _refs,
    retrieval_settings,
)
from tests.unit.test_r3_gen_8gb_profile import ROOT, raw_example

State = GenerationJobState


def verifying_setup(refs: Any = None, **verification: Any) -> tuple[Any, ScriptedStages]:
    keyword_set = _keyword_set(PAIR)
    service = Service(_refs(keyword_set) if refs is None else refs)
    settings = pipeline_settings(
        retrieval=retrieval_settings(
            reference_verification={**REFERENCE_VERIFICATION, **verification}
        )
    )
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(service))
    stages.plan_text = PAIR
    stages.reference_verifier = ScriptedVerifier()
    return settings, stages


def scripted(stages: ScriptedStages) -> ScriptedVerifier:
    assert isinstance(stages.reference_verifier, ScriptedVerifier)
    return stages.reference_verifier


def sent_images(stages: ScriptedStages) -> tuple[bytes, ...]:
    return tuple(stages.calls["generate_args"][0][2])


@pytest.mark.asyncio
async def test_verified_references_are_sent_and_the_stage_is_timed(tmp_path: Path) -> None:
    settings, stages = verifying_setup()
    service, _, store = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    names = stages.names()
    assert (
        names.index("retrieve") < names.index("verify_references") < names.index("prepare_prompt")
    )
    entry = next(
        item for item in job.record["timeline"] if item["stage"] == "reference_verification"
    )
    assert entry["started_at"] is not None and entry["finished_at"] >= entry["started_at"]
    evidence = job.record["reference_verification"]
    assert evidence["status"] == "verified" and evidence["calls"] == 2
    stored = read_verified_bundle(store, job.job_id)
    assert stored.sha256 == job.record["retrieval"]["bundle_sha256"] == evidence["bundle_sha256"]
    assert stored.reference_verification is not None
    assert len(sent_images(stages)) == 3 and job.record["caps"] == []
    await service.aclose()


@pytest.mark.asyncio
async def test_a_dropped_reference_is_never_sent_stored_or_capped(tmp_path: Path) -> None:
    """6.1, 6.4: the generator, acceptance and the stored bundle see only the kept ones."""

    settings, stages = verifying_setup()
    scripted(stages).answer = verdicts(R1="drop_conflict")
    service, _, store = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED, job.record
    stored = read_verified_bundle(store, job.job_id)
    kept = tuple(item.blob_id for item in stored.references)
    assert len(kept) == 2 and job.record["retrieval"]["references"] == 2
    accepted = stages.calls["accept_args"][0]["references"]
    assert len(sent_images(stages)) == len(accepted) == 2
    assert job.record["caps"] == []
    assert job.record["reference_verification"]["verdicts"]["R1"] == "drop_conflict"
    await service.aclose()


@pytest.mark.asyncio
async def test_a_failed_verification_sends_nothing_and_caps_the_job(tmp_path: Path) -> None:
    settings, stages = verifying_setup()
    scripted(stages).answer = lambda _ids, _call: ReferenceVerifierError("timeout")
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.state is State.COMPLETED_UNVERIFIED
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert job.record["reference_verification"]["failure"] == "vlm_timeout"
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_stage_overrun_is_unavailable_and_capped_not_the_job_deadline(
    tmp_path: Path,
) -> None:
    settings, stages = verifying_setup(timeout_seconds=1)
    stages.on_verify = lambda _context: time.sleep(1.4)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    entry = next(
        item for item in job.record["timeline"] if item["stage"] == "reference_verification"
    )
    assert entry.get("overrun") is True
    assert job.record["reference_verification"]["failure"] == "stage_timeout"
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.parametrize("kind", ["foreign_bundle", "exception"])
@pytest.mark.asyncio
async def test_a_stage_result_that_is_not_this_bundles_verification_fails_closed(
    tmp_path: Path, kind: str
) -> None:
    settings, stages = verifying_setup()
    other, other_images, other_ledger = retrieved("entity:cat, entity:dog")

    def override(_bundle: Any) -> ReferenceVerificationResult:
        if kind == "exception":
            raise RuntimeError("stage bug")

        return verify(
            ScriptedVerifier(), other, other_images, other_ledger, text="entity:cat, entity:dog"
        )

    stages.verify_override = override
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert job.record["reference_verification"]["failure"] == (
        "orchestrator_error" if kind == "exception" else "verification_binding_mismatch"
    )
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert sent_images(stages) == ()
    await service.aclose()


@pytest.mark.asyncio
async def test_a_cancel_during_verification_is_cancelled_never_capped(tmp_path: Path) -> None:
    """4.3."""

    settings, stages = verifying_setup()
    started = threading.Event()

    def block(context: Any) -> None:
        started.set()
        while not context.cancelled():
            time.sleep(0.01)

    stages.on_verify = block
    service, _, _ = dated(tmp_path, settings, stages)
    job = await submit(service)
    await until(started.is_set)
    cancelled = await service.cancel(ACTOR, job.job_id)
    assert cancelled.state is State.CANCELLED
    assert "prepare_prompt" not in stages.names() and "generate_call" not in stages.names()
    assert REFERENCE_VERIFICATION_UNAVAILABLE not in cancelled.record.get("caps", [])
    await service.aclose()


@pytest.mark.parametrize(("mode", "refs", "status"), [("off", None, "off"), ("on", {}, None)])
@pytest.mark.asyncio
async def test_off_or_no_reference_makes_no_verification_call(
    tmp_path: Path, mode: str, refs: Any, status: str | None
) -> None:
    """2.5: no reference means nothing to verify, no call and no cap."""

    settings, stages = verifying_setup(refs, mode=mode)
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service, n=1)
    assert "verify_references" not in stages.names()
    assert scripted(stages).calls == []
    assert REFERENCE_VERIFICATION_UNAVAILABLE not in job.record["caps"]
    # An empty retrieval result is text-only, so the stage records not_applicable.
    assert job.record["reference_verification"] == {"status": status or "not_applicable"}
    await service.aclose()


def correcting(settings: Any, stages: ScriptedStages) -> Any:
    """Turn correction on for every candidate (``always``) beside the verification."""

    values = generation_correction_payload(
        mode="after_generation", provider_profile_id="profile-1", correct_when="always"
    )
    settings = settings.model_copy(
        update={"correction": GenerationCorrectionSettings.model_validate(values)}
    )
    stages.settings = settings
    return settings


@pytest.mark.asyncio
async def test_correction_reuses_the_frozen_bundle_when_every_member_was_kept(
    tmp_path: Path,
) -> None:
    settings, stages = verifying_setup()
    settings = correcting(settings, stages)
    corrector = StubCorrector()
    service, _, store = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finished(service, n=1)
    (handoff,) = corrector.calls
    stored = read_verified_bundle(store, job.job_id)
    assert handoff.frozen_bundle_withheld is None
    assert handoff.service_bundle_bytes is not None
    assert set(handoff.reference_blobs) == {item.blob_id for item in stored.references}
    assert handoff.frozen_service_ids == (stored.service_bundle_id, stored.service_bundle_sha256)
    assert job.state is State.COMPLETED and "frozen_bundle_withheld" not in job.record["correction"]
    await service.aclose()


@pytest.mark.parametrize("verdict", ["drop_conflict", "drop_off_concept", "unknown"])
@pytest.mark.asyncio
async def test_a_dropped_reference_never_reaches_the_correction(
    tmp_path: Path, verdict: str
) -> None:
    """F1: the frozen service bundle still names the dropped member, so it is withheld whole."""

    settings, stages = verifying_setup()
    settings = correcting(settings, stages)
    scripted(stages).answer = verdicts(R1=verdict)
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finished(service, n=1)
    (handoff,) = corrector.calls
    assert handoff.frozen_bundle_withheld == FROZEN_MEMBER_UNVERIFIED
    assert handoff.reference_blobs == {} and handoff.service_bundle_bytes is None
    assert handoff.frozen_service_ids == (None, None)
    assert job.record["correction"]["frozen_bundle_withheld"] == FROZEN_MEMBER_UNVERIFIED
    assert job.record["correction"]["bundle_id"] is None
    # A drop is not a cap (R-225): the correction's own pass may complete the job.
    assert job.record["caps"] == [] and job.state is State.COMPLETED
    await service.aclose()


def reserve_setup() -> tuple[Any, ScriptedStages, str, str]:
    """Cat has two unused reserve candidates behind its top; hat has only its top (refon2)."""

    keyword_set = _keyword_set(PAIR)
    cat, hat = (item.requirement_id for item in keyword_set.keywords)
    refs = {
        cat: [Ref("cat-1", raw=0.9), Ref("cat-2", raw=0.8), Ref("cat-3", raw=0.7)],
        hat: [Ref("hat-1", raw=0.85)],
    }
    settings = pipeline_settings(
        retrieval=retrieval_settings(
            per_keyword_max_references=1,
            reference_verification={**REFERENCE_VERIFICATION, "max_refills_per_concept": 2},
        )
    )
    stages = ScriptedStages(settings, retrieval_client_factory=lambda: _client(Service(refs)))
    stages.plan_text = PAIR
    stages.reference_verifier = ScriptedVerifier()
    return settings, stages, cat, hat


@pytest.mark.asyncio
async def test_an_unused_reserve_member_does_not_withhold_the_frozen_bundle(
    tmp_path: Path,
) -> None:
    """refon2 P2-1: reserve entries are replacements, not members; every verdict keeps."""

    settings, stages, cat, hat = reserve_setup()
    settings = correcting(settings, stages)
    corrector = StubCorrector()
    service, _, store = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finished(service, n=1)
    (handoff,) = corrector.calls
    stored = read_verified_bundle(store, job.job_id)
    assert [item.record_id for item in stored.references] == ["cat-1", "hat-1"]
    assert handoff.frozen_bundle_withheld is None
    assert handoff.service_bundle_bytes is not None
    assert "frozen_bundle_withheld" not in job.record["correction"]
    frozen = InProcessGenerationCorrector._frozen(handoff).retrieved
    assert frozen is not None
    flags = {
        entry.record_id: entry.reserve for row in frozen.bundle.keywords for entry in row.entries
    }
    assert flags["cat-1"] is False and flags["hat-1"] is False
    assert flags["cat-2"] is True and flags["cat-3"] is True
    members = frozen_member_bindings(frozen.bundle)
    assert {item[1] for item in members} == {"cat-1", "hat-1"}
    assert {item[0] for item in members} == {cat, hat}
    # The references reach the editor request: exactly the kept ones, each with its bytes.
    assert [entry.record_id for entry, _ in editor_entries(frozen.bundle, cat)] == ["cat-1"]
    assert [entry.record_id for entry, _ in editor_entries(frozen.bundle, hat)] == ["hat-1"]
    assert {item.blob_id for item in stored.references} <= set(frozen.blobs)
    assert set(handoff.reference_blobs) == {item.blob_id for item in stored.references}
    await service.aclose()


@pytest.mark.asyncio
async def test_a_dropped_primary_without_a_refill_stays_withheld_beside_a_reserve(
    tmp_path: Path,
) -> None:
    """Accepted limit: hat has no reserve, so its dropped top leaves a member that is not kept."""

    settings, stages, _cat, _hat = reserve_setup()
    settings = correcting(settings, stages)
    scripted(stages).answer = verdicts(R2="drop_conflict")
    corrector = StubCorrector()
    service, _, store = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finished(service, n=1)
    (handoff,) = corrector.calls
    stored = read_verified_bundle(store, job.job_id)
    assert [item.record_id for item in stored.references] == ["cat-1"]
    assert handoff.frozen_bundle_withheld == FROZEN_MEMBER_UNVERIFIED
    assert handoff.reference_blobs == {} and handoff.service_bundle_bytes is None
    await service.aclose()


@pytest.mark.asyncio
async def test_an_unavailable_verification_reaches_no_correction_and_is_never_a_pass(
    tmp_path: Path,
) -> None:
    """F1, decision 286a: no reference at all, and a correction pass cannot complete the job."""

    settings, stages = verifying_setup()
    settings = correcting(settings, stages)
    scripted(stages).answer = lambda _ids, _call: ReferenceVerifierError("timeout")
    corrector = StubCorrector()
    service, _, _ = dated(tmp_path, settings, stages, corrector=corrector)
    job = await finished(service, n=1)
    (handoff,) = corrector.calls
    assert handoff.frozen_bundle_withheld == REFERENCE_VERIFICATION_UNAVAILABLE
    assert handoff.reference_blobs == {} and handoff.service_bundle_bytes is None
    assert handoff.frozen_service_ids == (None, None)
    assert REFERENCE_VERIFICATION_UNAVAILABLE in job.record["caps"]
    assert job.state is State.COMPLETED_UNVERIFIED and job.record["correction"]["passed"]
    assert job.record.get("deliverable") is None or job.record["deliverable"]["kind"] != (
        "correction"
    )
    await service.aclose()


def real_config_digest(mode: str) -> str:
    """The digest a real service binds (``runtime_config_sha256`` of the committed 8 GB
    profile), with only the reference verification mode changed."""

    raw = raw_example()
    retrieval = raw["generation_pipeline"]["retrieval"]
    retrieval.update(catalogue_required=False, concept_selection=None)
    retrieval["reference_verification"]["mode"] = mode
    return runtime_config_sha256(
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)
    )


async def crashed_unverified(tmp_path: Path, config_sha256: str) -> tuple[Crashed, Any, Any]:
    """A job frozen under mode off (a bundle with references and no verification record),
    stopped mid-generation, plus the settings and stages a mode-on restart would use."""

    off, stages = verifying_setup(mode="off")
    crashed = await crash(
        tmp_path,
        at="generate2",
        stages=stages,
        settings=off,
        service_kwargs=DATED,
        config_sha256=config_sha256,
    )
    stored = read_verified_bundle(crashed.store, crashed.job_id)
    assert stored.references and stored.reference_verification is None
    on, _ = verifying_setup(mode="on")
    second = _clone(stages, on)
    second.reference_verifier = ScriptedVerifier()
    return replace(crashed, settings=on), on, second


@pytest.mark.asyncio
async def test_a_job_frozen_with_verification_off_is_not_resumed_with_it_on(
    tmp_path: Path,
) -> None:
    """F-01: the real configuration digest covers the mode, so the resume is refused."""

    off_digest, on_digest = real_config_digest("off"), real_config_digest("on")
    assert off_digest != on_digest
    crashed, _on, second = await crashed_unverified(tmp_path, off_digest)
    service, _, recovered = await restart(
        crashed, tmp_path, stages=second, config_sha256=on_digest, **DATED
    )
    assert recovered == ((crashed.job_id, State.FAILED, "config_changed"),)
    assert second.names() == [] and scripted(second).calls == []
    await service.aclose()


@pytest.mark.asyncio
async def test_an_unverified_bundle_is_never_reused_under_mode_on(tmp_path: Path) -> None:
    """F-01 defence in depth: even under an unchanged digest no unverified reference is sent."""

    crashed, _on, second = await crashed_unverified(tmp_path, CONFIG)
    service, _, recovered = await restart(crashed, tmp_path, stages=second, **DATED)
    assert recovered == ((crashed.job_id, State.FAILED, REFERENCE_VERIFICATION_MISSING),)
    assert second.names() == [] and "generate_args" not in second.calls
    await service.aclose()


@pytest.mark.parametrize("field", ["ledger_sha256", "original_prompt_sha256"])
@pytest.mark.asyncio
async def test_a_stored_bundle_bound_to_another_request_is_never_reused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """F-01: a bundle that names another ledger or prompt refuses the resume."""

    settings, stages = verifying_setup()
    crashed = await crash(
        tmp_path, at="generate2", stages=stages, settings=settings, service_kwargs=DATED
    )
    real = pipeline_module.read_verified_bundle

    def foreign(store: Any, job_id: str) -> Any:
        return real(store, job_id).model_copy(update={field: "f" * 64})

    monkeypatch.setattr(pipeline_module, "read_verified_bundle", foreign)
    second = _clone(stages, settings)
    second.reference_verifier = ScriptedVerifier()
    service, _, recovered = await restart(crashed, tmp_path, stages=second, **DATED)
    assert recovered == ((crashed.job_id, State.FAILED, "resume_retrieval_unavailable"),)
    assert second.names() == []
    await service.aclose()


@pytest.mark.asyncio
async def test_verification_holds_the_heavy_slot(tmp_path: Path) -> None:
    """4.2: with one heavy slot no model stage runs during a verification (GPU lease)."""

    settings, stages = verifying_setup()
    settings = settings.model_copy(
        update={
            "admission": settings.admission.model_copy(update={"max_concurrent_heavy_stages": 1})
        }
    )
    stages.settings = settings
    lock = threading.Lock()
    inside = {"now": 0, "peak": 0}

    def enter() -> None:
        with lock:
            inside["now"] += 1
            inside["peak"] = max(inside["peak"], inside["now"])

    def leave() -> None:
        with lock:
            inside["now"] -= 1

    async def busy(*_args: Any) -> None:
        enter()
        await asyncio.sleep(0.1)
        leave()

    def busy_thread(_context: Any) -> None:
        enter()
        time.sleep(0.1)
        leave()

    stages.on_plan = busy
    stages.on_prepare = busy
    stages.on_generate = busy
    stages.on_accept = busy
    stages.on_verify = busy_thread
    service, _, _ = dated(tmp_path, settings, stages)
    first = await submit(service, key="k1", n=1)
    second = await submit(service, key="k2", n=1)
    await service.wait_idle()
    for job in (first, second):
        assert (await service.get(ACTOR, job.job_id)).state is State.COMPLETED
    assert stages.names().count("verify_references") == 2
    assert inside["peak"] == 1
    await service.aclose()
