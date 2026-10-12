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
R3-PLANNER-CONTRACT (ledger contract version 3 and claude.roles.planner_primary.repair_attempts)
changes the dev and h200 profile pins and the edit-bundle, edit-outcome and no-op-outcome
gate pins, which embed the ledger contract version; the other seven profile pins are
unchanged (attribution: tasks/R3_PLANNER_CONTRACT_TASK.md). Recomputed with this test's own
procedure; no recorded run or qualification report is rewritten.
R3-GEN-WIRE (decision 227c) adds a disabled ``reference_generation`` listener block to every
FLUX/Qwen managed listener and a disabled client block to the profiles that carry a managed
or external ``generation`` client; only dev, linux-h200, r1-c06 and r1-private carry them, so
only those four pins change (attribution: tasks/R3_GEN_WIRE_TASK.md).
GEN-WIRE a2 (decision 229) adds the required ``max_total_pixels`` key to those same blocks;
the four pins change again and nothing else does (attribution: tasks/R3_GEN_WIRE_TASK.md, a2).
R3-KNOWLEDGE-EMBED-TEXT adds the required ``knowledge.index.text_projection`` key
(value ``canonical_json_v1``) to the 16 profiles with a knowledge index; the eight pinned
profiles that carry a knowledge block change their pins, recomputed with this test's own
procedure (attribution: tasks/R3_KNOWLEDGE_EMBED_TEXT_TASK.md); correction.example is unchanged.
R3-GEN-RETRIEVAL (merged after GEN-WIRE) replaces knowledge.auto_bundle.service_principal
with the explicit principals map in the eight pinned profiles that carry a knowledge block
(every one declares correction_retrieval; only dev.yaml and linux-h200.yaml also add a disabled
generation_retrieval entry); those eight pins change and
configs/services/correction.example.yaml is unchanged (attribution:
tasks/R3_GEN_RETRIEVAL_TASK.md).
The integration merge of GEN-RETRIEVAL after GEN-WIRE recomputes the four pins both changed
(dev, linux-h200, r1-c06, r1-private) from the merged settings (attribution: integration merge).
R3-GEN-CONFIG replaces the root ``generation`` block with ``generation_pipeline`` (generator
registry, default generator, product ``n``) in dev and linux-h200 only: those two pins change
and the other seven are unchanged because the field is omitted from dumps while absent
(attribution: tasks/R3_GEN_CONFIG_TASK.md).
The integration merge of GEN-CONFIG after GEN-RETRIEVAL and ENHANCE-WIRING unifies the
``generation_pipeline`` block (registry plus retrieval and enhancement sections); the block
is in the digest whenever declared, so dev and linux-h200 are recomputed from the merged
settings (attribution: integration merge).
R3-GEN-SELECT-ACCEPT adds the explicit ``generation_pipeline.acceptance`` section (identity
metric report, automatic selection, 3600 s manual wait, no DINO client); the block is always
in the digest, so only the two profiles that declare it, dev and linux-h200, change and the
other seven are unchanged (attribution: tasks/R3_GEN_SELECT_ACCEPT_TASK.md, merge).
R3-GEN-PIPELINE adds the explicit ``generation_pipeline.admission.max_concurrent_heavy_stages``
and ``acceptance.max_identity_references_per_call`` / ``max_identity_extra_calls`` keys, and PM-1
adds the licence and attribution duty fields to the frozen reference bundle records (hash scope
of the generation bundle, not of any profile); only dev and linux-h200 declare the block, so only
those two pins change (attribution: tasks/R3_GEN_PIPELINE_TASK.md).
R3-GEN-PIPELINE attempt 2 adds ``generation_pipeline.store.interruption_policy`` (decision
245) and ``admission.max_prompt_characters`` (F2); only dev and linux-h200 declare the block, so
only those two pins change again (old/new: tasks/R3_GEN_PIPELINE_TASK.md, attempt 2).
The integration merge of KNOWLEDGE-EMBED-TEXT after SELECT-ACCEPT recomputes dev and
linux-h200 from the merged settings: both carry the INT keys and the new
``knowledge.index.text_projection`` block, which is in the digest; the other seven pins are
unchanged (attribution: integration merge).
R3-GEN-CORRECT adds the explicit ``generation_pipeline.correction`` block (mode off) to the dev
profile only; the field is omitted from dumps while absent, so linux-h200 and the other seven pins
are unchanged (old 421dfb64..., new 885595b8...: tasks/R3_GEN_CORRECT_TASK.md).
R3-CLAUDE-ESCALATION (decision 236) adds the required, disabled ``claude.escalation`` block;
only dev and linux-h200 carry a ``claude`` block, so only those two pins change (old/new:
tasks/R3_CLAUDE_ESCALATION_TASK.md). Its attempt 2 (decisions 241, 242) sets the daily share
to 10 and adds ``claude.escalation.disagreement_directory`` in the same two profiles; those
two pins change again (old/new: the same task file, a2).
The integration merge of CLAUDE-ESCALATION into INT recomputes dev and linux-h200 from the
merged settings (both sides' keys); the other seven pins are unchanged (attribution:
integration merge).
R3-GEN-ENHANCE-DEADLINE (decision 250b) replaces vlm.enhancement.timeout_seconds 60 with the
static budget 300, declares vlm.enhancement.deadline_margin_seconds 30 and raises the
linux-h200 generation enhancement stage deadline to 360; only dev and linux-h200 are pinned
and carry these keys, so only those two pins change (old/new:
tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md).
R3-GEN-RESUME (decision 246) adds the explicit ``generation_pipeline.store.max_resumes_per_job``
key (2); only dev and linux-h200 declare the generation block, so only those two pins change
(old/new: tasks/R3_GEN_RESUME_TASK.md).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

from image_correction.config import load_runtime_settings
from image_correction.reviewed_authorizations import runtime_config_sha256

ROOT = Path(__file__).resolve().parents[2]

EXPECTED_PROFILE_DIGESTS = {
    # Re-pinned for 9eef356c (R3 GPU batch run 2: SDXL evidence paths and hashes rebound in
    # dev.yaml, no other change); the previous digest 15de59d2... is the pre-rebind file.
    # Re-pinned again at the R3-PLANNER-CONTRACT merge (planner repair setting added to the
    # Claude roles; 7374f49e... and db715567... are the pre-merge dev and H200 digests) and at
    # the R3-QUANTITY-CAPS merge (AUTO-ADD and placement count caps removed, decision 278;
    # 257c762c..., 8156246c... and a424cf45... are the pre-merge digests of these three), and
    # for R3-FIX-282-B (generator batch blocks, n.max removed, keyword script allowlist;
    # 67722571... and 225bf115... are the pre-change dev and H200 digests), and again for its
    # attempt 2 (batch.measured_binding_sha256 added; d58e3ce8... and 22c25fdd... are the
    # attempt-1 dev and H200 digests), and for R3-REF-VERIFY (reference_verification block,
    # decision 285c; 73074db1... and 52516a0a... are the pre-merge dev and H200 digests).
    "configs/dev.yaml": "13943e43eb79a534d706f3e7d53d7fa5b252309d07f940dd2bba68d3ecd2ed24",
    # Re-pinned for R3-H200-PROFILE a2 and its decision-271 follow-up: unqualified Klein and
    # Qwen Images Edit routes, Qwen generation and edit on one SGLang service, reference cap 2
    # (676c0444... is the pre-profile file).
    "configs/linux-h200.yaml": "30bebd60822abbf1e3105a0722535cc2f78de8d0016a7664c5cca5c4172cb3d9",
    "configs/services/correction.example.yaml": (
        "d117f2a1f6f9849f85bf1aa750ef12904826fbe84a5ebf848ec4b74b1e080085"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "9df7d001930dd1a72b6433c41ab3f32a8a6ab4675794316cdbdf8cdedcef1be6"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "9fde4841f8d26ba2194b82d83508a2c1cd93bbce5ffeba3cbd90cf91fdcd26c5"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "960ba2a9bd23fc2f71fc914f4c763f5125447558dd881be889eb5dcd42982831"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "0a1a594975df144504b4175c39a3b5db4924e71d168d71acf99800012cb0ba12"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "9082afc7cd49f610968790272e7e62564fae4066bc7a96481d1f0a43ba65b488"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "2d1047356d3950bafa59347dfb510c82ec80f31cdc2fc07c1e7ba8a5f4de1009"
    ),
}
# Base bytes of the existing gate fixtures (no automatic reference stage composed).
BASE_EDIT_BUNDLE = "22ec156ea23c75cb67ffe9007307f6edb7f2cb3ec2182a7b52cdb45fabf02cbb"
BASE_EDIT_OUTCOME = "9ae0aca7fed0347ebce97450835188ff7cb02e4a6970473561a3568d9d36124f"
BASE_NO_OP_OUTCOME = "c620daec0630132d445257fec824bd2001ac559d68182a9488ce11c1b17f5fe0"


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


def test_the_sglang_profile_loads_with_its_runtime_specific_prompt_contract() -> None:
    # The SGLang example was a noncomposable placeholder until the VAST-READY a2 prompt
    # contract; it is deliberately outside the pinned digest set above.
    name = "configs/external-sglang-qwen-image-2-1.example.yaml"
    assert name not in EXPECTED_PROFILE_DIGESTS
    images = load_runtime_settings(name, ROOT).settings.editor.openai_images
    assert images is not None and images.qwen_prompt_contract is not None
    assert images.qwen_prompt_contract.algorithm_revision.endswith("sglang-v1")


@pytest.mark.asyncio
async def test_off_mode_gate_bytes_equal_the_base_bytes(tmp_path: Path) -> None:
    edit = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert edit.review_bundle is not None
    assert _sha256(edit.review_bundle.model_dump_json()) == BASE_EDIT_BUNDLE
    assert _sha256(edit.model_dump_json()) == BASE_EDIT_OUTCOME
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert _sha256(no_op.model_dump_json()) == BASE_NO_OP_OUTCOME
