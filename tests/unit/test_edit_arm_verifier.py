"""The edit verifier inside the primary VLM arm's window (decisions 412, 526, 527).

Pre-mortem finding 2 (P0), findings 4 and 7, attacks A04, A12, A13, A15 and the compatibility
proof of the Haiku arm. CPU only: the real SQLite call ledger under the test's project directory,
the real Claude client over a labelled scripted double (``ScriptedClaude``), a ``no_network``
guard. Nothing here is live evidence.

Fail-closed invariant under test: an edit verification call exists only as a reservation of role
``verification_primary`` with purpose ``escalation`` inside the arm window, admitted in the same
transaction that counted the window; a spent window, a refused reservation or an unregistered job
makes no call and leaves the result unverified with a closed reason.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest

import image_correction.edit_arm_verifier as edit_module
from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import (
    ClaudeArmWindowExhaustedError,
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
)
from image_correction.claude_capabilities import ClaudeSetupError, ClaudeWindowRefusedError
from image_correction.claude_settings import ClaudeSettings
from image_correction.claude_visual_transport import (
    ClaudeVisualEscalationBinding,
    ClaudeVisualVerifierTransport,
)
from image_correction.edit_arm_verifier import ARM_EDIT_MODE, UnregisteredEditTransport
from image_correction.visual_composition import (
    PipelineVisualVerifier,
    VisualEvidenceStore,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    VisualVerificationUnverifiedError,
    VisualVerifier,
    VisualVerifierError,
    VisualVerifierSettings,
)
from tests.support.generation_verifier_doubles import claude_reply, claude_settings
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, USD_CALL
from tests.unit.test_claude_arm_config import arm_raw
from tests.unit.test_claude_escalation import ScriptedClaude, controller_for
from tests.unit.test_generation_verifier_select import request_of, rows

pytestmark = pytest.mark.usefixtures("no_network")

WITH_VERIFIER: Final = ["merged_vlm_primary", "verification_primary"]
PLANNER: Final = "merged_vlm_primary"
VERIFIER: Final = "verification_primary"
TRIGGER: Final = "primary_vlm_route"
ORIGINAL_SHA: Final = hashlib.sha256(
    b"Replace the bowl of noodles with a bowl of beef pho."
).hexdigest()


def window_controller(
    root: Path,
    *steps: Any,
    roles: list[str] | None = None,
    decision: str = "525",
    limit: int | None = 4,
) -> tuple[Any, ClaudeCallLedger, ScriptedClaude, ClaudeSettings]:
    prompts = root / "prompts" / "vlm"
    if not prompts.exists():
        shutil.copytree(ROOT / "prompts" / "vlm", prompts)
    configured = ClaudeSettings.model_validate(
        arm_raw(
            authorizing_decision=decision,
            arm_id="edit-test-arm",
            max_window_calls=limit,
            granted_roles=WITH_VERIFIER if roles is None else roles,
        )
    )
    controller, store, factory = controller_for(root, *steps, configured=configured)
    assert isinstance(factory.client, ScriptedClaude)
    return controller, store, factory.client, configured


def edit_verifier(
    root: Path, controller: Any, job_id: str
) -> tuple[VisualVerifier, ClaudeVisualVerifierTransport]:
    """The verifier an edit job gets: the arm binding with the unverified-on-refusal flag."""

    transport = ClaudeVisualVerifierTransport(
        controller.client,
        None,
        allow_cloud=True,
        escalation=ClaudeVisualEscalationBinding(
            controller, job_id, TRIGGER, VERIFIER, window_refusal_is_unverified=True
        ),
    )
    return VisualVerifier(root, claude_settings(), transport), transport


async def verify_once(root: Path, controller: Any, job_id: str) -> Any:
    verifier, transport = edit_verifier(root, controller, job_id)
    try:
        return await verifier.verify_generation_live(request_of(job_id))
    except VisualVerifierError as error:
        return error
    finally:
        transport.close()


def purposes(store: ClaudeCallLedger) -> list[str]:
    with closing(sqlite3.connect(store._path)) as connection:
        return [
            item[0]
            for item in connection.execute(
                "SELECT purpose FROM claude_call_reservations ORDER BY rowid"
            )
        ]


# --- the booking (finding 2) ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_edit_verifier_books_verification_primary_in_the_arm_window_never_evaluation(
    project_tmp: Path,
) -> None:
    controller, store, fake, _ = window_controller(project_tmp, claude_reply(request_of("job-1")))

    outcome = await verify_once(project_tmp, controller, "job-1")

    assert not isinstance(outcome, Exception) and len(fake.calls) == 1
    assert rows(store) == [(VERIFIER, "succeeded", "job-1", "525")]
    assert purposes(store) == ["escalation"]
    status = store.arm_window_status("525")
    assert status is not None and status.used == 1 and status.arm_id == "edit-test-arm"


@pytest.mark.asyncio
async def test_the_unbound_transport_would_have_spent_on_the_evaluation_budget(
    project_tmp: Path,
) -> None:
    # The defect the rewiring removes: a transport without a binding books purpose "evaluation"
    # and no window. It is the old route, kept only for ``claude.roles.verification`` profiles.
    controller, store, _, _ = window_controller(project_tmp, claude_reply(request_of("job-1")))
    transport = ClaudeVisualVerifierTransport(controller.client, None, allow_cloud=True)
    verifier = VisualVerifier(project_tmp, claude_settings(), transport)
    try:
        await verifier.verify_generation_live(request_of("job-1"))
    except VisualVerifierError:
        pass
    finally:
        transport.close()
    assert store.arm_window_status("525") is None


@pytest.mark.asyncio
async def test_a_spent_window_is_window_exhausted_and_sends_nothing(project_tmp: Path) -> None:
    controller, store, fake, _ = window_controller(
        project_tmp, claude_reply(request_of("job-1")), limit=1
    )

    first = await verify_once(project_tmp, controller, "job-1")
    second = await verify_once(project_tmp, controller, "job-2")

    assert not isinstance(first, Exception)
    assert isinstance(second, VisualVerifierError)
    assert (second.code, second.reason) == ("claude_request_refused", "window_exhausted")
    assert len(fake.calls) == 1 and len(rows(store)) == 1
    status = store.arm_window_status("525")
    assert status is not None and status.used == 1


@pytest.mark.asyncio
async def test_two_jobs_racing_for_the_last_slot_get_exactly_one_call_a12(
    project_tmp: Path,
) -> None:
    controller, store, fake, _ = window_controller(
        project_tmp, claude_reply(request_of("job-a")), limit=1
    )

    outcomes = await asyncio.gather(
        verify_once(project_tmp, controller, "job-a"), verify_once(project_tmp, controller, "job-b")
    )

    refused = [item for item in outcomes if isinstance(item, VisualVerifierError)]
    assert len(refused) == 1 and refused[0].reason == "window_exhausted"
    assert len(fake.calls) == 1 and len(rows(store)) == 1
    status = store.arm_window_status("525")
    assert status is not None and status.used == 1


@pytest.mark.asyncio
async def test_a_generation_binding_keeps_its_own_failure_code_when_the_window_is_spent(
    project_tmp: Path,
) -> None:
    # The flag is the edit verifier's alone: generation keeps ``visual_verifier_unavailable``.
    controller, _, _, _ = window_controller(project_tmp, claude_reply(request_of("job-1")), limit=1)
    await verify_once(project_tmp, controller, "job-1")
    transport = ClaudeVisualVerifierTransport(
        controller.client,
        None,
        allow_cloud=True,
        escalation=ClaudeVisualEscalationBinding(controller, "job-2", TRIGGER, VERIFIER),
    )
    verifier = VisualVerifier(project_tmp, claude_settings(), transport)
    with pytest.raises(VisualVerifierError) as caught:
        await verifier.verify_generation_live(request_of("job-2"))
    transport.close()
    assert caught.value.code == "visual_verifier_unavailable"


def test_the_ledger_refuses_the_verification_role_when_the_window_does_not_grant_it(
    project_tmp: Path,
) -> None:
    controller, store, _, _ = window_controller(project_tmp, roles=["merged_vlm_primary"])
    # The profile's grant list is what the admission carries; the ledger refuses an ungranted role.
    from image_correction.claude_call_ledger import ClaudeLedgerError

    admission = controller.arm_admission()
    assert VERIFIER not in admission.granted_roles
    with pytest.raises(ClaudeLedgerError):
        store.reserve_escalation(
            "claude-primary-verify:x",
            hashlib.sha256(b"x").hexdigest(),
            VERIFIER,
            "job-1",
            controller.client.settings.escalation.budget,
            USD_CALL,
            arm=admission,
        )
    assert store.arm_window_status("525") is None


# --- the composition (manifest mode, grants) --------------------------------------------------


def resolved_for(configured: ClaudeSettings, root: Path) -> Any:
    return SimpleNamespace(
        settings=SimpleNamespace(claude=configured), project_paths=SimpleNamespace(root=root)
    )


def patch_composition(
    monkeypatch: pytest.MonkeyPatch, controller: Any, jobs: set[tuple[str, str]], decision: str
) -> None:
    monkeypatch.setattr(
        edit_module, "escalation_controller_from_settings", lambda _resolved, _role: controller
    )
    monkeypatch.setattr(
        edit_module,
        "load_arm_job_manifest",
        lambda _paths, _arm, _limits: ArmJobManifest(decision, "0" * 64, frozenset(jobs)),
    )


def test_a_registered_edit_job_gets_the_arm_binding(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, _, _, configured = window_controller(project_tmp)
    patch_composition(monkeypatch, controller, {(ARM_EDIT_MODE, ORIGINAL_SHA)}, "525")

    transport = edit_module.edit_arm_transport(
        resolved_for(configured, project_tmp),
        job_id="job-1",
        original_prompt_sha256=ORIGINAL_SHA,
        evidence_store=VisualEvidenceStore(),
    )

    assert isinstance(transport, ClaudeVisualVerifierTransport)
    binding = transport._escalation
    assert binding is not None
    assert (binding.role, binding.trigger, binding.job_id) == (VERIFIER, TRIGGER, "job-1")
    assert binding.window_refusal_is_unverified is True and binding.controller is controller


def test_a_generation_registered_job_is_not_an_edit_job_finding_7(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, _, _, configured = window_controller(project_tmp)
    patch_composition(monkeypatch, controller, {("generate", ORIGINAL_SHA)}, "525")

    transport = edit_module.edit_arm_transport(
        resolved_for(configured, project_tmp),
        job_id="job-1",
        original_prompt_sha256=ORIGINAL_SHA,
        evidence_store=None,
    )

    assert isinstance(transport, UnregisteredEditTransport)


@pytest.mark.asyncio
async def test_an_unregistered_edit_job_is_refused_before_the_ledger_is_touched(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, store, fake, configured = window_controller(project_tmp)
    patch_composition(monkeypatch, controller, {(ARM_EDIT_MODE, "f" * 64)}, "525")
    transport = edit_module.edit_arm_transport(
        resolved_for(configured, project_tmp),
        job_id="job-1",
        original_prompt_sha256=ORIGINAL_SHA,
        evidence_store=None,
    )
    verifier = VisualVerifier(project_tmp, claude_settings(), transport)

    with pytest.raises(VisualVerifierError) as caught:
        await verifier.verify_generation_live(request_of("job-1"))

    assert (caught.value.code, caught.value.reason) == (
        "claude_request_refused",
        "arm_job_not_registered",
    )
    assert fake.calls == [] and store.arm_window_status("525") is None
    with pytest.raises(ValueError, match="inline"):
        transport.complete_inline(
            system_text="",
            user_text="",
            images=(),
            owner_run_id="x",
            response_schema={},
        )
    transport.close()


@pytest.mark.parametrize(
    ("roles", "decision", "message"),
    [
        (["merged_vlm_primary"], "525", "does not grant the edit verifier"),
        (None, "412", "does not grant the edit verifier"),
    ],
)
def test_a_window_without_an_explicit_verifier_grant_composes_nothing(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    roles: list[str] | None,
    decision: str,
    message: str,
) -> None:
    # Counterexample 2 at run time: a legacy fill (412) or an unlisted role never composes a Claude
    # edit verifier, so there is no evaluation-purpose spend to fall back to.
    controller, _, _, configured = window_controller(
        project_tmp, roles=roles if roles is not None else None, decision=decision
    )
    if decision == "412":
        configured = ClaudeSettings.model_validate(arm_raw(authorizing_decision="412"))
    patch_composition(monkeypatch, controller, {(ARM_EDIT_MODE, ORIGINAL_SHA)}, decision)
    with pytest.raises(ClaudeSetupError, match=message):
        edit_module.edit_arm_transport(
            resolved_for(configured, project_tmp),
            job_id="job-1",
            original_prompt_sha256=ORIGINAL_SHA,
            evidence_store=None,
        )


def test_a_manifest_of_another_decision_composes_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller, _, _, configured = window_controller(project_tmp)
    patch_composition(monkeypatch, controller, {(ARM_EDIT_MODE, ORIGINAL_SHA)}, "526")
    with pytest.raises(ClaudeSetupError, match="another authorizing decision"):
        edit_module.edit_arm_transport(
            resolved_for(configured, project_tmp),
            job_id="job-1",
            original_prompt_sha256=ORIGINAL_SHA,
            evidence_store=None,
        )


def test_a_disabled_profile_composes_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, _, configured = window_controller(project_tmp)
    monkeypatch.setattr(
        edit_module, "escalation_controller_from_settings", lambda _resolved, _role: None
    )
    with pytest.raises(ClaudeSetupError, match="not enabled"):
        edit_module.edit_arm_transport(
            resolved_for(configured, project_tmp),
            job_id="job-1",
            original_prompt_sha256=ORIGINAL_SHA,
            evidence_store=None,
        )
    with pytest.raises(ClaudeSetupError, match="Claude profile"):
        edit_module.edit_arm_transport(
            SimpleNamespace(settings=SimpleNamespace(claude=None), project_paths=None),
            job_id="job-1",
            original_prompt_sha256=ORIGINAL_SHA,
            evidence_store=None,
        )


def test_the_refusal_code_vocabulary_is_closed() -> None:
    assert ClaudeWindowRefusedError().code == "window_exhausted"
    assert ClaudeWindowRefusedError("arm_job_not_registered").code == "arm_job_not_registered"
    with pytest.raises(ValueError, match="unknown"):
        ClaudeWindowRefusedError("whatever")


# --- the result stays unverified (finding 4) --------------------------------------------------


def pipeline_verifier(raising: Exception) -> PipelineVisualVerifier:
    class Stub:
        async def verify_live(self, request: Any, **_kwargs: Any) -> Any:
            raise raising

    verifier = PipelineVisualVerifier.__new__(PipelineVisualVerifier)
    verifier._named_edit_runtime = None
    verifier._provider_attests = True
    verifier._escalation = None
    verifier._escalation_job_id = None
    verifier._verifier = Stub()  # type: ignore[assignment]
    return verifier


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["window_exhausted", "arm_job_not_registered"])
async def test_a_refused_arm_window_becomes_the_unverified_signal(reason: str) -> None:
    verifier = pipeline_verifier(VisualVerifierError("claude_request_refused", "x", reason=reason))
    with pytest.raises(VisualVerificationUnverifiedError) as caught:
        await verifier._verify(SimpleNamespace(), None)  # type: ignore[arg-type]
    assert caught.value.reason == reason


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("visual_verifier_unavailable", "window_exhausted"),
        ("claude_request_refused", "transport_error"),
        ("claude_request_refused", None),
        ("visual_verifier_timeout", None),
    ],
)
async def test_any_other_verifier_failure_stays_a_failure_not_an_unverified_result(
    code: str, reason: str | None
) -> None:
    error = VisualVerifierError(code, "x", reason=reason)
    verifier = pipeline_verifier(error)
    with pytest.raises(VisualVerifierError) as caught:
        await verifier._verify(SimpleNamespace(), None)  # type: ignore[arg-type]
    assert caught.value is error


def test_the_pipeline_records_window_exhausted_and_never_passes() -> None:
    from tests.unit.test_correction_pipeline import (
        NATIVE_ONLY_PRESERVATION,
        CorrectionPipeline,
        PipelineStatus,
        editor_result,
        pipeline_input,
        technical_report,
    )

    def refused(_request: Any, _result: Any, _technical: Any) -> Any:
        raise VisualVerificationUnverifiedError("window_exhausted")

    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=refused,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
    assert result.status is PipelineStatus.NEEDS_REVIEW
    assert result.visual_report is None
    assert "window_exhausted" in result.reason_codes
    assert "visual_verification_missing" in result.reason_codes
    assert "visual_verifier_failed" not in result.reason_codes


def test_a_generic_verifier_error_is_still_a_failed_pipeline() -> None:
    from tests.unit.test_correction_pipeline import (
        NATIVE_ONLY_PRESERVATION,
        CorrectionPipeline,
        PipelineStatus,
        editor_result,
        pipeline_input,
        technical_report,
    )

    def broken(_request: Any, _result: Any, _technical: Any) -> Any:
        raise RuntimeError("provider text must not leak")

    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=broken,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())

    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes[0] == "visual_verifier_failed"


# --- composition without an evaluation fallback ----------------------------------------------


def test_the_composition_has_no_evaluation_fallback_for_a_window_that_does_not_grant(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.claude_runtime as runtime_module
    from image_correction.visual_composition import visual_pipeline_verifier_from_settings

    _, _, _, configured = window_controller(project_tmp, roles=["merged_vlm_primary"])
    monkeypatch.setattr(
        runtime_module,
        "claude_stage_client_from_settings",
        lambda _resolved: pytest.fail("an evaluation-purpose client must never be built"),
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            claude=configured,
            named_edit_verification=None,
            verification=SimpleNamespace(
                provider_id="claude",
                independence_scope="model",
                model_id=configured.model_id,
                protocol="observation_first_v1",
                timeout_seconds=30.0,
                max_response_bytes=1_048_576,
                max_prompt_bytes=1_048_576,
                max_images=8,
            ),
        ),
        project_paths=SimpleNamespace(root=project_tmp),
    )
    context = SimpleNamespace(original_prompt_sha256=ORIGINAL_SHA)
    with pytest.raises(ClaudeSetupError, match="does not grant"):
        visual_pipeline_verifier_from_settings(
            resolved,  # type: ignore[arg-type]
            context=context,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
            allow_cloud=True,
            escalation_job_id="job-1",
        )
    with pytest.raises(ValueError, match="needs the Claude profile and a job id"):
        visual_pipeline_verifier_from_settings(
            resolved,  # type: ignore[arg-type]
            context=context,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
            allow_cloud=True,
        )
    with pytest.raises(ValueError, match="forbids cloud"):
        visual_pipeline_verifier_from_settings(
            resolved,  # type: ignore[arg-type]
            context=context,  # type: ignore[arg-type]
            reviewed_plan=None,  # type: ignore[arg-type]
            authority=None,  # type: ignore[arg-type]
            allow_cloud=False,
            escalation_job_id="job-1",
        )


# --- compatibility with the Haiku arm (decision 412/525) ---------------------------------------

# Artifact-bound: normalized SHA-256 of the ledger stack at base 438fb443 and reviewed deltas.
# The edit-cycle regression checks preservation of preexisting rows.
BASE_LEDGER_STACK: Final = {
    # T-CONCEPT-QUAL fix round 1 (decision 564, reviews A and B): ``claude_call_ledger.py`` gained
    # the read-only ``escalation_role_reservations_under`` (one SELECT over a job-id prefix, so a
    # qualification run counts the calls its smoke already booked); 4193f6b5... is the sha before
    # it. No ledger table, row check or reservation rule changed.
    # Pin at 50e3a48c after decisions 658, 664/669 and 672. Byte history and row preservation:
    # tasks/archive/closed-20261231/R3_CI_PINS_WITNESS_TASK.md.
    # Re-pin at 9fed3f2f after decision 687 (318fd60b, the only commit on this file since 50e3a48c;
    # da3f37c9... is the sha before it): the append-only ceiling-raise chain. Witness, `git diff
    # 50e3a48c 9fed3f2f`: no existing table DDL, INSERT or UPDATE changed; the one new table
    # ``claude_ledger_ceiling_raises`` is created on the raise path only; the window identity hash
    # of a profile without a raise equals the old formula (``claude_settings._WINDOW_HASH_EXCLUDED``
    # is the old exclusion set plus ``role_ceiling_raise``). Row preservation: the table-row
    # tests below and ``test_claude_window_ceiling_raise.py``.
    # Decisions 755/760 add named-window reads. Decision 787 adds a read-only capacity preview.
    # Decision 798 binds named edit receipts to reserved slots and counts resumed attempts.
    # V2-2 adds read-only window capacity and named rewrite demand checks (AUD-025/027).
    # The ordinary receipt and table-row assertions below still cover the pre-existing ledger.
    # ci16c adds the approved Claude OCR purpose and role under the shared USD owner.
    # Old rows remain readable and keep their evaluation or escalation quotas. The row
    # compatibility test below and the OCR configured-role test exercise both behaviors.
    # Decisions 869/870 add the run-439 standalone binding on each admission and reservation.
    # Decision 958 adds the named edit "audit" role for FLUX receipts while keeping existing
    # tables and row rules unchanged.
    # Decision 1011 (T4) removes the decision-236 failure-window routing code (93 lines deleted,
    # none added); f2918eab... is the sha before it. No table or reservation rule changed.
    # Decisions 1087/1088 add the window share: two additive tables written only by a profile that
    # declares ``window_share``, its cap on the three reserve paths and read-only status fields.
    # 75f660b5... is the sha before it. Without a share no table or reservation rule changed.
    # Decision 1214 (T64 slice A) lets a caller's deadline refuse the dispatch mark under the lock
    # and lets the SOURCE count owner release a mark it never sent; 52bf0095... is the sha before
    # it. A call that is not late writes the same rows, and no table or reservation rule changed.
    # Decisions 1215/1221 (T64 slice E) add the read-only ``escalation_pictures_held`` (one SELECT
    # over settled rows); d59cba58... is the sha before it. Nothing else in the file changed.
    # Decision 1214 (T64 slice B) adds the read-only ``edit_judge_calls`` and lets the owners of the
    # two edit planning roles release a mark they never sent, as the SOURCE count owner does;
    # 82491d97... is the sha before it. No table or reservation rule changed.
    # T64 slice C replaces that role list: the reservation owner releases an unsent handoff for any
    # role. dc69ffb6... is the sha before it. No table or reservation rule changed.
    "src/image_correction/claude_call_ledger.py": (
        "0a93391fb1b54888ee2dead58b1c40fb950bc224b8b775926c0d1568193d3893"
    ),
    "src/image_correction/arm_window_store.py": (
        "460ef741404625f7aabf298179dabc0a965a396b08b370544a389ef1c0643be0"
    ),
    # Decisions 755/760 extend the manifest for the new named rewrite routes.
    # Decisions 869/870 add the standalone-window binding to the manifest.
    # Decisions 896c/899 (afef2b53) add optional concept_select_max_calls_per_job and
    # concept_select_model_id to named_primary_manifest_limits (+5/-1 lines); ArmJobManifest,
    # parse_arm_job_manifest, load_arm_job_manifest and pre-Route-A limits remain unchanged.
    # Decision 1087 adds ``admit_primary_job`` (additions only); 6dab1f8e... is the sha before it.
    "src/image_correction/claude_arm_manifest.py": (
        "dc27d4060a5aebe7fd694bddabbecf6ab3e2c6adc59ae388bf8a71727b1bf0be"
    ),
    # T-VLM-GAPS-1A fix round 1 (decision 457, review A-F5): CALL_LIMIT_KEYS gained the two
    # ``gemini_max_calls_per_job`` / ``judge_max_calls_per_job`` entries (the only difference);
    # b5cc9c75... is the sha before them. No ledger table or reservation rule changed.
    # T-VLM-GAPS-1B (decision 555): ``concept_max_calls_per_job`` is the one new entry;
    # 63dd41c7... is the sha before it. No ledger table or reservation rule changed.
    # Decision 664 adds the named escalation role-limit mapping key.
    "src/image_correction/call_limits.py": (
        "bbed149a975c32500bd2a066762ad9aebf47df6f8bc6f4af9d4243524b877d8d"
    ),
}
LEDGER_TABLES: Final = (
    "claude_call_reservations",
    "claude_arm_calls",
    "claude_arm_windows",
    "claude_arm_window_limits",
    "claude_call_limits",
)


@pytest.mark.parametrize("path", sorted(BASE_LEDGER_STACK))
def test_the_ledger_code_is_the_base_code_byte_for_byte(path: str) -> None:
    data = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == BASE_LEDGER_STACK[path]


def table_rows(store: ClaudeCallLedger) -> dict[str, list[tuple[Any, ...]]]:
    with closing(sqlite3.connect(store._path)) as connection:
        present = {
            item[0]
            for item in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert set(LEDGER_TABLES) <= present
        return {
            name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
            for name in LEDGER_TABLES
        }


def book_planner_call(store: ClaudeCallLedger, controller: Any, job: str, index: int) -> None:
    call_id = f"claude-primary-merged:{job}:{index}"
    slot = store.reserve_escalation(
        call_id,
        hashlib.sha256(call_id.encode()).hexdigest(),
        PLANNER,
        job,
        controller.client.settings.escalation.budget,
        USD_CALL,
        arm=controller.arm_admission(),
    )
    store.dispatch(slot)
    store.settle(slot, "succeeded", {"escalation_trigger": TRIGGER})


@pytest.mark.asyncio
async def test_a_plan_edit_verify_cycle_extends_an_old_ledger_without_touching_its_rows(
    project_tmp: Path,
) -> None:
    controller, store, _, _ = window_controller(
        project_tmp, claude_reply(request_of("old-job")), claude_reply(request_of("new-job"))
    )
    # Seed the ledger with one planner call and one verification of an earlier job.
    book_planner_call(store, controller, "old-job", 0)
    assert not isinstance(await verify_once(project_tmp, controller, "old-job"), Exception)
    witness = sorted(store._path.parent.glob("*.witness"))
    assert len(witness) == 1
    old_tables = table_rows(store)
    old_witness = json.loads(witness[0].read_text(encoding="utf-8"))
    assert old_witness["admitted"] == 2

    # The edit cycle: the planning call, then the verification of the edit job, one window.
    book_planner_call(store, controller, "new-job", 0)
    assert not isinstance(await verify_once(project_tmp, controller, "new-job"), Exception)

    new_tables = table_rows(store)
    for name in LEDGER_TABLES:
        assert new_tables[name][: len(old_tables[name])] == old_tables[name], name
    added = new_tables["claude_call_reservations"][len(old_tables["claude_call_reservations"]) :]
    assert [item[2] for item in added] == [PLANNER, VERIFIER]
    assert purposes(store) == ["escalation"] * 4
    assert rows(store)[-2:] == [
        (PLANNER, "succeeded", "new-job", "525"),
        (VERIFIER, "succeeded", "new-job", "525"),
    ]
    new_witness = json.loads(witness[0].read_text(encoding="utf-8"))
    assert {key: value for key, value in new_witness.items() if key != "admitted"} == {
        key: value for key, value in old_witness.items() if key != "admitted"
    }
    assert new_witness["admitted"] == 4
    status = store.arm_window_status("525")
    assert status is not None and status.used == 4


# --- round 2: only a ceiling that admitted nothing is "unverified" (review F2) ------------------


def _binding(controller: Any) -> ClaudeVisualEscalationBinding:
    return ClaudeVisualEscalationBinding(
        controller, "job-1", TRIGGER, VERIFIER, window_refusal_is_unverified=True
    )


def _refusing_controller(error: Exception) -> Any:
    async def complete(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    return SimpleNamespace(complete=complete)


def _bare_transport() -> ClaudeVisualVerifierTransport:
    return ClaudeVisualVerifierTransport(None, None, allow_cloud=True)  # type: ignore[arg-type]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ClaudeBudgetExhaustedError(), ClaudeArmWindowExhaustedError()])
async def test_a_budget_ceiling_is_the_window_refusal_under_the_flag(error: Exception) -> None:
    binding = _binding(_refusing_controller(error))
    with pytest.raises(ClaudeWindowRefusedError) as caught:
        transport = _bare_transport()
        await transport._complete_escalated(SimpleNamespace(), binding)  # type: ignore[arg-type]
    assert caught.value.code == "window_exhausted" and caught.value.__cause__ is None


@pytest.mark.asyncio
async def test_any_other_ledger_error_keeps_its_failure_under_the_flag() -> None:
    # A settlement failure after a send, or tamper, is not "nothing was sent": it stays a failure.
    error = ClaudeLedgerError()
    binding = _binding(_refusing_controller(error))
    with pytest.raises(ClaudeLedgerError) as caught:
        transport = _bare_transport()
        await transport._complete_escalated(SimpleNamespace(), binding)  # type: ignore[arg-type]
    assert caught.value is error and not isinstance(caught.value, ClaudeBudgetExhaustedError)


@pytest.mark.asyncio
async def test_without_the_flag_a_ceiling_keeps_its_own_error() -> None:
    binding = ClaudeVisualEscalationBinding(
        _refusing_controller(ClaudeBudgetExhaustedError()), "job-1", TRIGGER, VERIFIER
    )
    with pytest.raises(ClaudeBudgetExhaustedError):
        transport = _bare_transport()
        await transport._complete_escalated(SimpleNamespace(), binding)  # type: ignore[arg-type]


# --- round 2: one settings builder for both Claude verifier routes (review F3) ------------------


def _claude_runtime(*, role_enabled: bool) -> Any:
    return SimpleNamespace(
        verification=SimpleNamespace(
            provider_id="claude",
            independence_scope="trust_all",
            model_id="claude-haiku-5-5",
            protocol="observation_first_v1",
            timeout_seconds=120.0,
            max_response_bytes=2_000_000,
            max_prompt_bytes=300_000,
            max_images=7,
            transport_error_retries=3,
            # b1fix B: the required ``verification.output_failure_capture`` block, committed off
            # (an off capture is read for ``enabled`` only).
            output_failure_capture=SimpleNamespace(enabled=False),
        ),
        generation_pipeline=None,
        claude=SimpleNamespace(
            enabled=True,
            roles=SimpleNamespace(verification=SimpleNamespace(enabled=role_enabled)),
            max_response_bytes=2_000_000,
            max_prompt_bytes=300_000,
            max_images=7,
        ),
    )


def test_the_arm_and_role_routes_build_identical_verifier_settings_field_for_field() -> None:
    role = visual_verifier_settings_from_runtime(_claude_runtime(role_enabled=True))
    arm = visual_verifier_settings_from_runtime(
        _claude_runtime(role_enabled=False), arm_window=True
    )
    assert arm == role
    # Every declared field is carried, none left to a source default (a new field fails here).
    assert set(arm.model_fields_set) == set(VisualVerifierSettings.model_fields)
    assert arm.max_images == 7 and arm.max_response_bytes == 2_000_000
    assert arm.transport_error_retries == 3


def test_the_settings_builder_still_refuses_a_profile_without_the_role_or_the_window() -> None:
    with pytest.raises(ValueError, match="not enabled"):
        visual_verifier_settings_from_runtime(_claude_runtime(role_enabled=False))
    off = _claude_runtime(role_enabled=True)
    off.claude.enabled = False
    with pytest.raises(ValueError, match="not enabled"):
        visual_verifier_settings_from_runtime(off, arm_window=True)
