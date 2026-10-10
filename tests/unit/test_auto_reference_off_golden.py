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
R3-VLM-SELECT a2 recomputes all nine pins with this test's own procedure after
the role-based VLM selection keys (vlm.providers/roles/connections/enhancement,
canonical model id qwen35-2b) and the removal of vlm.roles.verifier; attribution
is in tasks/R3_VLM_SELECT_TASK.md (a2). Gate fixture pins are unchanged.
The merge of R3-AUTO-MODE into the integration branch recomputes the five automatic
profile pins from both changes with this test's own procedure (attribution:
tasks/R3_AUTO_MODE_TASK.md, integration merge).
The merge of R3-NATIVE-ONLY (R1 FLUX routes outside_support_mode: report) into the
integration branch recomputes all nine pins from the merged settings with this procedure
(attribution: tasks/R3_NATIVE_ONLY_TASK.md, integration merge).
R3-GEN-WIRE (decision 227c) adds a disabled ``reference_generation`` listener block to every
FLUX/Qwen managed listener and a disabled client block to the profiles that carry a managed
or external ``generation`` client; only dev, linux-h200, r1-c06 and r1-private carry them, so
only those four pins change (attribution: tasks/R3_GEN_WIRE_TASK.md).
GEN-WIRE a2 (decision 229) adds the required ``max_total_pixels`` key to those same blocks;
the four pins change again and nothing else does (attribution: tasks/R3_GEN_WIRE_TASK.md, a2).
R3-GEN-CONFIG replaces the root ``generation`` block with ``generation_pipeline`` (generator
registry, default generator, product ``n``) in dev and linux-h200 only: those two pins change
and the other seven are unchanged because the field is omitted from dumps while absent
(attribution: tasks/R3_GEN_CONFIG_TASK.md).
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
    "configs/dev.yaml": "53b76cd16a00ee55c4f8b23d98f529ad96bad4dc5bc77dfcdaae5c7815ad36eb",
    "configs/linux-h200.yaml": "13129d022b2417bf55976f50784fc764b938e366223c0372969eb3d670f0599b",
    "configs/services/correction.example.yaml": (
        "1741d4d7ec2895f7aec8ab2147c4bd3efdb1e2ea9361e50c0e41c6bb14616cd3"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "520afb3b110138d308c0cf06384c1c77711e355a77ddd0c6dac949111895341c"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "3a2b114425c00812009775f1689d85e0bbe1f3cbc84efbdfc37d9a37531a41f2"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "f96a890a2b8ff14b0e2998e8d6cdcdc757e008e19bf4c40dc5635089482d637c"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "7c3bab9432b35c8ee5fa1ffcdb1129049e1889ce6da6b14ac81d7a5a9d793048"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "effffec28b8b90cb045c0bbc926ff13c46b43c6e080423d868367297ea5a6b60"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "6fd3f7fe958c1a4162c666e96a0059256be167c75323b0d76143ab7a5b3acf66"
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
