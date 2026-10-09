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
    "configs/dev.yaml": "d76eb94a43a18737fc65ded968363307ab28193cc40eab84b6edbf55732a3753",
    "configs/linux-h200.yaml": "d9636439de985b9c40d9d036efad1894c4968fe6ec7af244e4eb1941ffed1331",
    "configs/services/correction.example.yaml": (
        "74ddbdc7d1b917d71285e65b275cc9f92002a389dfdc618590322122cd39881b"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "fc64572ec8db813d36a89973624394a399a8984ea9c48a56ac690c851e296d4b"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "f104be03297a7bd842083bcb2ddd1f0e710784684c6cfae179ec1a222281e943"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "9d6a9dd049bf700bb355e1df93d4ca715901fca92b5b164c9f5391ec688786c6"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "d5c0c0e43048479fceddc2d22a35bb890485cd4e10e1e3e465e070ee77a52591"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "f27d1acecf40ac9f81bea8b10e04ecfd354f2ff644be1017b6b600a3f4f2c845"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "10daba3479b44d1cdc89ecf55758880565dcd9d3602a2482882fddf0074f4775"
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
