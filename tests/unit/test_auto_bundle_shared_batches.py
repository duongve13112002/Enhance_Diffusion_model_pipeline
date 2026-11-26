"""Auto-bundle v4: one validated, immutable batch set shared by every entry (decision 740, C1).

Codex P2: Pydantic re-validated the shared ``batches`` for the candidate, binding and
transfer proof of every entry, so memory grew with entries x index size even though the wire
carries one copy. Each table row is validated once; entries wrap it in their own proof.
"""

from __future__ import annotations

import gc
import json
import tracemalloc
from typing import Any

from auto_reference_doubles import Ref, build_bundle

from image_correction.knowledge_auto_bundles import AutoReferenceBundle
from image_correction.knowledge_contracts import canonical_json_bytes
from tests.support.store_transfer import bundle_with_batches, synthetic_store_batches

_SOURCES = 1_260  # the demo656 source count


def _bundle(keyword_count: int, per_keyword: int = 2) -> Any:
    return build_bundle(
        [
            (
                f"req-{index}",
                f"query {index}",
                [Ref(f"rec-{index}-{rank}", raw=0.9 - rank / 10) for rank in range(per_keyword)],
            )
            for index in range(keyword_count)
        ]
    ).bundle


def _entries(bundle: Any) -> list[Any]:
    return [entry for keyword in bundle.keywords for entry in keyword.entries]


def _own_sources(bundle: Any) -> int:
    return sum(
        len(entry.binding.allowed_transfers) + len(entry.binding.prohibited_transfers)
        for entry in _entries(bundle)
    )


def _wire_bytes(bundle: Any) -> bytes:
    return canonical_json_bytes(bundle.model_dump(mode="python"))


def _sized(keyword_count: int, batches: Any = None) -> tuple[Any, Any]:
    base = _bundle(keyword_count)
    chosen = batches or synthetic_store_batches(base, _SOURCES - _own_sources(base))
    return bundle_with_batches(base, chosen), chosen


def _proofs(entry: Any) -> tuple[Any, Any, Any]:
    return (
        entry.candidate.store_transfer_proof,
        entry.binding.store_transfer_proof,
        entry.transfer.proof,
    )


def test_every_entry_and_proof_consumer_shares_one_validated_batch_instance() -> None:
    bundle, _ = _sized(2)
    wire = _wire_bytes(bundle)
    for parsed in (
        AutoReferenceBundle.from_wire(json.loads(wire)),
        AutoReferenceBundle.model_validate_json(wire),
    ):
        entries = _entries(parsed)
        assert len(entries) == 4
        first = entries[0].transfer.proof.batches
        for entry in entries:
            candidate, binding, transfer = _proofs(entry)
            # The three consumers of one entry read the same proof object.
            assert candidate is binding is transfer
            for proof in (candidate, binding, transfer):
                assert len(proof.batches) == len(first)
                # Every batch of every entry is the one validated instance.
                assert all(left is right for left, right in zip(proof.batches, first, strict=True))
        # The document-specific part stays per document.
        assert len({entry.transfer.policy_id for entry in entries}) >= 1
        assert all(
            entry.transfer.proof.record_id == entry.transfer.policy_id
            and entry.transfer.proof.payload_sha256 == entry.transfer.payload_sha256
            for entry in entries
        )
        assert parsed == bundle


def test_two_distinct_sets_are_two_shared_instances() -> None:
    base = _bundle(2)
    left = synthetic_store_batches(base, 40, tag="left")
    right = synthetic_store_batches(base, 41, tag="right")
    entries = _entries(base)
    ids = {id(entry): index for index, entry in enumerate(entries)}
    bundle = bundle_with_batches(
        base, per_entry=lambda entry: left if ids.get(id(entry), 0) % 2 == 0 else right
    )
    parsed = AutoReferenceBundle.from_wire(json.loads(_wire_bytes(bundle)))
    sets = {id(entry.transfer.proof.batches[0]) for entry in _entries(parsed)}
    assert len(sets) == 2
    assert parsed == bundle


def _measure(wire: bytes) -> tuple[int, int, AutoReferenceBundle]:
    """(retained bytes, peak bytes, bundle) of one parse, traced with tracemalloc."""
    gc.collect()
    tracemalloc.start()
    try:
        before, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        parsed = AutoReferenceBundle.from_wire(json.loads(wire))
        after, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return after - before, peak - before, parsed


def test_parsed_memory_does_not_scale_with_the_entry_count() -> None:
    """SYNTHETIC 1,260-source proof, 32 entries (16 keywords x 2) against 2 entries.

    Measured before the fix (Codex probe, 32 entries): 59,703,965 B retained and 84,534,612 B
    peak from a 441,662 B wire. The bounds are relative so they do not depend on the machine:
    30x the entries (2 -> 32) may cost at most 3x the memory, because only each entry's own
    ~30 kB scales; the shared 0.9 MB table does not. Before the fix the ratio was about 57x.
    """
    small_bundle, batches = _sized(1)
    big_bundle, _ = _sized(16, batches)
    small_wire, big_wire = _wire_bytes(small_bundle), _wire_bytes(big_bundle)
    assert len(_entries(big_bundle)) == 32
    assert sum(len(batch.sources) for batch in batches) == _SOURCES
    assert len(big_wire) < 1_048_576  # fits the committed client budget
    small_kept, small_peak, small_parsed = _measure(small_wire)
    big_kept, big_peak, big_parsed = _measure(big_wire)
    assert len(_entries(small_parsed)) == 2 and len(_entries(big_parsed)) == 32
    print(
        f"SYNTHETIC wire={len(big_wire)} small_kept={small_kept} small_peak={small_peak} "
        f"big_kept={big_kept} big_peak={big_peak}"
    )
    assert big_kept <= small_kept * 3
    assert big_peak <= small_peak * 3
