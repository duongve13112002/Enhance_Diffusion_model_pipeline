"""The primary Haiku route over the real controller, ledger and manifest (decision 412).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), classes 1 (ceiling),
2 (job registration), 3 (concurrency) and 5 (labels), at the route seam. The Claude Messages
client is the labelled in-process ``FakeClient``, the ledger is the real SQLite ledger under the
test's project directory, and ``no_network`` fails any test that opens a socket. Nothing here is
live evidence.
Invariant under test: the route only transports; the window is the ledger's, a call outside it
is never sent, and every failure leaves as a closed ``claude_*`` code without text or credential.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_arm_manifest import (
    ArmJobManifest,
    parse_arm_job_manifest,
)
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_merged_primary import ClaudeMergedPrimary
from image_correction.claude_settings import ArmLimits, ClaudeSettings
from image_correction.merged_vlm_service import (
    CLAUDE_ARM_WINDOW_EXHAUSTED,
    CLAUDE_SETUP_REFUSED,
    MergedEscalationError,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import DUMMY_KEY, FakeClient, client, message
from tests.unit.test_claude_arm_config import MANIFEST, arm_raw
from tests.unit.test_claude_arm_ledger import window_arm_id, window_used
from tests.unit.test_claude_escalation import ScriptedClaude, outcomes
from tests.unit.test_claude_merged_escalation import JOB, complete, merged_settings, rows

pytestmark = pytest.mark.usefixtures("no_network")

TRIGGER = "primary_vlm_route"


def arm_settings(**arm: Any) -> ClaudeSettings:
    return ClaudeSettings.model_validate(arm_raw(**arm))


def manifest_for(configured: ClaudeSettings) -> ArmJobManifest:
    return parse_arm_job_manifest(
        MANIFEST.read_bytes(),
        configured.escalation.primary_vlm_arm,
        ArmLimits.of(configured.escalation),
    )


def stack(
    root: Path, fake: FakeClient | None = None, *, configured: ClaudeSettings | None = None
) -> tuple[ClaudeMergedPrimary, ClaudeEscalationController, ClaudeCallLedger, FakeClient]:
    fake = fake or FakeClient()
    configured = configured or arm_settings()
    transport, store, _ = client(root, configured=configured, fake=fake)
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    return ClaudeMergedPrimary(controller, manifest_for(configured)), controller, store, fake


def window_rows(store: ClaudeCallLedger) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT call_id, authorizing_decision FROM claude_arm_calls ORDER BY rowid"
        ).fetchall()


# ----------------------------------------------------------------------------- construction


def test_the_route_reads_its_switches_from_the_arm_profile(project_tmp: Path) -> None:
    route, controller, _, _ = stack(project_tmp)

    assert route.primary and not route.per_request and route.repair_attempts == 1
    assert route.descriptor.model_id == controller.model_id == "claude-haiku-5-5"
    off, *_ = stack(project_tmp / "off", configured=arm_settings(repair_attempts=0))
    assert off.repair_attempts == 0


def test_the_route_needs_the_arm_role_in_the_profile(project_tmp: Path) -> None:
    # The M4 profile has the fallback role only: the arm has no window there.
    transport, store, _ = client(project_tmp, configured=merged_settings(), fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    manifest = manifest_for(arm_settings())

    with pytest.raises(ClaudeSetupError):
        ClaudeMergedPrimary(controller, manifest)


def test_the_route_refuses_a_manifest_of_another_decision(project_tmp: Path) -> None:
    configured = arm_settings()
    transport, store, _ = client(project_tmp, configured=configured, fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)
    other = ArmJobManifest("999", "0" * 64, frozenset({("generate", "1" * 64)}))

    with pytest.raises(ClaudeSetupError, match="another authorizing decision"):
        ClaudeMergedPrimary(controller, other)


@pytest.mark.parametrize("manifest", [None, "manifest", {"jobs": []}])
def test_the_route_needs_a_real_manifest(project_tmp: Path, manifest: Any) -> None:
    transport, store, _ = client(project_tmp, configured=arm_settings(), fake=FakeClient())
    controller = ClaudeEscalationController(transport, store, allow_cloud=True)

    with pytest.raises(ClaudeSetupError):
        ClaudeMergedPrimary(controller, manifest)


def test_the_route_has_no_local_outcome_and_no_failure_window(project_tmp: Path) -> None:
    import asyncio

    route, _, store, _ = stack(project_tmp)

    async def exercise() -> bool:
        await route.record_local(JOB, failed=True)
        return await route.window_route(JOB)

    assert asyncio.run(exercise()) is False
    assert outcomes(store) == []


# ----------------------------------------------------------------------------- the call


@pytest.mark.asyncio
async def test_one_call_is_reserved_under_the_primary_role_and_charged_to_the_window(
    project_tmp: Path,
) -> None:
    route, _, store, fake = stack(project_tmp)

    reply = await complete(route, trigger=TRIGGER)

    assert reply.model_id == "claude-haiku-5-5" and reply.content
    ((call_id, role, state),) = rows(store)
    assert (role, state) == ("merged_vlm_primary", "succeeded")
    assert call_id.startswith("claude-primary-merged:")
    assert window_rows(store) == [(call_id, "412")]
    assert window_used(store) == 1
    assert len(fake.calls) == 1 and outcomes(store) == []


@pytest.mark.asyncio
async def test_a_repair_is_a_second_call_with_its_own_id_charged_to_the_window(
    project_tmp: Path,
) -> None:
    route, _, store, fake = stack(project_tmp)

    await complete(route, trigger=TRIGGER)
    await complete(route, trigger=TRIGGER, repair=True)

    first, second = (call_id for call_id, _, _ in rows(store))
    assert first != second and first.startswith(second.split(":")[0])
    assert window_used(store) == 2
    assert len(fake.calls) == 2


@pytest.mark.asyncio
async def test_a_repair_is_refused_when_the_profile_allows_none(project_tmp: Path) -> None:
    route, _, store, fake = stack(project_tmp, configured=arm_settings(repair_attempts=0))

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, trigger=TRIGGER, repair=True)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and rows(store) == [] and window_rows(store) == []


@pytest.mark.asyncio
async def test_the_window_ends_the_arm_and_the_refused_call_is_never_sent(
    project_tmp: Path,
) -> None:
    route, _, store, fake = stack(project_tmp, configured=arm_settings(max_window_calls=2))
    await complete(route, trigger=TRIGGER, job_id="job-a")
    await complete(route, trigger=TRIGGER, job_id="job-b")

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, trigger=TRIGGER, job_id="job-c")

    assert raised.value.code == CLAUDE_ARM_WINDOW_EXHAUSTED == "claude_arm_window_exhausted"
    assert not raised.value.sent
    assert len(fake.calls) == 2 and len(rows(store)) == 2
    assert raised.value.escalation_failure_code is not None
    assert raised.value.escalation_failure_code.value == "arm_window_exhausted"


@pytest.mark.asyncio
async def test_a_second_route_over_the_same_ledger_file_shares_the_window(
    project_tmp: Path,
) -> None:
    configured = arm_settings(max_window_calls=1)
    first, *_ = stack(project_tmp, configured=configured)
    second, _, store, fake = stack(project_tmp, configured=configured)
    await complete(first, trigger=TRIGGER, job_id="job-a")

    with pytest.raises(MergedEscalationError) as raised:
        await complete(second, trigger=TRIGGER, job_id="job-b")

    assert raised.value.code == CLAUDE_ARM_WINDOW_EXHAUSTED and fake.calls == []
    assert window_used(store) == 1


@pytest.mark.asyncio
async def test_a_renamed_window_is_refused_and_never_sent(project_tmp: Path) -> None:
    # Changing arm_id alone grants nothing: the ledger keeps the decision's first window.
    first, *_ = stack(project_tmp, configured=arm_settings(arm_id="haiku-arm-one"))
    second, _, store, fake = stack(project_tmp, configured=arm_settings(arm_id="haiku-arm-two"))
    await complete(first, trigger=TRIGGER, job_id="job-a")

    with pytest.raises(MergedEscalationError) as raised:
        await complete(second, trigger=TRIGGER, job_id="job-b")

    # The ledger refuses before any reservation; the route reports it as a call (never
    # undercounts), but nothing reached the client and the window is still the first one.
    assert (raised.value.code, raised.value.sent) == ("claude_ledger_refused", True)
    assert fake.calls == [] and len(rows(store)) == 1
    assert window_arm_id(store) == "haiku-arm-one"


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger", ["per_request", "failure_rate_window", "primary_count_route"])
async def test_the_primary_route_sends_nothing_under_another_label(
    project_tmp: Path, trigger: str
) -> None:
    route, _, store, fake = stack(project_tmp)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, trigger=trigger)

    assert raised.value.code == CLAUDE_SETUP_REFUSED and not raised.value.sent
    assert fake.calls == [] and window_rows(store) == []


@pytest.mark.asyncio
async def test_a_failed_call_still_counts_and_leaves_a_closed_code_without_the_credential(
    project_tmp: Path,
) -> None:
    fake = ScriptedClaude(RuntimeError(f"boom {DUMMY_KEY}"))
    route, _, store, _ = stack(project_tmp, fake)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, trigger=TRIGGER)

    assert raised.value.sent and raised.value.code.startswith("claude_")
    assert DUMMY_KEY not in str(raised.value) and DUMMY_KEY not in repr(raised.value)
    assert window_used(store) == 1


@pytest.mark.asyncio
async def test_an_unverified_model_identity_is_not_labelled_with_the_configured_model(
    project_tmp: Path,
) -> None:
    fake = FakeClient(message(model="claude-other-9"))
    route, _, store, _ = stack(project_tmp, fake)

    with pytest.raises(MergedEscalationError) as raised:
        await complete(route, trigger=TRIGGER)

    # An HTTP 200 naming another model is a response failure that still counts as a window call.
    assert raised.value.code == "claude_response_failure" and raised.value.sent
    assert window_used(store) == 1


# ----------------------------------------------------------------------------- the job list


def test_the_route_admits_only_registered_jobs(project_tmp: Path) -> None:
    route, *_ = stack(project_tmp)
    example = hashlib.sha256(
        b"example job: replace this manifest with the PM's registered jobs"
    ).hexdigest()

    assert route.admits(mode="generate", original_sha256=example)
    for mode, digest in (("edit", example), ("generate", "0" * 64), ("generation", example)):
        assert not route.admits(mode=mode, original_sha256=digest)
