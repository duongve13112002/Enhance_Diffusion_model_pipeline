"""Load-time rules of Gemini as edit planner and edit verifier (decisions 526, 528, 456, 502).

Pre-mortem catalogue rows on the profile side: a granted stage must be used and a used role must be
granted (A01), the stage ledger names exactly the listed stages (the clamp the old ``every stage
limited`` validator hid), one cloud route answers the merged call (A05), the verifier's identity
and deadline are the window's (A06). Every rule has a non-default override row and a refusal row;
nothing here reads a key, opens a socket or calls the SDK.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import ConfigurationError, RuntimeSettings
from image_correction.provider_windows import (
    EDIT_ROLE_PLANNER,
    EDIT_ROLE_VERIFIER,
    edit_cloud_refusal,
    window_grants_edit,
)
from image_correction.verification_contracts import verification_relation, verification_trust
from tests.support.cloud_verifier_stack import relative_unverified
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.vlm_backend_profiles import with_gemini_planner
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_claude_escalation import merged

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/gemini-edit-vlm.example.yaml"
CONCEPTS = ROOT / "configs/overlays/merged-concepts.example.yaml"
MODEL = "gemini-3.1-flash-lite"


def edit_overlay_raw() -> dict[str, Any]:
    """dev + the concepts overlay + the whole Gemini edit overlay, switched on (it ships off)."""

    base = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    base = merged(base, yaml.safe_load(CONCEPTS.read_text(encoding="utf-8")))
    raw = merged(base, yaml.safe_load(OVERLAY.read_text(encoding="utf-8")))
    # The overlay says to keep the models other blocks already list.
    raw["gemini"]["approved_models"] = sorted({*base["gemini"]["approved_models"], MODEL})
    raw["gemini_vlm"]["enabled"] = True
    return raw


def edit_raw(**enabled: Any) -> dict[str, Any]:
    """The overlay's two EDIT stages alone: the one shared form of the edit-window tests.

    The overlay also grants the stage ``sam_concept`` to method B's SAM source counter (G2k); the
    edit-stage rules here are about the two edit stages, so this form drops that stage, its limit
    and the SAM source counter (method B off, as ``relative_unverified``). The whole overlay is
    ``edit_overlay_raw``.
    """

    raw = relative_unverified(edit_overlay_raw())
    window = raw["gemini_vlm"]
    window["stages"] = [stage for stage in window["stages"] if stage != "sam_concept"]
    window["stage_limits"].pop("sam_concept")
    return raw


def with_path(raw: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    raw = copy.deepcopy(raw)
    node = raw
    *parents, leaf = path.split(".")
    for part in parents:
        node = node[part]
    node[leaf] = value
    return raw


def load(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


def refused(raw: dict[str, Any], text: str) -> None:
    with pytest.raises(ValidationError, match=text):
        load(raw)


# --- the example overlay ---


def test_the_example_overlay_ships_off_and_loads_only_when_switched_on() -> None:
    shipped = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))
    assert shipped["gemini_vlm"]["enabled"] is False
    off = edit_overlay_raw()
    off["gemini_vlm"]["enabled"] = False
    # A used role must be granted: the verifier selection is refused while the window is off.
    refused(off, "requires an enabled gemini_vlm whose stages list edit_verifier")
    settings = load(edit_overlay_raw())
    block = settings.gemini_vlm
    assert block is not None and block.enabled
    assert set(block.stages) == {"edit_planner", "edit_verifier", "sam_concept"}
    assert set(block.stage_limits) == set(block.stages)
    assert settings.verification.provider_id == "gemini"
    assert settings.verification.model_id == block.model == MODEL
    # G2k: method B's SAM source counter converts its English concept inside this window.
    sam = settings.count_verification.sam
    assert sam is not None and sam.concept_provider_id == "gemini"
    assert sam.concept_max_calls_per_job == 1


def test_the_overlays_sam_concept_stage_is_granted_exactly_when_the_provider_is_gemini() -> None:
    # Override: a larger per-job limit that the window still holds loads; a limit it cannot hold
    # (the job cap is 5) is refused; the stage without the provider, and the provider without the
    # stage, are refused (a granted stage must be used and a used stage granted).
    raw = edit_overlay_raw()
    raw["count_verification"]["sam"]["concept_max_calls_per_job"] = 5
    assert load(raw).count_verification.sam.concept_max_calls_per_job == 5
    raw["count_verification"]["sam"]["concept_max_calls_per_job"] = 6
    refused(raw, "cannot hold the per-job limit")
    raw["count_verification"]["sam"]["concept_max_calls_per_job"] = None
    refused(raw, "cannot hold the per-job limit")
    local = with_path(edit_overlay_raw(), "count_verification.sam.concept_provider_id", "local")
    refused(local, "sam_concept exactly when|local sam concept provider")
    no_stage = edit_overlay_raw()
    no_stage["gemini_vlm"]["stages"] = ["edit_planner", "edit_verifier"]
    no_stage["gemini_vlm"]["stage_limits"].pop("sam_concept")
    refused(no_stage, "sam concept provider")


def test_the_committed_profiles_declare_no_gemini_window() -> None:
    for name in ("dev", "linux-h200"):
        raw = yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
        assert "gemini_vlm" not in raw
        assert raw["verification"]["provider_id"] != "gemini"


def test_the_window_grants_both_edit_roles_to_the_gate_and_nothing_else() -> None:
    settings = load(edit_raw())
    assert window_grants_edit(settings, "gemini", EDIT_ROLE_PLANNER) is True
    assert window_grants_edit(settings, "gemini", EDIT_ROLE_VERIFIER) is True
    assert window_grants_edit(settings, "claude", EDIT_ROLE_PLANNER) is False
    assert window_grants_edit(settings, "claude", EDIT_ROLE_VERIFIER) is False
    # The profile's own Gemini editor stays a legacy unmetered surface; the gate names it.
    assert edit_cloud_refusal(settings) is not None


# --- overrides: each value is a profile value ---


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("gemini_vlm.stage_limits", {"edit_planner": 7, "edit_verifier": 9}),
        ("gemini_vlm.max_calls_per_job", 9),
        ("gemini_vlm.max_calls_per_job", 4),
        ("gemini_vlm.edit_planner", {"repair_attempts": 1}),
        ("gemini_vlm.window.max_window_calls", 12),
        ("gemini_vlm.timeout_seconds", 30.0),
        ("gemini_vlm.images.max_images_per_call", 2),
        ("verification.independence_scope", "model"),
        ("verification.independence_scope", "provider"),
        ("verification.timeout_seconds", 90.0),
        ("verification.attesting_providers", ["gemini"]),
        ("verification.attesting_providers", ["local", "gemini"]),
    ],
)
def test_a_non_default_value_is_taken_from_the_profile(path: str, value: Any) -> None:
    raw = with_path(edit_raw(), path, value)
    if path == "gemini_vlm.images.max_images_per_call":
        # The backend may not declare more images than the window sends per call (P3-3).
        raw["vlm_backends"]["gemini_vlm"]["capabilities"]["max_images"] = value
    settings = load(raw)
    node: Any = settings
    for part in path.split("."):
        node = getattr(node, part)
    assert (
        list(node) == list(value)
        if isinstance(value, list)
        else node == value or (isinstance(value, dict) and dict(node) == value)
    )


def test_the_trust_rule_follows_the_profile_for_a_same_model_gemini_pair() -> None:
    # Decision 528: planner and verifier are the same Gemini model; the label is "same model" and
    # only the profile's independence scope decides whether such a report is trusted.
    assert verification_relation("gemini", MODEL, "gemini", MODEL) == "same_model"
    assert verification_trust("same_model", "trust_all") is True
    assert verification_trust("same_model", "model") is False
    assert verification_trust("same_model", "provider") is False
    assert verification_trust("same_provider_different_model", "provider") is False
    assert verification_trust("different_provider", "provider") is True


# --- refusals ---


def test_a_listed_verifier_stage_needs_the_gemini_verifier_and_the_other_way_round() -> None:
    raw = with_path(edit_raw(), "gemini_vlm.stages", ["edit_planner"])
    raw["gemini_vlm"]["stage_limits"] = {"edit_planner": 100}
    refused(raw, "edit_verifier exactly when verification.provider_id is gemini")
    local = copy.deepcopy(edit_raw())
    local["verification"].update(
        provider_id="local", model_id="qwen35-2b", attesting_providers=["local"]
    )
    refused(local, "edit_verifier exactly when verification.provider_id is gemini")


def test_the_stage_ledger_names_exactly_the_listed_stages() -> None:
    missing = with_path(edit_raw(), "gemini_vlm.stage_limits", {"edit_planner": 100})
    refused(missing, "exactly the listed stages")
    extra = with_path(
        edit_raw(),
        "gemini_vlm.stage_limits",
        {"edit_planner": 100, "edit_verifier": 100, "concept_select": 100},
    )
    refused(extra, "exactly the listed stages")
    unknown = with_path(
        edit_raw(),
        "gemini_vlm.stage_limits",
        {"edit_planner": 100, "edit_verifier": 100, "edit_verify": 100},
    )
    refused(unknown, "exactly the listed stages|stage")


def test_a_stage_limit_above_the_day_cap_is_refused() -> None:
    raw = with_path(
        edit_raw(), "gemini_vlm.stage_limits", {"edit_planner": 100, "edit_verifier": 500}
    )
    raw["gemini_vlm"]["max_calls_per_day"] = 200
    refused(raw, "stage")


@pytest.mark.parametrize("stage", ["edit_planner", "edit_verify", "EDIT_PLANNER", "edit_planner "])
def test_an_unknown_or_misspelled_stage_is_refused(stage: str) -> None:
    if stage == "edit_planner":
        load(edit_raw())
        return
    raw = with_path(edit_raw(), "gemini_vlm.stages", [stage, "edit_verifier"])
    raw["gemini_vlm"]["stage_limits"] = {stage: 100, "edit_verifier": 100}
    with pytest.raises(ValidationError):
        load(raw)


def test_the_verifier_identity_and_deadline_are_the_windows() -> None:
    refused(
        with_path(edit_raw(), "verification.model_id", "gemini-3.1-flash"),
        "verification.model_id must equal gemini_vlm.model",
    )
    refused(
        with_path(edit_raw(), "verification.timeout_seconds", 59.0),
        "verification.timeout_seconds cannot be below gemini_vlm.timeout_seconds",
    )


def test_a_gemini_verifier_covers_edits_only_so_an_enabled_generation_pipeline_is_refused() -> None:
    allowed = edit_raw()
    assert allowed["generation_pipeline"]["enabled"] is False
    assert load(allowed).generation_pipeline is not None
    pipeline_on = with_path(edit_raw(), "generation_pipeline.enabled", True)
    # A generator in qualification mode is enabled, so only the verifier rule can refuse.
    pipeline_on["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
        "qualification"
    )
    # At load the window rule for the edit stages answers first (same invariant, older message).
    refused(pipeline_on, "edit stages need a correction profile and exclude an enabled")


def test_the_gemini_verifier_rule_itself_refuses_an_enabled_generation_pipeline() -> None:
    # The verifier rule is a second line behind the window rule at load, so it is called directly
    # on a loaded profile whose pipeline is switched on afterwards (no re-validation).
    settings = load(edit_raw())
    pipeline = settings.generation_pipeline
    assert pipeline is not None and not pipeline.enabled
    settings._validate_gemini_verifier(settings.verification)  # the allowed counterpart
    on = settings.model_copy(
        update={"generation_pipeline": pipeline.model_copy(update={"enabled": True})}
    )
    with pytest.raises(ValueError, match="no enabled generation_pipeline"):
        on._validate_gemini_verifier(on.verification)


def test_the_cloud_policy_and_images_are_required() -> None:
    refused(with_path(edit_raw(), "policy.allow_cloud", False), "allow_cloud")
    no_images = edit_raw()
    no_images["gemini_vlm"].update(send_images=False, images=None)
    refused(no_images, "edit stages carry images")


def test_the_planner_stage_excludes_a_local_call_and_every_other_cloud_route() -> None:
    off = with_path(edit_raw(), "merged_vlm.mode", "off")
    refused(off, "edit_planner requires merged_vlm.mode on")
    refused(
        with_path(
            with_path(edit_raw(), "merged_vlm.local_attempts", 1),
            "merged_vlm.local_timeout_seconds",
            30.0,
        ),
        "makes no local VLM call",
    )
    refused(
        with_path(edit_raw(), "merged_vlm.candidate_check", "equivalence"),
        "makes no local VLM call|candidate_check",
    )
    # Decision 1011: a Gemini planner backend beside the Gemini edit planner stage is refused.
    other_cloud = with_gemini_planner(edit_raw())
    refused(other_cloud, "needs the enabled requirement planner without|gemini")


def test_a_claude_merged_route_beside_the_gemini_planner_stage_is_refused() -> None:
    from tests.unit.test_claude_arm_config import overlaid

    claude = overlaid("dev")
    raw = edit_raw()
    raw["claude"] = copy.deepcopy(claude["claude"])
    with pytest.raises(ValidationError, match=r"excludes the Claude merged_vlm routes|Claude"):
        load(raw)


def test_the_gemini_merged_grant_cannot_be_bound_to_the_local_backend() -> None:
    raw = edit_raw()
    raw["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    refused(raw, "vlm_backend_binding_mismatch: role merged_vlm")


def test_a_planner_stage_off_keeps_the_verifier_only_profile_loadable() -> None:
    # The verifier stage alone is a valid window (the planner can stay local): no merged rules.
    raw = with_path(edit_raw(), "gemini_vlm.stages", ["edit_verifier"])
    raw["gemini_vlm"]["stage_limits"] = {"edit_verifier": 100}
    raw["gemini_vlm"].pop("edit_planner")
    raw["merged_vlm"].update(local_attempts=1, local_timeout_seconds=30.0)
    # Without the planner stage the merged call runs on the local backend again.
    raw["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    settings = load(raw)
    assert window_grants_edit(settings, "gemini", EDIT_ROLE_VERIFIER) is True
    assert window_grants_edit(settings, "gemini", EDIT_ROLE_PLANNER) is False


def test_an_attesting_list_never_names_the_window_id() -> None:
    refused(
        with_path(edit_raw(), "verification.attesting_providers", ["local", "gemini_vlm"]),
        "attesting_providers",
    )


# --- the repair count is a profile value (decision 526) ---


def test_the_edit_planner_block_is_declared_exactly_when_the_stage_is_listed() -> None:
    absent = edit_raw()
    del absent["gemini_vlm"]["edit_planner"]
    refused(absent, "edit_planner is declared exactly when the stage edit_planner is listed")
    verifier_only = with_path(edit_raw(), "gemini_vlm.stages", ["edit_verifier"])
    verifier_only["gemini_vlm"]["stage_limits"] = {"edit_verifier": 100}
    refused(verifier_only, "edit_planner is declared exactly when the stage edit_planner is listed")
    verifier_only["gemini_vlm"].pop("edit_planner")
    verifier_only["merged_vlm"].update(local_attempts=1, local_timeout_seconds=30.0)
    verifier_only["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    load(verifier_only)


@pytest.mark.parametrize("value", [-1, 2, 5, True, "1", 1.0, None])
def test_a_repair_count_other_than_zero_or_one_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError):
        load(with_path(edit_raw(), "gemini_vlm.edit_planner", {"repair_attempts": value}))


def test_the_edit_planner_block_refuses_a_missing_or_unknown_key() -> None:
    with pytest.raises(ValidationError):
        load(with_path(edit_raw(), "gemini_vlm.edit_planner", {}))
    with pytest.raises(ValidationError):
        load(with_path(edit_raw(), "gemini_vlm.edit_planner", {"repair_attempts": 0, "extra": 1}))


def test_the_job_cap_must_hold_the_planning_call_its_repair_and_the_verification() -> None:
    structured = with_path(edit_raw(), "merged_vlm.candidate_check", "structured_only")
    repaired = with_path(structured, "gemini_vlm.edit_planner", {"repair_attempts": 1})
    load(with_path(repaired, "gemini_vlm.max_calls_per_job", 3))
    refused(with_path(repaired, "gemini_vlm.max_calls_per_job", 2), "cannot hold the edit planning")
    load(with_path(structured, "gemini_vlm.max_calls_per_job", 2))
    refused(
        with_path(structured, "gemini_vlm.max_calls_per_job", 1), "cannot hold the edit planning"
    )
    unlimited = with_path(edit_raw(), "gemini_vlm.max_calls_per_job", None)
    unlimited["gemini_vlm"]["max_calls_per_day"] = None
    unlimited["gemini_vlm"]["max_calls_per_key_per_day"] = None
    unlimited["gemini_vlm"]["stage_limits"] = {"edit_planner": None, "edit_verifier": None}
    load(unlimited)


# --- the composition reads the profile ---


def composed(
    root: Path,
    repair: int,
    *,
    raw: dict[str, Any] | None = None,
    job_modes: tuple[str, ...] = ("edit",),
    mandatory_sam: bool = False,
    **gemini: Any,
) -> Any:
    """The profile resolved on a tmp project root with its pinned job list written there."""

    import hashlib

    from image_correction.config import resolve_runtime_settings
    from image_correction.gemini_vlm_manifest import gemini_manifest_document
    from image_correction.gemini_vlm_settings import GeminiVlmSettings

    if raw is None:
        raw = edit_overlay_raw() if mandatory_sam else edit_raw()
    raw = with_path(raw, "gemini_vlm.edit_planner", {"repair_attempts": repair})
    raw["gemini_vlm"].update(gemini)
    block = GeminiVlmSettings.model_validate(raw["gemini_vlm"])
    data = gemini_manifest_document(
        block.window.authorizing_decision,
        [(mode, f"{index:064x}") for index, mode in enumerate(job_modes)],
        block.arm_limits(),
    )
    path = root / block.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    raw["gemini_vlm"]["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return resolve_runtime_settings(load(raw), root)


@pytest.mark.parametrize(
    ("job_modes", "repair", "mandatory_sam", "required"),
    [
        (("edit", "edit"), 0, False, 8),
        (("edit", "edit", "generate"), 1, False, 11),
        (("edit", "edit"), 1, True, 10),
    ],
    ids=["two-edits", "mixed-modes", "mandatory-sam-before-check"],
)
def test_the_window_ceiling_holds_the_manifest_with_the_check_calls(
    project_tmp: Path, job_modes: tuple[str, ...], repair: int, mandatory_sam: bool, required: int
) -> None:
    """B10/K5. The reservation ceiling covers each registered job across the shared window."""
    window = edit_overlay_raw()["gemini_vlm"]["window"]
    options = {"job_modes": job_modes, "mandatory_sam": mandatory_sam}
    resolved = composed(
        project_tmp / "fits", repair, **options, window={**window, "max_window_calls": required}
    )
    assert resolved.settings.gemini_vlm.window.max_window_calls == required
    with pytest.raises(ConfigurationError, match=rf"manifest needs {required} calls"):
        composed(
            project_tmp / "short",
            repair,
            **options,
            window={**window, "max_window_calls": required - 1},
        )


@pytest.mark.parametrize("repair", [0, 1])
def test_the_merged_route_takes_its_repair_count_from_the_profile(
    project_tmp: Path, repair: int
) -> None:
    from image_correction.gemini_merged_primary import GeminiMergedPrimary
    from image_correction.requirement_runtime import _merged_gemini_route

    route = _merged_gemini_route(composed(project_tmp, repair), client_factory=None)

    assert isinstance(route, GeminiMergedPrimary)
    assert route.repair_attempts == repair
    assert (route.descriptor.provider_id, route.descriptor.model_id) == ("gemini", MODEL)


def test_the_merged_route_exists_only_for_an_enabled_window_listing_the_stage(
    project_tmp: Path,
) -> None:
    from image_correction.requirement_runtime import _merged_gemini_route

    verifier_only = composed(project_tmp, 0)
    stages = verifier_only.settings.gemini_vlm.model_copy(update={"stages": ("edit_verifier",)})
    settings = verifier_only.settings.model_copy(update={"gemini_vlm": stages})
    import dataclasses

    only = dataclasses.replace(verifier_only, settings=settings)
    assert _merged_gemini_route(only, client_factory=None) is None
    off = verifier_only.settings.gemini_vlm.model_copy(update={"enabled": False})
    disabled = dataclasses.replace(
        verifier_only, settings=verifier_only.settings.model_copy(update={"gemini_vlm": off})
    )
    assert _merged_gemini_route(disabled, client_factory=None) is None


def test_the_verifier_settings_of_a_gemini_profile_come_from_the_window(
    project_tmp: Path,
) -> None:
    from image_correction.visual_composition import visual_verifier_settings_from_runtime

    resolved = composed(project_tmp, 0)
    built = visual_verifier_settings_from_runtime(resolved.settings)

    block = resolved.settings.gemini_vlm
    assert block is not None and block.images is not None
    assert built.verifier_provider_id == "gemini"
    assert built.verifier_model_id == MODEL
    assert built.verifier_runtime_revision is None
    assert built.max_response_bytes == resolved.settings.verification.max_response_bytes
    assert built.max_images == resolved.settings.verification.max_images
    assert built.timeout_seconds == resolved.settings.verification.timeout_seconds
