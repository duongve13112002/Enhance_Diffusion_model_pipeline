"""R3-ROUTE-A W1: the concept-pool service (scoring, restoration, catalogue, admission, binding).

The embedder, the restorer and its lender are labelled doubles with fixed three-axis vectors; the
catalogue, the scorer, the contracts and the binding registry are real.
"""

from __future__ import annotations

import asyncio
import gc
import time
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.concept_catalog import CatalogueKey, ConceptCatalogue, IndexedAsset
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.concept_pool_contracts import (
    ConceptPoolRequest,
    ConceptPoolResponse,
    pool_sha256,
    query_sha256,
)
from image_correction.concept_pool_service import (
    ConceptPoolService,
    PoolDigests,
    pool_profile_digest,
)
from image_correction.config import KnowledgeConceptPoolSettings
from image_correction.knowledge_contracts import (
    KnowledgeLifecycleState,
    ReviewDecision,
    ReviewState,
)
from tests.unit.test_concept_catalog import (
    NOW,
    asset_membership,
    catalogue_of,
    concept_payload,
    rights_payload,
    simple_records,
    wrap,
)

PRINCIPAL = "principal-a"
DIGESTS = PoolDigests(restorer_identity_sha256="a" * 64, profile_sha256="b" * 64)
PLAIN_DIGESTS = PoolDigests(restorer_identity_sha256=None, profile_sha256="b" * 64)


def vector(text: str) -> tuple[float, ...]:
    """Three axes: the pho label, the beef description, the grilled-pork concept; else away."""

    lowered = unicodedata.normalize("NFC", text).lower()
    if "beef noodle" in lowered:
        return (0.0, 1.0, 0.0)
    if "phở bò" in lowered:
        return (1.0, 0.0, 0.0)
    if "bún chả" in lowered or "grilled pork" in lowered:
        return (0.0, 0.0, 1.0)
    return (-1.0, -1.0, -1.0)


class Embedder:
    """Labelled double of ``RuntimeEmbedder``."""

    def __init__(self) -> None:
        self.document_calls: list[tuple[str, ...]] = []
        self.query_calls: list[tuple[str, ...]] = []
        self.fail_queries = False
        self.delay = 0.0
        self.gate: asyncio.Event | None = None
        self.entered = asyncio.Event()
        # Document side: texts per batch (None: one batch), the digest the next identity reports,
        # and a hook that runs in each document call (it may raise, wait or change the harness).
        self.batch_size: int | None = None
        self.digest = "e" * 64
        self.on_documents: Callable[[int], Awaitable[None]] | None = None

    async def identity(self) -> Any:
        digest = self.digest
        return SimpleNamespace(sha256=lambda: digest)

    def document_batches(self, texts: Sequence[str]) -> list[list[str]]:
        size = self.batch_size or len(texts) or 1
        return [list(texts[start : start + size]) for start in range(0, len(texts), size)]

    async def embed_documents(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        self.document_calls.append(tuple(texts))
        if self.on_documents is not None:
            await self.on_documents(len(self.document_calls))
        return [vector(text) for text in texts]

    async def embed_queries(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        self.query_calls.append(tuple(texts))
        self.entered.set()
        if self.fail_queries:
            raise RuntimeError("embedder down")
        if self.gate is not None:
            await self.gate.wait()
        if self.delay:
            await asyncio.sleep(self.delay)
        return [vector(text) for text in texts]


class Restorer:
    """Labelled double of the diacritics restorer backend."""

    def __init__(self, mapping: dict[str, str], status: str = "restored") -> None:
        self.mapping = mapping
        self.status = status
        self.calls: list[str] = []
        self.fail = False

    async def restore(self, texts: Sequence[str]) -> list[Any]:
        self.calls.extend(texts)
        if self.fail:
            raise RuntimeError("restorer down")
        return [
            SimpleNamespace(status=self.status, text=self.mapping.get(text, text)) for text in texts
        ]


class Lender:
    def __init__(self, restorer: Restorer) -> None:
        self.backend = restorer
        self.events: list[str] = []

    @asynccontextmanager
    async def restorer(self) -> AsyncIterator[Any]:
        self.events.append("enter")
        try:
            yield self.backend
        finally:
            self.events.append("exit")


def block(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "k": 1,
        "t": 0.35,
        "restoration": True,
        "restored_prompt_scoring": "max_of_original_and_restored",
        "description_max_characters": 300,
        "model_pool_profile": "configs/services/concept-models.dev-8gb.example.yaml",
        "max_prompt_characters": 400,
        "pool_seconds": 5.0,
        "catalogue_build_seconds": 10.0,
        "catalogue_build_retries": 2,
        "catalogue_build_retry_delay_seconds": 30.0,
        "max_concurrent_requests": 2,
        "max_queue_requests": 1,
        "binding_ttl_seconds": 60.0,
        "binding_max_entries": 16,
        "restorer_priming_timeout_seconds": None,
    }
    if changes.get("restoration") is False:
        values.pop("restored_prompt_scoring")
    return {**values, **changes}


class Harness:
    def __init__(self, project_tmp: Path, **changes: Any) -> None:
        self.revision: str | None = "rev-1"
        self.generation = 0
        self.membership: set[IndexedAsset] | None = None
        self.clock: datetime = NOW
        self.records: list[Any] = [
            *simple_records(
                "pho-bo",
                "Phở bò",
                description="Beef noodle soup. Served hot.",
                asset_id="asset-pho",
            ),
            *simple_records("bun-cha", "Bún chả", description="Grilled pork", asset_id="asset-bun"),
        ]
        self.records_calls = 0
        # Labelled clock double of the retry delay: a wait is recorded and moves the clock at once.
        self.sleeps: list[float] = []
        self.skipped = 0.0
        self.hold_sleep: asyncio.Event | None = None
        self.embedder = Embedder()
        self.restorer = Restorer({"pho bo": "phở bò"})
        self.lender = Lender(self.restorer)
        self.settings = KnowledgeConceptPoolSettings.model_validate(block(**changes))
        self.bindings = PoolBindingRegistry(
            max_entries=self.settings.binding_max_entries,
            ttl_seconds=self.settings.binding_ttl_seconds,
        )
        restoring = self.settings.restoration
        self.service = ConceptPoolService(
            settings=self.settings,
            catalogue_key=self._key,
            load_catalogue=self._catalogue,
            embedder=self.embedder,
            models=self.lender if restoring else None,
            digests=DIGESTS if restoring else PLAIN_DIGESTS,
            bindings=self.bindings,
            restorer_timeout_seconds=5.0 if restoring else None,
            monotonic=lambda: time.monotonic() + self.skipped,
            now=lambda: self.clock,
            sleep=self._sleep,
        )

    async def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.skipped += seconds
        if self.hold_sleep is not None:
            await self.hold_sleep.wait()
        await asyncio.sleep(0)

    async def _load(self) -> list[Any]:
        self.records_calls += 1
        return self.records

    async def _key(self) -> CatalogueKey | None:
        return None if self.revision is None else (self.revision, self.generation)

    async def _catalogue(self, _key: CatalogueKey) -> ConceptCatalogue:
        return catalogue_of(
            await self._load(), evaluated_at=self.clock, indexed_assets=self.membership
        )

    async def settle(self) -> None:
        build = self.service._build
        if build is not None:
            await asyncio.wait({build})

    async def ready(self) -> None:
        await self.service.start()
        await self.settle()

    async def pool(self, text: str, job: str = "job-1") -> ConceptPoolResponse:
        request = ConceptPoolRequest(contract_version="concept-pool-v1", job_id=job, text=text)
        return await self.service.pool(request, PRINCIPAL)


@asynccontextmanager
async def harness(project_tmp: Path, **changes: Any) -> AsyncIterator[Harness]:
    item = Harness(project_tmp, **changes)
    try:
        await item.ready()
        yield item
    finally:
        await asyncio.wait_for(item.service.close(), 10.0)


async def test_the_pool_takes_the_best_cosine_over_the_label_and_the_description_vector(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool("beef noodle soup")
    assert answer.status == "ok" and answer.failure is None
    (item,) = answer.pool
    assert (item.concept_id, item.rank, item.name) == ("pho-bo", 1, "Phở bò")
    # The second vector scored (the label vector alone is orthogonal to this query).
    assert item.score == pytest.approx(1.0)
    assert item.description == "Beef noodle soup."
    assert item.asset_ids == ("asset-pho",)
    assert answer.settings is not None and answer.settings.k == 1 and answer.settings.t == 0.35


async def test_the_catalogue_embeds_each_unique_vector_text_once_as_a_document(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        for _ in range(3):
            await env.pool("beef noodle soup")
        calls = list(env.embedder.document_calls)
        loads = env.records_calls
    assert loads == 1 and len(calls) == 1
    assert sorted(calls[0]) == sorted(
        {
            "Phở bò",
            "Phở bò\nDescription: Beef noodle soup.",
            "Bún chả",
            "Bún chả\nDescription: Grilled pork",
        }
    )


async def embedded_texts(project_tmp: Path, records: list[Any], **changes: Any) -> set[str]:
    item = Harness(project_tmp, **changes)
    item.records = records
    try:
        await item.ready()
        (calls,) = item.embedder.document_calls
    finally:
        await item.service.close()
    return set(calls)


def single_concept(
    label: str, description: str | None, aliases: dict[str, str] | None = None
) -> list[Any]:
    return [
        wrap(concept_payload("c-one", label, description=description, aliases=aliases), "c-v1"),
        *simple_records("c-one", label, asset_id="asset-one")[1:],
    ]


async def test_alias_and_description_embed_exactly_the_label_and_the_first_description_sentence(
    project_tmp: Path,
) -> None:
    # The PM ruling: the structured description is the source, an alias line never removes it.
    records = single_concept("Basenji", "A barkless dog. It yodels.", {"en": "Congo dog"})
    texts = await embedded_texts(project_tmp, records)
    assert texts == {"Basenji", "Basenji\nDescription: A barkless dog."}


def test_the_store_refuses_a_non_nfc_description_before_the_service_cleaning() -> None:
    # The NFC cleaning of the vector texts (scorer tests) can only see NFC from this store; it
    # keeps the service equal to the projection if that store rule ever loosens.
    with pytest.raises(ValueError, match="NFC"):
        single_concept("Phở bò", unicodedata.normalize("NFD", "Món phở bò nổi tiếng."))


@pytest.mark.parametrize("description", ["Phở bò", "PHỞ BÒ", "phở bò"])
async def test_a_description_equal_to_the_label_gives_one_vector(
    project_tmp: Path, description: str
) -> None:
    texts = await embedded_texts(project_tmp, single_concept("Phở bò", description))
    assert texts == {"Phở bò"}


async def test_a_description_that_only_starts_with_the_label_still_gives_two_vectors(
    project_tmp: Path,
) -> None:
    texts = await embedded_texts(project_tmp, single_concept("Phở bò", "Phở bò nóng."))
    assert texts == {"Phở bò", "Phở bò\nDescription: Phở bò nóng."}


async def test_the_pool_is_the_top_k_at_or_above_t_and_k_is_a_profile_value(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, k=2, t=-1.0) as env:
        wide = await env.pool("beef noodle soup")
    assert [item.concept_id for item in wide.pool] == ["pho-bo", "bun-cha"]
    assert [item.rank for item in wide.pool] == [1, 2]
    assert [item.score for item in wide.pool] == pytest.approx([1.0, 0.0])
    async with harness(project_tmp, k=1, t=-1.0) as env:
        narrow = await env.pool("beef noodle soup")
    assert len(narrow.pool) == 1


async def test_a_score_below_t_is_an_empty_ok_pool_and_records_no_binding(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool("a completely unrelated landmark")
        recorded = len(env.bindings)
    assert answer.status == "ok" and answer.pool == ()
    assert recorded == 0
    assert (
        answer.pool_sha256 is not None
        and env.bindings.lookup(PRINCIPAL, answer.pool_sha256) is None
    )


async def test_an_ok_pool_is_recorded_for_the_asking_principal_only(project_tmp: Path) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool("beef noodle soup", job="job-7")
        assert answer.pool_sha256 is not None
        binding = env.bindings.lookup(PRINCIPAL, answer.pool_sha256)
        other = env.bindings.lookup("principal-b", answer.pool_sha256)
    assert other is None
    assert binding is not None
    assert binding.job_id == "job-7"
    assert binding.query_sha256 == query_sha256("beef noodle soup")
    assert binding.snapshot_id == "rev-1"
    assert dict(binding.concepts) == {"pho-bo": ("asset-pho",)}
    assert binding.catalogue_sha256 == answer.identity.catalogue_sha256  # type: ignore[union-attr]


async def test_pool_nfd_and_nfc_queries_are_one_result(project_tmp: Path) -> None:
    nfc = unicodedata.normalize("NFC", "Phở Bò")
    nfd = unicodedata.normalize("NFD", "Phở Bò")
    assert nfc != nfd
    async with harness(project_tmp) as env:
        first = await env.pool(nfc)
        second = await env.pool(nfd)
        assert first.pool_sha256 is not None and second.pool_sha256 is not None
        bound = [
            env.bindings.lookup(PRINCIPAL, first.pool_sha256),
            env.bindings.lookup(PRINCIPAL, second.pool_sha256),
        ]
    assert first.pool and second.pool
    assert first.query_sha256 == second.query_sha256 == query_sha256("phở bò")
    assert [item.model_dump() for item in first.pool] == [item.model_dump() for item in second.pool]
    # The result digest also covers the echoed request digest of the raw text, so the two
    # results differ; the binding is keyed on the normalized query digest, which is equal.
    assert first.request_sha256 != second.request_sha256
    assert bound[0] is not None and bound[0] == bound[1]


async def test_an_unaccented_query_and_its_restoration_are_embedded_together(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool("Pho  Bo")
        events = list(env.lender.events)
        queries = list(env.embedder.query_calls)
    assert answer.restoration == "restored" and answer.restored_text == "phở bò"
    assert [item.concept_id for item in answer.pool] == ["pho-bo"]
    assert answer.settings is not None
    assert answer.settings.restored_prompt_scoring == "max_of_original_and_restored"
    assert queries == [("pho bo", "phở bò")]
    assert events == ["enter", "exit"]
    # The digest still binds the original normalized keyword, which the bundle keyword holds.
    assert answer.query_sha256 == query_sha256("pho bo")


async def test_a_wrong_restoration_preserves_original_similarity_and_binding(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, k=2) as env:
        env.restorer.mapping["phở bò"] = "bún chả"
        answer = await env.pool("Phở Bò")
        assert answer.pool_sha256 is not None
        binding = env.bindings.lookup(PRINCIPAL, answer.pool_sha256)
    assert env.embedder.query_calls == [("phở bò", "bún chả")]
    assert [(item.concept_id, item.score) for item in answer.pool] == [
        ("bun-cha", 1.0),
        ("pho-bo", 1.0),
    ]
    assert answer.query_sha256 == query_sha256("phở bò")
    assert binding is not None and binding.query_sha256 == answer.query_sha256


async def test_original_only_honours_the_override_and_still_runs_restoration(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, restored_prompt_scoring="original_only") as env:
        answer = await env.pool("pho bo")
    assert env.restorer.calls == ["pho bo"]
    assert env.embedder.query_calls == [("pho bo",)]
    assert answer.status == "ok" and answer.pool == ()
    assert answer.restored_text == "phở bò"
    assert answer.settings is not None
    assert answer.settings.restored_prompt_scoring == "original_only"


async def test_a_restorer_that_changes_nothing_leaves_the_query_unrestored(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        env.restorer.status = "unchanged"
        answer = await env.pool("pho bo")
    assert answer.restoration == "unchanged" and answer.restored_text is None
    assert answer.pool == ()
    assert env.embedder.query_calls == [("pho bo",)]


async def test_an_accented_query_reaches_the_configured_restorer_without_a_script_gate(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool("phở bò")
        events = list(env.lender.events)
        calls = list(env.restorer.calls)
    assert answer.restoration == "restored" and answer.pool
    assert calls == ["phở bò"] and events == ["enter", "exit"]
    assert env.embedder.query_calls == [("phở bò",)]


async def test_restoration_off_scores_the_normalized_text_and_runs_no_restorer(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, restoration=False, model_pool_profile=None) as env:
        answer = await env.pool("pho bo")
    assert answer.restoration == "off" and answer.restored_text is None
    assert answer.pool == () and env.restorer.calls == []
    assert env.embedder.query_calls == [("pho bo",)]
    assert answer.identity is not None and answer.identity.restorer_identity_sha256 is None


async def test_pool_restorer_failure_is_closed(project_tmp: Path) -> None:
    async with harness(project_tmp) as env:
        env.restorer.fail = True
        answer = await env.pool("pho bo")
        queries = list(env.embedder.query_calls)
        events = list(env.lender.events)
        recorded = len(env.bindings)
    assert (answer.status, answer.failure) == ("failed", "restorer_failed")
    # No silent fallback to the unaccented text under the restored name.
    assert queries == [] and recorded == 0
    assert events == ["enter", "exit"]


async def test_pool_embedder_failure_is_closed(project_tmp: Path) -> None:
    async with harness(project_tmp) as env:
        env.embedder.fail_queries = True
        answer = await env.pool("phở bò")
        recorded = len(env.bindings)
    assert (answer.status, answer.failure) == ("failed", "embedder_failed")
    assert recorded == 0


@pytest.mark.parametrize(
    ("text", "setup", "stage", "failure"),
    [
        ("phở bò", "embedder", "embedder", "embedder_failed"),
        ("pho bo", "restorer", "restorer", "restorer_failed"),
    ],
)
async def test_pool_stage_failures_are_logged_with_the_class_only(
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
    text: str,
    setup: str,
    stage: str,
    failure: str,
) -> None:
    import logging

    with caplog.at_level(logging.WARNING, logger="image_correction.concept_pool_stack"):
        async with harness(project_tmp) as env:
            if setup == "embedder":
                env.embedder.fail_queries = True
            else:
                env.restorer.fail = True
            answer = await env.pool(text)
    assert answer.failure == failure
    lines = [
        r.getMessage() for r in caplog.records if r.name == "image_correction.concept_pool_stack"
    ]
    assert len(lines) == 1 and f"stage={stage} failure={failure} exception=" in lines[0]
    assert text not in caplog.text


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("​‍", "text_unusable"),
        ("ph\u043e 斗笠", "text_unusable"),
        ("ph\u03bf 斗笠", "text_unusable"),
        ("x" * 401, "prompt_too_long"),
    ],
)
async def test_an_unusable_text_is_a_closed_code_before_any_model_work(
    project_tmp: Path, text: str, code: str
) -> None:
    async with harness(project_tmp) as env:
        answer = await env.pool(text)
        queries, events = list(env.embedder.query_calls), list(env.lender.events)
    assert (answer.status, answer.failure) == ("failed", code)
    assert queries == [] and events == []


@pytest.mark.parametrize(
    ("text", "normalized"),
    [
        ("pho 斗笠", "pho 斗笠"),
        ("ベトナムの交領衣", "ベトナムの交領衣"),
        ("越南DK1海上平台", "越南dk1海上平台"),
        ("西贡地标塔 Landmark 81", "西贡地标塔 landmark 81"),
        ("베트남 해상 시설 DK1", "베트남 해상 시설 dk1"),
    ],
)
async def test_east_asian_queries_reach_pool_retrieval(
    project_tmp: Path, text: str, normalized: str
) -> None:
    async with harness(project_tmp, restoration=False, model_pool_profile=None) as env:
        answer = await env.pool(text)
        assert answer.status == "ok"
        assert env.embedder.query_calls == [(normalized,)]


async def test_a_request_without_an_index_is_unusable_and_the_first_one_with_it_is_answered(
    project_tmp: Path,
) -> None:
    item = Harness(project_tmp)
    try:
        item.revision = None
        await item.service.start()
        none_yet = await item.pool("phở bò")
        item.revision = "rev-1"
        first = await item.pool("phở bò")
    finally:
        await item.service.close()
    assert none_yet.failure == "catalogue_unusable"
    assert first.status == "ok"


async def test_a_new_index_revision_is_answered_from_its_own_catalogue_never_the_old(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp) as env:
        before = await env.pool("phở bò")
        env.revision = "rev-2"
        after = await env.pool("phở bò")
    assert before.identity is not None and before.identity.snapshot_id == "rev-1"
    assert after.identity is not None and after.identity.snapshot_id == "rev-2"


async def test_store_commit_invalidates_pool_without_a_new_index(project_tmp: Path) -> None:
    item = Harness(project_tmp)
    item.membership = asset_membership(item.records)
    try:
        await item.ready()
        before = await item.pool("pho bo")
        assert before.pool[0].asset_ids == ("asset-pho",)
        item.records = [record for record in item.records if record.record_id != "asset-pho"]
        item.generation += 1
        after = await item.pool("pho bo")
        assert after.status == "ok"
        assert all("asset-pho" not in concept.asset_ids for concept in after.pool)
        assert after.identity is not None and before.identity is not None
        assert after.identity.snapshot_id == before.identity.snapshot_id
    finally:
        await item.service.close()


async def test_pool_catalogue_rights_lapse_is_unusable(project_tmp: Path) -> None:
    expiry = NOW + timedelta(hours=1)
    item = Harness(project_tmp)
    kept = [record for record in item.records if record.record_id != "rights-1"]
    item.records = [*kept, wrap(rights_payload(expires_at=expiry), "rights-renewed")]
    try:
        await item.ready()
        live = await item.pool("phở bò")
        item.clock = expiry - timedelta(seconds=1)
        still_live = await item.pool("phở bò")
        item.clock = expiry
        lapsed = await item.pool("phở bò")
    finally:
        await item.service.close()
    assert live.status == "ok" and still_live.status == "ok"
    assert lapsed.failure == "catalogue_unusable"


async def test_pool_catalogue_excludes_retired_unapproved_and_assetless_concepts(
    project_tmp: Path,
) -> None:
    item = Harness(project_tmp, k=8, t=-1.0)
    item.records = [
        *item.records,
        # Withdrawn, draft and asset-less concepts: none may ever be offered or bound.
        wrap(
            concept_payload("retired-one", "Retired one"),
            "retired-v1",
            lifecycle=KnowledgeLifecycleState.WITHDRAWN,
        ),
        wrap(
            concept_payload("draft-one", "Draft one"),
            "draft-v1",
            lifecycle=KnowledgeLifecycleState.DRAFT,
            review=ReviewDecision(state=ReviewState.DRAFT),
        ),
        wrap(concept_payload("lonely-one", "Lonely one"), "lonely-v1"),
    ]
    try:
        await item.ready()
        answer = await item.pool("beef noodle soup")
    finally:
        await item.service.close()
    assert {entry.concept_id for entry in answer.pool} == {"pho-bo", "bun-cha"}


async def test_the_build_is_single_flight(project_tmp: Path) -> None:
    item = Harness(project_tmp)
    ready = asyncio.Event()
    load = item._load

    async def blocked() -> list[Any]:
        await ready.wait()
        return await load()

    item._load = blocked  # type: ignore[method-assign]
    try:
        await item.service.start()
        waiting = [asyncio.create_task(item.pool("phở bò")) for _ in range(2)]
        await asyncio.sleep(0.05)
        assert not any(task.done() for task in waiting)
        ready.set()
        answers = await asyncio.gather(*waiting)
    finally:
        await item.service.close()
    assert {answer.status for answer in answers} == {"ok"}
    assert item.records_calls == 1 and len(item.embedder.document_calls) == 1


async def test_pool_admission_is_bounded_and_a_waiting_request_runs_when_a_slot_frees(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, max_concurrent_requests=1, max_queue_requests=1) as env:
        env.embedder.gate = asyncio.Event()
        first = asyncio.create_task(env.pool("phở bò", job="job-a"))
        await env.embedder.entered.wait()
        second = asyncio.create_task(env.pool("phở bò", job="job-b"))
        await asyncio.sleep(0.05)
        third = await env.pool("phở bò", job="job-c")
        env.embedder.gate.set()
        first_answer, second_answer = await first, await second
    assert (third.status, third.failure) == ("failed", "retrieval_busy")
    assert first_answer.status == "ok" and second_answer.status == "ok"
    assert (first_answer.job_id, second_answer.job_id) == ("job-a", "job-b")


async def test_pool_two_admitted_requests_overlap(project_tmp: Path) -> None:
    async with harness(project_tmp, max_concurrent_requests=2) as env:
        env.embedder.gate = asyncio.Event()
        tasks = [asyncio.create_task(env.pool("phở bò", job=f"job-{i}")) for i in range(2)]
        for _ in range(100):
            if len(env.embedder.query_calls) == 2:
                break
            await asyncio.sleep(0.01)
        overlapped = len(env.embedder.query_calls)
        env.embedder.gate.set()
        answers = await asyncio.gather(*tasks)
    assert overlapped == 2
    assert all(answer.status == "ok" for answer in answers)


async def test_the_deadline_stops_a_slow_stage_and_frees_the_slot(project_tmp: Path) -> None:
    async with harness(
        project_tmp, pool_seconds=0.2, max_concurrent_requests=1, max_queue_requests=0
    ) as env:
        env.embedder.delay = 30.0
        slow = await env.pool("phở bò")
        env.embedder.delay = 0.0
        after = await env.pool("phở bò")
        counters = (env.service._waiting, env.service._running)
        recorded = len(env.bindings)
    assert (slow.status, slow.failure) == ("failed", "retrieval_timeout")
    assert after.status == "ok" and counters == (0, 0) and recorded == 1


async def test_pool_cancellation_frees_the_place_and_leaks_nothing(project_tmp: Path) -> None:
    errors: list[str] = []
    asyncio.get_running_loop().set_exception_handler(
        lambda _loop, context: errors.append(context["message"])
    )
    async with harness(project_tmp, max_concurrent_requests=1, max_queue_requests=1) as env:
        env.embedder.gate = asyncio.Event()
        running = asyncio.create_task(env.pool("phở bò", job="job-a"))
        await env.embedder.entered.wait()
        queued = asyncio.create_task(env.pool("phở bò", job="job-b"))
        await asyncio.sleep(0.05)
        waiting_before = env.service._waiting
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        env.embedder.gate = None
        later = await env.pool("phở bò", job="job-c")
        counters = (env.service._waiting, env.service._running)
        recorded = len(env.bindings)
        gc.collect()
    assert waiting_before == 1 and counters == (0, 0)
    assert later.status == "ok" and recorded == 1
    assert errors == []


async def test_a_closed_service_answers_internal_error(project_tmp: Path) -> None:
    item = Harness(project_tmp)
    await item.ready()
    await item.service.close()
    answer = await item.pool("phở bò")
    assert (answer.status, answer.failure) == ("failed", "internal_error")


async def test_close_stops_a_running_build(project_tmp: Path) -> None:
    item = Harness(project_tmp)
    gate = asyncio.Event()

    async def blocked() -> list[Any]:
        await gate.wait()
        return item.records

    item._load = blocked  # type: ignore[method-assign]
    await item.service.start()
    build = item.service._build
    assert build is not None and not build.done()
    await item.service.close()
    assert build.done()


def test_a_restoring_pool_needs_its_lender_timeout_and_identity(project_tmp: Path) -> None:
    settings = KnowledgeConceptPoolSettings.model_validate(block())
    plain = KnowledgeConceptPoolSettings.model_validate(
        block(restoration=False, model_pool_profile=None)
    )
    registry = PoolBindingRegistry(max_entries=1, ttl_seconds=1.0)
    common: dict[str, Any] = {
        "catalogue_key": lambda: None,
        "load_catalogue": lambda _key: None,
        "embedder": Embedder(),
        "bindings": registry,
    }
    lender = Lender(Restorer({}))
    cases: list[tuple[KnowledgeConceptPoolSettings, Any, float | None, PoolDigests]] = [
        (settings, None, 5.0, DIGESTS),
        (settings, lender, None, DIGESTS),
        (settings, lender, 5.0, PLAIN_DIGESTS),
        (plain, lender, 5.0, PLAIN_DIGESTS),
        (plain, None, None, DIGESTS),
    ]
    for case_settings, models, timeout, digests in cases:
        with pytest.raises(ValueError, match="restor"):
            ConceptPoolService(
                settings=case_settings,
                models=models,
                digests=digests,
                restorer_timeout_seconds=timeout,
                **common,
            )


def test_the_profile_digest_binds_every_value_and_the_extra_identities() -> None:
    base = KnowledgeConceptPoolSettings.model_validate(block())
    reference = pool_profile_digest(base, "x")
    assert pool_profile_digest(base, "x") == reference
    assert pool_profile_digest(base, "y") != reference
    assert pool_profile_digest(base) != reference
    for key, value in (
        ("k", 2),
        ("t", 0.5),
        ("description_max_characters", 100),
        ("restored_prompt_scoring", "original_only"),
    ):
        changed = KnowledgeConceptPoolSettings.model_validate(block(**{key: value}))
        assert pool_profile_digest(changed, "x") != reference


async def test_the_digest_binds_the_result_and_a_tampered_response_is_refused(
    project_tmp: Path,
) -> None:
    async with harness(project_tmp, k=2, t=-1.0) as env:
        answer = await env.pool("beef noodle soup")
    assert answer.pool_sha256 == pool_sha256(answer)
    body = answer.model_dump(mode="json")
    for change in (
        {"pool_sha256": "0" * 64},
        {"query_sha256": "1" * 64},
        {"settings": dict(body["settings"], restored_prompt_scoring="original_only")},
        {"pool": [*body["pool"][:1], dict(body["pool"][1], rank=3)]},
        {"pool": [dict(item, score=0.0) for item in body["pool"]]},
    ):
        with pytest.raises(ValueError):
            ConceptPoolResponse.model_validate({**body, **change})
