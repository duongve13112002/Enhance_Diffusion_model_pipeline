"""WP8 contract tests: strict profile, frozen matrix, call sheet, ledger and records."""

from __future__ import annotations

import copy
import hashlib
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from image_correction.evaluation_cases import EvaluationSuite, load_evaluation_suite
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    NO_VERIFICATION_REPLAY_SEAM,
    QWEN_MAIN_ONLY_REASON,
    REFERENCE_EVIDENCE_STALE,
    REFERENCES_NOT_QUALIFIED,
    REFERENCES_UNSUPPORTED,
    STALE_QWEN_REASON,
    THINKING_STAGE_NOT_MEASURED,
    C2Disposition,
    CallSheet,
    Debit,
    Disposition,
    EditorFamily,
    GenerationLedger,
    GenerationPhase,
    Lane,
    Outcome,
    PlacementPhase,
    ReferenceVariant,
    ReleaseEvidence,
    RowKey,
    RowRecord,
    ScoreRecord,
    Stratum,
    ThinkingArm,
    WatchdogEvidence,
    WP8ContractError,
    WP8Settings,
    build_call_sheet,
    canonical_json,
    expand_linked_strata,
    expand_main_matrix,
    load_strict_json,
    load_strict_yaml,
    matrix_sha256,
    outcome_for_state,
    parse_wp8_rubric,
    parse_wp8_settings,
    require_unique_slots,
    validate_suite_selection,
)

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "configs/evaluation/wp8.example.yaml"
RUBRIC = ROOT / "configs/evaluation/wp8-rubric.yaml"
RUNNABLE = {EditorFamily.FLUX2_KLEIN: True}


class _NoAliasDumper(yaml.SafeDumper):  # type: ignore[misc]  # PyYAML is untyped
    def ignore_aliases(self, data: Any) -> bool:
        return True


def raw_example() -> dict[str, Any]:
    loaded = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def encode(raw: dict[str, Any]) -> bytes:
    return cast(
        str, yaml.dump(raw, Dumper=_NoAliasDumper, sort_keys=False, allow_unicode=True)
    ).encode()


def settings_with(mutate: Callable[[dict[str, Any]], None] | None = None) -> WP8Settings:
    raw = raw_example()
    if mutate is not None:
        mutate(raw)
    return parse_wp8_settings(encode(raw))


def _block_c2(raw: dict[str, Any]) -> None:
    raw["c2"] = {
        "disposition": "blocked",
        "accepted_revision": None,
        "initial_placement_policy": "review_required",
    }


def test_phase_caps_have_no_source_ceiling_and_refuse_negative_or_non_integer_values() -> None:
    """R3-CONFIG-CLEANUP A4 (decision 315): the former 1000 per-phase ceiling is gone."""

    wide = settings_with(_set("budget.phase_caps.sdxl.initial", 5_000))
    assert wide.budget.phase_caps[EditorFamily.SDXL][GenerationPhase.INITIAL] == 5_000
    for bad in (-1, True, 1.5, "3"):
        with pytest.raises(ValueError):
            settings_with(_set("budget.phase_caps.sdxl.initial", bad))


def test_tool_thresholds_are_profile_values() -> None:
    settings = settings_with(
        lambda raw: (
            _set("thinking.max_regressions", 2)(raw),
            _set("dilation.baseline_mask_dilation_px", 3)(raw),
            _set("dilation.inner_feather_px", 1)(raw),
            # Decision 315: 2.5 was above the former source ceiling of 2.0.
            _set("thinking.max_time_ratio", 2.5)(raw),
        )
    )
    assert settings.thinking.max_time_ratio == 2.5
    assert settings.thinking.max_regressions == 2
    assert settings.dilation.baseline_mask_dilation_px == 3
    assert settings.dilation.inner_feather_px == 1


@pytest.fixture(scope="module")
def suite() -> EvaluationSuite:
    return load_evaluation_suite(ROOT)


def test_example_profile_binds_the_tracked_fixture_rubric_and_supplement() -> None:
    settings = parse_wp8_settings(EXAMPLE.read_bytes())
    rubric = parse_wp8_rubric(RUBRIC.read_bytes(), limits=settings.limits)
    assert settings.qwen_mode.value == "defer_stale"
    assert settings.authority.qwen_selection_decision == "125"
    assert settings.c2.disposition is C2Disposition.ACCEPTED
    assert settings.c2.accepted_revision == "PLACEMENT_REFINE_V09"
    assert settings.c2.initial_placement_policy == "review_required"
    assert settings.resources.local_http_timeout_seconds == 5.0
    assert settings.scoring.rubric_sha256 == hashlib.sha256(RUBRIC.read_bytes()).hexdigest()
    for path, digest in (
        (settings.suite.suite_path, settings.suite.suite_sha256),
        (settings.suite.supplement_path, settings.suite.supplement_sha256),
    ):
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
    assert rubric.semantic_threshold == 3
    assert [item.family for item in settings.active_routes] == [
        EditorFamily.SDXL,
        EditorFamily.FLUX2_KLEIN,
    ]


def test_main_matrix_has_32_active_and_16_stale_qwen_placeholders(suite: EvaluationSuite) -> None:
    settings = settings_with()
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE)
    assert len(slots) == 48
    qwen = [item for item in slots if item.family is EditorFamily.QWEN_IMAGE_2_1]
    assert len(qwen) == 16 and len(slots) - len(qwen) == 32
    for item in qwen:
        assert (item.disposition, item.reason_code) == (Disposition.NOT_RUN, STALE_QWEN_REASON)
        assert item.generation_phase is None and item.seed is None
    qwen_w = [item for item in qwen if item.key.reference_variant is ReferenceVariant.WITH]
    assert {item.capability_annotation for item in qwen_w} == {REFERENCES_NOT_QUALIFIED}
    by_slug = {item.key.slug: item for item in slots}
    sdxl_c01_w = by_slug["main--C01--W--sdxl-images-edit--off--initial--0px"]
    assert sdxl_c01_w.disposition is Disposition.UNSUPPORTED
    assert sdxl_c01_w.reason_code == REFERENCES_UNSUPPORTED
    for route in ("sdxl-images-edit", "flux2-klein-images-edit"):
        c13_w = by_slug[f"main--C13--W--{route}--off--initial--0px"]
        assert c13_w.disposition is Disposition.REVIEW
        assert c13_w.reason_code == "reference_applicability_wrong_version"
        assert c13_w.applicability_annotation == "wrong_version"
        assert c13_w.generation_phase is None
    flux_c01_w = by_slug["main--C01--W--flux2-klein-images-edit--off--initial--0px"]
    assert flux_c01_w.disposition is Disposition.EDIT
    assert flux_c01_w.generation_phase is GenerationPhase.INITIAL
    c08 = by_slug["main--C08--N--sdxl-images-edit--off--initial--0px"]
    assert c08.disposition is Disposition.NO_OP and c08.lane is Lane.REVIEWED_PLAN
    for case_id in ("C02", "C05"):
        placement = by_slug[f"main--{case_id}--N--flux2-klein-images-edit--off--initial--0px"]
        assert placement.disposition is Disposition.REVIEW and placement.lane is Lane.REVIEW
    # Fixture C03 names Gemini; WP8 keeps it a cloud-off local edit candidate.
    assert by_slug["main--C03--N--sdxl-images-edit--off--initial--0px"].disposition is (
        Disposition.EDIT
    )
    assert Counter(item.disposition for item in slots) == {
        Disposition.NOT_RUN: 16,
        Disposition.EDIT: 15,
        Disposition.REVIEW: 14,
        Disposition.NO_OP: 2,
        Disposition.UNSUPPORTED: 1,
    }


def test_flux_reference_row_is_stale_without_a_runnable_reference_profile(
    suite: EvaluationSuite,
) -> None:
    settings = settings_with(_block_c2)
    slots = expand_main_matrix(settings, suite, reference_runnable={})
    flux_w = next(
        item
        for item in slots
        if item.key.case_id == "C01"
        and item.key.reference_variant is ReferenceVariant.WITH
        and item.family is EditorFamily.FLUX2_KLEIN
    )
    assert (flux_w.disposition, flux_w.reason_code) == (
        Disposition.NOT_RUN,
        REFERENCE_EVIDENCE_STALE,
    )
    strata = expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable={}
    )
    sheet = build_call_sheet(settings, slots + strata)
    assert sheet.reservations[EditorFamily.FLUX2_KLEIN][GenerationPhase.INITIAL] == 7
    assert sheet.reservations[EditorFamily.FLUX2_KLEIN][GenerationPhase.CANCEL_PROBE] == 1
    assert sheet.total == 42


def test_linked_strata_and_blocked_call_sheet(suite: EvaluationSuite) -> None:
    settings = settings_with(_block_c2)
    main = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE)
    strata = expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    assert len(strata) == 82
    counts = Counter(item.key.experiment_stratum for item in strata)
    assert counts == {
        Stratum.DIAGNOSTIC: 15,
        Stratum.THINKING: 57,
        Stratum.PLACEMENT: 6,
        Stratum.CANCEL_PROBE: 4,
    }
    thinking = [item for item in strata if item.key.experiment_stratum is Stratum.THINKING]
    verification = [i for i in thinking if i.key.thinking_arm is ThinkingArm.VERIFICATION_ON]
    assert {(i.disposition, i.reason_code) for i in verification} == {
        (Disposition.NOT_RUN, NO_VERIFICATION_REPLAY_SEAM)
    }
    assert {i.disposition for i in thinking if i not in verification} == {Disposition.PLANNING}
    assert all(i.family is None and i.generation_phase is None for i in thinking)
    placement = [i for i in strata if i.key.experiment_stratum is Stratum.PLACEMENT]
    assert {i.reason_code for i in placement} == {C2_BLOCKED_REASON, STALE_QWEN_REASON}
    assert all(i.generation_phase is None for i in placement)
    probes = [i.key.slug for i in strata if i.key.experiment_stratum is Stratum.CANCEL_PROBE]
    assert "cancel_probe--C01--W--flux2-klein-images-edit--off--initial--0px" in probes
    assert not any("C01--W--sdxl" in item for item in probes)
    require_unique_slots(main + strata, max_rows=settings.limits.max_rows)
    sheet = build_call_sheet(settings, main + strata)
    assert sheet.as_json() == {
        "reservations": {
            "flux2_klein": {
                "cancel_probe": 2,
                "diagnostic": 5,
                "dilation": 8,
                "initial": 8,
                "placement": 0,
            },
            "sdxl": {
                "cancel_probe": 1,
                "diagnostic": 5,
                "dilation": 8,
                "initial": 7,
                "placement": 0,
            },
        },
        "total": 44,
        "max_generation_invocations": 48,
    }


def test_accepted_c2_reserves_continuation_generations(suite: EvaluationSuite) -> None:
    def accept(raw: dict[str, Any]) -> None:
        raw["c2"] = {
            "disposition": "accepted",
            "accepted_revision": "PLACEMENT_REFINE_V09",
            "initial_placement_policy": "review_required",
        }

    settings = settings_with(accept)
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE) + expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    continuation = [
        item
        for item in slots
        if item.key.experiment_stratum is Stratum.PLACEMENT
        and item.family is not None
        and item.family is not EditorFamily.QWEN_IMAGE_2_1
    ]
    assert {item.disposition for item in continuation} == {Disposition.EDIT}
    assert {item.generation_phase for item in continuation} == {GenerationPhase.PLACEMENT}
    assert build_call_sheet(settings, slots).total == 48


def test_unmeasured_thinking_stage_is_explicit_not_run(suite: EvaluationSuite) -> None:
    settings = settings_with(lambda raw: raw["thinking"].update(measured_stages=["planner"]))
    strata = expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    audit = {
        (item.disposition, item.reason_code)
        for item in strata
        if item.key.thinking_arm is ThinkingArm.AUDIT_ON
    }
    assert audit == {(Disposition.NOT_RUN, THINKING_STAGE_NOT_MEASURED)}


def _include_qwen(raw: dict[str, Any]) -> None:
    raw["authority"]["qwen_selection_decision"] = "131"
    raw["qwen_mode"] = "include_after_requalification"
    qwen = raw["routes"][2]
    qwen["runtime_profile"] = "configs/evaluation/wp8-qwen.local.yaml"
    qwen["owned_services"] = [
        {
            "command": "editor-serve",
            "service_id": "qwen-image",
            "readiness_base_url": "http://127.0.0.1:8102",
        },
        {
            "command": "correction-serve",
            "service_id": None,
            "readiness_base_url": "http://127.0.0.1:8300",
        },
    ]
    raw["budget"]["phase_caps"]["qwen_image_2_1"] = {
        "initial": 8,
        "placement": 2,
        "diagnostic": 5,
        "cancel_probe": 1,
        "dilation": 8,
    }
    raw["budget"]["max_generation_invocations"] = 80


def test_dormant_include_mode_expands_qwen_through_configuration_only(
    suite: EvaluationSuite,
) -> None:
    settings = settings_with(_include_qwen)
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE)
    qwen = {item.key.slug: item for item in slots if item.family is EditorFamily.QWEN_IMAGE_2_1}
    assert qwen["main--C03--N--qwen-image-images-edit--off--initial--0px"].disposition is (
        Disposition.EDIT
    )
    c01_w = qwen["main--C01--W--qwen-image-images-edit--off--initial--0px"]
    assert (c01_w.disposition, c01_w.reason_code) == (
        Disposition.UNSUPPORTED,
        REFERENCES_NOT_QUALIFIED,
    )
    assert STALE_QWEN_REASON not in {item.reason_code for item in slots}
    # Decision 131: the Qwen route runs only the main cases; every other stratum is a
    # decided zero-call not_run and the sheet reserves no Qwen dilation.
    strata = expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    linked = [item for item in strata if item.family is EditorFamily.QWEN_IMAGE_2_1]
    assert linked and {(item.disposition, item.reason_code) for item in linked} == {
        (Disposition.NOT_RUN, QWEN_MAIN_ONLY_REASON)
    }
    sheet = build_call_sheet(settings, slots + strata)
    assert sheet.reservations[EditorFamily.QWEN_IMAGE_2_1] == {
        GenerationPhase.INITIAL: 7,
        GenerationPhase.PLACEMENT: 0,
        GenerationPhase.DIAGNOSTIC: 0,
        GenerationPhase.CANCEL_PROBE: 0,
        GenerationPhase.DILATION: 0,
    }
    assert sheet.total == 55
    assert [item.family for item in settings.base_routes] == [
        EditorFamily.SDXL,
        EditorFamily.FLUX2_KLEIN,
    ]
    assert settings.qwen_included


def test_include_mode_needs_decision_131_and_a_base_route() -> None:
    def include_125(raw: dict[str, Any]) -> None:
        _include_qwen(raw)
        raw["authority"]["qwen_selection_decision"] = "125"

    with pytest.raises(WP8ContractError, match="settings are invalid") as refused:
        settings_with(include_125)
    assert "decision 131" in str(refused.value.__cause__)

    def qwen_only(raw: dict[str, Any]) -> None:
        _include_qwen(raw)
        raw["routes"] = [raw["routes"][2]]
        raw["budget"]["phase_caps"] = {
            "qwen_image_2_1": raw["budget"]["phase_caps"]["qwen_image_2_1"]
        }

    with pytest.raises(WP8ContractError, match="settings are invalid") as refused:
        settings_with(qwen_only)
    assert "SDXL or FLUX" in str(refused.value.__cause__)


def test_local_http_timeout_is_consumed_and_bounded() -> None:
    settings = settings_with(_set("resources.local_http_timeout_seconds", 2.5))
    assert settings.resources.local_http_timeout_seconds == 2.5
    # No source ceiling: a value above the former 60 s limit is a valid deployment choice.
    wide = settings_with(_set("resources.local_http_timeout_seconds", 60.5))
    assert wide.resources.local_http_timeout_seconds == 60.5
    for refused in (0.0, float("nan"), float("inf")):
        with pytest.raises(WP8ContractError, match="settings are invalid"):
            settings_with(_set("resources.local_http_timeout_seconds", refused))


@pytest.mark.parametrize("value", [1, 3, 10**9])
def test_residency_cap_is_a_consumed_profile_value_without_a_ceiling(value: int) -> None:
    """Decision 636: the example's 1 and non-default caps parse; no source ceiling."""

    assert raw_example()["resources"]["max_resident_heavy_models"] == 1
    settings = settings_with(_set("resources.max_resident_heavy_models", value))
    assert settings.resources.max_resident_heavy_models == value


@pytest.mark.parametrize("value", [0, -1, True, 1.0, "1", None])
def test_residency_cap_refuses_a_missing_or_invalid_value(value: object) -> None:
    with pytest.raises(WP8ContractError, match="settings are invalid"):
        settings_with(_set("resources.max_resident_heavy_models", value))
    with pytest.raises(WP8ContractError, match="settings are invalid"):
        settings_with(_drop("resources.max_resident_heavy_models"))


def test_quality_generations_per_row_stays_an_obsolete_refusal() -> None:
    with pytest.raises(WP8ContractError, match="quality_generations_per_row"):
        settings_with(_set("generation.quality_generations_per_row", 1))


def test_non_default_dilation_and_budget_overrides_change_the_sheet(suite: EvaluationSuite) -> None:
    def tighter(raw: dict[str, Any]) -> None:
        _block_c2(raw)
        raw["dilation"]["max_case_variants_per_editor"] = 2
        raw["dilation"]["probe_widths"] = [3]
        raw["budget"]["max_generation_invocations"] = 32

    settings = settings_with(tighter)
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE) + expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    sheet = build_call_sheet(settings, slots)
    assert sheet.reservations[EditorFamily.SDXL][GenerationPhase.DILATION] == 2
    assert sheet.total == 32


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda raw: raw["budget"]["phase_caps"]["sdxl"].update(initial=6), "sdxl initial cap"),
        (
            lambda raw: raw["budget"]["phase_caps"]["flux2_klein"].update(cancel_probe=1),
            "flux2_klein cancel_probe cap",
        ),
        (lambda raw: raw["budget"].update(max_generation_invocations=43), "max_generation"),
    ],
    ids=["sdxl-initial-cap", "flux-cancel-cap", "total-one-under"],
)
def test_caps_that_cannot_admit_the_frozen_sheet_refuse(
    suite: EvaluationSuite, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    settings = settings_with(mutate)
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE) + expand_linked_strata(
        settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
    )
    with pytest.raises(WP8ContractError, match=message):
        build_call_sheet(settings, slots)


@pytest.mark.parametrize(
    "payload",
    [
        b"a: 1\na: 2\n",
        b"a: &x [1]\nb: *x\n",
        b"a: &x 1\n",
        b"",
        b"\xff\xfe",
        b"a: " + b"x" * 262_144,
    ],
    ids=["duplicate", "alias", "anchor", "empty", "not-utf8", "oversize"],
)
def test_strict_yaml_refuses_malformed_input(payload: bytes) -> None:
    with pytest.raises(WP8ContractError):
        load_strict_yaml(payload, max_bytes=262_144)


def _include_under_125(raw: dict[str, Any]) -> None:
    _include_qwen(raw)
    _set("authority.qwen_selection_decision", "125")(raw)


def _set(path: str, value: Any) -> Callable[[dict[str, Any]], None]:
    def mutate(raw: dict[str, Any]) -> None:
        *parents, leaf = path.split(".")
        node: Any = raw
        for part in parents:
            node = node[int(part)] if isinstance(node, list) else node[part]
        if isinstance(node, list):
            node[int(leaf)] = value
        else:
            node[leaf] = value

    return mutate


def _drop(path: str) -> Callable[[dict[str, Any]], None]:
    def mutate(raw: dict[str, Any]) -> None:
        *parents, leaf = path.split(".")
        node: Any = raw
        for part in parents:
            node = node[part]
        del node[leaf]

    return mutate


INVALID_PROFILES: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("missing-cooldown", _drop("resources.cooldown_seconds")),
    ("extra-key", _set("resources.unknown_knob", 1)),
    ("bool-for-float", _set("resources.cooldown_seconds", True)),
    ("string-for-int", _set("resources.minimum_free_host_ram_bytes", "17500000000")),
    ("generation-timeout-zero", _set("generation.generation_timeout_seconds", 0.0)),
    ("generation-timeout-missing", _drop("generation.generation_timeout_seconds")),
    ("slowdown-inf", _set("generation.step_slowdown_factor", float("inf"))),
    ("slowdown-missing", _drop("generation.step_slowdown_factor")),
    ("slowdown-1.0", _set("generation.step_slowdown_factor", 1.0)),
    ("baseline-policy-unknown", _set("generation.step_baseline_policy", "infer_from_report")),
    ("baseline-policy-missing", _drop("generation.step_baseline_policy")),
    ("feather-negative", _set("dilation.inner_feather_px", -1)),
    ("feather-missing", _drop("dilation.inner_feather_px")),
    ("baseline-dilation-negative", _set("dilation.baseline_mask_dilation_px", -1)),
    ("baseline-dilation-bool", _set("dilation.baseline_mask_dilation_px", True)),
    ("unsorted-widths", _set("dilation.probe_widths", [4, 2])),
    ("retries-negative", _set("generation.images_edit_retries", -1)),
    ("poll-above-wait", _set("resources.resource_poll_interval_seconds", 301.0)),
    ("probe-timeout-nan", _set("resources.resource_probe_timeout_seconds", float("nan"))),
    ("run-root-outside-runs", _set("paths.run_root", "outputs/wp8/{run_id}")),
    ("run-root-no-template", _set("paths.run_root", "runs/r2-editor-comparison/fixed")),
    ("run-root-traversal", _set("paths.run_root", "runs/../{run_id}")),
    ("scratch-outside-tmp", _set("paths.scratch_root", "runs/{run_id}")),
    ("same-output-names", _set("paths.html_name", "manifest.json")),
    ("missing-seed", _drop("generation.case_seeds.C14")),
    ("missing-supplement-seed", _drop("generation.supplement_seeds.tags-mug")),
    ("defect-order-other", _set("dilation.defect_order", "case_variant_asc")),
    ("thinking-ratio-below-1", _set("thinking.max_time_ratio", 0.5)),
    ("thinking-ratio-inf", _set("thinking.max_time_ratio", float("inf"))),
    ("thinking-budget-not-below-output", _set("thinking.thinking_budget_tokens", 8192)),
    ("thinking-regressions-negative", _set("thinking.max_regressions", -1)),
    ("thinking-regressions-missing", _drop("thinking.max_regressions")),
    ("qwen-profile-in-defer", _set("routes.2.runtime_profile", "configs/evaluation/q.local.yaml")),
    ("route-id-mismatch", _set("routes.0.route_id", "flux2-klein-images-edit")),
    ("route-profile-outside-configs", _set("routes.0.runtime_profile", "runs/wp8-sdxl.yaml")),
    ("route-profile-not-yaml", _set("routes.0.runtime_profile", "configs/evaluation/sdxl.json")),
    (
        "unsupported-reference-profile",
        _set("routes.0.reference_profile", "configs/evaluation/wp8-sdxl-reference.local.yaml"),
    ),
    ("inactive-sdxl", lambda raw: raw["routes"][0].update(runtime_profile=None, owned_services=[])),
    ("include-without-qwen-profile", _set("qwen_mode", "include_after_requalification")),
    (
        "remote-readiness",
        _set("routes.0.owned_services.0.readiness_base_url", "http://10.0.0.2:8100"),
    ),
    (
        "readiness-path",
        _set("routes.0.owned_services.0.readiness_base_url", "http://127.0.0.1:8100/v1"),
    ),
    ("editor-serve-no-id", _set("routes.0.owned_services.0.service_id", None)),
    (
        "correction-not-last",
        lambda raw: raw["routes"][0].update(
            owned_services=raw["routes"][0]["owned_services"][::-1]
        ),
    ),
    ("caps-for-inactive-qwen", _set("budget.phase_caps.qwen_image_2_1", {"initial": 1})),
    ("missing-phase-cap", _drop("budget.phase_caps.sdxl.dilation")),
    ("wall-below-active", _set("budget.total_wall_runtime_seconds", 100.0)),
    ("same-scorers", _set("scoring.pm_scorer.scorer_id", "wp8-primary-sol")),
    ("pm-fraction-0", _set("scoring.pm_sample_fraction", 0.0)),
    ("rubric-outside-configs", _set("scoring.rubric_path", "runs/rubric.yaml")),
    ("accepted-without-revision", _set("c2.accepted_revision", None)),
    ("blocked-with-revision", _set("c2.disposition", "blocked")),
    ("unknown-revision", _set("c2.accepted_revision", "PLACEMENT_REFINE_V07")),
    ("approved-initial-placement", _set("c2.initial_placement_policy", "approved_scope")),
    (
        "include-mode-under-125",
        _include_under_125,
    ),
    (
        "defer-mode-qwen-caps",
        _set(
            "budget.phase_caps.qwen_image_2_1",
            {"initial": 0, "placement": 0, "diagnostic": 0, "cancel_probe": 0, "dilation": 0},
        ),
    ),
    ("local-http-timeout-inf", _set("resources.local_http_timeout_seconds", float("inf"))),
    ("duplicate-case", _set("suite.case_ids.1", "C01")),
    ("w-not-included", _set("suite.reference_variant_case_ids", ["C01", "C15"])),
    ("cloud-supplement", _set("suite.supplement_policy.allow_cloud", True)),
    ("supplement-policy-field-omitted", _drop("suite.supplement_policy.preservation_mode")),
    ("authority-batch-other", _set("authority.unattended_batch_decision", "124")),
    ("authority-host-other", _set("authority.kept_host_decision", "125")),
    ("approved-supplement", _set("suite.supplement_policy.placement_approval", "approved_scope")),
    # Decision 943 (promrv F2): the generation adapter's removal marker is never a diagnostic
    # permission; the policy validator accepts it with the global-edit grant, the suite refuses it.
    (
        "attested-removal-supplement",
        lambda raw: raw["suite"]["supplement_policy"].update(
            allow_global_edit=True, attested_global_removal=True
        ),
    ),
    ("wrong-authority", _set("authority.qwen_selection_decision", "46")),
    ("public-delivery", _set("delivery.private_delivery_mode", "public")),
    ("column-label-missing", _drop("delivery.column_labels.qwen_image_2_1")),
    ("column-label-blank", _set("delivery.column_labels.sdxl", "  ")),
    ("column-label-duplicate", _set("delivery.column_labels.sdxl", "FLUX.2 Klein")),
    ("column-label-markup", _set("delivery.column_labels.sdxl", "SDXL\u00e9")),
    ("native-probe-not-included", _set("cancel_probe.native_case_id", "C99")),
    ("reference-probe-not-w", _set("cancel_probe.reference_case_id", "C03")),
]


def test_deadline_and_slowdown_take_values_beyond_the_decision_53_numbers() -> None:
    # The 900 s / 3x of decision 53 are profile numbers, not source ceilings.

    def widen(raw: dict[str, Any]) -> None:
        _set("generation.generation_timeout_seconds", 1_800.0)(raw)
        _set("generation.step_slowdown_factor", 5.0)(raw)

    parsed = settings_with(widen)
    assert parsed.generation.generation_timeout_seconds == 1_800.0
    assert parsed.generation.step_slowdown_factor == 5.0
    evidence = WatchdogEvidence.model_validate(watchdog(step_slowdown_factor=5.0))
    assert evidence.step_slowdown_factor == 5.0


@pytest.mark.parametrize(
    "mutate", [item[1] for item in INVALID_PROFILES], ids=[item[0] for item in INVALID_PROFILES]
)
def test_invalid_profile_values_refuse(mutate: Callable[[dict[str, Any]], None]) -> None:
    with pytest.raises(WP8ContractError, match="settings are invalid"):
        settings_with(mutate)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_set("suite.case_ids", ["C02", "C01"] + [f"C{i:02d}" for i in range(3, 15)]), "order"),
        (_set("suite.reference_variant_case_ids", ["C01"]), "W variants"),
        (_set("suite.reference_variant_case_ids", ["C01", "C08", "C13"]), "W variants"),
        (_set("cancel_probe.native_case_id", "C09"), "native cancel probe"),
        (_set("cancel_probe.reference_case_id", "C13"), "reference cancel probe"),
    ],
    ids=["order", "missing-w", "extra-w", "review-probe", "rejected-reference-probe"],
)
def test_case_selection_must_match_fixture_intent(
    suite: EvaluationSuite, mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    settings = settings_with(mutate)
    with pytest.raises(WP8ContractError, match=message):
        validate_suite_selection(settings, suite)


def test_case_subset_keeps_fixture_order_and_derives_w_variants(suite: EvaluationSuite) -> None:
    def subset(raw: dict[str, Any]) -> None:
        raw["suite"]["case_ids"] = ["C03", "C08", "C13"]
        raw["suite"]["reference_variant_case_ids"] = ["C13"]
        raw["generation"]["case_seeds"] = {"C03": 7, "C08": 8, "C13": 9}
        raw["cancel_probe"]["reference_case_id"] = None

    settings = settings_with(subset)
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE)
    assert len(slots) == 12
    assert {item.seed for item in slots if item.key.case_id == "C03" and item.seed} == {7}


def test_each_configured_seed_reaches_only_its_own_case_rows(suite: EvaluationSuite) -> None:
    # Distinct per-key values prove each seed key is read for its own case and
    # never for another one; uniform overrides cannot detect a swapped lookup.
    example = settings_with()
    case_seeds = {case_id: 1000 + index for index, case_id in enumerate(example.suite.case_ids)}
    supplement_seeds = {
        case_id: 2000 + index for index, case_id in enumerate(example.suite.supplement_case_ids)
    }

    def distinct(raw: dict[str, Any]) -> None:
        raw["generation"]["case_seeds"] = case_seeds
        raw["generation"]["supplement_seeds"] = supplement_seeds

    settings = settings_with(distinct)
    slots = [
        *expand_main_matrix(settings, suite, reference_runnable=RUNNABLE),
        *expand_linked_strata(
            settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
        ),
    ]
    expected = {**case_seeds, **supplement_seeds}
    seeded = [item for item in slots if item.seed is not None]
    assert all(item.seed == expected[item.key.case_id] for item in seeded)
    # Every included case and diagnostic case owns at least one seeded row.
    assert {item.key.case_id for item in seeded} == set(expected)


def test_non_default_native_cancel_probe_case_selects_the_probe_rows(
    suite: EvaluationSuite,
) -> None:
    settings = settings_with(_set("cancel_probe.native_case_id", "C04"))
    validate_suite_selection(settings, suite)
    probes = {
        (item.key.case_id, item.key.reference_variant.value, item.seed)
        for item in expand_linked_strata(
            settings, suite, settings.suite.supplement_case_ids, reference_runnable=RUNNABLE
        )
        # The deferred Qwen route keeps a not-run probe row with no generation phase.
        if item.key.experiment_stratum is Stratum.CANCEL_PROBE
        and item.generation_phase is GenerationPhase.CANCEL_PROBE
    }
    seeds = settings.generation.case_seeds
    assert probes == {("C04", "N", seeds["C04"]), ("C01", "W", seeds["C01"])}


def _sheet(total: int = 3) -> CallSheet:
    return CallSheet(
        reservations={EditorFamily.SDXL: {GenerationPhase.INITIAL: 2, GenerationPhase.DILATION: 1}},
        total=total,
        max_generation_invocations=total,
    )


def test_generation_ledger_is_contiguous_single_debit_and_bounded() -> None:
    ledger = GenerationLedger(_sheet())
    first = ledger.next_debit("row-a", EditorFamily.SDXL, GenerationPhase.INITIAL)
    ledger.record(first)
    with pytest.raises(WP8ContractError, match="never regenerated"):
        ledger.next_debit("row-a", EditorFamily.SDXL, GenerationPhase.INITIAL)
    ledger.record(ledger.next_debit("row-b", EditorFamily.SDXL, GenerationPhase.INITIAL))
    with pytest.raises(WP8ContractError, match="no reservation left"):
        ledger.next_debit("row-c", EditorFamily.SDXL, GenerationPhase.INITIAL)
    with pytest.raises(WP8ContractError, match="no reservation left"):
        ledger.next_debit("row-c", EditorFamily.FLUX2_KLEIN, GenerationPhase.INITIAL)
    assert ledger.remaining(EditorFamily.SDXL, GenerationPhase.DILATION) == 1
    with pytest.raises(WP8ContractError, match="contiguous"):
        ledger.record(Debit(5, "row-d", EditorFamily.SDXL, GenerationPhase.DILATION))
    rebuilt = GenerationLedger(_sheet(), ledger.debits)
    assert rebuilt.used(EditorFamily.SDXL, GenerationPhase.INITIAL) == 2
    with pytest.raises(WP8ContractError, match="contiguous"):
        GenerationLedger(_sheet(), (Debit(2, "x", EditorFamily.SDXL, GenerationPhase.INITIAL),))
    exhausted = GenerationLedger(_sheet(total=1), (first,))
    with pytest.raises(WP8ContractError, match=r"no reservation left|total is exhausted"):
        exhausted.next_debit("row-z", EditorFamily.SDXL, GenerationPhase.DILATION)


@pytest.mark.parametrize(
    ("state", "reason", "expected"),
    [
        ("awaiting_plan_review", None, Outcome.PLAN_READY),
        ("awaiting_candidate_review", None, Outcome.CANDIDATE_PENDING_REVIEW),
        ("needs_review", "planning_review", Outcome.REVIEW),
        ("cancelled", "cancel_requested", Outcome.CANCELLED),
        ("timed_out", "job_deadline_exceeded", Outcome.TIMED_OUT),
        ("completed", "planning_no_op", Outcome.NO_OP),
        ("completed", "candidate_accepted_by_review", Outcome.COMPLETED),
        ("failed", "candidate_route_unsupported", Outcome.UNSUPPORTED),
        ("failed", "candidate_rejected_by_review", Outcome.REJECTED),
        ("failed", "candidate_deadline_exceeded", Outcome.TIMED_OUT),
        ("failed", "some_other_failure", Outcome.FAILED),
        ("failed", None, Outcome.FAILED),
    ],
)
def test_outcome_map_is_fixed(state: str, reason: str | None, expected: Outcome) -> None:
    assert outcome_for_state(state, reason) is expected


@pytest.mark.parametrize(("state", "reason"), [("completed", "mystery"), ("planning", None)])
def test_unmapped_states_never_pass(state: str, reason: str | None) -> None:
    with pytest.raises(WP8ContractError, match="not a mapped"):
        outcome_for_state(state, reason)


KEY = RowKey(
    "sprint4-c01-c14",
    "C03",
    ReferenceVariant.WITHOUT,
    "sdxl-images-edit",
    ThinkingArm.OFF,
    PlacementPhase.INITIAL,
    Stratum.MAIN,
    0,
)


def row(**update: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": "r2-wp8-row-v1",
        "run_id": "run-1",
        "stage": "prepare",
        "previous_receipt_sha256": None,
        "key": KEY.as_json(),
        "family": "sdxl",
        "lane": "A",
        "actual_lane": "none",
        "outcome": "not_run",
        "reason_code": STALE_QWEN_REASON,
        "capability_annotation": None,
        "applicability_annotation": None,
        "generation_calls": 0,
        "job_id": None,
        "parent_job_id": None,
        "authorization_id": None,
        "profile_sha256": None,
        "config_sha256": None,
        "seed": None,
        "fully_autonomous_success": False,
        "operator_assisted": False,
        "timings": {"planning_seconds": None, "candidate_seconds": None, "total_seconds": None},
        "artifacts": [],
        "planning": None,
        "watchdog": None,
        "release": None,
    }
    base.update(update)
    return base


PLAN: dict[str, Any] = {
    "job_state": "awaiting_plan_review",
    "reason_code": None,
    "bundle_sha256": "a" * 64,
    "recommendation": "edit",
    "expectation_status": "scored",
    "missing_expectations": [],
    "mismatched_expectations": [],
    "route_safe": True,
}


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"job_id": "job-1"}, "not_run rows"),
        ({"reason_code": None}, "not_run rows"),
        ({"outcome": "no_op", "reason_code": None, "generation_calls": 1}, "debit no generation"),
        (
            {"outcome": "review", "reason_code": None, "generation_calls": 1},
            "names its durable job",
        ),
        ({"outcome": "completed", "reason_code": None, "generation_calls": 1}, "candidate outcome"),
        (
            {
                "outcome": "completed",
                "reason_code": None,
                "generation_calls": 1,
                "job_id": "job-1",
                "fully_autonomous_success": True,
                "operator_assisted": True,
            },
            "fully autonomous",
        ),
        ({"actual_lane": "reviewed_plan"}, "operator-assisted"),
        ({"outcome": "plan_ready", "reason_code": None, "job_id": "job-1"}, "plan-ready"),
        ({"key": {**KEY.as_json(), "mask_dilation_px": True}}, "dilation"),
    ],
    ids=[
        "not-run-with-job",
        "not-run-without-reason",
        "no-op-with-call",
        "debited-review-without-job",
        "completed-without-job",
        "autonomous-operator",
        "reviewed-without-operator",
        "plan-ready-wrong-stage",
        "bool-dilation",
    ],
)
def test_row_record_consistency_refuses_contradictions(
    update: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        RowRecord.model_validate(row(**update))


def test_row_record_accepts_plan_ready_and_artifacts() -> None:
    record = RowRecord.model_validate(
        row(
            stage="plan",
            outcome="plan_ready",
            reason_code=None,
            job_id="job-1",
            planning=PLAN,
            artifacts=[
                {
                    "kind": "plan_review_bundle",
                    "relative_path": "plan/main/C03.bundle.json",
                    "sha256": "b" * 64,
                    "byte_count": 10,
                    "media_type": "application/json",
                }
            ],
        )
    )
    assert record.row_key == KEY
    with pytest.raises(ValueError, match="relative to the run root"):
        RowRecord.model_validate(
            row(
                stage="plan",
                outcome="plan_ready",
                reason_code=None,
                job_id="job-1",
                planning=PLAN,
                artifacts=[
                    {
                        "kind": "plan_review_bundle",
                        "relative_path": "../escape.json",
                        "sha256": "b" * 64,
                        "byte_count": 10,
                        "media_type": "application/json",
                    }
                ],
            )
        )


def score(**update: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": "r2-wp8-score-v1",
        "run_id": "run-1",
        "row_slug": KEY.slug,
        "image_role": "final",
        "candidate_sha256": "c" * 64,
        "rubric_sha256": "d" * 64,
        "scorer": {
            "scorer_id": "wp8-primary-sol",
            "host": "codex",
            "model_id": "gpt-6.1-sol",
            "role": "primary",
        },
        "review_label": "agent review under user delegation",
        "scored_at": "2026-10-03T10:00:00+00:00",
        "inspection_scale": "canonical_and_final_display",
        "viewed": True,
        "semantic": 3,
        "preservation": 3,
        "naturalness": 3,
        "defect_severity": 1,
        "requirement_verdicts": [
            {"requirement_id": "r1", "verdict": "met", "rationale": "visible"}
        ],
        "preservation_verdicts": [
            {"goal_id": "g1", "verdict": "preserved", "rationale": "unchanged"}
        ],
        "rationale": "ok",
    }
    base.update(update)
    return base


@pytest.mark.parametrize(
    ("section", "key"),
    [
        ("limits", "max_rubric_bytes"),
        ("limits", "max_supplement_bytes"),
        ("limits", "max_source_image_bytes"),
        ("limits", "max_suite_bytes"),
        ("limits", "max_record_bytes"),
        ("limits", "max_plan_bundle_bytes"),
        ("limits", "max_baseline_import_bytes"),
        ("limits", "max_supplement_cases"),
        ("limits", "max_owned_services_per_route"),
        ("limits", "max_dilation_probe_widths"),
        ("limits", "max_column_label_characters"),
        ("limits", "max_rubric_anchor_characters"),
        ("resources", "max_telemetry_bytes"),
        ("resources", "max_operator_output_bytes"),
    ],
)
def test_wp8_input_limits_are_required_positive_integers(section: str, key: str) -> None:
    raw = raw_example()
    for value in (0, "1024"):
        raw[section][key] = value
        with pytest.raises(WP8ContractError, match="settings are invalid"):
            parse_wp8_settings(encode(raw))
    del raw[section][key]
    with pytest.raises(WP8ContractError, match="settings are invalid"):
        parse_wp8_settings(encode(raw))


def test_score_record_acceptance_uses_frozen_thresholds() -> None:
    settings = parse_wp8_settings(EXAMPLE.read_bytes())
    rubric = parse_wp8_rubric(RUBRIC.read_bytes(), limits=settings.limits)
    assert ScoreRecord.model_validate(score()).visually_acceptable(rubric)
    assert not ScoreRecord.model_validate(score(naturalness=2)).visually_acceptable(rubric)
    unverifiable = score(
        requirement_verdicts=[{"requirement_id": "r1", "verdict": "unverifiable", "rationale": "x"}]
    )
    assert not ScoreRecord.model_validate(unverifiable).visually_acceptable(rubric)
    assert not ScoreRecord.model_validate(score(requirement_verdicts=[])).visually_acceptable(
        rubric
    )


@pytest.mark.parametrize(
    "key",
    [
        "max_supplement_cases",
        "max_owned_services_per_route",
        "max_dilation_probe_widths",
        "max_column_label_characters",
    ],
)
def test_wp8_profile_shape_follows_its_limits(key: str) -> None:
    raw = raw_example()
    if key == "max_supplement_cases":
        width = len(raw["suite"]["supplement_case_ids"])
    elif key == "max_owned_services_per_route":
        width = max(len(route["owned_services"]) for route in raw["routes"])
    elif key == "max_dilation_probe_widths":
        raw["dilation"]["probe_widths"] = [1, 2, 3, 4, 5]
        width = len(raw["dilation"]["probe_widths"])
    else:
        labels = raw["delivery"]["column_labels"]
        labels[next(iter(labels))] = "x" * (raw["limits"][key] + 1)
        width = max(map(len, labels.values()))
    assert width > 1
    raw["limits"][key] = width - 1
    with pytest.raises(ValueError, match=key):
        WP8Settings.model_validate(raw)
    raw["limits"][key] = width
    assert getattr(WP8Settings.model_validate(raw).limits, key) == width


def test_wp8_rubric_anchor_width_uses_the_profile_limit() -> None:
    profile = raw_example()
    rubric = yaml.safe_load(RUBRIC.read_bytes())
    width = profile["limits"]["max_rubric_anchor_characters"] + 1
    rubric["semantic"]["anchors"][0] = "x" * width
    data = encode(rubric)
    with pytest.raises(WP8ContractError, match="max_rubric_anchor_characters"):
        parse_wp8_rubric(data, limits=WP8Settings.model_validate(profile).limits)
    profile["limits"]["max_rubric_anchor_characters"] = width
    parsed = parse_wp8_rubric(data, limits=WP8Settings.model_validate(profile).limits)
    assert len(parsed.semantic.anchors[0]) == width


@pytest.mark.parametrize("field", ["semantic", "preservation", "naturalness"])
def test_non_default_rubric_thresholds_apply(field: str) -> None:
    raw = yaml.safe_load(RUBRIC.read_text(encoding="utf-8"))
    settings = parse_wp8_settings(EXAMPLE.read_bytes())

    def rubric_with(threshold: int) -> Any:
        raw[f"{field}_threshold"] = threshold
        return parse_wp8_rubric(
            yaml.safe_dump(raw, sort_keys=False).encode("utf-8"),
            limits=settings.limits,
        )

    lower = ScoreRecord.model_validate(score(**{field: 2}))
    assert not lower.visually_acceptable(rubric_with(3))
    assert lower.visually_acceptable(rubric_with(2))
    assert not ScoreRecord.model_validate(score()).visually_acceptable(rubric_with(4))


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"scored_at": "2026-10-03T10:00:00.000000"}, "timezone"),
        ({"review_label": "human review"}, "agent scores"),
        ({"viewed": False}, "viewed"),
        (
            {
                "requirement_verdicts": [
                    {"requirement_id": "r1", "verdict": "met", "rationale": "a"},
                    {"requirement_id": "r1", "verdict": "met", "rationale": "b"},
                ]
            },
            "unique",
        ),
        ({"semantic": 5}, "semantic"),
    ],
    ids=["naive-time", "label", "unviewed", "duplicate-verdict", "out-of-scale"],
)
def test_score_record_refuses_invalid_receipts(update: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ScoreRecord.model_validate(score(**update))


@pytest.mark.parametrize(
    "payload",
    [
        b'{"a":1,"a":2}',
        b'{"a":NaN}',
        b"[" * 66 + b"]" * 66,
        b"",
        b'{"a":"' + b"x" * 64 + b'"}',
    ],
    ids=["duplicate", "nan", "depth", "empty", "oversize"],
)
def test_strict_json_refuses_ambiguous_input(payload: bytes) -> None:
    with pytest.raises(WP8ContractError):
        load_strict_json(payload, max_bytes=64)


def test_canonical_json_is_sorted_compact_and_finite() -> None:
    assert canonical_json({"b": 1, "a": ["é"]}) == '{"a":["é"],"b":1}'.encode()
    with pytest.raises(ValueError):
        canonical_json({"a": float("nan")})


def test_row_keys_round_trip_and_matrix_hash_binds_order(suite: EvaluationSuite) -> None:
    assert RowKey.from_json(KEY.as_json()) == KEY
    with pytest.raises(WP8ContractError):
        RowKey.from_json({**KEY.as_json(), "case_id": "../x"})
    settings = settings_with()
    slots = expand_main_matrix(settings, suite, reference_runnable=RUNNABLE)
    assert matrix_sha256(slots) != matrix_sha256(tuple(reversed(slots)))
    with pytest.raises(WP8ContractError, match="repeats a row key"):
        require_unique_slots(slots + slots[:1], max_rows=500)
    with pytest.raises(WP8ContractError, match="max_rows"):
        require_unique_slots(slots, max_rows=47)


def test_profile_copy_is_not_mutated_by_parsing() -> None:
    raw = raw_example()
    snapshot = copy.deepcopy(raw)
    parse_wp8_settings(encode(raw))
    assert raw == snapshot


def watchdog(**update: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "generation_deadline_seconds": 900.0,
        "elapsed_seconds": 41.5,
        "triggered": False,
        "trigger_reason": None,
        "baseline_status": "frozen",
        "baseline_sha256": "e" * 64,
        "step_slowdown_factor": 3.0,
        "telemetry_generation": 1,
        "steps_completed": 30,
        "total_steps": 30,
        "first_step_seconds": 2.0,
        "max_step_seconds": 1.2,
        "tail_seconds": 3.0,
        "cancel_acknowledged": None,
        "escalated": False,
    }
    base.update(update)
    return base


def test_watchdog_evidence_accepts_frozen_triggered_and_calibrating_forms() -> None:
    WatchdogEvidence.model_validate(watchdog())
    WatchdogEvidence.model_validate(watchdog(baseline_status="calibrating", baseline_sha256=None))
    WatchdogEvidence.model_validate(
        watchdog(triggered=True, trigger_reason="step_stall", cancel_acknowledged=True)
    )
    WatchdogEvidence.model_validate(
        watchdog(
            triggered=True,
            trigger_reason="generation_deadline",
            cancel_acknowledged=False,
            escalated=True,
        )
    )


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"triggered": True}, "names its trigger"),
        ({"trigger_reason": "step_stall"}, "names its trigger"),
        ({"cancel_acknowledged": True}, "neither cancels"),
        ({"escalated": True}, "neither cancels"),
        (
            {
                "triggered": True,
                "trigger_reason": "tail_stall",
                "cancel_acknowledged": True,
                "escalated": True,
            },
            "escalates only",
        ),
        ({"baseline_sha256": None}, "frozen baseline"),
        ({"baseline_status": "calibrating"}, "frozen baseline"),
        ({"step_slowdown_factor": float("inf")}, "finite"),  # refused by the model config first
        ({"step_slowdown_factor": 1.0}, "finite and above 1"),
        ({"steps_completed": 31}, "exceed"),
        ({"elapsed_seconds": float("nan")}, "finite"),
        ({"max_step_seconds": -1.0}, "finite"),
        ({"trigger_reason": "operator_whim", "triggered": True}, "trigger_reason"),
    ],
    ids=[
        "trigger-without-reason",
        "reason-without-trigger",
        "untriggered-cancel",
        "untriggered-escalation",
        "escalated-after-ack",
        "frozen-without-digest",
        "calibrating-with-digest",
        "factor-infinite",
        "factor-1",
        "steps-over-total",
        "nan-elapsed",
        "negative-step",
        "unknown-trigger",
    ],
)
def test_watchdog_evidence_refuses_contradictions(update: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        WatchdogEvidence.model_validate(watchdog(**update))


def release(**update: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "cancel_requested": True,
        "acknowledged_seconds": 1.5,
        "terminal_state": "cancelled",
        "resources_returned": True,
        "host_available_delta_bytes": -1024,
        "gpu_used_delta_mib": 12,
        "devices": [0],
        "waited_seconds": 2.0,
    }
    base.update(update)
    return base


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"cancel_requested": False}, "only a requested cancel"),
        ({"host_available_delta_bytes": None}, "host delta"),
        ({"devices": []}, "exactly when devices"),
        ({"gpu_used_delta_mib": None}, "exactly when devices"),
        ({"devices": [0, 0]}, "unique"),
        ({"waited_seconds": float("inf")}, "finite"),
        ({"devices": [-1]}, "devices"),
    ],
    ids=[
        "ack-without-cancel",
        "returned-without-host",
        "delta-without-device",
        "device-without-delta",
        "duplicate-device",
        "infinite-wait",
        "negative-device",
    ],
)
def test_release_evidence_refuses_contradictions(update: dict[str, Any], message: str) -> None:
    ReleaseEvidence.model_validate(release())
    ReleaseEvidence.model_validate(
        release(
            devices=[], gpu_used_delta_mib=None, cancel_requested=False, acknowledged_seconds=None
        )
    )
    with pytest.raises(ValueError, match=message):
        ReleaseEvidence.model_validate(release(**update))


def test_release_evidence_takes_any_non_negative_device_index_from_the_local_probe() -> None:
    # The index comes from the local NVIDIA inventory (``InventoryProbe``), not from another
    # service, so the record keeps no index ceiling; the integrity check is the producer's:
    # ``verify_release`` refuses a device set that differs from the probed one.
    for index in (0, 1_023, 1_024, 10**6):
        assert ReleaseEvidence.model_validate(release(devices=[index])).devices == (index,)
    many = list(range(65))
    assert ReleaseEvidence.model_validate(release(devices=many)).devices == tuple(many)
    with pytest.raises(ValueError, match="devices"):
        ReleaseEvidence.model_validate(release(devices=[True]))
