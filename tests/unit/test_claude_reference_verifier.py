"""R3-REFVERIFY-B: the Claude reference verifier over the real controller and ledger.

Pre-mortem ``.tmp/pm-state/premortem-refverify-b.md`` (decision 130), classes 3 (ledger, window,
role) and 4 (concurrency, lifecycle). The Claude Messages client is the labelled in-process
``FakeClient`` (no socket: ``no_network``), the ledger is the real SQLite ledger under the test's
project directory and the arm manifest is a labelled in-memory one. Nothing here is live evidence.

Fail-closed invariant under test (an allowlist): a call is made only when the job allows cloud use,
is registered in the arm manifest, and the verifier was built over a window that grants the role
``reference_verify_primary``; a reply is returned only when the client proved the answering model;
every other case raises ``ReferenceVerifierError`` with a closed code and leaves no local fallback,
no open event loop and no open client behind.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import io
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_reference_verifier import (
    CALL_PREFIX,
    MODEL_MEMORY_CALL_PREFIX,
    ClaudeReferenceVerifier,
    claude_reference_verifier_from_settings,
)
from image_correction.claude_settings import (
    CLAUDE_MODEL_MEMORY_ROLE,
    CLAUDE_REFERENCE_VERIFY_ROLE,
    CLAUDE_SAM_CONCEPT_ROLE,
    ClaudeSettings,
)
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    WINDOW_EXHAUSTED,
)
from image_correction.generation_reference_verification import ReferenceVerifierError
from image_correction.qwen_client import InlineImageAttachment
from image_correction.sam_count_route import SAM_CONCEPT_REVISION, render_concept_prompt
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import FakeClient, client, image, message
from tests.unit.test_claude_arm_config import arm_raw
from tests.unit.test_claude_merged_escalation import rows

pytestmark = pytest.mark.usefixtures("no_network")

DECISION = "999"
ALL_ROLES = [
    "merged_vlm_primary",
    "verification_primary",
    "concept_select_primary",
    CLAUDE_REFERENCE_VERIFY_ROLE,
]
ORIGINAL_SHA = hashlib.sha256(b"original prompt").hexdigest()
SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdicts"],
    "properties": {"verdicts": {"type": "array", "items": {"type": "object"}}},
}
REPLY = json.dumps({"verdicts": [{"reference_id": "R1", "verdict": "keep", "reason": "ok"}]})


def arm_settings(**arm: Any) -> ClaudeSettings:
    arm.setdefault("authorizing_decision", DECISION)
    arm.setdefault("granted_roles", ALL_ROLES)
    return ClaudeSettings.model_validate(arm_raw(**arm))


def manifest(decision: str = DECISION) -> ArmJobManifest:
    return ArmJobManifest(decision, "0" * 64, frozenset({("generate", ORIGINAL_SHA)}))


def reference(label: str = "R1", **kwargs: Any) -> InlineImageAttachment:
    source = image(image_id=f"ref-{label.lower()}", **kwargs)
    return InlineImageAttachment(
        label,
        source.image_id,
        source.sha256,
        source.media_type,
        source.width,
        source.height,
        source.data,
    )


def build(
    root: Path,
    fake: FakeClient | None = None,
    *,
    configured: ClaudeSettings | None = None,
    bound: ArmJobManifest | None = None,
) -> tuple[ClaudeReferenceVerifier, ClaudeCallLedger, FakeClient]:
    fake = fake or FakeClient(message(REPLY))
    configured = configured or arm_settings()
    transport, store, _ = client(root, configured=configured, fake=fake)
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    return ClaudeReferenceVerifier(controller=controller, manifest=bound or manifest()), store, fake


def ask(
    verifier: ClaudeReferenceVerifier,
    *,
    images: tuple[InlineImageAttachment, ...] | None = None,
    owner: str = "job-1",
    text: str = "request",
    timeout: float = 30.0,
) -> Any:
    return verifier(
        system_text="system",
        user_text=text,
        images=images or (reference(),),
        owner_run_id=owner,
        response_schema=SCHEMA,
        timeout_seconds=timeout,
    )


def window_used(store: ClaudeCallLedger) -> int:
    status = store.arm_window_status(DECISION)
    assert status is not None, "the window is not open"
    return status.used


def arm_call_ids(store: ClaudeCallLedger) -> list[str]:
    with closing(sqlite3.connect(store._path)) as connection:
        return [
            row[0]
            for row in connection.execute("SELECT call_id FROM claude_arm_calls ORDER BY rowid")
        ]


# ----------------------------------------------------------------------------- construction


def test_the_verifier_needs_the_role_in_the_arm_window(project_tmp: Path) -> None:
    # Window bypass via a missing binding: a window that does not grant the role builds nothing.
    narrow = arm_settings(granted_roles=ALL_ROLES[:3])
    transport, store, _ = client(project_tmp, configured=narrow, fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(ClaudeSetupError):
        ClaudeReferenceVerifier(controller=controller, manifest=manifest())
    assert rows(store) == []


def test_the_verifier_refuses_a_manifest_of_another_decision(project_tmp: Path) -> None:
    transport, store, _ = client(project_tmp, configured=arm_settings(), fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(ClaudeSetupError, match="another authorizing decision"):
        ClaudeReferenceVerifier(controller=controller, manifest=manifest("412"))


def test_the_composition_without_a_ledger_or_profile_is_refused() -> None:
    from types import SimpleNamespace

    with pytest.raises(ClaudeSetupError):
        claude_reference_verifier_from_settings(
            SimpleNamespace(  # type: ignore[arg-type]
                settings=SimpleNamespace(
                    claude=None, verification=SimpleNamespace(attesting_providers=("claude",))
                )
            ),
            ledger=None,
        )


# ----------------------------------------------------------------------------- admission


def test_a_job_that_forbids_cloud_or_is_not_registered_is_refused_before_any_call(
    project_tmp: Path,
) -> None:
    verifier, store, fake = build(project_tmp)
    assert verifier.admission_refusal(allow_cloud=False, original_prompt_sha256=ORIGINAL_SHA) == (
        CLOUD_NOT_ALLOWED
    )
    assert verifier.admission_refusal(
        allow_cloud=True, original_prompt_sha256=hashlib.sha256(b"other").hexdigest()
    ) == (JOB_NOT_REGISTERED)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL_SHA) is None
    assert fake.calls == [] and rows(store) == []


# ----------------------------------------------------------------------------- the call


def test_one_call_is_booked_under_the_reference_role_and_charged_to_the_window(
    project_tmp: Path,
) -> None:
    verifier, store, fake = build(project_tmp)
    reply = ask(verifier)
    assert reply.model == "claude-haiku-5-5" and json.loads(reply.content)["verdicts"]
    ((call_id, role, state),) = rows(store)
    assert (role, state) == (CLAUDE_REFERENCE_VERIFY_ROLE, "succeeded")
    assert call_id.startswith(f"{CALL_PREFIX}:") and reply.call_id == call_id
    assert arm_call_ids(store) == [call_id] and window_used(store) == 1
    assert len(fake.calls) == 1 and fake.closed is True


def test_a_model_memory_confirmation_is_booked_under_its_own_role_and_prefix(
    project_tmp: Path,
) -> None:
    # T-E2f: the same choke point serves the memory role (a labelled double, no live call); its
    # ledger rows, call-id family and image label are its own, and the reference role is untouched.
    configured = arm_settings(granted_roles=[*ALL_ROLES, CLAUDE_MODEL_MEMORY_ROLE])
    fake = FakeClient(message(REPLY))
    transport, store, _ = client(project_tmp, configured=configured, fake=fake)
    verifier = ClaudeReferenceVerifier(
        controller=ClaudeEscalationController(transport, store, allow_cloud=True),
        manifest=manifest(),
        role=CLAUDE_MODEL_MEMORY_ROLE,
        call_prefix=MODEL_MEMORY_CALL_PREFIX,
        candidate_image=True,
    )

    reply = ask(verifier)

    ((call_id, role, state),) = rows(store)
    assert (role, state) == (CLAUDE_MODEL_MEMORY_ROLE, "succeeded")
    assert call_id.startswith(f"{MODEL_MEMORY_CALL_PREFIX}:") and reply.call_id == call_id
    assert not call_id.startswith(f"{CALL_PREFIX}:") and window_used(store) == 1
    sent = json.dumps(fake.calls[0], default=str)
    assert "IMAGE_LABEL: CANDIDATE" in sent and "IMAGE_LABEL: R1" not in sent


def test_the_same_text_and_bytes_under_two_image_ids_are_two_counted_calls(
    project_tmp: Path,
) -> None:
    # T-E2f: the stage names each cell's image by candidate and keyword position; that wire id
    # alone must tell two otherwise identical calls apart, or the second is refused as a replay.
    verifier, store, fake = build(project_tmp)
    base = reference("R1")
    twin = InlineImageAttachment(
        base.label, "ref-r1-twin", base.sha256, base.media_type, base.width, base.height, base.data
    )

    first = ask(verifier, images=(base,))
    second = ask(verifier, images=(twin,))

    assert first.call_id != second.call_id
    assert window_used(store) == 2 and len(fake.calls) == 2


def test_the_reference_verifier_serves_no_other_role(project_tmp: Path) -> None:
    transport, store, _ = client(project_tmp, configured=arm_settings(), fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(ClaudeSetupError, match="only the reference, memory or concept role"):
        ClaudeReferenceVerifier(
            controller=controller,
            manifest=manifest(),
            role="verification_primary",
        )


CONCEPT_REPLY = json.dumps({"english_noun_phrase": "cup"})


def concept_verifier(
    root: Path, *, bound: ArmJobManifest | None = None, granted: bool = True
) -> tuple[ClaudeReferenceVerifier, ClaudeCallLedger, FakeClient]:
    """The decision 555 (1B) concept call: role ``sam_concept``, an edit job, no image."""

    configured = arm_settings(
        granted_roles=[*ALL_ROLES, CLAUDE_SAM_CONCEPT_ROLE] if granted else ALL_ROLES
    )
    fake = FakeClient(message(CONCEPT_REPLY))
    transport, store, _ = client(root, configured=configured, fake=fake)
    verifier = ClaudeReferenceVerifier(
        controller=ClaudeEscalationController(transport, store, allow_cloud=True),
        manifest=bound or ArmJobManifest(DECISION, "0" * 64, frozenset({("edit", ORIGINAL_SHA)})),
        role=CLAUDE_SAM_CONCEPT_ROLE,
        call_prefix="claude-sam-concept",
        job_mode="edit",
        prompt_revision=SAM_CONCEPT_REVISION,
    )
    return verifier, store, fake


def ask_concept(verifier: ClaudeReferenceVerifier, entity: str = "tasse") -> Any:
    prompt, schema = render_concept_prompt(entity, frozenset({"fr"}))
    return verifier(
        system_text=prompt.system_text,
        user_text=prompt.user_text,
        images=(),
        owner_run_id="job-1",
        response_schema=schema,
        timeout_seconds=30.0,
    )


def test_the_concept_call_is_booked_under_its_own_role_in_the_arm_window(
    project_tmp: Path,
) -> None:
    # Q1 (decision 555, 1B): the concept call has its own arm role, call-id family and ledger row;
    # it never shares a role with the count-verification calls.
    verifier, store, fake = concept_verifier(project_tmp)

    reply = ask_concept(verifier)

    assert json.loads(reply.content) == {"english_noun_phrase": "cup"}
    ((call_id, role, state),) = rows(store)
    assert (role, state) == (CLAUDE_SAM_CONCEPT_ROLE, "succeeded")
    assert call_id.startswith("claude-sam-concept:") and reply.call_id == call_id
    assert window_used(store) == 1 and len(fake.calls) == 1
    assert "IMAGE_LABEL" not in json.dumps(fake.calls[0], default=str)


def test_the_concept_call_serves_edit_jobs_only(project_tmp: Path) -> None:
    # The concept call belongs to an edit job: a manifest that lists the digest only as a
    # generation job refuses it before any call, and so does a cloud-forbidden job.
    generation_only = manifest()
    verifier, store, fake = concept_verifier(project_tmp, bound=generation_only)

    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=ORIGINAL_SHA) == (
        JOB_NOT_REGISTERED
    )
    assert verifier.admission_refusal(allow_cloud=False, original_prompt_sha256=ORIGINAL_SHA) == (
        CLOUD_NOT_ALLOWED
    )
    assert fake.calls == [] and rows(store) == []


def test_a_window_that_does_not_grant_the_concept_role_builds_no_concept_verifier(
    project_tmp: Path,
) -> None:
    with pytest.raises(ClaudeSetupError):
        concept_verifier(project_tmp, granted=False)


def test_an_unknown_job_mode_is_refused_at_construction(project_tmp: Path) -> None:
    transport, store, _ = client(project_tmp, configured=arm_settings(), fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    with pytest.raises(ClaudeSetupError, match="job mode"):
        ClaudeReferenceVerifier(controller=controller, manifest=manifest(), job_mode="review")


def test_the_arm_verifier_role_never_counts_a_reference_call(project_tmp: Path) -> None:
    # Role reuse would corrupt the attestation evidence: the rows carry the reference role only.
    verifier, store, _ = build(project_tmp)
    ask(verifier)
    ask(verifier, text="another request")
    assert {role for _, role, _ in rows(store)} == {CLAUDE_REFERENCE_VERIFY_ROLE}


def test_a_rotated_reference_is_transposed_not_refused(project_tmp: Path) -> None:
    # Q5: the reference is not spatial evidence, so EXIF orientation other than 1 is transposed.
    source = reference(size=(8, 4), orientation=6)
    stored = bytes(source.data)
    verifier, store, fake = build(project_tmp)
    reply = ask(verifier, images=(source,))
    assert len(fake.calls) == 1
    assert rows(store)[0][2] == "succeeded"
    (block,) = [b for b in fake.calls[0]["messages"][0]["content"] if b.get("type") == "image"]
    wire = base64.b64decode(block["source"]["data"])
    with Image.open(io.BytesIO(wire)) as sent:
        assert sent.size == (4, 8)  # the 8x4 stored frame, displayed with orientation 6
    (entry,) = reply.image_transfers
    assert entry["transfer_sha256"] == hashlib.sha256(wire).hexdigest()
    assert (entry["transfer_width"], entry["transfer_height"]) == (4, 8)
    assert entry["transfer_bytes"] == len(wire)
    assert entry["exif_orientation"] == 6  # the original value, not the transposed frame's
    assert entry["original_sha256"] == source.sha256 == hashlib.sha256(stored).hexdigest()
    assert source.data == stored  # the stored blob is untouched


def test_an_upright_reference_records_orientation_one(project_tmp: Path) -> None:
    verifier, _, _ = build(project_tmp)
    reply = ask(verifier, images=(reference(),))
    assert [entry["exif_orientation"] for entry in reply.image_transfers] == [1]


def test_a_reply_whose_answering_model_is_not_proven_is_refused_but_counted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The client reports the identity of the answering model in the receipt; a receipt that does
    # not prove it must never return a verdict (the call was made and is booked).
    original = ClaudeEscalationController.complete

    async def unproven(self: Any, *args: Any, **kwargs: Any) -> Any:
        done = await original(self, *args, **kwargs)
        return dataclasses.replace(
            done, receipt={**done.receipt, "response_identity_verified": False}
        )

    monkeypatch.setattr(ClaudeEscalationController, "complete", unproven)
    verifier, store, fake = build(project_tmp)
    with pytest.raises(ReferenceVerifierError) as raised:
        ask(verifier)
    assert raised.value.code == "model_unverified"
    assert raised.value.call_id is not None and len(raised.value.reply_sha256s) == 1
    assert len(fake.calls) == 1 and window_used(store) == 1


def test_calls_of_one_job_get_distinct_ids_and_each_is_counted(project_tmp: Path) -> None:
    # Call-id collision: the same owner run id on every call must not reuse a reservation.
    verifier, store, fake = build(project_tmp)
    first = ask(verifier, owner="job-1", images=(reference("R1"),))
    second = ask(verifier, owner="job-1", images=(reference("R2"),))
    assert first.call_id != second.call_id
    assert window_used(store) == 2 and len(fake.calls) == 2


def test_an_unproven_answering_model_is_not_returned(project_tmp: Path) -> None:
    other = FakeClient(message(REPLY, model="claude-sonnet-5-5"))
    verifier, _, _ = build(project_tmp, other)
    with pytest.raises(ReferenceVerifierError) as raised:
        ask(verifier)
    # The client refuses a reply of another model (response_failure); the verifier would also
    # refuse a reply whose identity receipt is not verified (model_unverified).
    assert raised.value.code in {"response_failure", "model_unverified"}


# ----------------------------------------------------------------------------- the window


def test_an_exhausted_window_refuses_the_call_and_sends_nothing(project_tmp: Path) -> None:
    verifier, store, fake = build(project_tmp, configured=arm_settings(max_window_calls=1))
    ask(verifier)
    with pytest.raises(ReferenceVerifierError) as raised:
        ask(verifier, text="second request")
    assert raised.value.code == WINDOW_EXHAUSTED
    assert len(fake.calls) == 1 and len(rows(store)) == 1  # the refused call never left


def test_the_per_job_call_cap_counts_refill_attempts_and_sends_nothing_past_it(
    project_tmp: Path,
) -> None:
    raw = arm_raw(authorizing_decision=DECISION, granted_roles=ALL_ROLES, repair_attempts=0)
    raw["escalation"]["budget"]["max_calls_per_job"] = 1
    verifier, store, fake = build(project_tmp, configured=ClaudeSettings.model_validate(raw))
    ask(verifier, owner="job-1")
    with pytest.raises(ReferenceVerifierError) as raised:
        ask(verifier, owner="job-1", text="a refill call")
    assert raised.value.code == "budget_exhausted"
    assert len(fake.calls) == 1 and window_used(store) == 1
    ask(verifier, owner="job-2", text="another job")  # the cap is per job, not per window
    assert len(fake.calls) == 2


def test_two_jobs_racing_for_the_last_slot_admit_exactly_one(project_tmp: Path) -> None:
    verifier, store, fake = build(project_tmp, configured=arm_settings(max_window_calls=1))
    outcomes: list[str] = []
    gate = threading.Barrier(2)

    def run(job: str) -> None:
        gate.wait()
        try:
            ask(verifier, owner=job, text=job)
            outcomes.append("ok")
        except ReferenceVerifierError as error:
            outcomes.append(error.code)

    threads = [threading.Thread(target=run, args=(f"job-{n}",)) for n in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(outcomes) == sorted(["ok", WINDOW_EXHAUSTED])
    assert len(fake.calls) == 1 and window_used(store) == 1


# ----------------------------------------------------------------------------- lifecycle


class LoopTracker:
    """Records every event loop ``asyncio.run`` creates, so a leak is observable."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.loops: list[asyncio.AbstractEventLoop] = []
        original = asyncio.new_event_loop

        def tracked() -> asyncio.AbstractEventLoop:
            loop = original()
            self.loops.append(loop)
            return loop

        monkeypatch.setattr(asyncio.events, "new_event_loop", tracked)

    def assert_closed(self) -> None:
        assert self.loops, "the verifier must run its own event loop"
        assert all(loop.is_closed() for loop in self.loops)
        assert asyncio._get_running_loop() is None


class Hanging(FakeClient):
    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        await asyncio.sleep(30)
        return self.reply


@pytest.mark.parametrize("case", ["success", "failure", "timeout"])
def test_no_loop_or_client_outlives_a_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    tracker = LoopTracker(monkeypatch)
    fake: FakeClient
    if case == "success":
        fake = FakeClient(message(REPLY))
    elif case == "failure":
        fake = FakeClient(error=RuntimeError("boom"))
    else:
        fake = Hanging(message(REPLY))
    verifier, _, _ = build(project_tmp, fake)
    if case == "success":
        ask(verifier)
    else:
        with pytest.raises(ReferenceVerifierError):
            ask(verifier, timeout=0.3)
    tracker.assert_closed()
    assert fake.closed is True


def test_a_failed_provider_call_is_a_closed_code_without_text(project_tmp: Path) -> None:
    verifier, store, _ = build(project_tmp, FakeClient(error=RuntimeError("secret provider text")))
    with pytest.raises(ReferenceVerifierError) as raised:
        ask(verifier)
    assert "secret" not in repr(raised.value) and raised.value.code
    assert rows(store)[0][2] != "succeeded"
