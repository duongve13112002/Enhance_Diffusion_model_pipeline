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
R3-FIX-282-A re-pins all nine profiles and the edit-bundle and edit-outcome gate pins; the
one-line reason of each is beside its pin (old/new: tasks/R3_FIX282_EDIT_TASK.md, attempt 2).
R3-COUNT-SAME-TARGET adds the required ``correction.support_preview.same_instance_min_overlap``
(0.5) to every correction profile, so the nine pins are recomputed with this test's own
function (tasks/R3_COUNT_SAME_TARGET_TASK.md).
R3-KB-IMPORT adds the required ``knowledge.index.lexical_form`` (``unicode61_v1``),
``lexical_column_weights`` ({exact: 1.0}) and ``rights_class_uses`` ({}) keys; the eight pinned
profiles with a knowledge block change and correction.example is unchanged (old/new:
tasks/R3_KB_IMPORT_TASK.md).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

from image_correction.config import load_runtime_settings
from image_correction.reviewed_authorizations import (
    _canonical_json,
    runtime_config_sha256,
    runtime_settings_identity_payload,
)
from tests.support.vl_binding_history import revert_vl_binding_payload

ROOT = Path(__file__).resolve().parents[2]

# R3-CONFIG-EFFECT-FOLLOWUP Batches 1-3 (decision 354): dead and restating keys removed from
# the schema (execution/segmentation pins, Claude max_attempts_per_call, ...), so all nine
# pins are recomputed with this test's own procedure. Pre-change digests in entry order:
# d1e47818, 2e62d2ad, 02942b66, a13800d2, a39f7b4f, 21de4e45, a8290e09, 75302ee5, 8aa71511.
# Batch 4 (Q2): server_workers, offline-load pins, recovery_policy and retry_ambiguous_outcomes
# become safety-bound source constants, so all nine pins are recomputed again. Pre-change
# digests in entry order: e71b1f57, 57787922, cfd440e7, 4db51b32, 5f517b82, e06f1f24,
# cd68a5bc, b9dc85c4, b38af4d4.
# Merge of r3-batch-20261011 (R3-KB-IMPORT knowledge.index keys) into the follow-up branch:
# the eight pins with a knowledge block carry both the added and the removed keys, so they are
# recomputed from the merged settings; correction.example has no knowledge block and keeps its
# pin. Follow-up-branch digests in entry order (dev first, correction.example skipped):
# eed7a5c9, 70b5ac72, 63b9b69e, fb46377d, 82deb790, a2f397d9, b21f536a, 6111d5b0; kb-import
# branch: c851553e, 419f2ecc, 71f525fb, 0a4dfbe6, d90c860c, 65948e96, 4d4c5de4, 884babc9.
# Batch 5 (decision 369): the FLUX generation guidance_mode key becomes the artifact-bound
# FLUX_GUIDANCE_POLICY, so the four pins whose profile declared it are recomputed. Pre-change
# digests in entry order: 6dcf3f80 (dev), 197e23ca (linux-h200), 5d7c1eb9 (r1-c06),
# d6d8e31d (r1-private-flux).
# R3-SERVICE-RESOURCES B1 (decisions 364, 366, 371, 373): all nine pins are recomputed with this
# test's own procedure. They were already stale at base a0b43de8: the S4 commit b19684c3 added
# the required ``scaling`` block to every committed profile without refreshing them, so this
# re-pin absorbs S4's change as well as B1's (correction.example moved with S4 only; B1 did not
# change it). Old pin -> real digest at a0b43de8 -> new pin, in entry order: dev 223b23d1 ->
# 12a572eb, linux-h200 193d2861 -> 4a1dd215, correction.example 047f4d09 -> 12a8bd9a (unchanged
# by B1), klein-9b 08450b40 -> 0b36f8c9, klein 659e1e1a -> 3031c7f2, r1-c06 8c447ff6 ->
# 4218adb0, r1-gemini e4d169d3 -> 1f4493ad, r1-private d7ab44dc -> 7bebeeda, r1-white-mug
# 4c831e6a -> bc928ae8.
# R3-CONFIG-EFFECT-FOLLOWUP Batch 6 (decisions 315, 354, 364(3)): the legacy ``retrieval`` block
# (with its source defaults) leaves the settings dump, and ``knowledge.api.server_workers``,
# ``knowledge.embedding_service.server_workers``, ``knowledge.embedding.allow_download`` and
# ``knowledge.store.failed_import_blob_policy`` leave the knowledge block, so all nine pins are
# recomputed with this test's own procedure. Pre-change digests in entry order: f492e35f (dev),
# 436add65 (linux-h200), e2cc7800 (correction.example), 0e0ccfa1 (klein-9b), 9f52bb94 (klein),
# 79a31162 (r1-c06), dbcca42c (r1-gemini), d988bb46 (r1-private), 070334d9 (r1-white-mug).
# R3-RESIDUAL-P3 (decision 476): every digest below moved by the cap keys only,
# ``execution.max_extra_vlm_calls`` 1 -> 3 and, in dev and linux-h200,
# ``generation_pipeline.correction.max_extra_vlm_calls`` 1 -> 3. Proof: setting those values
# back to 1 reproduces the previous pins for all nine profiles.
# R3-PLACE-502 (decision 502) on top of R3-CONFIG-499: only the three profiles with automatic
# review moved (dev, linux-h200, correction.example), by exactly the required
# ``correction.review.automatic_add.post_edit_verification`` block (pass_policy and verifiers).
# Proof: deleting that one key from the resolved identity payload reproduces the previous pins
# (a6497701 dev, 7a399e1c linux-h200, b84af98b correction.example); the other six profiles have
# no automatic review and keep their pins.
# Integration merge 2026-10-29 (R3-FEATURES-E1 on top of R3-CONFIG-499 and R3-PLACE-502): five pins
# moved, by the E1 keys only: ``reference_long_side`` (``generation_pipeline.reference_send`` in
# dev and linux-h200; the Images Edit binding in linux-h200, klein-9b, klein and r1-private) and,
# in dev and linux-h200, the declared-off ``generation_pipeline.request_images``, ``place_identity``
# and ``variant_selection`` blocks. Proof: deleting those keys from each resolved identity payload
# reproduces the previous pins for all nine profiles (dev f5b06d7a, linux-h200 6c5598ca, klein-9b
# c6db0151, klein 0fb65342, r1-private 400a5adf); the other four profiles keep their pins.
# T-R259 (R-259, decision 512): all nine pins moved by the required ``policy.change_kind_ceiling``
# and, in dev and linux-h200, ``generation_pipeline.correction.permissions.change_kind_ceiling``
# alone. Proof: deleting those two keys from each resolved identity payload reproduces the
# previous pins for all nine profiles (dev 023de00a, linux-h200 d7b6d994, correction.example
# c369369b, klein-9b 33212e4f, klein f9a5d612, r1-c06 77115c55, r1-gemini e6f97962, r1-private
# 13388a02, r1-white-mug 47476dc8); recomputed with this test's own procedure.
# T-AUTO-GAPS D1 (R-260, R-070): all nine pins moved by the required ``correction.clarification``
# block (``enabled: true``, ``max_question_characters: 200``) alone. Proof: deleting that one key
# from each resolved identity payload reproduces the previous pins for all nine profiles (dev
# d3ba898f, linux-h200 702a694f, correction.example 45a1d69a, klein-9b 97d5a959, klein 5fbd5f56,
# r1-c06 19c47965, r1-gemini aa3433f9, r1-private a093483e, r1-white-mug 92cc9863); recomputed with
# this test's own procedure (``runtime_config_sha256`` of ``load_runtime_settings``).
# MERGE-1029d: every merged pin carries both required blocks, ``correction.clarification``
# (D1+D2) and ``correction.global_structure`` (B1). Deleting both reproduces the common-base pin
# (the previous digests named in these comments), deleting only ``global_structure`` the D1+D2
# pin and deleting only ``clarification`` the B1 pin; checked for all 24 pinned keys of this suite,
# test_call_limit_null and test_vlm_provider_neutral (tasks/R3_AUTO_GAPS_TASK.md).
EXPECTED_PROFILE_DIGESTS = {
    # Decision 566 (T-VL-EMBED): the user's dense gate ``knowledge.auto_bundle.min_dense_cosine``
    # 0.75 -> 0.42 moved the eight profiles with the VL-2B knowledge engine alone (dev was
    # 176cfa2b..., linux-h200 4141e347...; correction.example has none and keeps its pin); the
    # tables below rebuild the older pins with 0.75 put back (tests/support/vl_binding_history.py).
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
    # decision 285c; 73074db1... and 52516a0a... are the pre-merge dev and H200 digests), and
    # at the R3-FIX-282-A merge (count_reading/multi_kind/context keys, FLUX-only order (280),
    # planning 720 s, rounds 2, plural cap 128 (D5); 13943e43... and 30bebd60... are the
    # pre-merge dev and H200 digests), and for R3-GPU-ROUND-3 (FLUX images-edit, service and
    # HTTP evidence rebound to runs/r3-gpu/20261012-132720; 256cb31c... is the pre-rebind file).
    # R3-HAIKU-ESCALATION (decisions 293-296): per_request.repair_attempts,
    # generation_pipeline.admission.default_allow_cloud and the 8 GB day share 15 (41adbd8d... is
    # the pre-change digest).
    # R3-HAIKU-USD-BUDGET: the usd_budget block (3b69b255... is the pre-change digest).
    # R3-TOKEN-CONFIG (decisions 298a, 299a): every output-token limit 8192, planner
    # max_attempts and Gemini fallback max_output_tokens declared, context_size 28672
    # (d4ab34dc... is the pre-change digest); the other eight pins change for the same keys.
    # R3-COUNT-REMOVE: review.automatic_count_removal (251ca295... is the pre-change digest).
    # R3-MASKFREE-ROUTES (decision 299c): placement_mode_by_route and the editor_placed block
    # (ae10b15e... is the pre-change digest).
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (38726864... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (64b4e138... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (0a66a66f... is the
    # pre-change digest).
    # R3-COUNT-ROUTES slice 2a (decision 316(3), R-256): claude.approved_model_ids and
    # claude.escalation.roles.count (30fe0182... is the pre-change digest).
    # R3-POLICY-CHOICES (decisions 319-321): optional check/violation policy, planner chain,
    # counted transport retries, approved Gemini models, generation permissions and the
    # residency/warm-pool keys (execution, segmentation, editor); merged with R3-COUNT-ROUTES
    # (count_verification block, relative_count_method moved), so all nine pins are recomputed
    # from the merged settings with this test's own procedure (cc3ff20e... is the batch-branch
    # digest, c491946... the policy-branch digest).
    # Batch sync (R3-SERVICE-RESOURCES with r3-batch-20261011): the merged profile carries both
    # the batch keys (generator output_geometry, retrieval.name_numerals) and the branch keys
    # (scaling, resources); 439970f5... is the branch-only digest.
    # Concept-retrieval sync (R3-CONCEPT-RETRIEVAL, decision 372): adds claude.escalation.roles.
    # concept_card (off) and the concept_cards stage binding on top of the batch digest
    # (ea095636... is the batch-only digest; e3a3b157... the concept-branch digest before the sync).
    # R3-MERGED-VLM M1: the merged_vlm block (mode off) in all nine profiles; the pre-change
    # digests in entry order are c3fb90f4, 87f3e51a, 12a8bd9a, eac59c8f, 8ca56aa1, 42e42a08,
    # bc791bd6, 273986a4, 7743abe1 (each pin changed by the block alone).
    # R3-MERGED-VLM M3a fix round 1: merged_vlm.reference_leak_min_span_bytes (24) in all nine
    # profiles (the M1 digests in entry order are 545f57b9, eed66105, b017392d, 6f58cff1,
    # ea1dcfc9, 45ebde3a, 892ac134, 575e3569, d6bc318b; each pin changed by the key alone).
    # R3-ALWAYS-IMAGE B4b (decision 378, example E6): correction.region_replan_max_attempts: 1 in
    # all nine profiles; its pre-change digests are the same M1 list.
    # Merge of r3-batch-20261011 (B4b) into the merged-VLM branch: the nine pins carry both keys
    # and are recomputed from the merged settings. Stripping both keys from the identity payload
    # reproduces the M1 digests above; stripping only the re-plan key reproduces the M3a pins
    # (dev 225684d5, linux-h200 658fd0b0, correction.example 701aa6bb, klein-9b 1bde969e, klein
    # f7b6e472, r1-c06 8d96372a, r1-gemini f67f47d3, r1-private cd799f1f, r1-white-mug 4f585eb3)
    # and only the leak key the B4b pins (c132059d, 11a06664, 9e60c264, 1f9ea173, 0c6692d5,
    # 64aa0c8b, 3c4de607, a012cab4, b9bcfa8c).
    # R3-MERGED-VLM M3c: merged_vlm.edit_check_timeout_seconds (15.0) in all nine profiles; each
    # pin changed by the key alone (pre-change digests in entry order: 110dbc61, a9702c44,
    # 5a17c9cd, 27839075, e9a4d1e8, 063a6657, c6b4fcc2, 13f43631, 95a5f9bd).
    # R3-MERGED-VLM M4: claude.escalation.roles.merged_vlm (off) added to dev and linux-h200;
    # only those two pins change (175e6559... and 99fc429f... are the M3c digests) and the
    # other seven pinned profiles are unchanged.
    # R3-HAIKU-ARM (decision 412): roles.merged_vlm_primary (off) and the all-null
    # claude.primary_vlm_arm block added to dev and linux-h200 only (f492e35f... and 436add65...
    # are the M4 digests); the other seven pinned profiles are unchanged.
    # Merge of r3-batch-20261011 (HAIKU-ARM) into CONFIG Batch 6: dev and linux-h200 carry both
    # changes (Batch 6-only pins b34018f1... and 076c88ab...; HAIKU-ARM-only 055ef832... and
    # df0bba42...); both pins recomputed from the merged settings with this test's procedure.
    # Merge of r3-batch-20261011 (CONFIG Batch 6) into R3-SERVICE-RESOURCES S1: all nine pins
    # carry the S1 root `signals` block on top of the batch keys; recomputed from the merged
    # settings (the batch-only pins are 9833ebeb..., 1e61967b..., fa5c75d6..., 8b52f3f4...,
    # 8c1a0563..., 43106be9..., b6d4c94c..., 630446b5..., 0a8f1b48... in entry order).
    # Merge of r3-batch-20261011 (S1, B4) into R3-SERVICE-RESOURCES B3: all nine pins carry the
    # B3 resource keys on top of the batch; recomputed from the merged settings (the batch-only
    # pins are df5a5a0b..., d3398aa0..., ec851f47..., 081186f5..., b9f44700..., fbe4ca2d...,
    # e56590b4..., e54be201..., 59be0b4f... in entry order).
    # Merge of r3-batch-20261011 (B3, B4) into R3-SERVICE-RESOURCES S2: all nine pins carry the
    # S2 `scaling.drain_deadline_seconds` on top of the batch; recomputed from the merged settings
    # (the batch-only pins are bd9fc58d..., ff952182..., 19a4dbf5..., e50c2064..., 337c8ed5...,
    # a92704a1..., 7512256f..., 547ba7d5..., c33b9c60... in entry order).
    # R3-SERVICE-RESOURCES S5: the explicit `vision.backend: null` key (attached-backend
    # sizing, null for managed and external) in all nine profiles; the S2 pins in entry order
    # are 7668ff21, 64848bfa, 8581539f, 4421a474, add737a0, a367600f, 6d88df18, 2dc21d20, 45c05f56
    # (each pin changed by the key alone).
    # R3-SERVICE-RESOURCES S3 (decisions 371, 413): every client section carries `endpoints` and
    # `dispatch` instead of `base_url`; the pins of the batch with S3 but without the S5 key were
    # 743ea0a0, 75328334, f2069e17, bd6d215d, f93cf24f, 2eaf47a4, 108ca591, b629117f, 40bcb9dc
    # in entry order.
    # S5 integration with S3: S3 (branch r3-batch-20261011) was merged into S5; all nine pins carry
    # both the S5 `backend` key and the S3 keys, recomputed from the merged settings with this
    # test's own procedure.
    # R3-SERVICE-RESOURCES S6 (decisions 371, 418): scaling.workload_class, scaling.min_replicas
    # and scaling.idle_period_seconds in all nine profiles (latency_gated, 1, 300); each pin
    # changed by these three keys alone and was recomputed with this test's own procedure
    # (runtime_config_sha256 of load_runtime_settings). Pre-change digests in entry order:
    # 46e2ef89 (dev), cf9aaf80 (linux-h200), feb70d7b (correction.example), c06ad55f (klein-9b),
    # ee14c0d9 (klein), 0d275998 (r1-c06), d74eb060 (r1-gemini), afb6db58 (r1-private),
    # 1617b7ce (r1-white-mug).
    # R3-EMBED-LOOPBACK (decision 426): the knowledge embedding moves to the external server-owned
    # loopback block (dev and linux-h200 only among the pinned profiles); the other seven pins are
    # unchanged. Recomputed with this test's own procedure; the pre-change digests are 9affdec1...
    # (dev) and fc07dad8... (linux-h200).
    # R3-BUNDLE-TTL: knowledge.auto_bundle.max_age_seconds 3600 -> 7800 (job deadline 7200 s +
    # 600 s margin); the dev pin changed by this value alone (9affdec1... is the pre-change digest).
    # R3-BUNDLE-TTL fix round 1: knowledge.auto_bundle.deadline_margin_seconds 600 (new required
    # key) and min_rights_validity_seconds 3600 -> 7800 (4725f785... is the previous digest).
    # Every other pinned profile below changed by the margin key alone: the digest with the key
    # removed equals its previous pin (recomputed with this test's own procedure).
    # Batch 1 merge (2026-10-21): dev and linux-h200 carry both the loopback and the bundle-TTL
    # keys, recomputed from the merged settings with this test's own procedure (329a1560... and
    # 3820a9de... are the loopback-only digests; b1a80718... and 081a9cf7... the TTL-only ones).
    # Batch 4 merge: generation_pipeline.reference_send and the Images Edit
    # reference_size_policy (213e7e1b... is the pre-batch digest; every pin below moves only by
    # these two required keys).
    # R3-Q2-PARSERS (decisions 449, 452): reference_verification.reply_excerpt_bytes (dev,
    # linux-h200) and merged_vlm.reply_excerpt_bytes (all nine), 512; each pin changed by these keys
    # alone (pre-change digests, entry order of the pins below: 2db55301, 8cd87711, 680548b1,
    # f0fc37bf, 7c878e8a, ae975bf1, 63e83053, cf784144, 0d05a0c4).
    # R3-VLM-NEUTRAL R1 (decisions 456, 457): verification.provider_id local|claude and the new
    # verification.attesting_providers change all nine pins by these two keys alone (2baba5bf... is
    # the pre-change dev digest; test_vlm_provider_neutral.py proves the change is only these keys).
    # R3-CONFIG-CLEANUP A1 fix round 2 (decisions 457, 461): claude.escalation.primary_vlm_arm.
    # granted_roles (null in these two profiles) enters the dump on top; removing that leaf gives
    # the VLM-NEUTRAL pin (5f6568c4... dev, 5edea809... linux-h200). Reverse check: restoring
    # verification.provider_id "qwen" and dropping attesting_providers gives the A1 pin
    # (cfd6097c... dev, 3cd558d2... linux-h200). Both checked with this test's procedure
    # (MERGE-VLMN, tasks/R3_CONFIG_CLEANUP_TASK.md).
    # R3-VLM-IMAGE-TRANSFER (run 439): the required vision.image_transfer block in all nine
    # profiles and claude.image_transfer in dev and linux-h200; every pin changed by these keys
    # alone (pre-change dev 2db55301..., linux-h200 8cd87711..., klein-9b f0fc37bf..., klein
    # 7c878e8a..., r1-c06 ae975bf1..., r1-gemini 63e83053..., r1-private cf784144..., r1-white-mug
    # 0d05a0c4..., services/correction.example 680548b1...).
    # Decision 465: the 2026-11 Claude USD month key in dev and linux-h200; both pins changed by
    # this key alone (pre-change dev 1fd749e0..., linux-h200 3c5f3a84...).
    # Merge of 56b41863 into R3-CONFIG-CLEANUP: both sides' keys are in the merged profiles, so
    # all nine pins are recomputed with this test's own procedure (ours before the merge: dev
    # 4e22b72d..., linux-h200 9aacd330...; root: dev 42126f50..., linux-h200 7787c1bd...).
    # Merge of root 84d244db (R3-GEN-SIZE-REF, decisions 467, 470: the required
    # generation_pipeline.output_size block): pins recomputed again (cleanup dev 69fbea98...,
    # linux-h200 b8cd5776...; root dev 13f041e8..., linux-h200 94332bfb...).
    # R3-REFVERIFY-V02: the required retrieval.reference_verification.template_id
    # (generation_reference_verify_v02) is the only cause of the change. Dropping that leaf from
    # the identity payload gives the previous pins exactly (dev 52a50006..., linux-h200
    # 7409ad32...), computed with this test's own procedure.
    # R3-REFVERIFY-B (decisions 454, 477): the required reference_verification.provider_id and
    # max_refills_per_concept are the only cause; the previous pins were dev 549d0ec7... and
    # linux-h200 62710127... (test_vlm_provider_neutral.py drops both leaves and reproduces the
    # earlier pins).
    # Integration merge 2026-10-23 (decision 488): R3-REFVERIFY (e59e140d... dev, ac61d337...
    # linux-h200) plus R3-RESIDUAL-P3 (f2e256f9..., e4c8b269..., computed before the refverify
    # leaves) are both in the merged tree; the pins below are recomputed with this test's own
    # procedure (R3-OBJECT-FIT's disabled block is omitted from the identity payload).
    # R3-VLMN-R3 A4 (decision 479): vlm_diagnostic.max_total_image_bytes 20971520 -> 20000000 (the
    # API's "20MB" read as decimal); dev pin recomputed (52a50006... is the pre-change digest).
    # R3-VLMN-R3 A4 follow-up (decision 479): the required `trust_env: false` in the
    # editor.gemini, requirement_planner.gemini_fallback and vlm_diagnostic blocks moves all nine
    # pins (old -> new, entry order: dev c60b4041 -> 9142548e, linux-h200 7409ad32 -> 36487d9d,
    # correction.example 10a9b98b -> a54b60db, klein-9b a203ca60 -> 53107b30, klein da8a0f2b ->
    # 65f97c99, r1-c06 a166a55b -> 4c113501, r1-gemini 4321e708 -> e97bb9c7, r1-private
    # 018e22e5 -> a2c9df1d, r1-white-mug 166ec484 -> ef819479).
    # Integration merge 2026-10-23, second round (decision 488): the vlmn keys above on top of the
    # first-round merge (842a0cc3... dev, e9763611... linux-h200); the nine pins are recomputed
    # with this test's own procedure (merged vs the first-round tree: only the vlmn keys moved).
    # T-CFG (decisions 498, 499): permissive rnd_noncommercial class map and the labelled
    # partial result (bddd5d73... is the previous digest).
    # Integration merge 2026-10-29 (R3-FEATURES-E3): the required ``generation_pipeline.likeness``
    # block (decision 342; block_named_persons false, no names) is the only change; 69c84d61...
    # is the previous digest. Proof: deleting that key from the resolved identity payload
    # reproduces it.
    # T-PLACE-NA (decision 502): the required ``post_edit_verification.not_applicable_kinds`` key
    # moved the three profiles with an automatic_add block (f5b06d7a... dev, 6c5598ca...
    # linux-h200, 3b29aad4... correction.example are its pre-change digests on the T-PLACE-NA
    # branch). Merged with E1, T-F4 and E3 the pin is recomputed with this test's own procedure;
    # deleting that one key from the resolved identity payload reproduces the pre-merge digest
    # (23268879... dev, checked).
    # T-E2f QA fix (decisions 315, 514): the required ``generation_pipeline.model_memory_pass``
    # block (mode off) is a change of its own; 023de00a... is the previous digest. Proof: deleting
    # that key from the resolved identity payload reproduces it (test_vlm_provider_neutral).
    # T-R259 (decision 512): see the comment above the table; 023de00a... is the previous digest.
    # R3-AUTO-B1 (R-028, decision 512): the required ``correction.global_structure`` block (eleven
    # pixel-metric parameters) moves all nine pins with the D1
    # ``clarification`` block (d3ba898f... is the previous dev digest, before both).
    # Proof: deleting that key and ``clarification`` from each resolved identity payload
    # reproduces the previous pin of every profile below (recomputed with this test's own
    # procedure).
    # MERGE-E1-SYNC: the pin carries the E2f block and all root blocks (change-kind ceilings,
    # ``clarification``, ``global_structure``). Deleting all of them reproduces 023de00a...; only
    # the root blocks, the E2f pin 7d16c9cc...; only ``model_memory_pass``, the root pin
    # b694449e... (tasks/R3_FEATURES_E_TASK.md, Integration merge E1-SYNC).
    # T-RETRIEVAL-UNTRUSTED (decisions 531, 532): the required ``generation_pipeline.retrieval.
    # untrusted_ledger`` block (mode on) is a change of its own; 10eed5ea... is the previous
    # digest (UNTRUSTED_BLOCK_PREVIOUS below; deleting the key reproduces it, checked).
    # Decision 540 (T-PLANNER-EFFORT): the per-role ``claude.role_inference`` table, the
    # ``claude.thinking_evidence`` block and ``claude.max_output_tokens`` 16384 are a change of
    # their own (4122aece... is the previous digest; test_vlm_provider_neutral's dev+bare digest
    # is the same payload and its test reverts exactly those keys and reproduces 4122aece...).
    # T-AUDIT-NEUTRAL (decision 555): all nine pins moved by the two required
    # ``requirement_planner`` leaves ``audit_provider_id`` and ``audit_failure_capture`` alone;
    # AUDIT_LEAVES_PREVIOUS below holds the pins before them (dev b6109fa4...).
    # T-VLM-GAPS-1A (decision 555 part 1A): the required ``vlm.enhancement.provider_id`` leaf
    # (``local``) moved all nine pins alone; ENHANCEMENT_PROVIDER_PREVIOUS below holds the pins
    # before it (dev 8e415198...).
    # T-VLM-GAPS-1A fix round 1 (decision 457, review A-F5): the required
    # ``vlm.enhancement.gemini_max_calls_per_job`` and
    # ``correction.references.judge_max_calls_per_job`` leaves (explicit ``null``) moved all
    # nine pins alone; LIMIT_LEAVES_PREVIOUS below holds the pins before them (dev 9ce1b288...).
    # T-VLM-GAPS-1B (decision 555 part 1B): the required ``generation_pipeline.retrieval.
    # reference_verification.max_calls_per_job`` (``null``) and the ``sam_concept`` row of
    # ``claude.role_inference`` moved dev and linux-h200 alone (the other seven profiles carry
    # neither a generation pipeline nor a Claude block and keep their pins);
    # GAPS_1B_PREVIOUS below holds the pins before them (dev d9cc3eac...).
    # Integration T-MERGE-VL (vl-embed into the 1A/1B batch): the eight profiles with the VL-2B
    # knowledge engine carry both sides' keys, so each pin is the combined value (correction.
    # example has no engine and keeps its pin). Dropping ``image_channel``, the engine binding and
    # the 0.42 gate reproduces the batch pin (dev ea5c6f3e...); dropping the 1A and 1B leaves
    # reproduces the vl-embed pin (dev 99728286...); the older tables below drop both groups
    # (proof: tasks/R3_VL_EMBED_TASK.md, "Integration into the batch").
    # Decision 567 (R-267): the three required ``generation_pipeline.admission.prompt_text_hold_*``
    # keys moved the two profiles with a generation pipeline alone (dev was c6a8cefd..., linux-
    # h200 117d33e4...; PROMPT_TEXT_HOLD_PREVIOUS below, proved by deleting the three keys).
    # T-FOLD-RISKS (decision 562): the required ``requirement_planner.edit_fold_check`` leaf
    # (``off``, 60 s) moved all nine pins alone; FOLD_CHECK_PREVIOUS below holds the pins before
    # it. Integration T-INTEG-1106: fold-risks and test-ui each pinned their own tree, so the
    # combined values are recomputed with this test's own procedure (0051bbf9... dev is the
    # pre-fold combined pin, f307d16f... the fold-risks-only pin; digest table in
    # tasks/R3_INTEG_1106_TASK.md).
    "configs/dev.yaml": "5148dea9038fd77e691aed3eb83bb799fead539ee482654cc3f9e51453b7cea9",
    # Re-pinned for R3-H200-PROFILE a2 and its decision-271 follow-up: unqualified Klein and
    # Qwen Images Edit routes, Qwen generation and edit on one SGLang service, reference cap 2
    # (676c0444... is the pre-profile file); R3-FIX-282-A adds count_reading keys, rounds 2,
    # plural cap 128 and SDXL deterministic_composite (203a).
    # R3-HAIKU-ESCALATION: the same two new keys (repair_attempts 0, default_allow_cloud false);
    # the H200 escalation stays off with a day share of 10 (acde656d... is the pre-change digest).
    # R3-HAIKU-USD-BUDGET: the usd_budget block (a86d59a9... is the pre-change digest).
    # R3-COUNT-REMOVE: review.automatic_count_removal (1ac4a6dd... is the pre-change digest).
    # R3-MASKFREE-ROUTES (decision 299c): placement_mode_by_route and the editor_placed block
    # (831aa7f5... is the pre-change digest).
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (3acac2ab... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (a4c4ffde... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (b941b85e... is the
    # pre-change digest).
    # R3-COUNT-ROUTES slice 2a: approved_model_ids and roles.count (7894673d... is the
    # pre-change digest).
    # Batch sync: the same union of batch and branch keys (c55633fb... is the branch-only digest).
    # Concept-retrieval sync: roles.concept_card (off) on top of the batch digest (a4b71c54... is
    # the batch-only digest; 3fad574a... the concept-branch digest before the sync).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (fc07dad8... is the previous digest).
    # Batch 1 merge: loopback plus bundle-TTL keys (see the dev comment above).
    # Batch 4 merge: reference_send and reference_size_policy keys (9bbf68dc... is the previous).
    # VLM-NEUTRAL R1 keys and the A1 granted_roles leaf, plus the image_transfer blocks and the
    # decision-465 2026-11 month key (see the dev comment above). Merge of 56b41863: neither
    # side's digest is right (ours 9aacd330..., root 7787c1bd...); recomputed with this procedure.
    # Merge of root 84d244db: recomputed (see the dev comment above).
    # Integration merge 2026-10-23: recomputed (see the dev comment above).
    # T-CFG (decisions 498, 499): as dev (0e32c701... is the previous digest).
    # R3-VAST-PREP T-F4 integration (decisions 218, 430, 483): the Qwen3.8-27B VLM selection,
    # scope trust_all and the 45 GB VLM budget key on top of T-CFG, T-PLACE and E1 (4ce0fe75...
    # is the r3-merge digest). Proof: reverting that selection in the identity payload
    # (test_vlm_provider_neutral._revert_h200_27b_selection) reproduces 4ce0fe75... exactly.
    # Integration merge 2026-10-29 (R3-FEATURES-E3): as dev, the ``generation_pipeline.likeness``
    # block alone (3ebc254f... is the previous digest; deleting the key reproduces it).
    # T-PLACE-NA (decision 502): as dev, the ``not_applicable_kinds`` key alone (eac80215... is the
    # previous digest; deleting the key reproduces it).
    # T-E2f QA fix: as dev, the ``model_memory_pass`` block (d7b6d994... is the previous digest;
    # deleting the key reproduces the E2f pin 5bd99613...).
    # T-R259: as dev (d7b6d994... is the previous digest).
    # R3-AUTO-B1: as dev, the ``global_structure`` and ``clarification`` blocks
    # (702a694f... is the previous digest).
    # MERGE-E1-SYNC: as dev (root pin f89e0dbd... without ``model_memory_pass``).
    # T-RETRIEVAL-UNTRUSTED: as dev, the ``untrusted_ledger`` block alone (485334e3... is the
    # previous digest; deleting the key reproduces it).
    # Decision 540: as dev (58370e75... is the previous digest).
    # T-VLM-GAPS-1B: as dev (c691729c... is the previous digest).
    # T-FOLD-RISKS and T-INTEG-1106: as dev (d75e61b9... pre-fold combined, 0477f16d... fold-only).
    "configs/linux-h200.yaml": "217d7f769e5c252de1a1ec5d0eb21847bbfa845d8ea5ba1f01b3ce522d58195c",
    # R3-FIX-282-A: count_reading keys, candidate window 1400 s for two rounds, plural cap 128.
    # R3-COUNT-REMOVE: review.automatic_count_removal (69dab9a9... is the pre-change digest).
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (b289d6c6... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (481a756a... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (f6aa1c97... is the
    # pre-change digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (51ca0193... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (45a1d69a... is the previous digest).
    "configs/services/correction.example.yaml": (
        "f6d1da0738e1d6599c81650059b7bc8c7be4557c62ca100f47389621270b5d15"
    ),
    # R3-FIX-282-A (D5): plural cap 128.
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (d303feca... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (026bc4ac... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (41621404... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (bf12d906... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (be0746b9... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (97d5a959... is the previous digest).
    # T-VL-EMBED attempt 3 (decision 560): the six in-process ``managed_local`` profiles below
    # moved from the pinned Qwen3-Embedding-0.6B engine to Qwen3-VL-Embedding-2B (family, model,
    # instruction, revision, snapshot path, dtype) and nothing else. Previous digests, 9b /
    # klein / c06 / gemini-planner / private-flux / white-mug: 73cecf9f... / 71c4a496... /
    # 16ee7022... / 757661fa... / 270bac33... / e7ce8574...; tests/support/vl_binding_history.py
    # reverts exactly those values to reproduce the older tables.
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "9eaa72299354210386bf5e28c77c6b6891b98eefc356005aec4a41ed3d66a8f0"
    ),
    # R3-FIX-282-A (D5): plural cap 128.
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (6e976745... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (3626dd9a... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (05c5d616... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (d09bf156... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (3d35eb76... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (5fbd5f56... is the previous digest).
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "50eb7be98b049d5d9f53175e9a19717e4ed6f72a44d52e784049ab1912c9b687"
    ),
    # R3-FIX-282-A: rounds 3 -> 1 (one edit per recorded route), plural cap 128.
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (e3bcf5c6... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (11e2448c... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (67d06f2b... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (f53e032f... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (ddade0ca... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (19c47965... is the previous digest).
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "6cf1cee4c5904920551c31f941fb9e45f6fc7816b69d3b9eea7d2fee41e0dcdc"
    ),
    # R3-FIX-282-A (D5): plural cap 128.
    # R3-COUNT-REMOVE: review.automatic_count_removal (e2318599... is the pre-change digest).
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (d85092a0... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (fe5bfda7... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (6f35ee97... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (a1709e0d... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (a045900b... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (aa3433f9... is the previous digest).
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "7ffd43532b171afddcdea456ef135c622ac35e09ad757f0b310c284553b9a7e2"
    ),
    # R3-FIX-282-A: candidate window 1400 s for two rounds, plural cap 128.
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (209e4582... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (4fd3e294... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (6f071bf9... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (bda3fdcd... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (6c371438... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (a093483e... is the previous digest).
    "configs/r1-private-flux-evaluation.example.yaml": (
        "01b436ca7b21d5384e4f497b928f460bab737127a59cbbc8f56e9ee3ecacb928"
    ),
    # R3-FIX-282-A (D5): plural cap 128.
    # R3-COUNT-REMOVE: review.automatic_count_removal (9c16a388... is the pre-change digest).
    # R3-EDIT-BATCHING (decision 301d): correction.edit_batching (5713f41d... is the
    # pre-change digest).
    # R3-EDIT-BATCHING a2 (R-248): edit_batching.max_passes removed (0f432579... is the
    # pre-change digest).
    # R3-METHOD-METRICS (decision 304): review.relative_count_method (fd6c85f7... is the
    # pre-change digest).
    # R3-BUNDLE-TTL fix round 1: deadline_margin_seconds (eaaecfbb... is the previous digest).
    # Batch 4 merge: reference_size_policy / reference_send keys (d96961cb... is the previous).
    # R3-AUTO-B1: the ``global_structure`` and ``clarification`` blocks
    # (92cc9863... is the previous digest).
    "configs/r1-white-mug-e2e.example.yaml": (
        "36f934b4024c11cbdae7b979d25f514bf852af9d64fc066291f2f9fea7ccae62"
    ),
}
# T-VLM-GAPS-1A (decision 555 part 1A): the pins before the required ``vlm.enhancement.
# provider_id`` leaf (``local``), which moved all nine pins above and nothing else. Deleting that
# leaf from each resolved identity payload reproduces these (the previous EXPECTED_PROFILE_DIGESTS).
ENHANCEMENT_PROVIDER_PREVIOUS = {
    "configs/dev.yaml": "8e41519859a792aea354da298bbbaf498784490464bfff921af545950eaec305",
    "configs/linux-h200.yaml": "8a70712b96e96fb1e61dc96e1594aa0b07dd203403df057ad8245a61536765f8",
    "configs/services/correction.example.yaml": (
        "faa03923bed862b0a35db60ed0bf48b3ff338bb63adcfe92fcb13301c36d927f"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "33119c8d6a953aa810da9f4b5c293508b95a18631af1677b4b3331c7a9e87490"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "d43f271a52f81f79d0f20fd277aaf33addeb589635fab2f9956baf93802b8b63"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "b789482ab70745af30b4be556e5cbbd31c566c150b52b8ca9cdfc7b200ccfaaf"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "1e3598c8aa5c53da10c4a0e31ff245bdd1417fe67e92dfdb7bdf62c4bf19c3a4"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "3e53be4132e7f2de2209b42b429fb446b07ef490a3b480c7f25d9dbb88f6f63c"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "d7bbacda07c2c9d1b2cf09aed607d457f15ca4bc65a03b901a49d73f2469ab5b"
    ),
}
# T-VLM-GAPS-1A fix round 1 (decision 457): the pins before the two required limit leaves
# ``vlm.enhancement.gemini_max_calls_per_job`` and ``correction.references.
# judge_max_calls_per_job`` (both ``null``), which moved all nine pins above and nothing else.
# Deleting both leaves from each resolved identity payload reproduces these.
LIMIT_LEAVES_PREVIOUS = {
    "configs/dev.yaml": ("9ce1b28807e1fd2d7f5611734367884447f59fa909cf04db9bcb513f929461fa"),
    "configs/linux-h200.yaml": ("153a7e4eab45ef15b6954ea2c5277ae27a7d241e4849868494cc43ae7fe1df83"),
    "configs/services/correction.example.yaml": (
        "4d314cfd31e9fa34b78789ebb82e69eced53dbd41e8406bcb5fc896596be6e49"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "9c23fea7853fe55e92199f610b1b84924987ae8d45c6e54db33cc8d7c9ae707c"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "6173e602ee41c31fb7f7cead2c09b41a4c49087a6add10852695d23a67539207"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "de02efb401d688efe1057107893ea4536725c9e230f056edab1c47aaff8a6ef5"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "259b719ca10545e244122555b22400369b9427b636e61008486ddfab943f8477"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "99da7fb29c95bd51491b54ee00978e6b71588caf336dd5a8113402af0cdb7a51"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "dc53cd5603e8785ed226d91fd6490f78d52fa1ca331348947af10eda8a299f21"
    ),
}
# T-AUDIT-NEUTRAL (decision 555): the pins before the two required ``requirement_planner``
# leaves ``audit_provider_id`` (``local``) and ``audit_failure_capture`` (disabled, a ``runs/``
# directory, a byte cap), which moved all nine pins above and nothing else. Deleting both leaves
# from each resolved identity payload reproduces these (the previous EXPECTED_PROFILE_DIGESTS).
AUDIT_LEAVES_PREVIOUS = {
    "configs/dev.yaml": "b6109fa4e646bf6e894d4e7fe2e3799665a2f639e2031a839bce16f011753789",
    "configs/linux-h200.yaml": "263614404d9f2d04d691cc2f60e6bad70c4913e90f8708381d1b7b751d987f18",
    "configs/services/correction.example.yaml": (
        "10ef980c05886bcdaa6148c6bcee33d3cac0cc3310ca402f3d25f3e8324a0ded"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "316d847fce6dea146ca8439db752078bf5c3244702b725054618bf0ab3ae864a"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "a74d028714d52139b2e73fc54a51e7c82533f1ec9d78e5fbf8622c584b93ef4f"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "ff5799728292925028e9a7ae54641fc5b2d7ed0dfe070e98e46b5b7dd584b59d"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "2f5f703f3d1a07aafb08645393b4fe591faacac3d085ecddea31b296b3778cbf"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "d543c1a01701bbb62271d9de1bdb8b7d53b801d44f42698bdcdd073f8944c6c0"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "7a127fe7c03152878f4c18f500b4028ad51eba50f78694f0c649c33a6e705155"
    ),
}
_AUDIT_LEAVES = ("audit_provider_id", "audit_failure_capture")


# T-VLM-GAPS-1B (decision 555 part 1B): the pins of dev and linux-h200 before the required
# ``generation_pipeline.retrieval.reference_verification.max_calls_per_job`` leaf (``null``) and
# the ``sam_concept`` row of ``claude.role_inference``, which moved those two pins and nothing
# else. Deleting both from each resolved identity payload reproduces these.
GAPS_1B_PREVIOUS = {
    "configs/dev.yaml": "d9cc3eac65779f821fa250d9ad373603ef294e029196e999858182c94cf31eb7",
    "configs/linux-h200.yaml": "c691729c4fbe634d067e91cd0edd4746afe21c8f500ac03f6f4a3771e9f0d75a",
}


def _drop_gaps_1b_leaves(payload: dict) -> None:
    """Delete the decision-555 part 1B leaves, as every pin below predates them."""

    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        del pipeline["retrieval"]["reference_verification"]["max_calls_per_job"]
    # A profile without a Claude block (the seven example profiles) has no table to strip.
    claude = payload.get("claude")
    if claude is not None:
        del claude["role_inference"]["sam_concept"]


def _drop_limit_leaves(payload: dict) -> None:
    """Delete the decision-555 part 1B leaves, the two decision-457 limit leaves and the
    decision-562 fold leaf.

    Every pin that uses this helper predates all of them, so the helper keeps each older pin
    reproducible.
    """

    _drop_gaps_1b_leaves(payload)
    del payload["requirement_planner"]["edit_fold_check"]
    del payload["vlm"]["enhancement"]["gemini_max_calls_per_job"]
    # An inert (``off``) references block is omitted from the identity payload, so it may be absent.
    references = payload["correction"].get("references")
    if references is not None:
        del references["judge_max_calls_per_job"]


_HOLD_KEYS = ("prompt_text_hold_entries", "prompt_text_hold_bytes", "prompt_text_hold_seconds")


def _drop_prompt_text_hold(payload: dict) -> None:  # type: ignore[type-arg]
    """Decision 567: the three required ``generation_pipeline.admission.prompt_text_hold_*`` keys
    (today's values 32, 4194304 and 3600.0) moved the current pins and nothing else; every older
    table predates them. A profile without a generation pipeline has none."""

    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        admission = pipeline["admission"]
        assert [admission[key] for key in _HOLD_KEYS] == [32, 4_194_304, 3_600.0]
        for key in _HOLD_KEYS:
            del admission[key]


def _drop_image_channel(payload: dict) -> None:  # type: ignore[type-arg]
    """T-VL-EMBED (decision 558): the required ``knowledge.image_channel`` key moved the current
    pins above and nothing else; the older tables predate it, so they are rebuilt without it."""

    _drop_prompt_text_hold(payload)
    knowledge = payload.get("knowledge")
    if knowledge is not None:
        assert knowledge.pop("image_channel") is None
    # Decision 560: the committed embedding binding moved from Qwen3-Embedding-0.6B to
    # Qwen3-VL-Embedding-2B (family, model, backend revision, endpoint port); older tables
    # predate that too.
    revert_vl_binding_payload(payload)


# Base bytes of the existing gate fixtures (no automatic reference stage composed).
# R3-FIX-282-A: only policy_sha256 changes: CorrectionPolicy max_edit_rounds and
# max_reference_images default to None (deployment maximum, route capability; 282c, D7).
# The no-op outcome carries no policy digest and keeps its original pin.
BASE_EDIT_BUNDLE = "b2397d5e9f051158178010ca1b3ceecd01dc047322792d66bb0d9b2f6d91c594"
BASE_EDIT_OUTCOME = "60c2f47c38092e342b82d980ae0724e8715b36e41c1f550f0f93f3f1648e0dbd"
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


# T-RETRIEVAL-UNTRUSTED (decisions 531, 532): the digests before the required
# ``generation_pipeline.retrieval.untrusted_ledger`` block; the two profiles that declare a
# generation pipeline are the only pins it moved. Since decision 540 these still carry the
# per-role Claude inference table (10eed5ea... and 485334e3... before it).
UNTRUSTED_BLOCK_PREVIOUS = {
    "configs/dev.yaml": "e2499940767552364805a88e65bf0f5a4fbbf32a493ff6757009412be53da0a0",
    "configs/linux-h200.yaml": "8f392a542757de0d5e6a6a186f457c488c03bffac3a0658a8e579a7d8f72a88b",
}


@pytest.mark.parametrize("profile", sorted(UNTRUSTED_BLOCK_PREVIOUS))
def test_the_untrusted_ledger_block_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    assert payload["generation_pipeline"]["retrieval"]["untrusted_ledger"]["mode"] == "on"
    del payload["generation_pipeline"]["retrieval"]["untrusted_ledger"]
    # T-SCHEMA-DIAG (decision 551) and T-AUDIT-NEUTRAL (decision 555): these pins predate the
    # capture leaf and the audit leaves too.
    del payload["requirement_planner"]["schema_failure_capture"]
    for leaf in _AUDIT_LEAVES:
        del payload["requirement_planner"][leaf]
    del payload["vlm"]["enhancement"]["provider_id"]
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == UNTRUSTED_BLOCK_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


# T-SCHEMA-DIAG (decision 551): the digests before the required
# ``requirement_planner.schema_failure_capture`` leaf (``enabled: false`` and a ``runs/``
# directory), which moved all nine pins above and nothing else. Deleting it from each resolved
# identity payload reproduces these (the pins of EXPECTED_PROFILE_DIGESTS before this change).
CAPTURE_LEAF_PREVIOUS = {
    "configs/dev.yaml": "4ba2789f075f39b2f3812e93097afe5094871cc922c2c7cb1c334c105e9aeded",
    "configs/linux-h200.yaml": "a472872b15df3a2c6e0410af3777a695c0683843c06ef59827339942ad20f65c",
    "configs/services/correction.example.yaml": (
        "479beab1cdc96c7cdf659183052184c8278f7457fc50a77d95709968c52e8ad1"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "f4181676030c409cc7ca018e2d320a00b5464d260b0ad2aefa4199e688e03443"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "fdc3cc6154a2d16a34b1c145efb3512e80f73e1d7f0fb6d65570e2346eba68e3"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "c1935e26c22d5ec4b5051a55da72763886e31c5d08b7e04a8096dee58b5f808c"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "843d200eb94d037bbdf668bfc0c06a00d4c4424300963428dbda867232f5bbeb"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "80d6cc6a2c2a1e755520c9e9fa37e6529d2f361c4eee8d82ff2be26cd68457a1"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "1fa66335f719e9a50d47cac7fe703044bd1ef656f0ffc3d7e3c104fc778d4770"
    ),
}


@pytest.mark.parametrize("profile", sorted(CAPTURE_LEAF_PREVIOUS))
def test_the_schema_failure_capture_leaf_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    assert payload["requirement_planner"]["schema_failure_capture"] == {
        "enabled": False,
        "directory": "./runs/planner-schema-failures",
    }
    del payload["requirement_planner"]["schema_failure_capture"]
    for leaf in _AUDIT_LEAVES:
        del payload["requirement_planner"][leaf]
    del payload["vlm"]["enhancement"]["provider_id"]
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == CAPTURE_LEAF_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(AUDIT_LEAVES_PREVIOUS))
def test_the_audit_leaves_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    planner = payload["requirement_planner"]
    assert planner["audit_provider_id"] == "local"
    assert planner["audit_failure_capture"] == {
        "enabled": False,
        "directory": "./runs/audit-failure-capture",
        "max_bytes": 262144,
    }
    for leaf in _AUDIT_LEAVES:
        del planner[leaf]
    del payload["vlm"]["enhancement"]["provider_id"]
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == AUDIT_LEAVES_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(ENHANCEMENT_PROVIDER_PREVIOUS))
def test_the_enhancement_provider_leaf_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    assert payload["vlm"]["enhancement"]["provider_id"] == "local"
    del payload["vlm"]["enhancement"]["provider_id"]
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == ENHANCEMENT_PROVIDER_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(LIMIT_LEAVES_PREVIOUS))
def test_the_limit_leaves_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    assert payload["vlm"]["enhancement"]["gemini_max_calls_per_job"] is None
    references = payload["correction"].get("references")
    assert references is None or references["judge_max_calls_per_job"] is None
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == LIMIT_LEAVES_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(GAPS_1B_PREVIOUS))
def test_the_gaps_1b_leaves_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    verification = payload["generation_pipeline"]["retrieval"]["reference_verification"]
    assert verification["provider_id"] == "local"
    assert verification["max_calls_per_job"] is None
    assert "sam_concept" in payload["claude"]["role_inference"]
    _drop_gaps_1b_leaves(payload)
    # The pins in GAPS_1B_PREVIOUS also predate the decision-562 fold leaf (added last).
    del payload["requirement_planner"]["edit_fold_check"]
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == GAPS_1B_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


# Decision 567 (R-267): the pins of dev and linux-h200 before the three required
# ``generation_pipeline.admission.prompt_text_hold_*`` keys, which moved those two pins and nothing
# else (the seven example profiles carry no generation pipeline). Deleting the keys from each
# resolved identity payload reproduces these. T-INTEG-1106: the decision-562 fold leaf was added
# after these keys, so the test deletes it as well (the combined payload minus both leaves).
PROMPT_TEXT_HOLD_PREVIOUS = {
    "configs/dev.yaml": "c6a8cefdf56b7b3621a876f484b56ca0063310c7bb1a7cc83735f39465db58e5",
    "configs/linux-h200.yaml": "117d33e4b58c386485880b376b32de514aafadad8a5ed1b3e90ff643ccc35428",
}


@pytest.mark.parametrize("profile", sorted(PROMPT_TEXT_HOLD_PREVIOUS))
def test_the_prompt_text_hold_keys_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    _drop_prompt_text_hold(payload)
    del payload["requirement_planner"]["edit_fold_check"]
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == PROMPT_TEXT_HOLD_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


# T-FOLD-RISKS (decision 562): the pins before the required ``requirement_planner.edit_fold_check``
# leaf (``mode: off``, ``timeout_seconds: 60.0``), which moved all nine pins above and nothing else.
# T-INTEG-1106: recomputed on the combined tree (the fold-risks branch pinned its own tree, where
# dev was d9cc3eac...); each value equals the pre-fold combined pin.
FOLD_CHECK_PREVIOUS = {
    "configs/dev.yaml": "0051bbf9a0c5cae3151593a6907d30b6f38e69ca8ff3bc0610527fc489e5336c",
    "configs/linux-h200.yaml": "d75e61b9d249b401892f1b9be58c98501241b0659f82937c300c7f69585566eb",
    "configs/services/correction.example.yaml": (
        "b3a440e4c3be0e37255873233937a584385e9678c3887469a868f52bd4ac18b0"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "a3383df06c70805be7b9c15b66c05e16e337979ce5fa408892ef3ca5d010930a"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "31d9e482ca386ac5a0cd1d775ef08b97145686a4f05410d306d7fda531c7fad2"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "6a3d0f5eb0d5a5d1ec86d29c0984b664a2e3be8ce2c20d65c0707625cd8c4313"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "02e32dd486bc72b31adb4089e4e5a0767990e0a51a169902a297be5f6d3da0b4"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "024dc2542dc61ba440f3bd451644b6311e5a123da5e93921361a9985ec4e49ea"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "9e45fa778699a1221008456d25d4d70997369403494ca80b9ddaa09835962fda"
    ),
}


@pytest.mark.parametrize("profile", sorted(FOLD_CHECK_PREVIOUS))
def test_the_fold_check_leaf_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = runtime_settings_identity_payload(settings)
    assert payload["requirement_planner"]["edit_fold_check"] == {
        "mode": "off",
        "timeout_seconds": 60.0,
    }
    del payload["requirement_planner"]["edit_fold_check"]
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == FOLD_CHECK_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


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
