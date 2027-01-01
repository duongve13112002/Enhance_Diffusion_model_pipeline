"""No-network D2 tests using synthetic provider doubles and test-owned report bytes."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import itertools
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import PIL
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pydantic import ValidationError
from test_gemini_editor import (
    DUMMY_KEY,
    FakeClientFactory,
    FakeInteractions,
    FakeSecretLoader,
    interaction,
)

import image_correction.gemini_reference_smoke as module
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_production import (
    CorrectionProductionError,
    _load_route_capabilities,
)
from image_correction.editor_contracts import MaskTransport, ReferenceSupport
from image_correction.gemini_call_ledger import (
    GEMINI_CALL_LIMIT_STORAGE_BOUND,
    GeminiBudgetExhaustedError,
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.gemini_editor import (
    GeminiEditorAdapter,
    GeminiEditorPreflight,
    gemini_editor_capabilities_from_settings,
)
from image_correction.gemini_reference_smoke import (
    REPORT_NAME,
    GeminiReferenceError,
    GeminiReferenceOptions,
    build_reference_matrix,
    load_gemini_reference_evidence,
    provision_reference_ledger,
    run_reference_qualification,
)
from image_correction.reference_prompt_compiler import compile_gemini_instruction
from tests.config_factories import make_gemini_editor_settings
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.tracked_configs import copy_tracked_tree

C06 = "configs/r1-c06-three-route-evaluation.example.yaml"
TEST_NONCE = "0123456789abcdef0123456789abcdef"
REAL_FRESH_NONCE = module._fresh_nonce


def test_d2x_import_origin() -> None:
    expected = Path(os.environ.get("D2X_EXPECTED_SOURCE", str(Path(__file__).parents[2] / "src")))
    assert Path(module.__file__).resolve().is_relative_to(expected.resolve())


@pytest.fixture
def project_root(project_root: Path, tmp_path: Path) -> Path:
    """Isolated project copy: never open the worktree or canonical ledger."""

    root = tmp_path / "project"
    copy_tracked_tree(project_root, root)
    return root


@pytest.fixture(autouse=True)
def deny_cloud_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, project_root: Path, project_tmp: Path
) -> Iterator[None]:
    def deny(*args: object, **kwargs: object) -> None:
        raise AssertionError("CPU test attempted a real Gemini client")

    monkeypatch.setattr(module.genai, "Client", deny)
    yield
    shutil.rmtree(project_root / "runs" / "test-d2" / project_tmp.name, ignore_errors=True)


@pytest.fixture(autouse=True)
def fixed_nonce(monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic palette; the nonce tests below exercise the real draw explicitly."""

    monkeypatch.setattr(module, "_fresh_nonce", lambda: TEST_NONCE)


def ledger_directory(project_root: Path, project_tmp: Path) -> Path:
    """A ledger directory the product accepts (below ``runs``), removed by the autouse cleanup.

    With the copied ``project_root`` the per-test scratch sits directly under the copy, outside
    the ``.tmp``/``runs`` directories a ledger path must use.
    """

    directory = project_root / "runs" / "test-d2" / project_tmp.name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def options(project_tmp: Path, **overrides: object) -> GeminiReferenceOptions:
    payload = {
        "experiment": None,
        "max_calls": 6,
        "allow_cloud": True,
        "output_directory": f"runs/test-d2/{project_tmp.name}/evidence",
        "color_distance": 0.08,
        "minimum_fraction": 0.6,
        "minimum_ab_margin": 0.4,
        "diagnostics": (),
        "diagnostic_only": False,
    }
    return GeminiReferenceOptions.model_validate({**payload, **overrides})


def variant(
    resolved: ResolvedRuntimeSettings,
    root: Path,
    mutate: Callable[[dict[str, object]], object] = lambda payload: None,
) -> ResolvedRuntimeSettings:
    payload = resolved.settings.model_dump(mode="python")
    mutate(payload)
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)


def one_byte_image_budget(payload: dict[str, Any]) -> None:
    """No image fits; the transfer bounds stay within the budget (decision 1217)."""

    gemini = payload["editor"]["gemini"]
    gemini.update(max_image_bytes=1, max_total_image_bytes=1)
    gemini["reference_transfer"].update(max_transfer_bytes=1, max_total_transfer_bytes=1)


def one_attempt_profile(project_root: Path) -> ResolvedRuntimeSettings:
    """The PM must explicitly stage the zero-retry setting for live evidence."""

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["editor"]["gemini"]["transport_retries"] = 0
    payload["requirement_planner"]["gemini_call_ledger_path"] = ".tmp/test-canonical.sqlite3"
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


def r2_ledger(resolved: ResolvedRuntimeSettings) -> GeminiCallLedger:
    """Stand in for the already existing R2 ledger; D2 provisioning never creates one."""

    planner = resolved.settings.requirement_planner
    gemini = resolved.settings.editor.gemini
    assert planner is not None and gemini is not None
    return GeminiCallLedger(
        resolved.project_paths.root,
        module._canonical_ledger_path(resolved),
        image_edit_limit=gemini.max_calls_per_run,
        planner_limit=planner.gemini_planner_logical_call_limit,
        allow_inactive_planner_history=planner.gemini_planner is None,
        busy_timeout_ms=planner.gemini_ledger_busy_timeout_ms,
        sqlite_policy=TEST_SQLITE_POLICY,
    )


def reference_profile(project_root: Path) -> ResolvedRuntimeSettings:
    resolved = one_attempt_profile(project_root)
    if not module._binding_directory(resolved).exists():
        if not module._canonical_ledger_path(resolved).exists():
            r2_ledger(resolved)
        provision_reference_ledger(resolved)
    return resolved


def paint(color_of: Callable[[int], tuple[int, int, int]], source: bytes) -> bytes:
    image = Image.open(io.BytesIO(source)).convert("RGB")
    for index in range(4):
        x, y = index % 2, index // 2
        image.paste(color_of(index), (x * 128, y * 128, (x + 1) * 128, (y + 1) * 128))
    with io.BytesIO() as stream:
        image.save(stream, format="JPEG")
        return stream.getvalue()


def decoded(kwargs: dict[str, object]) -> list[bytes]:
    blocks = kwargs["input"]
    assert isinstance(blocks, list)
    return [base64.b64decode(block["data"]) for block in blocks if block["type"] == "image"]


def first_pixel(data: bytes) -> tuple[int, int, int]:
    with Image.open(io.BytesIO(data)) as reference:
        return reference.convert("RGB").getpixel((0, 0))


class PaletteFollowingDouble(FakeInteractions):
    """Test double that fills each quadrant from its own ordered reference bytes."""

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        encoded = decoded(kwargs)
        data = paint(lambda index: first_pixel(encoded[1 + index]), encoded[0])
        return interaction(((data, "image/jpeg"),))


class CorrelatedProxyDouble(FakeInteractions):
    """Test double that never decodes one slot and infers the palette from another."""

    def __init__(self, response: object, read_slot: int) -> None:
        super().__init__(response)
        self.read_slot = read_slot
        self.decoded_slots: set[int] = set()

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        encoded = decoded(kwargs)
        self.decoded_slots.add(self.read_slot)
        baseline, intervention = module.derive_palette(TEST_NONCE)
        changed = first_pixel(encoded[1 + self.read_slot]) == intervention[self.read_slot]
        palette = intervention if changed else baseline
        return interaction(((paint(lambda index: palette[index], encoded[0]), "image/jpeg"),))


async def synthetic_report(project_root: Path, project_tmp: Path):
    """Build labelled mock evidence, then test-only cloud-shaped bytes for the loader.

    Changing this tag is exclusively a durable-parser fixture. No test claims real
    provider evidence and the normal runner's mock report cannot qualify a route.
    """
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    path = project_root / report.options.output_directory / REPORT_NAME
    payload = report.model_dump(mode="json")
    payload["evidence_type"] = "cloud_live"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return resolved, path, payload, interactions, factory


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rewrite(path: Path, payload: object) -> str:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return digest(path)


def fake_call(case: str, expected: list[float], counter: list[float]) -> module.ReferenceCall:
    slot = module._slot_of(case)
    references = [f"{index:064x}" for index in range(4)]
    if slot is not None:
        references[slot - 1] = "f" * 64
    return module.ReferenceCall(
        case_id=case,
        matrix_case=case,
        changed_slot=slot,
        request_sha256="a" * 64,
        instruction_sha256="b" * 64,
        source_sha256="c" * 64,
        ordered_reference_sha256=tuple(references),
        result_status="completed",
        candidate_sha256="d" * 64,
        candidate_bytes=10,
        clients_closed=True,
        expected_fractions=tuple(expected),
        counterfactual_fractions=tuple(counter),
        logical_call_sha256="a" * 64,
        sequence_number=1,
        ledger_state="completed",
        attempt_count=1,
    )


def test_no_report_means_no_references_and_slots_are_separately_attributable(
    project_root: Path,
) -> None:
    resolved = reference_profile(project_root)
    for mask in (MaskTransport.NONE, MaskTransport.VISUAL_HINT):
        capability = gemini_editor_capabilities_from_settings(resolved, mask_transport=mask)
        assert capability.reference_support is ReferenceSupport.NONE
        assert capability.max_reference_images == 0
    matrix = build_reference_matrix(resolved, TEST_NONCE)
    assert [request.request_id for request in matrix] == [
        f"gemini-reference-{case}-{TEST_NONCE}" for case in module.CASE_IDS
    ]
    baseline = matrix[0]
    assert len(baseline.references) == 4
    # R3-A1: Gemini sends the reference-aware compiled text, so that is the held text.
    baseline_instruction = compile_gemini_instruction(baseline).sha256
    for slot, intervention in enumerate(matrix[1:], start=1):
        # Source, edits, requirements and instruction text are held fixed.
        assert intervention.source == baseline.source
        assert intervention.edits == baseline.edits
        assert intervention.requirements == baseline.requirements
        assert compile_gemini_instruction(intervention).sha256 == baseline_instruction
        differing = [
            index
            for index, (a, b) in enumerate(
                zip(baseline.references, intervention.references, strict=True)
            )
            if a.image.data != b.image.data
        ]
        assert differing == [slot - 1]


@pytest.mark.asyncio
async def test_valid_report_gives_exercised_count_and_lower_configured_limit_wins(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, interactions, factory = await synthetic_report(
        project_root, project_tmp
    )
    assert len(interactions.calls) == 5
    assert all(client.closed and client.aio.closed for client in factory.clients)
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    comparisons = payload["slot_comparisons"]
    assert [item["slot"] for item in comparisons] == [1, 2, 3, 4]
    assert all(item["passed"] for item in comparisons)
    for configured in (0, 1, 2, 9):
        updated = variant(
            resolved,
            project_root,
            lambda p, configured=configured: p["editor"]["gemini"].update(
                max_reference_images=configured
            ),
        )
        capability = gemini_editor_capabilities_from_settings(
            updated,
            mask_transport=MaskTransport.NONE,
            reference_report_path=path,
            reference_report_sha256=digest(path),
        )
        assert capability.max_reference_images == min(4, configured)
        assert capability.reference_support is (
            ReferenceSupport.NONE
            if configured == 0
            else ReferenceSupport.SINGLE
            if configured == 1
            else ReferenceSupport.MULTIPLE
        )
        assert "refs-" in capability.capability_id


@pytest.mark.asyncio
async def test_mock_evidence_is_labelled_and_cannot_qualify(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(PaletteFollowingDouble(interaction())),
        secret_loader=FakeSecretLoader(),
    )
    assert report.evidence_type == "mock_contract" and report.passed
    path = project_root / report.options.output_directory / REPORT_NAME
    with pytest.raises(GeminiReferenceError, match="non-live"):
        load_gemini_reference_evidence(resolved, path, digest(path))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("model_id", "other-model"),
        ("runtime_revision", "other-runtime"),
        ("implementation_sha256", "a" * 64),
        ("config_sha256", "a" * 64),
        ("request_manifest_sha256", "a" * 64),
        ("exercised_reference_count", 0),
        ("exercised_reference_count", 1),
        ("schema_version", "2"),
        ("schema_version", "4"),
    ],
)
async def test_other_model_stale_and_inconsistent_reports_are_refused(
    project_root: Path, project_tmp: Path, field: str, value: object
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    payload[field] = value
    with pytest.raises(GeminiReferenceError):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
async def test_tampered_report_input_candidate_request_and_metric_are_refused(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    original_hash = digest(path)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(GeminiReferenceError, match="hash"):
        load_gemini_reference_evidence(resolved, path, original_hash)
    for name in ("source.png", "slot-3-reference-1.png", "candidate-slot-3.jpg"):
        artifact = path.parent / name
        original = artifact.read_bytes()
        artifact.write_bytes(original + b"tampered")
        with pytest.raises(GeminiReferenceError, match="changed"):
            load_gemini_reference_evidence(resolved, path, digest(path))
        artifact.write_bytes(original)
    # Isolate the request-identity guard: without witness files the ledger rows and the
    # recorded digests remain, and a consistent forgery reaches the regeneration.
    shutil.rmtree(module._binding_directory(resolved))
    calls = payload["calls"]
    calls[0]["request_sha256"] = "b" * 64
    parsed_calls = tuple(module.ReferenceCall.model_validate(call) for call in calls)
    payload["request_manifest_sha256"] = module._manifest_hash(parsed_calls)
    payload["witness_sha256"] = [
        module._witness_digest(payload["ledger_instance_id"], payload["nonce"], call)
        for call in parsed_calls
    ]
    with pytest.raises(GeminiReferenceError, match="request identity"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
async def test_consistent_metric_forgery_is_refused_by_recomputation(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    options_model = module.GeminiReferenceOptions.model_validate(payload["options"])
    payload["calls"][0]["expected_fractions"] = [0.99, 0.99, 0.99, 0.99]
    calls = tuple(module.ReferenceCall.model_validate(call) for call in payload["calls"])
    payload["slot_comparisons"] = [
        item.model_dump(mode="json") for item in module._slot_comparisons(calls, options_model)
    ]
    with pytest.raises(GeminiReferenceError, match="metric changed"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target", ["comparison-flag", "comparison-value", "witness", "attribution"]
)
async def test_per_slot_comparisons_witnesses_and_attribution_are_bound(
    project_root: Path, project_tmp: Path, target: str
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    if target == "comparison-flag":
        payload["slot_comparisons"][2]["passed"] = False
    elif target == "comparison-value":
        payload["slot_comparisons"][1]["changed_region_expected"] = 0.99
    elif target == "witness":
        payload["witness_sha256"][3] = "e" * 64
    else:
        # Slot 3's call also changes a second reference, so the slot is not isolated.
        payload["calls"][3]["ordered_reference_sha256"][0] = "e" * 64
        calls = tuple(module.ReferenceCall.model_validate(call) for call in payload["calls"])
        payload["request_manifest_sha256"] = module._manifest_hash(calls)
    with pytest.raises(GeminiReferenceError, match="schema"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
async def test_settings_staleness_is_refused(project_root: Path, project_tmp: Path) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    updated = variant(
        resolved,
        project_root,
        lambda p: p["editor"]["gemini"].update(request_timeout_seconds=99.0),
    )
    with pytest.raises(GeminiReferenceError, match="stale"):
        load_gemini_reference_evidence(updated, path, digest(path))


@pytest.mark.asyncio
async def test_ledger_refuses_seventh_call_and_preserves_other_role_caps(
    project_root: Path, project_tmp: Path
) -> None:
    ledger = GeminiCallLedger(
        project_root,
        ledger_directory(project_root, project_tmp) / "ledger.sqlite3",
        reference_evidence_limit=6,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    for index in range(6):
        reservation = await ledger.reserve(GeminiCallRole.REFERENCE_EVIDENCE, f"probe-{index}")
        assert await ledger.claim_transport_attempt(reservation)
        await ledger.settle(reservation, "completed")
    with pytest.raises(GeminiBudgetExhaustedError):
        await ledger.reserve(GeminiCallRole.REFERENCE_EVIDENCE, "seventh")
    assert await ledger.used(GeminiCallRole.REFERENCE_EVIDENCE) == 6
    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 5
    with pytest.raises(ValueError):
        GeminiCallLedger(
            project_root,
            ledger_directory(project_root, project_tmp) / "too-many.sqlite3",
            reference_evidence_limit=GEMINI_CALL_LIMIT_STORAGE_BOUND + 1,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    inactive = GeminiCallLedger(
        project_root,
        ledger_directory(project_root, project_tmp) / "inactive.sqlite3",
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with pytest.raises(GeminiCallLedgerError, match="no configured limit"):
        inactive.limit_for(GeminiCallRole.REFERENCE_EVIDENCE)


@pytest.mark.asyncio
async def test_matrix_plus_one_recorded_diagnostic_is_six_calls_and_closes_clients(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    selected = options(project_tmp, diagnostics=(("slot-2", "Inspect repeat of slot 2"),))
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    report = await run_reference_qualification(
        resolved, selected, client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.ledger_used_after == len(interactions.calls) == 6
    assert report.calls[-1].case_id == "diagnostic-1"
    assert report.calls[-1].diagnostic_reason == "Inspect repeat of slot 2"
    assert all(client.closed and client.aio.closed for client in factory.clients)
    assert report.retries == 0


@pytest.mark.asyncio
async def test_reserved_diagnostic_uses_same_ledger_after_matrix_and_cannot_qualify(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    initial = options(project_tmp)
    await run_reference_qualification(
        resolved, initial, client_factory=factory, secret_loader=FakeSecretLoader()
    )
    diagnostic = options(
        project_tmp,
        output_directory=initial.output_directory + "-diagnostic",
        diagnostic_only=True,
        diagnostics=(("slot-4", "Inspect the fourth quadrant after matrix review"),),
    )
    report = await run_reference_qualification(
        resolved, diagnostic, client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.calls[0].case_id == "diagnostic-1"
    assert report.ledger_used_before == 5 and report.ledger_used_after == 6
    assert report.exercised_reference_count == 0
    path = project_root / diagnostic.output_directory / REPORT_NAME
    payload = report.model_dump(mode="json")
    payload["evidence_type"] = "cloud_live"  # test-only parser fixture
    with pytest.raises(GeminiReferenceError, match="non-live or unsuccessful"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))
    with pytest.raises(GeminiReferenceError, match="remaining durable call budget"):
        await run_reference_qualification(
            resolved,
            options(
                project_tmp,
                output_directory=initial.output_directory + "-seventh",
                diagnostic_only=True,
                diagnostics=(("slot-1", "Refused seventh"),),
            ),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert len(interactions.calls) == 6


@pytest.mark.asyncio
async def test_diagnostic_requires_the_completed_matrix(
    project_root: Path, project_tmp: Path
) -> None:
    """An early failure ends the run; the reserve cannot be used to continue it."""

    resolved = reference_profile(project_root)
    gray = FakeInteractions(
        interaction(
            ((paint(lambda _: (128, 128, 128), module._fixture_image(None)), "image/jpeg"),)
        )
    )
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(gray),
        secret_loader=FakeSecretLoader(),
    )
    assert len(report.calls) == 1 and not report.passed
    with pytest.raises(GeminiReferenceError, match="incomplete matrix"):
        await run_reference_qualification(
            resolved,
            options(
                project_tmp,
                output_directory=report.options.output_directory + "-diagnostic",
                diagnostic_only=True,
                diagnostics=(("baseline", "Not allowed after an early failure"),),
            ),
            client_factory=FakeClientFactory(gray),
            secret_loader=FakeSecretLoader(),
        )
    assert len(gray.calls) == 1


@pytest.mark.asyncio
async def test_output_ledger_and_cloud_failure_gates_precede_provider(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    selected = options(
        project_tmp, max_calls=5, color_distance=0.05, minimum_fraction=0.7, minimum_ab_margin=0.6
    )
    with pytest.raises(GeminiReferenceError, match="allow-cloud"):
        await run_reference_qualification(
            resolved, selected.model_copy(update={"allow_cloud": False})
        )
    with pytest.raises(ValueError):
        await run_reference_qualification(
            resolved, options(project_tmp, output_directory="../outside")
        )
    with pytest.raises(ValueError):
        await run_reference_qualification(resolved, options(project_tmp, ledger_path="../outside"))
    report = await run_reference_qualification(
        resolved,
        selected,
        client_factory=FakeClientFactory(PaletteFollowingDouble(interaction())),
        secret_loader=FakeSecretLoader(),
    )
    assert report.options.color_distance == 0.05 and report.options.max_calls == 5
    with pytest.raises(GeminiReferenceError, match="must be new"):
        await run_reference_qualification(resolved, selected)
    with pytest.raises(GeminiReferenceError, match="already contains"):
        await run_reference_qualification(
            resolved, options(project_tmp, output_directory=selected.output_directory + "-new")
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_calls": True},
        {"max_calls": 4},
        {"diagnostics": (("slot-1", ""),)},
        {"max_calls": 5, "diagnostics": (("slot-2", "reason"),)},
        {"diagnostics": (("slot-1", "first"), ("slot-2", "second"))},
        {"diagnostics": (("single-a", "legacy case"),)},
        {"color_distance": float("nan")},
        {"minimum_fraction": 0.0},
        {"minimum_ab_margin": -0.1},
        {"diagnostic_only": True},
    ],
)
def test_invalid_operational_choices_fail(project_tmp: Path, overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        options(project_tmp, **overrides)


@pytest.mark.asyncio
async def test_transport_failure_stops_without_retry_and_does_not_qualify(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    interactions = FakeInteractions(interaction(), failure=RuntimeError("test provider failure"))
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert len(interactions.calls) == report.ledger_used_after == 1
    assert report.exercised_reference_count == 0 and not report.passed
    # The report records the real settled ledger row, not an assumed success.
    assert (report.calls[0].ledger_state, report.calls[0].attempt_count) == ("failed", 1)
    assert module._ledger_rows(resolved)[1][1][1:] == ("failed", 1)
    # The spent call has its witness; there is no separate start marker.
    names = sorted(item.name for item in module._binding_directory(resolved).iterdir())
    assert names == ["binding.json", "call-1.json"]
    ledger = GeminiCallLedger(
        project_root,
        ledger_directory(project_root, project_tmp) / "retry.sqlite3",
        reference_evidence_limit=6,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    with pytest.raises(ValueError, match="prohibits transport retries"):
        GeminiEditorAdapter(
            make_gemini_editor_settings(max_safe_transport_attempts=2),
            FakeSecretLoader(),
            ledger,
            call_role=GeminiCallRole.REFERENCE_EVIDENCE,
        )


@pytest.mark.asyncio
async def test_ignored_references_cannot_pass_color_metric(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    with io.BytesIO() as stream:
        Image.new("RGB", (256, 256), "gray").save(stream, format="JPEG")
        response = interaction(((stream.getvalue(), "image/jpeg"),))
    interactions = FakeInteractions(response)
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert len(report.calls) == 1 and not report.passed and report.exercised_reference_count == 0
    assert len(interactions.calls) == 1


@pytest.mark.asyncio
async def test_bound_route_fields_and_production_gate(
    project_root: Path, project_tmp: Path
) -> None:
    # Use the C06 adapter settings when generating evidence for that exact route.
    profile = load_runtime_settings(C06, project_root)
    r2_ledger(profile)
    provision_reference_ledger(profile)
    report = await run_reference_qualification(
        profile,
        options(project_tmp),
        client_factory=FakeClientFactory(PaletteFollowingDouble(interaction())),
        secret_loader=FakeSecretLoader(),
    )
    path = project_root / report.options.output_directory / REPORT_NAME
    evidence = report.model_dump(mode="json")
    evidence["evidence_type"] = "cloud_live"  # test-only report fixture, no real cloud claim
    sha256 = rewrite(path, evidence)
    payload = profile.settings.model_dump(mode="python")
    route = payload["editor"]["services"]["gemini-c06"]
    route["gemini_reference_evidence_path"] = str(path.relative_to(project_root))
    route["gemini_reference_evidence_sha256"] = sha256
    bound = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    assert bound.component_paths["editor_route:gemini-c06:gemini_reference_evidence"] == path
    assert _load_route_capabilities(bound, "gemini-c06").max_reference_images == 4
    soft_payload = bound.settings.model_dump(mode="python")
    soft_payload["editor"]["services"]["gemini-c06"]["gemini_mask_transport"] = "visual_hint"
    soft = resolve_runtime_settings(RuntimeSettings.model_validate(soft_payload), project_root)
    assert _load_route_capabilities(soft, "gemini-c06").max_reference_images == 0
    path.write_bytes(path.read_bytes() + b"tampered")
    with pytest.raises(CorrectionProductionError, match="capability evidence"):
        _load_route_capabilities(bound, "gemini-c06")
    for name, value in (
        ("gemini_reference_evidence_sha256", None),
        ("gemini_reference_evidence_sha256", "invalid"),
    ):
        route[name] = value
        with pytest.raises(ValidationError, match="reference evidence"):
            RuntimeSettings.model_validate(payload)
    route["gemini_reference_evidence_sha256"] = sha256
    route["gemini_reference_evidence_path"] = "../outside.json"
    with pytest.raises(ValueError):
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)


def test_cli_requires_allowance_and_refuses_out_of_range_caps_before_settings_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        module, "load_runtime_settings", lambda *args: pytest.fail("unexpected settings load")
    )
    base = ["--config", "unused.yaml", "--output", "runs/d2"]
    assert module.main(base) == 1
    assert module.main([*base, "--allow-cloud", "--max-calls", "4"]) == 1


def test_cli_project_root_rejects_missing_root_before_provider(project_tmp: Path) -> None:
    assert (
        module.main(
            [
                "--config",
                "configs/dev.yaml",
                "--project-root",
                str(project_tmp / "absent-project"),
                "--run-plan",
                "configs/reference-run-plan.json",
                "--allow-cloud",
            ]
        )
        == 1
    )


def test_cli_provisioning_prints_the_instance_id_and_never_creates_a_ledger(
    project_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    command = ["--config", C06, "--project-root", str(project_root), "--provision-ledger"]
    profile = load_runtime_settings(C06, project_root)
    assert module.main(command) == 1
    assert not module._canonical_ledger_path(profile).exists()
    capsys.readouterr()
    ledger = r2_ledger(profile)
    assert module.main(command) == 0
    output = capsys.readouterr().out
    assert ledger.instance_id in output and "tasks/STATUS.md" in output
    assert module.main(command) == 1


def test_reference_fields_cannot_bind_another_protocol(project_root: Path) -> None:
    profile = load_runtime_settings(C06, project_root)
    payload = profile.settings.model_dump(mode="python")
    payload["editor"]["services"]["sdxl"].update(
        gemini_reference_evidence_path="runs/report.json",
        gemini_reference_evidence_sha256="a" * 64,
    )
    with pytest.raises(ValidationError, match="Gemini route controls"):
        RuntimeSettings.model_validate(payload)


def test_capability_report_path_and_digest_must_be_paired(project_root: Path) -> None:
    resolved = reference_profile(project_root)
    with pytest.raises(ValueError, match="requires its bound SHA"):
        gemini_editor_capabilities_from_settings(
            resolved,
            mask_transport=MaskTransport.NONE,
            reference_report_path="runs/absent.json",
        )
    with pytest.raises(ValueError, match="must be paired"):
        gemini_editor_capabilities_from_settings(
            resolved,
            mask_transport=MaskTransport.NONE,
            reference_report_sha256="a" * 64,
        )


def test_nondefault_color_distance_changes_the_observed_fraction() -> None:
    # A colour a normalized distance of about 0.067 away from the first baseline colour.
    exact = module.derive_palette(TEST_NONCE)[0][0]
    shifted = tuple(v + 17 if v < 128 else v - 17 for v in exact)
    with io.BytesIO() as stream:
        Image.new("RGB", (256, 256), shifted).save(stream, format="PNG")
        data = stream.getvalue()
    tight, _ = module.slot_color_fractions(data, "baseline", 0.05, 65_536, TEST_NONCE)
    broad, _ = module.slot_color_fractions(data, "baseline", 0.08, 65_536, TEST_NONCE)
    assert tight[0] == 0.0 and broad[0] == 1.0


@pytest.mark.asyncio
async def test_cleanup_failure_retains_raw_candidate_and_never_qualifies(
    project_root: Path, project_tmp: Path
) -> None:
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)

    def failing_factory(**kwargs: object) -> object:
        client = factory(**kwargs)
        if len(factory.clients) == 1:
            # The first client is the zero-cost preflight client, which must close cleanly.
            return client

        def fail_close() -> None:
            raise RuntimeError("test-only cleanup failure")

        client.close = fail_close
        return client

    selected = options(project_tmp)
    report = await run_reference_qualification(
        reference_profile(project_root),
        selected,
        client_factory=failing_factory,
        secret_loader=FakeSecretLoader(),
    )
    assert report.ledger_used_after == 1 and not report.passed
    assert report.calls[0].candidate_sha256 is not None
    assert not report.calls[0].clients_closed
    candidate = project_root / selected.output_directory / "candidate-baseline.jpg"
    assert digest(candidate) == report.calls[0].candidate_sha256


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", ["duplicate", "nonfinite"])
async def test_duplicate_or_nonfinite_report_json_is_refused(
    project_root: Path, project_tmp: Path, corruption: str
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    raw = path.read_bytes()
    if corruption == "duplicate":
        path.write_bytes(raw[:-1] + b', "schema_version": "5"}')
    else:
        path.write_bytes(raw.replace(b'"minimum_fraction": 0.6', b'"minimum_fraction": NaN'))
    with pytest.raises(GeminiReferenceError, match="schema"):
        load_gemini_reference_evidence(resolved, path, digest(path))


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", [0, 1, 2, 3, "duplicate-first", "reverse-order"])
async def test_a_slot_that_does_not_follow_its_reference_ends_the_run_and_grants_nothing(
    project_root: Path, project_tmp: Path, fault: int | str
) -> None:
    class FaultDouble(PaletteFollowingDouble):
        async def create(self, **kwargs: object) -> object:
            blocks = kwargs["input"]
            refs = [block for block in blocks if block["type"] == "image"][1:]
            if fault == "duplicate-first":
                for block in refs[1:]:
                    block["data"] = refs[0]["data"]
            elif fault == "reverse-order":
                data = [block["data"] for block in reversed(refs)]
                for block, encoded in zip(refs, data, strict=True):
                    block["data"] = encoded
            else:
                # Ignore the input and hardwire A's colour in only this slot.
                refs[fault]["data"] = base64.b64encode(
                    module._fixture_image(module.derive_palette(TEST_NONCE)[0][fault])
                ).decode("ascii")
            return await super().create(**kwargs)

    resolved = reference_profile(project_root)
    interactions = FaultDouble(interaction())
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert report.exercised_reference_count == 0 and not report.passed
    # Baseline plus the interventions up to and including the first failing slot, no more.
    expected_calls = 1 if isinstance(fault, str) else fault + 2
    assert len(report.calls) == report.ledger_used_after == len(interactions.calls)
    assert len(report.calls) == expected_calls
    if not isinstance(fault, str):
        assert [item.slot for item in report.slot_comparisons if not item.passed] == [fault + 1]


@pytest.mark.asyncio
@pytest.mark.parametrize("ignored", [0, 1, 2, 3])
@pytest.mark.parametrize("reads", ["first-other", "last-other"])
async def test_correlated_proxy_ignoring_one_slot_cannot_qualify_any_count(
    project_root: Path, project_tmp: Path, ignored: int, reads: str
) -> None:
    others = [slot for slot in range(4) if slot != ignored]
    read_slot = others[0] if reads == "first-other" else others[-1]
    resolved = reference_profile(project_root)
    interactions = CorrelatedProxyDouble(interaction(), read_slot)
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert ignored not in interactions.decoded_slots
    assert report.exercised_reference_count == 0 and not report.passed
    # Fail closed on the first failed comparison: no further call is spent.
    assert len(report.calls) < len(module.CASE_IDS)
    assert len(interactions.calls) == report.ledger_used_after == len(report.calls)
    assert not all(item.passed for item in report.slot_comparisons)
    assert [item.slot for item in report.slot_comparisons if not item.passed]


def test_each_condition_of_a_slot_comparison_is_independently_enforced() -> None:
    selected = GeminiReferenceOptions.model_validate(
        {
            "experiment": None,
            "max_calls": 6,
            "allow_cloud": True,
            "output_directory": "runs/unused",
            "color_distance": 0.08,
            "minimum_fraction": 0.6,
            "minimum_ab_margin": 0.4,
            "diagnostics": (),
            "diagnostic_only": False,
        }
    )
    base_expected = [0.9, 0.9, 0.9, 0.9]
    baseline = fake_call("baseline", base_expected, [0.05] * 4)

    def comparison(expected: list[float], counter: list[float], *, base: list[float] | None = None):
        first = fake_call("baseline", base or base_expected, [0.05] * 4)
        return module._slot_comparisons((first, fake_call("slot-1", expected, counter)), selected)

    good = comparison([0.9, 0.9, 0.9, 0.9], [0.05, 0.05, 0.05, 0.05])
    assert good[0].passed and module._baseline_passes(baseline, selected)
    # The changed quadrant does not reach the required fraction.
    assert not comparison([0.5, 0.9, 0.9, 0.9], [0.05, 0.05, 0.05, 0.05])[0].passed
    # The changed quadrant is expected but not separated from the baseline colour.
    assert not comparison([0.9, 0.9, 0.9, 0.9], [0.6, 0.05, 0.05, 0.05])[0].passed
    # Only the cross-call contrast with the baseline fails.
    cross = comparison([0.75, 0.9, 0.9, 0.9], [0.25, 0.05, 0.05, 0.05], base=[0.6, 0.9, 0.9, 0.9])
    assert cross[0].changed_region_expected - cross[0].changed_region_counterfactual >= 0.4
    assert not cross[0].passed
    # An unchanged quadrant drifts away from the baseline colour.
    assert not comparison([0.9, 0.5, 0.9, 0.9], [0.05, 0.05, 0.05, 0.05])[0].passed
    # An unchanged quadrant keeps its fraction but gains the opposite colour.
    assert not comparison([0.9, 0.9, 0.9, 0.9], [0.05, 0.6, 0.05, 0.05])[0].passed
    # The baseline alone: coverage is enough but its own A/B margin is not.
    weak = fake_call("baseline", [0.7] * 4, [0.35] * 4)
    assert min(weak.expected_fractions or ()) >= selected.minimum_fraction
    assert not module._baseline_passes(weak, selected)


@pytest.mark.asyncio
async def test_margin_alone_rejects_otherwise_matching_pair(
    project_root: Path, project_tmp: Path
) -> None:
    _, _, payload, _, _ = await synthetic_report(project_root, project_tmp)
    calls = [module.ReferenceCall.model_validate(call) for call in payload["calls"][:2]]
    calls[1] = calls[1].model_copy(
        update={
            "expected_fractions": (0.7, *calls[1].expected_fractions[1:]),
            "counterfactual_fractions": (0.35, *calls[1].counterfactual_fractions[1:]),
        }
    )
    selected = options(project_tmp)
    assert min(calls[1].expected_fractions) >= selected.minimum_fraction
    assert not module._matrix_prefix_passes(calls, selected)


@pytest.mark.asyncio
async def test_mask_profile_is_bound_in_discovery_and_production(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    assert (
        load_gemini_reference_evidence(
            resolved, path, digest(path), mask_transport=MaskTransport.VISUAL_HINT
        )
        == 0
    )
    cap = gemini_editor_capabilities_from_settings(
        resolved,
        mask_transport=MaskTransport.VISUAL_HINT,
        reference_report_path=path,
        reference_report_sha256=digest(path),
    )
    assert cap.max_reference_images == 0 and cap.reference_support is ReferenceSupport.NONE


@pytest.mark.asyncio
async def test_installed_sdk_drift_is_refused(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    monkeypatch.setattr(module.genai, "__version__", "2.24.0")
    with pytest.raises(GeminiReferenceError, match="stale"):
        load_gemini_reference_evidence(resolved, path, digest(path))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("color_distance", 0.5, "schema"),
        ("minimum_ab_margin", 0.001, "configured floors"),
        ("minimum_fraction", 0.5, "configured floors"),
    ],
)
async def test_loader_refuses_operator_weakened_thresholds(
    project_root: Path, project_tmp: Path, field: str, value: float, reason: str
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    payload["options"][field] = value
    with pytest.raises(GeminiReferenceError, match=reason):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
async def test_same_length_candidate_swap_is_refused_even_when_metrics_are_identical(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    candidate = path.parent / "candidate-baseline.jpg"
    # JPEG decoders ignore bytes after EOI. Keep the length and decoded pixels equal.
    candidate.write_bytes(candidate.read_bytes() + b"AB")
    payload["calls"][0]["candidate_bytes"] += 2
    payload["calls"][0]["candidate_sha256"] = digest(candidate)
    report_digest = rewrite(path, payload)
    assert load_gemini_reference_evidence(resolved, path, report_digest) == 4
    candidate.write_bytes(candidate.read_bytes()[:-2] + b"CD")
    with pytest.raises(GeminiReferenceError, match="raw candidate changed"):
        load_gemini_reference_evidence(resolved, path, report_digest)


@pytest.mark.asyncio
async def test_three_attempt_profile_is_refused_before_ledger_output_or_key_access(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = reference_profile(project_root)
    bad = variant(
        resolved,
        project_root,
        lambda p: p["editor"]["gemini"].update(transport_retries=2),
    )
    monkeypatch.setattr(module, "_invocation_lock", lambda *args: pytest.fail("ledger accessed"))
    monkeypatch.setattr(module, "SecretLoader", lambda *args: pytest.fail("key accessed"))
    with pytest.raises(GeminiReferenceError, match="zero retries"):
        await run_reference_qualification(bad, options(project_tmp))
    assert not (project_root / options(project_tmp).output_directory).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["second-path", "delete", "replace", "reset"])
async def test_restart_refuses_switched_deleted_replaced_or_reset_ledger(
    project_root: Path, project_tmp: Path, damage: str
) -> None:
    resolved, path, payload, interactions, factory = await synthetic_report(
        project_root, project_tmp
    )
    ledger_path = module._canonical_ledger_path(resolved)
    if damage == "second-path":
        resolved = variant(
            resolved,
            project_root,
            lambda p: p["requirement_planner"].update(
                gemini_call_ledger_path=".tmp/second.sqlite3"
            ),
        )
        GeminiCallLedger(
            project_root,
            module._canonical_ledger_path(resolved),
            reference_evidence_limit=6,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    elif damage == "delete":
        ledger_path.unlink()
    elif damage == "replace":
        ledger_path.unlink()
        GeminiCallLedger(
            project_root,
            ledger_path,
            reference_evidence_limit=6,
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
        )
    else:
        with closing(sqlite3.connect(ledger_path)) as connection, connection:
            connection.execute(
                "DELETE FROM gemini_call_reservations WHERE role = 'reference_evidence'"
            )
    for loader in (False, True):
        with pytest.raises(GeminiReferenceError):
            if loader:
                load_gemini_reference_evidence(resolved, path, digest(path))
            else:
                await run_reference_qualification(
                    resolved,
                    options(
                        project_tmp,
                        output_directory=payload["options"]["output_directory"] + "-restart",
                    ),
                    client_factory=factory,
                    secret_loader=FakeSecretLoader(),
                )
    assert len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_partial_rollback_below_a_witness_is_refused_by_run_and_loader(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, interactions, factory = await synthetic_report(
        project_root, project_tmp
    )
    diagnostic = options(
        project_tmp,
        output_directory=payload["options"]["output_directory"] + "-diagnostic",
        diagnostic_only=True,
        diagnostics=(("slot-2", "Inspect the second quadrant after matrix review"),),
    )
    await run_reference_qualification(
        resolved, diagnostic, client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert len(interactions.calls) == 6
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    with (
        closing(sqlite3.connect(module._canonical_ledger_path(resolved))) as connection,
        connection,
    ):
        connection.execute(
            "DELETE FROM gemini_call_reservations "
            "WHERE role = 'reference_evidence' AND sequence_number = 6"
        )
    # The matrix report's own count (five) still holds; only the sixth witness exposes it.
    with pytest.raises(GeminiReferenceError, match="reset below its durable call witnesses"):
        load_gemini_reference_evidence(resolved, path, digest(path))
    with pytest.raises(GeminiReferenceError, match="reset below its durable call witnesses"):
        await run_reference_qualification(
            resolved,
            options(
                project_tmp,
                output_directory=payload["options"]["output_directory"] + "-again",
                diagnostic_only=True,
                diagnostics=(("slot-3", "Must not reopen the sixth call"),),
            ),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert len(interactions.calls) == 6


def rebind(resolved: ResolvedRuntimeSettings, root: Path) -> ResolvedRuntimeSettings:
    return variant(resolved, root)


@pytest.mark.asyncio
async def test_byte_identical_copy_still_loads_but_cannot_continue_spending(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, interactions, factory = await synthetic_report(
        project_root, project_tmp
    )
    copy_root = project_root.parent / "project-copy"
    shutil.copytree(project_root, copy_root)
    copied = rebind(resolved, copy_root)
    copied_path = copy_root / path.relative_to(project_root)
    assert load_gemini_reference_evidence(copied, copied_path, digest(copied_path)) == 4
    # The operating-system file identity still guards a run on the copy.
    with pytest.raises(GeminiReferenceError, match="differs from provisioned identity"):
        await run_reference_qualification(
            copied,
            options(
                project_tmp,
                output_directory=payload["options"]["output_directory"] + "-copy",
                diagnostic_only=True,
                diagnostics=(("slot-1", "Copy must not continue spending"),),
            ),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_backup_and_restore_with_the_same_instance_id_still_loads(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, interactions, factory = await synthetic_report(
        project_root, project_tmp
    )
    ledger_path = module._canonical_ledger_path(resolved)
    instance, _, original_identity = module._ledger_snapshot(resolved)
    restored = ledger_path.with_name("restored.sqlite3")
    with (
        closing(sqlite3.connect(ledger_path)) as source,
        closing(sqlite3.connect(restored)) as copy,
    ):
        source.backup(copy)
    for suffix in ("", "-wal", "-shm"):
        Path(str(ledger_path) + suffix).unlink(missing_ok=True)
    os.replace(restored, ledger_path)
    restored_instance, _, restored_identity = module._ledger_snapshot(resolved)
    assert restored_instance == instance and restored_identity != original_identity
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    with pytest.raises(GeminiReferenceError, match="differs from provisioned identity"):
        await run_reference_qualification(
            resolved,
            options(
                project_tmp,
                output_directory=payload["options"]["output_directory"] + "-restore",
                diagnostic_only=True,
                diagnostics=(("slot-1", "Restore must not continue spending"),),
            ),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_portable_check_needs_the_instance_and_count_but_not_the_namespace(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    directory = module._binding_directory(resolved)
    witness = directory / "call-2.json"
    original = witness.read_bytes()
    saved = json.loads(original)
    saved["request_sha256"] = "e" * 64
    witness.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(GeminiReferenceError, match="witness differs"):
        load_gemini_reference_evidence(resolved, path, digest(path))
    witness.write_bytes(original)
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    # The ledger rows bind each call; witness files only add rollback detection and a
    # report-digest check, so a report without them still loads against the same ledger.
    shutil.rmtree(directory)
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4


@pytest.mark.asyncio
async def test_loader_refuses_a_different_instance_id_with_a_sufficient_count(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    ledger_path = module._canonical_ledger_path(resolved)
    original = module._ledger_snapshot(resolved)[0]
    other = "0" * 32 if original != "0" * 32 else "1" * 32
    with closing(sqlite3.connect(ledger_path)) as connection, connection:
        connection.execute("UPDATE gemini_call_ledger_meta SET store_instance_id = ?", (other,))
    assert module._ledger_snapshot(resolved)[1] == 5
    with pytest.raises(GeminiReferenceError, match="identity or count changed"):
        load_gemini_reference_evidence(resolved, path, digest(path))


@pytest.mark.asyncio
async def test_loader_refuses_a_lower_count_with_the_same_instance_id(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    # Without the namespace only the recorded count can expose the rollback.
    shutil.rmtree(module._binding_directory(resolved))
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    with (
        closing(sqlite3.connect(module._canonical_ledger_path(resolved))) as connection,
        connection,
    ):
        connection.execute(
            "DELETE FROM gemini_call_reservations "
            "WHERE role = 'reference_evidence' AND sequence_number > 3"
        )
    assert module._ledger_snapshot(resolved)[1] == 3
    with pytest.raises(GeminiReferenceError, match="identity or count changed"):
        load_gemini_reference_evidence(resolved, path, digest(path))


def test_provisioning_refuses_a_retrying_profile_before_creating_anything(
    project_root: Path,
) -> None:
    resolved = variant(
        one_attempt_profile(project_root),
        project_root,
        lambda p: p["editor"]["gemini"].update(transport_retries=2),
    )
    r2_ledger(resolved)
    with pytest.raises(GeminiReferenceError, match="zero retries"):
        provision_reference_ledger(resolved)
    assert not module._binding_directory(resolved).exists()


@pytest.mark.asyncio
async def test_failed_credential_preflight_leaves_the_allowance_usable(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    with pytest.raises(GeminiReferenceError, match="credential preflight") as refused:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=factory,
            secret_loader=FakeSecretLoader(fail=True),
        )
    assert DUMMY_KEY not in str(refused.value) and refused.value.__cause__ is None
    assert not interactions.calls and not factory.clients
    assert not (project_root / options(project_tmp).output_directory).exists()
    assert [item.name for item in module._binding_directory(resolved).iterdir()] == ["binding.json"]
    assert await module._new_ledger(resolved).used(GeminiCallRole.REFERENCE_EVIDENCE) == 0
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.exercised_reference_count == 4 and len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_refused_request_preflight_leaves_the_allowance_usable(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    tiny = variant(resolved, project_root, one_byte_image_budget)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    with pytest.raises(GeminiReferenceError, match="preflight refused"):
        await run_reference_qualification(
            tiny, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
        )
    assert not interactions.calls and not factory.clients
    assert [item.name for item in module._binding_directory(resolved).iterdir()] == ["binding.json"]
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.passed and len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_each_witness_follows_its_reservation_and_precedes_dispatch(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    observed: list[tuple[int, bool, int]] = []

    class WitnessProbe(PaletteFollowingDouble):
        async def create(self, **kwargs: object) -> object:
            number = len(self.calls) + 1
            observed.append(
                (
                    number,
                    (directory / f"call-{number}.json").exists(),
                    module._ledger_snapshot(resolved)[1],
                )
            )
            return await super().create(**kwargs)

    await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(WitnessProbe(interaction())),
        secret_loader=FakeSecretLoader(),
    )
    assert observed == [(number, True, number) for number in range(1, 6)]


@pytest.mark.asyncio
async def test_restart_needs_zero_reservations_and_zero_witnesses(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    (module._binding_directory(resolved) / "call-1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(GeminiReferenceError):
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert not interactions.calls
    assert not (project_root / options(project_tmp).output_directory).exists()


@pytest.mark.asyncio
async def test_call_option_above_the_configured_ceiling_is_refused_before_any_effect(
    project_root: Path, project_tmp: Path
) -> None:
    """Decision 314(1): the ceiling is ``gemini_reference_evidence_logical_call_limit``."""

    resolved = reference_profile(project_root)
    planner = resolved.settings.requirement_planner
    assert planner is not None and planner.gemini_reference_evidence_logical_call_limit == 6
    with pytest.raises(GeminiReferenceError, match="exceed the configured ceiling"):
        await run_reference_qualification(resolved, options(project_tmp, max_calls=7))
    assert not (project_root / options(project_tmp).output_directory).exists()


@pytest.mark.parametrize("value", [0, -1, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 6.0, "6"])
def test_reference_evidence_limit_is_required_and_validated(
    project_root: Path, value: object
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    planner = payload["requirement_planner"]
    assert planner["gemini_reference_evidence_logical_call_limit"] == 6
    planner["gemini_reference_evidence_logical_call_limit"] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)
    planner["gemini_reference_evidence_logical_call_limit"] = 9
    raised = RuntimeSettings.model_validate(payload).requirement_planner
    assert raised is not None and raised.gemini_reference_evidence_logical_call_limit == 9
    del planner["gemini_reference_evidence_logical_call_limit"]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.asyncio
async def test_missing_provisioning_never_creates_ledger_or_output(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = one_attempt_profile(project_root)
    with pytest.raises(GeminiReferenceError, match="not provisioned"):
        await run_reference_qualification(resolved, options(project_tmp))
    assert not module._canonical_ledger_path(resolved).exists()
    assert not (project_root / options(project_tmp).output_directory).exists()


def test_canonical_ledger_limits_and_busy_timeout_follow_profile(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = reference_profile(project_root)

    def mutate(payload: dict[str, object]) -> None:
        # Non-default and large enough for a first bootstrap to finish inside it (R3-CI-FIX15).
        payload["requirement_planner"]["gemini_ledger_busy_timeout_ms"] = 7_077
        payload["requirement_planner"]["gemini_planner_logical_call_limit"] = 7
        payload["editor"]["gemini"]["max_calls_per_run"] = 3

    updated = variant(resolved, project_root, mutate)
    real_connect = module.SqliteDriver.connect
    observed = []

    def capture_connect(driver, *args: object, **kwargs: object):
        observed.append(kwargs["timeout"])
        return real_connect(driver, *args, **kwargs)

    monkeypatch.setattr(module.SqliteDriver, "connect", capture_connect)
    ledger = module._new_ledger(updated)
    assert ledger.path == updated.component_paths["gemini_call_ledger"]
    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 3
    assert ledger.limit_for(GeminiCallRole.PLANNER) == 7
    assert module._ledger_snapshot(updated)[1] == 0
    assert observed and all(value == 7.077 for value in observed)


def test_provisioning_is_explicit_create_only_and_never_a_reset(project_root: Path) -> None:
    resolved = reference_profile(project_root)
    with pytest.raises(FileExistsError):
        provision_reference_ledger(resolved)
    original = module._canonical_ledger_path(resolved)
    original.unlink()
    with pytest.raises(FileExistsError):
        provision_reference_ledger(resolved)
    assert not original.exists()
    # Deleting both stores must not let provisioning mint a fresh, empty ledger.
    shutil.rmtree(module._binding_directory(resolved))
    with pytest.raises(GeminiReferenceError, match="never creates a ledger"):
        provision_reference_ledger(resolved)
    assert not original.exists() and not module._binding_directory(resolved).exists()


def test_provisioning_a_missing_ledger_is_refused_and_creates_nothing(project_root: Path) -> None:
    resolved = one_attempt_profile(project_root)
    with pytest.raises(GeminiReferenceError, match="never creates a ledger"):
        provision_reference_ledger(resolved)
    assert not module._canonical_ledger_path(resolved).exists()
    assert not list((project_root / ".tmp").glob("gemini-reference-evidence-v2*"))


@pytest.mark.asyncio
async def test_reprovisioning_after_losing_only_the_namespace_is_refused_when_spent(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, _, _, _, _ = await synthetic_report(project_root, project_tmp)
    shutil.rmtree(module._binding_directory(resolved))
    with pytest.raises(GeminiReferenceError, match="already spent"):
        provision_reference_ledger(resolved)
    assert not module._binding_directory(resolved).exists()


@pytest.mark.asyncio
async def test_failed_provisioning_leaves_no_partial_state_and_returns_the_instance(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = one_attempt_profile(project_root)
    ledger = r2_ledger(base)
    for index in range(4):
        await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"r2-existing-{index}")
    strict = variant(
        base, project_root, lambda p: p["editor"]["gemini"].update(max_calls_per_run=3)
    )

    def leftovers() -> list[Path]:
        return list((project_root / ".tmp").glob("gemini-reference-evidence-v2*"))

    with pytest.raises(GeminiCallLedgerError):
        provision_reference_ledger(strict)
    assert leftovers() == []
    with monkeypatch.context() as patch:

        def failing_write(*args: object, **kwargs: object) -> None:
            raise OSError("test-only write failure")

        patch.setattr(module, "_write_new_json", failing_write)
        with pytest.raises(OSError, match="test-only"):
            provision_reference_ledger(base)
    assert leftovers() == []
    instance = provision_reference_ledger(base)
    assert instance == ledger.instance_id == module._ledger_snapshot(base)[0]
    assert [item.name for item in leftovers()] == ["gemini-reference-evidence-v2"]
    assert (module._binding_directory(base) / "binding.json").is_file()


def test_snapshot_never_creates_or_writes_a_ledger(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = reference_profile(project_root)
    ledger_path = module._canonical_ledger_path(resolved)
    real_connect = module.SqliteDriver.connect

    def racing_connect(driver, *args: object, **kwargs: object):
        # The ledger disappears between the identity check and the open.
        for suffix in ("", "-wal", "-shm"):
            Path(str(ledger_path) + suffix).unlink(missing_ok=True)
        return real_connect(driver, *args, **kwargs)

    monkeypatch.setattr(module.SqliteDriver, "connect", racing_connect)
    with pytest.raises(GeminiReferenceError, match="missing or invalid"):
        module._ledger_snapshot(resolved)
    assert not ledger_path.exists()


def test_held_lock_message_names_concurrent_stale_unreadable_and_unprovisioned(
    project_root: Path,
) -> None:
    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    lock = directory / "invocation.lock"

    def refused() -> str:
        with pytest.raises(GeminiReferenceError) as error, module._invocation_lock(resolved):
            pass
        return str(error.value)

    lock.write_text(json.dumps({"pid": os.getpid()}), encoding="ascii")
    assert "concurrent reference invocation holds the lock" in refused()
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        child.wait(timeout=60)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
    lock.write_text(json.dumps({"pid": child.pid}), encoding="ascii")
    message = refused()
    assert "stale invocation lock remains after a crashed run" in message
    assert "never cleaned automatically" in message and "concurrent" not in message
    lock.write_text("not json", encoding="ascii")
    assert "owner record is unreadable" in refused()
    assert lock.exists()  # a refusal never removes the lock
    lock.unlink()
    shutil.rmtree(directory)
    assert "not provisioned" in refused()


def test_oversized_lock_record_is_read_bounded_and_never_a_live_owner(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewer N1 regression: a valid JSON prefix padded past the limit names no owner.

    The record names this live process, so a parser that reads the whole file and slices it
    afterwards (or skips the size check) reports a concurrent owner. At most limit + 1 bytes
    may be read through a bounded stream, and the refusal never removes the lock.
    """

    resolved = reference_profile(project_root)
    lock = module._binding_directory(resolved) / "invocation.lock"
    limit = module._LOCK_RECORD_LIMIT
    assert limit == 256
    real_open = Path.open
    reads: list[tuple[int, int]] = []

    class CountingStream:
        def __init__(self, stream: io.BufferedReader) -> None:
            self._stream = stream

        def __enter__(self) -> CountingStream:
            return self

        def __exit__(self, *exc: object) -> None:
            self._stream.close()

        def read(self, size: int = -1) -> bytes:
            data = self._stream.read(size)
            reads.append((size, len(data)))
            return data

    def spy_open(self: Path, *args: object, **kwargs: object) -> object:
        stream = real_open(self, *args, **kwargs)  # type: ignore[call-overload]
        return CountingStream(stream) if self == lock else stream

    def deny_read_bytes(self: Path) -> bytes:
        raise AssertionError("the lock record must be read through a bounded stream")

    record = json.dumps({"pid": os.getpid()}).encode("ascii")
    for size, oversized in ((limit, False), (limit + 1, True), (4108, True), (1_000_013, True)):
        lock.write_bytes(record + b" " * (size - len(record)))
        reads.clear()
        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", spy_open)
            patch.setattr(Path, "read_bytes", deny_read_bytes)
            message = module._held_lock_message(lock)
        assert reads and all(0 <= requested <= limit + 1 for requested, _ in reads)
        assert sum(count for _, count in reads) <= limit + 1
        if oversized:
            assert "owner record is unreadable" in message and "oversized" in message
            assert "concurrent reference invocation" not in message
            assert f"pid {os.getpid()}" not in message
        else:
            assert "concurrent reference invocation holds the lock" in message
        assert lock.stat().st_size == size  # nothing is removed or rewritten
    with pytest.raises(GeminiReferenceError, match="oversized"), module._invocation_lock(resolved):
        pass
    assert lock.exists()


def test_process_liveness_probe_distinguishes_a_running_and_an_exited_process() -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        child.wait(timeout=60)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
    assert module._process_is_alive(os.getpid())
    assert not module._process_is_alive(child.pid)
    assert not module._process_is_alive(0)


@pytest.mark.asyncio
async def test_concurrent_invocation_is_refused_without_an_extra_dispatch(
    project_root: Path, project_tmp: Path
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()

    class BlockingDouble(PaletteFollowingDouble):
        async def create(self, **kwargs: object) -> object:
            entered.set()
            await asyncio.wait_for(release.wait(), 5)
            return await super().create(**kwargs)

    resolved = reference_profile(project_root)
    interactions = BlockingDouble(interaction())
    factory = FakeClientFactory(interactions)
    task = asyncio.create_task(
        run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(GeminiReferenceError, match="concurrent"):
            await run_reference_qualification(
                resolved,
                options(
                    project_tmp, output_directory=options(project_tmp).output_directory + "-other"
                ),
                client_factory=factory,
                secret_loader=FakeSecretLoader(),
            )
    finally:
        release.set()
        await asyncio.wait_for(task, 10)
    assert len(interactions.calls) == 5


def edit_ledger(resolved: ResolvedRuntimeSettings, statement: str, parameters: tuple = ()) -> None:
    with (
        closing(sqlite3.connect(module._canonical_ledger_path(resolved))) as connection,
        connection,
    ):
        connection.execute(statement, parameters)


ROW_UPDATE = (
    "UPDATE gemini_call_reservations SET {column} = ? "
    "WHERE role = 'reference_evidence' AND sequence_number = ?"
)


async def forge_same_instance_ledger(
    target: ResolvedRuntimeSettings, root: Path, instance: str, logical_ids: list[str]
) -> None:
    """Test-only: a fresh ledger carrying the report's instance ID and chosen reservations."""

    ledger_path = module._canonical_ledger_path(target)
    for suffix in ("", "-wal", "-shm"):
        Path(str(ledger_path) + suffix).unlink(missing_ok=True)
    GeminiCallLedger(
        root,
        ledger_path,
        reference_evidence_limit=6,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    edit_ledger(target, "UPDATE gemini_call_ledger_meta SET store_instance_id = ?", (instance,))
    forged = GeminiCallLedger(
        root,
        ledger_path,
        reference_evidence_limit=6,
        require_existing=True,
        expected_instance_id=instance,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        planner_limit=6,
        busy_timeout_ms=5_000,
    )
    for logical in logical_ids:
        reservation = await forged.reserve(GeminiCallRole.REFERENCE_EVIDENCE, logical)
        assert await forged.claim_transport_attempt(reservation)
        await forged.settle(reservation, "completed")


def normalized_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) / 3) / 255


def test_palette_is_a_content_blind_nonce_function_with_a_comfortable_separation() -> None:
    nonces = [f"{index:032x}" for index in range(300)]
    baseline_by_slot: list[set[tuple[int, int, int]]] = [set() for _ in range(4)]
    intervention_by_slot: list[set[tuple[int, int, int]]] = [set() for _ in range(4)]
    for nonce in nonces:
        baseline, intervention = module.derive_palette(nonce)
        assert module.derive_palette(nonce) == (baseline, intervention)
        assert sorted((*baseline, *intervention)) == sorted(module.VETTED_PALETTE)
        for slot in range(4):
            baseline_by_slot[slot].add(baseline[slot])
            intervention_by_slot[slot].add(intervention[slot])
    # An ordinal proxy has no stable colour per position in either state.
    assert all(len(seen) >= 6 for seen in (*baseline_by_slot, *intervention_by_slot))
    everything = (*module.VETTED_PALETTE, module._GRAY)
    smallest = min(normalized_distance(a, b) for a, b in itertools.combinations(everything, 2))
    assert smallest + 1e-9 >= module.MAX_COLOR_DISTANCE * 2
    # The historical profile keeps the old 0.2 margin; it is now a required policy choice.
    from tests.support.qualification import TEST_FIXTURE_PLAN

    assert TEST_FIXTURE_PLAN.minimum_ab_margin_floor == module.MAX_COLOR_DISTANCE
    # The old red/orange pair was only 80 RGB units apart; no vetted pair is below 200.
    assert min(math.dist(a, b) for a, b in itertools.combinations(module.VETTED_PALETTE, 2)) >= 200


@pytest.mark.parametrize("bad", ["", "x" * 32, "A" * 32, "a" * 31, "a" * 33, 5, None])
def test_palette_derivation_refuses_an_invalid_nonce(bad: object) -> None:
    with pytest.raises(ValueError):
        module.derive_palette(bad)  # type: ignore[arg-type]


def test_each_run_draws_a_fresh_32_hex_nonce() -> None:
    draws = {REAL_FRESH_NONCE() for _ in range(64)}
    assert len(draws) == 64
    assert all(len(item) == 32 and set(item) <= set("0123456789abcdef") for item in draws)


def test_matrix_depends_on_the_nonce_but_not_the_source(project_root: Path) -> None:
    resolved = reference_profile(project_root)
    first = build_reference_matrix(resolved, TEST_NONCE)
    second = build_reference_matrix(resolved, "1" * 32)
    assert [r.request_id for r in first] != [r.request_id for r in second]
    assert [r.plan_sha256 for r in first] != [r.plan_sha256 for r in second]
    assert first[0].source == second[0].source
    assert any(
        a.image.data != b.image.data
        for x, y in zip(first, second, strict=True)
        for a, b in zip(x.references, y.references, strict=True)
    )


def test_every_vetted_colour_matches_only_its_own_slot_at_the_largest_tolerance() -> None:
    baseline, intervention = module.derive_palette(TEST_NONCE)
    for colour in module.VETTED_PALETTE:
        with io.BytesIO() as stream:
            Image.new("RGB", (256, 256), colour).save(stream, format="PNG")
            data = stream.getvalue()
        expected, counter = module.slot_color_fractions(
            data, "baseline", module.MAX_COLOR_DISTANCE, 65_536, TEST_NONCE
        )
        assert expected == tuple(1.0 if colour == baseline[i] else 0.0 for i in range(4))
        assert counter == tuple(1.0 if colour == intervention[i] else 0.0 for i in range(4))
    with io.BytesIO() as stream:
        Image.new("RGB", (256, 256), module._GRAY).save(stream, format="PNG")
        gray = module.slot_color_fractions(
            stream.getvalue(), "baseline", module.MAX_COLOR_DISTANCE, 65_536, TEST_NONCE
        )
    assert gray == ((0.0,) * 4, (0.0,) * 4)


def test_color_distance_is_metric_bound_and_margin_floor_is_profile_bound(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    floor = resolved.settings.qualification.fixture_plan.minimum_ab_margin_floor
    options(
        project_tmp,
        color_distance=module.MAX_COLOR_DISTANCE,
        minimum_ab_margin=floor,
    )
    with pytest.raises(ValidationError):
        options(project_tmp, color_distance=module.MAX_COLOR_DISTANCE + 1e-6)
    with pytest.raises(GeminiReferenceError, match="configured floors"):
        module._require_options_policy(
            resolved, options(project_tmp, minimum_ab_margin=floor - 1e-6)
        )


def blind_colours(kind: str, refs: list[bytes]) -> list[tuple[int, int, int]]:
    vetted = module.VETTED_PALETTE
    if kind == "ordinal":
        # A fixed, position-only assignment learned from some other run.
        return list(module.derive_palette("1" * 32)[0])
    if kind == "length":
        return [vetted[len(ref) % len(vetted)] for ref in refs]
    return [vetted[hashlib.sha256(ref).digest()[0] % len(vetted)] for ref in refs]


class BlindProxyDouble(FakeInteractions):
    """Test double that never reads reference pixels: ordinal, length or hash only."""

    def __init__(self, response: object, kind: str) -> None:
        super().__init__(response)
        self.kind = kind

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        encoded = decoded(kwargs)
        colours = blind_colours(self.kind, encoded[1:])
        return interaction(((paint(lambda index: colours[index], encoded[0]), "image/jpeg"),))


@pytest.mark.parametrize("kind", ["ordinal", "length", "hash"])
def test_content_blind_proxies_almost_never_match_the_nonce_derived_baseline(
    project_root: Path, kind: str
) -> None:
    resolved = reference_profile(project_root)
    hits = 0
    for index in range(2, 42):
        nonce = f"{index:032x}"
        refs = [r.image.data for r in build_reference_matrix(resolved, nonce)[0].references]
        hits += tuple(blind_colours(kind, refs)) == module.derive_palette(nonce)[0]
    assert hits <= 2


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["ordinal", "length", "hash"])
async def test_content_blind_proxies_cannot_qualify(
    project_root: Path, project_tmp: Path, kind: str
) -> None:
    resolved = reference_profile(project_root)
    interactions = BlindProxyDouble(interaction(), kind)
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert report.exercised_reference_count == 0 and not report.passed
    assert len(report.calls) < len(module.CASE_IDS)


def recode_references(kwargs: dict[str, object]) -> None:
    """Re-encode every reference with equal pixels but different bytes (test-only)."""

    blocks = kwargs["input"]
    assert isinstance(blocks, list)
    for block in [item for item in blocks if item["type"] == "image"][1:]:
        info = PngInfo()
        info.add_text("note", "same pixels, different bytes")
        with (
            Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image,
            io.BytesIO() as stream,
        ):
            image.convert("RGB").save(stream, format="PNG", compress_level=0, pnginfo=info)
            block["data"] = base64.b64encode(stream.getvalue()).decode("ascii")


class EncodingControlDouble(FakeInteractions):
    """Follows reference pixels, or looks reference bytes up in a table of the exact fixture."""

    def __init__(
        self, response: object, *, recode_bytes: bool, by_bytes: bool, table: dict[str, object]
    ) -> None:
        super().__init__(response)
        self.recode_bytes, self.by_bytes, self.table = recode_bytes, by_bytes, table

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if self.recode_bytes:
            recode_references(kwargs)
        refs = decoded(kwargs)
        if self.by_bytes:
            colours = [
                self.table.get(hashlib.sha256(r).hexdigest(), (128, 128, 128)) for r in refs[1:]
            ]
        else:
            colours = [first_pixel(r) for r in refs[1:]]
        return interaction(((paint(lambda index: colours[index], refs[0]), "image/jpeg"),))


def test_recoding_keeps_pixels_and_changes_bytes(project_root: Path) -> None:
    resolved = reference_profile(project_root)
    reference = build_reference_matrix(resolved, TEST_NONCE)[0].references[0].image.data
    block = {"type": "image", "data": base64.b64encode(reference).decode("ascii")}
    kwargs = {"input": [dict(block), block]}
    recode_references(kwargs)
    recoded = base64.b64decode(block["data"])
    assert recoded != reference and first_pixel(recoded) == first_pixel(reference)
    assert hashlib.sha256(recoded).digest() != hashlib.sha256(reference).digest()
    assert len(recoded) != len(reference)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("recode_bytes", "by_bytes", "expected"),
    [(False, False, 4), (True, False, 4), (False, True, 4), (True, True, 0)],
)
async def test_equal_pixels_in_other_encodings_separate_decoding_from_byte_oracles(
    project_root: Path, project_tmp: Path, recode_bytes: bool, by_bytes: bool, expected: int
) -> None:
    """A byte-keyed oracle depends on each uploaded reference's own bytes, not on the nonce.

    The eight swatch encodings are public and nonce-independent, so a fixture-aware table
    over them passes the unmodified matrix (case False/True): it is equivalent to decoding
    a solid swatch and still depends on each slot's uploaded reference. The live harness
    never re-encodes, so the re-encoding control is test-only: re-encoding keeps every
    pixel, a provider that decodes the references still follows them, and the table loses
    its keys. That separates content decoding from byte keying; it does not make the live
    evidence defeat a fixture-aware table.
    """

    resolved = reference_profile(project_root)
    table = {
        hashlib.sha256(ref.image.data).hexdigest(): first_pixel(ref.image.data)
        for request in build_reference_matrix(resolved, TEST_NONCE)
        for ref in request.references
    }
    interactions = EncodingControlDouble(
        interaction(), recode_bytes=recode_bytes, by_bytes=by_bytes, table=table
    )
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert report.exercised_reference_count == expected and report.passed == bool(expected)


@pytest.mark.asyncio
async def test_report_binds_each_call_to_its_exact_ledger_row_and_witness(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    assert payload["nonce"] == TEST_NONCE
    assert (payload["palette_baseline"], payload["palette_intervention"]) == tuple(
        [list(item) for item in group] for group in module.derive_palette(TEST_NONCE)
    )
    rows = module._ledger_rows(resolved)[1]
    assert sorted(rows) == [1, 2, 3, 4, 5]
    instance = payload["ledger_instance_id"]
    for number, call in enumerate(payload["calls"], start=1):
        logical = hashlib.sha256(
            f"gemini-reference-{call['case_id']}-{TEST_NONCE}".encode()
        ).hexdigest()
        assert call["sequence_number"] == number and call["logical_call_sha256"] == logical
        assert (call["ledger_state"], call["attempt_count"]) == ("completed", 1)
        assert rows[number] == (logical, "completed", 1)
        witness = json.loads(
            (module._binding_directory(resolved) / f"call-{number}.json").read_bytes()
        )
        assert witness == {
            "instance_id": instance,
            "nonce": TEST_NONCE,
            "request_sha256": call["request_sha256"],
            "logical_call_sha256": logical,
            "sequence_number": number,
            "state": "dispatch_started",
            "attempt_count": 1,
        }
        assert payload["witness_sha256"][number - 1] == module._canonical_sha256(witness)
    assert not list(module._binding_directory(resolved).glob("*.probe"))
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("namespace", [True, False])
@pytest.mark.parametrize("forgery", ["foreign-ids", "swapped-ids", "state", "attempts"])
async def test_ledger_without_the_exact_per_call_rows_is_refused_with_instance_and_count(
    project_root: Path, project_tmp: Path, namespace: bool, forgery: str
) -> None:
    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    if not namespace:
        shutil.rmtree(module._binding_directory(resolved))
    rows = module._ledger_rows(resolved)[1]
    if forgery == "foreign-ids":
        for number in rows:
            forged = hashlib.sha256(f"forged-{number}".encode()).hexdigest()
            edit_ledger(resolved, ROW_UPDATE.format(column="logical_call_sha256"), (forged, number))
    elif forgery == "swapped-ids":
        first, second = rows[2][0], rows[3][0]
        update = ROW_UPDATE.format(column="logical_call_sha256")
        edit_ledger(resolved, update, ("e" * 64, 2))
        edit_ledger(resolved, update, (first, 3))
        edit_ledger(resolved, update, (second, 2))
    elif forgery == "state":
        edit_ledger(resolved, ROW_UPDATE.format(column="state"), ("failed", 4))
    else:
        edit_ledger(resolved, ROW_UPDATE.format(column="attempt_count"), (0, 1))
    instance, used, _ = module._ledger_snapshot(resolved)
    assert used == 5 and instance == module._ledger_rows(resolved)[0]
    with pytest.raises(GeminiReferenceError, match="not recorded in the ledger"):
        load_gemini_reference_evidence(resolved, path, digest(path))


@pytest.mark.asyncio
@pytest.mark.parametrize("namespace", [True, False])
async def test_unchanged_report_transplanted_onto_a_forged_ledger_is_refused(
    project_root: Path, project_tmp: Path, namespace: bool
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    copy_root = project_root.parent / "transplant"
    shutil.copytree(project_root, copy_root)
    target = rebind(resolved, copy_root)
    copied_path = copy_root / path.relative_to(project_root)
    assert load_gemini_reference_evidence(target, copied_path, digest(copied_path)) == 4
    await forge_same_instance_ledger(
        target, copy_root, payload["ledger_instance_id"], [f"attacker-{i}" for i in range(5)]
    )
    if not namespace:
        shutil.rmtree(module._binding_directory(target))
    assert module._ledger_snapshot(target)[:2] == (payload["ledger_instance_id"], 5)
    with pytest.raises(GeminiReferenceError, match="not recorded in the ledger"):
        load_gemini_reference_evidence(target, copied_path, digest(copied_path))


@pytest.mark.asyncio
async def test_wholesale_ledger_forgery_with_the_exact_rows_is_the_documented_trust_boundary(
    project_root: Path, project_tmp: Path
) -> None:
    """Documents what is out of scope: someone who rebuilds the exact rows is not detected.

    Reaching this takes administrator-level control of the ledger store plus the report's
    nonce. The loader's job is to refuse every forgery short of that, which the tests above
    cover, and the project documents the residual boundary rather than claiming more.
    """

    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    copy_root = project_root.parent / "wholesale"
    shutil.copytree(project_root, copy_root)
    target = rebind(resolved, copy_root)
    await forge_same_instance_ledger(
        target,
        copy_root,
        payload["ledger_instance_id"],
        [f"gemini-reference-{case}-{TEST_NONCE}" for case in module.CASE_IDS],
    )
    copied_path = copy_root / path.relative_to(project_root)
    assert load_gemini_reference_evidence(target, copied_path, digest(copied_path)) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "target",
    [
        "nonce",
        "palette-baseline",
        "palette-intervention",
        "call-logical-id",
        "call-sequence",
        "call-state",
    ],
)
async def test_nonce_palette_and_call_identity_are_bound_in_the_report(
    project_root: Path, project_tmp: Path, target: str
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    if target == "nonce":
        payload["nonce"] = "f" * 32
    elif target == "palette-baseline":
        payload["palette_baseline"][0] = [1, 2, 3]
    elif target == "palette-intervention":
        payload["palette_intervention"][3] = [1, 2, 3]
    elif target == "call-logical-id":
        payload["calls"][2]["logical_call_sha256"] = "e" * 64
    elif target == "call-sequence":
        payload["calls"][1]["sequence_number"] = 4
    else:
        payload["calls"][1]["ledger_state"] = "failed"
    with pytest.raises(GeminiReferenceError, match="schema"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
async def test_a_consistent_nonce_swap_is_refused_by_the_ledger_or_the_metric(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    other = "f" * 32
    payload["nonce"] = other
    baseline, intervention = module.derive_palette(other)
    payload["palette_baseline"] = [list(item) for item in baseline]
    payload["palette_intervention"] = [list(item) for item in intervention]
    for call in payload["calls"]:
        call["logical_call_sha256"] = hashlib.sha256(
            f"gemini-reference-{call['case_id']}-{other}".encode()
        ).hexdigest()
    calls = tuple(module.ReferenceCall.model_validate(call) for call in payload["calls"])
    payload["request_manifest_sha256"] = module._manifest_hash(calls)
    payload["witness_sha256"] = [
        module._witness_digest(payload["ledger_instance_id"], other, call) for call in calls
    ]
    with pytest.raises(
        GeminiReferenceError, match=r"not recorded in the ledger|metric changed|request identity"
    ):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (".tmp/a/l.sqlite3", ".tmp/a/l.sqlite3"),
        (".tmp\\a\\l.sqlite3", ".tmp/a/l.sqlite3"),
        (".tmp\\a/l.sqlite3", ".tmp/a/l.sqlite3"),
        ("./.tmp//a/./l.sqlite3", ".tmp/a/l.sqlite3"),
    ],
)
def test_windows_and_posix_ledger_path_spellings_are_equivalent(value: str, expected: str) -> None:
    assert module._normalize_wire_path(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        "",
        "../x",
        "..\\x",
        "a/../../x",
        "a\\..\\..\\x",
        "/abs/x",
        "\\\\server\\share\\x",
        "C:\\x",
        "C:x",
        "c:/x",
        "a/b:stream",
        "a\x00b",
        "x" * 513,
    ],
)
def test_ledger_path_traversal_absolute_drive_and_oversize_forms_are_refused(value: str) -> None:
    with pytest.raises(ValueError):
        module._normalize_wire_path(value)


@pytest.mark.asyncio
async def test_report_and_binding_ledger_path_spelling_is_platform_neutral(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    wire = module._wire_ledger_path(resolved)
    assert "\\" not in wire and not wire.startswith("/") and ":" not in wire
    assert payload["ledger_path"] == wire
    binding = module._binding_directory(resolved) / "binding.json"
    saved = json.loads(binding.read_text(encoding="utf-8"))
    assert saved["ledger_path"] == wire
    payload["ledger_path"] = wire.replace("/", "\\")
    assert load_gemini_reference_evidence(resolved, path, rewrite(path, payload)) == 4
    for refused in ("..\\outside.sqlite3", str(module._canonical_ledger_path(resolved))):
        payload["ledger_path"] = refused
        with pytest.raises(GeminiReferenceError, match="schema"):
            load_gemini_reference_evidence(resolved, path, rewrite(path, payload))
    # A binding written with the other spelling is the same project-relative path.
    saved["ledger_path"] = wire.replace("/", "\\")
    binding.write_text(json.dumps(saved), encoding="utf-8")
    assert module._binding(resolved)[1] == 5
    saved["ledger_path"] = "../outside.sqlite3"
    binding.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(GeminiReferenceError, match="missing or invalid"):
        module._binding(resolved)


@pytest.mark.asyncio
async def test_report_naming_another_ledger_path_is_refused_with_the_same_instance_and_rows(
    project_root: Path, project_tmp: Path
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    payload["ledger_path"] = ".tmp/other-ledger.sqlite3"
    with pytest.raises(GeminiReferenceError, match="identity or count changed"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ledger_path", ".tmp/other-ledger.sqlite3"),
        ("ledger_instance_id", "0" * 32),
        ("file_identity", [1, 2]),
    ],
)
def test_binding_refuses_each_tampered_field(project_root: Path, field: str, value: object) -> None:
    resolved = reference_profile(project_root)
    binding = module._binding_directory(resolved) / "binding.json"
    saved = json.loads(binding.read_text(encoding="utf-8"))
    assert module._binding(resolved)[1] == 0
    saved[field] = value
    binding.write_text(json.dumps(saved), encoding="utf-8")
    with pytest.raises(GeminiReferenceError, match="differs from provisioned identity"):
        module._binding(resolved)


@pytest.mark.asyncio
async def test_run_refuses_a_binding_that_names_another_instance(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = reference_profile(project_root)
    binding = module._binding_directory(resolved) / "binding.json"
    saved = json.loads(binding.read_text(encoding="utf-8"))
    saved["ledger_instance_id"] = "0" * 32
    binding.write_text(json.dumps(saved), encoding="utf-8")
    interactions = PaletteFollowingDouble(interaction())
    with pytest.raises(GeminiReferenceError, match="differs from provisioned identity"):
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert not interactions.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["construction", "cleanup"])
async def test_unusable_client_leaves_the_allowance_usable(
    project_root: Path, project_tmp: Path, failure: str
) -> None:
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    good = FakeClientFactory(interactions)
    constructed: list[object] = []

    def factory(**kwargs: object) -> object:
        constructed.append(kwargs)
        if len(constructed) == 1:
            if failure == "construction":
                raise RuntimeError(f"test-only construction failure {DUMMY_KEY}")
            client = good(**kwargs)

            def fail_close() -> None:
                raise RuntimeError("test-only cleanup failure")

            client.close = fail_close
            return client
        return good(**kwargs)

    with pytest.raises(GeminiReferenceError, match="client preflight") as refused:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert DUMMY_KEY not in str(refused.value) and refused.value.__cause__ is None
    assert len(constructed) == 1 and not interactions.calls
    assert not (project_root / options(project_tmp).output_directory).exists()
    assert [item.name for item in module._binding_directory(resolved).iterdir()] == ["binding.json"]
    assert await module._new_ledger(resolved).used(GeminiCallRole.REFERENCE_EVIDENCE) == 0
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.passed and len(interactions.calls) == 5


@pytest.mark.asyncio
async def test_unwritable_accounting_directory_is_refused_before_any_state(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = reference_profile(project_root)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    real = module._write_new_bytes

    def deny_probe(path: Path, data: bytes) -> None:
        if path.name.startswith("preflight-"):
            raise OSError("test-only write denial")
        real(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(module, "_write_new_bytes", deny_probe)
        with pytest.raises(GeminiReferenceError, match="not writable") as refused:
            await run_reference_qualification(
                resolved,
                options(project_tmp),
                client_factory=factory,
                secret_loader=FakeSecretLoader(),
            )
    assert refused.value.__cause__ is None and not interactions.calls
    assert not (project_root / options(project_tmp).output_directory).exists()
    names = [item.name for item in module._binding_directory(resolved).iterdir()]
    assert names == ["binding.json"]
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.passed and len(interactions.calls) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("failures", [1, "always"])
async def test_created_probe_that_cannot_be_removed_is_cleaned_or_named_with_zero_spend(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failures: int | str
) -> None:
    """Reviewer N2 regression: creation succeeds and the probe's removal fails.

    One bounded cleanup attempt removes this run's own probe file; when that also fails the
    refusal names the retained project-relative path. Either way nothing is reserved,
    witnessed or dispatched, no lock, witness, binding or ledger state is removed, and the
    allowance stays usable.
    """

    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    real_unlink = Path.unlink
    denied: list[str] = []

    def failing_unlink(self: Path, *args: object, **kwargs: object) -> None:
        if self.name.startswith("preflight-") and (failures == "always" or len(denied) < 1):
            denied.append(self.name)
            raise OSError("test-only unlink failure")
        real_unlink(self, *args, **kwargs)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", failing_unlink)
        with pytest.raises(GeminiReferenceError) as refused:
            await run_reference_qualification(
                resolved,
                options(project_tmp),
                client_factory=factory,
                secret_loader=FakeSecretLoader(),
            )
    message = str(refused.value)
    probes = sorted(item.name for item in directory.glob("preflight-*.probe"))
    assert refused.value.__cause__ is None and not interactions.calls
    assert await module._new_ledger(resolved).used(GeminiCallRole.REFERENCE_EVIDENCE) == 0
    assert not module._witness_numbers(directory)
    assert not (project_root / options(project_tmp).output_directory).exists()
    assert (directory / "binding.json").is_file() and not (directory / "invocation.lock").exists()
    if failures == "always":
        # The removal and exactly one bounded cleanup attempt, both of the same file.
        assert len(denied) == 2 and len(set(denied)) == 1 and probes == denied[:1]
        assert f".tmp/gemini-reference-evidence-v2/{probes[0]}" in message
        assert "remains" in message and "no reservation, witness or dispatch" in message
        assert sorted(item.name for item in directory.iterdir()) == ["binding.json", probes[0]]
    else:
        assert len(denied) == 1 and probes == []
        assert "not writable" in message
        assert [item.name for item in directory.iterdir()] == ["binding.json"]
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.passed and len(interactions.calls) == 5
    assert sorted(item.name for item in directory.glob("preflight-*.probe")) == probes


@pytest.mark.asyncio
async def test_preflight_admits_every_scheduled_request_and_not_only_the_first(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewer N3 regression: only a later request exceeds the configured original bytes.

    The five requests differ in encoded size. Decision 1217 scales a roster that is over
    `max_total_image_bytes`, so the input budget that still refuses references before
    dispatch is `reference_transfer.max_original_bytes`. It is derived here from the
    encoded matrix so the premise holds under another encoder build: the baseline is
    admitted and a later request is not. A first-request-only preflight would reserve and
    dispatch the baseline.
    """

    resolved = reference_profile(project_root)
    candidates = [TEST_NONCE, *(f"{index:032x}" for index in range(64))]
    for nonce in candidates:
        totals = [
            sum(len(item.image.data) for item in r.references)
            for r in build_reference_matrix(resolved, nonce)
        ]
        if max(totals[1:]) > totals[0]:
            break
    else:
        pytest.fail("no candidate nonce gives a later request a larger encoded total")
    monkeypatch.setattr(module, "_fresh_nonce", lambda: nonce)

    def tighten(payload: dict[str, Any]) -> None:
        gemini = payload["editor"]["gemini"]
        gemini.update(max_image_bytes=1000)
        gemini["reference_transfer"].update(
            max_transfer_bytes=1000,
            max_total_transfer_bytes=totals[0],
            max_original_bytes=totals[0],
        )

    tight = variant(resolved, project_root, tighten)
    matrix = build_reference_matrix(tight, nonce)
    assert (
        max(
            len(image.data)
            for r in matrix
            for image in (r.source, *(x.image for x in r.references))
        )
        <= 1000
    )
    adapter = GeminiEditorAdapter(
        module.gemini_adapter_settings_from_runtime(tight),
        FakeSecretLoader(),
        module._new_ledger(tight),
        call_role=GeminiCallRole.REFERENCE_EVIDENCE,
    )
    # R3-A1: the adapter admits only the Gemini-compiled instruction it would send.
    verdicts = [adapter.preflight(r, compile_gemini_instruction(r)) for r in matrix]
    assert verdicts[0] is None and "gemini_input_budget_exceeded" in verdicts[1:]
    interactions = PaletteFollowingDouble(interaction())
    with pytest.raises(GeminiReferenceError, match=r"preflight refused \(gemini_input_budget"):
        await run_reference_qualification(
            tight,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert not interactions.calls
    assert module._ledger_rows(tight)[1] == {}
    assert await module._new_ledger(tight).used(GeminiCallRole.REFERENCE_EVIDENCE) == 0
    assert [item.name for item in module._binding_directory(tight).iterdir()] == ["binding.json"]
    assert not (project_root / options(project_tmp).output_directory).exists()


@pytest.mark.asyncio
async def test_dispatch_is_refused_when_the_ledger_row_does_not_match_the_call(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = reference_profile(project_root)
    real = module._ledger_rows

    def stale_state(settings: ResolvedRuntimeSettings):  # type: ignore[no-untyped-def]
        instance, rows, identity = real(settings)
        return instance, {n: (h, "reserved", c) for n, (h, _, c) in rows.items()}, identity

    monkeypatch.setattr(module, "_ledger_rows", stale_state)
    interactions = PaletteFollowingDouble(interaction())
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    assert not interactions.calls
    assert report.calls[0].result_status != "completed" and not report.passed
    assert not (module._binding_directory(resolved) / "call-1.json").exists()


@pytest.mark.asyncio
async def test_other_roles_in_the_canonical_ledger_do_not_disturb_reference_accounting(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = one_attempt_profile(project_root)
    existing = r2_ledger(resolved)
    for index in range(3):
        await existing.reserve(GeminiCallRole.IMAGE_EDIT, f"r2-existing-{index}")
    await existing.reserve(GeminiCallRole.PLANNER, "r2-planner-existing")
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    rows = module._ledger_rows(resolved)[1]
    assert sorted(rows) == [1, 2, 3, 4, 5]
    assert [call["sequence_number"] for call in payload["calls"]] == [1, 2, 3, 4, 5]
    assert module._ledger_snapshot(resolved)[1] == 5
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["logical-digest", "sequence-swap", "sequence-shift"])
async def test_report_call_ledger_identity_must_be_self_consistent_even_with_fresh_witnesses(
    project_root: Path, project_tmp: Path, target: str
) -> None:
    """The report model checks its own call identities before any ledger is opened.

    Recomputing the witness digests defeats only the digest check, so this isolates the
    explicit logical-digest and sequence validation from the loader's later ledger lookup.
    """

    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    calls = payload["calls"]
    if target == "logical-digest":
        calls[2]["logical_call_sha256"] = "e" * 64
    elif target == "sequence-swap":
        calls[1]["sequence_number"], calls[2]["sequence_number"] = (
            calls[2]["sequence_number"],
            calls[1]["sequence_number"],
        )
    else:
        calls[4]["sequence_number"] = 6
    parsed = tuple(module.ReferenceCall.model_validate(call) for call in calls)
    payload["witness_sha256"] = [
        module._witness_digest(payload["ledger_instance_id"], payload["nonce"], call)
        for call in parsed
    ]
    with pytest.raises(GeminiReferenceError, match="schema"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


def test_attribution_needs_the_same_source_instruction_and_exactly_the_own_reference() -> None:
    baseline = fake_call("baseline", [0.9] * 4, [0.05] * 4)
    good = fake_call("slot-1", [0.9] * 4, [0.05] * 4)
    assert not module._attribution_broken((baseline, good))
    for update in ({"source_sha256": "1" * 64}, {"instruction_sha256": "2" * 64}):
        assert module._attribution_broken((baseline, good.model_copy(update=update)))
    unchanged = good.model_copy(
        update={"ordered_reference_sha256": baseline.ordered_reference_sha256}
    )
    assert module._attribution_broken((baseline, unchanged))


@pytest.mark.asyncio
async def test_report_records_image_codec_identity_as_provenance_not_a_gate(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    assert payload["schema_version"] == "5"
    assert payload["image_codecs"] == module._image_codec_identity().model_dump(mode="json")
    assert payload["image_codecs"]["pillow"] == PIL.__version__
    other = module.ImageCodecIdentity.model_validate({**payload["image_codecs"], "zlib": "0-test"})
    monkeypatch.setattr(module, "_image_codec_identity", lambda: other)
    # Byte-equal regeneration and exactly equal metrics still load: identity alone never refuses.
    assert load_gemini_reference_evidence(resolved, path, digest(path)) == 4
    payload["image_codecs"] = {**payload["image_codecs"], "extra": "x"}
    with pytest.raises(GeminiReferenceError, match="schema"):
        load_gemini_reference_evidence(resolved, path, rewrite(path, payload))


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["png-encoder", "jpeg-decoder"])
@pytest.mark.parametrize("codecs_differ", [False, True])
async def test_codec_drift_refusal_names_a_differing_image_codec_identity(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
    codecs_differ: bool,
) -> None:
    """A different encoder or decoder build fails closed and the refusal says why."""

    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    recorded = module.ImageCodecIdentity.model_validate(payload["image_codecs"])
    local = recorded.model_copy(update={"zlib": "0-test"}) if codecs_differ else recorded
    monkeypatch.setattr(module, "_image_codec_identity", lambda: local)
    if drift == "png-encoder":
        real_image = module._fixture_image

        def other_encoder(color: tuple[int, int, int] | None) -> bytes:
            with Image.open(io.BytesIO(real_image(color))) as image, io.BytesIO() as stream:
                image.save(stream, format="PNG", compress_level=1)
                return stream.getvalue()

        assert other_encoder(None) != real_image(None)
        monkeypatch.setattr(module, "_fixture_image", other_encoder)
        expected = "request identity changed"
    else:
        real_metric = module.slot_color_fractions

        def other_decoder(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            fractions, counter = real_metric(*args, **kwargs)  # type: ignore[arg-type]
            return tuple(value * 0.999 for value in fractions), counter

        monkeypatch.setattr(module, "slot_color_fractions", other_decoder)
        expected = "reference metric changed"
    with pytest.raises(GeminiReferenceError, match=expected) as refused:
        load_gemini_reference_evidence(resolved, path, digest(path))
    message = str(refused.value)
    assert ("image codec identity differs" in message) is codecs_differ
    if codecs_differ:
        assert recorded.model_dump_json() in message and '"zlib":"0-test"' in message
        assert "--host-check" in message


def test_host_check_prints_a_zero_cost_cross_host_fingerprint(
    project_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = sorted(str(item) for item in project_root.rglob("*"))
    assert module.main(["--host-check"]) == 0
    printed = json.loads(capsys.readouterr().out)
    comparable = printed["comparable"]
    assert printed["provider_calls"] == 0 and printed["platform"] == sys.platform
    assert printed["comparison_sha256"] == module._canonical_sha256(comparable)
    assert printed["image_codecs"] == module._image_codec_identity().model_dump(mode="json")
    assert comparable["check"] == "gemini-reference-host-check-v1"
    swatches = comparable["swatch_png_sha256"]
    assert len(swatches) == 8 and swatches == {
        ",".join(str(level) for level in color): hashlib.sha256(
            module._fixture_image(color)
        ).hexdigest()
        for color in module.VETTED_PALETTE
    }
    assert comparable["source_png_sha256"] == digest_bytes(module._fixture_image(None))
    probe = comparable["jpeg_probe"]
    jpeg = module._host_check_candidate()
    assert probe["jpeg_sha256"] == digest_bytes(jpeg) and probe["case"] == "slot-1"
    with Image.open(io.BytesIO(jpeg)) as decoded_jpeg:
        assert probe["decoded_rgb_sha256"] == digest_bytes(decoded_jpeg.convert("RGB").tobytes())
    expected, counter = module.slot_color_fractions(jpeg, "slot-1", 0.08, 256 * 256, "0" * 32)
    assert (probe["expected_fractions"], probe["counterfactual_fractions"]) == (
        list(expected),
        list(counter),
    )
    # The bounded noise puts pixels near the threshold, so a decoder change shows up here.
    assert all(0.0 < value < 1.0 for value in expected)
    assert module.host_check() == printed  # deterministic on one host
    assert sorted(str(item) for item in project_root.rglob("*")) == before  # writes nothing


@pytest.mark.parametrize(
    "extra", [["--allow-cloud"], ["--config", C06], ["--provision-ledger"], ["--max-calls", "6"]]
)
def test_host_check_refuses_any_other_option(
    capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    assert module.main(["--host-check", *extra]) == 1
    assert "separate zero-cost step" in capsys.readouterr().out


def test_cli_without_host_check_still_requires_a_config(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as stopped:
        module.main(["--output", "runs/d2", "--allow-cloud"])
    assert stopped.value.code == 2 and "--config is required" in capsys.readouterr().err


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ledger_state(resolved: ResolvedRuntimeSettings) -> tuple[list[tuple[object, ...]], ...]:
    """Read-only view of the canonical ledger's durable rows; never opens `GeminiCallLedger`.

    Opening the ledger commits a generation token, so it would itself change this state.
    """

    uri = module._canonical_ledger_path(resolved).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return (
            connection.execute("SELECT * FROM gemini_call_ledger_meta").fetchall(),
            connection.execute(
                "SELECT * FROM gemini_call_ledger_commit_tokens ORDER BY generation"
            ).fetchall(),
            connection.execute("SELECT * FROM gemini_call_reservations ORDER BY rowid").fetchall(),
        )


def failing_version(kind: str) -> Callable[[str], str | None]:
    real_version = module.features.version

    def version(name: str) -> str | None:
        if kind == "runtime":
            # Not a ValueError: the preflight must convert any failure, not only validation.
            raise RuntimeError("test-only codec module failure")
        return "9" * 65 if name == "zlib" else real_version(name)

    return version


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["validation", "runtime"])
async def test_invalid_codec_identity_is_refused_in_preflight_without_any_spend(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Opus A5 P3-1, Sol A6 N1 and Opus A6 P3-2 regression: no state before provenance.

    A Pillow build whose version string fails `ImageCodecIdentity` validation, or whose
    version lookup raises a non-`ValueError`, is refused in the zero-cost preflight. No
    dispatch, reservation, witness, output or probe remains, the ledger's metadata, commit
    tokens and reservations are byte-for-byte unchanged (it was never opened), and the
    allowance stays usable. The reported identity is the object built in the preflight.
    """

    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    before = ledger_state(resolved)
    with monkeypatch.context() as patch:
        patch.setattr(module.features, "version", failing_version(kind))
        with pytest.raises(GeminiReferenceError, match="codec identity preflight") as refused:
            await run_reference_qualification(
                resolved,
                options(project_tmp),
                client_factory=factory,
                secret_loader=FakeSecretLoader(),
            )
    assert type(refused.value) is GeminiReferenceError
    assert "no accounting rows or tokens were written" in str(refused.value)
    assert refused.value.__cause__ is None and not interactions.calls and not factory.clients
    assert ledger_state(resolved) == before
    assert not module._witness_numbers(directory)
    assert not (project_root / options(project_tmp).output_directory).exists()
    assert [item.name for item in directory.iterdir()] == ["binding.json"]
    built: list[object] = []
    real_identity = module._image_codec_identity

    def counting_identity() -> module.ImageCodecIdentity:
        built.append(real_identity())
        return built[-1]  # type: ignore[return-value]

    monkeypatch.setattr(module, "_image_codec_identity", counting_identity)
    report = await run_reference_qualification(
        resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
    )
    assert report.passed and len(interactions.calls) == 5
    assert len(built) == 1 and report.image_codecs is built[0]
    # Sensitivity control: the run, which opens the ledger, does change the durable state.
    assert ledger_state(resolved) != before


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    ["credential", "request", "codec", "implementation", "configuration", "client", "probe"],
)
async def test_every_zero_cost_preflight_refusal_leaves_the_ledger_untouched(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Sol A6 N1 regression: every preflight runs before the ledger is opened.

    Each refusal claims "no accounting rows or tokens were written"; the ledger's metadata, commit
    tokens and reservations are compared read-only before and after, so even the
    generation token that opening `GeminiCallLedger` commits would fail this test.
    """

    resolved = reference_profile(project_root)
    run_settings = resolved
    loader = FakeSecretLoader(fail=kind == "credential")
    interactions = PaletteFollowingDouble(interaction())
    factory: Callable[..., object] = FakeClientFactory(interactions)
    if kind == "request":
        run_settings = variant(resolved, project_root, one_byte_image_budget)
    elif kind == "codec":
        monkeypatch.setattr(module.features, "version", failing_version("runtime"))
    elif kind in {"implementation", "configuration"}:

        def unreadable(*_: object) -> str:
            raise OSError("test-only bound source read failure")

        name = "_implementation_hash" if kind == "implementation" else "_config_hash"
        monkeypatch.setattr(module, name, unreadable)
    elif kind == "client":

        def failing_factory(**kwargs: object) -> object:
            raise RuntimeError("test-only client construction failure")

        factory = failing_factory

    elif kind == "probe":
        real_write = module._write_new_bytes

        def write(path: Path, data: bytes) -> None:
            if path.name.startswith("preflight-"):
                raise OSError("test-only probe write failure")
            real_write(path, data)

        monkeypatch.setattr(module, "_write_new_bytes", write)
    before = ledger_state(resolved)
    with pytest.raises(
        GeminiReferenceError, match="no accounting rows or tokens were written"
    ) as refused:
        await run_reference_qualification(
            run_settings, options(project_tmp), client_factory=factory, secret_loader=loader
        )
    assert type(refused.value) is GeminiReferenceError and refused.value.__cause__ is None
    assert ledger_state(resolved) == before
    assert not interactions.calls
    assert not (project_root / options(project_tmp).output_directory).exists()
    directory = module._binding_directory(resolved)
    assert [item.name for item in directory.iterdir()] == ["binding.json"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["call-loop", "report-computation", "report-write", "report-and-record-write"]
)
async def test_post_spend_report_failure_records_the_spent_calls_and_refuses_restart(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Opus A6 P3-1 regression: report work after the spend is under the failure handler.

    A failure while building or writing the report, after all five calls are spent, still
    leaves failure.json with the spent-call accounting; so does a failure inside the call
    loop after two calls. The original error propagates, nothing is retried, and a restart
    is refused because the ledger shows the spend.
    """

    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    interactions = PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    spent = 2 if failure == "call-loop" else 5
    if failure == "call-loop":
        real_metric = module.slot_color_fractions
        measured: list[int] = []

        def metric(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            measured.append(1)
            if len(measured) == spent:
                raise OSError("test-only call-loop failure")
            return real_metric(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(module, "slot_color_fractions", metric)
    elif failure == "report-computation":

        def broken(*_: object) -> str:
            raise OSError("test-only post-spend computation failure")

        monkeypatch.setattr(module, "_manifest_hash", broken)
    else:
        real_json = module._write_new_json

        def write(path: Path, payload: object) -> None:
            if path.name == REPORT_NAME:
                raise OSError("test-only report write failure")
            if path.name == "failure.json" and failure == "report-and-record-write":
                raise OSError("test-only failure record write failure")
            real_json(path, payload)

        monkeypatch.setattr(module, "_write_new_json", write)
    expected = {
        "call-loop": "call-loop",
        "report-computation": "post-spend computation",
    }.get(failure, "report write")
    with pytest.raises(OSError, match=f"test-only {expected} failure"):
        await run_reference_qualification(
            resolved, options(project_tmp), client_factory=factory, secret_loader=FakeSecretLoader()
        )
    output = project_root / options(project_tmp).output_directory
    assert not (output / REPORT_NAME).exists()
    if failure == "report-and-record-write":
        # The record is best effort; its own failure never replaces the original error.
        assert not (output / "failure.json").exists()
    else:
        recorded = json.loads((output / "failure.json").read_bytes())
    numbers = list(range(1, spent + 1))
    assert failure == "report-and-record-write" or recorded == {
        "test": "gemini_reference_influence",
        "passed": False,
        "ledger_used_before": 0,
        "ledger_used": spent,
        "witnessed_dispatch_numbers": numbers,
        "completed_case_ids": list(module.CASE_IDS[: 1 if failure == "call-loop" else 5]),
        "reason": (
            "reference_execution_failed" if failure == "call-loop" else "report_construction_failed"
        ),
    }
    assert len(interactions.calls) == spent and module._witness_numbers(directory) == numbers
    assert len(ledger_state(resolved)[2]) == spent
    monkeypatch.undo()
    with pytest.raises(GeminiReferenceError, match="already contains attempted evidence"):
        await run_reference_qualification(
            resolved,
            options(project_tmp, output_directory=options(project_tmp).output_directory + "-again"),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert len(interactions.calls) == spent and len(ledger_state(resolved)[2]) == spent


@pytest.mark.asyncio
async def test_report_binds_the_implementation_hash_taken_in_preflight(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opus A6 P3-1 regression: a bound source changed after preflight is not re-bound.

    The bytes read for one bound source file change after the first dispatch (simulated by
    a test-only `Path.read_bytes` wrapper). The report still carries the hash that the
    zero-cost preflight took of the code that actually ran, and the bound sources are
    read exactly once per file, all before the first dispatch.
    """

    resolved = reference_profile(project_root)
    preflight_hash = module._implementation_hash()
    dispatched: list[bool] = []
    reads_after_dispatch: list[str] = []
    real_read = Path.read_bytes
    bound = {Path(module.__file__).with_name(name) for name in module.IMPLEMENTATION_FILES}

    def read_bytes(self: Path) -> bytes:
        data = real_read(self)
        if dispatched and self in bound:
            reads_after_dispatch.append(self.name)
            return data + b"\n# edited after preflight\n"
        return data

    class Double(PaletteFollowingDouble):
        async def create(self, **kwargs: object) -> object:
            dispatched.append(True)
            return await super().create(**kwargs)

    hashed: list[tuple[str, bool]] = []
    for name in ("_implementation_hash", "_config_hash"):
        real_hash = getattr(module, name)

        def counted(*args: object, _name: str = name, _real: Callable[..., str] = real_hash) -> str:
            hashed.append((_name, bool(dispatched)))
            return _real(*args)

        monkeypatch.setattr(module, name, counted)
    interactions = Double(interaction())
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    report = await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(interactions),
        secret_loader=FakeSecretLoader(),
    )
    run_reads = list(reads_after_dispatch)
    run_hashes = list(hashed)
    edited = module._implementation_hash()
    monkeypatch.undo()
    assert report.passed and len(interactions.calls) == 5
    # Each hash is taken exactly once, in the preflight, before the first dispatch.
    assert run_hashes == [("_implementation_hash", False), ("_config_hash", False)]
    assert report.config_sha256 == module._config_hash(resolved)
    # The run never re-read a bound source after the spend began; the edited tree differs.
    assert run_reads == [] and set(reads_after_dispatch) == set(module.IMPLEMENTATION_FILES)
    assert report.implementation_sha256 == preflight_hash != edited


@pytest.mark.asyncio
async def test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opened ledger must still show the count the read-only snapshot gave.

    The snapshot is forced to report zero spent calls (and no witnesses) while the ledger
    already holds five, as if accounting changed between the two reads. The run refuses
    after opening the ledger and before any reservation, witness or dispatch.
    """

    resolved, _, _, interactions, factory = await synthetic_report(project_root, project_tmp)
    directory = module._binding_directory(resolved)
    instance = module._binding(resolved)[0]
    monkeypatch.setattr(module, "_binding", lambda _: (instance, 0))
    monkeypatch.setattr(module, "_witness_numbers", lambda _: [])
    with pytest.raises(GeminiReferenceError, match="ledger changed during preflight"):
        await run_reference_qualification(
            resolved,
            options(project_tmp, output_directory=options(project_tmp).output_directory + "-b"),
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    monkeypatch.undo()
    assert len(interactions.calls) == 5 and len(ledger_state(resolved)[2]) == 5
    assert module._witness_numbers(directory) == [1, 2, 3, 4, 5]


def test_ledger_free_preflight_is_the_adapters_own_admission_and_client_check() -> None:
    """The harness preflights through the exact methods that `edit` uses, without a ledger."""

    assert issubclass(GeminiEditorAdapter, GeminiEditorPreflight)
    for name in (
        "preflight",
        "preflight_client",
        "_admission_rejection",
        "_validate_request",
        "_new_client",
    ):
        assert getattr(GeminiEditorAdapter, name) is getattr(GeminiEditorPreflight, name)
    assert not hasattr(GeminiEditorPreflight, "edit")


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", ["png-encoder", "jpeg-decoder"])
@pytest.mark.parametrize("kind", ["validation", "runtime"])
async def test_drift_note_failure_keeps_the_precise_refusal(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
    kind: str,
) -> None:
    """Opus A5 P3-1 regression: an unavailable local identity never retypes the refusal.

    Both a validation failure and a non-`ValueError` failure of the local identity build
    are covered.
    """

    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)
    monkeypatch.setattr(module.features, "version", failing_version(kind))
    if drift == "png-encoder":
        real_image = module._fixture_image

        def other_encoder(color: tuple[int, int, int] | None) -> bytes:
            with Image.open(io.BytesIO(real_image(color))) as image, io.BytesIO() as stream:
                image.save(stream, format="PNG", compress_level=1)
                return stream.getvalue()

        monkeypatch.setattr(module, "_fixture_image", other_encoder)
        expected = "request identity changed"
    else:
        real_metric = module.slot_color_fractions

        def other_decoder(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            fractions, counter = real_metric(*args, **kwargs)  # type: ignore[arg-type]
            return tuple(value * 0.999 for value in fractions), counter

        monkeypatch.setattr(module, "slot_color_fractions", other_decoder)
        expected = "reference metric changed"
    with pytest.raises(GeminiReferenceError, match=expected) as refused:
        load_gemini_reference_evidence(resolved, path, digest(path))
    assert type(refused.value) is GeminiReferenceError
    assert "image codec identity is unavailable" in str(refused.value)


@pytest.mark.asyncio
async def test_exclusive_create_probe_collision_never_removes_the_existing_file(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opus A5 P3-2 regression: a probe name collision is not this run's file to remove."""

    resolved = reference_profile(project_root)
    directory = module._binding_directory(resolved)
    fixed = uuid.UUID(int=0xD2A5)
    existing = directory / f"preflight-{fixed.hex}.probe"
    existing.write_bytes(b"not owned by this run")
    monkeypatch.setattr(module.uuid, "uuid4", lambda: fixed)
    interactions = PaletteFollowingDouble(interaction())
    with pytest.raises(GeminiReferenceError, match="not writable") as refused:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert refused.value.__cause__ is None and not interactions.calls
    assert existing.read_bytes() == b"not owned by this run"
    assert await module._new_ledger(resolved).used(GeminiCallRole.REFERENCE_EVIDENCE) == 0
    assert not module._witness_numbers(directory)
    assert not (directory / "invocation.lock").exists()
    assert not (project_root / options(project_tmp).output_directory).exists()


@pytest.mark.asyncio
async def test_missing_null_or_incomplete_codec_provenance_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    """Opus A5 P3-2 regression: schema 5 requires the complete `image_codecs` object."""

    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    complete = dict(payload["image_codecs"])
    incomplete = {key: value for key, value in complete.items() if key != "libjpeg_turbo"}
    for broken in ("missing", None, {}, incomplete, {**complete, "pillow": ""}):
        changed = dict(payload)
        if broken == "missing":
            changed.pop("image_codecs")
        else:
            changed["image_codecs"] = broken
        with pytest.raises(GeminiReferenceError, match="schema"):
            load_gemini_reference_evidence(resolved, path, rewrite(path, changed))
    for version in (5, "5 ", "05"):
        with pytest.raises(GeminiReferenceError, match="schema"):
            load_gemini_reference_evidence(
                resolved, path, rewrite(path, {**payload, "schema_version": version})
            )
    assert load_gemini_reference_evidence(resolved, path, rewrite(path, payload)) == 4


@pytest.mark.asyncio
async def test_failure_recorder_drains_count_on_repeated_cancellation(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The primary stays primary; cancellation is chained after the real owned read exits."""
    import threading

    resolved = reference_profile(project_root)
    primary = OSError("test-only primary report failure")
    failed = False
    entered = asyncio.Event()
    release = threading.Event()
    finished = threading.Event()
    loop = asyncio.get_running_loop()
    original = GeminiCallLedger._used_sync

    def broken_manifest(*_: object) -> str:
        nonlocal failed
        failed = True
        raise primary

    def count(self: GeminiCallLedger, role: GeminiCallRole) -> int:
        if not failed:
            return original(self, role)
        loop.call_soon_threadsafe(entered.set)
        try:
            assert release.wait(10), "test-only bounded thread guard expired"
            return original(self, role)
        finally:
            finished.set()

    monkeypatch.setattr(module, "_manifest_hash", broken_manifest)
    monkeypatch.setattr(GeminiCallLedger, "_used_sync", count)
    interactions = PaletteFollowingDouble(interaction())
    task = asyncio.create_task(
        run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), 10)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
        assert not task.done() and not finished.is_set()
    finally:
        release.set()
    with pytest.raises(OSError) as raised:
        await task
    assert raised.value is primary
    assert isinstance(primary.__cause__, asyncio.CancelledError)
    assert task.cancelling() == 2 and not task.cancelled()
    assert finished.is_set()
    record = json.loads(
        (project_root / options(project_tmp).output_directory / "failure.json").read_bytes()
    )
    assert record["ledger_used"] is None
    assert record["witnessed_dispatch_numbers"] == [1, 2, 3, 4, 5]
    assert len(interactions.calls) == len(ledger_state(resolved)[2]) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["count", "witness", "write"])
@pytest.mark.parametrize("kind", ["ordinary", "base", "cancel"])
async def test_failure_recorder_secondary_failures_keep_primary(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    kind: str,
) -> None:
    """Read failures record null and write failures cannot replace the primary exception."""
    resolved = reference_profile(project_root)
    primary = OSError("test-only primary report failure")
    secondary = {"ordinary": OSError, "base": BaseException, "cancel": asyncio.CancelledError}[
        kind
    ]("test-only secondary")
    active = False
    writes: list[str] = []
    original_used = GeminiCallLedger.used
    original_witness = module._witness_numbers
    original_write = module._write_new_json

    def broken_manifest(*_: object) -> str:
        nonlocal active
        active = True
        raise primary

    async def count(self: GeminiCallLedger, role: GeminiCallRole) -> int:
        if active and stage == "count":
            raise secondary
        return await original_used(self, role)

    def witness(directory: Path) -> list[int]:
        if active and stage == "witness":
            raise secondary
        return original_witness(directory)

    def write(path: Path, payload: object) -> None:
        if path.name == "failure.json":
            writes.append(path.name)
            if stage == "write":
                raise secondary
        original_write(path, payload)

    monkeypatch.setattr(module, "_manifest_hash", broken_manifest)
    monkeypatch.setattr(GeminiCallLedger, "used", count)
    monkeypatch.setattr(module, "_witness_numbers", witness)
    monkeypatch.setattr(module, "_write_new_json", write)
    interactions = PaletteFollowingDouble(interaction())
    with pytest.raises(OSError) as raised:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert raised.value is primary
    assert writes == ["failure.json"]
    if kind == "cancel":
        assert isinstance(primary.__cause__, asyncio.CancelledError)
        if stage != "count":
            assert primary.__cause__ is secondary
    path = project_root / options(project_tmp).output_directory / "failure.json"
    if stage == "write":
        assert not path.exists()
    else:
        record = json.loads(path.read_bytes())
        assert record["ledger_used"] == (None if stage == "count" else 5)
        assert record["witnessed_dispatch_numbers"] == (
            None if stage == "witness" else [1, 2, 3, 4, 5]
        )
    assert len(interactions.calls) == len(ledger_state(resolved)[2]) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("report_fails", [True, False])
async def test_invocation_unlink_failure_preserves_primary_or_surfaces(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    report_fails: bool,
) -> None:
    resolved = reference_profile(project_root)
    lock = module._binding_directory(resolved) / "invocation.lock"
    primary = OSError("test-only primary report failure")
    cleanup = PermissionError("test-only unlink failure")
    attempts: list[Path] = []
    original = Path.unlink

    def unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path == lock:
            attempts.append(path)
            raise cleanup
        original(path, *args, **kwargs)  # type: ignore[arg-type]

    def broken(*_: object) -> str:
        raise primary

    monkeypatch.setattr(Path, "unlink", unlink)
    if report_fails:
        monkeypatch.setattr(module, "_manifest_hash", broken)
    interactions = PaletteFollowingDouble(interaction())
    with pytest.raises(OSError) as raised:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert raised.value is (primary if report_fails else cleanup)
    assert attempts == [lock] and lock.exists()
    output = project_root / options(project_tmp).output_directory
    assert (output / "failure.json").exists() is report_fails
    if report_fails:
        assert any("retained invocation.lock" in note for note in primary.__notes__)
    assert len(interactions.calls) == len(ledger_state(resolved)[2]) == 5
    with pytest.raises(GeminiReferenceError, match="concurrent"):
        await run_reference_qualification(
            resolved,
            options(project_tmp, output_directory=options(project_tmp).output_directory + "-again"),
            client_factory=FakeClientFactory(interactions),
            secret_loader=FakeSecretLoader(),
        )
    assert attempts == [lock] and len(interactions.calls) == 5


def test_invocation_unlink_failure_preserves_primary_cancellation(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = reference_profile(project_root)
    lock = module._binding_directory(resolved) / "invocation.lock"
    original = Path.unlink
    primary = asyncio.CancelledError("test-only primary cancellation")

    def unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path == lock:
            raise PermissionError("test-only cleanup")
        original(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(asyncio.CancelledError) as raised, module._invocation_lock(resolved):
        raise primary
    assert raised.value is primary and lock.exists()
    assert any("retained invocation.lock" in note for note in primary.__notes__)


def test_read_only_snapshot_can_create_sidecars_without_accounting_writes(
    project_root: Path,
) -> None:
    """mode=ro is SQL row-preserving, not a guarantee of zero filesystem writes."""
    resolved = reference_profile(project_root)
    path = module._canonical_ledger_path(resolved)
    before = ledger_state(resolved)
    # A normal writable connection closing last checkpoints and removes WAL sidecars.
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    sidecars = [path.with_name(path.name + suffix) for suffix in ("-wal", "-shm")]
    assert not any(p.exists() for p in sidecars)
    main_bytes = path.read_bytes()
    assert module._binding(resolved)[1] == 0
    assert all(p.exists() for p in sidecars)
    assert path.read_bytes() == main_bytes
    assert ledger_state(resolved) == before


@pytest.mark.asyncio
async def test_loader_refuses_completed_report_with_failure_record(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Model a successful write followed by an fsync/close error; reject contradictory evidence."""
    resolved = reference_profile(project_root)
    original = module._write_new_json
    primary = OSError("test-only error after report write")

    def write(path: Path, payload: object) -> None:
        original(path, payload)
        if path.name == REPORT_NAME:
            raise primary

    monkeypatch.setattr(module, "_write_new_json", write)
    with pytest.raises(OSError) as raised:
        await run_reference_qualification(
            resolved,
            options(project_tmp),
            client_factory=FakeClientFactory(PaletteFollowingDouble(interaction())),
            secret_loader=FakeSecretLoader(),
        )
    assert raised.value is primary
    path = project_root / options(project_tmp).output_directory / REPORT_NAME
    assert path.is_file() and (path.parent / "failure.json").is_file()
    payload = json.loads(path.read_bytes())
    payload["evidence_type"] = "cloud_live"  # Test-only loader fixture; never live evidence.
    sha = rewrite(path, payload)
    with pytest.raises(GeminiReferenceError, match=r"directory contains failure\.json"):
        load_gemini_reference_evidence(resolved, path, sha)


class DiagonalFollowingDouble(FakeInteractions):
    """No-network double: read only the two uploaded swatches and retain source gray."""

    def __init__(
        self,
        bad_quadrant: int | None = None,
        fail_case: int | None = None,
        bad_case: int | None = None,
    ) -> None:
        super().__init__(interaction())
        self.bad_quadrant = bad_quadrant
        self.fail_case = fail_case
        self.bad_case = bad_case

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        encoded = decoded(kwargs)
        assert len(encoded) == 3
        if len(self.calls) == self.fail_case:
            raise RuntimeError("test-owned transport failure")
        colors = [first_pixel(encoded[1]), module._GRAY, module._GRAY, first_pixel(encoded[2])]
        if self.bad_quadrant is not None and (
            self.bad_case is None or len(self.calls) == self.bad_case
        ):
            colors[self.bad_quadrant] = module.VETTED_PALETTE[0]
        return interaction(((paint(lambda i: colors[i], encoded[0]), "image/jpeg"),))


def diagonal_options(project_tmp: Path, **overrides: object) -> GeminiReferenceOptions:
    return options(project_tmp, experiment="diagonal-two", max_calls=2, **overrides)


async def diagonal_profile(project_root: Path, project_tmp: Path) -> ResolvedRuntimeSettings:
    """Reproduce an earlier failed four-reference baseline in an isolated ledger."""
    resolved = reference_profile(project_root)
    await run_reference_qualification(
        resolved,
        options(project_tmp, output_directory=f"runs/test-d2/{project_tmp.name}/old"),
        client_factory=FakeClientFactory(
            FakeInteractions(
                interaction(
                    ((paint(lambda _: module._GRAY, module._fixture_image(None)), "image/jpeg"),)
                )
            )
        ),
        secret_loader=FakeSecretLoader(),
    )
    assert module._ledger_snapshot(resolved)[1] == 1
    provision_reference_ledger(resolved, experiment="diagonal-two")
    return resolved


@pytest.mark.asyncio
async def test_diagonal_two_order_binding_and_namespace_isolation(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    directory = module._binding_directory(resolved)
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    before_rows = ledger_state(resolved)[1]
    double = DiagonalFollowingDouble()
    factory = FakeClientFactory(double)
    report = await run_reference_qualification(
        resolved,
        diagonal_options(project_tmp),
        client_factory=factory,
        secret_loader=FakeSecretLoader(),
    )
    assert isinstance(report, module.GeminiReferenceExperimentReport)
    assert [c.case_id for c in report.calls] == ["baseline", "slot-2"]
    assert report.passed and not report.qualifies_route and report.exercised_reference_count == 0
    assert report.evidence_type == "mock_contract"
    assert report.schema_version == module.EXPERIMENT_SCHEMA_VERSION != "5"
    assert report.fixture_revision == module.EXPERIMENT_FIXTURE_REVISION
    assert report.metric_revision == module.EXPERIMENT_METRIC_REVISION
    assert (report.ledger_used_before, report.ledger_used_after) == (1, 3)
    assert [c.sequence_number for c in report.calls] == [2, 3]
    assert all(c.expected_fractions == (1.0,) * 4 for c in report.calls)
    assert report.slot_comparisons[0].slot == 2 and report.slot_comparisons[0].passed
    assert len(double.calls) == 2 and all(c.closed and c.aio.closed for c in factory.clients)
    base, changed = report.calls
    assert base.source_sha256 == changed.source_sha256
    assert base.instruction_sha256 == changed.instruction_sha256
    assert base.ordered_reference_sha256[0] == changed.ordered_reference_sha256[0]
    assert base.ordered_reference_sha256[1] != changed.ordered_reference_sha256[1]
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    assert ledger_state(resolved)[1][0] == before_rows[0]
    witnesses = module._binding_directory(resolved, "diagonal-two")
    assert module._witness_numbers(witnesses) == [2, 3]
    for call in report.calls:
        assert (
            module._canonical_sha256(
                json.loads((witnesses / f"call-{call.sequence_number}.json").read_bytes())
            )
            == (report.witness_sha256[call.sequence_number - 2])
        )
    assert report.implementation_sha256 == module._implementation_hash()
    assert report.config_sha256 == module._config_hash(resolved)
    assert report.image_codecs == module._image_codec_identity()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_quadrant", [0, 1, 2, 3])
async def test_diagonal_failed_baseline_checks_every_quadrant_and_stops(
    project_root: Path, project_tmp: Path, bad_quadrant: int
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble(bad_quadrant=bad_quadrant)
    report = await run_reference_qualification(
        resolved,
        diagonal_options(project_tmp),
        client_factory=FakeClientFactory(double),
        secret_loader=FakeSecretLoader(),
    )
    assert not report.passed and len(report.calls) == len(double.calls) == 1
    assert report.calls[0].expected_fractions[bad_quadrant] == 0.0
    assert report.ledger_used_after == 2


@pytest.mark.asyncio
async def test_diagonal_unwitnessed_charge_refuses_fresh_nonce_restart(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    directory = module._binding_directory(resolved, "diagonal-two")
    selected = diagonal_options(project_tmp)
    double = DiagonalFollowingDouble()
    original = module._write_new_json

    def fail_witness(path: Path, payload: object) -> None:
        if path == directory / "call-2.json":
            raise OSError("test-owned pre-dispatch witness write failure")
        original(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(module, "_write_new_json", fail_witness)
        report = await run_reference_qualification(
            resolved,
            selected,
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    assert not report.passed and len(report.calls) == 1
    assert module._ledger_snapshot(resolved)[1] == 2
    assert not module._witness_numbers(directory) and not double.calls
    fresh_nonce = "fedcba9876543210fedcba9876543210"
    assert fresh_nonce != report.nonce
    monkeypatch.setattr(module, "_fresh_nonce", lambda: fresh_nonce)
    before = ledger_state(resolved)
    with pytest.raises(GeminiReferenceError, match="already attempted"):
        await run_reference_qualification(
            resolved,
            diagonal_options(project_tmp, output_directory=selected.output_directory + "-retry"),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    assert not double.calls and ledger_state(resolved) == before
    assert module._ledger_snapshot(resolved)[1] == 2


def test_diagonal_slot_two_bottom_right_counterfactual_uses_baseline_colour() -> None:
    baseline, _ = module.derive_palette(TEST_NONCE)
    data = paint(lambda _: baseline[1], module._fixture_image(None))
    expected, counterfactual = module.slot_color_fractions(
        data, "slot-2", 0.08, 65536, TEST_NONCE, experiment="diagonal-two"
    )
    assert expected[3] == 0.0
    assert counterfactual[3] == 1.0


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_quadrant", [1, 2])
async def test_diagonal_intervention_checks_uncontrolled_gray_quadrants(
    project_root: Path, project_tmp: Path, bad_quadrant: int
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble(bad_quadrant=bad_quadrant, bad_case=2)
    report = await run_reference_qualification(
        resolved,
        diagonal_options(project_tmp),
        client_factory=FakeClientFactory(double),
        secret_loader=FakeSecretLoader(),
    )
    assert len(report.calls) == len(double.calls) == 2
    assert report.calls[0].expected_fractions == (1.0,) * 4
    assert report.calls[1].expected_fractions[bad_quadrant] == 0.0
    assert not report.passed
    assert len(report.slot_comparisons) == 1 and not report.slot_comparisons[0].passed
    assert report.slot_comparisons[0].other_regions_min_expected == 0.0


@pytest.mark.asyncio
async def test_diagonal_cap_override_restart_and_lost_namespace_cannot_spend_third_call(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble()
    selected = options(project_tmp, experiment="diagonal-two", max_calls=1)
    report = await run_reference_qualification(
        resolved,
        selected,
        client_factory=FakeClientFactory(double),
        secret_loader=FakeSecretLoader(),
    )
    assert len(double.calls) == 1 and not report.passed
    assert report.ledger_used_after == 2
    with pytest.raises(GeminiReferenceError, match="already attempted"):
        await run_reference_qualification(
            resolved,
            diagonal_options(project_tmp, output_directory=selected.output_directory + "-next"),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    assert len(double.calls) == 1
    directory = module._binding_directory(resolved, "diagonal-two")
    shutil.rmtree(directory)
    with pytest.raises(GeminiReferenceError, match="already exists"):
        provision_reference_ledger(resolved, experiment="diagonal-two")
    assert not directory.exists() and module._ledger_snapshot(resolved)[1] == 2


@pytest.mark.asyncio
async def test_diagonal_two_completed_cap_refuses_third_call(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble()
    selected = diagonal_options(project_tmp)
    await run_reference_qualification(
        resolved,
        selected,
        client_factory=FakeClientFactory(double),
        secret_loader=FakeSecretLoader(),
    )
    with pytest.raises(GeminiReferenceError, match="already attempted"):
        await run_reference_qualification(
            resolved,
            diagonal_options(project_tmp, output_directory=selected.output_directory + "-next"),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    assert len(double.calls) == 2 and module._ledger_snapshot(resolved)[1] == 3
    with pytest.raises(FileExistsError):
        provision_reference_ledger(resolved, experiment="diagonal-two")


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_calls": 0},
        {"max_calls": 3},
        {"max_calls": True},
        {"experiment": "unknown"},
        {"diagnostic_only": True},
        {"diagnostics": (("slot-2", "forbidden"),)},
        {"color_distance": 0.0},
        {"color_distance": module.MAX_COLOR_DISTANCE + 0.001},
        {"minimum_fraction": 0.0},
        {"minimum_fraction": float("nan")},
        {"minimum_ab_margin": -0.001},
    ],
)
def test_diagonal_invalid_options(project_tmp: Path, overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        options(project_tmp, **{"experiment": "diagonal-two", "max_calls": 2, **overrides})


@pytest.mark.asyncio
async def test_diagonal_report_cannot_qualify_or_bind_any_gemini_route(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = load_runtime_settings(C06, project_root)
    r2_ledger(resolved)
    provision_reference_ledger(resolved, experiment="diagonal-two")
    report = await run_reference_qualification(
        resolved,
        diagonal_options(project_tmp),
        client_factory=FakeClientFactory(DiagonalFollowingDouble()),
        secret_loader=FakeSecretLoader(),
    )
    path = project_root / report.options.output_directory / REPORT_NAME
    payload = report.model_dump(mode="json")
    payload["evidence_type"] = "cloud_live"  # Parser fixture only; never a live claim.
    sha = rewrite(path, payload)
    for mask in (MaskTransport.NONE, MaskTransport.VISUAL_HINT):
        with pytest.raises(GeminiReferenceError, match="schema"):
            load_gemini_reference_evidence(resolved, path, sha, mask_transport=mask)
    raw = resolved.settings.model_dump(mode="python")
    for name, route in raw["editor"]["services"].items():
        if route["protocol"] != "gemini_interactions":
            continue
        route["gemini_reference_evidence_path"] = path.relative_to(project_root).as_posix()
        route["gemini_reference_evidence_sha256"] = sha
        bound = resolve_runtime_settings(RuntimeSettings.model_validate(raw), project_root)
        with pytest.raises(CorrectionProductionError, match="capability evidence"):
            _load_route_capabilities(bound, name)
    assert (
        gemini_editor_capabilities_from_settings(
            resolved, mask_transport=MaskTransport.NONE
        ).reference_support
        is ReferenceSupport.NONE
    )
    assert (
        gemini_editor_capabilities_from_settings(
            resolved, mask_transport=MaskTransport.NONE
        ).max_reference_images
        == 0
    )
    for field, value in [("qualifies_route", True), ("passed", False), ("schema_version", "5")]:
        with pytest.raises(ValidationError):
            module.GeminiReferenceExperimentReport.model_validate({**payload, field: value})


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["cloud", "output", "codec", "client", "retries"])
async def test_diagonal_zero_cost_failures_leave_ledger_and_witnesses_untouched(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble()
    factory = FakeClientFactory(double)
    selected = diagonal_options(project_tmp)
    if failure == "cloud":
        selected = selected.model_copy(update={"allow_cloud": False})
    elif failure == "output":
        selected = selected.model_copy(update={"output_directory": "../outside"})
    elif failure == "codec":

        def fail_codec():
            raise RuntimeError("test-owned codec unavailable")

        monkeypatch.setattr(module, "_image_codec_identity", fail_codec)
    elif failure == "client":

        def fail_client(**kwargs: object):
            raise RuntimeError("test-owned unusable client")

        factory = fail_client
    else:
        resolved = variant(
            resolved,
            project_root,
            lambda p: p["editor"]["gemini"].update(transport_retries=2),
        )
    before = ledger_state(resolved)
    directory = module._binding_directory(resolved, "diagonal-two")
    files = {p.name: p.read_bytes() for p in directory.iterdir()}
    with pytest.raises((GeminiReferenceError, ValueError)):
        await run_reference_qualification(
            resolved,
            selected,
            client_factory=factory,
            secret_loader=FakeSecretLoader(),
        )
    assert ledger_state(resolved) == before and not double.calls
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == files


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["transport", "report"])
async def test_diagonal_post_spend_failure_retains_accounting_without_retry(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    double = DiagonalFollowingDouble(fail_case=1 if failure == "transport" else None)
    selected = diagonal_options(project_tmp)
    if failure == "report":
        original = module._write_new_json

        def fail_report(path: Path, payload: object) -> None:
            if path.name == REPORT_NAME:
                raise OSError("test-owned report write failure")
            original(path, payload)

        monkeypatch.setattr(module, "_write_new_json", fail_report)
        with pytest.raises(OSError):
            await run_reference_qualification(
                resolved,
                selected,
                client_factory=FakeClientFactory(double),
                secret_loader=FakeSecretLoader(),
            )
        failure_report = json.loads(
            (project_root / selected.output_directory / "failure.json").read_bytes()
        )
        assert failure_report["ledger_used"] == 3
        assert failure_report["test"] == "gemini_reference_diagonal_two_experiment"
        assert failure_report["witnessed_dispatch_numbers"] == [2, 3]
    else:
        report = await run_reference_qualification(
            resolved,
            selected,
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
        assert not report.passed and report.calls[0].attempt_count == 1
        assert len(double.calls) == 1
    assert not (module._binding_directory(resolved, "diagonal-two") / "invocation.lock").exists()
    with pytest.raises(GeminiReferenceError, match="already attempted"):
        await run_reference_qualification(
            resolved,
            diagonal_options(project_tmp, output_directory=selected.output_directory + "-retry"),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )


def test_diagonal_cli_requires_an_explicit_plan_and_validates_its_cap_before_settings(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured = []

    def stop(config: str, root: str):
        captured.append((config, root))
        raise RuntimeError("test-owned stop before runtime")

    monkeypatch.setattr(module, "load_runtime_settings", stop)
    plan = project_root / "configs/diagonal-run-plan-test.json"
    payload = diagonal_options(project_tmp).model_dump(mode="json")
    args = [
        "--config",
        "dummy.yaml",
        "--project-root",
        str(project_root),
        "--run-plan",
        str(plan),
        "--allow-cloud",
    ]
    plan.write_text(json.dumps({**payload, "max_calls": 3}), encoding="utf-8")
    assert module.main(args) == 1 and not captured
    plan.write_text(json.dumps(payload), encoding="utf-8")
    assert module.main(args) == 1 and len(captured) == 1


def test_diagonal_metric_nondefault_distance_and_fraction(project_tmp: Path) -> None:
    palette = module.derive_palette(TEST_NONCE)[0]
    shifted = tuple(c + 18 if c == 25 else c - 18 for c in palette[0])
    source = module._fixture_image(None)
    data = paint(lambda i: shifted if i == 0 else palette[1] if i == 3 else module._GRAY, source)
    tight, _ = module.slot_color_fractions(
        data, "baseline", 0.05, 65536, TEST_NONCE, experiment="diagonal-two"
    )
    broad, _ = module.slot_color_fractions(
        data, "baseline", 0.08, 65536, TEST_NONCE, experiment="diagonal-two"
    )
    assert tight[0] == 0.0 and broad == (1.0,) * 4
    call = fake_call("baseline", [0.7, 1.0, 1.0, 1.0], [0.0] * 4)
    assert module._baseline_passes(call, diagonal_options(project_tmp))
    assert not module._baseline_passes(call, diagonal_options(project_tmp, minimum_fraction=0.8))


def test_diagonal_fixture_is_preregistered_and_four_reference_bytes_are_unchanged(
    project_root: Path,
) -> None:
    resolved = reference_profile(project_root)
    original = build_reference_matrix(resolved, TEST_NONCE)
    diagonal = build_reference_matrix(resolved, TEST_NONCE, experiment="diagonal-two")
    assert len(original) == 5 and all(len(r.references) == 4 for r in original)
    assert len(diagonal) == 2 and all(len(r.references) == 2 for r in diagonal)
    assert diagonal[0].source == original[0].source
    assert [r.role_description for r in diagonal[0].references] == [
        "Use this swatch's color only in the top-left quadrant.",
        "Use this swatch's color only in the bottom-right quadrant.",
    ]
    assert "top-right and bottom-left quadrants source gray" in diagonal[0].preservation[0].text
    assert (
        compile_gemini_instruction(diagonal[0]).sha256
        == compile_gemini_instruction(diagonal[1]).sha256
    )
    assert [ref.image.data for ref in diagonal[0].references] == [
        ref.image.data for ref in original[0].references[:2]
    ]
    assert diagonal[1].references[0] == diagonal[0].references[0]
    assert (
        first_pixel(diagonal[1].references[1].image.data) == module.derive_palette(TEST_NONCE)[1][1]
    )
    assert build_reference_matrix(resolved, TEST_NONCE) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["count", "history", "grant", "binding"])
async def test_diagonal_provisioned_identity_refuses_drift_without_spending(
    project_root: Path, project_tmp: Path, change: str
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    directory = module._binding_directory(resolved, "diagonal-two")
    if change == "count":
        edit_ledger(
            resolved,
            "DELETE FROM gemini_call_reservations WHERE role = ?",
            (GeminiCallRole.REFERENCE_EVIDENCE.value,),
        )
    elif change == "history":
        edit_ledger(
            resolved,
            "UPDATE gemini_call_reservations SET logical_call_sha256 = ? WHERE role = ?",
            ("a" * 64, GeminiCallRole.REFERENCE_EVIDENCE.value),
        )
    elif change == "grant":
        edit_ledger(
            resolved, "UPDATE gemini_reference_experiments SET binding_sha256 = ?", ("a" * 64,)
        )
    else:
        path = directory / "binding.json"
        raw = json.loads(path.read_bytes())
        raw["ledger_used_before"] = True
        rewrite(path, raw)
    before = ledger_state(resolved)
    double = DiagonalFollowingDouble()
    with pytest.raises(GeminiReferenceError):
        await run_reference_qualification(
            resolved,
            diagonal_options(project_tmp),
            client_factory=FakeClientFactory(double),
            secret_loader=FakeSecretLoader(),
        )
    assert not double.calls and ledger_state(resolved) == before
    assert not module._witness_numbers(directory) and not (directory / "invocation.lock").exists()


def test_diagonal_provisioning_missing_ledger_and_publication_failure_are_fail_closed(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = one_attempt_profile(project_root)
    with pytest.raises(GeminiReferenceError, match="missing"):
        provision_reference_ledger(resolved, experiment="diagonal-two")
    directory = module._binding_directory(resolved, "diagonal-two")
    assert not directory.exists()
    r2_ledger(resolved)

    def fail_publish(source: Path, destination: Path) -> None:
        raise OSError("test-owned publication failure")

    monkeypatch.setattr(module.os, "rename", fail_publish)
    with pytest.raises(OSError, match="publication failure"):
        provision_reference_ledger(resolved, experiment="diagonal-two")
    assert not directory.exists() and module._ledger_snapshot(resolved)[1] == 0
    assert not list(directory.parent.glob(directory.name + ".provisioning-*"))
    with pytest.raises(GeminiReferenceError, match="already exists"):
        provision_reference_ledger(resolved, experiment="diagonal-two")


@pytest.mark.asyncio
async def test_diagonal_intervention_compares_bottom_right_and_requires_margin(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = await diagonal_profile(project_root, project_tmp)
    report = await run_reference_qualification(
        resolved,
        diagonal_options(project_tmp),
        client_factory=FakeClientFactory(DiagonalFollowingDouble()),
        secret_loader=FakeSecretLoader(),
    )
    calls = list(report.calls)
    calls[1] = calls[1].model_copy(
        update={
            "expected_fractions": (1.0, 1.0, 1.0, 0.7),
            "counterfactual_fractions": (0.0, 0.0, 0.0, 0.2),
        }
    )
    assert module._slot_comparisons(calls, diagonal_options(project_tmp))[0].passed
    assert not module._slot_comparisons(
        calls, diagonal_options(project_tmp, minimum_ab_margin=0.6)
    )[0].passed
    calls[1] = calls[1].model_copy(update={"expected_fractions": (1.0, 1.0, 1.0, 0.0)})
    assert not module._slot_comparisons(calls, diagonal_options(project_tmp))[0].passed


def test_diagonal_cli_provisioning_selects_the_separate_namespace(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = one_attempt_profile(project_root)
    r2_ledger(resolved)
    monkeypatch.setattr(module, "load_runtime_settings", lambda *_args: resolved)
    assert (
        module.main(
            ["--config", "dummy.yaml", "--experiment", "diagonal-two", "--provision-ledger"]
        )
        == 0
    )
    assert module._binding_directory(resolved, "diagonal-two").exists()
    assert not module._binding_directory(resolved).exists()
    assert module._ledger_snapshot(resolved)[1] == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("sqlite_source_id", "different SQLite source"),
        ("distribution_version", "0.0.0"),
        ("module_version", "0.0.0"),
        ("minimum_version", "3.0.0"),
        ("accepted_risk", "a different accepted risk"),
    ],
)
async def test_reference_sqlite_identity_mismatch_refused(project_root, project_tmp, field, value):
    resolved, path, payload, _, _ = await synthetic_report(project_root, project_tmp)
    payload["sqlite_identity"][field] = value
    sha = rewrite(path, payload)
    with pytest.raises(GeminiReferenceError, match="stale"):
        load_gemini_reference_evidence(resolved, path, sha)


async def test_reference_ledger_reads_all_run_off_loop(project_root, project_tmp, monkeypatch):
    import threading

    resolved = reference_profile(project_root)
    loop_thread = threading.get_ident()
    original_rows = module._ledger_rows
    original_open = module._open_ledger
    reads = []

    def rows(*args):
        reads.append(threading.get_ident())
        assert threading.get_ident() != loop_thread, "reference ledger read on event loop"
        return original_rows(*args)

    def open_ledger(*args):
        assert threading.get_ident() != loop_thread, "ledger setup on event loop"
        ledger = original_open(*args)
        original_connect = ledger._connect

        def connect():
            assert threading.get_ident() != loop_thread, "ledger provenance on event loop"
            return original_connect()

        monkeypatch.setattr(ledger, "_connect", connect)
        return ledger

    monkeypatch.setattr(module, "_ledger_rows", rows)
    monkeypatch.setattr(module, "_open_ledger", open_ledger)
    await run_reference_qualification(
        resolved,
        options(project_tmp),
        client_factory=FakeClientFactory(PaletteFollowingDouble(interaction())),
        secret_loader=FakeSecretLoader(),
    )
    assert reads


async def test_reference_unavailable_sqlite_runtime_refused(project_root, project_tmp, monkeypatch):
    from image_correction.sqlite_driver import SqliteSetupError

    resolved, path, _, _, _ = await synthetic_report(project_root, project_tmp)

    def unavailable(_):
        raise SqliteSetupError("unavailable test runtime")

    monkeypatch.setattr(module, "SqliteDriver", unavailable)
    with pytest.raises(GeminiReferenceError, match="SQLite runtime is unavailable"):
        load_gemini_reference_evidence(resolved, path, digest(path))
