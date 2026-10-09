"""Off mode keeps the original gate bytes and binds the current profile bytes.

Decision 194a deliberately changes profile identity by requiring verifier trust.
R3-CLAUDE-PROVIDER records old/new profile digests in its evidence inventory; no
recorded runs are rewritten. The three gate-fixture digests retain their original
6eb159b baseline, independently of configuration additions.
DINO uses independent service profiles and leaves these profile pins unchanged
(tasks/R3_DINO_SERVICE_TASK.md, fix-round N1).

GEN-QI21 explicitly adds disabled generation client/listener policies.
Parent exports, frozen candidate identity and field attribution are recorded
in tasks/R3_INTEGRATION_TASK.md, Merge round 2. All profile pins bind both
accepted changes; gate fixture pins remain at their original baseline.
SQLite-P2 adds explicit selected-driver policies. All nine combined pins are
computed and attributed against both archived parents in the same task section.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.reviewed_authorizations import runtime_config_sha256

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_PROFILE_DIGESTS = {
    "configs/dev.yaml": "0e1f75187c8cd15605226f680e7406899417692a60183425765261c9cae57df8",
    "configs/linux-h200.yaml": "6744984ed9081d7df708e95e3b008cf93f51bb8826d45cdf9ba642d399eff371",
    "configs/services/correction.example.yaml": (
        "58ad443285341221daa084f8d84fb3aa31615d0a780884eea8ba3abd70656e97"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "f8beaa2023e4883097a8fc0d796c46fac3f3ca6d277d105e7e6a716b8339d1e4"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "268c14c760d03ff43d02419bf61fe9014d3e2f60c1e17d5ec4bd939e6f61cedc"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "b497ce8344200ed37070fce3495d6d59750e797a4dec56e4cdca5e58a00a3732"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "6f33159b435bec02dd4246e62a994da60aeb990bb128f082f1e5b1fc59463136"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "17fd6d56cb4c6a67dc04558586559ae795a6d5388d5422737ba8e8152fd2c824"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "c054fe9923ab981c95eb5bef2e90ed3d08b951f256367207ff4b375ebad3f41f"
    ),
}
# Base bytes of the existing gate fixtures (no automatic reference stage composed).
BASE_EDIT_BUNDLE = "e4bdfdcb036e5655ee13e00ba231bda5d59714cd6ac529e91013e94910535820"
BASE_EDIT_OUTCOME = "d7eaaf40ea66f8c2d3a6b70fd20dc0228fed9c4e2044440c2d52a61ed5e07812"
BASE_NO_OP_OUTCOME = "b4984302cfcf74433c79f069776544a56ae7b457b4a2201ba3e45838a36e8dd0"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("profile", sorted(EXPECTED_PROFILE_DIGESTS))
def test_off_mode_profile_digests_include_explicit_verifier_trust(profile: str) -> None:
    resolved = load_runtime_settings(profile, ROOT)
    correction = resolved.settings.correction
    assert correction is not None and correction.references is not None
    # Explicit verifier trust, Claude and generation settings are profile-bound.
    assert correction.references.mode == "off"
    assert correction.references.synthesize_absent_add is False
    assert correction.references.synthesize_mismatch_edits is False
    assert runtime_config_sha256(resolved) == EXPECTED_PROFILE_DIGESTS[profile]


def test_the_pre_existing_sglang_profile_failure_is_unchanged() -> None:
    with pytest.raises(ConfigurationError):
        load_runtime_settings("configs/external-sglang-qwen-image-2-1.example.yaml", ROOT)


@pytest.mark.asyncio
async def test_off_mode_gate_bytes_equal_the_base_bytes(tmp_path: Path) -> None:
    edit = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert edit.review_bundle is not None
    assert _sha256(edit.review_bundle.model_dump_json()) == BASE_EDIT_BUNDLE
    assert _sha256(edit.model_dump_json()) == BASE_EDIT_OUTCOME
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert _sha256(no_op.model_dump_json()) == BASE_NO_OP_OUTCOME
