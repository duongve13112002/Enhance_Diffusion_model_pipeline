"""Exact hybrid snapshot retrieval and binding-dominance tests."""

from __future__ import annotations

import hashlib
import math
import random
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.managed_embeddings import (
    QWEN3_EMBEDDING_MODEL,
    QWEN3_EMBEDDING_REVISION,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    HybridRetrievalSettings,
    RetrievalRecord,
    _raw_cosine,
    build_retrieval_snapshot,
)
from image_correction.references import (
    ApplicabilityGate,
    BindingDecision,
    BindingStrength,
    GateName,
    GateState,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.model_ledger_fixtures import annotated_model_ledger

SHA = "a" * 64


def retrieval_settings(root: Path, **overrides: object) -> HybridRetrievalSettings:
    data: dict[str, object] = {
        "sqlite_policy": TEST_SQLITE_POLICY,
        "project_root": root,
        "snapshot_path": root / ".cache/retrieval/snapshot.sqlite3",
        "embedding_model": QWEN3_EMBEDDING_MODEL,
        "embedding_revision": QWEN3_EMBEDDING_REVISION,
        "dimensions": 3,
        "lexical_backend": "sqlite_fts5",
        "text_projection": "canonical_json_v1",
        "lexical_form": "unicode61_v1",
        "lexical_column_weights": {"exact": 1.0},
        "rights_class_uses": {},
        "dense_backend": "exact_cosine",
        "fusion_algorithm": "weighted_sum_v1",
        "lexical_weight": 0.4,
        "dense_weight": 0.6,
        "candidate_limit": 8,
        "per_requirement_limit": 4,
        "max_query_characters": 256,
        "sqlite_timeout_seconds": 0.5,
    }
    data.update(overrides)
    return HybridRetrievalSettings.model_validate(data)


def ledger():
    envelope = build_prompt_envelope(
        prompt_id="original",
        role=PromptRole.ORIGINAL,
        raw_content="identity:blue shoulder insignia",
        declared_format=PromptFormat.TAGS,
    )
    return annotated_model_ledger(envelope)


def gates(*, unknown: GateName | None = None, failed: GateName | None = None):
    return tuple(
        ApplicabilityGate(
            name=name,
            state=(
                GateState.UNKNOWN
                if name is unknown
                else GateState.FAIL
                if name is failed
                else GateState.PASS
            ),
        )
        for name in GateName
    )


def record(
    record_id: str,
    text: str,
    vector: tuple[float, float, float],
    *,
    applicability=(),
    cloud: RightsDecision = RightsDecision.DENIED,
    retention: bool | None = None,
) -> RetrievalRecord:
    policy = RightsPolicy(
        policy_id=f"rights-{record_id}",
        version_id=f"rights-version-{record_id}",
        permissions={
            RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED,
            RightsAction.SEND_TO_CLOUD: cloud,
        },
        cloud_retention_allowed=retention,
    )
    return RetrievalRecord(
        record_id=record_id,
        searchable_text=text,
        evidence_document=text,
        vector=vector,
        candidate=ReferenceBindingCandidate(
            binding_id=f"binding-{record_id}",
            requirement_id="placeholder",
            target_entity_id="target-1",
            reference_asset_id=f"asset-{record_id}",
            reference_version_id=f"asset-version-{record_id}",
            reference_sha256=SHA,
            rights_policy_id=policy.policy_id,
            reference_role=ReferenceRole.COMPONENT_EVIDENCE,
            binding_strength=BindingStrength.MUST_MATCH,
            source_assertion_id=f"assertion-{record_id}",
            selector="page=1",
            applicability_gates=applicability or gates(),
            required_rights_actions={RightsAction.USE_AS_EDITOR_INPUT},
            requested_transfers={"geometry"},
            transfer_policy=TransferPolicy(allowed_properties={"geometry"}),
        ),
        rights_policy=policy,
    )


class RecordGateEvaluator:
    def __call__(self, requirement, retrieval_record):
        payload = retrieval_record.candidate.model_dump(mode="python")
        payload["requirement_id"] = requirement.id
        return ReferenceBindingCandidate.model_validate(payload)


def test_retrieval_settings_override_every_ranking_and_snapshot_control(
    project_tmp: Path,
) -> None:
    config = retrieval_settings(
        project_tmp,
        snapshot_path=project_tmp / ".cache/custom.sqlite3",
        dimensions=7,
        lexical_weight=0.7,
        dense_weight=0.3,
        candidate_limit=13,
        per_requirement_limit=5,
        max_query_characters=777,
        sqlite_timeout_seconds=1.25,
    )
    assert config.dimensions == 7
    assert config.lexical_weight == 0.7
    assert config.candidate_limit == 13
    assert config.sqlite_timeout_seconds == 1.25


def test_external_embedding_identity_is_explicit_and_frozen_in_snapshot(
    project_tmp: Path,
) -> None:
    config = retrieval_settings(
        project_tmp,
        embedding_model="external/text-embedding-v4",
        embedding_revision="provider-release-2026-09",
    )
    snapshot = build_retrieval_snapshot(
        config,
        (record("external", "blue insignia", (1.0, 0.0, 0.0)),),
    )
    retriever = HybridReferenceRetriever(config, RecordGateEvaluator())
    retriever.activate(snapshot)

    assert snapshot.descriptor.embedding_model == "external/text-embedding-v4"
    assert snapshot.descriptor.embedding_revision == "provider-release-2026-09"
    assert retriever.active_snapshot_id() == snapshot.descriptor.snapshot_id


@pytest.mark.parametrize(
    "overrides",
    [
        {"embedding_model": ""},
        {"embedding_model": "model with spaces"},
        {"embedding_revision": ""},
        {"embedding_revision": "revision with spaces"},
        {"snapshot_path": Path("C:/outside/snapshot.sqlite3")},
        {"lexical_weight": 0.0, "dense_weight": 0.0},
        {"per_requirement_limit": 9, "candidate_limit": 8},
        {"sqlite_timeout_seconds": float("inf")},
    ],
)
def test_retrieval_settings_reject_unsupported_or_unbounded_values(
    project_tmp: Path,
    overrides: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        retrieval_settings(project_tmp, **overrides)


def test_fts5_and_exact_cosine_return_requirement_level_gate_decisions(
    project_tmp: Path,
) -> None:
    requirement = ledger().requirements[0]
    config = retrieval_settings(project_tmp)
    snapshot = build_retrieval_snapshot(
        config,
        (
            record(
                "hard-conflict",
                "blue shoulder insignia exact match",
                (1.0, 0.0, 0.0),
                applicability=gates(failed=GateName.JURISDICTION_MATCH),
            ),
            record(
                "unknown",
                "blue shoulder insignia candidate",
                (0.95, 0.05, 0.0),
                applicability=gates(unknown=GateName.VERSION_TIME_MATCH),
            ),
            record(
                "accepted",
                "approved blue shoulder insignia",
                (0.8, 0.2, 0.0),
            ),
            record("unrelated", "red landscape", (0.0, 1.0, 0.0)),
        ),
    )
    retriever = HybridReferenceRetriever(config, RecordGateEvaluator())
    retriever.activate(snapshot)

    result = retriever.retrieve(requirement, (1.0, 0.0, 0.0))
    by_id = {item.record_id: item for item in result.candidates}
    assert by_id["hard-conflict"].dense_score == 1.0
    assert by_id["hard-conflict"].binding.decision is BindingDecision.REJECTED
    assert by_id["unknown"].binding.decision is BindingDecision.NEEDS_REVIEW
    assert by_id["accepted"].binding.decision is BindingDecision.ACCEPTED
    assert by_id["accepted"].binding.requirement_id == requirement.id
    assert by_id["accepted"].lexical_score > 0.0


def test_missing_requirement_specific_evaluator_fails_closed(project_tmp: Path) -> None:
    requirement = ledger().requirements[0]
    config = retrieval_settings(project_tmp)
    snapshot = build_retrieval_snapshot(
        config,
        (record("stored-pass", "blue shoulder insignia", (1.0, 0.0, 0.0)),),
    )
    retriever = HybridReferenceRetriever(config)
    retriever.activate(snapshot)

    result = retriever.retrieve(requirement, (1.0, 0.0, 0.0))
    assert result.candidates[0].binding.decision is BindingDecision.NEEDS_REVIEW
    assert "unknown_mandatory_fact" in result.candidates[0].binding.reason_codes


def test_wrong_variant_facts_are_rederived_per_requirement_and_never_accepted(
    project_tmp: Path,
) -> None:
    requirement = ledger().requirements[0]
    config = retrieval_settings(project_tmp, per_requirement_limit=4)
    failures = {
        "wrong-version": GateName.VERSION_TIME_MATCH,
        "wrong-rank": GateName.ROLE_RANK_MATCH,
        "wrong-season": GateName.SEASON_CONTEXT_MATCH,
        "negation-conflict": GateName.NO_NEGATED_CONSTRAINT_CONFLICT,
    }

    class VariantEvaluator:
        def __call__(self, bound_requirement, retrieval_record):
            payload = retrieval_record.candidate.model_dump(mode="python")
            payload["requirement_id"] = bound_requirement.id
            payload["applicability_gates"] = gates(failed=failures[retrieval_record.record_id])
            return ReferenceBindingCandidate.model_validate(payload)

    snapshot = build_retrieval_snapshot(
        config,
        tuple(
            record(record_id, "blue shoulder insignia", (1.0, 0.01, 0.0)) for record_id in failures
        ),
    )
    retriever = HybridReferenceRetriever(config, VariantEvaluator())
    retriever.activate(snapshot)

    result = retriever.retrieve(requirement, (1.0, 0.0, 0.0))
    assert len(result.candidates) == 4
    assert all(item.dense_score > 0.99 for item in result.candidates)
    assert all(item.binding.decision is BindingDecision.REJECTED for item in result.candidates)
    assert not any(item.binding.decision is BindingDecision.ACCEPTED for item in result.candidates)


def test_snapshot_publication_and_activation_are_atomic_and_immutable(
    project_tmp: Path,
) -> None:
    requirement = ledger().requirements[0]
    config = retrieval_settings(project_tmp, per_requirement_limit=1)
    first = build_retrieval_snapshot(
        config,
        (record("first", "blue insignia", (1.0, 0.0, 0.0)),),
    )
    retriever = HybridReferenceRetriever(config)
    retriever.activate(first)
    second = build_retrieval_snapshot(
        config,
        (record("second", "blue insignia", (0.0, 1.0, 0.0)),),
    )

    before_activation = retriever.retrieve(requirement, (1.0, 0.0, 0.0))
    assert before_activation.snapshot_id == first.descriptor.snapshot_id
    assert before_activation.candidates[0].record_id == "first"
    retriever.activate(second)
    after_activation = retriever.retrieve(requirement, (0.0, 1.0, 0.0))
    assert after_activation.snapshot_id == second.descriptor.snapshot_id
    assert after_activation.candidates[0].record_id == "second"


@pytest.mark.asyncio
async def test_compact_cosine_matches_every_binary64_score(project_tmp: Path) -> None:
    settings = retrieval_settings(project_tmp)
    rng = random.Random(260)
    tiny = math.ulp(0.0)
    large = math.ldexp(1.0, 1023)
    vectors = [
        (large, tiny, -large),
        (large, -tiny, large),
        (-large, tiny, large),
        (tiny, -tiny, 1.0),
        (1.0, -0.0, -tiny),
        (1.0, -0.0, -tiny),
        (1.0, tiny, math.nextafter(1.0, 0.0)),
    ]
    vectors.extend((rng.uniform(-1, 1), rng.random(), rng.random()) for _ in range(40))
    records = tuple(record(f"ref-{i:02}", "indigo", vector) for i, vector in enumerate(vectors))
    retriever = HybridReferenceRetriever(settings)
    retriever.activate(build_retrieval_snapshot(settings, records))

    for vector in vectors:
        ranked = await retriever.score_records_async(
            "", vector, deadline_monotonic=time.monotonic() + 2
        )
        expected = [(_raw_cosine(vector, row.vector), row.record_id) for row in records]
        expected.sort(key=lambda item: (-((item[0] + 1.0) / 2.0), -item[0], item[1]))
        assert [(item.raw_cosine.hex(), item.record.record_id) for item in ranked.records] == [
            (raw.hex(), record_id) for raw, record_id in expected
        ]


def test_activation_refuses_lexical_rows_that_disagree_with_bound_records(
    project_tmp: Path,
) -> None:
    settings = retrieval_settings(project_tmp)
    first = build_retrieval_snapshot(settings, (record("first", "blue insignia", (1.0, 0.0, 0.0)),))
    second = build_retrieval_snapshot(
        settings, (record("second", "blue insignia", (1.0, 0.0, 0.0)),)
    )
    retriever = HybridReferenceRetriever(settings)
    retriever.activate(first)
    descriptor = second.descriptor.model_copy(
        update={"database_sha256": hashlib.sha256(first.database_bytes).hexdigest()}
    )
    mixed = second.model_copy(
        update={"descriptor": descriptor, "database_bytes": first.database_bytes}
    )
    with pytest.raises(HybridRetrievalError, match="lexical snapshot records are inconsistent"):
        retriever.activate(mixed)
    assert retriever.active_snapshot_id() == first.descriptor.snapshot_id
    assert not list(first.descriptor.database_path.parent.glob("*.query"))


def test_snapshot_binds_text_projection_and_activation_refuses_a_mismatch(
    project_tmp: Path,
) -> None:
    legacy = retrieval_settings(project_tmp, text_projection="canonical_json_v1")
    semantic = retrieval_settings(project_tmp, text_projection="semantic_text_v2")
    records = (record("valid", "blue insignia", (1.0, 0.0, 0.0)),)
    snapshot = build_retrieval_snapshot(semantic, records)
    assert snapshot.descriptor.text_projection == "semantic_text_v2"
    with pytest.raises(HybridRetrievalError, match="text projection"):
        HybridReferenceRetriever(legacy).activate(snapshot)
    HybridReferenceRetriever(semantic).activate(snapshot)
    # The projection id is part of the stored metadata, so identical records differ.
    other = build_retrieval_snapshot(legacy, records)
    assert other.descriptor.snapshot_id != snapshot.descriptor.snapshot_id


@pytest.mark.parametrize("value", ["", "markdown_v1", None, "SEMANTIC_TEXT_V2"])
def test_retrieval_settings_refuse_unknown_or_missing_text_projection(
    project_tmp: Path, value: object
) -> None:
    with pytest.raises(ValueError):
        retrieval_settings(project_tmp, text_projection=value)


def test_snapshot_rejects_dimension_mismatch_and_zero_query(project_tmp: Path) -> None:
    config = retrieval_settings(project_tmp)
    with pytest.raises(HybridRetrievalError, match="dimensions"):
        build_retrieval_snapshot(
            config,
            (
                record("bad-dimension", "text", (1.0, 0.0, 0.0)).model_copy(
                    update={"vector": (1.0, 0.0)}
                ),
            ),
        )
    snapshot = build_retrieval_snapshot(
        config,
        (record("valid", "blue insignia", (1.0, 0.0, 0.0)),),
    )
    retriever = HybridReferenceRetriever(config)
    retriever.activate(snapshot)
    with pytest.raises(HybridRetrievalError, match="non-zero"):
        retriever.retrieve(ledger().requirements[0], (0.0, 0.0, 0.0))
