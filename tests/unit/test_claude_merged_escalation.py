"""The Claude route of the merged VLM role over the real escalation controller (M4).

Pre-mortem catalogue ``.tmp/agy-work/m4-pm/REVIEW.md`` (decision 130), classes 1.2, 1.5, 1.6, 2
(budget) and 3.4/3.5 (identity, secrets). The Claude Messages client is the labelled in-process
``FakeClient`` family, the ledger is the real SQLite ledger under the test's project directory,
and ``no_network`` fails any test that opens a socket. Nothing here is live evidence.
Invariant under test: the route only transports; admission, caps and labels stay the
controller's, and every failure leaves as a closed ``claude_*`` code without text or credential.
"""

from __future__ import annotations

import asyncio
import itertools
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_arm_manifest import parse_arm_job_manifest
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageCompletion
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_settings import ArmLimits, ClaudeSettings
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    render_merged_request,
)
from image_correction.merged_vlm_service import (
    CLAUDE_SETUP_REFUSED,
    MergedEscalationError,
)
from image_correction.requirement_planner import PlannerImage
from image_correction.secrets import SecretLoadError
from tests.support.call_waits import CALL_WAIT_SECONDS
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    DummySecretLoader,
    FakeClient,
    client,
    image,
    message,
)
from tests.unit.merged_vlm_service_doubles import (
    GEN_PROMPT,
    natural,
)
from tests.unit.test_claude_arm_config import MANIFEST, arm_raw

pytestmark = pytest.mark.usefixtures("no_network")

CAT = RetrievedConcept("cat_c", "Cat", "A domestic cat.")
HAT = RetrievedConcept("hat_c", "Hat", "A felt hat.")
GOLD = {"cat_c": "wanted", "hat_c": "excluded"}
JOB = "esc-job-1"
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer"],
    "properties": {"answer": {"type": "string"}},
}


def merged_settings(*, repair: int = 1, **arm: Any) -> ClaudeSettings:
    """The Claude profile of the merged step's one cloud route: the primary arm (decision 1011)."""

    return ClaudeSettings.model_validate(arm_raw(repair_attempts=repair, **arm))


def stack(
    root: Path,
    fake: FakeClient | None = None,
    *,
    configured: ClaudeSettings | None = None,
    secret: DummySecretLoader | None = None,
) -> tuple[ClaudeMergedPrimary, ClaudeEscalationController, ClaudeCallLedger, FakeClient]:
    fake = fake or FakeClient()
    configured = configured or merged_settings()
    transport, store, _ = client(root, configured=configured, fake=fake, secret=secret)
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    manifest = parse_arm_job_manifest(
        MANIFEST.read_bytes(), configured.escalation.primary_vlm_arm, ArmLimits.of(configured)
    )
    return ClaudeMergedPrimary(controller, manifest), controller, store, fake


def call_args(**updates: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "system_text": "You judge concepts. Return the requested JSON.",
        "user_text": '{"prompt": "a red cat"}',
        "response_schema": SCHEMA,
        "image": None,
        "prompt_revision": "merged_vlm_v03",
        "job_id": JOB,
        "owner_run_id": "run-1",
        "trigger": "primary_vlm_route",
        "repair": False,
    }
    args.update(updates)
    return args


async def complete(route: ClaudeMergedPrimary, **updates: Any) -> Any:
    """One route call; the deadline is 30 s from now unless the test gives one."""

    args = call_args(**updates)
    args.setdefault("deadline", asyncio.get_running_loop().time() + 30.0)
    return await route.complete(**args)


@pytest.mark.asyncio
async def test_unrecognized_text_stage_makes_no_reservation(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp)
    args = call_args()
    del args["image"], args["repair"]
    args["deadline"] = asyncio.get_running_loop().time() + 30.0
    with pytest.raises(MergedEscalationError) as refused:
        await route.complete_text(**args, stage="verification")
    assert refused.value.sent is False
    assert rows(store) == []


def rows(store: ClaudeCallLedger) -> list[tuple[str, str, str]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT call_id, role, state FROM claude_call_reservations ORDER BY rowid"
        ).fetchall()


def planner_image() -> PlannerImage:
    source = image()
    return PlannerImage(
        image_id=source.image_id,
        sha256=source.sha256,
        media_type="image/png",
        width=source.width,
        height=source.height,
        data=source.data,
    )


# ----------------------------------------------------------------------------- admission


def test_the_controller_needs_cloud_policy(project_tmp: Path) -> None:
    # Catalogue 1.2: without allow_cloud there is no controller, hence no route.
    transport, store, _ = client(project_tmp, configured=merged_settings(), fake=FakeClient())

    with pytest.raises(ClaudeSetupError):
        ClaudeEscalationController(transport, store, allow_cloud=False)


@pytest.mark.asyncio
async def test_a_repair_is_refused_when_the_profile_allows_none(project_tmp: Path) -> None:
    route, _, store, fake = stack(project_tmp, configured=merged_settings(repair=0))

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, repair=True)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and rows(store) == []


# ----------------------------------------------------------------------------- the call


@pytest.mark.asyncio
async def test_an_edit_call_carries_the_source_image_once(project_tmp: Path) -> None:
    route, _, _, fake = stack(project_tmp)

    await complete(route, image=planner_image())

    blocks = fake.calls[0]["messages"][0]["content"]
    assert [b["type"] for b in blocks].count("image") == 1
    assert blocks[0] == {"type": "text", "text": "IMAGE_LABEL: SOURCE"}


@pytest.mark.asyncio
async def test_a_reply_whose_identity_is_not_verified_is_never_labelled_with_the_claude_model(
    project_tmp: Path,
) -> None:
    # Catalogue 3.4: the receipt flag, not the configured name, vouches for the model.
    route, controller, _, _ = stack(project_tmp)

    async def unverified(*args: Any, **kwargs: Any) -> ClaudeStageCompletion[Any]:
        return ClaudeStageCompletion({}, "{}", "0" * 64, {"response_identity_verified": False})

    controller.complete = unverified  # type: ignore[method-assign]

    reply = await complete(route)

    assert reply.model_id != route.descriptor.model_id


@pytest.mark.asyncio
async def test_a_response_naming_another_model_is_refused_by_the_client(project_tmp: Path) -> None:
    route, _, store, _ = stack(project_tmp, FakeClient(message(model="claude-3-haiku-20240307")))

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    assert raised.value.code == "claude_response_failure" and raised.value.sent
    assert [state for _, _, state in rows(store)] == ["succeeded"]  # an HTTP 200 still counts


# ----------------------------------------------------------------------------- failures


@pytest.mark.asyncio
async def test_a_credential_failure_is_a_setup_refusal_before_any_reservation(
    project_tmp: Path,
) -> None:
    secret = DummySecretLoader(SecretLoadError())
    route, _, store, fake = stack(project_tmp, secret=secret)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and rows(store) == []


@pytest.mark.asyncio
async def test_a_failure_never_carries_the_credential_or_the_prompt(project_tmp: Path) -> None:
    # Catalogue 3.5: the text of the underlying failure is dropped.
    route, _, _, _ = stack(
        project_tmp, FakeClient(message(f"leak {DUMMY_KEY} and the prompt a red cat"))
    )

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route)

    shown = f"{raised.value!s} {raised.value.args!r} {raised.value.code}"
    assert DUMMY_KEY not in shown and "a red cat" not in shown
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


@pytest.mark.asyncio
async def test_an_already_passed_deadline_is_a_closed_deadline_code(project_tmp: Path) -> None:
    route, _, _, fake = stack(project_tmp)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, deadline=asyncio.get_running_loop().time() - 1.0)

    assert raised.value.code == "claude_deadline_exceeded" and fake.calls == []


@pytest.mark.asyncio
async def test_cancelling_during_the_call_settles_the_ledger_row(project_tmp: Path) -> None:
    # Catalogue 2.5/4.3.
    entered = asyncio.Event()
    release = asyncio.Event()

    class HangingClaude(FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            self.calls.append(kwargs)
            entered.set()
            await release.wait()
            return message()

    fake = HangingClaude()
    route, _, store, _ = stack(project_tmp, fake)

    task = asyncio.create_task(
        complete(route, deadline=asyncio.get_running_loop().time() + CALL_WAIT_SECONDS * 2)
    )
    started = asyncio.create_task(entered.wait())
    try:
        done, _ = await asyncio.wait(
            (started, task), timeout=CALL_WAIT_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        if task in done and not task.cancelled():
            task.result()
        assert started in done and task not in done, "the call never dispatched before the cancel"

        task.cancel()
        done, _ = await asyncio.wait((task,), timeout=CALL_WAIT_SECONDS)
        assert task in done, "cancelled call did not finish"
        with pytest.raises(asyncio.CancelledError):
            task.result()
    finally:
        release.set()
        for pending in (started, task):
            if not pending.done():
                pending.cancel()
        await asyncio.gather(started, task, return_exceptions=True)

    assert [state for _, _, state in rows(store)] == ["ambiguous"]
    assert fake.closed and len(fake.calls) == 1


# ----------------------------------------------------------------------------- ids and resume


@pytest.mark.asyncio
async def test_a_resumed_job_retries_an_interrupted_call_under_a_replacement_id(
    project_tmp: Path,
) -> None:
    # Catalogue 1.5: the interrupted call is exempt from the job cap, not charged twice.
    route, _, store, fake = stack(project_tmp)
    await complete(route)
    ((original, _, _),) = rows(store)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute("UPDATE claude_call_reservations SET state='dispatch_started'")
        connection.commit()
    assert store.exempt_interrupted_escalation_calls(JOB) >= 1

    await complete(route)

    ids = [call_id for call_id, _, _ in rows(store)]
    assert ids == [original, f"{original}.r1"] and len(fake.calls) == 2
    assert store.escalation_counts(JOB)["job_consumed_or_held"] == 1


# ----------------------------------------------------------------------------- caps


_EXAMPLE = itertools.count()


# ----------------------------------------------------------------------------- window gate


# ----------------------------------------------------------------------------- projection


def _rendered() -> Any:
    request_ = build_merged_request(
        natural(GEN_PROMPT),
        (CAT, HAT),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=MergedVlmLimits(8, 600, 160),
        source_image=None,
    )
    return render_merged_request(request_)


_DROPPED = {"maxLength", "minLength", "maxItems", "pattern", "minimum", "maximum"}


def _keys(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return set(value) | set().union(*(_keys(item) for item in value.values()), set())
    if isinstance(value, (list, tuple)):
        return set().union(*(_keys(item) for item in value), set())
    return set()
