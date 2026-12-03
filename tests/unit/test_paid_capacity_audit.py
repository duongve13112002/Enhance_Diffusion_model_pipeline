"""Spend admission regressions for AUD-025, AUD-026, AUD-027 and AUD-040.

All provider and UI dispatch boundaries use labelled in-process doubles. Ledger checks use
owned SQLite files. The network guard also traps a connection if the doubles are bypassed.
"""

from __future__ import annotations

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import config, correction_http_client, generation_http_client
from image_correction.claude_arm_manifest import manifest_document, named_primary_manifest_document
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_capabilities import load_capabilities
from image_correction.claude_merged_escalation import ClaudeMergedEscalation
from image_correction.claude_settings import ArmLimits, ClaudeSettings
from image_correction.claude_usd_budget import ClaudeUsdCall, price_for, worst_case_cost
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.image_generation import MAX_CANDIDATES_PER_JOB, GenerationError
from image_correction.merged_vlm_service import MergedCheckContext
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError, WindowReading
from image_correction.test_ui.paid_surfaces import runtime_paid_providers
from image_correction.test_ui.runs import RunManager, RunRefusedError
from image_correction.test_ui.settings import ProfileSettings
from image_correction.vast_flow_profile import merge_overlay
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import paths, unrestricted_usd
from tests.unit.test_claude_arm_config import arm_block, overlaid, primary_check_profile
from tests.unit.test_claude_arm_ledger import admission, reserve
from tests.unit.test_claude_merged_escalation import JOB, rows, stack
from tests.unit.test_claude_window_escalation import _named_sam_manifest, expanded_raw
from tests.unit.test_demo_overlay_655 import _flow
from tests.unit.test_generation_count_reseed import RESEED
from tests.unit.test_generation_enhancement import enabled_payload
from tests.unit.test_named_generation_verifier import raw_profile
from tests.unit.test_named_primary_window_755 import REWRITE, book, open_r6e, r6e_raw
from tests.unit.test_named_reference_verify_755 import r6e_document
from tests.unit.test_test_ui_app import ALL_FLOWS, granted, png, served, settings_with
from tests.unit.test_test_ui_serve import profile, serve
from tests.unit.test_ui_named_window_755 import fake_paths
from tests.unit.test_vlm_gaps_1a_enhancement import enh_raw
from tests.unit.test_vlm_gaps_1b_config import sam_raw

pytestmark = pytest.mark.usefixtures("no_network")
ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "configs" / "overlays"


@pytest.mark.asyncio
@pytest.mark.parametrize("named", [False, True], ids=["legacy-control", "named"])
async def test_aud025_rewrite_preflight_reads_funded_window_without_booking(
    tmp_path: Path, named: bool
) -> None:
    raw = expanded_raw(enabled=("merged_vlm",))
    raw["escalation"]["budget"]["usd"] = unrestricted_usd(raw["escalation"]["budget"]["usd"])
    if not named:
        raw["ledger"].pop("reader_window")
        raw["ledger"].pop("named_escalation_role_limits")
    route, _, ledger, fake = stack(tmp_path, configured=ClaudeSettings.model_validate(raw))
    context = MergedCheckContext(
        route.descriptor, "job-ui", JOB, "edit", "a" * 64, True, "per_request"
    )
    before = rows(ledger)
    try:
        assert await route.check_capacity(context, 2) is True
    finally:
        assert rows(ledger) == before == []
        assert fake.calls == []


def test_aud025_loader_refuses_fallback_headroom_only_for_planning() -> None:
    raw = _flow("r3-gen-8gb-correction")
    for name in ("merged-concepts.example.yaml", "claude-merged-escalation.example.yaml"):
        merge_overlay(raw, yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8")))
    raw["merged_vlm"]["candidate_check"] = "structured_then_vlm"
    raw["claude"] = expanded_raw(enabled=("merged_vlm",), planner=4)
    raw["claude"]["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    RuntimeSettings.model_validate(raw)  # one plan, its repair and both edit checks need four calls
    raw["claude"]["ledger"]["named_escalation_role_limits"]["merged_vlm"] = 2
    with pytest.raises(ValidationError, match=r"merged_vlm|rewrite"):
        RuntimeSettings.model_validate(raw)


@pytest.fixture
def named_sam_edit(tmp_path: Path) -> ResolvedRuntimeSettings:
    raw = expanded_raw(total=20, reader=10, planner=0, enabled=("sam_concept",))
    claude, project = _named_sam_manifest(tmp_path, raw=raw)
    edit = _flow("r3-gen-8gb-correction")
    edit["claude"] = claude.model_dump(mode="json")
    edit["count_verification"] = sam_raw()["count_verification"]
    edit["editor"]["gemini"]["enabled"] = False
    settings = RuntimeSettings.model_validate(edit)
    ClaudeCallLedger(project, claude.ledger)
    return ResolvedRuntimeSettings(settings, project, {}, {}, {})


@pytest.mark.parametrize("cloud", [False, True], ids=["cloud-off", "cloud-on"])
def test_aud026_valid_named_sam_is_classified_through_its_required_reader(
    named_sam_edit: ResolvedRuntimeSettings, cloud: bool
) -> None:
    settings = named_sam_edit.settings
    assert settings.claude is not None and settings.claude.roles.reader.enabled
    assert settings.claude.escalation.named_sam_concept is not None
    assert runtime_paid_providers(settings, cloud_requested=cloud) == {"claude"}


@pytest.mark.parametrize("reader_cap", [0, 3])
def test_aud026_named_sam_only_is_refused_by_the_ledger_and_role_schemas(reader_cap: int) -> None:
    raw = expanded_raw(total=4, reader=reader_cap, planner=0, enabled=("sam_concept",))
    raw["roles"]["reader"]["enabled"] = False
    with pytest.raises(
        ValidationError, match=r"requires a finite reader ceiling|reader\.enabled exactly"
    ):
        ClaudeSettings.model_validate(raw)


def test_aud026_cloud_catalog_cannot_omit_paid_declaration() -> None:
    base = profile(2)
    with pytest.raises(ValidationError, match="must declare its paid block"):
        ProfileSettings.model_validate(
            base.model_dump() | {"edit_policy": {**base.edit_policy, "allow_cloud": True}}
        )


@pytest.mark.asyncio
async def test_aud026_start_checks_actual_named_sam_surface_before_wrong_paid_declaration(
    named_sam_edit: ResolvedRuntimeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    edit = profile(2)
    edit = ProfileSettings.model_validate(
        edit.model_dump()
        | {
            "edit_policy": {**edit.edit_policy, "allow_cloud": True},
            "paid": {"provider": "gemini", "window_decision": "664", "calls_per_run": 1},
        }
    )
    ui = settings_with().model_copy(update={"profiles": (edit,)})
    root = named_sam_edit.project_paths.root
    backend = serve.DriverBackend(ui, named_sam_edit.project_paths, object(), root=root / "runs")
    monkeypatch.setattr(backend, "_resolved", lambda *_: (named_sam_edit, Path("runtime.yaml")))
    monkeypatch.setattr(
        correction_http_client, "load_correction_http_client_settings", lambda *_: object()
    )
    gate = PaidGate(serve.make_window_reader(ui, named_sam_edit.project_paths), lifetime_seconds=30)
    manager = RunManager(ui, backend, gate, root=root / "runs", project_root=root)
    with pytest.raises(RunRefusedError) as refused:
        await manager.start(
            flow="edit", profile_id=edit.profile_id, prompt="change shade", upload=png(), token=None
        )
    assert gate.reserved_runs == 0
    assert refused.value.code == "paid_surface_undeclared"


@pytest.fixture
def legacy_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> tuple[Any, Any, Any, Path]:
    raw = overlaid()
    boundary = getattr(request, "param", "calls")
    arm_block(raw)["max_window_calls"] = 6 if boundary == "calls" else 20
    claude = raw["claude"]
    project = paths(tmp_path)
    budget = claude["escalation"]["budget"]
    budget["usd"] = unrestricted_usd(budget["usd"])
    if boundary == "day":
        budget["max_calls_per_day"] = budget["max_calls_per_key_per_day"] = 4
        budget["max_calls_per_job"] = 4
    elif boundary in {"job", "job-short"}:
        budget["max_calls_per_job"] = 4
    elif boundary == "usd":
        configured = ClaudeSettings.model_validate(claude)
        capabilities = load_capabilities(project, configured)
        call = ClaudeUsdCall(
            configured.model_id,
            capabilities.max_input_tokens - configured.max_output_tokens,
            configured.max_output_tokens,
            configured.inference_geo == "us",
            configured.attempts_per_call,
        )
        credit = 4 * worst_case_cost(
            price_for(configured.escalation.budget.usd, call.model_id), call
        )
        assert Fraction(str(float(credit))) == credit
        budget["usd"]["monthly_credit_usd"] = dict.fromkeys(
            budget["usd"]["monthly_credit_usd"], float(credit)
        )
    limits = ArmLimits.of(ClaudeSettings.model_validate(claude))
    manifest = manifest_document("412", [("generate", "a" * 64)], limits)
    path = tmp_path / arm_block(raw)["job_manifest_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(manifest)
    arm_block(raw)["job_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    resolved = ResolvedRuntimeSettings(settings, project, {}, {}, {})
    # Labelled loader doubles: the profile and SQLite ledger are real. No clients are built.
    monkeypatch.setattr(config, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(
        correction_http_client,
        "load_correction_http_client_settings",
        lambda *_: SimpleNamespace(url="http://127.0.0.1:8000"),
    )
    monkeypatch.setattr(
        generation_http_client,
        "load_generation_http_client_settings",
        lambda *_: SimpleNamespace(base_url="http://127.0.0.1:8001"),
    )
    entry = profile(
        1,
        paid={
            "provider": "claude",
            "window_decision": "412",
            "calls_per_run": 5 if boundary == "job-short" else 4,
        },
    )
    return settings.claude, entry, serve.make_window_reader(None, fake_paths(tmp_path)), tmp_path


def reserve_arm_fixture(ledger: ClaudeCallLedger, claude: ClaudeSettings, index: int) -> None:
    arm = claude.escalation.primary_vlm_arm
    limits = ArmLimits.of(claude)
    reserve(
        ledger,
        index,
        admission(
            arm_id=arm.arm_id,
            ceiling=arm.max_window_calls,
            limits_sha=limits.sha256(),
            manifest_sha=arm.job_manifest_sha256,
            ledger_path=limits.ledger_path,
            granted_roles=limits.granted_roles,
        ),
    )


@pytest.mark.parametrize(
    ("rounds", "run_cap", "calls"),
    [(None, 3, None), (None, 4, 4), (1, 3, 3), (2, 4, 4), (3, 5, None)],
    ids=["deployment-too-large", "deployment-fits", "one-round", "exact-fit", "above-deployment"],
)
def test_paid_arm_edit_quote_resolves_deployment_rounds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rounds: int | None,
    run_cap: int,
    calls: int | None,
) -> None:
    raw = primary_check_profile("edit-verifier")
    assert raw["execution"]["max_edit_rounds"] == 2
    raw["merged_vlm"]["candidate_check"] = "structured_only"
    block = arm_block(raw)
    configured = ClaudeSettings.model_validate(raw["claude"])
    manifest = manifest_document("672", [("edit", "a" * 64)], ArmLimits.of(configured))
    pin = tmp_path / block["job_manifest_path"]
    pin.parent.mkdir(parents=True)
    pin.write_bytes(manifest)
    block["job_manifest_sha256"] = hashlib.sha256(manifest).hexdigest()
    settings = RuntimeSettings.model_validate(raw)
    resolved = ResolvedRuntimeSettings(settings, paths(tmp_path), {}, {}, {})
    # Only service/profile loading is doubled. The live reader checks the pinned arm grant.
    monkeypatch.setattr(config, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(
        correction_http_client,
        "load_correction_http_client_settings",
        lambda *_: SimpleNamespace(url="http://127.0.0.1:8000"),
    )
    entry = profile(
        1,
        flows=("edit",),
        paid={
            "provider": "claude",
            "window_decision": "672",
            "calls_per_run": run_cap,
        },
    )
    entry = ProfileSettings.model_validate(
        entry.model_dump()
        | {
            "edit_policy": entry.edit_policy | {"allow_cloud": True, "max_edit_rounds": rounds},
        }
    )
    gate = PaidGate(serve.make_window_reader(None, fake_paths(tmp_path)), lifetime_seconds=30)
    if calls is None:
        reason = "paid_allowance_too_low" if rounds is None else "paid_ledger_unreadable"
        with pytest.raises(PaidGateRefusedError, match=reason):
            gate.quote(entry, "edit")
    else:
        quote = gate.quote(entry, "edit")
        assert quote.calls == calls and quote.remaining_calls >= calls and quote.unit == "calls"
    assert gate.reserved_runs == 0
    assert not (tmp_path / configured.ledger.path).exists()


def test_aud027_fresh_legacy_window_reports_initial_grant_without_writing(
    legacy_window: Any,
) -> None:
    claude, entry, read, root = legacy_window
    ledger_path = root / claude.ledger.path
    assert not ledger_path.exists()
    result = read(entry)
    observed = None if result is None else (result.used, result.ceiling)
    assert (observed, ledger_path.exists()) == ((0, 6), False)


def test_aud027_generation_selects_its_legacy_runtime_without_edit_lookup(
    legacy_window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude, entry, _, root = legacy_window
    entry = ProfileSettings.model_validate(
        entry.model_dump()
        | {
            "generation_runtime_profile": "configs/phase-a-generation.yaml",
            "edit_runtime_profile": "configs/phase-a-unused-edit.yaml",
        }
    )
    previous_load = config.load_runtime_settings
    loaded: list[str] = []

    def load_runtime(relative: str, project: Path) -> ResolvedRuntimeSettings:
        loaded.append(relative)
        return previous_load(relative, project)

    monkeypatch.setattr(config, "load_runtime_settings", load_runtime)
    read = serve.make_window_reader(None, fake_paths(root))
    ledger = ClaudeCallLedger(paths(root), claude.ledger)
    reserve_arm_fixture(ledger, claude, 1)
    reading = read(entry)
    assert reading is not None and (reading.used, reading.ceiling) == (1, 6)
    assert set(loaded) == {entry.generation_runtime_profile}


def test_aud027_two_catalog_aliases_compete_for_one_real_window(legacy_window: Any) -> None:
    claude, entry, read, root = legacy_window
    ledger = ClaudeCallLedger(paths(root), claude.ledger)
    reserve_arm_fixture(ledger, claude, 1)
    gate = PaidGate(read, lifetime_seconds=30)
    alias = entry.model_copy(update={"profile_id": "shared-arm-alias"})
    first, *_ = gate.issue(entry)
    second, *_ = gate.issue(alias)
    gate.reserve(entry, first, "first-run", "generation")
    try:
        with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
            gate.reserve(alias, second, "second-run", "generation")
    finally:
        gate.release(entry.profile_id, "first-run")
        gate.release(alias.profile_id, "second-run")


def test_aud027_same_flow_token_survives_transient_capacity_refusal(legacy_window: Any) -> None:
    claude, entry, read, root = legacy_window
    ledger = ClaudeCallLedger(paths(root), claude.ledger)
    reserve_arm_fixture(ledger, claude, 1)
    gate = PaidGate(read, lifetime_seconds=30)
    first, *_ = gate.issue(entry)
    retry, *_ = gate.issue(entry)
    gate.reserve(entry, first, "active-run", "generation")
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate.reserve(entry, retry, "next-run", "generation")
    gate.release(entry.profile_id, "active-run")
    gate.reserve(entry, retry, "next-run", "generation")
    gate.release(entry.profile_id, "next-run")


@pytest.mark.parametrize("exhausted", ["rewrite-role", "usd", None])
def test_aud027_named_quote_checks_the_relevant_role_and_usd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exhausted: str | None
) -> None:
    raw = r6e_raw(rewrite=1 if exhausted == "rewrite-role" else 4)
    usd = unrestricted_usd(raw["escalation"]["budget"]["usd"])
    if exhausted == "usd":
        usd["monthly_credit_usd"] = dict.fromkeys(usd["monthly_credit_usd"], 0.0)
    raw["escalation"]["budget"]["usd"] = usd
    document = ClaudeSettings.model_validate(raw)
    grant = document.escalation.named_primary_roles
    assert grant is not None
    manifest = named_primary_manifest_document(
        grant.authorizing_decision, [("generate", "a" * 64)], document
    )
    pin = tmp_path / grant.job_manifest_path
    pin.parent.mkdir(parents=True, exist_ok=True)
    pin.write_bytes(manifest)
    raw["escalation"]["named_primary_roles"]["job_manifest_sha256"] = hashlib.sha256(
        manifest
    ).hexdigest()
    claude, ledger = open_r6e(tmp_path, raw)
    if exhausted == "rewrite-role":
        book(claude, ledger, "used-rewrite", REWRITE)
        assert ledger.named_role_remaining(REWRITE) == 0
    used, total = ledger.named_window_status()
    assert total - used > 10
    settings = RuntimeSettings.model_validate(r6e_document())
    # Labelled path and loading doubles. The ledger and its spend/role schema are real.
    resolved = ResolvedRuntimeSettings(
        settings.model_copy(update={"claude": claude}), paths(tmp_path), {}, {}, {}
    )
    monkeypatch.setattr(config, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(
        correction_http_client,
        "load_correction_http_client_settings",
        lambda *_: SimpleNamespace(url="http://127.0.0.1:8000"),
    )
    monkeypatch.setattr(
        generation_http_client,
        "load_generation_http_client_settings",
        lambda *_: SimpleNamespace(base_url="http://127.0.0.1:8001"),
    )
    entry = profile(1, paid={"provider": "claude", "window_decision": "755", "calls_per_run": 10})
    gate = PaidGate(serve.make_window_reader(None, fake_paths(tmp_path)), lifetime_seconds=30)
    before = rows(ledger)
    try:
        if exhausted is None:
            quote = gate.quote(entry, "generation")
            assert quote.unit == "attempts" and quote.remaining_calls >= quote.calls
        else:
            with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
                gate.issue(entry)
    finally:
        assert gate.reserved_runs == 0 and rows(ledger) == before


@pytest.mark.asyncio
async def test_aud027_api_displays_remaining_calls_beside_reservation_cost(tmp_path: Path) -> None:
    async with served(tmp_path, granted(settings_with()), WindowReading(2, 100, ALL_FLOWS)) as ui:
        quote = await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})
        assert quote.status_code == 200
        payload = quote.json()
        assert (payload.get("remaining_calls"), payload.get("calls")) == (98, 60)
        assert ui.backend.calls == []


@pytest.mark.asyncio
async def test_aud027_combined_flow_with_uncovered_edit_leg_has_no_quote(tmp_path: Path) -> None:
    settings = granted(settings_with())
    profiles = tuple(
        entry.model_copy(update={"flows": ("generation", "generate_edit")})
        if entry.profile_id == "haiku-primary-arm"
        else entry
        for entry in settings.profiles
    )
    settings = settings.model_copy(update={"profiles": profiles})
    async with served(tmp_path, settings, WindowReading(0, 100, frozenset({"generation"}))) as ui:
        body = {"profile_id": "haiku-primary-arm"}
        generation = await ui.post("/api/paid-gate", body | {"flow": "generation"})
        combined = await ui.post("/api/paid-gate", body | {"flow": "generate_edit"})
        assert generation.status_code == 200, generation.json()
        assert (combined.status_code, combined.json().get("error")) == (
            403,
            "paid_flow_not_granted",
        )
        assert ui.backend.calls == [] and ui.manager._gate.reserved_runs == 0


@pytest.mark.asyncio
async def test_aud027_precommit_start_failure_releases_hold_and_keeps_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with served(tmp_path, granted(settings_with()), WindowReading(0, 60, ALL_FLOWS)) as ui:
        quote = await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})
        token = quote.json()["confirm_token"]

        def fail_write(*_: object) -> None:
            raise OSError("fixture write failure")

        with monkeypatch.context() as fault:
            fault.setattr(ui.manager, "_save", fail_write)
            with pytest.raises(OSError, match="fixture write failure"):
                await ui.manager.start(
                    flow="generation",
                    profile_id="haiku-primary-arm",
                    prompt="a red cup",
                    token=token,
                    upload=None,
                )
        assert ui.manager.active == ui.manager._gate.reserved_runs == 0
        assert ui.backend.calls == []
        retried = await ui.start(profile_id="haiku-primary-arm", confirm_token=token)
        assert retried.status_code == 202, retried.json()
        await ui.finish(retried.json()["run_id"])


def test_aud040_loader_checks_legal_generation_override_with_reseeds() -> None:
    exact = raw_profile(limit=MAX_CANDIDATES_PER_JOB, request_capacity=None)
    exact["generation_pipeline"]["count_reseed"] = RESEED
    pipeline = RuntimeSettings.model_validate(exact).generation_pipeline
    assert pipeline is not None and pipeline.resolve_count(2) == 2
    raw = raw_profile(limit=3, request_capacity=2)
    raw["generation_pipeline"]["count_reseed"] = RESEED
    # The configured default is 1. An explicit 2 is legal and would require four verification calls.
    with pytest.raises(ValidationError, match="verification ceiling cannot hold"):
        RuntimeSettings.model_validate(raw)


def test_aud040_loader_checks_the_named_reference_partition() -> None:
    raw = raw_profile(limit=MAX_CANDIDATES_PER_JOB)
    claude = raw["claude"]
    cap = raw["generation_pipeline"]["retrieval"]["reference_verification"]["max_calls_per_job"]
    assert isinstance(cap, int) and cap > 1
    claude["ledger"]["named_escalation_role_limits"]["reference_verify_primary"] = cap
    RuntimeSettings.model_validate(raw)
    claude["ledger"]["named_escalation_role_limits"]["reference_verify_primary"] = cap - 1
    with pytest.raises(ValidationError, match=r"reference_verify_primary|reference verification"):
        RuntimeSettings.model_validate(raw)


def test_aud040_local_enhancer_reference_context_uses_rewrite_completion_bound() -> None:
    raw = enabled_payload(max_reference_images=4)
    vision = raw["vision"]
    role = raw["vlm"]["enhancement"]
    room = (
        vision["context_size"] // vision["server_parallel_slots"] - 4 * vision["image_max_tokens"]
    )
    assert room > 1
    role["max_output_tokens"] = room - 1
    role["rewrite_max_output_tokens"] = room - 1
    RuntimeSettings.model_validate(raw)
    # Only the rewrite sends the references. The higher text-only cap is independent.
    role["max_output_tokens"] = room
    RuntimeSettings.model_validate(raw)


def test_aud040_gemini_reference_checks_use_the_selected_providers_image_limit() -> None:
    raw = enh_raw(generation_pipeline__enhancement__max_reference_images=4)
    gemini = raw["gemini_vlm"]
    assert gemini["send_images"] and gemini["images"]["max_images_per_call"] == 4
    RuntimeSettings.model_validate(raw)
    raw["generation_pipeline"]["enhancement"]["max_reference_images"] = 5
    with pytest.raises(ValidationError, match=r"gemini prompt enhancement.*room for 5"):
        RuntimeSettings.model_validate(raw)


def test_aud040_gemini_enhancement_still_requires_configured_vision() -> None:
    raw = enh_raw()
    raw["vision"] = None
    with pytest.raises(ValidationError, match="requires an explicit vision profile"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("base", "concepts"),
    [
        ("dev.yaml", "merged-concepts.example.yaml"),
        ("linux-h200.yaml", "merged-concepts.h200.example.yaml"),
    ],
)
def test_published_merged_fallback_admits_only_a_sufficient_job_cap(
    base: str, concepts: str
) -> None:
    raw = yaml.safe_load((ROOT / "configs" / base).read_text(encoding="utf-8"))
    for name in (concepts, "claude-merged-escalation.example.yaml"):
        merge_overlay(raw, yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8")))
    loaded = RuntimeSettings.model_validate(raw)
    assert loaded.claude is not None and loaded.claude.escalation.budget.max_calls_per_job == 4
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 3
    with pytest.raises(ValidationError) as refused:
        RuntimeSettings.model_validate(raw)
    assert refused.value.errors()[0]["msg"] == (
        "Value error, Claude merged_vlm fallback limits cannot hold planning, "
        "the rewrite check and configured follow-up calls"
    )


def _laptop_three_document() -> dict[str, Any]:
    raw = r6e_document()
    overlay = EXAMPLES / "c11-haiku-laptop-3-gen.example.yaml"
    merge_overlay(raw, yaml.safe_load(overlay.read_text(encoding="utf-8")))
    return raw


@pytest.mark.parametrize("ceiling", [2, 3])
def test_laptop_three_count_ceiling_controls_admission_and_forecast(ceiling: int) -> None:
    raw = _laptop_three_document()
    count_key = "named_claude_verification_max_n"
    assert raw["generation_pipeline"][count_key] == 2
    raw["generation_pipeline"][count_key] = ceiling
    settings = RuntimeSettings.model_validate(raw)
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.resolve_count() == 2
    assert settings.named_generation_call_demand(max_candidates=True)[
        "evaluation", "verification"
    ] == pipeline.verification_candidates(ceiling)
    assert pipeline.resolve_count(ceiling) == ceiling
    with pytest.raises(GenerationError) as refused:
        pipeline.resolve_count(ceiling + 1)
    assert refused.value.code == "named_generation_n_limit"
    assert (
        refused.value.detail
        == f"n: {ceiling + 1} requested, named Claude verification limit {ceiling}"
    )


def test_laptop_three_refuses_a_missing_count_ceiling() -> None:
    raw = _laptop_three_document()
    del raw["generation_pipeline"]["named_claude_verification_max_n"]
    with pytest.raises(ValidationError) as refused:
        RuntimeSettings.model_validate(raw)
    assert refused.value.errors()[0]["msg"] == (
        "Value error, generation_claude_verifier: verification ceiling cannot hold "
        "one legal generation job and its configured reseeds"
    )


@pytest.mark.parametrize("ceiling", [0, 1, True, "2", MAX_CANDIDATES_PER_JOB + 1])
def test_laptop_three_refuses_an_invalid_count_ceiling(ceiling: object) -> None:
    raw = _laptop_three_document()
    raw["generation_pipeline"]["named_claude_verification_max_n"] = ceiling
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_count_ceiling_requires_named_verification() -> None:
    raw = _laptop_three_document()
    del raw["generation_pipeline"]["named_claude_verification"]
    with pytest.raises(ValidationError, match="requires named_claude_verification"):
        RuntimeSettings.model_validate(raw)


@given(st.lists(st.sampled_from(("hold", "release")), min_size=1, max_size=12))
def test_paid_binding_never_exceeds_shared_capacity(operations: list[str]) -> None:
    entry = profile(1, paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1})
    alias = entry.model_copy(update={"profile_id": "alias"})
    gate = PaidGate(lambda _: WindowReading(0, 1, frozenset({"generation"})), lifetime_seconds=30)
    run = None
    for index, operation in enumerate(operations):
        if operation == "release":
            if run is not None:
                gate.release(entry.profile_id, run)
                run = None
        elif run is None:
            run = f"first-{index}"
            token, *_ = gate.issue(entry)
            gate.reserve(entry, token, run, "generation")
            with pytest.raises(PaidGateRefusedError, match="paid_token_invalid"):
                gate.reserve(entry, token, f"replay-{index}", "generation")
        else:
            with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
                gate.issue(alias)
        assert gate.reserved_runs == int(run is not None)
    if run is not None:
        gate.release(entry.profile_id, run)
    assert gate.reserved_runs == 0


def test_token_cannot_cross_flow_and_survives_a_stale_capacity_read() -> None:
    entry = profile(
        1,
        flows=("generation", "edit"),
        paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1},
    )
    used = 0
    gate = PaidGate(lambda _: WindowReading(used, 1, ALL_FLOWS), lifetime_seconds=30)
    token, *_ = gate.issue(entry)
    with pytest.raises(PaidGateRefusedError):
        gate.reserve(entry, token, "wrong-leg", "edit")
    used = 1
    with pytest.raises(PaidGateRefusedError, match="paid_allowance_too_low"):
        gate.reserve(entry, token, "stale", "generation")
    used = 0
    gate.reserve(entry, token, "accepted", "generation")
    with pytest.raises(PaidGateRefusedError, match="paid_token_invalid"):
        gate.reserve(entry, token, "replay", "generation")
    gate.release(entry.profile_id, "accepted")


def test_two_threads_cannot_spend_one_ui_token() -> None:
    entry = profile(1, paid={"provider": "claude", "window_decision": "412", "calls_per_run": 1})
    gate = PaidGate(lambda _: WindowReading(0, 2, ALL_FLOWS), lifetime_seconds=30)
    token, *_ = gate.issue(entry)

    def start(run_id: str) -> str:
        try:
            gate.reserve(entry, token, run_id, "generation")
        except PaidGateRefusedError as error:
            return error.code
        return "accepted"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(start, ("run-one", "run-two"))) == ["accepted", "paid_token_invalid"]
    for run_id in ("run-one", "run-two"):
        gate.release(entry.profile_id, run_id)
    assert gate.reserved_runs == 0


@pytest.mark.asyncio
async def test_early_task_cancellation_releases_ui_hold_without_dispatch(tmp_path: Path) -> None:
    async with served(tmp_path, granted(settings_with()), WindowReading(0, 60, ALL_FLOWS)) as ui:
        entry = ui.manager.profile("haiku-primary-arm")
        token, *_ = ui.manager._gate.issue(entry)
        result = await ui.manager.start(
            flow="generation",
            profile_id=entry.profile_id,
            prompt="a red cup",
            token=token,
            upload=None,
        )
        run_id = result["run_id"]
        task = ui.manager._tasks[run_id]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert ui.manager._gate.reserved_runs == 0
        assert ui.manager.view(run_id)["state"] == "cancelled"
        assert ui.backend.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("role_ceiling", [1, 2, 3])
async def test_named_rewrite_capacity_matches_role_boundary(
    tmp_path: Path, role_ceiling: int
) -> None:
    raw = expanded_raw(enabled=("merged_vlm",), planner=role_ceiling)
    raw["escalation"]["budget"]["usd"] = unrestricted_usd(raw["escalation"]["budget"]["usd"])
    route, _, ledger, fake = stack(tmp_path, configured=ClaudeSettings.model_validate(raw))
    context = MergedCheckContext(
        route.descriptor, "job-ui", JOB, "edit", "a" * 64, True, "per_request"
    )
    assert await route.check_capacity(context, 2) is (role_ceiling >= 2)
    assert rows(ledger) == [] and fake.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("sam_ceiling", [1, 2])
async def test_named_followup_uses_its_own_partition(tmp_path: Path, sam_ceiling: int) -> None:
    raw = expanded_raw(planner=2, sam=sam_ceiling)
    claude, _ = _named_sam_manifest(tmp_path, raw=raw)
    route, _, ledger, fake = stack(tmp_path, configured=claude)
    # Labelled planning double: SAM is a sibling obligation with no transport.
    route = ClaudeMergedEscalation(
        route._controller, role_followups=lambda *_: ({"sam_concept": 2}, 0)
    )
    context = MergedCheckContext(
        route.descriptor, "job-ui", JOB, "edit", "a" * 64, True, "per_request"
    )
    assert await route.check_capacity(context, 2) is (sam_ceiling >= 2)
    assert rows(ledger) == [] and fake.calls == []
