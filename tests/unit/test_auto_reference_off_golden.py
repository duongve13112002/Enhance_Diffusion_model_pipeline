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
Semantic-default and integration pins are recomputed from the merged settings;
field-level attribution and unchanged gate BASE values: tasks/R3_STAGE_MERGE.md.
R3-AUTO-MODE sets correction.review.mode: automatic (with the two explicit
automatic_* keys) in five profiles; their pins change and the other four are
unchanged (attribution: tasks/R3_AUTO_MODE_TASK.md). Attempt 2 (decision 215, R-192)
changes the declared protected-evidence value in the same five profiles, so those five
pins change again; the attribution is in the same task file.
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
    "configs/dev.yaml": "5a05f065022d289ffe59b69870f9ffbc44e3e9857a37bad29428e3d1e8e2f192",
    "configs/linux-h200.yaml": "bb2dccea11d8146821766456bc20b90dea166f76fd767f7abcd93ee1f342dfdf",
    "configs/services/correction.example.yaml": (
        "28ba1aa7a3729e6367de60271a4ba8d84dc69778c2ce119a62372cae6a37c9b0"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "25233b1d9bf4564bba4d6b621f25834c0594a181ae37a7a3ab47b7e8ae631dd3"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "3d46a3de9d94da5f4f878bc296ae2972bfaea324098766018e8a24c5576262fe"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "9c6a956f82027c60385a0e68178f7bc65ea34a24bb8947feec9358b798a76e96"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "05fca7e3ec18ebf77335d63691c82c24fc43dca14f17dd26fc282b7a3bba644f"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "7fb7575057b86eef99d50f4949d55f5d0108b01e3a1fe10999f22a4bcdcd74a1"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "df2673005a332c6f1c8ead824007d70d4873dbdab9c6ff45146d7fe5673abcb9"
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
