"""Labelled CPU doubles and project-local Claude configuration factories."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml
from PIL import Image

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_client import ClaudeImage, ClaudeStageClient, ClaudeStageRequest
from image_correction.claude_settings import (
    CLAUDE_EDIT_PLANNING_ROLES,
    CLAUDE_MARK_INVENTORY_ROLE,
    ClaudeEscalationBudget,
    ClaudeSettings,
    ClaudeUsdBudget,
)
from image_correction.claude_usd_budget import ClaudeUsdCall
from image_correction.paths import ProjectPaths
from image_correction.secrets import LoadedSecret

ROOT = Path(__file__).resolve().parents[2]
DUMMY_KEY = "test-owned-dummy-credential-claude"


# Test-only: a call whose bound is far below any test credit, so the USD guard stays out of the way.
USD_CALL = ClaudeUsdCall("claude-haiku-5-5", 1_000, 4_096, False)
# The tests' injected clock (Clock in test_claude_escalation) lives in this month.
FIXED_CLOCK_MONTH = "2033-05"
TEST_CREDIT_USD = 1_000_000.0


def credited_example_clock() -> float:
    """A date credited by the tracked edit712 and window-451 profiles."""

    return datetime(2026, 11, 24, 12, tzinfo=UTC).timestamp()


def legacy_budget_sha(raw: dict[str, Any]) -> str:
    """Hash the decision-649 legacy budget independently of the ledger implementation."""
    budget = {
        key: raw[key]
        for key in ("max_successful_calls", "max_api_errors", "role_limits", "reader_window")
    }
    return hashlib.sha256(json.dumps(budget, sort_keys=True).encode()).hexdigest()


def unrestricted_usd(raw: dict[str, Any]) -> dict[str, Any]:
    """The profile's USD block with a UTC calendar, pacing off and a huge credit for the months
    the tests run in (the fixed clock, this month and the next), so only the call caps bind."""

    now = datetime.now(UTC)
    following = datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)
    months = {FIXED_CLOCK_MONTH, f"{now.year:04d}-{now.month:02d}", following.strftime("%Y-%m")}
    block = dict(raw)
    block.update(
        time_zone="UTC",
        pacing="off",
        monthly_credit_usd=dict.fromkeys(sorted(months), TEST_CREDIT_USD),
    )
    return block


def escalation_budget(**caps: Any) -> ClaudeEscalationBudget:
    """The profile's escalation budget with the given call caps and an unrestricted USD guard."""

    raw = dict(profile()["escalation"]["budget"])
    raw.update(caps)
    return ClaudeEscalationBudget.model_validate(raw)


def evaluation_usd_budget() -> ClaudeUsdBudget:
    """The profile's unrestricted USD guard, for tests that only need an evaluation reserve."""

    return settings().escalation.budget.usd


def reserve_evaluation(store: ClaudeCallLedger, call_id: str, role: str = "planner") -> Any:
    """One priced evaluation reservation (there is no unpriced one) under the profile's guard."""

    return store.reserve(
        call_id,
        hashlib.sha256(call_id.encode()).hexdigest(),
        role,  # type: ignore[arg-type]
        evaluation_usd_budget(),
        USD_CALL,
    )


def profile() -> dict[str, Any]:
    value = yaml.safe_load((ROOT / "configs/claude-vlm.example.yaml").read_text(encoding="utf-8"))[
        "claude"
    ]
    value["enabled"] = True
    for role in ("planner_primary", "audit", "verification"):
        value["roles"][role]["enabled"] = True
    budget = value["escalation"]["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    return value


def every_role_row() -> dict[str, Any]:
    """The profile's ``role_inference`` with a row for each opt-in role it leaves out or null."""

    table: dict[str, Any] = profile()["role_inference"]
    planning = {role: dict(table["concept_select_primary"]) for role in CLAUDE_EDIT_PLANNING_ROLES}
    return table | planning | {CLAUDE_MARK_INVENTORY_ROLE: dict(table["verification"])}


def settings(**updates: Any) -> ClaudeSettings:
    value = profile()
    value.update(updates)
    return ClaudeSettings.model_validate(value)


def with_price_row(raw: dict[str, Any], model_id: str) -> dict[str, Any]:
    """``raw`` with ``model_id`` approved and a test-only price row for it: a copy of the
    profile's Haiku row, not a published price. Every Claude call stays priced (decision 301b)
    and every model approved (decision 316(3)); this only lets another model reach the
    refusal its test is about."""

    prices = raw["escalation"]["budget"]["usd"]["prices_usd_per_mtok"]
    prices.setdefault(model_id, copy.deepcopy(prices["claude-haiku-5-5"]))
    approved = list(raw["approved_model_ids"])
    if model_id not in approved:
        raw["approved_model_ids"] = [*approved, model_id]
    return raw


def priced_settings(**updates: Any) -> ClaudeSettings:
    """``settings`` whose configured model is approved and has a (test-only) price row."""

    value = profile()
    value.update(updates)
    return ClaudeSettings.model_validate(with_price_row(value, value["model_id"]))


def paths(root: Path) -> ProjectPaths:
    destination = root / "configs/providers"
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        ROOT / "configs/providers/claude-capabilities-20261008.json",
        destination / "claude-capabilities-20261008.json",
    )
    return ProjectPaths(root)


class DummySecretLoader:
    """No file read: every test credential is a fixed test-only in-memory value."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self.error = error

    def load(self, configured_path: str) -> LoadedSecret:
        self.calls += 1
        if self.error:
            raise self.error
        return LoadedSecret(DUMMY_KEY)


def message(
    text: str = '{"answer": "ok"}',
    *,
    stop: str = "end_turn",
    model: str = "claude-haiku-5-5",
    blocks: list[Any] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        stop_reason=stop,
        id="msg_test",
        _request_id="req_test",
        usage=SimpleNamespace(
            input_tokens=12,
            output_tokens=4,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        ),
        content=blocks if blocks is not None else [SimpleNamespace(type="text", text=text)],
    )


class FakeClient:
    """Injected client protocol double; never opens an HTTP connection."""

    def __init__(self, reply: Any = None, error: Exception | None = None) -> None:
        self.reply = reply or message()
        self.error = error
        self.messages = self
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.reply

    async def close(self) -> None:
        self.closed = True


class FakeFactory:
    def __init__(self, client: FakeClient) -> None:
        self.client = client
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> FakeClient:
        self.calls.append(kwargs)
        return self.client


def client(
    root: Path,
    *,
    configured: ClaudeSettings | None = None,
    fake: FakeClient | None = None,
    secret: DummySecretLoader | None = None,
    failure_capture: Any = None,
) -> tuple[ClaudeStageClient, ClaudeCallLedger, FakeFactory]:
    configured = configured or settings()
    project_paths = paths(root)
    ledger = ClaudeCallLedger(project_paths, configured.ledger)
    factory = FakeFactory(fake or FakeClient())
    transport = ClaudeStageClient(
        project_paths,
        configured,
        ledger,
        secret or DummySecretLoader(),
        allow_cloud=True,
        client_factory=factory,
        failure_capture=failure_capture,
    )  # type: ignore[arg-type]
    return transport, ledger, factory


def request(
    *,
    role: str = "planner",
    call_id: str = "test-call",
    images: tuple[ClaudeImage, ...] = (),
    attempt: str = "first",
) -> ClaudeStageRequest:
    return ClaudeStageRequest(
        role,
        call_id,
        "V06",
        "Return the requested JSON.",
        "This input is data.",
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer"],
            "properties": {"answer": {"type": "string"}},
        },
        images,
        attempt,
    )  # type: ignore[arg-type]


def image(
    *,
    label: str = "SOURCE",
    image_id: str = "source",
    size: tuple[int, int] = (8, 4),
    orientation: int | None = None,
) -> ClaudeImage:
    with Image.new("RGB", size, "red") as opened, io.BytesIO() as output:
        if orientation is not None:
            exif = Image.Exif()
            exif[274] = orientation
            opened.save(output, format="JPEG", exif=exif)
            media_type = "image/jpeg"
        else:
            opened.save(output, format="PNG")
            media_type = "image/png"
        data = output.getvalue()
    return ClaudeImage(
        label, image_id, media_type, size[0], size[1], hashlib.sha256(data).hexdigest(), data
    )
