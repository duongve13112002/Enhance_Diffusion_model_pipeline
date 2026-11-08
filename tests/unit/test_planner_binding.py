"""CPU binding oracles and fail-closed planner v3 contracts; no provider calls."""

from __future__ import annotations

import copy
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
from scripts import wp13_planner_score as scorer
from scripts import wp13_qwen_live as runner
from tests.unit.test_wp13_qwen_live import plan_document

ROOT = Path(__file__).resolve().parents[2]
RUN_PLAN = runner.RunPlan.model_validate(plan_document())


def payload(excerpt: str = "red", *, depends: list[int] | None = None) -> dict:
    return {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": excerpt,
                "depends_on": [0] if depends is None else depends,
            },
            {"segment": 0, "kind": "entity", "excerpt": "plate"},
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
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=1,
        max_uncovered_unit_fraction=0.34,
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
        ("segment", "binding_segment"),
    ],
)
def test_schema_binding_refusals_have_precise_redacted_codes(rule: str, code: str) -> None:
    reply = payload()
    dependent = reply["requirements"][1]
    if rule == "version":
        reply["contract_version"] = "2"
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
    elif rule == "segment":
        reply["requirements"][0]["segment"] = 1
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


def test_standalone_attribute_binding_oracle_is_bound_and_scorable() -> None:
    case = {"id": "oracle", "format": "natural_language", "prompt": "red cup plate"}
    work, segments = runner._invocation(case, RUN_PLAN)
    result = ledger(payload())
    row = runner._record(case, result, segments, 4, RUN_PLAN.max_planner_attempts)
    assert row["planner_payload_version"] == "3"
    assert (
        next(item for item in row["requirements"] if item["kind"] == "attribute")[
            "binding_evidence"
        ]
        == "explicit_no_inference"
    )
    row["qwen_call_count"] = 1  # Synthetic normalized oracle, never live inference.
    gold_items = []
    entity_id = next(
        item["id"]
        for item in row["requirements"]
        if item["kind"] == "entity" and item["excerpt"] == "cup"
    )
    for entry in row["requirements"]:
        expected = {
            key: value
            for key, value in entry.items()
            if key not in {"depends_on", "binding_evidence"}
        }
        if entry["kind"] == "attribute":
            expected["binding"] = {"role": "entity", "targets": [entity_id]}
        gold_items.append(expected)
    gold = {"schema": "planner-gold-wp13-v2", "cases": [case | {"gold": gold_items}]}
    run = {"schema": "planner-run-wp13-v1", "cases": [row]}
    scored = scorer.score(gold, run)["cases"][0]
    attr_id = next(item["id"] for item in row["requirements"] if item["kind"] == "attribute")
    assert scored["binding_results"][attr_id] == "passed"
    assert scored["unscorable_bindings"] == []
    assert scored["strict_complete"]
    # The unchanged v2 path still has no way to express this standalone binding.
    legacy = copy.deepcopy(run)
    legacy["cases"][0].pop("planner_payload_version")
    attribute = next(
        item for item in legacy["cases"][0]["requirements"] if item["kind"] == "attribute"
    )
    attribute.pop("binding_evidence")
    attribute["depends_on"] = []
    assert scorer.score(gold, legacy)["cases"][0]["binding_results"][attr_id] == "unscorable"
    assert work.original_prompt.raw_content == case["prompt"]


def test_explicit_binding_records_inference_agreement() -> None:
    result = ledger(payload("red cup"))
    attribute = next(item for item in result.requirements if item.kind.value == "attribute")
    assert attribute.binding_evidence == "explicit_agrees"
    assert attribute.depends_on == (
        next(item.id for item in result.requirements if item.text == "cup"),
    )


@pytest.mark.parametrize("depends", [[2], []])
def test_inference_conflict_refuses_entire_ledger(depends: list[int]) -> None:
    result = ledger(payload("red cup", depends=depends))
    assert result.status.value == "needs_review"
    assert result.coverage_verdict.value == "needs_review"
    assert result.requirements == ()
    assert [item.code for item in result.diagnostics] == ["planner_binding_inference_conflict"]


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
    ("prompt", "entity", "attribute"),
    [
        ("red cup blue cup", "cup", "red"),
        ("red cup red plate", "cup", "red"),
        ("red cup blue cup", "CUP", "red"),
        # A different case no longer makes a second place (decision 533, exact case wins):
        # "red cup blue CUP" and "RED cup red plate" are unique, see test_planner_wf_fix.py.
    ],
)
def test_ambiguous_explicit_endpoints_refuse_even_with_full_coverage(
    prompt: str, entity: str, attribute: str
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
    assert "planner_binding_ambiguous" in {item.code for item in result.diagnostics}
    assert result.planner_payload_version == "3"
    # Legacy and v3 without explicit endpoints keep the existing first-match contract.
    reply["requirements"][1].pop("depends_on")
    omitted = ledger(reply, prompt)
    reply["contract_version"] = "2"
    legacy = ledger(reply, prompt)
    assert legacy.status.value == omitted.status.value == "complete"
    old_dump = omitted.model_dump(mode="json")
    old_dump.pop("planner_payload_version")
    assert legacy.model_dump(mode="json") == old_dump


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


def test_v3_omitted_binding_retains_inference_and_v2_hash_shape() -> None:
    reply = payload("red cup")
    reply["requirements"][1].pop("depends_on")
    new = ledger(reply)
    reply["contract_version"] = "2"
    old = ledger(reply)
    assert new.planner_payload_version == "3"
    new_dump = new.model_dump(mode="json")
    assert new_dump.pop("planner_payload_version") == "3"
    assert old.model_dump(mode="json") == new_dump
    assert all(
        "binding_evidence" not in item for item in old.model_dump(mode="json")["requirements"]
    )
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
        assert resolve_planner_payload(
            original, old, max_atomic_excerpt_units=4
        ) == resolve_planner_payload(original, new, max_atomic_excerpt_units=4)


@pytest.mark.parametrize("profile", ["dev.yaml", "linux-h200.yaml"])
def test_configured_planner_token_budget_upper_bound(profile: str) -> None:
    from image_correction.config import VisionSettings
    from image_correction.requirement_ledger import PlannerAttemptKind
    from image_correction.requirement_planner import render_requirement_planner_prompt

    config = yaml.safe_load((ROOT / "configs" / profile).read_text(encoding="utf-8"))
    vision, planner = config["vision"], config["requirement_planner"]
    output_limit = (
        VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
    )
    slot_context = vision["context_size"] // vision["server_parallel_slots"]
    for prompt in ("red cup plate", "蓝色杯子", "cốc xanh"):
        work, _segments = runner._invocation(
            {"id": "budget", "format": "natural_language", "prompt": prompt}, RUN_PLAN
        )
        rendered = render_requirement_planner_prompt(
            work,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            include_source_image=planner["include_source_image"],
            max_atomic_excerpt_units=planner["max_atomic_excerpt_units"],
        )
        # Byte-level text upper bound; actual tokenizer/chat-template is not measured.
        input_bound = len((rendered.system_text + rendered.user_text).encode("utf-8"))
        complete_reply = payload() | {"stage": "requirement_planning", "non_visual": []}
        reply_bound = len(json.dumps(complete_reply, separators=(",", ":")).encode("utf-8"))
        image_budget = vision["image_max_tokens"] if planner["include_source_image"] else 0
        assert input_bound + output_limit + image_budget < slot_context
        assert reply_bound < output_limit
        print(
            f"{profile}: prompt={prompt!r}, input_byte_bound={input_bound}, "
            f"reply_byte_bound={reply_bound}, output_limit={output_limit}, "
            f"slot_context={slot_context}, "
            f"headroom={slot_context - input_bound - output_limit - image_budget}"
        )


@pytest.mark.parametrize(
    "rule",
    [
        "version",
        "kind",
        "target_kind",
        "segment",
        "offsets",
        "target_offsets",
        "inference",
        "label",
    ],
)
def test_durable_explicit_binding_evidence_is_revalidated(rule: str) -> None:
    # Target checks need a standalone dependent so inference cannot mask their removal.
    result = ledger(payload("red" if rule in {"target_kind", "segment"} else "red cup"))
    stored = result.model_dump(mode="json")
    attribute = next(item for item in stored["requirements"] if item["kind"] == "attribute")
    target = next(item for item in stored["requirements"] if item["text"] == "cup")
    if rule == "version":
        stored.pop("planner_payload_version")
    elif rule == "kind":
        attribute["kind"] = "global"
    elif rule == "target_kind":
        target["kind"] = "global"
    elif rule == "segment":
        target["source"]["locator"] = "different-segment[4:7]"
    elif rule == "offsets":
        attribute["source"].update(start=None, end=None)
    elif rule == "target_offsets":
        target["source"].update(start=None, end=None)
    elif rule == "inference":
        attribute["depends_on"] = []
    elif rule == "label":
        attribute["binding_evidence"] = "explicit_no_inference"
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
    reply = payload()
    reply["contract_version"] = "2"
    reply["requirements"][1].pop("depends_on")
    stored = ledger(reply).model_dump(mode="json")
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


def _normalized_documents(
    prompt: str, reply: dict, dependent: str, targets: tuple[str, ...]
) -> tuple[dict, dict]:
    """Build a synthetic oracle from the real planner-to-WP13 normalization; never live."""
    case = {"id": "normalized", "format": "natural_language", "prompt": prompt}
    _, segments = runner._invocation(case, RUN_PLAN)
    row = runner._record(case, ledger(reply, prompt), segments, 4, RUN_PLAN.max_planner_attempts)
    assert row["ledger_status"] == "complete"
    row["qwen_call_count"] = 1
    ids = {entry["excerpt"]: entry["id"] for entry in row["requirements"]}
    gold_items = []
    for entry in row["requirements"]:
        expected = {
            key: value
            for key, value in entry.items()
            if key not in {"depends_on", "binding_evidence"}
        }
        if entry["excerpt"] == dependent:
            expected["binding"] = {"role": "participants", "targets": [ids[t] for t in targets]}
        gold_items.append(expected)
    gold = {"schema": "planner-gold-wp13-v2", "cases": [case | {"gold": gold_items}]}
    return gold, {"schema": "planner-run-wp13-v1", "cases": [row]}


def test_scorer_refuses_standalone_binding_stripped_of_evidence() -> None:
    gold, run = _normalized_documents("red cup plate", payload(), "red", ("cup",))
    row = run["cases"][0]
    assert scorer.score(gold, run)["cases"][0]["strict_complete"]
    next(item for item in row["requirements"] if item["kind"] == "attribute").pop(
        "binding_evidence"
    )
    with pytest.raises(ValueError, match="explicit binding without evidence"):
        scorer.score(gold, run)


@pytest.mark.parametrize("depends", [[1], None])
def test_relation_with_outside_participant_scores_unscorable_like_legacy(
    depends: list[int] | None,
) -> None:
    reply: dict = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "entity", "excerpt": "table"},
            {"segment": 0, "kind": "relation", "excerpt": "on the table"},
        ],
    }
    if depends is not None:
        reply["requirements"][2]["depends_on"] = depends
    gold, run = _normalized_documents("cup on the table", reply, "on the table", ("cup", "table"))
    relation_id = next(
        item["id"] for item in run["cases"][0]["requirements"] if item["kind"] == "relation"
    )
    result = scorer.score(gold, run)["cases"][0]
    assert result["binding_results"][relation_id] == "unscorable"
    assert result["effective_complete"] and not result["missing_gold"]
    legacy = copy.deepcopy(run)
    legacy["cases"][0].pop("planner_payload_version")
    for entry in legacy["cases"][0]["requirements"]:
        entry.pop("binding_evidence", None)
    assert scorer.score(gold, legacy)["cases"][0]["binding_results"][relation_id] == "unscorable"


def test_ledger_refuses_relation_binding_that_omits_a_contained_entity() -> None:
    reply = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "entity", "excerpt": "table"},
            {"segment": 0, "kind": "relation", "excerpt": "on the table", "depends_on": [0]},
        ],
    }
    result = ledger(reply, "cup on the table")
    assert result.requirements == ()
    assert [item.code for item in result.diagnostics] == ["planner_binding_inference_conflict"]


def test_ledger_accepts_relation_binding_to_a_participant_outside_the_span() -> None:
    # Superset rule: the target set includes every contained entity (table) and
    # additionally the host entity (cup) that lies outside the relation excerpt.
    reply = {
        "contract_version": "3",
        "requirements": [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "entity", "excerpt": "table"},
            {"segment": 0, "kind": "relation", "excerpt": "on the table", "depends_on": [0, 1]},
        ],
    }
    result = ledger(reply, "cup on the table")
    relation = next(item for item in result.requirements if item.kind.value == "relation")
    assert result.status.value == "complete"
    assert result.coverage_verdict.value == "trusted"
    assert len(relation.depends_on) == 2
    assert relation.binding_evidence == "explicit_agrees"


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
