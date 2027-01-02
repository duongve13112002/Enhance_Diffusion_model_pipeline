"""One job's candidates: reserved together, sent with bounded overlap, charged only when sent.

The HTTP transport and the key loader are labelled doubles. The generator, the backend, the SDK
and the ledger are the real ones, except in the property test, whose backend is a labelled double
around the real ledger. No live evidence.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from dataclasses import fields, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction import openai_image_generator as module
from image_correction import openai_image_ledger as ledger_module
from image_correction.generation_registry import GenerationCall
from image_correction.openai_image_backend import (
    CheckedImageLedger,
    ImageCandidate,
    ImageCode,
    ImageEvidence,
    ImageRequest,
    OpenAIImageBackend,
    OpenAIImageError,
)
from image_correction.openai_image_generator import OpenAIImageGenerator, OpenAIImageProgress
from image_correction.openai_image_ledger import (
    DuplicateAttemptError,
    JobCapError,
    LedgerError,
    WindowExhaustedError,
)
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_generation_pipeline_gemini import PAIR
from tests.unit.test_openai_image_backend import (  # noqa: F401
    ASK_EDIT,
    EDIT,
    Provider,
    key_double,
    make,
    picture,
    refusal,
    reply,
    spent,
)
from tests.unit.test_openai_image_generator import OpenAIHarness, State, _context
from tests.unit.test_openai_image_settings import approve, block, grant

pytestmark = pytest.mark.usefixtures("no_network")

# Test-only bound that only stops a hang.
HANG = 60.0
# Room for four requests in flight, so that the transport limit is not what bounds the overlap.
WIDE: dict[str, Any] = {
    "max_in_flight": 4,
    "host_memory_budget_bytes": 400_000_000,
    "window__max_calls_per_job": 4,
}
BLOCKED = refusal(400, code="moderation_blocked")
LIMITED = refusal(429, code="rate_limit_exceeded")
RETRY: dict[str, Any] = {"max_retries": 1, "retry_delay_seconds": 0.01}


def build(root: Path, prompts: tuple[str, ...] = ("a",), **changes: Any) -> OpenAIImageBackend:
    return make(root, [grant(p, f"job-{p}") for p in prompts], **WIDE | changes)


def reopened(backend: OpenAIImageBackend, root: Path) -> OpenAIImageBackend:
    """A second process on the same ledger file."""
    paths = ProjectPaths(root)
    ledger = CheckedImageLedger(paths, backend.settings)
    return OpenAIImageBackend(
        backend.settings, ledger, SecretLoader(paths), key_file=".secrets/x.key", verify=True
    )


async def generate(
    backend: Any, progress: OpenAIImageProgress, n: int, prompt: str = "a", **options: Any
) -> ImageCode | None:
    """The code of the failure, or ``None``."""
    try:
        await OpenAIImageGenerator(backend).generate(
            prompt, original_prompt=prompt, n=n, size="1024x1024", progress=progress, **options
        )
    except OpenAIImageError as error:
        assert error.debits == progress.debits
        return error.code
    return None


def rows(ledger: CheckedImageLedger) -> list[tuple[Any, ...]]:
    """State, outcome and picture digest of every row, in slot order for a single batch."""
    with ledger._transaction() as db:
        found = db.execute(
            "SELECT state, outcome, candidate_sha256 FROM openai_image_attempts "
            "ORDER BY job, ordinal"
        ).fetchall()
    return [tuple(row) for row in found]


def states(backend: OpenAIImageBackend) -> list[str]:
    return [row[0] for row in rows(backend.ledger)]


# Reservation


@pytest.mark.parametrize(
    ("changes", "used", "n", "code"),
    [
        ({"window__max_calls_per_job": 2}, 0, 3, ImageCode.JOB_CAP_EXHAUSTED),
        ({"window__max_calls": 4}, 2, 3, ImageCode.WINDOW_EXHAUSTED),
    ],
    ids=["job", "window"],
)
def test_batch_that_exceeds_a_cap_is_refused_as_a_whole(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, int],
    used: int,
    n: int,
    code: ImageCode,
) -> None:
    provider = Provider(monkeypatch)
    backend = build(tmp_path, ("a", "b"), **changes)
    other = next(g for g in backend.ledger.jobs.values() if g.job_id == "job-b")
    for ordinal in range(used):
        backend.ledger.debit(
            f"b{ordinal}", other, ordinal=ordinal, request_sha256="1" * 64, deadline=float("inf")
        )
    progress = OpenAIImageProgress()
    assert asyncio.run(generate(backend, progress, n)) is code
    assert (provider.requests, progress.debits, progress.dispatches) == ([], 0, 0)
    # Not even a released row of the refused batch exists.
    assert spent(backend) == len(rows(backend.ledger)) == used


def test_two_jobs_cannot_share_the_last_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(), reply())
    first = build(tmp_path, ("a", "b"), window__max_calls=3, window__max_calls_per_job=2)
    second = reopened(first, tmp_path)
    progress = [OpenAIImageProgress(), OpenAIImageProgress()]

    async def both() -> list[ImageCode | None]:
        return list(
            await asyncio.gather(
                generate(first, progress[0], 2, "a"), generate(second, progress[1], 2, "b")
            )
        )

    codes = asyncio.run(both())
    assert set(codes) == {None, ImageCode.WINDOW_EXHAUSTED}
    assert sorted(len(p.completed) for p in progress) == [0, 2]
    assert len(provider.requests) == spent(first) == 2


def test_restart_with_a_half_used_batch_sends_and_charges_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch)
    backend = build(tmp_path)
    ledger = backend.ledger
    (job,) = ledger.jobs.values()
    first, *_ = ledger.reserve(("x", "y", "z"), job, owner="o", prior=0, deadline=float("inf"))
    with ledger.spending(first):
        ledger.debit("sent", job, ordinal=0, request_sha256="1" * 64, deadline=float("inf"))
    # The process dies here. Nobody can prove any more which places were never used.
    again = reopened(backend, tmp_path)
    progress = OpenAIImageProgress()
    assert asyncio.run(generate(again, progress, 1)) is ImageCode.ALREADY_ATTEMPTED
    assert (provider.requests, progress.debits) == ([], 0)
    assert states(again) == ["dispatched", "reserved", "reserved"] and spent(again) == 3


def test_a_job_that_sent_nothing_returns_its_places_and_can_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply(), reply())
    backend = build(tmp_path)
    with monkeypatch.context() as broken:
        broken.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value=""))
        assert asyncio.run(generate(backend, OpenAIImageProgress(), 2)) is ImageCode.SETUP_REFUSED
    assert (provider.requests, spent(backend), states(backend)) == ([], 0, ["cancelled"] * 2)
    assert asyncio.run(generate(backend, OpenAIImageProgress(), 2)) is None
    assert spent(backend) == 2
    # A released row stays in the file, and a later opening accepts it.
    assert spent(reopened(backend, tmp_path)) == 2


# Overlap


@pytest.mark.parametrize("bound", [1, 2, 3])
def test_overlap_reaches_the_configured_bound_and_never_exceeds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bound: int
) -> None:
    active = peak = 0
    backend = build(tmp_path, candidate_concurrency=bound)

    async def drive() -> ImageCode | None:
        reached = asyncio.Event()

        async def enter(_: Any) -> Any:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            if active == bound:
                # Time for one request too many to show up.
                await asyncio.sleep(0.3)
                reached.set()
            await asyncio.wait_for(reached.wait(), HANG)
            active -= 1
            return reply()

        Provider(monkeypatch, *[enter] * 4)
        return await generate(backend, progress, 4)

    progress = OpenAIImageProgress()
    assert asyncio.run(drive()) is None
    assert (peak, len(progress.completed), spent(backend)) == (bound, 4, 4)


def test_one_at_a_time_settles_each_candidate_before_the_next_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path)
    seen: list[list[str]] = []

    async def look(_: Any) -> Any:
        seen.append(states(backend))
        return reply()

    Provider(monkeypatch, *[look] * 3)
    progress = OpenAIImageProgress()
    assert backend.settings.candidate_concurrency == 1
    assert asyncio.run(generate(backend, progress, 3)) is None
    assert seen == [
        ["dispatched", "reserved", "reserved"],
        ["closed", "dispatched", "reserved"],
        ["closed", "closed", "dispatched"],
    ]
    assert [item.evidence.debits for item in progress.completed] == [1, 2, 3]


def test_results_keep_their_slots_when_they_finish_in_reverse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path, candidate_concurrency=3)
    Provider(monkeypatch, *(reply(picture(colour=colour)) for colour in (10, 90, 170)))
    finished: list[int] = []
    run = backend.run

    async def drive() -> ImageCode | None:
        done = [asyncio.Event() for _ in range(4)]
        done[3].set()

        async def held(request: ImageRequest, **options: Any) -> ImageCandidate:
            result = await run(request, **options)
            digests = [row[2] for row in rows(backend.ledger)]
            slot = digests.index(result.evidence.candidate_sha256)
            await asyncio.wait_for(done[slot + 1].wait(), HANG)
            finished.append(slot)
            done[slot].set()
            return result

        monkeypatch.setattr(backend, "run", held)
        return await generate(backend, progress, 3)

    progress = OpenAIImageProgress()
    assert asyncio.run(drive()) is None
    assert finished == [2, 1, 0] and progress.slots == (0, 1, 2)
    assert [item.evidence.candidate_sha256 for item in progress.completed] == [
        row[2] for row in rows(backend.ledger)
    ]
    assert [item["slot"] for item in progress.evidence()] == [0, 1, 2]


# Failure, cancellation and deadline


def test_a_failure_keeps_the_sibling_on_the_wire_and_releases_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path, candidate_concurrency=2)

    async def drive() -> ImageCode | None:
        both = asyncio.Barrier(2)

        async def fail(_: Any) -> Any:
            await asyncio.wait_for(both.wait(), HANG)
            return BLOCKED

        async def finish_later(_: Any) -> Any:
            await asyncio.wait_for(both.wait(), HANG)
            async with asyncio.timeout(HANG):
                while "moderation_blocked" not in [row[1] for row in rows(backend.ledger)]:
                    await asyncio.sleep(0.02)
            await asyncio.sleep(0.1)
            return reply()

        provider = Provider(monkeypatch, fail, finish_later)
        code = await generate(backend, progress, 4)
        assert len(provider.requests) == 2
        return code

    progress = OpenAIImageProgress()
    assert asyncio.run(drive()) is ImageCode.MODERATION_BLOCKED
    assert (len(progress.completed), progress.debits, progress.dispatches) == (1, 2, 2)
    assert states(backend) == ["closed", "closed", "cancelled", "cancelled"]
    assert spent(backend) == 2
    assert asyncio.run(generate(backend, OpenAIImageProgress(), 1)) is ImageCode.ALREADY_ATTEMPTED


def test_durable_cancellation_stops_only_what_is_unsent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path, candidate_concurrency=2)
    cancelled = False

    async def drive() -> ImageCode | None:
        both = asyncio.Barrier(2)

        async def cancel(_: Any) -> Any:
            nonlocal cancelled
            await asyncio.wait_for(both.wait(), HANG)
            cancelled = True
            return reply()

        provider = Provider(monkeypatch, cancel, cancel)
        code = await generate(backend, progress, 3, cancelled=lambda: cancelled)
        assert len(provider.requests) == 2
        return code

    progress = OpenAIImageProgress()
    assert asyncio.run(drive()) is ImageCode.CANCELLED
    assert (len(progress.completed), progress.debits, spent(backend)) == (2, 2, 2)
    assert states(backend) == ["closed", "closed", "cancelled"]


@pytest.mark.parametrize("cause", ["sibling", "durable"])
def test_a_stop_between_a_debit_and_its_send_keeps_the_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    backend = build(tmp_path, candidate_concurrency=2)
    debit, run = backend.ledger.debit, backend.run
    committed = threading.Event()
    requests: list[ImageRequest] = []
    debits: list[str] = []
    cancelled = False

    def held(call_id: str, *args: Any, **kwargs: Any) -> None:
        debit(call_id, *args, **kwargs)
        debits.append(call_id)
        if len(debits) == 2:
            # This debit is committed. Its send waits until the job has been stopped.
            committed.set()
            until = time.monotonic() + HANG
            stopped = requests[0].cancelled
            assert stopped is not None
            while not stopped() and time.monotonic() < until:
                time.sleep(0.01)

    async def seen(request: ImageRequest, **options: Any) -> ImageCandidate:
        requests.append(request)
        return await run(request, **options)

    async def first(_: Any) -> Any:
        nonlocal cancelled
        assert await asyncio.to_thread(committed.wait, HANG)
        cancelled = cause == "durable"
        return reply() if cancelled else BLOCKED

    monkeypatch.setattr(backend.ledger, "debit", held)
    monkeypatch.setattr(backend, "run", seen)
    provider = Provider(monkeypatch, first, reply())
    progress = OpenAIImageProgress()
    code = asyncio.run(generate(backend, progress, 2, cancelled=lambda: cancelled))
    # A committed debit stays charged although its request never left.
    assert (len(provider.requests), progress.dispatches, progress.debits) == (1, 1, 2)
    assert (states(backend), spent(backend)) == (["closed"] * 2, 2)
    assert (code, len(progress.completed)) == {
        "sibling": (ImageCode.MODERATION_BLOCKED, 0),
        "durable": (ImageCode.CANCELLED, 1),
    }[cause]


@pytest.mark.parametrize(
    ("signal", "code"),
    [
        ("cancelled", ImageCode.CANCELLED),
        ("stopped", ImageCode.CANCELLED),
        ("transfer_opt_in", ImageCode.FORBIDDEN),
    ],
)
def test_every_stop_signal_is_read_again_after_the_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signal: str, code: ImageCode
) -> None:
    provider = Provider(monkeypatch)
    backend = make(tmp_path, [EDIT])
    debit = backend.ledger.debit
    committed = False

    def commit(*args: Any, **kwargs: Any) -> None:
        nonlocal committed
        debit(*args, **kwargs)
        committed = True

    monkeypatch.setattr(backend.ledger, "debit", commit)
    # Consent ends at the commit. The other two signals begin there.
    probe = (lambda: not committed) if signal == "transfer_opt_in" else (lambda: committed)
    request = replace(ASK_EDIT, **{signal: probe})
    with pytest.raises(OpenAIImageError) as caught:
        asyncio.run(backend.run(request))
    assert (caught.value.code, caught.value.debits, caught.value.dispatched) == (code, 1, False)
    assert (provider.requests, spent(backend)) == ([], 1)


def test_a_cancelled_worker_stops_the_queued_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path, candidate_concurrency=2)
    progress = OpenAIImageProgress()

    async def drive() -> tuple[ImageCode | None, int]:
        both = asyncio.Barrier(2)

        async def vanish(_: Any) -> Any:
            await asyncio.wait_for(both.wait(), HANG)
            raise asyncio.CancelledError

        async def finish_later(_: Any) -> Any:
            await asyncio.wait_for(both.wait(), HANG)
            async with asyncio.timeout(HANG):
                while "cancelled" not in [row[1] for row in rows(backend.ledger)]:
                    await asyncio.sleep(0.02)
            return reply()

        provider = Provider(monkeypatch, vanish, finish_later, reply(), reply())
        return await generate(backend, progress, 4), len(provider.requests)

    assert asyncio.run(drive()) == (ImageCode.CANCELLED, 2)
    assert (len(progress.completed), progress.debits, spent(backend)) == (1, 2, 2)
    assert states(backend) == ["closed", "closed", "cancelled", "cancelled"]


def test_an_already_cancelled_job_reserves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch)
    backend = build(tmp_path)
    code = asyncio.run(generate(backend, OpenAIImageProgress(), 2, cancelled=lambda: True))
    assert code is ImageCode.CANCELLED and rows(backend.ledger) == []


@pytest.mark.parametrize("stage", ["reserving", "sending"])
def test_a_caller_that_leaves_gets_back_only_unsent_places(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    backend = build(tmp_path, candidate_concurrency=2)
    progress = OpenAIImageProgress()

    async def drive() -> int:
        reached = asyncio.Event()
        loop = asyncio.get_running_loop()
        both = asyncio.Barrier(2)

        async def hang(_: Any) -> Any:
            await both.wait()
            reached.set()
            await asyncio.Event().wait()

        provider = Provider(monkeypatch, hang, hang)
        if stage == "reserving":
            reserve = backend.ledger.reserve

            def slow(*args: Any, **kwargs: Any) -> Any:
                result = reserve(*args, **kwargs)
                loop.call_soon_threadsafe(reached.set)
                # The rows are committed while the caller leaves.
                time.sleep(0.2)
                return result

            monkeypatch.setattr(backend.ledger, "reserve", slow)
        task = asyncio.create_task(generate(backend, progress, 3))
        await asyncio.wait_for(reached.wait(), HANG)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert backend._slots.idle
        return len(provider.requests)

    sends = asyncio.run(drive())
    expected = {
        "reserving": ["cancelled"] * 3,
        "sending": ["closed", "closed", "cancelled"],
    }[stage]
    assert states(backend) == expected
    assert sends == spent(backend) == progress.debits == expected.count("closed")


def test_a_passed_deadline_stops_the_next_candidate_without_a_debit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(monkeypatch, reply())
    backend = build(tmp_path)
    progress = OpenAIImageProgress()

    def clock() -> float:
        # Only the generator's clock moves, once the first candidate is there.
        return time.monotonic() + (1000.0 if progress.completed else 0.0)

    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=clock))
    deadline = time.monotonic() + 900.0
    assert asyncio.run(generate(backend, progress, 2, deadline=deadline)) is ImageCode.TIMED_OUT
    assert (len(progress.completed), len(provider.requests), spent(backend)) == (1, 1, 1)
    assert states(backend) == ["closed", "cancelled"]


def test_a_job_without_time_reserves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch)
    backend = build(tmp_path)
    late = time.monotonic() - 1.0
    assert (
        asyncio.run(generate(backend, OpenAIImageProgress(), 2, deadline=late))
        is ImageCode.TIMED_OUT
    )
    assert rows(backend.ledger) == []


def test_an_unexpected_error_is_raised_after_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch, reply())
    backend = build(tmp_path)
    progress = OpenAIImageProgress()

    def unreadable() -> bool:
        if progress.completed:
            raise RuntimeError("test-owned read failure")
        return False

    with pytest.raises(RuntimeError, match="test-owned"):
        asyncio.run(generate(backend, progress, 2, cancelled=unreadable))
    assert len(progress.completed) == 1 and states(backend) == ["closed", "cancelled"]


def test_a_worker_that_is_cancelled_alone_is_no_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path)

    async def vanish(*_: Any, **__: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(backend, "run", vanish)
    assert asyncio.run(generate(backend, OpenAIImageProgress(), 2)) is ImageCode.CANCELLED
    assert states(backend) == ["cancelled"] * 2


def test_a_refused_release_keeps_the_places_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Provider(monkeypatch, BLOCKED)
    backend = build(tmp_path)

    def busy(*_: Any, **__: Any) -> int:
        raise LedgerError("test-owned busy ledger")

    monkeypatch.setattr(backend.ledger, "release", busy)
    code = asyncio.run(generate(backend, OpenAIImageProgress(), 2))
    assert code is ImageCode.MODERATION_BLOCKED
    assert states(backend) == ["closed", "reserved"] and spent(backend) == 2


# Retries share the caps


@pytest.mark.parametrize(
    ("bound", "cap", "sends", "kept", "code"),
    [
        (2, 3, 3, 2, None),
        # No free place: the retry uses the one of the unsent second candidate.
        (1, 2, 2, 1, ImageCode.JOB_CAP_EXHAUSTED),
        # Both places are sent, so nothing is left for the retry.
        (2, 2, 2, 1, ImageCode.JOB_CAP_EXHAUSTED),
    ],
    ids=["free-place", "place-of-an-unsent-sibling", "no-place"],
)
def test_a_retry_never_exceeds_the_shared_cap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bound: int,
    cap: int,
    sends: int,
    kept: int,
    code: ImageCode | None,
) -> None:
    changes = {"candidate_concurrency": bound, "window__max_calls_per_job": cap}
    backend = build(tmp_path, **changes | RETRY)

    async def drive() -> tuple[ImageCode | None, int]:
        everyone = asyncio.Barrier(bound)

        async def limit(_: Any) -> Any:
            await asyncio.wait_for(everyone.wait(), HANG)
            return LIMITED

        async def deliver(_: Any) -> Any:
            if len(provider.requests) <= bound:
                await asyncio.wait_for(everyone.wait(), HANG)
            return reply()

        provider = Provider(monkeypatch, limit, deliver, deliver)
        return await generate(backend, progress, 2), len(provider.requests)

    progress = OpenAIImageProgress()
    assert asyncio.run(drive()) == (code, sends)
    assert (len(progress.completed), progress.debits, spent(backend)) == (kept, sends, sends)
    assert "reserved" not in states(backend)


def test_retry_names_the_cap_that_cost_the_sibling_its_place(tmp_path: Path) -> None:
    for name, changes, error in (
        ("job", {"window__max_calls_per_job": 2}, JobCapError),
        ("window", {"window__max_calls": 3, "window__max_calls_per_job": 3}, WindowExhaustedError),
    ):
        (tmp_path / name).mkdir()
        ledger = build(tmp_path / name, ("a", "b"), **changes).ledger
        jobs = {item.job_id: item for item in ledger.jobs.values()}
        job, far = jobs["job-a"], float("inf")
        rest: dict[str, Any] = {"ordinal": 0, "request_sha256": "1" * 64, "deadline": far}
        ledger.debit("other", jobs["job-b"], **rest)
        first, second = ledger.reserve(("x", "y"), job, owner="o", prior=0, deadline=far)
        with ledger.spending(first):
            ledger.debit("sent", job, **rest)
            ledger.debit("retry", job, **rest)
            with pytest.raises(error):
                ledger.debit("retry-2", job, **rest)
        with ledger.spending(second), pytest.raises(error):
            ledger.debit("late", job, **rest)
        assert ledger.attempts("job-a") == 2


def test_a_place_is_used_once_and_never_after_its_release(tmp_path: Path) -> None:
    ledger = build(tmp_path, ("a", "b")).ledger
    jobs = {item.job_id: item for item in ledger.jobs.values()}
    job, far = jobs["job-a"], float("inf")
    rest: dict[str, Any] = {"ordinal": 0, "request_sha256": "1" * 64, "deadline": far}
    first, second = ledger.reserve(("x", "y"), job, owner="o", prior=0, deadline=far)
    with pytest.raises(DuplicateAttemptError):
        ledger.reserve(("z",), job, owner="o", prior=0, deadline=far)
    with ledger.spending(first), pytest.raises(LedgerError):
        # Another job cannot spend this place.
        ledger.debit("foreign", jobs["job-b"], **rest)
    with ledger.spending(first):
        ledger.debit("sent", job, **rest)
    assert ledger.release(("x", "sent", "y"), job, owner="o") == 1
    with ledger.spending(second), pytest.raises(DuplicateAttemptError):
        ledger.debit("late", job, **rest)
    assert ledger.attempts("job-a") == 1
    for call_ids, owner in (((), "o"), (("z",), "")):
        with pytest.raises(LedgerError):
            ledger.reserve(call_ids, job, owner=owner, prior=1, deadline=far)


def test_only_the_owning_job_and_batch_can_release_a_place(tmp_path: Path) -> None:
    backend = build(tmp_path, ("a", "b"))
    ledger, peer = backend.ledger, reopened(backend, tmp_path).ledger
    jobs = {item.job_id: item for item in ledger.jobs.values()}
    job, far = jobs["job-a"], float("inf")
    ledger.reserve(("x", "y"), job, owner="secret", prior=0, deadline=far)
    with peer._transaction() as db:
        found = db.execute("SELECT call_id, owner FROM openai_image_attempts").fetchall()
    call_ids = [row[0] for row in found]
    # What a peer can read in the file, and the right secret for another job, prove nothing.
    for grant_, owner in (
        (job, ""),
        (job, "other"),
        (job, str(found[0][1])),
        (jobs["job-b"], "secret"),
    ):
        assert peer.release(call_ids, grant_, owner=owner) == 0
    assert (states(backend), spent(backend)) == (["reserved"] * 2, 2)
    # The secret is the proof, not the handle that made the reservation.
    assert peer.release(call_ids, job, owner="secret") == 2
    assert (states(backend), spent(backend)) == (["cancelled"] * 2, 0)


def test_a_retry_takes_no_place_of_another_batch(tmp_path: Path) -> None:
    backend = build(tmp_path)
    ledger, peer = backend.ledger, reopened(backend, tmp_path).ledger
    (job,) = ledger.jobs.values()
    far = float("inf")
    rest: dict[str, Any] = {"ordinal": 0, "request_sha256": "1" * 64, "deadline": far}
    ledger.reserve(("x", "y"), job, owner="first", prior=0, deadline=far)
    place, _ = peer.reserve(("p", "q"), job, owner="second", prior=2, deadline=far)
    with peer.spending(place):
        peer.debit("sent", job, **rest)
        peer.debit("retry", job, **rest)
        with pytest.raises(JobCapError):
            peer.debit("retry-2", job, **rest)
    assert states(backend) == ["reserved", "reserved", "dispatched", "dispatched"]


def test_a_peer_cannot_return_the_unsent_place_of_a_running_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = build(tmp_path)
    peer = reopened(backend, tmp_path).ledger
    (job,) = peer.jobs.values()
    returned: list[int] = []

    async def meddle(_: Any) -> Any:
        with peer._transaction() as db:
            found = db.execute(
                "SELECT call_id, owner FROM openai_image_attempts WHERE state='reserved'"
            ).fetchall()
        returned.extend(peer.release([row[0]], job, owner=row[1]) for row in found)
        return reply()

    provider = Provider(monkeypatch, meddle, reply())
    progress = OpenAIImageProgress()
    assert asyncio.run(generate(backend, progress, 2)) is None
    assert returned == [0]
    assert len(progress.completed) == len(provider.requests) == spent(backend) == 2


# Property: real generator and ledger, labelled double of the backend


def doubled_evidence(call_id: str) -> ImageEvidence:
    values: dict[str, Any] = {item.name: "double" for item in fields(ImageEvidence)}
    return ImageEvidence(**values | {"call_id": call_id})


class ScriptedBackend:
    """Labelled double. It debits like the backend and ends each attempt as the script says."""

    def __init__(self, root: Path, script: list[str], **changes: Any) -> None:
        raw = block(**WIDE | changes)
        self.settings = approve(root, raw, [grant("a", "job-a")])
        self.ledger = CheckedImageLedger(ProjectPaths(root), self.settings)
        self.script = iter(script)
        self.sent = self.active = self.peak = 0

    def registered(self, *_: str) -> Any:
        return next(iter(self.ledger.jobs.values()))

    async def run(self, request: ImageRequest, *, timeout: float | None) -> ImageCandidate:
        assert timeout is None and request.cancelled is not None and request.on_debit is not None
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            for attempt in range(self.settings.max_retries + 1):
                step = next(self.script, "ok")
                if step == "refused":
                    raise OpenAIImageError(ImageCode.INPUT_INVALID)
                call_id = f"call-{self.sent}-{id(request)}-{attempt}"
                if request.cancelled():
                    raise OpenAIImageError(ImageCode.CANCELLED)
                try:
                    await asyncio.to_thread(
                        self.ledger.debit,
                        call_id,
                        self.registered(),
                        ordinal=attempt,
                        request_sha256="1" * 64,
                        deadline=float("inf"),
                    )
                except LedgerError as error:
                    raise OpenAIImageError(module._as_stop(error).code) from None
                self.sent += 1
                request.on_debit(attempt + 1)
                await asyncio.sleep(0)
                if step != "ambiguous":
                    self.ledger.close_attempt(call_id, step)
                if step == "ok":
                    return ImageCandidate(b"double", doubled_evidence(call_id))
                if step != "limited":
                    raise OpenAIImageError(ImageCode.PROVIDER_FAILED)
            raise OpenAIImageError(ImageCode.RATE_LIMITED)
        finally:
            self.active -= 1


@settings(max_examples=40, deadline=None)
@given(
    n=st.integers(1, 5),
    cap=st.integers(1, 6),
    window=st.integers(1, 6),
    bound=st.integers(1, 4),
    retries=st.integers(0, 2),
    script=st.lists(
        st.sampled_from(["ok", "ok", "ok", "limited", "failed", "ambiguous", "refused"]),
        max_size=8,
    ),
)
def test_charged_calls_are_the_sent_ones_and_never_exceed_a_cap(
    tmp_path_factory: pytest.TempPathFactory,
    n: int,
    cap: int,
    window: int,
    bound: int,
    retries: int,
    script: list[str],
) -> None:
    cap = min(cap, window)
    backend = ScriptedBackend(
        tmp_path_factory.mktemp("batch"),
        script,
        window__max_calls=window,
        window__max_calls_per_job=cap,
        candidate_concurrency=bound,
        max_retries=min(retries, cap - 1),
    )
    progress = OpenAIImageProgress()
    code = asyncio.run(generate(backend, progress, n))
    found = [row[0] for row in rows(backend.ledger)]
    charged = len(found) - found.count("cancelled")
    assert "reserved" not in found
    assert charged == backend.sent == progress.debits <= cap
    assert backend.ledger.remaining() == window - charged
    assert backend.peak <= min(bound, n)
    assert (code is None) == (len(progress.completed) == n)
    assert progress.slots == tuple(sorted(progress.slots)) and set(progress.slots) <= set(range(n))
    if n > cap:
        assert (code, found) == (ImageCode.JOB_CAP_EXHAUSTED, [])


# The normal job entry


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("bound", "failing", "labels", "ending"),
    [
        (1, None, (47, 48), "returned"),
        (1, 1, (47,), "returned"),
        (1, 1, (47,), "salvaged"),
        (2, 0, (48,), "returned"),
        (2, 0, (48,), "salvaged"),
    ],
)
async def test_a_chunk_carries_the_labels_of_the_slots_it_holds(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    bound: int,
    failing: int | None,
    labels: tuple[int, ...],
    ending: str,
) -> None:
    Provider(monkeypatch, reply(), reply())
    harness = OpenAIHarness(project_tmp, candidate_concurrency=bound)
    backend, run = harness.backend, harness.backend.run
    delivered, waiting = asyncio.Event(), asyncio.Event()

    def running_slot() -> int:
        place = ledger_module._RESERVATION.get()
        assert place is not None
        with backend.ledger._transaction() as db:
            found = db.execute("SELECT call_id FROM openai_image_attempts ORDER BY ordinal")
            return [row[0] for row in found.fetchall()].index(place.call_id)

    async def scripted(request: ImageRequest, **options: Any) -> ImageCandidate:
        if running_slot() != failing:
            result = await run(request, **options)
            delivered.set()
            return result
        await asyncio.wait_for(delivered.wait(), HANG)
        waiting.set()
        if ending == "salvaged":
            await asyncio.Event().wait()
        raise OpenAIImageError(ImageCode.MODERATION_BLOCKED)

    monkeypatch.setattr(backend, "run", scripted)
    chunks: list[Any] = []
    records: list[dict[str, Any]] = []
    context = replace(_context(), salvage=chunks.append, cloud_record=records.append)
    job = asyncio.create_task(
        harness.production.generate_call(context, GenerationCall(47, 2), PAIR, [])
    )
    if ending == "salvaged":
        await asyncio.wait_for(waiting.wait(), HANG)
        # One turn of the loop lets the finished sibling record its candidate.
        await asyncio.sleep(0.1)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
    else:
        chunks.append(await job)
    ((chunk,), (record,)) = chunks, records
    assert chunk.seeds == labels
    assert [47 + item["slot"] for item in record["candidates"]] == list(labels)
    assert len(chunk.images) == len(chunk.sha256s) == len(labels)


@pytest.mark.asyncio
async def test_a_pipeline_job_sends_its_candidates_together(
    project_tmp: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = asyncio.Barrier(2)

    def meeting(colour: int) -> Callable[[Any], Any]:
        async def meet(_: Any) -> Any:
            await asyncio.wait_for(both.wait(), HANG)
            return reply(picture(colour=colour))

        return meet

    provider = Provider(monkeypatch, meeting(10), meeting(200))
    harness = OpenAIHarness(project_tmp, candidate_concurrency=2)
    job = await harness.run(tmp_path, n=2)
    assert job.state is State.COMPLETED, job.record
    (entry,) = job.record["cloud_generation"]
    assert (entry["outcome"], entry["ledger_debits"], entry["dispatched_calls"]) == (
        "completed",
        2,
        2,
    )
    assert [item["slot"] for item in entry["candidates"]] == [0, 1]
    assert len(provider.requests) == spent(harness.backend) == 2
