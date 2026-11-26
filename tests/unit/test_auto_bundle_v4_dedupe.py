"""Auto-bundle contract v4: each distinct ``batches`` set is serialized once (decision 740).

Pre-mortem item -> test (``.tmp/bundle4/PREMORTEM.md``):
1 digest identity: test_batches_digest_identity_*; 2 table validity: test_table_defect_*;
3 only batches are shared: test_documents_sharing_a_set_keep_their_own_proof;
4 swapped sets: test_a_swapped_set_certifies_nothing; 5 receipt semantics:
test_receipt_semantics_survive_the_round_trip; 6 hydration never feeds wire/digest:
test_hydration_is_lossless_and_wire_idempotent; 9 version/stored parsers: test_v3_*,
test_a_v4_bundle_without_its_table_is_invalid_*; 17 size: test_demo656_sized_proof_*,
test_hydrate_of_dedupe_is_identity; 23 consumers keep the full proof:
test_every_entry_copy_of_the_proof_is_hydrated_for_consumers. Item 8 (server stored v3
operation) lives in test_knowledge_auto_bundle_service.py.
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from typing import Any

import pytest
from auto_reference_doubles import Ref, build_bundle
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.auto_reference_client import (
    BUNDLE_CONTRACT_VERSION_UNSUPPORTED,
    AutoReferenceClientError,
    _parse_bundle,
    parse_stored_bundle,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_CONTRACT_VERSION,
    AUTO_BUNDLE_ID_PREFIX,
    AutoReferenceBundle,
    AutoReferenceBundleBody,
    certified_transfer_entry,
    store_batches_sha256,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.model_text_contract import (
    certified_prompt_binding,
    require_certified_editor_transfers,
    verify_store_transfer,
)
from tests.support.store_transfer import (
    bundle_with_batches,
    fixture_store_policy,
    labelled_store_reader,
    synthetic_store_batches,
)


def _base() -> Any:
    return build_bundle(
        [
            ("req-hat", "red hat", [Ref("hat-1", raw=0.9), Ref("hat-2", raw=0.8)]),
            ("req-cat", "cat", [Ref("cat-1", raw=0.7), Ref("cat-2", raw=0.6)]),
        ]
    ).bundle


def _entries(bundle: Any) -> list[Any]:
    return [entry for keyword in bundle.keywords for entry in keyword.entries]


def _wire(bundle: Any) -> dict[str, Any]:
    return json.loads(canonical_json_bytes(bundle.model_dump(mode="python")))


def _rehash(wire: dict[str, Any]) -> dict[str, Any]:
    """Recompute the outer identity so only the structural defect under test remains."""
    body = {key: value for key, value in wire.items() if key not in {"bundle_id", "bundle_sha256"}}
    digest = hashlib.sha256(canonical_json_bytes(body)).hexdigest()
    return {**wire, "bundle_sha256": digest, "bundle_id": AUTO_BUNDLE_ID_PREFIX + digest[:24]}


def _bytes(wire: dict[str, Any]) -> bytes:
    return json.dumps(wire, separators=(",", ":")).encode("utf-8")


def _entry_wires(wire: dict[str, Any]) -> list[dict[str, Any]]:
    return [entry for keyword in wire["keywords"] for entry in keyword["entries"]]


# Item 1: the dedupe identity is the canonical batches list, nothing smaller or larger.


def test_batches_digest_identity_equal_sets_share_and_any_change_splits() -> None:
    bundle = _base()
    first = synthetic_store_batches(bundle, 3)
    second = synthetic_store_batches(_base(), 3)  # independently constructed, equal content
    assert first == second
    assert store_batches_sha256(first) == store_batches_sha256(second)
    batch = first[0]
    assert (
        store_batches_sha256(first)
        == hashlib.sha256(
            canonical_json_bytes([item.model_dump(mode="python") for item in first])
        ).hexdigest()
    )
    changed_source = batch.model_copy(update={"sources": batch.sources[:-1]})
    changed_policy = batch.model_copy(
        update={"policy": batch.policy.model_copy(update={"reader_model_id": "other"})}
    )
    changed_response = batch.model_copy(update={"response_json": batch.response_json + " "})
    digests = {
        store_batches_sha256((batch,)),
        store_batches_sha256((changed_source,)),
        store_batches_sha256((changed_policy,)),
        store_batches_sha256((changed_response,)),
        store_batches_sha256((batch, changed_response)),
        store_batches_sha256((changed_response, batch)),  # order is part of the identity
        store_batches_sha256(()),
    }
    assert len(digests) == 7


# Items 3 and 6: only batches are shared; hydration is lossless and never reaches the wire.


def test_documents_sharing_a_set_keep_their_own_proof() -> None:
    bundle = _base()
    wire = _wire(bundle)
    assert len(wire["store_transfer_batches"]) == 1
    parsed = AutoReferenceBundle.from_wire(wire)
    originals, hydrated = _entries(bundle), _entries(parsed)
    assert len({entry.transfer.policy_id for entry in hydrated}) == len(hydrated) >= 4
    for original, entry in zip(originals, hydrated, strict=True):
        assert entry.transfer.proof == original.transfer.proof
        assert entry.transfer.proof.record_id == entry.transfer.policy_id
        assert entry.transfer.proof.payload_sha256 == entry.transfer.payload_sha256


def test_hydration_is_lossless_and_wire_idempotent() -> None:
    bundle = _base()
    first = canonical_json_bytes(bundle.model_dump(mode="python"))
    parsed = AutoReferenceBundle.from_wire(json.loads(first))
    again = AutoReferenceBundle.from_wire(json.loads(canonical_json_bytes(parsed.model_dump())))
    assert parsed == bundle == again
    assert (parsed.bundle_sha256, parsed.bundle_id) == (bundle.bundle_sha256, bundle.bundle_id)
    assert canonical_json_bytes(again.model_dump(mode="python")) == first
    for forbidden in (b'"store_transfer_proof"', b'"proof"'):
        assert forbidden not in first
    assert first.count(b'"response_json"') == len(
        _wire(bundle)["store_transfer_batches"][0]["batches"]
    )
    assert b'"store_transfer_batches"' in bundle.model_dump_json().encode()


# Item 2: every structural defect of the table is refused after the outer digest is recomputed.


def test_table_defect_positive_control_parses() -> None:
    wire = _rehash(_wire(_base()))
    assert AutoReferenceBundle.from_wire(wire).bundle_sha256 == wire["bundle_sha256"]


def _dangling(wire: dict[str, Any]) -> None:
    _entry_wires(wire)[0]["transfer"]["batches_sha256"] = "f" * 64


def _duplicate_row(wire: dict[str, Any]) -> None:
    wire["store_transfer_batches"].append(dict(wire["store_transfer_batches"][0]))


def _wrong_digest(wire: dict[str, Any]) -> None:
    row = wire["store_transfer_batches"][0]
    row["batches"][0]["response_json"] += " "


def _unreferenced(wire: dict[str, Any]) -> None:
    row = wire["store_transfer_batches"][0]
    extra = [dict(row["batches"][0], response_json=row["batches"][0]["response_json"] + " ")]
    digest = hashlib.sha256(canonical_json_bytes(extra)).hexdigest()
    wire["store_transfer_batches"].append({"batches_sha256": digest, "batches": extra})
    wire["store_transfer_batches"].sort(key=lambda item: item["batches_sha256"])


def _unsorted(wire: dict[str, Any]) -> None:
    _unreferenced(wire)
    wire["store_transfer_batches"].reverse()


def _inline_candidate_proof(wire: dict[str, Any]) -> None:
    entry = _entry_wires(wire)[0]
    entry["candidate"]["store_transfer_proof"] = {"record_id": "x", "batches": []}


def _inline_transfer_proof(wire: dict[str, Any]) -> None:
    _entry_wires(wire)[0]["transfer"]["proof"] = {"record_id": "x", "batches": []}


def _extra_row_key(wire: dict[str, Any]) -> None:
    wire["store_transfer_batches"][0]["note"] = "x"


def _table_not_a_list(wire: dict[str, Any]) -> None:
    wire["store_transfer_batches"] = {"a": 1}


def _no_table(wire: dict[str, Any]) -> None:
    del wire["store_transfer_batches"]


@pytest.mark.parametrize(
    "mutate",
    [
        _dangling,
        _duplicate_row,
        _wrong_digest,
        _unreferenced,
        _unsorted,
        _inline_candidate_proof,
        _inline_transfer_proof,
        _extra_row_key,
        _table_not_a_list,
        _no_table,
    ],
)
def test_table_defect_is_refused_with_a_valid_outer_digest(mutate: Any) -> None:
    wire = _wire(_base())
    mutate(wire)
    with pytest.raises(ValueError):
        AutoReferenceBundle.from_wire(_rehash(wire))


def _body(wire: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in wire.items() if key not in {"bundle_id", "bundle_sha256"}}


@pytest.mark.parametrize(
    "mutate",
    [
        _dangling,
        _duplicate_row,
        _wrong_digest,
        _unreferenced,
        _unsorted,
        _inline_candidate_proof,
        _inline_transfer_proof,
        _extra_row_key,
        _table_not_a_list,
    ],
)
def test_table_defect_is_refused_by_the_hydration_itself_not_only_by_the_outer_digest(
    mutate: Any,
) -> None:
    """The body has no identity check, so only the table validation can refuse these."""
    assert AutoReferenceBundleBody.model_validate(_body(_wire(_base())))  # positive control
    wire = _wire(_base())
    mutate(wire)
    with pytest.raises(ValueError):
        AutoReferenceBundleBody.model_validate(_body(wire))


def test_json_input_without_the_table_is_refused_even_for_inline_proofs() -> None:
    inline = json.loads(_v3_shaped(_base()))
    inline["contract_version"] = "auto_reference_bundle_v4"
    data = _bytes(_body(inline))
    with pytest.raises(ValueError):
        AutoReferenceBundleBody.model_validate_json(data)
    with pytest.raises(ValueError):
        AutoReferenceBundle.from_wire(inline)


# Item 4: structural resolution never replaces the verification of the entry's own phrases.


def test_a_swapped_set_certifies_nothing() -> None:
    bundle = _base()
    policy = fixture_store_policy()
    for entry in _entries(bundle):
        certified = certified_transfer_entry(entry, bundle.transfer_reader_policy, policy)
        assert certified is not None and certified.binding.allowed_transfers == {"geometry"}
    # A set that holds the entry's own evidence may certify; one with disjoint coverage may not,
    # even though every structural digest (table row, outer bundle) is valid.
    foreign = synthetic_store_batches(bundle, 2, tag="foreign", own=False)
    swapped = bundle_with_batches(bundle, foreign)
    parsed = AutoReferenceBundle.from_wire(_wire(swapped))
    assert {entry.transfer.proof.batches for entry in _entries(parsed)} == {foreign}
    for entry in _entries(parsed):
        certified = certified_transfer_entry(entry, parsed.transfer_reader_policy, policy)
        assert certified is None or certified.binding.allowed_transfers == frozenset()


# Item 5: receipt semantics are those of the original batches, byte for byte.


@pytest.mark.parametrize(
    ("text", "role", "expected"),
    [
        ("geometry", "allowed", True),
        ("geometry", "prohibited", False),  # role swap
        ("Geometry", "allowed", False),  # another spelling is another phrase
        ("2 hats", "allowed", False),  # quantity-bearing phrase never stamped
        ("negated phrase", "allowed", False),  # stamped but refused by the reader
    ],
)
def test_receipt_semantics_survive_the_round_trip(text: str, role: str, expected: bool) -> None:
    bundle = _base()
    entry = _entries(bundle)[0]
    batches = labelled_store_reader(refused={"negated phrase"}).stamp_store(
        [(_source(entry, "allowed", item), item) for item in ("geometry", "negated phrase")],
        allow_cloud=False,
        owner_run_id="synthetic-store-build",
        remaining_seconds=lambda: 60.0,
        cancelled=lambda: False,
    )
    rebuilt = bundle_with_batches(bundle, per_entry=lambda item: batches if item is entry else None)
    parsed = AutoReferenceBundle.from_wire(_wire(rebuilt))
    proof = _entries(parsed)[0].transfer.proof
    assert proof == _entries(rebuilt)[0].transfer.proof
    assert verify_store_transfer(proof, text, role, fixture_store_policy()) is expected
    duplicated = proof.model_copy(update={"batches": (*proof.batches, *proof.batches)})
    assert verify_store_transfer(duplicated, "geometry", "allowed", fixture_store_policy()) is False
    decomposed = "é"  # composed and decomposed spellings are different phrase bytes
    assert verify_store_transfer(proof, decomposed, "allowed", fixture_store_policy()) is False


def _source(entry: Any, role: str, text: str) -> Any:
    from image_correction.references import StoreTransferSource

    return StoreTransferSource(
        record_id=entry.transfer.policy_id,
        payload_sha256=entry.transfer.payload_sha256,
        transfer_role=role,
        phrase_sha256=hashlib.sha256(text.encode()).hexdigest(),
    )


# Item 23: consumers read the same full proof from every copy; a wrong receipt is refused.


def test_every_entry_copy_of_the_proof_is_hydrated_for_consumers() -> None:
    parsed = AutoReferenceBundle.from_wire(_wire(_base()))
    policy = fixture_store_policy()
    for entry in _entries(parsed):
        proof = entry.transfer.proof
        assert proof is not None and proof.batches
        assert entry.candidate.store_transfer_proof == proof == entry.binding.store_transfer_proof
        assert certified_prompt_binding(entry.binding) is not None
        reference = SimpleNamespace(
            store_transfer_proof=entry.binding.store_transfer_proof,
            allowed_transfers=tuple(entry.binding.allowed_transfers),
            do_not_transfer=tuple(entry.binding.prohibited_transfers),
        )
        require_certified_editor_transfers(reference)
        assert certified_transfer_entry(entry, parsed.transfer_reader_policy, policy) is not None
    foreign = synthetic_store_batches(_base(), 2, tag="foreign", own=False)
    tampered = bundle_with_batches(_base(), foreign)
    for entry in _entries(AutoReferenceBundle.from_wire(_wire(tampered))):
        reference = SimpleNamespace(
            store_transfer_proof=entry.binding.store_transfer_proof,
            allowed_transfers=tuple(entry.binding.allowed_transfers),
            do_not_transfer=tuple(entry.binding.prohibited_transfers),
        )
        with pytest.raises(ValueError, match="reference_transfer_unsafe"):
            require_certified_editor_transfers(reference)


def test_inconsistent_entry_proofs_cannot_be_serialized() -> None:
    bundle = _base()
    entry = _entries(bundle)[0]
    keyword = bundle.keywords[0]
    broken = entry.model_copy(
        update={"transfer": entry.transfer.model_copy(update={"proof": None})}
    )
    skewed = keyword.model_copy(update={"entries": (broken, *keyword.entries[1:])})
    with pytest.raises(ValueError):
        bundle.model_copy(update={"keywords": (skewed, *bundle.keywords[1:])}).model_dump()
    other = entry.transfer.proof.model_copy(update={"record_id": "another-policy"})
    foreign = entry.model_copy(
        update={"transfer": entry.transfer.model_copy(update={"proof": other})}
    )
    skewed = keyword.model_copy(update={"entries": (foreign, *keyword.entries[1:])})
    with pytest.raises(ValueError):
        bundle.model_copy(update={"keywords": (skewed, *bundle.keywords[1:])}).model_dump()


# Item 9: version handling is the same on the wire and on stored bytes.


def test_the_producer_writes_contract_v4() -> None:
    assert AUTO_BUNDLE_CONTRACT_VERSION == "auto_reference_bundle_v4"
    assert _base().contract_version == "auto_reference_bundle_v4"


def _v3_shaped(bundle: Any) -> bytes:
    """A genuine v3 body: inline proofs in every entry copy and no table."""
    wire = _wire(bundle)
    table = {row["batches_sha256"]: row["batches"] for row in wire.pop("store_transfer_batches")}
    for entry in _entry_wires(wire):
        digest = entry["transfer"].pop("batches_sha256")
        proof = {
            "record_id": entry["transfer"]["policy_id"],
            "payload_sha256": entry["transfer"]["payload_sha256"],
            "batches": table[digest],
        }
        entry["candidate"]["store_transfer_proof"] = proof
        entry["binding"]["store_transfer_proof"] = proof
        entry["transfer"]["proof"] = proof
    wire["contract_version"] = "auto_reference_bundle_v3"
    return _bytes(wire)


@pytest.mark.parametrize("parser", [_parse_bundle, parse_stored_bundle])
def test_v3_bytes_get_the_version_code_on_the_wire_and_stored_parsers(parser: Any) -> None:
    with pytest.raises(AutoReferenceClientError) as raised:
        parser(_v3_shaped(_base()))
    assert raised.value.code == BUNDLE_CONTRACT_VERSION_UNSUPPORTED


@pytest.mark.parametrize("parser", [_parse_bundle, parse_stored_bundle])
def test_a_v4_bundle_without_its_table_is_invalid_and_valid_v4_parses(parser: Any) -> None:
    bundle = _base()
    assert parser(bundle.model_dump_json().encode()) == bundle
    wire = _wire(bundle)
    del wire["store_transfer_batches"]
    with pytest.raises(AutoReferenceClientError) as raised:
        parser(_bytes(_rehash(wire)))
    assert raised.value.code == "bundle_invalid"
    with pytest.raises(ValueError):
        AutoReferenceBundle.model_validate_json(_bytes(_rehash(wire)))


# Item 17: size follows the distinct sets, not the entries; demo656-sized proof fits the bound.


def test_demo656_sized_proof_is_serialized_once_and_fits_under_400kb() -> None:
    """SYNTHETIC: 1,260 sources (the demo656 count) through the labelled reader."""
    bundle = _base()
    batches = synthetic_store_batches(bundle, 1_260 - sum(1 for _ in _own_phrases(bundle)))
    assert sum(len(batch.sources) for batch in batches) == 1_260
    big = bundle_with_batches(bundle, batches)
    assert len(_entries(big)) == 4  # 2 keywords x 2 entries
    data = canonical_json_bytes(big.model_dump(mode="python"))
    one_set = len(canonical_json_bytes([item.model_dump(mode="python") for item in batches]))
    assert one_set > 250_000  # the proof is index-sized (diagnosis: 300,917 B)
    assert len(data) < 400_000
    assert data.count(b'"response_json"') == len(batches)
    assert AutoReferenceBundle.from_wire(json.loads(data)) == big


def _own_phrases(bundle: Any) -> list[str]:
    return [
        text
        for entry in _entries(bundle)
        for text in (*entry.binding.allowed_transfers, *entry.binding.prohibited_transfers)
    ]


_SETS: list[Any] = []


def _sets(bundle: Any) -> list[Any]:
    if not _SETS:
        _SETS.extend(
            synthetic_store_batches(bundle, 2 + index, tag=f"set{index}") for index in range(3)
        )
    return _SETS


@settings(max_examples=20, deadline=None, suppress_health_check=list(HealthCheck))
@given(choices=st.lists(st.sampled_from([None, 0, 1, 2]), min_size=4, max_size=4))
def test_hydrate_of_dedupe_is_identity(choices: list[int | None]) -> None:
    bundle = _base()
    sets = _sets(bundle)
    queue = iter(choices)
    rebuilt = bundle_with_batches(
        bundle, per_entry=lambda entry: None if (n := next(queue)) is None else sets[n]
    )
    data = canonical_json_bytes(rebuilt.model_dump(mode="python"))
    distinct = {n for n in choices if n is not None}
    assert data.count(b'"response_json"') == sum(len(sets[n]) for n in distinct)
    assert len(json.loads(data)["store_transfer_batches"]) == len(distinct)
    assert AutoReferenceBundle.from_wire(json.loads(data)) == rebuilt
    assert (
        canonical_json_bytes(
            AutoReferenceBundle.from_wire(json.loads(data)).model_dump(mode="python")
        )
        == data
    )
