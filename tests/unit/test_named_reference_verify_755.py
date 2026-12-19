"""Decision 755 part 3: the named-window reference verifier, the r6e composition and its loads.

Scenarios 21-24 (named reference verification beside the planner, listing, attestation scope,
finite job cap), the RuntimeSettings rule of ``vlm.enhancement.provider_id: claude`` and the
client-level manifest binding of a named primary call. Every controller, manifest and client
here is a labelled test double; nothing is sent and no credential is read.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_call_ledger import ClaudeLedgerError, ClaudeNamedSamAdmission
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import (
    ClaudeEscalationTicket,
    ClaudeStageClient,
    ClaudeStageRequest,
)
from image_correction.claude_escalation import PRIMARY_REWRITE_CALL_PREFIX, escalation_call_id
from image_correction.claude_reference_verifier import ClaudeReferenceVerifier
from image_correction.claude_settings import (
    CLAUDE_MODEL_MEMORY_ROLE,
    CLAUDE_NAMED_PRIMARY_TRIGGER,
    ClaudeSettings,
)
from image_correction.config import RuntimeSettings
from image_correction.vast_flow_profile import merge_overlay
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.test_claude_primary_rewrite_755 import FakeController, FakeManifest, image
from tests.unit.test_named_primary_window_755 import REWRITE, VERIFY, open_r6e, r6e_raw

ROOT = Path(__file__).resolve().parents[2]
COMPOSITION = (
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/overlays/demo-8gb-generation-flow.yaml",
    "configs/overlays/demo-8gb-store-reader.yaml",
    "configs/overlays/c11-haiku-laptop-gen.example.yaml",
    "configs/overlays/c11-haiku-laptop-2-gen.example.yaml",
)
NEW_OVERLAY = ROOT / COMPOSITION[-1]
SHA_755 = r6e_raw()["escalation"]["named_primary_roles"]["job_manifest_sha256"]


def _yaml(relative: str) -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def r6e_document() -> dict[str, Any]:
    """The tracked r6e composition. The store-reader overlay supplies the Claude transfer reader
    the named reader window needs; its decision-687 raise belongs to the 649 window, which the
    r6d render does not carry either, so it is removed (test-only composition step)."""

    document = _yaml(COMPOSITION[0])
    for name in COMPOSITION[1:]:
        merge_overlay(document, copy.deepcopy(_yaml(name)))
        if name.endswith("demo-8gb-store-reader.yaml"):
            document["claude"]["ledger"].pop("role_ceiling_raise", None)
    # Decision 1011: the roles this composition turns on are bound to exactly one backend.
    return bind_used_roles(document)


def load(document: dict[str, Any]) -> RuntimeSettings:
    # Decision 1011: the roles this composition turns on are bound to exactly one backend.
    return RuntimeSettings.model_validate(bind_used_roles(document))


def test_r6e_composition_loads_with_the_755_values():
    settings = load(r6e_document())
    claude = settings.claude
    assert claude is not None and settings.generation_pipeline is not None
    assert settings.generation_pipeline.enabled is True
    base_output_size = _yaml(COMPOSITION[0])["generation_pipeline"]["output_size"]
    assert settings.generation_pipeline.output_size.model_dump() == base_output_size
    limits = claude.ledger.named_escalation_role_limits
    assert limits is not None and limits.role_ceilings_partition is True
    assert claude.ledger.reader_window == "c11-haiku-laptop-2"
    assert claude.ledger.max_successful_calls == 285
    assert claude.ledger.role_limits.planner == 105 and claude.ledger.role_limits.reader == 100
    assert (limits.ceiling(REWRITE), limits.ceiling(VERIFY)) == (40, 40)
    predecessor = claude.ledger.predecessor_window
    assert predecessor is not None
    assert (predecessor.window, predecessor.spent_at_close, predecessor.combined_ceiling) == (
        "c11-haiku-laptop",
        15,
        300,
    )
    grant = claude.escalation.named_primary_roles
    assert grant is not None and grant.authorizing_decision == "755"
    assert (grant.rewrite_max_calls_per_job, grant.rewrite_max_output_tokens) == (1, 1024)
    budget = claude.escalation.budget
    assert (budget.max_calls_per_day, budget.max_calls_per_key_per_day) == (160, 160)
    assert claude.sdk_max_retries == 0
    reference = settings.generation_pipeline.retrieval.reference_verification
    assert (reference.provider_id, reference.max_calls_per_job) == ("claude", 2)
    assert settings.vlm.enhancement.provider_id == "claude"
    assert settings.vlm.enhancement.max_output_tokens == 1024
    assert tuple(settings.verification.attesting_providers) == ("local", "claude")


def test_named_reference_verify_beside_planner():
    # Scenario 21 (config half): the named grant serves the reference role with the Claude
    # planner on and the arm off.
    settings = load(r6e_document())
    claude = settings.claude
    assert claude is not None
    assert claude.roles.planner_primary.enabled is True
    assert claude.escalation.roles.merged_vlm_primary.enabled is False
    assert claude.escalation.allows(VERIFY) and claude.escalation.allows(REWRITE)


def test_r6e_claude_attests_only_reference_verification():
    # Scenario 23 (C4): listing claude does not switch on its count, escalation-verification or
    # edit-verifier routes in r6e.
    settings = load(r6e_document())
    claude = settings.claude
    assert claude is not None
    assert claude.roles.verification.enabled is False
    assert settings.verification.provider_id == "local"
    assert not claude.escalation.allows("verification")
    assert not claude.escalation.allows("count")


def test_named_reference_verify_unlisted_refused():
    # Scenario 22: claude unlisted -> refused at load.
    document = r6e_document()
    document["verification"]["attesting_providers"] = ["local"]
    with pytest.raises(ValidationError, match="attesting_providers"):
        load(document)


def test_named_reference_verify_requires_finite_job_cap():
    # Scenario 24: the arm admits a null reference cap, the named route does not.
    document = r6e_document()
    document["generation_pipeline"]["retrieval"]["reference_verification"]["max_calls_per_job"] = (
        None
    )
    with pytest.raises(ValidationError, match="finite"):
        load(document)


def _drop_rewrite_grant(document: dict[str, Any]) -> None:
    claude = document["claude"]
    claude["escalation"]["named_primary_roles"].update(
        granted_roles=[VERIFY], rewrite_max_calls_per_job=None, rewrite_max_output_tokens=None
    )
    claude["ledger"]["named_escalation_role_limits"][REWRITE] = 0


@pytest.mark.parametrize(
    "change",
    [
        "cloud_off",
        "rewrite_not_granted",
        "ledger_recheck",
        "enhancement_off",
    ],
)
def test_enhancement_provider_claude_load_refusals(change):
    # Audit row `vlm.enhancement.provider_id: claude`: every precondition of the primary rewrite
    # is refused by name at load.
    document = r6e_document()
    enhancement = document["generation_pipeline"]["enhancement"]
    if change == "cloud_off":
        document["policy"]["allow_cloud"] = False
    elif change == "rewrite_not_granted":
        _drop_rewrite_grant(document)
    elif change == "ledger_recheck":
        enhancement["claude_ledger_recheck"] = True
    else:
        enhancement["mode"] = "off"
        enhancement["verify_caller_supplied"] = False
    with pytest.raises(ValidationError):
        load(document)


def test_enhancement_provider_local_loads_without_the_rewrite_grant():
    # Override: the same window with a local rewrite loads once the rewrite grant is dropped.
    document = r6e_document()
    document["vlm"]["enhancement"]["provider_id"] = "local"
    document["vlm_role_backends"]["prompt_enhancement"] = "local_vlm"
    # The local route names its own rewrite bound (the overlay's null belongs to the claude route).
    document["vlm"]["enhancement"]["rewrite_max_output_tokens"] = 1024
    _drop_rewrite_grant(document)
    claude = document["claude"]
    limits = claude["ledger"]["named_escalation_role_limits"]
    claude["ledger"]["role_limits"]["planner"] = 145  # keeps the 285 partition
    assert limits[VERIFY] == 40
    settings = load(document)
    assert settings.vlm.enhancement.provider_id == "local"


# Scenario 21 (verifier half), 25: the named branch of the reference verifier.


class VerifierController(FakeController):
    """Labelled double of the controller with the verifier's role switch and ledger room."""

    def __init__(self, settings: ClaudeSettings, room: int = 40) -> None:
        super().__init__(settings, receipt={"response_identity_verified": True, "images": []})
        self.ledger = SimpleNamespace(
            named_role_remaining=lambda role: room if role == VERIFY else 0
        )

    def allows(self, role: str) -> bool:
        return self.client.settings.escalation.allows(role)


def verifier(controller: VerifierController, **change: Any) -> ClaudeReferenceVerifier:
    grant = controller.client.settings.escalation.named_primary_roles
    kwargs: dict[str, Any] = {
        "controller": controller,
        "manifest": FakeManifest(grant.job_manifest_sha256),
        "named_primary_role_cap": 2,
    }
    kwargs.update(change)
    return ClaudeReferenceVerifier(**kwargs)


def test_named_reference_verifier_books_under_the_named_label_with_images():
    controller = VerifierController(ClaudeSettings.model_validate(r6e_raw()))
    route = verifier(controller)
    assert route.window_remaining() == 40
    route(
        system_text="system",
        user_text="kept references",
        images=(image(b"ref-bytes", label="r1"),),
        owner_run_id="job-1",
        response_schema={"type": "object"},
        timeout_seconds=5.0,
    )
    (call,) = controller.calls
    assert call["trigger"] == CLAUDE_NAMED_PRIMARY_TRIGGER and call["role_cap"] == 2
    admission = call["named_sam"]
    grant = controller.client.settings.escalation.named_primary_roles
    assert isinstance(admission, ClaudeNamedSamAdmission)
    assert admission.manifest_sha256 == grant.job_manifest_sha256
    assert call["request"].role == VERIFY and len(call["request"].images) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"role": CLAUDE_MODEL_MEMORY_ROLE},
        {"candidate_image": True},
        {"job_mode": "edit"},
        {"named_sam_role_cap": 2},
        {"manifest": FakeManifest("f" * 64)},
        {"manifest": FakeManifest(SHA_755, decision="754")},
    ],
)
def test_named_reference_verifier_refuses_other_routes(change):
    # Scenario 25 (C5) and the manifest binding: only the reference role of a generation job.
    controller = VerifierController(ClaudeSettings.model_validate(r6e_raw()))
    with pytest.raises(ClaudeSetupError):
        verifier(controller, **change)


def test_named_reference_verifier_refused_without_the_grant():
    controller = VerifierController(
        ClaudeSettings.model_validate(r6e_raw(granted=(REWRITE,), verify=0))
    )
    with pytest.raises(ClaudeSetupError):
        verifier(controller, manifest=FakeManifest("0" * 64))


# The surviving part-2 mutant: ClaudeStageClient.complete binds a named primary call to the
# profile's manifest digest before preparing anything.


def _complete(settings: ClaudeSettings, manifest_sha: str, role: str = REWRITE) -> None:
    def prepare(*_: Any, **__: Any) -> Any:  # labelled double: reaching it is the failure
        raise AssertionError("prepare reached")

    owner = SimpleNamespace(settings=settings, prepare=prepare, _named_edit=False)
    request = ClaudeStageRequest(
        role=role,
        call_id=escalation_call_id(PRIMARY_REWRITE_CALL_PREFIX, "job-1"),
        prompt_revision="rewrite",
        system_text="system",
        user_text="user",
        schema={"type": "object"},
        images=(),
    )
    ticket = ClaudeEscalationTicket(
        "job-1",
        CLAUDE_NAMED_PRIMARY_TRIGGER,
        role_cap=1,
        named_sam=ClaudeNamedSamAdmission("job-1", "a" * 64, manifest_sha),
    )
    asyncio.run(
        ClaudeStageClient.complete(
            owner,  # type: ignore[arg-type]
            request,
            dict,
            escalation=ticket,
        )
    )


def test_client_refuses_a_named_primary_call_with_another_manifest():
    settings = ClaudeSettings.model_validate(r6e_raw())
    with pytest.raises(ClaudeSetupError, match="manifest grant"):
        _complete(settings, hashlib.sha256(b"another manifest").hexdigest())


def test_client_admits_the_profile_manifest_up_to_prepare():
    settings = ClaudeSettings.model_validate(r6e_raw())
    grant = settings.escalation.named_primary_roles
    assert grant is not None
    with pytest.raises(AssertionError, match="prepare reached"):
        _complete(settings, grant.job_manifest_sha256)


def test_client_refuses_a_named_primary_call_for_an_ungranted_role():
    settings = ClaudeSettings.model_validate(r6e_raw(granted=(VERIFY,), rewrite=0))
    grant = settings.escalation.named_primary_roles
    assert grant is not None
    with pytest.raises(ClaudeSetupError, match="manifest grant"):
        _complete(settings, grant.job_manifest_sha256)


def test_new_overlay_pins_the_measured_predecessor():
    # The predecessor values are measured (old ledger read with immutable=1: planner 6 + reader 9
    # succeeded; stored budget hash); a changed byte needs a new measurement.
    ledger = _yaml(str(NEW_OVERLAY.relative_to(ROOT)))["claude"]["ledger"]
    assert ledger["predecessor_window"] == {
        "window": "c11-haiku-laptop",
        "ledger_path": "./runs/claude-provider/c11-haiku-laptop.sqlite3",
        "budget_sha256": "aa5f75279ba4374f2b95eaf56d4426c2d2da5bef2c0d21db164dd13f95b84e40",
        "spent_at_close": 15,
        "combined_ceiling": 300,
    }


def test_named_role_remaining_reads_only_named_admission_roles(tmp_path):
    # Mutant m6: a non-named role (merged_vlm, ceiling 0 here) is refused, never read as room.
    _, ledger = open_r6e(tmp_path)
    assert ledger.named_role_remaining(VERIFY) == 40
    assert ledger.named_role_remaining(REWRITE) == 40
    for role in ("merged_vlm", "planner", "reader"):
        with pytest.raises(ClaudeLedgerError):
            ledger.named_role_remaining(role)
