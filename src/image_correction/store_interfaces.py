"""Store interfaces of the stateful services (decision 371, S4; scaling note section 4).

Thin structural Protocols over the current SQLite and file stores, with no behaviour of
their own. They name the seam a shared implementation must fill before a service may run
more than one replica: :meth:`image_correction.config.RuntimeSettings.replication` refuses
``scaling.max_replicas > 1`` while a profile keeps any of them local.

Signatures differ between the current implementations (correction and generation recover
with different arguments; Claude's ledger is synchronous, Gemini's asynchronous), so the
shared members are declared with open arguments; the conformance block at the end lets
mypy check every current class against its interface.

Planned, not built (S4 scope): an owner token on ``recover_interrupted`` so a shared
``JobStore`` can fence a stale owner's recovery.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable


@runtime_checkable
class JobStore(Protocol):
    """Durable job heads and their artifacts; one owner process recovers interrupted jobs."""

    @property
    def database_path(self) -> Path: ...

    @property
    def artifact_root(self) -> Path: ...

    def get_job(self, job_id: str) -> object | None: ...

    def recover_interrupted(self, *args: Any, **kwargs: Any) -> tuple[object, ...]: ...


@runtime_checkable
class IdempotencyStore(Protocol):
    """Maps an actor's idempotency key to one job: ``(job, created)``, or the prior job."""

    def create_job(self, *args: Any, **kwargs: Any) -> tuple[object, bool]: ...


@runtime_checkable
class KnowledgeStore(Protocol):
    """Versioned knowledge records and their blobs."""

    @property
    def database_path(self) -> Path: ...

    def get_current(self, record_id: str) -> object | None: ...


@runtime_checkable
class BudgetLedger(Protocol):
    """Paid-call budget: reserve before a provider call, settle after (sync or awaitable)."""

    def reserve(self, *args: Any, **kwargs: Any) -> object: ...

    def settle(self, *args: Any, **kwargs: Any) -> object: ...


@runtime_checkable
class GpuLedger(Protocol):
    """Host-local GPU holdings; deliberately not shared across hosts (one per host)."""

    def acquire(self, gpu_ids: Sequence[int], *, deadline: float | None = None) -> object: ...

    def snapshot(self) -> dict[str, Any]: ...


if TYPE_CHECKING:
    from .claude_call_ledger import ClaudeCallLedger
    from .correction_jobs import CorrectionJobStore
    from .gemini_call_ledger import GeminiCallLedger
    from .generation_jobs import GenerationJobStore
    from .gpu_lease import GpuLeaseManager
    from .knowledge_store import KnowledgeStore as SqliteKnowledgeStore

    def _conformance(
        correction: CorrectionJobStore,
        generation: GenerationJobStore,
        knowledge: SqliteKnowledgeStore,
        claude: ClaudeCallLedger,
        gemini: GeminiCallLedger,
        gpu: GpuLeaseManager,
    ) -> tuple[object, ...]:
        jobs: tuple[JobStore, ...] = (correction, generation)
        keys: tuple[IdempotencyStore, ...] = (correction, generation)
        records: KnowledgeStore = knowledge
        ledgers: tuple[BudgetLedger, ...] = (claude, gemini)
        leases: GpuLedger = gpu
        return jobs, keys, records, ledgers, leases
