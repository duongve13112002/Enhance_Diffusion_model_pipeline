"""The knowledge service's concept-pool service (R3-ROUTE-A W1): admission, deadline, catalogue.

``ConceptPoolService.pool`` answers one ``concept-pool-v1`` request with the measured route-A pool
(decisions 434, 435, 440): the keyword is normalized as an auto-bundle keyword is, an unaccented
one may be restored to its diacritic form (kept only when the restorer reports ``restored``),
the text goes through the query embedder, each catalogue concept scores by the best cosine over its
label vector and its label-plus-first-sentence vector, and the pool is the top k scoring at least
t. It owns what a service owes (bounded concurrent admission with a bounded queue, one deadline
per request, a closed answer for every failure) and the catalogue lifecycle, and records each ok
pool in the ``PoolBindingRegistry`` so a request-v3 bundle can name it.

Catalogue lifecycle (the C2 rules of ``concept_retrieval_service``): the catalogue is keyed to the
knowledge index's active revision. A request never waits for a build: when no catalogue matches
the current revision the request is answered ``catalogue_unusable`` and one single-flight
background build starts, bounded by ``catalogue_build_seconds``. A stale catalogue, or one whose
rights horizon has passed, is never served. A build embeds each concept's vector texts once
through the knowledge embedding runtime (document role, identity-bound per batch); the service
loads no embedding model and writes no file.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from image_correction.concept_catalog import CatalogueKey, ConceptCatalogue
from image_correction.concept_model_pool import ConceptModelPool
from image_correction.concept_pool_binding import PoolBinding, PoolBindingRegistry
from image_correction.concept_pool_contracts import (
    RESTORATION_NOT_ELIGIBLE,
    RESTORATION_OFF,
    RESTORATION_RESTORED,
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolSettingsWire,
    failed_pool_response,
    ok_pool_response,
    query_sha256,
)
from image_correction.concept_pool_loaders import PoolModelLender
from image_correction.concept_pool_scoring import (
    concept_texts,
    pool_of,
    rank_concepts,
    vector_texts,
)
from image_correction.concept_pool_stack import log_stage_failure, restore_prompt
from image_correction.config import KnowledgeConceptPoolSettings
from image_correction.diacritics_restoration import restoration_eligible
from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.knowledge_auto_bundles import (
    AutoBundleError,
    letter_script_families,
    normalize_ingress_text,
)


class PoolEmbedder(Protocol):
    """The embedder ports the pool uses (``RuntimeEmbedder`` implements them)."""

    async def identity(self) -> EmbeddingRunIdentity: ...

    async def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...

    async def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]: ...


class RestorerLender(Protocol):
    """Lend the loaded restorer for one use; it unloads when its last user returns it."""

    def restorer(self) -> AbstractAsyncContextManager[Any]: ...


@dataclass(frozen=True)
class PoolDigests:
    """The identity digests of what the embedding runtime does not report."""

    # None exactly when the profile runs no restorer.
    restorer_identity_sha256: str | None
    profile_sha256: str


def pool_profile_digest(settings: KnowledgeConceptPoolSettings, *extra: str) -> str:
    """The digest of the block's values and any extra identity strings (pool profile bytes).

    A priming value that is off is left out, so a profile without start-up priming keeps the
    digest it had before the key existed.
    """

    values = settings.model_dump(mode="json")
    if settings.restorer_priming_timeout_seconds is None:
        del values["restorer_priming_timeout_seconds"]
    body = json.dumps(
        {"settings": values, "extra": list(extra)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


class RestorerPrimingError(RuntimeError):
    """The start-up self-test of the restorer failed; ``code`` names how (fixed, input-free)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class _StageFailureError(RuntimeError):
    """A stage of one pool failed; ``code`` is a closed pool failure code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class _Active:
    key: CatalogueKey
    catalogue: ConceptCatalogue
    identity: EmbeddingRunIdentity
    # concept id -> (short description, its vectors in ``vector_texts`` order)
    shorts: Mapping[str, str]
    vectors: Mapping[str, tuple[tuple[float, ...], ...]]


class ConceptPoolService:
    def __init__(
        self,
        *,
        settings: KnowledgeConceptPoolSettings,
        catalogue_key: Callable[[], Awaitable[CatalogueKey | None]],
        load_catalogue: Callable[[CatalogueKey], Awaitable[ConceptCatalogue]],
        embedder: PoolEmbedder,
        models: RestorerLender | None,
        digests: PoolDigests,
        bindings: PoolBindingRegistry,
        restorer_timeout_seconds: float | None,
        close_models: bool = False,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """``now`` is the wall clock the catalogue's rights gate reads (UTC now when omitted);
        ``close_models`` is true only when this service owns the lender it was given."""

        if settings.restoration != (models is not None and restorer_timeout_seconds is not None):
            raise ValueError("a restoring pool needs a restorer lender and its timeout")
        if settings.restoration != (digests.restorer_identity_sha256 is not None):
            raise ValueError("a restoring pool needs a restorer identity digest")
        self._now = now or (lambda: datetime.now(UTC))
        self._settings = settings
        self._catalogue_key = catalogue_key
        self._load_catalogue = load_catalogue
        self._embedder = embedder
        self._models = models
        self._digests = digests
        self._bindings = bindings
        self._restorer_timeout = restorer_timeout_seconds
        self._close_models = close_models
        self._monotonic = monotonic
        self._active: _Active | None = None
        self._empty_key: CatalogueKey | None = None
        self._build: asyncio.Task[None] | None = None
        self._closed = False
        self._running = 0
        self._waiting = 0
        self._slots = asyncio.Semaphore(settings.max_concurrent_requests)

    async def prime(self) -> None:
        """Start-up self-test of the restorer (KNOWPRIME): load, one generation, give it back.

        It borrows the restorer from the pool exactly as a request does, under the profile's own
        deadline, so the first request no longer pays the library imports. An on-demand pool has
        unloaded the model and returned its host GPU lease when this returns; a warm pool keeps it
        for its own approved idle time. Every failure raises ``RestorerPrimingError``: the host
        must not become ready with a restorer that does not load, answer or unload.
        """

        seconds = self._settings.restorer_priming_timeout_seconds
        if seconds is None or self._models is None or self._restorer_timeout is None:
            raise ValueError("restorer priming is not configured")
        try:
            async with asyncio.timeout(seconds) as deadline, self._models.restorer() as backend:
                # Protocol-bound input, as in the embedding self-test: any nonblank text reaches
                # the model (``restoration_eligible``), and its answer is never served.
                outcome = await restore_prompt(backend, "x", timeout=self._restorer_timeout)
        except Exception as error:
            log_stage_failure("restorer", "restorer_failed", error)
            if deadline.expired():
                raise RestorerPrimingError(
                    "restorer_priming_timeout",
                    "the restorer self-test did not finish within restorer_priming_timeout_seconds",
                ) from error
            raise RestorerPrimingError(
                "restorer_priming_failed", "the restorer did not load, answer or unload"
            ) from error
        # The two ``RestorationStatus`` values of a complete generation; any other is a refusal.
        if outcome.status not in (RESTORATION_RESTORED, "unchanged"):
            raise RestorerPrimingError(
                "restorer_priming_unanswered", f"the restorer answered {outcome.status}"
            )

    async def start(self) -> None:
        """Begin the first catalogue build; it never waits for it."""

        key = await self._catalogue_key()
        if key is not None:
            self._kick(key)

    async def pool(self, request: ConceptPoolRequest, principal_id: str) -> ConceptPoolResponse:
        started = self._monotonic()

        def failed(code: str) -> ConceptPoolResponse:
            return failed_pool_response(request, code, seconds=self._monotonic() - started)

        if self._closed:
            return failed("internal_error")
        if len(request.text) > self._settings.max_prompt_characters:
            return failed("prompt_too_long")
        try:
            query = normalize_ingress_text(request.text, field="keyword")
        except AutoBundleError:
            return failed("text_unusable")
        # The same refusals the bundle applies to a keyword, so a pooled text is a usable one.
        if len(query) > self._settings.max_prompt_characters:
            return failed("prompt_too_long")
        if len(letter_script_families(query)) > 1:
            return failed("text_unusable")
        if self._waiting >= self._settings.max_queue_requests and (
            self._running >= self._settings.max_concurrent_requests
        ):
            return failed("retrieval_busy")
        # One deadline covers the wait for a slot and the answer, so a request whose caller has
        # already given up never runs late and never holds a slot past ``pool_seconds``.
        try:
            async with asyncio.timeout(self._settings.pool_seconds):
                self._waiting += 1
                try:
                    await self._slots.acquire()
                finally:
                    self._waiting -= 1
                self._running += 1
                try:
                    return await self._answer(request, principal_id, query, started, failed)
                finally:
                    self._running -= 1
                    self._slots.release()
        except TimeoutError:
            return failed("retrieval_timeout")

    async def _answer(
        self,
        request: ConceptPoolRequest,
        principal_id: str,
        query: str,
        started: float,
        failed: Callable[[str], ConceptPoolResponse],
    ) -> ConceptPoolResponse:
        try:
            active = await self._current()
            if active is None:
                return failed("catalogue_unusable")
            try:
                restoration, restored = await self._restore(query)
            except _StageFailureError as error:
                return failed(error.code)
            scoring_text = query if restored is None else restored
            try:
                (vector,) = await self._embedder.embed_queries([scoring_text])
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log_stage_failure("embedder", "embedder_failed", error)
                return failed("embedder_failed")
            ranked = await asyncio.to_thread(rank_concepts, vector, active.vectors)
            if await self._catalogue_key() != active.key or self._rights_lapsed(active):
                return failed("catalogue_unusable")
            chosen = pool_of(ranked, self._settings.k, self._settings.t)
            by_id = active.catalogue.by_id()
            pool = tuple(
                PoolConceptWire(
                    concept_id=concept_id,
                    name=by_id[concept_id].name,
                    description=active.shorts[concept_id],
                    rank=rank,
                    score=score,
                    asset_ids=by_id[concept_id].asset_ids,
                )
                for rank, (concept_id, score) in enumerate(chosen, start=1)
            )
            response = ok_pool_response(
                request,
                query=query,
                identity=ConceptPoolIdentity(
                    snapshot_id=active.key[0],
                    catalogue_sha256=active.catalogue.sha256,
                    embedder_identity_sha256=active.identity.sha256(),
                    restorer_identity_sha256=self._digests.restorer_identity_sha256,
                    profile_sha256=self._digests.profile_sha256,
                ),
                settings=PoolSettingsWire(
                    k=self._settings.k,
                    t=self._settings.t,
                    restoration=self._settings.restoration,
                    description_max_characters=self._settings.description_max_characters,
                ),
                restoration=restoration,
                restored_text=restored,
                pool=pool,
                seconds=self._monotonic() - started,
            )
            if pool and response.pool_sha256 is not None:
                self._bindings.record(
                    principal_id,
                    response.pool_sha256,
                    PoolBinding(
                        job_id=request.job_id,
                        query_sha256=query_sha256(query),
                        snapshot_id=active.key[0],
                        catalogue_sha256=active.catalogue.sha256,
                        concepts={item.concept_id: item.asset_ids for item in pool},
                    ),
                )
            return response
        except TimeoutError:
            return failed("retrieval_timeout")
        except asyncio.CancelledError:
            raise
        except Exception:
            return failed("internal_error")

    async def _restore(self, query: str) -> tuple[str, str | None]:
        """The restoration outcome name and the restored text (None unless ``restored``)."""

        if not self._settings.restoration:
            return RESTORATION_OFF, None
        if not restoration_eligible(query):
            return RESTORATION_NOT_ELIGIBLE, None
        if self._models is None or self._restorer_timeout is None:
            raise _StageFailureError("internal_error")
        try:
            async with self._models.restorer() as backend:
                outcome = await restore_prompt(backend, query, timeout=self._restorer_timeout)
            status = str(outcome.status)
            if status != RESTORATION_RESTORED:
                return status, None
            return status, normalize_ingress_text(outcome.text, field="keyword")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log_stage_failure("restorer", "restorer_failed", error)
            # A restorer that fails never degrades to the unaccented text under its own name.
            raise _StageFailureError("restorer_failed") from None

    async def _current(self) -> _Active | None:
        try:
            key = await self._catalogue_key()
        except asyncio.CancelledError:
            raise
        except Exception:
            return None
        if key is None or key == self._empty_key:
            return None
        active = self._active
        if active is not None and active.key == key and not self._rights_lapsed(active):
            return active
        self._kick(key)
        return None

    def _rights_lapsed(self, active: _Active) -> bool:
        """Whether a rights policy that admitted the catalogue's assets has expired since."""

        horizon = active.catalogue.rights_horizon
        return horizon is not None and self._now() >= horizon

    def _kick(self, key: CatalogueKey) -> None:
        if self._closed or (self._build is not None and not self._build.done()):
            return
        self._build = asyncio.create_task(self._build_catalogue(key))
        self._build.add_done_callback(_observe)

    async def _build_catalogue(self, key: CatalogueKey) -> None:
        async with asyncio.timeout(self._settings.catalogue_build_seconds):
            catalogue = await self._load_catalogue(key)
            if not catalogue.concepts:
                self._empty_key = key
                self._active = None
                return
            identity = await self._embedder.identity()
            cleaned = {
                item.concept_id: concept_texts(
                    item.name, item.description, self._settings.description_max_characters
                )
                for item in catalogue.concepts
            }
            shorts = {concept_id: short for concept_id, (_, short) in cleaned.items()}
            texts = {
                concept_id: vector_texts(label, short)
                for concept_id, (label, short) in cleaned.items()
            }
            unique = sorted({text for group in texts.values() for text in group})
            embedded = await self._embedder.embed_documents(unique)
            if len(embedded) != len(unique):
                raise ValueError("the embedder returned another number of vectors than texts")
            by_text = {
                text: tuple(float(value) for value in vector)
                for text, vector in zip(unique, embedded, strict=True)
            }
            vectors = {
                concept_id: tuple(by_text[text] for text in group)
                for concept_id, group in texts.items()
            }
        self._active = _Active(key, catalogue, identity, shorts, vectors)

    @property
    def model_pool(self) -> ConceptModelPool | None:
        return self._models.model_pool if isinstance(self._models, PoolModelLender) else None

    async def close(self) -> None:
        """Stop the build; the lender closes only when this service owns it."""

        self._closed = True
        build = self._build
        if build is not None and not build.done():
            build.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await build
        self._active = None
        if self._close_models:
            closer = getattr(self._models, "aclose", None)
            if callable(closer):
                await closer()


def _observe(task: asyncio.Task[None]) -> None:
    """Retrieve a finished build's exception so it is never logged as never retrieved; the
    request path already answers ``catalogue_unusable`` until a build succeeds."""

    if not task.cancelled():
        task.exception()


__all__ = [
    "ConceptPoolService",
    "PoolDigests",
    "PoolEmbedder",
    "RestorerLender",
    "RestorerPrimingError",
    "pool_profile_digest",
]
