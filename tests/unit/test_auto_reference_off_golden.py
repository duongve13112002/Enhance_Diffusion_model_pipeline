"""Off mode keeps the original gate bytes and binds the current profile bytes.

Decision 194a deliberately changes profile identity by requiring verifier trust.
R3-CLAUDE-PROVIDER records old/new profile digests in its evidence inventory; no
recorded runs are rewritten. The three gate-fixture digests retain their original
6eb159b baseline, independently of configuration additions.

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
    "configs/dev.yaml": "0bbde077bb9f1f9b4322ab2f30a64c3185ee0143510af53586dd615b4ecd93fc",
    "configs/linux-h200.yaml": "49678ab2a1335ca5945ebdb36e6b6f3d7cd000a2d42af7c44d4c657c298fc1c5",
    "configs/services/correction.example.yaml": (
        "0a681d3e9ea05bdbebcf668d208003b606ba28948e28d8f6b26b5029c0635add"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "711b5842654c71f65ce56c2782c153edd82727a7d4ceee474dbe8e05ad4fdacb"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "7063bc8d2bb7ce2a11b3ee9715cc3acca3f082b493df06515e24f22df3e06269"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "b3515dc543e53afca8bc0bad129619fd7606820bc632846579e95acc66de3e5a"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "730494d3533d41003b8ab8dff6f5a983b9c71b6295ad2dc44236cc7aa6bef29c"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "36bf8b2ba53ee405cfa5d5081eee371a6eee2df09a171cdca6c26c092eb99324"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "c4266882b601c21987eab7d43494ac0493263f57aa92ff192c36de3c09850a77"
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
