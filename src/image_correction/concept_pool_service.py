"""The knowledge service's concept-pool service (R3-ROUTE-A W1): admission, deadline, catalogue.

``ConceptPoolService.pool`` answers one versioned request with the measured route-A pool
(decisions 434, 435, 440): the keyword is normalized as an auto-bundle keyword is and may be
restored (kept only when the restorer reports ``restored``). The query embedder takes
the original and, with max scoring, a distinct restored form together. Each catalogue concept
scores by its best cosine over those inputs and its label and label-plus-first-sentence vectors.
The pool is the top k scoring at least t. The service owns bounded concurrent admission, request
deadlines, closed failure responses and the catalogue lifecycle. It records each successful pool
in the ``PoolBindingRegistry`` so a bundle request can name it.

Catalogue lifecycle (the C2 rules of ``concept_retrieval_service``): the catalogue is keyed to the
knowledge index's active revision. A stale catalogue, or one whose rights horizon has passed, is
never served: a request that finds none usable waits, inside its own slot and ``pool_seconds``, for
the one single-flight background build. A build run makes ``1 + catalogue_build_retries`` attempts,
``catalogue_build_retry_delay_seconds`` apart and each bounded by ``catalogue_build_seconds``,
without needing a request. When the last one fails the service is in the failed state: a request is
answered at once with a closed code, and once the delay has passed again one request may start a
single probe attempt, so a repaired dependency is found without a restart and requests never build
faster than the delay. An attempt embeds the concepts' vector texts through the knowledge embedding
runtime (document role, identity-bound per batch) and keeps every finished batch, so no text is
embedded twice under one embedder identity. The service loads no embedding model and writes no file.

A request that fails because of the catalogue names its state, so a caller can wait for a build that
is running and stop at once for one that cannot succeed; ``catalogue_status`` reports the same state
for ``/health``. A build that ends late can leave a request too little of ``pool_seconds``: such a
request says ``active``, because a new one has its whole deadline again.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from image_correction.concept_catalog import CatalogueKey, ConceptCatalogue, ConceptCatalogueError
from image_correction.concept_model_pool import ConceptModelPool
from image_correction.concept_pool_binding import PoolBinding, PoolBindingRegistry
from image_correction.concept_pool_contracts import (
    CATALOGUE_ACTIVE,
    CATALOGUE_BUILDING,
    CATALOGUE_CLOSED,
    CATALOGUE_EMPTY,
    CATALOGUE_FAILED,
    CATALOGUE_NOT_BUILT,
    CONCEPT_POOL_CONTRACT_V2,
    CONCEPT_POOL_CONTRACT_VERSION,
    RESTORATION_NOT_ELIGIBLE,
    RESTORATION_OFF,
    RESTORATION_RESTORED,
    CatalogueState,
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolConceptWireV2,
    PoolContractMismatchError,
    PoolContractVersion,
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
    normalize_ingress_text,
)
from image_correction.knowledge_unicode import has_allowed_scripts

# Protocol-bound: why a catalogue build attempt failed, and the closed pool failure code a request
# gets for it in the failed state. The wire vocabulary has no code of its own for a build, so only
# an embedder failure is named there; ``last_build_failure`` keeps the exact code.
LOAD_FAILED: Final = "catalogue_load_failed"
IDENTITY_FAILED: Final = "embedder_identity_failed"
BATCH_FAILED: Final = "embedder_batch_failed"
BUILD_TIMEOUT: Final = "catalogue_build_timeout"
BUILD_LAPSED: Final = "catalogue_rights_lapsed"
BUILD_FAILED: Final = "catalogue_build_failed"
BUILD_FAILURES: Final[Mapping[str, str]] = {
    LOAD_FAILED: "catalogue_unusable",
    IDENTITY_FAILED: "embedder_failed",
    BATCH_FAILED: "embedder_failed",
    BUILD_TIMEOUT: "catalogue_unusable",
    BUILD_LAPSED: "catalogue_unusable",
    BUILD_FAILED: "catalogue_unusable",
}
# Protocol-bound: ``/health`` says this when the store cannot name its current index.
CATALOGUE_UNKNOWN: Final = "unknown"


class PoolEmbedder(Protocol):
    """The embedder ports the pool uses (``RuntimeEmbedder`` implements them)."""

    async def identity(self) -> EmbeddingRunIdentity: ...

    def document_batches(self, texts: Sequence[str]) -> Sequence[Sequence[str]]: ...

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
    """A stage of one pool failed; ``code`` is a closed pool failure code and ``state`` the
    catalogue state when that is why."""

    def __init__(self, code: str, state: CatalogueState | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.state = state


class _BuildFailureError(RuntimeError):
    """A step of one build attempt failed; ``code`` is a key of ``BUILD_FAILURES``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@contextlib.contextmanager
def _build_step(code: str) -> Iterator[None]:
    try:
        yield
    except Exception as error:
        raise _BuildFailureError(code) from error


@dataclass(frozen=True)
class _Failed:
    """The failed state of one catalogue key; no attempt starts before ``until``."""

    key: CatalogueKey
    code: str
    until: float


@dataclass
class _Progress:
    """What one request is doing, so its deadline can name what it was waiting for."""

    awaiting_catalogue: bool = False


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
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        contract_version: PoolContractVersion = CONCEPT_POOL_CONTRACT_VERSION,
    ) -> None:
        """``now`` is the wall clock the catalogue's rights gate reads (UTC now when omitted);
        ``close_models`` is true only when this service owns the lender it was given; ``sleep``
        waits between two build attempts."""

        if settings.restoration != (models is not None and restorer_timeout_seconds is not None):
            raise ValueError("a restoring pool needs a restorer lender and its timeout")
        if settings.restoration != (digests.restorer_identity_sha256 is not None):
            raise ValueError("a restoring pool needs a restorer identity digest")
        self._now = now or (lambda: datetime.now(UTC))
        self._contract_version = contract_version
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
        self._sleep = sleep
        self._active: _Active | None = None
        self._empty_key: CatalogueKey | None = None
        self._build: asyncio.Task[None] | None = None
        self._failed: _Failed | None = None
        self._last_build_failure: str | None = None
        # The document vectors already embedded, by text; valid under one embedder identity.
        self._embedded: dict[str, tuple[float, ...]] = {}
        self._embedded_identity: str | None = None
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
        if key is not None and not self._closed:
            self._kick(key)

    async def pool(self, request: ConceptPoolRequest, principal_id: str) -> ConceptPoolResponse:
        if request.contract_version != self._contract_version:
            raise PoolContractMismatchError(self._contract_version, request.contract_version)
        started = self._monotonic()
        before = self._active
        held = self._failed

        def failed(code: str, state: CatalogueState | None = None) -> ConceptPoolResponse:
            return failed_pool_response(
                request, code, seconds=self._monotonic() - started, catalogue_state=state
            )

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
        if not has_allowed_scripts(query):
            return failed("text_unusable")
        if self._waiting >= self._settings.max_queue_requests and (
            self._running >= self._settings.max_concurrent_requests
        ):
            return failed("retrieval_busy", CATALOGUE_BUILDING if self._building() else None)
        # One deadline covers the wait for a slot and the answer, so a request whose caller has
        # already given up never runs late and never holds a slot past ``pool_seconds``.
        progress = _Progress()
        try:
            async with asyncio.timeout(self._settings.pool_seconds):
                self._waiting += 1
                try:
                    await self._slots.acquire()
                finally:
                    self._waiting -= 1
                self._running += 1
                try:
                    return await self._answer(
                        request, principal_id, query, started, failed, progress
                    )
                finally:
                    self._running -= 1
                    self._slots.release()
        except TimeoutError:
            # A deadline that passes while the build runs is a missing catalogue, not a slow
            # retrieval, also for a request still queued behind the ones that wait for the build.
            if self._building():
                return failed("catalogue_unusable", CATALOGUE_BUILDING)
            if self._active is not None and self._active is not before:
                return failed("retrieval_timeout", CATALOGUE_ACTIVE)
            # A build that failed while this request was queued also left it without a catalogue.
            # The store may have moved on since, so no state is claimed: the next request reads it.
            unusable = (
                progress.awaiting_catalogue or self._active is None or self._failed is not held
            )
            return failed("catalogue_unusable" if unusable else "retrieval_timeout")

    async def _answer(
        self,
        request: ConceptPoolRequest,
        principal_id: str,
        query: str,
        started: float,
        failed: Callable[[str, CatalogueState | None], ConceptPoolResponse],
        progress: _Progress,
    ) -> ConceptPoolResponse:
        try:
            try:
                progress.awaiting_catalogue = True
                active = await self._current()
                progress.awaiting_catalogue = False
                restoration, restored = await self._restore(query)
            except _StageFailureError as error:
                return failed(error.code, error.state)
            scoring = self._settings.restored_prompt_scoring
            texts = [query]
            if (
                scoring == "max_of_original_and_restored"
                and restored is not None
                and restored != query
            ):
                texts.append(restored)
            try:
                vectors = await self._embedder.embed_queries(texts)
                if len(vectors) != len(texts):
                    raise ValueError("the embedding batch must contain one vector per text")
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log_stage_failure("embedder", "embedder_failed", error)
                return failed("embedder_failed", None)
            ranked = await asyncio.to_thread(
                rank_concepts,
                vectors[0],
                active.vectors,
                restored_vector=vectors[1] if len(texts) > 1 else None,
            )
            key = await self._catalogue_key()
            if key != active.key or self._rights_lapsed(active):
                return failed("catalogue_unusable", self._state(key))
            chosen = pool_of(ranked, self._settings.k, self._settings.t)
            by_id = active.catalogue.by_id()
            pool: list[PoolConceptWire | PoolConceptWireV2] = []
            for rank, (concept_id, score) in enumerate(chosen, start=1):
                entry = by_id[concept_id]
                description = active.shorts[concept_id]
                if self._contract_version == CONCEPT_POOL_CONTRACT_V2:
                    if entry.representative_asset_ids is None:
                        raise ConceptCatalogueError("a v2 catalogue entry needs representatives")
                    pool.append(
                        PoolConceptWireV2(
                            concept_id=concept_id,
                            name=entry.name,
                            description=description,
                            rank=rank,
                            score=score,
                            representative_asset_ids=entry.representative_asset_ids,
                            asset_count=len(entry.asset_ids),
                        )
                    )
                else:
                    pool.append(
                        PoolConceptWire(
                            concept_id=concept_id,
                            name=entry.name,
                            description=description,
                            rank=rank,
                            score=score,
                            asset_ids=entry.asset_ids,
                        )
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
                    restored_prompt_scoring=scoring,
                ),
                restoration=restoration,
                restored_text=restored,
                pool=tuple(pool),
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
                        catalogue_asset_ids=(
                            {item.concept_id: by_id[item.concept_id].asset_ids for item in pool}
                            if self._contract_version == CONCEPT_POOL_CONTRACT_V2
                            else None
                        ),
                    ),
                )
            return response
        except TimeoutError:
            return failed("retrieval_timeout", None)
        except asyncio.CancelledError:
            raise
        except Exception:
            return failed("internal_error", None)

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

    async def _current(self) -> _Active:
        """The usable catalogue, waiting for the shared build when there is none.

        The caller bounds the wait by its own deadline, and ``asyncio.wait`` leaves the build
        alone when the waiting request is cancelled. Raises ``_StageFailureError`` when no build
        can give this request a catalogue.
        """

        while True:
            readable = True
            try:
                key = await self._catalogue_key()
            except Exception:
                key, readable = None, False
            if self._closed:
                raise _StageFailureError("internal_error")
            if key is None or key == self._empty_key:
                raise _StageFailureError(
                    "catalogue_unusable", CATALOGUE_EMPTY if readable else None
                )
            active = self._usable(key)
            if active is not None:
                return active
            failure = self._held_failure(key)
            if failure is not None:
                raise _StageFailureError(BUILD_FAILURES[failure.code], CATALOGUE_FAILED)
            await asyncio.wait({self._kick(key)})

    def _usable(self, key: CatalogueKey) -> _Active | None:
        active = self._active
        if active is None or active.key != key or self._rights_lapsed(active):
            return None
        return active

    def _building(self) -> bool:
        return self._build is not None and not self._build.done()

    def _state(self, key: CatalogueKey | None) -> CatalogueState:
        """The catalogue state for the store's current ``key`` (None: no index)."""

        if self._closed:
            return CATALOGUE_CLOSED
        if key is None or key == self._empty_key:
            return CATALOGUE_EMPTY
        if self._usable(key) is not None:
            return CATALOGUE_ACTIVE
        if self._building():
            return CATALOGUE_BUILDING
        if self._failed is not None and self._failed.key == key:
            return CATALOGUE_FAILED
        return CATALOGUE_NOT_BUILT

    async def catalogue_status(self) -> dict[str, str | None]:
        """The catalogue state and the last build failure for ``/health``, in fixed codes only.

        Reading it starts no build.
        """

        state: str
        try:
            state = self._state(await self._catalogue_key())
        except Exception:
            state = CATALOGUE_CLOSED if self._closed else CATALOGUE_UNKNOWN
        return {"state": state, "last_build_failure": self._last_build_failure}

    def _held_failure(self, key: CatalogueKey) -> _Failed | None:
        """The failed state of ``key`` while no build runs and none may start yet."""

        if self._building():
            return None
        failure = self._failed
        if failure is None or failure.key != key or self._monotonic() >= failure.until:
            return None
        return failure

    def _rights_lapsed(self, active: _Active) -> bool:
        """Whether a rights policy that admitted the catalogue's assets has expired since."""

        horizon = active.catalogue.rights_horizon
        return horizon is not None and self._now() >= horizon

    def _kick(self, key: CatalogueKey) -> asyncio.Task[None]:
        """The running build, else a new run for ``key``; the caller checked closed and held."""

        if self._build is not None and not self._build.done():
            return self._build
        # A key whose attempts are spent gets one probe attempt per delay, not a new series.
        spent = self._failed is not None and self._failed.key == key
        attempts = 1 if spent else 1 + self._settings.catalogue_build_retries
        self._build = asyncio.create_task(self._build_catalogue(key, attempts))
        self._build.add_done_callback(_observe)
        return self._build

    async def _build_catalogue(self, key: CatalogueKey, attempts: int) -> None:
        """One build run: attempt, wait and attempt again until a catalogue is active, the
        attempts are spent or the index is gone. It always follows the current key."""

        delay = self._settings.catalogue_build_retry_delay_seconds
        while True:
            failure = await self._attempt(key)
            if self._closed:
                # An embedder that turned the cancellation of ``close`` into an error of its own.
                return
            latest = await self._latest_key(key)
            if latest is None:
                return
            if latest != key and failure in (None, LOAD_FAILED):
                # The store moved on during the attempt, which is no failure of the new key. Each
                # such turn needs another store commit, so this cannot spin on its own.
                key = latest
                continue
            if failure is None:
                self._failed = None
                return
            attempts -= 1
            if not attempts:
                # Held under the key that was attempted: one the store moved to since then was never
                # tried and keeps its own full run.
                self._failed = _Failed(key, failure, self._monotonic() + delay)
                return
            await self._sleep(delay)
            latest = await self._latest_key(latest)
            if latest is None:
                return
            key = latest

    async def _latest_key(self, key: CatalogueKey) -> CatalogueKey | None:
        """The current key; ``key`` itself while the store cannot say."""

        try:
            return await self._catalogue_key()
        except Exception:
            return key

    async def _attempt(self, key: CatalogueKey) -> str | None:
        """One bounded attempt; its failure code, or None when it ended without a failure."""

        deadline = asyncio.timeout(self._settings.catalogue_build_seconds)
        try:
            async with deadline:
                await self._embed_catalogue(key)
            return None
        except (Exception, asyncio.CancelledError) as error:
            task = asyncio.current_task()
            if isinstance(error, asyncio.CancelledError) and task is not None and task.cancelling():
                raise
            # Any other cancellation came out of a dependency, so it is a failed attempt: ending
            # the run on it would let every waiting request start a new one without a delay.
            code, cause = BUILD_FAILED, error.__cause__
            if isinstance(error, _BuildFailureError):
                code = error.code
            else:
                cause = error
            if deadline.expired():
                code = BUILD_TIMEOUT
            self._last_build_failure = code
            log_stage_failure("catalogue", code, cause or error)
            return code

    async def _embed_catalogue(self, key: CatalogueKey) -> None:
        with _build_step(LOAD_FAILED):
            catalogue = await self._load_catalogue(key)
            expected_snapshot = (
                key[0] if self._contract_version == CONCEPT_POOL_CONTRACT_V2 else None
            )
            if catalogue.representative_snapshot_id != expected_snapshot:
                raise ConceptCatalogueError("the catalogue has another representative snapshot")
        if not catalogue.concepts:
            self._empty_key = key
            self._active = None
            return
        with _build_step(IDENTITY_FAILED):
            identity = await self._embedder.identity()
            identity_sha256 = identity.sha256()
        cleaned = {
            item.concept_id: concept_texts(
                item.name, item.description, self._settings.description_max_characters
            )
            for item in catalogue.concepts
        }
        shorts = {concept_id: short for concept_id, (_, short) in cleaned.items()}
        texts = {
            concept_id: vector_texts(label, short) for concept_id, (label, short) in cleaned.items()
        }
        unique = sorted({text for group in texts.values() for text in group})
        # Only vectors of this embedder identity and of texts the catalogue still has are kept.
        kept = self._embedded if self._embedded_identity == identity_sha256 else {}
        embedded = {text: kept[text] for text in unique if text in kept}
        self._embedded, self._embedded_identity = embedded, identity_sha256
        with _build_step(BATCH_FAILED):
            missing = [text for text in unique if text not in embedded]
            for batch in self._embedder.document_batches(missing):
                rows = await self._embedder.embed_documents(batch)
                if len(rows) != len(batch):
                    raise ValueError("the embedder returned another number of vectors than texts")
                for text, vector in zip(batch, rows, strict=True):
                    embedded[text] = tuple(float(value) for value in vector)
            vectors = {
                concept_id: tuple(embedded[text] for text in group)
                for concept_id, group in texts.items()
            }
        active = _Active(key, catalogue, identity, shorts, vectors)
        if self._rights_lapsed(active):
            raise _BuildFailureError(BUILD_LAPSED)
        self._active = active

    @property
    def last_build_failure(self) -> str | None:
        """The fixed code of the last failed build attempt (a key of ``BUILD_FAILURES``); it stays
        readable after a later attempt succeeds."""

        return self._last_build_failure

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
    """Retrieve a finished build's exception so it is never logged as never retrieved; a
    failed attempt is already recorded and logged by its fixed code."""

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
