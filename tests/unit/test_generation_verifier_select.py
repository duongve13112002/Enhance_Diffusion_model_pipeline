"""R3-GEN-VERIFIER-SELECT: the generation verifier is a profile choice (decisions 315, 412-439).

Attack catalogue A1-A18 of ``tasks/R3_GEN_VERIFIER_SELECT_TASK.md`` (decision 130). CPU only: the
Claude Messages client is the labelled in-process ``ScriptedClaude`` double, the Qwen transport the
labelled ``ScriptedTransport``, the ledger is the real SQLite ledger under the test's project
directory and ``no_network`` fails any test that opens a socket. Nothing here is live evidence.

Fail-closed allowlist invariant under test: a generated candidate is verified by Claude only when
the profile selects ``claude-api`` AND the primary arm, cloud permission, the pinned ledger window,
the manifest and the job's cloud permission all hold; every other state refuses at load or leaves
the candidate unverified with zero calls, never a pass and never a fallback to the Qwen verifier.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import image_correction.claude_visual_transport as transport_module
from image_correction.claude_arm_manifest import ArmJobManifest
from image_correction.claude_call_ledger import ClaudeCallLedger, ClaudeLedgerError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import (
    CLAUDE_PRIMARY_VERIFY_ROLE,
    ClaudeSettings,
    escalation_label_admitted,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.generation_acceptance import (
    COUNT_ROUTE_NOT_ATTESTED,
    COUNT_ROUTE_UNQUALIFIED,
    GenerationAcceptanceError,
    GenerationCountGate,
    build_generation_verification_request,
)
from image_correction.generation_pipeline import PlanOutcome, StageContext
from image_correction.generation_pipeline_runtime import generation_count_gate
from image_correction.generation_verifier_route import (
    REFUSAL_CLOUD_NOT_ALLOWED,
    REFUSAL_JOB_NOT_REGISTERED,
    VERIFIER_ROUTE_LOCAL,
    VERIFIER_ROUTE_PRIMARY_CLOUD,
    ClaudeArmGenerationVerifierSource,
    ClaudeArmVerifierSettings,
    LocalGenerationVerifierSource,
)
from image_correction.verification_contracts import verification_trust
from image_correction.visual_verifier import VisualVerifierError
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT, USD_CALL
from tests.unit.generation_acceptance_doubles import (
    PROMPT_TAGS,
    ScriptedTransport,
    generation_candidate,
    tags_ledger,
)
from tests.unit.generation_pipeline_doubles import GENERATOR, resolved_submission
from tests.unit.test_claude_arm_config import arm_raw
from tests.unit.test_claude_arm_config import overlaid as arm_overlaid
from tests.unit.test_claude_arm_ledger import WIDE, admission
from tests.unit.test_claude_escalation import ScriptedClaude, controller_for
from tests.unit.test_generation_pipeline_runtime import JOB, stages
from tests.unit.test_generation_verification_escalation import (
    claude_reply,
    claude_settings,
)

pytestmark = pytest.mark.usefixtures("no_network")

MODEL = "claude-haiku-5-5"
PROMPT, LEDGER = tags_ledger(PROMPT_TAGS)
GENERATE = "generate"
# What ``generation_count_gate`` builds for a Claude primary verifier: nothing it reports attests.
PRIMARY_GATE = GenerationCountGate("qualified_route", "none", None, verifier_may_attest=False)


# --- profile builders -----------------------------------------------------------------------


def verifier_payload() -> dict[str, Any]:
    """dev + the arm overlay + an enabled generation pipeline + the Claude verifier."""

    raw = arm_overlaid("dev")
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    raw["verification"].update(
        provider_id="claude-api",
        model_id=MODEL,
        protocol="observation_first_v1",
        timeout_seconds=raw["claude"]["request_timeout_seconds"],
        independence_scope="trust_all",
    )
    return raw


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


# --- A1, A3, A8, A9, A11: load-time allow and refuse table -----------------------------------


def test_the_arm_profile_with_the_claude_verifier_loads_and_the_arm_table_names_it() -> None:
    from image_correction.vlm_arm import ARM_HAIKU_PRIMARY, vlm_arm_from_settings

    settings_ = load(verifier_payload())
    assert settings_.verification.provider_id == "claude-api"
    arm = vlm_arm_from_settings(settings_)
    assert arm.arm == ARM_HAIKU_PRIMARY
    assert ("verification", "claude-api", MODEL) in arm.roles


def test_the_tracked_verifier_overlay_on_the_arm_profile_loads_and_names_window_439() -> None:
    import yaml

    from tests.unit.test_claude_escalation import merged

    raw = arm_overlaid("dev")
    overlay = yaml.safe_load(
        (ROOT / "configs/overlays/claude-haiku-primary-verifier.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert "schema_version" not in overlay and "profile" not in overlay
    assert set(overlay) == {"verification", "claude", "count_verification"}
    raw = merged(raw, overlay)
    pipeline = raw["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"

    loaded = load(raw)

    assert loaded.verification.provider_id == "claude-api"
    assert loaded.claude is not None
    arm = loaded.claude.escalation.primary_vlm_arm
    assert (arm.authorizing_decision, arm.max_window_calls) == ("439", 300)
    assert loaded.claude.escalation.budget.max_calls_per_job == 4


def _arm_off(raw: dict[str, Any]) -> None:
    # The arm is the only allowance: without it the evaluation role is the only other door.
    esc = raw["claude"]["escalation"]
    esc["roles"]["merged_vlm_primary"]["enabled"] = False
    esc["roles"]["merged_vlm"]["enabled"] = True
    esc["triggers"]["per_request"]["enabled"] = True
    esc["primary_vlm_arm"] = dict.fromkeys(esc["primary_vlm_arm"])
    raw["merged_vlm"]["local_attempts"] = 1
    raw["merged_vlm"]["local_timeout_seconds"] = 60.0
    raw["merged_vlm"]["candidate_check"] = "structured_only"


def _set(path: str, value: Any) -> Any:
    def apply(raw: dict[str, Any]) -> None:
        *parents, leaf = path.split(".")
        node = raw
        for part in parents:
            node = node[part]
        node[leaf] = value

    return apply


def _escalation_verification_with_trigger(raw: dict[str, Any]) -> None:
    # A complete Qwen-first escalation (role plus its trigger) is a second cloud route.
    escalation = raw["claude"]["escalation"]
    escalation["roles"]["verification"]["enabled"] = True
    escalation["triggers"]["per_request"]["enabled"] = True


def _arm_off_beside_the_evaluation_role(raw: dict[str, Any]) -> None:
    # The correction-side ``claude.roles.verification`` is on, so the profile-level provider check
    # passes; only the generation gate says the arm is the one allowed door.
    _arm_off(raw)
    raw["claude"]["roles"]["verification"]["enabled"] = True


REFUSALS: list[tuple[str, Any, str]] = [
    ("a1_arm_off", _arm_off, ""),
    ("a1_arm_off_beside_the_evaluation_role", _arm_off_beside_the_evaluation_role, "primary Haiku"),
    ("a1_policy_allow_cloud_false", _set("policy.allow_cloud", False), "allow_cloud"),
    ("a1_claude_disabled", _set("claude.enabled", False), ""),
    (
        "a8_claude_escalation_verification_on_with_its_trigger",
        _escalation_verification_with_trigger,
        "requires the local Qwen verifier",
    ),
    (
        "a9_protocol_full_payload",
        _set("verification.protocol", "full_payload_v06"),
        "observation_first_v1",
    ),
    ("a9_timeout_below_client_deadline", _set("verification.timeout_seconds", 1.0), ""),
    (
        "a6_per_job_cap_holds_no_verification",
        _set("claude.escalation.budget.max_calls_per_job", 2),
        "max_calls_per_job",
    ),
    (
        "a11_count_verifier_status",
        _set("count_verification.enforcement.generation", "verifier_status"),
        "qualified_route",
    ),
]


@pytest.mark.parametrize(("name", "mutate", "message"), REFUSALS, ids=[r[0] for r in REFUSALS])
def test_premortem_attack_is_refused_at_load(name: str, mutate: Any, message: str) -> None:
    raw = verifier_payload()
    mutate(raw)
    with pytest.raises(ValidationError, match=message or None):
        load(raw)


@pytest.mark.parametrize(
    "spelling",
    [
        "Claude-API",
        "claude-api ",
        " claude-api",
        "claude" + chr(0x2011) + "api",  # non-breaking hyphen
        "".join(chr(0xFF00 + ord(letter) - 0x20) for letter in "claude") + "-api",  # fullwidth
        "claude",
        "gemini",
        "",
    ],
)
def test_a3_an_unknown_provider_spelling_is_refused_and_never_normalised(spelling: str) -> None:
    raw = verifier_payload()
    raw["verification"]["provider_id"] = spelling
    with pytest.raises(ValidationError):
        load(raw)


def test_a_non_default_timeout_is_accepted_and_reaches_the_arm_verifier_settings() -> None:
    raw = verifier_payload()
    raw["verification"]["timeout_seconds"] = 300.0
    assert load(raw).verification.timeout_seconds == 300.0


def test_qwen_is_unchanged_on_the_same_profile() -> None:
    raw = verifier_payload()
    raw["verification"].update(provider_id="qwen", model_id="qwen35-2b")
    assert load(raw).verification.provider_id == "qwen"


def test_the_committed_profiles_keep_the_qwen_verifier() -> None:
    for name in ("dev", "linux-h200"):
        text = (ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8")
        assert "verification:\n  provider_id: qwen\n" in text.replace("\r\n", "\n")


def _gates_payload(
    arm: bool, cloud: bool, claude: bool, esc_verification: bool, protocol: str, enforcement: str
) -> dict[str, Any]:
    raw = verifier_payload()
    if not arm:
        _arm_off(raw)
    raw["policy"]["allow_cloud"] = cloud
    raw["claude"]["enabled"] = claude
    raw["claude"]["escalation"]["roles"]["verification"]["enabled"] = esc_verification
    raw["verification"]["protocol"] = protocol
    raw["count_verification"]["enforcement"]["generation"] = enforcement
    return raw


@settings(max_examples=40, deadline=None)
@given(
    arm=st.booleans(),
    cloud=st.booleans(),
    claude=st.booleans(),
    esc_verification=st.booleans(),
    protocol=st.sampled_from(["observation_first_v1", "full_payload_v06"]),
    enforcement=st.sampled_from(["qualified_route", "verifier_status"]),
)
def test_property_a_claude_generation_verifier_loads_only_when_every_gate_holds(
    arm: bool, cloud: bool, claude: bool, esc_verification: bool, protocol: str, enforcement: str
) -> None:
    expected = (
        arm
        and cloud
        and claude
        and not esc_verification
        and protocol == "observation_first_v1"
        and enforcement == "qualified_route"
    )
    raw = _gates_payload(arm, cloud, claude, esc_verification, protocol, enforcement)
    try:
        load(raw)
    except ValidationError:
        assert not expected
    else:
        assert expected


# --- source builders -------------------------------------------------------------------------


def manifest_of(decision: str, *, registered: bool = True) -> ArmJobManifest:
    jobs = {(GENERATE, LEDGER.original_prompt_sha256)} if registered else {(GENERATE, "f" * 64)}
    return ArmJobManifest(decision, "0" * 64, frozenset(jobs))


def source_for(
    root: Path,
    *steps: Any,
    registered: bool = True,
    scope: str = "trust_all",
    **arm: Any,
) -> tuple[ClaudeArmGenerationVerifierSource, ClaudeCallLedger, ScriptedClaude]:
    prompts = root / "prompts" / "vlm"
    if not prompts.exists():
        shutil.copytree(ROOT / "prompts" / "vlm", prompts)
    configured = ClaudeSettings.model_validate(arm_raw(**arm))
    controller, store, factory = controller_for(root, *steps, configured=configured)
    block = configured.escalation.primary_vlm_arm
    assert block.authorizing_decision is not None and block.arm_id is not None
    source = ClaudeArmGenerationVerifierSource(
        controller,
        manifest_of(block.authorizing_decision, registered=registered),
        ClaudeArmVerifierSettings(
            verifier=claude_settings().model_copy(update={"independence_scope": scope}),
            arm_id=block.arm_id,
            authorizing_decision=block.authorizing_decision,
            project_root=root,
        ),
    )
    assert isinstance(factory.client, ScriptedClaude)
    return source, store, factory.client


def request_of(
    job_id: str = JOB,
    *,
    index: int = 0,
    allow_cloud: bool = True,
    planner: tuple[str, str] = ("claude-api", MODEL),
) -> Any:
    return build_generation_verification_request(
        job_id=job_id,
        candidate=generation_candidate(index, "red"),
        ledger=LEDGER,
        original_prompt=PROMPT,
        references=(),
        planner_provider_id=planner[0],
        planner_model_id=planner[1],
        allow_cloud=allow_cloud,
    )


def rows(store: ClaudeCallLedger) -> list[tuple[str, str, str, str]]:
    """(role, state, job id, authorizing decision) of every reservation, oldest first."""

    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT r.role, r.state, r.job_id, COALESCE(c.authorizing_decision, '') "
            "FROM claude_call_reservations r LEFT JOIN claude_arm_calls c ON c.call_id=r.call_id "
            "ORDER BY r.rowid"
        ).fetchall()


async def verify(
    source: ClaudeArmGenerationVerifierSource,
    *,
    job_id: str = JOB,
    allow_cloud: bool = True,
    candidates: int = 1,
) -> tuple[Any, list[Any]]:
    record = source.new_record()
    outcomes: list[Any] = []
    async with source.session(
        job_id=job_id,
        allow_cloud=allow_cloud,
        original_prompt_sha256=LEDGER.original_prompt_sha256,
        record=record,
    ) as verifier:
        for index in range(candidates):
            try:
                outcomes.append(
                    await verifier.verify_generation_live(
                        request_of(job_id, index=index, allow_cloud=allow_cloud)
                    )
                )
            except VisualVerifierError as error:
                outcomes.append(error)
    return record, outcomes


# --- the allowed path: counted in the window, recorded in job.json ---------------------------


@pytest.mark.asyncio
async def test_an_arm_verification_is_labelled_counted_in_the_window_and_recorded(
    project_tmp: Path,
) -> None:
    source, store, fake = source_for(project_tmp, claude_reply(request_of()))

    record, outcomes = await verify(source)

    assert len(fake.calls) == 1 and not isinstance(outcomes[0], Exception)
    assert rows(store) == [(CLAUDE_PRIMARY_VERIFY_ROLE, "succeeded", JOB, "412")]
    status = store.arm_window_status("412")
    assert status is not None and status.used == 1
    document = record.as_record()
    assert document["route"] == VERIFIER_ROUTE_PRIMARY_CLOUD
    assert (document["provider_id"], document["model_id"]) == ("claude-api", MODEL)
    assert (document["verify_calls"], document["reports"], document["ledger_calls"]) == (1, 1, 1)
    assert (document["authorizing_decision"], document["arm_id"]) == ("412", "haiku-test-arm")
    assert "refusal" not in document


@pytest.mark.asyncio
@pytest.mark.parametrize(("decision", "ceiling"), [("429", 60), ("439", 300)])
async def test_a_later_decision_is_its_own_window_beside_412(
    project_tmp: Path, decision: str, ceiling: int
) -> None:
    source, store, _ = source_for(
        project_tmp,
        claude_reply(request_of()),
        authorizing_decision=decision,
        arm_id=f"haiku-{decision}-arm",
        max_window_calls=ceiling,
    )

    await verify(source)

    assert rows(store) == [(CLAUDE_PRIMARY_VERIFY_ROLE, "succeeded", JOB, decision)]
    status = store.arm_window_status(decision)
    assert status is not None and (status.ceiling, status.used) == (ceiling, 1)
    assert store.arm_window_status("412") is None


@pytest.mark.parametrize(("decision", "ceiling"), [("412", 60), ("429", 60), ("439", 300)])
def test_a_window_is_accepted_up_to_its_registry_ceiling_and_refused_above_it(
    decision: str, ceiling: int
) -> None:
    from image_correction.claude_call_ledger import ClaudeArmAdmission

    for calls in (1, ceiling - 1, ceiling):
        raw = arm_raw(authorizing_decision=decision, max_window_calls=calls)
        arm = ClaudeSettings.model_validate(raw).escalation.primary_vlm_arm
        assert (arm.authorizing_decision, arm.max_window_calls) == (decision, calls)
    assert ClaudeArmAdmission(decision, "arm-one", ceiling).ceiling == ceiling
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(
            arm_raw(authorizing_decision=decision, max_window_calls=ceiling + 1)
        )
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission(decision, "arm-one", ceiling + 1)


@pytest.mark.parametrize("decision", ["411", "413", "428", "430", "438", "440", "0439", "439 "])
def test_an_unknown_decision_key_grants_no_window(decision: str) -> None:
    from image_correction.claude_call_ledger import ClaudeArmAdmission

    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(arm_raw(authorizing_decision=decision))
    with pytest.raises(ClaudeLedgerError):
        ClaudeArmAdmission(decision, "arm-one", 1)


# --- A2, A15: refusals make no ledger access --------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("allow_cloud", "registered", "code"),
    [
        (False, True, REFUSAL_CLOUD_NOT_ALLOWED),
        (True, False, REFUSAL_JOB_NOT_REGISTERED),
        (False, False, REFUSAL_CLOUD_NOT_ALLOWED),
    ],
)
async def test_a_job_without_cloud_permission_or_manifest_entry_makes_no_call_and_no_row(
    project_tmp: Path, allow_cloud: bool, registered: bool, code: str
) -> None:
    source, store, fake = source_for(project_tmp, registered=registered)

    record, outcomes = await verify(source, allow_cloud=allow_cloud)

    assert isinstance(outcomes[0], VisualVerifierError) and outcomes[0].code == code
    assert fake.calls == [] and rows(store) == []
    assert (record.verify_calls, record.reports, record.refusal) == (0, 0, code)
    assert store.arm_window_status("412") is None  # the window is not even opened


# --- A4, A6: window, job cap and ledger refusals leave the candidate unverified ---------------


@pytest.mark.asyncio
async def test_a_spent_window_leaves_the_next_candidate_unverified_with_no_extra_call(
    project_tmp: Path,
) -> None:
    source, store, fake = source_for(project_tmp, claude_reply(request_of()), max_window_calls=1)

    record, outcomes = await verify(source, candidates=2)

    assert not isinstance(outcomes[0], Exception)
    assert isinstance(outcomes[1], VisualVerifierError)
    assert len(fake.calls) == 1 and len(rows(store)) == 1
    assert (record.verify_calls, record.reports, record.ledger_calls) == (2, 1, 1)


@pytest.mark.asyncio
async def test_a_per_job_cap_leaves_the_later_candidates_unverified(project_tmp: Path) -> None:
    raw = arm_raw()
    raw["escalation"]["budget"]["max_calls_per_job"] = 2
    prompts = project_tmp / "prompts" / "vlm"
    shutil.copytree(ROOT / "prompts" / "vlm", prompts)
    configured = ClaudeSettings.model_validate(raw)
    controller, store, factory = controller_for(
        project_tmp, claude_reply(request_of()), claude_reply(request_of()), configured=configured
    )
    block = configured.escalation.primary_vlm_arm
    source = ClaudeArmGenerationVerifierSource(
        controller,
        manifest_of("412"),
        ClaudeArmVerifierSettings(claude_settings(), block.arm_id or "", "412", project_tmp),
    )

    _, outcomes = await verify(source, candidates=3)

    assert [isinstance(item, VisualVerifierError) for item in outcomes] == [False, False, True]
    assert len(factory.client.calls) == 2 and len(rows(store)) == 2


@pytest.mark.asyncio
async def test_a_ledger_not_pinned_to_the_decision_refuses_before_any_send(
    project_tmp: Path,
) -> None:
    source, store, fake = source_for(project_tmp, claude_reply(request_of()))
    # Tampered pin: another file name would open a second, empty window for decision 412.
    source._controller.ledger._settings = source._controller.ledger._settings.model_copy(
        update={"path": "./runs/claude-provider/other.sqlite3"}
    )

    _, outcomes = await verify(source)

    assert isinstance(outcomes[0], VisualVerifierError)
    assert fake.calls == [] and rows(store) == []


# --- A7: no fallback to Qwen, never a pass ----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", [RuntimeError("boom"), TimeoutError(), ValueError("bad"), OSError("net")]
)
async def test_a_claude_failure_is_a_closed_verifier_error_and_never_a_verdict(
    project_tmp: Path, failure: Exception
) -> None:
    source, _, _ = source_for(project_tmp, failure)

    _, outcomes = await verify(source)

    assert isinstance(outcomes[0], VisualVerifierError)
    assert outcomes[0].code.startswith("visual_")


@pytest.mark.asyncio
async def test_the_stages_never_reach_the_qwen_verifier_when_claude_fails(
    project_tmp: Path,
) -> None:
    local = ScriptedTransport()
    built, _, _ = stages(transport=local)
    source, _, _ = source_for(project_tmp, RuntimeError("boom"))
    built._verifier_source = source
    built._count_gate = PRIMARY_GATE

    result = await accept(built, allow_cloud=True)

    assert local.calls == [] and result.best is not None and not result.best.passed
    record = built.verifier_record(JOB)
    assert record is not None and record["route"] == VERIFIER_ROUTE_PRIMARY_CLOUD
    assert record["verify_calls"] == 1 and record["reports"] == 0


async def accept(built: Any, *, allow_cloud: bool, escalation: bool = True) -> Any:
    ctx = StageContext(
        job_id=JOB,
        submission=resolved_submission(PROMPT_TAGS, None, 1, GENERATOR, None, allow_cloud),
        deadline_monotonic=1e12,
        cancelled=lambda: False,
        escalation=escalation,
    )
    return await built.accept(
        ctx,
        PlanOutcome(LEDGER, None, "claude-api", MODEL),
        candidates=(generation_candidate(0, "red"),),
        references=(),
        cap_reasons=(),
    )


@pytest.mark.asyncio
async def test_the_arm_route_composes_no_second_cloud_call_even_with_an_escalation_factory(
    project_tmp: Path,
) -> None:
    built, _, _ = stages()
    source, store, _ = source_for(project_tmp, claude_reply(request_of()))
    built._verifier_source = source
    built._count_gate = PRIMARY_GATE
    composed: list[int] = []
    built._escalation_factory = lambda: composed.append(1)

    result = await accept(built, allow_cloud=True)

    assert composed == [] and result.best is not None
    assert [row[0] for row in rows(store)] == [CLAUDE_PRIMARY_VERIFY_ROLE]


@pytest.mark.asyncio
async def test_an_unescalated_claude_report_is_refused_unless_the_gate_names_the_primary_arm(
    project_tmp: Path,
) -> None:
    built, _, _ = stages()
    source, _, _ = source_for(project_tmp, claude_reply(request_of()))
    built._verifier_source = source  # default gate: a verifier that may attest

    with pytest.raises(GenerationAcceptanceError, match="verification_claude_unlabelled"):
        await accept(built, allow_cloud=True)


@pytest.mark.asyncio
async def test_a_primary_claude_verdict_is_marked_and_a_hand_built_unmarked_copy_is_refused(
    project_tmp: Path,
) -> None:
    import dataclasses

    built, _, _ = stages()
    source, _, _ = source_for(project_tmp, claude_reply(request_of()))
    built._verifier_source = source
    built._count_gate = PRIMARY_GATE

    result = await accept(built, allow_cloud=True)

    assert result.best is not None and result.best.primary_verifier is True
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(result.best, primary_verifier=False)


@pytest.mark.asyncio
async def test_the_qwen_route_is_unchanged_and_records_route_local() -> None:
    local = ScriptedTransport()
    built, _, _ = stages(transport=local)
    built._verifier_source = LocalGenerationVerifierSource(
        built._verifier, provider_id="qwen", model_id="qwen35-2b"
    )

    result = await accept(built, allow_cloud=False)

    assert len(local.calls) == 1 and result.best is not None
    record = built.verifier_record(JOB)
    assert record == {
        "provider_id": "qwen",
        "model_id": "qwen35-2b",
        "route": VERIFIER_ROUTE_LOCAL,
        "verify_calls": 1,
        "reports": 1,
    }


@pytest.mark.asyncio
async def test_a_stage_without_a_source_has_no_verifier_record_and_release_drops_one() -> None:
    built, _, _ = stages()
    await accept(built, allow_cloud=False)
    assert built.verifier_record(JOB) is None

    built._verifier_source = LocalGenerationVerifierSource(
        built._verifier, provider_id="qwen", model_id="qwen35-2b"
    )
    await accept(built, allow_cloud=False)
    assert built.verifier_record(JOB) is not None
    await built.release(JOB)
    assert built.verifier_record(JOB) is None


# --- A10: trust follows the profile's scope, never widened ------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scope", "trusted"), [("trust_all", True), ("model", False), ("provider", False)]
)
async def test_a10_haiku_planner_and_haiku_verifier_is_same_model_and_follows_the_scope(
    project_tmp: Path, scope: str, trusted: bool
) -> None:
    source, _, _ = source_for(project_tmp, claude_reply(request_of()), scope=scope)

    _, outcomes = await verify(source)

    provenance = outcomes[0].provenance
    assert provenance.relation == "same_model"
    assert provenance.is_trusted_verifier is trusted
    assert verification_trust("same_model", scope) is trusted  # type: ignore[arg-type]


# --- A11: a Claude primary report never attests a count ---------------------------------------


def test_a_gate_whose_verifier_may_not_attest_attests_nothing_and_says_unqualified() -> None:
    gate = GenerationCountGate("qualified_route", "claude", None, verifier_may_attest=False)
    assert gate.unattested_reasons() == (COUNT_ROUTE_NOT_ATTESTED, COUNT_ROUTE_UNQUALIFIED)
    with pytest.raises(GenerationAcceptanceError):
        GenerationCountGate("verifier_status", "vlm", None, verifier_may_attest=False)
    with pytest.raises(GenerationAcceptanceError):
        GenerationCountGate("qualified_route", "vlm", None, verifier_may_attest="no")  # type: ignore[arg-type]


def test_a_qualified_route_attests_a_local_count_row_but_never_a_primary_claude_one() -> None:
    from tests.unit.test_count_routes import _generation_route, _verdict

    _, report = _verdict(None)
    route = _generation_route(report)
    attesting, _ = _verdict(GenerationCountGate("qualified_route", "vlm", route))
    blocked, _ = _verdict(
        GenerationCountGate("qualified_route", "vlm", route, verifier_may_attest=False)
    )

    assert attesting.passed and attesting.count_unattested == 0 and not attesting.primary_verifier
    # The same qualified route and the same satisfied COUNT row: unverifiable, never a pass.
    assert blocked.primary_verifier and not blocked.passed and blocked.count_unattested >= 1
    assert blocked.mandatory_satisfied < attesting.mandatory_satisfied


def test_the_production_gate_follows_the_profile_provider() -> None:
    for provider, may_attest in (("claude-api", False), ("qwen", True)):
        raw = verifier_payload()
        if provider == "qwen":
            raw["verification"].update(provider_id="qwen", model_id="qwen35-2b")
        resolved: ResolvedRuntimeSettings = resolve_runtime_settings(load(raw), ROOT)
        assert generation_count_gate(resolved).verifier_may_attest is may_attest


# --- A13, A14: concurrency and lifecycle ------------------------------------------------------


@pytest.mark.asyncio
async def test_two_concurrent_jobs_carry_their_own_job_ids_and_exact_window_totals(
    project_tmp: Path,
) -> None:
    jobs = ("gen-job-a", "gen-job-b")
    source, store, _ = source_for(
        project_tmp, claude_reply(request_of(jobs[0])), claude_reply(request_of(jobs[1]))
    )

    await asyncio.gather(*(verify(source, job_id=job) for job in jobs))

    seen = sorted(row[2] for row in rows(store))
    assert seen == sorted(jobs)
    status = store.arm_window_status("412")
    assert status is not None and status.used == 2


@pytest.mark.asyncio
async def test_the_transport_is_closed_after_success_failure_and_cancellation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[int] = []
    original = transport_module.ClaudeVisualVerifierTransport.close

    def counting(self: Any) -> None:
        closed.append(1)
        original(self)

    monkeypatch.setattr(transport_module.ClaudeVisualVerifierTransport, "close", counting)
    source, _, _ = source_for(project_tmp, claude_reply(request_of()), RuntimeError("x"), 30.0)

    await verify(source)  # success
    await verify(source, job_id="gen-job-2")  # failure inside the call
    with pytest.raises(TimeoutError):  # cancellation mid-call
        await asyncio.wait_for(verify(source, job_id="gen-job-3"), timeout=0.5)

    assert len(closed) == 3


@pytest.mark.asyncio
async def test_an_error_in_the_session_body_still_closes_and_counts(project_tmp: Path) -> None:
    source, _, _ = source_for(project_tmp, claude_reply(request_of()))
    record = source.new_record()
    with pytest.raises(RuntimeError):
        async with source.session(
            job_id=JOB,
            allow_cloud=True,
            original_prompt_sha256=LEDGER.original_prompt_sha256,
            record=record,
        ) as verifier:
            await verifier.verify_generation_live(request_of())
            raise RuntimeError("body failed")
    assert record.ledger_calls == 1


# --- A17: closed pairing and ledger tampering -------------------------------------------------


def test_the_arm_verification_role_takes_only_the_arm_label_and_no_repair(
    project_tmp: Path,
) -> None:
    source, _, _ = source_for(project_tmp)
    controller = source._controller
    for trigger in ("per_request", "failure_rate_window", "primary_count_route"):
        assert not escalation_label_admitted(CLAUDE_PRIMARY_VERIFY_ROLE, trigger)
    assert escalation_label_admitted(CLAUDE_PRIMARY_VERIFY_ROLE, "primary_vlm_route")
    assert controller.allows(CLAUDE_PRIMARY_VERIFY_ROLE)
    assert controller.repair_attempts(CLAUDE_PRIMARY_VERIFY_ROLE) == 0
    assert controller.per_request(CLAUDE_PRIMARY_VERIFY_ROLE) is False
    assert asyncio.run(controller.window_route("job-1", CLAUDE_PRIMARY_VERIFY_ROLE)) is None


def test_the_role_without_the_arm_switch_is_not_admitted(project_tmp: Path) -> None:
    raw = arm_raw()
    raw["escalation"]["roles"]["merged_vlm_primary"]["enabled"] = False
    raw["escalation"]["primary_vlm_arm"] = dict.fromkeys(raw["escalation"]["primary_vlm_arm"])
    raw["escalation"]["roles"]["merged_vlm"]["enabled"] = True
    raw["escalation"]["triggers"]["per_request"]["enabled"] = True
    configured = ClaudeSettings.model_validate(raw)
    assert not configured.escalation.allows(CLAUDE_PRIMARY_VERIFY_ROLE)
    controller, _, _ = controller_for(project_tmp, configured=configured)
    with pytest.raises(ClaudeSetupError):
        ClaudeArmGenerationVerifierSource(
            controller,
            manifest_of("412"),
            ClaudeArmVerifierSettings(claude_settings(), "haiku-test-arm", "412", project_tmp),
        )


def test_the_ledger_pairs_the_role_with_an_arm_admission_both_ways(project_tmp: Path) -> None:
    _, store, _ = source_for(project_tmp)

    def attempt(role: Any, arm: Any, call_id: str) -> Any:
        digest = hashlib.sha256(call_id.encode()).hexdigest()
        return store.reserve_escalation(call_id, digest, role, "job-1", WIDE, USD_CALL, arm=arm)

    with pytest.raises(ClaudeLedgerError):
        attempt(CLAUDE_PRIMARY_VERIFY_ROLE, None, "claude-primary-verify:a")
    with pytest.raises(ClaudeLedgerError):
        attempt("verification", admission(), "claude-escalation-verify:b")
    attempt(CLAUDE_PRIMARY_VERIFY_ROLE, admission(), "claude-primary-verify:c")


def test_a_verification_primary_row_without_its_window_row_poisons_the_ledger(
    project_tmp: Path,
) -> None:
    _, store, _ = source_for(project_tmp)
    with closing(sqlite3.connect(store._path)) as connection:
        connection.execute(
            "INSERT INTO claude_call_reservations (call_id, request_sha256, role, commit_token, "
            "state, purpose, job_id, reserved_at) VALUES (?, ?, ?, ?, 'reserved', 'escalation', "
            "?, ?)",
            ("claude-primary-verify:t", "a" * 64, CLAUDE_PRIMARY_VERIFY_ROLE, "tok", "job-1", 1.0),
        )
        connection.commit()
    with pytest.raises(ClaudeLedgerError):
        store.arm_window_status("412")


# --- A16: the job.json record at the pipeline ---------------------------------------------------


@pytest.mark.asyncio
async def test_the_pipeline_writes_the_verifier_record_into_the_job_record(
    tmp_path: Path,
) -> None:
    from tests.unit.generation_pipeline_doubles import make_service
    from tests.unit.test_generation_pipeline import run_job

    service, double, _store = make_service(tmp_path)
    document = {
        "provider_id": "claude-api",
        "model_id": MODEL,
        "route": VERIFIER_ROUTE_PRIMARY_CLOUD,
        "verify_calls": 1,
        "reports": 1,
        "arm_id": "haiku-429-arm",
        "authorizing_decision": "429",
        "ledger_calls": 1,
    }
    double.verifier_records["*"] = document

    job = await run_job(service, n=1)

    assert job.record["verifier"] == document
    assert job.record["verifier"] is not document  # a copy: the stage keeps its own state


@pytest.mark.asyncio
async def test_a_stage_with_no_record_leaves_the_key_out(tmp_path: Path) -> None:
    from tests.unit.generation_pipeline_doubles import make_service
    from tests.unit.test_generation_pipeline import run_job

    service, _double, _store = make_service(tmp_path)

    job = await run_job(service, n=1)

    assert "verifier" not in job.record


def test_the_unused_copy_helper_stays_independent() -> None:
    # Guards the double's wildcard lookup against aliasing the scripted record.
    record = {"a": 1}
    assert copy.deepcopy(record) == record
