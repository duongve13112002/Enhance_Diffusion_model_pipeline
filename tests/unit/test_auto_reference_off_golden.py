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
    "configs/dev.yaml": "f205260bc239b44dd7542cb7742b4a0d8e38121bd0c75494999f0eea7736a232",
    "configs/linux-h200.yaml": "6e111fe0f0d3d7f75c523730cea7a31f04734b6b60f8bf10d335a9cf50d6edf6",
    "configs/services/correction.example.yaml": (
        "0d187d9bfe26c2a6465f3b2cb24d1ecb5af6e53eeb7e0557fd100c5facdd2ed0"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "6c3708d9d6bf92ceaf2874ef39a9a71a86d6e56f67990616bc35435442618497"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "3e8a091833e10bb328f035c6ff4d51f412ec229be387b5c2e514523089a7c853"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "801cb931f0c817557cf438f9b2e12117401b504e06e5a36c9488ad22b21f3240"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "cb8998f6e35dd79c2a9249b01621ede0f0a8913012478a5e9a2788b3ca191df2"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "4ff4f3640f15962a0335b5ac79417c6ded287117b0c75a809a07a248173d8cba"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "1270d5f690d94ec0cbb922dd95661bb810853090d1dacd69cec4ca289e4db1ad"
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
