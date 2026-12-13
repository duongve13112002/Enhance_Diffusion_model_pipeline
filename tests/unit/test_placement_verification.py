"""Decision 502 (R-261): an automatic ADD placement passes only after an independent check.

The judge is pure, so its invariant is tested on plain facts: a placement is verified exactly
when every condition holds (``test_verified_iff_every_condition_holds``), and no single failed
condition, identity variant or malformed input ever verifies. Doubles here are labelled
test-only stand-ins; nothing is live VLM or editor evidence.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import placement_verification as pv
from image_correction.result_gate import FULL_PASS_REASONS, FinalResultStatus
from image_correction.verification_contracts import VerificationProvenance

SHA = "c" * 64
PLACER = ("local", "qwen35-2b")
HAIKU = ("claude", "claude-haiku-5-5")
POLICY = pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*HAIKU),))
UNVERIFIED = pv.PlacementVerificationPolicy("unverified", ())


def verifier_facts(**changes: Any) -> pv.VerifierFacts:
    values: dict[str, Any] = {
        "planner": PLACER,
        "verifier": HAIKU,
        "members": (HAIKU,),
        "relation": "different_provider",
        "independent": True,
        "live": True,
        "candidate_sha256": SHA,
    }
    values.update(changes)
    return pv.VerifierFacts(**values)


def check_facts(**changes: Any) -> pv.CheckFacts:
    values: dict[str, Any] = {
        "full_pass": True,
        "trusted": True,
        "decision_candidate_sha256": SHA,
        "requirements": (("q0", "satisfied"), ("q1", "satisfied")),
        "preservation": ("passed",),
        "required_ids": ("q0", "q1"),
        "plan_bound": True,
    }
    values.update(changes)
    return pv.CheckFacts(**values)


def judge(**changes: Any) -> pv.PlacementJudgement:
    values: dict[str, Any] = {
        "policy": POLICY,
        "placers": frozenset({PLACER}),
        "verifier": verifier_facts(),
        "checks": check_facts(),
    }
    values.update(changes)
    return pv.judge_placement_verification(**values)


def test_e1_an_independent_listed_verifier_with_every_check_satisfied_verifies() -> None:
    judgement = judge()
    assert judgement.verified and judgement.reasons == ()
    evidence = judgement.evidence
    assert evidence is not None
    record = evidence.record()
    assert record["schema"] == pv.PLACEMENT_VERIFICATION_SCHEMA
    assert record["placers"] == [list(PLACER)]
    assert record["verifier"] == list(HAIKU) and record["listed_as"] == list(HAIKU)
    assert record["candidate_sha256"] == SHA
    assert record["checked_requirement_ids"] == ["q0", "q1"]


REFUSALS: dict[str, tuple[dict[str, Any], str]] = {
    # E2/E5: no policy, an unverified policy, or no report at all.
    "policy_none": ({"policy": None}, pv.REASON_POLICY_UNVERIFIED),
    "policy_unverified": ({"policy": UNVERIFIED}, pv.REASON_POLICY_UNVERIFIED),
    "report_missing": ({"verifier": None}, pv.REASON_VERIFICATION_MISSING),
    "checks_missing": ({"checks": None}, pv.REASON_VERIFICATION_MISSING),
    # PL-1/PL-3: no frozen answerer set, or a report built for another planner (E9, PL-17).
    "placers_none": ({"placers": None}, pv.REASON_IDENTITY_UNBOUND),
    "placers_empty": ({"placers": frozenset()}, pv.REASON_IDENTITY_UNBOUND),
    "forged_planner_model": (
        {"verifier": verifier_facts(planner=("local", "other-planner"))},
        pv.REASON_IDENTITY_UNBOUND,
    ),
    "forged_planner_provider": (
        {"verifier": verifier_facts(planner=("claude", PLACER[1]))},
        pv.REASON_IDENTITY_UNBOUND,
    ),
    # E3: the same model, however the report labels it.
    "relation_same_model": (
        {"verifier": verifier_facts(relation="same_model")},
        pv.REASON_NOT_INDEPENDENT,
    ),
    "flag_not_independent": (
        {"verifier": verifier_facts(independent=False)},
        pv.REASON_NOT_INDEPENDENT,
    ),
    "replayed_evidence": ({"verifier": verifier_facts(live=False)}, pv.REASON_NOT_INDEPENDENT),
    "verifier_is_the_placer": (
        {
            "verifier": verifier_facts(
                verifier=("claude", PLACER[1]), members=(("claude", PLACER[1]),)
            )
        },
        pv.REASON_NOT_INDEPENDENT,
    ),
    "first_member_is_not_the_verifier": (
        {"verifier": verifier_facts(members=(("claude", "claude-sonnet-5-5"), HAIKU))},
        pv.REASON_NOT_INDEPENDENT,
    ),
    "no_members": ({"verifier": verifier_facts(members=())}, pv.REASON_NOT_INDEPENDENT),
    # E10: a merged escalation whose local member is the placer.
    "merged_member_is_the_placer": (
        {"verifier": verifier_facts(members=(HAIKU, PLACER))},
        pv.REASON_NOT_INDEPENDENT,
    ),
    # E4/E6: a verifier the profile does not list, alone or as a merged member.
    "verifier_not_listed": (
        {
            "verifier": verifier_facts(
                verifier=("claude", "claude-sonnet-5-5"), members=(("claude", "claude-sonnet-5-5"),)
            )
        },
        pv.REASON_VERIFIER_NOT_LISTED,
    ),
    "merged_member_not_listed": (
        {"verifier": verifier_facts(members=(HAIKU, ("local", "other-local")))},
        pv.REASON_VERIFIER_NOT_LISTED,
    ),
    "provider_not_listed": (
        {
            "verifier": verifier_facts(
                verifier=("gemini", HAIKU[1]), members=(("gemini", HAIKU[1]),)
            )
        },
        pv.REASON_VERIFIER_NOT_LISTED,
    ),
    # P5: the result gate and the report.
    # F4: an id the placer called not applicable that the independent report does not confirm.
    "placer_not_applicable_unconfirmed": (
        {
            "checks": check_facts(
                requirements=(("q0", "satisfied"), ("q1", "not_applicable")),
                placer_not_applicable=("q1",),
            )
        },
        pv.REASON_UNCONFIRMED_NOT_APPLICABLE,
    ),
    "placer_not_applicable_violated": (
        {
            "checks": check_facts(
                requirements=(("q0", "satisfied"), ("q1", "violated")),
                placer_not_applicable=("q1",),
            )
        },
        pv.REASON_UNCONFIRMED_NOT_APPLICABLE,
    ),
    "advisory_pass": ({"checks": check_facts(full_pass=False)}, pv.REASON_VERIFICATION_INCOMPLETE),
    "untrusted_evidence": (
        {"checks": check_facts(trusted=False)},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "decision_without_candidate": (
        {"checks": check_facts(decision_candidate_sha256=None)},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "other_candidate": (
        {"checks": check_facts(decision_candidate_sha256="d" * 64)},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "requirement_violated": (
        {"checks": check_facts(requirements=(("q0", "satisfied"), ("q1", "violated")))},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "requirement_unverifiable": (
        {"checks": check_facts(requirements=(("q0", "satisfied"), ("q1", "unverifiable")))},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "status_spelled_differently": (
        {"checks": check_facts(requirements=(("q0", "satisfied"), ("q1", "Satisfied")))},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    # PL-7: nothing to check is never a pass.
    "empty_report": ({"checks": check_facts(requirements=())}, pv.REASON_VERIFICATION_INCOMPLETE),
    "empty_required_set": (
        {"checks": check_facts(required_ids=())},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "no_preservation_check": (
        {"checks": check_facts(preservation=())},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "preservation_failed": (
        {"checks": check_facts(preservation=("passed", "failed"))},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    # PL-9: the second kind has no row in the report.
    "second_kind_missing_from_report": (
        {
            "checks": check_facts(
                requirements=(("q0", "satisfied"), ("q1", "satisfied")),
                required_ids=("q0", "q1", "q2"),
            )
        },
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    # PL-8: a repeated id, whichever way the statuses fall.
    "duplicate_report_id": (
        {
            "checks": check_facts(
                requirements=(("q0", "satisfied"), ("q1", "satisfied"), ("q1", "violated"))
            )
        },
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "duplicate_report_id_both_satisfied": (
        {
            "checks": check_facts(
                requirements=(("q0", "satisfied"), ("q1", "satisfied"), ("q1", "satisfied"))
            )
        },
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "duplicate_required_id": (
        {"checks": check_facts(required_ids=("q0", "q1", "q1"))},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
    "plan_not_bound_to_the_ledger": (
        {"checks": check_facts(plan_bound=False)},
        pv.REASON_VERIFICATION_INCOMPLETE,
    ),
}


@pytest.mark.parametrize("name", sorted(REFUSALS))
def test_every_single_failed_condition_is_refused_with_its_closed_reason(name: str) -> None:
    changes, reason = REFUSALS[name]
    judgement = judge(**changes)
    assert not judgement.verified and judgement.evidence is None
    assert judgement.reasons == (reason,)
    assert reason in pv.PLACEMENT_VERIFICATION_REASONS


def test_an_independent_policy_without_a_listed_verifier_cannot_be_built() -> None:
    # E4: a profile that could never pass is refused, not silently accepted.
    with pytest.raises(ValueError, match="listed verifier"):
        pv.PlacementVerificationPolicy("independent", ())
    with pytest.raises(ValueError):
        pv.PlacementVerificationPolicy("trusted", ())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        pv.PlacementVerificationPolicy(
            "independent",
            [pv.ListedVerifier(*HAIKU)],  # type: ignore[arg-type]
        )


def test_a_judgement_is_either_verified_with_evidence_or_refused_by_a_known_reason() -> None:
    with pytest.raises(ValueError):
        pv.PlacementJudgement(())
    with pytest.raises(ValueError):
        pv.PlacementJudgement(("placement_verified_by_magic",))
    verified = judge().evidence
    with pytest.raises(ValueError):
        pv.PlacementJudgement((pv.REASON_NOT_INDEPENDENT,), verified)


# PL-1/PL-2: the placer is the set of every model that answered a placement call.


def test_the_verifier_must_differ_from_every_member_of_the_answerer_set() -> None:
    escalated = frozenset({PLACER, HAIKU})
    judgement = judge(placers=escalated)
    assert judgement.reasons == (pv.REASON_NOT_INDEPENDENT,)
    other = ("claude", "claude-sonnet-5-5")
    policy = pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*other),))
    assert judge(
        policy=policy, placers=escalated, verifier=verifier_facts(verifier=other, members=(other,))
    ).verified


def test_one_differing_member_of_several_calls_decides() -> None:
    later_call = ("local", "qwen35-2b-instruct")
    placers = frozenset({PLACER, later_call})
    policy = pv.PlacementVerificationPolicy(
        "independent", (pv.ListedVerifier("local", later_call[1]),)
    )
    verifier = verifier_facts(
        verifier=("local", later_call[1]),
        members=(("local", later_call[1]),),
        relation="same_provider_different_model",
    )
    assert judge(policy=policy, placers=placers, verifier=verifier).reasons == (
        pv.REASON_NOT_INDEPENDENT,
    )


# PL-4: look-alike ids.


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(char) + 0xFEE0) if "!" <= char <= "~" else char for char in text)


VARIANTS = {
    "upper": str.upper,
    "swapcase": str.swapcase,
    "trailing_space": lambda text: text + " ",
    "leading_space": lambda text: " " + text,
    "trailing_newline": lambda text: text + "\n",
    "zero_width_space": lambda text: text[:3] + "​" + text[3:],
    "fullwidth": _fullwidth,
    "inner_space": lambda text: text[:2] + " " + text[2:],
}


def _verified_as(model: str) -> pv.PlacementJudgement:
    """The judge when the profile lists exactly ``model`` and the report names it."""

    listed = ("claude", model)
    return judge(
        policy=pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*listed),)),
        verifier=verifier_facts(verifier=listed, members=(listed,)),
    )


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_case_width_and_spacing_variants_of_the_placer_id_are_the_placer(name: str) -> None:
    judgement = _verified_as(VARIANTS[name](PLACER[1]))
    assert not judgement.verified
    assert judgement.reasons == (pv.REASON_NOT_INDEPENDENT,)


def test_a_homoglyph_of_the_placer_id_is_never_listed() -> None:
    # Cyrillic small ie (U+0435) for Latin ``e``: a different string, so only a profile entry
    # could name it, and the load-time grammar refuses non-ASCII ids (config tests below).
    look_alike = PLACER[1].replace("e", chr(0x435))
    assert look_alike != PLACER[1]
    judgement = judge(
        verifier=verifier_facts(verifier=("claude", look_alike), members=(("claude", look_alike),))
    )
    assert judgement.reasons == (pv.REASON_VERIFIER_NOT_LISTED,)


def test_a_listed_alias_of_the_placer_weights_is_the_documented_admin_residual() -> None:
    # Decision 457: a quantisation or family alias is a wrong model choice by the administrator,
    # not something source can know. This pins the residual instead of hiding it.
    assert _verified_as("qwen35-2b-q4-k-m").verified


@given(
    base=st.from_regex(r"[a-z0-9][a-z0-9.-]{2,30}", fullmatch=True),
    variant=st.sampled_from(sorted(VARIANTS)),
)
def test_property_no_spelling_variant_of_a_placer_model_is_independent(
    base: str, variant: str
) -> None:
    changed = VARIANTS[variant](base)
    listed = ("claude", changed)
    judgement = pv.judge_placement_verification(
        policy=pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*listed),)),
        placers=frozenset({("local", base)}),
        verifier=verifier_facts(planner=("local", base), verifier=listed, members=(listed,)),
        checks=check_facts(),
    )
    assert not judgement.verified
    assert judgement.reasons == (pv.REASON_NOT_INDEPENDENT,)


def test_the_normal_form_ignores_case_width_spacing_and_format_characters() -> None:
    spaced = "Qwen 3.5​-2B"
    fullwidth = _fullwidth("qwen3.5-2b")
    assert pv.normalized_model_id(spaced) == pv.normalized_model_id(fullwidth)
    assert pv.normalized_model_id("qwen35-2b") != pv.normalized_model_id("qwen35-2c")


# The invariant as an iff over independently drawn facts.

IDENTITIES = st.sampled_from(
    [PLACER, HAIKU, ("local", "other"), ("gemini", "judge"), ("claude", "claude-sonnet-5-5")]
)
STATUSES = st.sampled_from(["satisfied", "violated", "unverifiable", "not_applicable", "Satisfied"])
# T-PLACE-NA: the kinds a profile may list (negative and count are refused by the policy itself).
EXEMPTABLE_KINDS = ["global", "attribute", "entity", "event"]
ALL_KINDS = st.sampled_from([*EXEMPTABLE_KINDS, "negative", "count", "relation", "identity"])
EVIDENCE = st.sampled_from(["", "   ", chr(0x200B), "\t\n", "The mood is not shown."])


@st.composite
def drawn_inputs(draw: Any) -> dict[str, Any]:
    placers = draw(st.one_of(st.none(), st.frozensets(IDENTITIES, max_size=3)))
    listed = draw(st.lists(IDENTITIES, max_size=3, unique=True))
    policy_kind = draw(st.sampled_from(["independent", "unverified", "none"]))
    na_kinds = frozenset(draw(st.sets(st.sampled_from(EXEMPTABLE_KINDS))))
    if policy_kind == "none":
        policy = None
    elif policy_kind == "unverified":
        policy = pv.PlacementVerificationPolicy(
            "unverified", tuple(pv.ListedVerifier(*item) for item in listed), na_kinds
        )
    else:
        policy = (
            pv.PlacementVerificationPolicy(
                "independent", tuple(pv.ListedVerifier(*item) for item in listed), na_kinds
            )
            if listed
            else None
        )
    members = tuple(draw(st.lists(IDENTITIES, max_size=2)))
    verifier = None
    if draw(st.booleans()):
        verifier = pv.VerifierFacts(
            planner=draw(IDENTITIES),
            verifier=draw(IDENTITIES),
            members=members,
            relation=draw(
                st.sampled_from(
                    ["same_model", "same_provider_different_model", "different_provider"]
                )
            ),
            independent=draw(st.booleans()),
            live=draw(st.booleans()),
            candidate_sha256=draw(st.sampled_from([SHA, "d" * 64])),
        )
    checks = None
    if draw(st.booleans()):
        ids = draw(st.lists(st.sampled_from(["q0", "q1", "q2"]), max_size=4))
        checks = pv.CheckFacts(
            full_pass=draw(st.booleans()),
            trusted=draw(st.booleans()),
            decision_candidate_sha256=draw(st.sampled_from([SHA, "d" * 64, None])),
            requirements=tuple((key, draw(STATUSES)) for key in ids),
            preservation=tuple(
                draw(st.lists(st.sampled_from(["passed", "failed", "unverifiable"]), max_size=2))
            ),
            required_ids=tuple(draw(st.lists(st.sampled_from(["q0", "q1", "q2"]), max_size=3))),
            plan_bound=draw(st.booleans()),
            placer_not_applicable=tuple(
                draw(st.lists(st.sampled_from(["q0", "q1", "q2"]), max_size=2))
            ),
            kinds=tuple(
                (key, draw(ALL_KINDS)) for key in ("q0", "q1", "q2") if draw(st.booleans())
            ),
            evidence=tuple((key, draw(EVIDENCE)) for key in ids),
            frozen_open=tuple(draw(st.lists(st.sampled_from(["q0", "q1", "q2"]), max_size=3))),
            automatic_boxes=draw(st.booleans()),
        )
    return {"policy": policy, "placers": placers, "verifier": verifier, "checks": checks}


def _visible(text: str) -> bool:
    return any(not char.isspace() and char != chr(0x200B) for char in text)


def _oracle(policy, placers, verifier, checks) -> bool:  # type: ignore[no-untyped-def]
    """The invariant P3-P6 restated without the judge's control flow."""

    if policy is None or policy.pass_policy != "independent" or verifier is None or checks is None:
        return False
    if not placers or verifier.planner not in placers:
        return False
    if not verifier.members or verifier.members[0] != verifier.verifier:
        return False
    if verifier.relation == "same_model" or not verifier.independent or not verifier.live:
        return False
    placing = {pv.normalized_model_id(item[1]) for item in placers}
    if any(pv.normalized_model_id(item[1]) in placing for item in verifier.members):
        return False
    listed = {(item.provider_id, item.model_id) for item in policy.verifiers}
    if any(item not in listed for item in verifier.members):
        return False
    by_id = dict(checks.requirements)
    kinds = dict(checks.kinds)
    notes = dict(checks.evidence)

    def own_verdict(key: str) -> bool:
        # T-PLACE-NA: the whole allowlist of a placer-not_applicable id the verifier judged itself.
        return (
            by_id.get(key) == "not_applicable"
            and key in checks.placer_not_applicable
            and key in checks.frozen_open
            and kinds.get(key) in policy.not_applicable_kinds
            and _visible(notes.get(key, ""))
            and checks.automatic_boxes
            and verifier.relation == "different_provider"
            and verifier.verifier not in placers
            and not any(item in placers for item in verifier.members)
        )

    return (
        checks.full_pass
        and checks.trusted
        and checks.decision_candidate_sha256 == verifier.candidate_sha256
        and len(by_id) == len(checks.requirements)
        and checks.plan_bound
        and bool(checks.required_ids)
        and len(set(checks.required_ids)) == len(checks.required_ids)
        and all(by_id.get(key) == "satisfied" or own_verdict(key) for key in checks.required_ids)
        and bool(checks.preservation)
        and all(item == "passed" for item in checks.preservation)
    )


@given(drawn_inputs())
def test_verified_iff_every_condition_holds(inputs: dict[str, Any]) -> None:
    judgement = pv.judge_placement_verification(**inputs)
    assert judgement.verified == _oracle(**inputs)
    assert judgement.verified == (judgement.evidence is not None) == (not judgement.reasons)
    assert all(item in pv.PLACEMENT_VERIFICATION_REASONS for item in judgement.reasons)


MUTATORS = [changes for changes, _ in REFUSALS.values()]


@given(st.lists(st.sampled_from(range(len(MUTATORS))), min_size=1, max_size=4))
def test_property_failing_any_condition_never_yields_a_pass(picked: list[int]) -> None:
    # Monotone: from the passing base, applying any non-empty set of failures stays refused.
    merged: dict[str, Any] = {}
    for index in picked:
        merged.update(MUTATORS[index])
    assert not judge(**merged).verified


# check_facts: the required set comes from stored evidence, never from prompt text.


def _decision(**changes: Any) -> Any:
    values: dict[str, Any] = {
        "status": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        "reason_codes": FULL_PASS_REASONS,
        "advisory_check_ids": (),
        "trusted_visual_evidence": True,
        "candidate_retained_sha256": SHA,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def _visual(
    checks: dict[str, str] | list[tuple[str, str]],
    preservation: tuple[str, ...] = ("passed",),
    evidence: dict[str, str] | None = None,
) -> Any:
    items = checks.items() if isinstance(checks, dict) else checks
    notes = evidence or {}
    return SimpleNamespace(
        payload=SimpleNamespace(
            checks=[
                SimpleNamespace(
                    requirement_id=key,
                    status=SimpleNamespace(value=status),
                    evidence=notes.get(key, "The candidate shows it."),
                )
                for key, status in items
            ],
            preservation_checks=[
                SimpleNamespace(status=SimpleNamespace(value=status)) for status in preservation
            ],
        )
    )


REQUIREMENTS = [
    {"id": "e", "status": "satisfied", "kind": "entity"},
    {"id": "c", "status": "violated", "kind": "count"},
    {"id": "r", "status": "violated", "kind": "relation"},
]
EDITS = [{"operation": "add", "requirement_ids": ["c", "r"]}]
KINDS = {"e": "entity", "c": "count", "r": "relation"}


def _facts(**changes: Any) -> pv.CheckFacts | None:
    values: dict[str, Any] = {
        "decision": _decision(),
        "visual": _visual({"e": "satisfied", "c": "satisfied", "r": "satisfied"}),
        "stored_requirements": REQUIREMENTS,
        "stored_edits": EDITS,
        "ledger_kinds": KINDS,
    }
    values.update(changes)
    return pv.check_facts(**values)


def test_check_facts_reads_the_gate_decision_and_every_status() -> None:
    facts = _facts()
    assert facts == pv.CheckFacts(
        full_pass=True,
        trusted=True,
        decision_candidate_sha256=SHA,
        requirements=(("e", "satisfied"), ("c", "satisfied"), ("r", "satisfied")),
        preservation=("passed",),
        required_ids=("e", "c", "r"),
        plan_bound=True,
        kinds=(("e", "entity"), ("c", "count"), ("r", "relation")),
        evidence=(
            ("e", "The candidate shows it."),
            ("c", "The candidate shows it."),
            ("r", "The candidate shows it."),
        ),
    )
    assert judge(checks=facts, verifier=verifier_facts()).reasons == ()


def test_the_prompt_never_reaches_check_facts() -> None:
    # PL-10: clause presence is the ledger's relation or count kind, whatever language the
    # prompt is in; no parameter carries prompt text for a regex to read.
    assert "prompt" not in " ".join(inspect.signature(pv.check_facts).parameters)


def test_a_vietnamese_location_clause_is_demanded_from_the_ledger_not_the_prompt() -> None:
    # "đặt một cái đèn ở góc phòng": the relation requirement is in the ledger whatever the
    # language, so a report that omits it, or a plan that marks it not applicable, is refused.
    omitted = _facts(visual=_visual({"e": "satisfied", "c": "satisfied"}))
    assert omitted is not None
    assert judge(checks=omitted).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)
    hidden = [dict(item) for item in REQUIREMENTS]
    hidden[2]["status"] = "not_applicable"
    evaded = _facts(
        stored_requirements=hidden, visual=_visual({"e": "satisfied", "c": "satisfied"})
    )
    assert evaded is not None and evaded.plan_bound and evaded.required_ids == ("e", "c", "r")
    assert judge(checks=evaded).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


@pytest.mark.parametrize("kind", ["count", "relation"])
def test_a_ledger_count_or_relation_clause_marked_not_applicable_stays_required(
    kind: str,
) -> None:
    plan = [dict(item) for item in REQUIREMENTS]
    marked = [item["id"] for item in plan if item["kind"] == kind]
    for item in plan:
        if item["kind"] == kind:
            item["status"] = "not_applicable"
    facts = _facts(
        stored_requirements=plan, stored_edits=[{"operation": "add", "requirement_ids": ["c"]}]
    )
    assert facts is not None and facts.plan_bound
    assert facts.required_ids == ("e", "c", "r")
    assert facts.placer_not_applicable == tuple(marked)
    assert judge(checks=facts).verified


@pytest.mark.parametrize(
    "changes",
    [
        {"ledger_kinds": {"e": "entity", "c": "count"}},
        {"ledger_kinds": {**KINDS, "x": "entity"}},
        {"stored_edits": []},
        {"stored_edits": [{"operation": "replace", "requirement_ids": ["c"]}]},
        {"stored_edits": [{"operation": "add", "requirement_ids": ["zz"]}]},
        {"stored_requirements": [*REQUIREMENTS, {"id": "c", "status": "violated"}]},
    ],
    ids=[
        "plan_has_more",
        "ledger_has_more",
        "no_edits",
        "no_add_edit",
        "edit_names_unknown",
        "duplicate_plan_id",
    ],
)
def test_the_stored_plan_must_cover_exactly_the_ledger_and_an_add_edit(
    changes: dict[str, Any],
) -> None:
    facts = _facts(**changes)
    assert facts is not None and not facts.plan_bound
    assert judge(checks=facts).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_an_add_edit_of_each_kind_is_checked_when_the_plan_has_two_kinds() -> None:
    # PL-9: a lamp and a plant; the report that dropped the plant is refused.
    plan = [
        {"id": "lamp", "status": "violated"},
        {"id": "plant", "status": "violated"},
    ]
    kinds = {"lamp": "entity", "plant": "entity"}
    edits = [
        {"operation": "add", "requirement_ids": ["lamp"]},
        {"operation": "add", "requirement_ids": ["plant"]},
    ]
    both = _facts(
        visual=_visual({"lamp": "satisfied", "plant": "satisfied"}),
        stored_requirements=plan,
        stored_edits=edits,
        ledger_kinds=kinds,
    )
    assert both is not None and judge(checks=both).verified
    dropped = _facts(
        visual=_visual({"lamp": "satisfied"}),
        stored_requirements=plan,
        stored_edits=edits,
        ledger_kinds=kinds,
    )
    assert dropped is not None and judge(checks=dropped).reasons == (
        pv.REASON_VERIFICATION_INCOMPLETE,
    )


KINDS_OF_REQUIREMENT = (
    "entity",
    "attribute",
    "count",
    "identity",
    "relation",
    "event",
    "global",
    "negative",
)


@pytest.mark.parametrize("kind", KINDS_OF_REQUIREMENT)
def test_a_requirement_of_any_kind_the_placer_marks_not_applicable_is_never_exempt(
    kind: str,
) -> None:
    # F1/F4: the status is the placing model's own answer, so it cannot remove a requirement
    # ("no plant", a second object kind, "red", ...) from the independent check; it neither
    # unbinds the plan, and the independent report has to confirm it ``satisfied``.
    plan = [{"id": "lamp", "status": "violated"}, {"id": "extra", "status": "not_applicable"}]
    kinds = {"lamp": "entity", "extra": kind}
    edits = [{"operation": "add", "requirement_ids": ["lamp"]}]

    def facts_for(reported: Any) -> pv.CheckFacts:
        built = _facts(
            visual=_visual(reported),
            stored_requirements=plan,
            stored_edits=edits,
            ledger_kinds=kinds,
        )
        assert built is not None and built.plan_bound
        assert built.required_ids == ("lamp", "extra")
        assert built.placer_not_applicable == ("extra",)
        return built

    assert judge(checks=facts_for({"lamp": "satisfied", "extra": "satisfied"})).verified
    for status in ("not_applicable", "violated", "unverifiable"):
        refused = judge(checks=facts_for({"lamp": "satisfied", "extra": status}))
        assert refused.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)
    # Dropped or duplicated in the report: a missing entry, not an unconfirmed one.
    for reported in (
        {"lamp": "satisfied"},
        [("lamp", "satisfied"), ("extra", "satisfied"), ("extra", "satisfied")],
    ):
        assert judge(checks=facts_for(reported)).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)
    # A failed ordinary requirement is a failed check even when the other id is unconfirmed.
    failed = judge(checks=facts_for({"lamp": "violated", "extra": "not_applicable"}))
    assert failed.reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_add_a_lamp_cozy_mood_passes_only_when_the_verifier_confirms_the_mood() -> None:
    # F4: "cozy mood" is not applicable to an image for the placer; it stays in the required set.
    plan = [{"id": "lamp", "status": "violated"}, {"id": "mood", "status": "not_applicable"}]
    kinds = {"lamp": "entity", "mood": "global"}
    edits = [{"operation": "add", "requirement_ids": ["lamp"]}]

    def judged(mood: str) -> pv.PlacementJudgement:
        facts = _facts(
            visual=_visual({"lamp": "satisfied", "mood": mood}),
            stored_requirements=plan,
            stored_edits=edits,
            ledger_kinds=kinds,
        )
        assert facts is not None
        return judge(checks=facts)

    passed = judged("satisfied")
    assert passed.verified and passed.evidence is not None
    assert passed.evidence.record()["checked_requirement_ids"] == ["lamp", "mood"]
    for other in ("not_applicable", "violated", "unverifiable"):
        assert judged(other).reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


@pytest.mark.parametrize(
    "status", ["waived", "skipped", "unsupported", "", "NOT_APPLICABLE", 3, None]
)
def test_a_stored_plan_status_outside_the_allowlist_is_unbound(status: Any) -> None:
    plan = [{"id": "lamp", "status": "violated"}, {"id": "extra", "status": status}]
    facts = _facts(
        visual=_visual({"lamp": "satisfied", "extra": "satisfied"}),
        stored_requirements=plan,
        stored_edits=[{"operation": "add", "requirement_ids": ["lamp"]}],
        ledger_kinds={"lamp": "entity", "extra": "negative"},
    )
    assert facts is not None and not facts.plan_bound
    assert judge(checks=facts).reasons == (pv.REASON_VERIFICATION_INCOMPLETE,)


def test_the_real_result_gate_passes_a_dismissed_requirement_but_the_placement_gate_names_it() -> (
    None
):
    # Reachability of F1 through the real gate: with the negative marked inapplicable in the
    # frozen registry, ``apply_result_gate`` gives the full pass although nobody checked it.
    # The pipeline then reports the id ``not_applicable`` (verification_contracts.py: an
    # inapplicable requirement must), so the placement gate names it as unconfirmed (F4).
    from test_result_gate import PRESERVATIONS, gate, visual_report

    from image_correction.result_gate import apply_result_gate
    from image_correction.verification_contracts import (
        FrozenRequirement,
        VerificationPayload,
        VerificationReport,
        VerificationValidationContext,
    )

    requirements = (
        FrozenRequirement(requirement_id="mandatory-1", mandatory=True, applicable=False),
        FrozenRequirement(requirement_id="optional-1", mandatory=False),
    )
    payload = VerificationPayload.validate_payload(
        {
            "schema_version": "0.5",
            "stage": "verify",
            "checks": [
                {
                    "requirement_id": "mandatory-1",
                    "status": "not_applicable",
                    "evidence": "Not applicable to an image.",
                },
                {"requirement_id": "optional-1", "status": "satisfied", "evidence": "Shown."},
            ],
            "preservation_checks": [
                {"preservation_id": "preserve-1", "status": "passed", "evidence": "Kept."}
            ],
            "new_issues": [],
            "uncertainties": [],
            "recommendation": "accept",
        },
        context=VerificationValidationContext(
            requirements=requirements, preservation_goals=PRESERVATIONS
        ),
    )
    report = VerificationReport(payload=payload, provenance=visual_report().provenance)
    decision = apply_result_gate(gate(report, requirements=requirements))
    assert decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    plan = [
        {"id": "mandatory-1", "status": "not_applicable"},
        {"id": "optional-1", "status": "violated"},
    ]
    facts = pv.check_facts(
        decision=decision,
        visual=report,
        stored_requirements=plan,
        stored_edits=[{"operation": "add", "requirement_ids": ["optional-1"]}],
        ledger_kinds={"mandatory-1": "negative", "optional-1": "entity"},
    )
    assert facts is not None and facts.full_pass and facts.plan_bound
    assert facts.placer_not_applicable == ("mandatory-1",)
    verifier = pv.verifier_facts(report.provenance)
    assert verifier is not None
    judgement = pv.judge_placement_verification(
        policy=pv.PlacementVerificationPolicy(
            "independent", (pv.ListedVerifier("gemini", "judge-model"),)
        ),
        placers=frozenset({("local", "planner-model")}),
        verifier=verifier,
        checks=facts,
    )
    assert judgement.reasons == (pv.REASON_UNCONFIRMED_NOT_APPLICABLE,)


PLAN_STATUS_DRAWS = (
    "satisfied",
    "violated",
    "unverifiable",
    "not_applicable",
    "waived",
    "skipped",
    "unsupported",
)


@st.composite
def ledgers_with_placer_statuses(draw: Any) -> dict[str, Any]:
    size = draw(st.integers(min_value=1, max_value=6))
    ids = [f"q{index}" for index in range(size)]
    kinds = {key: draw(st.sampled_from(KINDS_OF_REQUIREMENT)) for key in ids}
    plan = [{"id": key, "status": draw(st.sampled_from(PLAN_STATUS_DRAWS))} for key in ids]
    reported = [
        (key, draw(st.sampled_from(("satisfied", "violated", "unverifiable", "not_applicable"))))
        for key in ids
        if draw(st.booleans())
    ]
    if draw(st.booleans()) and reported:
        reported.append(reported[0])
    added = draw(st.lists(st.sampled_from([*ids, "zz"]), min_size=1, max_size=3, unique=True))
    return {"kinds": kinds, "plan": plan, "reported": reported, "added": added}


@given(ledgers_with_placer_statuses())
def test_property_verified_means_every_ledger_id_is_satisfied_in_the_independent_report(
    drawn: dict[str, Any],
) -> None:
    # F1/F4 invariant: whatever statuses the placer wrote into the plan (``not_applicable``
    # included), a verified placement has every ledger id reported exactly once and satisfied
    # by the independent report, and no status outside the allowlist.
    facts = _facts(
        visual=_visual(drawn["reported"]),
        stored_requirements=drawn["plan"],
        stored_edits=[{"operation": "add", "requirement_ids": drawn["added"]}],
        ledger_kinds=drawn["kinds"],
    )
    if facts is None or not judge(checks=facts).verified:
        return
    reported = [key for key, _ in drawn["reported"]]
    statuses = dict(drawn["reported"])
    assert all(item["status"] in PLAN_STATUS_DRAWS[:4] for item in drawn["plan"])
    for key in drawn["kinds"]:
        assert reported.count(key) == 1
        assert statuses[key] == "satisfied"


def test_an_advisory_pass_is_not_the_full_pass() -> None:
    advisory = _facts(decision=_decision(reason_codes=("advisory_checks_only",)))
    assert advisory is not None and not advisory.full_pass
    flagged = _facts(decision=_decision(advisory_check_ids=("q1",)))
    assert flagged is not None and not flagged.full_pass
    other = _facts(decision=_decision(status=FinalResultStatus.NOT_COMPLETED))
    assert other is not None and not other.full_pass


@pytest.mark.parametrize(
    "changes",
    [
        {"stored_requirements": [{"status": "violated"}]},
        {"stored_requirements": [{"id": 3, "status": "violated"}]},
        {"stored_edits": [{"requirement_ids": ["c"]}]},
        {"stored_edits": [{"operation": "add"}]},
        {"decision": None},
        {"visual": None},
    ],
    ids=[
        "no_id",
        "non_str_id",
        "edit_without_operation",
        "edit_without_ids",
        "no_decision",
        "no_visual",
    ],
)
def test_malformed_stored_input_answers_none_never_an_exception(changes: dict[str, Any]) -> None:
    assert _facts(**changes) is None


# verifier_facts reads identities and independence off the report's provenance.


def _provenance(**changes: Any) -> VerificationProvenance:
    values: dict[str, Any] = {
        "independence_scope": "model",
        "verifier_provider_id": "claude",
        "verifier_model_id": "claude-haiku-5-5",
        "verifier_runtime_revision": "anthropic-1.12.1",
        "planner_provider_id": "local",
        "planner_model_id": "qwen35-2b",
        "evidence_source": "live_service",
        "prompt_revision": "V06",
        "prompt_sha256": "a" * 64,
        "source_sha256": "b" * 64,
        "candidate_sha256": SHA,
    }
    values.update(changes)
    return VerificationProvenance(**values)


def test_verifier_facts_derive_relation_and_independence_from_the_identities() -> None:
    facts = pv.verifier_facts(_provenance())
    assert facts == verifier_facts()
    same = pv.verifier_facts(
        _provenance(verifier_provider_id="local", verifier_model_id="qwen35-2b")
    )
    assert same is not None and same.relation == "same_model" and not same.independent


def test_a_retired_provider_spelling_is_read_as_its_current_id() -> None:
    # PL-5: the stored spelling ``qwen`` is the ``local`` provider; compared as such.
    facts = pv.verifier_facts(_provenance(planner_provider_id="qwen"))
    assert facts is not None and facts.planner == PLACER


def test_replayed_evidence_is_not_live() -> None:
    facts = pv.verifier_facts(_provenance(evidence_source="reviewed_replay", replay_reviewed=True))
    assert facts is not None and not facts.live


@pytest.mark.parametrize("field", ["verifier_provider_id", "planner_provider_id"])
def test_an_unknown_provider_answers_none_not_an_exception(field: str) -> None:
    double = SimpleNamespace(
        planner_provider_id="local",
        planner_model_id="qwen35-2b",
        verifier_provider_id="claude",
        verifier_model_id="claude-haiku-5-5",
        escalation=None,
        relation="different_provider",
        is_independent_from_planner=True,
        evidence_source=None,
        replay_reviewed=False,
        candidate_sha256=SHA,
    )
    setattr(double, field, "not-a-provider")
    assert pv.verifier_facts(double) is None  # type: ignore[arg-type]


def test_a_merged_escalation_counts_the_local_member_too() -> None:
    from image_correction.verification_contracts import VerificationEvidenceSource

    local = SimpleNamespace(verifier_provider_id="local", verifier_model_id="qwen35-2b")
    double = SimpleNamespace(
        planner_provider_id="local",
        planner_model_id="qwen35-2b",
        verifier_provider_id="claude",
        verifier_model_id="claude-haiku-5-5",
        escalation=SimpleNamespace(local_provenance=local),
        relation="different_provider",
        is_independent_from_planner=True,
        evidence_source=VerificationEvidenceSource.LIVE_SERVICE,
        replay_reviewed=False,
        candidate_sha256=SHA,
    )
    facts = pv.verifier_facts(double)  # type: ignore[arg-type]
    assert facts is not None and facts.members == (HAIKU, PLACER)
    assert judge(verifier=facts).reasons == (pv.REASON_NOT_INDEPENDENT,)


def test_attack_05_stored_placer_identities_requires_answerers_for_independent_check(
    tmp_path: Any,
) -> None:
    import hashlib
    import json
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from image_correction.automatic_placement import (
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        AutomaticPlacementRecord,
        encode_record,
    )
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobState,
        CorrectionJobStore,
        CorrectionStoreLimits,
    )

    root = Path(__file__).resolve().parents[2]
    store = CorrectionJobStore(
        root,
        tmp_path / "jobs.sqlite3",
        tmp_path / "artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=1000,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    from image_correction.config import load_runtime_settings
    from tests.unit.reviewed_placement_fixtures import placement_fixture

    dev_add_limits = load_runtime_settings("configs/dev.yaml", root).settings.correction
    assert dev_add_limits is not None and dev_add_limits.review.automatic_add is not None
    fx = placement_fixture("A3")
    raw = json.loads(fx.stopped_evidence_bytes)
    raw["placement_answerers"] = ["qwen35-2b"]
    bound_bytes = json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    job, _ = store.create_job(
        fx.proposal.parent_job_id,
        actor_id="actor-1",
        idempotency_key="atk-05-bound",
        request_sha256="1" * 64,
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    job = store.transition(job.job_id, CorrectionJobState.QUEUED, expected_etag=job.etag)
    job = store.transition(job.job_id, CorrectionJobState.PLANNING, expected_etag=job.etag)
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", bound_bytes
    )
    rec = AutomaticPlacementRecord(
        schema_version="correction-automatic-placement-v1",
        actor_id="automatic-mode",
        job_id=job.job_id,
        job_actor_id="actor-1",
        request_sha256="1" * 64,
        planning_evidence_sha256=hashlib.sha256(bound_bytes).hexdigest(),
        stopped_plan_sha256=raw["audit_plan_sha256"],
        plan_sha256="2" * 64,
        reply_sha256="3" * 64,
        source_sha256=fx.proposal.parent_request.source_sha256,
        source_width=8,
        source_height=8,
        config_sha256="4" * 64,
        policy_sha256="5" * 64,
        ledger_sha256=raw["ledger_sha256"],
        boxes=((250, 250, 750, 750),),
        host_region_id=None,
        service_id="sdxl",
        capability_id="cap",
        editor_seed=None,
        limits=dev_add_limits.review.automatic_add,
        auto_references_sha256="6" * 64,
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        AUTOMATIC_PLACEMENT_MEDIA_TYPE,
        encode_record(rec),
    )
    stored = pv.stored_placer_identities(store, job.job_id, route_index=0, service_id="sdxl")
    assert stored is not None and stored.placers == frozenset({PLACER})
    assert pv.judge_placement_verification(
        policy=POLICY, placers=stored.placers, verifier=verifier_facts(), checks=check_facts()
    ).verified
    assert pv.judge_placement_verification(
        policy=pv.PlacementVerificationPolicy("independent", (pv.ListedVerifier(*PLACER),)),
        placers=stored.placers,
        verifier=verifier_facts(verifier=PLACER, members=(PLACER,), relation="same_model"),
        checks=check_facts(),
    ).reasons == (pv.REASON_NOT_INDEPENDENT,)

    # Missing or empty placement_answerers returns None -> REASON_IDENTITY_UNBOUND.
    for index, bad_answerers in enumerate((None, [], ["other-model"])):
        bad_raw = dict(raw)
        if bad_answerers is None:
            bad_raw.pop("placement_answerers", None)
        else:
            bad_raw["placement_answerers"] = bad_answerers
        bad_bytes = json.dumps(bad_raw, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        bad_job, _ = store.create_job(
            f"{job.job_id}-bad-{index}",
            actor_id="actor-1",
            idempotency_key=f"atk-05-bad-{index}",
            request_sha256="1" * 64,
            candidate_review_mode="automatic",
            deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        bad_rec = rec.model_copy(
            update={
                "job_id": bad_job.job_id,
                "planning_evidence_sha256": hashlib.sha256(bad_bytes).hexdigest(),
            }
        )
        store.add_artifact(
            bad_job.job_id, CorrectionArtifactKind.PLANNING_EVIDENCE, "application/json", bad_bytes
        )
        store.add_artifact(
            bad_job.job_id,
            CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
            AUTOMATIC_PLACEMENT_MEDIA_TYPE,
            encode_record(bad_rec),
        )
        missing = pv.stored_placer_identities(
            store, bad_job.job_id, route_index=0, service_id="sdxl"
        )
        assert missing is None
        assert pv.judge_placement_verification(
            policy=POLICY,
            placers=None,
            verifier=verifier_facts(),
            checks=check_facts(),
        ).reasons == (pv.REASON_IDENTITY_UNBOUND,)
