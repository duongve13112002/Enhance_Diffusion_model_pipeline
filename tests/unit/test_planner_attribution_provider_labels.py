"""R-261: the planner attribution names the stored provider id, never ``local`` by default.

Root cause fixed here: ``attempt_scope``, ``planner_provider_label`` and ``_attempt_provider_label``
mapped "not Claude" to ``local``, so a Gemini planner attempt was stored as ``local`` in the job
record and the e2e summary. Fail-closed invariant: a stored label is one of the closed set and names
the stored provider id (the display alias ``claude_haiku`` for Claude); an id outside the vocabulary
is the fixed ``unclassified`` label; nothing but ``local`` ever reads ``local``.

CPU only; every ledger is a labelled double (a real ``PlannerAttemptEvidence`` built without the
registry-id validation so an empty or blank provider id can be exercised) and no provider is called.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import planner_attribution as module
from image_correction.planner_attribution import (
    LEDGER_CAUSE_TABLE,
    PLANNER_PROVIDER_LABELS,
    attempt_reason_code,
    attempt_scope,
    attribute_ledger,
    planner_provider_label,
    provider_label,
    summarize_attributions,
)
from image_correction.requirement_ledger import (
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
)
from image_correction.vlm_arm import ARM_DEFAULT_ROUTE, ARM_HAIKU_PRIMARY, VlmArm, row_arm_label
from image_correction.vlm_provider_ids import (
    LEGACY_PROVIDER_ALIASES,
    PRIMARY_VLM_ROUTE_TRIGGER,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_IDS,
    PROVIDER_LOCAL,
    stored_provider_id,
)
from tests.unit.test_planner_attribution_precedence import _structured_ledger, _with

OUTCOMES = PlannerAttemptOutcome
UNCLASSIFIED = "unclassified"
# Ids the vocabulary does not know, an alias that is a display label (never an id), and values a
# registry id forbids: all of them read ``unclassified``.
NOT_PROVIDER_IDS: tuple[Any, ...] = ("claude_haiku", "qwen-local", "Local", "", "  ", None, 7)
DISPLAY_LABEL = {
    PROVIDER_LOCAL: "local",
    PROVIDER_CLAUDE: "claude_haiku",
    PROVIDER_GEMINI: "gemini",
}


def attempt(
    provider: Any,
    outcome: PlannerAttemptOutcome = OUTCOMES.SUCCEEDED,
    *,
    trigger: str | None = None,
    kind: PlannerAttemptKind = PlannerAttemptKind.NORMAL,
    qwen: PlannerQwenFailureCode | None = None,
) -> PlannerAttemptEvidence:
    """A labelled double: the real model, built unvalidated so any provider id value is possible."""

    return PlannerAttemptEvidence.model_construct(
        provider_id=provider,
        model_id="m",
        attempt=kind,
        outcome=outcome,
        escalation_trigger=trigger,
        qwen_failure_code=qwen,
    )


def record_of(*attempts: PlannerAttemptEvidence, trusted: bool = False) -> dict[str, Any]:
    ledger = _with(_structured_ledger(), codes=(), attempts=attempts)
    return attribute_ledger(ledger, trusted=trusted).as_record()


# ----------------------------------------------------------------------------- the five repro rows


def test_a_gemini_fallback_is_attributed_to_gemini() -> None:
    record = record_of(
        attempt(PROVIDER_LOCAL, OUTCOMES.SCHEMA_FAILURE),
        attempt(PROVIDER_GEMINI, OUTCOMES.SUCCEEDED, kind=PlannerAttemptKind.FALLBACK),
        trusted=True,
    )
    assert record["attempt_sequence"] == [
        "local:normal:schema_failure",
        "gemini:fallback:succeeded",
    ]
    assert (record["planner_provider"], record["deciding_scope"]) == ("gemini", "gemini")
    assert record["deciding_provider"] == PROVIDER_GEMINI


def test_a_rate_limited_gemini_primary_is_a_gemini_reason_with_the_local_cause_class() -> None:
    record = record_of(attempt(PROVIDER_GEMINI, OUTCOMES.RATE_LIMITED))
    assert record["attempt_sequence"] == ["gemini:normal:rate_limited"]
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "gemini_rate_limited",
        "prompt_or_system",
    )
    assert (record["planner_provider"], record["deciding_scope"]) == ("none", "gemini")


@pytest.mark.parametrize("outcome", [OUTCOMES.SUCCEEDED, OUTCOMES.RATE_LIMITED])
def test_the_gemini_merged_primary_route_keeps_the_escalation_scope_and_names_gemini(
    outcome: PlannerAttemptOutcome,
) -> None:
    record = record_of(attempt(PROVIDER_GEMINI, outcome, trigger=PRIMARY_VLM_ROUTE_TRIGGER))
    assert record["attempt_sequence"] == [f"escalation:normal:{outcome.value}"]
    assert record["deciding_scope"] == "escalation"
    assert record["deciding_provider"] == PROVIDER_GEMINI
    assert record["planner_provider"] == ("gemini" if outcome is OUTCOMES.SUCCEEDED else "none")


def test_claude_and_local_keep_their_labels() -> None:
    claude = record_of(attempt(PROVIDER_CLAUDE), trusted=True)
    assert (claude["planner_provider"], claude["deciding_scope"]) == ("claude_haiku", "claude")
    local = record_of(attempt(PROVIDER_LOCAL), trusted=True)
    assert (local["planner_provider"], local["deciding_scope"]) == ("local", "local")


def test_the_summary_counts_each_provider_under_its_own_label() -> None:
    records = [
        record_of(attempt(PROVIDER_GEMINI, trigger=PRIMARY_VLM_ROUTE_TRIGGER), trusted=True),
        record_of(attempt(PROVIDER_LOCAL), trusted=True),
        record_of(attempt(PROVIDER_GEMINI), trusted=True),
    ]
    summary = summarize_attributions(records)
    assert summary["by_provider"]["gemini"] == 2
    assert summary["by_provider"]["local"] == 1


# ----------------------------------------------------------------------------- identity and binding


def test_the_label_set_is_derived_from_the_vocabulary_one_distinct_label_per_id() -> None:
    labels = [provider_label(item) for item in PROVIDER_IDS]
    assert labels == [DISPLAY_LABEL[item] for item in PROVIDER_IDS]
    assert len(set(labels)) == len(PROVIDER_IDS)
    assert (*labels, UNCLASSIFIED, "mixed", "none") == PLANNER_PROVIDER_LABELS
    assert len(set(PLANNER_PROVIDER_LABELS)) == len(PLANNER_PROVIDER_LABELS)


@pytest.mark.parametrize("retired", sorted(LEGACY_PROVIDER_ALIASES))
def test_a_retired_spelling_reads_as_its_current_provider(retired: str) -> None:
    current = LEGACY_PROVIDER_ALIASES[retired]
    assert provider_label(retired) == provider_label(current)
    assert attempt_scope(attempt(retired)) == current


@pytest.mark.parametrize("value", NOT_PROVIDER_IDS, ids=repr)
def test_a_value_that_is_not_a_provider_id_is_unclassified_everywhere(value: Any) -> None:
    """``claude_haiku`` is a display label, never an id; blank, empty and None never read local."""

    item = attempt(value, OUTCOMES.RATE_LIMITED)
    assert provider_label(value) == UNCLASSIFIED
    assert attempt_scope(item) == UNCLASSIFIED
    assert attempt_reason_code(item) == "unclassified_rate_limited"
    failed = record_of(item)
    assert failed["attempt_sequence"] == ["unclassified:normal:rate_limited"]
    assert (failed["deciding_scope"], failed["untrusted_reason"]) == (
        UNCLASSIFIED,
        "unclassified_rate_limited",
    )
    assert failed["untrusted_cause"] == UNCLASSIFIED
    # The bearing attempt of a succeeded ledger authors it: never "local", never "none".
    assert record_of(attempt(value), trusted=True)["planner_provider"] == UNCLASSIFIED


def authored_by(*providers: Any, attempts: tuple[PlannerAttemptEvidence, ...] = ()) -> Any:
    """A labelled double: a ledger whose requirements name the given producers.

    The structured base ledger has no requirement, so the producers are set on the copy; only
    ``item.source.provider_id`` is read from them.
    """

    requirements = tuple(
        SimpleNamespace(source=SimpleNamespace(provider_id=item)) for item in providers
    )
    base = _with(_structured_ledger(), codes=(), attempts=attempts)
    return base.model_copy(update={"requirements": requirements})


@pytest.mark.parametrize(
    ("producers", "expected"),
    [
        ((PROVIDER_GEMINI,), "gemini"),
        ((PROVIDER_LOCAL, PROVIDER_GEMINI), "mixed"),
        (("qwen", PROVIDER_LOCAL), "local"),
        (("claude-api", PROVIDER_GEMINI), "mixed"),
        (("claude_haiku",), UNCLASSIFIED),
        (("  ",), UNCLASSIFIED),
        (("some-id", "other-id"), "mixed"),
        ((), "none"),
    ],
)
def test_the_planner_provider_label_of_a_ledger_follows_its_producers(
    producers: tuple[str, ...], expected: str
) -> None:
    assert planner_provider_label(authored_by(*producers)) == expected


def test_an_attempt_label_comes_from_its_own_provider_id_never_from_the_requirements() -> None:
    """The standing provider is the local-role attempt's id even when the requirements say local."""

    attempts = (
        attempt(PROVIDER_GEMINI, OUTCOMES.SCHEMA_FAILURE),
        attempt(
            PROVIDER_CLAUDE,
            OUTCOMES.RATE_LIMITED,
            trigger="per_request",
            kind=PlannerAttemptKind.FALLBACK,
        ),
    )
    for author in (PROVIDER_LOCAL, PROVIDER_CLAUDE, PROVIDER_GEMINI):
        ledger = authored_by(author, attempts=attempts)
        record = attribute_ledger(ledger, trusted=False).as_record()
        assert record["standing_ledger"] is not None
        assert record["standing_ledger"]["provider"] == "gemini"
        assert record["planner_provider"] == provider_label(author)


# ----------------------------------------------------------------------------- reporting invariant


def _every_attempt() -> list[PlannerAttemptEvidence]:
    providers = [*PROVIDER_IDS, *LEGACY_PROVIDER_ALIASES, *NOT_PROVIDER_IDS]
    items = []
    for provider, outcome, trigger in itertools.product(
        providers, list(OUTCOMES), [None, "per_request", PRIMARY_VLM_ROUTE_TRIGGER]
    ):
        items.append(attempt(provider, outcome, trigger=trigger))
    return items


def test_local_appears_in_no_stored_label_of_a_non_local_provider() -> None:
    """Scan: scope, planner provider, standing provider and reason code, for every provider id."""

    for item in _every_attempt():
        local_id = stored_provider_id(item.provider_id) == PROVIDER_LOCAL
        scope = attempt_scope(item)
        labels = {scope, provider_label(item.provider_id), attempt_reason_code(item).split("_")[0]}
        if item.escalation_trigger is not None:
            assert scope == "escalation"
            labels.discard("escalation")
            labels.discard(provider_label(item.provider_id))
        if not local_id and item.escalation_trigger is None:
            assert "local" not in labels, (item.provider_id, item.outcome, labels)
        # The record: the standing provider of a non-local attempt behind a triggered failure.
        failing = attempt(PROVIDER_CLAUDE, OUTCOMES.RATE_LIMITED, trigger="per_request")
        record = record_of(item, failing)
        standing = record["standing_ledger"]
        if standing is not None and not local_id and item.escalation_trigger is None:
            assert standing["provider"] != "local", (item.provider_id, standing)
        if not local_id and item.escalation_trigger is None:
            assert record["planner_provider"] != "local", (item.provider_id, record)
            assert not record["attempt_sequence"][0].startswith("local:")


# ----------------------------------------------------------------------------- logic parity


# Frozen copy of the role predicate as it stood before this change (``attempt_scope == "local"``),
# labelled: the old scope was "claude" for the Claude id, "escalation" for a trigger, else "local".
def _old_scope_is_local(item: PlannerAttemptEvidence) -> bool:
    if item.escalation_trigger is not None:
        return False
    return stored_provider_id(item.provider_id) != PROVIDER_CLAUDE


def test_the_role_predicate_equals_the_frozen_old_one_on_every_attempt() -> None:
    for item in _every_attempt():
        assert module._is_planner_role_local(item) == _old_scope_is_local(item)


def _as_old(item: PlannerAttemptEvidence) -> PlannerAttemptEvidence:
    """The same attempt as the old code read it: every non-Claude, untriggered id was ``local``."""

    if _old_scope_is_local(item):
        return attempt(
            PROVIDER_LOCAL,
            item.outcome,
            trigger=None,
            kind=item.attempt,
            qwen=item.qwen_failure_code,
        )
    return item


def _normal(record: Mapping[str, Any], scopes: set[str]) -> dict[str, Any]:
    reason = record["untrusted_reason"]
    for scope in scopes:
        if isinstance(reason, str) and reason.startswith(f"{scope}_"):
            reason = f"local_{reason[len(scope) + 1 :]}"
    standing = record["standing_ledger"]
    if standing is not None:
        standing_reason = standing["reason"]
        for scope in scopes:
            if isinstance(standing_reason, str) and standing_reason.startswith(f"{scope}_"):
                standing_reason = f"local_{standing_reason[len(scope) + 1 :]}"
        standing = {"reason": standing_reason, "cause": standing["cause"]}
    return {
        "deciding_attempt": record["deciding_attempt"],
        "reason": reason,
        "cause": record["untrusted_cause"],
        "standing": standing,
    }


MATRIX_PROVIDERS: tuple[Any, ...] = (
    PROVIDER_LOCAL,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    "qwen-local",
    "",
)
MATRIX_OUTCOMES = (
    OUTCOMES.SUCCEEDED,
    OUTCOMES.INCOMPLETE_COVERAGE,
    OUTCOMES.RATE_LIMITED,
    OUTCOMES.DEADLINE_EXCEEDED,
)
MATRIX_CODES = ((), ("merged_vlm_unavailable",))


def test_deciding_attempt_standing_and_cause_are_unchanged_by_the_label_change() -> None:
    """Exhaustive: every 1- and 2-attempt ledger over the matrix reads as under the old labels.

    Gemini keeps its exact cause classes (PM decision pending user review); an id outside the
    vocabulary keeps the decision and the standing ledger and may only turn its cause into the
    fail-closed ``unclassified``.
    """

    kinds = [
        attempt(provider, outcome, trigger=trigger)
        for provider, outcome, trigger in itertools.product(
            MATRIX_PROVIDERS, MATRIX_OUTCOMES, [None, "per_request"]
        )
    ]
    sequences = [(first,) for first in kinds] + list(itertools.product(kinds, repeat=2))
    compared = 0
    for sequence, codes in itertools.product(sequences, MATRIX_CODES):
        new_ledger = _with(_structured_ledger(), codes=codes, attempts=tuple(sequence))
        old_ledger = _with(
            _structured_ledger(), codes=codes, attempts=tuple(_as_old(item) for item in sequence)
        )
        new = _normal(
            attribute_ledger(new_ledger, trusted=False).as_record(), {"gemini", UNCLASSIFIED}
        )
        old = _normal(attribute_ledger(old_ledger, trusted=False).as_record(), set())
        unknown = any(stored_provider_id(item.provider_id) is None for item in sequence)
        if unknown:
            for key in ("cause",):
                assert new[key] in (old[key], UNCLASSIFIED), (sequence, new, old)
            assert {k: v for k, v in new.items() if k not in ("cause", "standing")} == {
                k: v for k, v in old.items() if k not in ("cause", "standing")
            }, (sequence, new, old)
            assert (new["standing"] is None) == (old["standing"] is None)
        else:
            assert new == old, (sequence, codes, new, old)
        compared += 1
    assert compared == (len(kinds) + len(kinds) ** 2) * len(MATRIX_CODES)


# ----------------------------------------------------------------------------- the cause table


def test_every_provider_of_the_vocabulary_has_generated_reason_rows() -> None:
    assert set(PROVIDER_IDS) <= set(module._SCOPE_DETAILS)
    for provider in PROVIDER_IDS:
        assert any(code.startswith(f"{provider}_") for code in LEDGER_CAUSE_TABLE), provider


@pytest.mark.parametrize("outcome", [item for item in OUTCOMES if item is not OUTCOMES.SUCCEEDED])
def test_no_gemini_outcome_code_falls_out_of_the_table(outcome: PlannerAttemptOutcome) -> None:
    """Every reachable Gemini code is a table row with the class the same outcome had as ``local``.

    ``response_failure`` is the one tabled ``unclassified`` (explicit, as for ``local``).
    """

    code = f"gemini_{outcome.value}"
    assert code in LEDGER_CAUSE_TABLE
    assert LEDGER_CAUSE_TABLE[code] == LEDGER_CAUSE_TABLE[f"local_{outcome.value}"]
    if outcome is not OUTCOMES.RESPONSE_FAILURE:
        assert LEDGER_CAUSE_TABLE[code] != UNCLASSIFIED


def test_gemini_has_no_qwen_only_rows_and_local_keeps_all_of_its_rows() -> None:
    assert not any(
        code.startswith("gemini_") and code.removeprefix("gemini_") in module._QWEN_DETAILS
        for code in LEDGER_CAUSE_TABLE
    )
    for detail in (*module._OUTCOME_DETAILS, *module._QWEN_DETAILS):
        assert f"local_{detail}" in LEDGER_CAUSE_TABLE


# Frozen copy (labelled) of the table rows of the three old scopes, written before this change.
_OLD_SCOPE_ROWS: dict[str, str] = {
    "local_schema_failure": "model",
    "local_domain_failure": "model",
    "local_invalid_completion": "model",
    "local_incomplete_coverage": "model",
    "local_truncated_response": "prompt_or_system",
    "local_unsupported_finish_state": "prompt_or_system",
    "local_response_too_large": "prompt_or_system",
    "local_model_mismatch": "prompt_or_system",
    "local_service_unavailable": "prompt_or_system",
    "local_other_qwen_failure": "unclassified",
    "local_response_failure": "unclassified",
    "local_deadline_exceeded": "prompt_or_system",
    "local_rate_limited": "prompt_or_system",
    "local_safety_blocked": "prompt_or_system",
    "local_provider_failure": "prompt_or_system",
    "claude_schema_failure": "prompt_or_system",
    "claude_domain_failure": "model",
    "claude_incomplete_coverage": "model",
    "claude_response_failure": "prompt_or_system",
    "claude_output_truncated": "prompt_or_system",
    "claude_budget_exhausted": "prompt_or_system",
    "claude_usd_budget_exhausted": "prompt_or_system",
    "claude_deadline_exceeded": "prompt_or_system",
    "claude_rate_limited": "prompt_or_system",
    "claude_safety_blocked": "prompt_or_system",
    "claude_provider_failure": "prompt_or_system",
    "escalation_schema_failure": "prompt_or_system",
    "escalation_domain_failure": "model",
    "escalation_incomplete_coverage": "model",
    "escalation_response_failure": "prompt_or_system",
    "escalation_output_truncated": "prompt_or_system",
    "escalation_budget_exhausted": "prompt_or_system",
    "escalation_usd_budget_exhausted": "prompt_or_system",
    "escalation_arm_window_exhausted": "prompt_or_system",
    "escalation_deadline_exceeded": "prompt_or_system",
    "escalation_rate_limited": "prompt_or_system",
    "escalation_safety_blocked": "prompt_or_system",
    "escalation_provider_failure": "prompt_or_system",
}


def test_the_generated_table_keeps_every_row_of_the_old_scopes_unchanged() -> None:
    old_scopes = ("local_", "claude_", "escalation_")
    generated = {k: v for k, v in LEDGER_CAUSE_TABLE.items() if k.startswith(old_scopes)}
    assert generated == _OLD_SCOPE_ROWS


# ----------------------------------------------------------------------------- the summary


def test_an_unknown_or_missing_label_is_counted_unclassified_and_the_totals_reconcile() -> None:
    records: list[Mapping[str, Any] | None] = [
        None,
        {"planner_provider": "local"},
        {"planner_provider": "some_new_label"},
        {"planner_provider": None},
        {"planner_provider": 5},
        {},
    ]
    summary = summarize_attributions(records)
    assert summary["by_provider"][UNCLASSIFIED] == 4
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == summary["jobs_total"]
    empty = summarize_attributions([])
    assert empty["jobs_total"] == 0 and sum(empty["by_provider"].values()) == 0


@given(
    st.lists(
        st.one_of(
            st.none(),
            st.fixed_dictionaries(
                {},
                optional={
                    "planner_provider": st.one_of(
                        st.sampled_from(PLANNER_PROVIDER_LABELS), st.text(max_size=8), st.none()
                    ),
                    "untrusted_cause": st.one_of(st.none(), st.sampled_from(module.LEDGER_CAUSES)),
                    "deciding_scope": st.one_of(st.none(), st.text(max_size=8)),
                    "deciding_provider": st.one_of(st.none(), st.text(max_size=8)),
                },
            ),
        ),
        max_size=12,
    )
)
def test_property_the_summary_reconciles_for_any_stored_labels(records: list[Any]) -> None:
    summary = summarize_attributions(records)
    assert summary["jobs_total"] == len(records)
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == summary["jobs_total"]
    assert summary["untrusted_total"] == sum(summary["untrusted_by_cause"].values())
    assert 0 <= summary["legacy_scope_mislabelled"] <= len(records)


@given(
    st.one_of(
        st.sampled_from([*PROVIDER_IDS, *LEGACY_PROVIDER_ALIASES, *NOT_PROVIDER_IDS]),
        st.text(max_size=12),
    )
)
def test_property_a_label_names_the_stored_id_and_only_local_reads_local(value: Any) -> None:
    current = stored_provider_id(value)
    label = provider_label(value)
    item = attempt(value, OUTCOMES.PROVIDER_FAILURE)
    assert label in PLANNER_PROVIDER_LABELS
    assert (label == "local") == (current == PROVIDER_LOCAL)
    assert (attempt_scope(item) == "local") == (current == PROVIDER_LOCAL)
    assert attempt_reason_code(item).startswith("local_") == (current == PROVIDER_LOCAL)
    if current is None:
        assert label == attempt_scope(item) == UNCLASSIFIED
        assert LEDGER_CAUSE_TABLE.get(attempt_reason_code(item)) is None
    else:
        # Distinct ids keep distinct labels.
        assert provider_label(current) == label


def test_labels_of_distinct_ids_are_distinct_and_none_but_local_is_local() -> None:
    labels = {item: provider_label(item) for item in PROVIDER_IDS}
    assert len(set(labels.values())) == len(PROVIDER_IDS)
    assert [item for item, label in labels.items() if label == "local"] == [PROVIDER_LOCAL]


def test_a_legacy_record_is_read_as_stored_and_counted_apart() -> None:
    """Written before this change: a Gemini deciding attempt under scope ``local``."""

    legacy = {
        "planner_provider": "local",
        "attempt_sequence": ["local:normal:succeeded"],
        "deciding_scope": "local",
        "deciding_provider": "gemini",
    }
    honest_local = {**legacy, "deciding_provider": "local"}
    retired_local = {**legacy, "deciding_provider": "qwen-requirement-planner"}
    unknown_id = {**legacy, "deciding_provider": "some-other-id"}
    new_gemini = {**legacy, "planner_provider": "gemini", "deciding_scope": "gemini"}
    summary = summarize_attributions([legacy, honest_local, retired_local, unknown_id, new_gemini])
    assert summary["legacy_scope_mislabelled"] == 1
    # The counter never moves the reconciled totals: the stored labels are summed as stored.
    assert summary["by_provider"]["local"] == 4
    assert summary["by_provider"]["gemini"] == 1
    assert sum(summary["by_provider"].values()) == summary["jobs_total"] == 5
    assert legacy == {  # untouched by the read
        "planner_provider": "local",
        "attempt_sequence": ["local:normal:succeeded"],
        "deciding_scope": "local",
        "deciding_provider": "gemini",
    }


# ----------------------------------------------------------------------------- the arm label

HAIKU_ARM = VlmArm(ARM_HAIKU_PRIMARY, "412", "arm", 60, ())
ARM_CALL = "escalation:normal:succeeded"


def row(provider: str, *entries: str, **fields: Any) -> dict[str, Any]:
    return {
        "planner_attribution": {
            "planner_provider": provider,
            "attempt_sequence": list(entries),
            **fields,
        }
    }


@pytest.mark.parametrize(
    "entry",
    ["gemini:normal:rate_limited", "gemini:fallback:schema_failure", "local:normal:succeeded"],
)
def test_a_failed_non_claude_attempt_in_the_haiku_arm_is_planner_not_claude(entry: str) -> None:
    assert row_arm_label(HAIKU_ARM, row("none", entry)) == (ARM_DEFAULT_ROUTE, "planner_not_claude")


def test_a_claude_only_sequence_is_still_route_not_primary() -> None:
    assert row_arm_label(HAIKU_ARM, row("claude_haiku")) == (ARM_DEFAULT_ROUTE, "route_not_primary")
    assert row_arm_label(HAIKU_ARM, row("claude_haiku", "claude:normal:succeeded")) == (
        ARM_DEFAULT_ROUTE,
        "route_not_primary",
    )


@pytest.mark.parametrize("deciding", ["gemini", "local", 5, "claude_haiku", ""])
def test_a_gemini_call_through_the_arm_route_is_never_the_haiku_arm(deciding: Any) -> None:
    failed = row("none", "escalation:normal:rate_limited", deciding_provider=deciding)
    assert row_arm_label(HAIKU_ARM, failed) == (ARM_DEFAULT_ROUTE, "planner_not_claude")
    succeeded = row("gemini", ARM_CALL, deciding_provider=deciding)
    assert row_arm_label(HAIKU_ARM, succeeded) == (ARM_DEFAULT_ROUTE, "planner_not_claude")
    # A succeeded Claude-labelled row is also refused when the deciding attempt was not Claude.
    claude_label = row("claude_haiku", ARM_CALL, deciding_provider=deciding)
    assert row_arm_label(HAIKU_ARM, claude_label)[0] == ARM_DEFAULT_ROUTE


@pytest.mark.parametrize("deciding", [PROVIDER_CLAUDE, "claude-api", None])
def test_a_claude_arm_call_stays_the_haiku_arm_with_the_deciding_provider_claude_or_absent(
    deciding: Any,
) -> None:
    fields = {} if deciding is None else {"deciding_provider": deciding}
    assert row_arm_label(HAIKU_ARM, row("claude_haiku", ARM_CALL, **fields)) == (
        ARM_HAIKU_PRIMARY,
        None,
    )
    assert row_arm_label(HAIKU_ARM, row("none", "escalation:normal:rate_limited", **fields)) == (
        ARM_HAIKU_PRIMARY,
        None,
    )


def test_a_default_route_run_keeps_a_non_claude_failure_without_a_conflict() -> None:
    default_arm = VlmArm(ARM_DEFAULT_ROUTE, None, None, None, ())
    failed = row("none", "escalation:normal:rate_limited", deciding_provider="gemini")
    assert row_arm_label(default_arm, failed) == (ARM_DEFAULT_ROUTE, None)
