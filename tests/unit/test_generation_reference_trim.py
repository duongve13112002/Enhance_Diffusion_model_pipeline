"""The reference trim record of a generation job (R3-ALWAYS-IMAGE B6, E12, R-225).

``retrieval.reference_trim`` states what was sent to the generator, what was dropped and why,
bound by a digest to the frozen bundle. A trim is not a cap and never a label input.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.generation_jobs import GenerationArtifactError, read_verified_bundle
from image_correction.generation_references import (
    GenerationAllocationRecord,
    reference_trim_of,
    reference_trim_problem,
    reference_trim_record,
)
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    keywords_for,
    material_for,
)
from tests.unit.test_generation_pipeline_failures import dated, finished, retrieval_setup

DIGEST = "ab" * 32
OTHER = "cd" * 32


def _specs() -> Any:
    return [
        ("req-1", "hat", [Ref("k1a", raw=0.95), Ref("k1b", raw=0.9)]),
        ("req-2", "cat", [Ref("k2a", raw=0.85), Ref("k2b", raw=0.8)]),
        ("req-3", "dog", [Ref("k3a", raw=0.78)]),
        ("req-4", "cup", [Ref("k4a", raw=0.76)]),
    ]


def test_the_trim_names_what_was_sent_and_each_dropped_allocation_with_its_reason() -> None:
    specs = _specs()
    result = allocate(material_for(built_bundle(specs), keywords_for(specs)), total=3)
    trim = reference_trim_record(
        bundle_sha256=DIGEST,
        limit=result.cap,
        sent=[item.reference_asset_id for item in result.references],
        allocations=result.allocations,
    )
    assert trim["limit"] == 3 and trim["bundle_sha256"] == DIGEST
    assert len(trim["sent"]) == 3  # type: ignore[arg-type]
    dropped = trim["dropped"]
    assert isinstance(dropped, list) and len(dropped) == 3
    assert {item["outcome"] for item in dropped} == {"dropped_by_cap"}
    assert {item["keyword_id"] for item in dropped} == {"G4", "G1", "G2"}
    # A plain trim: the allocator records no cap reason, so no cap reaches the job.
    assert result.cap_reasons == ()
    assert reference_trim_problem({"bundle_sha256": DIGEST, "reference_trim": trim}) is None


def test_nothing_dropped_is_an_empty_list_not_an_absent_field() -> None:
    specs = _specs()
    result = allocate(material_for(built_bundle(specs), keywords_for(specs)), total=8)
    trim = reference_trim_record(
        bundle_sha256=DIGEST,
        limit=result.cap,
        sent=[item.reference_asset_id for item in result.references],
        allocations=result.allocations,
    )
    sent = trim["sent"]
    assert trim["dropped"] == [] and len(sent) == len(result.references)  # type: ignore[arg-type]


_outcomes = st.sampled_from(
    ["sent", "dropped_by_cap", "dropped_by_keyword_limit", "dropped_generator_reference_limit"]
)


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 6), _outcomes), min_size=0, max_size=12))
def test_sent_and_dropped_account_for_every_allocation(rows: list[tuple[int, str]]) -> None:
    allocations = tuple(
        GenerationAllocationRecord(
            keyword_id=f"G{keyword}",
            requirement_id=f"req-{keyword}",
            record_id=f"rec-{index}",
            reference_asset_id=f"asset-{index}",
            blob_id=f"{index:064x}",
            rank=1,
            fusion=0.5,
            raw_cosine=0.5,
            outcome=outcome,  # type: ignore[arg-type]
        )
        for index, (keyword, outcome) in enumerate(rows)
    )
    sent = [item.reference_asset_id for item in allocations if item.outcome == "sent"]
    trim = reference_trim_record(bundle_sha256=DIGEST, limit=4, sent=sent, allocations=allocations)
    dropped = trim["dropped"]
    assert isinstance(dropped, list)
    assert len(sent) + len(dropped) == len(allocations)
    assert all(item["outcome"] != "sent" for item in dropped)
    assert reference_trim_problem({"bundle_sha256": DIGEST, "reference_trim": trim}) is None


def _good() -> dict[str, Any]:
    specs = _specs()
    result = allocate(material_for(built_bundle(specs), keywords_for(specs)), total=3)
    trim = reference_trim_record(
        bundle_sha256=DIGEST,
        limit=result.cap,
        sent=[item.reference_asset_id for item in result.references],
        allocations=result.allocations,
    )
    return {"bundle_sha256": DIGEST, "reference_trim": trim}


def test_a_record_with_no_stored_bundle_has_no_trim_to_check() -> None:
    assert reference_trim_problem({"status": "off"}) is None
    assert reference_trim_problem({"status": "unavailable", "cause": "stage_timeout"}) is None
    assert reference_trim_problem(None) is None


def test_a_missing_trim_beside_a_stored_bundle_is_reported() -> None:
    record = _good()
    del record["reference_trim"]
    assert reference_trim_problem(record) == "reference_trim_missing"
    record["reference_trim"] = None
    assert reference_trim_problem(record) == "reference_trim_missing"


def _tampered(edit: Any) -> dict[str, Any]:
    record = copy.deepcopy(_good())
    edit(record["reference_trim"])
    return record


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        (lambda t: t["sent"].append("extra-asset"), "reference_trim_digest_mismatch"),
        (lambda t: t["sent"].pop(), "reference_trim_digest_mismatch"),
        (lambda t: t["dropped"].pop(), "reference_trim_digest_mismatch"),
        (lambda t: t["dropped"][0].update(outcome="dropped_by_keyword_limit"), "digest"),
        (lambda t: t.update(limit=99), "reference_trim_digest_mismatch"),
        (lambda t: t.update(bundle_sha256=OTHER), "reference_trim_bundle_mismatch"),
        (lambda t: t.update(sha256="0" * 64), "reference_trim_digest_mismatch"),
        (lambda t: t.update(extra=1), "reference_trim_malformed"),
        (lambda t: t.pop("limit"), "reference_trim_malformed"),
        (lambda t: t.update(sent="asset"), "reference_trim_malformed"),
        (lambda t: t.update(sent=[1]), "reference_trim_malformed"),
        (lambda t: t.update(limit=True), "reference_trim_malformed"),
        (lambda t: t.update(limit=-1), "reference_trim_malformed"),
        (lambda t: t["dropped"][0].update(outcome="sent"), "reference_trim_malformed"),
        (lambda t: t["dropped"][0].update(outcome="made_up"), "reference_trim_malformed"),
        (lambda t: t["dropped"][0].pop("keyword_id"), "reference_trim_malformed"),
        (lambda t: t["dropped"].append("x"), "reference_trim_malformed"),
    ],
)
def test_a_tampered_trim_is_never_accepted(edit: Any, expected: str) -> None:
    problem = reference_trim_problem(_tampered(edit))
    assert problem is not None
    if expected != "digest":
        assert problem == expected
    else:
        assert problem == "reference_trim_digest_mismatch"


class RecordSwap:
    """A labelled test double: a job store that serves one job with a replaced record."""

    def __init__(self, store: Any, record: dict[str, Any]) -> None:
        self._store = store
        self._record = record

    def get_job(self, job_id: str) -> Any:
        job = self._store.get_job(job_id)
        return replace(job, record=self._record)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)


@pytest.mark.asyncio
async def test_a_job_records_the_trim_of_its_frozen_bundle(tmp_path: Path) -> None:
    settings_, stages, _ = retrieval_setup()
    service, _, store = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    retrieval = job.record["retrieval"]
    bundle = read_verified_bundle(store, job.job_id)
    assert retrieval["reference_trim"] == reference_trim_of(bundle)
    assert retrieval["reference_trim"]["bundle_sha256"] == retrieval["bundle_sha256"]
    assert reference_trim_problem(retrieval) is None
    assert len(retrieval["reference_trim"]["sent"]) == retrieval["references"]
    await service.aclose()


@pytest.mark.asyncio
async def test_the_server_refuses_a_record_whose_trim_is_not_its_bundles(tmp_path: Path) -> None:
    settings_, stages, _ = retrieval_setup()
    service, _, store = dated(tmp_path, settings_, stages)
    job = await finished(service, n=1)
    record = copy.deepcopy(job.record)
    record["retrieval"]["reference_trim"]["sent"].append("forged-asset")
    with pytest.raises(GenerationArtifactError) as caught:
        read_verified_bundle(RecordSwap(store, record), job.job_id)
    assert caught.value.code == "bundle_integrity_failed"
    # A record written before the field existed has none: it is read as before.
    legacy = copy.deepcopy(job.record)
    del legacy["retrieval"]["reference_trim"]
    read_back = read_verified_bundle(RecordSwap(store, legacy), job.job_id)
    assert read_back.sha256 == job.record["retrieval"]["bundle_sha256"]
    await service.aclose()
