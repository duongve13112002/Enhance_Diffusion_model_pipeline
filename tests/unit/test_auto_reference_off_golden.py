"""Off mode keeps the original gate bytes and binds the current profile bytes.

Decision 194a deliberately changes profile identity by requiring verifier trust.
R3-CLAUDE-PROVIDER records old/new profile digests in its evidence inventory; no
recorded runs are rewritten. The three gate-fixture digests retain their original
6eb159b baseline, independently of configuration additions.

GEN-QI21 explicitly adds disabled generation client/listener policies.
Parent exports, frozen candidate identity and field attribution are recorded
in tasks/archive/closed-20261231/R3_INTEGRATION_TASK.md, Merge round 2. All profile pins bind both
accepted changes; gate fixture pins remain at their original baseline.
SQLite-P2 adds explicit selected-driver policies. All nine combined pins are
computed and attributed against both archived parents in the same task section.
Semantic-default and integration pins are recomputed from the merged settings;
field-level attribution and unchanged gate BASE values:
tasks/archive/closed-20261231/R3_STAGE_MERGE.md. R3-AUTO-MODE sets correction.review.mode: automatic
(with the two explicit automatic_* keys) in five profiles; their pins change and the other four are
unchanged (attribution: tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md). Attempt 2 (decision
215, R-192) changes the declared protected-evidence value in the same five profiles, so those five
pins change again; the attribution is in the same task file.
R3-VLM-SELECT a2 recomputes all nine pins with this test's own procedure after
the role-based VLM selection keys (vlm.providers/roles/connections/enhancement,
canonical model id qwen35-2b) and the removal of vlm.roles.verifier; attribution
is in tasks/archive/closed-20261231/R3_VLM_SELECT_TASK.md (a2). Gate fixture pins are unchanged.
The merge of R3-AUTO-MODE into the integration branch recomputes the five automatic
profile pins from both changes with this test's own procedure (attribution:
tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md, integration merge).
The merge of R3-NATIVE-ONLY (R1 FLUX routes outside_support_mode: report) into the
integration branch recomputes all nine pins from the merged settings with this procedure
(attribution: tasks/archive/closed-20261231/R3_NATIVE_ONLY_TASK.md, integration merge).
R3-PLANNER-CONTRACT (ledger contract version 3 and claude.roles.planner_primary.repair_attempts)
changes the dev and h200 profile pins and the edit-bundle, edit-outcome and no-op-outcome
gate pins, which embed the ledger contract version; the other seven profile pins are
unchanged (attribution: tasks/archive/closed-20261231/R3_PLANNER_CONTRACT_TASK.md). Recomputed with
this test's own procedure; no recorded run or qualification report is rewritten.
R3-GEN-WIRE (decision 227c) adds a disabled ``reference_generation`` listener block to every
FLUX/Qwen managed listener and a disabled client block to the profiles that carry a managed
or external ``generation`` client; only dev, linux-h200, r1-c06 and r1-private carry them, so
only those four pins change (attribution: tasks/archive/closed-20261231/R3_GEN_WIRE_TASK.md).
GEN-WIRE a2 (decision 229) adds the required ``max_total_pixels`` key to those same blocks;
the four pins change again and nothing else does (attribution:
tasks/archive/closed-20261231/R3_GEN_WIRE_TASK.md, a2). R3-KNOWLEDGE-EMBED-TEXT adds the required
``knowledge.index.text_projection`` key (value ``canonical_json_v1``) to the 16 profiles with a
knowledge index; the eight pinned profiles that carry a knowledge block change their pins,
recomputed with this test's own procedure (attribution:
tasks/archive/closed-20261231/R3_KNOWLEDGE_EMBED_TEXT_TASK.md); correction.example is unchanged.
R3-GEN-RETRIEVAL (merged after GEN-WIRE) replaces knowledge.auto_bundle.service_principal with the
explicit principals map in the eight pinned profiles that carry a knowledge block (every one
declares correction_retrieval; only dev.yaml and linux-h200.yaml also add a disabled
generation_retrieval entry); those eight pins change and configs/services/correction.example.yaml is
unchanged (attribution: tasks/archive/closed-20261231/R3_GEN_RETRIEVAL_TASK.md).
The integration merge of GEN-RETRIEVAL after GEN-WIRE recomputes the four pins both changed
(dev, linux-h200, r1-c06, r1-private) from the merged settings (attribution: integration merge).
R3-GEN-CONFIG replaces the root ``generation`` block with ``generation_pipeline`` (generator
registry, default generator, product ``n``) in dev and linux-h200 only: those two pins change
and the other seven are unchanged because the field is omitted from dumps while absent
(attribution: tasks/archive/closed-20261231/R3_GEN_CONFIG_TASK.md).
The integration merge of GEN-CONFIG after GEN-RETRIEVAL and ENHANCE-WIRING unifies the
``generation_pipeline`` block (registry plus retrieval and enhancement sections); the block
is in the digest whenever declared, so dev and linux-h200 are recomputed from the merged
settings (attribution: integration merge).
R3-GEN-SELECT-ACCEPT adds the explicit ``generation_pipeline.acceptance`` section (identity
metric report, automatic selection, 3600 s manual wait, no DINO client); the block is always
in the digest, so only the two profiles that declare it, dev and linux-h200, change and the
other seven are unchanged (attribution: tasks/archive/closed-20261231/R3_GEN_SELECT_ACCEPT_TASK.md,
merge). R3-GEN-PIPELINE adds the explicit
``generation_pipeline.admission.max_concurrent_heavy_stages`` and
``acceptance.max_identity_references_per_call`` / ``max_identity_extra_calls`` keys, and PM-1 adds
the licence and attribution duty fields to the frozen reference bundle records (hash scope of the
generation bundle, not of any profile); only dev and linux-h200 declare the block, so only those two
pins change (attribution: tasks/archive/closed-20261231/R3_GEN_PIPELINE_TASK.md). R3-GEN-PIPELINE
attempt 2 adds ``generation_pipeline.store.interruption_policy`` (decision 245) and
``admission.max_prompt_characters`` (F2); only dev and linux-h200 declare the block, so only those
two pins change again (old/new: tasks/archive/closed-20261231/R3_GEN_PIPELINE_TASK.md, attempt 2).
The integration merge of KNOWLEDGE-EMBED-TEXT after SELECT-ACCEPT recomputes dev and linux-h200 from
the merged settings: both carry the INT keys and the new ``knowledge.index.text_projection`` block,
which is in the digest; the other seven pins are unchanged (attribution: integration merge).
R3-GEN-CORRECT adds the explicit ``generation_pipeline.correction`` block (mode off) to the dev
profile only; the field is omitted from dumps while absent, so linux-h200 and the other seven pins
are unchanged (old 421dfb64..., new 885595b8...:
tasks/archive/closed-20261231/R3_GEN_CORRECT_TASK.md). R3-CLAUDE-ESCALATION (decision 236) adds the
required, disabled ``claude.escalation`` block; only dev and linux-h200 carry a ``claude`` block, so
only those two pins change (old/new: tasks/archive/closed-20261231/R3_CLAUDE_ESCALATION_TASK.md).
Its attempt 2 (decisions 241, 242) sets the daily share to 10 and adds
``claude.escalation.disagreement_directory`` in the same two profiles; those two pins change again
(old/new: the same task file, a2). The integration merge of CLAUDE-ESCALATION into INT recomputes
dev and linux-h200 from the merged settings (both sides' keys); the other seven pins are unchanged
(attribution: integration merge).
R3-GEN-ENHANCE-DEADLINE (decision 250b) replaces vlm.enhancement.timeout_seconds 60 with the
static budget 300, declares vlm.enhancement.deadline_margin_seconds 30 and raises the
linux-h200 generation enhancement stage deadline to 360; only dev and linux-h200 are pinned
and carry these keys, so only those two pins change (old/new:
tasks/archive/closed-20261231/R3_GEN_ENHANCE_DEADLINE_TASK.md).
R3-GEN-RESUME (decision 246) adds the explicit ``generation_pipeline.store.max_resumes_per_job``
key (2); only dev and linux-h200 declare the generation block, so only those two pins change
(old/new: tasks/archive/closed-20261231/R3_GEN_RESUME_TASK.md).
R3-FIX-282-A re-pins all nine profiles and the edit-bundle and edit-outcome gate pins; the
one-line reason of each is beside its pin (old/new:
tasks/archive/closed-20261231/R3_FIX282_EDIT_TASK.md, attempt 2). R3-COUNT-SAME-TARGET adds the
required ``correction.support_preview.same_instance_min_overlap`` (0.5) to every correction profile,
so the nine pins are recomputed with this test's own function
(tasks/archive/closed-20261231/R3_COUNT_SAME_TARGET_TASK.md). R3-KB-IMPORT adds the required
``knowledge.index.lexical_form`` (``unicode61_v1``), ``lexical_column_weights`` ({exact: 1.0}) and
``rights_class_uses`` ({}) keys; the eight pinned profiles with a knowledge block change and
correction.example is unchanged (old/new: tasks/archive/closed-20261231/R3_KB_IMPORT_TASK.md).
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

from image_correction.config import (
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_identity_payload,
)
from image_correction.reviewed_authorizations import _canonical_json
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.profile_identity_history import (
    EMBEDDING_LISTENER_RETIREMENT_DIGESTS,
    PRE_N5_EMBEDDING_LISTENER_RETIREMENT_DIGESTS,
    PRE_N7GEN1_EMBEDDING_LISTENER_RETIREMENT_DIGESTS,
    PRE_T19_EMBEDDING_LISTENER_RETIREMENT_DIGESTS,
    pre_candidate_check_profile_payload,
    restore_pre_1011_planner_backend,
    restore_pre_harness1_missed_samples,
    restore_pre_n5_source_selector_scope,
    restore_pre_n7gen1_prompt_contract,
    restore_pre_t19_count_reader_and_tie_break,
)
from tests.support.qualification_migration import (
    without_fixture_plan,
    without_store_transfer_reader,
)
from tests.support.repin_638 import pre_638, repin_row, strip_638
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
# test_call_limit_null and test_vlm_provider_neutral
# (tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md). T-LMF-QUEUE: fixture-plan-only delta proved
# by test_qualification_profile_migration.
_PRE_TRANSFER_PROFILE_DIGESTS = {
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
    # (MERGE-VLMN, tasks/archive/closed-20261231/R3_CONFIG_CLEANUP_TASK.md).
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
    # b694449e... (tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md, Integration merge E1-SYNC).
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
    # (proof: tasks/archive/closed-20261231/R3_VL_EMBED_TASK.md, "Integration into the batch").
    # Decision 567 (R-267): the three required ``generation_pipeline.admission.prompt_text_hold_*``
    # keys moved the two profiles with a generation pipeline alone (dev was c6a8cefd..., linux-
    # h200 117d33e4...; PROMPT_TEXT_HOLD_PREVIOUS below, proved by deleting the three keys).
    # T-FOLD-RISKS (decision 562): the required ``requirement_planner.edit_fold_check`` leaf
    # (``off``, 60 s) moved all nine pins alone; FOLD_CHECK_PREVIOUS below holds the pins before
    # it. Integration T-INTEG-1106: fold-risks and test-ui each pinned their own tree, so the
    # combined values are recomputed with this test's own procedure (0051bbf9... dev is the
    # pre-fold combined pin, f307d16f... the fold-risks-only pin; digest table in
    # tasks/archive/closed-20261231/R3_INTEG_1106_TASK.md).
    "configs/dev.yaml": "1b4b0dcd490bfaed4e3ad8b39d56f66971de9d60fe44ddaeed42975c1de15173",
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
    "configs/linux-h200.yaml": "8402cee9ce5b22b14b3549fdf887758568bbb19954fa49400c2c9dde79a36326",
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
        "339d77b0cc36d8c1c6249358f4597d6edf5fe23c58a868d7dd0c87fa69b6e8ca"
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
        "82cc43e02d056c89cc9c4d4af7dc4b1113892a16972ee70cdef541668658e0ab"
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
        "5c6b5135cc3a4420c9818645f03e0508615aa6ef53b32a2dae27bc2fea7265fd"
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
        "4a2a6f4dbd66715152efb41d036dd94aebe98db50a2a171e26f1c36d17553832"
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
        "08a04c1a7d2b9f3007b71b3a7f719a2fc102236f923ed7c60d4efbf83dcc4109"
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
        "b2ecf09b69ec38e9685aae292cc3d70a353d5e1e1d63b42084f55a11e0cf1c66"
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
        "74d0e8f4d6c23ac37cc7467a6188be1380a6d10453ead08c085d0154493731ce"
    ),
}
# T-VLM-GAPS-1A (decision 555 part 1A): the pins before the required ``vlm.enhancement.
# provider_id`` leaf (``local``), which moved all nine pins above and nothing else. Deleting that
# leaf from each resolved identity payload reproduces these (the previous EXPECTED_PROFILE_DIGESTS).
ENHANCEMENT_PROVIDER_PREVIOUS = {
    "configs/dev.yaml": "51da1769f047a44a8db27e50b027ccd1eb104a5a9e8bd9b42ed187c986ea4952",
    "configs/linux-h200.yaml": "c1bc56bf6ac783250e0d8ad6e335569a5c1cea3b4068e2e0b13e01bc0ed4649b",
    "configs/services/correction.example.yaml": (
        "707c1465d22e70f8dada64f9f8360e36e71cfcae8baacb61dbf06bfa37570fea"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "f579108e84d9ef2971e69491523ac76304731cf78c1a675820380b3817623093"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "a79eea9375c0dcf1bb88a588d3a9e0a4935e0795d42f66ef92f68eee80c39b21"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "7431f81eba6ff9bb3691b82b42058dc122a3469a0c133e0737efa99e66c0c24b"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "4c5e9f41e6b50d85a5714403f50541b2af6ed0e81247b60291cd3cae3b07f3be"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "d7251d600de59ccc8629f67804a5a900a3c7e33ecc9711bdaf6f2fef94505265"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "71e88373dbdca9f2eb33c1e1d1d9b37bcea6ff614e8d5958e9af80d809f6287a"
    ),
}
# T-VLM-GAPS-1A fix round 1 (decision 457): the pins before the two required limit leaves
# ``vlm.enhancement.gemini_max_calls_per_job`` and ``correction.references.
# judge_max_calls_per_job`` (both ``null``), which moved all nine pins above and nothing else.
# Deleting both leaves from each resolved identity payload reproduces these.
LIMIT_LEAVES_PREVIOUS = {
    "configs/dev.yaml": ("a01c8e4ff7159a87291f8fa2f68638b66b54c255fe7fb63d18d9514aa90bbd24"),
    "configs/linux-h200.yaml": ("bbf33777b1c606596fbe97dd6592cc074651e1d08b8ed9e40aab1d0b6ec2b982"),
    "configs/services/correction.example.yaml": (
        "e9ff5e2833a12d051ad56eefef9afa019df1f6cc7e9bc44842599aba80429dbd"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "f82443c47f0ab7d1e751f266c0d3fea882b1f447df220361aa0a77ff4226d4d0"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "94c975090daa1f442ea1be8a11b8ac09fdf487f941ba71a5ffa1ea3361735372"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "b56d2fcbd8426a983a4ef29628ecd341866bd3a5711c8854c4922fa44fee802f"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "0b5ca408afa9298b2be8b853a8de6f49d03ec42b17b6cfd38eaf5f394cfece70"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "6210c2218a612828e1b304a73e5fc614cf5230dbb49c2b1cb5135df7b6f97ac3"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "88c38d58b9c56c8b060069f43c4bf2c0a53c098a5c6e2052c29a0e12a3a2e5eb"
    ),
}
# T-AUDIT-NEUTRAL (decision 555): the pins before the two required ``requirement_planner``
# leaves ``audit_provider_id`` (``local``) and ``audit_failure_capture`` (disabled, a ``runs/``
# directory, a byte cap), which moved all nine pins above and nothing else. Deleting both leaves
# from each resolved identity payload reproduces these (the previous EXPECTED_PROFILE_DIGESTS).
AUDIT_LEAVES_PREVIOUS = {
    "configs/dev.yaml": "4024dd7efe92e92650fd0866cabc4a8ca600a341be28ca008e7e18e7b284549c",
    "configs/linux-h200.yaml": "994876766dc581f7b50a61e31a44f4156ca0af6803dedb6a79836419fe9e108a",
    "configs/services/correction.example.yaml": (
        "7081898065a7b77936482b4aff4c1c8f611f4ce1ef76accb43c66a91a7744bda"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "30d28978df9b578caac4d13ef9e58fd7b2f1c3593d7d3d284430ba3b951a47d2"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "01bd90040349cba811e8637eda2ad1a114f33176f52a6e541845eb1934f8f831"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "93b6484a51bf52534dfc94ab4f07284ddfcbd24fb813894a9155c06cf6f12082"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "78eb562383a3bf95377059921ee9dbbd24a4e21975602c2a52f0bca9f1d54dec"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "2de7be09f3d5ba100168053d827c675717b74477c490458cb0ff3a1f41ad3fd9"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "efa888a1a05f608f14d49b28be7846000934eaed840912992097cfaf5df4c046"
    ),
}
_AUDIT_LEAVES = ("audit_provider_id", "audit_failure_capture")


# T-VLM-GAPS-1B (decision 555 part 1B): the pins of dev and linux-h200 before the required
# ``generation_pipeline.retrieval.reference_verification.max_calls_per_job`` leaf (``null``) and
# the ``sam_concept`` row of ``claude.role_inference``, which moved those two pins and nothing
# else. Deleting both from each resolved identity payload reproduces these.
GAPS_1B_PREVIOUS = {
    "configs/dev.yaml": "60a663ea52983615a32162fd1f951551ed5cc82a13e6cce1592969d082722622",
    "configs/linux-h200.yaml": "461c7b96c2ad385efd6d1205ee752faabe7b6b01ff0417dd8873259bcbf88b89",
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
# Historical reference-off fingerprints predate model coverage/atomic declarations.
HISTORICAL_GATE_DIGESTS = (
    "b2397d5e9f051158178010ca1b3ceecd01dc047322792d66bb0d9b2f6d91c594",
    "60c2f47c38092e342b82d980ae0724e8715b36e41c1f550f0f93f3f1648e0dbd",
    "c620daec0630132d445257fec824bd2001ac559d68182a9488ce11c1b17f5fe0",
)
# Decision 789: v4 binds the planner revision and reply digest, counts typed entity
# negatives, and omits the non-dependent entity's empty declaration in attempt detail.
# Inverting those changes and recomputing the ledger binding reproduces the three C16 pins.
HISTORICAL_V14_EDIT_BUNDLE = "cb6b4e0ebea8b86aefb63036bfb7e8857ab7cac00a70522883777dfe7a0ce904"
HISTORICAL_V14_EDIT_OUTCOME = "ffc051f58663776be624469eefa513cd64d1a731af912b94f5d222826bce264c"
HISTORICAL_V14_NO_OP_OUTCOME = "1ed53a1e3c15eba2dad6a6997159a21da47d157b9f6155ec4dbb608f96ff8e19"

# SELECTOR wire v15 changes the reply to payload 5 with an explicit empty source_selectors array.
# The reply hash, ledger version, and ledger hashes bound into the evidence move together.
BASE_EDIT_BUNDLE = "24296d878e4e3168bee22805ad61adeb0387d1d873804e9a95ad0ed68a1ad44f"
BASE_EDIT_OUTCOME = "f55bde87ff30994ca8056452639dcee81953e9f19ec9f34f8e639d0e1a30a8b8"
BASE_NO_OP_OUTCOME = "ee7a29b6a53e416a43c1a3687334177cb9660d060e93f397adda2537271d844d"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# T-LMF-TRANSFER-STAMP: only the required transfer_reader block moves these eight pins.
# Each previous digest is reconstructed below; historical and gate witnesses stay checked.
_DECLARED_PRE_A1_PROFILE_DIGESTS = {
    **_PRE_TRANSFER_PROFILE_DIGESTS,
    "configs/dev.yaml": "c8f1d4ee810dd5845b283539fd02d9fcf8228d4d2d638abf907ee01888a405ae",
    "configs/linux-h200.yaml": "53490dc2b3ed079b0ec19afb1da9be465d84325ab1288d4e3ce49aa464820a13",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "3369c24074c0bcab2a9ca67360d7c07e8534a5435a76a6cfe63697273430ef73"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "a653cf7899ff0f93e2f2aad6888f9327a3adb6b9ba1e255312a5ed072b34b5c8"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "dca19c95f9cc551abed887d8df4a33739045f7c0df12c1d33d6ce1dcbb4588b1"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "4ff372b1ecffc0a49beba6fe3001bd644c557ff2ce395ebcabc9b2b4546746e2"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "3a3f9e87d6986a59bc5709425a39709dc8721b4170a39add49b65e382eb70686"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "414db978e0330c80985ccc4cf7106453795b4084268f3c32eb5898a4ca830fe2"
    ),
}


# R-261 A2: retire five intent-reading settings. These are current configuration
# identities; historical witnesses below reconstruct their original payloads only.
_PRE_A2_PROFILE_DIGESTS = _DECLARED_PRE_A1_PROFILE_DIGESTS
EXPECTED_PROFILE_DIGESTS = {
    "configs/dev.yaml": "f01aa503f5fd67df33e779288881d820fb2cb2d698220a084b58aef9fd3a1278",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "a160d2361a211fc02231e9816fcf27f8eed26961ecba400784d9d03156d574c6"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "854023548966936ceae7b9f88fa00d68b4dfa4eeba603fb755f9a61de7ee9975"
    ),
    "configs/linux-h200.yaml": "339154ec907960e05a31bd368dacd0fde3fb384890fed281efd24e113c47c8da",
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "909a020420680ddc5d6e8e3f4e88f507ee6d3b0f0cccc3923dab49bbb7862a16"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "9fa55469555b44c41d69752aeae38968c9643e47fd12499ff84c6f0d8a3c6469"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "a8ae1b11e17f8e602ba03cac15e818b699fcc74b83bb574d4d3ea6fdf36a7e8e"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "f93b83219f2a6d03097461a8917a33c7d6b189ddefb880df3a35d42d4a49b8ed"
    ),
    "configs/services/correction.example.yaml": (
        "45717cfc4a128a6e1e67a5ce196b994a71340fe90fea3065fd6063c1a23cff37"
    ),
}


def _historical_identity_payload(settings: RuntimeSettings, profile: str) -> dict[str, Any]:
    """Restore frozen baseline keys for hash comparisons, never for runtime loading."""

    historical = json.loads((ROOT / "tests/fixtures/a2_profile_history.json").read_text("utf-8"))
    assert historical["source_commit"] == "1636b5f1"
    # Decision 638: the chain below predates the cd343b60 required leaves; it restores the A1
    # and A2 retired keys itself, so only the listed strips are applied here.
    payload = strip_638(pre_candidate_check_profile_payload(settings, profile), "a2", profile)
    for section, retired in historical["retired_keys"][profile].items():
        if retired:
            assert not set(retired) & set(payload[section])
            payload[section].update(retired)
    return retired_a1_payload(payload)


# A1 retirement changes current configuration identity only. The declared pre-A1 table above
# remains frozen; six of its pins already disagreed with 1636b5f1. Independent baseline-source
# parsing proved the actual rollback identities recorded here (baseline-pins-4, task evidence).
_A1_IDENTITIES = json.loads(
    (ROOT / "tests/fixtures/audit_a1_profile_identity.json").read_text(encoding="utf-8")
)["profiles"]


@pytest.mark.parametrize("profile", sorted(EXPECTED_PROFILE_DIGESTS))
def test_off_mode_profile_digests_include_explicit_verifier_trust(profile: str) -> None:
    resolved = load_runtime_settings(profile, ROOT)
    correction = resolved.settings.correction
    assert correction is not None and correction.references is not None
    # Explicit verifier trust, Claude and generation settings are profile-bound.
    assert correction.references.mode == "off"
    assert correction.references.synthesize_absent_add is False
    assert correction.references.synthesize_mismatch_edits is False
    if profile in EMBEDDING_LISTENER_RETIREMENT_DIGESTS:
        # Edf1008 added the required ``verification.transport_error_retries`` (committed 1), which
        # moved the runtime digest of these profiles; every pin below predates it, so the leaf is
        # removed (value checked) before the identity is compared with them. The declared kind
        # table of fix1007b is already omitted from the identity projection.
        identity = runtime_settings_identity_payload(resolved.settings)
        # Decision 1011 (T3): the planner backend blocks are the newest move; reverting them first
        # reproduces the chain shape every pin below hashed.
        restore_pre_1011_planner_backend(identity)
        # HARNESS-1 added the limit of missed resource samples (committed 0; value checked).
        restore_pre_harness1_missed_samples(identity)
        assert identity["verification"].pop("transport_error_retries") == 1
        assert (
            hashlib.sha256(_canonical_json(copy.deepcopy(identity))).hexdigest()
            == EMBEDDING_LISTENER_RETIREMENT_DIGESTS[profile]
        )
        pre_n7gen1 = restore_pre_n7gen1_prompt_contract(identity)
        assert (
            hashlib.sha256(_canonical_json(copy.deepcopy(pre_n7gen1))).hexdigest()
            == PRE_N7GEN1_EMBEDDING_LISTENER_RETIREMENT_DIGESTS[profile]
        )
        pre_n5 = restore_pre_n5_source_selector_scope(pre_n7gen1)
        assert (
            hashlib.sha256(_canonical_json(pre_n5)).hexdigest()
            == PRE_N5_EMBEDDING_LISTENER_RETIREMENT_DIGESTS[profile]
        )
        pre_t19 = restore_pre_t19_count_reader_and_tie_break(pre_n5)
        assert (
            hashlib.sha256(_canonical_json(pre_t19)).hexdigest()
            == PRE_T19_EMBEDDING_LISTENER_RETIREMENT_DIGESTS[profile]
        )
    # Decision 638: EXPECTED_PROFILE_DIGESTS pin the A2 (cbebd5be) tree; the listed moves alone
    # rebuild that tree's payload from the current one, whose identity is the row's ``new``.
    current = pre_candidate_check_profile_payload(resolved.settings, profile)
    assert hashlib.sha256(_canonical_json(current)).hexdigest() == repin_row("a2", profile)["new"]
    branch = pre_638(current, "a2", profile)
    assert hashlib.sha256(_canonical_json(branch)).hexdigest() == EXPECTED_PROFILE_DIGESTS[profile]
    restored = _historical_identity_payload(resolved.settings, profile)
    assert (
        hashlib.sha256(_canonical_json(restored)).hexdigest() == _A1_IDENTITIES[profile]["baseline"]
    )
    assert _DECLARED_PRE_A1_PROFILE_DIGESTS[profile] == _A1_IDENTITIES[profile]["declared_pre_a1"]
    prior = without_store_transfer_reader(restored)
    assert (
        hashlib.sha256(_canonical_json(prior)).hexdigest() == _PRE_TRANSFER_PROFILE_DIGESTS[profile]
    )


# T-RETRIEVAL-UNTRUSTED (decisions 531, 532): the digests before the required
# ``generation_pipeline.retrieval.untrusted_ledger`` block; the two profiles that declare a
# generation pipeline are the only pins it moved. Since decision 540 these still carry the
# per-role Claude inference table (10eed5ea... and 485334e3... before it).
UNTRUSTED_BLOCK_PREVIOUS = {
    "configs/dev.yaml": "532992e33c1af9d7cfb961b7eb5061d8607887e35be7ed5e1c8cd3d8230b92a7",
    "configs/linux-h200.yaml": "4350f36722b29998bc6a2d0534e18bc24c435128d4c7368714bcae6cd43eba09",
}


@pytest.mark.parametrize("profile", sorted(UNTRUSTED_BLOCK_PREVIOUS))
def test_the_untrusted_ledger_block_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    "configs/dev.yaml": "4e36c214bce185add745af4447ffdee9c40ee269ecbb2a5e4f5d4a584ff4152e",
    "configs/linux-h200.yaml": "c85eb443d793a1158192877fd214032d7145d5b25d823a4692177c0d06d439b6",
    "configs/services/correction.example.yaml": (
        "0f0ae8f0d5d0c87ee6c6ba9e60bc97b7f468b2c35be8cd7e600150a098f9ff16"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "cc9b2ed1be5ceb2f31c7945abf3a08a7423bc834f5ace4b306d651ad0ad5cb17"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "341ccd281952de7b70dd6bfcb24f9533e2ac5f74124a32516b5c9cc7db29bc6e"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "ef97d6bd98c3f62767ca2e6efbfed9cfa23d56c909f9dec72bbea2900b62b082"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "faf17f7d368482252571cdb37de091e9f073829221d77f3615a6076133991965"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "dad683bdd886c2d2fa67b595c2719d83055dfdb2abf208882e02830fedafc3d7"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "9aa4d4089f78937d957e71704d533b6ea251ccf11bee90fe038aa5d98cadbab1"
    ),
}


@pytest.mark.parametrize("profile", sorted(CAPTURE_LEAF_PREVIOUS))
def test_the_schema_failure_capture_leaf_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
    assert payload["vlm"]["enhancement"]["provider_id"] == "local"
    del payload["vlm"]["enhancement"]["provider_id"]
    _drop_limit_leaves(payload)
    _drop_image_channel(payload)
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == ENHANCEMENT_PROVIDER_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


@pytest.mark.parametrize("profile", sorted(LIMIT_LEAVES_PREVIOUS))
def test_the_limit_leaves_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    "configs/dev.yaml": "48454440424aca85efa4db94542574a673f78ac7f625acdf25a7ddadff195f9c",
    "configs/linux-h200.yaml": "ec3cccc8653ed54a445b2ee2dfefd577504f8b412fec51a47d2e3d822f8fbfd3",
}


@pytest.mark.parametrize("profile", sorted(PROMPT_TEXT_HOLD_PREVIOUS))
def test_the_prompt_text_hold_keys_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
    _drop_prompt_text_hold(payload)
    del payload["requirement_planner"]["edit_fold_check"]
    before = hashlib.sha256(_canonical_json(payload)).hexdigest()
    assert before == PROMPT_TEXT_HOLD_PREVIOUS[profile] != EXPECTED_PROFILE_DIGESTS[profile]


# T-FOLD-RISKS (decision 562): the pins before the required ``requirement_planner.edit_fold_check``
# leaf (``mode: off``, ``timeout_seconds: 60.0``), which moved all nine pins above and nothing else.
# T-INTEG-1106: recomputed on the combined tree (the fold-risks branch pinned its own tree, where
# dev was d9cc3eac...); each value equals the pre-fold combined pin.
FOLD_CHECK_PREVIOUS = {
    "configs/dev.yaml": "d7c47ec2245db5755e513490369ee81d1f4815f87dae482dbeb1107c9a52d39c",
    "configs/linux-h200.yaml": "5ffa9dc4d7559026da9372e868d6e004948037d87cb40beb396e3e1ac27935f5",
    "configs/services/correction.example.yaml": (
        "305fe4ac21d016a363161d01a26eec5204d115c983a086aaecc0cfaf6703f6b1"
    ),
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "5232b191288577edf535a4bf2360c8d315b0f6155d4efa7d7f543426b1d6a62f"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "077a2293dd430e34da999b7b702feac0e3781b02848880b4249a542ae076ff40"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "e876fb79b6663e93587176c47cabef2d6b3dbd7176dc9f1971b5910f1020df57"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "c1bf94007ce6f6ffbd1dcda334cfe66fb762125a0e327df03752ba58112c077a"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "6771ebf425716d7ad7f14c06b7ea4a12a9aaf78c6a3a718bba2bd51f172ed3e4"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "57f37c3a758089c36ca2b034add8f96a20a962b1b285ef200d7843eda98fa235"
    ),
}


@pytest.mark.parametrize("profile", sorted(FOLD_CHECK_PREVIOUS))
def test_the_fold_check_leaf_alone_moved_the_pinned_digest(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    payload = without_fixture_plan(_historical_identity_payload(settings, profile))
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
    assert images is not None and images.prompt_contract is not None
    assert images.prompt_contract.template_revision.endswith("sglang-v1")


@pytest.mark.asyncio
async def test_off_mode_gate_bytes_equal_the_base_bytes(tmp_path: Path) -> None:
    edit = await _coordinator(ScriptedAuditor(mode="edit")).run(_gate_invocation(tmp_path))
    assert edit.review_bundle is not None
    assert _sha256(edit.review_bundle.model_dump_json()) == BASE_EDIT_BUNDLE
    assert _sha256(edit.model_dump_json()) == BASE_EDIT_OUTCOME
    no_op = await _coordinator(ScriptedAuditor(mode="no_op")).run(_gate_invocation(tmp_path))
    assert _sha256(no_op.model_dump_json()) == BASE_NO_OP_OUTCOME
