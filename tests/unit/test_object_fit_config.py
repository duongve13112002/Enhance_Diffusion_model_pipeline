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
PRE_BLOCK_DIGESTS = {
    "configs/dev.yaml": "7d16c9cc7cf4c44b916826fdb8c77b9e761601e49bee6761aa5e82c23ec7f3a2",
    # T-F4 integration: equals the current golden pin (4ce0fe75... before); the Qwen3.8-27B
    # selection keys on top of T-CFG, T-PLACE and E1 moved it (see test_auto_reference_off_golden).
    "configs/linux-h200.yaml": "5bd9961357d7c94012174dfd76bd3c04a369f8a13142df077e652fbf09f38498",
    "configs/services/correction.example.yaml": (
        "c369369b332b58fa3a21a916279f1e7053518d527eaf156cec740114def13bc3"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "33212e4f37989a169da2952d1dc43f5dc0d5d381b1df28d68442f2475cc40b52"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "f9a5d61289e44e7cab8a1c494a51f95074e77a9570c2c4e331afff172af841e8"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "77115c55a59a4307f20655722d659f982807f99c2bfd6a1c77c51ff83371e911"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "e6f9796296ff2ab8d97ca561f99c619f8d451be2ee8dab6b4e0f282918cc75a4"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "13388a021d084615a7f1c8a596f3b57e50e69b6f27ef246272243abc77e06a53"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "47476dc8390eaa0a489e8552cccfa2f7280f7a52649a7fb91bb3af0c2e6b9e18"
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
    payload = runtime_settings_identity_payload(resolved.settings)
    assert "object_fit" not in payload["correction"]
    assert runtime_config_sha256(resolved) == PRE_BLOCK_DIGESTS[profile]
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
