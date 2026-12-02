"""Decision 755, D6 / scenario 31 (C10): the test UI's paid gate on the named window.

CPU only. Labelled doubles: the runtime-profile loader and the path resolver of the serve script
are replaced by fakes that hand back the tracked r6e composition; the ledger is a real SQLite
ledger under ``tmp_path``. Nothing is sent and no provider is contacted.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from image_correction import correction_http_client, generation_http_client
from image_correction.claude_arm_manifest import named_primary_manifest_document
from image_correction.claude_call_ledger import (
    ClaudeBudgetExhaustedError,
    ClaudeCallLedger,
    ClaudeLedgerError,
    close_claude_window,
)
from image_correction.claude_escalation import ClaudePrimaryRewriteClient
from image_correction.prompt_enhancement import PromptEnhancer
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
from image_correction.test_ui.paid_surfaces import (
    PaidSurfaceUnreadableError,
    cloud_permitted,
    runtime_paid_providers,
)
from tests.unit.test_claude_primary_rewrite_755 import ORIGINAL_SHA, FakeEnhancer
from tests.unit.test_named_primary_window_755 import book, open_r6e, paths
from tests.unit.test_named_reference_verify_755 import load, r6e_document
from tests.unit.test_test_ui_serve import profile

ROOT = Path(__file__).resolve().parents[2]
SERVE = ROOT / "scripts" / "r3_e2e" / "test_ui_serve.py"


def serve_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("test_ui_serve_755", SERVE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def entry(decision: str, flows: tuple[str, ...] = ("generation",)) -> Any:
    return profile(
        1,
        flows=flows,
        paid={"provider": "claude", "window_decision": decision, "calls_per_run": 60},
    )


def fake_paths(root: Path) -> Any:
    # Labelled double: ``resolve`` returns the name; the loader double ignores it.
    return SimpleNamespace(root=root, resolve=lambda name, **_kw: name)


def install_loader(monkeypatch: pytest.MonkeyPatch, root: Path, settings: Any) -> None:
    claude = settings.claude
    grant = claude.escalation.named_primary_roles
    data = named_primary_manifest_document(
        grant.authorizing_decision, [("generate", "a" * 64)], claude
    )
    pin = root / grant.job_manifest_path
    pin.parent.mkdir(parents=True, exist_ok=True)
    pin.write_bytes(data)
    escalation = claude.escalation.model_copy(
        update={
            "named_primary_roles": grant.model_copy(
                update={"job_manifest_sha256": hashlib.sha256(data).hexdigest()},
            )
        }
    )
    settings = settings.model_copy(
        update={
            "claude": claude.model_copy(
                update={"escalation": escalation},
            )
        }
    )

    def fake_load(_config: Any, _root: Any) -> Any:  # labelled double of load_runtime_settings
        return SimpleNamespace(settings=settings, project_paths=paths(root))

    monkeypatch.setattr("image_correction.config.load_runtime_settings", fake_load)
    monkeypatch.setattr(
        generation_http_client,
        "load_generation_http_client_settings",
        lambda *_: SimpleNamespace(base_url="http://127.0.0.1:8001"),
    )
    monkeypatch.setattr(
        correction_http_client,
        "load_correction_http_client_settings",
        lambda *_: SimpleNamespace(url="http://127.0.0.1:8000"),
    )


@pytest.fixture
def r6e_loader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    # The tracked r6e composition with the window fixture's ledger block (no predecessor file
    # exists under tmp_path; the real block is refused below until its predecessor is closed).
    settings = load(r6e_document())
    fixture, _ = open_r6e(tmp_path)
    assert settings.claude is not None
    ledger = settings.claude.model_copy(update={"ledger": fixture.ledger})
    install_loader(monkeypatch, tmp_path, settings.model_copy(update={"claude": ledger}))
    return settings


def test_ui_paid_gate_refuses_the_new_window_while_its_predecessor_is_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    install_loader(monkeypatch, tmp_path, load(r6e_document()))
    read = serve_module().make_window_reader(None, fake_paths(tmp_path))
    gate = PaidGate(read, lifetime_seconds=30)
    with pytest.raises(PaidGateRefusedError, match="paid_ledger_unreadable"):
        gate.quote(entry("755"), "generation")
    assert gate.reserved_runs == 0


def test_ui_paid_gate_reads_new_window(r6e_loader: Any, tmp_path: Path) -> None:
    read = serve_module().make_window_reader(None, fake_paths(tmp_path))
    reading = read(entry("755"))
    assert (reading.used, reading.ceiling, reading.flows) == (0, 285, frozenset({"generation"}))
    config, ledger = open_r6e(tmp_path)
    book(config, ledger, "planner-1", "planner")
    assert ledger.named_window_status() == (1, 285)
    again = read(entry("755"))
    assert (again.used, again.ceiling) == (1, 285)
    # Another decision is not this window: the arm path reads its own (decision-keyed) window.
    assert read(entry("412")) is None
    # An entry without a generation leg never reads the generation profile's named window.
    edit_only = entry("755", ("edit",))
    assert read(edit_only) is None


def test_ui_paid_gate_refuses_a_closed_window(r6e_loader: Any, tmp_path: Path) -> None:
    # C1: once a window is closed, the gate never sees room there (the old window name refused).
    config, _ledger = open_r6e(tmp_path)
    close_claude_window(paths(tmp_path), config.ledger, authorizing_decision="755", apply=True)
    with pytest.raises(ClaudeBudgetExhaustedError):
        ClaudeCallLedger(paths(tmp_path), config.ledger).named_window_status()
    read = serve_module().make_window_reader(None, fake_paths(tmp_path))
    gate = PaidGate(read, lifetime_seconds=30)
    with pytest.raises(PaidGateRefusedError, match="paid_ledger_unreadable"):
        gate.quote(entry("755"), "generation")
    assert gate.reserved_runs == 0


def test_named_window_status_refuses_a_window_without_a_named_total(tmp_path: Path) -> None:
    _config, ledger = open_r6e(tmp_path)
    # Labelled double: the settings object swapped after open, to reach the guard alone.
    ledger._settings = ledger._settings.model_copy(update={"reader_window": None})
    with pytest.raises(ClaudeLedgerError):
        ledger.named_window_status()


def _policy(allow_cloud: object) -> Any:
    return SimpleNamespace(policy=SimpleNamespace(allow_cloud=allow_cloud))


@pytest.mark.parametrize(
    ("entry_cloud", "runtime_cloud", "allowed"),
    [(True, True, True), (False, True, False), (True, False, False), (False, False, False)],
)
def test_ui_cloud_precedence_fails_closed(
    entry_cloud: bool, runtime_cloud: bool, allowed: bool
) -> None:
    paid = frozenset({"claude"})
    assert cloud_permitted(paid, entry_cloud, _policy(runtime_cloud)) is allowed
    # A leg with no paid provider is unaffected by either flag.
    assert cloud_permitted(frozenset(), entry_cloud, _policy(runtime_cloud)) is True


@pytest.mark.parametrize(("entry_cloud", "runtime_cloud"), [(1, True), (True, None), (True, "y")])
def test_ui_cloud_precedence_unreadable_flag_refused(entry_cloud: object, runtime_cloud: object):
    with pytest.raises(PaidSurfaceUnreadableError):
        cloud_permitted(frozenset({"claude"}), entry_cloud, _policy(runtime_cloud))
    with pytest.raises(PaidSurfaceUnreadableError):
        cloud_permitted(frozenset({"claude"}), True, SimpleNamespace())


def test_the_named_grant_alone_is_a_paid_surface() -> None:
    settings = load(r6e_document())
    claude = settings.claude
    assert claude is not None
    roles = claude.roles
    off = {
        name: getattr(roles, name).model_copy(update={"enabled": False})
        for name in ("planner_primary", "planner_fallback", "audit", "verification", "reader")
    }
    # Labelled double: model_copy without validation, so only the named grant can spend.
    quiet = settings.model_copy(
        update={
            "claude": claude.model_copy(update={"roles": roles.model_copy(update=off)}),
            "requirement_planner": None,
        }
    )
    assert runtime_paid_providers(quiet, cloud_requested=False) == frozenset({"claude"})
    escalation = claude.escalation.model_copy(update={"named_primary_roles": None})
    none = quiet.model_copy(
        update={
            "claude": quiet.claude.model_copy(  # type: ignore[union-attr]
                update={"escalation": escalation},
            ),
        }
    )
    assert "claude" not in runtime_paid_providers(none, cloud_requested=False)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ClaudeBudgetExhaustedError(), "claude_rewrite_check_capacity_short"),
        (ClaudeLedgerError(), "claude_ledger_refused"),
    ],
)
def test_ui_mid_run_budget_exhausted_ends_on_the_plain_prompt(
    error: ClaudeLedgerError, reason: str
) -> None:
    # Scenario 31: the rewrite role runs out mid-run (40 < calls_per_run 60): the job keeps the
    # plain prompt with a closed reason; nothing local or text-only runs in its place.
    attempts: list[ClaudePrimaryRewriteClient] = []

    class RecordingEnhancer(FakeEnhancer):
        async def _calls(self, client: Any, **kwargs: Any) -> tuple[str | None, str]:
            attempts.append(client)
            return await super()._calls(client, **kwargs)

    enhancer = RecordingEnhancer(error)
    lineage: dict[str, Any] = {"original_prompt_sha256": ORIGINAL_SHA}
    outcome = asyncio.run(
        PromptEnhancer._claude_primary_attempt(
            enhancer,  # type: ignore[arg-type]
            {},
            lineage,
            "job-1",
        )
    )
    assert outcome == (None, reason)
    assert lineage["enhancer_provider_id"] == "claude"
    assert len(attempts) == 1 and isinstance(attempts[0], ClaudePrimaryRewriteClient)
    assert "structured_only" not in enhancer.kwargs  # the named Claude route checks same intent
