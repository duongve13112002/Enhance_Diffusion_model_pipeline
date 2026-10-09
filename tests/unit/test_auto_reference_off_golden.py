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
R3-VLM-SELECT a2 recomputes all nine pins with this test's own procedure after
the role-based VLM selection keys (vlm.providers/roles/connections/enhancement,
canonical model id qwen35-2b) and the removal of vlm.roles.verifier; attribution
is in tasks/R3_VLM_SELECT_TASK.md (a2). Gate fixture pins are unchanged.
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
    "configs/dev.yaml": "79e40632d55c3f8e92c55a3ae4063620e4a41f73b900878d8d6473ccd1b5a42c",
    "configs/linux-h200.yaml": "f66576a7fb0059ff7fadd95b35da063db4d848ba540b34cc9022abec7ccf9cc7",
    "configs/services/correction.example.yaml": (
        "6aa7340413b0cd250ca53a91d1abced9188f7ceaf1b4071d6577663b1be2d984"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "f589198ae2c8a8188f45ced783324ff476ba7a8812240571f68f80405224e9da"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "f5c15af0ac2515b7e0671b146f67dca6c6c709485ff58f8cb34e60498c9ee935"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "2772dff473f5724eb8d5eb752093e45e3a135c5fdf6daf5e9356a8f99eceb179"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "9e8b11df52a81eeab3beb02ab891c7446f6ac5e560c8c826d742e5381392c7a2"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "ca86ea5769858a8daf881ec9d312db1b3e4ed4bc8b779dfbd53c17e14eca6b0c"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "9cab47f1d2ccaaefcc06cb3765f5fbd33300ff34603d165e5173f75a605cb2f5"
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
