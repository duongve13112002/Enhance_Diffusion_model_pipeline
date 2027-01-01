"""``correction.object_fit``: declared, overridable, refused if absent or bad (R3-OBJECT-FIT).

Decisions 473, 474, 315: today's value is off in every tracked profile; the factor, the optional
per-side cap and the aspect flag are validated profile values with no source default and no source
ceiling. The block is a required key, so a profile that omits it is refused.
"""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from image_correction.config import (
    CorrectionSettings,
    ObjectFitSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.reviewed_authorizations import _canonical_json, runtime_config_sha256
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.profile_identity_history import pre_candidate_check_profile_payload
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
# Overlays are partial files merged over a full profile, which declares the block; an overlay that
# repeated it would override the host's own value (the Vast flow overlays set ``correction`` keys).
PROFILES = sorted(
    path
    for path in tracked_configs(ROOT, "*.yaml")
    if "overlays" not in path.relative_to(ROOT).parts
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")).get("correction"), dict)
)

# The nine config digests that test_auto_reference_off_golden pins, as they are without the block
# (the disabled block is omitted from the identity payload). Integration merge 2026-10-23
# (decision 488): re-pinned from the pre-block values (dev 52a50006..., linux-h200 7409ad32...)
# after the refverify leaves (dev and linux-h200 only) and the decision-476 cap keys moved them;
# the key-level diff against the object-fit parent shows the cap keys alone, so these are the
# golden pins of the merged tree.
# Integration merge 2026-10-29 (R3-PLACE-502 on top of R3-CONFIG-499): re-pinned again, now equal
# to the current golden pins. T-CFG moved all nine (``knowledge.index.rights_class_uses`` in eight,
# ``policy.allow_partial_result`` in five,``generation_pipeline.correction.permissions.
# partial_result`` in dev and linux-h200) without re-pinning this table; T-PLACE added the required
# ``correction.review.automatic_add.post_edit_verification`` block to dev, linux-h200 and
# correction.example. Proof: restoring those T-CFG values and deleting that block from each
# resolved identity payload reproduces the previous pins for all nine profiles (dev bddd5d73,
# linux-h200 0e32c701, correction.example 2ce014a3, klein-9b 04dcfcbc, klein 5d0500a6, r1-c06
# 10b5f770, r1-gemini bdc19fd8, r1-private 3354d51a, r1-white-mug c86ffcec).
# Integration merge 2026-10-29 (R3-FEATURES-E1): five pins equal the current golden pins again.
# E1 moved them by its keys only (``reference_long_side`` and, in dev and linux-h200, the
# declared-off ``request_images``, ``place_identity`` and ``variant_selection`` blocks). Proof:
# deleting those keys from each resolved identity payload reproduces the previous pins (dev
# f5b06d7a, linux-h200 6c5598ca, klein-9b c6db0151, klein 0fb65342, r1-private 400a5adf).
# Integration merge 2026-10-29 (R3-FEATURES-E3): dev and linux-h200 equal the current golden pins
# again; the required ``generation_pipeline.likeness`` block (decision 342) moved them alone
# (dev 69c84d61, linux-h200 3ebc254f before; deleting that key from each resolved identity payload
# reproduces them). The other seven profiles have no such block and keep their pins.
# Integration merge 2026-10-29 (T-PLACE-NA, decision 502): the three profiles with an
# automatic_add block (dev, linux-h200, correction.example) are re-pinned to the current golden
# pins; the required ``post_edit_verification.not_applicable_kinds`` key is the only change
# (deleting it from each resolved identity payload reproduces the previous pins).
# T-E2f QA fix (decisions 315, 514): dev and linux-h200 equal the current golden pins again; the
# required ``generation_pipeline.model_memory_pass`` block (mode off) moved them alone (dev
# 023de00a, linux-h200 d7b6d994 before).
# Integration T-R259 (decision 512): equal to the current golden pins again; the required
# ``policy.change_kind_ceiling`` (and the dev and linux-h200 handoff ``permissions.
# change_kind_ceiling``) moved all nine alone (proof in test_auto_reference_off_golden).
# Integration R3-AUTO-B1 (R-028, decision 512): equal to the current golden pins again; the
# required ``correction.global_structure`` block moved all nine (with
# ``clarification``, below; proof in test_auto_reference_off_golden).
# T-AUTO-GAPS D1 (R-260): equal to the current golden pins again; the required
# ``correction.clarification`` block moved all nine (with ``global_structure``, above; proof in
# test_auto_reference_off_golden, MERGE-1029d).
# MERGE-E1-SYNC: dev and linux-h200 carry the E2f block and all root blocks at once; they equal
# the current golden pins (proof in test_auto_reference_off_golden).
# T-LMF-QUEUE: fixture-plan-only delta proved by test_qualification_profile_migration.
PRE_BLOCK_DIGESTS = {
    # Decision 566: equal to the current golden pins again; the dense gate
    # ``knowledge.auto_bundle.min_dense_cosine`` 0.75 -> 0.42 moved the eight profiles with the
    # VL-2B knowledge engine alone (dev was 176cfa2b..., linux-h200 4141e347...; proof in
    # test_auto_reference_off_golden).
    # T-RETRIEVAL-UNTRUSTED (decisions 531, 532): equals the current golden pin again; the required
    # ``untrusted_ledger`` block moved both alone (10eed5ea... dev and 485334e3... linux-h200
    # before; proof in test_auto_reference_off_golden).
    # T-PLANNER-EFFORT (decision 540): equals the current golden pin again; ``claude.
    # max_output_tokens`` 16384, the per-role ``role_inference`` table (replacing the four global
    # thinking keys) and ``thinking_evidence`` moved both alone (dev 4122aece..., linux-h200
    # 58370e75... before; restoring max_output_tokens 8192 and the global keys and deleting the
    # other two from each resolved identity payload reproduces them).
    # T-SCHEMA-DIAG (decision 551): all nine equal the current golden pins again; the required
    # ``requirement_planner.schema_failure_capture`` leaf moved them alone (proof in
    # test_auto_reference_off_golden, CAPTURE_LEAF_PREVIOUS; dev was 4ba2789f..., linux-h200
    # a472872b... before).
    # T-AUDIT-NEUTRAL (decision 555): all nine equal the current golden pins again; the required
    # ``requirement_planner.audit_provider_id`` and ``audit_failure_capture`` leaves moved them
    # alone (proof in test_auto_reference_off_golden, AUDIT_LEAVES_PREVIOUS; dev was b6109fa4...,
    # linux-h200 26361440... before).
    # T-VLM-GAPS-1A (decision 555 part 1A): all nine equal the current golden pins again; the
    # required ``vlm.enhancement.provider_id`` leaf moved them alone (proof in
    # test_auto_reference_off_golden, ENHANCEMENT_PROVIDER_PREVIOUS; dev was 8e415198...).
    # T-VLM-GAPS-1A fix round 1 (decision 457): the required ``vlm.enhancement.
    # gemini_max_calls_per_job`` and ``correction.references.judge_max_calls_per_job`` leaves
    # (``null``) moved all nine pins alone (proof in test_auto_reference_off_golden,
    # LIMIT_LEAVES_PREVIOUS; dev was 9ce1b288...).
    # T-VLM-GAPS-1B (decision 555 part 1B): equals the current golden pin again; the required
    # ``reference_verification.max_calls_per_job`` leaf and the ``sam_concept`` role_inference row
    # moved dev and linux-h200 alone (dev was d9cc3eac..., linux-h200 c691729c... before; proof in
    # test_auto_reference_off_golden, GAPS_1B_PREVIOUS).
    # Integration T-MERGE-VL: equals the combined golden pins again (vl-embed engine and 1A/1B
    # leaves together; proof in test_auto_reference_off_golden and
    # tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md). Decision 567 (R-267): equals the current
    # golden pins again; the three required ``generation_pipeline.admission.prompt_text_hold_*``
    # keys moved dev (c6a8cefd... before) and linux-h200 (117d33e4... before) alone (proof in
    # test_auto_reference_off_golden, PROMPT_TEXT_HOLD_PREVIOUS).
    # T-FOLD-RISKS (decision 562) and T-INTEG-1106: all nine equal the current golden pins again;
    # the required ``requirement_planner.edit_fold_check`` leaf moved them alone (proof in
    # test_auto_reference_off_golden, FOLD_CHECK_PREVIOUS). The two branches pinned their own
    # trees; these are the combined values (dev was 0051bbf9... without the fold leaf and
    # f307d16f... on the fold-risks branch).
    "configs/dev.yaml": "324cc2233cbe3de7bdaee75c7e47dfb4358ba9bfe0758c845194f74476eaa62d",
    # T-F4 integration: equals the current golden pin (4ce0fe75... before); the Qwen3.8-27B
    # selection keys on top of T-CFG, T-PLACE and E1 moved it (see test_auto_reference_off_golden).
    "configs/linux-h200.yaml": "741c0e44145e481c25ffa09f59abb1ec1425cc38e7f5bfe0a7eb55c3e6e2b3b3",
    "configs/services/correction.example.yaml": (
        "339d77b0cc36d8c1c6249358f4597d6edf5fe23c58a868d7dd0c87fa69b6e8ca"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "82cc43e02d056c89cc9c4d4af7dc4b1113892a16972ee70cdef541668658e0ab"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "5c6b5135cc3a4420c9818645f03e0508615aa6ef53b32a2dae27bc2fea7265fd"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "f0e483e718176b4aa52e88df7b84558ff22c521b0a76d8f32302318181307a39"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "670e7459b9e457215c9f190aa6c00a77ca96e1d11163b0427ee83e17e065b1cd"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "6eb1ede654a87d9c94031c7198c96c49ef7ac035ab4fb682d659148196833c49"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "d39106f49983bcfc043139b56fb818f19cb2562c7a94eea5dce7aca6001898b8"
    ),
}
OFF = {"enabled": False, "factor": None, "per_side_cap_px": None, "keep_aspect": None}


def dev_payload() -> dict[str, object]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_the_profile_set_under_test_is_not_empty() -> None:
    assert len(PROFILES) >= 12


@pytest.mark.parametrize("path", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_every_correction_capable_profile_declares_the_option_off(path: Path) -> None:
    block = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["object_fit"]
    assert block == OFF


@pytest.mark.parametrize("profile", sorted(PRE_BLOCK_DIGESTS))
def test_the_disabled_block_leaves_each_pinned_config_digest_unchanged(profile: str) -> None:
    resolved = load_runtime_settings(profile, ROOT)
    payload = pre_candidate_check_profile_payload(resolved.settings, profile)
    assert "object_fit" not in payload["correction"]
    from tests.support.hardcode_profile_history import without_worker_memory_poll
    from tests.support.qualification_migration import without_store_transfer_reader
    from tests.support.repin_638 import pre_638, repin_row

    # Decision 638: these pins predate the cd343b60 leaves on the A1 (eba0ce82) tree.
    assert hashlib.sha256(_canonical_json(payload)).hexdigest() == repin_row("a1", profile)["new"]
    payload = retired_a1_payload(pre_638(payload, "a1", profile))
    without_store_transfer_reader(payload)
    without_worker_memory_poll(payload)
    assert hashlib.sha256(_canonical_json(payload)).hexdigest() == PRE_BLOCK_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(PRE_BLOCK_DIGESTS))
def test_the_enabled_block_changes_each_pinned_config_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    assert settings.correction is not None
    enabled = ObjectFitSettings(enabled=True, factor=1.3, per_side_cap_px=None, keep_aspect=True)
    on = settings.model_copy(
        update={"correction": settings.correction.model_copy(update={"object_fit": enabled})}
    )
    payload = runtime_settings_identity_payload(on)
    assert payload["correction"]["object_fit"] == enabled.model_dump(mode="json")
    assert runtime_config_sha256(SimpleNamespace(settings=on)) != PRE_BLOCK_DIGESTS[profile]


def test_dev_profile_accepts_other_valid_values_and_each_changes_the_profile() -> None:
    payload = dev_payload()
    baseline = RuntimeSettings.model_validate(payload)
    assert baseline.correction is not None and baseline.correction.object_fit.enabled is False
    for block in (
        {"enabled": True, "factor": 1.3, "per_side_cap_px": None, "keep_aspect": False},
        {"enabled": True, "factor": 1.01, "per_side_cap_px": 1, "keep_aspect": True},
        {"enabled": True, "factor": 7.5, "per_side_cap_px": 100_000, "keep_aspect": True},
    ):
        payload["correction"]["object_fit"] = block
        override = RuntimeSettings.model_validate(payload)
        assert override.correction is not None
        assert override.correction.object_fit == ObjectFitSettings(**block)
        assert override.model_dump(mode="json") != baseline.model_dump(mode="json")
        assert runtime_config_sha256(SimpleNamespace(settings=override)) != runtime_config_sha256(
            SimpleNamespace(settings=baseline)
        )


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["object_fit"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


ENABLED = {"enabled": True, "factor": 1.3, "per_side_cap_px": 10, "keep_aspect": False}


@pytest.mark.parametrize(
    "block",
    [
        # Enabled needs a finite float above 1.0 and an aspect flag.
        ENABLED | {"factor": None},
        ENABLED | {"factor": 1.0},
        ENABLED | {"factor": 0.9},
        ENABLED | {"factor": -2.0},
        ENABLED | {"factor": float("nan")},
        ENABLED | {"factor": float("inf")},
        ENABLED | {"factor": "1.3"},
        ENABLED | {"factor": True},
        ENABLED | {"keep_aspect": None},
        ENABLED | {"keep_aspect": 1},
        ENABLED | {"per_side_cap_px": 0},
        ENABLED | {"per_side_cap_px": -3},
        ENABLED | {"per_side_cap_px": 2.5},
        ENABLED | {"per_side_cap_px": True},
        ENABLED | {"enabled": "yes"},
        ENABLED | {"enabled": None},
        # Off carries nulls only, so no ignored value hides in an off block.
        OFF | {"factor": 1.3},
        OFF | {"per_side_cap_px": 5},
        OFF | {"keep_aspect": False},
        # Every key is required and no other key exists.
        {key: value for key, value in ENABLED.items() if key != "per_side_cap_px"},
        ENABLED | {"margin": 4},
        {},
        None,
    ],
)
def test_an_invalid_block_is_refused(block: object) -> None:
    payload = dev_payload()
    payload["correction"]["object_fit"] = block
    with pytest.raises(ValueError, match="object_fit"):
        RuntimeSettings.model_validate(payload)


def test_the_block_has_no_source_ceiling_and_no_source_default() -> None:
    """Decision 315: a user-chosen number is a profile value, never a source constant."""

    assert CorrectionSettings.model_fields["object_fit"].is_required()
    for name, field in ObjectFitSettings.model_fields.items():
        assert field.is_required(), name
        assert not any(hasattr(item, "le") or hasattr(item, "lt") for item in field.metadata), name
    assert ObjectFitSettings(**ENABLED | {"factor": 1e9}).factor == 1e9


def test_every_production_support_request_carries_the_profile_block() -> None:
    """The setting has an effect: the review operator hands it to every support request."""

    tree = ast.parse(
        (ROOT / "src/image_correction/correction_review_operator.py").read_text(encoding="utf-8")
    )
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SupportAssemblyRequest"
    ]
    assert len(calls) == 4
    for call in calls:
        keywords = {item.arg: item.value for item in call.keywords}
        value = keywords["object_fit_settings"]
        assert isinstance(value, ast.Attribute) and value.attr == "object_fit"
