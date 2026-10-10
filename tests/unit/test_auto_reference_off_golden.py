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
R3-GEN-RETRIEVAL replaces knowledge.auto_bundle.service_principal with the explicit
principals map in the eight pinned profiles that carry a knowledge block (every one
declares correction_retrieval; only dev.yaml and linux-h200.yaml also add a disabled
generation_retrieval entry); those eight pins change and
configs/services/correction.example.yaml is unchanged (attribution:
tasks/R3_GEN_RETRIEVAL_TASK.md).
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
    "configs/dev.yaml": "959eae0be63fa4e09e2266041e0ddbbc066e0e698b6b1e501599e782864de85e",
    "configs/linux-h200.yaml": "23287e18b4d47c6878e870270364057edceeb24b8c4ed4f1d0bc2d6d352d68a3",
    "configs/services/correction.example.yaml": (
        "1741d4d7ec2895f7aec8ab2147c4bd3efdb1e2ea9361e50c0e41c6bb14616cd3"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "27cb417d8e317254ea303da2d0777fd70071c5b1c7b964c7ab6306c5ad463f63"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "967abb5a0e96c8df39c1c2fbbd9f0ed5f268234192eb8379782b036735ad3549"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "02533a70bc74c7d673c3f25dedf396ae8f474bb13b1a9fa9e4689c86b091db80"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "c64782f5c0f7d2b97927ca0be4f0bece911593825ce90ea8a02bd8620f825147"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "8e7b98914f235eb730be8ab562bbf80fb5a510d7bcd8a1dd069b40d702ed811e"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "5363c4466dcbd99e5bf51aed4eefd7be6a243743660205245447891f14da270c"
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
