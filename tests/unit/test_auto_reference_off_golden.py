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
    "configs/dev.yaml": "89451288d8159339670b0a8cefcf21a658bb25c80731eed86ad71a191fcac489",
    "configs/linux-h200.yaml": "f4dc9f617bc572275f7d114d7e2a956d86ac3e30a0c57478f36fbaf81bf28135",
    "configs/services/correction.example.yaml": (
        "663bcfd9984a719a04ac241aed5ebb56a57a451fe244ca280a6b33b85e8d2152"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "ca7ea287046b1ce15a739f9f737834572a50175abd183fb18790aaa1edbc2d54"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "6a0cd939e40b6cfef53d0156e093c63e6028ef244ef3c7458b0fc98266c34871"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "70e19ba53bcdc819dd92ff39c5ffab76a92545916d4fd61fa0f5a41d2b531142"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "c6975402d7289bad279397a757e16e1be572158744f578b7a01ddc7a3ac34506"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "3721753df54e8dc846ecd839929662258a3ae10856d5d96f62d543b499536fe5"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "041492e0a3d2d720d0e7e7e3e54eabaea41ffb6dd61af278591b09290b0861e3"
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
