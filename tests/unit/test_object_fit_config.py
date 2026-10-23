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
PROFILES = sorted(
    path
    for path in tracked_configs(ROOT, "*.yaml")
    if isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")).get("correction"), dict)
)

# The nine config digests that test_auto_reference_off_golden pins, as they are without the block
# (the disabled block is omitted from the identity payload). Integration merge 2026-10-23
# (decision 488): re-pinned from the pre-block values (dev 52a50006..., linux-h200 7409ad32...)
# after the refverify leaves (dev and linux-h200 only) and the decision-476 cap keys moved them;
# the key-level diff against the object-fit parent shows the cap keys alone, so these are the
# golden pins of the merged tree.
PRE_BLOCK_DIGESTS = {
    "configs/dev.yaml": "bddd5d7323e4f120d1b8aed1d83fbef4b4fef891a4864835db45d2e3f92c66db",
    "configs/linux-h200.yaml": "0e32c701f47d39bf0c8d760d5a05b5dc7a3e4a52bd7d66a15af4a452daa38f92",
    "configs/services/correction.example.yaml": (
        "2ce014a3c578363236b82b4fa108c21a96173ec36d473e431a5b38e2011fa5aa"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "04dcfcbcc0e1d351ac553dbb93f5c9d12882546503fb638daeba7dfe7766c6b4"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "5d0500a66f98a85d1c96962bea0d50c7394c0a21e6c9a0f764d1b65a40d780af"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "10b5f77045edc45b608e85a432c4dd72ca20c69dbf44edec8dc0ef17c660bb3a"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "bdc19fd866dbbfbeb9a7127f1797d0d71bb392682646297f3dbad12a7e79a61a"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "3354d51a317061f16160cdc55fd19b4dffb313033a28502596ead0116199d129"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "c86ffcecd241cf1d500500243e31bf16fc1e2da4cb79609e264a565d609c7aaa"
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
