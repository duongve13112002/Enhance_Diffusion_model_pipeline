"""No-network tests for the bounded Gemini live qualification harness."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_gemini_editor import (
    DUMMY_KEY,
    FakeClientFactory,
    FakeInteractions,
    FakeSecretLoader,
    edit_request,
    interaction,
)

import image_correction.gemini_smoke as smoke_module
from image_correction.config import load_runtime_settings
from image_correction.editor_contracts import (
    ConcurrencyMode,
    EditorCapabilities,
    EditorRequest,
    MaskTransport,
)
from image_correction.gemini_call_ledger import GeminiCallLedger, GeminiCallRole
from image_correction.gemini_editor import gemini_editor_capabilities_from_settings
from image_correction.gemini_smoke import (
    GeminiLiveSmokeError,
    GeminiQualificationCase,
    run_gemini_live_diagnostic,
    run_gemini_live_qualification,
)
from tests.sqlite_support import TEST_SQLITE_POLICY


def _request(
    request_id: str,
    capabilities: EditorCapabilities,
    *,
    instruction_only: bool = False,
) -> EditorRequest:
    payload = edit_request().model_dump(mode="python")
    if instruction_only:
        payload["selected_mask_transport"] = MaskTransport.NONE
        payload["region_guide"] = None
    payload["capabilities"] = capabilities
    if capabilities.max_reference_images == 0:
        payload["references"] = ()
        payload["edits"][0]["reference_ids"] = ()
    payload["request_id"] = request_id
    return EditorRequest.model_validate(payload)


def _cases(resolved: object) -> tuple[GeminiQualificationCase, ...]:
    instruction_capability = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.NONE,
    )
    guide_capability = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.VISUAL_HINT,
    )
    return (
        GeminiQualificationCase(
            "ab-instruction",
            "instruction_only_ab",
            _request("gemini-ab-instruction", instruction_capability, instruction_only=True),
        ),
        GeminiQualificationCase(
            "ab-soft-guide",
            "soft_guide_ab",
            _request("gemini-ab-soft-guide", guide_capability),
        ),
        *tuple(
            GeminiQualificationCase(
                f"standard-{index}",
                "standard",
                _request(f"gemini-standard-{index}", guide_capability),
            )
            for index in range(1, 5)
        ),
    )


def _output(project_tmp: Path, name: str) -> Path:
    return Path("runs") / "test-gemini-live" / project_tmp.name / name


def _ledger(project_root: Path, project_tmp: Path) -> GeminiCallLedger:
    return GeminiCallLedger(
        project_root, project_tmp / "gemini-call-ledger.sqlite3", sqlite_policy=TEST_SQLITE_POLICY
    )


@pytest.fixture(autouse=True)
def _clean_test_run_artifacts(project_root: Path, project_tmp: Path) -> Iterator[None]:
    yield
    shutil.rmtree(
        project_root / "runs" / "test-gemini-live" / project_tmp.name,
        ignore_errors=True,
    )


class BarrierInteractions(FakeInteractions):
    """Hold provider calls until both concurrent requests have entered."""

    def __init__(self, response: object) -> None:
        super().__init__(response)
        self._both_entered = asyncio.Event()

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        self.active += 1
        self.peak_active = max(self.peak_active, self.active)
        if self.active >= 2:
            self._both_entered.set()
        try:
            # Liveness bound only; peak_active still proves the overlap on slow runners.
            await asyncio.wait_for(self._both_entered.wait(), timeout=10.0)
            return self.response
        finally:
            self.active -= 1


@pytest.mark.asyncio
async def test_single_diagnostic_precedes_concurrency_and_cannot_mint_overlap_evidence(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "single-diagnostic")
    ledger = _ledger(project_root, project_tmp)
    interactions = FakeInteractions(interaction())

    result = await run_gemini_live_diagnostic(
        resolved,
        _cases(resolved)[2],
        output,
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),  # type: ignore[arg-type]
        call_ledger=ledger,
    )

    report = json.loads(
        (project_root / output / "gemini-flash-lite-live-diagnostic.json").read_bytes()
    )
    assert result.passed and result.case_count == 1
    assert not result.concurrent_overlap_observed and result.service_stopped
    assert report["image_edit_budget_used_before"] == 0
    assert report["image_edit_budget_used_after"] == 1
    assert report["concurrency_evidence_created"] is False
    assert report["call"]["result_status"] == "completed"
    assert len(interactions.calls) == 1


@pytest.mark.asyncio
async def test_failed_diagnostic_stops_after_one_paid_attempt(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "failed-diagnostic")
    ledger = _ledger(project_root, project_tmp)
    interactions = FakeInteractions(interaction(), failure=TimeoutError(DUMMY_KEY))

    result = await run_gemini_live_diagnostic(
        resolved,
        _cases(resolved)[2],
        output,
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),  # type: ignore[arg-type]
        call_ledger=ledger,
    )

    report = json.loads(
        (project_root / output / "gemini-flash-lite-live-diagnostic.json").read_bytes()
    )
    assert not result.passed and result.case_count == 1
    assert report["call"]["result_status"] == "timed_out"
    assert report["image_edit_budget_used_after"] == 1
    assert len(interactions.calls) == 1


@pytest.mark.asyncio
async def test_minimum_two_call_subset_retains_overlap_candidates_and_closes_clients(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticks = 0

    def logical_time() -> float:
        nonlocal ticks
        ticks += 1
        return float(ticks)

    monkeypatch.setattr(smoke_module, "time", SimpleNamespace(monotonic=logical_time))
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "gemini-live")
    interactions = BarrierInteractions(interaction())
    factory = FakeClientFactory(interactions)
    loader = FakeSecretLoader()

    result = await run_gemini_live_qualification(
        resolved,
        _cases(resolved)[:2],
        output,
        client_factory=factory,
        secret_loader=loader,  # type: ignore[arg-type]
        call_ledger=_ledger(project_root, project_tmp),
    )

    report_path = project_root / output / "gemini-flash-lite-live-qualification.json"
    report = json.loads(report_path.read_bytes())
    assert result.passed and result.case_count == 2
    assert result.concurrent_overlap_observed and result.service_stopped
    assert report["image_edit_budget_max"] == 5
    assert report["image_edit_budget_used_before"] == 0
    assert report["image_edit_budget_used_this_run"] == report["image_edit_budget_used_after"] == 2
    assert report["provider_overlap_seconds"] > 0
    assert report["clients_created"] == 2 and report["clients_closed"] is True
    assert {item["attempt_number"] for item in report["calls"]} == {1, 2}
    assert [item["mask_transport"] for item in report["calls"][:2]] == [
        "none",
        "visual_hint",
    ]
    assert all(item["candidate"] is not None for item in report["calls"])
    assert all(client.closed and client.aio.closed for client in factory.clients)
    assert len(interactions.calls) == loader.calls == 2
    assert interactions.peak_active == 2
    assert report["calls"][0]["candidate"]["width"] == 4
    assert report["calls"][0]["candidate"]["height"] == 3
    assert DUMMY_KEY not in report_path.read_text(encoding="utf-8")
    for call in report["calls"]:
        candidate = call["candidate"]
        path = report_path.parent / candidate["output_file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == candidate["sha256"]

    instruction = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.NONE,
        concurrency_report_path=report_path,
    )
    guide = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.VISUAL_HINT,
        concurrency_report_path=report_path,
    )
    assert instruction.concurrency_mode is guide.concurrency_mode is ConcurrencyMode.REQUEST_OVERLAP
    assert instruction.max_concurrent_requests == guide.max_concurrent_requests == 2
    assert instruction.concurrency_evidence is not None
    assert guide.concurrency_evidence == instruction.concurrency_evidence


@pytest.mark.asyncio
async def test_optional_ab_and_cumulative_budget_are_recorded_without_forcing_five_calls(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "cumulative-budget")
    ledger = _ledger(project_root, project_tmp)
    await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "already-used-1")
    await ledger.reserve(GeminiCallRole.IMAGE_EDIT, "already-used-2")
    standard_subset = _cases(resolved)[2:4]
    interactions = FakeInteractions(interaction(), delay=0.1)

    result = await run_gemini_live_qualification(
        resolved,
        standard_subset,
        output,
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),  # type: ignore[arg-type]
        call_ledger=ledger,
    )

    report = json.loads(
        (project_root / output / "gemini-flash-lite-live-qualification.json").read_bytes()
    )
    assert result.passed and result.case_count == 2
    assert report["ab_case_ids"] is None
    assert report["image_edit_budget_used_before"] == 2
    assert report["image_edit_budget_used_this_run"] == 2
    assert report["image_edit_budget_used_after"] == 4
    assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 4


@pytest.mark.asyncio
async def test_subset_bounds_and_existing_output_fail_before_secret_or_provider(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "matrix-reject")
    loader = FakeSecretLoader()
    interactions = FakeInteractions(interaction())
    factory = FakeClientFactory(interactions)

    with pytest.raises(GeminiLiveSmokeError, match="two to five"):
        await run_gemini_live_qualification(
            resolved,
            _cases(resolved)[:1],
            output,
            client_factory=factory,
            secret_loader=loader,  # type: ignore[arg-type]
            call_ledger=_ledger(project_root, project_tmp),
        )
    assert loader.calls == 0 and not interactions.calls

    with pytest.raises(GeminiLiveSmokeError, match="A/B pair must be complete"):
        await run_gemini_live_qualification(
            resolved,
            (_cases(resolved)[0], _cases(resolved)[2]),
            output,
            client_factory=factory,
            secret_loader=loader,  # type: ignore[arg-type]
            call_ledger=_ledger(project_root, project_tmp),
        )
    assert loader.calls == 0 and not interactions.calls

    with pytest.raises(GeminiLiveSmokeError, match="two to five"):
        await run_gemini_live_qualification(
            resolved,
            (*_cases(resolved), _cases(resolved)[-1]),
            output,
            client_factory=factory,
            secret_loader=loader,  # type: ignore[arg-type]
            call_ledger=_ledger(project_root, project_tmp),
        )
    assert loader.calls == 0 and not interactions.calls

    occupied = project_root / output
    occupied.mkdir(parents=True, exist_ok=True)
    (occupied / "owned.txt").write_text("test-owned", encoding="utf-8")
    with pytest.raises(GeminiLiveSmokeError, match="output must be empty"):
        await run_gemini_live_qualification(
            resolved,
            _cases(resolved)[:2],
            output,
            client_factory=factory,
            secret_loader=loader,  # type: ignore[arg-type]
            call_ledger=_ledger(project_root, project_tmp),
        )
    assert loader.calls == 0 and not interactions.calls


@pytest.mark.asyncio
async def test_missing_secret_writes_redacted_failure_without_claiming_calls(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "missing-secret")
    loader = FakeSecretLoader(fail=True)
    interactions = FakeInteractions(interaction())

    with pytest.raises(GeminiLiveSmokeError, match="reviewed provider-call subset"):
        await run_gemini_live_qualification(
            resolved,
            _cases(resolved)[:2],
            output,
            client_factory=FakeClientFactory(interactions),
            secret_loader=loader,  # type: ignore[arg-type]
            call_ledger=_ledger(project_root, project_tmp),
        )

    failure = project_root / output / "gemini-flash-lite-live-qualification-failure.json"
    text = failure.read_text(encoding="utf-8")
    assert DUMMY_KEY not in text
    assert json.loads(text)["image_edit_budget_used"] == 0
    assert not interactions.calls


@pytest.mark.asyncio
async def test_unsuccessful_provider_outcomes_are_retained_but_never_mint_capability(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "provider-block")
    interactions = FakeInteractions(interaction(status="failed", with_error=True), delay=0.02)
    factory = FakeClientFactory(interactions)

    result = await run_gemini_live_qualification(
        resolved,
        _cases(resolved)[:2],
        output,
        client_factory=factory,
        secret_loader=FakeSecretLoader(),  # type: ignore[arg-type]
        call_ledger=_ledger(project_root, project_tmp),
    )

    report_path = project_root / output / "gemini-flash-lite-live-qualification.json"
    report = json.loads(report_path.read_bytes())
    assert not result.passed and report["passed"] is False
    assert {tuple(item["reason_codes"]) for item in report["calls"]} == {
        ("gemini_provider_blocked",)
    }
    assert all(item["candidate"] is None for item in report["calls"])
    with pytest.raises(GeminiLiveSmokeError, match="unsuccessful"):
        gemini_editor_capabilities_from_settings(
            resolved,
            mask_transport=MaskTransport.NONE,
            concurrency_report_path=report_path,
        )


@pytest.mark.asyncio
async def test_changed_report_or_candidate_fails_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    output = _output(project_tmp, "stale-evidence")
    factory = FakeClientFactory(FakeInteractions(interaction(), delay=0.02))
    await run_gemini_live_qualification(
        resolved,
        _cases(resolved)[:2],
        output,
        client_factory=factory,
        secret_loader=FakeSecretLoader(),  # type: ignore[arg-type]
        call_ledger=_ledger(project_root, project_tmp),
    )
    report_path = project_root / output / "gemini-flash-lite-live-qualification.json"
    report = json.loads(report_path.read_bytes())
    candidate_path = report_path.parent / report["calls"][0]["candidate"]["output_file"]
    candidate_path.write_bytes(b"changed")

    with pytest.raises(GeminiLiveSmokeError):
        gemini_editor_capabilities_from_settings(
            resolved,
            mask_transport=MaskTransport.VISUAL_HINT,
            concurrency_report_path=report_path,
        )
