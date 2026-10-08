"""Off mode keeps the original gate bytes and binds the current profile bytes.

Decision 194a deliberately changes profile identity by requiring verifier trust.
R3-CLAUDE-PROVIDER records old/new profile digests in its evidence inventory; no
recorded runs are rewritten. The three gate-fixture digests retain their original
6eb159b baseline, independently of configuration additions.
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
    "configs/dev.yaml": "510e4b6b1521678fc536a6b85beb258bb5f292b12af548b5dc074a030da44f10",
    "configs/linux-h200.yaml": "3c9ab830e338a8f9811b9138dd2ea136d3a8901bbb5e60b9c61e2be0c20be574",
    "configs/services/correction.example.yaml": (
        "6eebc9b26cdb67aef8c231703807c89dcc0a91b7d7898862de80f7c5e92618c9"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "daf0d56491e7a0a24b7d14d901efa51624b0aeefc340b971ca7a951729bb64bb"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "b602961f5f7f6c215a9b7bab08ece77b352562e1cda6f86e85b4fc022c578303"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "5757adf762acb3d1cde540e5c40d713dce99d1f5b1d2ef8515e18fb0f1e7fa50"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "d14b6d88c446b98f24f71ae09ab9cf369c8088b3bbccd81006937a81a5e326de"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "953feffba3164b1f556b05335e995a39ed39bbc85a3d385f01a0037949cbed00"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "55668ae13be972af14ddd11e2ba20c429bce67cb43b98d4cbd9d1cf1da226b40"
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
    # Explicit verifier trust and disabled Claude settings are bound to the profile.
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
