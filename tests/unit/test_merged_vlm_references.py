"""Merged VLM concept judgement applied to references (M2): survival rule, evidence, both paths.

R3-MERGED-VLM (R-261; decisions 358, 359, 406, 407). Every reply comes from the labelled
``MergedVlmDouble``; the knowledge service and the verifier are the existing test doubles.
Nothing here is live evidence of any model.

Invariant under test (fail closed): a reference survives only if exactly one concept is bound
to it, the rule net does not exclude that concept and the VLM verdict is exactly ``wanted``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import merged_vlm_contract as contract
from image_correction.auto_reference_artifacts import ReplyStage, StoredReply, StoredReplyError
from image_correction.auto_reference_evidence import (
    CAP_REASON_BY_DECISION,
    AutoReferenceEvidence,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.generation_reference_verification import apply_reference_verdicts
from image_correction.generation_references import (
    FROZEN_MEMBER_UNVERIFIED,
    MERGED_DROP_OUTCOMES,
    MERGED_VLM_UNAVAILABLE,
    GenerationReferenceBundle,
    GenerationReferenceError,
    build_generation_bundle,
    frozen_bundle_withheld,
    generation_bundle_sha256,
)
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.merged_concept_evidence import (
    EDIT_MERGED_REASONS,
    MERGED_CONCEPT_CONTRACT_VERSION,
    MergedConceptEvidence,
    MergedEscalation,
    _reason_text_is_safe,
    edit_reason_for,
    target_outcome,
)
from image_correction.merged_vlm_contract import (
    MERGED_VLM_CONTRACT_VERSION,
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    parse_merged_reply,
    render_merged_request,
)
from image_correction.merged_vlm_references import (
    ConceptBinding,
    MergedCallResult,
    MergedConceptInput,
    apply_concepts_to_bundle,
    build_merged_evidence,
    build_merged_input,
    combine_rule_nets,
    kept_targets,
    rule_net_from_excluded_requirements,
    rule_net_from_vetoed,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from scripts import negation_vlm_spike as spike
from tests.support.merged_vlm_double import MergedVlmDouble
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_stage import Harness, _ledger, _run, _source
from tests.unit.test_correction_negation_judgement import VLM as NEGATION_VLM
from tests.unit.test_correction_negation_judgement import _references as negation_references
from tests.unit.test_generation_reference_verification import (
    PAIR,
    ScriptedVerifier,
    retrieved,
    verdicts,
    verify,
)

ROOT = Path(__file__).resolve().parents[2]
LIMITS = MergedVlmLimits(
    max_concepts_per_call=8, description_max_characters=200, max_reason_characters=60
)
MAX_BYTES = 65_536
VERDICT_NAMES = ("wanted", "excluded", "unclear")
SHA_A = "a" * 64


def envelope(text: str, role: PromptRole = PromptRole.ORIGINAL) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=role,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def make_request(
    ids: tuple[str, ...],
    *,
    text: str = "x",
    mode: Any = "generate",
    original: Any = None,
) -> contract.MergedRequest:
    return build_merged_request(
        original if original is not None else envelope(text),
        tuple(RetrievedConcept(item, item.replace("_", " ")) for item in ids),
        mode=mode,
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=LIMITS,
    )


def result_for(
    req: contract.MergedRequest,
    gold: dict[str, str],
    *,
    behaviour: Any = "oracle",
    route: str = "local",
    model: str = "double-model",
    calls: int = 1,
) -> MergedCallResult:
    rendered = render_merged_request(req)
    text = MergedVlmDouble(gold=gold, default=behaviour)(rendered)
    reply = parse_merged_reply(text, req, max_response_bytes=MAX_BYTES)
    stored = StoredReply(
        stage="merged_vlm", sha256=hashlib.sha256(text.encode()).hexdigest(), content=text
    )
    # M4: a Claude reply always carries its decision-236 label.
    label = (
        MergedEscalation(
            trigger="per_request",
            local_failure="provider_failure",
            claude_calls=1,
            repaired=False,
            claude_failure=None,
        )
        if route == "claude"
        else None
    )
    return MergedCallResult(rendered, reply, None, model, route, calls, (stored,), label)


def failed_result(
    req: contract.MergedRequest, *, calls: int = 0, failure: str = "budget_refused"
) -> MergedCallResult:
    return MergedCallResult(render_merged_request(req), None, failure, None, None, calls, ())


def evidence_for(
    gold: dict[str, str],
    *,
    rule: dict[str, str] | None = None,
    binding: dict[str, tuple[str, ...]] | None = None,
    unavailable: bool = False,
    behaviour: Any = "oracle",
) -> MergedConceptEvidence:
    ids = tuple(gold)
    req = make_request(ids)
    result = failed_result(req) if unavailable else result_for(req, gold, behaviour=behaviour)
    owned = binding if binding is not None else {item: (f"t-{item}",) for item in ids}
    return build_merged_evidence(
        result, rule_net=rule or {}, binding=ConceptBinding(owned), ledger_sha256=SHA_A
    )


# ---------------------------------------------------------------- survival rule, truth table


@pytest.mark.parametrize("rule", [False, True])
@pytest.mark.parametrize("verdict", VERDICT_NAMES)
@pytest.mark.parametrize("owners", ["one", "none", "two"])
def test_a_target_survives_only_with_one_kept_owner(rule: bool, verdict: str, owners: str) -> None:
    gold = {"c1": verdict, "c2": "wanted"}
    binding = {"c1": ("t",), "c2": ("t",) if owners == "two" else ("other",)}
    if owners == "none":
        binding = {"c1": ("other",), "c2": ("another",)}
    evidence = evidence_for(gold, rule={"c1": "vetoed_mention"} if rule else {}, binding=binding)
    outcome = target_outcome("t", evidence)
    if owners == "none":
        assert outcome == "unbound"
    elif owners == "two":
        assert outcome == "ambiguous"
    elif rule or verdict != "wanted":
        assert outcome == ("unclear" if verdict == "unclear" and not rule else "excluded")
    else:
        assert outcome == "keep"
    assert (edit_reason_for("t", evidence) is None) == (outcome == "keep")


def test_an_unavailable_call_keeps_nothing_even_for_a_bound_wanted_concept() -> None:
    evidence = evidence_for({"c1": "wanted"}, unavailable=True)
    assert evidence.status == "unavailable" and evidence.failure == "budget_refused"
    assert [row.drop_code for row in evidence.rows] == ["merged_vlm_unavailable"]
    assert target_outcome("t-c1", evidence) == "unavailable"
    assert kept_targets(evidence, ("t-c1",)) == ()


def test_the_rule_net_drops_a_concept_the_vlm_wants_and_records_the_disagreement() -> None:
    evidence = evidence_for({"c1": "wanted"}, rule={"c1": "excluded_span"})
    (row,) = evidence.rows
    assert (row.rule_verdict, row.rule_reason, row.vlm_verdict) == (
        "excluded",
        "excluded_span",
        "wanted",
    )
    assert row.drop_code == "rule_excluded" and row.rule_disagrees and not row.keep


def test_the_evidence_contract_records_the_current_wire_schema() -> None:
    record = evidence_for({"c1": "wanted"})
    requested = render_merged_request(make_request(("c1",)))
    assert record.contract_version == MERGED_CONCEPT_CONTRACT_VERSION == "merged-vlm-v4"
    assert MERGED_VLM_CONTRACT_VERSION == "merged-vlm-v5"
    assert record.response_schema_sha256 == requested.response_schema_sha256
    assert record.template_id == contract.MERGED_VLM_TEMPLATE_ID
    assert record.template_sha256 == contract.MERGED_VLM_TEMPLATE_SHA256
    assert record.max_reason_characters == LIMITS.max_reason_characters


def test_evidence_refuses_the_retired_request_reply_version() -> None:
    record = evidence_for({"c1": "wanted"})
    with pytest.raises(ValidationError, match="contract_version"):
        MergedConceptEvidence.model_validate(
            {**record.model_dump(mode="json"), "contract_version": "merged-vlm-v3"}
        )


@pytest.mark.parametrize("language_fields", [False, True])
def test_the_evidence_names_the_template_the_request_was_rendered_from(
    language_fields: bool,
) -> None:
    """F1: the id and digest follow the rendered revision, not a fixed v01 constant."""

    request = build_merged_request(
        envelope("x"),
        (RetrievedConcept("c1", "c 1"),),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=LIMITS,
        language_fields=language_fields,
    )
    rendered = render_merged_request(request)
    assert rendered.prompt_revision == contract.merged_template_id(language_fields)
    record = build_merged_evidence(
        failed_result(request),
        rule_net={},
        binding=ConceptBinding({"c1": ("t-c1",)}),
        ledger_sha256=SHA_A,
    )
    assert (record.template_id, record.template_sha256) == (
        contract.merged_template_id(language_fields),
        contract.merged_template_sha256(language_fields),
    )
    assert contract.template_identity(rendered.prompt_revision) == (
        record.template_id,
        record.template_sha256,
    )


def test_the_two_merged_templates_have_distinct_ids_and_digests() -> None:
    assert contract.MERGED_VLM_TEMPLATE_ID != contract.MERGED_VLM_TEMPLATE_ID_V2
    assert contract.MERGED_VLM_TEMPLATE_SHA256 != contract.MERGED_VLM_TEMPLATE_SHA256_V2


def test_a_template_revision_that_names_no_digest_is_refused() -> None:
    with pytest.raises(ValueError, match="template revision is unknown"):
        contract.template_identity("merged_vlm_v99")


# ---------------------------------------------------------------- the approved examples (407)

# (id, mode, prompt, gold, rule-excluded ids, kept ids, drop code per dropped concept)
EXAMPLES = [
    ("1 vi control", "edit", "Cho bé cầm một tô phở", {"pho_bo": "wanted"}, {}, ("pho_bo",), {}),
    (
        "2 vi negation",
        "edit",
        "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng",
        {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded"},
        {"khan_dong": "vetoed_mention"},
        ("ao_ngu_than_nam",),
        {"khan_dong": "both_excluded"},
    ),
    (
        "3 en synonym",
        "generate",
        "A bowl of beef noodle soup at a Hanoi street stall, early morning",
        {"pho_bo": "wanted"},
        {},
        ("pho_bo",),
        {},
    ),
    (
        "4 en unclear",
        "generate",
        "Ha Long Bay without any boats, foggy morning",
        {"Vinh_ha_long": "wanted", "Hon_trong_mai": "unclear"},
        {},
        ("Vinh_ha_long",),
        {"Hon_trong_mai": "vlm_unclear"},
    ),
    (
        "5 vi ambiguous",
        "generate",
        "Phở bò, chua hành",
        {"c1": "wanted", "c2": "unclear"},
        {},
        ("c1",),
        {"c2": "vlm_unclear"},
    ),
    (
        "6 th replace",
        "generate",
        "ไม่เอาแมว เอาหมา",
        {"c1": "excluded", "c2": "wanted"},
        {},
        ("c2",),
        {"c1": "vlm_excluded"},
    ),
    (
        "7 zh siblings",
        "generate",
        "一个穿着越南五身袄的男人正在吃牛肉河粉",
        {
            "ao_ngu_than_nam": "wanted",
            "ao_ngu_than_nu": "unclear",
            "pho_bo": "wanted",
            "ao_tu_than": "unclear",
        },
        {},
        ("ao_ngu_than_nam", "pho_bo"),
        {"ao_ngu_than_nu": "vlm_unclear", "ao_tu_than": "vlm_unclear"},
    ),
    (
        "7 ja twin",
        "generate",
        "夜明けのハロン湾で、闘鶏岩を眺めている少女",
        {"Vinh_ha_long": "wanted", "Hon_trong_mai": "wanted"},
        {},
        ("Vinh_ha_long", "Hon_trong_mai"),
        {},
    ),
    (
        "8 vi unaccented",
        "edit",
        "Mot nguoi dan ong mac ao ngu than nhung ko doi khan dong",
        {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded"},
        {},
        ("ao_ngu_than_nam",),
        {"khan_dong": "vlm_excluded"},
    ),
]


@pytest.mark.parametrize(
    ("name", "mode", "prompt", "gold", "rule", "kept", "drops"),
    EXAMPLES,
    ids=[item[0] for item in EXAMPLES],
)
def test_the_approved_examples_through_contract_rule_net_and_evidence(
    name: str,
    mode: str,
    prompt: str,
    gold: dict[str, str],
    rule: dict[str, str],
    kept: tuple[str, ...],
    drops: dict[str, str],
) -> None:
    ids = tuple(gold)
    req = make_request(ids, text=prompt, mode=mode)
    evidence = build_merged_evidence(
        result_for(req, gold),
        rule_net=rule,
        binding=ConceptBinding({item: (f"t-{item}",) for item in ids}),
        ledger_sha256=SHA_A,
    )
    assert evidence.request_sha256 == hashlib.sha256(prompt.encode()).hexdigest()
    assert kept_targets(evidence, [f"t-{item}" for item in ids]) == tuple(f"t-{k}" for k in kept)
    assert {row.concept_id: row.drop_code for row in evidence.rows if not row.keep} == drops
    # An unclear or excluded concept is a no-cap drop reason on the edit side.
    for row in evidence.rows:
        reason = edit_reason_for(f"t-{row.concept_id}", evidence)
        assert (reason is None) == row.keep
        if reason is not None:
            assert reason == "concept_not_wanted" and reason not in CAP_REASON_BY_DECISION
    unaccented = [row for row in evidence.rows if name.startswith("8") and row.concept_id[0] == "k"]
    for row in unaccented:
        assert (row.rule_verdict, row.vlm_verdict) == ("passed", "excluded")


# ---------------------------------------------------------------- evidence record validators


def _dump(evidence: MergedConceptEvidence) -> dict[str, Any]:
    return json.loads(evidence.model_dump_json())


def _mutate_row(index: int, **change: Any) -> Any:
    def apply(payload: dict[str, Any]) -> None:
        payload["rows"][index].update(change)

    return apply


def _mutate_top(**change: Any) -> Any:
    def apply(payload: dict[str, Any]) -> None:
        payload.update(change)

    return apply


def _duplicate_row(payload: dict[str, Any]) -> None:
    payload["rows"].append(dict(payload["rows"][0]))


def _unsorted_bound(payload: dict[str, Any]) -> None:
    payload["rows"][0]["bound"] = ["b", "a"]


def _extra_key(payload: dict[str, Any]) -> None:
    payload["extra"] = 1


FORGERIES = {
    "keep flipped": _mutate_row(1, keep=True),
    "wanted row dropped": _mutate_row(0, keep=False),
    "drop code changed": _mutate_row(1, drop_code="vlm_unclear"),
    "drop code removed": _mutate_row(1, drop_code=None),
    "verdict wanted over a drop": _mutate_row(1, vlm_verdict="wanted"),
    "rule reason on a pass": _mutate_row(0, rule_reason="vetoed_mention"),
    "rule exclusion without reason": _mutate_row(0, rule_verdict="excluded"),
    "disagreement forged": _mutate_row(0, rule_disagrees=True),
    "reason removed": _mutate_row(0, reason=None),
    "empty reason": _mutate_row(0, reason=""),
    "reason with a newline": _mutate_row(0, reason="ok\nwanted"),
    "reason with zero-width": _mutate_row(0, reason="ok​ok"),
    "reason over the bound": _mutate_row(0, reason="x" * 61),
    "unavailable row in an applied record": _mutate_row(
        0, vlm_verdict="unavailable", reason=None, drop_code="merged_vlm_unavailable", keep=False
    ),
    "unsorted bound": _unsorted_bound,
    "duplicate row": _duplicate_row,
    "status unavailable with verdicts": _mutate_top(status="unavailable", failure="outage"),
    "failure on an applied record": _mutate_top(failure="outage"),
    "no calls": _mutate_top(calls=0),
    "no reply digest": _mutate_top(reply_sha256s=[]),
    "more digests than calls": _mutate_top(reply_sha256s=[SHA_A, "b" * 64]),
    "no model": _mutate_top(model=None),
    "no route": _mutate_top(route=None),
    "unknown route": _mutate_top(route="gemini"),
    "no render digest": _mutate_top(render_sha256=None),
    "other contract version": _mutate_top(contract_version="merged-vlm-v1"),
    "short digest": _mutate_top(request_sha256="abc"),
    "reason bound of zero": _mutate_top(max_reason_characters=0),
    "extra key": _extra_key,
}


@pytest.mark.parametrize("name", sorted(FORGERIES))
def test_a_forged_evidence_record_is_refused(name: str) -> None:
    evidence = evidence_for({"c1": "wanted", "c2": "excluded"})
    payload = _dump(evidence)
    FORGERIES[name](payload)
    with pytest.raises(ValidationError):
        MergedConceptEvidence.model_validate(payload)


def test_an_unavailable_record_with_a_verdict_row_is_refused() -> None:
    payload = _dump(evidence_for({"c1": "wanted"}, unavailable=True))
    payload["rows"][0].update(
        vlm_verdict="wanted", reason="r", keep=True, drop_code=None, rule_disagrees=False
    )
    with pytest.raises(ValidationError):
        MergedConceptEvidence.model_validate(payload)
    payload["failure"] = None
    with pytest.raises(ValidationError):
        MergedConceptEvidence.model_validate(payload)


@given(st.text())
def test_the_reason_text_check_agrees_with_the_contract(text: str) -> None:
    assert _reason_text_is_safe(text) == contract._text_is_safe(text, layout="", invisible=False)


def test_the_binding_and_rule_inputs_are_validated() -> None:
    with pytest.raises(TypeError):
        ConceptBinding(["c1"])  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ConceptBinding({"c1": "target"})  # a bare string would be read as characters
    for bad in ({"bad id": ("t",)}, {"c1": ("",)}, {"c1": ("x" * 257,)}, {"c1": (1,)}):
        with pytest.raises((ValueError, TypeError)):
            ConceptBinding(bad)  # type: ignore[arg-type]
    assert ConceptBinding({"c1": ("b", "a", "a")}).targets_of("c1") == ("a", "b")
    assert ConceptBinding({}).targets_of("c1") == ()
    req = make_request(("c1", "c2"))
    result = result_for(req, {"c1": "wanted", "c2": "wanted"})
    binding = ConceptBinding({"c1": ("t",)})
    for rule in ({"c9": "vetoed_mention"}, {"c1": "made_up"}, {"c1": None}, ["c1"]):
        with pytest.raises((ValueError, TypeError)):
            build_merged_evidence(
                result,
                rule_net=rule,  # type: ignore[arg-type]
                binding=binding,
                ledger_sha256=SHA_A,
            )
    with pytest.raises(ValueError, match="binding names a concept"):
        build_merged_evidence(
            result,
            rule_net={},
            binding=ConceptBinding({"c9": ("t",)}),
            ledger_sha256=SHA_A,
        )
    with pytest.raises(ValueError, match="SHA-256"):
        build_merged_evidence(result, rule_net={}, binding=binding, ledger_sha256="x")


def test_a_call_result_is_all_or_nothing() -> None:
    req = make_request(("c1",))
    good = result_for(req, {"c1": "wanted"})
    rendered = good.rendered
    with pytest.raises(ValueError, match="reply or a failure"):
        MergedCallResult(rendered, good.reply, "outage", "m", "local", 1, good.replies)
    with pytest.raises(ValueError, match="reply or a failure"):
        MergedCallResult(rendered, None, None, None, None, 0, ())
    with pytest.raises(ValueError, match="closed lowercase"):
        MergedCallResult(rendered, None, "Bad Code", None, None, 0, ())
    with pytest.raises(ValueError, match="last received reply"):
        MergedCallResult(rendered, good.reply, None, None, "local", 1, good.replies)
    with pytest.raises(ValueError, match="more replies than calls"):
        MergedCallResult(rendered, good.reply, None, "m", "local", 0, good.replies)
    with pytest.raises(ValueError, match="route"):
        MergedCallResult(rendered, good.reply, None, "m", "openai", 1, good.replies)
    # Decision 526: a cloud route (claude or gemini) must carry its escalation label.
    for cloud in ("claude", "gemini"):
        with pytest.raises(ValueError, match="escalation label"):
            MergedCallResult(rendered, good.reply, None, "m", cloud, 1, good.replies)
    wrong_stage = StoredReply(
        stage="placement",
        sha256=hashlib.sha256(b"y").hexdigest(),
        content="y",
    )
    with pytest.raises(ValueError, match="merged_vlm stored replies"):
        MergedCallResult(rendered, None, "outage", None, None, 1, (wrong_stage,))


def test_the_reply_stage_is_known_and_digest_checked() -> None:
    assert "merged_vlm" in ReplyStage.__args__  # type: ignore[attr-defined]
    with pytest.raises(StoredReplyError):
        StoredReply(stage="merged_vlm", sha256=SHA_A, content="not that digest")


# ---------------------------------------------------------------- rule-net adapters


def test_rule_net_adapters_are_thin_and_closed() -> None:
    class Vetoed:
        def __init__(self, concept_id: str) -> None:
            self.concept_id = concept_id

    vetoed: Any = [Vetoed("c1"), Vetoed("c1")]
    assert rule_net_from_vetoed(vetoed) == {"c1": "vetoed_mention"}

    class Excluded:
        def __init__(self, requirement_id: str) -> None:
            self.requirement_id = requirement_id

    binding = ConceptBinding({"c1": ("req_a",), "c2": ("req_b", "req_c")})
    excluded: Any = [Excluded("req_c")]
    net = rule_net_from_excluded_requirements(excluded, binding)
    assert net == {"c2": "ledger_negative"}
    combined = combine_rule_nets({"c1": "structural_failed"}, {"c1": "ledger_negative"}, net)
    assert combined == {"c1": "ledger_negative", "c2": "ledger_negative"}
    with pytest.raises(ValueError):
        combine_rule_nets({"c1": "structural_failed"}, {"c1": "made_up"})


# ---------------------------------------------------------------- edit path (auto_reference_stage)


def _edit(
    tmp_path: Path, gold: dict[str, str] | None, **options: Any
) -> tuple[Harness, Any, MergedConceptInput | None]:
    """Run the stage on two matched keywords (hat, cat) with the merged concept input."""

    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    harness.built = build_bundle(
        [
            (harness.hat, "hat", [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)]),
            (harness.cat, "cat", [Ref("cat-1", raw=0.9)]),
        ],
        job_id="auto-job",
        ledger_sha256=ledger.sha256,
        request_k=2,  # the stage states k = 2 (decision 740)
    )
    harness.service = Service(harness.built)
    merged: MergedConceptInput | None = None
    if gold is not None:
        req = make_request(tuple(gold), text=original.raw_content, original=original, mode="edit")
        result = (
            failed_result(
                req,
                calls=options.get("calls", 0),
                failure=options.get("failure", "budget_refused"),
            )
            if options.get("unavailable")
            else result_for(req, gold, route=options.get("route", "local"))
        )
        binding = options.get("binding", lambda h: {"hat_c": (h.hat,), "cat_c": (h.cat,)})
        merged = build_merged_input(
            result,
            rule_net=options.get("rule", {}),
            binding=ConceptBinding(binding(harness)),
            ledger_sha256=ledger.sha256,
        )
    stage_result = _run(harness, ledger, original, _source(tmp_path), merged=merged)
    return harness, stage_result, merged


def _outcomes(stage_result: Any) -> dict[str, tuple[str, str, str]]:
    return {
        item.query: (item.decision, item.decision_reason, item.audit_verdict)
        for item in stage_result.evidence.keywords
    }


def test_without_the_merged_input_the_edit_evidence_is_unchanged(tmp_path: Path) -> None:
    _, stage_result, _ = _edit(tmp_path, None)
    dumped = stage_result.evidence.model_dump(mode="json")
    assert "merged_concepts" not in dumped and "negation_judgement" not in dumped
    assert stage_result.evidence.merged_concepts is None
    assert all(
        item.decision_reason not in EDIT_MERGED_REASONS for item in stage_result.evidence.keywords
    )
    assert {item.stage for item in stage_result.replies} == {"reference_audit"}


def test_kept_concepts_go_through_the_audit_as_before(tmp_path: Path) -> None:
    gold = {"hat_c": "wanted", "cat_c": "wanted"}
    harness, stage_result, merged = _edit(tmp_path, gold)
    outcomes = _outcomes(stage_result)
    assert outcomes["hat"][:2] == ("reference_edit", "covered_edit")
    assert all(reason not in EDIT_MERGED_REASONS for _, reason, _ in outcomes.values())
    # Both matched keywords are audited exactly as without the merged step (one call each).
    assert len(harness.judge.calls) == 2
    assert stage_result.evidence.merged_concepts == merged.evidence  # type: ignore[union-attr]
    assert next(item.stage for item in stage_result.replies) == "merged_vlm"


def test_an_excluded_concept_drops_its_reference_before_the_audit_example_2(
    tmp_path: Path,
) -> None:
    harness, stage_result, _ = _edit(
        tmp_path,
        {"hat_c": "wanted", "cat_c": "excluded"},
        rule={"cat_c": "vetoed_mention"},
    )
    outcomes = _outcomes(stage_result)
    assert outcomes["cat"] == ("no_reference", "concept_not_wanted", "not_audited")
    assert outcomes["hat"][0] == "reference_edit"
    # The dropped keyword's images never reach the audit call.
    labels = [image.label for image in harness.judge.calls[0]["images"]]
    assert not any("K2" in label for label in labels) and len(harness.judge.calls) == 1
    row = next(
        item for item in stage_result.evidence.merged_concepts.rows if item.concept_id == "cat_c"
    )
    assert (row.rule_verdict, row.vlm_verdict, row.drop_code) == (
        "excluded",
        "excluded",
        "both_excluded",
    )
    assert "auto_reference_concept_not_wanted" not in stage_result.evidence.cap_reasons
    assert stage_result.evidence.cap_reasons == ()


def test_an_unclear_concept_is_a_no_cap_drop_examples_4_and_5(tmp_path: Path) -> None:
    harness, stage_result, _ = _edit(tmp_path, {"hat_c": "unclear", "cat_c": "unclear"})
    outcomes = _outcomes(stage_result)
    assert outcomes["hat"] == ("no_reference", "concept_not_wanted", "not_audited")
    assert outcomes["cat"] == ("no_reference", "concept_not_wanted", "not_audited")
    assert harness.judge.calls == [] and stage_result.evidence.audit_calls == 0
    assert stage_result.evidence.cap_reasons == ()
    assert stage_result.plan is not None and stage_result.evidence.bundle_sha256 is not None


def test_an_unavailable_call_drops_every_reference_and_caps_example_10(tmp_path: Path) -> None:
    harness, stage_result, _ = _edit(
        tmp_path, {"hat_c": "wanted", "cat_c": "wanted"}, unavailable=True
    )
    outcomes = _outcomes(stage_result)
    assert {key: value[:2] for key, value in outcomes.items()} == {
        "hat": ("text_only", "merged_vlm_unavailable"),
        "cat": ("text_only", "merged_vlm_unavailable"),
    }
    assert harness.judge.calls == []
    assert stage_result.evidence.cap_reasons == ("auto_reference_merged_vlm_unavailable",)
    merged = stage_result.evidence.merged_concepts
    assert merged.status == "unavailable" and merged.failure == "budget_refused"
    # A call that spent nothing stored nothing; no reply is invented for the record.
    assert stage_result.replies == () or merged.reply_sha256s == ()


def test_unbound_and_ambiguous_keywords_drop_and_cap(tmp_path: Path) -> None:
    _, unbound, _ = _edit(
        tmp_path / "a",
        {"hat_c": "wanted", "cat_c": "wanted"},
        binding=lambda _h: {"hat_c": ("req_elsewhere",), "cat_c": ()},
    )
    assert {key: value[1] for key, value in _outcomes(unbound).items()} == {
        "hat": "concept_unbound",
        "cat": "concept_unbound",
    }
    assert unbound.evidence.cap_reasons == ("auto_reference_concept_unbound",)
    _, ambiguous, _ = _edit(
        tmp_path / "b",
        {"hat_c": "wanted", "cat_c": "wanted"},
        binding=lambda h: {"hat_c": (h.hat,), "cat_c": (h.hat, h.cat)},
    )
    reasons = {key: value[1] for key, value in _outcomes(ambiguous).items()}
    assert reasons["hat"] == "concept_binding_ambiguous"
    assert "auto_reference_concept_binding_ambiguous" in ambiguous.evidence.cap_reasons


def test_a_fallback_reply_keeps_its_model_route_and_digest_example_9(tmp_path: Path) -> None:
    _, stage_result, merged = _edit(
        tmp_path, {"hat_c": "wanted", "cat_c": "excluded"}, route="claude"
    )
    record = stage_result.evidence.merged_concepts
    assert record.route == "claude" and record.model == "double-model"
    assert merged is not None
    assert record.reply_sha256s == tuple(item.sha256 for item in merged.replies)
    assert next(item.sha256 for item in stage_result.replies) == record.reply_sha256s[0]


def test_one_changed_verdict_changes_the_evidence_digest(tmp_path: Path) -> None:
    _, first, _ = _edit(tmp_path / "a", {"hat_c": "wanted", "cat_c": "excluded"})
    _, second, _ = _edit(tmp_path / "b", {"hat_c": "wanted", "cat_c": "unclear"})
    _, third, _ = _edit(tmp_path / "c", {"hat_c": "wanted", "cat_c": "excluded"})
    assert first.evidence.sha256 != second.evidence.sha256
    # The same verdicts, replies and bundle give the same digest (the record is stable).
    assert first.evidence.merged_concepts == third.evidence.merged_concepts
    assert first.evidence.sha256 == third.evidence.sha256


def test_the_stage_refuses_a_foreign_ledger_and_the_negation_judge(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    req = make_request(("hat_c",), text="other text", mode="edit")
    merged = build_merged_input(
        result_for(req, {"hat_c": "wanted"}),
        rule_net={},
        binding=ConceptBinding({"hat_c": (harness.hat,)}),
        ledger_sha256=ledger.sha256,
    )
    with pytest.raises(ValueError, match="another request"):
        _run(harness, ledger, original, _source(tmp_path), merged=merged)
    foreign = build_merged_input(
        result_for(make_request(("hat_c",), original=original, mode="edit"), {"hat_c": "wanted"}),
        rule_net={},
        binding=ConceptBinding({"hat_c": (harness.hat,)}),
        ledger_sha256=SHA_A,
    )
    with pytest.raises(ValueError, match="another request"):
        _run(harness, ledger, original, _source(tmp_path), merged=foreign)
    good = build_merged_input(
        result_for(make_request(("hat_c",), original=original, mode="edit"), {"hat_c": "wanted"}),
        rule_net={},
        binding=ConceptBinding({"hat_c": (harness.hat,)}),
        ledger_sha256=ledger.sha256,
    )
    judged = AutoReferenceStage(
        settings=negation_references(negation_judgement=NEGATION_VLM),
        planner_settings=harness.stage._planner_settings,
        client_factory=lambda: None,  # type: ignore[arg-type,return-value]
        judge=harness.judge,
        project_root=tmp_path,
        max_source_bytes=1_000,
        negation_judge=lambda **_kwargs: None,  # type: ignore[arg-type,return-value]
    )
    harness.stage = judged
    with pytest.raises(ValueError, match="replaces the negation judge"):
        _run(harness, ledger, original, _source(tmp_path), merged=good)


def test_a_merged_input_needs_exactly_the_replies_its_record_names() -> None:
    req = make_request(("c1",))
    result = result_for(req, {"c1": "wanted"})
    evidence = build_merged_evidence(
        result, rule_net={}, binding=ConceptBinding({"c1": ("t",)}), ledger_sha256=SHA_A
    )
    assert MergedConceptInput(evidence, result.replies).replies == result.replies
    with pytest.raises(ValueError, match="exactly the replies"):
        MergedConceptInput(evidence, ())
    with pytest.raises(ValueError, match="no retrieved generation bundle"):
        MergedConceptInput(
            evidence.model_copy(update={"retrieved_bundle_sha256": SHA_A}), result.replies
        )


def _forge_edit(stage_result: Any, change: Any) -> None:
    payload = json.loads(stage_result.evidence.model_dump_json())
    change(payload)
    AutoReferenceEvidence.model_validate(payload)


def test_a_forged_edit_evidence_cannot_keep_or_hide_a_drop(tmp_path: Path) -> None:
    _, dropped, _ = _edit(tmp_path / "a", {"hat_c": "wanted", "cat_c": "excluded"})
    _forge_edit(dropped, lambda payload: None)  # the honest record validates

    def flip_row_to_kept(payload: dict[str, Any]) -> None:
        row = next(r for r in payload["merged_concepts"]["rows"] if r["concept_id"] == "cat_c")
        row.update(vlm_verdict="wanted", drop_code=None, keep=True)

    def drop_the_record(payload: dict[str, Any]) -> None:
        del payload["merged_concepts"]

    def hide_the_drop(payload: dict[str, Any]) -> None:
        keyword = next(k for k in payload["keywords"] if k["query"] == "cat")
        keyword.update(decision_reason="audit_matches", audit_verdict="matches")
        keyword["reference_consistency"] = "consistent"

    def other_ledger(payload: dict[str, Any]) -> None:
        payload["merged_concepts"]["ledger_sha256"] = "c" * 64

    def with_negation_judge(payload: dict[str, Any]) -> None:
        payload["negation_judgement"] = {
            "mode": "vlm",
            "template_id": "t",
            "template_sha256": SHA_A,
            "request_sha256": SHA_A,
            "calls": 0,
            "reply_sha256s": [],
            "model": None,
            "failure": None,
            "verdicts": [],
        }

    def generation_bundle_digest(payload: dict[str, Any]) -> None:
        payload["merged_concepts"]["retrieved_bundle_sha256"] = SHA_A

    for name, change in {
        "row flipped to kept": flip_row_to_kept,
        "record removed": drop_the_record,
        "drop hidden": hide_the_drop,
        "other ledger": other_ledger,
        "negation judge as well": with_negation_judge,
        "generation digest on an edit": generation_bundle_digest,
    }.items():
        with pytest.raises(ValidationError):
            _forge_edit(dropped, change)
        assert name


def test_a_kept_concept_cannot_carry_a_drop_reason(tmp_path: Path) -> None:
    _, kept, _ = _edit(tmp_path, {"hat_c": "wanted", "cat_c": "wanted"})

    def claim_drop(payload: dict[str, Any]) -> None:
        keyword = next(k for k in payload["keywords"] if k["query"] == "hat")
        keyword.update(
            decision="no_reference",
            decision_reason="concept_not_wanted",
            audit_verdict="not_audited",
            reference_consistency="not_audited",
            edit_ids=[],
        )

    with pytest.raises(ValidationError):
        _forge_edit(kept, claim_drop)


# ---------------------------------------------------------------- generation path (bundle)

GEN_BINDING = {"cat_c": ("cat-1", "cat-2"), "hat_c": ("hat-1",)}


def _gen_bundle() -> tuple[GenerationReferenceBundle, dict[str, bytes], Any]:
    return retrieved()


def _gen_result(
    bundle: GenerationReferenceBundle, gold: dict[str, str], *, unavailable: bool = False
) -> MergedCallResult:
    req = make_request(
        tuple(gold), original=original_prompt_envelope("job-1", PAIR), mode="generate"
    )
    assert req.original.sha256 == bundle.original_prompt_sha256
    return failed_result(req) if unavailable else result_for(req, gold)


def _apply(
    gold: dict[str, str],
    *,
    rule: dict[str, str] | None = None,
    binding: dict[str, tuple[str, ...]] | None = None,
    unavailable: bool = False,
) -> tuple[GenerationReferenceBundle, GenerationReferenceBundle]:
    bundle, _, _ = _gen_bundle()
    applied = apply_concepts_to_bundle(
        bundle,
        _gen_result(bundle, gold, unavailable=unavailable),
        rule_net=rule or {},
        binding=ConceptBinding(GEN_BINDING if binding is None else binding),
    )
    return bundle, applied


def test_kept_concepts_leave_the_bundle_references_in_place() -> None:
    before, after = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    assert after.references == before.references and after.status == "references"
    assert after.allocations == before.allocations and after.cap_reasons == ()
    assert after.merged_concepts is not None and after.sha256 != before.sha256
    assert after.merged_concepts.retrieved_bundle_sha256 == before.sha256


def test_an_excluded_concept_drops_its_references_and_renumbers_the_rest() -> None:
    before, after = _apply(
        {"cat_c": "excluded", "hat_c": "wanted"}, rule={"cat_c": "ledger_negative"}
    )
    assert [(r.roster_index, r.record_id) for r in after.references] == [(1, "hat-1")]
    outcomes = {(a.record_id): a.outcome for a in after.allocations}
    assert outcomes == {
        "cat-1": "dropped_concept_excluded",
        "hat-1": "sent",
        "cat-2": "dropped_concept_excluded",
    }
    assert after.cap_reasons == () and after.status == "references"
    assert {k.resolution for k in after.keywords} == {"matched"}
    assert len(before.references) == 3


def test_unclear_drops_everything_without_a_cap_and_text_only_status() -> None:
    _, after = _apply({"cat_c": "unclear", "hat_c": "unclear"})
    assert after.references == () and after.status == "text_only" and after.cap_reasons == ()
    assert {a.outcome for a in after.allocations} == {"dropped_concept_unclear"}


def test_an_unavailable_call_drops_all_and_adds_the_cap_example_10() -> None:
    _, after = _apply({"cat_c": "wanted", "hat_c": "wanted"}, unavailable=True)
    assert after.references == () and after.status == "text_only"
    assert after.cap_reasons == (MERGED_VLM_UNAVAILABLE,)
    assert {a.outcome for a in after.allocations} == {"dropped_concept_unavailable"}
    assert after.merged_concepts.status == "unavailable"


def test_unbound_and_ambiguous_references_drop_and_cap() -> None:
    _, unbound = _apply(
        {"cat_c": "wanted", "hat_c": "wanted"}, binding={"cat_c": ("cat-1", "cat-2")}
    )
    assert [r.record_id for r in unbound.references] == ["cat-1", "cat-2"]
    assert unbound.cap_reasons == ("concept_unbound",)
    assert {a.record_id: a.outcome for a in unbound.allocations}["hat-1"] == (
        "dropped_concept_unbound"
    )
    _, ambiguous = _apply(
        {"cat_c": "wanted", "hat_c": "wanted"},
        binding={"cat_c": ("cat-1", "cat-2", "hat-1"), "hat_c": ("hat-1",)},
    )
    assert [r.record_id for r in ambiguous.references] == ["cat-1", "cat-2"]
    assert ambiguous.cap_reasons == ("concept_binding_ambiguous",)


def test_the_merged_step_runs_once_and_before_the_image_verification() -> None:
    bundle, images, ledger = _gen_bundle()
    result = _gen_result(bundle, {"cat_c": "wanted", "hat_c": "excluded"})
    binding = ConceptBinding(GEN_BINDING)
    applied = apply_concepts_to_bundle(bundle, result, rule_net={}, binding=binding)
    with pytest.raises(GenerationReferenceError, match="once"):
        apply_concepts_to_bundle(applied, result, rule_net={}, binding=binding)
    # Image verification runs on the kept set only and can still drop a kept reference.
    verifier = ScriptedVerifier(verdicts(R2="drop_conflict"))
    verified = verify(verifier, applied, images, ledger).bundle
    assert [r.record_id for r in verified.references] == ["cat-1"]
    assert {a.record_id: a.outcome for a in verified.allocations} == {
        "cat-1": "sent",
        "hat-1": "dropped_concept_excluded",
        "cat-2": "dropped_reference_conflict",
    }
    items = verifier.calls[0]["schema"]["properties"]["verdicts"]["items"]
    assert items["properties"]["reference_id"]["enum"] == ["R1", "R2"]
    assert verified.merged_concepts == applied.merged_concepts
    # A bundle the image verification already judged cannot be judged by the merged step after.
    early = verify(ScriptedVerifier(), bundle, images, ledger).bundle
    assert early.reference_verification is not None and early.merged_concepts is None
    with pytest.raises(GenerationReferenceError, match="before the image verification"):
        apply_concepts_to_bundle(early, result, rule_net={}, binding=binding)


def test_a_bundle_without_references_is_not_judged_and_a_judged_one_is_not_rejudged() -> None:
    bundle, _, _ = _gen_bundle()
    _, empty = _apply({"cat_c": "unclear", "hat_c": "unclear"})
    assert empty.references == () and empty.merged_concepts is not None
    with pytest.raises(GenerationReferenceError, match="once"):
        apply_concepts_to_bundle(
            empty,
            _gen_result(bundle, {"cat_c": "wanted", "hat_c": "wanted"}),
            rule_net={},
            binding=ConceptBinding(GEN_BINDING),
        )
    # A retrieval that sent nothing has nothing to judge: the bundle is returned as it is.
    body = _body(bundle)
    body.update(
        references=(),
        status="text_only",
        allocations=[{**item, "outcome": "dropped_by_cap"} for item in body["allocations"]],
    )
    text_only = build_generation_bundle(body)
    assert (
        apply_concepts_to_bundle(
            text_only,
            _gen_result(bundle, {"cat_c": "wanted", "hat_c": "wanted"}),
            rule_net={},
            binding=ConceptBinding(GEN_BINDING),
        )
        is text_only
    )


def test_the_merged_call_must_answer_this_bundles_request() -> None:
    bundle, _, _ = _gen_bundle()
    req = make_request(("cat_c",), text="another prompt")
    with pytest.raises(GenerationReferenceError, match="another request"):
        apply_concepts_to_bundle(
            bundle,
            result_for(req, {"cat_c": "wanted"}),
            rule_net={},
            binding=ConceptBinding({"cat_c": ("cat-1",)}),
        )


def test_without_the_record_the_bundle_digest_and_fields_are_unchanged() -> None:
    bundle, _, _ = _gen_bundle()
    assert bundle.merged_concepts is None
    assert "merged_concepts" not in bundle.model_dump(mode="json")
    assert generation_bundle_sha256(bundle) == bundle.sha256


def test_one_changed_verdict_changes_the_bundle_digest() -> None:
    _, first = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    _, second = _apply({"cat_c": "wanted", "hat_c": "unclear"})
    _, third = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    assert first.sha256 != second.sha256
    assert first.sha256 == third.sha256 == generation_bundle_sha256(first)


def _body(bundle: GenerationReferenceBundle) -> dict[str, Any]:
    return bundle.model_dump(mode="python", exclude={"sha256"})


def _row_of(body: dict[str, Any], concept_id: str) -> dict[str, Any]:
    return next(r for r in body["merged_concepts"]["rows"] if r["concept_id"] == concept_id)


def test_a_forged_bundle_cannot_keep_or_hide_a_drop() -> None:
    _, applied = _apply({"cat_c": "excluded", "hat_c": "wanted"})
    build_generation_bundle(_body(applied))  # the honest body validates
    before, _ = _apply({"cat_c": "wanted", "hat_c": "wanted"})

    def put_reference_back(body: dict[str, Any]) -> None:
        body["references"] = _body(before)["references"]
        body["allocations"] = _body(before)["allocations"]
        body["status"] = "references"

    def allocation_says_sent(body: dict[str, Any]) -> None:
        for item in body["allocations"]:
            if item["outcome"] == "dropped_concept_excluded":
                item["outcome"] = "sent"

    def allocation_other_reason(body: dict[str, Any]) -> None:
        for item in body["allocations"]:
            if item["outcome"] == "dropped_concept_excluded":
                item["outcome"] = "dropped_concept_unclear"

    def row_kept(body: dict[str, Any]) -> None:
        _row_of(body, "cat_c").update(vlm_verdict="wanted", drop_code=None, keep=True)

    def record_removed(body: dict[str, Any]) -> None:
        body["merged_concepts"] = None

    def another_prompt(body: dict[str, Any]) -> None:
        body["merged_concepts"]["request_sha256"] = "d" * 64

    def another_ledger(body: dict[str, Any]) -> None:
        body["merged_concepts"]["ledger_sha256"] = "d" * 64

    def no_bundle_digest(body: dict[str, Any]) -> None:
        body["merged_concepts"]["retrieved_bundle_sha256"] = None

    def spurious_cap(body: dict[str, Any]) -> None:
        body["cap_reasons"] = (MERGED_VLM_UNAVAILABLE,)

    def kept_row_with_a_drop(body: dict[str, Any]) -> None:
        for item in body["allocations"]:
            if item["record_id"] == "hat-1":
                item["outcome"] = "dropped_concept_excluded"

    for name, change in {
        "reference put back": put_reference_back,
        "allocation says sent": allocation_says_sent,
        "allocation names another reason": allocation_other_reason,
        "row flipped to kept": row_kept,
        "record removed": record_removed,
        "another prompt": another_prompt,
        "another ledger": another_ledger,
        "no digest of the bundle before": no_bundle_digest,
        "spurious cap": spurious_cap,
        "kept concept dropped": kept_row_with_a_drop,
    }.items():
        body = _body(applied)
        change(body)
        with pytest.raises((ValidationError, ValueError)):
            build_generation_bundle(body)
        assert name


def test_a_sent_reference_must_name_a_record_with_exactly_one_kept_concept() -> None:
    _, applied = _apply({"cat_c": "excluded", "hat_c": "wanted"})
    body = _body(applied)
    # The allocation still says the kept record; only the reference names an unbound one.
    body["references"][0]["record_id"] = "ghost-9"
    with pytest.raises(ValidationError, match="exactly one kept concept"):
        build_generation_bundle(body)


def test_a_stored_bundle_with_a_concept_drop_needs_its_record() -> None:
    before, _ = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    body = _body(before)
    body["merged_concepts"] = None
    body["allocations"][0]["outcome"] = "dropped_concept_excluded"
    with pytest.raises((ValidationError, ValueError)):
        build_generation_bundle(body)


def test_correction_reuses_only_the_service_bundle_members_the_merged_step_kept() -> None:
    before, kept = _apply({"cat_c": "excluded", "hat_c": "wanted"})

    def bindings(bundle):
        return frozenset(
            (requirement, item.record_id, item.reference_asset_id, item.blob_id)
            for item in bundle.references
            for requirement in item.requirement_ids
        )

    members = bindings(before)
    assert frozen_bundle_withheld(before, members, verification_on=False) is None
    assert frozen_bundle_withheld(kept, members, verification_on=False) == FROZEN_MEMBER_UNVERIFIED
    assert frozen_bundle_withheld(kept, bindings(kept), verification_on=False) is None
    _, unavailable = _apply({"cat_c": "wanted", "hat_c": "wanted"}, unavailable=True)
    assert frozen_bundle_withheld(unavailable, members, verification_on=False) == (
        MERGED_VLM_UNAVAILABLE
    )
    assert frozen_bundle_withheld(unavailable, frozenset(), verification_on=False) == (
        MERGED_VLM_UNAVAILABLE
    )


def test_the_verification_record_of_a_merged_bundle_keeps_both_records() -> None:
    bundle, images, ledger = _gen_bundle()
    del images, ledger
    applied = apply_concepts_to_bundle(
        bundle,
        _gen_result(bundle, {"cat_c": "wanted", "hat_c": "excluded"}),
        rule_net={},
        binding=ConceptBinding(GEN_BINDING),
    )
    verified = apply_reference_verdicts(
        applied,
        verdicts={"R1": ("keep", "ok"), "R2": ("keep", "ok")},
        failure=None,
        vlm_stage="verification",
        template_id="generation_reference_verify_v02",
        vlm_model="m",
        calls=1,
        reply_sha256s=(SHA_A,),
    )
    assert verified.merged_concepts == applied.merged_concepts
    assert verified.reference_verification.retrieved_bundle_sha256 == applied.sha256


def test_the_merged_drop_outcomes_are_exactly_the_closed_set() -> None:
    assert set(MERGED_DROP_OUTCOMES) == {
        "excluded",
        "unclear",
        "unavailable",
        "unbound",
        "ambiguous",
    }
    assert len(set(MERGED_DROP_OUTCOMES.values())) == 5


# ---------------------------------------------------------------- properties (decision 130)


@st.composite
def _cases(draw: Any) -> tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]], bool]:
    ids = tuple(f"c{k}" for k in range(draw(st.integers(1, 5))))
    gold = {item: draw(st.sampled_from(VERDICT_NAMES)) for item in ids}
    rule = {item: "vetoed_mention" for item in ids if draw(st.booleans())}
    targets = ("t0", "t1", "t2", "t3")
    binding = {
        item: tuple(sorted(draw(st.sets(st.sampled_from(targets), max_size=3)))) for item in ids
    }
    return gold, rule, binding, draw(st.booleans())


@given(_cases())
def test_a_reference_survives_only_with_exactly_one_bound_wanted_concept(
    case: tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]], bool],
) -> None:
    gold, rule, binding, unavailable = case
    evidence = evidence_for(gold, rule=rule, binding=binding, unavailable=unavailable)
    assert MergedConceptEvidence.model_validate_json(evidence.model_dump_json()) == evidence
    for target in ("t0", "t1", "t2", "t3", "t-never-bound"):
        owners = [item for item in gold if target in binding.get(item, ())]
        expected = (
            not unavailable
            and len(owners) == 1
            and gold[owners[0]] == "wanted"
            and owners[0] not in rule
        )
        assert (target_outcome(target, evidence) == "keep") == expected
        assert (edit_reason_for(target, evidence) is None) == expected
    assert set(kept_targets(evidence, ("t0", "t1", "t2", "t3"))) <= {
        t for item in gold for t in binding[item]
    }


@given(_cases())
def test_the_bundle_keeps_exactly_the_references_the_survival_rule_keeps(
    case: tuple[dict[str, str], dict[str, str], dict[str, tuple[str, ...]], bool],
) -> None:
    gold, rule, _, unavailable = case
    records = ("cat-1", "cat-2", "hat-1", "free-1")
    # Re-key the generated binding onto the fixture's records so the bundle path is exercised.
    keyed = {
        item: tuple(sorted({records[int(t[1])] for t in targets}))
        for item, targets in case[2].items()
    }
    bundle, _, _ = _gen_bundle()
    req = make_request(
        tuple(gold), original=original_prompt_envelope("job-1", PAIR), mode="generate"
    )
    result = failed_result(req) if unavailable else result_for(req, gold)
    applied = apply_concepts_to_bundle(bundle, result, rule_net=rule, binding=ConceptBinding(keyed))
    expected = []
    for record in ("cat-1", "hat-1", "cat-2"):
        owners = [item for item in gold if record in keyed[item]]
        if (
            not unavailable
            and len(owners) == 1
            and gold[owners[0]] == "wanted"
            and owners[0] not in rule
        ):
            expected.append(record)
    assert [r.record_id for r in applied.references] == expected
    assert applied.status == ("references" if expected else "text_only")
    assert [r.roster_index for r in applied.references] == list(range(1, len(expected) + 1))
    assert applied.sha256 == generation_bundle_sha256(applied)


@given(
    st.lists(st.sampled_from(VERDICT_NAMES), min_size=1, max_size=4),
    st.lists(st.booleans(), min_size=4, max_size=4),
    st.sampled_from(["flip_keep", "flip_verdict", "drop_code", "swap_reply"]),
)
def test_any_single_forged_field_of_a_valid_record_is_refused(
    verdict_list: list[str], rule_flags: list[bool], forgery: str
) -> None:
    gold = {f"c{k}": verdict for k, verdict in enumerate(verdict_list)}
    rule = {f"c{k}": "vetoed_mention" for k in range(len(gold)) if rule_flags[k]}
    evidence = evidence_for(gold, rule=rule)
    payload = _dump(evidence)
    row = payload["rows"][0]
    if forgery == "flip_keep":
        row["keep"] = not row["keep"]
    elif forgery == "flip_verdict":
        row["vlm_verdict"] = {"wanted": "excluded", "excluded": "unclear", "unclear": "wanted"}[
            row["vlm_verdict"]
        ]
    elif forgery == "drop_code":
        row["drop_code"] = "vlm_unclear" if row["drop_code"] != "vlm_unclear" else None
    else:
        payload["reply_sha256s"] = []
    with pytest.raises(ValidationError):
        MergedConceptEvidence.model_validate(payload)


# ---------------------------------------------------------------- replay of the 92 frozen cases


def test_the_92_frozen_spike_cases_replay_through_both_reference_paths() -> None:
    cases_bytes = (ROOT / "data" / "negation_vlm_spike" / "cases.jsonl").read_bytes()
    profile = yaml.safe_load(
        (ROOT / "configs" / "evaluation" / "r3-negation-vlm-spike.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert hashlib.sha256(cases_bytes).hexdigest() == profile["cases_sha256"]
    cases = spike.parse_cases(cases_bytes)
    assert len(cases) == 92
    limits = MergedVlmLimits(8, 600, profile["max_reason_characters"])
    two_concept_cases = 0
    tally = {"oracle": 0, "wrong_alone": 0, "wrong_with_rules": 0, "unavailable": 0}
    for case in cases:
        gold = {item.concept_id: item.gold for item in case.concepts}
        wanted = tuple(i for i, g in gold.items() if g == "wanted")
        excluded = {i: "ledger_negative" for i, g in gold.items() if g == "excluded"}
        ids = tuple(gold)
        req = build_merged_request(
            envelope(case.prompt),
            tuple(RetrievedConcept(i.concept_id, i.name) for i in case.concepts),
            mode="generate",
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=limits,
        )
        binding = ConceptBinding({item: (f"t-{item}",) for item in ids})
        targets = [f"t-{item}" for item in ids]
        for name, behaviour in (("oracle", "oracle"), ("wrong", "wrong")):
            result = result_for(req, gold, behaviour=behaviour)
            alone = build_merged_evidence(result, rule_net={}, binding=binding, ledger_sha256=SHA_A)
            ruled = build_merged_evidence(
                result, rule_net=excluded, binding=binding, ledger_sha256=SHA_A
            )
            kept_alone = {t[2:] for t in kept_targets(alone, targets)}
            kept_ruled = tuple(t[2:] for t in kept_targets(ruled, targets))
            if name == "oracle":
                assert kept_ruled == wanted and kept_alone == set(wanted), case.case_id
                tally["oracle"] += len(kept_ruled)
            else:
                # The wrong double keeps every excluded concept; only the rule net drops it.
                assert kept_alone == {i for i, g in gold.items() if g != "unclear"}, case.case_id
                assert kept_ruled == wanted, case.case_id
                tally["wrong_alone"] += len(kept_alone)
                tally["wrong_with_rules"] += len(kept_ruled)
        down = build_merged_evidence(
            failed_result(req), rule_net={}, binding=binding, ledger_sha256=SHA_A
        )
        assert kept_targets(down, targets) == ()
        tally["unavailable"] += len(kept_targets(down, targets))
        if len(ids) == 2:
            two_concept_cases += 1
            _replay_on_the_generation_bundle(case, gold, wanted, excluded, ids)
    assert tally["oracle"] == tally["wrong_with_rules"] < tally["wrong_alone"]
    assert tally["unavailable"] == 0 and two_concept_cases >= 10


def _replay_on_the_generation_bundle(
    case: Any, gold: dict[str, str], wanted: tuple[str, ...], excluded: dict[str, str], ids: Any
) -> None:
    bundle, _, _ = _gen_bundle()
    binding = ConceptBinding({ids[0]: ("cat-1", "cat-2"), ids[1]: ("hat-1",)})
    req = make_request(ids, original=original_prompt_envelope("job-1", PAIR), mode="generate")
    for behaviour in ("oracle", "wrong"):
        applied = apply_concepts_to_bundle(
            bundle,
            result_for(req, gold, behaviour=behaviour),
            rule_net=excluded,
            binding=binding,
        )
        survivors = {
            ids[0] if r.record_id.startswith("cat") else ids[1] for r in applied.references
        }
        assert survivors == set(wanted), (case.case_id, behaviour)
        assert applied.sha256 == generation_bundle_sha256(applied)
