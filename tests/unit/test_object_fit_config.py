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

ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted(
    path
    for path in (ROOT / "configs").rglob("*.yaml")
    if isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")).get("correction"), dict)
)

# The nine config digests that test_auto_reference_off_golden pins, as they were before the block.
PRE_BLOCK_DIGESTS = {
    "configs/dev.yaml": "52a5000691f1eb0919d3cf1a4836df81c55ee814ccdd7b3d62af51a84ba44b8d",
    "configs/linux-h200.yaml": "7409ad32a62ecbc7b718cb547f7437a16f090052bd3aa783970210e56f35b70b",
    "configs/services/correction.example.yaml": (
        "10a9b98b7f19e669de699e690e3979088297ce1cda3e07524764580ba528ca8c"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "a203ca6024aec04537c495b1cef7dc0baa5f49bf3e32a8cce1ec99df82eb62df"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "da8a0f2bd49748d69245dd9f3edf66743710967503c61ae5e2e868155d2cee2f"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "a166a55b8c1a9ef66222b7796fab454f254785040d365241294c490ece801f85"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "4321e7084e2657ee02a009ae7e4b2b2672f07e47b09bea3e27051ddbb110ca0e"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "018e22e56bb496d4989192d6a2c152bc041fe0d5e8e5adec13df5c1e8f9d282f"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "166ec484209a28122256850c84c6dcb12564965fec2f2fdab9a0f5beba5a13cd"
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
