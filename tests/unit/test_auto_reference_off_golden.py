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
    "configs/dev.yaml": "ea1f5a8139d1d08c01169c245a1676695bba807cd98277135ee907d480809060",
    "configs/linux-h200.yaml": "5ac457cce7728fc97951fbc3bee2d4b93d2b3ec3816e8f61e5f264787f2b7005",
    "configs/services/correction.example.yaml": (
        "310f25ed63bf25df339da1bea94c85a21b61286245c02a7dc225bc263dbd5c27"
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
        "27002a0536bb22e0697b2ccafa853a4f4efd7fbff4500d8153a327729bd2a2e3"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "7fb7575057b86eef99d50f4949d55f5d0108b01e3a1fe10999f22a4bcdcd74a1"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "c681b18d656f051a067af26ecb48fd834d5a62be48e6c1f9c93341319820ba03"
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
