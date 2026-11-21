"""Local structured-output guard: the final ``response_format`` of every local VLM schema (R-261).

Steps 1-2 of the vLLM schema scout proposal (decision 638 notes). Each real schema producer is
rendered, sent through the real OpenAI transport of ``qwen_client`` for each local runtime
profile (a labelled fake SDK object captures the final ``response_format``; no network, no model),
walked as schema nodes only, and its canonical digest compared with the pinned revision.

Not covered here (``not_run``): proposal steps 3-5 (the pinned vLLM/xgrammar compile, unsupported
fixtures, recursion/nullable expectations). vLLM, xgrammar and SGLang are not installed and no
pinned source proves a refusal, so no keyword blacklist is codified. Cloud projections stay in
their own provider tests.

Literal classification: the digests in ``PINNED_DIGESTS`` are ``test-only`` revision pins; a
mismatch means a producer's wire schema changed: review the change, then re-pin.
"""

# ruff: noqa: E501  (the 64-character digest pins exceed the line limit by design)

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import load_runtime_settings
from image_correction.qwen_client import (
    _SCHEMA_REPAIR_ENVELOPE_SCHEMA,
    QwenClientConfig,
    _OfficialOpenAITransport,
    qwen_client_config_from_settings,
)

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


def canonical_digest(schema: Mapping[str, Any]) -> str:
    text = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def walk_schema_nodes(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Visit schema nodes only and return structural facts; raise on a malformed node or ref."""

    defs = schema.get("$defs", {})
    stats: dict[str, Any] = {"nodes": 0, "nullable_any_of": 0, "refs": set()}

    def visit(node: Any, path: str) -> None:
        if isinstance(node, bool):
            return
        assert isinstance(node, dict), f"schema node at {path} is not an object"
        stats["nodes"] += 1
        ref = node.get("$ref")
        if ref is not None:
            assert isinstance(ref, str) and ref.startswith("#/$defs/"), f"{path}: ref {ref!r}"
            assert ref.removeprefix("#/$defs/") in defs, f"{path}: unresolved {ref!r}"
            stats["refs"].add(ref)
        branches = node.get("anyOf")
        if isinstance(branches, list) and any(
            isinstance(branch, dict) and branch.get("type") == "null" for branch in branches
        ):
            stats["nullable_any_of"] += 1
        for keyword in _NODE_KEYWORDS:
            if keyword in node:
                visit(node[keyword], f"{path}/{keyword}")
        for keyword in _LIST_KEYWORDS:
            if keyword in node:
                assert isinstance(node[keyword], list), f"{path}/{keyword} is not a list"
                for index, child in enumerate(node[keyword]):
                    visit(child, f"{path}/{keyword}/{index}")
        for keyword in _MAP_KEYWORDS:
            if keyword in node:
                assert isinstance(node[keyword], dict), f"{path}/{keyword} is not a mapping"
                for name, child in node[keyword].items():
                    visit(child, f"{path}/{keyword}/{name}")

    visit(schema, "#")
    return stats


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


def _merged(*, plan: bool, mode: str) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.merged_vlm_contract import project_merged_reply_schema
        from tests.unit.test_merged_vlm_contract import request

        return project_merged_reply_schema(request(plan_required=plan, mode=mode))

    return build


def _audit_plan() -> dict[str, Any]:
    from image_correction.audit_plan import AuditPlan

    return AuditPlan.model_json_schema()


def _observation() -> dict[str, Any]:
    from image_correction.observation_audit import observation_schema
    from tests.unit.test_observation_audit import ledger

    return observation_schema(ledger())


def _edit(count_removal: bool) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from image_correction.observation_audit import edit_schema
        from tests.unit.test_count_removal import t1_ledger
        from tests.unit.test_observation_audit import policy

        return edit_schema(t1_ledger(), (0,), policy(), count_removal=count_removal)

    return build


def _placement(*, ordinal: bool) -> Callable[[], dict[str, Any]]:
    def build() -> dict[str, Any]:
        from dataclasses import replace

        from image_correction.observation_audit import placement_schema
        from tests.unit.test_fix282_count_reading import READING, plan_for

        limits = replace(READING, ordinal_requests=ordinal)
        _, ledger, plan = plan_for([("entity", "a second mug")], "mug", limits=limits)
        (group,) = plan.groups
        return placement_schema(ledger, group, limits)

    return build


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
    from tests.unit.test_concept_cards import settings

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
    # The request mode does not change the reply schema (edit and generate digests are equal).
    "merged-plan": _merged(plan=True, mode="edit"),
    "merged-no-plan": _merged(plan=False, mode="edit"),
    "structural-repair-envelope": lambda: dict(_SCHEMA_REPAIR_ENVELOPE_SCHEMA),
    "audit-plan-legacy": _audit_plan,
    "observation-verdicts": _observation,
    "edit-proposals": _edit(False),
    "edit-proposals-count-removal": _edit(True),
    "placement-ordinal": _placement(ordinal=True),
    "placement-no-ordinal": _placement(ordinal=False),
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
    "audit-plan-legacy": "5a3f1e3bbd1aa50119e3ba31499f257f87b59ab49905e6eb65b56eac48664196",
    "auto-reference-audit": "0a49887abf8d9bc3cac17c21a265e2d0d7a75169326458401ddcb886a0c3b404",
    "auto-reference-negation-judge": "36686218bd291a78335c7f9857fddacbf77636fc83ee0027acf255b91c282833",
    "concept-card": "d1912fb6c1600d37182e68d110a374368c3438389dd114821229bbffe936f38d",
    "concept-relations": "ccd0e2169f3a5e2d3d9c09f6e08b63fffc0efd6f9fe0aa6832d1d84ddc95b1b2",
    "concept-selection": "bb3c64569058ff9a9b4e21852c679f99488dc6cbb399d99bfe12078d909c9a09",
    "edit-proposals": "6e36519b331277690e311281d31d7bf2030c1aaa78a540533c8c15e47826f078",
    "edit-proposals-count-removal": "2d9521d4b8f11eaffd4daecd105351e3a60b735ccf981ea2b42c37e2dc66be9f",
    "editor-placed-exterior": "dea2413be4fefbf8cbf0b0d663c249a143bc06f56002c65aebd71e83808636b6",
    "fold-order-check": "c517253e5a63d6c579a477e394db5300bc8987069d6c25dafa6058dc5c8a8dfa",
    "merged-no-plan": "1f2b5077c5d309c368262c11f1f1df440ad74d51e4a7ba3120f4d77ffb524e7b",
    "merged-plan": "cec21ba70dcddd634e09b93e6c724db3be04780db37de3c0570ccb3f001b9b39",
    "model-memory": "7c22f2d71ee747c1b363dc721d7a137b0c3b3406c357f7df78fc17c55e20ecb8",
    "model-text-reading": "6e50f95eb6975bcb9b165679bb00f9b68bd52264ff220357cdc76abb80579e76",
    "observation-verdicts": "8b51ae45c7ab11c352870dfaee03802d0f295acf5f275ae6c4ea3af280683592",
    "planner-all-fields": "f62ce44b7cc52eafbd263ba35b31a929a6f2dc6bba464c004ad018331fb1ad0d",
    "planner-count-noun": "370596a83e9e35f45d3bc40f5b845de9bfd33124147306eddbb639e14e69cf36",
    "planner-language": "00f4c5d155971fbc2a2efed51b5e7d478f73084061a22217432594b4a9bfa328",
    "planner-plain": "f69dd3842dbe45104f46b1e796b54f2760c72cf403a0955ee2c29977869dc631",
    "planner-relation": "4d639f929cd355ef50c359d859aed040007e01cc9a1174a2472c03f4d922da48",
    "placement-no-ordinal": "575da545770a5f322f4a6b465dfa0d3cd147006efb88c69cd62f7bd3d0c976af",
    "placement-ordinal": "30faa556c418eb9d0153000604da3289f2734f24882c330304f1f3fe78734343",
    "prompt-enhancement": "fa566b4f081205e691263d15e3d6d262d68caf95081936d30aea14e5861303e4",
    "reference-verification": "9d0850805edb417f6844c4553d04f6b21e28b525f88e6909ced7e6f5d0f39a38",
    "sam-concept": "ece5112078f01d770bcd11dcd1e0395b5b8c84872b98cc1060845979a5f08041",
    "smoke-concurrency": "e6058a4aa18467837082cdb8126e2cb8ba86d108687bcfae023895bbf197eda2",
    "smoke-vision": "f3f4b3b8e2aa6a036e19e71f6c09dda98c163487cc3b7b099c04f241f3441093",
    "source-count": "8d7eed8c9b9a7a76575736bd2c3abf352c7fbc5aad62e59e09b59811d2012f10",
    "structural-repair-envelope": "024cdb584b5112a955eaeca038b1cea7765fab9011077b5a6775702a5005f160",
    "untrusted-keyword-judge": "cf2299f74f52aa124e781e75265dd58f42d3abe70b9c45987fe2daa42101d39d",
    "verification-edit": "daaf9c101fa9b7a22b3224f8d668e6c5ba736fa628e807e486a0048b4a79fee1",
    "verification-generation": "1dfd8e71cb13143653c724a603fd239578f3e9a80bfdd37c49c38e9cf7f2e8e7",
    "verification-global-structure": "796c1901303caaa6f15f36ad6db447e5bcd14c3826f844decd2e407b99e39114",
    "verification-legacy-payload": "ca272ea31f99409868f0792db2009632cb0f5008d19e558ffa7e768097b477d6",
    "verification-not-applicable": "45b910fa19ec655bca4f2f882ec0a9e28a894fb7ba85ddc79c52b9064a96dc9b",
    "verification-source-counts": "c791ea4bc3f270872abb1334a73157aff64052c0e58ce015353669600d6c770b",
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
    digest = canonical_digest(wire)
    assert PINNED_DIGESTS.get(producer) == digest, (
        f"schema revision of {producer!r} changed (digest {digest}); review the wire change, "
        "then re-pin"
    )


def test_the_planner_wire_revision_is_the_intended_one() -> None:
    from image_correction.planner_wire_schema import PLANNER_WIRE_SCHEMA_REVISION

    assert PLANNER_WIRE_SCHEMA_REVISION == "requirement-planner-wire-v13"


def test_every_local_profile_is_selected_by_a_parametrize_id() -> None:
    profiles = sorted(path.name for path in (ROOT / "configs").glob("vlm-*.example.yaml"))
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


def test_digest_is_key_order_independent() -> None:
    assert canonical_digest({"a": 1, "b": [1, 2]}) == canonical_digest({"b": [1, 2], "a": 1})
