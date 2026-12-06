"""Decision 870 admission, persistent accounting and offline transport checks."""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from image_correction.claude_arm_manifest import load_arm_job_manifest
from image_correction.claude_call_ledger import (
    ArmWindowStatus,
    ClaudeArmAdmission,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageClient
from image_correction.claude_settings import (
    LEGACY_ARM_GRANTS,
    STANDALONE_ARM_BINDINGS,
    ArmLimits,
    ClaudeCallRole,
    ClaudeSettings,
)
from image_correction.model_text_reader import bound_model_text_job
from image_correction.secrets import SecretLoader
from image_correction.vlm_arm import ARM_DEFAULT_ROUTE, ARM_HAIKU_PRIMARY, VlmArm, row_arm_label
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import (
    ROOT,
    USD_CALL,
    DummySecretLoader,
    FakeClient,
    FakeFactory,
    paths,
    profile,
    request,
)

pytestmark = pytest.mark.usefixtures("no_network")
MANIFEST = "configs/evaluation/haiku-arm-jobs-439-20261021.json"


def test_run439_distinguishes_standalone_haiku_from_local_planning() -> None:
    arm = VlmArm(
        ARM_HAIKU_PRIMARY,
        "439",
        STANDALONE_ARM_BINDINGS["439"].arm_id,
        500,
        (("planner", "claude", "claude-haiku-5-5"),),
    )
    attribution = {
        "planner_provider": "claude_haiku",
        "deciding_provider": "claude",
        "attempt_sequence": ["claude:normal:failed", "claude:repair:succeeded"],
    }
    assert row_arm_label(arm, {"planner_attribution": attribution}) == (ARM_HAIKU_PRIMARY, None)
    attribution["attempt_sequence"] = ["qwen:normal:failed", "claude:repair:succeeded"]
    assert row_arm_label(arm, {"planner_attribution": attribution}) == (
        ARM_DEFAULT_ROUTE,
        "planner_not_claude",
    )


def raw_profile(*, standalone: bool) -> dict[str, Any]:
    raw = profile()
    raw["ledger"]["path"] = "runs/claude-provider/call-ledger.sqlite3"
    raw["sdk_max_retries"] = 0
    raw["roles"]["audit"]["enabled"] = False
    raw["roles"]["verification"]["enabled"] = False
    raw["roles"]["planner_primary"].update(enabled=standalone, repair_attempts=int(standalone))
    raw["roles"]["reader"]["enabled"] = standalone
    config = raw["escalation"]
    config["enabled"] = True
    config["roles"]["merged_vlm_primary"]["enabled"] = not standalone
    config["budget"].update(
        max_calls_per_job=12 if standalone else 8,
        max_calls_per_day=500,
        max_calls_per_key_per_day=500,
    )
    binding = STANDALONE_ARM_BINDINGS["439"]
    config["primary_vlm_arm"].update(
        authorizing_decision="439",
        arm_id=binding.arm_id,
        max_window_calls=500,
        repair_attempts=1,
        job_manifest_path=MANIFEST,
        job_manifest_sha256=binding.manifest_sha256,
        granted_roles=[*LEGACY_ARM_GRANTS["439"], "planner", "reader"] if standalone else None,
    )
    return raw


def test_run439_retains_legacy_profile_and_refuses_an_incomplete_grant() -> None:
    legacy = ClaudeSettings.model_validate(raw_profile(standalone=False)).escalation
    assert legacy.allows("merged_vlm_primary")
    assert not legacy.primary_vlm_arm.grants("planner")
    raw = raw_profile(standalone=True)
    standalone = ClaudeSettings.model_validate(raw).escalation
    assert standalone.allows("verification_primary") and standalone.allows(
        "reference_verify_primary"
    )
    assert not standalone.allows("merged_vlm_primary")
    raw["escalation"]["primary_vlm_arm"]["granted_roles"].remove("reader")
    with pytest.raises(ValidationError, match="fixed by its pre-registered window"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("cap", "amount"),
    [
        ("max_calls_per_day", 501),
        ("max_calls_per_key_per_day", 501),
        ("max_calls_per_key_per_day", None),
        ("max_calls_per_job", 13),
        ("max_calls_per_job", 8),
        ("max_calls_per_job", None),
    ],
)
def test_run439_refuses_edits_to_the_bound_call_caps(cap: str, amount: int | None) -> None:
    raw = raw_profile(standalone=True)
    raw["escalation"]["budget"][cap] = amount
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("role", ["planner_primary", "reader"])
def test_run439_requires_the_bound_standalone_roles(role: str) -> None:
    raw = raw_profile(standalone=True)
    raw["roles"][role]["enabled"] = False
    if role == "planner_primary":
        raw["roles"][role]["repair_attempts"] = 0
    with pytest.raises(ValidationError, match="pinned model, budget and roles"):
        ClaudeSettings.model_validate(raw)


def test_run439_refuses_a_different_ledger_file() -> None:
    raw = raw_profile(standalone=True)
    raw["ledger"]["path"] = "runs/claude-provider/new-ledger.sqlite3"
    with pytest.raises(ValidationError, match="pinned model, budget and roles"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("amount", [499, 501, None])
def test_run439_refuses_window_cap_edits(amount: int | None) -> None:
    raw = raw_profile(standalone=True)
    raw["escalation"]["primary_vlm_arm"]["max_window_calls"] = amount
    with pytest.raises(ValidationError, match="pinned model, budget and roles"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("role", ["planner", "reader"])
def test_ledger_refuses_standalone_roles_under_an_unbound_decision(
    tmp_path: Path, role: ClaudeCallRole
) -> None:
    settings = ClaudeSettings.model_validate(raw_profile(standalone=True))
    bound_arm = ClaudeArmAdmission.from_settings(settings)
    with pytest.raises(ClaudeLedgerError):
        replace(bound_arm, authorizing_decision="412")

    legacy_arm = replace(
        bound_arm,
        authorizing_decision="412",
        arm_id="legacy-test-arm",
        granted_roles=LEGACY_ARM_GRANTS["412"],
    )
    ledger = ClaudeCallLedger(paths(tmp_path), settings.ledger)
    with pytest.raises(ClaudeLedgerError) as refused:
        ledger.reserve_escalation(
            "unbound",
            "a" * 64,
            role,
            "job-412",
            settings.escalation.budget,
            USD_CALL,
            arm=legacy_arm,
        )
    assert type(refused.value) is ClaudeLedgerError
    assert ledger.arm_window_status("412") is None
    assert ledger.escalation_role_reservations("job-412", role) == 0


@pytest.mark.parametrize(
    ("model_id", "attempts", "job_cap"),
    [
        ("claude-other", 1, 12),
        (USD_CALL.model_id, 2, 12),
        (USD_CALL.model_id, 1, None),
    ],
    ids=["wrong-model", "sdk-retry", "unlimited-job"],
)
def test_run439_ledger_refuses_modified_reservations(
    tmp_path: Path, model_id: str, attempts: int, job_cap: int | None
) -> None:
    settings = ClaudeSettings.model_validate(raw_profile(standalone=True))
    arm = ClaudeArmAdmission.from_settings(settings)
    ledger = ClaudeCallLedger(paths(tmp_path), settings.ledger)
    budget = settings.escalation.budget
    with pytest.raises(ClaudeLedgerError) as refused:
        ledger.reserve_escalation(
            "modified",
            "a" * 64,
            "planner",
            "job-439",
            budget.model_copy(update={"max_calls_per_job": job_cap}),
            replace(USD_CALL, model_id=model_id, attempts=attempts),
            arm=arm,
        )
    assert type(refused.value) is ClaudeLedgerError
    assert ledger.arm_window_status("439") is None
    assert ledger.escalation_role_reservations("job-439", "planner") == 0


def test_run439_migration_keeps_prior_spend_and_all_roles_share_the_job_cap(tmp_path: Path) -> None:
    old = raw_profile(standalone=False)
    old["escalation"]["primary_vlm_arm"]["max_window_calls"] = 104
    legacy = ClaudeSettings.model_validate(old)
    settings = ClaudeSettings.model_validate(raw_profile(standalone=True))
    root = paths(tmp_path)
    ledger = ClaudeCallLedger(root, legacy.ledger)
    old_arm = ClaudeArmAdmission.from_settings(legacy)
    arm = ClaudeArmAdmission.from_settings(settings)
    ledger.reserve_escalation(
        "historical",
        "a" * 64,
        "merged_vlm_primary",
        "job-439",
        legacy.escalation.budget,
        USD_CALL,
        arm=old_arm,
    )
    assert ledger.arm_window_status("439") == ArmWindowStatus("439", old_arm.arm_id, 104, 1)
    ledger = ClaudeCallLedger(root, settings.ledger)
    budget = settings.escalation.budget
    assert (arm.ceiling, budget.max_calls_per_day, budget.max_calls_per_key_per_day) == (
        500,
        500,
        500,
    )
    roles: tuple[ClaudeCallRole, ...] = ("planner", "planner", "reader", "reference_verify_primary")
    for index, role in enumerate(roles):
        ledger.reserve_escalation(
            f"new-{index}",
            "b" * 64,
            role,
            "job-439",
            budget,
            USD_CALL,
            arm=arm,
        )
    for index in range(7):
        ledger.reserve_escalation(
            f"verify-{index}",
            "b" * 64,
            "verification_primary",
            "job-439",
            budget,
            USD_CALL,
            arm=arm,
        )
    with pytest.raises(ClaudeBudgetExhaustedError):
        ledger.reserve_escalation(
            "thirteenth",
            "b" * 64,
            "reader",
            "job-439",
            budget,
            USD_CALL,
            arm=arm,
        )
    with pytest.raises(ClaudeLedgerError):
        ledger.reserve_escalation(
            "ungranted",
            "b" * 64,
            "model_memory_confirm",
            "fresh-job",
            budget,
            USD_CALL,
            arm=arm,
        )
    assert ledger.arm_window_status("439") == ArmWindowStatus("439", arm.arm_id, 500, 12)


@pytest.mark.asyncio
async def test_run439_transport_admits_only_registered_generation_and_counts_repair(
    tmp_path: Path,
) -> None:
    configured = ClaudeSettings.model_validate(raw_profile(standalone=True))
    root = paths(tmp_path)
    destination = tmp_path / MANIFEST
    destination.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / MANIFEST, destination)
    manifest = load_arm_job_manifest(
        root,
        configured.escalation.primary_vlm_arm,
        ArmLimits.of(configured),
    )
    registered = next(digest for mode, digest in manifest.jobs if mode == "generate")
    ledger = ClaudeCallLedger(root, configured.ledger)
    factory = FakeFactory(FakeClient())
    client = ClaudeStageClient(
        root,
        configured,
        ledger,
        cast(SecretLoader, DummySecretLoader()),
        allow_cloud=True,
        client_factory=factory,
        arm_reader_cap=1,
    )
    for digest, generation in [
        (hashlib.sha256(b"unregistered").hexdigest(), True),
        (registered, False),
    ]:
        with (
            bound_model_text_job(
                request_id="job-439",
                request_sha256=digest,
                allow_cloud=True,
                cancelled=lambda: False,
                remaining_seconds=lambda: 30.0,
                replay=False,
                generation=generation,
            ),
            pytest.raises(ClaudeSetupError, match="claude_arm_job_refused"),
        ):
            await client.complete(request(role="reader"), dict)
    assert not factory.calls and ledger.arm_window_status("439") is None
    with bound_model_text_job(
        request_id="job-439",
        request_sha256=registered,
        allow_cloud=True,
        cancelled=lambda: False,
        remaining_seconds=lambda: 30.0,
        replay=False,
        generation=True,
    ):
        await client.complete(request(role="planner", call_id="first"), dict)
        await client.complete(request(role="planner", call_id="repair", attempt="repair"), dict)
        await client.complete(request(role="reader", call_id="reader"), dict)
    assert len(factory.calls) == 3
    assert ledger.escalation_role_reservations("job-439", "planner") == 2
    assert ledger.escalation_role_reservations("job-439", "reader") == 1
