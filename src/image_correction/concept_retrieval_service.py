"""The knowledge service's concept-retrieval service (C2): admission, deadline, catalogue.

``ConceptRetrievalService.retrieve`` answers one ``concept-retrieval-v1`` request. It owns what a
service owes (bounded concurrent admission with a bounded queue, one deadline per request, a
closed answer for every failure) and the catalogue lifecycle; the retrieval itself is
``ConceptRetrievalStack``.

Catalogue lifecycle. The catalogue is keyed to the knowledge index's active revision. A request
never waits for a build: when no catalogue matches the current revision the request is answered
``catalogue_unusable`` (the caller then sends no concepts and the job is capped) and one
single-flight background build starts, bounded by ``catalogue_build_seconds``. A build reads one
store snapshot, embeds the concept texts once through the knowledge embedding runtime (document
role, identity-bound per batch), stages the retrieval snapshot and swaps it in. A stale catalogue
is never served: a revision change makes the old one unusable at once.

Embedding goes through ``RuntimeEmbedder`` over the knowledge service's own runtime, so the
service loads no embedding model (decision 364(3)); every batch must carry the identity digest of
the run the catalogue was built under, or the batch is refused.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from image_correction.concept_catalog import (
    ActiveCatalogue,
    build_concept_catalogue,
    stage_catalogue_snapshot,
)
from image_correction.concept_retrieval_contracts import (
    CONCEPT_RETRIEVAL_CONTRACT_VERSION,
    ConceptEvidenceWire,
    ConceptRetrievalIdentity,
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    WithheldWire,
    failed_response,
)
from image_correction.concept_retrieval_stack import (
    ConceptRetrievalStack,
    ModelLender,
    StackFailureError,
    StackResult,
    StackSettings,
)
from image_correction.concept_window_scoring import WindowScorer
from image_correction.concept_window_stage import WindowSettings
from image_correction.config import KnowledgeConceptRetrievalSettings
from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.knowledge_contracts import KnowledgeRecord
from image_correction.reference_retrieval import HybridRetrievalSettings

Kind = Literal["query", "document"]


class EmbeddingIdentityError(RuntimeError):
    """An embedding batch does not carry the identity the catalogue was built under."""


def stack_settings(
    settings: KnowledgeConceptRetrievalSettings,
    *,
    reranker_timeout_seconds: float,
    restorer_timeout_seconds: float,
) -> StackSettings:
    """The stack's settings from the profile block and the members' own request timeouts."""

    windows = settings.windows
    channels = settings.channels
    pool = settings.pool
    return StackSettings(
        windows=WindowSettings(
            max_words=windows.max_words,
            max_unspaced_characters=windows.max_unspaced_characters,
            max_windows=windows.max_windows,
            include_whole_prompt=windows.include_whole_prompt,
            negation_scope=windows.negation_scope,
            unaccented_cue_spans=windows.unaccented_cue_spans,
        ),
        uncovered_script_negation=windows.uncovered_script_negation,
        lexical_input=channels.lexical_input,
        per_channel_limit=channels.per_channel_limit,
        rrf_k=channels.rrf_k,
        channel_weights={"dense": channels.dense_weight, "lexical": channels.lexical_weight},
        fused_pool_size=pool.fused_pool_size,
        pool_sizes={
            "flagged_only": pool.flagged_pool_size,
            "whole_only": pool.whole_prompt_pool_size,
            "restored_only": pool.restored_pool_size,
        },
        restored_prompt_scoring=pool.restored_prompt_scoring,
        added_candidate_checks={
            "flagged_only": pool.flagged_check,
            "whole_only": pool.whole_check,
            "restored_only": pool.restored_check,
        },
        sent_concepts=settings.sent_concepts,
        reranker_timeout_seconds=reranker_timeout_seconds,
        restorer_timeout_seconds=restorer_timeout_seconds,
    )


class RuntimeEmbedder:
    """Query and document embedding over the knowledge service's own embedding runtime.

    Every batch is chunked by the runtime's own count and character bounds and must come back
    with the identity digest ``identity()`` named, the profile's model and dimensions, finite
    non-zero vectors and exactly one vector per text.
    """

    def __init__(
        self,
        runtime: Any,
        *,
        family: str,
        model: str,
        dimensions: int,
        max_batch_inputs: int,
        max_total_characters: int,
    ) -> None:
        self._runtime = runtime
        self._expected = (family, model, dimensions)
        self._max_batch = max_batch_inputs
        self._max_characters = max_total_characters
        self._identity: EmbeddingRunIdentity | None = None

    async def identity(self) -> EmbeddingRunIdentity:
        """The run identity the embedding service reports, checked against the profile."""

        operation = getattr(self._runtime, "service_info", None)
        if not callable(operation):
            raise EmbeddingIdentityError("embedding service-info is unavailable")
        observed = await operation()
        if not isinstance(observed, EmbeddingRunIdentity):
            raise EmbeddingIdentityError("embedding run identity is untyped")
        if (observed.family, observed.model, observed.dimensions) != self._expected:
            raise EmbeddingIdentityError("embedding identity disagrees with the profile")
        self._identity = observed
        return observed

    async def embed_queries(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        return await self._embed(texts, "query")

    async def embed_documents(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        return await self._embed(texts, "document")

    async def _embed(self, texts: Sequence[str], kind: Kind) -> list[tuple[float, ...]]:
        identity = self._identity
        if identity is None:
            raise EmbeddingIdentityError("the embedding identity was not established")
        operation = getattr(self._runtime, "embed_bound", None)
        if not callable(operation):
            raise EmbeddingIdentityError("per-batch embedding identity is unavailable")
        vectors: list[tuple[float, ...]] = []
        for chunk in self._chunks(texts):
            result = await operation(chunk, input_kind=kind)
            if result.identity_sha256 != identity.sha256():
                raise EmbeddingIdentityError("an embedding batch carries another identity")
            if (
                result.model != self._expected[1]
                or result.dimensions != self._expected[2]
                or len(result.vectors) != len(chunk)
            ):
                raise EmbeddingIdentityError("an embedding batch does not match the profile")
            for vector in result.vectors:
                values = tuple(float(value) for value in vector)
                if (
                    len(values) != self._expected[2]
                    or any(not math.isfinite(value) for value in values)
                    or not any(values)
                ):
                    raise EmbeddingIdentityError("an embedding vector is malformed")
                vectors.append(values)
        return vectors

    def _chunks(self, texts: Sequence[str]) -> list[list[str]]:
        chunks: list[list[str]] = []
        current: list[str] = []
        characters = 0
        for text in texts:
            if current and (
                len(current) == self._max_batch or characters + len(text) > self._max_characters
            ):
                chunks.append(current)
                current, characters = [], 0
            current.append(text)
            characters += len(text)
        if current:
            chunks.append(current)
        return chunks


@dataclass(frozen=True)
class ServiceDigests:
    """The identity digests of the members the embedding runtime does not report."""

    reranker_identity_sha256: str
    restorer_identity_sha256: str
    profile_sha256: str


def profile_digest(settings: KnowledgeConceptRetrievalSettings, *extra: str) -> str:
    """The digest of the block's values and any extra identity strings (pool profile bytes)."""

    body = json.dumps(
        {"settings": settings.model_dump(mode="json"), "extra": list(extra)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass
class _Active:
    revision: str
    catalogue: ActiveCatalogue
    identity: EmbeddingRunIdentity
    stack: ConceptRetrievalStack
    path: Path


class ConceptRetrievalService:
    def __init__(
        self,
        *,
        settings: KnowledgeConceptRetrievalSettings,
        retrieval: HybridRetrievalSettings,
        catalogue_directory: Path,
        load_records: Callable[[], Awaitable[Sequence[KnowledgeRecord]]],
        index_revision: Callable[[], Awaitable[str | None]],
        embedder: RuntimeEmbedder,
        models: ModelLender,
        digests: ServiceDigests,
        stack: StackSettings,
        max_document_characters: int,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """``now`` is the wall clock the catalogue's rights gate reads (UTC now when omitted)."""

        self._now = now or (lambda: datetime.now(UTC))
        self._settings = settings
        self._retrieval = retrieval
        self._directory = catalogue_directory
        self._load_records = load_records
        self._index_revision = index_revision
        self._embedder = embedder
        self._models = models
        self._digests = digests
        self._stack_settings = stack
        self._max_document = max_document_characters
        self._monotonic = monotonic
        self._active: _Active | None = None
        self._build: asyncio.Task[None] | None = None
        self._closed = False
        self._running = 0
        self._waiting = 0
        self._slots = asyncio.Semaphore(settings.max_concurrent_requests)

    async def start(self) -> None:
        """Clear the catalogue directory and begin the first build; it never waits for it."""

        self._directory.mkdir(parents=True, exist_ok=True)
        for leftover in self._directory.glob("*.sqlite"):
            with contextlib.suppress(OSError):
                leftover.unlink()
        revision = await self._index_revision()
        if revision is not None:
            self._kick(revision)

    async def retrieve(self, request: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        started = self._monotonic()

        def failed(
            code: str, identity: ConceptRetrievalIdentity | None = None
        ) -> ConceptRetrievalResponse:
            return failed_response(
                request, code, seconds=self._monotonic() - started, identity=identity
            )

        if self._closed:
            return failed("internal_error")
        if len(request.text) > self._settings.max_prompt_characters:
            return failed("prompt_too_long")
        if self._waiting >= self._settings.max_queue_requests and (
            self._running >= self._settings.max_concurrent_requests
        ):
            return failed("retrieval_busy")
        # One deadline covers the wait for a slot and the answer, so a request whose caller has
        # already given up never runs late and never holds a slot past ``retrieval_seconds``.
        try:
            async with asyncio.timeout(self._settings.retrieval_seconds):
                self._waiting += 1
                try:
                    await self._slots.acquire()
                finally:
                    self._waiting -= 1
                self._running += 1
                try:
                    return await self._answer(request, started, failed)
                finally:
                    self._running -= 1
                    self._slots.release()
        except TimeoutError:
            return failed("retrieval_timeout")

    async def _answer(
        self,
        request: ConceptRetrievalRequest,
        started: float,
        failed: Callable[..., ConceptRetrievalResponse],
    ) -> ConceptRetrievalResponse:
        try:
            active = await self._current()
            if active is None:
                return failed("catalogue_unusable")
            identity = self._identity(active)
            try:
                result = await active.stack.run(request.text)
            except StackFailureError as error:
                return failed(error.code, identity)
            if result.refusal is not None:
                return failed(result.refusal, identity)
            return self._response(request, active, identity, result, started)
        except TimeoutError:
            return failed("retrieval_timeout")
        except asyncio.CancelledError:
            raise
        except Exception:
            return failed("internal_error")

    async def _current(self) -> _Active | None:
        try:
            revision = await self._index_revision()
        except asyncio.CancelledError:
            raise
        except Exception:
            return None
        if revision is None:
            return None
        active = self._active
        if active is not None and active.revision == revision and not self._rights_lapsed(active):
            return active
        self._kick(revision)
        return None

    def _rights_lapsed(self, active: _Active) -> bool:
        """Whether a rights policy that admitted the catalogue's assets has expired since."""

        horizon = active.catalogue.catalogue.rights_horizon
        return horizon is not None and self._now() >= horizon

    def _kick(self, revision: str) -> None:
        if self._closed or (self._build is not None and not self._build.done()):
            return
        self._build = asyncio.create_task(self._build_catalogue(revision))
        self._build.add_done_callback(_observe)

    async def _build_catalogue(self, revision: str) -> None:
        async with asyncio.timeout(self._settings.catalogue_build_seconds):
            records = await self._load_records()
            catalogue = await asyncio.to_thread(
                build_concept_catalogue,
                records,
                text_projection=self._retrieval.text_projection,
                evaluated_at=self._now(),
                rights_class_uses=self._retrieval.rights_class_uses,
            )
            if any(len(item.text) > self._max_document for item in catalogue.concepts):
                raise ValueError("a concept text exceeds the reranker document bound")
            identity = await self._embedder.identity()
            vectors = await self._embedder.embed_documents(
                [item.text for item in catalogue.concepts]
            )
            path = (
                self._directory
                / f"concept-catalogue-{catalogue.sha256[:16]}-{time.time_ns()}.sqlite"
            )
            snapshot, retrieval = await asyncio.to_thread(
                stage_catalogue_snapshot, catalogue, vectors, self._retrieval, snapshot_path=path
            )
        scorer = WindowScorer(snapshot, retrieval)
        try:
            active = ActiveCatalogue(catalogue, snapshot, scorer)
            stack = ConceptRetrievalStack(
                active, self._stack_settings, self._embedder, self._models
            )
        except BaseException:
            scorer.__exit__(None, None, None)
            raise
        previous, self._active = self._active, _Active(revision, active, identity, stack, path)
        if previous is not None:
            previous.catalogue.close()
            with contextlib.suppress(OSError):
                previous.path.unlink()

    def _identity(self, active: _Active) -> ConceptRetrievalIdentity:
        digests = self._digests
        return ConceptRetrievalIdentity(
            snapshot_id=active.revision,
            catalogue_sha256=active.catalogue.catalogue.sha256,
            embedder_identity_sha256=active.identity.sha256(),
            reranker_identity_sha256=digests.reranker_identity_sha256,
            restorer_identity_sha256=digests.restorer_identity_sha256,
            profile_sha256=digests.profile_sha256,
        )

    def _response(
        self,
        request: ConceptRetrievalRequest,
        active: _Active,
        identity: ConceptRetrievalIdentity,
        result: StackResult,
        started: float,
    ) -> ConceptRetrievalResponse:
        by_id = active.catalogue.by_id
        concepts = tuple(
            ConceptEvidenceWire.model_validate(
                {
                    "concept_id": candidate.concept_id,
                    "name": by_id[candidate.concept_id].name,
                    "description": by_id[candidate.concept_id].description,
                    "origin": candidate.origin,
                    "check": candidate.check,
                    "rank": candidate.rank,
                    "rerank_probability": candidate.probability,
                    "raw_cosine": candidate.raw_cosine,
                    "mention_spans": [{"start": s, "end": e} for s, e in candidate.spans],
                    "asset_ids": by_id[candidate.concept_id].asset_ids,
                }
            )
            for candidate in result.candidates
        )
        withheld = tuple(
            WithheldWire.model_validate({"concept_id": concept, "origin": origin})
            for concept, origin in result.withheld
        )
        return ConceptRetrievalResponse(
            contract_version=CONCEPT_RETRIEVAL_CONTRACT_VERSION,
            job_id=request.job_id,
            request_sha256=request.sha256(),
            status="ok",
            failure=None,
            identity=identity,
            concepts=concepts,
            withheld=withheld,
            seconds=self._monotonic() - started,
        )

    async def close(self) -> None:
        """Stop the build, close the scorer and the pool; failures surface by name."""

        self._closed = True
        build = self._build
        if build is not None and not build.done():
            build.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await build
        active, self._active = self._active, None
        if active is not None:
            active.catalogue.close()
            with contextlib.suppress(OSError):
                active.path.unlink()
        closer = getattr(self._models, "aclose", None)
        if callable(closer):
            await closer()


def _observe(task: asyncio.Task[None]) -> None:
    """Retrieve a finished build's exception so it is never logged as never retrieved; the
    request path already answers ``catalogue_unusable`` until a build succeeds."""

    if not task.cancelled():
        task.exception()


__all__ = [
    "ConceptRetrievalService",
    "EmbeddingIdentityError",
    "RuntimeEmbedder",
    "ServiceDigests",
    "profile_digest",
    "stack_settings",
]
