"""R3-HAIKU-ESCALATION (decisions 293, 294, 296): budgets, attribution and profiles.

The decision-236 planner escalation (a Claude fallback after the local attempts) is retired by
decision 1011: the planner runs on its one bound backend and a failure ends in review. What stays
here is the planner reason table, the attribution summary, the per-job and per-day budget
properties of the ledger and the profile configuration of the Claude escalation block.

CPU only. Every local planner is a scripted double; no network, credential or provider call
happens.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError
from image_correction.claude_settings import ClaudeSettings
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PlanOutcome,
)
from image_correction.planner_attribution import (
    COVERAGE_NOT_TRUSTED_CODE,
    LEDGER_CAUSE_TABLE,
    LEDGER_CAUSES,
    PLANNER_PROVIDER_LABELS,
    attempt_reason_code,
    attribute_ledger,
    classify_ledger_failure_cause,
    summarize_attributions,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    PlannerQwenFailureCode,
    escalation_failure_code_matches_outcome,
)
from image_correction.requirement_planner import (
    REPAIR_DROPPED_REQUIREMENT_CODE,
    PlannerProviderKind,
)
from tests.unit.claude_fixtures import ROOT, USD_CALL, escalation_budget
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_claude_escalation import escalation_raw, ledger_at, plain, planner_service
from tests.unit.test_generation_pipeline_failures import PAIR, dated, finished, retrieval_setup
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload

GEN_8GB = ("evaluation/r3-gen-8gb.example", "evaluation/r3-gen-8gb-correction.example")
LOCAL_PROVIDER = "qwen-requirement-planner"


def payload_with(*items: tuple[str, str], coverage_complete: bool) -> str:
    """A planner reply for the default prompt with exactly these (kind, excerpt) items."""

    return json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": coverage_complete,
            "stage": "requirement_planning",
            "requirements": [
                {
                    "segment": 0,
                    "kind": kind,
                    "excerpt": excerpt,
                    "atomic": True,
                    **(
                        {"negative_target": len(items), "depends_on": [len(items)]}
                        if kind == "negative"
                        else {"negative_target": "none", "depends_on": []}
                        if kind not in {"entity", "global"}
                        else {}
                    ),
                }
                for kind, excerpt in items
            ]
            + (
                [{"segment": 0, "kind": "entity", "excerpt": "hat", "atomic": True}]
                if any(kind == "negative" for kind, _ in items)
                else []
            ),
            "non_visual": [{"segment": 0, "excerpt": "A"}, {"segment": 0, "excerpt": "with"}],
        }
    )


FOX = ("entity", "fox")
RED_FOX = ("attribute", "red fox")
TWO_TAILS = ("count", "exactly two tails")
NO_HAT = ("negative", "no hat")
# Untrusted first reply: the count is left uncovered, the negative is kept (an obligation).
MISSING_COUNT = payload_with(FOX, RED_FOX, NO_HAT, coverage_complete=False)
# A repair that re-types the kept negative as an attribute: covers every word, trusted by
# coverage, but it dropped the first reply's negative obligation.
RETYPED_NEGATIVE = payload_with(
    FOX, RED_FOX, TWO_TAILS, ("attribute", "no hat"), coverage_complete=True
)
# A repair that re-types the count of the first reply (dropped_negation_payload keeps it).
RETYPED_COUNT = payload_with(
    FOX, RED_FOX, ("attribute", "exactly two tails"), NO_HAT, coverage_complete=True
)


# Attribution table.


def attempt(
    outcome: PlannerAttemptOutcome,
    *,
    trigger: str | None = None,
    claude: bool = False,
    qwen: PlannerQwenFailureCode | None = None,
    code: PlannerEscalationFailureCode | None = None,
) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        attempt=PlannerAttemptKind.FALLBACK if trigger else PlannerAttemptKind.NORMAL,
        provider_id="claude-api" if claude or trigger else LOCAL_PROVIDER,
        model_id="claude-haiku-5-5" if claude or trigger else "qwen35-2b",
        outcome=outcome,
        qwen_failure_code=qwen,
        escalation_trigger=trigger,  # type: ignore[arg-type]
        escalation_failure_code=code,
    )


def test_unknown_reason_code_is_unclassified_never_model() -> None:
    assert classify_ledger_failure_cause("a_code_nobody_planned_for") == "unclassified"
    assert classify_ledger_failure_cause("") == "unclassified"
    # Every non-Claude family has two unclassified catch-all rows, even if its only
    # currently admitted stage is concept selection. The two planner rows name a scope refusal
    # and the repair it skipped: neither shows that the reply broke a rule it was told.
    assert sorted(k for k, v in LEDGER_CAUSE_TABLE.items() if v == "unclassified") == [
        "gemini_other_qwen_failure",
        "gemini_response_failure",
        "local_other_qwen_failure",
        "local_response_failure",
        "openai_other_qwen_failure",
        "openai_response_failure",
        "planner_binding_negative_scope",
        "planner_repair_skipped_undeclared_negative",
    ]


def test_every_possible_attempt_reason_is_in_the_table_or_explicitly_unclassified() -> None:
    """Exhaustive scope x outcome x detail: no reason code silently falls off the table."""

    failing = [
        outcome
        for outcome in PlannerAttemptOutcome
        if outcome is not PlannerAttemptOutcome.SUCCEEDED
    ]
    keys: set[str] = set()
    for outcome in failing:
        for trigger in (None, "per_request"):
            for claude in (False, True):
                keys.add(attempt_reason_code(attempt(outcome, trigger=trigger, claude=claude)))
    for qwen in PlannerQwenFailureCode:
        keys.add(attempt_reason_code(attempt(PlannerAttemptOutcome.RESPONSE_FAILURE, qwen=qwen)))
    for code in PlannerEscalationFailureCode:
        # The outcome comes from the ledger's own pairing rule, so a new closed code cannot be
        # paired with the wrong outcome here and escape the sweep (decision 412, F3).
        keys.add(
            attempt_reason_code(
                attempt(
                    PlannerAttemptOutcome.RATE_LIMITED
                    if escalation_failure_code_matches_outcome(
                        code, PlannerAttemptOutcome.RATE_LIMITED
                    )
                    else PlannerAttemptOutcome.RESPONSE_FAILURE,
                    trigger="per_request",
                    code=code,
                )
            )
        )
    # Everything the code can produce is either tabled or reported as unclassified; the
    # tabled keys all produce a non-model-by-default class for system failures.
    for key in keys:
        assert classify_ledger_failure_cause(key) in LEDGER_CAUSES
    untabled = sorted(key for key in keys if key not in LEDGER_CAUSE_TABLE)
    assert untabled == [], f"reason codes missing from LEDGER_CAUSE_TABLE: {untabled}"


def test_table_values_are_closed_and_system_failures_are_not_blamed_on_the_model() -> None:
    assert set(LEDGER_CAUSE_TABLE.values()) <= set(LEDGER_CAUSES)
    for key in (
        "escalation_budget_exhausted",
        "escalation_usd_budget_exhausted",
        "claude_usd_budget_exhausted",
        "escalation_output_truncated",
        "escalation_deadline_exceeded",
        "escalation_provider_failure",
        "escalation_safety_blocked",
        "local_service_unavailable",
        "local_truncated_response",
    ):
        assert LEDGER_CAUSE_TABLE[key] == "prompt_or_system", key
    for key in (
        REPAIR_DROPPED_REQUIREMENT_CODE,
        COVERAGE_NOT_TRUSTED_CODE,
        "planner_segment_uncovered",
        "local_schema_failure",
    ):
        assert LEDGER_CAUSE_TABLE[key] == "model", key


def test_attribution_summary_reconciles_with_the_records() -> None:
    records = [
        None,
        {"planner_provider": "local", "untrusted_cause": None, "untrusted_reason": None},
        {
            "planner_provider": "claude_haiku",
            "untrusted_cause": "model",
            "untrusted_reason": REPAIR_DROPPED_REQUIREMENT_CODE,
        },
        {
            "planner_provider": "local",
            "untrusted_cause": "prompt_or_system",
            "untrusted_reason": "escalation_budget_exhausted",
        },
        {
            "planner_provider": "none",
            "untrusted_cause": "unclassified",
            "untrusted_reason": None,
        },
    ]
    summary = summarize_attributions(records)
    assert summary["jobs_total"] == 5 and summary["unattributed"] == 1
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == summary["jobs_total"]
    assert set(summary["by_provider"]) == set(PLANNER_PROVIDER_LABELS)
    assert summary["untrusted_total"] == sum(summary["untrusted_by_cause"].values()) == 3
    assert summary["untrusted_by_cause"] == {
        "model": 1,
        "prompt_or_system": 1,
        "unclassified": 1,
    }


@given(
    st.lists(
        st.one_of(
            st.none(),
            st.fixed_dictionaries(
                {
                    "planner_provider": st.sampled_from(PLANNER_PROVIDER_LABELS),
                    "untrusted_cause": st.one_of(st.none(), st.sampled_from(LEDGER_CAUSES)),
                    "untrusted_reason": st.one_of(st.none(), st.text(max_size=8)),
                }
            ),
        ),
        max_size=40,
    )
)
def test_property_summary_totals_always_reconcile(records: list[dict[str, Any] | None]) -> None:
    summary = summarize_attributions(records)
    assert summary["jobs_total"] == len(records)
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == len(records)
    assert summary["untrusted_total"] == sum(summary["untrusted_by_cause"].values())
    assert summary["untrusted_total"] == sum(summary["untrusted_by_reason"].values())


@pytest.mark.asyncio
async def test_trusted_ledger_has_no_untrusted_cause() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [valid_payload()])
    result = await planner_service(None, qwen).plan(plain())
    attribution = attribute_ledger(result.ledger, trusted=True)
    assert attribution.cause is None and attribution.reason_code is None


# Budget accounting properties (R-094, decision 296a).


@given(
    jobs=st.lists(st.integers(min_value=0, max_value=3), min_size=1, max_size=12),
    per_job=st.integers(min_value=1, max_value=3),
    per_day=st.integers(min_value=3, max_value=25),
)
def test_property_reservations_never_exceed_the_job_or_day_cap(
    jobs: list[int], per_job: int, per_day: int
) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(dir=_scratch()) as root:
        store = ledger_at(Path(root))
        budget = escalation_budget(
            max_calls_per_job=per_job, max_calls_per_day=per_day, max_api_errors=1
        )
        granted: dict[str, int] = {}
        for index, (job_index, repeats) in enumerate(enumerate(jobs)):
            job = f"job-{job_index}"
            for repeat in range(repeats + 1):
                try:
                    store.reserve_escalation(
                        f"c-{index}-{repeat}",
                        _sha(f"c-{index}-{repeat}"),
                        "prompt_enhancement",
                        job,
                        budget,
                        USD_CALL,
                    )
                except ClaudeBudgetExhaustedError:
                    continue
                granted[job] = granted.get(job, 0) + 1
        assert all(count <= per_job for count in granted.values())
        assert sum(granted.values()) <= per_day
        assert store.escalation_counts()["consumed_or_held_24h"] == sum(granted.values())


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _scratch() -> str:
    path = ROOT / ".tmp" / "haiku" / "props"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


# Configuration: profiles, refusals, overrides.


def load(name: str) -> RuntimeSettings:
    return load_runtime_settings(f"configs/{name}.yaml", ROOT).settings


def raw_profile(name: str) -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


@pytest.mark.parametrize("name", GEN_8GB)
def test_8gb_generation_profiles_run_the_local_planner_with_cloud_default_on(name: str) -> None:
    settings = load(name)
    claude = settings.claude
    assert claude is not None
    assert settings.generation_pipeline is not None
    assert settings.requirement_planner is not None
    assert settings.vlm_role_backends is not None
    assert settings.policy.allow_cloud is True
    assert settings.generation_pipeline.admission.default_allow_cloud is True
    # Decision 1011: the planner escalation role is retired; the planner is the one local backend
    # and no Claude role is enabled, so the retired switch does not exist any more.
    assert settings.requirement_planner.planner_provider_id == "local"
    assert settings.vlm_role_backends.edit_planner == "local_vlm"
    assert not claude.enabled and not claude.escalation.enabled
    assert "planner" not in type(claude.escalation.roles).model_fields
    assert claude.escalation.budget.max_calls_per_day == 15
    assert claude.escalation.budget.max_calls_per_job == 3
    assert claude.max_output_tokens == 16384  # decision 540 (8192 before)


def test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged() -> None:
    shares: dict[str, int] = {}
    ceilings: dict[str, int | None] = {}
    for name in ("evaluation/r3-gen-8gb.example", "linux-h200"):
        claude = load(name).claude
        assert claude is not None
        budget = claude.escalation.budget
        assert budget.max_calls_per_day is not None
        shares[name] = budget.max_calls_per_day
        ceilings[name] = budget.max_calls_per_key_per_day
    assert shares == {"evaluation/r3-gen-8gb.example": 15, "linux-h200": 10}
    assert ceilings == dict.fromkeys(shares, 25)
    assert sum(shares.values()) <= 25
    h200 = load("linux-h200")
    assert h200.claude is not None and h200.generation_pipeline is not None
    assert not h200.claude.enabled and not h200.claude.escalation.enabled
    assert h200.generation_pipeline.admission.default_allow_cloud is False


@pytest.mark.parametrize("name", ["dev", "linux-h200", "qwen-image-2-1.example"])
def test_non_8gb_profiles_keep_the_cloud_default_off(name: str) -> None:
    settings = load(name)
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.admission.default_allow_cloud is False
    assert settings.claude is None or not settings.claude.escalation.enabled


def test_fail_closed_model_defaults_are_refused_not_assumed() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    for path in (("generation_pipeline", "admission", "default_allow_cloud"),):
        broken = copy.deepcopy(raw)
        node = broken
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(broken)


@pytest.mark.parametrize("value", [26, 0, True, "25", 25.0])
def test_day_budget_refusals(value: Any) -> None:
    raw = escalation_raw(roles=("count",))
    raw["escalation"]["budget"]["max_calls_per_day"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_day_budget_accepts_the_ceiling_and_the_job_cap_is_configured() -> None:
    assert (
        ClaudeSettings.model_validate(
            escalation_raw(roles=("count",), max_calls_per_day=25)
        ).escalation.budget.max_calls_per_day
        == 25
    )
    # Decision 314(1): the per-job cap has no source ceiling; only the per-day share bounds it.
    raw = escalation_raw(roles=("count",))
    raw["escalation"]["budget"]["max_calls_per_job"] = 4
    assert ClaudeSettings.model_validate(raw).escalation.budget.max_calls_per_job == 4
    raw["escalation"]["budget"]["max_calls_per_job"] = 16
    with pytest.raises(ValidationError, match="per-job cap cannot exceed the per-day cap"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", [None, "true", 1, 0])
def test_default_allow_cloud_refuses_non_booleans(value: Any) -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["generation_pipeline"]["admission"]["default_allow_cloud"] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_default_allow_cloud_override_loads() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["generation_pipeline"]["admission"]["default_allow_cloud"] = False
    pipeline = RuntimeSettings.model_validate(raw).generation_pipeline
    assert pipeline is not None and pipeline.admission.default_allow_cloud is False


def test_8gb_output_budget_is_a_validated_override() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["claude"]["max_output_tokens"] = 6144
    claude = RuntimeSettings.model_validate(raw).claude
    assert claude is not None and claude.max_output_tokens == 6144
    raw["claude"]["max_output_tokens"] = 0
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


# Request-level cloud permission (decision 296d) and the job record (decision 296e).


@pytest.mark.parametrize(
    "default,requested,expected",
    [
        (True, None, True),
        (False, None, False),
        (True, False, False),
        (False, True, True),
        (True, True, True),
    ],
)
def test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden(
    tmp_path: Path, default: bool, requested: bool | None, expected: bool
) -> None:
    base = pipeline_settings()
    admission = base.admission.model_copy(update={"default_allow_cloud": default})
    service, _, _ = make_service(
        tmp_path, settings=base.model_copy(update={"admission": admission})
    )
    resolved = service._resolve(GenerationSubmission(prompt="a red fox", allow_cloud=requested))
    assert resolved.allow_cloud is expected


@pytest.mark.parametrize("value", ["true", 1, 0, "", []])
def test_request_cloud_permission_must_be_a_boolean_or_absent(tmp_path: Path, value: Any) -> None:
    service, _, _ = make_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as refused:
        service._resolve(GenerationSubmission(prompt="a red fox", allow_cloud=value))
    assert refused.value.code == "allow_cloud_invalid"


ATTRIBUTION = {
    "planner_provider": "local",
    "attempt_sequence": ["local:normal:incomplete_coverage"],
    "untrusted_reason": "escalation_budget_exhausted",
    "untrusted_cause": "prompt_or_system",
}


@pytest.mark.asyncio
async def test_the_job_record_carries_the_planner_attribution(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    _, ledger = tags_ledger(PAIR)
    stages.plan_override = PlanOutcome(
        ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}),
        None,
        "qwen",
        "qwen-planner",
        {"trusted": False, "attribution": ATTRIBUTION},
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["planner_attribution"] == ATTRIBUTION
    await service.aclose()
