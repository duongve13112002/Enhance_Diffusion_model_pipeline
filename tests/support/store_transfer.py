"""Labelled store Reader 2 doubles and real stamping adapters for synthetic fixtures."""

import hashlib
import json

from image_correction.auto_reference_negation_judge import NegationJudgeReply
from image_correction.config import ImageReaderSettings
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.model_text_reader import ModelTextReader
from image_correction.reader_judges import ReaderIdentity
from image_correction.references import StoreTransferProof, StoreTransferSource


class LabelledStoreReader:
    """Answers are fixture labels, never a natural-language safety implementation."""

    def __init__(self, refused=()):
        self.refused = frozenset(refused)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        payload = json.loads(kwargs["user_text"])
        content = json.dumps(
            {
                "request_sha256": payload["request_sha256"],
                "binding_sha256": payload["binding_sha256"],
                "fields": [
                    {
                        "field_id": item["field_id"],
                        "presence": "present" if item["text"] in self.refused else "absent",
                        "outside_roster": item["text"] in self.refused,
                        "indexes": [],
                    }
                    for item in payload["fields"]
                ],
            }
        )
        return NegationJudgeReply(
            content,
            hashlib.sha256(content.encode()).hexdigest(),
            "labelled-store-double",
            "qwen35-2b",
        )


def labelled_store_reader(refused=()):
    return ModelTextReader(
        ImageReaderSettings(
            mode="judge",
            provider_id="local",
            role="audit",
            require_different_model=False,
            timeout_seconds=30.0,
            max_calls=1,
            max_unbound_rereads=0,
        ),
        ReaderIdentity("local", "qwen35-2b"),
        LabelledStoreReader(refused),
        1048576,
    )


def fixture_store_policy():
    return labelled_store_reader().store_policy(allow_cloud=False)


def judge_reader_resolved_test_only():
    """Labelled test-only settings: ``configs/dev.yaml`` with the model-text reader on ``judge``.

    Committed profiles keep ``mode: off``, so a runtime over a fixture stamped
    by the labelled reader refuses it (``store_transfer_reader_policy_stale``). This copy
    changes that one leaf and nothing else; it fails loudly unless the real profile resolution
    then yields exactly ``fixture_store_policy()``, so it never papers over another difference.
    """
    from dataclasses import replace
    from pathlib import Path

    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    resolved = load_runtime_settings("configs/dev.yaml", Path(__file__).resolve().parents[2])
    settings = resolved.settings.model_copy(deep=True)
    planner = settings.requirement_planner
    if planner is None:
        raise ValueError("test-only judge reader: dev.yaml has no requirement planner")
    fields = planner.language_fields
    reader = fields.model_text_reader.model_copy(update={"mode": "judge"})
    planner = planner.model_copy(
        update={"language_fields": fields.model_copy(update={"model_text_reader": reader})}
    )
    judged = replace(
        resolved, settings=settings.model_copy(update={"requirement_planner": planner})
    )
    if configured_store_transfer_policy(judged, index=False) != fixture_store_policy():
        raise ValueError("test-only judge reader: dev.yaml differs from the fixture policy")
    return judged


def stamp_fixture_binding(binding):
    """Stamp a standalone synthetic binding before freezing its containing fixture."""
    configured = labelled_store_reader()
    record_id = "test-transfer-" + binding.binding_id
    payload = hashlib.sha256(binding.model_dump_json().encode()).hexdigest()
    items = [
        (
            StoreTransferSource(
                record_id=record_id,
                payload_sha256=payload,
                transfer_role=role,
                phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
            ),
            text,
        )
        for role, texts in (
            ("allowed", binding.allowed_transfers),
            ("prohibited", binding.prohibited_transfers),
        )
        for text in texts
    ]
    batches = configured.stamp_store(
        items,
        allow_cloud=False,
        owner_run_id="synthetic-store-build",
        remaining_seconds=lambda: 60.0,
        cancelled=lambda: False,
    )
    return type(binding).model_validate(
        {
            **binding.model_dump(mode="python"),
            "store_transfer_proof": StoreTransferProof(
                record_id=record_id, payload_sha256=payload, batches=batches
            ),
        }
    )


def stamp_fixture_namespace(binding):
    """Upgrade the old partial text-compiler double into a complete typed, stamped binding."""
    from image_correction.references import BindingDecision, BindingStrength, ReferenceBinding

    return stamp_fixture_binding(
        ReferenceBinding(
            binding_id="test-" + binding.reference_asset_id + "-" + binding.requirement_id,
            requirement_id=binding.requirement_id,
            reference_asset_id=binding.reference_asset_id,
            reference_version_id=binding.reference_version_id,
            reference_sha256=binding.reference_sha256,
            reference_role=binding.reference_role,
            binding_strength=BindingStrength.SHOULD_GUIDE,
            decision=BindingDecision(binding.decision.value),
            reason_codes=("accepted",),
            matched_facts=(),
            conflicting_facts=(),
            unknown_facts=(),
            retrieval_scores={},
            allowed_transfers=binding.allowed_transfers,
            prohibited_transfers=binding.prohibited_transfers,
        )
    )


def stamp_fixture_frozen(bundle):
    """Keep frozen projections intact; bind evidence before the fixture request is made."""
    from image_correction.reference_bundles import FrozenReferenceBundle

    draft = bundle.model_copy(
        update={
            "evaluated_bindings": tuple(
                stamp_fixture_binding(binding) for binding in bundle.evaluated_bindings
            )
        }
    )
    return FrozenReferenceBundle.model_validate(
        {
            **draft.model_dump(mode="python"),
            "bundle_id": draft.canonical_bundle_id,
            "bundle_sha256": draft.canonical_sha256,
        }
    )


def stamp_fixture_bundle(bundle, *, refused=()):
    """Run real receipt construction over the exact synthetic binding phrases."""
    from image_correction.knowledge_auto_bundles import (
        AutoBundleEntry,
        AutoKeywordResolution,
        build_auto_reference_bundle,
    )

    configured = labelled_store_reader(refused)
    phrases = []
    for keyword in bundle.keywords:
        for entry in keyword.entries:
            for role, texts in (
                ("allowed", entry.binding.allowed_transfers),
                ("prohibited", entry.binding.prohibited_transfers),
            ):
                for text in texts:
                    phrases.append(
                        (
                            StoreTransferSource(
                                record_id=entry.transfer.policy_id,
                                payload_sha256=entry.transfer.payload_sha256,
                                transfer_role=role,
                                phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
                            ),
                            text,
                        )
                    )
    batches = configured.stamp_store(
        phrases,
        allow_cloud=False,
        owner_run_id="synthetic-store-build",
        remaining_seconds=lambda: 60.0,
        cancelled=lambda: False,
    )
    keywords = []
    for keyword in bundle.keywords:
        entries = []
        for entry in keyword.entries:
            proof = StoreTransferProof(
                record_id=entry.transfer.policy_id,
                payload_sha256=entry.transfer.payload_sha256,
                batches=batches,
            )
            payload = entry.model_dump(mode="python")
            payload["candidate"]["store_transfer_proof"] = proof
            payload["binding"]["store_transfer_proof"] = proof
            payload["transfer"]["proof"] = proof
            entries.append(AutoBundleEntry.model_validate(payload))
        keywords.append(
            AutoKeywordResolution.model_validate(
                {**keyword.model_dump(mode="python"), "entries": entries}
            )
        )
    return build_auto_reference_bundle(
        owner_principal=bundle.owner_principal,
        job_id=bundle.job_id,
        ledger_sha256=bundle.ledger_sha256,
        request_sha256=bundle.request_sha256,
        destination=bundle.destination,
        snapshot_id=bundle.snapshot_id,
        threshold_set=bundle.threshold_set,
        frozen_at=bundle.frozen_at,
        max_age_seconds=int((bundle.expires_at - bundle.frozen_at).total_seconds()),
        keywords=keywords,
        transfer_reader_policy=configured.store_policy(allow_cloud=False),
    )


def build_test_index(*args, **kwargs):
    """Real indexing with an explicitly labelled text reader, alongside the embedding double."""
    from image_correction.knowledge_index import build_and_activate_knowledge_index

    kwargs.setdefault("transfer_reader", labelled_store_reader())
    kwargs.setdefault("transfer_allow_cloud", False)
    return build_and_activate_knowledge_index(*args, **kwargs)


class LabelledStoreProductionService(ConcreteKnowledgeProductionService):
    """Real service lifecycle with an explicitly labelled store-reader collaborator."""

    def __init__(self, **kwargs):
        kwargs.setdefault("transfer_reader_policy", fixture_store_policy())
        kwargs.setdefault("transfer_reader_factory", labelled_store_reader)
        super().__init__(**kwargs)


def bundle_with_batches(bundle, batches=None, *, per_entry=None):
    """Rebuild ``bundle`` with ``batches`` as every entry's proof.

    ``per_entry(entry)`` may return a batches tuple, or ``None`` for an entry without a store
    proof. Synthetic: the receipts are whatever the caller passes, never a live reading.
    """
    from image_correction.knowledge_auto_bundles import (
        AutoBundleEntry,
        AutoKeywordResolution,
        build_auto_reference_bundle,
    )

    keywords = []
    for keyword in bundle.keywords:
        entries = []
        for entry in keyword.entries:
            chosen = batches if per_entry is None else per_entry(entry)
            proof = (
                None
                if chosen is None
                else StoreTransferProof(
                    record_id=entry.transfer.policy_id,
                    payload_sha256=entry.transfer.payload_sha256,
                    batches=chosen,
                )
            )
            payload = entry.model_dump(mode="python")
            payload["candidate"]["store_transfer_proof"] = proof
            payload["binding"]["store_transfer_proof"] = proof
            payload["transfer"]["proof"] = proof
            entries.append(AutoBundleEntry.model_validate(payload))
        keywords.append(
            AutoKeywordResolution.model_validate(
                {**keyword.model_dump(mode="python"), "entries": entries}
            )
        )
    return build_auto_reference_bundle(
        owner_principal=bundle.owner_principal,
        job_id=bundle.job_id,
        ledger_sha256=bundle.ledger_sha256,
        request_sha256=bundle.request_sha256,
        destination=bundle.destination,
        snapshot_id=bundle.snapshot_id,
        threshold_set=bundle.threshold_set,
        frozen_at=bundle.frozen_at,
        max_age_seconds=int((bundle.expires_at - bundle.frozen_at).total_seconds()),
        keywords=keywords,
        transfer_reader_policy=bundle.transfer_reader_policy,
    )


def synthetic_store_batches(
    bundle, filler_sources, *, refused=(), tag="synthetic", own=True, distinct_phrases=24
):
    """Stamp the bundle's own phrases (``own``) plus ``filler_sources`` synthetic ones.

    Labelled SYNTHETIC: the filler records exist only to give the batch an index-sized source
    list (the demo656 proof carries 1,260 sources); the reader is the labelled double.
    ``own=False`` builds a set with disjoint coverage (no source of the bundle's entries).
    """
    phrases = []
    for keyword in bundle.keywords if own else ():
        for entry in keyword.entries:
            for role, texts in (
                ("allowed", entry.binding.allowed_transfers),
                ("prohibited", entry.binding.prohibited_transfers),
            ):
                for text in texts:
                    phrases.append(
                        (
                            StoreTransferSource(
                                record_id=entry.transfer.policy_id,
                                payload_sha256=entry.transfer.payload_sha256,
                                transfer_role=role,
                                phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
                            ),
                            text,
                        )
                    )
    for index in range(filler_sources):
        # Records share curator phrases, so sources outnumber distinct phrases as in a real index.
        text = f"{tag} phrase {index % distinct_phrases}"
        phrases.append(
            (
                StoreTransferSource(
                    record_id=f"{tag}-record-{index}",
                    payload_sha256=hashlib.sha256(f"{tag}-payload-{index}".encode()).hexdigest(),
                    transfer_role="allowed",
                    phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
                ),
                text,
            )
        )
    return labelled_store_reader(refused).stamp_store(
        phrases,
        allow_cloud=False,
        owner_run_id="synthetic-store-build",
        remaining_seconds=lambda: 60.0,
        cancelled=lambda: False,
    )
