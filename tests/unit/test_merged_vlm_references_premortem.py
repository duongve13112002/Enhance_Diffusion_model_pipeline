"""M2 pre-mortem catalogue as tracked tests (Gemini review, decision 130).

Each test names the catalogue class it covers (tasks/R3_MERGED_VLM_TASK.md, "M2 pre-mortem map").
Labelled doubles only; nothing here is live evidence of any model.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any, cast, get_args

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.deliverable_label import LABEL_PASSED, edit_label_for, generation_label_for
from image_correction.generation_reference_verification import apply_reference_verdicts
from image_correction.generation_references import (
    GenerationReferenceBundle,
    GenerationReferenceError,
    build_generation_bundle,
)
from image_correction.generation_retrieval import original_prompt_envelope
from image_correction.merged_concept_evidence import (
    MergedConceptEvidence,
    MergedConceptRow,
    expected_drop_code,
    target_outcome,
)
from image_correction.merged_vlm_contract import (
    MergedReplyError,
    MergedRequest,
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
    parse_merged_reply,
    render_merged_request,
)
from image_correction.merged_vlm_references import (
    ConceptBinding,
    MergedCallResult,
    apply_concepts_to_bundle,
    build_merged_evidence,
    build_merged_input,
    kept_targets,
)
from tests.support.merged_vlm_double import DoubleOutageError, MalformedKind, MergedVlmDouble
from tests.unit.test_auto_reference_stage import Harness, _ledger, _run, _source
from tests.unit.test_generation_reference_verification import (
    PAIR,
    ScriptedVerifier,
    verdicts,
    verify,
)
from tests.unit.test_merged_vlm_references import (
    GEN_BINDING,
    LIMITS,
    MAX_BYTES,
    SHA_A,
    VERDICT_NAMES,
    _apply,
    _body,
    _edit,
    _gen_bundle,
    envelope,
    evidence_for,
    failed_result,
    make_request,
    result_for,
)

EDIT_TEXT = "Cho bé mặc áo ngũ thân nhưng không đội khăn đóng"


def _kinds() -> tuple[str, ...]:
    return get_args(MalformedKind)


# ------------------------------------------------ class 1: identity and binding


@pytest.mark.parametrize("verdict", VERDICT_NAMES)
@pytest.mark.parametrize("references", [1, 2, 3, 4])
def test_all_references_sharing_concept_id_drop_when_concept_excluded_or_unclear(
    verdict: str, references: int
) -> None:
    targets = tuple(f"ref-{k}" for k in range(references))
    evidence = evidence_for(
        {"c1": verdict, "c2": "wanted"}, binding={"c1": targets, "c2": ("other",)}
    )
    survivors = kept_targets(evidence, targets)
    assert survivors == (targets if verdict == "wanted" else ())
    assert kept_targets(evidence, ("other",)) == ("other",)
    row = evidence.rows[0]
    # One row governs every reference of the concept; none is left unjudged.
    assert row.bound == tuple(sorted(targets)) and row.keep == (verdict == "wanted")


def test_a_permuted_reply_binds_verdicts_by_concept_id_not_by_position() -> None:
    req = make_request(("c_shoes", "c_shirt"))
    payload = json.loads(
        MergedVlmDouble.oracle({"c_shoes": "excluded", "c_shirt": "wanted"})(
            render_merged_request(req)
        )
    )
    payload["concepts"].reverse()
    text = json.dumps(payload)
    reply = parse_merged_reply(text, req, max_response_bytes=MAX_BYTES)
    stored = _stored(text)
    result = MergedCallResult(render_merged_request(req), reply, None, "m", "local", 1, (stored,))
    evidence = build_merged_evidence(
        result,
        rule_net={},
        binding=ConceptBinding({"c_shoes": ("t-shoes",), "c_shirt": ("t-shirt",)}),
        ledger_sha256=SHA_A,
    )
    assert [row.concept_id for row in evidence.rows] == ["c_shoes", "c_shirt"]
    assert kept_targets(evidence, ("t-shoes", "t-shirt")) == ("t-shirt",)
    # An alien, repeated or missing id is a whole-reply refusal, never a partial application.
    for tamper in (
        lambda p: p["concepts"].pop(),
        lambda p: p["concepts"].append(dict(p["concepts"][0])),
        lambda p: p["concepts"][0].update(concept_id="c_alien"),
    ):
        broken = json.loads(text)
        tamper(broken)
        with pytest.raises(MergedReplyError) as caught:
            parse_merged_reply(json.dumps(broken), req, max_response_bytes=MAX_BYTES)
        assert caught.value.code == "concept_id_set"


def _stored(text: str) -> Any:
    from image_correction.auto_reference_artifacts import StoredReply

    return StoredReply(
        stage="merged_vlm", sha256=hashlib.sha256(text.encode()).hexdigest(), content=text
    )


def test_unregistered_reference_concept_id_fails_closed() -> None:
    # A concept the request never held cannot be bound; a reference nobody owns is dropped.
    req = make_request(("c1",))
    result = result_for(req, {"c1": "wanted"})
    with pytest.raises(ValueError, match="binding names a concept"):
        build_merged_evidence(
            result,
            rule_net={},
            binding=ConceptBinding({"unregistered_entity": ("ref-1",)}),
            ledger_sha256=SHA_A,
        )
    evidence = build_merged_evidence(
        result, rule_net={}, binding=ConceptBinding({"c1": ("ref-1",)}), ledger_sha256=SHA_A
    )
    assert target_outcome("ref_orphan", evidence) == "unbound"
    _, applied = _apply({"cat_c": "wanted", "hat_c": "wanted"}, binding={"cat_c": ("cat-1",)})
    outcomes = {a.record_id: a.outcome for a in applied.allocations}
    assert outcomes == {
        "cat-1": "sent",
        "hat-1": "dropped_concept_unbound",
        "cat-2": "dropped_concept_unbound",
    }


def test_retry_invalidates_concept_verdicts_when_the_prompt_changes() -> None:
    bundle, _, _ = _gen_bundle()
    other = make_request(("cat_c",), original=original_prompt_envelope("job-2", "entity:dog"))
    stale = result_for(other, {"cat_c": "wanted"})
    with pytest.raises(GenerationReferenceError, match="another request"):
        apply_concepts_to_bundle(
            bundle, stale, rule_net={}, binding=ConceptBinding({"cat_c": ("cat-1",)})
        )
    # A stored record moved onto another request's bundle fails the same binding at replay.
    _, applied = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    body = _body(applied)
    body["original_prompt_sha256"] = "e" * 64
    with pytest.raises((ValidationError, ValueError)):
        build_generation_bundle(body)
    body = _body(applied)
    body["ledger_sha256"] = "e" * 64
    with pytest.raises((ValidationError, ValueError)):
        build_generation_bundle(body)


def test_edit_and_generation_reference_stages_agree_on_concept_verdicts(tmp_path: Path) -> None:
    gold = {"hat_c": "wanted", "cat_c": "excluded"}
    rule = {"cat_c": "vetoed_mention"}
    _, edit_result, _ = _edit(tmp_path, gold, rule=rule)
    edit_rows = edit_result.evidence.merged_concepts.rows
    _, applied = _apply(gold, rule=rule)
    generation_rows = applied.merged_concepts.rows

    def strip(rows: Any) -> list[dict[str, Any]]:
        return [row.model_dump(mode="json", exclude={"bound"}) for row in rows]

    assert strip(edit_rows) == strip(generation_rows)
    assert [r.drop_code for r in edit_rows if not r.keep] == ["both_excluded"]


def test_identifiers_are_compared_exactly_without_case_slug_or_unicode_folding() -> None:
    req = make_request(("khan_dong", "Khan_Dong"))
    result = result_for(req, {"khan_dong": "excluded", "Khan_Dong": "wanted"})
    evidence = build_merged_evidence(
        result,
        rule_net={},
        binding=ConceptBinding({"khan_dong": ("t1",), "Khan_Dong": ("t2",)}),
        ledger_sha256=SHA_A,
    )
    assert kept_targets(evidence, ("t1", "t2")) == ("t2",)
    for near in ("khan-dong", "KHAN_DONG", "khan_dong ", "khân_dong"):
        with pytest.raises(ValueError):
            build_merged_evidence(
                result,
                rule_net={},
                binding=ConceptBinding({near: ("t1",)}),
                ledger_sha256=SHA_A,
            )
    composed = unicodedata.normalize("NFC", "té")
    decomposed = unicodedata.normalize("NFD", "té")
    evidence = evidence_for({"c1": "wanted"}, binding={"c1": (composed,)})
    assert target_outcome(composed, evidence) == "keep"
    assert target_outcome(decomposed, evidence) == "unbound"
    assert target_outcome(composed.upper(), evidence) == "unbound"


# ------------------------------------------------ class 2: negation and quantity


def test_negation_scope_isolation_does_not_bleed_to_coordinate_concepts() -> None:
    gold = {"ao_ngu_than_nam": "wanted", "khan_dong": "excluded", "giay": "wanted"}
    evidence = evidence_for(gold, rule={"khan_dong": "excluded_span"})
    assert kept_targets(evidence, [f"t-{item}" for item in gold]) == (
        "t-ao_ngu_than_nam",
        "t-giay",
    )
    assert [(r.concept_id, r.keep) for r in evidence.rows] == [
        ("ao_ngu_than_nam", True),
        ("khan_dong", False),
        ("giay", True),
    ]


@given(
    st.lists(st.sampled_from(VERDICT_NAMES), min_size=1, max_size=4),
    st.lists(st.booleans(), min_size=4, max_size=4),
)
def test_an_unclear_verdict_never_keeps_whatever_the_rule_net_says(
    verdict_list: list[str], rule_flags: list[bool]
) -> None:
    gold = {f"c{k}": verdict for k, verdict in enumerate(verdict_list)}
    rule = {f"c{k}": "vetoed_mention" for k in range(len(gold)) if rule_flags[k]}
    for row in evidence_for(gold, rule=rule).rows:
        if row.vlm_verdict == "unclear":
            assert not row.keep
            # The rule exclusion names the drop when it also applies (contract order).
            assert row.drop_code == (
                "rule_excluded" if row.rule_verdict == "excluded" else "vlm_unclear"
            )


# ------------------------------------------------ class 3: evidence


def test_every_dropped_reference_has_a_verifiable_evidence_row_with_its_exact_drop_code() -> None:
    gold = {"c1": "wanted", "c2": "excluded", "c3": "unclear"}
    binding = {"c1": ("cat-1",), "c2": ("hat-1",), "c3": ("cat-2",)}
    before, applied = _apply(gold, binding=binding)
    record = applied.merged_concepts
    assert len(record.rows) == len(gold)
    dropped = {a.record_id: a.outcome for a in applied.allocations if a.outcome != "sent"}
    assert dropped == {"hat-1": "dropped_concept_excluded", "cat-2": "dropped_concept_unclear"}
    # Reference count: retrieved - kept == dropped allocations; each ties back to one row.
    assert len(before.references) - len(applied.references) == len(dropped)
    for record_id, outcome in dropped.items():
        (owner,) = [row for row in record.rows if record_id in row.bound]
        assert not owner.keep
        by_code = {
            "vlm_excluded": "dropped_concept_excluded",
            "vlm_unclear": "dropped_concept_unclear",
        }
        assert outcome == by_code[owner.drop_code or ""]


def test_row_invariants_reject_every_contradictory_state() -> None:
    reasons: tuple[Any, ...] = (None, "vetoed_mention")
    accepted = 0
    for rule, reason, vlm, keep, drop, disagree in itertools.product(
        ("excluded", "passed"),
        reasons,
        ("wanted", "excluded", "unclear", "unavailable"),
        (True, False),
        (
            None,
            "rule_excluded",
            "vlm_excluded",
            "both_excluded",
            "vlm_unclear",
            "merged_vlm_unavailable",
        ),
        (True, False),
    ):
        payload = {
            "concept_id": "c1",
            "rule_verdict": rule,
            "rule_reason": reason,
            "vlm_verdict": vlm,
            "reason": None if vlm == "unavailable" else "r",
            "keep": keep,
            "drop_code": drop,
            "rule_disagrees": disagree,
            "bound": [],
        }
        consistent = (
            (rule == "excluded") == (reason is not None)
            and drop == expected_drop_code(rule, vlm)
            and keep == (drop is None)
            and disagree == (rule == "excluded" and vlm == "wanted")
        )
        try:
            MergedConceptRow.model_validate(payload)
        except ValidationError:
            assert not consistent, payload
        else:
            assert consistent, payload
            accepted += 1
    assert accepted == 8  # one consistent row per (rule verdict, VLM verdict) pair


def test_the_rule_disagreement_is_recorded_on_the_edit_stage_too(tmp_path: Path) -> None:
    _, stage_result, _ = _edit(
        tmp_path, {"hat_c": "wanted", "cat_c": "wanted"}, rule={"cat_c": "excluded_span"}
    )
    row = next(r for r in stage_result.evidence.merged_concepts.rows if r.concept_id == "cat_c")
    assert row.rule_disagrees and row.drop_code == "rule_excluded" and not row.keep
    keyword = next(k for k in stage_result.evidence.keywords if k.query == "cat")
    assert (keyword.decision, keyword.decision_reason) == ("no_reference", "concept_not_wanted")


def test_the_reply_digest_binds_the_raw_transport_text_not_a_reserialization() -> None:
    req = make_request(("c1",))
    canonical = MergedVlmDouble.oracle({"c1": "wanted"})(render_merged_request(req))
    pretty = json.dumps(json.loads(canonical), indent=4, ensure_ascii=False) + "\n"
    assert pretty != canonical
    reply = parse_merged_reply(pretty, req, max_response_bytes=MAX_BYTES)
    result = MergedCallResult(
        render_merged_request(req), reply, None, "m", "local", 1, (_stored(pretty),)
    )
    evidence = build_merged_evidence(
        result, rule_net={}, binding=ConceptBinding({"c1": ("t",)}), ledger_sha256=SHA_A
    )
    assert evidence.reply_sha256s == (hashlib.sha256(pretty.encode()).hexdigest(),)
    assert evidence.reply_sha256s != (hashlib.sha256(canonical.encode()).hexdigest(),)
    # The stored artifact must be the received text; another text with the same claim is refused.
    with pytest.raises(ValueError, match="last received reply"):
        MergedCallResult(
            render_merged_request(req), reply, None, "m", "local", 1, (_stored(canonical),)
        )


# ------------------------------------------------ class 4: failure and availability


def _unavailable_everywhere(tmp_path: Path, failure: str) -> None:
    _, stage_result, _ = _edit(
        tmp_path / "edit",
        {"hat_c": "wanted", "cat_c": "wanted"},
        unavailable=True,
        failure=failure,
        calls=1,
    )
    record = stage_result.evidence.merged_concepts
    assert record.status == "unavailable" and record.failure == failure
    assert {k.decision for k in stage_result.evidence.keywords} == {"text_only"}
    assert stage_result.evidence.cap_reasons == ("auto_reference_merged_vlm_unavailable",)
    bundle, _, _ = _gen_bundle()
    req = make_request(
        ("cat_c", "hat_c"), original=original_prompt_envelope("job-1", PAIR), mode="generate"
    )
    applied = apply_concepts_to_bundle(
        bundle,
        failed_result(req, calls=1, failure=failure),
        rule_net={},
        binding=ConceptBinding(GEN_BINDING),
    )
    assert applied.references == () and applied.status == "text_only"
    assert applied.merged_concepts.failure == failure
    assert applied.cap_reasons == ("merged_vlm_unavailable",)
    # M2 F5: the cap is what keeps the delivery from a clean pass, so the label says so.
    for caps in (stage_result.evidence.cap_reasons, applied.cap_reasons):
        assert caps
        assert generation_label_for("completed", gate_passed=True, cap_reasons=caps).label != (
            LABEL_PASSED
        )
        assert edit_label_for("completed", reason_code=None, defect_reasons=caps).label != (
            LABEL_PASSED
        )


def test_a_vlm_outage_drops_all_references_without_blocking_the_job(tmp_path: Path) -> None:
    req = make_request(("cat_c", "hat_c"))
    with pytest.raises(DoubleOutageError):
        MergedVlmDouble.outage()(render_merged_request(req))
    _unavailable_everywhere(tmp_path, "model_call_failed")


@pytest.mark.parametrize("kind", _kinds())
def test_a_malformed_reply_drops_all_references_and_records_the_closed_failure_code(
    tmp_path: Path, kind: str
) -> None:
    plan_required = kind != "plan_unexpected"
    req = build_merged_request(
        envelope(EDIT_TEXT),
        (RetrievedConcept("cat_c", "Cat"), RetrievedConcept("hat_c", "Hat")),
        mode="edit",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=plan_required,
        limits=LIMITS,
        max_atomic_excerpt_units=4,
    )
    double = MergedVlmDouble.malformed({"cat_c": "wanted", "hat_c": "wanted"}, cast(Any, kind))
    text = double(render_merged_request(req))
    with pytest.raises(MergedReplyError) as caught:
        parse_merged_reply(text, req, max_response_bytes=MAX_BYTES)
    # The closed code of the refusal is the failure the record carries; nothing is salvaged.
    _unavailable_everywhere(tmp_path, caught.value.code)


@given(st.from_regex(r"[a-z][a-z0-9_]{0,63}", fullmatch=True), st.integers(0, 3))
def test_any_failure_code_leaves_no_surviving_reference(failure: str, calls: int) -> None:
    req = make_request(("c1", "c2"))
    evidence = build_merged_evidence(
        failed_result(req, calls=calls, failure=failure),
        rule_net={},
        binding=ConceptBinding({"c1": ("t1",), "c2": ("t2", "t3")}),
        ledger_sha256=SHA_A,
    )
    assert kept_targets(evidence, ("t1", "t2", "t3", "t4")) == ()
    assert all(row.drop_code == "merged_vlm_unavailable" for row in evidence.rows)


def test_a_cancelled_stage_does_not_call_the_audit_with_a_merged_input(tmp_path: Path) -> None:
    original, ledger = _ledger()
    harness = Harness(tmp_path, ledger)
    req = make_request(("hat_c",), original=original, mode="edit")
    merged = build_merged_input(
        result_for(req, {"hat_c": "wanted"}),
        rule_net={},
        binding=ConceptBinding({"hat_c": (harness.hat,)}),
        ledger_sha256=ledger.sha256,
    )
    result = _run(
        harness, ledger, original, _source(tmp_path), merged=merged, cancelled=lambda: True
    )
    assert harness.judge.calls == [] and result.evidence.audit_calls == 0
    assert result.evidence.merged_concepts == merged.evidence


# ------------------------------------------------ class 5: image verification


def test_a_wanted_concept_does_not_bypass_the_downstream_image_verification_example_4() -> None:
    bundle, images, ledger = _gen_bundle()
    _, applied = _apply({"cat_c": "wanted", "hat_c": "wanted"})
    verifier = ScriptedVerifier(
        verdicts(R1="drop_conflict", R2="drop_conflict", R3="drop_conflict")
    )
    verified = verify(verifier, applied, images, ledger).bundle
    asked = [
        wire_id
        for call in verifier.calls
        for wire_id in call["schema"]["properties"]["verdicts"]["items"]["properties"][
            "reference_id"
        ]["enum"]
    ]
    assert asked == ["R1", "R2", "R3"] and verified.references == ()
    outcomes = {a.outcome for a in verified.allocations}
    # The image drop is distinct from a concept drop in the evidence.
    assert outcomes == {"dropped_reference_conflict"}
    assert verified.merged_concepts is not None
    assert all(row.keep for row in verified.merged_concepts.rows)
    assert bundle.sha256 != verified.sha256


def test_a_dropped_concept_never_reaches_the_image_verifier() -> None:
    _, images, ledger = _gen_bundle()
    _, applied = _apply({"cat_c": "excluded", "hat_c": "unclear"})
    verifier = ScriptedVerifier()
    result = verify(verifier, applied, images, ledger)
    assert verifier.calls == [] and result.bundle is applied
    assert result.status == "not_applicable"


def test_an_image_keep_cannot_override_a_concept_exclusion() -> None:
    _, applied = _apply({"cat_c": "wanted", "hat_c": "excluded"})
    assert [r.record_id for r in applied.references] == ["cat-1", "cat-2"]
    # A verdict for the dropped reference's old roster slot is refused outright.
    with pytest.raises(GenerationReferenceError, match="every retrieved reference"):
        apply_reference_verdicts(
            applied,
            verdicts={"R1": ("keep", "ok"), "R2": ("keep", "ok"), "R3": ("keep", "ok")},
            failure=None,
            vlm_stage="verification",
            template_id="generation_reference_verify_v02",
            vlm_model="m",
            calls=1,
            reply_sha256s=(SHA_A,),
        )
    # Forging the dropped allocation back to sent is refused by the bundle validator.
    body = _body(applied)
    for item in body["allocations"]:
        if item["record_id"] == "hat-1":
            item["outcome"] = "sent"
    with pytest.raises((ValidationError, ValueError)):
        build_generation_bundle(body)


@given(
    st.lists(st.sampled_from(VERDICT_NAMES), min_size=2, max_size=2),
    st.lists(st.booleans(), min_size=2, max_size=2),
    st.lists(
        st.sampled_from(["keep", "drop_conflict", "drop_off_concept", "unknown"]),
        min_size=3,
        max_size=3,
    ),
)
def test_a_reference_is_in_the_final_bundle_only_with_concept_wanted_rule_passed_image_keep(
    concept_verdicts: list[str], rule_flags: list[bool], image_verdicts: list[str]
) -> None:
    gold = {"cat_c": concept_verdicts[0], "hat_c": concept_verdicts[1]}
    rule = {name: "vetoed_mention" for name, flag in zip(gold, rule_flags, strict=True) if flag}
    _, applied = _apply(gold, rule=rule)
    wire = {f"R{r.roster_index}": r.record_id for r in applied.references}
    image = {
        record: image_verdicts[("cat-1", "hat-1", "cat-2").index(record)]
        for record in wire.values()
    }
    final = (
        apply_reference_verdicts(
            applied,
            verdicts={wire_id: (image[record], "ok") for wire_id, record in wire.items()},
            failure=None,
            vlm_stage="verification",
            template_id="generation_reference_verify_v02",
            vlm_model="m",
            calls=1,
            reply_sha256s=(SHA_A,),
        )
        if wire
        else applied
    )
    expected = [
        record
        for record in ("cat-1", "hat-1", "cat-2")
        if record in wire.values() and image[record] == "keep"
    ]
    assert [r.record_id for r in final.references] == expected
    for record in expected:
        owner = "cat_c" if record.startswith("cat") else "hat_c"
        assert gold[owner] == "wanted" and owner not in rule


# ------------------------------------------------ class 6: labels and passed status


def test_the_caller_reads_the_keep_flag_never_the_rule_verdict_alone() -> None:
    evidence = evidence_for({"khan_dong": "excluded"})
    (row,) = evidence.rows
    assert row.rule_verdict == "passed" and row.vlm_verdict == "excluded"
    assert not row.keep and target_outcome("t-khan_dong", evidence) == "excluded"


def test_a_schema_valid_reply_with_only_unclear_or_excluded_keeps_nothing() -> None:
    for verdict in ("unclear", "excluded"):
        evidence = evidence_for({"c1": verdict, "c2": verdict})
        assert kept_targets(evidence, ("t-c1", "t-c2")) == ()
        _, applied = _apply({"cat_c": verdict, "hat_c": verdict})
        assert applied.references == () and applied.status == "text_only"


def test_an_outage_or_exhausted_escalation_caps_the_job_and_blocks_the_passed_label(
    tmp_path: Path,
) -> None:
    for failure in ("budget_refused", "cloud_not_allowed"):
        _unavailable_everywhere(tmp_path / failure, failure)


# ------------------------------------------------ class 7: concurrency and resume


def test_concurrent_jobs_with_conflicting_verdicts_do_not_leak_state() -> None:
    def job(wanted: bool) -> tuple[Any, ...]:
        verdict = "wanted" if wanted else "excluded"
        evidence = evidence_for(
            {"ao": verdict, "khan": "wanted"}, binding={"ao": ("t",), "khan": ("u",)}
        )
        return (kept_targets(evidence, ("t", "u")), evidence.model_dump_json())

    sequential = {flag: job(flag) for flag in (True, False)}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [(flag, pool.submit(job, flag)) for _ in range(40) for flag in (True, False)]
        for flag, future in futures:
            assert future.result() == sequential[flag]
    assert sequential[True][0] == ("t", "u") and sequential[False][0] == ("u",)


def test_concept_and_reference_data_structures_are_strictly_frozen() -> None:
    owned = {"c1": ["t1"]}
    binding = ConceptBinding(owned)  # type: ignore[arg-type]
    owned["c1"].append("t2")
    owned["c2"] = ["t3"]
    assert binding.targets_of("c1") == ("t1",) and binding.targets_of("c2") == ()
    with pytest.raises(TypeError):
        binding.targets["c9"] = ("x",)  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        binding.targets = {}  # type: ignore[misc]
    evidence = evidence_for({"c1": "wanted"})
    for frozen, name in ((evidence, "status"), (evidence.rows[0], "keep")):
        with pytest.raises(ValidationError):
            setattr(frozen, name, "applied")
    result = result_for(make_request(("c1",)), {"c1": "wanted"})
    with pytest.raises(FrozenInstanceError):
        result.calls = 9  # type: ignore[misc]


def test_a_checkpoint_round_trip_revalidates_every_decision_invariant() -> None:
    _, applied = _apply({"cat_c": "excluded", "hat_c": "wanted"})
    again = GenerationReferenceBundle.model_validate_json(applied.model_dump_json())
    assert again == applied and again.sha256 == applied.sha256
    forged = json.loads(applied.model_dump_json())
    row = next(r for r in forged["merged_concepts"]["rows"] if r["concept_id"] == "cat_c")
    row.update(keep=True, drop_code="vlm_excluded")
    with pytest.raises(ValidationError):
        GenerationReferenceBundle.model_validate_json(json.dumps(forged))
    forged = json.loads(applied.model_dump_json())
    forged["sha256"] = "f" * 64
    with pytest.raises((ValidationError, ValueError)):
        GenerationReferenceBundle.model_validate_json(json.dumps(forged))


# ------------------------------------------------ class 8: configuration and decision 315


def test_the_record_bounds_have_no_source_ceiling_for_profile_values() -> None:
    big = MergedVlmLimits(
        max_concepts_per_call=500, description_max_characters=100_000, max_reason_characters=5_000
    )
    req = build_merged_request(
        envelope("x"),
        tuple(RetrievedConcept(f"c{k}", f"Concept {k}") for k in range(300)),
        mode="generate",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=False,
        limits=big,
        max_atomic_excerpt_units=4,
    )
    gold = dict.fromkeys(req.concept_ids, "wanted")
    evidence = build_merged_evidence(
        result_for_big(req, gold),
        rule_net={},
        binding=ConceptBinding({item: (f"t-{item}",) for item in req.concept_ids}),
        ledger_sha256=SHA_A,
    )
    assert evidence.max_reason_characters == 5_000 and len(evidence.rows) == 300
    payload = json.loads(evidence.model_dump_json())
    payload["rows"][0]["reason"] = "r" * 5_000
    assert MergedConceptEvidence.model_validate(payload).rows[0].reason == "r" * 5_000
    payload["rows"][0]["reason"] = "r" * 5_001
    with pytest.raises(ValidationError):
        MergedConceptEvidence.model_validate(payload)


def result_for_big(req: MergedRequest, gold: dict[str, str]) -> MergedCallResult:
    rendered = render_merged_request(req)
    text = MergedVlmDouble(gold=gold)(rendered)
    reply = parse_merged_reply(text, req, max_response_bytes=10_000_000)
    return MergedCallResult(rendered, reply, None, "m", "local", 1, (_stored(text),))
