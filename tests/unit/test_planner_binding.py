"""CPU binding oracles and fail-closed planner v3 contracts; no provider calls."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import classify_failed_planner_text
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    ExtractionMethod,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    resolve_planner_payload,
)
from tests.unit.test_requirement_planner import invocation

ROOT = Path(__file__).resolve().parents[2]


def payload(excerpt: str = "red", *, depends: list[int] | None = None) -> dict:
    return {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": excerpt,
                "atomic": True,
                "depends_on": [0] if depends is None else depends,
            },
            {"segment": 0, "kind": "entity", "excerpt": "plate", "atomic": True},
        ],
    }


def ledger(reply: dict, prompt: str = "red cup plate") -> RequirementLedger:
    original = build_prompt_envelope(
        prompt_id="binding-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    return ledger_from_planner_payload(
        edit_instruction=False,
        original=original,
        enhanced=None,
        payload=RequirementPlannerPayload.model_validate(reply),
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="qwen-requirement-planner",
        attempts=(),
        order_verdicts=None,
    )


@pytest.mark.parametrize(
    ("rule", "code"),
    [
        ("version", "binding_version"),
        ("duplicate", "binding_duplicate"),
        ("self", "binding_self"),
        ("range", "binding_range"),
        ("negative", "binding_range"),
        ("cycle", "binding_cycle"),
        ("kind", "binding_kind"),
        ("target_kind", "binding_target_kind"),
    ],
)
def test_schema_binding_refusals_have_precise_redacted_codes(rule: str, code: str) -> None:
    reply = payload()
    dependent = reply["requirements"][1]
    if rule == "version":
        reply["contract_version"] = "2"
        reply.pop("coverage_complete")
        for entry in reply["requirements"]:
            entry.pop("atomic", None)
    elif rule == "duplicate":
        dependent["depends_on"] = [0, 0]
    elif rule == "self":
        dependent["depends_on"] = [1]
    elif rule == "range":
        dependent["depends_on"] = [3]
    elif rule == "negative":
        dependent["depends_on"] = [-1]
    elif rule == "cycle":
        reply["requirements"][0]["depends_on"] = [1]
    elif rule == "kind":
        dependent["kind"] = "global"
    elif rule == "target_kind":
        reply["requirements"][0]["kind"] = "attribute"
    with pytest.raises(ValidationError) as error:
        RequirementPlannerPayload.model_validate(reply)
    assert error.value.errors()[0]["type"] == f"planner_{code}"
    classification = classify_failed_planner_text(json.dumps(reply), 4096)
    assert classification.locations == ("root",)
    assert classification.codes == (code,)


@pytest.mark.parametrize("target", [True, "0", 0.0, None])
def test_binding_indices_are_strict_integers(target: object) -> None:
    reply = payload()
    reply["requirements"][1]["depends_on"] = [target]
    with pytest.raises(ValidationError):
        RequirementPlannerPayload.model_validate(reply)


@pytest.mark.parametrize(
    "kind", ["attribute", "count", "identity", "relation", "event", "negative"]
)
def test_all_compatible_kinds_can_bind_standalone_spans(kind: str) -> None:
    reply = payload()
    reply["requirements"][1]["kind"] = kind
    result = ledger(reply)
    by_text = {item.text: item for item in result.requirements}
    assert by_text["red"].depends_on == (by_text["cup"].id,)
    assert by_text["red"].binding_evidence == "explicit_no_inference"
    assert result.status.value == "complete"
    assert RequirementLedger.model_validate(result.model_dump(mode="json")).sha256 == result.sha256


def test_standalone_attribute_binding_is_durable_model_evidence() -> None:
    result = ledger(payload())
    restored = RequirementLedger.model_validate_json(result.model_dump_json())
    assert restored.sha256 == result.sha256
    assert restored.model_coverage_complete is True
    attribute = next(item for item in restored.requirements if item.kind.value == "attribute")
    assert attribute.model_atomic is True
    assert attribute.binding_evidence == "explicit_no_inference"
    assert attribute.depends_on == (
        next(item.id for item in restored.requirements if item.text == "cup"),
    )


def test_explicit_binding_never_needs_text_inference() -> None:
    result = ledger(payload("red cup"))
    attribute = next(item for item in result.requirements if item.kind.value == "attribute")
    assert attribute.binding_evidence == "explicit_no_inference"
    assert attribute.depends_on == (
        next(item.id for item in result.requirements if item.text == "cup"),
    )


@pytest.mark.parametrize("depends", [[2], []])
def test_model_binding_executes_without_a_containment_veto(depends: list[int]) -> None:
    result = ledger(payload("red cup", depends=depends))
    assert result.status.value == "complete"
    attribute = next(item for item in result.requirements if item.kind.value == "attribute")
    expected = (
        ()
        if not depends
        else (next(item.id for item in result.requirements if item.text == "plate"),)
    )
    assert attribute.depends_on == expected


@pytest.mark.parametrize("unbound", [0, 1])
def test_unbound_binding_endpoint_refuses_entire_ledger(unbound: int) -> None:
    reply = payload()
    reply["requirements"][unbound]["excerpt"] = "invented"
    result = ledger(reply)
    assert result.requirements == ()
    assert "planner_binding_unbound" in {item.code for item in result.diagnostics}


@pytest.mark.parametrize("second", [[2], None])
def test_duplicate_obligations_with_conflicting_bindings_refuse(second: list[int] | None) -> None:
    reply = payload()
    duplicate = dict(reply["requirements"][1])
    if second is None:
        duplicate.pop("depends_on")
    else:
        duplicate["depends_on"] = second
    reply["requirements"].append(duplicate)
    result = ledger(reply)
    assert result.requirements == ()
    assert "planner_binding_duplicate_conflict" in {item.code for item in result.diagnostics}


def test_identical_duplicate_binding_and_forward_references_are_valid() -> None:
    reply = payload()
    reply["requirements"].append(dict(reply["requirements"][1]))
    assert len(ledger(reply).requirements) == 3
    reply = payload()
    reply["requirements"][1]["depends_on"] = [2]
    result = ledger(reply)
    assert next(item for item in result.requirements if item.text == "red").depends_on == (
        next(item.id for item in result.requirements if item.text == "plate"),
    )


@pytest.mark.parametrize(
    ("prompt", "entity", "attribute", "code"),
    [
        ("red cup blue cup", "cup", "red", "planner_binding_ambiguous"),
        ("red cup red plate", "cup", "red", "planner_binding_ambiguous"),
        ("red cup blue cup", "CUP", "red", "planner_binding_unbound"),
        # A different case no longer makes a second place (decision 533, exact case wins):
        # "red cup blue CUP" and "RED cup red plate" are unique, see test_planner_wf_fix.py.
    ],
)
def test_ambiguous_explicit_endpoints_refuse_even_with_full_coverage(
    prompt: str, entity: str, attribute: str, code: str
) -> None:
    reply = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": entity},
            {"segment": 0, "kind": "attribute", "excerpt": attribute, "depends_on": [0]},
            {"segment": 0, "kind": "entity", "excerpt": entity},
            {"segment": 0, "kind": "global", "excerpt": prompt},
        ],
    }
    result = ledger(reply, prompt)
    assert result.status.value == result.coverage_verdict.value == "needs_review"
    assert result.requirements == ()
    assert code in {item.code for item in result.diagnostics}
    assert result.planner_payload_version == "3"
    # Omission cannot turn ambiguous evidence into a trusted legacy fallback.
    reply["requirements"][1].pop("depends_on")
    assert ledger(reply, prompt).coverage_verdict.value == "needs_review"
    reply["contract_version"] = "2"
    assert ledger(reply, prompt).coverage_verdict.value == "needs_review"


def test_distinct_repeated_entity_mentions_cannot_collapse_into_trusted_bindings() -> None:
    reply = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "attribute", "excerpt": "blue", "depends_on": [2]},
            {"segment": 0, "kind": "global", "excerpt": "red cup blue cup"},
        ],
    }
    result = ledger(reply, "red cup blue cup")
    assert result.requirements == ()
    assert result.status.value == result.coverage_verdict.value == "needs_review"
    assert "planner_binding_ambiguous" in {item.code for item in result.diagnostics}


def test_ambiguous_binding_issue_is_release_blocking() -> None:
    from image_correction.requirement_ledger import PlannerIssue

    assert PlannerIssue("binding_ambiguous", 0, "Multiple source occurrences.").blocking


def test_omitted_model_binding_stays_review_without_a_legacy_fallback() -> None:
    reply = payload("red cup")
    reply["requirements"][1].pop("depends_on")
    assert ledger(reply).coverage_verdict.value == "needs_review"
    reply.pop("coverage_complete")
    for entry in reply["requirements"]:
        entry.pop("atomic", None)
    reply["contract_version"] = "2"
    old = ledger(reply)
    assert old.coverage_verdict.value == "needs_review"
    reply.pop("contract_version")
    assert ledger(reply).sha256 == old.sha256


@pytest.mark.parametrize("filename", ["planner_tuning_wp13.json", "planner_heldout_wp13.json"])
def test_existing_frozen_fixture_replies_remain_backward_compatible(filename: str) -> None:
    fixture_path = ROOT / "tests/fixtures" / filename
    frozen = dict(
        zip(
            ("planner_tuning_wp13.json", "planner_heldout_wp13.json"),
            (
                "79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea",
                "2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef",
            ),
            strict=True,
        )
    )
    data = fixture_path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == frozen[filename]
    for case in json.loads(data)["cases"]:
        original = build_prompt_envelope(
            prompt_id="legacy-fixture",
            role=PromptRole.ORIGINAL,
            raw_content=case["prompt"],
            declared_format=PromptFormat(case["format"]),
        )
        reply = {
            "contract_version": "2",
            "requirements": [
                {
                    "segment": entry["segment_index"],
                    "kind": entry["kind"],
                    "excerpt": entry["excerpt"],
                }
                for entry in case["gold"]
            ],
        }
        old = RequirementPlannerPayload.model_validate(reply)
        reply["contract_version"] = "3"
        new = RequirementPlannerPayload.model_validate(reply)
        assert resolve_planner_payload(original, old) == resolve_planner_payload(original, new)


@pytest.mark.parametrize("profile", ["dev.yaml", "linux-h200.yaml"])
def test_configured_planner_rendering_preserves_the_full_prompt(profile: str) -> None:
    from image_correction.requirement_ledger import PlannerAttemptKind
    from image_correction.requirement_planner import render_requirement_planner_prompt

    config = yaml.safe_load((ROOT / "configs" / profile).read_text(encoding="utf-8"))
    for prompt in ("red cup plate", "蓝色杯子", "cốc xanh"):
        rendered = render_requirement_planner_prompt(
            invocation(raw=prompt).model_copy(update={"enhanced_prompt": None}),
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            include_source_image=config["requirement_planner"]["include_source_image"],
        )
        assert json.loads(rendered.user_text)["original_prompt"] == prompt
        assert (
            rendered.include_source_image == config["requirement_planner"]["include_source_image"]
        )
    # Tokenizer/provider qualification remains not_run, not inferred from byte counts.


@pytest.mark.parametrize(
    "rule",
    [
        "version",
        "kind",
        "target_kind",
        "offsets",
        "target_offsets",
    ],
)
def test_durable_explicit_binding_evidence_is_revalidated(rule: str) -> None:
    result = ledger(payload("red"))
    stored = result.model_dump(mode="json")
    attribute = next(item for item in stored["requirements"] if item["kind"] == "attribute")
    target = next(item for item in stored["requirements"] if item["text"] == "cup")
    if rule == "version":
        stored.pop("planner_payload_version")
    elif rule == "kind":
        attribute["kind"] = "global"
    elif rule == "target_kind":
        target["kind"] = "global"
    elif rule == "offsets":
        attribute["source"].update(start=None, end=None)
    elif rule == "target_offsets":
        target["source"].update(start=None, end=None)
    with pytest.raises(ValidationError, match="explicit binding evidence"):
        RequirementLedger.model_validate(stored)


def test_explicit_dependency_conflict_still_routes_reconciliation_to_review() -> None:
    from image_correction.requirement_reconciliation import reconcile_qwen_observations

    trusted = ledger(payload())
    observations = {
        "contract_version": "1",
        "stage": "requirement_observation",
        "ledger_sha256": trusted.sha256,
        "observations": [
            {
                "requirement_id": item.id,
                "status": "violated" if item.text == "cup" else "satisfied",
                "observation_type": "not_observed" if item.text == "cup" else "visible",
                "evidence": "Synthetic contract observation.",
            }
            for item in trusted.requirements
        ],
        "recommendation": "unchanged",
        "edit_requirement_ids": [],
        "coverage_notes": "Synthetic complete coverage.",
    }
    result = reconcile_qwen_observations(trusted, observations)
    assert result.outcome.value == "needs_review"
    assert "observation_dependency_conflict" in result.reason_codes
    assert result.edit_authorized is False


@pytest.mark.parametrize("field", ["planner_payload_version", "binding_evidence"])
def test_v1_upgrade_cannot_accept_v3_evidence_fields(field: str) -> None:
    stored = ledger(payload()).model_dump(mode="json")
    stored.pop("model_coverage_complete")
    stored.pop("planner_payload_version")
    for entry in stored["requirements"]:
        entry.pop("model_atomic", None)
        entry.pop("binding_evidence", None)
    stored["contract_version"] = "1"
    stored.pop("coverage_verdict")
    stored.pop("upgraded_from_version")
    if field == "planner_payload_version":
        stored[field] = None
    else:
        stored["requirements"][0][field] = None
    with pytest.raises(ValidationError, match="outside the v1 schema"):
        RequirementLedger.model_validate(stored)


@pytest.mark.parametrize("requirements", [None, True, "invalid"])
def test_invalid_v1_requirements_still_raise_validation_error(requirements: object) -> None:
    with pytest.raises(ValidationError):
        RequirementLedger.model_validate({"contract_version": "1", "requirements": requirements})


def test_binding_array_protocol_bound() -> None:
    reply = payload()
    reply["requirements"][1]["depends_on"] = list(range(513))
    with pytest.raises(ValidationError) as error:
        RequirementPlannerPayload.model_validate(reply)
    assert error.value.errors()[0]["type"] == "too_long"


@pytest.mark.parametrize("depends", [[1], None])
def test_relation_participants_come_only_from_model_ids(depends: list[int] | None) -> None:
    reply = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
            {"segment": 0, "kind": "entity", "excerpt": "table", "atomic": True},
            {"segment": 0, "kind": "relation", "excerpt": "on the table", "atomic": True},
        ],
    }
    if depends is not None:
        reply["requirements"][2]["depends_on"] = depends
    result = ledger(reply, "cup on the table")
    if depends is None:
        assert result.coverage_verdict.value == "needs_review"
    else:
        assert result.coverage_verdict.value == "trusted"
        relation = next(item for item in result.requirements if item.kind.value == "relation")
        assert relation.depends_on == (
            next(item.id for item in result.requirements if item.text == "table"),
        )


def test_ledger_never_adds_a_contained_entity_to_a_model_binding() -> None:
    reply = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
            {"segment": 0, "kind": "entity", "excerpt": "table", "atomic": True},
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "on the table",
                "atomic": True,
                "depends_on": [0],
            },
        ],
    }
    result = ledger(reply, "cup on the table")
    assert result.coverage_verdict.value == "trusted"
    relation = next(item for item in result.requirements if item.kind.value == "relation")
    assert relation.depends_on == (
        next(item.id for item in result.requirements if item.text == "cup"),
    )


def test_ledger_accepts_relation_binding_to_a_participant_outside_the_span() -> None:
    # These are explicit synthetic model IDs, independent of excerpt containment.
    reply = {
        "contract_version": "3",
        "coverage_complete": True,
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup", "atomic": True},
            {"segment": 0, "kind": "entity", "excerpt": "table", "atomic": True},
            {
                "segment": 0,
                "kind": "relation",
                "excerpt": "on the table",
                "atomic": True,
                "depends_on": [0, 1],
            },
        ],
    }
    result = ledger(reply, "cup on the table")
    relation = next(item for item in result.requirements if item.kind.value == "relation")
    assert result.status.value == "complete"
    assert result.coverage_verdict.value == "trusted"
    assert len(relation.depends_on) == 2
    assert relation.binding_evidence == "explicit_no_inference"


def _identity_text_reply(kind: str, excerpt: str, *, depends: list[int] | None) -> dict:
    # The e2e-027 shape (V20, decision 547): a quoted identity text with a statement about it.
    statement: dict = {"segment": 0, "kind": kind, "excerpt": excerpt}
    if depends is not None:
        statement["depends_on"] = depends
    return {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "sign"},
            {"segment": 0, "kind": "identity", "excerpt": "BAKERY"},
            statement,
        ],
    }


@pytest.mark.parametrize(
    ("kind", "excerpt"),
    [("count", "single word"), ("event", "displays"), ("relation", "in")],
)
def test_a_statement_bound_to_an_identity_item_is_refused_as_binding_target_kind(
    kind: str, excerpt: str
) -> None:
    reply = _identity_text_reply(kind, excerpt, depends=[1])
    with pytest.raises(ValidationError) as error:
        RequirementPlannerPayload.model_validate(reply)
    assert error.value.errors()[0]["type"] == "planner_binding_target_kind"
    classification = classify_failed_planner_text(json.dumps(reply), 4096)
    assert classification.codes == ("binding_target_kind",)


@pytest.mark.parametrize(
    ("kind", "excerpt"),
    [("count", "single word"), ("event", "displays"), ("relation", "in")],
)
def test_the_v20_shape_without_depends_on_for_an_identity_text_validates(
    kind: str, excerpt: str
) -> None:
    # What the V20 sentence asks for: the statement about the quoted text omits depends_on.
    reply = _identity_text_reply(kind, excerpt, depends=None)
    payload_model = RequirementPlannerPayload.model_validate(reply)
    assert payload_model.requirements[2].depends_on is None
    # Nothing to classify: the diagnostics refuse a payload that is not a schema failure.
    with pytest.raises(ValueError, match="valid and cannot be classified"):
        classify_failed_planner_text(json.dumps(reply), 4096)
