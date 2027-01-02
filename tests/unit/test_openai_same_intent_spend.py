"""What one OpenAI rewrite with its same-intent check may spend (R-261, R-267).

Invariant: with the check on, a job books at most one rewrite send and one judge send, and books
none unless the ledger can hold both. The enhancer, provider, SDK and SQLite ledger are real; the
HTTP transport is a double.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Any

import httpx2
import pytest

from image_correction.config import ResolvedRuntimeSettings
from image_correction.openai_vlm_ledger import (
    CallsExhaustedError,
    CheckHold,
    DollarsExhaustedError,
    JobLimitError,
    LedgerError,
    OpenAILedger,
    maximum_cost,
)
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.openai_vlm_settings import (
    AttemptIdentity,
    CallAdmission,
    OpenAIVlmSettings,
    Role,
    registered_stage,
)
from image_correction.paths import ProjectPaths
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_openai_audit_enhancement import (
    EQUIVALENT,
    ORIGINAL,
    SAME_INTENT_REWRITE,
    _pad_openai,
    candidate_payload,
    digest,
    enhanced,
    judge,
    judge_settings,
    profile,
    response,
    rewritten,
)

pytestmark = pytest.mark.usefixtures("no_network")

REWRITE: Role = "prompt_enhancement"
# Test-only bound of a hold that must outlive the test.
LONG = 600.0
NO_SLOT = "openai_enhancement_budget_exhausted"
RATE_LIMITED = "openai_enhancement_rate_limited"
FAILED = "openai_enhancement_provider_failure"


def ledger_rows(configured: ResolvedRuntimeSettings, table: str = "openai_attempts") -> int:
    block = configured.settings.openai_vlm
    assert block is not None
    path = configured.project_paths.root / block.ledger.path
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path)) as connection:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def spend(
    root: Path,
    *,
    retries: int = 0,
    role_limit: int = 4,
    usd: float | None = None,
    check: bool = True,
) -> ResolvedRuntimeSettings:
    def changes(raw: dict[str, Any]) -> None:
        block = raw["openai_vlm"]
        block["max_retries"] = retries
        # Wide enough for every retry, so only the limit under test can refuse.
        block["window"]["max_calls_per_job"] = 100
        block["window"]["role_limits"][REWRITE] = role_limit
        if usd is not None:
            block["window"]["max_window_usd"] = usd
        raw["vlm"]["enhancement"]["same_intent"]["enabled"] = check

    return judge_settings(root, more=changes)


def second_pair() -> list[Any]:
    """A later job's replies. The ledger refuses a response id that it has already settled."""
    return [rewritten() | {"id": "second-rewrite"}, judge(envelope={"id": "second-check"})]


FAILURES: dict[str, tuple[Any, str | None, str]] = {
    "429_with_advice": (429, "0", RATE_LIMITED),
    "429_without_advice": (429, None, RATE_LIMITED),
    "500": (500, "0", FAILED),
    "503": (503, "0", FAILED),
    "timeout": (httpx2.ReadTimeout("late"), "0", "refused_deadline_exceeded"),
    "connection": (httpx2.ConnectError("down"), "0", FAILED),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1, 2])
@pytest.mark.parametrize("failure", FAILURES)
@pytest.mark.parametrize("stage", ["rewrite", "judge"])
async def test_a_failed_stage_of_the_checked_rewrite_is_never_sent_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str, failure: str, retries: int
) -> None:
    configured = spend(tmp_path, retries=retries)
    sample, advice, reason = FAILURES[failure]
    good = [rewritten(), judge()]
    replies = [sample, *good] if stage == "rewrite" else [good[0], sample, good[1]]
    result, calls, _ = await enhanced(configured, monkeypatch, replies, advice=advice)
    sends = 1 if stage == "rewrite" else 2
    assert result.enhanced_prompt is None and result.lineage["reason"] == reason
    assert (result.lineage["calls"], result.lineage["verification_calls"]) == (1, sends - 1)
    assert len(calls) == sends and ledger_rows(configured) == sends
    assert ledger_rows(configured, "openai_check_holds") == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1, 2])
@pytest.mark.parametrize("stage", ["rewrite", "extraction"])
async def test_without_the_check_each_call_keeps_the_configured_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str, retries: int
) -> None:
    configured = spend(tmp_path, retries=retries, check=False)
    _, rendered, payload = candidate_payload(EQUIVALENT)
    good = [
        rewritten(EQUIVALENT),
        response(_pad_openai(payload, rendered.response_schema), chat=False),
    ]
    # One 429 more than the retries of one call can absorb.
    limited = [429] * retries
    replies = [*limited, *good] if stage == "rewrite" else [good[0], *limited, good[1]]
    result, calls, _ = await enhanced(configured, monkeypatch, replies)
    assert result.enhanced_prompt == EQUIVALENT, result.lineage["reason"]
    assert len(calls) == ledger_rows(configured) == 2 + retries

    before = len(calls)
    result, calls, _ = await enhanced(
        configured, monkeypatch, [429] * (retries + 1), request_id="job-2"
    )
    assert result.lineage["reason"] == RATE_LIMITED
    assert len(calls) == retries + 1 and ledger_rows(configured) == before + retries + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("free", [0, 1, 2, 3])
async def test_a_job_that_cannot_pay_its_check_sends_no_rewrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, free: int
) -> None:
    """A second job for the same admitted original finds ``free`` slots of the role left."""
    configured = spend(tmp_path, role_limit=2 + free)
    first, _, _ = await enhanced(configured, monkeypatch, [rewritten(), judge()])
    assert first.enhanced_prompt == SAME_INTENT_REWRITE
    second, calls, _ = await enhanced(configured, monkeypatch, second_pair(), request_id="job-2")
    paid = free >= 2
    assert second.enhanced_prompt == (SAME_INTENT_REWRITE if paid else None)
    assert second.lineage["reason"] == ("same_intent_verified" if paid else NO_SLOT)
    assert second.lineage["calls"] == second.lineage["verification_calls"] == int(paid)
    assert len(calls) == (2 if paid else 0) and ledger_rows(configured) == 2 + len(calls)


@pytest.mark.asyncio
@pytest.mark.parametrize(("halves", "sends"), [(1, 0), (3, 0), (5, 2)])
async def test_the_dollar_window_must_hold_the_rewrite_and_its_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, halves: int, sends: int
) -> None:
    """``halves`` of one reservation: below one call, between one and two, and above two."""
    block = spend(tmp_path / "price").settings.openai_vlm
    assert block is not None
    usd = float(maximum_cost(block, 2048) * halves / 2)
    configured = spend(tmp_path / "run", usd=usd)
    result, calls, _ = await enhanced(configured, monkeypatch, [rewritten(), judge()])
    assert result.lineage["reason"] == ("same_intent_verified" if sends else NO_SLOT)
    assert len(calls) == ledger_rows(configured) == sends


@pytest.mark.asyncio
@pytest.mark.parametrize(("role_limit", "winners"), [(2, 1), (3, 1), (4, 2)])
async def test_racing_jobs_never_leave_a_paid_rewrite_without_its_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role_limit: int, winners: int
) -> None:
    configured = spend(tmp_path, role_limit=role_limit)
    together = asyncio.Barrier(2)
    complete = OpenAIVlmProvider.complete
    arrived: set[str] = set()

    async def raced(self: OpenAIVlmProvider, *args: Any, **kwargs: Any) -> Any:
        # Both jobs stand at their first paid call before either of them books it.
        if kwargs["job_id"] not in arrived:
            arrived.add(kwargs["job_id"])
            await together.wait()
        return await complete(self, *args, **kwargs)

    monkeypatch.setattr(OpenAIVlmProvider, "complete", raced)
    answer = judge()

    def either(body: dict[str, Any]) -> dict[str, Any]:
        shape = body["text"]["format"]["schema"]["properties"]
        found: dict[str, Any] = answer(body) if "verdict" in shape else rewritten()
        return found

    replies = [either] * 4
    results = await asyncio.gather(
        *(enhanced(configured, monkeypatch, replies, request_id=job) for job in ("a", "b"))
    )
    lineages = [result.lineage for result, _, _ in results]
    assert sorted(item["reason"] for item in lineages) == sorted(
        ["same_intent_verified"] * winners + [NO_SLOT] * (2 - winners)
    )
    assert all(item["calls"] == item["verification_calls"] for item in lineages)
    assert ledger_rows(configured) == 4 - len(replies) == 2 * winners


@pytest.mark.asyncio
@pytest.mark.parametrize("end", ["refused", "unchanged", "cancelled"])
async def test_a_job_that_ends_without_its_check_frees_the_held_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    configured = spend(tmp_path, role_limit=3)
    running: list[asyncio.Task[Any]] = []

    def cancel(_: dict[str, Any]) -> dict[str, Any]:
        assert ledger_rows(configured, "openai_check_holds") == 1
        running[0].cancel()
        return rewritten()

    reply = {"refused": 429, "unchanged": rewritten(ORIGINAL), "cancelled": cancel}[end]
    running.append(asyncio.create_task(enhanced(configured, monkeypatch, [reply])))
    if end == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await running[0]
    else:
        await running[0]
    assert ledger_rows(configured) == 1
    assert ledger_rows(configured, "openai_check_holds") == 0
    # The two slots left carry a whole second job.
    second, calls, _ = await enhanced(configured, monkeypatch, second_pair(), request_id="job-2")
    assert second.enhanced_prompt == SAME_INTENT_REWRITE and len(calls) == 2


OTHER = "A second admitted prompt."
CALL_TOKENS = 2048
CHECK_TOKENS = 173


class Window:
    """Ledgers of two processes over one file, for two admitted prompts."""

    def __init__(self, root: Path, *, role: int, job: int, window: int, usd: Fraction) -> None:
        raw = profile()["openai_vlm"]
        raw["max_retries"] = 0
        del raw["planner"]  # It belongs to the planner role, which this window does not list.
        raw["window"].update(
            role_limits={"concept_select": role, REWRITE: role},
            max_calls_per_job=job,
            max_window_calls=window,
            max_window_usd=float(usd),
        )
        block = OpenAIVlmSettings.model_validate(raw)
        jobs = [{"mode": "generate", "original_sha256": digest(item)} for item in (ORIGINAL, OTHER)]
        roles = ["concept_select", REWRITE]
        manifest = {
            "schema": "openai-vlm-jobs-v2",
            "authorizing_decision": block.window.authorizing_decision,
            "limits": {
                "variants": [block.grant_sha256],
                "grants": [
                    item | {"roles": roles, "parent": None, "transfers": []} for item in jobs
                ],
            },
            "jobs": jobs,
        }
        data = json.dumps(manifest).encode()
        target = root / block.window.job_manifest_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        raw["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
        self.block = OpenAIVlmSettings.model_validate(raw)
        self.paths = ProjectPaths(root)
        self.ledger = self.open()

    def open(self, role: Role = REWRITE) -> OpenAILedger:
        return OpenAILedger(self.paths, self.block, stage=registered_stage(role, "generate"))

    def book(
        self,
        name: str,
        *,
        role: Role = REWRITE,
        text: str = ORIGINAL,
        hold: CheckHold | None = None,
        output: int = CALL_TOKENS,
    ) -> None:
        admission = CallAdmission(role=role, mode="generate", original_sha256=digest(text))
        identity = AttemptIdentity(
            admission=admission, logical_id=name, ordinal=0, deadline=time.monotonic() + LONG
        )
        self.open(role).dispatch(
            f"{name}-0",
            f"job-{digest(text)}",
            digest(text),
            "1" * 64,
            None,
            output,
            name,
            identity,
            check_hold=hold,
        )

    def rows(self) -> tuple[int, int]:
        with self.ledger._transaction() as db:
            paid = db.execute("SELECT COUNT(*) FROM openai_attempts").fetchone()[0]
            held = db.execute("SELECT COUNT(*) FROM openai_check_holds").fetchone()[0]
        return int(paid), int(held)


def hold_of(name: str, seconds: float = LONG, output: int = CHECK_TOKENS) -> CheckHold:
    return CheckHold(name, output, time.monotonic() + seconds)


def window_with(root: Path, limit: str, free: int) -> tuple[Window, type[LedgerError]]:
    """A window where only ``limit`` is short: ``free`` calls of it are left."""
    wide = Fraction(100)
    if limit == "role":
        made = Window(root, role=2 + free, job=50, window=90, usd=wide)
        for index in range(2):
            made.book(f"old-{index}")
        return made, JobLimitError
    if limit == "job":
        made = Window(root, role=4, job=4 + free, window=90, usd=wide)
        for index in range(4):
            made.book(f"old-{index}", role="concept_select")
        return made, JobLimitError
    if limit == "window":
        made = Window(root, role=4, job=4, window=4 + free, usd=wide)
        for index in range(4):
            made.book(f"old-{index}", text=OTHER)
        return made, CallsExhaustedError
    price = maximum_cost(OpenAIVlmSettings.model_validate(profile()["openai_vlm"]), CALL_TOKENS)
    made = Window(root, role=8, job=50, window=90, usd=price * free + price / 2)
    return made, DollarsExhaustedError


@pytest.mark.parametrize("free", [0, 1, 2, 3])
@pytest.mark.parametrize("limit", ["role", "job", "window", "usd"])
def test_every_limit_admits_the_pair_or_nothing_and_keeps_the_held_slot(
    tmp_path: Path, limit: str, free: int
) -> None:
    window, error = window_with(tmp_path, limit, free)
    paid, _ = window.rows()
    before = window.ledger.capacity()
    hold = hold_of("check")
    if free < 2:
        with pytest.raises(error) as refused:
            window.book("rewrite", hold=hold)
        assert refused.type is error
        assert window.rows() == (paid, 0) and window.ledger.capacity() == before
        return
    window.book("rewrite", hold=hold)
    assert window.rows() == (paid + 1, 1)
    after = window.ledger.capacity()
    assert before.remaining_calls - after.remaining_calls == 2
    assert before.remaining_usd - after.remaining_usd == (
        maximum_cost(window.block, CALL_TOKENS) + maximum_cost(window.block, CHECK_TOKENS)
    )
    # Another call gets only what is free beside the held slot. The check is always paid.
    for index in range(free - 2):
        window.book(f"other-{index}")
    with pytest.raises(error):
        window.book("late")
    demand = {("generate", digest(ORIGINAL)): (1, CALL_TOKENS)}
    with pytest.raises(error):
        window.ledger.require_batch_capacity(demand)  # type: ignore[arg-type]
    window.book("check", output=CHECK_TOKENS)
    assert window.rows() == (paid + free, 0)


def test_only_its_own_release_or_its_deadline_frees_a_hold(tmp_path: Path) -> None:
    window = Window(tmp_path, role=3, job=50, window=90, usd=Fraction(100))
    # A process that stopped after the rewrite: its job's deadline has passed.
    window.book("gone", hold=hold_of("gone-check", seconds=-1.0))
    hold = hold_of("check")
    window.book("rewrite", hold=hold)
    assert window.rows() == (2, 1)
    window.ledger.release_hold(hold_of("check"))
    with pytest.raises(JobLimitError):
        window.book("other")
    assert window.rows() == (2, 1)
    window.ledger.release_hold(hold)
    window.book("other")
    assert window.rows() == (3, 0)


@pytest.mark.parametrize("output", [0, 16385])
def test_a_hold_outside_the_output_bound_books_nothing(tmp_path: Path, output: int) -> None:
    window = Window(tmp_path, role=3, job=50, window=90, usd=Fraction(100))
    assert window.block.max_output_tokens == 16384
    with pytest.raises(LedgerError):
        window.book("rewrite", hold=hold_of("check", output=output))
    assert window.rows() == (0, 0)


def test_a_ledger_written_before_holds_existed_gains_them_on_open(tmp_path: Path) -> None:
    window = Window(tmp_path, role=3, job=50, window=90, usd=Fraction(100))
    window.book("old")
    with window.ledger._transaction() as db:
        db.execute("DROP TABLE openai_check_holds")
    window.book("rewrite", hold=hold_of("check"))
    assert window.rows() == (2, 1)
