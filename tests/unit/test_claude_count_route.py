"""R3-COUNT-ROUTES slice 2a: the primary Claude count route (R-256; decisions 316(3), 318(1),
321; pre-mortem Flaw 4).

Fail-closed allowlist invariants under test:
- a Claude count call is the ledger role ``count`` under the label ``primary_count_route`` and
  nothing else is (CR6), checked by the client, the controller and ``settle``;
- the count model is one of ``claude.approved_model_ids`` with a price row;
- a paid qualification batch runs only when the escalation budget admits all of it (rolling-day
  calls left, API-error stop, monthly USD guard at the summed worst case), checked before the
  first call; a refused call stops the run with no report;
- every ledger refusal (budget, reused call id) and every setup failure (credential, client)
  stops the run like a budget refusal, never a provider ``call_failed`` row; each run has its
  own ledger job ids (review F1).

CPU only: every Claude client is a labelled double (no HTTP connection, no credential read);
nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import yaml
from count_qualification_doubles import ScriptedVerifier, cups_case, write_case_images
from hypothesis import example, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    EscalationBatchCapacity,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeEscalationTicket
from image_correction.claude_count_route import (
    CLAUDE_COUNT_PROTOCOL,
    LEDGER_REFUSED,
    ClaudeCountBudgetRefusedError,
    ClaudeCountReader,
    ClaudeCountSetupRefusedError,
    claude_count_cap,
    claude_count_verifier_settings,
)
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_settings import (
    CLAUDE_COUNT_ROLE,
    CLAUDE_COUNT_TRIGGER,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_RUNTIME_REVISION,
    ClaudeEscalationBudget,
    ClaudeSettings,
    escalation_label_admitted,
)
from image_correction.config import RuntimeSettings
from image_correction.count_qualification import (
    CLAUDE_ROUTE_FIELDS,
    SET_SCHEMA_LABELLED,
    CountQualificationError,
    CountVerifierSet,
    claude_route_identity,
    reader_identity,
    route_identity,
    run_qualification,
    set_digest,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoadError
from image_correction.visual_composition import VisualEvidenceStore
from image_correction.visual_verifier import VisualVerificationRequest, VisualVerifierError
from image_correction.vlm_selection import identity_digest
from scripts import count_verifier_qualification as script
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.claude_fixtures import (
    ROOT,
    USD_CALL,
    DummySecretLoader,
    FakeClient,
    client,
    request,
    unrestricted_usd,
)
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes
from tests.unit.test_claude_escalation import Clock, escalation_raw, ledger_at

CLAUDE_PROFILE = "configs/evaluation/r3-gen-8gb.example.yaml"
REPORT = "runs/count/claude-report.json"
# Test-only thresholds of the tiny sets here (the profiles use decision 308b: 60 and 1).
LENIENT = {
    "min_cases": 1,
    "max_false_attestations": 0,
    "min_attested_positive_rate": 0.1,
    "confidence": 0.95,
    "report_path": None,
}
CLAUDE_COUNTER = {"model_id": "claude-haiku-5-5", "max_calls_per_job": 1, "timeout_seconds": 60.0}


def claude_document(count_set: CountVerifierSet, **budget: int) -> dict[str, Any]:
    """The 8 GB example profile with the claude count route on and its count role enabled.

    Test-only: the USD guard is unrestricted for the months the tests run in, so only the
    call caps bind unless a test sets the credit.
    """

    document = yaml.safe_load((ROOT / CLAUDE_PROFILE).read_text(encoding="utf-8"))
    block = document["count_verification"]
    block.update(
        route="claude",
        use="qualify_only",
        qualification={"set_sha256": set_digest(count_set), **LENIENT},
        claude=dict(CLAUDE_COUNTER),
    )
    block.pop("sam", None)
    block.pop("local_vlm", None)  # decision 659: a claude route makes no local call
    block["relative_count"] = {"method": "unverified"}
    document["verification"]["attesting_providers"] = ["local", "claude"]
    escalation = document["claude"]["escalation"]
    escalation["roles"]["count"]["enabled"] = True
    escalation["budget"].update(budget)
    escalation["budget"]["usd"] = unrestricted_usd(escalation["budget"]["usd"])
    return document


def registered(root: Path, cases: int) -> CountVerifierSet:
    documents = [cups_case(index) for index in range(cases)]
    write_case_images(root, documents)
    return CountVerifierSet.model_validate(
        {"schema_version": SET_SCHEMA_LABELLED, "set_id": "claude-set", "cases": documents}
    )


def runtime(document: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(document))


def reader_for(
    root: Path,
    settings: RuntimeSettings,
    fake: FakeClient | None = None,
    secret: DummySecretLoader | None = None,
) -> tuple[ClaudeCountReader, ClaudeCallLedger, FakeClient]:
    configured = settings.claude
    assert configured is not None
    fake = fake or FakeClient()
    stage, ledger, _factory = client(root, configured=configured, fake=fake, secret=secret)
    controller = ClaudeEscalationController(stage, ledger, allow_cloud=True)
    reader = ClaudeCountReader(
        controller,
        project_root=ROOT,
        settings=claude_count_verifier_settings(settings),
        evidence_store=VisualEvidenceStore(),
        job_id_of=lambda request: f"count-qual.{request.request_id}",
        max_calls_per_job=claude_count_cap(settings),
    )
    return reader, ledger, fake


def spend(
    ledger: ClaudeCallLedger, budget: ClaudeEscalationBudget, calls: int, *, state: str, tag: str
) -> None:
    """Fill the rolling window with ``calls`` settled escalation calls (one job each)."""

    for index in range(calls):
        call_id = f"earlier-{tag}-{index}"
        slot = ledger.reserve_escalation(
            call_id, f"{len(tag)}{index:063x}", "planner", f"job-{tag}-{index}", budget, USD_CALL
        )
        ledger.dispatch(slot)
        ledger.settle(slot, state, {"escalation_trigger": "per_request"})  # type: ignore[arg-type]


class StopBeforeCallsError(Exception):
    """Test-only: ends a run right after its preflight, so no reading is attempted."""


def capture_preflight(reader: ClaudeCountReader, seen: list[EscalationBatchCapacity]):
    def preflight(requests: tuple[VisualVerificationRequest, ...]) -> None:
        seen.append(reader.batch_capacity(requests))
        raise StopBeforeCallsError

    return preflight


# --- CR6: the count role and its label pair only with each other ------------------------------


@given(
    role=st.sampled_from([*CLAUDE_ESCALATION_CALL_ROLES, "audit", "Count", "count ", ""]),
    trigger=st.sampled_from([*CLAUDE_ESCALATION_TRIGGERS, "Primary_count_route", "", "none"]),
)
@example(role="sam_concept", trigger="named_sam_concept")
@example(role="count", trigger="named_sam_concept")
@example(role="planner", trigger="primary_vlm_route")
@example(role="planner", trigger="per_request")
@example(role="reader", trigger="primary_vlm_route")
@example(role="reader", trigger="per_request")
@example(role="count", trigger="primary_vlm_route")
@example(role="reader", trigger="primary_count_route")
@example(role="concept_select_primary", trigger="named_primary_route")
def test_the_label_pairing_admits_exactly_count_with_its_primary_route(
    role: str, trigger: str
) -> None:
    # Decision 130: the pairing as a property against an independent oracle.
    roles = {
        "planner",
        "reader",
        "prompt_enhancement",
        "verification",
        "count",
        "concept_card",
        "merged_vlm",
        "merged_vlm_primary",
        "verification_primary",
        "concept_select_primary",
        "reference_verify_primary",
        "model_memory_confirm",
        "sam_concept",
    }
    known = role in roles and trigger in {
        "per_request",
        "failure_rate_window",
        "primary_count_route",
        "primary_vlm_route",
    }
    # Decision 664 adds a named-window pairing alongside the primary and fallback labels.
    own = {
        "count": "primary_count_route",
        "reader": "primary_vlm_route",  # Decisions 869/870: standalone arm only.
        "merged_vlm_primary": "primary_vlm_route",
        "verification_primary": "primary_vlm_route",
        "concept_select_primary": "primary_vlm_route",
        "reference_verify_primary": "primary_vlm_route",
        "model_memory_confirm": "primary_vlm_route",  # T-E2f
        "sam_concept": "primary_vlm_route",  # T-VLM-GAPS-1B
    }
    # Decisions 755 and 896c/899 add the named primary label for the named primary roles; the
    # reference verifier and concept selector keep their arm label as well (the rewrite role
    # takes no other label).
    named_primary = trigger == "named_primary_route" and role in {
        "prompt_enhancement_primary",
        "reference_verify_primary",
        "concept_select_primary",
    }
    # The standalone planner also takes the existing fallback labels.
    standalone_planner = (role, trigger) == ("planner", "primary_vlm_route")
    expected = (
        (role, trigger) == ("sam_concept", "named_sam_concept")
        or named_primary
        or standalone_planner
        or (
            known
            and (
                trigger == own[role]
                if role in own
                else trigger in {"per_request", "failure_rate_window"}
            )
        )
    )
    assert escalation_label_admitted(role, trigger) is expected


def test_the_client_refuses_a_mispaired_label_before_any_reservation(project_tmp: Path) -> None:
    configured = ClaudeSettings.model_validate(escalation_raw(roles=("planner", "count")))
    fake = FakeClient()
    stage, ledger, factory = client(project_tmp, configured=configured, fake=fake)
    for role, trigger in (("count", "per_request"), ("planner", CLAUDE_COUNT_TRIGGER)):
        with pytest.raises(ClaudeSetupError, match="label does not admit"):
            asyncio.run(
                stage.complete(
                    request(role=role, call_id=f"mispaired-{role}"),
                    dict,
                    escalation=ClaudeEscalationTicket("job-1", trigger),  # type: ignore[arg-type]
                )
            )
    assert fake.calls == [] and factory.calls == []
    budget = configured.escalation.budget
    assert ledger.escalation_batch_capacity(budget, [USD_CALL]).day_calls_left == (
        budget.max_calls_per_day
    )


def test_the_controller_refuses_a_mispaired_label_and_never_falls_back_for_count(
    project_tmp: Path,
) -> None:
    configured = ClaudeSettings.model_validate(escalation_raw(roles=("planner", "count")))
    stage, ledger, _factory = client(project_tmp, configured=configured)
    controller = ClaudeEscalationController(stage, ledger, allow_cloud=True)
    with pytest.raises(ClaudeSetupError, match="label does not admit"):
        asyncio.run(
            controller.complete(
                request(role="count", call_id="count-under-fallback"),
                dict,
                job_id="job-1",
                trigger="per_request",
            )
        )
    # The count route is primary: neither decision-236 fallback trigger ever routes it.
    assert controller.allows(CLAUDE_COUNT_ROLE) and controller.per_request("planner")
    assert not controller.per_request(CLAUDE_COUNT_ROLE)
    assert asyncio.run(controller.window_route("job-1", "count")) is None


def test_settle_refuses_a_count_call_under_another_label(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    budget = ClaudeSettings.model_validate(escalation_raw()).escalation.budget
    for role, wrong, right in (
        ("count", "per_request", CLAUDE_COUNT_TRIGGER),
        ("planner", CLAUDE_COUNT_TRIGGER, "per_request"),
    ):
        slot = store.reserve_escalation(
            f"settle-{role}", f"{len(role):064x}", role, f"job-{role}", budget, USD_CALL
        )
        store.dispatch(slot)
        with pytest.raises(ClaudeLedgerError):
            store.settle(slot, "succeeded", {"escalation_trigger": wrong})
        store.settle(slot, "succeeded", {"escalation_trigger": right})


# --- settings: the count role, the approved model, trigger-free count escalation --------------


def test_a_count_only_escalation_needs_no_fallback_trigger() -> None:
    # The count route is the primary reading, so it needs no decision-236 trigger; any
    # fallback role still does.
    configured = ClaudeSettings.model_validate(
        escalation_raw(roles=("count",), per_request=False, window=False)
    )
    assert configured.escalation.allows("count")
    with pytest.raises(ValidationError, match="explicit trigger"):
        ClaudeSettings.model_validate(
            escalation_raw(roles=("count", "planner"), per_request=False, window=False)
        )


def test_the_count_model_must_be_the_approved_client_model(project_tmp: Path) -> None:
    count_set = registered(project_tmp, 1)
    document = claude_document(count_set)
    assert runtime(document).count_verification is not None
    document["count_verification"]["claude"]["model_id"] = "claude-sonnet-5-5"
    with pytest.raises(ValidationError, match=r"must be claude\.model_id"):
        runtime(document)


# --- route identity (decision 316(3)) ---------------------------------------------------------


def test_the_claude_route_identity_binds_model_protocol_label_and_client_fields(
    project_tmp: Path,
) -> None:
    settings = runtime(claude_document(registered(project_tmp, 1)))
    route = route_identity(settings)
    assert route["kind"] == "claude" and route == {"kind": "claude", "claude": route["claude"]}
    claude = route["claude"]
    assert claude == claude_route_identity(settings)
    assert (claude["provider_id"], claude["model_id"]) == ("claude", "claude-haiku-5-5")
    assert claude["protocol"] == CLAUDE_COUNT_PROTOCOL
    assert claude["label"] == {"role": CLAUDE_COUNT_ROLE, "trigger": CLAUDE_COUNT_TRIGGER}
    # The route protocol is the reader's (count_qualification cannot import the reader module).
    assert set(claude["client"]) == set(CLAUDE_ROUTE_FIELDS) | {"inference"}
    assert set(claude["prompts"]) == {"total", "relative"}
    assert reader_identity(route) == ("claude", "claude-haiku-5-5")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_output_tokens", 4096),
        ("inference_geo", "us"),
        ("max_images", 4),
    ],
)
def test_every_claude_route_field_changes_the_route_digest(
    project_tmp: Path, field: str, value: Any
) -> None:
    document = claude_document(registered(project_tmp, 1))
    before = identity_digest(route_identity(runtime(document)))
    document["claude"][field] = value
    assert identity_digest(route_identity(runtime(document))) != before


def test_role_response_format_override_for_count_changes_route_digest_only(
    project_tmp: Path,
) -> None:
    document = claude_document(registered(project_tmp, 1))
    before = identity_digest(route_identity(runtime(document)))
    document["claude"]["role_response_format_modes"] = {"reader": "prompt_only"}
    assert identity_digest(route_identity(runtime(document))) == before
    document["claude"]["role_response_format_modes"] = {"count": "prompt_only"}
    assert identity_digest(route_identity(runtime(document))) != before


@pytest.mark.parametrize(("row_field", "value"), [("thinking_mode", "disabled"), ("effort", "low")])
def test_the_count_roles_inference_row_changes_the_route_digest_and_no_other_row_does(
    project_tmp: Path, row_field: str, value: str
) -> None:
    # Decision 540: thinking and effort are per role; the count reading is the count row's.
    document = claude_document(registered(project_tmp, 1))
    before = identity_digest(route_identity(runtime(document)))
    table = document["claude"]["role_inference"]
    table["planner"][row_field] = value
    if row_field == "thinking_mode":
        table["planner"]["thinking_display"] = None
    assert identity_digest(route_identity(runtime(document))) == before
    table["count"][row_field] = value
    if row_field == "thinking_mode":
        table["count"]["thinking_display"] = None
    after = route_identity(runtime(document))
    assert after["claude"]["client"]["inference"][row_field] == value
    assert identity_digest(after) != before


@pytest.mark.parametrize(
    ("field", "value"), [("max_edge_px", 1000), ("max_transfer_bytes", 500_000)]
)
def test_the_image_transfer_bound_changes_the_claude_route_digest(
    project_tmp: Path, field: str, value: int
) -> None:
    # The transfer bound decides the resolution the counter reads, so a report qualified at one
    # bound must not carry over to another (decision 316(3)).
    document = claude_document(registered(project_tmp, 1))
    before = identity_digest(route_identity(runtime(document)))
    assert document["claude"]["image_transfer"][field] != value
    document["claude"]["image_transfer"][field] = value
    after = route_identity(runtime(document))
    assert after["claude"]["client"]["image_transfer"][field] == value
    assert identity_digest(after) != before


# --- pre-mortem Flaw 4: the whole batch is priced before the first call -----------------------


def run_budget(**caps: Any) -> ClaudeEscalationBudget:
    document = yaml.safe_load((ROOT / CLAUDE_PROFILE).read_text(encoding="utf-8"))
    raw = document["claude"]["escalation"]["budget"]
    raw.update(caps)
    raw["usd"] = unrestricted_usd(raw["usd"])
    return ClaudeEscalationBudget.model_validate(raw)


def test_a_190_call_batch_fits_a_270_day_cap_with_75_spent_and_is_refused_when_short(
    project_tmp: Path,
) -> None:
    # Decision 321: the run-only profile caps the day at 270 with 75 calls already in the
    # rolling window, so 195 are left for the 190 trials of one batch.
    clock = Clock()
    store = ledger_at(project_tmp, clock)
    budget = run_budget(max_calls_per_key_per_day=270, max_calls_per_day=270, max_api_errors=20)
    spend(store, budget, 75, state="succeeded", tag="a")
    capacity = store.escalation_batch_capacity(budget, [USD_CALL] * 190)
    assert (capacity.calls, capacity.day_calls_left, capacity.refusal) == (190, 195, None)
    assert capacity.as_record()["refusal"] is None
    # The boundary: a batch of exactly the calls left fits; one more does not.
    assert store.escalation_batch_capacity(budget, [USD_CALL] * 195).refusal is None
    assert store.escalation_batch_capacity(budget, [USD_CALL] * 196).refusal == "day_calls_short"
    spend(store, budget, 6, state="ambiguous", tag="bb")
    short = store.escalation_batch_capacity(budget, [USD_CALL] * 190)
    assert (short.day_calls_left, short.refusal) == (189, "day_calls_short")
    # Rows leave the rolling window after escalation_window_seconds.
    clock.now += 86_401
    assert store.escalation_batch_capacity(budget, [USD_CALL] * 190).day_calls_left == 270


def test_the_batch_is_refused_at_the_error_stop_and_at_the_summed_usd_worst_case(
    project_tmp: Path,
) -> None:
    store = ledger_at(project_tmp, Clock())
    budget = run_budget(max_calls_per_key_per_day=270, max_calls_per_day=270, max_api_errors=2)
    raw = budget.model_dump(mode="json")
    one = store.escalation_batch_capacity(budget, [USD_CALL]).usd_worst_case
    # Test-only credit: room for one call's worst case, not for 190 of them.
    raw["usd"]["monthly_credit_usd"] = dict.fromkeys(
        raw["usd"]["monthly_credit_usd"], float(2 * one)
    )
    tight = ClaudeEscalationBudget.model_validate(raw)
    assert store.escalation_batch_capacity(tight, [USD_CALL]).refusal is None
    priced = store.escalation_batch_capacity(tight, [USD_CALL] * 190)
    assert priced.usd_worst_case == 190 * one and priced.refusal not in {None, "day_calls_short"}
    spend(store, budget, 2, state="api_error", tag="a")
    stopped = store.escalation_batch_capacity(budget, [USD_CALL])
    assert stopped.api_error_stop and stopped.refusal == "api_error_stop"
    for bad in ([], [object()]):
        with pytest.raises(ClaudeLedgerError):
            store.escalation_batch_capacity(budget, bad)  # type: ignore[arg-type]


def test_the_reader_prices_each_trial_from_its_own_request_without_a_call(
    project_tmp: Path,
) -> None:
    count_set = registered(project_tmp, 2)
    settings = runtime(claude_document(count_set))
    reader, _ledger, fake = reader_for(project_tmp, settings)
    seen: list[EscalationBatchCapacity] = []
    with pytest.raises(StopBeforeCallsError):
        asyncio.run(
            run_qualification(
                settings,
                ProjectPaths(project_tmp),
                count_set,
                reader,
                concurrency=1,
                preflight=capture_preflight(reader, seen),
            )
        )
    (capacity,) = seen
    assert capacity.calls == len(count_set.trials()) == 10
    assert capacity.usd_worst_case > 0 and capacity.refusal is None
    assert fake.calls == []


def test_the_runner_refuses_a_short_budget_before_the_first_call(project_tmp: Path) -> None:
    count_set = registered(project_tmp, 38)
    assert len(count_set.trials()) == 190
    settings = runtime(
        claude_document(count_set, max_calls_per_key_per_day=270, max_calls_per_day=270)
    )
    reader, ledger, fake = reader_for(project_tmp, settings)
    assert settings.claude is not None
    budget = settings.claude.escalation.budget
    seen: list[EscalationBatchCapacity] = []
    spend(ledger, budget, 75, state="succeeded", tag="a")

    def run() -> None:
        asyncio.run(
            run_qualification(
                settings,
                ProjectPaths(project_tmp),
                count_set,
                reader,
                concurrency=1,
                preflight=capture_preflight(reader, seen),
            )
        )

    with pytest.raises(StopBeforeCallsError):
        run()
    assert (seen[-1].calls, seen[-1].day_calls_left, seen[-1].refusal) == (190, 195, None)
    spend(ledger, budget, 6, state="succeeded", tag="bb")
    with pytest.raises(StopBeforeCallsError):
        run()
    assert seen[-1].refusal == "day_calls_short"
    assert fake.calls == []


def test_a_refused_call_stops_the_run_with_no_report(project_tmp: Path) -> None:
    # The day share is spent: the first reservation is refused, the reader raises the budget
    # stop (never a reading), and the run ends without a report or any SDK call.
    count_set = registered(project_tmp, 1)
    settings = runtime(claude_document(count_set))
    reader, ledger, fake = reader_for(project_tmp, settings)
    assert settings.claude is not None
    budget = settings.claude.escalation.budget
    spend(ledger, budget, budget.max_calls_per_day, state="succeeded", tag="a")
    with pytest.raises(CountQualificationError, match="run stopped at a refused route call"):
        asyncio.run(
            run_qualification(settings, ProjectPaths(project_tmp), count_set, reader, concurrency=1)
        )
    assert fake.calls == []


def test_the_reader_raises_the_budget_stop_with_its_code(project_tmp: Path) -> None:
    count_set = registered(project_tmp, 1)
    settings = runtime(claude_document(count_set))
    reader, ledger, fake = reader_for(project_tmp, settings)
    assert settings.claude is not None
    budget = settings.claude.escalation.budget
    spend(ledger, budget, budget.max_calls_per_day, state="succeeded", tag="a")
    seen: list[VisualVerificationRequest] = []

    def keep(requests: tuple[VisualVerificationRequest, ...]) -> None:
        seen.extend(requests)
        raise StopBeforeCallsError

    with pytest.raises(StopBeforeCallsError):
        asyncio.run(
            run_qualification(
                settings,
                ProjectPaths(project_tmp),
                count_set,
                reader,
                concurrency=1,
                preflight=keep,
            )
        )
    assert all(request.allow_cloud for request in seen)
    with pytest.raises(ClaudeCountBudgetRefusedError) as refused:
        asyncio.run(reader.verify_live(seen[0]))
    assert refused.value.code == "budget_exhausted"
    assert fake.calls == []


def trial_requests(
    root: Path, settings: RuntimeSettings, count_set: CountVerifierSet, reader: ClaudeCountReader
) -> list[VisualVerificationRequest]:
    seen: list[VisualVerificationRequest] = []

    def keep(requests: tuple[VisualVerificationRequest, ...]) -> None:
        seen.extend(requests)
        raise StopBeforeCallsError

    with pytest.raises(StopBeforeCallsError):
        asyncio.run(
            run_qualification(
                settings, ProjectPaths(root), count_set, reader, concurrency=1, preflight=keep
            )
        )
    return seen


def test_a_reused_call_id_is_a_ledger_refusal_that_stops_the_run(project_tmp: Path) -> None:
    # Review F1: the same trial in the same ledger job (a rerun under an old job id) is refused
    # by the ledger; that refusal stops the run like a budget refusal, never a call_failed row.
    count_set = registered(project_tmp, 1)
    settings = runtime(claude_document(count_set))
    reader, _ledger, fake = reader_for(project_tmp, settings)
    first = trial_requests(project_tmp, settings, count_set, reader)[0]
    with pytest.raises(VisualVerifierError):
        asyncio.run(reader.verify_live(first))  # the double's reply is no count reading
    assert len(fake.calls) == 1
    with pytest.raises(ClaudeCountBudgetRefusedError) as refused:
        asyncio.run(reader.verify_live(first))
    assert refused.value.code == LEDGER_REFUSED
    with pytest.raises(CountQualificationError, match="run stopped at a refused route call"):
        asyncio.run(
            run_qualification(settings, ProjectPaths(project_tmp), count_set, reader, concurrency=1)
        )
    assert len(fake.calls) == 1


def test_a_credential_failure_is_a_setup_stop_never_a_failed_call(project_tmp: Path) -> None:
    count_set = registered(project_tmp, 1)
    settings = runtime(claude_document(count_set))
    secret = DummySecretLoader(SecretLoadError())
    reader, _ledger, fake = reader_for(project_tmp, settings, secret=secret)
    first = trial_requests(project_tmp, settings, count_set, reader)[0]
    with pytest.raises(ClaudeCountSetupRefusedError):
        asyncio.run(reader.verify_live(first))
    with pytest.raises(CountQualificationError, match="run stopped at a refused route call"):
        asyncio.run(
            run_qualification(settings, ProjectPaths(project_tmp), count_set, reader, concurrency=1)
        )
    assert fake.calls == [] and secret.calls >= 1


def test_one_logical_call_reserves_its_retries_through_the_real_reader(project_tmp: Path) -> None:
    # Decision 321(2): the SDK gets the profile's retries and the ledger weighs 1 + retries.
    count_set = registered(project_tmp, 1)
    document = claude_document(count_set, max_calls_per_job=3)
    document["claude"]["sdk_max_retries"] = 2
    document["count_verification"]["claude"]["max_calls_per_job"] = 3
    settings = runtime(document)
    reader, ledger, _fake = reader_for(project_tmp, settings)
    assert reader.attempts_per_call == 3
    first = trial_requests(project_tmp, settings, count_set, reader)[0]
    with pytest.raises(VisualVerifierError):
        asyncio.run(reader.verify_live(first))
    job = f"count-qual.{first.request_id}"
    assert reader.calls_spent(job) == 3
    assert ledger.escalation_counts(job)["job_consumed_or_held"] == 1


def test_a_count_cap_below_one_call_with_its_retries_is_refused(project_tmp: Path) -> None:
    document = claude_document(registered(project_tmp, 1))
    document["claude"]["sdk_max_retries"] = 1
    with pytest.raises(ValidationError, match="cannot hold one call"):
        runtime(document)
    document["count_verification"]["claude"]["max_calls_per_job"] = 2
    assert claude_count_cap(runtime(document)) == 2


def test_the_runner_reserves_each_trials_retries_before_the_first_call(
    project_tmp: Path,
) -> None:
    # F-01 at the decision-321 boundary: 190 trials fit the 195 calls left with no retry and
    # are refused before the first call with one (380 attempts).
    count_set = registered(project_tmp, 38)
    document = claude_document(count_set, max_calls_per_key_per_day=270, max_calls_per_day=270)
    document["claude"]["sdk_max_retries"] = 1
    document["count_verification"]["claude"]["max_calls_per_job"] = 2
    settings = runtime(document)
    reader, ledger, fake = reader_for(project_tmp, settings)
    assert settings.claude is not None
    spend(ledger, settings.claude.escalation.budget, 75, state="succeeded", tag="a")
    seen: list[EscalationBatchCapacity] = []
    with pytest.raises(StopBeforeCallsError):
        asyncio.run(
            run_qualification(
                settings,
                ProjectPaths(project_tmp),
                count_set,
                reader,
                concurrency=1,
                preflight=capture_preflight(reader, seen),
            )
        )
    assert (seen[-1].calls, seen[-1].day_calls_left, seen[-1].refusal) == (
        380,
        195,
        "day_calls_short",
    )
    assert fake.calls == []


# --- the runner script ------------------------------------------------------------------------


def _script_project(root: Path, document: dict[str, Any], count_set: CountVerifierSet) -> None:
    copy_tracked_tree(ROOT, root)
    shutil.copytree(ROOT / "prompts", root / "prompts")
    (root / "configs/claude-qual.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    (root / "data/set.json").write_text(count_set.model_dump_json(), encoding="utf-8")


def _argv(root: Path, *extra: str) -> list[str]:
    argv = ["--project-root", str(root), "run", "--config", "configs/claude-qual.yaml"]
    argv += ["--set", "data/set.json", "--output", REPORT, "--confirm-live", "--concurrency", "1"]
    return [*argv, "--preflight-profile", DOUBLE_PROFILE, *extra]


class DoubleReader:
    """Labelled double of ``ClaudeCountReader``: scripted readings and a fixed capacity."""

    def __init__(self, verifier: ScriptedVerifier, capacity: EscalationBatchCapacity) -> None:
        self.verifier = verifier
        self.capacity = capacity
        self.priced: list[int] = []

    async def verify_live(self, request: Any, *, deadline_monotonic: float | None = None) -> Any:
        return await self.verifier.verify_live(request, deadline_monotonic=deadline_monotonic)

    def batch_capacity(self, requests: Any) -> EscalationBatchCapacity:
        self.priced.append(len(requests))
        return self.capacity


@pytest.mark.parametrize("refusal", [None, "day_calls_short"])
def test_the_script_runs_claude_one_call_at_a_time_after_its_preflight(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refusal: str | None,
) -> None:
    import image_correction.claude_count_route as route_module

    count_set = registered(project_tmp, 1)
    truth = write_case_images(project_tmp, [cups_case(0)])
    _script_project(project_tmp, claude_document(count_set), count_set)
    left = 195 if refusal is None else 4
    double = DoubleReader(
        ScriptedVerifier(
            truth,
            "claude",
            "claude-haiku-5-5",
            provenance={"verifier_runtime_revision": CLAUDE_RUNTIME_REVISION},
        ),
        EscalationBatchCapacity(5, left, False, Fraction(1, 100), None),
    )
    # Labelled double: the scripted reader stands for the configured Claude counter.
    monkeypatch.setattr(route_module, "claude_count_reader_from_settings", lambda *_a, **_k: double)
    preflight_gate_passes(monkeypatch, script)
    code = script.main(_argv(project_tmp, "--route", "claude"))
    captured = capsys.readouterr()
    assert double.priced == [5]
    if refusal is not None:
        assert code == 2
        error = json.loads(captured.err)["error"]
        assert "cannot run the whole batch before its first call" in error
        assert '"refusal": "day_calls_short"' in error
        assert double.verifier.calls == [] and not (project_tmp / REPORT).exists()
        return
    assert code == 0, captured.err
    assert json.loads(captured.err.splitlines()[0])["preflight"]["refusal"] is None
    stored = json.loads((project_tmp / REPORT).read_text(encoding="utf-8"))
    assert stored["route"]["kind"] == "claude" and stored["concurrency"] == 1
    assert len(double.verifier.calls) == 5


def test_the_script_preflight_with_the_real_reader_refuses_without_a_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight_gate_passes(monkeypatch, script)
    # The day share (4) is below the batch (5 trials): refused before the first call, from
    # the real ledger and the real request pricing; no credential is read.
    count_set = registered(project_tmp, 1)
    document = claude_document(count_set, max_calls_per_day=4, max_calls_per_job=3)
    _script_project(project_tmp, document, count_set)
    assert script.main(_argv(project_tmp, "--route", "claude")) == 2
    error = json.loads(capsys.readouterr().err)["error"]
    assert '"day_calls_left": 4' in error and '"refusal": "day_calls_short"' in error
    assert not (project_tmp / REPORT).exists()


@pytest.mark.parametrize("where", ["setup", "preflight"])
def test_two_script_runs_never_share_a_ledger_job_and_a_ledger_error_is_refused(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    # Review F1: each run has its own job ids; N2: a ledger error exits 2 (refused), no report.
    import image_correction.claude_count_route as route_module

    count_set = registered(project_tmp, 1)
    _script_project(project_tmp, claude_document(count_set), count_set)
    job_ids: list[Any] = []

    class Refusing(DoubleReader):
        def batch_capacity(self, requests: Any) -> EscalationBatchCapacity:
            raise ClaudeLedgerError()

    def factory(*_args: Any, job_id_of: Any, **_kwargs: Any) -> Any:
        job_ids.append(job_id_of)
        if where == "setup":
            raise ClaudeLedgerError()
        verifier = ScriptedVerifier({}, "claude", "claude-haiku-5-5")
        return Refusing(verifier, EscalationBatchCapacity(5, 195, False, Fraction(1), None))

    # Labelled double: the factory stands for the configured Claude counter.
    monkeypatch.setattr(route_module, "claude_count_reader_from_settings", factory)
    preflight_gate_passes(monkeypatch, script)
    for _ in range(2):
        assert script.main(_argv(project_tmp, "--route", "claude")) == 2
        assert "error" in json.loads(capsys.readouterr().err)
    assert not (project_tmp / REPORT).exists()
    trial = VisualVerificationRequest.model_construct(request_id="trial-1")
    first, second = (job_id_of(trial) for job_id_of in job_ids)
    prefix = f"count-qual.{set_digest(count_set)[:12]}."
    assert first != second
    assert all(item.startswith(prefix) and item.endswith(".trial-1") for item in (first, second))


def test_a_local_route_still_names_its_concurrency(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    preflight_gate_passes(monkeypatch, script)
    count_set = registered(project_tmp, 1)
    document = claude_document(count_set)
    document["count_verification"].update(route="vlm", claude=None)
    document["count_verification"].pop("claude")
    document["claude"]["escalation"]["roles"]["count"]["enabled"] = False
    _script_project(project_tmp, document, count_set)
    arguments = _argv(project_tmp, "--route", "vlm")
    index = arguments.index("--concurrency")
    del arguments[index : index + 2]
    with pytest.raises(SystemExit, match="2"):
        script.main(arguments)
    assert "--concurrency" in capsys.readouterr().err


# --- the per-job count cap (decision 318(1)): checked inside the ledger reservation -------------


def _reserve(store: ClaudeCallLedger, call_id: str, job: str, role: str, cap: Any) -> Any:
    budget = ClaudeSettings.model_validate(escalation_raw()).escalation.budget
    digest = hashlib.sha256(call_id.encode()).hexdigest()
    return store.reserve_escalation(call_id, digest, role, job, budget, USD_CALL, cap)


def test_the_count_cap_holds_per_job_and_role_inside_the_reservation(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    budget = ClaudeSettings.model_validate(escalation_raw()).escalation.budget
    assert budget.max_calls_per_job > 2  # the role cap, not the job cap, refuses below
    for index in range(2):
        _reserve(store, f"count-{index}", "job-a", CLAUDE_COUNT_ROLE, 2)
    assert store.escalation_role_calls("job-a", CLAUDE_COUNT_ROLE) == 2
    with pytest.raises(ClaudeBudgetExhaustedError):
        _reserve(store, "count-2", "job-a", CLAUDE_COUNT_ROLE, 2)
    # Another job, and another role of the same job, are outside this cap.
    _reserve(store, "count-b", "job-b", CLAUDE_COUNT_ROLE, 2)
    _reserve(store, "planner-a", "job-a", "planner", None)
    assert store.escalation_role_calls("job-a", "planner") == 1
    assert store.escalation_role_calls("job-c", CLAUDE_COUNT_ROLE) == 0


@pytest.mark.parametrize("cap", [0, -1, True, 1.5, "1"])
def test_an_invalid_count_cap_is_refused_before_any_reservation(
    project_tmp: Path, cap: Any
) -> None:
    store = ledger_at(project_tmp)
    with pytest.raises(ClaudeLedgerError):
        _reserve(store, "count-bad", "job-a", CLAUDE_COUNT_ROLE, cap)
    assert store.escalation_role_calls("job-a", CLAUDE_COUNT_ROLE) == 0
    with pytest.raises(ClaudeSetupError):
        ClaudeEscalationTicket("job-a", CLAUDE_COUNT_TRIGGER, cap)  # type: ignore[arg-type]


@pytest.mark.parametrize(("job", "role"), [("", CLAUDE_COUNT_ROLE), ("job-a", ""), (3, "count")])
def test_the_role_call_count_refuses_invalid_arguments(
    project_tmp: Path, job: Any, role: Any
) -> None:
    with pytest.raises(ClaudeLedgerError):
        ledger_at(project_tmp).escalation_role_calls(job, role)


def test_the_reader_binds_the_profiles_count_cap(project_tmp: Path) -> None:
    count_set = registered(project_tmp, 1)
    document = claude_document(count_set)
    document["count_verification"]["claude"]["max_calls_per_job"] = 1
    reader, _ledger, _fake = reader_for(project_tmp, runtime(document))
    assert reader.max_calls_per_job == 1 and reader.calls_spent("job-a") == 0
    with pytest.raises(ValueError, match="per-job cap"):
        ClaudeCountReader(
            reader._controller,
            project_root=ROOT,
            settings=reader.settings,
            evidence_store=VisualEvidenceStore(),
            job_id_of=lambda request: request.request_id,
            max_calls_per_job=0,
        )
