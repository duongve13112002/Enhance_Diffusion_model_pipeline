"""Local structured-output guard: the final ``response_format`` of every local VLM schema (R-261).

Steps 1-2 of the vLLM schema scout proposal (decision 638 notes). Each real schema producer is
rendered, sent through the real OpenAI transports of ``qwen_client`` (sync and async) for each
local runtime profile (a labelled fake SDK object captures the final ``response_format``; no
network, no model), walked as schema nodes only, and its canonical digest and structure counts
compared with the pinned revision.

Not covered here (``not_run``): proposal steps 3-5 (the pinned vLLM/xgrammar compile, unsupported
fixtures, recursion/nullable expectations). vLLM, xgrammar and SGLang are not installed and no
pinned source proves a refusal, so no keyword blacklist is codified and the structure counts are
pinned, not judged. Cloud projections stay in their own provider tests.

Literal classification: the digests in ``PINNED_DIGESTS`` and the counts in ``PINNED_STRUCTURE``
are ``test-only`` revision pins; a mismatch means a producer's wire schema changed: review the
change, then re-pin. Prompt texts, ids and digests passed to producers are ``test-only`` inputs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import load_runtime_settings
from image_correction.qwen_client import (
    _SCHEMA_REPAIR_ENVELOPE_SCHEMA,
    QwenClientConfig,
    _OfficialAsyncOpenAITransport,
    _OfficialOpenAITransport,
    qwen_client_config_from_settings,
)
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_concept_cards import settings
from tests.unit.test_count_removal import (
    COUNT_REGION,
    SIDE,
    SOURCE,
    T1_PROMPT,
    column_masks,
    count_plan,
    sam_candidates,
    t1_ledger,
)
from tests.unit.test_fix282_count_reading import READING
from tests.unit.test_fix282_count_reading import plan_for as count_reading_plan
from tests.unit.test_fix282_multi_kind import MULTI
from tests.unit.test_fix282_multi_kind import plan_for as multi_kind_plan
from tests.unit.test_merged_vlm_contract import request
from tests.unit.test_merged_vlm_equivalence import request_for

ROOT = Path(__file__).resolve().parents[2]

# profile file -> runtime the profile selects (the seam reads only ``structured_output``).
LOCAL_PROFILES: dict[str, str] = {
    "vlm-llamacpp.example.yaml": "llama_cpp",
    "vlm-sglang.example.yaml": "sglang",
    "vlm-vllm.example.yaml": "vllm",
    "vlm-vllm-served-model.example.yaml": "vllm",
}

# Keywords whose value is one schema node, a list of nodes or a mapping of name -> node. Property
# names and enum/const/default values are never visited as keywords.
_NODE_KEYWORDS = ("items", "additionalProperties", "not", "if", "then", "else", "contains")
_LIST_KEYWORDS = ("anyOf", "oneOf", "allOf", "prefixItems")
_MAP_KEYWORDS = ("properties", "patternProperties", "$defs", "definitions")
_REF_PREFIX = "#/$defs/"


class _FakeCompletions:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return object()


class _FakeSdkClient:
    """Labelled test double standing in for ``openai.OpenAI``; never a live endpoint."""

    def __init__(self) -> None:
        self.completions = _FakeCompletions()
        self.chat = self

    def close(self) -> None:
        return None


class _FakeAsyncCompletions:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return object()


class _FakeAsyncSdkClient:
    """Labelled test double standing in for ``openai.AsyncOpenAI``; never a live endpoint."""

    def __init__(self) -> None:
        self.completions = _FakeAsyncCompletions()
        self.chat = self

    async def close(self) -> None:
        return None


def _config(profile: str) -> QwenClientConfig:
    resolved = load_runtime_settings(f"configs/{profile}", ROOT)
    # The verification stage keeps the primary connection with no role descriptor, so a vLLM or
    # SGLang profile loads without a registered role identity; the seam reads only
    # ``structured_output`` from it, which every stage takes from the same connection.
    return qwen_client_config_from_settings(resolved, stage="verification")


def _sent_response_format(config: QwenClientConfig, schema: Mapping[str, Any]) -> dict[str, Any]:
    # A remote profile needs a credential provider to build the SDK object; this owned dummy is
    # never sent anywhere because the SDK object is replaced by the fake below.
    transport = _OfficialOpenAITransport(config, lambda: "test-dummy-credential")
    fake = _FakeSdkClient()
    transport._client.close()
    transport._client = fake
    transport.create_completion(
        messages=[],
        model=config.expected_model,
        timeout_seconds=1.0,
        max_output_tokens=config.request.max_output_tokens,
        response_schema=schema,
    )
    (call,) = fake.completions.calls
    return dict(call["response_format"])


async def _sent_async_response_format(
    config: QwenClientConfig, schema: Mapping[str, Any]
) -> dict[str, Any]:
    # Same seam over the cancellable transport: the real ``AsyncOpenAI`` is closed with await
    # before the fake replaces it, and the transport is closed through its own lifecycle.
    transport = _OfficialAsyncOpenAITransport(config, lambda: "test-dummy-credential")
    fake = _FakeAsyncSdkClient()
    await transport._client.close()
    transport._client = fake
    await transport.create_completion(
        messages=[],
        model=config.expected_model,
        timeout_seconds=1.0,
        max_output_tokens=config.request.max_output_tokens,
        response_schema=schema,
    )
    await transport.close()
    (call,) = fake.completions.calls
    return dict(call["response_format"])


def canonical_digest(schema: Mapping[str, Any]) -> str:
    text = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _children(node: dict[str, Any], path: str) -> Iterator[tuple[Any, str]]:
    """The schema-node children of one node; values of other keywords are never yielded."""

    for keyword in _NODE_KEYWORDS:
        if keyword in node:
            yield node[keyword], f"{path}/{keyword}"
    for keyword in _LIST_KEYWORDS:
        if keyword in node:
            assert isinstance(node[keyword], list), f"{path}/{keyword} is not a list"
            for index, child in enumerate(node[keyword]):
                yield child, f"{path}/{keyword}/{index}"
    for keyword in _MAP_KEYWORDS:
        if keyword in node:
            assert isinstance(node[keyword], dict), f"{path}/{keyword} is not a mapping"
            for name, child in node[keyword].items():
                yield child, f"{path}/{keyword}/{name}"


def _direct_refs(node: Any) -> set[str]:
    """The ``$defs`` names one subtree references (each ref already checked by the walk)."""

    names: set[str] = set()
    stack: list[tuple[Any, str]] = [(node, "#")]
    while stack:
        current, path = stack.pop()
        if not isinstance(current, dict):
            continue
        ref = current.get("$ref")
        if isinstance(ref, str):
            names.add(ref.removeprefix(_REF_PREFIX))
        stack.extend(_children(current, path))
    return names


def _recursive_defs(defs: Mapping[str, Any]) -> int:
    """How many ``$defs`` entries reach themselves through ``$ref`` edges (a ref-graph DFS)."""

    graph = {name: _direct_refs(node) for name, node in defs.items()}
    count = 0
    for start in graph:
        seen: set[str] = set()
        stack = list(graph[start])
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            stack.extend(graph.get(name, ()))
        count += start in seen
    return count


def walk_schema_nodes(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Visit schema nodes only and return structural facts; raise on a malformed node or ref."""

    defs = schema.get("$defs", {})
    stats: dict[str, Any] = {"nodes": 0, "nullable_any_of": 0, "refs": set(), "cycles": 0}

    def visit(node: Any, path: str) -> None:
        if isinstance(node, bool):
            return
        assert isinstance(node, dict), f"schema node at {path} is not an object"
        stats["nodes"] += 1
        ref = node.get("$ref")
        if ref is not None:
            assert isinstance(ref, str) and ref.startswith(_REF_PREFIX), f"{path}: ref {ref!r}"
            assert ref.removeprefix(_REF_PREFIX) in defs, f"{path}: unresolved {ref!r}"
            stats["refs"].add(ref)
        branches = node.get("anyOf")
        if isinstance(branches, list) and any(
            isinstance(branch, dict) and branch.get("type") == "null" for branch in branches
        ):
            stats["nullable_any_of"] += 1
        for child, child_path in _children(node, path):
            visit(child, child_path)

    visit(schema, "#")
    stats["cycles"] = _recursive_defs(defs)
    return stats


def structure_of(stats: Mapping[str, Any]) -> tuple[int, int, int]:
    """The pinned structure counts: distinct refs, nullable unions, recursive ``$defs``."""

    return (len(stats["refs"]), stats["nullable_any_of"], stats["cycles"])


# --- producers: (id, builder). Builders call the real producer with tiny synthetic inputs ------


def _planner(**flags: bool) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.planner_wire_schema import (
            excerpt_character_pattern,
            project_requirement_planner_wire_schema,
        )

        return project_requirement_planner_wire_schema(
            [0, 1], excerpt_character_pattern(["a red car", "no hat"]), **flags
        )

    return build


def _planner_candidate(*, language_fields: bool) -> Callable[[], dict[str, Any]]:
    # The merged edit's candidate extraction (``merged_vlm_edit``): the planner rendered from a
    # prompt envelope with no source image, segments derived by the real planner renderer.
    def build() -> dict[str, Any]:
        from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
        from image_correction.requirement_ledger import PlannerAttemptKind
        from image_correction.requirement_planner import (
            render_requirement_planner_prompt_for_envelopes,
        )

        envelope = build_prompt_envelope(
            prompt_id="enhancement-candidate",
            role=PromptRole.ORIGINAL,
            raw_content="a red car, no hat",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
        rendered = render_requirement_planner_prompt_for_envelopes(
            envelope,
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            language_fields=language_fields,
        )
        return dict(rendered.response_schema)

    return build


def _merged(*, plan: bool, mode: str) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.merged_vlm_contract import project_merged_reply_schema

        return project_merged_reply_schema(request(plan_required=plan, mode=mode))

    return build


def _merged_equivalence() -> dict[str, Any]:
    from image_correction.merged_vlm_equivalence import render_equivalence_request

    return dict(render_equivalence_request(request_for()).response_schema)


def _audit_plan() -> dict[str, Any]:
    from image_correction.audit_plan import AuditPlan

    return AuditPlan.model_json_schema()


def _observation() -> dict[str, Any]:
    from image_correction.observation_audit import observation_schema
    from tests.support.audit_kinds import COMMITTED_AUDIT_NA_KINDS
    from tests.unit.test_observation_audit import ledger

    return observation_schema(ledger(), not_applicable_kinds=COMMITTED_AUDIT_NA_KINDS)


def _edit(count_removal: bool) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.observation_audit import edit_schema
        from tests.unit.test_observation_audit import policy

        return edit_schema(t1_ledger(), (0,), policy(), count_removal=count_removal)

    return build


def _edit_add_target() -> dict[str, Any]:
    from image_correction.language_fields import attach_language_record
    from image_correction.observation_audit import edit_schema
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import (
        ExtractionMethod,
        RequirementPlannerPayload,
        ledger_from_planner_payload,
    )
    from tests.unit.test_observation_audit import policy

    prompt = "a small potted plant"
    original = build_prompt_envelope(
        prompt_id="add-target-guard",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    payload = RequirementPlannerPayload.model_validate(
        {
            "contract_version": "5",
            "coverage_complete": True,
            "source_selectors": [],
            "requirements": [
                {
                    "segment": 0,
                    "kind": "entity",
                    "excerpt": prompt,
                    "atomic": True,
                    "change_kind": "object_add",
                    "polarity": "affirmative",
                    "plain_noun_phrase": True,
                }
            ],
        }
    )
    ledger = ledger_from_planner_payload(
        original=original,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )
    ledger = attach_language_record(ledger, payload, original, max_quote_characters=64)
    return edit_schema(ledger, (0,), policy())


def _count_removal_selection() -> dict[str, Any]:
    from image_correction.count_removal import removal_task, render_selection_prompt
    from image_correction.language_fields import ledger_count_readings

    ledger = t1_ledger()
    plan = count_plan(ledger, T1_PROMPT)
    # The model's count readings travel explicitly, as production passes them (the
    # ``explicit_count_models`` fixture of the count-removal tests is not in scope here).
    task = removal_task(
        plan,
        COUNT_REGION,
        sam_candidates(column_masks(3)),
        width=SIDE,
        height=SIDE,
        readings=ledger_count_readings(ledger),
        tie_break_policy="refuse_ambiguous",
    )
    _, schema = render_selection_prompt(task, SOURCE)
    return schema


def _placement(*, ordinal: bool) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from dataclasses import replace

        from image_correction.observation_audit import placement_schema

        limits = replace(READING, ordinal_requests=ordinal)
        _, ledger, plan = count_reading_plan([("entity", "a second mug")], "mug", limits=limits)
        (group,) = plan.groups
        return placement_schema(ledger, group, limits)

    return build


def _replacement_edit(*, unsupported_count: bool = False) -> dict[str, Any]:
    from image_correction.observation_audit import edit_schema
    from tests.unit import ledger_fold_shapes as shapes
    from tests.unit.test_observation_audit import policy

    prompt = "dog with two cat" if unsupported_count else "dog with red cat"
    rows = shapes.spans(
        prompt,
        ("dog", "entity", "object_replace", None),
        ("cat", "entity", "object_add", None),
        ("with", "relation", "object_replace", (0, 1)),
        ("two", "count", "count", (0,))
        if unsupported_count
        else ("red", "attribute", "attribute", (1,)),
    )
    if unsupported_count:
        # Decision 856's admission gate stops new plans with unsupported swap attachments.
        # Exercise the same audit response schema with a retained pre-gate ledger.
        refused = shapes.ledger(prompt, rows, edit_instruction=True)
        assert {diagnostic.code for diagnostic in refused.diagnostics} == {
            "planner_operation_attachment_conflict"
        }
        stored = shapes.ledger(prompt, rows, edit_instruction=False).model_dump(mode="json")
        ledger = type(refused).model_validate({**stored, "edit_job": "edit-v1"})
    else:
        ledger = shapes.ledger(prompt, rows, edit_instruction=True)
    return edit_schema(ledger, tuple(range(len(ledger.requirements))), policy())


def _placement_batch() -> dict[str, Any]:
    from image_correction.observation_audit import PlacementSession, render_placement_call

    prompt, ledger, verdicts, plan, proposals = multi_kind_plan()
    session = PlacementSession(ledger=ledger, plan=plan, limits=MULTI, original_prompt=prompt)
    call = session.next_call()
    assert call is not None and len(call.groups) == 2, "the batch row needs a two-kind call"
    _, schema = render_placement_call(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        call=call,
        limits=MULTI,
        original_prompt=prompt,
        source=SOURCE,
    )
    return schema


def _verification(
    *,
    generation: bool = False,
    require_global_structure: bool = False,
    sources: frozenset[int] = frozenset(),
    offered: frozenset[int] = frozenset(),
) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.audit_plan import RequirementKind
        from image_correction.observation_verify import verification_schema

        rows = (
            ("a red hat", True, RequirementKind.ATTRIBUTE),
            ("two dogs", True, RequirementKind.COUNT),
            ("no scarf", True, RequirementKind.NEGATIVE),
        )
        return verification_schema(
            rows,
            ("keep the face",),
            generation=generation,
            require_global_structure=require_global_structure,
            sources=sources,
            offered=offered,
        )

    return build


def _legacy_verification() -> dict[str, Any]:
    from image_correction.verification_contracts import VerificationPayload

    return VerificationPayload.model_json_schema(mode="validation")


def _source_count() -> dict[str, Any]:
    from image_correction.count_source_counter import SOURCE_COUNT_SCHEMA

    return dict(SOURCE_COUNT_SCHEMA)


def _sam_concept() -> dict[str, Any]:
    from image_correction.sam_count_route import CONCEPT_SCHEMA

    return dict(CONCEPT_SCHEMA)


def _reference_verification() -> dict[str, Any]:
    from image_correction.generation_reference_verification import response_schema

    return response_schema(["r1", "r2"])


def _auto_reference_audit() -> dict[str, Any]:
    from image_correction.auto_reference_audit import _response_schema

    return _response_schema(["k1", "k2"], ("yes", "no"))


def _negation_judge() -> dict[str, Any]:
    from image_correction.auto_reference_negation_judge import response_schema

    return response_schema(["k1", "k2"], "a" * 64)


def _untrusted_keywords() -> dict[str, Any]:
    from image_correction.generation_untrusted_keywords import judge_response_schema

    return judge_response_schema(["k1", "k2"])


def _untrusted_keywords_reader_pinned() -> dict[str, Any]:
    # ``reader_as_verifier`` pins the request digest into a copy of the judge schema before the
    # reader's judge (the local Qwen judge among them) sends it; the judge here is a labelled
    # capturing double, the derivation is the real one.
    from image_correction.auto_reference_negation_judge import NegationJudgeReply
    from image_correction.generation_untrusted_keywords import judge_response_schema
    from image_correction.reader_judges import reader_as_verifier

    captured: list[Mapping[str, Any]] = []

    def capturing_judge(
        *,
        system_text: str,
        user_text: str,
        owner_run_id: str,
        response_schema: Mapping[str, Any],
        timeout_seconds: float,
    ) -> NegationJudgeReply:
        captured.append(response_schema)
        return NegationJudgeReply(content="{}", sha256="0" * 64, model="test-double")

    verify = reader_as_verifier(capturing_judge, request_sha256="a" * 64)
    assert verify is not None
    verify(
        system_text="system",
        user_text="user",
        images=(),
        owner_run_id="run-1",
        response_schema=judge_response_schema(["k1", "k2"]),
        timeout_seconds=1.0,
    )
    (schema,) = captured
    return dict(schema)


def _exterior() -> dict[str, Any]:
    from image_correction.editor_placed_exterior import exterior_response_schema

    return exterior_response_schema("a" * 64)


def _fold_order() -> dict[str, Any]:
    from image_correction.fold_order_check import order_check_response_schema

    return order_check_response_schema()


def _model_memory() -> dict[str, Any]:
    from image_correction.model_memory_pass import RESPONSE_SCHEMA

    return dict(RESPONSE_SCHEMA)


def _reading_reply() -> dict[str, Any]:
    from image_correction.model_text_contract import ReadingReply

    return ReadingReply.model_json_schema()


def _enhancement() -> dict[str, Any]:
    from image_correction.prompt_enhancement import EnhancementOutput

    return EnhancementOutput.model_json_schema()


def _concept_selection() -> dict[str, Any]:
    from image_correction.concept_selection_prompts import _selection_schema, wire_ids

    return _selection_schema(wire_ids(4), 80)


def _concept_relations() -> dict[str, Any]:
    from image_correction.concept_selection_prompts import _relations_schema, wire_ids

    return _relations_schema(wire_ids(4))


def _concept_card() -> dict[str, Any]:
    from image_correction.concept_cards import card_response_schema

    return card_response_schema(settings(), 2)


def _smoke(name: str) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction import qwen_smoke

        schema: dict[str, Any] = getattr(qwen_smoke, name).model_json_schema()
        return schema

    return build


PRODUCERS: dict[str, Callable[[], dict[str, Any]]] = {
    "planner-plain": _planner(),
    "planner-language": _planner(language_fields=True),
    # count_noun and relation only take effect together with language_fields.
    "planner-count-noun": _planner(language_fields=True, count_noun=True),
    "planner-relation": _planner(language_fields=True, relation=True),
    "planner-all-fields": _planner(language_fields=True, count_noun=True, relation=True),
    "planner-candidate-plain": _planner_candidate(language_fields=False),
    "planner-candidate-language": _planner_candidate(language_fields=True),
    # The request mode does not change the reply schema (edit and generate digests are equal).
    "merged-plan": _merged(plan=True, mode="edit"),
    "merged-no-plan": _merged(plan=False, mode="edit"),
    "merged-equivalence": _merged_equivalence,
    "structural-repair-envelope": lambda: dict(_SCHEMA_REPAIR_ENVELOPE_SCHEMA),
    "audit-plan-legacy": _audit_plan,
    "observation-verdicts": _observation,
    "edit-proposals": _edit(False),
    "edit-proposals-add-target": _edit_add_target,
    "edit-proposals-count-removal": _edit(True),
    "edit-proposals-replacement": _replacement_edit,
    "edit-proposals-replacement-review": lambda: _replacement_edit(unsupported_count=True),
    "count-removal-selection": _count_removal_selection,
    "placement-ordinal": _placement(ordinal=True),
    "placement-no-ordinal": _placement(ordinal=False),
    "placement-batch": _placement_batch,
    "verification-edit": _verification(),
    "verification-generation": _verification(generation=True),
    "verification-global-structure": _verification(require_global_structure=True),
    "verification-source-counts": _verification(sources=frozenset({1})),
    "verification-not-applicable": _verification(offered=frozenset({0})),
    "verification-legacy-payload": _legacy_verification,
    "source-count": _source_count,
    "sam-concept": _sam_concept,
    "reference-verification": _reference_verification,
    "auto-reference-audit": _auto_reference_audit,
    "auto-reference-negation-judge": _negation_judge,
    "untrusted-keyword-judge": _untrusted_keywords,
    "untrusted-keyword-judge-reader-pinned": _untrusted_keywords_reader_pinned,
    "editor-placed-exterior": _exterior,
    "fold-order-check": _fold_order,
    "model-memory": _model_memory,
    "model-text-reading": _reading_reply,
    "prompt-enhancement": _enhancement,
    "concept-selection": _concept_selection,
    "concept-relations": _concept_relations,
    "concept-card": _concept_card,
    "smoke-concurrency": _smoke("QwenConcurrencyObservation"),
    "smoke-vision": _smoke("VisionSmokeObservation"),
}

# Revision pins: SHA-256 over canonical sorted-key JSON of each producer's schema.
PINNED_DIGESTS: dict[str, str] = {
    "audit-plan-legacy": "ae1eda1994bcdc1a340b7295d967bea1a0600b5b2ff7c475d032c0bc04ce0e38",
    "auto-reference-audit": "0a49887abf8d9bc3cac17c21a265e2d0d7a75169326458401ddcb886a0c3b404",
    "auto-reference-negation-judge": (
        "36686218bd291a78335c7f9857fddacbf77636fc83ee0027acf255b91c282833"
    ),
    "concept-card": "d1912fb6c1600d37182e68d110a374368c3438389dd114821229bbffe936f38d",
    "concept-relations": "ccd0e2169f3a5e2d3d9c09f6e08b63fffc0efd6f9fe0aa6832d1d84ddc95b1b2",
    "concept-selection": "bb3c64569058ff9a9b4e21852c679f99488dc6cbb399d99bfe12078d909c9a09",
    "count-removal-selection": "5ac9e10fb81b7c068b373974b3d6125b9c0464f0907c3f97aa94bf3f2227e9d6",
    # n7fix: edit_schema target/instruction gained a bound `description` (V25-V29 bumps).
    "edit-proposals": "ad1fff9a5376bb884a4c2ea02c7a6a3c18995ffb6d1c4a59ed72b12f7cb53451",
    "edit-proposals-add-target": (
        "6706cf9d8c01073a6f57f3dbcbafece201e249af1a04e1a781e5d3c6f843631f"
    ),
    "edit-proposals-count-removal": (
        "fb297ed1267e35cde2612e032f820c7925df3c74dbd6a2906855a5a3150e10df"
    ),
    "edit-proposals-replacement": (
        "10347492875842659ff3df3416748c314783fdc1b20527f65594f3e7a46ad58e"
    ),
    "edit-proposals-replacement-review": (
        "49c8b30ad38ee1e393cd7061008253638c9b24e62688720e92ed86d9dcbcc24d"
    ),
    "editor-placed-exterior": "dea2413be4fefbf8cbf0b0d663c249a143bc06f56002c65aebd71e83808636b6",
    "fold-order-check": "c517253e5a63d6c579a477e394db5300bc8987069d6c25dafa6058dc5c8a8dfa",
    "merged-equivalence": "4c37f4e042dffc4a086d425fdd7acb80ca8e7777b996a44c5f1726b2d6e8e347",
    "merged-no-plan": "ab7b86a01966b7e91e8161500100ce2c16abb8632626d43b5d2d77e17b7dc29b",
    # clearstate: clarification.interpretation enum adds "clear".
    "merged-plan": "1dafc964cc044a31046409e6fd7ea7becdaf6034b70b43dfa6322627ec7f27aa",
    "model-memory": "7c22f2d71ee747c1b363dc721d7a137b0c3b3406c357f7df78fc17c55e20ecb8",
    "model-text-reading": "6e50f95eb6975bcb9b165679bb00f9b68bd52264ff220357cdc76abb80579e76",
    # Decision 930 re-pin: N/A is offered only to the listed kinds, not entity or negative rows.
    "observation-verdicts": "a527a701e3daf4350f5b26e531818382daffd25924951b07386f8adbf5c74cc8",
    "placement-batch": "67d7c6131c5aa3e6634a9c08ee3f1d4f6fe955e63ad846fc2d75ddc1a48b0c0f",
    "planner-all-fields": "7d09d77294f5e3946f08de641856dc6c2e357fae28fe851b55ebb15193d23aaf",
    # n7fix6: the candidate (generation) schema no longer offers object_remove/object_replace or
    # a selector item.
    "planner-candidate-language": (
        "55f44f6ed2ceda80605d7a3a5d4f72a37053c3c98203c89c72f24071d374f03a"
    ),
    "planner-candidate-plain": "7b30f7c42e7e06e2f054471285f0e92bfe2191853c6567bb573e11c6b74c28a2",
    "planner-count-noun": "df4b9954fd27e14efc336f80e3efbb7b8c0187d157ec198ed5036edc14bab70e",
    "planner-language": "6fa41600cc082dea9bd1c1523eb9e6e766975254be5bc4b5c662544a6c497187",
    "planner-plain": "cb829e62f226974712e3f8b48ae3817f9c5ff931c38bf624595686eeacde1384",
    "planner-relation": "9eae57f6fe7e6f8169c2db85122884236fd8363d9c3c93e1319ca6033eae0420",
    "placement-no-ordinal": "575da545770a5f322f4a6b465dfa0d3cd147006efb88c69cd62f7bd3d0c976af",
    "placement-ordinal": "30faa556c418eb9d0153000604da3289f2734f24882c330304f1f3fe78734343",
    "prompt-enhancement": "fa566b4f081205e691263d15e3d6d262d68caf95081936d30aea14e5861303e4",
    "reference-verification": "9d0850805edb417f6844c4553d04f6b21e28b525f88e6909ced7e6f5d0f39a38",
    "sam-concept": "ece5112078f01d770bcd11dcd1e0395b5b8c84872b98cc1060845979a5f08041",
    "smoke-concurrency": "e6058a4aa18467837082cdb8126e2cb8ba86d108687bcfae023895bbf197eda2",
    "smoke-vision": "f3f4b3b8e2aa6a036e19e71f6c09dda98c163487cc3b7b099c04f241f3441093",
    "source-count": "8d7eed8c9b9a7a76575736bd2c3abf352c7fbc5aad62e59e09b59811d2012f10",
    "structural-repair-envelope": (
        "024cdb584b5112a955eaeca038b1cea7765fab9011077b5a6775702a5005f160"
    ),
    "untrusted-keyword-judge": "cf2299f74f52aa124e781e75265dd58f42d3abe70b9c45987fe2daa42101d39d",
    "untrusted-keyword-judge-reader-pinned": (
        "11023fec26e43ae573fcb976567f71e357cd552590dd13a38899465d3e655c7d"
    ),
    # Decision 940 re-pin (V12 and later): a blind count item has no requested form, requested
    # number or answer, only counted and its typed count_status (edit and generation now share it).
    "verification-edit": "2953722de2cfd00aa5209a86ed46de4e7d85f1dc18c8dfebdda671fde7ad4248",
    "verification-generation": "2953722de2cfd00aa5209a86ed46de4e7d85f1dc18c8dfebdda671fde7ad4248",
    "verification-global-structure": (
        "0102b05fd91a1a461e62ae279f6c031d1ac8fbcc16a933de3c6c48b4624bb732"
    ),
    "verification-legacy-payload": (
        "ca272ea31f99409868f0792db2009632cb0f5008d19e558ffa7e768097b477d6"
    ),
    "verification-not-applicable": (
        "1c69f197739078b14ab216b6da8229e7620fdcd59a425438347cf880e7da8bcc"
    ),
    "verification-source-counts": (
        "0a3d178acdeb780a37f6c86f7773949dcb97eedbc467931d25f6aacd565edab3"
    ),
}

# Structure pins: (distinct $refs, nullable anyOf unions, recursive $defs) per producer.
PINNED_STRUCTURE: dict[str, tuple[int, int, int]] = {
    "audit-plan-legacy": (17, 11, 0),
    "auto-reference-audit": (0, 0, 0),
    "auto-reference-negation-judge": (0, 0, 0),
    "concept-card": (0, 0, 0),
    "concept-relations": (0, 0, 0),
    "concept-selection": (0, 0, 0),
    "count-removal-selection": (0, 0, 0),
    "edit-proposals": (0, 0, 0),
    "edit-proposals-add-target": (0, 0, 0),
    "edit-proposals-count-removal": (0, 0, 0),
    "edit-proposals-replacement": (0, 0, 0),
    "edit-proposals-replacement-review": (0, 0, 0),
    "editor-placed-exterior": (0, 0, 0),
    "fold-order-check": (0, 0, 0),
    "merged-equivalence": (0, 0, 0),
    "merged-no-plan": (2, 1, 0),
    "merged-plan": (2, 1, 0),
    "model-memory": (0, 0, 0),
    "model-text-reading": (2, 1, 0),
    "observation-verdicts": (0, 0, 0),
    "placement-batch": (0, 0, 0),
    "placement-no-ordinal": (0, 0, 0),
    "placement-ordinal": (0, 0, 0),
    "planner-all-fields": (0, 0, 0),
    "planner-candidate-language": (0, 0, 0),
    "planner-candidate-plain": (0, 0, 0),
    "planner-count-noun": (0, 0, 0),
    "planner-language": (0, 0, 0),
    "planner-plain": (0, 0, 0),
    "planner-relation": (0, 0, 0),
    "prompt-enhancement": (1, 0, 0),
    "reference-verification": (0, 0, 0),
    "sam-concept": (0, 1, 0),
    "smoke-concurrency": (0, 0, 0),
    "smoke-vision": (0, 0, 0),
    "source-count": (0, 1, 0),
    "structural-repair-envelope": (0, 1, 0),
    "untrusted-keyword-judge": (0, 0, 0),
    "untrusted-keyword-judge-reader-pinned": (0, 0, 0),
    "verification-edit": (0, 0, 0),
    "verification-generation": (0, 0, 0),
    "verification-global-structure": (2, 1, 0),
    "verification-legacy-payload": (12, 8, 0),
    "verification-not-applicable": (0, 0, 0),
    "verification-source-counts": (0, 0, 0),
}

_CONFIGS: dict[str, QwenClientConfig] = {}


def _profile_config(profile: str) -> QwenClientConfig:
    if profile not in _CONFIGS:
        _CONFIGS[profile] = _config(profile)
    return _CONFIGS[profile]


@pytest.mark.parametrize("producer", sorted(PRODUCERS))
@pytest.mark.parametrize("profile", sorted(LOCAL_PROFILES))
def test_final_response_format_is_the_pinned_producer_schema(profile: str, producer: str) -> None:
    config = _profile_config(profile)
    assert config.structured_output == "json_schema"
    assert config.runtime == LOCAL_PROFILES[profile]

    schema = PRODUCERS[producer]()
    sent = _sent_response_format(config, schema)

    assert sent["type"] == "json_schema"
    assert sent["json_schema"]["strict"] is True
    wire = sent["json_schema"]["schema"]
    assert wire == schema, "the transport must forward the producer's schema unchanged"

    stats = walk_schema_nodes(wire)
    assert stats["nodes"] > 0
    digest, structure = canonical_digest(wire), structure_of(stats)
    assert (PINNED_DIGESTS.get(producer), PINNED_STRUCTURE.get(producer)) == (digest, structure), (
        f"schema revision of {producer!r} changed (digest {digest}, structure {structure}); "
        "review the wire change, then re-pin"
    )


@pytest.mark.parametrize("producer", sorted(PRODUCERS))
@pytest.mark.parametrize("profile", sorted(LOCAL_PROFILES))
def test_the_async_transport_sends_the_same_response_format(profile: str, producer: str) -> None:
    config = _profile_config(profile)
    schema = PRODUCERS[producer]()
    sent = asyncio.run(_sent_async_response_format(config, schema))
    assert sent == _sent_response_format(config, schema)
    assert canonical_digest(sent["json_schema"]["schema"]) == PINNED_DIGESTS.get(producer)


def test_every_producer_has_exactly_one_pin_of_each_kind() -> None:
    assert set(PINNED_DIGESTS) == set(PRODUCERS)
    assert set(PINNED_STRUCTURE) == set(PRODUCERS)


def test_the_planner_wire_revision_is_the_intended_one() -> None:
    from image_correction.planner_wire_schema import PLANNER_WIRE_SCHEMA_REVISION

    assert PLANNER_WIRE_SCHEMA_REVISION == "requirement-planner-wire-v15"


def test_every_local_profile_is_selected_by_a_parametrize_id() -> None:
    profiles = sorted(
        path.name for path in tracked_configs(ROOT, "vlm-*.example.yaml", recursive=False)
    )
    assert profiles == sorted(LOCAL_PROFILES)


def test_walker_treats_property_names_and_literals_as_opaque() -> None:
    schema = {
        "type": "object",
        "properties": {
            "anyOf": {"type": "string", "enum": ["$ref", "pattern", "anyOf"], "default": "oneOf"},
            "$ref": {"type": "string", "const": "#/$defs/missing"},
        },
    }
    stats = walk_schema_nodes(schema)
    assert stats["nodes"] == 3 and stats["refs"] == set() and stats["nullable_any_of"] == 0


def test_walker_refuses_an_unresolved_reference_and_records_nullable_unions() -> None:
    with pytest.raises(AssertionError, match="unresolved"):
        walk_schema_nodes({"type": "object", "properties": {"a": {"$ref": "#/$defs/x"}}})
    nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert walk_schema_nodes(nullable)["nullable_any_of"] == 1


def test_walker_counts_each_recursive_definition_once() -> None:
    # A self-loop (``node``), a two-cycle (``a`` <-> ``b``) and an acyclic leaf reached from both.
    schema = {
        "$ref": "#/$defs/node",
        "$defs": {
            "node": {
                "type": "object",
                "properties": {
                    "next": {"anyOf": [{"$ref": "#/$defs/node"}, {"type": "null"}]},
                    "pair": {"$ref": "#/$defs/a"},
                },
            },
            "a": {"type": "object", "properties": {"b": {"$ref": "#/$defs/b"}}},
            "b": {
                "type": "array",
                "items": {"anyOf": [{"$ref": "#/$defs/a"}, {"$ref": "#/$defs/leaf"}]},
            },
            "leaf": {"type": "string", "enum": ["#/$defs/node"]},
        },
    }
    assert structure_of(walk_schema_nodes(schema)) == (4, 1, 3)
    acyclic = {"$ref": "#/$defs/leaf", "$defs": {"leaf": {"type": "string"}}}
    assert structure_of(walk_schema_nodes(acyclic)) == (1, 0, 0)


def test_digest_is_key_order_independent() -> None:
    assert canonical_digest({"a": 1, "b": [1, 2]}) == canonical_digest({"b": [1, 2], "a": 1})
