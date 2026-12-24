"""R3-CONCEPT-WIRING C2: the concept retrieval service (admission, deadline, catalogue lifecycle).

Embedding, reranking and restoration are labelled doubles; the catalogue, the snapshot file and
the window scorer are real. The embedding-runtime adapter is exercised against a fake runtime.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import time
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.concept_catalog import CatalogueKey, ConceptCatalogue, IndexedAsset
from image_correction.concept_retrieval_contracts import (
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
)
from image_correction.concept_retrieval_service import (
    ConceptRetrievalService,
    EmbeddingIdentityError,
    RuntimeEmbedder,
    ServiceDigests,
    profile_digest,
    stack_settings,
)
from image_correction.config import KnowledgeConceptRetrievalSettings
from image_correction.embedding_families import EmbeddingRunIdentity, qwen3_prompt_identity
from image_correction.openai_embeddings import EmbeddingBatchResult
from tests.unit.test_concept_catalog import (
    NOW,
    asset_membership,
    catalogue_of,
    rights_payload,
    simple_records,
    wrap,
)
from tests.unit.test_concept_model_pool import FakeSharedLeases, _paths, _warm
from tests.unit.test_concept_retrieval_stack import (
    CONCEPTS,
    FOLDED,
    SCRIPTED_MENTIONS,
    CountedRestorer,
    KeywordReranker,
    Lender,
    embed,
)
from tests.unit.test_reference_retrieval import retrieval_settings

SHA = "d" * 64
DIGESTS = ServiceDigests(SHA, SHA, SHA)


def block(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "windows": {
            "max_windows": 256,
        },
        "channels": {
            "per_channel_limit": 50,
            "rrf_k": 60,
            "dense_weight": 1.0,
            "lexical_weight": 0.5,
        },
        "pool": {
            "fused_pool_size": 2,
            "whole_prompt_pool_size": 2,
            "restored_pool_size": 0,
            "restored_prompt_scoring": "original_only",
        },
        "sent_concepts": 4,
        "model_pool_profile": "configs/services/concept-models.dev-8gb.example.yaml",
        "catalogue_directory": ".cache/concept-catalogue",
        "max_prompt_characters": 400,
        "retrieval_seconds": 5.0,
        "catalogue_build_seconds": 10.0,
        "max_concurrent_requests": 2,
        "max_queue_requests": 1,
    }
    return {**values, **changes}


def concept_block(**changes: Any) -> KnowledgeConceptRetrievalSettings:
    return KnowledgeConceptRetrievalSettings.model_validate(block(**changes))


class ServiceEmbedder:
    """Labelled double of ``RuntimeEmbedder``: keyword vectors, a fixed identity digest."""

    def __init__(self) -> None:
        self.document_calls = 0
        self.fail_identity = False

    async def identity(self) -> Any:
        if self.fail_identity:
            raise EmbeddingIdentityError("identity drifted")
        return SimpleNamespace(sha256=lambda: "e" * 64)

    async def embed_documents(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        self.document_calls += 1
        return [embed(text) for text in texts]

    async def embed_queries(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        return [embed(text) for text in texts]


class Harness:
    def __init__(self, project_tmp: Path, **changes: Any) -> None:
        self.directory = project_tmp / "catalogues"
        self.revision: str | None = "rev-1"
        self.generation = 0
        self.membership: set[IndexedAsset] | None = None
        self.records_calls = 0
        self.records_error: Exception | None = None
        self.clock = NOW
        self.records = [
            record
            for concept_id, label, _ in CONCEPTS
            for record in simple_records(
                concept_id, label, description=None, asset_id=f"asset-{concept_id}"
            )
        ]
        self.embedder = ServiceEmbedder()
        self.reranker = KeywordReranker()
        self.lender = Lender(self.reranker, CountedRestorer())
        self.settings = concept_block(**changes)
        self.service = ConceptRetrievalService(
            settings=self.settings,
            retrieval=retrieval_settings(project_tmp, **FOLDED),
            catalogue_directory=self.directory,
            catalogue_key=self._key,
            load_catalogue=self._catalogue,
            embedder=self.embedder,  # type: ignore[arg-type]
            models=self.lender,
            digests=DIGESTS,
            stack=stack_settings(
                self.settings, reranker_timeout_seconds=5.0, restorer_timeout_seconds=5.0
            ),
            max_document_characters=10_000,
            now=lambda: self.clock,
        )

    def grant_until(self, expires_at: datetime | None) -> None:
        """Replace the shared rights policy of every asset by one that ends at ``expires_at``."""

        kept = [record for record in self.records if record.record_id != "rights-1"]
        self.records = [*kept, wrap(rights_payload(expires_at=expires_at), "rights-renewed")]

    async def _load(self) -> list[Any]:
        self.records_calls += 1
        if self.records_error is not None:
            raise self.records_error
        return self.records

    async def _key(self) -> CatalogueKey | None:
        if isinstance(self.revision, Exception):
            raise self.revision
        return None if self.revision is None else (self.revision, self.generation)

    async def _catalogue(self, _key: CatalogueKey) -> ConceptCatalogue:
        return catalogue_of(
            await self._load(), evaluated_at=self.clock, indexed_assets=self.membership
        )

    async def settle(self) -> None:
        """Wait for the running build to end, whatever its outcome (a failed build is data)."""

        build = self.service._build
        if build is not None:
            await asyncio.wait({build})

    async def ready(self) -> None:
        await self.service.start()
        await self.settle()

    def files(self) -> list[str]:
        return sorted(path.name for path in self.directory.glob("*.sqlite"))


def request(text: str = "a bowl of pho and rice", job: str = "job-1") -> ConceptRetrievalRequest:
    return ConceptRetrievalRequest(
        contract_version="concept-retrieval-v3",
        job_id=job,
        text=text,
        model_quotes=SCRIPTED_MENTIONS.get(text),
    )


def run_with(project_tmp: Path, body: Any, **changes: Any) -> Any:
    harness = Harness(project_tmp, **changes)

    async def main() -> Any:
        # Test-only bounds: a lifecycle regression fails with ``TimeoutError`` instead of hanging.
        try:
            return await asyncio.wait_for(body(harness), 30.0)
        finally:
            await asyncio.wait_for(harness.service.close(), 10.0)

    return asyncio.run(main())


def test_a_ready_service_answers_with_the_catalogue_identity_and_evidence(
    project_tmp: Path,
) -> None:
    async def body(harness: Harness) -> ConceptRetrievalResponse:
        await harness.ready()
        return await harness.service.retrieve(request())

    answer = run_with(project_tmp, body)
    assert answer.status == "ok" and answer.failure is None
    assert answer.job_id == "job-1" and answer.request_sha256 == request().sha256()
    assert answer.identity is not None
    assert answer.identity.snapshot_id == "rev-1"
    assert answer.identity.embedder_identity_sha256 == "e" * 64
    assert answer.identity.reranker_identity_sha256 == SHA
    by_id = {item.concept_id: item for item in answer.concepts}
    assert by_id["pho"].asset_ids == ("asset-pho",)
    assert by_id["pho"].name == "Pho" and by_id["pho"].origin == "plain"
    assert by_id["pho"].mention_spans
    assert answer.seconds >= 0.0


def test_every_response_entry_is_built_from_the_catalogue_entry_of_its_own_id(
    project_tmp: Path,
) -> None:
    """The id-to-label authority: the client holds no catalogue, so the service pins the pairing."""

    async def body(harness: Harness) -> Any:
        await harness.ready()
        sent = await harness.service.retrieve(request("a bowl of pho and rice and onion"))
        return sent, harness.service._active.catalogue.by_id  # type: ignore[union-attr]

    answer, by_id = run_with(project_tmp, body)
    assert len(answer.concepts) >= 2
    for item in answer.concepts:
        known = by_id[item.concept_id]
        assert (item.name, item.description, item.asset_ids) == (
            known.name,
            known.description,
            known.asset_ids,
        )
    assert len({item.name for item in answer.concepts}) == len(answer.concepts)


def test_a_request_before_the_first_build_finishes_is_unusable_never_stale(
    project_tmp: Path,
) -> None:
    async def body(harness: Harness) -> Any:
        harness.revision = None
        await harness.service.start()
        none_yet = await harness.service.retrieve(request())
        harness.revision = "rev-1"
        first = await harness.service.retrieve(request())
        build = harness.service._build
        assert build is not None
        await build
        return none_yet, first, await harness.service.retrieve(request())

    none_yet, first, later = run_with(project_tmp, body)
    assert (none_yet.status, none_yet.failure) == ("failed", "catalogue_unusable")
    assert (first.status, first.failure) == ("failed", "catalogue_unusable")
    assert later.status == "ok"


def test_a_new_index_revision_makes_the_old_catalogue_unusable_at_once(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        before = await harness.service.retrieve(request())
        old_files = harness.files()
        harness.revision = "rev-2"
        stale = await harness.service.retrieve(request())
        build = harness.service._build
        assert build is not None
        await build
        after = await harness.service.retrieve(request())
        return before, stale, after, old_files, harness.files()

    before, stale, after, old_files, new_files = run_with(project_tmp, body)
    assert before.status == "ok" and before.identity.snapshot_id == "rev-1"
    assert (stale.status, stale.failure) == ("failed", "catalogue_unusable")
    assert after.status == "ok" and after.identity.snapshot_id == "rev-2"
    assert len(old_files) == 1 and len(new_files) == 1 and old_files != new_files


def test_store_commit_invalidates_merged_catalogue_without_new_index(project_tmp: Path) -> None:
    async def body(harness: Harness) -> None:
        harness.membership = asset_membership(harness.records)
        await harness.ready()
        before = await harness.service.retrieve(request())
        assert any(concept.concept_id == "pho" for concept in before.concepts)
        harness.records = [record for record in harness.records if record.record_id != "asset-pho"]
        harness.generation += 1
        stale = await harness.service.retrieve(request())
        assert stale.failure == "catalogue_unusable"
        await harness.settle()
        after = await harness.service.retrieve(request())
        assert after.status == "ok"
        assert all("asset-pho" not in concept.asset_ids for concept in after.concepts)
        assert after.identity is not None and before.identity is not None
        assert after.identity.snapshot_id == before.identity.snapshot_id

    run_with(project_tmp, body)


def test_a_rights_grant_that_lapses_makes_the_catalogue_unusable_until_it_is_rebuilt(
    project_tmp: Path,
) -> None:
    async def body(harness: Harness) -> Any:
        expiry = NOW + timedelta(hours=1)
        harness.grant_until(expiry)
        await harness.ready()
        live = await harness.service.retrieve(request())
        harness.clock = expiry - timedelta(seconds=1)
        still_live = await harness.service.retrieve(request())
        harness.clock = expiry
        lapsed = await harness.service.retrieve(request())
        await harness.settle()
        # The rebuild finds nothing retrievable at the new time; the old catalogue stays unserved.
        after_failed_rebuild = await harness.service.retrieve(request())
        await harness.settle()
        harness.grant_until(NOW + timedelta(hours=5))
        renewed_first = await harness.service.retrieve(request())
        await harness.settle()
        renewed = await harness.service.retrieve(request())
        return live, still_live, lapsed, after_failed_rebuild, renewed_first, renewed

    live, still_live, lapsed, failed_rebuild, renewed_first, renewed = run_with(project_tmp, body)
    assert live.status == "ok" and still_live.status == "ok"
    assert lapsed.failure == "catalogue_unusable"
    assert failed_rebuild.failure == "catalogue_unusable"
    assert renewed_first.failure == "catalogue_unusable"
    assert renewed.status == "ok"


def test_a_failed_build_keeps_answering_unusable_and_retries_on_the_next_request(
    project_tmp: Path,
) -> None:
    async def body(harness: Harness) -> Any:
        harness.records_error = RuntimeError("store busy")
        await harness.ready()
        failing = await harness.service.retrieve(request())
        await harness.settle()
        harness.records_error = None
        retry = await harness.service.retrieve(request())
        await harness.settle()
        return failing, retry, await harness.service.retrieve(request())

    failing, retry, working = run_with(project_tmp, body)
    assert failing.failure == "catalogue_unusable"
    assert retry.failure == "catalogue_unusable"
    assert working.status == "ok"


def test_the_build_is_single_flight(project_tmp: Path) -> None:
    async def body(harness: Harness) -> int:
        harness.revision = "rev-1"
        await harness.service.start()
        answers = await asyncio.gather(*(harness.service.retrieve(request()) for _ in range(2)))
        assert {item.failure for item in answers} == {"catalogue_unusable"}
        await harness.service._build  # type: ignore[misc]
        return harness.records_calls

    assert run_with(project_tmp, body) == 1


@pytest.mark.parametrize("fault", ["identity", "document_bound", "revision_error"])
def test_a_catalogue_that_cannot_be_trusted_is_never_served(project_tmp: Path, fault: str) -> None:
    async def body(harness: Harness) -> Any:
        if fault == "identity":
            harness.embedder.fail_identity = True
        elif fault == "revision_error":
            harness.revision = RuntimeError("index unreadable")  # type: ignore[assignment]
        else:
            harness.service._max_document = 3
        with contextlib.suppress(RuntimeError):
            await harness.service.start()
        await harness.settle()
        return await harness.service.retrieve(request())

    answer = run_with(project_tmp, body)
    assert (answer.status, answer.failure) == ("failed", "catalogue_unusable")


def test_a_prompt_over_the_profile_bound_is_refused_before_any_work(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        return await harness.service.retrieve(request("x" * 401))

    answer = run_with(project_tmp, body)
    assert (answer.status, answer.failure) == ("failed", "prompt_too_long")


def test_an_unmentioned_prompt_is_a_closed_no_mentions_answer(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        return await harness.service.retrieve(request("..."))

    answer = run_with(project_tmp, body)
    assert (answer.status, answer.failure) == ("failed", "no_mentions")
    assert answer.identity is None and answer.concepts == ()


@pytest.mark.parametrize(
    ("trouble", "code"),
    [("embedder", "embedder_failed"), ("reranker", "reranker_failed")],
)
def test_a_model_failure_is_a_closed_code_and_releases_the_pool(
    project_tmp: Path, trouble: str, code: str
) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        if trouble == "reranker":
            harness.reranker.fail = True
        else:

            async def broken(texts: Sequence[str]) -> list[tuple[float, ...]]:
                raise RuntimeError("down")

            harness.embedder.embed_queries = broken  # type: ignore[method-assign]
        answer = await harness.service.retrieve(request())
        return answer, list(harness.lender.events)

    answer, events = run_with(project_tmp, body)
    assert (answer.status, answer.failure) == ("failed", code)
    assert events.count("reranker:enter") == events.count("reranker:exit")


def test_the_deadline_stops_a_slow_stage_and_releases_the_pool(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        started = asyncio.Event()

        async def slow(query: str, documents: Sequence[str], *, instruction: Any = None) -> Any:
            started.set()
            await asyncio.sleep(30)

        harness.reranker.score = slow  # type: ignore[method-assign]
        answer = await harness.service.retrieve(request())
        return answer, started.is_set(), list(harness.lender.events)

    answer, started, events = run_with(project_tmp, body, retrieval_seconds=0.3)
    assert started
    assert (answer.status, answer.failure) == ("failed", "retrieval_timeout")
    assert events.count("reranker:enter") == events.count("reranker:exit") == 1


def test_admission_is_bounded_and_waiting_requests_run_when_a_slot_frees(
    project_tmp: Path,
) -> None:
    async def body(harness: Harness) -> Any:
        await harness.ready()
        gate = asyncio.Event()
        entered = asyncio.Event()
        original = harness.reranker.score

        async def gated(query: str, documents: Sequence[str], *, instruction: Any = None) -> Any:
            entered.set()
            await gate.wait()
            return await original(query, documents, instruction=instruction)

        harness.reranker.score = gated  # type: ignore[method-assign]
        first = asyncio.create_task(harness.service.retrieve(request(job="job-a")))
        await entered.wait()
        second = asyncio.create_task(harness.service.retrieve(request(job="job-b")))
        await asyncio.sleep(0.05)
        third = await harness.service.retrieve(request(job="job-c"))  # queue full: refused at once
        gate.set()
        return third, await first, await second

    third, first, second = run_with(
        project_tmp, body, max_concurrent_requests=1, max_queue_requests=1
    )
    assert (third.status, third.failure) == ("failed", "retrieval_busy")
    assert first.status == "ok" and second.status == "ok"
    assert (first.job_id, second.job_id) == ("job-a", "job-b")


def test_the_wait_for_a_slot_counts_inside_the_retrieval_deadline(project_tmp: Path) -> None:
    """R3-CONCEPT-BUDGET C1: queue wait plus the answer is bounded by ``retrieval_seconds``."""

    async def body(harness: Harness) -> Any:
        await harness.ready()
        calls = 0
        original = harness.reranker.score

        async def staged(query: str, documents: Sequence[str], *, instruction: Any = None) -> Any:
            nonlocal calls
            calls += 1
            # The first request holds the slot until its own deadline (0.4 s); the second then
            # needs 0.35 s but has only about 0.25 s of its own deadline left.
            await asyncio.sleep(30 if calls == 1 else 0.35)
            return await original(query, documents, instruction=instruction)

        harness.reranker.score = staged  # type: ignore[method-assign]
        first = asyncio.create_task(harness.service.retrieve(request(job="job-a")))
        await asyncio.sleep(0.25)
        started = time.monotonic()
        second = await harness.service.retrieve(request(job="job-b"))
        elapsed = time.monotonic() - started
        counters = (harness.service._waiting, harness.service._running)
        return await first, second, elapsed, counters, calls

    first, second, elapsed, counters, calls = run_with(
        project_tmp, body, max_concurrent_requests=1, max_queue_requests=1, retrieval_seconds=0.4
    )
    assert (first.status, first.failure) == ("failed", "retrieval_timeout")
    assert (second.status, second.failure) == ("failed", "retrieval_timeout")
    assert calls == 2  # the second did reach the stack, then ran out of its own deadline
    assert elapsed < 0.55  # about 0.4 in all, not 0.15 of waiting plus a fresh 0.4
    assert counters == (0, 0)


def test_cancelling_a_queued_retrieval_frees_its_place_and_leaks_nothing(
    project_tmp: Path,
) -> None:
    errors: list[str] = []

    async def body(harness: Harness) -> Any:
        asyncio.get_running_loop().set_exception_handler(
            lambda _loop, context: errors.append(context["message"])
        )
        await harness.ready()
        gate = asyncio.Event()
        entered = asyncio.Event()
        original = harness.reranker.score

        async def gated(query: str, documents: Sequence[str], *, instruction: Any = None) -> Any:
            entered.set()
            await gate.wait()
            return await original(query, documents, instruction=instruction)

        harness.reranker.score = gated  # type: ignore[method-assign]
        first = asyncio.create_task(harness.service.retrieve(request(job="job-a")))
        await entered.wait()
        queued = asyncio.create_task(harness.service.retrieve(request(job="job-b")))
        await asyncio.sleep(0.05)
        waiting_before = harness.service._waiting
        queued.cancel()
        try:
            await queued
            outcome = "returned"
        except asyncio.CancelledError:
            outcome = "cancelled"
        waiting_after = harness.service._waiting
        gate.set()
        answered = await first
        later = await harness.service.retrieve(request(job="job-c"))
        gc.collect()
        pending = len(asyncio.all_tasks()) - 1
        return outcome, waiting_before, waiting_after, answered.status, later.status, pending

    result = run_with(project_tmp, body, max_concurrent_requests=1, max_queue_requests=1)
    assert result == ("cancelled", 1, 0, "ok", "ok", 0)
    assert errors == []


def test_a_cold_warm_pool_fails_the_first_request_closed_and_serves_the_next(
    project_tmp: Path,
) -> None:
    """R3-CONCEPT-BUDGET (b): the deadline no longer aborts the load, so the pool warms."""

    from image_correction.concept_model_pool import ConceptModelPool
    from image_correction.concept_pool_loaders import BoundedBackend, PoolModelLender

    log: list[str] = []
    release = asyncio.Event()
    loads: list[str] = []

    class Closable:
        async def aclose(self) -> None:
            log.append("close")

    async def body(harness: Harness) -> Any:
        reranker = harness.reranker

        class Wrapped:
            async def score(self, *args: Any, **kwargs: Any) -> Any:
                return await reranker.score(*args, **kwargs)

            async def aclose(self) -> None:
                return None

        async def load_wrapped() -> BoundedBackend:
            loads.append("reranker")
            await release.wait()
            return BoundedBackend(Wrapped(), 1.0)

        async def load_restorer() -> BoundedBackend:
            return BoundedBackend(Closable(), 1.0)

        pool = ConceptModelPool(
            _warm(900.0, 0.05),
            _paths(project_tmp),
            {"restorer": load_restorer, "reranker": load_wrapped, "embedder": load_restorer},
            shared_leases=FakeSharedLeases(log),
        )
        harness.service._models = PoolModelLender(pool)
        await harness.ready()
        first = await harness.service.retrieve(request(job="job-a"))
        release.set()
        # Wait for the pool-owned load to finish instead of a fixed sleep (a loaded CI runner
        # needs more than 0.1 s); the bound only keeps a broken load from hanging the test.
        async with asyncio.timeout(30.0):
            while (await pool.snapshot())["reranker"] != "running":
                await asyncio.sleep(0.01)
        second = await harness.service.retrieve(request(job="job-b"))
        return first, second, list(loads)

    first, second, seen = run_with(project_tmp, body, retrieval_seconds=0.3)
    assert (first.status, first.failure) == ("failed", "retrieval_timeout")
    assert second.status == "ok" and second.concepts
    assert seen == ["reranker"]  # one load, started by the first request, used by the second


def test_two_admitted_requests_overlap_instead_of_running_one_by_one(project_tmp: Path) -> None:
    async def body(harness: Harness) -> bool:
        await harness.ready()
        both_inside = asyncio.Event()
        inside = 0
        original = harness.reranker.score

        async def overlapping(
            query: str, documents: Sequence[str], *, instruction: Any = None
        ) -> Any:
            nonlocal inside
            inside += 1
            if inside == 2:
                both_inside.set()
            await asyncio.wait_for(both_inside.wait(), timeout=3.0)
            return await original(query, documents, instruction=instruction)

        harness.reranker.score = overlapping  # type: ignore[method-assign]
        answers = await asyncio.gather(
            harness.service.retrieve(request(job="job-a")),
            harness.service.retrieve(request(job="job-b")),
        )
        return all(item.status == "ok" for item in answers) and both_inside.is_set()

    assert run_with(project_tmp, body, max_concurrent_requests=2, max_queue_requests=0)


def test_close_stops_the_build_removes_the_file_closes_the_pool_and_refuses_new_work(
    project_tmp: Path,
) -> None:
    closed: list[int] = []

    async def aclose() -> None:
        closed.append(1)

    async def body(harness: Harness) -> Any:
        harness.lender.aclose = aclose  # type: ignore[attr-defined]
        await harness.ready()
        assert len(harness.files()) == 1
        await harness.service.close()
        after = await harness.service.retrieve(request())
        return after, harness.files()

    after, files = run_with(project_tmp, body)
    assert files == []
    assert closed == [1, 1]  # the harness closes once more; both calls reach the pool
    assert (after.status, after.failure) == ("failed", "internal_error")


def test_close_cancels_a_build_that_is_still_running(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        started = asyncio.Event()

        async def hang() -> list[Any]:
            started.set()
            await asyncio.sleep(30)
            return []

        harness._load = hang  # type: ignore[method-assign]
        await harness.service.start()
        await started.wait()
        await harness.service.close()
        build = harness.service._build
        return build is not None and build.cancelled(), harness.files()

    cancelled, files = run_with(project_tmp, body)
    assert cancelled and files == []


def test_start_removes_the_catalogue_files_a_dead_process_left(project_tmp: Path) -> None:
    async def body(harness: Harness) -> list[str]:
        harness.directory.mkdir(parents=True)
        (harness.directory / "concept-catalogue-old-1.sqlite").write_bytes(b"stale")
        harness.revision = None
        await harness.service.start()
        return harness.files()

    assert run_with(project_tmp, body) == []


def test_the_build_is_bounded_by_the_profile_deadline(project_tmp: Path) -> None:
    async def body(harness: Harness) -> Any:
        async def hang() -> list[Any]:
            await asyncio.sleep(30)
            return []

        harness._load = hang  # type: ignore[method-assign]
        await harness.service.start()
        build = harness.service._build
        assert build is not None
        await asyncio.wait({build}, timeout=3.0)
        return build.done(), await harness.service.retrieve(request())

    done, answer = run_with(project_tmp, body, catalogue_build_seconds=0.2)
    assert done
    assert answer.failure == "catalogue_unusable"


def test_the_profile_block_converts_to_the_stack_settings_field_by_field() -> None:
    changed = concept_block(
        sent_concepts=3,
        windows={"max_windows": 3},
        channels={**block()["channels"], "rrf_k": 61, "dense_weight": 2.0, "lexical_weight": 0.25},
        pool={
            **block()["pool"],
            "fused_pool_size": 7,
            "whole_prompt_pool_size": 4,
            "restored_pool_size": 5,
            "restored_prompt_scoring": "max_of_original_and_restored",
        },
    )
    built = stack_settings(changed, reranker_timeout_seconds=1.5, restorer_timeout_seconds=2.5)
    assert built.windows.max_windows == 3
    assert (built.rrf_k, dict(built.channel_weights)) == (61, {"dense": 2.0, "lexical": 0.25})
    assert built.fused_pool_size == 7
    assert dict(built.pool_sizes) == {"whole_only": 4, "restored_only": 5}
    assert built.restored_prompt_scoring == "max_of_original_and_restored"
    assert (
        built.sent_concepts,
        built.reranker_timeout_seconds,
        built.restorer_timeout_seconds,
    ) == (
        3,
        1.5,
        2.5,
    )
    assert built.needs_restorer


def test_the_profile_digest_binds_every_value_and_the_extra_identities() -> None:
    base = concept_block()
    digest = profile_digest(base, "pool", "a", "b")
    assert digest == profile_digest(concept_block(), "pool", "a", "b")
    assert digest != profile_digest(concept_block(sent_concepts=3), "pool", "a", "b")
    assert digest != profile_digest(base, "pool-2", "a", "b")
    assert digest != profile_digest(base, "pool", "a")


IDENTITY = EmbeddingRunIdentity.model_validate(
    qwen3_prompt_identity(
        instruction="test-owned instruction",
        dtype="float32",
        allow_tf32=False,
        max_length_tokens=512,
        dimensions=3,
    ).as_dict()
)


class FakeRuntime:
    """Labelled double of the knowledge embedding runtime (``service_info`` / ``embed_bound``)."""

    def __init__(self) -> None:
        self.batches: list[tuple[list[str], str]] = []
        self.identity: Any = IDENTITY
        self.batch_identity = IDENTITY.sha256()
        self.vectors: Any = None
        self.model = IDENTITY.model
        self.dimensions = 3

    async def service_info(self) -> Any:
        return self.identity

    async def embed_bound(self, texts: Sequence[str], *, input_kind: str) -> EmbeddingBatchResult:
        self.batches.append((list(texts), input_kind))
        vectors = (
            self.vectors
            if self.vectors is not None
            else tuple((1.0, float(index + 1), 0.5) for index, _ in enumerate(texts))
        )
        return EmbeddingBatchResult(
            model=self.model,
            dimensions=self.dimensions,
            vectors=vectors,
            response_sha256="f" * 64,
            identity_sha256=self.batch_identity,
        )


def embedder_over(runtime: Any, **changes: Any) -> RuntimeEmbedder:
    values: dict[str, Any] = {
        "family": IDENTITY.family,
        "model": IDENTITY.model,
        "dimensions": 3,
        "max_batch_inputs": 2,
        "max_total_characters": 20,
    }
    return RuntimeEmbedder(runtime, **{**values, **changes})


def test_the_runtime_embedder_chunks_by_count_and_characters_and_keeps_the_order() -> None:
    runtime = FakeRuntime()
    embedder = embedder_over(runtime)

    async def body() -> list[tuple[float, ...]]:
        await embedder.identity()
        return await embedder.embed_documents(["aaaa", "bbbb", "cccc", "d" * 18, "e"])

    vectors = asyncio.run(body())
    assert [batch for batch, _ in runtime.batches] == [["aaaa", "bbbb"], ["cccc"], ["d" * 18, "e"]]
    assert {kind for _, kind in runtime.batches} == {"document"}
    assert len(vectors) == 5


def test_document_batches_are_the_batches_the_runtime_receives_one_by_one() -> None:
    # The pool's build embeds batch by batch: it must send exactly what one whole call sends.
    texts = ["aaaa", "bbbb", "cccc", "d" * 18, "e"]
    whole, stepped = FakeRuntime(), FakeRuntime()

    async def body() -> None:
        embedder = embedder_over(whole)
        await embedder.identity()
        await embedder.embed_documents(texts)
        embedder = embedder_over(stepped)
        await embedder.identity()
        for batch in embedder.document_batches(texts):
            await embedder.embed_documents(batch)

    asyncio.run(body())
    assert stepped.batches == whole.batches
    assert embedder_over(whole).document_batches([]) == []


def test_the_runtime_embedder_uses_the_query_role_for_prompts() -> None:
    runtime = FakeRuntime()
    embedder = embedder_over(runtime)

    async def body() -> None:
        await embedder.identity()
        await embedder.embed_queries(["q"])

    asyncio.run(body())
    assert runtime.batches == [(["q"], "query")]


@pytest.mark.parametrize(
    "case",
    [
        "untyped_identity",
        "other_family",
        "other_dimensions",
        "no_identity_yet",
        "other_batch_identity",
        "other_model",
        "short_batch",
        "nan_vector",
        "zero_vector",
        "wrong_width",
    ],
)
def test_the_runtime_embedder_refuses_anything_but_the_identity_it_established(case: str) -> None:
    runtime = FakeRuntime()
    changes: dict[str, Any] = {}
    if case == "untyped_identity":
        runtime.identity = {"family": "x"}
    elif case == "other_family":
        changes["family"] = "embeddinggemma2"
    elif case == "other_dimensions":
        changes["dimensions"] = 4
    elif case == "other_batch_identity":
        runtime.batch_identity = "0" * 64
    elif case == "other_model":
        runtime.model = "other/model"
    elif case == "short_batch":
        runtime.vectors = ((1.0, 2.0, 3.0),)
    elif case == "nan_vector":
        runtime.vectors = ((float("nan"), 1.0, 1.0), (1.0, 1.0, 1.0))
    elif case == "zero_vector":
        runtime.vectors = ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
    elif case == "wrong_width":
        runtime.vectors = ((1.0, 1.0), (1.0, 1.0))
    embedder = embedder_over(runtime, **changes)

    async def body() -> None:
        if case != "no_identity_yet":
            await embedder.identity()
        await embedder.embed_documents(["aa", "bb"])

    with pytest.raises(EmbeddingIdentityError):
        asyncio.run(body())


def test_a_runtime_without_service_info_or_embed_bound_is_refused() -> None:
    async def body(runtime: Any) -> None:
        embedder = embedder_over(runtime)
        await embedder.identity()

    with pytest.raises(EmbeddingIdentityError):
        asyncio.run(body(SimpleNamespace()))

    class InfoOnly:
        async def service_info(self) -> Any:
            return IDENTITY

    async def embed_with(runtime: Any) -> None:
        embedder = embedder_over(runtime)
        await embedder.identity()
        await embedder.embed_documents(["a"])

    with pytest.raises(EmbeddingIdentityError):
        asyncio.run(embed_with(InfoOnly()))
