"""A linked edit shows its own generated picture to the OpenAI roles, by settings (R-261, R-267).

Decision 1175. The HTTP transport, the generation stages, the corrector and SAM are labelled
doubles. The grant, the SQLite ledger, both job stores, the registry and the mint are real. Nothing
here is live evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from contextvars import copy_context
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import openai_vlm_ledger
from image_correction.audit_receipt import (
    AUDIT_EVIDENCE_SOURCES,
    AuditReceiptError,
    GeneratedSourceDispatch,
    GeneratedSourceGuard,
    GeneratedSourceProof,
    LiveGeneratedSource,
    planner_evidence_source,
    receipt_planner_source,
)
from image_correction.audit_service import AuditExecutionError, AuditInvocation
from image_correction.automatic_review import AutomaticRefusal
from image_correction.config import (
    GenerationRequestImagesSettings,
    RuntimeSettings,
    load_profile_yaml,
)
from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_production import (
    CorrectionProductionComposition,
    _accept_automatic_placement,
)
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.correction_runtime import correction_request_sha256
from image_correction.evaluation_replay import CLOUD_LIVE_SOURCES, PlannerEvidenceSource
from image_correction.generation_jobs import (
    GeneratedPicture,
    GenerationJobState,
    GenerationJobStore,
    _stamp,
    generated_candidate_index,
)
from image_correction.generation_pipeline import (
    GenerationPipelineService,
    GenerationSubmission,
    PlanlessEditOptions,
    PlanOutcome,
    StageContext,
)
from image_correction.image_transfer import ImageTransferLog
from image_correction.openai_visual_verifier import OpenAIVisualTransport
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import TransferNotCurrentError, _guard_source
from image_correction.openai_vlm_settings import PLANNER_STAGE, JobGrant, registered_stage
from image_correction.paths import ProjectPaths
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_placement import PendingPlacementEvidence
from image_correction.secrets import LoadedSecret, SecretLoader
from image_correction.vast_flow_profile import merge_overlay
from image_correction.visual_composition import (
    VisualEvidenceStore,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
    observation_prompt,
)
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_openai_visual_verifier as visual
from tests.unit.generation_acceptance_doubles import PROMPT_TAGS
from tests.unit.generation_pipeline_doubles import build_store, make_service
from tests.unit.openai_audit_rig import openai_audit
from tests.unit.test_automatic_add_mint import SERVICE, Minted
from tests.unit.test_cloud_audit_lifecycle import before_call
from tests.unit.test_free_region_votes import X01_ANCHOR_REGION, X01_NEW_BOX, added_object_case
from tests.unit.test_generation_batch_e1_pipeline import (
    INPUT,
    edit_settings,
    image,
    png,
    request_settings,
    self_hosted,
)
from tests.unit.test_generation_correction_stage import ACTOR, StubCorrector, run_job
from tests.unit.test_generation_jobs import NOW, create
from tests.unit.test_generation_pipeline_runtime import stages as production_stages
from tests.unit.test_openai_added_object_audit import shown
from tests.unit.test_openai_audit_enhancement import digest, profile
from tests.unit.test_openai_reference_profiles import VISION_OVERLAY
from tests.unit.test_openai_requirement_provider import (
    EDIT as PLANNER_EDIT,
)
from tests.unit.test_openai_requirement_provider import (
    GENERATE as PLANNER_GENERATE,
)
from tests.unit.test_openai_requirement_provider import (
    _runtime as requirement_runtime_double,
)
from tests.unit.test_openai_requirement_provider import (
    assert_planner_source,
    linked_planner_profile,
    planner_refusal_reply,
)
from tests.unit.test_openai_vlm import DUMMY, mock_sdk
from tests.unit.test_prompt_enhancement_modes import ORIGINAL
from tests.unit.test_support_preview_operator import SamDouble
from tests.unit.test_user_reference_audit import _sample

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]


def generation_id(digit: int) -> str:
    return f"gen-{format(digit, 'x') * 24}"


GENERATION = generation_id(0xA)
CORRECTION = f"{GENERATION}-correction"
PARENT = digest(ORIGINAL)
OTHER = "0" * 64


def proof(source_sha256: str, /, **changes: str) -> GeneratedSourceProof:
    values = {
        "correction_job_id": CORRECTION,
        "source_sha256": source_sha256,
        "generation_job_id": GENERATION,
        "generation_prompt_sha256": PARENT,
    }
    return GeneratedSourceProof(**{**values, **changes})


def live(
    found: GeneratedSourceProof,
    check: Any = lambda _: True,
    *,
    guard: GeneratedSourceGuard | None = None,
) -> LiveGeneratedSource:
    """The proof with the generation service's answer (default: a double that confirms it)."""
    return LiveGeneratedSource(
        found, check, guard if guard is not None else lambda asked, _: nullcontext(check(asked))
    )


def linked_case(root: Path, *, samples: int = 1) -> tuple[AuditInvocation, list[str], Any]:
    """The stored X01 form as the correction leg of a generation, with its proof."""
    invoked, replies, limits = added_object_case(root, samples=samples, x01="none")
    request = invoked.request.model_copy(update={"request_id": CORRECTION})
    return (
        replace(invoked, request=request, generated_source=live(proof(request.source_sha256))),
        replies,
        limits,
    )


# --- item 1: which audit may author a reviewed plan ------------------------------------------


@pytest.mark.parametrize("listed", [("openai",), ["local", "openai"], frozenset({"openai"})])
def test_a_listed_openai_audit_may_author_a_reviewed_plan(listed: Any) -> None:
    source = planner_evidence_source("openai_live", attesting_providers=listed)
    assert source is PlannerEvidenceSource.OPENAI_LIVE
    assert source in CLOUD_LIVE_SOURCES


@pytest.mark.parametrize("listed", [(), ("local",), ("local", "claude", "gemini"), None, "openai"])
def test_an_unlisted_openai_audit_keeps_its_refusal(listed: Any) -> None:
    with pytest.raises(AuditReceiptError, match="OpenAI observations have no reviewed-plan"):
        planner_evidence_source("openai_live", attesting_providers=listed)
    # The label alone never depends on the profile, and it grants nothing.
    assert receipt_planner_source("openai_live") is PlannerEvidenceSource.OPENAI_LIVE


@pytest.mark.parametrize("listed", [(), ("openai",)])
def test_the_openai_setting_changes_no_other_provider(listed: tuple[str, ...]) -> None:
    for provider in ("local", "claude", "gemini"):
        label = AUDIT_EVIDENCE_SOURCES[provider]
        assert planner_evidence_source(label, attesting_providers=listed) is (
            receipt_planner_source(label)
        )
    with pytest.raises(AuditReceiptError, match="unknown"):
        planner_evidence_source("openai-live", attesting_providers=("openai",))


def test_the_commented_example_block_turns_both_items_on() -> None:
    committed = RuntimeSettings.model_validate(profile())
    assert "openai" not in committed.verification.attesting_providers

    text = VISION_OVERLAY.read_text(encoding="utf-8")
    block = text.split("# linked-block-begin\n")[1].split("# linked-block-end\n")[0]
    raw = profile()
    overlay = "".join(line.removeprefix("# ") for line in block.splitlines(keepends=True))
    merge_overlay(raw, load_profile_yaml(overlay))
    settings = RuntimeSettings.model_validate(raw)
    listed = settings.verification.attesting_providers
    assert planner_evidence_source("openai_live", attesting_providers=listed)
    parent = {"mode": "generate", "original_sha256": PARENT}
    source, candidate = {"runtime": "source"}, {"runtime": "candidate"}
    JobGrant.model_validate(
        {
            "mode": "edit",
            "original_sha256": OTHER,
            "roles": ["audit", "edit_verifier"],
            "parent": parent,
            "transfers": [
                {"role": "audit", "receipts": [source]},
                {"role": "edit_verifier", "receipts": [source, candidate]},
            ],
        }
    )


# --- item 2: the generated SOURCE of the audit -----------------------------------------------


@pytest.mark.parametrize("chat", [False, True])
def test_the_audit_of_a_linked_edit_sends_binds_and_counts_the_generated_picture(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    audit = openai_audit(
        project_tmp,
        replies,
        invoked,
        monkeypatch,
        chat=chat,
        runtime_source=True,
        placement=limits,
    )
    transmitted: list[bytes] = []
    offline_transport = httpx2.AsyncHTTPTransport.handle_async_request

    async def observe_body(
        transport: httpx2.AsyncHTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        stream = request.stream
        assert isinstance(stream, httpx2.AsyncByteStream)
        wire_body = b"".join([chunk async for chunk in stream])
        assert wire_body == request.content
        assert request.headers.get_list("content-length") == [str(len(wire_body))]
        assert request.headers.get_list("content-type") == ["application/json"]
        assert "transfer-encoding" not in request.headers
        assert "content-encoding" not in request.headers
        transmitted.append(wire_body)
        return await offline_transport(transport, request)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", observe_body)
    execution = audit.service.audit(invoked)
    assert execution.placement_proposal is not None
    both = [
        (item.manifest.label, Path(item.path).read_bytes()) for item in invoked.comparison_images
    ]
    assert [shown(body, chat=chat) for body in audit.sdk_calls()] == [both, both, both[:1]]
    receipt = execution.audit_receipt
    assert receipt is not None
    assert [json.loads(body) for body in transmitted] == audit.sdk_calls()
    assert [hashlib.sha256(body).hexdigest() for body in transmitted] == [
        call.request_sha256 for call in receipt.calls
    ]
    assert {(call.image_transfers or ())[0].transfer_sha256 for call in receipt.calls} == {
        invoked.request.source_sha256
    }
    # Each call is debited to the audit role, as for a listed picture.
    assert audit.ledger_rows() == [("audit", "settled")] * 3


def test_a_proved_source_and_a_listed_digest_decide_alike(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = []
    for runtime in (True, False):
        root = project_tmp / str(runtime)
        invoked, replies, limits = linked_case(root)
        audit = openai_audit(
            root, replies, invoked, monkeypatch, runtime_source=runtime, placement=limits
        )
        execution = audit.service.audit(invoked)
        assert execution.placement_proposal is not None
        results.append(PendingPlacementEvidence.from_execution(execution.placement_proposal))
    assert results[0] == results[1]


@pytest.mark.parametrize(
    ("case", "changes"),
    [
        ("no_proof", None),
        ("other_picture", {"source_sha256": OTHER}),
        ("other_job", {"correction_job_id": f"{generation_id(0xB)}-correction"}),
        ("other_prompt", {"generation_prompt_sha256": OTHER}),
    ],
)
def test_a_picture_without_its_own_proof_is_refused_before_a_debit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str, changes: Any
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    bad = None if changes is None else live(proof(invoked.request.source_sha256, **changes))
    if case in ("other_picture", "other_job"):
        # The invocation itself already refuses a proof of another job or picture.
        with pytest.raises(ValueError, match="another job or picture"):
            replace(invoked, generated_source=bad)
    # Reach the client with the same proof, as a caller that skipped that check would.
    object.__setattr__(invoked, "generated_source", bad)
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, runtime_source=True, placement=limits
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == (
        "audit_setup_refused" if case == "other_prompt" else "audit_source_provenance_required"
    )
    assert audit.sdk_calls() == []
    if (project_tmp / "runs").exists():
        assert not [row for row in _rows(audit) if row]


def _rows(audit: Any) -> list[Any]:
    import sqlite3

    try:
        return list(audit.ledger_rows())
    except sqlite3.OperationalError:
        return []


def test_a_proof_never_replaces_the_digest_a_grant_lists(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    source, sample = invoked.comparison_images
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, granted=(sample, source), placement=limits
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_image_manifest_mismatch"
    assert audit.sdk_calls() == []


def test_the_reference_of_a_linked_edit_still_needs_its_listed_digest(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    source, _ = invoked.comparison_images
    audit = openai_audit(
        project_tmp,
        replies,
        invoked,
        monkeypatch,
        granted=(source, source),
        runtime_source=True,
        placement=limits,
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_image_manifest_mismatch"
    assert audit.sdk_calls() == []


@pytest.mark.parametrize("window", [1, 2])
def test_a_used_up_window_refuses_the_generated_picture(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, window: int
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    admission = openai_vlm_ledger.Admission
    monkeypatch.setattr(
        openai_vlm_ledger,
        "Admission",
        lambda decision, arm, _ceiling, *pins: admission(decision, arm, window, *pins),
    )
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, runtime_source=True, placement=limits
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_budget_exhausted"
    assert len(audit.sdk_calls()) == len(audit.ledger_rows()) == window


@pytest.mark.parametrize("number", [1, 3])
def test_a_cancelled_linked_job_sends_nothing_more(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, number: int
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, runtime_source=True, placement=limits
    )
    before_call(audit, number, lambda: audit.service.cancel(CORRECTION))
    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)
    assert stopped.value.code == "audit_cancelled"
    assert len(audit.sdk_calls()) == number - 1


def test_a_request_without_cloud_consent_never_shows_the_generated_picture(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = linked_case(project_tmp, samples=0)
    policy = invoked.request.policy.model_copy(update={"allow_cloud": False})
    invoked = replace(invoked, request=invoked.request.model_copy(update={"policy": policy}))
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, runtime_source=True, placement=limits
    )
    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)
    assert audit.sdk_calls() == []


@pytest.mark.parametrize(
    ("parent", "receipts"),
    [
        (None, [{"runtime": "source"}]),
        ("linked", ["1" * 64, {"runtime": "source"}]),
        ("linked", [{"runtime": "candidate"}]),
        ("linked", [{"runtime": "generated"}]),
    ],
)
def test_the_grant_form_allows_only_a_linked_source_first(
    parent: str | None, receipts: list[Any]
) -> None:
    grant = {
        "mode": "edit",
        "original_sha256": "2" * 64,
        "roles": ["audit"],
        "parent": None if parent is None else {"mode": "generate", "original_sha256": PARENT},
        "transfers": [{"role": "audit", "receipts": receipts}],
    }
    with pytest.raises(ValueError):
        JobGrant.model_validate(grant)


def test_a_count_grant_cannot_wait_for_a_generated_source() -> None:
    def grant(receipt: Any) -> dict[str, Any]:
        return {
            "mode": "edit",
            "original_sha256": "2" * 64,
            "roles": ["count"],
            "parent": {"mode": "generate", "original_sha256": PARENT},
            "transfers": [{"role": "count", "receipts": [receipt, "3" * 64]}],
        }

    JobGrant.model_validate(grant("1" * 64))
    with pytest.raises(ValueError, match="the count role takes no runtime source"):
        JobGrant.model_validate(grant({"runtime": "source"}))


@pytest.mark.parametrize("field", ["source_sha256", "generation_prompt_sha256"])
@pytest.mark.parametrize("value", ["", "A" * 64, "0" * 63, "0" * 64 + "\n", None])
def test_a_malformed_proof_cannot_be_built(field: str, value: Any) -> None:
    with pytest.raises(ValueError, match="generated source proof is invalid"):
        proof("1" * 64, **{field: value})


# --- the proof: only the generation service's own store gives it -----------------------------


PICTURE = b"test-owned generated picture"
PICTURE_SHA = hashlib.sha256(PICTURE).hexdigest()


def stored_generation(
    store: GenerationJobStore,
    *,
    key: str = "k1",
    actor: str = ACTOR,
    prompt_sha256: str | None = PARENT,
    section: dict[str, Any] | None = None,
    data: bytes = PICTURE,
) -> str:
    job, _ = create(store, key=key, actor=actor)
    store.add_artifact(job.job_id, "candidate", 0, data, media_type="image/png")
    store.transition(
        job.job_id,
        expected_version=job.version,
        to_state=GenerationJobState.PLANNING,
        record_update={
            "request": {"prompt_sha256": prompt_sha256},
            "generation": {
                "candidates": [{"index": 0, "seed": 7, "sha256": hashlib.sha256(data).hexdigest()}],
                "seed_kind": "seed",
                **(section or {}),
            },
        },
    )
    return str(job.job_id)


def purge(store: GenerationJobStore, job_id: str) -> None:
    """The retention sweep another job's end runs, once this candidate's time is over."""
    with store._write() as connection:
        connection.execute(
            "UPDATE generation_artifacts SET purge_at = ? WHERE job_id = ? AND kind = 'candidate'",
            (_stamp(NOW), job_id),
        )
    assert store.sweep_expired(NOW + timedelta(seconds=1)) == 1


def stored_file(store: GenerationJobStore, job_id: str) -> Path:
    (item,) = store.artifacts(job_id, "candidate")
    return store._artifact_path(item)


def alter(store: GenerationJobStore, job_id: str) -> None:
    path = stored_file(store, job_id)
    path.write_bytes(b"X" * path.stat().st_size)


def delete(store: GenerationJobStore, job_id: str) -> None:
    stored_file(store, job_id).unlink()


def cloud_origin(store: GenerationJobStore, job_id: str) -> None:
    """Another prompt of the same actor makes the same bytes while the edit runs."""
    data = stored_file(store, job_id).read_bytes()
    stored_generation(store, key="late", prompt_sha256=OTHER, data=data)


def losses() -> pytest.MarkDecorator:
    return pytest.mark.parametrize("lose", [purge, alter, delete, cloud_origin])


class StoredParent:
    """A real generation store that holds the parent picture and the edit job of CORRECTION."""

    def __init__(
        self, root: Path, data: bytes, *, owner: str = ACTOR, prompt_sha256: str = PARENT
    ) -> None:
        self.service, _, self.store = make_service(root / "generation")
        self.job_id = stored_generation(self.store, data=data, prompt_sha256=prompt_sha256)
        create(self.store, key="edit", actor=owner, job_id=GENERATION)
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.prompt_sha256 = prompt_sha256

    def source(self, **changes: str) -> LiveGeneratedSource:
        values = {
            "generation_job_id": self.job_id,
            "generation_prompt_sha256": self.prompt_sha256,
            **changes,
        }
        return live(
            proof(self.sha256, **values),
            self.service.generated_source_current,
            guard=self.service.guard_generated_source,
        )


@losses()
def test_the_generation_service_confirms_a_proof_only_while_it_holds(
    tmp_path: Path, lose: Any
) -> None:
    parent = StoredParent(tmp_path, PICTURE)
    assert parent.source().current() is True
    for changes in (
        {"generation_job_id": GENERATION},
        {"generation_prompt_sha256": OTHER},
        {"source_sha256": OTHER},
        {"correction_job_id": f"{generation_id(0xB)}-correction"},
        {"correction_job_id": "not a job"},
    ):
        values = {"generation_job_id": parent.job_id, "source_sha256": PICTURE_SHA, **changes}
        forged = GeneratedSourceProof(**{**asdict(proof(PICTURE_SHA)), **values})
        assert live(forged, parent.service.generated_source_current).current() is False
    lose(parent.store, parent.job_id)
    assert parent.source().current() is False


def test_a_proof_needs_the_edits_own_actor_and_a_service_that_answers(tmp_path: Path) -> None:
    foreign = StoredParent(tmp_path, PICTURE, owner="another-actor")
    assert foreign.source().current() is False

    def broken(_: Any) -> bool:
        raise OSError("test-owned unreadable store")

    found = proof(PICTURE_SHA)
    for check in (None, broken, lambda _: 1, lambda _: None):
        assert live(found, check).current() is False
    with pytest.raises(ValueError, match="generated source proof is invalid"):
        LiveGeneratedSource("proof", None)  # type: ignore[arg-type]


def test_the_store_names_the_job_that_generated_a_picture(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job_id = stored_generation(store)
    own = GeneratedPicture(job_id, PARENT, PICTURE_SHA)
    assert store.generated_picture(PICTURE_SHA, ACTOR) == own
    assert store.generated_picture(PICTURE_SHA, "another-actor") is None
    assert store.generated_picture(OTHER, ACTOR) is None
    # The same prompt again proves the same parent; another prompt makes the origin unclear.
    second = stored_generation(store, key="k2")
    found = store.generated_picture(PICTURE_SHA, ACTOR)
    assert found is not None and found.prompt_sha256 == PARENT
    for pinned in (job_id, second):
        assert store.generated_picture(PICTURE_SHA, ACTOR, job_id=pinned) == (
            GeneratedPicture(pinned, PARENT, PICTURE_SHA)
        )
    assert store.generated_picture(PICTURE_SHA, ACTOR, job_id=GENERATION) is None
    third = stored_generation(store, key="k3", prompt_sha256=OTHER)
    for asked in (None, job_id, second, third):
        assert store.generated_picture(PICTURE_SHA, ACTOR, job_id=asked) is None
    # The ambiguity outlives the bytes of the other job.
    purge(store, third)
    assert store.generated_picture(PICTURE_SHA, ACTOR, job_id=job_id) is None
    # Another actor's same picture neither proves nor clouds anything.
    other = stored_generation(store, key="k4", actor="another-actor")
    assert store.generated_picture(PICTURE_SHA, "another-actor") == (
        GeneratedPicture(other, PARENT, PICTURE_SHA)
    )


def test_a_generation_without_a_readable_prompt_makes_the_origin_unclear(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job_id = stored_generation(store)
    stored_generation(store, key="k2", prompt_sha256=None)
    assert store.generated_picture(PICTURE_SHA, ACTOR, job_id=job_id) is None


@pytest.mark.parametrize(
    "section",
    [
        {"seed_kind": "none", "source": "input_image"},
        {"source": "input_image"},
        {"seed_kind": "none"},
        {"seed_kind": None},
        {"candidates": []},
        {"candidates": [{"index": 1, "seed": 7, "sha256": PICTURE_SHA}]},
    ],
)
def test_an_adopted_or_unlisted_picture_is_not_generated(
    tmp_path: Path, section: dict[str, Any]
) -> None:
    store = build_store(tmp_path)
    stored_generation(store, section=section)
    assert store.generated_picture(PICTURE_SHA, ACTOR) is None


def test_altered_bytes_prove_nothing(tmp_path: Path) -> None:
    store = build_store(tmp_path)
    job_id = stored_generation(store)
    (path,) = tmp_path.rglob(f"candidate-{PICTURE_SHA}.bin")
    path.write_bytes(b"X" * len(PICTURE))
    assert store.generated_picture(PICTURE_SHA, ACTOR) is None
    path.unlink()
    assert store.generated_picture(PICTURE_SHA, ACTOR) is None
    assert store.get_job(job_id) is not None


def candidate_entries() -> st.SearchStrategy[dict[str, Any]]:
    index = st.sampled_from([0, 1, -1, True, None])
    return st.fixed_dictionaries({"index": index, "sha256": st.sampled_from([PICTURE_SHA, OTHER])})


@given(
    entries=st.lists(candidate_entries(), max_size=3),
    seed_kind=st.sampled_from(["seed", "slot_index", "none", None, "SEED"]),
    source=st.sampled_from([None, "input_image", "canvas", ""]),
    has_source=st.booleans(),
)
def test_property_only_a_generators_own_candidate_has_an_index(
    entries: list[dict[str, Any]], seed_kind: Any, source: Any, has_source: bool
) -> None:
    section: dict[str, Any] = {"candidates": entries, "seed_kind": seed_kind}
    if has_source:
        section["source"] = source
    index = generated_candidate_index({"generation": section}, PICTURE_SHA)
    if index is not None:
        assert not has_source and seed_kind in ("seed", "slot_index")
        assert {"index": index, "sha256": PICTURE_SHA} in entries and type(index) is int
    elif not has_source and seed_kind in ("seed", "slot_index"):
        first: dict[int, str] = {}
        for item in entries:
            if type(item["index"]) is int and item["index"] >= 0:
                first.setdefault(item["index"], item["sha256"])
        assert PICTURE_SHA not in first.values()


@pytest.mark.asyncio
async def test_the_pipeline_proves_its_own_picture_and_a_linked_edit_but_no_upload(
    tmp_path: Path,
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _stages, _store = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    try:
        first = await run_job(service, n=1)
        own = corrector.calls[-1]
        assert own.generated_source == GeneratedPicture(
            first.job_id, digest(PROMPT_TAGS), own.candidate_sha256
        )

        for number, data in enumerate((own.candidate_bytes, INPUT)):
            job, _ = await service.submit(
                actor_id=ACTOR,
                idempotency_key=f"edit-{number}",
                submission=GenerationSubmission(PROMPT_TAGS, input_image=image(data)),
                images=(data,),
            )
            await service.wait_idle()
            edit = corrector.calls[-1]
            assert edit.job_id == job.job_id != first.job_id and edit.edit_instruction
            # The generated picture names its generation; a picture from elsewhere names none.
            assert edit.generated_source == (own.generated_source if number == 0 else None)
    finally:
        await service.aclose()


async def linked_handoff(
    root: Path, long_side: int | None, *, twin: bytes | None = None
) -> tuple[Any, Any, Any]:
    """A generation, then an edit of its picture under this ``edit_source_long_side``.

    ``twin`` is a picture another generation of the same prompt already made."""
    settings = edit_settings(
        request_images=GenerationRequestImagesSettings(
            edit_source_long_side=long_side,
            reference_as_canvas="off",
            canvas_roles=(),
            outside_user_mask_change="deliver_unverified",
        )
    )
    corrector = StubCorrector()
    service, _, store = make_service(
        root, self_hosted(settings), settings=settings, corrector=corrector
    )
    if twin is not None:
        stored_generation(store, key="twin", prompt_sha256=digest(PROMPT_TAGS), data=twin)
    try:
        # One seed, so every call of this helper edits the same picture.
        await run_job(service, n=1, seed=7)
        own = corrector.calls[-1]
        await service.submit(
            actor_id=ACTOR,
            idempotency_key="edit",
            submission=GenerationSubmission(PROMPT_TAGS, input_image=image(own.candidate_bytes)),
            images=(own.candidate_bytes,),
        )
        await service.wait_idle()
        return own, corrector.calls[-1], service
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a_resized_generated_picture_inherits_no_proof(tmp_path: Path) -> None:
    own, unchanged, _ = await linked_handoff(tmp_path / "unset", None)
    long_side = max(own.width, own.height)
    _, same, _ = await linked_handoff(tmp_path / "same", long_side)
    own_again, resized, service = await linked_handoff(tmp_path / "resized", long_side * 2)
    for edit in (unchanged, same):
        assert edit.candidate_bytes == own.candidate_bytes
        assert edit.generated_source is not None
        assert edit.generated_source.sha256 == edit.candidate_sha256
    # The picture was fitted: other bytes, so no proof, although the upload itself was generated.
    assert max(resized.width, resized.height) == long_side * 2
    assert resized.candidate_sha256 != own_again.candidate_sha256
    assert resized.generated_source is None
    # A proof restamped with the fitted digest is refused by the store as well.
    restamped = GeneratedSourceProof(
        f"{resized.job_id}-correction",
        resized.candidate_sha256,
        own_again.job_id,
        digest(PROMPT_TAGS),
    )
    assert service.generated_source_current(restamped) is False
    original = replace(restamped, source_sha256=own_again.candidate_sha256)
    assert service.generated_source_current(original) is True
    # Not even when a generation of the same prompt once made the fitted bytes itself.
    _, fitted, _ = await linked_handoff(
        tmp_path / "twin", long_side * 2, twin=resized.candidate_bytes
    )
    assert fitted.candidate_bytes == resized.candidate_bytes
    assert fitted.generated_source is None


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt_sha256", [digest(PROMPT_TAGS), OTHER])
async def test_a_generation_corrected_directly_follows_the_same_ambiguity_rule(
    tmp_path: Path, prompt_sha256: str
) -> None:
    settings = edit_settings()
    corrector = StubCorrector()
    service, _, store = make_service(
        tmp_path, self_hosted(settings), settings=settings, corrector=corrector
    )
    try:
        await run_job(service, n=1, seed=7)
        picture = corrector.calls[-1].candidate_bytes
        stored_generation(store, key="twin", prompt_sha256=prompt_sha256, data=picture)
        job = await run_job(service, n=1, seed=7, key="key-2")
        direct = corrector.calls[-1]
    finally:
        await service.aclose()
    assert direct.job_id == job.job_id and direct.candidate_bytes == picture
    # Same prompt: the proof names this job, not a twin. Another prompt: no proof at all.
    assert direct.generated_source == (
        None
        if prompt_sha256 == OTHER
        else GeneratedPicture(job.job_id, prompt_sha256, direct.candidate_sha256)
    )


# --- the picture is lost between the handoff and a send ---------------------------------------


@losses()
@pytest.mark.parametrize("number", [1, 2, 3])
def test_an_audit_call_after_the_loss_is_refused_before_its_debit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, lose: Any, number: int
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    parent = StoredParent(project_tmp, Path(invoked.source_image.path).read_bytes())
    invoked = replace(invoked, generated_source=parent.source())
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, runtime_source=True, placement=limits
    )
    before_call(audit, number, lambda: lose(parent.store, parent.job_id))
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_source_provenance_required"
    assert len(audit.sdk_calls()) == number - 1
    assert _rows(audit) == [("audit", "settled")] * (number - 1)


def test_an_audit_retry_after_the_loss_is_refused_before_its_debit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = linked_case(project_tmp)
    parent = StoredParent(project_tmp, Path(invoked.source_image.path).read_bytes())
    invoked = replace(invoked, generated_source=parent.source())

    def limited(_: Any) -> int:
        purge(parent.store, parent.job_id)
        return 429

    audit = openai_audit(
        project_tmp,
        [limited, *replies],
        invoked,
        monkeypatch,
        runtime_source=True,
        placement=limits,
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_source_provenance_required"
    assert len(audit.sdk_calls()) == len(_rows(audit)) == 1


# --- the edit verifier ------------------------------------------------------------------------


def verifier_case(
    root: Path,
    *,
    job_id: str = visual.JOB,
    check: Any = lambda _: True,
    guard: GeneratedSourceGuard | None = None,
    **changes: Any,
) -> tuple[Any, VisualVerifier, OpenAIVisualTransport, Any]:
    edit, generated = visual.requests()
    resolved = visual.resolved_profile(
        root, visual.raw_profile(), edit=edit, generated=generated, dynamic_source=True
    )
    values = {
        "correction_job_id": job_id,
        "generation_prompt_sha256": generation_prompt_sha256(generated.original_prompt),
        **changes,
    }
    found = changes.get("proof", proof(edit.source.descriptor.sha256))
    if found is not None:
        values.pop("proof", None)
        found = live(replace(found, **values), check, guard=guard)
    transport = OpenAIVisualTransport(
        resolved,
        role="edit_verifier",
        job_id=job_id,
        original_sha256=generation_prompt_sha256(edit.original_prompt),
        allow_cloud=True,
        source_sha256=edit.source.descriptor.sha256,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        generated_source=found,
    )
    verifier = VisualVerifier(
        root, visual_verifier_settings_from_runtime(resolved.settings), transport
    )
    return edit, verifier, transport, resolved


credential_double = visual.credential_double


def regulated_linked_call(
    root: Path, monkeypatch: pytest.MonkeyPatch, role: str, *, retry: bool = False
) -> Any:
    """Real owner and ledger paired with an offline OpenAI SDK transport for either role."""

    if role == "audit":
        invocation, replies, limits = linked_case(root)
        parent = StoredParent(root, Path(invocation.source_image.path).read_bytes())
        invocation = replace(invocation, generated_source=parent.source())
        audit = openai_audit(
            root,
            [429, *replies] if retry else replies,
            invocation,
            monkeypatch,
            runtime_source=True,
            placement=limits,
        )
        resolved = audit.extra["resolved"]
        run = partial(asyncio.to_thread, audit.service.audit, invocation)
        calls = audit.sdk_calls()
        error = AuditExecutionError
        reason = "audit_source_provenance_required"
    else:
        edit, generation = visual.requests()
        parent = StoredParent(
            root,
            edit.source.data,
            prompt_sha256=generation_prompt_sha256(generation.original_prompt),
        )
        bound = parent.source()
        edit, verifier, _, resolved = verifier_case(
            root, job_id=CORRECTION, proof=bound.proof, check=bound.check, guard=bound.guard
        )
        reply = visual._sample(
            True, json.dumps(visual._content(observation_prompt(edit).response_schema))
        )
        calls = mock_sdk(monkeypatch, [429, reply] if retry else [reply], chat=True)
        run = partial(verifier.verify_live, edit)
        error = VisualVerifierError
        reason = "openai_verifier_source_provenance_required"
    ledger = OpenAILedger(
        resolved.project_paths, resolved.settings.openai_vlm, stage=registered_stage(role, "edit")
    )
    return SimpleNamespace(
        run=run, calls=calls, parent=parent, ledger=ledger, error=error, reason=reason
    )


def ledger_effect(ledger: OpenAILedger) -> tuple[int, int, bytes | None]:
    with ledger._transaction() as connection:
        attempts = connection.execute("SELECT COUNT(*) FROM openai_attempts").fetchone()[0]
        calls = connection.execute("SELECT COUNT(*) FROM openai_calls").fetchone()[0]
    witness = ledger._store.witness_path(ledger.settings.window.authorizing_decision)
    return attempts, calls, witness.read_bytes() if witness.exists() else None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_case",
    [
        "generated",
        "upload",
        "resized",
        "corrected",
        "actor",
        "prompt",
        "purged",
        "purged-after-proof",
        "cancelled",
        "consent",
    ],
)
async def test_linked_planner_uses_the_generation_store_before_any_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_case: str
) -> None:
    resolved = linked_planner_profile(tmp_path)
    block = resolved.settings.openai_vlm
    planner = resolved.settings.requirement_planner
    assert block is not None and planner is not None
    ledger = OpenAILedger(
        resolved.project_paths, block, stage=registered_stage(PLANNER_STAGE, "edit")
    )
    before = ledger_effect(ledger)
    assert before[:2] == (0, 0)
    calls = mock_sdk(monkeypatch, [planner_refusal_reply()] if source_case == "generated" else [])
    monkeypatch.setattr(SecretLoader, "load", lambda *_: LoadedSecret(DUMMY))
    runtime = requirement_runtime_double(resolved, monkeypatch)
    settings = edit_settings(
        request_images=request_settings(
            edit_source_long_side=96 if source_case == "resized" else None
        )
    )
    production, _, _ = production_stages(settings=settings, planner=runtime.planner)
    production._planner_settings = planner
    scripted = self_hosted(settings)
    planned: list[str] = []

    async def plan(context: StageContext) -> PlanOutcome:
        planned.append(context.job_id)
        return await production.plan(context)

    monkeypatch.setattr(scripted, "plan", plan)
    corrector = StubCorrector()
    service, _, store = make_service(
        tmp_path / "generation",
        scripted,
        settings=settings,
        corrector=corrector,
        cloud_authorized=True,
        planless_edit=PlanlessEditOptions(
            from_generation=True,
            implied_whole_image_scope=True,
            deliver_edit=True,
            after_unusable_reply=True,
        ),
    )
    try:
        data = INPUT
        if source_case != "upload":
            parent = stored_generation(
                store,
                data=data,
                actor="foreign-actor" if source_case == "actor" else ACTOR,
                prompt_sha256=OTHER if source_case == "prompt" else digest(PLANNER_GENERATE),
            )
            if source_case == "corrected":
                data = png(48, 24, (10, 20, 30))
                returned_digest = hashlib.sha256(data).hexdigest()
                parent_job = store.get_job(parent)
                assert parent_job is not None
                store.transition(
                    parent,
                    expected_version=parent_job.version,
                    to_state=GenerationJobState.RETRIEVING,
                    record_update={
                        "correction": {"status": "corrected", "sha256": returned_digest},
                        "deliverable": {"kind": "correction", "sha256": returned_digest},
                    },
                )
            if source_case == "purged":
                purge(store, parent)
        if source_case in ("cancelled", "purged-after-proof"):
            guard = store.guard_generated
            guard_jobs: list[str] = []

            def revoke_before_guard(
                picture: GeneratedPicture, *, for_job: str, dispatch: GeneratedSourceDispatch
            ) -> Any:
                guard_jobs.append(for_job)
                if source_case == "cancelled":
                    store.request_cancel(for_job)
                else:
                    purge(store, picture.job_id)
                return guard(picture, for_job=for_job, dispatch=dispatch)

            monkeypatch.setattr(store, "guard_generated", revoke_before_guard)
        edit, _ = await service.submit(
            actor_id=ACTOR,
            idempotency_key="linked-planner",
            submission=GenerationSubmission(
                PLANNER_EDIT, input_image=image(data), allow_cloud=source_case != "consent"
            ),
            images=(data,),
        )
        await service.wait_idle()
        finished = await service.get(ACTOR, edit.job_id)
        assert finished.terminal
        assert planned == [edit.job_id]
        if source_case in ("cancelled", "purged-after-proof"):
            assert guard_jobs == [edit.job_id]
        assert not corrector.calls
        if source_case == "generated":
            assert len(calls) == 1
            assert_planner_source(calls[0], INPUT)
            assert ledger_effect(ledger)[:2] == (1, 1)
        else:
            assert calls == []
            assert ledger_effect(ledger) == before
    finally:
        await service.aclose()
        runtime.close()


def pause_before_ledger_lock(monkeypatch: pytest.MonkeyPatch, *, retry: bool = False) -> Any:
    ready, proceed, entering = Event(), Event(), Event()
    original = OpenAILedger._transaction
    linked_attempts = 0

    @contextmanager
    def transaction(ledger: OpenAILedger, *, busy_deadline: float | None = None) -> Any:
        nonlocal linked_attempts
        if busy_deadline is not None:
            linked_attempts += 1
            if linked_attempts == 1 + int(retry):
                ready.set()
                assert proceed.wait(5)
                entering.set()
        with original(ledger, busy_deadline=busy_deadline) as connection:
            yield connection

    monkeypatch.setattr(OpenAILedger, "_transaction", transaction)
    return SimpleNamespace(ready=ready, proceed=proceed, entering=entering)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("role", ["audit", "edit_verifier"])
@pytest.mark.parametrize("retry", [False, True])
async def test_revocation_during_paid_admission_changes_neither_charge_nor_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, role: str, retry: bool
) -> None:
    rig = regulated_linked_call(project_tmp, monkeypatch, role, retry=retry)
    barrier = pause_before_ledger_lock(monkeypatch, retry=retry)
    running = asyncio.create_task(rig.run())
    try:
        assert await asyncio.to_thread(barrier.ready.wait, 5)
        assert rig.parent.source().current()
        before = ledger_effect(rig.ledger)
        assert before[:2] == (int(retry), int(retry))
        with rig.ledger._transaction():
            barrier.proceed.set()
            assert await asyncio.to_thread(barrier.entering.wait, 5)
            purge(rig.parent.store, rig.parent.job_id)
        with pytest.raises(rig.error) as refused:
            await running
        assert getattr(refused.value, "reason", getattr(refused.value, "code", None)) == rig.reason
    finally:
        barrier.proceed.set()
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)
    assert ledger_effect(rig.ledger) == before
    assert len(rig.calls) == int(retry)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("role", ["audit", "edit_verifier"])
@pytest.mark.parametrize("lose", [purge, cloud_origin])
async def test_revocation_after_the_debit_refuses_handoff_without_refunding(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, role: str, lose: Any
) -> None:
    rig = regulated_linked_call(project_tmp, monkeypatch, role)
    original = OpenAILedger.dispatch

    def dispatch(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
        paid = original(ledger, *args, **kwargs)
        lose(rig.parent.store, rig.parent.job_id)
        return paid

    monkeypatch.setattr(OpenAILedger, "dispatch", dispatch)
    with pytest.raises(rig.error) as refused:
        await rig.run()
    assert getattr(refused.value, "reason", getattr(refused.value, "code", None)) == rig.reason
    after = ledger_effect(rig.ledger)
    assert after[:2] == (1, 1) and after[2] is not None and rig.calls == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_a_changed_sdk_body_cannot_use_the_committed_source_debit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    requests: list[httpx2.Request] = []
    send = httpx2.AsyncClient._send_handling_redirects
    current_source = GenerationPipelineService.guard_generated_source
    checked = 0

    async def remember(
        client: httpx2.AsyncClient, request: httpx2.Request, *args: Any, **kwargs: Any
    ) -> httpx2.Response:
        requests.append(request)
        return await send(client, request, *args, **kwargs)

    @contextmanager
    def change_after_debit(
        service: GenerationPipelineService,
        asked: GeneratedSourceProof,
        dispatch: GeneratedSourceDispatch,
    ) -> Any:
        nonlocal checked
        with current_source(service, asked, dispatch) as current:
            checked += 1
            if checked == 2:
                # A test double changes the SDK request during the guarded handoff check.
                monkeypatch.setattr(requests[0], "_content", b"{}")
            yield current

    monkeypatch.setattr(httpx2.AsyncClient, "_send_handling_redirects", remember)
    monkeypatch.setattr(GenerationPipelineService, "guard_generated_source", change_after_debit)
    rig = regulated_linked_call(project_tmp, monkeypatch, "edit_verifier")
    with pytest.raises(VisualVerifierError) as refused:
        await rig.run()
    assert refused.value.code == "openai_verifier_request_refused"
    assert checked == 2 and not rig.calls and ledger_effect(rig.ledger)[:2] == (1, 1)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_the_generation_writer_excludes_mutation_until_the_debit_commits(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = regulated_linked_call(project_tmp, monkeypatch, "edit_verifier")
    original = OpenAILedger._transaction
    fenced_commits = []

    @contextmanager
    def transaction(ledger: OpenAILedger, *, busy_deadline: float | None = None) -> Any:
        with original(ledger, busy_deadline=busy_deadline) as connection:
            yield connection
            if busy_deadline is not None:
                store = rig.parent.store
                with (
                    store._connection(busy_timeout_ms=0) as competing,
                    pytest.raises(store._sqlite.Error) as blocked,
                ):
                    competing.execute("BEGIN IMMEDIATE")
                assert store._sqlite.is_busy(blocked.value)
                fenced_commits.append(True)

    monkeypatch.setattr(OpenAILedger, "_transaction", transaction)
    await rig.run()
    assert fenced_commits == [True]
    assert ledger_effect(rig.ledger)[:2] == (1, 1) and len(rig.calls) == 1
    purge(rig.parent.store, rig.parent.job_id)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize("committed", [False, True])
async def test_cancelled_guarded_worker_cannot_reach_transport(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, committed: bool
) -> None:
    rig = regulated_linked_call(project_tmp, monkeypatch, "edit_verifier")
    if committed:
        ready, proceed = Event(), Event()
        original = OpenAILedger.dispatch

        def dispatch(ledger: OpenAILedger, *args: Any, **kwargs: Any) -> str:
            owner = original(ledger, *args, **kwargs)
            ready.set()
            assert proceed.wait(5)
            return owner

        monkeypatch.setattr(OpenAILedger, "dispatch", dispatch)
    else:
        barrier = pause_before_ledger_lock(monkeypatch)
        ready, proceed = barrier.ready, barrier.proceed

    running = asyncio.create_task(rig.run())
    try:
        assert await asyncio.to_thread(ready.wait, 5)
        running.cancel()
        await asyncio.sleep(0)
        # The caller has signalled cancellation and still owns the parked worker.
        assert not running.done()
    finally:
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await running
    assert ledger_effect(rig.ledger)[:2] == (int(committed), int(committed))
    assert not rig.calls
    purge(rig.parent.store, rig.parent.job_id)


@pytest.mark.parametrize("alias", [False, True])
def test_generation_guard_refuses_to_take_the_ledger_file_as_its_writer(
    tmp_path: Path, alias: bool
) -> None:
    parent = StoredParent(tmp_path, PICTURE)
    path = parent.store.database_path
    if alias:
        alias_path = path.with_name("alias.sqlite3")
        os.link(path, alias_path)
        path = alias_path
    attempt = GeneratedSourceDispatch(path, time.monotonic() + 5, len(PICTURE), lambda: False)
    with parent.service.guard_generated_source(parent.source().proof, attempt) as current:
        assert current is False


@given(
    decision=st.one_of(st.none(), st.booleans(), st.integers(0, 1)),
    cancelled=st.booleans(),
)
def test_property_only_literal_current_authority_enters_the_paid_scope(
    decision: Any, cancelled: bool
) -> None:
    opened: list[GeneratedSourceProof] = []
    closed: list[GeneratedSourceProof] = []

    @contextmanager
    def decide(asked: GeneratedSourceProof, _: GeneratedSourceDispatch) -> Any:
        opened.append(asked)
        try:
            yield decision
        finally:
            closed.append(asked)

    proof_found = proof(PICTURE_SHA)
    source = LiveGeneratedSource(proof_found, None, decide)
    dispatch = GeneratedSourceDispatch(
        Path("synthetic-ledger.sqlite3"), time.monotonic() + 5, len(PICTURE), lambda: cancelled
    )
    if cancelled:
        with pytest.raises(TimeoutError), _guard_source(source, dispatch):
            pytest.fail("a cancelled scope cannot start")
        assert opened == closed == []
    elif decision is not True:
        with pytest.raises(TransferNotCurrentError), _guard_source(source, dispatch):
            pytest.fail("a non-authority cannot start the paid work")
        assert opened == closed == [proof_found]
    else:
        with _guard_source(source, dispatch) as usable:
            assert usable is dispatch and opened == [proof_found] and not closed
        assert opened == closed == [proof_found]


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_linked_transport_holds_neither_writer_after_handoff(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invocation, _, limits = linked_case(project_tmp)
    parent = StoredParent(project_tmp, Path(invocation.source_image.path).read_bytes())
    entered, finish = Event(), Event()

    def transport_double(_: Any) -> int:
        entered.set()
        assert finish.wait(5)
        return 429

    invocation = replace(invocation, generated_source=parent.source())
    audit = openai_audit(
        project_tmp,
        [transport_double],
        invocation,
        monkeypatch,
        runtime_source=True,
        placement=limits,
    )
    resolved = audit.extra["resolved"]
    ledger = OpenAILedger(
        resolved.project_paths,
        resolved.settings.openai_vlm,
        stage=registered_stage("audit", "edit"),
    )
    running = asyncio.create_task(asyncio.to_thread(audit.service.audit, invocation))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        assert ledger_effect(ledger)[:2] == (1, 1)
        unrelated, _ = create(parent.store, key="unrelated", actor="another-actor")
        assert parent.store.get_job(unrelated.job_id) == unrelated
        purge(parent.store, parent.job_id)
    finally:
        finish.set()
        with pytest.raises(AuditExecutionError) as refused:
            await running
    assert refused.value.code == "audit_source_provenance_required"
    assert len(audit.sdk_calls()) == 1 and ledger_effect(ledger)[:2] == (1, 1)


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
async def test_the_edit_verifier_sends_the_proved_source_and_debits_its_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit, verifier, transport, resolved = verifier_case(tmp_path)
    assert transport.verification_slot_refusal() is None
    content = visual._content(observation_prompt(edit).response_schema)
    calls = mock_sdk(monkeypatch, [visual._sample(True, json.dumps(content))], chat=True)
    ledger = visual._ledger(resolved, "edit_verifier", "edit")
    start = ledger.capacity().remaining_calls
    report = await verifier.verify_live(edit)
    assert report.provenance.verifier_provider_id == "openai"
    assert report.provenance.source_sha256 == edit.source.descriptor.sha256
    assert shown(calls[0], chat=True) == [
        ("SOURCE", edit.source.data),
        ("CANDIDATE", edit.candidate.data),
    ]
    assert ledger.capacity().remaining_calls == start - 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"proof": None},
        {"correction_job_id": "another-job"},
        {"source_sha256": OTHER},
        {"generation_prompt_sha256": OTHER},
    ],
)
async def test_the_edit_verifier_refuses_a_source_without_its_own_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any]
) -> None:
    edit, verifier, transport, _ = verifier_case(tmp_path, **changes)
    calls = mock_sdk(monkeypatch, [])
    code = "openai_verifier_source_provenance_required"
    # The route reads this before it spends any editor work.
    assert transport.verification_slot_refusal() == code
    with pytest.raises(VisualVerifierError) as refused:
        await verifier.verify_live(edit)
    assert refused.value.reason == code
    assert not calls and not (tmp_path / "runs").exists()


@pytest.mark.asyncio
@pytest.mark.usefixtures("credential_double")
@pytest.mark.parametrize(
    ("confirmed", "sent", "charged"), [(0, 0, 0), (1, 0, 0), (2, 0, 1), (3, 1, 1), (4, 1, 2)]
)
async def test_the_edit_verifier_refuses_a_source_lost_before_a_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, confirmed: int, sent: int, charged: int
) -> None:
    """Let authority expire during the preflight, debit, or guarded handoff of either attempt."""

    answers = [True] * confirmed + [False] * 3
    edit, verifier, _, resolved = verifier_case(tmp_path, check=lambda _: answers.pop(0))
    content = visual._content(observation_prompt(edit).response_schema)
    reply = visual._sample(True, json.dumps(content))
    calls = mock_sdk(monkeypatch, [429, reply], chat=True)
    ledger = visual._ledger(resolved, "edit_verifier", "edit")
    start = ledger.capacity().remaining_calls
    with pytest.raises(VisualVerifierError) as refused:
        await verifier.verify_live(edit)
    assert refused.value.reason == "openai_verifier_source_provenance_required"
    assert len(calls) == sent
    assert ledger.capacity().remaining_calls == start - charged


def test_the_edit_verifier_reads_the_store_before_any_editor_work(tmp_path: Path) -> None:
    parent = StoredParent(tmp_path, PICTURE)
    _, _, transport, _ = verifier_case(
        tmp_path,
        check=lambda _: parent.service.generated_source_current(parent.source().proof),
    )
    assert transport.verification_slot_refusal() is None
    purge(parent.store, parent.job_id)
    assert transport.verification_slot_refusal() == "openai_verifier_source_provenance_required"


@given(
    job=st.sampled_from([visual.JOB, "another-job"]),
    source=st.sampled_from(["1" * 64, "2" * 64]),
    prompt=st.sampled_from(["3" * 64, "4" * 64]),
    parent=st.sampled_from(["3" * 64, "4" * 64, None]),
    role=st.sampled_from(["edit_verifier", "generation_verifier"]),
)
def test_property_a_generated_origin_needs_every_binding(
    job: str, source: str, prompt: str, parent: str | None, role: Any
) -> None:
    transport = OpenAIVisualTransport(
        SimpleNamespace(),  # type: ignore[arg-type]
        role=role,
        job_id=visual.JOB,
        original_sha256="5" * 64,
        allow_cloud=True,
        source_sha256="1" * 64,
        evidence_store=VisualEvidenceStore(),
        transfers=ImageTransferLog(),
        generated_source=live(GeneratedSourceProof(job, source, GENERATION, prompt)),
    )
    grant = JobGrant.model_validate(
        {
            "mode": "edit",
            "original_sha256": "5" * 64,
            "roles": ["audit"],
            "parent": None if parent is None else {"mode": "generate", "original_sha256": parent},
            "transfers": [{"role": "audit", "receipts": ["6" * 64]}],
        }
    )
    expected = (
        role == "edit_verifier"
        and job == visual.JOB
        and source == "1" * 64
        and parent is not None
        and prompt == parent
    )
    assert (transport._generated_origin(grant) is not None) is expected


# --- dry path: X01 from the audit to an authorized edit request -------------------------------


# The labelled host mask: the audited empty area of X01 on the 64-pixel SOURCE.
X01_HOST_PIXELS = tuple(edge * 64 // 1000 for edge in X01_ANCHOR_REGION)


class DryPath:
    """The audited X01 job at rest before its mint, on a profile that differs in one setting."""

    def __init__(
        self,
        root: Path,
        project_root: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        attesting: tuple[str, ...],
    ) -> None:
        invoked, replies, limits = linked_case(root)
        self.request = invoked.request
        self.audit = openai_audit(
            root, replies, invoked, monkeypatch, runtime_source=True, placement=limits
        )
        with ThreadPoolExecutor(1) as worker:  # Like the runtime: an audit owns its thread.
            execution = worker.submit(
                copy_context().run, self.audit.service.audit, invoked
            ).result()
        proposal, receipt = execution.placement_proposal, execution.audit_receipt
        ledger = invoked.trusted_requirement_ledger
        assert proposal is not None and receipt is not None and ledger is not None
        assert receipt.provider_id == "openai"

        base = Minted(tmp_path, root, project_root, monkeypatch)
        self.minted = base
        payload = self.audit.extra["resolved"].settings.model_dump(mode="python")
        automatic = base.resolved.settings.model_dump(mode="python")
        for key in ("correction", "placement_semantic_guard"):
            payload[key] = automatic[key]
        payload["correction"]["service"]["max_image_pixels"] = 64 * 64
        payload["placement_planning"] = {
            **automatic["placement_planning"],
            "max_occlusion_fraction": limits.max_occlusion_fraction,
        }
        payload["verification"]["attesting_providers"] = list(attesting)
        self.resolved = replace(
            base.resolved,
            settings=RuntimeSettings.model_validate(payload),
            project_paths=ProjectPaths(root),
        )
        base.resolved, base.config = self.resolved, runtime_config_sha256(self.resolved)
        base.registry = ReviewedExecutionRegistry(
            base.store,
            config_sha256=base.config,
            resolved=self.resolved,
            generated_source_check=base.runtime.generated_source_current,
            generated_source_guard=base.runtime.guard_generated_source,
        )
        base.composition = CorrectionProductionComposition(
            base.composition.app,
            base.runtime,
            base.registry,
            self.resolved,
            base.composition.route_capability_ids,
        )
        base.runtime._settings = replace(base.runtime._settings, max_source_image_pixels=64 * 64)
        self.source = Path(invoked.source_image.path).read_bytes()
        self.actor = base.fx.proposal.parent_actor_id
        self._queue()
        base.outcome = PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("placement_not_permitted",),
            request_id=CORRECTION,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=receipt.plan_sha256,
            placement_proposal=PendingPlacementEvidence.from_execution(proposal),
            placement_receipt=receipt,
            placement_answerers=execution.answerers,
            placement_prompt_sha256=OTHER,
            placement_response_sha256s=tuple(
                item.sha256 for item in execution.raw_response_artifacts
            ),
            placement_response_paths=tuple(
                item.relative_path for item in execution.raw_response_artifacts
            ),
            generated_source=proof(self.request.source_sha256),
        )

    def _queue(self) -> None:
        store = self.minted.store
        job, _ = store.create_job(
            CORRECTION,
            actor_id=self.actor,
            idempotency_key="openai-dry-path",
            request_sha256=correction_request_sha256(
                self.request, source_bytes=self.source, reference_bundle=None
            ),
            candidate_review_mode="automatic",
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, state, expected_etag=job.etag)
        self.minted.job_id = job.job_id
        for kind, media_type, data in (
            (
                CorrectionArtifactKind.REQUEST,
                "application/json",
                self.request.model_dump_json().encode(),
            ),
            (CorrectionArtifactKind.SOURCE_IMAGE, "image/png", self.source),
        ):
            store.add_artifact(job.job_id, kind, media_type, data)
        self.minted.runtime.store_user_references(CORRECTION, (_sample(1),))

    def store_evidence(self, edit: Any = None) -> None:
        raw = json.loads(self.minted.outcome.model_dump_json())
        if edit is not None:
            edit(raw)
        self.minted.store.add_artifact(
            CORRECTION,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode(),
        )

    def settle(self) -> Any:
        base = self.minted
        base.runtime._automatic_placement_acceptor = partial(
            _accept_automatic_placement,
            self.resolved,
            base.runtime,
            base.registry,
            base.config,
            base.composition.route_capability_ids,
        )
        return base.settle()


@pytest.mark.asyncio
async def test_dry_path_x01_reaches_an_authorized_edit_request_on_the_openai_arm(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dry = DryPath(project_tmp, project_root, tmp_path, monkeypatch, attesting=("local", "openai"))
    base = dry.minted
    try:
        dry.store_evidence()
        settled = dry.settle()
        assert settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW, settled.reason_code
        minted = base.mint(SamDouble(count=1, area=X01_HOST_PIXELS))
        authorization = base.registry.resolve(minted.authorization_ids[0], actor_id=dry.actor)
        assert authorization is not None
        provenance = authorization.support_request.reviewed_plan.provenance
        assert provenance.evidence_source is PlannerEvidenceSource.OPENAI_LIVE
        assert provenance.planner_provider_id == "openai"
        placement = base.registry.resolve_placement(CORRECTION, actor_id=dry.actor)
        assert placement is not None and placement.proposal_id.startswith("automatic-")
        boxes = [
            region.box_xyxy_norm
            for region in authorization.support_request.reviewed_plan.plan.regions
            if region.box_xyxy_norm is not None
        ]
        assert pytest.approx([edge / 1000 for edge in X01_NEW_BOX]) in [list(box) for box in boxes]
        authority = base.registry.resolve_authority(authorization)
        generated = authority.generated_source
        assert generated is not None and generated.proof == proof(dry.request.source_sha256)
        # The stored proof counts only while the generation service confirms it.
        assert generated.current() is False
        base.runtime.generated_source_check = lambda asked: asked == generated.proof
        assert generated.current() is True
        base.runtime.generated_source_check = lambda _: False
        assert generated.current() is False

        # The same stored authorization on a profile that no longer lists the provider.
        verification = dry.resolved.settings.verification
        unlisted = dry.resolved.settings.model_copy(
            update={
                "verification": verification.model_copy(update={"attesting_providers": ("local",)})
            }
        )
        later = ReviewedExecutionRegistry(
            base.store,
            config_sha256=base.config,
            resolved=replace(dry.resolved, settings=unlisted),
        )
        with pytest.raises(ReviewedAuthorizationError):
            later.resolve(minted.authorization_ids[0], actor_id=dry.actor)
    finally:
        await base.runtime.close()


@pytest.mark.asyncio
async def test_dry_path_stops_before_an_authorization_when_openai_is_not_listed(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dry = DryPath(project_tmp, project_root, tmp_path, monkeypatch, attesting=("local",))
    try:
        dry.store_evidence()
        dry.settle()
        with pytest.raises(AuditReceiptError, match="no reviewed-plan authority"):
            dry.minted.mint(SamDouble(count=1))
        assert dry.minted.store.authorization_for_job_route(CORRECTION, SERVICE) is None
    finally:
        await dry.minted.runtime.close()


@pytest.mark.asyncio
async def test_the_registry_reads_back_only_this_jobs_proof(
    tmp_path: Path, project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dry = DryPath(project_tmp, project_root, tmp_path, monkeypatch, attesting=("local", "openai"))
    try:
        dry.store_evidence()
        read = dry.minted.registry._generated_source
        source = dry.request.source_sha256
        found = read(CORRECTION, source)
        assert found is not None and found.proof == proof(source)
        with pytest.raises(ReviewedAuthorizationError, match="another job"):
            read(CORRECTION, OTHER)

        def stored(value: Any) -> None:
            payload = json.dumps({"generated_source": value}).encode()
            monkeypatch.setattr(
                dry.minted.registry, "_artifact_bytes", lambda *_a, **_k: (payload, OTHER)
            )

        own = asdict(proof(source))
        stored({**own, "correction_job_id": f"{generation_id(0xB)}-correction"})
        with pytest.raises(ReviewedAuthorizationError, match="another job"):
            read(CORRECTION, source)
        for bad in ("yes", [], {}, {**own, "extra": 1}, {**own, "source_sha256": "x"}):
            stored(bad)
            with pytest.raises(ReviewedAuthorizationError, match="invalid"):
                read(CORRECTION, source)
        # An edit submitted over HTTP never has an in-process id: its evidence is not read.
        stored({**own, "correction_job_id": "http-job"})
        assert read("http-job", source) is None
    finally:
        await dry.minted.runtime.close()


def _other_provider(raw: dict[str, Any]) -> None:
    raw["placement_receipt"].update(provider_id="claude", evidence_source="claude_live")


def _other_job(raw: dict[str, Any]) -> None:
    raw["placement_receipt"]["request_id"] = "another-job"


def _other_plan(raw: dict[str, Any]) -> None:
    raw["placement_receipt"]["plan_sha256"] = OTHER


def _other_model(raw: dict[str, Any]) -> None:
    raw["placement_receipt"]["model_id"] = "another-model"
    for call in raw["placement_receipt"]["calls"]:
        call["answering_model_id"] = "another-model"


def _other_reply(raw: dict[str, Any]) -> None:
    raw["placement_receipt"]["calls"][-1]["response_sha256"] = OTHER


def _no_receipt(raw: dict[str, Any]) -> None:
    raw["placement_receipt"] = None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "forge",
    [_other_provider, _other_job, _other_plan, _other_model, _other_reply, _no_receipt],
)
async def test_dry_path_refuses_a_forged_openai_plan_source(
    tmp_path: Path,
    project_tmp: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    forge: Any,
) -> None:
    dry = DryPath(project_tmp, project_root, tmp_path, monkeypatch, attesting=("local", "openai"))
    base = dry.minted
    try:
        dry.store_evidence(forge)
        settled = dry.settle()
        if settled.state is CorrectionJobState.AWAITING_PLAN_REVIEW:
            with pytest.raises((AutomaticRefusal, OperatorReviewError, ReviewedAuthorizationError)):
                base.mint(SamDouble(count=1))
        assert base.store.authorization_for_job_route(CORRECTION, SERVICE) is None
    finally:
        await base.runtime.close()
