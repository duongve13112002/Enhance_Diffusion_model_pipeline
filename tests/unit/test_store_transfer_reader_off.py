"""Store transfer receipts with the reader ``off`` (every committed profile; R-261, R-255).

With no configured reader there is no expected policy, so no receipt can be current. A
phrase-bearing entry becomes the named drop ``dropped_unsafe_transfer_text`` (shown in the run
record and the S25 preflight) instead of an error. Every validated entry is phrase-bearing:
``TransferPolicy`` refuses to remove the standard prohibited set. All reader answers here are
labelled doubles, never live evidence.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.generation_references import allocate_generation_references
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.references import STANDARD_PROHIBITED_TRANSFERS, TransferPolicy
from tests.unit.auto_reference_doubles import Ref, build_bundle, plan_double
from tests.unit.generation_retrieval_doubles import (
    built_bundle,
    by_record,
    keywords_for,
    material_for,
)
from tests.unit.test_auto_references import (
    ATTRIBUTE,
    ENTITIES,
    _allocate,
    _covered,
    _evidence,
    _material,
    _outcomes,
)
from tests.unit.test_knowledge_index import (
    NOW,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _store,
    _write,
)


def _generation(**kwargs):
    specs = [("q1", "hat", [Ref("a")])]
    return allocate_generation_references(
        material_for(built_bundle(specs), keywords_for(specs)),
        total_reference_limit=8,
        generator_max_reference_images=8,
        per_keyword_max_references=2,
        cloud_route=False,
        horizon=NOW,
        **kwargs,
    )


def test_every_validated_transfer_policy_carries_phrases():
    # Premise of the named drop: no entry is "phrase-free", so a reader-off profile cannot
    # certify any store entry and must record the drop rather than keep or raise.
    assert STANDARD_PROHIBITED_TRANSFERS
    with pytest.raises(ValueError, match="standard prohibited transfer groups"):
        TransferPolicy(prohibited_properties=frozenset())


def test_edit_reader_off_records_the_named_drop_instead_of_raising():
    built = build_bundle([("req-hat", "hat", [Ref("hat")])])
    edits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    material = _material(_evidence(_covered(edits, ["req-hat"], built), built=built), built)
    result = _allocate(material, plan_double(ENTITIES, edits), transfer_reader_policy=None)
    assert _outcomes(result) == {"hat": "dropped_unsafe_transfer_text"}
    assert result.bindings == ()


def test_generation_reader_off_records_the_named_drop_instead_of_raising():
    result = _generation(transfer_reader_policy=None)
    assert result.references == ()
    assert set(by_record(result).values()) == {"dropped_unsafe_transfer_text"}
    assert "reference_transfer_unsafe" in result.cap_reasons


def test_a_configured_policy_still_certifies_by_the_exact_receipt_rule():
    from tests.support.store_transfer import fixture_store_policy

    result = _generation(transfer_reader_policy=fixture_store_policy())
    assert set(by_record(result).values()) == {"sent"} and result.references


def test_a_stale_policy_is_still_a_setup_error_not_a_drop():
    from image_correction.model_text_contract import StoreTransferSetupError
    from tests.support.store_transfer import fixture_store_policy

    stale = fixture_store_policy().model_copy(update={"reader_model_id": "another-model"})
    with pytest.raises(StoreTransferSetupError, match="re-stamp"):
        _generation(transfer_reader_policy=stale)


def test_preflight_refuses_a_run_whose_reader_off_profile_dropped_references(project_tmp):
    from tests.unit.test_r3_e2e_preflight import (
        ASSET_A,
        ASSET_B,
        AUTO_PROFILE,
        codes,
        make_tree,
        run,
        trimmed,
    )

    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_unsafe_transfer_text")])
    job_dir = make_tree(project_tmp, job, terminal)
    off = replace(AUTO_PROFILE, transfer_reader_mode="off")
    judge = replace(AUTO_PROFILE, transfer_reader_mode="judge")
    assert ("references", "references_transfer_reader_off") in codes(run(job_dir, profile=off))
    # A judged reader dropping one entry is a per-phrase receipt result, not this refusal.
    assert ("references", "references_transfer_reader_off") not in codes(
        run(job_dir, profile=judge)
    )


def test_preflight_refuses_the_all_dropped_case_with_the_reader_off_code(project_tmp):
    from tests.unit.test_r3_e2e_preflight import (
        ASSET_A,
        AUTO_PROFILE,
        codes,
        make_tree,
        run,
        trimmed,
    )

    # The normal reader-off run: every store entry is dropped, so nothing is sent.
    job, terminal = trimmed([], [(ASSET_A, "dropped_unsafe_transfer_text")])
    job_dir = make_tree(project_tmp, job, terminal)
    off = codes(run(job_dir, profile=replace(AUTO_PROFILE, transfer_reader_mode="off")))
    assert ("references", "references_transfer_reader_off") in off
    assert ("references", "references_zero") not in off
    # A judged reader that dropped everything keeps the ordinary zero-reference refusal.
    judged = codes(run(job_dir, profile=replace(AUTO_PROFILE, transfer_reader_mode="judge")))
    assert ("references", "references_zero") in judged
    assert ("references", "references_transfer_reader_off") not in judged


ROOT = Path(__file__).resolve().parents[2]
FAMILIES = ("edit", "generation", "both")


def _consumer_reader(settings, mode):
    planner = settings.requirement_planner
    fields = planner.language_fields
    reader = fields.model_text_reader.model_copy(update={"mode": mode})
    fields = fields.model_copy(update={"model_text_reader": reader})
    return settings.model_copy(
        update={"requirement_planner": planner.model_copy(update={"language_fields": fields})}
    )


def _automatic(settings, family):
    """An unvalidated copy of the dev profile with one automatic reference path (labelled)."""
    update = {}
    if family in ("edit", "both"):
        references = settings.correction.references.model_copy(update={"mode": "auto"})
        update["correction"] = settings.correction.model_copy(update={"references": references})
    if family in ("generation", "both"):
        retrieval = settings.generation_pipeline.retrieval.model_copy(update={"mode": "auto"})
        update["generation_pipeline"] = settings.generation_pipeline.model_copy(
            update={"retrieval": retrieval}
        )
    return settings.model_copy(update=update)


@pytest.mark.parametrize("family", FAMILIES)
def test_every_automatic_reference_family_is_refused_without_a_judge_reader(family):
    from image_correction.config import load_runtime_settings, references_without_store_reader

    base = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert references_without_store_reader(base) is False  # no automatic path
    automatic = _automatic(base, family)
    assert automatic.requirement_planner.language_fields.model_text_reader.mode == "off"
    assert references_without_store_reader(automatic) is True
    assert references_without_store_reader(_consumer_reader(automatic, "judge")) is False
    no_planner = automatic.model_copy(update={"requirement_planner": None})
    assert references_without_store_reader(no_planner) is True
    # A reader on its own never refuses a profile whose references are off.
    assert references_without_store_reader(_consumer_reader(base, "off")) is False


@pytest.mark.parametrize("family", FAMILIES)
def test_gpu_preflight_refuses_automatic_references_under_a_reader_off_profile(
    family, tmp_path, monkeypatch
):
    import image_correction.gpu_preflight as gate
    from image_correction.config import load_runtime_settings
    from image_correction.paths import ProjectPaths

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    off = replace(resolved, settings=_automatic(resolved.settings, family))
    judge = replace(off, settings=_consumer_reader(off.settings, "judge"))
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "labelled.yaml").touch()
    selected = {"value": off}
    # Labelled loader double: the profile file is not read; the gate logic is the real one.
    monkeypatch.setattr(gate, "load_runtime_settings", lambda *_args: selected["value"])

    def failures():
        rows, _ = gate._check_runtime_profiles(paths, ("configs/labelled.yaml",))
        return [row.detail.partition(":")[0] for row in rows if row.status == "fail"]

    assert failures() == ["references_transfer_reader_off"]
    selected["value"] = judge
    assert failures() == []


@pytest.mark.parametrize("family", FAMILIES)
def test_the_record_gate_loader_refuses_the_same_profile_before_any_job(family, monkeypatch):
    from image_correction.config import load_runtime_settings
    from scripts.r3_e2e import preflight_check as pf
    from scripts.r3_e2e.tool_config import ToolError

    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    off = replace(resolved, settings=_automatic(resolved.settings, family))
    selected = {"value": off}
    monkeypatch.setattr(pf, "load_runtime_settings", lambda *_args: selected["value"])
    with pytest.raises(ToolError, match="references_transfer_reader_off"):
        pf.load_profile(ROOT, "configs/dev.yaml")
    selected["value"] = replace(off, settings=_consumer_reader(off.settings, "judge"))
    view, _ = pf.load_profile(ROOT, "configs/dev.yaml")
    assert view.transfer_reader_mode == "judge"


def test_a_planner_profile_must_declare_its_language_fields():
    from image_correction.config import RequirementPlannerSettings

    # Why the profile loaders dereference `language_fields` without a None check: the field is
    # required, so a planner block without it is refused at validation, never an AttributeError.
    assert RequirementPlannerSettings.model_fields["language_fields"].is_required()


@pytest.mark.parametrize("failure", [ValueError, TypeError, KeyError])
def test_a_malformed_window_row_is_the_named_unreadable_error(failure, tmp_path, monkeypatch):
    from image_correction.claude_call_ledger import (
        ClaudeCallLedger,
        StoreTransferWindowError,
        require_store_transfer_window,
    )
    from image_correction.config import RuntimeSettings
    from image_correction.paths import ProjectPaths
    from tests.unit.test_store_transfer_config import vast_knowledge_payload

    payload = vast_knowledge_payload()
    payload["claude"]["ledger"].update(
        path="runs/labelled-malformed.sqlite3", reader_window="labelled-malformed"
    )
    paths = ProjectPaths(tmp_path)
    ledger = RuntimeSettings.model_validate(payload).claude.ledger
    ClaudeCallLedger(paths, ledger)  # creates the real ledger file
    require_store_transfer_window(paths, ledger, attempts=1)

    def malformed(_connection):
        raise failure("labelled malformed stored row")

    # Labelled double for the row parser: any parse error is the named window error.
    monkeypatch.setattr(ClaudeCallLedger, "_check_rows", staticmethod(malformed))
    with pytest.raises(StoreTransferWindowError) as refused:
        require_store_transfer_window(paths, ledger, attempts=1)
    assert refused.value.code == "store_transfer_window_unreadable"


def test_the_committed_zero_credit_refuses_a_reader_call_and_names_the_window_figure():
    """Finding F: the knowledge overlay's 0.0 monthly credit refuses every priced call.

    The USD guard (`evaluate_usd`, the function `reserve` calls) is real; the call bound is a
    labelled double built from the profile's own price table and output limit. The overlay value
    is the user's to set, so this test only measures; it does not change the profile."""
    from datetime import datetime
    from fractions import Fraction
    from zoneinfo import ZoneInfo

    from image_correction.claude_usd_budget import (
        ClaudeUsdCall,
        UsdSpend,
        evaluate_usd,
        price_for,
        worst_case_cost,
    )
    from image_correction.config import RuntimeSettings
    from tests.unit.test_store_transfer_config import vast_knowledge_payload

    claude = RuntimeSettings.model_validate(vast_knowledge_payload()).claude
    usd = claude.escalation.budget.usd
    assert usd.monthly_credit_usd["2026-11"] == 0.0
    zone = ZoneInfo(usd.time_zone)
    now = datetime(2026, 11, 22, 12, tzinfo=zone).timestamp()
    call = ClaudeUsdCall(
        claude.model_id, 1, claude.max_output_tokens, False, claude.attempts_per_call
    )
    worst = worst_case_cost(price_for(usd, claude.model_id), call)
    assert worst > 0
    assert evaluate_usd(usd, zone, now, [], worst).refusal == "usd_hard_cap"
    # The grant: 5000 reserved calls at the output-limit bound (input bounded at one token here),
    # with pacing off so only the hard cap is measured.
    window = claude.ledger.role_limits.reader
    needed = worst * window
    funded = usd.model_copy(
        update={"monthly_credit_usd": {"2026-11": float(needed)}, "pacing": "off"}
    )
    spent = [UsdSpend(now, worst)] * (window - 1)
    assert evaluate_usd(funded, zone, now, spent, worst).refusal is None
    assert (
        evaluate_usd(funded, zone, now, [*spent, UsdSpend(now, Fraction(1, 10**6))], worst).refusal
        == "usd_hard_cap"
    )
    # Measured with the profile's own table: about 0.008192 per call, 40.96 for the window.
    assert 40.0 < float(needed) < 41.0


@pytest.mark.asyncio
async def test_service_build_without_a_reader_is_refused_with_its_named_code(
    project_root, project_tmp
):
    from image_correction.knowledge_api import KnowledgeApiError

    runtime = _production_runtime(project_root, project_tmp, max_read_records=64)
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        with pytest.raises(KnowledgeApiError) as refused:
            await service.start_index_build(actor_id="curator-1", idempotency_key="reader-off")
        assert refused.value.code == "store_transfer_reader_off_or_missing"
    finally:
        await service.close()
