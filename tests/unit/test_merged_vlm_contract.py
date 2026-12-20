"""Merged VLM contract: request render, strict reply validator, verdict application (M1).

R3-MERGED-VLM (R-261; decisions 358, 359, 406). Every reply here comes from the labelled
``MergedVlmDouble`` or a hand-built payload; nothing is live evidence of any model.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction import merged_vlm_contract as contract
from image_correction.merged_vlm_contract import (
    CONCEPT_VERDICTS,
    MERGED_VLM_CONTRACT_VERSION,
    MergedReplyError,
    MergedRequestError,
    MergedVlmLimits,
    RetrievedConcept,
    apply_merged_verdicts,
    build_merged_request,
    kept_concept_ids,
    parse_merged_reply,
    project_merged_reply_schema,
    render_merged_request,
    validate_merged_payload,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import PlannerAttemptKind, RequirementPlannerPayload
from image_correction.requirement_planner import render_requirement_planner_prompt_for_envelopes
from scripts import negation_vlm_spike as spike
from tests.support.merged_vlm_double import DoubleOutageError, MalformedKind, MergedVlmDouble

ROOT = Path(__file__).resolve().parents[2]
LIMITS = MergedVlmLimits(
    max_concepts_per_call=8, description_max_characters=40, max_reason_characters=60
)
MAX_BYTES = 65_536
EDIT_PROMPT = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"
CONCEPTS = (
    RetrievedConcept("ao_ngu_than_nam", "Áo ngũ thân nam", "x" * 100),
    RetrievedConcept("khan_dong", "Khăn đóng", "A traditional turban."),
)
GOLD = {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded"}


def envelope(text: str, role: PromptRole = PromptRole.ORIGINAL) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=role,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def request(
    *,
    plan_required: bool = True,
    concepts: tuple[RetrievedConcept, ...] = CONCEPTS,
    mode: Any = "edit",
    limits: MergedVlmLimits = LIMITS,
    text: str = EDIT_PROMPT,
) -> contract.MergedRequest:
    return build_merged_request(
        envelope(text),
        concepts,
        mode=mode,
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=plan_required,
        limits=limits,
    )


def reply_for(req: contract.MergedRequest, gold: dict[str, str] | None = None) -> dict[str, Any]:
    rendered = render_merged_request(req)
    return json.loads(MergedVlmDouble.oracle(gold or GOLD)(rendered))


def test_request_render_carries_the_prompt_as_data_and_bounds_descriptions() -> None:
    req = request(plan_required=False)
    rendered = render_merged_request(req)
    payload = json.loads(rendered.user_text)

    assert payload["prompt"] == EDIT_PROMPT
    assert payload["prompt_sha256"] == hashlib.sha256(EDIT_PROMPT.encode()).hexdigest()
    assert payload["concepts"][0] == {
        "concept_id": "ao_ngu_than_nam",
        "name": "Áo ngũ thân nam",
        "description": "x" * LIMITS.description_max_characters,
    }
    assert payload["target"] == {"family": "flux2", "max_prompt_tokens": 512}
    assert "segments" not in payload and "source_image" not in payload
    assert rendered.system_text == contract._SYSTEM_WITHOUT_PLAN
    assert not rendered.include_source_image
    again = render_merged_request(req)
    assert again.sha256 == rendered.sha256 and again.user_text == rendered.user_text


def test_request_render_with_plan_adds_segments_and_the_planner_rules() -> None:
    rendered = render_merged_request(request(plan_required=True))
    payload = json.loads(rendered.user_text)

    assert payload["segments"] == [{"segment": 0, "text": EDIT_PROMPT}]
    assert rendered.system_text.startswith(contract._SYSTEM_WITH_PLAN)
    assert (
        contract._PLANNER_RULES_HEAD.format(revision=contract.MERGED_PLANNER_WIRE_REVISION)
        in rendered.system_text
    )
    assert "coverage_complete" in rendered.system_text
    assert payload["original_prompt"] == EDIT_PROMPT
    assert payload["output_schema_revision"].endswith("requirement-planner-wire-v15")
    assert payload["output_schema"] == rendered.response_schema


def test_reply_schema_is_projected_per_request() -> None:
    without = project_merged_reply_schema(request(plan_required=False))
    with_plan = project_merged_reply_schema(request(plan_required=True))

    assert list(without["properties"]) == [
        "contract_version",
        "concepts",
        "prompt",
        "image_references",
        "intent",
    ]
    assert list(with_plan["properties"]) == [
        "contract_version",
        "plan",
        "concepts",
        "prompt",
        "image_references",
        "intent",
    ]
    assert with_plan["required"] == list(with_plan["properties"])
    plan = with_plan["properties"]["plan"]
    assert plan["required"] == [
        "requirements",
        "non_visual",
        "coverage_complete",
        "source_selectors",
    ]
    assert set(plan["properties"]) == {
        "requirements",
        "non_visual",
        "coverage_complete",
        "source_selectors",
        "clarification",
    }
    item = with_plan["properties"]["concepts"]["items"]
    assert list(item["properties"]) == ["concept_id", "reason", "verdict"]
    assert item["properties"]["concept_id"]["enum"] == ["ao_ngu_than_nam", "khan_dong"]
    assert item["properties"]["verdict"]["enum"] == list(CONCEPT_VERDICTS)
    assert item["properties"]["reason"]["maxLength"] == LIMITS.max_reason_characters
    assert with_plan["properties"]["concepts"]["minItems"] == 2
    assert with_plan["properties"]["concepts"]["maxItems"] == 2


def test_reply_schema_without_concepts_has_no_empty_enum() -> None:
    schema = project_merged_reply_schema(request(plan_required=False, concepts=()))
    assert schema["properties"]["concepts"] == {"type": "array", "maxItems": 0}


def test_request_build_refuses_instead_of_truncating_or_guessing() -> None:
    small = MergedVlmLimits(1, 40, 60)
    with pytest.raises(ValueError, match="max_concepts_per_call"):
        request(limits=small)
    with pytest.raises(ValueError, match="unique"):
        request(concepts=(CONCEPTS[0], CONCEPTS[0]))
    with pytest.raises(ValueError, match="edit or generate"):
        request(mode="repair")
    with pytest.raises(ValueError, match="original prompt"):
        build_merged_request(
            envelope(EDIT_PROMPT, PromptRole.ENHANCED),
            CONCEPTS,
            mode="edit",
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=LIMITS,
        )
    for family in ("", "Flux 2", "../x"):
        with pytest.raises(ValueError, match="family"):
            build_merged_request(
                envelope(EDIT_PROMPT),
                CONCEPTS,
                mode="edit",
                target_family=family,
                max_prompt_tokens=512,
                plan_required=False,
                limits=LIMITS,
            )
    with pytest.raises(ValueError, match="max_prompt_tokens"):
        build_merged_request(
            envelope(EDIT_PROMPT),
            CONCEPTS,
            mode="edit",
            target_family="flux2",
            max_prompt_tokens=0,
            plan_required=False,
            limits=LIMITS,
        )


@pytest.mark.parametrize("bad_id", ["", "-x", "a b", "a/b", "é", "x" * 65])
def test_a_concept_needs_a_safe_identifier_and_a_name(bad_id: str) -> None:
    with pytest.raises(ValueError, match="concept identifier"):
        RetrievedConcept(bad_id, "Name")
    with pytest.raises(ValueError, match="needs a name"):
        RetrievedConcept("ok", "   ")


def test_limits_must_be_positive_integers() -> None:
    for values in ((0, 1, 1), (1, 0, 1), (1, 1, 0), (True, 1, 1)):
        with pytest.raises(ValueError, match="positive integers"):
            MergedVlmLimits(*values)  # type: ignore[arg-type]


def test_oracle_reply_is_accepted_with_and_without_a_plan() -> None:
    for plan_required in (True, False):
        req = request(plan_required=plan_required)
        content = MergedVlmDouble.oracle(GOLD)(render_merged_request(req))
        reply = parse_merged_reply(content, req, max_response_bytes=MAX_BYTES)

        assert (reply.plan is not None) is plan_required
        assert isinstance(reply.plan, RequirementPlannerPayload) or reply.plan is None
        assert [(j.concept_id, j.verdict) for j in reply.judgements] == list(GOLD.items())
        assert reply.prompt == EDIT_PROMPT
        assert reply.sha256 == hashlib.sha256(content.encode()).hexdigest()


@pytest.mark.parametrize(
    "intent", [None, {}, {"complete": False, "identities": [], "variants": []}]
)
def test_missing_or_incomplete_intent_is_a_closed_reply_failure(intent: object) -> None:
    req = request(plan_required=False)
    payload = json.loads(MergedVlmDouble.oracle(GOLD)(render_merged_request(req)))
    if intent is None:
        payload.pop("intent")
    else:
        payload["intent"] = intent
    with pytest.raises(MergedReplyError, match="reply_keys"):
        parse_merged_reply(json.dumps(payload), req, max_response_bytes=MAX_BYTES)


@pytest.mark.parametrize(
    ("kind", "plan_required", "code"),
    [
        ("not_json", True, "not_json"),
        ("missing_concept", True, "concept_id_set"),
        ("extra_concept", True, "concept_id_set"),
        ("repeated_concept", True, "concept_id_set"),
        ("unknown_concept", True, "concept_id_set"),
        ("bad_verdict", True, "concept_verdict"),
        ("blank_reason", True, "concept_reason"),
        ("wrong_version", True, "contract_version"),
        ("plan_missing", True, "plan_missing"),
        ("plan_unexpected", False, "plan_unexpected"),
        ("extra_key", True, "reply_keys"),
    ],
)
def test_malformed_replies_are_refused_with_a_closed_code(
    kind: MalformedKind, plan_required: bool, code: str
) -> None:
    req = request(plan_required=plan_required)
    content = MergedVlmDouble.malformed(GOLD, kind)(render_merged_request(req))
    with pytest.raises(MergedReplyError) as caught:
        parse_merged_reply(content, req, max_response_bytes=MAX_BYTES)
    assert caught.value.code == code
    assert str(caught.value) == f"merged VLM reply refused: {code}"


def test_wire_level_refusals() -> None:
    req = request(plan_required=False)
    good = json.dumps(reply_for(req))
    duplicate = good.replace(
        f'"contract_version": "{MERGED_VLM_CONTRACT_VERSION}"',
        (
            f'"contract_version": "{MERGED_VLM_CONTRACT_VERSION}", '
            f'"contract_version": "{MERGED_VLM_CONTRACT_VERSION}"'
        ),
    )
    cases = {
        "duplicate key": (duplicate, "not_json"),
        "NaN": (good.replace('"double"', "NaN", 1), "not_json"),
        "array": ("[]", "not_json"),
        "empty": ("", "not_json"),
        "fence": ("```json\n" + good + "\n```", "not_json"),
    }
    for name, (content, code) in cases.items():
        with pytest.raises(MergedReplyError) as caught:
            parse_merged_reply(content, req, max_response_bytes=MAX_BYTES)
        assert caught.value.code == code, name
    with pytest.raises(MergedReplyError) as caught:
        parse_merged_reply(good, req, max_response_bytes=len(good.encode()) - 1)
    assert caught.value.code == "response_too_large"
    parse_merged_reply(good, req, max_response_bytes=len(good.encode()))


def test_reason_prompt_and_entry_checks() -> None:
    req = request(plan_required=False)
    base = reply_for(req)

    def refused(change: Any) -> str:
        payload = json.loads(json.dumps(base))
        change(payload)
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(payload, req, reply_sha256="0" * 64)
        return caught.value.code

    assert refused(lambda p: p["concepts"][0].update(reason="x" * 61)) == "concept_reason"
    assert refused(lambda p: p["concepts"][0].update(reason="")) == "concept_reason"
    assert refused(lambda p: p["concepts"][0].update(reason=7)) == "concept_reason"
    assert refused(lambda p: p["concepts"][0].update(verdict=None)) == "concept_verdict"
    assert refused(lambda p: p["concepts"][0].update(verdict="Wanted")) == "concept_verdict"
    assert refused(lambda p: p["concepts"][0].update(concept_id=3)) == "concept_id_set"
    assert refused(lambda p: p["concepts"][0].pop("reason")) == "concept_entry_keys"
    assert refused(lambda p: p["concepts"][0].update(extra=1)) == "concept_entry_keys"
    assert refused(lambda p: p.update(concepts={})) == "concepts_shape"
    assert refused(lambda p: p["concepts"].append(5)) == "concept_entry_keys"
    assert refused(lambda p: p.update(prompt="")) == "prompt_invalid"
    assert refused(lambda p: p.update(prompt=" \n ")) == "prompt_invalid"
    assert refused(lambda p: p.update(prompt="a\x00b")) == "prompt_invalid"
    assert refused(lambda p: p.update(prompt=["x"])) == "prompt_invalid"
    assert refused(lambda p: p.pop("prompt")) == "reply_keys"
    assert refused(lambda p: p.pop("image_references")) == "reply_keys"
    assert refused(lambda p: p.update(contract_version=1)) == "contract_version"
    ok = json.loads(json.dumps(base))
    ok["prompt"] = "line one\n\tline two"
    ok["concepts"][0]["reason"] = "x" * 60
    assert validate_merged_payload(ok, req, reply_sha256="0" * 64).prompt == ok["prompt"]


def test_the_stated_image_references_are_exact_index_and_quote_entries() -> None:
    req = request(plan_required=False)
    base = reply_for(req)
    assert base["image_references"] == []

    def refused(change: Any) -> str:
        payload = json.loads(json.dumps(base))
        change(payload)
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(payload, req, reply_sha256="0" * 64)
        return caught.value.code

    good = {"index": 2, "quote": "ảnh thứ hai"}
    for bad in (
        None,
        {},
        "x",
        [None],
        [{"index": 2}],
        [{"quote": "q"}],
        [{**good, "extra": 1}],
        [{"index": "2", "quote": "q"}],
        [{"index": True, "quote": "q"}],
        [{"index": 0, "quote": "q"}],
        [{"index": 2, "quote": 5}],
    ):
        code = refused(lambda p, bad=bad: p.update(image_references=bad))
        assert code == "image_references_invalid"
    payload = json.loads(json.dumps(base))
    payload["image_references"] = [good]
    reply = validate_merged_payload(payload, req, reply_sha256="0" * 64)
    assert [(item.index, item.quote) for item in reply.image_references] == [(2, "ảnh thứ hai")]


def test_plan_goes_through_the_planner_payload_model() -> None:
    req = request(plan_required=True)
    base = reply_for(req)

    def refused(plan: Any) -> str:
        payload = json.loads(json.dumps(base))
        payload["plan"] = plan
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(payload, req, reply_sha256="0" * 64)
        return caught.value.code

    entity = {"atomic": True, "segment": 0, "excerpt": "bé", "kind": "entity"}
    assert refused(None) == "plan_invalid"
    assert refused([]) == "plan_invalid"
    assert refused({"requirements": [entity]}) == "plan_invalid"
    assert (
        refused(
            {"coverage_complete": True, "requirements": [entity], "non_visual": [], "stage": "x"}
        )
        == "plan_invalid"
    )
    assert (
        refused({"coverage_complete": True, "requirements": [], "non_visual": []}) == "plan_invalid"
    )
    assert refused(
        {
            "coverage_complete": True,
            "requirements": [{**entity, "kind": "colour"}],
            "non_visual": [],
        }
    ) == ("plan_invalid")
    assert refused(
        {"coverage_complete": True, "requirements": [{**entity, "segment": True}], "non_visual": []}
    ) == ("plan_invalid")
    # A binding the planner model refuses: an entity that depends on something.
    assert refused(
        {
            "coverage_complete": True,
            "requirements": [{**entity, "depends_on": [0]}],
            "non_visual": [],
        }
    ) == ("plan_invalid")
    good = {
        "coverage_complete": True,
        "requirements": [
            entity,
            {
                "atomic": True,
                "segment": 0,
                "excerpt": "không đội khăn đóng",
                "kind": "negative",
                "depends_on": [0],
                "negative_target": "predicate",
            },
        ],
        "non_visual": [{"segment": 0, "excerpt": "Cho"}],
        "source_selectors": [],
    }
    payload = json.loads(json.dumps(base))
    payload["plan"] = good
    plan = validate_merged_payload(payload, req, reply_sha256="0" * 64).plan
    assert plan is not None and plan.contract_version == "5" and len(plan.requirements) == 2


def test_outage_raises_before_any_reply_exists() -> None:
    double = MergedVlmDouble.flaky(GOLD, failures=2)
    rendered = render_merged_request(request(plan_required=False))
    for _ in range(2):
        with pytest.raises(DoubleOutageError):
            double(rendered)
    assert json.loads(double(rendered))["contract_version"] == MERGED_VLM_CONTRACT_VERSION
    assert double.calls == 3 and len(double.requests) == 3
    with pytest.raises(DoubleOutageError):
        MergedVlmDouble.outage()(rendered)


# The truth table of the verdict application: (rule net, VLM) -> (kept, drop code, disagrees).
TRUTH_TABLE = {
    ("passed", "wanted"): (True, None, False),
    ("passed", "excluded"): (False, "vlm_excluded", False),
    ("passed", "unclear"): (False, "vlm_unclear", False),
    ("excluded", "wanted"): (False, "rule_excluded", True),
    ("excluded", "excluded"): (False, "both_excluded", False),
    ("excluded", "unclear"): (False, "rule_excluded", False),
}


@pytest.mark.parametrize(("rule", "verdict"), list(TRUTH_TABLE))
def test_verdict_application_truth_table(rule: str, verdict: str) -> None:
    req = request(plan_required=False, concepts=CONCEPTS[:1])
    payload = reply_for(req, {"ao_ngu_than_nam": verdict})
    reply = validate_merged_payload(payload, req, reply_sha256="a" * 64)
    (decision,) = apply_merged_verdicts(
        req, reply, rule_excluded={"ao_ngu_than_nam"} if rule == "excluded" else set()
    )

    keep, drop, disagrees = TRUTH_TABLE[(rule, verdict)]
    assert (decision.keep, decision.drop_code, decision.rule_disagrees) == (keep, drop, disagrees)
    assert decision.rule_verdict == rule and decision.vlm_verdict == verdict
    assert decision.reply_sha256 == "a" * 64 and decision.reason == "double"


def test_application_refuses_a_foreign_reply_or_an_unknown_rule_id() -> None:
    req = request(plan_required=False)
    reply = validate_merged_payload(reply_for(req), req, reply_sha256="0" * 64)
    other = request(plan_required=False, concepts=CONCEPTS[:1])
    with pytest.raises(ValueError, match="does not belong"):
        apply_merged_verdicts(other, reply, rule_excluded=set())
    with pytest.raises(ValueError, match="rule net names"):
        apply_merged_verdicts(req, reply, rule_excluded={"not_a_concept"})


def test_a_wrong_vlm_is_caught_only_by_the_rule_net() -> None:
    req = request(plan_required=False)
    content = MergedVlmDouble.wrong(GOLD)(render_merged_request(req))
    reply = parse_merged_reply(content, req, max_response_bytes=MAX_BYTES)

    alone = apply_merged_verdicts(req, reply, rule_excluded=set())
    with_rules = apply_merged_verdicts(req, reply, rule_excluded={"khan_dong"})

    assert kept_concept_ids(alone) == ("ao_ngu_than_nam", "khan_dong")
    assert kept_concept_ids(with_rules) == ("ao_ngu_than_nam",)
    assert [d.rule_disagrees for d in with_rules] == [False, True]


IDS = ("a1", "b2", "c3", "d4")


def _hypothesis_request() -> contract.MergedRequest:
    return request(
        plan_required=False,
        concepts=tuple(RetrievedConcept(item, item.upper()) for item in IDS),
    )


HYPOTHESIS_REQUEST = _hypothesis_request()


def _entry(concept_id: str, verdict: str = "wanted") -> dict[str, str]:
    return {"concept_id": concept_id, "reason": "r", "verdict": verdict}


@given(st.lists(st.sampled_from((*IDS, "x9", "y8")), max_size=7))
def test_validator_accepts_iff_the_id_set_is_exact(ids: list[str]) -> None:
    payload = {
        "contract_version": MERGED_VLM_CONTRACT_VERSION,
        "concepts": [_entry(item) for item in ids],
        "prompt": "p",
        "image_references": [],
        "intent": {"complete": True, "identities": [], "variants": []},
    }
    exact = sorted(ids) == sorted(IDS)
    try:
        reply = validate_merged_payload(payload, HYPOTHESIS_REQUEST, reply_sha256="0" * 64)
    except MergedReplyError as error:
        assert not exact and error.code == "concept_id_set"
    else:
        assert exact
        assert tuple(j.concept_id for j in reply.judgements) == IDS


@given(
    st.lists(st.sampled_from(CONCEPT_VERDICTS), min_size=4, max_size=4),
    st.lists(st.booleans(), min_size=4, max_size=4),
    st.permutations(IDS),
)
def test_final_equals_wanted_and_not_rule_excluded(
    verdicts: list[str], rules: list[bool], order: list[str]
) -> None:
    by_id = dict(zip(IDS, verdicts, strict=True))
    payload = {
        "contract_version": MERGED_VLM_CONTRACT_VERSION,
        "concepts": [_entry(item, by_id[item]) for item in order],
        "prompt": "p",
        "image_references": [],
        "intent": {"complete": True, "identities": [], "variants": []},
    }
    reply = validate_merged_payload(payload, HYPOTHESIS_REQUEST, reply_sha256="0" * 64)
    rule_excluded = {item for item, flag in zip(IDS, rules, strict=True) if flag}

    decisions = apply_merged_verdicts(HYPOTHESIS_REQUEST, reply, rule_excluded=rule_excluded)

    expected = tuple(item for item in IDS if by_id[item] == "wanted" and item not in rule_excluded)
    assert kept_concept_ids(decisions) == expected
    for decision in decisions:
        assert decision.keep == (decision.drop_code is None)
        assert decision.rule_disagrees == (
            decision.rule_verdict == "excluded" and decision.vlm_verdict == "wanted"
        )


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=3) | st.dictionaries(st.text(max_size=8), children, max_size=3)
    ),
    max_leaves=8,
)
REPLY_KEYS = ("contract_version", "plan", "concepts", "prompt", "image_references", "note")


@given(
    st.dictionaries(
        st.sampled_from(REPLY_KEYS),
        st.one_of(
            JSON_VALUES,
            st.just(MERGED_VLM_CONTRACT_VERSION),
            st.lists(
                st.fixed_dictionaries(
                    {
                        "concept_id": st.sampled_from((*IDS, 5)),
                        "reason": JSON_VALUES,
                        "verdict": st.sampled_from((*CONCEPT_VERDICTS, "maybe", 1, None)),
                    }
                ),
                max_size=5,
            ),
        ),
        max_size=5,
    )
)
def test_arbitrary_json_is_accepted_or_refused_with_a_closed_code(
    payload: dict[str, Any],
) -> None:
    try:
        validate_merged_payload(payload, HYPOTHESIS_REQUEST, reply_sha256="0" * 64)
    except MergedReplyError as error:
        assert error.code in get_args(contract.MergedReplyCode)


def test_the_92_frozen_spike_cases_replay_through_the_contract() -> None:
    cases = spike.parse_cases((ROOT / "data" / "negation_vlm_spike" / "cases.jsonl").read_bytes())
    profile = yaml.safe_load(
        (ROOT / "configs" / "evaluation" / "r3-negation-vlm-spike.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    cases_bytes = (ROOT / "data" / "negation_vlm_spike" / "cases.jsonl").read_bytes()
    assert hashlib.sha256(cases_bytes).hexdigest() == profile["cases_sha256"]
    assert len(cases) == 92
    limits = MergedVlmLimits(8, 600, profile["max_reason_characters"])
    tally = {"oracle": 0, "wrong_alone": 0, "wrong_with_rules": 0}
    for case in cases:
        gold = {item.concept_id: item.gold for item in case.concepts}
        wanted = tuple(i for i, g in gold.items() if g == "wanted")
        excluded = {i for i, g in gold.items() if g == "excluded"}
        req = build_merged_request(
            envelope(case.prompt),
            tuple(RetrievedConcept(i.concept_id, i.name) for i in case.concepts),
            mode="generate",
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=limits,
        )
        rendered = render_merged_request(req)
        for name, double in (
            ("oracle", MergedVlmDouble.oracle(gold)),
            ("wrong", MergedVlmDouble.wrong(gold)),
        ):
            reply = parse_merged_reply(double(rendered), req, max_response_bytes=MAX_BYTES)
            alone = kept_concept_ids(apply_merged_verdicts(req, reply, rule_excluded=set()))
            ruled = kept_concept_ids(apply_merged_verdicts(req, reply, rule_excluded=excluded))
            if name == "oracle":
                assert alone == wanted and ruled == wanted, case.case_id
                tally["oracle"] += len(alone)
            else:
                # The wrong double keeps every excluded concept; only the rule net drops it.
                assert alone == tuple(i for i, g in gold.items() if g != "unclear"), case.case_id
                assert ruled == wanted, case.case_id
                tally["wrong_alone"] += len(alone)
                tally["wrong_with_rules"] += len(ruled)
    assert tally["oracle"] == tally["wrong_with_rules"] < tally["wrong_alone"]


def test_the_prompt_contract_mirrors_the_code_owned_template() -> None:
    document = (ROOT / "prompts" / "vlm" / "merged-vlm.md").read_text(encoding="utf-8")
    sections = re.split(r"^## ", document, flags=re.M)[1:]
    blocks = {}
    for section in sections:
        heading, _, body = section.partition("\n")
        if heading.startswith("System text "):
            (blocks[heading],) = re.findall(r"^```text\n(.*?)\n```$", body, re.M | re.S)
    assert blocks["System text with plan"] == contract._SYSTEM_WITH_PLAN
    assert blocks["System text without plan"] == contract._SYSTEM_WITHOUT_PLAN
    planner_template = contract._PLANNER_SYSTEM_TEXT.replace("{contract_version}", "5")
    expected = hashlib.sha256(
        f"{contract.MERGED_VLM_TEMPLATE_ID}\0{contract._SYSTEM_WITH_PLAN}\0"
        f"{contract._SYSTEM_WITHOUT_PLAN}\0{contract.MERGED_PLANNER_WIRE_REVISION}\0"
        f"{planner_template}\0{contract._render_illustrations()}\0"
        f"{contract._PLANNER_SCHEMA_TOKEN}\0{contract._MERGED_PLAN_SCHEMA_PATH}\0"
        f"{contract._PLANNER_EDIT_OPERATION_TEXT}\0{contract._PLANNER_EDIT_PRESERVATION_TEXT}\0"
        f"{contract._PLANNER_V15_STRUCTURE_TEXT}\0"
        f"{contract._PLANNER_GENERATION_TEXT}\0{contract._GENERATION_FLAGS_TEXT}\0"
        f"{contract._GENERATION_SELECTORS_TEXT}".encode()
    ).hexdigest()
    assert expected == contract.MERGED_VLM_TEMPLATE_SHA256
    assert "MERGED_VLM_V01" in (ROOT / "prompts" / "README.md").read_text(encoding="utf-8")


# Fix round 1 (decisions 130, 406): text safety, bounds, the verdict allowlist and the closed
# error types. Each test names the bug class it covers.
LONE = "a\ud800b"
# Built from code points so that no invisible character sits in this source file.
ZWNJ, ZWJ = chr(0x200C), chr(0x200D)
INVISIBLE = tuple(chr(code) for code in (0x61C, 0x200B, 0x200D, 0x202E, 0x2066, 0x2028, 0xFEFF))


def _json_with(base: dict[str, Any], change: Any) -> str:
    payload = json.loads(json.dumps(base))
    change(payload)
    # ensure_ascii writes a lone surrogate as the escape "\ud800", as a model would emit it.
    return json.dumps(payload, ensure_ascii=True)


def test_a_lone_surrogate_in_the_reply_is_a_closed_refusal_in_every_field() -> None:
    req = request(plan_required=False)
    base = reply_for(req)
    for raw in ("\ud800", f'{{"prompt": "{LONE}"}}'):
        with pytest.raises(MergedReplyError) as caught:
            parse_merged_reply(raw, req, max_response_bytes=MAX_BYTES)
        assert caught.value.code == "not_json"
    cases = {
        "prompt": (lambda p: p.update(prompt=LONE), "prompt_invalid"),
        "reason": (lambda p: p["concepts"][0].update(reason=LONE), "concept_reason"),
        "concept_id": (lambda p: p["concepts"][0].update(concept_id=LONE), "concept_id_set"),
        "verdict": (lambda p: p["concepts"][0].update(verdict=LONE), "concept_verdict"),
        "entry key": (lambda p: p["concepts"][0].update({LONE: 1}), "concept_entry_keys"),
        "top key": (lambda p: p.update({LONE: 1}), "reply_keys"),
    }
    for name, (change, code) in cases.items():
        with pytest.raises(MergedReplyError) as caught:
            parse_merged_reply(_json_with(base, change), req, max_response_bytes=MAX_BYTES)
        assert caught.value.code == code, name


def test_a_lone_surrogate_anywhere_in_the_plan_is_refused() -> None:
    req = request(plan_required=True)
    base = reply_for(req)
    entity = {"atomic": True, "segment": 0, "excerpt": LONE, "kind": "entity"}
    spots = {
        "excerpt": {"coverage_complete": True, "requirements": [entity], "non_visual": []},
        "non_visual": {
            "coverage_complete": True,
            "requirements": [{**entity, "excerpt": "bé"}],
            "non_visual": [{"segment": 0, "excerpt": LONE}],
        },
        "key": {
            "coverage_complete": True,
            "requirements": [{**entity, "excerpt": "bé", LONE: 1}],
            "non_visual": [],
        },
    }
    for name, plan in spots.items():

        def change(payload: dict[str, Any], plan: Any = plan) -> None:
            payload["plan"] = plan

        with pytest.raises(MergedReplyError) as caught:
            parse_merged_reply(_json_with(base, change), req, max_response_bytes=MAX_BYTES)
        assert caught.value.code == "plan_invalid", name


def test_a_lone_surrogate_in_the_request_is_refused_at_build_and_at_render() -> None:
    with pytest.raises(MergedRequestError) as caught:
        RetrievedConcept("ok", LONE)
    assert caught.value.code == "request_text"
    with pytest.raises(MergedRequestError):
        RetrievedConcept("ok", "Name", LONE)
    tainted = envelope(EDIT_PROMPT).model_copy(update={"raw_content": LONE})
    for plan_required in (False, True):
        with pytest.raises(MergedRequestError):
            build_merged_request(
                tainted,
                CONCEPTS,
                mode="edit",
                target_family="flux2",
                max_prompt_tokens=512,
                plan_required=plan_required,
                limits=LIMITS,
            )
    # A hand-built request skips the build; the render keeps its own closed error.
    forged = dataclasses.replace(request(plan_required=False), original=tainted)
    with pytest.raises(MergedRequestError) as caught:
        render_merged_request(forged)
    assert caught.value.code == "request_text"
    assert str(caught.value) == "merged VLM request refused: request_text"


def test_a_concept_name_is_one_bounded_line_and_a_description_has_no_stray_controls() -> None:
    with pytest.raises(MergedRequestError):
        RetrievedConcept("ok", "two\nlines")
    assert RetrievedConcept("ok", "Name\n").name == "Name\n"
    RetrievedConcept("ok", "é" * 200)
    with pytest.raises(MergedRequestError):
        RetrievedConcept("ok", "é" * 201)
    with pytest.raises(MergedRequestError):
        RetrievedConcept("ok", "Name", "bell\x07")
    assert RetrievedConcept("ok", "Name", "line one\r\n\tline two").description
    long_name = RetrievedConcept("ok", "x" * 200)
    rendered = render_merged_request(request(plan_required=False, concepts=(long_name,)))
    assert json.loads(rendered.user_text)["concepts"][0]["name"] == "x" * 200


@pytest.mark.parametrize(
    "char",
    [
        "\x00",
        "\x1b",
        "\x7f",
        "\x85",
        "\n",
        "\t",
        "\r",
        *INVISIBLE,
        "\ud800",
    ],
)
def test_a_reason_refuses_controls_invisible_characters_and_surrogates(char: str) -> None:
    req = request(plan_required=False)
    payload = reply_for(req)
    for reason in (char, f"ok{char}ok", f"ok {char}"):
        payload["concepts"][0]["reason"] = reason
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(payload, req, reply_sha256="0" * 64)
        assert caught.value.code == "concept_reason", repr(reason)


@pytest.mark.parametrize("char", ["\x85", "\x9f", "\ud800", "\x08", "\r"])
def test_a_reply_prompt_refuses_controls_and_surrogates(char: str) -> None:
    req = request(plan_required=False)
    payload = reply_for(req)
    payload["prompt"] = f"a{char}b"
    with pytest.raises(MergedReplyError) as caught:
        validate_merged_payload(payload, req, reply_sha256="0" * 64)
    assert caught.value.code == "prompt_invalid"


def test_ordinary_letters_of_any_language_pass_every_text_check() -> None:
    # Joiners and non-joiners belong to Persian, Hindi and emoji text: a prompt, a name and a
    # description keep them, and only the English reason refuses invisible characters.
    text = (
        f"Không đội khăn — 不要戴帽子 — می{ZWNJ}خواهم — क्{ZWJ}ष — ñandú — "
        f"\U0001f468{ZWJ}\U0001f469{ZWJ}\U0001f467"
    )
    req = request(plan_required=False, concepts=(RetrievedConcept("ok", text, text),), text=text)
    payload = {
        "contract_version": MERGED_VLM_CONTRACT_VERSION,
        "concepts": [{"concept_id": "ok", "reason": "Không 不要 ñ é", "verdict": "wanted"}],
        "prompt": text,
        "image_references": [],
        "intent": {"complete": True, "identities": [], "variants": []},
    }
    reply = validate_merged_payload(payload, req, reply_sha256="0" * 64)
    assert reply.prompt == text
    assert json.loads(render_merged_request(req).user_text)["prompt"] == text


def test_the_verdict_application_keeps_only_an_exact_wanted() -> None:
    req = request(plan_required=False, concepts=CONCEPTS[:1])
    reply = validate_merged_payload(
        reply_for(req, {"ao_ngu_than_nam": "wanted"}), req, reply_sha256="0" * 64
    )
    for forged in ("maybe", "Wanted", "", "wanted ", None):
        judgement = contract.ConceptJudgement(
            "ao_ngu_than_nam",
            "r",
            forged,  # type: ignore[arg-type]
        )
        bad = dataclasses.replace(reply, judgements=(judgement,))
        for rules in (set(), {"ao_ngu_than_nam"}):
            with pytest.raises(ValueError, match="closed vocabulary"):
                apply_merged_verdicts(req, bad, rule_excluded=rules)


def test_the_rule_net_input_must_be_a_set_of_ids() -> None:
    req = request(plan_required=False, concepts=(RetrievedConcept("a", "A"),))
    reply = validate_merged_payload(
        {
            "contract_version": MERGED_VLM_CONTRACT_VERSION,
            "concepts": [_entry("a")],
            "prompt": "p",
            "image_references": [],
            "intent": {"complete": True, "identities": [], "variants": []},
        },
        req,
        reply_sha256="0" * 64,
    )
    # A bare one-character id would pass the subset check if the string were read as characters.
    for bad in ("a", ["a"], ("a",), {"a": 1}, None, 7):
        with pytest.raises(TypeError, match="set of concept ids"):
            apply_merged_verdicts(req, reply, rule_excluded=bad)  # type: ignore[arg-type]
    for good in (set(), {"a"}, frozenset({"a"})):
        (decision,) = apply_merged_verdicts(req, reply, rule_excluded=good)
        assert decision.keep is (not good)


def test_the_retired_excerpt_unit_argument_is_refused_with_and_without_a_plan() -> None:
    for plan_required in (False, True):
        for bad in (0, -1, True, 1.5, None):
            with pytest.raises(TypeError, match="max_atomic_excerpt_units"):
                build_merged_request(
                    envelope(EDIT_PROMPT),
                    CONCEPTS,
                    mode="edit",
                    target_family="flux2",
                    max_prompt_tokens=512,
                    plan_required=plan_required,
                    limits=LIMITS,
                    max_atomic_excerpt_units=bad,  # type: ignore[call-arg]
                )


def test_the_payload_validator_refuses_a_non_mapping_with_a_closed_code() -> None:
    req = request(plan_required=False)
    for bad in (None, 123, "text", ["contract_version"], (), True, 1.5):
        with pytest.raises(MergedReplyError) as caught:
            validate_merged_payload(bad, req, reply_sha256="0" * 64)  # type: ignore[arg-type]
        assert caught.value.code == "reply_keys"
    with pytest.raises(MergedReplyError) as caught:
        parse_merged_reply(None, req, max_response_bytes=MAX_BYTES)  # type: ignore[arg-type]
    assert caught.value.code == "not_json"


def test_the_merged_planner_rules_do_not_contradict_the_merged_contract() -> None:
    req = request(plan_required=True)
    system = render_merged_request(req).system_text
    assert "contract_version 5" not in system and "OUTPUT_SCHEMA" not in system
    assert contract._MERGED_PLAN_REPLY_SENTENCE in system
    # The planner prompt itself keeps both sentences: the fix is scoped to the merged render.
    planner = render_requirement_planner_prompt_for_envelopes(
        req.original,
        None,
        source_image=None,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
    )
    assert contract._PLANNER_VERSION_SENTENCE in planner.system_text
    assert contract._PLANNER_REPLY_SENTENCE in planner.system_text
    # A change of the shared planner text is noticed, never silently skipped.
    with pytest.raises(RuntimeError, match="planner system text changed"):
        contract._merged_planner_rules(planner.system_text.replace("contract_version 5", "x"))


@pytest.mark.parametrize("language_fields", [False, True])
def test_every_shipped_schema_reference_is_projected_without_rewriting_user_text(
    language_fields: bool,
) -> None:
    text = "OUTPUT_SCHEMA 第3研究室 cafe\u0301 B52"
    req = dataclasses.replace(request(text=text), language_fields=language_fields)
    rendered = render_merged_request(req)
    payload = json.loads(rendered.user_text)
    assert payload["prompt"] == text and payload["original_prompt"] == text
    assert payload["prompt_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert "OUTPUT_SCHEMA" not in rendered.system_text
    assert "output_schema.properties.plan" in rendered.system_text


TEXT_ALPHABET = st.sampled_from(
    [
        *("a", "é", "ñ", "字", " ", "\n", "\t", "\r", "\x00", "\x85", *INVISIBLE),
        *("\ud800", "\udfff", "\\", '"', "{", "}", "[", "]", ",", ":"),
    ]
)
ANY_TEXT = st.one_of(st.text(max_size=12), st.text(alphabet=TEXT_ALPHABET, max_size=12))
CLOSED_CODES = frozenset(get_args(contract.MergedReplyCode))


@given(ANY_TEXT, ANY_TEXT, ANY_TEXT, ANY_TEXT)
def test_any_text_in_a_reply_field_is_accepted_or_refused_with_a_closed_code(
    prompt: str, reason: str, concept_id: str, verdict: str
) -> None:
    payload = {
        "contract_version": MERGED_VLM_CONTRACT_VERSION,
        "concepts": [
            {"concept_id": concept_id, "reason": reason, "verdict": verdict},
            *(_entry(item) for item in IDS),
        ],
        "prompt": prompt,
        "image_references": [],
        "intent": {"complete": True, "identities": [], "variants": []},
    }
    # Both the escaped and the raw spelling of the text reach the parser.
    for ascii_only in (True, False):
        content = json.dumps(payload, ensure_ascii=ascii_only)
        try:
            reply = parse_merged_reply(content, HYPOTHESIS_REQUEST, max_response_bytes=MAX_BYTES)
        except MergedReplyError as error:
            assert error.code in CLOSED_CODES
        else:
            reply.prompt.encode("utf-8")
            for judgement in reply.judgements:
                judgement.reason.encode("utf-8")


@given(ANY_TEXT)
def test_any_reply_text_is_accepted_or_refused_with_a_closed_code(content: str) -> None:
    try:
        parse_merged_reply(content, HYPOTHESIS_REQUEST, max_response_bytes=MAX_BYTES)
    except MergedReplyError as error:
        assert error.code in CLOSED_CODES


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.floats() | ANY_TEXT,
        lambda children: (
            st.lists(children, max_size=3) | st.dictionaries(ANY_TEXT, children, max_size=3)
        ),
        max_leaves=6,
    )
)
def test_any_value_given_to_the_payload_validator_gets_a_closed_code(value: Any) -> None:
    try:
        validate_merged_payload(value, HYPOTHESIS_REQUEST, reply_sha256="0" * 64)
    except MergedReplyError as error:
        assert error.code in CLOSED_CODES


@given(ANY_TEXT, ANY_TEXT, ANY_TEXT, st.sampled_from(("edit", "generate")))
def test_any_request_text_is_rendered_or_refused_with_a_closed_error(
    prompt: str, name: str, description: str, mode: Any
) -> None:
    try:
        built = build_merged_request(
            envelope(EDIT_PROMPT).model_copy(update={"raw_content": prompt}),
            (RetrievedConcept("c1", name, description),),
            mode=mode,
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=LIMITS,
        )
        rendered = render_merged_request(built)
    except Exception as error:
        # A codec error is a ValueError subclass, so the exact type is the closed contract.
        assert type(error) in (ValueError, MergedRequestError), repr(error)
    else:
        assert json.loads(rendered.user_text)["prompt"] == prompt
        rendered.user_text.encode("utf-8")
